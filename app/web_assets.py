"""Fetch one checked public Web release into memory. Never extract or run the archive."""
from __future__ import annotations

import http.client
import re

from . import web_package, web_releases
from .version import release_key
from .web_releases import ReleaseError, ReleaseLimited, _asset_path, _read_body, _remaining, _valid_asset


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


def _fetch(asset_id: int, size: int, deadline: float) -> bytes:
    host, target = 'api.github.com', _asset_path(asset_id)
    for hop in range(2):
        headers = {'User-Agent': 'MAA-WEB-CONTROL', 'Accept': 'application/octet-stream', 'Accept-Encoding': 'identity'}
        if not hop:
            headers['X-GitHub-Api-Version'] = '2022-11-28'
        # Direct TLS only. No proxy, cookies, authorization or automatic redirects.
        connection = http.client.HTTPSConnection(host, timeout=_remaining(deadline))
        try:
            connection.request('GET', target, headers=headers)
            if connection.sock is not None:
                connection.sock.settimeout(_remaining(deadline))
            with connection.getresponse() as response:
                if not hop and response.status == 302:
                    host, target = _redirect(response.getheader('Location'))
                    continue
                return bytes(_read_body(response, connection, size, deadline, _MEDIA, exact=True))
        finally:
            connection.close()
    raise ReleaseError


def download_release(tag: str, asset: dict) -> bytes:
    """Use only the server-side tag and asset projection from WebReleaseChecks.check()."""
    if not release_key(tag) or not _valid_asset(asset):
        raise ReleaseError
    deadline = web_releases.monotonic() + 60
    sha256 = asset['sha256']
    try:
        raw = _fetch(asset['id'], asset['size'], deadline)
        _remaining(deadline)
        # decode verifies the pinned digest before opening the ZIP and enforces canonical layout.
        info, _ = web_package.decode(raw, sha256)
        _remaining(deadline)
        if info['kind'] != 'release' or info['web_version'] != tag[1:]:
            raise ReleaseError
        return raw
    except ReleaseLimited:
        raise ReleaseLimited from None
    except TimeoutError:
        raise TimeoutError from None
    except Exception:
        # HTTP, ZIP and static parsers can include signed URLs or remote content in diagnostics.
        raise ReleaseError from None
