"""Fetch a fixed public ref without checking out or executing repository files."""
from contextlib import contextmanager
import os
import shutil
import subprocess
import tempfile
from time import monotonic


class MirrorUnavailable(Exception):
    """The public repository or its requested ref is unavailable."""


@contextmanager
def _public_git(deadline: float, proxy: str):
    executable = shutil.which('git')
    if not executable:
        raise MirrorUnavailable
    with tempfile.TemporaryDirectory(prefix='maa-mirror-') as tmp:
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
        if proxy:
            # Keep authenticated proxy URLs out of process arguments.
            env['https_proxy'] = proxy

        def git(*args: str) -> bytes:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise MirrorUnavailable
            env['GIT_ALLOW_PROTOCOL'] = 'https' if args[0] in ('fetch', 'ls-remote') else ''
            return subprocess.check_output(
                [*options, *args], env=env, cwd=tmp, timeout=remaining,
                stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        yield git


def public_tags(repository: str, deadline: float, proxy: str) -> list[str]:
    # Only read the advertisement. Do not fetch any objects for version checks.
    with _public_git(deadline, proxy) as git:
        lines = git('ls-remote', '--tags', '--refs', repository, 'refs/tags/v*').splitlines()
    return [line.split(b'\trefs/tags/', 1)[1].decode('ascii', 'replace')
            for line in lines if b'\trefs/tags/' in line]


@contextmanager
def public_ref(repository: str, ref: str, deadline: float, proxy: str):
    with _public_git(deadline, proxy) as git:
        git('init', '--bare', '--template=', '--quiet')
        git('fetch', '--quiet', '--depth=1', '--no-tags', '--no-recurse-submodules',
            '--no-auto-gc', repository, f'{ref}:{ref}')
        yield git
