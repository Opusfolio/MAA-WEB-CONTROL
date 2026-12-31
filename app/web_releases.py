"""Read-only Web release discovery. No MaaCore transport, ambient proxies or credentials."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import http.client
import json
import os
import re
import socket
import subprocess
from threading import Lock
from time import monotonic
import unicodedata

from .update_git import MirrorUnavailable, public_tags
from .version import WEB_VERSION, release_key, web_build
from .web_package import MAX_PACKAGE


_REPO = 'Opusfolio/MAA-WEB-CONTROL'
CNB_WEB_REPOSITORY = 'https://cnb.cool/opusfolio-maa/MAA-WEB-CONTROL.git'
_PAGE_SIZE, _PAGES, _BYTES = 100, 4, 3 * 1024 * 1024
_MAX_NOTES = 4096


class ReleaseError(Exception):
    """Only fixed, local error categories cross the API boundary."""


class ReleaseLimited(ReleaseError):
    pass


class ReleaseProxyError(ReleaseError):
    """Invalid administrator configuration. Never fall back to a direct connection."""


class ReleaseBusy(ReleaseError):
    pass


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ReleaseError
    return data


def _invalid(value):
    raise ReleaseError


def _remaining(deadline: float, cap: float = 5.0) -> float:
    left = deadline - monotonic()
    if left <= 0:
        raise TimeoutError
    return min(cap, left)


def _proxy_port() -> int | None:
    # Only this process setting can opt in. Do not normalize arbitrary proxy URLs
    # or inherit OS, core, request or credential settings.
    endpoint = os.environ.get('MAA_WEB_UPDATE_PROXY')
    if not endpoint:
        return None
    match = re.fullmatch(r'http://127\.0\.0\.1:([1-9][0-9]{0,4})', endpoint)
    if not match or int(match[1]) > 65535:
        raise ReleaseProxyError
    return int(match[1])


def _connection(host: str, deadline: float) -> http.client.HTTPSConnection:
    port = _proxy_port()
    if port is None:
        return http.client.HTTPSConnection(host, timeout=_remaining(deadline))
    connection = http.client.HTTPSConnection('127.0.0.1', port=port, timeout=_remaining(deadline))
    # HTTPSConnection sends CONNECT first, then uses the tunnel target for TLS
    # SNI and certificate verification. No target paths or credentials in CONNECT.
    connection.set_tunnel(host, port=443)
    return connection


def _read_body(response: http.client.HTTPResponse, sock: socket.socket | None,
               remaining: int, deadline: float, media_types: tuple[str, ...], *, exact=False,
               read_timeout: float = 5.0, progress=None) -> bytearray:
    if response.status in (403, 429):
        raise ReleaseLimited
    media_type = response.getheader('Content-Type', '').split(';')[0].strip().lower()
    if response.status != 200 or media_type not in media_types or response.getheader('Content-Range') is not None:
        raise ReleaseError
    if response.getheader('Content-Encoding', 'identity').lower() != 'identity':
        raise ReleaseError
    size = response.getheader('Content-Length')
    encoding = response.getheader('Transfer-Encoding')
    if encoding is not None and (size is not None or encoding.lower() != 'chunked'):
        raise ReleaseError
    if size is not None and (not re.fullmatch('[0-9]{1,9}', size) or int(size) > remaining):
        raise ReleaseError
    if exact and size is not None and size != str(remaining):
        raise ReleaseError
    if progress:
        progress.stage("download", total=remaining)
    raw = bytearray()
    while True:
        timeout = _remaining(deadline, read_timeout)
        # HTTPResponse can close the last socket reference on the final nonempty read.
        if sock is not None and sock.fileno() != -1:
            sock.settimeout(timeout)
        chunk = response.read1(min(65536, remaining + 1 - len(raw)))
        if not chunk:
            break
        raw.extend(chunk)
        if len(raw) > remaining:
            raise ReleaseError
        if progress:
            progress.received(len(raw))
    if (size is not None and len(raw) != int(size)) or (exact and len(raw) != remaining):
        raise ReleaseError
    return raw


def _page(number: int, remaining: int, deadline: float, *, relay=False) -> tuple[list, bool, int]:
    # Never follow redirects or merge a netrc, cookies or the inbound request's headers.
    connection = _connection('gh-proxy.com' if relay else 'api.github.com', deadline)
    prefix = '/https://api.github.com' if relay else ''
    try:
        connection.request('GET', f'{prefix}/repos/{_REPO}/releases?per_page={_PAGE_SIZE}&page={number}', headers={
            'User-Agent': 'MAA-WEB-CONTROL', 'Accept': 'application/vnd.github+json',
            'Accept-Encoding': 'identity', 'X-GitHub-Api-Version': '2022-11-28',
        })
        with connection.getresponse() as response:
            if response.status >= 400 and response.getheader('X-RateLimit-Remaining') == '0':
                raise ReleaseLimited
            raw = _read_body(response, connection.sock, remaining, deadline, ('application/json', 'application/vnd.github+json'))
            # Only recognize GitHub's relation markers. Never follow a Link URL.
            links = response.getheader('Link', '')
            relations = set()
            for link in links.split(',') if links else ():
                match = re.fullmatch(r'\s*<[^<>]+>\s*;\s*rel="(first|prev|next|last)"\s*', link)
                if not match or match[1] in relations:
                    raise ReleaseError
                relations.add(match[1])
            more = 'next' in relations
            if 'last' in relations and not more:
                raise ReleaseError
    finally:
        connection.close()
    rows = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique, parse_constant=_invalid)
    if not isinstance(rows, list) or len(rows) > _PAGE_SIZE or more and not rows:
        raise ReleaseError
    return rows, more, len(raw)


def _publication(row: dict, now: datetime) -> tuple[int, ...]:
    tag = row.get('tag_name')
    key = release_key(tag)
    page = row.get('html_url')
    stamp = row.get('published_at')
    prefix = f'https://github.com/{_REPO}/releases/tag/'
    if not key or row.get('prerelease') is not ('-' in tag):
        raise ReleaseError
    if not isinstance(page, str) or page[:len(prefix)].lower() != prefix.lower() or page[len(prefix):] != tag:
        raise ReleaseError
    if row.get('body') is not None and not isinstance(row['body'], str):
        raise ReleaseError
    if not isinstance(stamp, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z', stamp):
        raise ReleaseError
    try:
        published = datetime.fromisoformat(stamp)
    except ValueError:
        raise ReleaseError from None
    if published > now:
        raise ReleaseError
    return key


def _asset_path(asset_id: int) -> str:
    return f'/repos/{_REPO}/releases/assets/{asset_id}'


def _valid_id(value: object) -> bool:
    return type(value) is int and 0 < value < 2**53


def _valid_asset(asset: dict) -> bool:
    return (isinstance(asset, dict) and asset.keys() == {'id', 'size', 'sha256'}
            and _valid_id(asset['id'])
            and type(asset['size']) is int and 0 < asset['size'] <= MAX_PACKAGE
            and isinstance(asset['sha256'], str) and re.fullmatch('[0-9a-f]{64}', asset['sha256']) is not None)


def _attachment(row: dict, ids: Counter) -> dict | None:
    # Old publications and incomplete uploads remain readable, but cannot authorize a download.
    uploads = row.get('assets')
    if not isinstance(uploads, list):
        return None
    tag = row['tag_name']
    name = f'MAA-WEB-CONTROL-{tag[1:]}.zip'
    match = None
    for item in uploads:
        if (not isinstance(item, dict) or not _valid_id(item.get('id'))
                or not isinstance(item.get('name'), str) or not item['name']):
            return None
        if item['name'].casefold() == name.casefold():
            if match is not None or item['name'] != name:
                return None
            match = item
    if not match or match.get('state') != 'uploaded':
        return None
    # Only GitHub's digest for this very asset, never release notes, a sidecar or the ZIP itself.
    digest = match.get('digest')
    if not isinstance(digest, str) or not digest.startswith('sha256:'):
        return None
    asset = dict(id=match.get('id'), size=match.get('size'), sha256=digest[7:])
    if not _valid_asset(asset) or ids[asset['id']] != 1:
        return None
    api = 'https://api.github.com' + _asset_path(asset['id'])
    browser = f'https://github.com/{_REPO}/releases/download/{tag}/{name}'
    if match.get('browser_download_url') != browser or match.get('url', api) != api:
        return None
    if any(item.get('browser_download_url') == browser or item.get('url') == api for item in uploads if item is not match):
        return None
    return asset


def _compare(key: tuple, current: tuple | None) -> str:
    if current is None:
        return 'unknown'
    return 'newer' if key > current else 'older' if key < current else 'same'


def _candidate(row: dict, key: tuple, current: tuple | None, ids: Counter) -> dict:
    notes = (row.get('body') or '').replace('\r\n', '\n').replace('\r', '\n')
    text = ''.join(c if c in '\n\t' or unicodedata.category(c)[0] != 'C' else '\ufffd'
                   for c in notes[:_MAX_NOTES])
    comparison = _compare(key, current)
    candidate = {'tag': row['tag_name'], 'published_at': row['published_at'], 'comparison': comparison,
                 'notes': text, 'truncated': len(notes) > _MAX_NOTES}
    asset = _attachment(row, ids)
    if asset:
        candidate['asset'] = asset
    return candidate


def release_snapshot(rows: list, label: str, now: datetime) -> dict:
    """Compare a complete public feed numerically, not by list position or upload time."""
    build, current = web_build(label)
    versions = {}
    ids = Counter()
    for row in rows:
        if not isinstance(row, dict) or type(row.get('draft')) is not bool:
            raise ReleaseError
        if row['draft']:
            continue
        key = _publication(row, now)
        if key in versions:
            raise ReleaseError
        versions[key] = row
        if isinstance(row.get('assets'), list):
            ids.update(item['id'] for item in row['assets'] if isinstance(item, dict) and _valid_id(item.get('id')))
    result = dict(current=label, build=build, checked_at=now.astimezone(timezone.utc).isoformat())
    for channel in ('stable', 'preview'):
        key = max((k for k, row in versions.items() if channel == 'preview' or not row['prerelease']), default=None)
        result[channel] = _candidate(versions[key], key, current, ids) if key else None
    return result


def _feed(deadline: float, *, relay=False) -> dict:
    # Each source must supply its own complete feed, even after a mid-page limit.
    remaining, rows = _BYTES, []
    advertised = False
    for number in range(1, _PAGES + 1):
        page, more, size = _page(number, remaining, deadline, relay=relay)
        if advertised and not page:
            raise ReleaseError
        if relay:
            for row in page:
                if isinstance(row, dict):
                    row.pop('assets', None)
                    row.pop('body', None)
        rows.extend(page)
        remaining -= size
        _remaining(deadline)
        if not more and len(page) < _PAGE_SIZE:
            result = release_snapshot(rows, WEB_VERSION, datetime.now(timezone.utc))
            _remaining(deadline)
            return result
        advertised = more
    raise ReleaseError  # No partial page sets or stale "latest" fallback.


def _fallback(deadline: float) -> dict:
    # Neither a cached feed nor a Git tag is permission to install. Project only
    # the version numbers, never third-party notes, timestamps, asset IDs or hashes.
    try:
        snapshot = _feed(min(deadline, monotonic() + 5), relay=True)
        tags = {row['tag'] for row in (snapshot['stable'], snapshot['preview']) if row}
        if not tags:
            raise ReleaseError
        source = 'GHProxy'
    except ReleaseProxyError:
        raise
    except (ReleaseError, OSError, http.client.HTTPException, ValueError, TypeError, OverflowError, RecursionError):
        port = _proxy_port()
        proxy = f'http://127.0.0.1:{port}' if port else ''
        tags = public_tags(CNB_WEB_REPOSITORY, deadline, proxy)
        source = 'CNB'

    build, current = web_build(WEB_VERSION)
    versions = {key: tag for tag in tags if (key := release_key(tag))}
    if not versions:
        raise ReleaseError
    result = dict(current=WEB_VERSION, build=build, checked_at=datetime.now(timezone.utc).isoformat(),
                  fallback=source)
    for channel in ('stable', 'preview'):
        key = max((k for k, tag in versions.items() if channel == 'preview' or '-' not in tag), default=None)
        result[channel] = dict(tag=versions[key], comparison=_compare(key, current)) if key else None
    _remaining(deadline)
    return result


class WebReleaseChecks:
    """Per-service limit, held by the worker even if its caller disconnects."""
    def __init__(self):
        self._lock = Lock()
        self._next = 0.0

    def check(self) -> dict:
        if not self._lock.acquire(blocking=False):
            raise ReleaseBusy
        try:
            start = monotonic()
            if start < self._next:
                raise ReleaseBusy
            self._next = start + 15
            deadline = start + 12
            try:
                return _feed(deadline)
            except ReleaseLimited:
                try:
                    return _fallback(deadline)
                except ReleaseProxyError:
                    raise
                except (MirrorUnavailable, subprocess.SubprocessError, OSError, ReleaseError):
                    error = ReleaseLimited
        except TimeoutError:
            error = TimeoutError
        except (OSError, ValueError, TypeError, OverflowError, RecursionError, http.client.HTTPException):
            error = ReleaseError
        finally:
            self._lock.release()
        # A CONNECT failure can include the proxy's entire untrusted reason phrase.
        raise error from None
