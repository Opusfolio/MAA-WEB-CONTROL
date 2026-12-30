"""Recreate a deterministic Web release from its public, read-only Gitee tag."""
from __future__ import annotations

import re
import subprocess
from time import monotonic
from zipfile import BadZipFile

from . import web_build, web_package
from .update_git import MirrorUnavailable, public_ref
from .version import release_key
from .web_releases import _proxy_port, _valid_asset


REPOSITORY = 'https://gitee.com/opusfolio/MAA-WEB-CONTROL.git'
MIRROR_TIMEOUT = 90


class MirrorMismatch(Exception):
    """The mirror returned content we cannot verify. Stop the installation."""


def _from_tag(tag: str, deadline: float, progress=None) -> bytes:
    port = _proxy_port()
    ref = 'refs/tags/' + tag
    with public_ref(REPOSITORY, ref, deadline, f'http://127.0.0.1:{port}' if port else '') as git:
        if progress:
            progress.stage("package")
        commit = git('rev-parse', '--verify', ref + '^{commit}').decode('ascii').strip()
        if not re.fullmatch(web_package.OBJECT_ID, commit):
            raise MirrorMismatch
        files = web_build._export(commit, tag, git=git)
        return web_package.encode(files, tag[1:])


def download_mirror(tag: str, asset: dict, *, progress=None) -> bytes:
    """Trust only the size and digest already pinned by GitHub discovery."""
    if not release_key(tag) or not _valid_asset(asset):
        raise MirrorMismatch
    try:
        raw = _from_tag(tag, monotonic() + MIRROR_TIMEOUT, progress)
        if progress:
            progress.stage("verify")
        if len(raw) != asset['size']:
            raise MirrorMismatch
        info, _ = web_package.decode(raw, asset['sha256'])
        if info['kind'] != 'release' or info['web_version'] != tag[1:]:
            raise MirrorMismatch
        return raw
    except (OSError, subprocess.SubprocessError):
        raise MirrorUnavailable from None
    except (ValueError, BadZipFile, KeyError):
        raise MirrorMismatch from None
