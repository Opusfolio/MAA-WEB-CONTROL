"""Join retained receipts, one unambiguous completed Fight per segment.

No execution inputs, names, run identifiers or individual receipts leave this
projection. Missing material in a verified settlement is a zero, not a reason
to remove that settlement from the cost or time denominator.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
import re

from .fight_stages import SUPPLIES, SUPPLY_CALENDAR, SUPPLY_LEVELS
from .options import (CLIENT_TIMEZONE_OFFSETS, PERMANENT_STAGES, YJ_DAY_START_HOUR,
                      _activity_is_open, _maa_day_of_week, _parse_activity_time,
                      _permanent_stage_is_open, _stage_client_data, activity_stage_records,
                      activity_stage_warning, orundum_rate)
from .queue_rules import game_day
from .resource_paths import normalize_client_type


_CODE = re.compile(r'(?:[A-Z0-9]{1,5}-){1,3}[0-9]{1,3}(?:-HARD)?')
_ID = re.compile(r'[0-9a-f]{32}')


@dataclass(frozen=True)
class Window:
    start: datetime | None = None
    until: datetime | None = None
    drop: str = ''


def stage_data(root: Path, client: str) -> dict:
    """Evaluate the calendar after reading the local navigation and stage files."""
    return _stage_client_data(root, client)


def open_stages(data: dict, client: str, now: datetime, *, supplies=(), core_version="") -> dict[str, Window]:
    offset = CLIENT_TIMEZONE_OFFSETS.get(normalize_client_type(client))
    if offset is None:
        return {}
    now = now.astimezone(timezone.utc)
    tomorrow = game_day(client, now) + timedelta(days=1)
    reset = datetime.combine(tomorrow, time(), timezone.utc) + timedelta(hours=YJ_DAY_START_HOUR-offset)
    resource = data.get('resourceCollection')
    override = _activity_is_open(resource, now)
    weekday = _maa_day_of_week(client, now)
    stages = {}
    for stage in PERMANENT_STAGES:
        code = stage['value']
        if not _CODE.fullmatch(code) or not _permanent_stage_is_open(stage, weekday, override):
            continue
        until = reset if stage.get('days') else None
        if not _permanent_stage_is_open(stage, weekday, False):
            until = min(reset, _parse_activity_time(resource, 'UtcExpireTime'))
        prefix = SUPPLIES.get(code)
        levels = SUPPLY_LEVELS[prefix] if prefix and prefix in supplies else (code,)
        for level in levels:
            stages[level] = Window(until=until)
    # Never combine two editions of an event, or an activity and a permanent
    # stage with a reused code. No implicit current/last or free-text stages.
    conflicts = set()
    for code, stage, activity, group in activity_stage_records(data):
        if not isinstance(code, str) or not _CODE.fullmatch(code) or not _activity_is_open(activity, now):
            continue
        if (code.partition('-')[0] in SUPPLY_CALENDAR or orundum_rate(stage) != ""
                or activity_stage_warning(group, stage, core_version)):
            conflicts.add(code)
            continue
        drop = stage.get('Drop')
        window = Window(_parse_activity_time(activity, 'UtcStartTime'), _parse_activity_time(activity, 'UtcExpireTime'),
                        str(drop) if type(drop) in (int, str) else '')
        if code in stages and stages[code] != window:
            conflicts.add(code)
        stages[code] = window
    return {k: v for k, v in stages.items() if k not in conflicts}


def _stamp(text) -> datetime:
    if not isinstance(text, str) or len(text) > 40 or 'T' not in text:
        raise ValueError
    value = datetime.fromisoformat(text)
    if not value.tzinfo:
        raise ValueError
    return value.astimezone(timezone.utc)


def _positive(n, high=2_147_483_647) -> bool:
    return type(n) is int and 0 < n <= high


def _match(run, rows, client, now):
    """Pair chronologically, never allocate queue time across several stages."""
    if (run.get('simulated') is not False or run.get('status') != 'completed' or run.get('reason') != ''
            or run.get('omitted') != 0):
        return []
    steps = [s for s in run['steps'] if s['kind'] == 'Fight' and s['status'] != 'skipped']
    if not rows or len(steps) != len(rows):
        return []
    prev, end = _stamp(run['started_at']), _stamp(run['ended_at'])
    if end > now or run['day'] != game_day(client, prev).isoformat():
        return []
    pairs = []
    for step, row in zip(steps, rows):
        start, finish = _stamp(step['started_at']), _stamp(step['ended_at'])
        at = _stamp(row['started_at'])  # first settlement, NOT the start of the Fight
        if (step['status'] != 'completed' or step['reason'] or not prev <= start < at <= finish <= end
                or row.get('day') != game_day(client, at).isoformat() or row.get('simulated', False) is not False):
            return []
        pairs.append((row, start, finish))
        prev = finish
    return pairs


def _samples(runs, reports, client, now):
    by_run = defaultdict(list)
    ids = Counter()
    for row in reports:
        if not isinstance(row, dict) or not isinstance(row.get('run_id'), str):
            continue
        by_run[row['run_id']].append(row)
        if isinstance(row.get('id'), str):
            ids[row['id']] += 1
    unique = Counter(run['id'] for run in runs)
    first_day = (game_day(client, now) - timedelta(days=29)).isoformat()
    for run in runs:
        key = run['id']
        rows = by_run.get(key)
        if not rows or unique[key] != 1 or not _ID.fullmatch(key):
            continue
        if not all(isinstance(r.get('id'), str) and _ID.fullmatch(r['id']) and ids[r['id']] == 1 for r in rows):
            continue
        try:
            pairs = _match(run, rows, client, now)
        except (TypeError, KeyError, ValueError, OverflowError):
            continue
        for row, start, finish in pairs:
            if (row['day'] >= first_day and row.get('status') == 'completed'
                    and row.get('uncertain_rounds', False) is False and row.get('sanity_known') is True
                    and type(row.get('stars')) is int and row['stars'] == 3 and isinstance(row.get('stage'), str)
                    and _positive(row.get('rounds')) and _positive(row.get('battles'), 99999)
                    and row['rounds'] <= row['battles'] <= row['rounds'] * 10 and _positive(row.get('sanity'))):
                yield row, start, finish


def _drops(row):
    drops = row.get('drops')
    if not isinstance(drops, dict) or not drops:
        return None
    counts = {}
    for key, item in drops.items():
        if not isinstance(key, str) or not key or not isinstance(item, dict):
            return None
        n = item.get('quantity')
        if type(n) is not int or not 0 <= n <= 2147483647:
            return None
        if n:
            counts[key] = n
    return counts or None


def stage_advice(client, now, items, data, runs, receipts, *, supplies=(), core_version=""):
    """Input histories already scoped to the saved identity by the caller."""
    if normalize_client_type(client) not in CLIENT_TIMEZONE_OFFSETS:
        return None
    opened = open_stages(data, client, now, supplies=supplies, core_version=core_version)
    reports = receipts.get('reports') if isinstance(receipts, dict) else None
    history = isinstance(runs, list) and isinstance(reports, list)
    requested = set(items)
    seen, verified = defaultdict(set), defaultdict(list)
    if history:
        for row, start, finish in _samples(runs, reports, client, now):
            code = row['stage']
            window = opened.get(code)
            if not window or window.start and start <= window.start:
                continue
            counts = _drops(row)
            if not counts:
                continue
            seen[code].update(counts.keys() & requested)
            unit = row.get('yield_unit')
            seconds = (finish - start).total_seconds()
            if (_positive(unit, 9999) and unit * row['battles'] == row['sanity']
                    and 1 <= seconds <= 86400):
                verified[code].append((row, counts, round(seconds * 1000)))
    results = []
    for item in items:
        stages = []
        for code, window in opened.items():
            if item not in seen.get(code, ()) and window.drop != item:
                continue
            candidate = dict(code=code, until=window.until.isoformat() if window.until else None,
                             source='calendar' if window.drop == item else 'observed')
            samples = verified.get(code, ())
            amount = sum(counts.get(item, 0) for _, counts, _ in samples)
            if amount:
                units = {r['yield_unit'] for r, _, _ in samples}
                if len(units) == 1:
                    candidate.update(source='verified', unit=units.pop(), amount=amount,
                                     runs=len({r['run_id'] for r, _, _ in samples}),
                                     sessions=len(samples), battles=sum(r['battles'] for r, _, _ in samples),
                                     elapsed_ms=sum(ms for _, _, ms in samples))
                else:
                    candidate['source'] = 'changed'
            stages.append(candidate)
        # Fail closed rather than ranking a truncated set of candidates.
        results.append(dict(item_id=item, stages=stages if len(stages) <= 32 else None))
    return {'day': game_day(client, now).isoformat(), 'history': history, 'rows': results}
