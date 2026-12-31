"""Read-only comparison of host-local dispatches and one server's game day.

Slot identity is not durable across edits. Only a reported run ID can link an
execution; a wall-clock match or a minute claim alone never implies success.
"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, time, timedelta, timezone

from .callback_safety import CLIENT_FAILURES, NATIVE_FATAL, SAVE_CONFLICTS
from .options import CLIENT_TIMEZONE_OFFSETS, YJ_DAY_START_HOUR
from .resource_paths import normalize_client_type
from .schedule_forecast import _host_offset, forecast
from .schedule_policy import plan_week


_DISPATCH = {'pending', 'busy', 'cancelled', 'error', 'conflict', 'expired', 'review', 'launch_failed',
             'missing_profile', 'policy_rejected', 'interrupted', 'dispatched'}
_RUN = {'running', 'completed', 'partial', 'failed', 'stopped', 'interrupted', 'review', 'unconfirmed', 'skipped'}
_REASONS = {*NATIVE_FATAL, *CLIENT_FAILURES, *SAVE_CONFLICTS, 'interrupted', 'disconnected', 'stop_failed', 'timeout',
            'storage_error', 'missing_receipt',
            'cancelled', 'connect', 'append', 'post_action', 'task_error', 'dispatch', 'insufficient', 'stopped'}
_LIMIT = 192


def game_window(client: str, day: date) -> tuple[datetime, datetime]:
    offset = CLIENT_TIMEZONE_OFFSETS[normalize_client_type(client)]
    start = datetime.combine(day, time(YJ_DAY_START_HOUR), timezone(timedelta(hours=offset)))
    return start.astimezone(timezone.utc), (start + timedelta(days=1)).astimezone(timezone.utc)


def dispatch_clock_valid(minute: str, status: str, now: datetime) -> bool:
    """A durable expiry is only possible after the entire due minute has passed."""
    offset = _host_offset(minute)
    if offset is None:
        return False
    due = datetime.fromisoformat(minute + offset)
    return due < now.replace(second=0, microsecond=0) if status == 'expired' else due <= now


def run_cause(run: dict) -> str | None:
    """Use only validated, closed-enum receipts, never exception or log text."""
    if run.get('simulated') is not False:
        return None
    steps = run.get('steps', [])
    if any(s['reason'] == 'login_expired' and s['status'] != 'recovered' for s in steps):
        return 'login_expired'
    if run.get('reason') in _REASONS - {'dispatch', 'task_error'}:
        return run['reason']
    for step in steps:
        if step['status'] in ('unconfirmed', 'failed', 'stopped') and step['reason'] in _REASONS:
            return step['reason']
    return run['reason'] if run.get('reason') in _REASONS else None


def _history_row(entry: dict, runs: dict, seen: Counter, offset: str | None, now: datetime) -> dict:
    slot = entry['slot_index'] + 1
    minute = entry['scheduled_at']
    dispatch = entry['status'] if entry['status'] in _DISPATCH else 'unknown'
    row = dict(at=minute, slot=slot, dispatch=dispatch, outcome=None, cause=None, recovered=False)
    key = entry.get('run_id')
    if dispatch != 'dispatched':
        return row
    row['outcome'] = 'unconfirmed'
    run = runs.get(key)
    if not run or seen[key] != 1 or run.get('source') != 'scheduled':
        return row
    schedule = run.get('schedule')
    if not offset or not schedule or schedule.get('slot') != slot or schedule.get('time') != minute[11:]:
        return row
    # A durable ID is required but a restored file or a rolled-back clock can
    # still contradict its date. Never borrow another day's completion.
    due = datetime.fromisoformat(minute + offset)
    began = datetime.fromisoformat(run['started_at'])
    ended = datetime.fromisoformat(run['ended_at']) if run['ended_at'] else None
    if not due <= began < due + timedelta(hours=1) or began > now or (ended and not began <= ended <= now):
        return row
    if run.get('simulated') is True:
        row['outcome'] = 'simulated'
    elif run.get('simulated') is False and run.get('status') in _RUN:
        row.update(outcome=run['status'], cause=run_cause(run))
        row['recovered'] = (not run.get('omitted') and row['cause'] != 'login_expired'
                            and any(s['status'] == 'recovered' for s in run['steps']))
    return row


def daily_schedule(*, name: str, client: str, day: date, now: datetime, config, fired: dict, history: list[dict],
                   runs: list[dict] | None, coverage: tuple[datetime, datetime] | None, blocked: bool) -> dict:
    start, end = game_window(client, day)
    wall_start = start.astimezone().replace(tzinfo=None)
    wall_end = end.astimezone().replace(tzinfo=None)
    current = now.astimezone().replace(tzinfo=None, second=0, microsecond=0)
    slots = config.slots if config.enabled else []
    oversized = sum(slot.enabled for slot in slots) > 128
    steps = {row['id']: row for row in runs or []}
    links = Counter(row.get('run_id') for row in history)
    rows, recorded = [], set()

    def in_window(minute):
        offset = _host_offset(minute)
        if offset is None:
            return wall_start <= datetime.fromisoformat(minute) < wall_end, None
        return start <= datetime.fromisoformat(minute + offset) < end, offset

    # Dispatch history is scoped by profile *name*. Results only come from the
    # caller's identity-filtered reports. Never emit names, run IDs or messages.
    for entry in history:
        if entry['profile_name'] != name:
            continue
        key = (entry['scheduled_at'], entry['slot_index'])
        inside, offset = in_window(key[0])
        if not inside:
            continue
        recorded.add(key)
        row = _history_row(entry, steps, links, offset, now)
        if not dispatch_clock_valid(key[0], entry['status'], now):
            row.update(dispatch='clock', outcome=None, cause=None, recovered=False)
        rows.append(dict(**row, offset=offset))

    upcoming = None
    warnings = 0
    if not oversized and slots and now < end:
        # Start at midnight rather than a fixed UTC offset. A game day may
        # straddle a DST transition or a different host calendar date.
        plan = plan_week(slots, datetime.combine(wall_start.date(), time()), fired)
        for item in plan['rows']:
            minute, index = item['scheduled_at'], item['slot_index']
            if slots[index].profile_name != name or (minute, index) in recorded:
                continue
            inside, offset = in_window(minute)
            if not inside:
                continue
            at = datetime.fromisoformat(minute)
            if offset is None:
                status = 'clock'
            elif minute in fired:
                status = 'occupied'
            elif at < current:
                # Only flag a passed minute between two observed scheduler ticks
                # under the same settings. No extrapolating across restarts.
                status = 'unclaimed' if coverage and coverage[0] < at < coverage[1] else 'unverified'
            elif item['status'] == 'conflict':
                status = 'overlap'
            else:
                status = 'due' if at == current else 'upcoming'
            rows.append(dict(at=minute, offset=offset, slot=index + 1, dispatch=status,
                             outcome=None, cause=None, recovered=False))
        future = forecast(config, current, fired, blocked=blocked)
        for item in future['rows']:
            index = item['slot_index']
            if item['status'] == 'candidate' and slots[index].profile_name == name:
                upcoming = dict(at=item['scheduled_at'], slot=index + 1, offset=item['offset'])
                break
        warnings = sum(1 for item in future['notices'] if slots[item['slot_index']].profile_name == name
                       and item['status'] in ('invalid', 'review', 'no_days', 'expired'))

    rows.sort(key=lambda r: (r['at'], r['slot']))
    return dict(enabled=config.enabled, blocked=blocked, next=upcoming, rows=rows[:_LIMIT],
                truncated=(oversized and now < end) or len(rows) > _LIMIT, warnings=warnings)
