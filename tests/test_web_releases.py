"""Only synthetic public release responses. No network, files, core or Git operations."""
from datetime import datetime, timezone
import http.client
from io import BytesIO
import json
import os
import unittest
from unittest.mock import patch

from app.version import release_key, web_build
from app.web_releases import ReleaseBusy, ReleaseError, ReleaseLimited, WebReleaseChecks, release_snapshot


NOW = datetime(2026, 12, 29, tzinfo=timezone.utc)


def release(tag='v0.4.0-beta.1', **overrides):
    row = dict(tag_name=tag, draft=False, prerelease='-' in tag, body='更新一\r\n更新二',
               published_at='2026-12-25T00:00:00Z', html_url=f'https://github.com/Opusfolio/MAA-WEB-CONTROL/releases/tag/{tag}',
               name='untrusted name', author={'login':'private'}, assets=[{'browser_download_url':'https://private.invalid'}])
    return {**row, **overrides}


class Page(BytesIO):
    def __init__(self, rows=b'[]', status=200, **headers):
        super().__init__(rows if isinstance(rows,bytes) else json.dumps(rows).encode())
        self.status = status
        self.getheader = {'Content-Type':'application/json; charset=utf-8',**headers}.get


class PublicWebReleases(unittest.TestCase):
    def setUp(self):
        # Includes failure, fallback and malformed-input cases; no path can open a socket.
        self.enterContext(patch.dict(os.environ, {'MAA_WEB_UPDATE_PROXY': ''}))
        self.connect = self.enterContext(patch('app.web_releases.http.client.HTTPSConnection'))
        self.connection = self.connect.return_value
        clock = self.enterContext(patch('app.web_releases.datetime', wraps=datetime))
        clock.now.return_value = NOW

    def test_numeric_order_for_git_release_archive_and_clean_in_between_labels(self):
        labels = ['0.3.99','0.4.0-dev1+g0123456789ab','0.4.0-beta.1','0.4.0-beta.2.dev9+g0123456789ab',
                  '0.4.0-beta.2','0.4.0-beta.10','0.4.0-rc.1.dev7+gabc123456789','0.4.0-rc.1','0.4.0-rc.10',
                  '0.4.0','0.4.1-dev3+g0123456789ab','0.4.1-beta.1','0.4.1','0.10.0','1.0.0']
        keys = [web_build(label)[1] for label in labels]
        self.assertEqual(sorted(set(keys)),keys)
        for label in labels:
            self.assertEqual(web_build(label)[0], 'development' if 'dev' in label else 'release')
        for tag in ('1.2.3','v1.2.3-rc.01','v01.2.3','v1.2.3-rc.1.dev9','v1.2.3-beta.1+g0123456',
                    'v1.2.3\n','v1.2.3.4','v1.2.3-alpha.1','v9999999.1.1',None,{}):
            self.assertIsNone(release_key(tag))

    def test_channels_are_independent_and_ignore_order_drafts_and_misleading_times(self):
        rows = [release('v0.4.0-rc.10',published_at='2026-12-19T00:00:00Z'),release('v0.3.10'),
                release('v0.3.9'),release('v0.4.0-beta.15'),release('v0.4.0-rc.9'),{'draft':True,'body':'private'}]
        data = release_snapshot(rows, '0.4.0-beta.2.dev9+g620d954c1502', NOW)
        self.assertEqual(data['build'],'development')
        self.assertEqual(data['stable']['tag'],'v0.3.10')
        self.assertEqual(data['stable']['comparison'],'older')
        self.assertEqual(data['preview']['tag'],'v0.4.0-rc.10')
        self.assertEqual(data['preview']['comparison'],'newer')
        self.assertEqual(data['preview']['notes'],'更新一\n更新二')
        self.assertNotIn('private',json.dumps(data))
        self.assertEqual(data,release_snapshot(rows[::-1], data['current'], NOW))
        rows.append(release('v0.4.0'))
        same = release_snapshot(rows,'0.4.0',NOW)
        self.assertEqual(same['stable'],same['preview'])
        self.assertEqual(same['stable']['comparison'],'same')

    def test_no_release_dirty_or_unknown_are_not_a_current_version_verdict(self):
        for label in ('0.0.0-dev0+unknown','0.0.0-dev0+g123456789abc','0.4.0-beta.2.dev9+g123456789abc.dirty','—'):
            result = release_snapshot([release()],label,NOW)
            self.assertIsNone(result['stable'])
            self.assertEqual(result['preview']['comparison'],'unknown')
            self.assertEqual(result['build'],'dirty' if label.endswith('dirty') else 'unknown')
        empty = release_snapshot([],'1.2.3',NOW)
        self.assertIsNone(empty['preview'])
        self.assertIsNone(empty['stable'])

    def test_conflicts_foreign_pages_future_dates_and_duplicate_tags_rejected(self):
        for bad in [None,[],{},release(draft=0),release(prerelease=False),release('v0.4.0',prerelease=1),
                    release('v0.4.0-beta.01'),release('v1.2.3/asset'),release(body={'note':'hidden'}),
                    release(published_at='2026-12-30T00:00:00Z'),release(published_at='bad'),
                    release(published_at='2026-02-30T00:00:00Z'),
                    release(html_url='https://github.com/other/MAA-WEB-CONTROL/releases/tag/v0.4.0-beta.1'),
                    release(html_url=release()['html_url']+'?private'), release()]:
            with self.assertRaises(ReleaseError):
                release_snapshot([release(),bad],'0.4.0',NOW)

    def test_projection_is_plain_bounded_and_drops_unsafe_controls_and_remote_metadata(self):
        row = release(body='前\ud800\u202e\0\n<script>not html</script>'+'岩'*5000+'private')
        result = release_snapshot([row],'0.3.0',NOW)['preview']
        self.assertEqual(set(result),{'tag','published_at','comparison','notes','truncated'})
        self.assertEqual(len(result['notes']),4096)
        self.assertTrue(result['truncated'])
        self.assertTrue(result['notes'].startswith('前���\n<script>'))
        self.assertNotIn('private',json.dumps(result))
        self.assertEqual(release_snapshot([release(body=None)],'0.3.0',NOW)['preview']['notes'],'')

    def test_fixed_host_and_headers_ignore_proxy_environment_link_targets_and_local_version(self):
        first = Page([release('v0.3.1')],Link='<http://private.invalid/>; rel="next"')
        second = Page([release('v0.4.0')])
        self.connection.getresponse.side_effect = [first,second]
        with patch.dict(os.environ,{'MAA_UPDATE_PROXY':'private','HTTPS_PROXY':'private','MAA_WEB_ACCESS_TOKEN':'private'}), \
                patch('app.web_releases.WEB_VERSION','0.1.2-beta.2.dev9+g0123456789ab'):
            data = WebReleaseChecks().check()
        self.assertEqual(data['stable']['tag'],'v0.4.0')
        self.assertEqual(self.connect.call_count,2)
        for i, (conn,request) in enumerate(zip(self.connect.call_args_list,self.connection.request.call_args_list),1):
            self.assertEqual(conn.args,('api.github.com',))
            self.assertLessEqual(conn.kwargs['timeout'],5)
            self.assertEqual(request.args,('GET',f'/repos/Opusfolio/MAA-WEB-CONTROL/releases?per_page=100&page={i}'))
            self.assertEqual(set(request.kwargs['headers']),{'Accept','Accept-Encoding','User-Agent','X-GitHub-Api-Version'})
            self.assertNotIn('private',repr(request))
            self.assertNotIn('0123456789ab',repr(request))
        self.assertTrue(first.closed and second.closed)
        self.assertEqual(self.connection.close.call_count,2)

    def test_malformed_or_incomplete_feed_never_falls_back_to_previous_page(self):
        for bad in (Page(status=301,Location='https://private.invalid'),Page(status=500),Page(b'{"error":"private"}'),
                    Page(b'[NaN]'),Page(b'[{"draft":true,"draft":true}]'),Page(b'\xff'),Page([release()]*101),
                    Page(**{'Content-Length':'10'}),Page(**{'Content-Length':'4294967296'}),
                    Page(**{'Content-Encoding':'gzip'}),Page(**{'Content-Type':'text/html'}),
                    Page([release('v1.0.0')],Link='<private>; rel="last"'),Page([release('v1.0.0')],Link='invalid'),
                    Page(**{'Transfer-Encoding':'chunked','Content-Length':'2'}),Page(),
                    Page(Link='<private>; rel="next"'),http.client.IncompleteRead(b'private'),OSError('private')):
            self.connection.getresponse.side_effect = [Page([release()], Link='<private>; rel="next"'),bad]
            with self.assertRaises(ReleaseError):
                WebReleaseChecks().check()
        self.connection.getresponse.side_effect = [Page([release()],Link='<private>; rel="next"') for _ in range(4)]
        with self.assertRaises(ReleaseError):
            WebReleaseChecks().check()
        self.connection.getresponse.side_effect = [
            Page([release(f'v0.1.{i}') for i in range(100)]), Page(status=429), Page(status=503)]
        self.enterContext(patch('app.web_releases.public_tags', return_value=[]))
        with self.assertRaises(ReleaseLimited):
            WebReleaseChecks().check()

    def test_limit_restarts_pagination_without_mixing_sources_or_accepting_mirror_assets(self):
        bad_asset = dict(id=1, size=1024, name='MAA-WEB-CONTROL-0.4.8.zip', state='uploaded',
                         digest='sha256:' + '0' * 64,
                         browser_download_url='https://github.com/Opusfolio/MAA-WEB-CONTROL/releases/download/'
                                              'v0.4.8/MAA-WEB-CONTROL-0.4.8.zip')
        self.connection.getresponse.side_effect = [
            Page([release('v9.9.9')], Link='<private>; rel="next"'), Page(status=403),
            Page([release('v0.4.8', body='private', assets=[bad_asset])], Link='<private>; rel="next"'),
            Page([release('v0.5.0-beta.1'), release('v0.6.0', draft=True)])]
        with patch('app.web_releases.WEB_VERSION', '0.4.8'), patch('app.web_releases.public_tags') as tags:
            result = WebReleaseChecks().check()
        tags.assert_not_called()
        self.assertEqual(result['fallback'], 'GHProxy')
        self.assertEqual(result['stable'], dict(tag='v0.4.8', comparison='same'))
        self.assertEqual(result['preview'], dict(tag='v0.5.0-beta.1', comparison='newer'))
        self.assertNotIn('private', str(result))
        self.assertEqual([c.args[0] for c in self.connect.call_args_list], ['api.github.com']*2 + ['gh-proxy.com']*2)
        relay = self.connection.request.call_args_list[2]
        self.assertEqual(relay.args[1], '/https://api.github.com/repos/Opusfolio/MAA-WEB-CONTROL/releases?per_page=100&page=1')
        self.assertNotIn('Authorization', relay.kwargs['headers'])

    def test_cnb_tag_check_inherits_only_web_proxy_and_has_no_install_data(self):
        self.connection.getresponse.side_effect = [Page(status=429), Page([release('v0.4.8', html_url='private')])]
        with (patch.dict(os.environ, MAA_WEB_UPDATE_PROXY='http://127.0.0.1:1234', HTTPS_PROXY='private'),
              patch('app.update_git.shutil.which', return_value='git'),
              patch('app.update_git.subprocess.check_output', return_value=b''.join(
                  b'a'*40 + b'\trefs/tags/' + tag + b'\n' for tag in
                  (b'v0.9.1', b'v0.10.2', b'v0.11.0-rc.3', b'v9.99.9-private', b'v99.99.9^{}'))) as run):
            result = WebReleaseChecks().check()
        self.assertEqual(result['fallback'], 'CNB')
        self.assertEqual(result['stable']['tag'], 'v0.10.2')
        self.assertEqual(result['preview']['tag'], 'v0.11.0-rc.3')
        self.assertNotIn('asset', str(result))
        self.assertEqual([c.args[0] for c in self.connect.call_args_list], ['127.0.0.1']*2)
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0][-5:], ['ls-remote', '--tags', '--refs',
                                                      'https://cnb.cool/opusfolio-maa/MAA-WEB-CONTROL.git', 'refs/tags/v*'])
        self.assertEqual(run.call_args.kwargs['env']['https_proxy'], 'http://127.0.0.1:1234')
        self.assertNotIn('private', str(run.call_args))

    def test_all_sources_limited_keep_original_error_and_cooldown(self):
        self.connection.getresponse.side_effect = [Page(status=403), Page(status=429)]
        checks = WebReleaseChecks()
        with patch('app.web_releases.public_tags', side_effect=OSError('private')):
            with self.assertRaises(ReleaseLimited) as raised:
                checks.check()
        self.assertFalse(raised.exception.args)
        self.assertIsNone(raised.exception.__context__)
        with self.assertRaises(ReleaseBusy):
            checks.check()

    def test_real_http_decoder_with_synthetic_chunked_and_exact_page_boundaries(self):
        rows = [release(f'v0.3.{i}') for i in range(100)]
        raw = json.dumps(rows).encode()
        class Wire:
            def makefile(self, *args):
                return BytesIO(b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\n'
                               + b'3\r\n' + raw[:3] + b'\r\n%X\r\n' % (len(raw)-3) + raw[3:] + b'\r\n0\r\n\r\n')
        response = http.client.HTTPResponse(Wire())
        response.begin()
        self.connection.getresponse.side_effect = [response,Page()]
        self.assertEqual(WebReleaseChecks().check()['stable']['tag'],'v0.3.99')
        self.assertEqual(self.connect.call_count,2)

    def test_actual_byte_limit_timeout_and_concurrent_cooldown_are_fail_closed(self):
        self.connection.getresponse.return_value = Page(b' ' * 100 + b'[]')
        with patch('app.web_releases._BYTES',101),self.assertRaises(ReleaseError):
            WebReleaseChecks().check()
        self.connection.getresponse.return_value = Page()
        with patch('app.web_releases.monotonic',side_effect=[1,1,14]),self.assertRaises(TimeoutError):
            WebReleaseChecks().check()
        checks = WebReleaseChecks()
        def reenter():
            with self.assertRaises(ReleaseBusy):
                checks.check()
            return Page()
        self.connection.getresponse.side_effect = reenter
        with patch('app.web_releases.monotonic',return_value=1) as clock:
            self.assertIsNone(checks.check()['preview'])
            clock.return_value = 15.9
            with self.assertRaises(ReleaseBusy):
                checks.check()
            clock.return_value = 16
            self.assertIsNone(checks.check()['stable'])
