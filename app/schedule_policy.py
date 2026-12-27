"""Pure local wall-clock policy for TimerSlot-like objects (Monday=0).

Supply the host's naive datetime and the scheduler's full fired mapping, keyed
by 'YYYY-MM-DD HH:MM'. These functions never read the clock or mutate inputs.
A slot's identity is its list index, as in the scheduler's persisted claims.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence, Set
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Protocol


class _Slot(Protocol):
    enabled: bool
    once: bool
    time: str
    weekdays: list[int]
    # Legacy objects can lack once_at entirely.


_Claims = Mapping[str, Set[int]]
UNARMED_REVIEW = "单次定时缺少有效日期，已停用，请复核后重新启用"


def claims_minute(status: str, message: str) -> bool:
    # An attempted dispatch may itself end in 'review'. Only the non-dispatch
    # diagnostic for an unarmed legacy slot and expiry leave a minute free.
    return status != "expired" and not (status == "review" and message == UNARMED_REVIEW)


def _local_minute(now: datetime) -> datetime:
    if not isinstance(now, datetime) or now.tzinfo is not None:
        raise ValueError("expected a naive host-local datetime")
    return now.replace(second=0, microsecond=0)


def _key(value: datetime) -> str:
    return value.isoformat(sep=" ", timespec="minutes")


def validate_minute_key(value: str) -> str:
    if _key(_local_minute(datetime.fromisoformat(value))) != value:
        raise ValueError("invalid local minute key")
    return value


def _rule(slot: _Slot) -> tuple[time, frozenset[int]]:
    days = slot.weekdays
    if not isinstance(days, (list, tuple)) or any(type(d) is not int or not 0 <= d <= 6 for d in days):
        raise ValueError("weekdays must contain integers from 0 to 6")
    # Keep the legacy H, HH and H:M forms, but not seconds or signed numbers.
    if not isinstance(slot.time, str) or not re.fullmatch(r"[0-9]{1,2}(?::[0-9]{1,2})?", slot.time.strip()):
        raise ValueError("invalid timer time")
    hour, _, minute = slot.time.strip().partition(":")
    return time(int(hour), int(minute or 0)), frozenset(days)


def _stored_minute(slot: _Slot, clock: time, days: frozenset[int]) -> str | None:
    value = getattr(slot, "once_at", None)
    if not isinstance(value, str):
        return None
    try:
        day = date.fromisoformat(value[:10])
    except ValueError:
        return None
    # Exact round trip also rejects seconds, offsets and inconsistent rules.
    if day.weekday() not in days or value != _key(datetime.combine(day, clock)):
        return None
    return value


def resolve_once_at(
    slot: _Slot, previous: _Slot | None, now: datetime, fired: _Claims | None = None,
) -> str | None:
    """Return the server-owned once_at for a settings save, never for a load/tick.

    Pass the stored slot at the same index, or None for a new slot. Only a new
    enabled once, a disabled-to-enabled transition, or a changed time/day rule
    arms a date. Never trust a submitted once_at. Unchanged old dates (even past
    ones) stay fixed; missing/invalid dates stay unarmed for review. Empty days
    mean no execution. Invalid new one-shot rules raise ValueError.
    """
    now = _local_minute(now)
    if type(slot.enabled) is not bool or type(slot.once) is not bool:
        raise ValueError("enabled and once must be booleans")
    if not slot.once:
        return None
    clock, days = _rule(slot)
    if not days:
        return None
    if previous is not None and previous.once and (previous.enabled or not slot.enabled):
        try:
            old_rule = _rule(previous)
        except ValueError:
            old_rule = None  # A corrected rule is an edit, not an ordinary save.
        if old_rule == (clock, days):
            return _stored_minute(previous, clock, days)
    if not slot.enabled:
        return None

    # A rollback can leave several *future* minutes already occupied. The
    # first unclaimed occurrence may therefore be more than a week away.
    candidate = datetime.combine(now.date(), clock)
    while True:
        if candidate >= now and candidate.weekday() in days:
            key = _key(candidate)
            if not fired or key not in fired:
                return key
        if candidate.date() == date.max:
            raise ValueError("next timer date is out of range")
        candidate += timedelta(days=1)


def requires_once_confirmation(previous: Sequence[_Slot], updated: Sequence[_Slot]) -> bool:
    """After resolving server dates, decide if a legacy unversioned PUT is unsafe.

    Don't let an old page reactivate/renew a single, or first erase its once
    marker so a second stale PUT could recreate it as new at the same index.
    """
    for index, old in enumerate(previous):
        if not old.once:
            continue
        if index >= len(updated) or not updated[index].once:
            return True
        new = updated[index]
        if new.enabled and (not old.enabled or getattr(new, "once_at", None) != getattr(old, "once_at", None)):
            return True
    return False


@dataclass(frozen=True)
class MinutePlan:
    """Indices for one atomic commit; only dispatch may start a callback."""

    minute: str
    dispatch: int | None
    conflicts: tuple[int, ...]
    expired: tuple[int, ...]
    review: tuple[int, ...]
    disable: tuple[int, ...]

    @property
    def claimed(self) -> tuple[int, ...]:
        """New claims to union with fired[minute], independent of history size."""
        return self.conflicts if self.dispatch is None else (self.dispatch, *self.conflicts)


def plan_minute(slots: Sequence[_Slot], now: datetime, fired: _Claims | None = None) -> MinutePlan:
    """Classify enabled slots without changing them or performing any dispatch.

    No catch-up: overdue singles expire even on an unselected weekday. Unknown
    legacy dates need review, not a new deadline. A previously occupied minute
    cannot acquire a second winner after an edit, restart or clock rollback.
    Persist disablements (including expired/review-only plans) and new claims
    before starting the one winner; a failure never promotes a conflict.
    """
    return _plan_indexed(enumerate(slots), now, fired)


def _plan_indexed(slots: Iterable[tuple[int, _Slot]], now: datetime, fired: _Claims | None) -> MinutePlan:
    now = _local_minute(now)
    minute = _key(now)
    # Even a surviving minute key with lost indices is evidence of a claim.
    occupied = fired.get(minute) if fired else None
    dispatch = None
    conflicts, expired, review, disable = [], [], [], []
    for index, slot in slots:
        if slot.enabled is not True or type(slot.once) is not bool:
            continue
        try:
            clock, days = _rule(slot)
        except ValueError:
            # A malformed legacy slot must not block other valid timers.
            if slot.once:
                review.append(index)
                disable.append(index)
            continue
        if not days:
            continue
        if slot.once:
            due = _stored_minute(slot, clock, days)
            if due is not None and due > minute:
                continue
            disable.append(index)
            if due is None:
                review.append(index)
                continue
            if due < minute:
                expired.append(index)
                continue
        elif now.weekday() not in days or now.time() != clock:
            continue
        if occupied is not None and index in occupied:
            continue
        if occupied is not None or dispatch is not None:
            conflicts.append(index)
        else:
            dispatch = index

    return MinutePlan(minute, dispatch, tuple(conflicts), tuple(expired), tuple(review), tuple(disable))


def plan_week(slots: Sequence[_Slot], now: datetime, fired: _Claims | None = None) -> dict:
    """Project [current host minute, same minute next week), without arming or claiming.

    Visit at most seven occurrences per slot, not every tick. Keep the original
    indices and ordering when applying the very same arbitration as a live tick.
    """
    start = _local_minute(now)
    first_key, end_key = _key(start), _key(start + timedelta(days=7))
    minutes: dict[datetime, list[tuple[int, _Slot]]] = {}
    notices = []
    for index, slot in enumerate(slots):
        if slot.enabled is not True or type(slot.once) is not bool:
            continue
        try:
            clock, days = _rule(slot)
        except ValueError:
            notices.append(dict(slot_index=index, status="review" if slot.once else "invalid"))
            continue
        if not days:
            notices.append(dict(slot_index=index, status="no_days"))
        elif slot.once:
            due = _stored_minute(slot, clock, days)
            if due is None:
                notices.append(dict(slot_index=index, status="review"))
            elif not first_key <= due < end_key:
                notices.append(dict(slot_index=index, status="expired" if due < first_key else "later",
                                    scheduled_at=due))
            else:
                minutes.setdefault(datetime.fromisoformat(due), []).append((index, slot))
        else:
            first = datetime.combine(start.date(), clock)
            if first < start:
                first += timedelta(days=1)
            for day in days:
                at = first + timedelta(days=(day - first.weekday()) % 7)
                minutes.setdefault(at, []).append((index, slot))

    rows = []
    for at, group in sorted(minutes.items()):
        plan = _plan_indexed(group, at, fired)
        for index, _ in group:
            # A claim can outlive its slot or even the whole configuration.
            # Don't attribute that historical dispatch to a current slot.
            status = "occupied" if plan.dispatch is None else "candidate" if index == plan.dispatch else "conflict"
            rows.append(dict(scheduled_at=plan.minute, slot_index=index, status=status,
                             winner=plan.dispatch if status == "conflict" else None))
    return dict(start=first_key, until=end_key, rows=rows, notices=notices)
