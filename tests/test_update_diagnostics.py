import asyncio
import base64
import hashlib
from io import BytesIO
import json
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import create_api_router
from app.events import EventBus
from app.models import UpdateConfig
from app.storage import ProfileStore
from app.update_checking import CNB_RESOURCE_VERSION, GITHUB_RESOURCE_CONTENT, GITHUB_RESOURCE_VERSION, UpdateChecker
from app.update_history import UpdateHistory
from app.update_helpers import GITHUB_CORE_MANIFESTS, GITHUB_RAW_FEEDS, install_resources
from app.update_progress import UpdateProgress
from app.update_transport import InvalidPackage, download, failure
from test_versions_update import make_service, resource_json, write_json


CORE = {'version': 'v6.23.5', 'details': {'body': 'sensitive-url', 'assets': []}}
RESOURCE = {'last_updated': '2026-12-28 12:00:25.000'}


def denied():
    return HTTPError('https://example.invalid/?cdk=sensitive-url', 403, 'sensitive-url', {}, None)


class Response(BytesIO):
    status = 200

    def __init__(self, data=b'test', size=4):
        super().__init__(data)
        self.headers = {'Content-Length': str(size)}


class Updates(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.core = self.root / 'core'
        write_json(self.core / 'resource/version.json', resource_json('Old', 'Old', '2026-12-09 11:41:06.000'))
        self.service = make_service(self.root, self.core)
        self.service._config.mirror_chyan_cdk = 'sensitive-url'
        self.service._fetch_json = Mock(side_effect=[CORE, RESOURCE])

    def api(self):
        app = FastAPI()
        app.include_router(create_api_router(ProfileStore(self.root / 'profiles'), self.service._runner,
                                             EventBus(), project_root=self.root, update_service=self.service))
        return self.enterContext(TestClient(app))

    def test_github_source_never_sends_stored_mirror_key(self):
        result = asyncio.run(self.service.check_updates())
        urls = [c.args[0] for c in self.service._fetch_json.call_args_list]
        self.assertEqual(urls[1], GITHUB_RESOURCE_VERSION)
        for k in ['core', 'resource']:
            self.assertTrue(result[k]['ok'] and result[k]['has_update'])
        self.assertNotIn('sensitive-url', str((urls, result, self.service.state)))
        self.assertNotIn('mirrorchyan', str(urls).lower())

    def test_fallback_checks_are_independent_and_cnb_does_not_trigger_installation(self):
        service = self.service
        service._config.update_channel = 'beta'
        service._config.auto_install_update_package = service._config.auto_download_update_package = True
        service._fetch_json.side_effect = [denied(), CORE, HTTPError('private', 429, '', {}, None), RESOURCE]
        service.update_core = Mock(side_effect=AssertionError)
        service.update_resource = Mock(side_effect=AssertionError)
        result = asyncio.run(service.check_and_auto_update('Official', reason='scheduled'))
        self.assertTrue(result['resource']['ok'] and result['resource']['has_update'])
        self.assertEqual(result['resource']['source'], 'CNB')
        self.assertEqual(result['core']['source'], 'MaaApi2')
        self.assertTrue(result['core']['has_update'])
        self.assertEqual([c.args[0] for c in service._fetch_json.call_args_list], [
            'https://api.maa.plus/MaaAssistantArknights/api/version/beta.json',
            'https://api2.maa.plus/MaaAssistantArknights/api/version/beta.json',
            GITHUB_RESOURCE_VERSION, CNB_RESOURCE_VERSION])
        self.assertNotIn('sensitive-url', str((result, service.state, service.history.snapshot())))
        service.update_core.assert_not_called()
        service.update_resource.assert_not_called()

    def test_resource_contents_fallback_and_force_github(self):
        payload = json.dumps(RESOURCE).encode()
        envelope = dict(path='resource/version.json', type='file', size=len(payload), encoding='base64',
                        content=base64.encodebytes(payload).decode(), download_url='https://private/')
        for force in (True, False):
            self.service._config.force_github_global_source = force
            fetch = self.service._fetch_json = Mock(side_effect=[
                CORE, denied(), *([] if force else [dict(last_updated='invalid')]), envelope])
            result = asyncio.run(self.service.check_updates())
            self.assertEqual(result['resource']['source'], 'GithubContents')
            self.assertEqual(result['resource']['latest'], RESOURCE['last_updated'])
            self.assertEqual([c.args[0] for c in fetch.call_args_list][1:],
                             [GITHUB_RESOURCE_VERSION, *([] if force else [CNB_RESOURCE_VERSION]), GITHUB_RESOURCE_CONTENT])
            self.assertNotIn('private', str(result))
        for corrupt in [dict(size=0), dict(type='symlink'), dict(path='other'), dict(content='---')]:
            self.service._fetch_json.side_effect = [CORE, denied(), {}, dict(envelope, **corrupt)]
            self.assertEqual(asyncio.run(self.service.check_updates())['resource']['http_status'], 403)

    def test_mirror_authorization_failure_never_resubmits_key_elsewhere(self):
        self.service._config.update_source = 'MirrorChyan'
        self.service._fetch_json.side_effect = denied()
        result = asyncio.run(self.service.check_updates())
        self.assertFalse(result['core']['ok'] or result['resource']['ok'])
        self.assertEqual(self.service._fetch_json.call_count, 2)
        for call in self.service._fetch_json.call_args_list:
            self.assertTrue(call.args[0].startswith('https://mirrorchyan.com/'))
        self.assertNotIn('sensitive-url', str(result))

    def test_backup_core_still_requires_github_asset_verification(self):
        with patch('app.update_service.fetch_core', side_effect=InvalidPackage) as pin:
            with self.assertRaises(InvalidPackage):
                self.service._fetch_core(dict(asset={}, source='MaaApi2'), self.root / 'pkg')
        pin.assert_called_once()
        self.assertFalse((self.root / 'pkg').exists())

    def test_channel_manifest_is_last_and_assets_still_require_upstream_verification(self):
        for channel in ('stable', 'beta', 'alpha'):
            with self.subTest(channel=channel), patch('platform.system', return_value='Linux'), \
                    patch('platform.machine', return_value='aarch64'):
                self.service._config.update_channel = channel
                asset = dict(name='MAA-v6.23.5-linux-aarch64.tar.gz', browser_download_url='https://example.invalid/')
                details = dict(CORE['details'], tag_name=CORE['version'], assets=[asset], draft=False, prerelease=False)
                fetch = Mock(side_effect=[denied(), {}, dict(CORE, details=details)])
                core = UpdateChecker(self.service._config, fetch).check_core('v6.23.4')
                self.assertEqual(core['source'], 'GithubManifest')
                self.assertEqual(core['asset'], asset)
                self.assertTrue(core['package_available'])
                self.assertEqual(fetch.call_args.args[0],
                                 'https://api.github.com/repos/MaaAssistantArknights/MaaRelease/contents/'
                                 f'MaaAssistantArknights/api/version/{channel}.json?ref=main')
                with patch.object(self.service, '_download_file', side_effect=AssertionError), self.assertRaises(InvalidPackage):
                    self.service._fetch_core(core, self.root / 'pkg')

    def test_invalid_manifest_preserves_first_error_and_resource_check(self):
        base = dict(CORE['details'], tag_name=CORE['version'], draft=False, prerelease=False)
        for corrupt in ({'draft': True}, {'draft': 0}, {'prerelease': True}, {'tag_name': 'v1.0.0'}, {'assets': {}}):
            self.service._fetch_json.side_effect = [denied(), {}, dict(CORE, details=dict(base, **corrupt)), RESOURCE]
            result = asyncio.run(self.service.check_updates())
            self.assertEqual(result['core']['http_status'], 403)
            self.assertTrue(result['resource']['ok'])
            self.assertNotIn('sensitive-url', str(result))

    @patch('platform.system', return_value='Linux')
    def test_no_linux_build_is_visible_and_does_not_fall_back_to_cli(self, _system):
        release = 'v6.24.1-alpha.1.d001.g88e654690e'
        details = dict(CORE['details'], tag_name=release, draft=False, prerelease=True,
                       assets=[dict(name=f'MAA-{release}-win-x64.zip', browser_download_url='https://example.invalid/')])
        service = self.service
        service._config.update_channel = 'alpha'
        service._config.auto_install_update_package = service._config.auto_download_update_package = True
        service._fetch_json.side_effect = [denied(), TimeoutError(), dict(version=release, details=details), RESOURCE]
        with patch.object(service, 'update_core', side_effect=AssertionError):
            result = asyncio.run(service.check_and_auto_update('Official', reason='scheduled'))
        self.assertTrue(result['core']['has_update'])
        self.assertIs(result['core']['package_available'], False)
        self.assertNotIn('sensitive-url', str(result))
        with patch('app.update_service._can_update_with_maa_cli', side_effect=AssertionError):
            self.assertEqual(service._update_core_sync('Official', result, True)['reason'], 'no_package')

    def test_only_fixed_manifest_paths_negotiate_raw_contents(self):
        with patch('urllib.request.build_opener') as builder:
            for url in [*GITHUB_RAW_FEEDS, GITHUB_RESOURCE_CONTENT, GITHUB_CORE_MANIFESTS['beta'] + '2']:
                builder.return_value.open.return_value = Response()
                self.service._download_file(url, self.root / 'check.json')
                call = builder.return_value.open.call_args
                self.assertEqual(call.args[0].get_header('Accept'),
                                 'application/vnd.github.raw+json' if url in GITHUB_RAW_FEEDS else None)
                if url in GITHUB_RAW_FEEDS:
                    self.assertEqual(call.kwargs['timeout'], 5)

    def test_remote_403_does_not_lose_core_result_or_trigger_an_install(self):
        self.service._fetch_json.side_effect = [CORE, denied(), denied(), denied()] * 2
        self.service._config.auto_install_update_package = self.service._config.auto_download_update_package = True
        self.service.update_core = Mock(side_effect=AssertionError)
        result = asyncio.run(self.service.check_and_auto_update('Official', reason='scheduled'))
        self.assertFalse(result['resource']['ok'])
        self.service.update_core.assert_not_called()
        api = self.api()
        check = api.post('/api/update/check', json={})
        self.assertEqual(check.status_code, 200)
        state = api.get('/api/update/state').json()
        self.assertEqual(state['core']['latest'], 'v6.23.5')
        self.assertTrue(state['core']['has_update'])
        self.assertEqual(state['resource']['http_status'], 403)
        self.assertIn('HTTP 403', state['resource']['message'])
        hist = api.get('/api/update/history')
        self.assertEqual(hist.headers['Cache-Control'], 'no-store')
        self.assertNotIn('sensitive-url', str([check.text, state, hist.text]))
        self.assertEqual(hist.json()['entries'][0]['status'], 'failed')
        self.assertEqual(hist.json(), UpdateHistory(self.root / 'data/runtime/update_history.json').snapshot())
        self.assertEqual(hist.json()['entries'][2]['trigger'], 'scheduled')

    def test_last_transfer_routes_are_independent_bounded_and_not_persisted(self):
        service = self.service
        def failed(*args):
            service._progress.fallback('private', 'http', 499)
            service._progress.fallback('GithubTree', 'http', 403)
            raise denied()
        with patch.object(service, '_update_resource_sync', side_effect=failed):
            asyncio.run(service.update_resource())
        api = self.api()
        routes = [{'source': 'GithubTree', 'reason': 'http', 'http_status': 403}]
        self.assertEqual(api.get('/api/update/state').json()['resource_action']['fallbacks'], routes)

        def installed(*args):
            service._progress.fallback('CNB', 'timeout')
            service._progress.fallback('CNB', 'private', True)
            service._progress.fallback('GHProxy', 'http', 555)
            return {'ok': True, 'message': 'done'}
        with patch.object(service, '_update_core_sync', side_effect=installed):
            asyncio.run(service.update_core())
        state = api.get('/api/update/state').json()
        self.assertNotIn('private', str(state))
        self.assertNotIn('sensitive-url', str(state))
        self.assertNotIn('progress', state['core_action'])
        self.assertEqual(state['core_action']['fallbacks'], [
            {'source': 'CNB', 'reason': 'unavailable'}, {'source': 'GHProxy', 'reason': 'http', 'http_status': 555}])
        self.assertEqual(state['resource_action']['fallbacks'], routes)
        self.assertNotIn('fallbacks', str(service.history.snapshot()))
        with patch.object(service, '_update_core_sync', return_value={'ok': True, 'message': 'done'}):
            asyncio.run(service.update_core())
        self.assertNotIn('fallbacks', service.state['core_action'])
        self.assertEqual(service.state['resource_action']['fallbacks'], routes)

    def test_manual_core_never_depends_on_resource_check(self):
        self.service._fetch_json.side_effect = [{'version': 'v6.9.5'}, denied(), denied(), denied()]
        result = asyncio.run(self.service.update_core())
        self.assertTrue(result['ok'])
        self.service._fetch_json.assert_called_once()
        failure = asyncio.run(self.service.update_core())
        self.assertFalse(failure['ok'])
        self.assertEqual(failure['http_status'], 403)
        self.assertEqual(failure['stage'], 'check')
        self.assertNotIn('sensitive-url', str(self.service.state))

    def test_broken_core_and_invalid_resource_do_not_look_current(self):
        self.service._fetch_json.side_effect = [
            TimeoutError(), denied(), denied(), RESOURCE,
            {}, {}, {}, {}, {}, {},
            denied(), TimeoutError(), denied(), RESOURCE]
        for reason, resource_ok in [('timeout', True), ('invalid_response', False), ('http', True)]:
            result = asyncio.run(self.service.check_updates())
            self.assertEqual(result['core']['reason'], reason)
            self.assertFalse(result['core']['ok'])
            self.assertEqual(result['resource']['ok'], resource_ok)
            self.assertEqual(result['resource']['has_update'], resource_ok)

    def test_no_signed_urls_or_notes_in_public_checks(self):
        self.service._config.update_source = 'MirrorChyan'
        self.service._fetch_json.side_effect = [dict(code=0, data=dict(version_name=value,
                  url='https://example.invalid/?secret=sensitive-url', release_note='sensitive-url'))
                  for value in ['v6.23.5', RESOURCE['last_updated']]]
        result = asyncio.run(self.service.check_updates())
        self.assertNotIn('sensitive-url', str((result, self.service.state, self.service.history.snapshot())))
        self.assertTrue(result['resource']['has_update'])
        self.assertTrue(result['core']['has_update'])

    def test_linux_core_requires_full_archive_even_when_appimage_listed_last(self):
        assets = [{'name': 'MAA-v6.23.5-linux-x86_64.' + ext} for ext in ('tar.gz', 'AppImage')]
        with patch('app.update_helpers.platform.system', return_value='Linux'), \
                patch('app.update_helpers.platform.machine', return_value='x86_64'):
            checked = UpdateChecker(UpdateConfig(), lambda _: {**CORE, 'details': {'assets': assets}}).check_core('v6.23.3')
        self.assertEqual(checked['asset'], assets[0])

    def test_no_linux_package_skips_automatic_core_install(self):
        self.service._config.auto_download_update_package = self.service._config.auto_install_update_package = True
        self.service.update_core = Mock(side_effect=AssertionError('no Linux package'))
        with patch('app.update_helpers.platform.system', return_value='Linux'):
            result = asyncio.run(self.service.check_and_auto_update('Official', reason='scheduled'))
        self.assertTrue(result['core']['has_update'])
        self.assertIs(result['core']['package_available'], False)
        self.assertNotIn('core_action', result)
        self.service.update_core.assert_not_called()

    def test_window_blocks_automatic_install_and_both_manual_actions_not_checks(self):
        asset = dict(name='MAA-v6.23.5-linux-x86_64.tar.gz', browser_download_url='https://example.invalid/pkg')
        self.service._fetch_json = Mock(side_effect=[dict(CORE, details={'assets': [asset]}), RESOURCE])
        self.enterContext(patch('app.update_helpers.platform.system', return_value='Linux'))
        self.enterContext(patch('app.update_helpers.platform.machine', return_value='x86_64'))
        self.service._window = lambda: {'blocked': True}
        self.service._config.auto_install_update_package = self.service._config.auto_download_update_package = True
        result = asyncio.run(self.service.check_and_auto_update('Official', reason='scheduled'))
        self.assertTrue(result['core']['has_update'])
        for item in (result['core_action'], self.service.start_resource_update(), self.service.start_core_update(),
                     self.service.start_core_update(rollback=True)):
            self.assertFalse(item['accepted'])
            self.assertEqual(item['reason'], 'conflict')
        self.assertEqual(self.service.history.snapshot()['entries'][0]['status'], 'blocked')

    def test_recheck_after_download_cancels_before_install(self):
        self.service._window = Mock(side_effect=[{'blocked': False}, {'blocked': True}])
        checked = dict(core=dict(has_update=True, latest='v6.23.5', asset=dict(
            name='MAA-v6.23.5-linux-x86_64.tar.gz', browser_download_url='https://example.invalid/pkg')))
        self.service._download_file = Mock(return_value=1)
        with patch('app.update_service.platform.system', return_value='Linux'), \
                patch('app.update_service.extract_archive'), patch('app.update_service.install_full_package') as install:
            result = asyncio.run(self.service.update_core(checked=checked))
        self.assertFalse(result['ok'])
        self.assertEqual(result['reason'], 'conflict')
        install.assert_not_called()
        self.assertFalse(self.service._runner.is_running())

    def test_proxy_denial_classified_without_url_or_retry(self):
        error = URLError(OSError('Tunnel connection failed: 403 sensitive-url'))
        with patch('urllib.request.build_opener') as builder:
            builder.return_value.open.side_effect = error
            with self.assertRaises(URLError):
                download('https://example.invalid/pkg', self.root / 'pkg.zip', 'http://127.0.0.1:8001')
            builder.return_value.open.assert_called_once()
        result = failure('resource', 'install', error)
        self.assertEqual((result['reason'], result['http_status'], result['stage']), ('policy', 403, 'download'))
        self.assertNotIn('sensitive-url', json.dumps(result))

    def test_progress_excludes_resumed_bytes_and_stops_reporting_speed_after_stall(self):
        with patch('app.update_progress.monotonic', return_value=0) as clock:
            progress = UpdateProgress()
            progress.stage('download', offset=4096, total=8192, attempt=2)
            clock.return_value = 2
            progress.received(6144)
            self.assertEqual(progress.snapshot()['speed'], 1024)
            clock.return_value = 14
            self.assertEqual(progress.snapshot()['speed'], 0)
            progress.stage('verify')
            self.assertIsNone(progress.snapshot()['total'])
            self.assertEqual(progress.snapshot()['elapsed'], 14)

    def test_stream_progress_reflects_real_reads_and_omits_unpublished_lengths(self):
        for length, key in [(4, 'core_action'), (None, 'resource_action')]:
            response = Response()
            if length is None:
                response.headers.clear()
            progress = self.service._progress = UpdateProgress(source='Github')
            action = {'state': 'running'}
            setattr(self.service, '_' + key, action)
            read = response.read1
            frames = []

            def capture(size):
                frames.append(self.service.state[key]['progress'])
                return read(min(2, size))

            response.read1 = capture
            with patch('urllib.request.build_opener') as builder:
                builder.return_value.open.return_value = response
                download('https://example.invalid/package', self.root / key, '', progress=progress)
            self.assertEqual([f['downloaded'] for f in frames], [0, 2, 4])
            self.assertTrue(all(f['stage'] == 'download' and f['total'] == length for f in frames))
            self.assertEqual(progress.snapshot()['stage'], 'verify')
            action['state'] = 'completed'
            self.assertNotIn('progress', self.service.state[key])

    def test_bounded_retry_atomic_cache_and_no_replay_of_signed_request(self):
        target = self.root / 'package.zip'
        target.write_bytes(b'old')
        with patch('urllib.request.build_opener') as builder:
            opener = builder.return_value.open
            opener.side_effect = [Response(b'cut'), Response(b'cut')]
            with self.assertRaises(Exception) as failure_case:
                download('https://example.invalid/package', target, '')
            self.assertEqual(failure_case.exception.attempts, 2)
            self.assertEqual(target.read_bytes(), b'old')
            opener.side_effect = [TimeoutError(), Response()]
            with self.assertRaises(TimeoutError):
                download('https://example.invalid/package?k=signed', target, '')
            self.assertEqual(opener.call_count, 3)
            opener.side_effect = [TimeoutError(), Response()]
            self.assertEqual(download('https://example.invalid/package', target, ''), 2)
            self.assertEqual(target.read_bytes(), b'test')
            self.assertFalse(list(self.root.glob('*.part')))

    def test_unreadable_local_version_is_not_http_500(self):
        with patch('app.update_service.get_maa_version_info', side_effect=PermissionError('sensitive-url')):
            response = self.api().post('/api/update/check', json={})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('sensitive-url', response.text)
        self.assertTrue(all(response.json()[k]['reason'] == 'unavailable' for k in ('resource', 'core')))

    def test_cache_not_replaced_without_matching_github_asset_and_digest(self):
        name = 'MAA-v6.23.5-linux-x86_64.tar.gz'
        url = 'https://github.com/MaaAssistantArknights/MaaAssistantArknights/releases/download/v6.23.5/' + name
        asset = dict(name=name, browser_download_url=url, size=4)
        result = dict(asset=asset, source='MaaApi', latest='v6.23.5')
        target = self.root / name
        target.write_bytes(b'keep')
        self.service._config.force_github_global_source = True
        row = dict(**asset, id=1234, digest='sha256:' + hashlib.sha256(b'test').hexdigest(), state='uploaded')
        self.service._fetch_json.side_effect = None
        with patch('urllib.request.build_opener') as builder:
            for assets in ([row, row], [{**row, 'size': 3}], [{**row, 'digest': ''}], [{**row, 'state': 'new'}]):
                self.service._fetch_json.return_value = dict(tag_name='v6.23.5', draft=False, assets=assets)
                with self.assertRaises(InvalidPackage):
                    self.service._fetch_core(result, target)
            builder.assert_not_called()
            self.service._fetch_json.return_value = dict(tag_name='v6.23.5', draft=False, assets=[row])
            builder.return_value.open.side_effect = [Response(b'nope'), Response(b'bigger', 6), Response()]
            for _ in range(2):
                with self.assertRaises(InvalidPackage):
                    self.service._fetch_core(result, target)
                self.assertEqual(target.read_bytes(), b'keep')
            self.assertEqual(self.service._fetch_core(result, target), 1)
            self.assertEqual(target.read_bytes(), b'test')
            request = builder.return_value.open.call_args.args[0]
            self.assertEqual(request.full_url, 'https://api.github.com/repos/MaaAssistantArknights/MaaAssistantArknights/releases/assets/1234')
            self.assertEqual(request.get_header('Accept'), 'application/octet-stream')

    def test_public_state_and_events_do_not_expose_paths_or_command_output(self):
        private = 'sensitive-url'
        self.service._core_action = dict(package=private, output=private, core_dir=private, command=[private])
        self.service._resource_action = dict(stage_activity=dict(ok=True, path=private, source=private))
        self.assertNotIn(private, repr(self.service.state))
        self.assertTrue(self.service.state['core_action']['downloaded'])
        self.assertEqual(self.service.state['resource_action']['stage_activity'], {'ok': True})
        with patch.dict('os.environ', MAA_UPDATE_PROXY='http://sensitive-url:80'):
            self.assertTrue(self.service.state['host_proxy'])
            self.assertNotIn(private, repr(self.service.state))

    def test_failed_or_late_resource_overlay_does_not_publish_version_or_remove_local_plan(self):
        source = self.root / 'overlay'
        write_json(source / 'version.json', RESOURCE)
        live = self.core / 'resource'
        plan = Path('custom_infrast/demo.json')
        write_json(source / plan, {'local': False})
        write_json(live / plan, {'local': True})
        old = (live / 'version.json').read_bytes()
        with patch('app.update_helpers.merge_dir', side_effect=OSError), self.assertRaises(OSError):
            install_resources(source, self.core, lambda: True)
        self.assertFalse(install_resources(source, self.core, lambda: False))
        self.assertEqual((live / 'version.json').read_bytes(), old)
        self.assertTrue(install_resources(source, self.core, lambda: True))
        self.assertEqual(json.loads((live / 'version.json').read_bytes()), RESOURCE)
        self.assertEqual(json.loads((live / plan).read_bytes()), {'local': True})
        self.assertFalse(list(self.core.glob('.*-*')))

    def test_only_pinned_core_can_resume_or_reuse_verified_cache(self):
        target = self.root / 'core.tar.gz'
        digest = hashlib.sha256(b'test').hexdigest()
        def get():
            return download('https://example.invalid/archive', target, '', size=4, sha256=digest)
        with patch('urllib.request.build_opener') as builder:
            opener = builder.return_value.open
            tail = Response(b'st', 2)
            tail.status = 206
            tail.headers['Content-Range'] = 'bytes 2-3/4'
            opener.side_effect = [Response(b'te'), TimeoutError(), tail]
            with self.assertRaises(TimeoutError):
                get()
            self.assertFalse(target.exists())
            self.assertEqual(get(), 1)
            self.assertEqual(opener.call_args.args[0].get_header('Range'), 'bytes=2-')
            self.assertEqual(target.read_bytes(), b'test')
            self.assertEqual(get(), 0)
            self.assertEqual(opener.call_count, 3)
            target.write_bytes(b'evil')
            bad = Response(b'st', 2)
            bad.status = 206
            bad.headers['Content-Range'] = 'bytes 1-2/4'
            opener.side_effect = [Response(b'te'), bad]
            with self.assertRaises(InvalidPackage):
                get()
            self.assertFalse(list(self.root.glob('*.partial')))
            self.assertEqual(target.read_bytes(), b'evil')
