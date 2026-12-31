"""Fetch one checked public Web release into memory. Never extract or run the archive."""
from __future__ import annotations

import http.client
import re
import ssl

from . import web_package, web_releases
from .version import release_key
from .web_releases import ReleaseError, ReleaseLimited, _asset_path, _read_body, _remaining, _valid_asset


DOWNLOAD_TIMEOUT = 1200  # One monotonic budget for both attempts, redirects and verification.
_READ_TIMEOUT = 30.0
_RETRY_HTTP = (408, 500, 502, 503, 504)
_CDN = {
    'release-assets.githubusercontent.com': 'github-production-release-asset',
    'objects.githubusercontent.com': 'github-production-release-asset-2e65be',
}
_OBJECT = r'[1-9][0-9]{0,18}/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}'
_QUERY = r"(?:[A-Za-z0-9._~!$&'()*+;=:@/?-]|%[0-9A-Fa-f]{2})+"
_MEDIA = ('application/octet-stream', 'application/zip', 'application/x-zip-compressed')


def _redirect(location: str) -> tuple[str, str]:
    # Match the raw authority and object path, without URL normalization. A signed
    # query belongs to this one request only; don't cache, log or return it to the caller.
    if not isinstance(location, str) or len(location) > 8192 or not location.startswith('https://'):
        raise ReleaseError
    host, _, target = location[8:].partition('/')
    prefix = _CDN.get(host)
    if not prefix or not re.fullmatch(rf'{prefix}/{_OBJECT}\?{_QUERY}', target):
        raise ReleaseError
    return host, '/' + target


class _Attempt:
    # Only these local labels and a validated HTTP status can leave the request scope.
    stage = 'api'
    status: int | None = None

    def fetch(self, asset_id: int, size: int, deadline: float, progress=None, *, proxy_path=None) -> bytes:
        host, target = 'api.github.com', _asset_path(asset_id)
        if proxy_path:
            host, target = 'gh-proxy.com', proxy_path
        for hop in range(1 if proxy_path else 2):
            self.stage = 'cdn' if hop else 'api'
            headers = {'User-Agent': 'MAA-WEB-CONTROL', 'Accept': 'application/octet-stream', 'Accept-Encoding': 'identity'}
            if not hop and not proxy_path:
                headers['X-GitHub-Api-Version'] = '2022-11-28'
            # Same TLS policy as discovery; no cookies, authorization or automatic redirects.
            connection = web_releases._connection(host, deadline)
            try:
                connection.request('GET', target, headers=headers)
                # getresponse() can detach the socket for a Connection: close body.
                sock = connection.sock
                if sock is not None:
                    sock.settimeout(_remaining(deadline, _READ_TIMEOUT))
                with connection.getresponse() as response:
                    _remaining(deadline)
                    if type(response.status) is not int or not 100 <= response.status <= 599:
                        raise ReleaseError
                    if response.status == 302:
                        self.stage = 'redirect'
                        if hop or proxy_path:
                            self.status = 302
                            raise ReleaseError
                        host, target = _redirect(response.getheader('Location'))
                        continue
                    if response.status != 200:
                        self.status = response.status
                        if self.status in _RETRY_HTTP and (
                                response.getheader('Retry-After') is not None
                                or response.getheader('X-RateLimit-Remaining') == '0'):
                            raise ReleaseLimited
                    return bytes(_read_body(response, sock, size, deadline, _MEDIA, exact=True,
                                            read_timeout=_READ_TIMEOUT, progress=progress))
            finally:
                connection.close()
        raise ReleaseError

    def classify(self, exc: Exception, deadline: float) -> tuple[str, bool]:
        if web_releases.monotonic() >= deadline:
            return 'deadline', False
        if self.stage == 'verify':
            return 'verify', False
        if self.stage == 'redirect':
            return 'invalid', False
        if isinstance(exc, web_releases.ReleaseProxyError):
            return 'proxy', False
        if isinstance(exc, ReleaseLimited):
            return 'limited', False
        if self.status is not None:
            return 'http', self.status in _RETRY_HTTP
        if isinstance(exc, TimeoutError):
            return 'timeout', True
        if isinstance(exc, ssl.SSLError):
            return 'tls', isinstance(exc, ssl.SSLEOFError)
        # http.client also reports invalid chunk-size syntax as IncompleteRead.
        if isinstance(exc, http.client.IncompleteRead) and isinstance(exc.__context__, ValueError):
            return 'response', False
        if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, http.client.IncompleteRead)):
            return 'network', True
        return ('network' if isinstance(exc, OSError) else 'response'), False


def _failure(stage: str, category: str, attempts: int, status: int | None = None):
    # Preserve the public exception types, never a remote message, cause or traceback.
    error = (TimeoutError() if category in ('deadline', 'timeout') else
             ReleaseLimited() if category == 'limited' else ReleaseError())
    error.stage, error.category, error.attempts, error.status = stage, category, attempts, status
    return error


def download_release(tag: str, asset: dict, *, deadline: float | None = None, progress=None,
                     via_proxy=False, previous=0) -> bytes:
    """Use only the server-side tag and asset projection from WebReleaseChecks.check()."""
    if not release_key(tag) or not _valid_asset(asset):
        raise _failure('input', 'invalid', 0)
    if deadline is None:
        deadline = web_releases.monotonic() + DOWNLOAD_TIMEOUT
    asset_id, size, sha256 = asset['id'], asset['size'], asset['sha256']
    # Build the public URL locally. Never forward API redirects, credentials or signed queries.
    path = (f'/https://github.com/{web_releases._REPO}/releases/download/{tag}/'
            f'MAA-WEB-CONTROL-{tag[1:]}.zip') if via_proxy else None
    for number in range(1, 2 if via_proxy else 3):
        # Never retry a signed URL or stitch bytes from different responses together.
        attempt = _Attempt()
        try:
            if progress:
                progress.stage("connect", source="GHProxy" if via_proxy else "Github", attempt=previous + number)
            raw = attempt.fetch(asset_id, size, deadline, progress, proxy_path=path)
            _remaining(deadline)
            attempt.stage = 'verify'
            if progress:
                progress.stage("verify")
            # decode verifies the pinned digest before opening the ZIP and enforces canonical layout.
            info, _ = web_package.decode(raw, sha256)
            _remaining(deadline)
            if info['kind'] != 'release' or info['web_version'] != tag[1:]:
                raise ReleaseError
            return raw
        except Exception as exc:
            category, retry = attempt.classify(exc, deadline)
            if retry and number == 1 and not via_proxy:
                continue
        # Raise outside the handler so even __context__ cannot expose a signed URL.
        raise _failure(attempt.stage, category, number, attempt.status) from None


def download_proxy(tag, asset, *, deadline, progress=None):
    return download_release(tag, asset, deadline=deadline, progress=progress, via_proxy=True, previous=1)
