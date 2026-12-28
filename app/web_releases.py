"""Explicit, read-only Web release discovery. No shared updater transport or credentials."""
from __future__ import annotations

from datetime import datetime, timezone
import http.client
import json
import re
from threading import Lock
from time import monotonic
import unicodedata

from .version import WEB_VERSION, release_key, web_build


_REPO = 'Opusfolio/MAA-WEB-CONTROL'
_PAGE_SIZE, _PAGES, _BYTES = 100, 4, 3 * 1024 * 1024
_MAX_NOTES = 4096


class ReleaseError(Exception):
    """Only fixed, local error categories cross the API boundary."""


class ReleaseLimited(ReleaseError):
    pass


class ReleaseBusy(ReleaseError):
    pass


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ReleaseError
    return data


def _invalid(value):
    raise ReleaseError


def _remaining(deadline: float) -> float:
    left = deadline - monotonic()
    if left <= 0:
        raise TimeoutError
    return min(5.0, left)


def _read_page(response: http.client.HTTPResponse, connection: http.client.HTTPSConnection,
               remaining: int, deadline: float) -> bytearray:
    if response.status in (403, 429):
        raise ReleaseLimited
    media_type = response.getheader('Content-Type', '').split(';')[0].strip().lower()
    if response.status != 200 or media_type not in ('application/json', 'application/vnd.github+json'):
        raise ReleaseError
    if response.getheader('Content-Encoding', 'identity').lower() != 'identity':
        raise ReleaseError
    size = response.getheader('Content-Length')
    encoding = response.getheader('Transfer-Encoding')
    if encoding is not None and (size is not None or encoding.lower() != 'chunked'):
        raise ReleaseError
    if size is not None and (not re.fullmatch('[0-9]{1,9}', size) or int(size) > remaining):
        raise ReleaseError
    raw = bytearray()
    while True:
        timeout = _remaining(deadline)
        if connection.sock is not None:
            connection.sock.settimeout(timeout)
        chunk = response.read1(min(65536, remaining + 1 - len(raw)))
        if not chunk:
            break
        raw.extend(chunk)
        if len(raw) > remaining:
            raise ReleaseError
    if size is not None and len(raw) != int(size):
        raise ReleaseError
    return raw


def _page(number: int, remaining: int, deadline: float) -> tuple[list, bool, int]:
    # HTTPSConnection never follows redirects, consults proxy settings or
    # merges a netrc, cookies or the inbound request's headers into this GET.
    connection = http.client.HTTPSConnection('api.github.com', timeout=_remaining(deadline))
    try:
        connection.request('GET', f'/repos/{_REPO}/releases?per_page={_PAGE_SIZE}&page={number}', headers={
            'User-Agent': 'MAA-WEB-CONTROL', 'Accept': 'application/vnd.github+json',
            'Accept-Encoding': 'identity', 'X-GitHub-Api-Version': '2022-11-28',
        })
        with connection.getresponse() as response:
            raw = _read_page(response, connection, remaining, deadline)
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


def _candidate(row: dict, key: tuple, current: tuple | None) -> dict:
    notes = (row.get('body') or '').replace('\r\n', '\n').replace('\r', '\n')
    text = ''.join(c if c in '\n\t' or unicodedata.category(c)[0] != 'C' else '\ufffd'
                   for c in notes[:_MAX_NOTES])
    comparison = 'unknown'
    if current is not None:
        comparison = 'newer' if key > current else 'older' if key < current else 'same'
    return {'tag': row['tag_name'], 'published_at': row['published_at'], 'comparison': comparison,
            'notes': text, 'truncated': len(notes) > _MAX_NOTES}


def release_snapshot(rows: list, label: str, now: datetime) -> dict:
    """Compare a complete public feed numerically, not by list position or upload time."""
    build, current = web_build(label)
    versions = {}
    for row in rows:
        if not isinstance(row, dict) or type(row.get('draft')) is not bool:
            raise ReleaseError
        if row['draft']:
            continue
        key = _publication(row, now)
        if key in versions:
            raise ReleaseError
        versions[key] = row
    result = dict(current=label, build=build, checked_at=now.astimezone(timezone.utc).isoformat())
    for channel in ('stable', 'preview'):
        key = max((k for k, row in versions.items() if channel == 'preview' or not row['prerelease']), default=None)
        result[channel] = _candidate(versions[key], key, current) if key else None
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
            deadline, remaining, rows = start + 12, _BYTES, []
            advertised = False
            for number in range(1, _PAGES + 1):
                page, more, size = _page(number, remaining, deadline)
                if advertised and not page:
                    raise ReleaseError
                rows.extend(page)
                remaining -= size
                _remaining(deadline)
                if not more and len(page) < _PAGE_SIZE:
                    return release_snapshot(rows, WEB_VERSION, datetime.now(timezone.utc))
                advertised = more
            raise ReleaseError  # No partial page sets or stale "latest" fallback.
        except TimeoutError:
            raise
        except (OSError, ValueError, TypeError, OverflowError, RecursionError, http.client.HTTPException) as exc:
            raise ReleaseError from exc
        finally:
            self._lock.release()
