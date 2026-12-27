"""Read-only host calendar. No profile loads, live checks or task compilation for the list."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING

from .schedule_policy import plan_week

if TYPE_CHECKING:
    from .models import SchedulerConfig


def _host_offset(minute: str) -> str | None:
    # Resolve each civil minute using the host's rules *at that date*, never
    # today's fixed offset or the browser's clock. Don't guess across DST.
    wall = datetime.fromisoformat(minute)
    try:
        instant = wall.astimezone(timezone.utc)
        local = instant.astimezone()
        if local.replace(tzinfo=None) != wall or wall.replace(fold=1).astimezone(timezone.utc) != instant:
            return None
        return local.isoformat(timespec="minutes")[16:]
    except (ValueError, OSError, OverflowError):
        return None


def forecast(config: SchedulerConfig, now: datetime, fired: dict[str, set[int]], *, blocked: bool) -> dict:
    slots = config.slots if config.enabled else []
    if sum(slot.enabled for slot in slots) > 128:
        raise ValueError("预览最多支持 128 条启用的定时，不影响实际调度。")
    plan = plan_week(slots, now, fired)
    offsets = {}
    for row in plan["rows"]:
        minute = row["scheduled_at"]
        if minute not in offsets:
            offsets[minute] = _host_offset(minute)
        row["offset"] = offsets[minute]
        if row["offset"] is None and row["status"] != "occupied":
            row.update(status="clock", winner=None)

    launch = config.emulator_launch
    return dict(**plan, revision=config.revision, enabled=config.enabled, blocked=blocked,
                offset=now.astimezone().isoformat(timespec="minutes")[16:],
                slots=[dict(slot_index=i, profile_name=s.profile_name, once=s.once,
                            mode="snapshot" if s.snapshot_id else "follow", force_start=s.force_start,
                            launch=bool(s.start_emulator and launch.enabled and launch.command.strip()))
                       for i, s in enumerate(slots) if s.enabled])
