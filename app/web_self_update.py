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
from .web_releases import ReleaseBusy, ReleaseError, ReleaseLimited, WebReleaseChecks


_BEIJING = timezone(timedelta(hours=8))


class WebConflict(Exception):
    """Only messages from fixed strings in this module may cross the HTTP boundary."""


def scheduled_slot(now: datetime) -> str:
    local = now.astimezone(_BEIJING)
    return local.strftime('%Y%m%d%H') if local.hour in (4, 22) and local.minute == 0 else ''


class WebSelfUpdate:
    def __init__(self, root: Path, runner, *, busy=lambda: False, core_checking=lambda: False):
        self._file = root / 'data' / 'web_update.json'
        self._runner, self._busy = runner, busy
        self._core_checking = core_checking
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

    def outcome(self, phase: str) -> None:
        self._phase, self._message = phase, OUTCOMES[phase]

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

    def _restriction(self) -> str:
        if self._damaged:
            return 'Web 更新配置损坏，已停用；请在服务器核查原件。'
        if not self._auth:
            return '请先为 Web 服务启用访问令牌，才能保存设置或安装。'
        if not self._managed:
            return '当前不是独立托管的发行实例，只能检查版本，不能在线安装。'
        if self._active:
            return 'Web 正在检查或维护。'
        if self._instance == 'production' and self.config['channel'] != 'stable':
            return '正式实例只允许稳定渠道，请重新保存。'
        if not self._snapshot or monotonic() >= self._valid_until:
            return '请先检查 Web 版本；检查结果 30 分钟内有效。'
        candidate = self._candidate
        if not candidate or candidate['comparison'] != 'newer':
            return '当前渠道没有可安装的更高版本。'
        if not compatible(WEB_VERSION, candidate['tag'], self._instance):
            return '跨系列或非发行版本请由管理员离线升级。'
        if not candidate.get('asset'):
            return '发行缺少唯一的标准 ZIP 与 GitHub SHA-256，不能在线安装。'
        if self._runner.is_running() or self._runner.guard.blocked or self._busy():
            return '任务、复核、远控、核心维护或近期定时派发尚未结束，请稍后再试。'
        return ''

    def state(self) -> dict:
        reason = self._restriction()
        return dict(current=WEB_VERSION, instance=self._instance, managed=bool(self._managed),
                    allow_preview=self._instance != 'production', can_configure=self._auth and not self._damaged,
                    revision=self._revision, config=self.config.copy(), snapshot=self._snapshot,
                    checking=self._checking, checked_reason=self._reason, reason=reason, can_install=not reason,
                    phase=self._phase, message=self._message)

    def _authorize(self, revision: str) -> None:
        if not self._auth or self._damaged or self._active or self._revision != revision:
            raise WebConflict('当前状态已变化或不允许维护，请重新读取 Web 更新设置。')

    def configure(self, revision: str, config: dict) -> dict:
        self._authorize(revision)
        config = settings(config)
        if ((self._instance == 'production' and config['channel'] != 'stable')
                or (config['auto_install'] and not self._managed)):
            raise WebConflict('实例不支持此渠道或无人值守安装。')
        try:
            if (settings(document(self._file)) if backup._stat(self._file) else DEFAULTS) != self.config:
                raise WebConflict('配置已由外部修改，请重启后重新确认。')
            save(self._file, config)
        except (OSError, ValueError):
            raise WebConflict('无法验证或保存 Web 更新配置，请检查权限与原文件。') from None
        self.config = config
        self._revision = uuid4().hex
        return self.state()

    async def check(self, reason='manual') -> dict:
        if self._active:
            raise ReleaseBusy
        self._checking = True
        self._revision = uuid4().hex
        self._reason = reason
        self._valid_until = 0
        try:
            snapshot = await asyncio.wait_for(asyncio.to_thread(self._checks.check), timeout=15)
            self._snapshot = snapshot
            self._valid_until = monotonic() + 1800
            self._message = OUTCOMES.get(self._phase, '')
            return snapshot
        except (ReleaseError, TimeoutError) as exc:
            self._snapshot = None
            self._message = ('Web 检查过于频繁，请稍后重试。' if isinstance(exc, ReleaseBusy) else
                             'GitHub 已拒绝或限流。' if isinstance(exc, ReleaseLimited) else
                             'Web 检查超时。' if isinstance(exc, TimeoutError) else '未取得完整的 Web 发行列表。')
            raise
        finally:
            self._checking = False
            self._revision = uuid4().hex

    def install(self, revision: str, tag: str, sha256: str, *, automatic=False) -> dict:
        self._authorize(revision)
        blocked = self._restriction()
        if blocked:
            raise WebConflict(blocked)
        candidate = self._candidate
        if tag != candidate['tag'] or sha256 != candidate['asset']['sha256']:
            raise WebConflict('目标版本或摘要已变化，请重新检查并确认。')
        if automatic and (not self.config['auto_install'] or not self._managed.approved(tag, sha256)):
            raise WebConflict('已发现新版；缺少本实例对该版本和摘要的一次性预授权，未自动安装。')
        self._revision = uuid4().hex
        self._phase, self._message = 'downloading', '正在下载并校验 Web 发行包，尚未切换。'
        self._download = asyncio.create_task(self._stage(tag, candidate['asset'].copy(), automatic))
        return self.state()

    async def _stage(self, tag, asset, automatic):
        reserved = False
        try:
            from .web_assets import download_release
            raw = await asyncio.wait_for(asyncio.to_thread(download_release, tag, asset), 70)
            await asyncio.to_thread(self._managed.prepare, WEB_VERSION, tag, asset['sha256'], automatic, raw)
            # Downloads never take the device lock. Re-check and reserve in the same
            # event-loop turn as the handoff; a task may have started meanwhile.
            if self._stopping or self._busy() or not self._runner.begin_maintenance():
                raise WebConflict('下载后发现任务或维护冲突，已取消安装，不会在空闲时补装。')
            reserved = True
            self._restart()
            self._phase, self._message = 'restarting', '已校验，正在停服备份并切换 Web。重连后请核对结果。'
        except Exception as exc:
            if reserved:
                self._runner.end_maintenance()
            self._phase = 'failed'
            self._message = str(exc) if isinstance(exc, WebConflict) else '下载、校验或交接失败，未切换 Web 程序。'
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
                self.install(revision, candidate['tag'], candidate.get('asset', {}).get('sha256'), automatic=True)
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
