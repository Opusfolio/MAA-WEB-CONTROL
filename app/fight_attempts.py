"""Recognize unstarted, natural-sanity attempts in one admitted Fight chain.

FightTimes precedes StartButton1. It is neither a settlement nor proof that
the player entered combat. Nothing here dispatches, stops or edits a task.
"""
from __future__ import annotations


_COMPLETIONS = {
    'start': ('StartButton1',), 'page': ('UseMedicine',), 'closed': ('CloseStonePage',),
    'exceeded': ('CloseStonePageExceeded', 'Stop', 'StageSNReturnFlag'),
}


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
        self._replaced = self._closed = False
        self._reading = self._before = self._batch = None
        self._phase = ''

    def observe(self, msg: int, outer: dict, detail: dict) -> str:
        """A retirement only applies to the previous, still open boundary."""
        what = outer.get('what') if msg == 20003 else None
        sub = outer.get('subtask')
        task = detail.get('task')
        task = task.removeprefix('Fight@') if isinstance(task, str) else ''
        if what == 'StageDrops':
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
            # No new batch at a configured limit. Require the actual count,
            # not just the boolean. Never resolve a previous missing settlement.
            finished = detail.get('times_finished')
            if (detail.get('finished') is True and 'series' not in detail and 'sanity_cost' not in detail
                    and _int(self._limit, 1, 2147483647) and _int(finished, 1, 2147483647)
                    and finished == self._settled == self._limit):
                self._phase, self._reading = '', None
                return 'limit'
            batch, reading = _batch(detail), self._reading
            previous = self._batch
            retire = (self._phase == 'reread' and reading and batch and previous and batch[1:] == previous[1:]
                      and ((self._auto and batch[0] < previous[0]) or batch[0] == previous[0] == 1))
            if retire:
                if previous[0] == 1:
                    self.data['short'] += 1
                else:
                    self.data.update({'from': previous[0], 'to': batch[0]})
            self._before, self._batch, self._reading = reading, batch, None
            self._replaced = bool(retire)
            self._closed = False
            insufficient = (self._natural and reading and batch and reading[0] < batch[0] * batch[1]
                            and batch[2] == self._settled)
            self._phase = 'intent' if insufficient else ''
            return 'retire' if retire else ''
        if msg == 10002 and self._phase == 'exceeded':
            self.data['short'] += 1
            self.data['exhausted'] = True
            return 'retire'
        if (what == 'ExceededLimit' and self._phase == 'page' and task == 'CloseStonePage'
                and outer.get('subtask') == 'ProcessTask' and _int(detail.get('max_times'), 2, 2)
                and _int(detail.get('exec_times'), 2, 2)):
            return ''  # The native two-close limit routes to CloseStonePageExceeded.
        # The native plugin emits reading and intent consecutively. Its own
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
