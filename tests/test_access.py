import asyncio
import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from app.access import AccessMiddleware


_TOKEN = "private-test-token"
_BEARER = (b"authorization", b"Bearer " + _TOKEN.encode())
_ORIGIN = (b"origin", b"https://console.test")


class AccessTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.calls = []
        with patch.dict(os.environ, MAA_WEB_ACCESS_TOKEN=_TOKEN):
            self.app = AccessMiddleware(self.endpoint)

    async def endpoint(self, scope, receive, send):
        self.calls.append(scope["type"])
        if scope["type"] == "http":
            await send({"type": "http.response.start", "status": 200, "headers": [(b"cache-control", b"public")]})
            await send({"type": "http.response.body", "body": b"ok"})
        elif scope["type"] == "websocket":
            await send({"type": "websocket.accept"})

    async def request(self, path, *, kind="http", method="GET", headers=(), **kwargs):
        messages = []

        async def receive():
            raise AssertionError("middleware should not consume the request body")

        async def send(message):
            messages.append(message)

        scope = {
            "type": kind, "path": path, "scheme": "wss" if kind == "websocket" else "https",
            "headers": [(b"host", b"console.test"), *headers], "query_string": b"", **kwargs,
        }
        if kind == "http":
            scope["method"] = method
        await self.app(scope, receive, send)
        return messages

    async def http(self, path, **kwargs):
        start, body = await self.request(path, **kwargs)
        return start["status"], dict(start["headers"]), body["body"]

    async def login(self, **kwargs):
        status, headers, body = await self.http("/api/access", method="POST", headers=[_BEARER], **kwargs)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"enabled": True})
        self.assertNotIn(_TOKEN.encode(), body + headers[b"set-cookie"])
        return headers[b"set-cookie"]

    async def test_disabled_warns_and_preserves_legacy_access(self):
        with self.assertLogs("app.access", level="WARNING") as logs, patch.dict(os.environ, MAA_WEB_ACCESS_TOKEN=""):
            self.app = AccessMiddleware(self.endpoint)
        self.assertIn("MAA_WEB_ACCESS_TOKEN", logs.output[0])
        self.assertEqual(json.loads((await self.http("/api/access"))[2]), {"enabled": False})
        self.assertEqual((await self.http("/api/run", method="POST"))[0], 200)
        self.assertEqual((await self.request("/api/events", kind="websocket"))[0]["type"], "websocket.accept")

    async def test_public_assets_and_lifespan_are_not_gated(self):
        for path in ("/", "/core/access.js", "/apiary"):
            status, headers, _ = await self.http(path)
            self.assertEqual(status, 200)
            self.assertEqual(headers[b"cache-control"], b"public")
        await self.request("", kind="lifespan")
        self.assertIn("lifespan", self.calls)

    async def test_portal_certificate_mapping_is_not_a_header_or_a_login_cookie(self):
        from app.web_portal import AdminPortal, ProbeOnly
        from app.web_worker import StartupGate
        spoof = [(b'maa.portal_mtls', b'true'), (b'x-forwarded-proto', b'https'), (b'x-ssl-client-verify', b'SUCCESS')]
        self.assertEqual((await self.http('/api/access', headers=spoof))[0], 401)
        gate = StartupGate(self.app, 'boot', 'proof')
        self.app = AdminPortal(gate, _ORIGIN[1])
        self.assertEqual((await self.http('/api/access'))[0], 403)
        gate.live = True
        status, headers, body = await self.http('/api/access')
        self.assertEqual((status, json.loads(body)), (200, {'enabled': True, 'portal': True}))
        self.assertNotIn(b'set-cookie', headers)
        self.assertEqual((await self.http('/api/access', method='POST', headers=[_ORIGIN]))[0], 403)
        for invalid in ([], [_ORIGIN, _ORIGIN], [(b'origin', b'https://other.test')],
                        [_ORIGIN, (b'sec-fetch-site', b'cross-site')], spoof):
            self.assertEqual((await self.http('/api/update/web/install', method='POST', headers=invalid))[0], 403)
        self.assertEqual((await self.http('/api/status', scheme='http', headers=spoof))[0], 403)
        self.assertEqual((await self.http('/api/update/web/install', method='POST', headers=[_ORIGIN]))[0], 200)
        self.assertEqual((await self.request('/api/events', kind='websocket'))[0]['type'], 'websocket.close')
        self.assertEqual((await self.request('/api/events', kind='websocket', headers=[_ORIGIN]))[0]['type'], 'websocket.accept')
        self.app = ProbeOnly(gate)
        with patch.dict(os.environ, MAA_WEB_ACCESS_TOKEN=_TOKEN):
            for active in (True, False):
                gate.live = active
                for path in ('/api/status', '/api/update/web/state', '/'):
                    self.assertEqual((await self.http(path, headers=[_BEARER]))[0], 403)
                good = [(b'x-web-probe', b'boot')]
                self.assertEqual((await self.http('/api/update/web/state', method='POST', headers=good))[0], 403)
                s, headers, _ = await self.http('/api/update/web/state', headers=good)
                self.assertEqual(s, 403 if active else 200)
                if not active:
                    self.assertEqual(headers[b'x-web-portal'], b'mtls')

    async def test_portal_startup_rejects_port_collision_and_missing_credentials(self):
        from app.web_portal import portal_settings
        with patch.dict(os.environ, MAA_WEB_PORTAL_PORT='12000', MAA_WEB_PORTAL_ORIGIN='https://console.test',
                        CREDENTIALS_DIRECTORY='.'):
            for probe in (12000, 12001):
                with self.assertRaises(ValueError):
                    portal_settings(probe)
            os.environ['MAA_WEB_PORTAL_ORIGIN'] = 'http://console.test'
            with self.assertRaises(ValueError):
                portal_settings(12001)

    async def test_protects_api_prefix_all_methods_and_rejects_query_tokens(self):
        for path, method in (("/api", "GET"), ("/api/", "HEAD"), ("/api/access", "GET"), ("/api/access", "POST"),
                             ("/api/run", "POST"), ("/api/logs/archive", "GET"), ("/api/scheduler", "PUT"),
                             ("/api/logs/support", "GET"), ("/api/logs/support", "POST"), ("/api/backup/scope", "GET"),
                             ("/api/profiles/daily", "DELETE"), ("/app/api/status", "OPTIONS")):
            with self.subTest(path=path, method=method):
                status, headers, body = await self.http(path, method=method, root_path="/app", query_string=b"token=" + _TOKEN.encode())
                self.assertEqual(status, 401)
                self.assertEqual(headers[b"www-authenticate"], b"Bearer")
                self.assertEqual(headers[b"cache-control"], b"no-store")
                self.assertNotIn(_TOKEN.encode(), body)
        for headers in ([_BEARER, _BEARER], [(b"authorization", b"Bearer incorrect")], [(b"cookie", _TOKEN.encode())]):
            self.assertEqual((await self.http("/api/status", headers=headers))[0], 401)
        self.assertFalse(self.calls)
        status, headers, _ = await self.http("/api/status", headers=[_BEARER])
        self.assertEqual(status, 200)
        self.assertEqual(headers[b"cache-control"], b"no-store")
        self.assertNotIn(b"set-cookie", headers)

    async def test_cookie_works_for_assets_and_cannot_renew_itself(self):
        self.assertNotIn(b"Secure", await self.login(scheme="http"))
        cookie = await self.login()
        for flag in (b"HttpOnly", b"SameSite=Strict", b"Secure", b"Path=/api"):
            self.assertIn(flag, cookie)
        self.assertNotIn(b"Max-Age", cookie)
        headers = [(b"cookie", b"other=one"), (b"cookie", cookie.split(b";")[0])]
        for path in ("/api/ui/background", "/api/logs/thumbnails/1", "/api/logs/archive", "/api/access"):
            self.assertEqual((await self.http(path, headers=headers))[0], 200)
        self.assertEqual((await self.http("/api/access", method="POST", headers=headers))[0], 401)
        self.assertEqual((await self.http("/api/status", headers=[*headers, (b"authorization", b"Bearer wrong")]))[0], 401)
        for origin in ((b"origin", b"https://console.test:8443"), (b"origin", b"null"), (b"sec-fetch-site", b"cross-site")):
            self.assertEqual((await self.http("/api/run", method="POST", headers=[*headers, origin]))[0], 401)
        status, response, _ = await self.http("/api/access", method="DELETE", headers=[*headers, _ORIGIN])
        self.assertEqual(status, 200)
        self.assertIn(b"Max-Age=0", response[b"set-cookie"])
        self.assertEqual((await self.http("/api/status", headers=headers))[0], 401)

    async def test_all_websockets_check_bearer_or_same_origin_unexpired_session_before_accept(self):
        with patch("app.access.monotonic", return_value=100):
            cookie = (b"cookie", (await self.login()).split(b";")[0])
        for path in ("/api/events", "/api/peep", "/future-stream"):
            async def handshake(headers):
                return await self.request(path, kind="websocket", headers=headers, query_string=b"token=" + _TOKEN.encode())

            denied = [{"type": "websocket.close", "code": 1008}]
            with patch("app.access.monotonic", return_value=101):
                self.assertEqual(await handshake([]), denied)
                self.assertEqual(await handshake([cookie, (b"origin", b"https://other.test")]), denied)
                for headers in ([_BEARER], [cookie, _ORIGIN]):
                    self.assertEqual((await handshake(headers))[0]["type"], "websocket.accept")
            with patch("app.access.monotonic", return_value=100 + 12 * 60 * 60):
                self.assertEqual(await handshake([cookie, _ORIGIN]), denied)

    async def test_logout_closes_live_screenshot_socket(self):
        opened = asyncio.Event()
        stopped = asyncio.Event()

        async def stream(scope, receive, send):
            await send({"type": "websocket.accept"})
            opened.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        self.app.app = stream
        headers = [(b"cookie", (await self.login()).split(b";")[0]), _ORIGIN]
        socket = asyncio.create_task(self.request("/api/peep", kind="websocket", headers=headers))
        await asyncio.wait_for(opened.wait(), timeout=1)
        await self.http("/api/access", method="DELETE", headers=headers)
        messages = await asyncio.wait_for(socket, timeout=1)
        self.assertTrue(stopped.is_set())
        self.assertEqual(messages[-1], {"type": "websocket.close", "code": 1008})


class AccessFrontendTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node is not available")
    def test_login_uses_only_authorization_header_and_waits_for_cookie(self):
        script = r"""
        const assert = require('node:assert/strict'), fs = require('fs'), vm = require('vm');
        const elements = {}, requests = [], replies = [401, 401, 200, 401, 200, 200];
        let reloads = 0;
        const $ = id => elements[id] ??= {
          addEventListener(name, fn) { this[name] = fn; }, focus() {}, showModal() { this.open = true; }
        };
        const context = vm.createContext({
          $, TextEncoder, setText: (id, value) => $(id).textContent = value, showError: assert.fail,
          location: { reload() { reloads++; } },
          appUrl: require('./tests/app_url.cjs')('/maa/'),
          fetch: async (url, options) => {
            requests.push({url, ...options});
            const status = replies.shift();
            return { status, ok: status === 200, json: async () => ({ enabled: true }) };
          }
        });
        (async () => {
          for (const file of ['web/core/access.js', 'web/core/boot.js']) {
            await vm.runInContext(fs.readFileSync(file, 'utf8'), context);
          }
          assert.equal($('accessDialog').open, true);
          const submit = async () => {
            $('accessToken').value = 'test-token';
            await $('accessForm').submit({ preventDefault() {} });
            assert.equal($('accessToken').value, '');
            assert.ok(!$('accessError').textContent.includes('test-token'));
          };
          await submit();
          assert.equal(reloads, 0);
          await submit();
          assert.equal(reloads, 0);
          assert.match($('accessError').textContent, /Cookie/);
          await submit();
          assert.equal(reloads, 1);
          assert.deepEqual(requests.map(r => r.method), ['GET','POST','POST','GET','POST','GET']);
          for (const r of requests) {
            assert.equal(r.url, '/maa/api/access');
            assert.equal(r.mode, 'same-origin');
            assert.equal(r.redirect, 'error');
            assert.equal(r.headers.Authorization, r.method === 'POST' ? 'Bearer test-token' : undefined);
          }
        })().catch(error => { console.error(error); process.exitCode = 1; });
        """
        result = subprocess.run(["node", "-e", script], cwd=Path(__file__).resolve().parents[1],
                                capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
