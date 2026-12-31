"""Delivery of explicitly subscribed summaries. No execution or device APIs.

Poll after the runner has settled its report, not on the earlier complete/error
webhook. Only observe new terminal evidence; never replay a backlog on startup.
"""
from __future__ import annotations

import asyncio
import hashlib
from datetime import datetime, timedelta, timezone

from .daily_overview import daily_overview, run_clock_valid
from .daily_schedule import dispatch_clock_valid, game_window
from .execution_ledger import profile_identity
from .notice_claims import NoticeClaimError, NoticeClaims
from .notifications import NotificationService, ReportPolicy
from .queue_rules import game_day
from .report_text import anomaly_text, daily_text, quiet_text
from .schedule_policy import validate_minute_key
from .slot_binding import SchedulerConflict


_DISPATCH = {'expired': '已错过单次定时', 'conflict': '同分钟冲突，已跳过', 'busy': '已有任务运行，已跳过',
             'launch_failed': '容器启动失败', 'review': '需复核', 'policy_rejected': '策略拒绝派发',
             'error': '派发异常', 'cancelled': '派发已取消', 'missing_profile': '未找到配置，已跳过'}
_MAX_DELAY = timedelta(seconds=120)


def digest_due(profile, now: datetime) -> bool:
    client = profile.adb.client_type
    start, _ = game_window(client, game_day(client, now))
    return timedelta(minutes=5) <= now - start < timedelta(minutes=10)


def _dispatches(scheduler, name: str) -> dict:
    if scheduler is None:
        return {}
    scheduler.check_readable()
    return {(validate_minute_key(r['scheduled_at']), r['slot_index']): r['status'] for r in reversed(scheduler.history)
            if r['profile_name'] == name and r['status'] in _DISPATCH
            and type(r['slot_index']) is int and 0 <= r['slot_index'] < 2147483647}


class ReportDelivery:
    """One poller per service process, completely independent of the scheduler."""
    def __init__(self, notices: NotificationService, claims: NoticeClaims, store, runner, scheduler, progress, events,
                 *, clock=None):
        self._notices, self._claims, self._store = notices, claims, store
        self._runner, self._scheduler, self._progress, self._events = runner, scheduler, progress, events
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._task = None
        self._warning = None
        self._reset()

    def _reset(self):
        self._policy = self._last = None
        self._dispatch = None
        self._finished = None
        self._recent = set()

    def _warn(self, message: str):
        if self._warning != message:
            self._warning = message
            self._events.emit('notification.report.paused', message, level='warning')

    def _profile(self, policy: ReportPolicy):
        profile = self._store.load(policy.name)
        if profile.name != policy.name or profile_identity(profile) != policy.identity:
            raise ValueError('report source changed')
        return profile

    def _quiet(self, policy, now, observed_at=None):
        identity = policy.identity
        run = self._runner.reports.latest(identity)
        if not run or run['status'] != 'running' or run['simulated']:
            return None
        ledger = self._runner.ledger
        receipts = ledger.run_summary(identity, run['id']) if ledger else None
        hint = self._progress.hint(identity, now, run, receipts, fixed_minutes=policy.quiet_after_minutes,
                                   observed_at=observed_at)
        return dict(hint, run_id=run['id']) if hint else None

    def _advance(self, policy, now):
        if self._scheduler is None:
            return None
        # Move on the UTC timeline, then use the scheduler's host-local minute.
        target = (now.astimezone(timezone.utc) + timedelta(minutes=policy.advance_minutes)).astimezone()
        try:
            slot = self._scheduler.upcoming_slot(target.replace(tzinfo=None), policy.name)
        except SchedulerConflict:
            return None
        if not slot:
            return None
        at, index = slot
        key = hashlib.sha256(f'{at}:{index}'.encode('ascii')).hexdigest()[:32]
        message = f'定时 #{index+1} 计划于主机时间 {at} 开始，约 {policy.advance_minutes} 分钟后执行。实际启动以派发结果为准。'
        return 'advance', key, message

    def _candidates(self, policy, profile, now):
        contiguous = (self._policy == policy and timedelta() <= now - self._last <= _MAX_DELAY)
        previous, old = self._last, self._dispatch
        self._last, self._policy = now, policy
        try:
            self._dispatch = _dispatches(self._scheduler, policy.name) if 'dispatch' in policy.kinds else {}
        except SchedulerConflict:
            # Missing scheduling evidence must not suppress genuine run issues.
            self._dispatch = None
        rows = self._runner.reports.retained(policy.identity) if 'anomaly' in policy.kinds else None
        finished = self._finished
        self._finished = {r['id'] for r in rows if r['status'] != 'running'} if rows is not None else None
        if not contiguous:
            self._recent.clear()
        if 'advance' in policy.kinds and (advance := self._advance(policy, now)):
            yield advance
        if 'daily' in policy.kinds and digest_due(profile, now):
            summary = daily_overview(profile, self._runner, None, now, previous=True)
            yield 'daily', summary['day'], daily_text(summary)
        if 'quiet' in policy.kinds:
            hint = self._quiet(policy, now)
            if hint:
                yield 'quiet', hint['run_id'], quiet_text(hint)
        if not contiguous:
            return
        if rows and finished is not None:
            ledger = self._runner.ledger
            for row in rows:
                if row['id'] in finished or row['simulated'] or not row['ended_at'] or row['status'] == 'running':
                    continue
                end = datetime.fromisoformat(row['ended_at'])
                if previous <= end <= now and run_clock_valid(row, profile.adb.client_type, now):
                    receipts = ledger.run_summary(policy.identity, row['id']) if ledger else None
                    yield 'anomaly', row['id'], anomaly_text(row, receipts)
        if old is None or self._dispatch is None:
            return
        for (at, index), status in self._dispatch.items():
            # Remember contradictory entries in the observation baseline, not in the
            # delivery journal. A clock catching up is not a new dispatch event.
            if (at, index) in old or not dispatch_clock_valid(at, status, now):
                continue
            key = hashlib.sha256(f'{at}:{index}'.encode('ascii')).hexdigest()[:32]
            # No identity can be inferred for a slot that did not start.
            yield 'dispatch', key, f'同名配置的定时 #{index+1}（主机 {at}）：{_DISPATCH[status]}。请核对定时记录，不会自动补跑。'

    async def _current(self, policy, kind, key, message, observed_at):
        if self._notices.report_policy() != policy:
            return False
        profile = await asyncio.to_thread(self._profile, policy)
        current = self._clock()
        if not timedelta() <= current - observed_at <= _MAX_DELAY:
            return False
        if kind == 'daily':
            return digest_due(profile, current)
        if kind == 'advance':
            return self._advance(policy, current) == (kind, key, message)
        if kind == 'quiet':
            hint = self._quiet(policy, current, observed_at)
            return bool(hint and hint['run_id'] == key and quiet_text(hint) == message)
        return True

    async def poll(self):
        policy = self._notices.report_policy()
        if not policy:
            self._reset()
            self._warning = None
            return
        try:
            profile = await asyncio.to_thread(self._profile, policy)
            if self._notices.report_policy() != policy:
                self._reset()
                return
            now = self._clock()
            candidates = list(self._candidates(policy, profile, now))
            self._recent.intersection_update((kind, key) for kind, key, _ in candidates)
            for kind, key, message in candidates:
                if not message or (kind, key) in self._recent:
                    continue
                if self._notices.report_policy() != policy or not timedelta() <= self._clock() - now <= _MAX_DELAY:
                    return
                # Claim before any external call, even if a channel later fails.
                repeat = policy.quiet_repeat_minutes if kind == 'quiet' else 0
                fresh = await asyncio.to_thread(self._claims.claim, kind, policy.identity, key, now,
                                                quiet_repeat_minutes=repeat)
                if not repeat:
                    self._recent.add((kind, key))
                if not fresh:
                    continue
                # Sequential fan-out: revalidate just before EACH destination.
                await self._notices.dispatch_report(policy, kind, message,
                    check=lambda: self._current(policy, kind, key, message, now))
            self._warning = None
        except NoticeClaimError:
            self._reset()
            self._warn('无法安全写入通知防重记录，请保留原件并检查本地存储和主机时间。未发送本条通知。')
        except Exception:
            self._reset()
            self._warn('订阅通知暂不可用，请核对配置来源、定时记录及本地防重文件。不会补发往期异常。')

    async def _loop(self):
        while True:
            await self.poll()
            await asyncio.sleep(30)

    def start(self):
        if not self._task or self._task.done():
            self._task = asyncio.create_task(self._loop())

    async def stop(self):
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        self._task = None
        self._reset()
