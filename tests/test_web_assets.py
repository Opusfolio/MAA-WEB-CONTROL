"""Synthetic GitHub metadata, HTTP responses and in-memory Web archives only."""
from datetime import datetime
import http.client
from io import BytesIO
import json
import os
import traceback
import unittest
from unittest.mock import patch

from app import web_package
from app.web_assets import download_release
from app.web_releases import ReleaseError, ReleaseLimited, WebReleaseChecks, release_snapshot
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


class WebAssets(unittest.TestCase):
    def setUp(self):
        self.connect = self.enterContext(patch('http.client.HTTPSConnection'))
        self.connection = self.connect.return_value
        self.responses = self.connection.getresponse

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
            with self.assertRaises(ReleaseError):
                download_release(TAG, asset)
        self.connect.assert_not_called()

    def test_direct_response_and_one_signed_redirect_never_forward_credentials(self):
        locations = [None, LOCATION, 'https://objects.githubusercontent.com/github-production-release-asset-2e65be' + OBJECT]
        for location in locations:
            self.connect.reset_mock()
            pages = [Page(status=302, Location=location, **{'Set-Cookie': 'secret'})] if location else []
            pages.append(binary(**{'Content-Length': str(len(ZIP))}))
            self.responses.side_effect = pages
            with patch.dict(os.environ, {'HTTPS_PROXY': 'secret', 'GITHUB_TOKEN': 'secret', 'MAA_WEB_ACCESS_TOKEN': 'secret'}):
                raw = download_release(TAG, ASSET)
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
                with self.assertRaises(ReleaseError):
                    download_release(TAG, ASSET)
                self.assertEqual(self.connect.call_count, 1)
        self.connect.reset_mock()
        self.responses.side_effect = [Page(status=302, Location=LOCATION), Page(status=302, Location=LOCATION), binary()]
        with self.assertRaises(ReleaseError):
            download_release(TAG, ASSET)
        self.assertEqual(self.connect.call_count, 2)

    def test_untrusted_framing_short_and_long_bodies_stop_before_zip_validation(self):
        size = str(len(ZIP))
        bad = [binary(ZIP[:-1]), binary(ZIP + b'!'), binary(ZIP[:-1], **{'Content-Length': size}),
               Page(status=206), Page(status=404), Page(status=500), Page(status=301, Location=LOCATION),
               binary(**{'Content-Type': 'text/html'}), binary(**{'Content-Encoding': 'gzip'}),
               binary(**{'Content-Range': 'bytes 0-1/2'}), binary(**{'Transfer-Encoding': 'gzip'}),
               binary(**{'Content-Length': size, 'Transfer-Encoding': 'chunked'})]
        bad.extend(binary(**{'Content-Length': length}) for length in ('1', size + '0', '-1', size + ', ' + size))
        with patch.object(web_package, 'decode') as decode:
            for page in bad:
                self.responses.return_value = page
                with self.assertRaises(ReleaseError):
                    download_release(TAG, ASSET)
                self.assertTrue(page.closed)
            decode.assert_not_called()

    def test_real_chunked_response_honors_exact_asset_size(self):
        class Wire:
            def makefile(self, *args):
                return BytesIO(b'HTTP/1.1 200 OK\r\nContent-Type: application/zip\r\nTransfer-Encoding: chunked\r\n\r\n'
                               + b'%X\r\n' % len(ZIP) + ZIP + b'\r\n0\r\n\r\n')
        response = http.client.HTTPResponse(Wire())
        response.begin()
        self.responses.return_value = response
        self.assertEqual(download_release(TAG, ASSET), ZIP)

    def test_pinned_digest_precedes_parsing_and_rehashed_wrong_archives_are_still_rejected(self):
        self.responses.return_value = binary()
        with patch('zipfile.ZipFile') as parser:
            with self.assertRaises(ReleaseError):
                download_release(TAG, dict(ASSET, sha256='a' * 64))
            parser.assert_not_called()
        for raw in (web_package.encode(fixture(DEV), VERSION), web_package.encode(fixture('v0.4.0'), '0.4.0'),
                    ZIP + b'extra', b'private: not a ZIP'):
            self.responses.return_value = binary(raw)
            with self.assertRaises(ReleaseError):
                download_release(TAG, dict(ASSET, size=len(raw), sha256=digest(raw)))

    def test_shared_deadline_covers_redirect_body_and_decode(self):
        with patch('app.web_releases.monotonic', return_value=0) as clock:
            def receive():
                clock.return_value += 59
                return Page(status=302, Location=LOCATION) if clock.return_value == 59 else binary()
            self.responses.side_effect = receive
            with self.assertRaises(TimeoutError):
                download_release(TAG, ASSET)
            self.assertEqual(self.connect.call_args.kwargs['timeout'], 1)
            self.assertEqual(self.connection.close.call_count, 2)
            self.responses.side_effect = [binary()]
            def slow_decode(*args):
                clock.return_value += 61
                return {'kind': 'release', 'web_version': TAG[1:]}, {}
            with patch.object(web_package, 'decode', slow_decode), self.assertRaises(TimeoutError):
                download_release(TAG, ASSET)

    def test_rate_limits_timeouts_and_failures_disclose_no_network_details(self):
        for problem, error in ((Page(status=403), ReleaseLimited), (Page(status=429), ReleaseLimited),
                               (TimeoutError('private'), TimeoutError), (OSError('private'), ReleaseError),
                               (http.client.IncompleteRead(b'private'), ReleaseError)):
            self.responses.side_effect = [Page(status=302, Location=LOCATION), problem]
            with self.assertRaises(error) as caught:
                download_release(TAG, ASSET)
            self.assertIs(type(caught.exception), error)
            self.assertNotIn('private', ''.join(traceback.format_exception(caught.exception)))
