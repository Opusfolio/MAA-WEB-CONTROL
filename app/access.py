"""Optional Bearer authentication for the API and all WebSocket handshakes."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
from time import monotonic
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from starlette.types import ASGIApp, Message, Receive, Scope, Send


_COOKIE = b"maa_web_session="
_SESSION_SECONDS = 12 * 60 * 60
_MAX_SESSIONS = 128
_NO_STORE = (b"cache-control", b"no-store")


def _header(scope: Scope, name: bytes) -> bytes | None:
    values = [value for key, value in scope["headers"] if key.lower() == name]
    if not values:
        return None
    if name == b"cookie":  # HTTP/2 can split the Cookie header.
        return b"; ".join(values)
    return values[0] if len(values) == 1 else b""  # Reject ambiguous credentials/origins.


def _session_id(scope: Scope) -> bytes:
    for part in (_header(scope, b"cookie") or b"").split(b";"):
        part = part.strip()
        if part.startswith(_COOKIE):
            return part[len(_COOKIE):]
    return b""


def _same_origin(scope: Scope) -> bool:
    # SameSite alone does not isolate different ports or sibling subdomains.
    origin = _header(scope, b"origin")
    if origin is not None:
        scheme = b"https" if scope.get("scheme") in ("https", "wss") else b"http"
        host = _header(scope, b"host")
        return bool(host) and origin.lower() == scheme + b"://" + host.lower()
    return _header(scope, b"sec-fetch-site") in (None, b"same-origin", b"none")


async def _respond(send: Send, payload: dict, *, status: int = 200, cookie: bytes | None = None) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = [_NO_STORE, (b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
    if status == 401:
        headers.append((b"www-authenticate", b"Bearer"))
    if cookie is not None:
        headers.append((b"set-cookie", cookie))
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


class _Session:
    def __init__(self) -> None:
        self.deadline = monotonic() + _SESSION_SECONDS
        self.revoked = asyncio.Event()

    async def serve_socket(self, app: ASGIApp, scope: Scope, receive: Receive, send: Send) -> None:
        # Logout in another tab must also stop an already running screenshot stream.
        stream = asyncio.create_task(app(scope, receive, send))
        revoked = asyncio.create_task(self.revoked.wait())
        try:
            done, _ = await asyncio.wait(
                (stream, revoked), timeout=max(0, self.deadline - monotonic()),
                return_when=asyncio.FIRST_COMPLETED,
            )
            if stream in done:
                return await stream
        finally:
            stream.cancel()
            revoked.cancel()
            await asyncio.gather(stream, revoked, return_exceptions=True)
        await send({"type": "websocket.close", "code": 1008})


class AccessMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._token = os.environ.get("MAA_WEB_ACCESS_TOKEN", "").strip().encode("utf-8")
        # The console runs in one process. Only a random, revocable ID goes in the browser.
        self._sessions: dict[bytes, _Session] = {}
        if not self._token:
            logging.getLogger(__name__).warning(
                "未配置 MAA_WEB_ACCESS_TOKEN，API 和 WebSocket 未启用鉴权。仅限可信网络使用！"
            )

    def _revoke(self, session_id: bytes) -> None:
        session = self._sessions.pop(session_id, None)
        if session is not None:
            session.revoked.set()

    async def _access(self, scope: Scope, send: Send) -> None:
        cookie = None
        method = scope["method"]
        if method == "DELETE" or (method == "POST" and self._token):
            self._revoke(_session_id(scope))
            if method == "DELETE":
                cookie = _COOKIE + b"; Max-Age=0"
            else:
                if len(self._sessions) >= _MAX_SESSIONS:
                    self._revoke(next(iter(self._sessions)))
                session_id = secrets.token_urlsafe(32).encode("ascii")
                self._sessions[session_id] = _Session()
                cookie = _COOKIE + session_id
            cookie += b"; Path=/api; HttpOnly; SameSite=Strict"
            if scope.get("scheme") == "https":
                cookie += b"; Secure"
        await _respond(send, {"enabled": bool(self._token)}, cookie=cookie)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        kind = scope["type"]
        if kind not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        path = scope["path"]
        root = scope.get("root_path", "").rstrip("/")
        if root and path.startswith(root + "/"):
            path = path[len(root):]
        if kind == "http" and path != "/api" and not path.startswith("/api/"):
            return await self.app(scope, receive, send)

        method = scope.get("method")
        access = kind == "http" and path == "/api/access" and method in ("GET", "POST", "DELETE")
        if self._token:
            header = _header(scope, b"authorization")
            session = None
            # This is a process-local ASGI property set only by the dedicated
            # server with mandatory TLS client verification, never a header.
            portal = scope.get('maa.portal_mtls') is True and scope.get('scheme') in ('https', 'wss')
            if portal:
                if access:
                    if method != 'GET':
                        return await _respond(send, {'detail': '请使用门户管理登录会话。'}, status=403)
                    return await _respond(send, {'enabled': True, 'portal': True})
                authorized = True
            elif header is not None:
                scheme, _, value = header.partition(b" ")
                authorized = scheme.lower() == b"bearer" and secrets.compare_digest(value, self._token)
            else:
                session = self._sessions.get(_session_id(scope))
                authorized = (
                    session is not None and session.deadline > monotonic()
                    and not (access and method == "POST") and _same_origin(scope)
                )
            if not authorized:
                if kind == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                else:
                    await _respond(send, {"detail": "需要有效的访问令牌。"}, status=401)
                return
            scope["maa.authenticated"] = True
            if kind == "websocket" and session is not None:
                return await session.serve_socket(self.app, scope, receive, send)
        if access:
            return await self._access(scope, send)

        async def no_store(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"cache-control"]
                message["headers"] = [*headers, _NO_STORE]
            await send(message)

        await self.app(scope, receive, no_store if self._token and kind == "http" else send)
