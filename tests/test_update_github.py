import hashlib
import os
from pathlib import Path
import stat
import tempfile
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError

from app.update_github import CORE_REPO, GITHUB_RESOURCE_CONTENT, RESOURCE_TREE, _identity
from app.update_helpers import GITHUB_CORE_MANIFESTS
from app.update_transport import _TLSRedirect
from test_update_diagnostics import Response
from test_versions_update import make_service


class GitHubUpdateAccessTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / 'private-file'
        self.value = 'github_pat_' + 'example_' * 5
        self.write(self.value + '\n')
        self.enterContext(patch.dict(os.environ, MAA_WEB_UPDATE_GITHUB_TOKEN_FILE=str(self.path),
                                     GH_TOKEN='other', GITHUB_TOKEN='other'))
        self.service = make_service(self.root, self.root / 'core')
        self.seen = []
        self.open = self.enterContext(patch('urllib.request.build_opener')).return_value.open
        self.open.side_effect = self.receive

    def write(self, value):
        new = self.root / 'replacement'
        new.write_bytes(value.encode())
        new.chmod(0o600)
        new.replace(self.path)

    def receive(self, request, **_):
        self.seen.append((request.full_url, request.get_header('Authorization')))
        self.assertNotIn('Authorization', request.headers)
        return Response()

    def get(self, url):
        self.service._download_file(url, self.root / 'result.json')

    def test_allowlist_is_exact_and_state_only_exposes_status(self):
        prefix = f'https://api.github.com/repos/{CORE_REPO}/releases/'
        with patch('app.update_github._read', side_effect=AssertionError):
            self.assertEqual(self.service.state['github_access'], 'configured')
            for url in ('https://api.maa.plus/version', 'https://api2.maa.plus/', 'https://mirrorchyan.com/',
                        'https://gh-proxy.com/' + RESOURCE_TREE, 'https://cnb.cool/',
                        'https://api.github.com/repos/Opusfolio/MAA-WEB-CONTROL/releases',
                        RESOURCE_TREE + '?ref=main', RESOURCE_TREE.replace('github.com', 'github.com.example'),
                        prefix + 'tags/v1.2.3/extra', prefix + 'assets/0', prefix + 'assets/432?x=1'):
                self.get(url)
                self.assertEqual(self.seen[-1], (url, None))
        for url in [GITHUB_RESOURCE_CONTENT, RESOURCE_TREE, *GITHUB_CORE_MANIFESTS.values(),
                    prefix + 'tags/v6.24.1-alpha.1.d001.g88e654690e']:
            self.get(url)
            self.assertEqual(self.seen[-1], (url, 'Bearer ' + self.value))
        self.assertEqual(self.service.state['github_access'], 'accepted')
        for secret in (self.value, self.path.name):
            self.assertNotIn(secret, str(self.service.state))
            self.assertNotIn(secret, self.service.config.model_dump_json())

    def test_core_asset_pin_survives_auth_and_redirects_never_receive_token(self):
        asset = dict(name='MAA-v6.24.0-linux-x86_64.tar.gz', size=4)
        asset['browser_download_url'] = f'https://github.com/{CORE_REPO}/releases/download/v6.24.0/' + asset['name']
        row = dict(asset, id=123, state='uploaded', digest='sha256:' + hashlib.sha256(b'test').hexdigest())
        self.service._config.force_github_global_source = True

        def redirect(request, **kwargs):
            self.assertEqual(request.get_header('Accept'), 'application/octet-stream')
            for host in ('api.github.com', 'release-assets.githubusercontent.com'):
                other = _TLSRedirect().redirect_request(request, None, 302, '', {}, f'https://{host}/file')
                self.assertFalse(other.has_header('Authorization'))
            return self.receive(request, **kwargs)

        self.open.side_effect = redirect
        target = self.root / 'package'
        with patch.object(self.service, '_fetch_json', return_value=dict(tag_name='v6.24.0', draft=False, assets=[row])):
            self.service._fetch_core(dict(latest='v6.24.0', source='GithubManifest', asset=asset), target)
        self.assertEqual(target.read_bytes(), b'test')
        self.assertEqual(self.seen, [(f'https://api.github.com/repos/{CORE_REPO}/releases/assets/123', 'Bearer ' + self.value)])

    def test_rejection_falls_back_only_once_and_rotation_is_picked_up(self):
        def reject(request, **kwargs):
            response = self.receive(request, **kwargs)
            if request.has_header('Authorization'):
                raise HTTPError(request.full_url, 401, 'invalid', {}, response)
            return response
        self.open.side_effect = reject
        self.get(RESOURCE_TREE)
        self.get(RESOURCE_TREE)
        self.assertEqual(self.seen, [(RESOURCE_TREE, 'Bearer ' + self.value), (RESOURCE_TREE, None), (RESOURCE_TREE, None)])
        self.assertEqual(self.service.state['github_access'], 'rejected')
        self.write('ghp_' + 'x' * 36)
        self.assertEqual(self.service.state['github_access'], 'configured')
        self.open.side_effect = self.receive
        self.get(RESOURCE_TREE)
        self.assertEqual(self.seen[-1][1], 'Bearer ghp_' + 'x' * 36)

    def test_no_replay_on_rate_limit_redirect_or_server_wait(self):
        for status, url in [(403, RESOURCE_TREE), (429, RESOURCE_TREE), (401, 'https://api.github.com/other'),
                            (401, RESOURCE_TREE)]:
            self.open.reset_mock()
            self.open.side_effect = HTTPError(url, status, 'error', {'Retry-After': '30'}, None)
            with self.assertRaises(HTTPError):
                self.get(RESOURCE_TREE)
            self.open.assert_called_once()
            self.assertFalse(self.open.call_args.args[0].has_header('Authorization'))
            if status in (403, 429):
                self.assertEqual(self.service.state['github_access'], 'limited')

    def test_invalid_files_and_unrelated_environment_tokens_do_not_authenticate(self):
        for value in ('', 'not-a-token', self.value + '\r\nInjected: header', self.value * 6):
            self.write(value)
            self.get(RESOURCE_TREE)
            self.assertIsNone(self.seen[-1][1])
            self.assertEqual(self.service.state['github_access'], 'unavailable')
        for path in ['private-file', str(self.root), str(self.root / 'missing'), '']:
            os.environ['MAA_WEB_UPDATE_GITHUB_TOKEN_FILE'] = path
            self.get(RESOURCE_TREE)
            self.assertIsNone(self.seen[-1][1])
            self.assertEqual(self.service.state.get('github_access'), 'unavailable' if path else None)

    def test_permission_and_symlink_checks_even_on_non_posix_test_hosts(self):
        for mode in (stat.S_IFLNK | 0o600, stat.S_IFREG | 0o640, stat.S_IFREG | 0o604):
            info = os.stat_result((mode, 0, 0, 1, 0, 0, 40, 0, 0, 0))
            with patch('app.update_github.os.name', 'posix'), self.assertRaises(ValueError):
                _identity(info)
