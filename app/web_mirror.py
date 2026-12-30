"""Recreate a deterministic Web release from its public, read-only Gitee tag."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from time import monotonic
from zipfile import BadZipFile

from . import web_build, web_package
from .version import release_key
from .web_releases import _proxy_port, _valid_asset


REPOSITORY = 'https://gitee.com/opusfolio/MAA-WEB-CONTROL.git'
MIRROR_TIMEOUT = 90


class MirrorUnavailable(Exception):
    """Transport unavailable or the requested tag has not been mirrored yet."""


class MirrorMismatch(Exception):
    """The mirror returned content we cannot verify. Stop the installation."""


def _from_tag(tag: str, deadline: float, progress=None) -> bytes:
    port = _proxy_port()
    executable = shutil.which('git')
    if not executable:
        raise MirrorUnavailable
    with tempfile.TemporaryDirectory(prefix='maa-web-gitee-') as tmp:
        # Never check out mirror files. Ignore system/user Git configuration,
        # URL rewrites, helpers, hooks, shell startup files and ambient proxies.
        env = {k: v for k, v in os.environ.items() if k.upper() in
               ('PATH', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'PATHEXT')}
        env.update(HOME=tmp, USERPROFILE=tmp, TMPDIR=tmp, TMP=tmp, TEMP=tmp,
                   GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_ATTR_NOSYSTEM='1', GIT_TERMINAL_PROMPT='0', GIT_NO_LAZY_FETCH='1')
        options = [executable, '--no-replace-objects', '--no-optional-locks',
                   '-c', 'credential.helper=', '-c', 'http.followRedirects=false',
                   '-c', 'fetch.fsckObjects=true', '-c', 'core.autocrlf=false', '-c', 'core.eol=lf']
        if port:
            options.extend(['-c', f'http.proxy=http://127.0.0.1:{port}'])

        def git(*args: str) -> bytes:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise MirrorUnavailable
            env['GIT_ALLOW_PROTOCOL'] = 'https' if args[0] == 'fetch' else ''
            return subprocess.check_output(
                [*options, *args], env=env, cwd=tmp, timeout=remaining,
                stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        ref = 'refs/tags/' + tag
        git('init', '--bare', '--template=', '--quiet')
        git('fetch', '--quiet', '--depth=1', '--no-tags', '--no-recurse-submodules',
            '--no-auto-gc', REPOSITORY, f'{ref}:{ref}')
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
