"""Recognize unstarted, natural-sanity attempts in one admitted Fight chain.

FightTimes precedes StartButton1. It is neither a settlement nor proof that
the player entered combat. Nothing here dispatches, stops or edits a task.
"""
from __future__ import annotations


def medicine_count(values: dict) -> tuple[int, bool] | None:
    """Decode one UseMedicine receipt for consistent display and reporting."""
    count, expiring = values.get("count"), values.get("is_expiring", False)
    if type(count) is not int or not 1 <= count <= 2_147_483_647 or type(expiring) is not bool:
        return None
    return count, expiring


_COMPLETIONS = {
    'start': ('StartButton1',), 'page': ('UseMedicine',), 'closed': ('CloseStonePage',),
    'exceeded': ('CloseStonePageExceeded', 'Stop', 'StageSNReturnFlag'),
}


# The two Stop starts belong to this nested selector only. Never ignore a
# loose Stop or an arbitrary FightSeries-* between a reading and its intent.
_SELECTOR = (
    (20001, 'FightSeries-Open', 1), (20001, 'FightSeries-Opened', 1),
    (20002, 'FightSeries-Opened', 1), (20002, 'FightSeries-Open', 1), (20001, 'Stop', 1),
    *((msg, 'FightSeries-' + name, count) for name, count in
      (('CloseList', 1), ('NotClosed', 1), ('Close', 1), ('CloseList', 2), ('Closed', 1))
      for msg in (20001, 20002)),
    (20001, 'Stop', 1),
)


def _int(value, low, high):
    return type(value) is int and low <= value <= high


def _reading(detail):
    current, maximum = detail.get('current_sanity'), detail.get('max_sanity')
    if _int(current, 0, 9999) and _int(maximum, 1, 9999):
        return current, maximum  # Overfill is possible.
    return None


def _batch(detail):
    series, cost = detail.get('series'), detail.get('sanity_cost')
    if ('finished' not in detail and _int(series, 1, 10) and _int(cost, 1, 9999)
            and not cost % series and _int(detail.get('times_finished'), 0, 2147483647)):
        return series, cost // series, detail['times_finished']
    return None


def valid_fight(value) -> bool:
    if type(value) is not dict or value.keys() != {'first', 'last', 'from', 'to', 'short', 'exhausted'}:
        return False
    return (_int(value['first'], 0, 9999) and _int(value['last'], 0, 9999)
            and _int(value['from'], 0, 10) and _int(value['to'], 0, 10)
            and (value['from'] == value['to'] == 0 or 0 < value['to'] < value['from'])
            and _int(value['short'], 0, 2147483647) and type(value['exhausted']) is bool
            and (not value['exhausted'] or value['short'] > 0))


class _SingleBattle:
    """Verify a drop without cur_times, nested inside one complete action."""
    _steps = (
        (20002, 'FightTimesTask', ''),
        (20001, 'ProcessTask', 'StartButton1'), (20002, 'ProcessTask', 'StartButton1'),
        (20001, 'ProcessTask', 'StartButton2'), (20002, 'ProcessTask', 'StartButton2'),
        (20001, 'ProcessTask', 'EndOfAction'), (20001, 'StageDropsTask', ''),
        (20003, 'StageDropsTask', 'StageDrops'),
        (20002, 'StageDropsTask', ''), (20002, 'ProcessTask', 'EndOfAction'),
        (20001, 'FightTimesTask', ''), (20003, 'FightTimesTask', 'SanityBeforeStage'),
        (20003, 'FightTimesTask', 'FightTimes'),
    )

    def __init__(self):
        self.index = 0
        self.pair = None
        self.pending = False

    def advance(self, msg, sub, task, what, detail):
        expected = self._steps[self.index]
        count = detail.get('exec_times', 1)
        if self.pair is not None:
            if (msg, sub, (task, count)) != (20002, 'ProcessTask', self.pair) or type(count) is not int:
                return False
            self.pair = None
            return True
        if (msg, sub, what if msg == 20003 else task) == expected:
            if sub == 'ProcessTask':
                if not _int(count, 1, 1):
                    return False
            elif 'task' in detail:
                return False
            if what == 'StageDrops':
                self.pending = 'cur_times' not in detail and _int(detail.get('stars'), 3, 3)
                if not self.pending:
                    return False
            self.index += 1
            return True
        # Combat animations and return navigation have variable names/counts.
        # Only balanced ProcessTask pairs, never another boundary, are neutral.
        if expected in ((20001, 'ProcessTask', 'EndOfAction'), (20001, 'FightTimesTask', '')):
            if (msg == 20001 and sub == 'ProcessTask' and task and '@' not in task and _int(count, 1, 2147483647)
                    and not task.startswith(('FightSeries-', 'CloseStonePage'))
                    and task not in ('StartButton1', 'StartButton2', 'EndOfAction', 'Stop', 'UseMedicine', 'OfflineConfirm',
                                     'OfflineConfirmAfterBattle', 'MedicineConfirm', 'ExpiringMedicineConfirm', 'StoneConfirm')):
                self.pair = task, count
                return True
        return False


class FightAttempts:
    """One pending intent at most. Only a new matching reading + batch, or
    CloseStonePageExceeded + normal completion, can retire the last boundary.
    Caller still checks the order, stage, deltas, and actual settlements.
    """
    def __init__(self, params: dict):
        self.data: dict = {}
        self._natural = (not str(params.get('stage', '')).lower().startswith('ssreopen')
                         and all(_int(params.get(k, 0), 0, 0) for k in
                                 ('medicine', 'medicine_expire_days', 'expiring_medicine', 'stone')))
        self._auto = _int(params.get('series'), 0, 0)
        self._limit = params.get('times')
        self._settled = 0
        self._stage = params.get('stage')
        # stage_plan contains alternatives. Only the selected stage goes to
        # StageNavigationTask. Never infer a skip from a missing drop alone.
        self._annihilation = (isinstance(self._stage, str) and self._stage.split('@')[-1] == 'Annihilation'
                              and not params.get('use_remaining_sanity_stage'))
        self.annihilation_skipped = False
        self._selector = 0
        self._single = None
        self._action_seen = self._inferred = self._limit_seen = False
        self._replaced = self._closed = False
        self._reading = self._before = self._batch = None
        self._phase = ''

    def reduce_limit(self, times: int) -> None:
        # Do not reset the number of settlements or any earlier uncertainty.
        self._limit = min(self._limit if self._limit is not None else 2147483647, times)

    def observe(self, msg: int, outer: dict, detail: dict) -> str:
        """A retirement only applies to the previous, still open boundary."""
        what = outer.get('what') if msg == 20003 else None
        sub = outer.get('subtask')
        task = detail.get('task')
        task = task.removeprefix('Fight@') if isinstance(task, str) else ''
        if self._annihilation:
            if (what in ('FightTimes', 'SanityBeforeStage', 'StageDrops', 'UseMedicine')
                    or msg in (20001, 20002) and task.split('@')[-1] in (
                        'StartButton1', 'StartButton2', 'AnnihilationConfirm', 'EndOfAction',
                        'MedicineConfirm', 'ExpiringMedicineConfirm', 'StoneConfirm')):
                # A battle or charge on either side of the notice takes precedence.
                self._annihilation = self.annihilation_skipped = False
            elif (what == 'AnnihilationEntryNotFound' and outer.get('taskchain') == 'Fight'
                  and sub == 'StageNavigationTask'):
                self.annihilation_skipped = True
        if msg in (20001, 20002) and task in ('StartButton2', 'EndOfAction'):
            self._action_seen = True
        if (self._reading and self._auto and self._natural and not self._single and self._selector < len(_SELECTOR)
                and sub == 'ProcessTask'):
            event, name, count = _SELECTOR[self._selector]
            if (msg, task) == (event, name) and _int(detail.get('exec_times', count), count, count):
                self._selector += 1
                return ''
        if self._selector and (self._selector != len(_SELECTOR) or what != 'FightTimes'):
            self._reading, self._phase = None, ''
        self._selector = 0

        if self._single and not self._single.advance(msg, sub, task, what, detail):
            pending = self._single.pending
            self._single = None
            if pending:
                return 'conflict'
        if what == 'StageDrops':
            if self._single and self._single.pending:
                stage = detail.get('stage')
                code = stage.get('stageCode') if isinstance(stage, dict) else None
                if not isinstance(code, str) or not code.strip() or (self._stage and code != self._stage):
                    return 'conflict'
                # Do not advance the count on the strength of series alone.
                self._replaced = False
                return 'pending'
            actual = detail.get('cur_times')
            if (self._closed or
                    self._replaced and (not _int(actual, 1, 10) or actual != self._batch[0])):
                self._phase = ''
                return 'conflict'
            self._settled = (self._settled + actual if self._settled is not None and _int(actual, 1, 10) else None)
            self._replaced = False
        if (what == 'UseMedicine' or msg in (20001, 20002) and
                task.split('@')[-1] in ('MedicineConfirm', 'ExpiringMedicineConfirm', 'StoneConfirm')):
            self._natural = False
            self._phase, self._reading = '', None
            # Even a delayed charge contradicts earlier natural-only retirements.
            return 'conflict' if self.data.get('from') or self.data.get('short') else ''
        if what == 'SanityBeforeStage':
            self._reading = _reading(detail)
            if self._reading:
                value = self._reading[0]
                if not self.data:
                    self.data = {'first': value, 'last': value, 'from': 0, 'to': 0, 'short': 0, 'exhausted': False}
                self.data['last'] = value
            self._phase = 'reread' if self._phase == 'closed' and self._reading == self._before else ''
            return ''
        if what == 'FightTimes':
            batch, reading = _batch(detail), self._reading
            previous = self._batch
            if self._single:
                self._single = None
                cost = previous[1]
                if (batch != (1, cost, self._settled + 1) or not reading or reading[0] >= cost
                        or reading != (self._before[0] - cost, self._before[1])):
                    return 'conflict'
                self._settled = batch[2]
                self._inferred = True
            elif self._inferred and (self._phase != 'reread' or not batch or batch != previous):
                return 'conflict'
            # No new batch at a configured limit. Require the actual count,
            # not just the boolean. Never resolve a previous missing settlement.
            finished = detail.get('times_finished')
            if (detail.get('finished') is True and 'series' not in detail and 'sanity_cost' not in detail
                    and _int(self._limit, 1, 2147483647) and _int(finished, 1, 2147483647)
                    and finished == self._settled == self._limit):
                self._phase, self._reading = '', None
                return 'limit'
            retire = (self._phase == 'reread' and reading and batch and previous and batch[1:] == previous[1:]
                      and ((self._auto and batch[0] < previous[0]) or batch[0] == previous[0] == 1))
            if retire:
                if previous[0] == 1:
                    self.data['short'] += 1
                else:
                    self.data.update({'from': previous[0], 'to': batch[0]})
                    if batch[0] == 1 and reading[0] >= batch[1] and self._settled == 0 and not self._action_seen:
                        self._single = _SingleBattle()
            self._before, self._batch, self._reading = reading, batch, None
            self._replaced = bool(retire)
            self._closed = False
            insufficient = (self._natural and reading and batch and reading[0] < batch[0] * batch[1]
                            and batch[2] == self._settled)
            self._phase = 'intent' if insufficient else ''
            return 'retire' if retire else ''
        if self._inferred and msg in (10000, 10002, 10004):
            if msg != 10002 or self._phase != 'exceeded' or not self._limit_seen or self.data['short'] != 2:
                return 'conflict'
        if msg == 10002 and self._phase == 'exceeded':
            self.data['short'] += 1
            self.data['exhausted'] = True
            return 'retire'
        if (what == 'ExceededLimit' and self._phase == 'page' and task == 'CloseStonePage'
                and outer.get('subtask') == 'ProcessTask' and _int(detail.get('max_times'), 2, 2)
                and _int(detail.get('exec_times'), 2, 2)):
            if self._inferred and (self._limit_seen or self.data['short'] != 2):
                return 'conflict'
            self._limit_seen = True
            return ''  # The native two-close limit routes to CloseStonePageExceeded.
        # Outside the exact selector, a reading must directly precede its intent. Plugin
        # envelopes and the medicine-page plugin are not combat receipts.
        self._reading = None
        if msg == 20001 and sub == 'ProcessTask':
            if self._phase == 'intent' and task == 'StartButton1':
                self._phase = 'start'
            elif self._phase == 'start' and task == 'UseMedicine':
                self._phase = 'page'
            elif self._phase == 'page' and task == 'CloseStonePage':
                self._phase = 'closed'
                self._closed = True
            elif self._phase == 'page' and task == 'CloseStonePageExceeded' and self._batch[0] == 1:
                self._phase = 'exceeded'
                self._closed = True
            elif self._phase != 'exceeded' or task not in ('Stop', 'StageSNReturnFlag'):
                self._phase = ''
        elif msg == 20002 and sub == 'ProcessTask' and task in _COMPLETIONS.get(self._phase, ()):
            return ''
        elif (msg in (20001, 20002) and 'task' not in detail and (
                sub == 'FightTimesTask' and (msg, self._phase) in ((20001, 'closed'), (20002, 'intent')) or
                sub in ('MedicineCounterTask', 'DrGrandetTask') and self._phase == 'start')):
            return ''
        else:
            self._phase = ''
        return ''
