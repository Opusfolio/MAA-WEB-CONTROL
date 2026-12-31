"""Synthetic GitHub metadata, HTTP responses and in-memory Web archives only."""
from datetime import datetime
import http.client
from io import BytesIO
import json
import os
import ssl
import traceback
import unittest
from unittest.mock import patch

from app import web_package
from app.web_mirror import MirrorMismatch, MirrorUnavailable, download_mirror
from app.update_progress import UpdateProgress
from app.web_assets import DOWNLOAD_TIMEOUT, download_release
from app.web_releases import ReleaseError, ReleaseLimited, ReleaseProxyError, WebReleaseChecks, release_snapshot
from app.web_snapshot import digest
from test_web_build import DEV, TAG, VERSION, fixture
from test_web_releases import NOW, Page, release


REPO = 'Opusfolio/MAA-WEB-CONTROL'
NAME = f'MAA-WEB-CONTROL-{TAG[1:]}.zip'
API = f'/repos/{REPO}/releases/assets/123'
ZIP = web_package.encode(fixture(TAG), TAG[1:])
ASSET = dict(id=123, size=len(ZIP), sha256=digest(ZIP))
UPLOAD = dict(id=123, size=len(ZIP), digest='sha256:' + digest(ZIP), state='uploaded', name=NAME,
              url='https://api.github.com' + API, uploader={'login': 'private'},
              browser_download_url=f'https://github.com/{REPO}/releases/download/{TAG}/{NAME}')
OBJECT = '/987/11111111-2222-3333-4444-555555555555?sig=private%2Fsignature&spr=https'
LOCATION = 'https://release-assets.githubusercontent.com/github-production-release-asset' + OBJECT


def binary(raw=ZIP, **headers):
    return Page(raw, **{'Content-Type': 'application/octet-stream', **headers})


class CNBMirror(unittest.TestCase):
    def test_tag_is_fixed_to_mirror_and_git_has_no_ambient_credentials(self):
        calls = []
        def capture(args, **kwargs):
            calls.append((args, kwargs['env'].copy(), kwargs['cwd']))
            self.assertTrue(0 < kwargs['timeout'] <= 90)
            return b'ab' * 20 if 'rev-parse' in args else b''

        with patch.dict(os.environ, GIT_CONFIG_COUNT='8', GIT_ASKPASS='private', HTTPS_PROXY='private',
                        MAA_WEB_ACCESS_TOKEN='private', MAA_WEB_UPDATE_PROXY='http://127.0.0.1:12345'), \
                patch('app.update_git.shutil.which', return_value='git'), \
                patch('app.update_git.subprocess.check_output', side_effect=capture), \
                patch('app.web_build._export', return_value=fixture(TAG)) as export:
            self.assertEqual(download_mirror(TAG, ASSET), ZIP)
        self.assertEqual(export.call_args.args, ('ab' * 20, TAG))
        self.assertEqual(len(calls), 3)
        args, env, folder = calls[1]
        self.assertEqual(args[-2:], ['https://cnb.cool/opusfolio-maa/MAA-WEB-CONTROL.git',
                                     f'refs/tags/{TAG}:refs/tags/{TAG}'])
        for arg in ('--depth=1', '--no-tags', '--no-recurse-submodules', 'http.followRedirects=false',
                    'credential.helper='):
            self.assertIn(arg, args)
        self.assertEqual(env['https_proxy'], 'http://127.0.0.1:12345')
        self.assertFalse(os.path.lexists(folder))
        self.assertEqual([e['GIT_ALLOW_PROTOCOL'] for _, e, _ in calls], ['', 'https', ''])
        self.assertEqual(env['GIT_TERMINAL_PROMPT'], '0')
        self.assertFalse({'GIT_ASKPASS','GIT_CONFIG_COUNT','MAA_WEB_ACCESS_TOKEN','HTTPS_PROXY'} & env.keys())

    def test_github_is_the_only_pin_and_invalid_input_does_not_spawn_git(self):
        with patch('app.web_mirror._from_tag', return_value=ZIP) as fetch:
            for tag, asset in [('--upload-pack=bad', ASSET), (TAG, dict(ASSET, url='file:///tmp')),
                               (TAG, dict(ASSET, size=0)), ('master', ASSET), (DEV, ASSET)]:
                with self.assertRaises(MirrorMismatch):
                    download_mirror(tag, asset)
            fetch.assert_not_called()
            for tag, asset in [(TAG, dict(ASSET, size=len(ZIP)+1)), (TAG, dict(ASSET, sha256='a'*64)),
                               ('v0.4.0', ASSET)]:
                with self.assertRaises(MirrorMismatch):
                    download_mirror(tag, asset)

    def test_missing_git_and_bad_proxy_do_not_start_subprocesses(self):
        with patch('app.update_git.subprocess.check_output') as run, patch('app.update_git.shutil.which', return_value=None):
            with patch.dict(os.environ, MAA_WEB_UPDATE_PROXY=''), self.assertRaises(MirrorUnavailable):
                download_mirror(TAG, ASSET)
            with patch.dict(os.environ, MAA_WEB_UPDATE_PROXY='http://not-local.invalid'), self.assertRaises(ReleaseProxyError):
                download_mirror(TAG, ASSET)
            run.assert_not_called()


class WebAssets(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {'MAA_WEB_UPDATE_PROXY': ''}))
        self.connect = self.enterContext(patch('http.client.HTTPSConnection'))
        self.connection = self.connect.return_value
        self.responses = self.connection.getresponse

    def assert_failure(self, error, stage, category, attempts, status=None, *, asset=ASSET):
        with self.assertRaises(error) as caught:
            download_release(TAG, asset)
        exc = caught.exception
        self.assertIs(type(exc), error)
        self.assertEqual(vars(exc), dict(stage=stage, category=category, attempts=attempts, status=status))
        self.assertFalse(exc.args)
        self.assertIsNone(exc.__context__)
        self.assertNotIn('private', ''.join(traceback.format_exception(exc)))

    def test_only_github_digest_and_public_projection_survive_the_feed(self):
        uploads = [dict(name=NAME + '.sha256', id=456, digest='sha256:' + 'a' * 64), UPLOAD]
        self.responses.return_value = Page([release(TAG, assets=uploads)])
        with patch('app.web_releases.datetime', wraps=datetime) as clock:
            clock.now.return_value = NOW
            result = WebReleaseChecks().check()
        self.assertEqual(result['preview']['asset'], ASSET)
        self.assertIsNone(result['stable'])
        self.assertNotIn('private', json.dumps(result))
        self.assertNotIn('https:', json.dumps(result))
        self.assertEqual(self.connection.sock.settimeout.call_args.args, (5.0,))

    def test_missing_ambiguous_or_malformed_uploads_only_disable_the_asset(self):
        expected = release_snapshot([release(TAG, assets=[])], '0.3.0', NOW)['preview']
        self.assertEqual(expected['notes'], '更新一\n更新二')
        self.assertNotIn('asset', expected)
        bad = [None, {}, [], [None], [UPLOAD, []], [UPLOAD, UPLOAD], [UPLOAD, dict(UPLOAD, id=234, state='starter')],
               [UPLOAD, dict(UPLOAD, name=NAME.lower(), id=456)], [UPLOAD, dict(name='checks.json', id=123)],
               [UPLOAD, dict(name='checks.json', id=123.0)], [UPLOAD, dict(UPLOAD, name='other.zip', id=456)],
               [dict(UPLOAD, digest=None, sha256=digest(ZIP)), dict(UPLOAD, name=NAME + '.sha256', id=456)]]
        for key, values in {
            'name': [None, [], NAME.lower(), NAME + '.sha256', NAME.replace(TAG[1:], TAG), 'archive.zip'],
            'state': [True, 'starter', 'Uploaded'], 'id': [True, 0, -1, 2**53, '123', 123.0, {}],
            'size': [False, 0, -1, web_package.MAX_PACKAGE + 1, '1', 1.0, None],
            'digest': [None, {}, 'sha256:' + 'A' * 64, 'sha256:' + 'a' * 63, 'sha256:' + digest(ZIP) + '\n',
                       digest(ZIP), 'sha1:' + digest(ZIP)],
            'url': ['https://private.invalid' + API, UPLOAD['url'] + '4', UPLOAD['url'] + '?secret'],
            'browser_download_url': [None, 'https://private.invalid', UPLOAD['browser_download_url'] + '?secret',
                                     UPLOAD['browser_download_url'].replace('Opusfolio', 'other'),
                                     UPLOAD['browser_download_url'].replace(TAG, 'v0.3.0')],
        }.items():
            bad.extend([[{**UPLOAD, key: value}] for value in values])
        for uploads in bad:
            with self.subTest(uploads=uploads):
                self.assertEqual(release_snapshot([release(TAG, assets=uploads)], '0.3.0', NOW)['preview'], expected)
        older = release('v0.3.0', assets=[dict(name='other', id=123)])
        result = release_snapshot([older, release(TAG, assets=[UPLOAD])], '0.3.0', NOW)
        self.assertEqual(result['preview'], expected)  # IDs cannot alias another release.
        self.connect.assert_not_called()

    def test_bad_input_cannot_choose_a_url_or_start_a_download(self):
        for tag in (None, TAG[1:], TAG + '/other', TAG + '\r\n', DEV, 'latest'):
            with self.assertRaises(ReleaseError):
                download_release(tag, ASSET)
        for asset in (None, [], {}, UPLOAD, dict(ASSET, url=LOCATION), dict(ASSET, id=True), dict(ASSET, id='1/other'),
                      dict(ASSET, size=web_package.MAX_PACKAGE + 1), dict(ASSET, sha256='A' * 64)):
            self.assert_failure(ReleaseError, 'input', 'invalid', 0, asset=asset)
        self.connect.assert_not_called()

    def test_invalid_administrator_proxy_never_connects_or_falls_back(self):
        prefix = 'http://127.0.0.1:'
        bad = [' ', '127.0.0.1:80', 'http://localhost:80', 'http://[::1]:80', 'http://127.0.0.2:80',
               'http://127.1:80', 'http://private@127.0.0.1:80', 'http://127.0.0.1:80@private.invalid',
               'https://127.0.0.1:80', 'socks5://127.0.0.1:80', 'http://127.0.0.1', ' ' + prefix + '80']
        bad += [prefix + suffix for suffix in ('', '0', '01', '-1', '65536', '123456', '８０', '80/', '80/path',
                                              '80?private', '80#private', '80 ', '80\n', '80\r\nX-Test: private')]
        for value in bad:
            with self.subTest(value=value), patch.dict(os.environ, {'MAA_WEB_UPDATE_PROXY': value}):
                with self.assertRaises(ReleaseProxyError) as caught:
                    WebReleaseChecks().check()
                self.assertFalse(caught.exception.args)
                self.assert_failure(ReleaseError, 'api', 'proxy', 1)
        self.connect.assert_not_called()

    def test_web_asset_progress_uses_pinned_size_until_verification(self):
        progress = UpdateProgress()
        page = binary()
        frames = []
        read = page.read1

        def capture(limit):
            frames.append(progress.snapshot())
            return read(limit)

        page.read1 = capture
        self.responses.return_value = page
        self.assertEqual(download_release(TAG, ASSET, progress=progress), ZIP)
        self.assertEqual(frames[-1]['downloaded'], len(ZIP))
        self.assertEqual(frames[-1]['total'], ASSET['size'])
        self.assertEqual(frames[-1]['source'], 'Github')
        self.assertEqual(progress.snapshot()['stage'], 'verify')

    def test_proxy_uses_only_public_release_url_and_pinned_sha(self):
        from app.web_assets import download_proxy
        from time import monotonic
        progress = UpdateProgress()
        self.responses.return_value = binary()
        self.assertEqual(download_proxy(TAG, ASSET, deadline=monotonic()+30, progress=progress), ZIP)
        self.assertEqual(self.connect.call_args.args, ('gh-proxy.com',))
        method, target = self.connection.request.call_args.args
        self.assertEqual((method, target), ('GET', '/' + UPLOAD['browser_download_url']))
        self.assertEqual(progress.snapshot()['source'], 'GHProxy')
        for response in [binary(b'x' * len(ZIP)), Page(status=302, Location=LOCATION)]:
            self.connect.reset_mock()
            self.responses.return_value = response
            with self.assertRaises(ReleaseError):
                download_proxy(TAG, ASSET, deadline=monotonic()+30)
            self.connect.assert_called_once()

    def test_direct_response_and_one_signed_redirect_never_forward_credentials(self):
        locations = [None, LOCATION, 'https://objects.githubusercontent.com/github-production-release-asset-2e65be' + OBJECT]
        for location in locations:
            self.connect.reset_mock()
            pages = [Page(status=302, Location=location, **{'Set-Cookie': 'secret'})] if location else []
            pages.append(binary(**{'Content-Length': str(len(ZIP))}))
            self.responses.side_effect = pages
            with patch.dict(os.environ, {'HTTPS_PROXY': 'secret', 'MAA_UPDATE_PROXY': 'secret',
                                         'GITHUB_TOKEN': 'secret', 'MAA_WEB_ACCESS_TOKEN': 'secret'}):
                os.environ.pop('MAA_WEB_UPDATE_PROXY', None)
                raw = download_release(TAG, ASSET)
            self.connection.set_tunnel.assert_not_called()
            self.assertIs(type(raw), bytes)
            self.assertEqual(raw, ZIP)
            self.assertTrue(all(page.closed for page in pages))
            self.assertEqual(self.connection.close.call_count, len(pages))
            self.assertEqual(self.connect.call_count, len(pages))
            for i, request in enumerate(self.connection.request.call_args_list):
                conn = self.connect.call_args_list[i]
                self.assertEqual(conn.args, (location.split('/')[2] if i else 'api.github.com',))
                self.assertLessEqual(conn.kwargs['timeout'], 5)
                self.assertEqual(request.args, ('GET', '/' + location.split('/', 3)[3] if i else API))
                headers = {'User-Agent': 'MAA-WEB-CONTROL', 'Accept': 'application/octet-stream', 'Accept-Encoding': 'identity'}
                if not i:
                    headers['X-GitHub-Api-Version'] = '2022-11-28'
                self.assertEqual(request.kwargs, {'headers': headers})

    def test_no_other_authority_path_scheme_credentials_or_second_redirect(self):
        host = 'release-assets.githubusercontent.com'
        bad = [None, '', LOCATION[6:], LOCATION.replace('https:', 'http:'), '?' + LOCATION,
               LOCATION.replace('github-production-release-asset', 'unrelated'), LOCATION.replace('/987/', '/987/../'),
               LOCATION.replace('/987/', '/%2f/'), LOCATION.split('?')[0], LOCATION + '#private',
               LOCATION + '\r\nX-Secret: private', LOCATION + ', ' + LOCATION, LOCATION + 'x' * 8192]
        bad.extend(LOCATION.replace(host, other) for other in ('127.0.0.1', 'api.github.com', host + '.other.invalid',
                   'private@' + host, host + '@private.invalid', host + ':8080', host + '\\', 'objects.githubusercontent.com'))
        for location in bad:
            with self.subTest(location=location):
                self.connect.reset_mock()
                self.responses.side_effect = [Page(status=302, Location=location), binary()]
                self.assert_failure(ReleaseError, 'redirect', 'invalid', 1)
                self.assertEqual(self.connect.call_count, 1)
        self.connect.reset_mock()
        self.responses.side_effect = [Page(status=302, Location=LOCATION), Page(status=302, Location=LOCATION), binary()]
        self.assert_failure(ReleaseError, 'redirect', 'invalid', 1, 302)
        self.assertEqual(self.connect.call_count, 2)

    def test_untrusted_framing_short_and_long_bodies_stop_before_zip_validation(self):
        size = str(len(ZIP))
        bad = [binary(ZIP[:-1]), binary(ZIP + b'!'), binary(ZIP[:-1], **{'Content-Length': size}),
               Page(status=206), Page(status=404), Page(status=501), Page(status=301, Location=LOCATION),
               binary(**{'Content-Type': 'text/html'}), binary(**{'Content-Encoding': 'gzip'}),
               binary(**{'Content-Range': 'bytes 0-1/2'}), binary(**{'Transfer-Encoding': 'gzip'}),
               binary(**{'Content-Length': size, 'Transfer-Encoding': 'chunked'})]
        bad.extend(binary(**{'Content-Length': length}) for length in ('1', size + '0', '-1', size + ', ' + size))
        with patch.object(web_package, 'decode') as decode:
            for page in bad:
                self.connect.reset_mock()
                self.responses.return_value = page
                with self.assertRaises(ReleaseError):
                    download_release(TAG, ASSET)
                self.assertTrue(page.closed)
                self.assertEqual(self.connect.call_count, 1)
            decode.assert_not_called()

    def test_real_chunked_response_honors_exact_asset_size(self):
        class Wire:
            chunks = b'%X\r\n' % len(ZIP) + ZIP + b'\r\n0\r\n\r\n'

            def makefile(self, *args):
                return BytesIO(b'HTTP/1.1 200 OK\r\nContent-Type: application/zip\r\nTransfer-Encoding: chunked\r\n\r\n'
                               + self.chunks)
        response = http.client.HTTPResponse(Wire())
        response.begin()
        self.responses.return_value = response
        self.assertEqual(download_release(TAG, ASSET), ZIP)
        self.connect.reset_mock()
        Wire.chunks = b'invalid\r\n'
        malformed = http.client.HTTPResponse(Wire())
        malformed.begin()
        self.responses.side_effect = [malformed, binary()]
        self.assert_failure(ReleaseError, 'api', 'response', 1)
        self.assertEqual(self.connect.call_count, 1)

    def test_pinned_digest_precedes_parsing_and_rehashed_wrong_archives_are_still_rejected(self):
        self.responses.return_value = binary()
        with patch('zipfile.ZipFile') as parser:
            self.assert_failure(ReleaseError, 'verify', 'verify', 1, asset=dict(ASSET, sha256='a' * 64))
            parser.assert_not_called()
            self.assertEqual(self.connect.call_count, 1)
        for raw in (web_package.encode(fixture(DEV), VERSION), web_package.encode(fixture('v0.4.0'), '0.4.0'),
                    ZIP + b'extra', b'private: not a ZIP'):
            self.connect.reset_mock()
            self.responses.return_value = binary(raw)
            asset = dict(ASSET, size=len(raw), sha256=digest(raw))
            self.assert_failure(ReleaseError, 'verify', 'verify', 1, asset=asset)
            self.assertEqual(self.connect.call_count, 1)

    def test_slow_progress_can_span_more_than_a_minute_with_bounded_idle_reads(self):
        response = binary()
        self.responses.return_value = response
        read = response.read1
        with patch('app.web_releases.monotonic', return_value=0) as clock:
            def progress(limit):
                clock.return_value += 20
                return read(min(limit, len(ZIP) // 4))
            with patch.object(response, 'read1', progress):
                self.assertEqual(download_release(TAG, ASSET), ZIP)
            self.assertGreater(clock.return_value, 60)
            self.assertLess(clock.return_value, DOWNLOAD_TIMEOUT)
        self.assertEqual(self.connect.call_count, 1)
        self.assertEqual(self.connect.call_args.kwargs['timeout'], 5)
        timeouts = self.connection.sock.settimeout.call_args_list
        self.assertGreater(len(timeouts), 4)
        self.assertTrue(all(call.args == (30.0,) for call in timeouts))

    def test_shared_deadline_covers_redirect_body_and_decode(self):
        with patch('app.web_releases.monotonic', return_value=0) as clock:
            def receive():
                clock.return_value += DOWNLOAD_TIMEOUT - 1
                return Page(status=302, Location=LOCATION) if clock.return_value < DOWNLOAD_TIMEOUT else binary()
            self.responses.side_effect = receive
            self.assert_failure(TimeoutError, 'cdn', 'deadline', 1)
            self.assertEqual(self.connect.call_args.kwargs['timeout'], 1)
            self.assertEqual(self.connection.close.call_count, 2)

            def slow_read(limit):
                clock.return_value += DOWNLOAD_TIMEOUT
                return ZIP[:1]
            page = binary()
            self.responses.side_effect = [page]
            with patch.object(page, 'read1', slow_read):
                self.assert_failure(TimeoutError, 'api', 'deadline', 1)
            self.assertEqual(self.connect.call_count, 3)

            self.responses.side_effect = [binary()]
            def slow_decode(*args):
                clock.return_value += DOWNLOAD_TIMEOUT + 1
                return {'kind': 'release', 'web_version': TAG[1:]}, {}
            with patch.object(web_package, 'decode', slow_decode):
                self.assert_failure(TimeoutError, 'verify', 'deadline', 1)

    def test_retry_discards_partial_bytes_and_reacquires_signed_url(self):
        refreshed = LOCATION.replace('private', 'fresh')
        partial = binary()
        pages = [Page(status=302, Location=LOCATION), partial, Page(status=302, Location=refreshed), binary()]
        self.responses.side_effect = pages
        with patch.object(partial, 'read1', side_effect=[ZIP[:10], TimeoutError('private')]):
            self.assertEqual(download_release(TAG, ASSET), ZIP)
        self.assertEqual([call.args[1] for call in self.connection.request.call_args_list],
                         [API, '/' + LOCATION.split('/', 3)[3], API, '/' + refreshed.split('/', 3)[3]])
        self.assertEqual(self.connection.close.call_count, 4)
        self.assertTrue(all(page.closed for page in pages))

    def test_retry_uses_only_remaining_budget_for_connect_headers_and_body(self):
        with patch('app.web_releases.monotonic', return_value=0) as clock:
            def receive():
                if not clock.return_value:
                    clock.return_value = DOWNLOAD_TIMEOUT - 2
                    raise TimeoutError('private')
                clock.return_value += 1
                return binary()
            self.responses.side_effect = receive
            self.assertEqual(download_release(TAG, ASSET), ZIP)
            self.assertEqual(self.connect.call_args.kwargs['timeout'], 2)
            self.assertEqual([call.args[0] for call in self.connection.sock.settimeout.call_args_list], [30, 2, 1, 1])

    def test_connection_close_body_still_caps_reads_until_socket_is_closed(self):
        sock = self.connection.sock
        page = binary(Connection='close')
        with patch('app.web_releases.monotonic', return_value=0) as clock:
            def receive():
                self.connection.sock = None  # HTTPResponse is now the only reader.
                clock.return_value = DOWNLOAD_TIMEOUT - 2
                return page

            def read(limit):
                chunk = page.read(limit)
                if page.tell() == len(ZIP):
                    sock.fileno.return_value = -1
                return chunk

            self.responses.side_effect = receive
            with patch.object(page, 'read1', read):
                self.assertEqual(download_release(TAG, ASSET), ZIP)
            self.assertEqual([call.args[0] for call in sock.settimeout.call_args_list], [30, 2])

    def test_retry_cannot_bypass_redirect_checks_or_retry_local_validation(self):
        self.responses.side_effect = [Page(status=302, Location=LOCATION), TimeoutError('private'),
                                      Page(status=302, Location='https://private.invalid'), binary()]
        self.assert_failure(ReleaseError, 'redirect', 'invalid', 2)
        self.assertEqual(self.connect.call_count, 3)
        self.connect.reset_mock()
        self.responses.side_effect = [binary(), binary()]
        with patch.object(web_package, 'decode', side_effect=ConnectionResetError('private')):
            self.assert_failure(ReleaseError, 'verify', 'verify', 1)
        self.assertEqual(self.connect.call_count, 1)

    def test_transient_handshake_and_http_failures_can_recover_once(self):
        for problem in (ssl.SSLEOFError('private'), ConnectionResetError('private'), TimeoutError('private')):
            self.connect.reset_mock()
            self.connection.request.side_effect = [problem, None]
            self.responses.return_value = binary()
            self.assertEqual(download_release(TAG, ASSET), ZIP)
            self.assertEqual(self.connection.close.call_count, 2)
        self.connection.request.side_effect = None
        for status in (408, 500, 502, 503, 504):
            self.connect.reset_mock()
            self.responses.side_effect = [Page(status=status), binary()]
            self.assertEqual(download_release(TAG, ASSET), ZIP)
            self.assertEqual(self.connect.call_count, 2)
        self.connect.reset_mock()
        self.responses.side_effect = [Page(status=500), Page(status=502), binary()]
        self.assert_failure(ReleaseError, 'api', 'http', 2, 502)
        self.assertEqual(self.connect.call_count, 2)

    def test_rate_limits_timeouts_and_failures_disclose_no_network_details(self):
        cases = [(Page(status=403), ReleaseLimited, 'limited', 1, 403),
                 (Page(status=429), ReleaseLimited, 'limited', 1, 429),
                 (Page(status=503, **{'Retry-After': 'private'}), ReleaseLimited, 'limited', 1, 503),
                 (Page(status=500, **{'X-RateLimit-Remaining': '0'}), ReleaseLimited, 'limited', 1, 500),
                 (Page(status=401), ReleaseError, 'http', 1, 401),
                 (Page(status='private'), ReleaseError, 'response', 1, None),
                 (ssl.SSLCertVerificationError('private'), ReleaseError, 'tls', 1, None),
                 (ConnectionRefusedError('private'), ReleaseError, 'network', 1, None),
                 (OSError('private'), ReleaseError, 'network', 1, None),
                 (TimeoutError('private'), TimeoutError, 'timeout', 2, None),
                 (http.client.IncompleteRead(b'private'), ReleaseError, 'network', 2, None)]
        for problem, error, category, attempts, status in cases:
            with self.subTest(category=category, status=status):
                self.connect.reset_mock()
                self.responses.side_effect = [Page(status=302, Location=LOCATION), problem,
                                              Page(status=302, Location=LOCATION), problem, binary()]
                self.assert_failure(error, 'cdn', category, attempts, status)
                self.assertEqual(self.connect.call_count, 2 * attempts)


class WebReleaseTunnel(unittest.TestCase):
    """Exercise stdlib HTTPSConnection and CONNECT, but replace all TCP and TLS I/O."""
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {'MAA_WEB_UPDATE_PROXY': 'http://127.0.0.1:65535',
                                                  'HTTPS_PROXY': 'private', 'NO_PROXY': '*', 'MAA_UPDATE_PROXY': 'private'}))
        self.tcp = self.enterContext(patch('socket.create_connection'))
        self.tls = self.enterContext(patch.object(ssl.SSLContext, 'wrap_socket', autospec=True))

    def test_discovery_and_both_asset_hops_tunnel_only_to_the_verified_hosts(self):
        self.tcp.return_value.makefile.side_effect = [BytesIO(b'HTTP/1.1 200 OK\r\n\r\n') for _ in range(3)]
        self.tls.return_value.makefile.side_effect = [
            BytesIO(b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n[]'),
            BytesIO(f'HTTP/1.1 302 Found\r\nLocation: {LOCATION}\r\nContent-Length: 0\r\n\r\n'.encode()),
            BytesIO(f'HTTP/1.1 200 OK\r\nContent-Type: application/zip\r\nContent-Length: {len(ZIP)}\r\n\r\n'.encode() + ZIP),
        ]
        self.assertIsNone(WebReleaseChecks().check()['preview'])
        self.assertEqual(download_release(TAG, ASSET), ZIP)
        self.assertEqual([call.args[0] for call in self.tcp.call_args_list], [('127.0.0.1', 65535)] * 3)
        hosts = ['api.github.com', 'api.github.com', 'release-assets.githubusercontent.com']
        self.assertEqual([call.kwargs['server_hostname'] for call in self.tls.call_args_list], hosts)
        for call in self.tls.call_args_list:
            self.assertTrue(call.args[0].check_hostname)
            self.assertEqual(call.args[0].verify_mode, ssl.CERT_REQUIRED)
        cleartext = b''.join(call.args[0] for call in self.tcp.return_value.sendall.call_args_list)
        self.assertEqual(cleartext.count(b'CONNECT api.github.com:443 '), 2)
        self.assertEqual(cleartext.count(b'CONNECT release-assets.githubusercontent.com:443 '), 1)
        for secret in (b'private', b'GET ', b'Authorization', b'Cookie'):
            self.assertNotIn(secret, cleartext)
        requests = [call.args[0] for call in self.tls.return_value.sendall.call_args_list]
        self.assertEqual(len(requests), len(hosts))
        for host, request in zip(hosts, requests):
            self.assertIn(f'Host: {host}\r\n'.encode(), request)
            self.assertNotIn(b'Authorization', request)
        self.assertIn(b'private%2Fsignature', requests[-1])

    def test_connect_refusal_is_redacted_without_tls_retry_or_direct_fallback(self):
        for status in (403, 407, 429, 502):
            with self.subTest(status=status):
                self.tcp.reset_mock()
                reply = f'HTTP/1.1 {status} private\r\n\r\n'.encode()
                self.tcp.return_value.makefile.side_effect = [BytesIO(reply), BytesIO(reply)]
                with self.assertRaises(ReleaseError) as caught:
                    WebReleaseChecks().check()
                self.assertFalse(caught.exception.args)
                self.assertIsNone(caught.exception.__context__)
                with self.assertRaises(ReleaseError) as caught:
                    download_release(TAG, ASSET)
                self.assertEqual(vars(caught.exception), dict(stage='api', category='network', status=None, attempts=1))
                self.assertFalse(caught.exception.args)
                self.assertIsNone(caught.exception.__context__)
                self.assertEqual([call.args[0] for call in self.tcp.call_args_list], [('127.0.0.1', 65535)] * 2)
                self.tls.assert_not_called()
