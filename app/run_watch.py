"""Read-only hint about a continuously observed gap, never a task outcome.

The caller polls on the server (15–60 s) and supplies RunReports.latest and
snapshot()['runs'] for the same verified identity, plus optional run['receipts']
from run_summary. Nothing is persisted, dispatched or inferred from log text.
"""
from __future__ import annotations

import re
from copy import deepcopy
from datetime import datetime, timedelta
from math import ceil

from .fight_attempts import valid_fight
from .infrast_receipts import valid_infrast


# Deliberate allow-list. A single battle series can be quiet for a long time;
# unbounded modes, custom tasks, scans and unknown kinds have no safe baseline.
_MIN_SECONDS = {'CloseDown': 300, 'StartUp': 600, 'Award': 600, 'Mall': 900,
                'Recruit': 900, 'Infrast': 1200, 'Fight': 3600}
_MAX_GAP = timedelta(seconds=120)
_RECRUIT = ('detected', 'result', 'special', 'preserved', 'confirm', 'refreshed', 'error')
_FIGHT = ('rounds', 'battles', 'sanity', 'medicine', 'expiring_medicine', 'stone', 'stars')


def _number(value, low=0):
    return type(value) is int and low <= value <= 2147483647


def _stamp(value):
    if type(value) is not str or len(value) > 32 or not value.endswith('+00:00'):
        return None
    try:
        stamp = datetime.fromisoformat(value)
        return stamp if stamp.isoformat() == value else None
    except ValueError:
        return None


def _real(row, status):
    return (type(row) is dict and row.get('status') == status and row.get('simulated') is False
            and type(row.get('id')) is str and re.fullmatch('[0-9a-f]{32}', row['id'])
            and ('identity' not in row or type(row['identity']) is str and re.fullmatch('[0-9a-f]{64}', row['identity']))
            and row.get('reason') == '' and _number(row.get('omitted')) and not row['omitted']
            and type(row.get('steps')) is list and 1 <= len(row['steps']) <= 500)


def _identified(step):
    return (_number(step.get('order'), 1) and _number(step.get('attempt'), 1)
            and ('target' not in step or step.get('kind') == 'Fight' and _number(step['target'], 1)))


def _baseline(history, run, start, kind):
    """Whole completed step durations, not a claim about typical callback gaps."""
    samples = []
    seen = {run['id']}
    for row in history:
        if (not _real(row, 'completed') or row['id'] in seen
                or row.get('identity') != run.get('identity')):
            continue
        first, last = _stamp(row.get('started_at')), _stamp(row.get('ended_at'))
        if not first or not last or not first < last <= start:
            continue
        seen.add(row['id'])
        used = set()
        for step in row['steps']:
            if (type(step) is not dict or step.get('kind') != kind or step.get('status') != 'completed'
                    or step.get('reason') != '' or not _identified(step)):
                continue
            key = step['order'], step['attempt'], step.get('target')
            begin, end = _stamp(step.get('started_at')), _stamp(step.get('ended_at'))
            if begin and end and first <= begin < end <= last and key not in used:
                used.add(key)
                samples.append(ceil((end - begin).total_seconds()))
    count = len(samples)
    # Nearest rank, rounded up to seconds. Fewer than five is not a reference.
    p90 = sorted(samples)[(9 * count - 1) // 10] if count >= 5 else None
    return count, p90


def _counts(receipts, run_id, kind):
    """Keep only linked counters, never names, stages, drops or OCR."""
    if receipts is None or kind not in ('Recruit', 'Fight'):
        return ()
    if type(receipts) is not dict or receipts.get('run_id') != run_id:
        return None
    if kind == 'Recruit':
        recruit = receipts.get('recruit')
        if recruit is None:
            return ()
        if type(recruit) is not dict or recruit.get('truncated') is not False:
            return None
        counts = tuple(recruit.get(k) for k in _RECRUIT)
        return counts if all(_number(n) for n in counts) else None
    rows, omitted = receipts.get('fights'), receipts.get('omitted')
    if type(rows) is not list or len(rows) > 12 or not _number(omitted):
        return None
    result = [omitted]
    for row in rows:
        if type(row) is not dict:
            return None
        counts = tuple(row.get(k) for k in _FIGHT)
        if any(n is not None and not _number(n) for n in counts):
            return None
        result.append((counts, row.get('sanity_known') is True, row.get('uncertain_rounds') is True))
    return tuple(result)


def _active(run, now):
    if not _real(run, 'running') or run.get('ended_at') is not None:
        return None
    steps = run['steps']
    if any(type(s) is not dict or s.get('status') not in (
            'running', 'queued', 'not_run', 'completed', 'skipped', 'recovered', 'failed')
            or s.get('reason') == 'missing_receipt' for s in steps):
        return None
    states = tuple(s['status'] for s in steps)
    if states.count('running') != 1:
        return None
    step = steps[states.index('running')]
    kind = step.get('kind')
    start, began = _stamp(run.get('started_at')), _stamp(step.get('started_at'))
    if (type(kind) is not str or kind not in _MIN_SECONDS or not _identified(step)
            or step.get('reason') != '' or step.get('ended_at') is not None
            or not start or not began or not start <= began <= now):
        return None
    counts = _counts(run.get('receipts'), run['id'], kind)
    if counts is None:
        return None
    room, base, fight = step.get('recent_room'), step.get('infrast'), step.get('fight')
    if 'infrast' in step and (kind != 'Infrast' or not valid_infrast(base) or base['truncated']):
        return None
    if room is not None and (not base or not _number(room) or room >= len(base['rooms'])):
        return None
    # A prior segment from this run isn't evidence that THIS Fight got going.
    if kind == 'Fight' and (not valid_fight(fight) or fight['exhausted']):
        return None
    if kind != 'Fight' and 'fight' in step:
        return None
    # latest/snapshot strip the identity; run ids are unique across identities.
    # Include position and target too: an expanded row can share order/attempt.
    signal = (run.get('identity'), run['id'], start, states, kind, step['order'], step['attempt'],
              step.get('target'), began, room, base, fight, counts)
    return step, start, signal


class RunWatch:
    """One active observation. None means no hint, not proof of progress."""
    def __init__(self):
        self._signal = self._since = self._last = None

    def matches(self, run: dict, now: datetime) -> bool:
        """Check a fresh projection without extending or changing the observation."""
        if self._last is None or not timedelta(0) <= now - self._last <= _MAX_GAP:
            return False
        current = _active(run, now)
        return bool(current and current[2] == self._signal)

    def fixed_hint(self, run: dict, now: datetime, minutes: int, observed_at: datetime | None) -> dict | None:
        """Use only time covered by actual polls. A replacement step invalidates a pending send."""
        if (type(minutes) is not int or not 1 <= minutes <= 11451 or self._last is None
                or not timedelta(0) <= now - self._last <= _MAX_GAP
                or observed_at is not None and self._since > observed_at):
            return None
        elapsed = (self._last - self._since) // timedelta(seconds=1)
        if elapsed < minutes * 60:
            return None
        current = _active(run, now)
        if not current or current[2] != self._signal:
            return None
        step = current[0]
        return dict(order=step['order'], attempt=step['attempt'], kind=step['kind'],
                    quiet_seconds=elapsed, threshold_seconds=minutes * 60)

    def observe(self, run: dict | None, history: list[dict], now: datetime) -> dict | None:
        if (not isinstance(now, datetime) or now.utcoffset() != timedelta(0)
                or type(history) is not list or len(history) > 200):
            current = None
        else:
            current = _active(run, now)
        if current is None:
            self._signal = self._since = self._last = None
            return None
        step, start, signal = current
        if signal != self._signal or not timedelta(0) <= now - self._last <= _MAX_GAP:
            # Never backdate to started_at, across a restart or over missed polls.
            self._signal, self._since = deepcopy(signal), now
        self._last = now
        quiet = (now - self._since) // timedelta(seconds=1)
        kind = step['kind']
        if quiet < _MIN_SECONDS[kind]:
            return None
        samples, p90 = _baseline(history, run, start, kind)
        threshold = max(_MIN_SECONDS[kind], 2 * (p90 or 0))
        if quiet < threshold:
            return None
        return dict(run_id=run['id'], order=step['order'], attempt=step['attempt'], kind=kind,
                    quiet_seconds=quiet, threshold_seconds=threshold, samples=samples, p90_seconds=p90)
