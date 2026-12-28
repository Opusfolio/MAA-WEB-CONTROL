"""One scheduled run, one login repair. No log scraping or persisted retry queue."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Iterator

from .callback_privacy import offline_stop
from .models import AppendCall, EventRecord, Profile
from .queue_rules import game_day
from .resource_paths import CLIENT_OPTIONS, normalize_client_type
from .startup_policy import configured_account


DAILY_CHAINS = frozenset({'Recruit', 'Infrast', 'Fight', 'Mall', 'Award'})


def daily_chain(call: AppendCall) -> bool:
    return call.type in DAILY_CHAINS and call.params.get('enable', True) is True


@dataclass
class ScheduledLogin:
    wake: AppendCall
    day: date
    used: bool = False
    interrupted: bool = False

    @classmethod
    def for_queue(cls, profile: Profile, calls: list[AppendCall], now: datetime) -> ScheduledLogin | None:
        # Do not introduce a login into a queue without an authorised wake-up,
        # reuse an account selector, or carry over update/host retry commands.
        if not calls or calls[0].type != 'StartUp' or configured_account(profile):
            return None
        first = calls[0]
        client = normalize_client_type(profile.adb.client_type)
        if (client not in {item['value'] for item in CLIENT_OPTIONS} or first.params.get('client_type') != client
                or first.params.get('enable', True) is not True or first.params.get('account_name')
                or any(c.type == 'StartUp' for c in calls[1:])):
            return None
        wake = AppendCall(task_id=first.task_id, type='StartUp', params={'client_type': client, 'start_game_enabled': False})
        return cls(wake, game_day(client, now))

    @staticmethod
    def groups(calls: list[AppendCall]) -> Iterator[list[AppendCall]]:
        # Core can already be running the *next* chain by the time a failure
        # reaches Python. Never append the suffix behind a recoverable item.
        start = 0
        for i, call in enumerate(calls):
            if daily_chain(call):
                if i > start:
                    yield calls[start:i]
                yield [call]
                start = i + 1
        if start < len(calls):
            yield calls[start:]


def _entry(call: AppendCall) -> str | None:
    p = call.params
    if call.type == 'Recruit':
        return 'RecruitBegin'
    if call.type == 'Infrast':
        return 'InfrastBegin'
    if call.type == 'Fight' and p.get('stage') and not str(p['stage']).lower().startswith('ssreopen'):
        return 'StageBegin'  # Never LastOrCurBattleBegin, FightBegin or a battle in progress.
    if call.type == 'Mall':
        if p.get('visit_friends', True):
            return 'VisitBegin'
        if not p.get('credit_fight'):
            return 'MallBegin'
    if call.type == 'Award':
        if p.get('award', True):
            return 'AwardBegin'
        if p.get('mail'):
            return 'MailBegin'
    return None


class ChainReceipt:
    """Bound to one dispatched native ID, after the adapter's generation filter.

    A Stop only ends a ProcessTask. Require a matching chain failure and drain;
    any non-entry work, before *or after* a hit, permanently vetoes replay.
    Keep no OCR, templates, account text or event history.
    """
    def __init__(self):
        self.kind = ''
        self.entry = None
        self.core_id: int | None = None
        self.started = self.drained = self.offline = False
        self.terminal = None
        self.valid = self.clean = True
        self._phase = 'begin'
        self._wrapped = self._closed = False
        self._flag_failed = False
        self._stage = None

    def bind(self, core_id: int, call: AppendCall) -> None:
        # Bind the actual native call, after the day's Mall limits were applied.
        self.core_id, self.kind, self.entry = core_id, call.type, _entry(call)
        if self.entry == 'StageBegin':
            self._stage = call.params['stage']

    def confirmed(self, terminal: int) -> bool:
        return self.valid and self.started and self.drained and self.terminal == terminal

    @property
    def replayable(self) -> bool:
        return (self.confirmed(10000) and self.offline and self.clean and self._phase == 'stopped'
                and (not self._wrapped or self._closed))

    def observe(self, event: EventRecord) -> None:
        if event.type != 'maa.callback' or not isinstance(event.detail, dict):
            return
        msg, outer = event.detail.get('message'), event.detail.get('details')
        if type(msg) is not int or not isinstance(outer, dict):
            self.valid = False
            return
        if msg == 3:
            ids = outer.get('finished_tasks')
            last = outer.get('taskid', self.core_id)
            if (self.drained or not self.terminal or type(last) is not int or last != self.core_id
                    or ids != [last] or type(ids[0]) is not int
                    or outer.get('taskchain', self.kind) != self.kind):
                self.valid = False
            self.drained = True
            return
        if msg < 10000:
            return  # Connection faults are handled by CallbackBarrier / RunGuard.
        if (type(outer.get('taskid')) is not int or outer['taskid'] != self.core_id
                or outer.get('taskchain') != self.kind or self.terminal or self.drained):
            self.valid = False
            return
        if msg == 10001:
            if self.started or outer.get('details', {}) != {} or 'error' in outer or 'what' in outer:
                self.valid = False
            self.started = True
        elif not self.started:
            self.valid = False
        elif msg in (10000, 10002, 10004):
            self.terminal = msg
            if outer.get('details', {}) != {} or 'error' in outer or 'what' in outer:
                self.valid = False  # Native exception, not an ordinary TaskChainError.
        elif self.kind != 'StartUp':
            self._observe_entry(msg, outer)

    def _observe_entry(self, msg: int, outer: dict) -> None:
        sub, detail = outer.get('subtask'), outer.get('details', {})
        prefix = {'VisitBegin': 'Visit', 'MailBegin': 'Mail'}.get(self.entry, self.kind)
        # AbstractTask normally strips the prefix. Never match a substring or
        # OfflineConfirmImpl / OfflineConfirmAfterBattle / a log message.
        hit = offline_stop(msg, outer) and detail['task'] in ('OfflineConfirm', f'{prefix}@OfflineConfirm')
        if hit:
            self.offline = True
        if (not isinstance(detail, dict) or 'what' in outer or 'error' in outer or 'error' in detail
                or self._closed or not self.clean):
            self.clean = False
            return
        first, previous = outer.get('first'), outer.get('pre_task')
        task, action = detail.get('task'), detail.get('action')
        if self._stage and self._phase in ('stopped', 'navigation'):
            # A Stop ends only StageBegin. Core may still try to *find* the
            # stage. Require a failed navigation, with no clicks or battle work.
            if sub == 'StageNavigationTask' and not detail:
                if msg == 20001 and self._phase == 'stopped':
                    self._phase = 'navigation'
                    return
                if msg == 20000 and self._phase == 'navigation':
                    self._closed, self._phase = True, 'stopped'
                    return
            if (self._phase == 'navigation' and sub == 'ProcessTask' and previous == ''
                    and isinstance(first, list) and len(first) == 1 and isinstance(first[0], str)):
                route = first[0] == self._stage or re.fullmatch(r'Episode[0-9]{1,2}', first[0])
                if msg == 20000 and not detail and (route or first[0] in ('LastBattleStageName', 'ToChapterNew@StageTheme')):
                    return
                if (route and msg == 20001 and task == first[0] and action == 'DoNothing'
                        and detail.get('algorithm') == 'JustReturn'):
                    return
            self.clean = False
            return
        # AutoRecruitTask retries recruit_begin after failing the read-only
        # RecruitFlag check. Neither callback signifies another permit use.
        if self.kind == 'Recruit' and not detail:
            if sub == 'AutoRecruitTask':
                if msg == 20001 and self._phase == 'begin' and not self._wrapped:
                    self._wrapped = True
                    return
                if msg == 20000 and self._wrapped and self._phase == 'stopped':
                    self._closed = True
                    return
            if (sub == 'ProcessTask' and msg == 20000 and first == ['RecruitFlag']
                    and previous == '' and self._phase == 'stopped' and not self._flag_failed):
                self._flag_failed = True
                return
        times = detail.get('exec_times', 1)
        if self.entry and first == [self.entry] and sub == 'ProcessTask' and type(times) is int and times == 1:
            if task == self.entry and previous == '' and action == 'DoNothing':
                if msg == 20001 and (self._phase == 'begin' or self._phase == 'stopped' and self.kind == 'Recruit'):
                    self._phase = 'opening'
                    return
                if msg == 20002 and self._phase == 'opening':
                    self._phase = 'opened'
                    return
            if hit and previous == self.entry and self._phase == 'opened':
                self._phase = 'stopped'
                self._flag_failed = False
                return
        self.clean = False
