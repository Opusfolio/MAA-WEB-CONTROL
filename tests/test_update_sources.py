"""Offline mirror routing tests. HTTP bodies use the real transport and verifiers."""
import hashlib
from io import BytesIO
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from urllib.request import Request
import zipfile

from app import update_sources as sources
from app.update_progress import UpdateProgress
from app.update_transport import InvalidPackage, MaintenanceConflict, _TLSRedirect
from test_update_diagnostics import Response


def archive(version=b'{}', name='version.json'):
    stream = BytesIO()
    with zipfile.ZipFile(stream, 'w') as z:
        z.writestr(sources.PREFIX + name, version)
        z.writestr('MaaResource-main/unrelated/file', b'not part of resource')
    return stream.getvalue()


# git write-tree on a directory containing only version.json with two bytes "{}".
PIN = '5db56d31f52e2dc7bd81185b0f8cd6948ec92ca2'
TREE = {'tree': [{'path': 'resource', 'type': 'tree', 'sha': PIN}]}
NAME = 'MAA-v6.23.5-linux-x86_64.tar.gz'
URL = 'https://github.com/MaaAssistantArknights/MaaAssistantArknights/releases/download/v6.23.5/' + NAME
API = 'https://api.github.com/repos/MaaAssistantArknights/MaaAssistantArknights/releases/assets/1234'


class AutomaticSources(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.target = self.root / 'package.zip'
        self.target.write_bytes(b'keep')
        self.open = self.enterContext(patch('urllib.request.build_opener')).return_value.open
        self.progress = UpdateProgress()
        self.options = dict(proxy='', blocked=lambda: False, progress=self.progress)
        self.asset = dict(name=NAME, browser_download_url=URL, size=4)
        self.release = dict(tag_name='v6.23.5', draft=False, assets=[dict(
            **self.asset, state='uploaded', id=1234, digest='sha256:' + hashlib.sha256(b'test').hexdigest())])

    def core(self, direct=False):
        return sources.fetch_core(dict(latest='v6.23.5', asset=self.asset), self.target,
                                  fetch=lambda _: self.release, direct=direct, **self.options)

    def resource(self, fetch=lambda _: TREE):
        return sources.fetch_resource(self.target, fetch=fetch, **self.options)

    def urls(self):
        return [call.args[0].full_url for call in self.open.call_args_list]

    def test_core_uses_fixed_proxy_only_after_official_digest_lookup(self):
        self.asset['mirrors'] = ['https://example.invalid/?secret']
        self.open.return_value = Response()
        self.assertEqual(self.core(), 1)
        self.assertEqual(self.urls(), [self.cnb_url()])
        self.assertEqual(self.progress.snapshot()['source'], 'CNB')
        self.assertEqual(self.target.read_bytes(), b'test')
        self.assertEqual(self.core(), 0)
        self.open.assert_called_once()

    def cnb_url(self):
        return f'https://cnb.cool/opusfolio-maa/MaaAssistantArknights/-/releases/download/v6.23.5/{NAME}'

    def test_cnb_missing_or_corrupt_uses_verified_proxy(self):
        for first in (TimeoutError(), Response(b'xxxx'), Response(b't', 1)):
            self.open.reset_mock()
            self.target.write_bytes(b'keep')
            self.open.side_effect = [first, Response()]
            self.assertEqual(self.core(), 2)
            self.assertEqual(self.urls(), [self.cnb_url(), sources.GH_PROXY + URL])
            self.assertEqual(self.progress.snapshot()['source'], 'GHProxy')
            self.assertEqual(self.target.read_bytes(), b'test')
            self.assertEqual(list(self.root.iterdir()), [self.target])

    def test_cnb_asset_redirect_is_https_and_host_bound(self):
        location = 'https://asset.cnb.cool/public/download'
        redirect = _TLSRedirect().redirect_request(Request(self.cnb_url()), None, 302, '', {}, location)
        self.assertEqual(redirect.full_url, location)
        with self.assertRaises(InvalidPackage):
            _TLSRedirect().redirect_request(redirect, None, 302, '', {}, 'https://asset.cnb.cool.invalid/file')

    def test_unverified_package_does_not_replace_last_good_file(self):
        self.open.side_effect = [Response(b'evil'), Response(b'evil'), Response(b'evil')]
        with self.assertRaises(InvalidPackage):
            self.core()
        self.assertEqual(self.target.read_bytes(), b'keep')
        self.assertEqual(list(self.root.iterdir()), [self.target])
        with self.assertRaises(InvalidPackage):
            _TLSRedirect().redirect_request(Request(self.cnb_url()), None, 302, '', {},
                                             'https://other.invalid/file')

    def test_cnb_stable_arm_package_and_honor_maintenance_before_replace(self):
        with patch.dict(self.asset, name=NAME.replace('x86_64', 'aarch64'),
                        browser_download_url=URL.replace('x86_64', 'aarch64')):
            self.release['assets'][0].update(self.asset)
            self.open.return_value = Response()
            self.assertEqual(self.core(), 1)
            self.assertEqual(self.urls(), [self.cnb_url().replace('x86_64', 'aarch64')])
        self.release['assets'][0].update(self.asset)
        self.target.write_bytes(b'keep')
        self.open.return_value = Response()
        self.options['blocked'] = lambda: self.progress.snapshot()['stage'] == 'verify'
        with self.assertRaises(MaintenanceConflict):
            self.core()
        self.assertEqual(self.target.read_bytes(), b'keep')
        self.assertEqual(list(self.root.iterdir()), [self.target])

    def test_unknown_digest_or_noncanonical_origin_aborts_before_transfer(self):
        self.release['assets'][0]['digest'] = None
        with self.assertRaises(InvalidPackage):
            self.core()
        self.asset.update(github_download_url=URL, browser_download_url='https://example.invalid/file')
        self.release['assets'][0]['digest'] = 'sha256:' + '0' * 64
        with self.assertRaises(InvalidPackage):
            self.core()
        self.open.assert_not_called()
        self.assertEqual(self.target.read_bytes(), b'keep')

    def test_bad_core_mirror_falls_back_to_same_github_asset(self):
        for error in (Response(b'evil'), Response(size='bad'), TimeoutError(),
                      URLError(OSError('Tunnel connection failed: 403'))):
            with self.subTest(error=error):
                self.open.reset_mock()
                self.target.write_bytes(b'keep')
                self.open.side_effect = [TimeoutError(), error, Response()]
                self.assertEqual(self.core(), 3)
                self.assertEqual(self.urls(), [self.cnb_url(), sources.GH_PROXY + URL, API])
                self.assertEqual(self.progress.snapshot()['source'], 'Github')
                self.assertEqual(self.target.read_bytes(), b'test')

    def test_bad_partial_mirror_then_clean_origin(self):
        rest = Response(b'st', 2)
        rest.status = 206
        rest.headers['Content-Range'] = 'bytes 2-3/4'
        self.open.side_effect = [TimeoutError(), Response(b'xx'), rest, Response()]
        self.assertEqual(self.core(), 4)
        self.assertEqual(self.urls(), [self.cnb_url(), sources.GH_PROXY + URL, API, API])
        self.assertEqual(self.open.call_args_list[2].args[0].get_header('Range'), 'bytes=2-')
        self.assertFalse(self.open.call_args_list[3].args[0].has_header('Range'))
        self.assertEqual(self.target.read_bytes(), b'test')

    def test_direct_core_never_contacts_mirror(self):
        self.open.return_value = Response()
        self.assertEqual(self.core(direct=True), 1)
        self.assertEqual(self.urls(), [API])

    def test_proxy_cannot_redirect_to_other_host(self):
        with self.assertRaises(InvalidPackage):
            _TLSRedirect().redirect_request(Request(sources.GH_PROXY + URL), None, 302, '', {},
                                             'https://other.invalid/file')

    @patch('app.update_sources.public_ref')
    def test_cnb_is_used_only_for_pinned_main_resource(self, public_ref):
        def git(command, *args):
            if command == 'rev-parse':
                self.assertEqual(args[-1], 'refs/heads/main:resource')
                return PIN.encode()
            self.assertEqual(command, 'archive')
            Path(next(s[9:] for s in args if s.startswith('--output='))).write_bytes(archive())
        public_ref.return_value.__enter__.return_value = git
        self.assertEqual(self.resource(), 1)
        self.assertEqual(public_ref.call_args.args[:2], (sources.CNB_RESOURCE, 'refs/heads/main'))
        self.assertEqual(self.progress.snapshot()['source'], 'CNB')
        self.open.assert_not_called()
        with zipfile.ZipFile(self.target) as z:
            self.assertEqual(z.namelist(), [sources.PREFIX + 'version.json'])
            self.assertEqual(z.read(z.namelist()[0]), b'{}')

    @patch('app.update_sources.public_ref')
    def test_stale_cnb_tree_uses_verified_proxy(self, public_ref):
        public_ref.return_value.__enter__.return_value = Mock(return_value=b'0' * 40)
        raw = archive()
        self.open.return_value = Response(raw, len(raw))
        self.assertEqual(self.resource(), 2)
        self.assertEqual(self.urls(), [sources.PROXY_RESOURCE])
        self.assertEqual(self.progress.snapshot()['source'], 'GHProxy')

    @patch('app.update_sources._cnb_archive', side_effect=sources.MirrorUnavailable)
    def test_bad_zip_or_wrong_tree_falls_back_and_leaves_no_mirror_files(self, _):
        for raw in (archive(b'wrong'), archive(name='../x'), b'not a zip'):
            self.open.reset_mock()
            direct = archive()
            self.open.side_effect = [Response(raw, len(raw)), Response(direct, len(direct))]
            self.assertEqual(self.resource(), 3)
            self.assertEqual(self.urls(), [sources.PROXY_RESOURCE, sources.GITHUB_RESOURCE_ZIP])
            self.assertEqual(self.progress.snapshot()['source'], 'Github')
            self.assertEqual(self.target.read_bytes(), direct)
            self.assertEqual(list(self.root.iterdir()), [self.target])

    def test_core_fallback_trace_omits_exception_and_signed_url(self):
        self.open.side_effect = [Response(b'xxxx'), HTTPError('https://example.invalid/?token=private',
                                                             503, 'private', {}, None), Response()]
        self.assertEqual(self.core(), 3)
        self.assertEqual(self.progress.routes()['fallbacks'], [
            {'source': 'CNB', 'reason': 'invalid_package'},
            {'source': 'GHProxy', 'reason': 'http', 'http_status': 503}])
        self.assertNotIn('private', repr(self.progress.routes()))
        self.assertEqual(self.target.read_bytes(), b'test')

    @patch('app.update_sources._cnb_archive', side_effect=sources.MirrorUnavailable('private'))
    def test_resource_routes_distinguish_stale_archive_from_missing_pin(self, cnb):
        stale = archive(b'wrong')
        self.open.side_effect = [Response(stale, len(stale)), Response()]
        self.assertEqual(self.resource(), 3)
        self.assertEqual(self.progress.routes()['fallbacks'], [
            {'source': 'CNB', 'reason': 'unavailable'}, {'source': 'GHProxy', 'reason': 'invalid_package'}])
        cnb.assert_called_once()
        self.progress = self.options['progress'] = UpdateProgress()
        self.open.side_effect = [Response()]
        self.assertEqual(self.resource(Mock(side_effect=TimeoutError('private'))), 1)
        self.assertEqual(self.progress.routes()['fallbacks'], [{'source': 'GithubTree', 'reason': 'timeout'}])
        cnb.assert_called_once()

    @patch('app.update_sources._cnb_archive')
    def test_no_github_pin_bypasses_all_mirrors(self, cnb):
        for fetch in (Mock(side_effect=TimeoutError()), lambda _: dict(TREE, truncated=True), lambda _: {}):
            self.open.reset_mock()
            self.open.return_value = Response()
            self.assertEqual(self.resource(fetch), 1)
            self.assertEqual(self.urls(), [sources.GITHUB_RESOURCE_ZIP])
        cnb.assert_not_called()

    def test_do_not_change_source_for_maintenance_or_disk_errors(self):
        self.options['blocked'] = lambda: True
        for run in (self.core, self.resource):
            with self.assertRaises(MaintenanceConflict):
                run()
        self.open.assert_not_called()
        self.options['blocked'] = lambda: False
        self.open.side_effect = PermissionError()
        with self.assertRaises(PermissionError):
            self.core()
        self.assertEqual(self.urls(), [self.cnb_url()])
        self.assertEqual(self.target.read_bytes(), b'keep')
