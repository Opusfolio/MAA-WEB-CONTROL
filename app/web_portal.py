"""Opt-in dedicated mTLS admin gateway, with a separate startup-only loopback probe.

The sole client certificate belongs to an authenticating admin gateway. It is
not a public CA, user-supplied header or browser cookie. Never mount AdminPortal
on the normal HTTP listener. No proxy-header interpretation on either listener.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import ssl

from .web_snapshot import require


def portal_settings(probe_port: int) -> tuple[int, bytes, dict]:
    port = int(os.environ['MAA_WEB_PORTAL_PORT'])
    require(1024 <= port <= 65535 and port != probe_port)
    origin = os.environ['MAA_WEB_PORTAL_ORIGIN']
    require(re.fullmatch(r'https://[a-z0-9][a-z0-9.-]{0,251}[a-z0-9](?::[1-9][0-9]{0,4})?', origin))
    root = Path(os.environ['CREDENTIALS_DIRECTORY'])
    require(root.is_absolute() and root.resolve(strict=True) == root)
    key, cert, client = (root / name for name in ('server.key', 'server.crt', 'client.crt'))
    for path in (key, cert, client):
        require(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size < 65536)
    # This mode uses a dedicated self-signed client leaf, never a system trust store.
    pem = client.read_text('ascii').strip()
    require(pem.count('-----BEGIN CERTIFICATE-----') == 1 and pem.endswith('-----END CERTIFICATE-----'))
    ssl.PEM_cert_to_DER_cert(pem)
    return port, origin.encode('ascii'), dict(ssl_keyfile=str(key), ssl_certfile=str(cert), ssl_ca_certs=str(client),
                                               ssl_cert_reqs=ssl.CERT_REQUIRED)


async def _deny(scope, send):
    if scope['type'] == 'websocket':
        return await send({'type': 'websocket.close', 'code': 1008})
    await send({'type': 'http.response.start', 'status': 403, 'headers': [(b'cache-control', b'no-store')]})
    await send({'type': 'http.response.body', 'body': b''})


class AdminPortal:
    def __init__(self, gate, origin: bytes):
        self.gate = gate
        self.origin = origin

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'lifespan':
            return await self.gate(scope, receive, send)
        origins = [v.lower() for k, v in scope['headers'] if k.lower() == b'origin']
        sites = [v.lower() for k, v in scope['headers'] if k.lower() == b'sec-fetch-site']
        # The gateway can rewrite Host, so compare against the administrator's
        # pinned *external* origin, not Host or X-Forwarded-Host.
        unsafe = scope['type'] == 'websocket' or scope.get('method') not in ('GET', 'HEAD')
        if (scope.get('scheme') not in ('https', 'wss') or not self.gate.live or self.gate.handoff
                or sites not in ([], [b'same-origin'], [b'none'])
                or ((unsafe or origins) and origins != [self.origin])):
            return await _deny(scope, send)
        headers = [(k, v) for k, v in scope['headers'] if k.lower() not in
                   (b'authorization', b'cookie', b'x-web-probe', b'x-web-worker')]
        return await self.gate({**scope, 'maa.portal_mtls': True, 'headers': headers}, receive, send)


class ProbeOnly:
    def __init__(self, gate):
        self.gate = gate

    async def __call__(self, scope, receive, send):
        if (self.gate.live or self.gate.handoff or scope['type'] != 'http' or scope.get('method') != 'GET'
                or scope['path'] not in ('/', '/api/update/web/state')
                or (b'x-web-probe', self.gate.boot) not in scope['headers']):
            return await _deny(scope, send)

        async def report(message):
            if message['type'] == 'http.response.start':
                message['headers'].append((b'x-web-portal', b'mtls'))
            await send(message)
        await self.gate(scope, receive, report)


def portal_server(gate, probe_port: int):
    import uvicorn
    port, origin, tls = portal_settings(probe_port)
    common = dict(host='127.0.0.1', workers=1, proxy_headers=False, access_log=False, server_header=False,
                  timeout_keep_alive=1)

    class PortalServer(uvicorn.Server):
        probe = None

        async def startup(self, sockets=None):
            await super().startup(sockets=sockets)
            require(self.started and self.config.ssl and self.config.ssl.verify_mode == ssl.CERT_REQUIRED)
            # Bind the probe only after the real TLS listener started. Share the
            # same app, but never register a second lifespan or expose the API.
            cfg = uvicorn.Config(ProbeOnly(gate), port=probe_port, lifespan='off', ws='none', **common)
            cfg.load()
            self.probe = uvicorn.Server(cfg)
            self.probe.lifespan = cfg.lifespan_class(cfg)
            await self.probe.startup()
            require(self.probe.started)

        def close_probe(self):
            if self.probe is not None:
                for listener in self.probe.servers:
                    listener.close()

        async def shutdown(self, sockets=None):
            self.close_probe()
            await super().shutdown(sockets=sockets)

    return PortalServer(uvicorn.Config(AdminPortal(gate, origin), port=port, lifespan='on', **common, **tls))
