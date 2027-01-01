"""MaaCore / resource transport. Only local, bounded diagnostics reach the UI."""
from __future__ import annotations

import errno
import hashlib
import http.client
import os
from pathlib import Path
import re
import ssl
import stat
import tarfile
from time import monotonic
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from uuid import uuid4
import zipfile

from .update_helpers import GITHUB_CORE_MANIFESTS, MIRROR_USER_AGENT


class InvalidPackage(ValueError):
    pass


class MaintenanceConflict(Exception):
    pass


class _TLSRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _validate(newurl)
        src, dst = urlsplit(req.full_url), urlsplit(newurl)
        if src.hostname in {'cnb.cool', 'asset.cnb.cool'} and dst.hostname != 'asset.cnb.cool':
            raise InvalidPackage
        if src.hostname == 'gh-proxy.com' and dst.hostname != src.hostname:
            raise InvalidPackage
        if src.query or (src.hostname in {'github.com', 'codeload.github.com', 'raw.githubusercontent.com', 'api.github.com'} and
                         dst.hostname not in {src.hostname, 'codeload.github.com', 'release-assets.githubusercontent.com',
                                              'objects.githubusercontent.com'}):
            raise InvalidPackage
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _validate(url):
    parts = urlsplit(url)
    if (parts.scheme != 'https' or not parts.hostname or parts.username is not None or parts.port not in (None, 443)
            or not url.isprintable() or '\\' in url):
        raise ValueError('更新源必须使用 HTTPS')


def classify_failure(error):
    code = None
    if isinstance(error, MaintenanceConflict):
        return 'conflict', None, '临近定时派发或计划状态不明，已停止下载，未安装。'
    if isinstance(error, urllib.error.HTTPError):
        code = error.code
    elif isinstance(error, urllib.error.URLError):
        error = error.reason
    if isinstance(error, OSError) and (match := re.match(r'Tunnel connection failed: ([45][0-9]{2})\b', str(error))):
        return 'policy', int(match[1]), '更新代理拒绝或未能建立连接，请核对 HTTPS 出口白名单。'
    if code:
        if code == 429:
            return 'rate_limited', code, '上游限流，请稍后再检查。'
        return 'http', code, ('访问被拒绝，请核对更新源授权及代理策略。' if code in (401, 403) else
                              '上游未返回此文件，请检查更新源或稍后再试。')
    if isinstance(error, TimeoutError):
        return 'timeout', None, '连接或读取超时，请检查网络与代理。'
    if isinstance(error, ssl.SSLError):
        return 'network', None, '安全连接失败，请检查证书和系统时间。'
    if isinstance(error, (PermissionError, OSError)) and error.errno in (errno.EROFS, errno.EACCES, errno.EPERM):
        return 'permission', None, '请检查安装目录和维护账户权限。'
    if isinstance(error, OSError) and error.errno == errno.ENOSPC:
        return 'storage', None, '请先释放磁盘空间。'
    if isinstance(error, (InvalidPackage, zipfile.BadZipFile, tarfile.TarError)):
        return 'invalid_package', None, '安装包不完整或结构异常，请核对来源和包格式。'
    if isinstance(error, ValueError):
        return 'invalid_response', None, '未取得有效版本信息，请检查来源和代理配置。'
    if isinstance(error, (OSError, http.client.HTTPException)):
        return 'network', None, '请检查网络、代理或文件读写状态。'
    return 'unknown', None, '请核对安装包、目录权限与本地状态。'


def failure(component: str, stage: str, error: Exception) -> dict:
    reason, code, hint = classify_failure(error)
    if reason == 'invalid_package':
        stage = 'verify'
    elif stage != 'check' and isinstance(error, (urllib.error.URLError, TimeoutError)):
        stage = 'download'
    stage = getattr(error, 'update_stage', stage)
    subject = '核心' if component == 'core' else '资源'
    verb = {'check': '检查', 'download': '下载', 'install': '安装', 'verify': '校验', 'rollback': '回滚'}[stage]
    label = f'HTTP {code}' if code else type(error).__name__
    return dict(ok=False, stage=stage, reason=reason, http_status=code, attempts=getattr(error, 'attempts', None),
                message=f'{subject}{verb}失败（{label}），{hint}')


def _transient(exc: Exception) -> bool:
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in (408, 500, 502, 503, 504) and 'Retry-After' not in (exc.headers or {})
    cause = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    return isinstance(cause, (TimeoutError, ConnectionResetError, ConnectionAbortedError,
                              http.client.IncompleteRead, http.client.RemoteDisconnected))


def _file_size(path: Path) -> int:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return 0
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
            getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise InvalidPackage
    return info.st_size


def verified_cache(target: Path, size: int, sha256: str, progress, limit=1024**3) -> bool:
    if not re.fullmatch('[a-f0-9]{64}', sha256) or type(size) is not int or not 0 < size <= limit:
        raise InvalidPackage
    # The freshly checked GitHub asset digest, never a filename or previous
    # version, authorizes reuse. Unsigned resource archives never resume.
    if _file_size(target) == size:
        if progress:
            progress.stage("verify")
        with target.open('rb') as cached:
            if hashlib.file_digest(cached, 'sha256').hexdigest() == sha256:
                return True
    return False


def download(url: str, target: Path, proxy: str, *, size=None, sha256=None, blocked=None, progress=None,
             deadline=None, attempts=2, previous=0, timeout=None, limit=None, github=None) -> int:
    """Do not truncate the last good file, retry a signed URL or replay an installation."""
    _validate(url)
    target.parent.mkdir(parents=True, exist_ok=True)
    # An empty proxy setting must not forward CDKs through OS/user proxy settings.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({'https': proxy} if proxy else {}), _TLSRedirect())
    small = target.suffix == '.json'
    limit = min(limit or 1024**3, 32 * 1024**2 if small else 1024**3)
    if deadline is None:
        deadline = monotonic() + (40 if small else 1200)
    resume = None
    if sha256:
        if verified_cache(target, size, sha256, progress, limit):
            return 0
        resume = target.parent / f'.core-{sha256}.partial'
    for attempt in range(previous + 1, previous + attempts + 1):
        if monotonic() >= deadline:
            raise TimeoutError
        if blocked and blocked():
            raise MaintenanceConflict
        if progress:
            progress.stage("connect", attempt=attempt)
        part = target.with_name(f'.download-{uuid4().hex}.part')
        offset = _file_size(resume) if resume else 0
        if offset and offset >= size:
            offset = 0
        try:
            request = urllib.request.Request(url, headers={'User-Agent': MIRROR_USER_AGENT, 'Accept-Encoding': 'identity'})
            if offset:
                request.add_header('Range', f'bytes={offset}-')
            if sha256 and urlsplit(url).hostname == 'api.github.com':
                request.add_header('Accept', 'application/octet-stream')
            elif url in GITHUB_CORE_MANIFESTS.values():
                request.add_header('Accept', 'application/vnd.github.raw+json')
            wait = timeout or (15 if small else 60)
            response = (github.open(opener, request, timeout=wait, deadline=deadline)
                        if github is not None else opener.open(request, timeout=wait))
            with response, part.open('xb') as output:
                length = response.headers.get('Content-Length')
                if length is not None and not re.fullmatch(r'[0-9]{1,16}', length):
                    raise InvalidPackage
                expected = int(length) if length else None
                if response.status == 206 and offset:
                    if response.headers.get('Content-Range') != f'bytes {offset}-{size-1}/{size}':
                        raise InvalidPackage
                elif response.status == 200 and not response.headers.get('Content-Range'):
                    offset = 0  # Origin ignored Range; start a fresh, complete file.
                else:
                    raise InvalidPackage
                if (
                        response.headers.get('Content-Encoding', 'identity').lower() != 'identity' or
                        (size is not None and expected is not None and size != expected + offset) or
                        expected is not None and not 0 < expected <= limit):
                    raise InvalidPackage
                digest = hashlib.sha256()
                total = 0
                if offset:
                    with resume.open('rb') as prefix:
                        while block := prefix.read(128 * 1024):
                            total += len(block)
                            if total > offset:
                                raise InvalidPackage
                            digest.update(block)
                            output.write(block)
                    if total != offset:
                        raise InvalidPackage
                if progress:
                    progress.stage("download", total=size or (expected + offset if expected else None),
                                   offset=offset, attempt=attempt)
                next_check = monotonic() + 5
                while block := response.read1(128 * 1024):
                    total += len(block)
                    if total > limit or (size is not None and total > size):
                        raise InvalidPackage
                    if monotonic() > deadline:
                        raise TimeoutError
                    if blocked and monotonic() >= next_check:
                        if blocked():
                            raise MaintenanceConflict
                        next_check = monotonic() + 5
                    output.write(block)
                    if progress:
                        progress.received(total)
                    if sha256:
                        digest.update(block)
                if not total or (expected is not None and expected + offset != total):
                    raise http.client.IncompleteRead(b'')
                if progress:
                    progress.stage("verify")
                if (size is not None and total != size) or (sha256 and digest.hexdigest() != sha256):
                    raise InvalidPackage
            if resume:
                resume.unlink(missing_ok=True)
            part.replace(target)
            return attempt
        except Exception as exc:
            if isinstance(exc, urllib.error.HTTPError):
                exc.close()
            if resume and isinstance(exc, InvalidPackage):
                resume.unlink(missing_ok=True)
            if (resume and (_transient(exc) or isinstance(exc, MaintenanceConflict))
                    and offset < _file_size(part) < size):
                part.replace(resume)
            # A partial transfer from another source may have a bad prefix.
            # Discard it and allow one clean origin request within the same budget.
            retry = _transient(exc) or (offset and isinstance(exc, InvalidPackage) and previous > 0)
            if attempt >= previous + attempts or not retry or urlsplit(url).query or monotonic() >= deadline:
                exc.attempts = attempt
                exc.update_stage = 'check' if small else 'verify' if isinstance(exc, InvalidPackage) else 'download'
                raise
        finally:
            part.unlink(missing_ok=True)
