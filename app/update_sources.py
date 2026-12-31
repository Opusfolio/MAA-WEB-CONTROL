"""Select public update mirrors without giving them authority over installed bytes."""
from __future__ import annotations

import hashlib
import http.client
from pathlib import Path
import re
import ssl
import stat
import subprocess
import tempfile
from time import monotonic
import urllib.error
import zipfile
import zlib

from .update_checking import github_package
from .update_git import MirrorUnavailable, public_ref
from .update_helpers import GITHUB_RESOURCE_ZIP
from .update_transport import InvalidPackage, MaintenanceConflict, download, verified_cache

GH_PROXY = 'https://gh-proxy.com/'
NETWORK_ERRORS = (urllib.error.URLError, http.client.HTTPException, TimeoutError, ConnectionError, ssl.SSLError)


GITEE_CORE = 'https://gitee.com/opusfolio/MaaResource/releases/download'
PART_SIZE = 80 * 1024**2


class _PartProgress:
    """Report progress against the whole package, including finished parts."""
    def __init__(self, progress, offset):
        self.progress = progress
        self.offset = offset

    def stage(self, *args, **kwargs):
        pass  # Only the outer download controls stage and source.

    def received(self, n):
        self.progress.received(self.offset + n)


def _gitee_core(target, asset, tag, digest, proxy, deadline, progress, blocked):
    size, name = asset['size'], asset['name']
    base = f"{GITEE_CORE}/maacore-{tag}-{digest[:12]}/{name}"
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix='.maa-core-') as tmp:
        package = Path(tmp) / 'full.tar.gz'
        piece = Path(tmp) / 'part'
        checksum = hashlib.sha256()
        progress.stage('download', source='Gitee', total=size, attempt=1)
        with package.open('xb') as output:
            for index, offset in enumerate(range(0, size, PART_SIZE), 1):
                length = min(PART_SIZE, size - offset)
                download(f'{base}.part{index:03d}', piece, proxy, size=length, limit=length,
                         progress=_PartProgress(progress, offset), blocked=blocked, timeout=20,
                         deadline=deadline, attempts=1)
                with piece.open('rb') as stream:
                    while block := stream.read(128 * 1024):
                        checksum.update(block)
                        output.write(block)
                piece.unlink()
        progress.stage('verify')
        if checksum.hexdigest() != digest or package.stat().st_size != size:
            raise InvalidPackage
        if blocked():
            raise MaintenanceConflict
        package.replace(target)
    return 1


def fetch_core(core: dict, target: Path, *, fetch, proxy, direct, blocked, progress) -> int:
    # Resolve the exact package and its digest before contacting any accelerator.
    endpoint, digest = github_package(core, fetch)
    asset = core['asset']
    origin = asset['browser_download_url']
    deadline = monotonic() + 1200
    sources = []
    if not direct:
        if (re.fullmatch(r'v[0-9]{1,6}(?:\.[0-9]{1,6}){2,3}', core['latest'])
                and asset['name'] == f"MAA-{core['latest']}-linux-x86_64.tar.gz"):
            sources.append(('Gitee', None))
        sources.append(('GHProxy', GH_PROXY + origin))
    sources.append(('Github', endpoint))
    if blocked():
        raise MaintenanceConflict
    if verified_cache(target, asset['size'], digest, progress):
        return 0
    for previous, (source, url) in enumerate(sources):
        if blocked():
            raise MaintenanceConflict
        progress.stage('connect', source=source, attempt=previous + 1)
        mirror = source != 'Github'
        try:
            if source == 'Gitee':
                return _gitee_core(target, asset, core['latest'], digest, proxy,
                                   deadline - 750, progress, blocked)
            return download(url, target, proxy, size=asset['size'], sha256=digest,
                            blocked=blocked, progress=progress, previous=previous,
                            attempts=1 if mirror else 2, timeout=20 if mirror else 60,
                            deadline=deadline - 90 if mirror else deadline)
        except (*NETWORK_ERRORS, ValueError):
            # The failed candidate cannot replace the cache. Never retry the
            # installation, only the transfer of the same GitHub-pinned asset.
            if not mirror:
                raise


RESOURCE_TREE = 'https://api.github.com/repos/MaaAssistantArknights/MaaResource/git/trees/main'
GITEE_RESOURCE = 'https://gitee.com/opusfolio/MaaResource.git'
PROXY_RESOURCE = GH_PROXY + 'https://github.com/MaaAssistantArknights/MaaResource/archive/refs/heads/main.zip'
PREFIX = 'MaaResource-main/resource/'


def _resource_pin(fetch):
    # Pin only the subtree installed by the service. Never trust the ZIP comment,
    # a moving branch name, a timestamp or a checksum supplied by a mirror.
    doc = fetch(RESOURCE_TREE)
    if not isinstance(doc, dict) or doc.get('truncated') or not isinstance(doc.get('tree'), list):
        return None
    matches = [entry.get('sha') for entry in doc['tree'] if isinstance(entry, dict)
               and entry.get('type') == 'tree' and entry.get('path') == 'resource']
    if len(matches) == 1 and isinstance(matches[0], str) and re.fullmatch('[0-9a-f]{40}', matches[0]):
        return matches[0]
    return None


def _git_id(kind: bytes, data: bytes) -> bytes:
    # Match Git's object IDs for verification against the authenticated API.
    return hashlib.sha1(kind + b' ' + str(len(data)).encode() + b'\0' + data).digest()


def _tree_id(entries: dict) -> bytes:
    rows = []
    for name, entry in entries.items():
        directory = isinstance(entry, dict)
        mode, oid = (b'40000', _tree_id(entry)) if directory else entry
        rows.append((name + (b'/' if directory else b''), mode + b' ' + name + b'\0' + oid))
    return _git_id(b'tree', b''.join(value for _, value in sorted(rows)))


def _verified_archive(raw: Path, output: Path, pin: str) -> None:
    # Copy only regular files from the pinned directory into a private ZIP.
    # Extra trees, untrusted directory entries and ZIP metadata are not installed.
    tree = {}
    with zipfile.ZipFile(raw) as src, zipfile.ZipFile(output, 'x', zipfile.ZIP_DEFLATED, compresslevel=1) as dst:
        items = src.infolist()
        if len(items) > 50000 or sum(i.file_size for i in items) > 512 * 1024**2:
            raise InvalidPackage
        for item in items:
            if not item.filename.startswith(PREFIX) or item.is_dir():
                continue
            path = item.filename[len(PREFIX):].encode().split(b'/')
            mode = item.external_attr >> 16
            if (len(path) > 40 or any(p in (b'', b'.', b'..') for p in path)
                    or item.orig_filename != item.filename or item.file_size > 64 * 1024**2
                    or '\\' in item.filename or ':' in item.filename or item.flag_bits & 1
                    or stat.S_IFMT(mode) not in (0, stat.S_IFREG)
                    or item.compress_type not in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED)):
                raise InvalidPackage
            parent = tree
            for component in path[:-1]:
                parent = parent.setdefault(component, {})
                if not isinstance(parent, dict):
                    raise InvalidPackage
            if path[-1] in parent:
                raise InvalidPackage
            data = src.read(item)
            parent[path[-1]] = (b'100755' if mode & 0o100 else b'100644', _git_id(b'blob', data))
            dst.writestr(item.filename, data)
    if b'version.json' not in tree or _tree_id(tree).hex() != pin:
        raise InvalidPackage


def _gitee_archive(raw: Path, pin: str, proxy: str, progress) -> None:
    ref = 'refs/heads/main'
    with public_ref(GITEE_RESOURCE, ref, monotonic() + 60, proxy) as git:
        if git('rev-parse', '--verify', ref + ':resource').strip() != pin.encode():
            raise InvalidPackage
        progress.stage('package')
        git('archive', '--format=zip', '--prefix=MaaResource-main/', '--output=' + str(raw.resolve()),
            ref, '--', 'resource')


def fetch_resource(target: Path, *, fetch, proxy, blocked, progress) -> int:
    target.parent.mkdir(parents=True, exist_ok=True)
    deadline = monotonic() + 1200
    progress.stage('check', source='Github')
    try:
        pin = _resource_pin(fetch)
    except (*NETWORK_ERRORS, ValueError):
        pin = None
    previous = 0
    if pin:
        for source in ('Gitee', 'GHProxy'):
            if blocked():
                raise MaintenanceConflict
            previous += 1
            with tempfile.TemporaryDirectory(dir=target.parent, prefix='.resource-') as tmp:
                raw = Path(tmp) / 'download.zip'
                verified = Path(tmp) / 'verified.zip'
                try:
                    if source == 'Gitee':
                        progress.stage('fetch', source=source, attempt=previous)
                        _gitee_archive(raw, pin, proxy, progress)
                    else:
                        progress.stage('connect', source=source, attempt=previous)
                        download(PROXY_RESOURCE, raw, proxy, blocked=blocked, progress=progress, limit=128 * 1024**2,
                                 attempts=1, previous=previous-1, timeout=20, deadline=min(deadline, monotonic() + 360))
                    progress.stage('verify')
                    _verified_archive(raw, verified, pin)
                except (*NETWORK_ERRORS, MirrorUnavailable, subprocess.SubprocessError, ValueError,
                        zipfile.BadZipFile, zlib.error, EOFError):
                    continue
                if blocked():
                    raise MaintenanceConflict
                verified.replace(target)
                return previous
    progress.stage('connect', source='Github', attempt=previous + 1)
    return download(GITHUB_RESOURCE_ZIP, target, proxy, progress=progress, blocked=blocked, previous=previous,
                    deadline=deadline)
