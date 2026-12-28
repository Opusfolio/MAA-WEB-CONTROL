"""Bounded, synchronous projections shared by the dashboard and opt-in digests."""
from __future__ import annotations

from datetime import datetime, timedelta

from .daily_metrics import daily_metrics
from .daily_schedule import game_window, run_cause
from .execution_ledger import profile_identity
from .queue_rules import game_day
from .slot_binding import SchedulerConflict


def daily_overview(profile, runner, scheduler, now: datetime, *, previous: bool = False) -> dict:
    identity = profile_identity(profile)
    client = profile.adb.client_type
    day = game_day(client, now) - timedelta(days=int(previous))
    start, end = game_window(client, day)
    runs = runner.reports.retained(identity)
    receipts = runner.ledger.daily_receipts(identity) if runner.ledger else None
    totals = daily_metrics(day.isoformat(), runs, receipts)
    schedule = None
    if scheduler is not None:
        try:
            schedule = scheduler.daily(profile, day, now, runs)
        except SchedulerConflict:
            pass  # Never present a damaged schedule as a quiet day.
    causes = {}
    for run in runs or []:
        if run['day'] != day.isoformat() or run['simulated'] or run['status'] in ('completed', 'skipped', 'running'):
            continue
        cause = run_cause(run) or 'unknown'
        causes[cause] = causes.get(cause, 0) + 1
    return dict(identity=identity, day=day.isoformat(), as_of=now.isoformat(),
                start=start.astimezone().isoformat(timespec='minutes'), until=end.astimezone().isoformat(timespec='minutes'),
                schedule=schedule, causes=causes if runs is not None else None, **totals)
