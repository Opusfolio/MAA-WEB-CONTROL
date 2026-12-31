"""Passive server-side observation; never load a profile, call the runner or touch a device."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from .run_watch import RunWatch


class ProgressService:
    def __init__(self, reports, ledger):
        self._reports, self._ledger = reports, ledger
        self._watch = RunWatch()
        self._hint = self._identity = self._task = None

    def poll(self, now: datetime) -> dict | None:
        identity = self._reports.active_identity()
        if identity != self._identity:
            self._watch = RunWatch()
        self._identity, self._hint = identity, None
        run = self._reports.latest(identity) if identity else None
        if not run or run['simulated']:
            return self._watch.observe(None, [], now)
        if self._ledger:
            run['receipts'] = self._ledger.run_summary(identity, run['id'])
        self._hint = self._watch.observe(run, self._reports.retained(identity), now)
        return dict(self._hint) if self._hint else None

    def hint(self, identity: str, now: datetime, run: dict | None, receipts: dict | None, *,
             fixed_minutes: int = 0, observed_at: datetime | None = None) -> dict | None:
        # Check all evidence again: an attempt, room or settlement can change
        # between the background poll and a foreground read of the same run.
        if not run or identity != self._identity or identity != self._reports.active_identity():
            return None
        if fixed_minutes:
            return self._watch.fixed_hint(dict(run, receipts=receipts), now, fixed_minutes, observed_at)
        if not self._hint or not self._watch.matches(dict(run, receipts=receipts), now):
            return None
        return {k: v for k, v in self._hint.items() if k != 'run_id'}

    async def _loop(self):
        while True:
            try:
                self.poll(datetime.now(timezone.utc))
            except Exception:
                # Losing observation is never a reason to interfere with a run.
                self._watch, self._identity, self._hint = RunWatch(), None, None
            await asyncio.sleep(30)

    def start(self):
        if not self._task or self._task.done():
            self._task = asyncio.create_task(self._loop())

    async def stop(self):
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        self._watch, self._identity, self._hint, self._task = RunWatch(), None, None, None
