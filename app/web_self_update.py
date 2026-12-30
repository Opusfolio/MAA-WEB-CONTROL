"""Web-only update policy. No MaaCore settings, package cache, proxies or credentials."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from time import monotonic
from uuid import uuid4

from . import backup
from .version import WEB_VERSION
from .web_managed import DEFAULTS, OUTCOMES, Managed, compatible, document, save, settings
from .web_preflight import Preflight
from .web_releases import ReleaseBusy, ReleaseError, ReleaseLimited, ReleaseProxyError, WebReleaseChecks, _valid_asset


_BEIJING = timezone(timedelta(hours=8))
_TRANSFER_STAGES = {'input': '发行包参数', 'api': 'GitHub 资产接口', 'redirect': '下载重定向',
                    'cdn': 'GitHub 资产 CDN', 'verify': '发行包校验'}
_TRANSFER_ERRORS = {
    'invalid': ('invalid_response', '附件或重定向不符合安全要求，请重新检查版本。'),
    'proxy': ('policy', 'Web 更新代理配置无效，请由管理员核对 MAA_WEB_UPDATE_PROXY。'),
    'timeout': ('timeout', '连接或读取超时，请检查服务端网络。'),
    'deadline': ('timeout', '超过下载总时限，请检查服务端网络后重试。'),
    'network': ('network', '连接失败或传输中断，请检查服务端网络。'),
    'tls': ('network', 'TLS 连接失败，请检查服务器时间与证书。'),
    'limited': ('rate_limited', '请求被拒绝或限流，请稍后重试。'),
    'http': ('http', '服务返回非预期 HTTP 状态，请稍后重试。'),
    'response': ('invalid_response', '下载响应不完整或格式不符，请重新检查版本。'),
    'verify': ('invalid_package', '发行包摘要、版本或内容不符，请核对发行来源。'),
}


def _download_failure(exc: Exception) -> tuple[str, dict]:
    from .web_mirror import MirrorMismatch
    if isinstance(exc, MirrorMismatch):
        return ('Gitee 镜像与 GitHub 发行包校验不符，已停止安装。请核对标签同步状态。',
                dict(stage='verify', reason='invalid_package'))
    if isinstance(exc, ReleaseProxyError):
        return (_TRANSFER_ERRORS['proxy'][1], dict(stage='download', reason='policy'))
    # Never forward an exception, arbitrary labels or a signed redirect URL.
    source = getattr(exc, 'stage', '')
    category = getattr(exc, 'category', '')
    if not isinstance(source, str):
        source = ''
    if not isinstance(category, str) or category not in _TRANSFER_ERRORS:
        category = ('deadline' if isinstance(exc, TimeoutError) else
                    'limited' if isinstance(exc, ReleaseLimited) else '')
    reason, detail = _TRANSFER_ERRORS.get(category, ('unknown', '下载或校验失败，请重新检查版本。'))
    if source == 'input' and category == 'invalid':
        reason = 'invalid_package'
    stage = 'verify' if source == 'verify' or category == 'verify' else 'download'
    status, attempts = getattr(exc, 'status', None), getattr(exc, 'attempts', None)
    if type(status) is not int or not 100 <= status <= 599:
        status = None
    if type(attempts) is not int or not 0 <= attempts <= 2:
        attempts = None
    label = _TRANSFER_STAGES.get(source, 'Web 下载')
    if status:
        label += f'（HTTP {status}）'
    if attempts:
        label += f'，已尝试 {attempts} 次'
    return (f'{label}：{detail}未切换 Web 程序。',
            dict(stage=stage, reason=reason, http_status=status, attempts=attempts))


class WebConflict(Exception):
    """Only fixed local diagnostics may cross the HTTP boundary."""


def scheduled_slot(now: datetime) -> str:
    local = now.astimezone(_BEIJING)
    return local.strftime('%Y%m%d%H') if local.hour in (4, 22) and local.minute == 0 else ''


class WebSelfUpdate:
    # Explicit manual discovery remains available on ordinary, non-managed starts.
    can_check = True

    def __init__(self, root: Path, runner, *, busy=lambda: False, core_checking=lambda: False,
                 history=None, window=None):
        self._file = root / 'data' / 'web_update.json'
        self._runner, self._busy = runner, busy
        self._core_checking = core_checking
        self._history, self._window = history, window
        self._checks = WebReleaseChecks()
        self._managed: Managed | None = None
        self._restart = None
        self._timer = self._download = None
        self._checking = False
        self._stopping = False
        self._slot = self._reason = self._message = ''
        self._phase = 'idle'
        self._revision = uuid4().hex
        self._snapshot = None
        self._valid_until = 0.0
        self._auth = bool(os.environ.get('MAA_WEB_ACCESS_TOKEN', '').strip())
        self.config = DEFAULTS.copy()
        self._source = 'github'
        self._damaged = False
        try:
            if backup._stat(self._file):
                self.config = settings(document(self._file))
        except (OSError, ValueError):
            self._damaged = True

    def attach(self, managed: Managed, restart) -> None:
        managed.verify()
        if managed.root != self._file.parent.parent:
            raise ValueError('维护实例不匹配。')
        self._managed, self._restart = managed, restart
        try:
            self._source = managed.download_source()
        except (OSError, ValueError):
            self._damaged = True

    def outcome(self, phase: str) -> None:
        self._phase, self._message = phase, OUTCOMES[phase]
        if self._history is not None and phase != 'idle':
            # web_worker holds this event-loop turn until the supervisor commits.
            # Writing sooner would invalidate its read-only checkpoint comparison.
            asyncio.get_running_loop().call_soon(self._history.reconcile_web, phase, WEB_VERSION)

    def _begin(self, action, trigger, target=''):
        if self._history is not None:
            return self._history.begin('web', action, trigger=trigger, current=WEB_VERSION, target=target)

    def _finish(self, record, status, **result):
        if record:
            self._history.finish(record, status, **result)

    @property
    def managed(self) -> bool:
        return self._managed is not None

    @property
    def _instance(self):
        return self._managed.instance if self._managed else 'standalone'

    @property
    def _active(self):
        return self._checking or self._stopping or self._phase in ('downloading', 'restarting')

    @property
    def _candidate(self):
        return (self._snapshot or {}).get(self.config['channel'])

    def _release_issue(self) -> tuple[str, str]:
        if self._instance == 'production' and self.config['channel'] != 'stable':
            return '正式实例只允许稳定渠道，请重新保存。', 'policy'
        if not self._snapshot or monotonic() >= self._valid_until:
            return '请先检查 Web 版本；检查结果 30 分钟内有效。', 'unavailable'
        candidate = self._candidate
        if not candidate or candidate.get('comparison') != 'newer':
            return '当前渠道没有可安装的更高版本。', 'no_update'
        if self.managed and not compatible(WEB_VERSION, candidate.get('tag'), self._instance):
            return '跨系列或非发行版本请由管理员离线升级。', 'policy'
        if not _valid_asset(candidate.get('asset')):
            return '发行缺少唯一的标准 ZIP 与 GitHub SHA-256，不能在线安装。', 'no_package'
        return '', ''

    def _preflight(self, *, staging=False) -> Preflight:
        view = Preflight()
        view.add('更新配置', not self._damaged, '配置可用。' if not self._damaged else
                 'Web 更新配置损坏，已停用；请在服务器核查原件。')
        view.add('访问令牌', self._auth, '已启用内置鉴权。' if self._auth else
                 '请先为 Web 服务启用访问令牌，才能保存设置或安装。')
        view.add('独立托管', self.managed, '由独立服务托管。' if self.managed else
                 '当前不是独立托管的发行实例，只能检查版本，不能在线安装。')
        view.directories(self._managed)
        active = self._stopping or (not staging and self._active)
        view.add('Web 服务', not active, 'Web 正在检查或维护。' if active else '可进行维护。',
                 'stopping' if self._stopping else 'busy')
        message, reason = self._release_issue()
        view.add('渠道与发行包', not message, message or '候选版本与附件信息符合安装要求。', reason)
        view.window(self._window)
        try:
            busy = self._runner.is_running() or self._runner.guard.blocked or self._busy()
        except Exception:
            view.add('任务与维护冲突', False, '无法核对当前任务与维护状态，已暂停安装。', 'unavailable')
        else:
            view.add('任务与维护冲突', not busy, '任务、复核、远控、核心维护或近期定时派发尚未结束，请稍后再试。'
                     if busy else '未发现冲突。', 'busy')
        return view

    def state(self) -> dict:
        view = self._preflight()
        config = dict(self.config, source=self._source) if self.managed else self.config.copy()
        return dict(current=WEB_VERSION, instance=self._instance, managed=bool(self._managed),
                    allow_preview=self._instance != 'production', can_configure=self._auth and not self._damaged,
                    revision=self._revision, config=config, snapshot=self._snapshot,
                    checking=self._checking, checked_reason=self._reason, can_check=self.can_check,
                    reason=view.message, can_install=not view.message, preflight=view.public(),
                    phase=self._phase, message=self._message)

    def _authorize(self, revision: str) -> None:
        if not self._auth or self._damaged or self._active or self._revision != revision:
            raise WebConflict('当前状态已变化或不允许维护，请重新读取 Web 更新设置。')

    def configure(self, revision: str, config: dict) -> dict:
        self._authorize(revision)
        source = self._source
        if self._managed and isinstance(config, dict) and 'source' in config:
            config = config.copy()
            source = config.pop('source')
            if source not in ('github', 'gitee'):
                raise ValueError('不支持的 Web 下载源。')
        config = settings(config)
        if ((self._instance == 'production' and config['channel'] != 'stable')
                or (config['auto_install'] and not self._managed)):
            raise WebConflict('实例不支持此渠道或无人值守安装。')
        try:
            if (settings(document(self._file)) if backup._stat(self._file) else DEFAULTS) != self.config:
                raise WebConflict('配置已由外部修改，请重启后重新确认。')
            if self._managed:
                self._managed.verify()
                if self._managed.download_source() != self._source:
                    raise WebConflict('下载源已由外部修改，请重启后重新确认。')
            if source != self._source:
                path = self._managed.workspace / 'download-source.json'
                save(path, {'source': source})
                try:
                    if config != self.config:
                        save(self._file, config)
                except (OSError, ValueError):
                    save(path, {'source': self._source})
                    raise
            else:
                save(self._file, config)
        except (OSError, ValueError):
            raise WebConflict('无法验证或保存 Web 更新配置，请检查权限与原文件。') from None
        self.config = config
        self._source = source
        self._revision = uuid4().hex
        return self.state()

    async def check(self, reason='manual') -> dict:
        if self._active:
            raise ReleaseBusy
        if reason != 'manual' and (reason not in ('startup', 'scheduled') or not self._auth or self._damaged):
            raise WebConflict('不允许自动检查 Web 更新。')
        record = self._begin('check', reason)
        self._checking = True
        self._revision = uuid4().hex
        self._reason = reason
        self._valid_until = 0
        try:
            snapshot = await asyncio.wait_for(asyncio.to_thread(self._checks.check), timeout=15)
            self._snapshot = snapshot
            self._valid_until = monotonic() + 1800
            self._message = OUTCOMES.get(self._phase, '')
            candidate = self._candidate or {}
            self._finish(record, 'ok', stage='check', target=candidate.get('tag', ''),
                         reason='no_update' if candidate.get('comparison') in (None, 'same', 'older') else '')
            return snapshot
        except asyncio.CancelledError:
            self._snapshot = None
            self._finish(record, 'interrupted', stage='check', reason='cancelled')
            raise
        except Exception as exc:
            self._snapshot = None
            if isinstance(exc, ReleaseBusy):
                issue, self._message = 'busy', 'Web 检查过于频繁，请稍后重试。'
            elif isinstance(exc, ReleaseProxyError):
                issue, self._message = _TRANSFER_ERRORS['proxy']
            elif isinstance(exc, ReleaseLimited):
                issue, self._message = 'rate_limited', 'GitHub 已拒绝或限流。'
            elif isinstance(exc, TimeoutError):
                issue, self._message = 'timeout', 'Web 检查超时。'
            else:
                issue, self._message = 'invalid_response', '未取得完整的 Web 发行列表。'
            self._finish(record, 'blocked' if issue == 'busy' else 'failed', stage='check', reason=issue)
            if not isinstance(exc, (ReleaseError, TimeoutError)):
                raise ReleaseError from None
            raise
        finally:
            self._checking = False
            self._revision = uuid4().hex

    def install(self, revision: str, tag: str, sha256: str, *, automatic=False) -> dict:
        self._authorize(revision)
        view = self._preflight()
        candidate = self._candidate
        if not view.message and (tag != candidate['tag'] or sha256 != candidate['asset']['sha256']):
            raise WebConflict('目标版本或摘要已变化，请重新检查并确认。')
        record = self._begin('install', 'automatic' if automatic else 'manual', (candidate or {}).get('tag', ''))
        if view.message:
            self._finish(record, 'blocked', stage='install', reason=view.reason)
            raise WebConflict(view.message)
        if automatic and (not self.config['auto_install'] or not self._managed.approved(tag, sha256)):
            self._finish(record, 'blocked', stage='install', reason='approval')
            raise WebConflict('已发现新版；缺少本实例对该版本和摘要的一次性预授权，未自动安装。')
        self._revision = uuid4().hex
        self._phase = 'downloading'
        self._message = ('正在从 Gitee 获取版本标签并核对 GitHub 发行包摘要。'
                         if self._source == 'gitee' else '正在下载并校验 Web 发行包，尚未切换。')
        self._download = asyncio.create_task(self._stage(tag, candidate['asset'].copy(), automatic, record))
        # A shutdown can cancel the task before its coroutine even starts.
        self._download.add_done_callback(lambda task: self._cancelled(task, record))
        return self.state()

    def _cancelled(self, task, record):
        if task.cancelled():
            self._phase, self._message = 'failed', 'Web 安装已中断，未切换程序。'
            self._revision = uuid4().hex
            self._finish(record, 'interrupted', stage='download', reason='cancelled')

    async def _transfer(self, tag, asset):
        from .web_assets import DOWNLOAD_TIMEOUT, download_release
        if self._source == 'github':
            return await asyncio.to_thread(download_release, tag, asset)
        from .web_mirror import MirrorUnavailable, download_mirror
        deadline = monotonic() + DOWNLOAD_TIMEOUT
        try:
            return await asyncio.to_thread(download_mirror, tag, asset)
        except MirrorUnavailable:
            self._message = 'Gitee 镜像暂不可用，正在从 GitHub 下载同一发行包。'
        return await asyncio.to_thread(download_release, tag, asset, deadline=deadline)

    async def _stage(self, tag, asset, automatic, record):
        reserved = False
        stage = 'download'
        try:
            from .web_assets import DOWNLOAD_TIMEOUT
            raw = await asyncio.wait_for(self._transfer(tag, asset), DOWNLOAD_TIMEOUT + 10)
            stage = 'handoff'
            view = self._preflight(staging=True)
            if not view.message:
                await asyncio.to_thread(self._managed.prepare, WEB_VERSION, tag, asset['sha256'], automatic, raw)
                view = self._preflight(staging=True)
            # Downloads never take the device lock. Re-check and reserve in the same
            # event-loop turn as the handoff; a task may have started meanwhile.
            if view.message or not self._runner.begin_maintenance():
                self._phase = 'failed'
                self._message = (view.message or '任务或维护冲突。') + '下载后已取消安装，不会在空闲时补装。'
                self._finish(record, 'blocked', stage=stage, reason=view.reason or 'busy')
                return
            reserved = True
            self._restart()
        except Exception as exc:
            if reserved:
                self._runner.end_maintenance()
            self._phase = 'failed'
            if stage == 'download':
                self._message, failure = _download_failure(exc)
                self._finish(record, 'failed', **failure)
            else:
                self._message = 'Web 交接失败，未切换程序。请检查实例授权、目录权限与可用空间。'
                issue = ('permission' if isinstance(exc, PermissionError) else
                         'storage' if isinstance(exc, OSError) else 'unknown')
                self._finish(record, 'failed', stage=stage, reason=issue)
        else:
            self._phase, self._message = 'restarting', '已校验，正在停服备份并切换 Web。重连后请核对结果。'
            self._finish(record, 'pending_restart', stage='handoff')
        finally:
            self._revision = uuid4().hex

    async def tick(self, now: datetime, *, startup=False) -> None:
        if not self._auth or self._damaged or self._stopping:
            return
        slot = scheduled_slot(now)
        scheduled = self.config['scheduled'] and slot and slot > self._slot
        if not scheduled and not (startup and self.config['startup']):
            return
        if scheduled:
            self._slot = slot
        if startup and self._phase in ('failed', 'rolled_back'):
            # Do not immediately repeat a failed handoff, even when a matching
            # automatic approval also exists for a manual request.
            return
        try:
            await self.check('startup' if startup and self.config['startup'] else 'scheduled')
            candidate = self._candidate
            if self.config['auto_install'] and candidate and candidate['comparison'] == 'newer':
                # On CN servers both discovery timers share the same minute. Allow
                # a concurrent read-only core check to finish, never wait out a
                # running game task or queue an install against changed consent.
                revision = self._revision
                for _ in range(30):
                    if not self._core_checking() or self._runner.is_running() or self._runner.guard.blocked:
                        break
                    await asyncio.sleep(1)
                    if revision != self._revision or self._stopping:
                        return
                self.install(revision, candidate['tag'], (candidate.get('asset') or {}).get('sha256'), automatic=True)
        except (ReleaseError, TimeoutError):
            pass  # check() records a redacted failure. Never install from a previous snapshot.
        except WebConflict as exc:
            self._message = str(exc)

    async def _loop(self):
        startup = True
        while not self._stopping:
            await self.tick(datetime.now(timezone.utc), startup=startup)
            startup = False
            await asyncio.sleep(20)

    def start(self):
        if self._timer is None or self._timer.done():
            self._stopping = False
            self._timer = asyncio.create_task(self._loop())

    async def stop(self):
        self._stopping = True
        for task in (self._timer, self._download):
            if task and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
