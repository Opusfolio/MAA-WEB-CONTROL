"""Host-only, opt-in authentication for public MaaCore and resource metadata."""
from __future__ import annotations

import os
from pathlib import Path
import re
import stat
from time import monotonic
from urllib.error import HTTPError

from .update_helpers import GITHUB_CORE_MANIFESTS

CORE_REPO = 'MaaAssistantArknights/MaaAssistantArknights'
GITHUB_RESOURCE_CONTENT = 'https://api.github.com/repos/MaaAssistantArknights/MaaResource/contents/resource/version.json?ref=main'
RESOURCE_TREE = 'https://api.github.com/repos/MaaAssistantArknights/MaaResource/git/trees/main'
_METADATA = frozenset((*GITHUB_CORE_MANIFESTS.values(), GITHUB_RESOURCE_CONTENT, RESOURCE_TREE))
_RELEASE = re.compile(re.escape(f'https://api.github.com/repos/{CORE_REPO}/releases/') +
                      r'(?:assets/[1-9][0-9]{0,18}|tags/v?\d{1,6}(?:\.\d{1,6}){2,3}(?:[-+][0-9A-Za-z.+_-]{1,64})?)')
_FILE = 'MAA_WEB_UPDATE_GITHUB_TOKEN_FILE'


def _identity(info):
    if (not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 258
            or (os.name == 'posix' and (info.st_mode & 0o077 or info.st_uid not in (0, os.geteuid())))):
        raise ValueError
    # After an atomic replacement NTFS can retain the previous creation time
    # on the directory entry even when the opened handle has a new one.
    changed = info.st_ctime_ns if os.name == 'posix' else None
    return info.st_dev, info.st_ino, info.st_mtime_ns, changed, info.st_size


def _read(path, identity):
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    with os.fdopen(os.open(path, flags), 'rb') as stream:
        if _identity(os.fstat(stream.fileno())) != identity:
            raise ValueError
        value = stream.read(259).removesuffix(b'\n').removesuffix(b'\r')
    if not re.fullmatch(rb'(?:github_pat_|ghp_)[a-zA-Z0-9_]{20,240}', value):
        raise ValueError
    return value.decode('ascii')


class GitHubUpdateAccess:
    def __init__(self):
        self._last = None, 'configured'

    @staticmethod
    def _file():
        path = Path(os.environ[_FILE])
        if not path.is_absolute():
            raise ValueError
        return path, _identity(path.lstat())

    def status(self):
        # Displaying settings must never open a credential or initiate a request.
        if not os.environ.get(_FILE):
            return None
        try:
            _, identity = self._file()
        except (OSError, ValueError, KeyError):
            return 'unavailable'
        previous, result = self._last
        return result if previous == identity else 'configured'

    def open(self, opener, request, *, timeout, deadline):
        url = request.full_url
        if (not os.environ.get(_FILE) or request.get_method() != 'GET'
                or (url not in _METADATA and not _RELEASE.fullmatch(url))):
            return opener.open(request, timeout=timeout)
        identity = None
        try:
            path, identity = self._file()
            if self._last != (identity, 'rejected'):
                request.add_unredirected_header('Authorization', 'Bearer ' + _read(path, identity))
        except (OSError, ValueError, KeyError):
            self._last = identity, 'unavailable'
        if not request.has_header('Authorization'):
            return opener.open(request, timeout=timeout)
        try:
            response = opener.open(request, timeout=timeout)
            self._last = identity, 'accepted'
            return response
        except HTTPError as exc:
            if exc.url != url:
                raise
            if exc.code in (403, 429):
                self._last = identity, 'limited'
                raise
            if exc.code != 401:
                raise
            self._last = identity, 'rejected'
            if monotonic() >= deadline or 'Retry-After' in (exc.headers or {}):
                raise
            exc.close()
        finally:
            request.remove_header('Authorization')
        # Retry the same public endpoint once, without credentials, within the
        # original budget. Never downgrade an asset verification requirement.
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError
        return opener.open(request, timeout=min(timeout, remaining))
