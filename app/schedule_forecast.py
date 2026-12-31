"""Read-only host calendar. No profile loads, live checks or task compilation for the list."""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

from .host_commands import validate_command
from .queue_preview import require_unattended_queue, roster_only
from .schedule_policy import plan_week
from .slot_binding import SchedulerConflict, scheduled_summary

if TYPE_CHECKING:
    from .models import EmulatorLaunchConfig, Profile, SchedulerConfig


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


def candidate_time(plan: dict, index: int, at: str) -> datetime:
    """Use the server's own offset. Never parse an arbitrary client clock."""
    for row in plan["rows"]:
        if row["slot_index"] == index and row["status"] == "candidate":
            key = row["scheduled_at"] + row["offset"]
            if key == at:
                return datetime.fromisoformat(key).astimezone(timezone.utc)
    raise SchedulerConflict("该时刻已过期、已占用或不是首个到期项，请重新预览。")


def _inspect(profile: Profile, instant: datetime, preview: Callable) -> dict:
    try:
        result = preview(profile, at=instant)
        summary = scheduled_summary(result)
        try:
            require_unattended_queue(profile, result)
        except ValueError:
            status = "policy"
            if result.get("blocker"):
                status = "adapter"
            elif summary["risks"]:
                status = "risk"
            elif not any(row["status"] in ("ready", "conditional") for row in summary["rows"]):
                status = "empty"
        else:
            status = "eligible"
        return dict(status=status, summary=summary)
    except (OSError, TypeError, ValueError, LookupError, AttributeError, RuntimeError, OverflowError):
        # Mapper diagnostics may contain file names, commands or raw profile fields.
        return dict(status="invalid", summary=None)


def inspect_queue(profile: Profile, instant: datetime, launch: EmulatorLaunchConfig | None,
                  preview: Callable) -> dict:
    """Mirror the two unattended checks either side of an optional host launch."""
    result = _inspect(profile, instant, preview)
    if result["status"] != "eligible" or not launch or not launch.enabled or not launch.command.strip():
        return result
    if roster_only(result["summary"]["rows"]):
        return {**result, "skip_launch": True}
    try:
        validate_command(launch.command)
    except ValueError:
        return {**result, "status": "launch"}
    if not 0 <= launch.wait_seconds <= 300:
        return {**result, "status": "wait"}  # Legacy setting outside the editor's range.
    if launch.wait_seconds:
        later = instant + timedelta(seconds=launch.wait_seconds)
        result["after_wait"] = dict(at=later.astimezone().isoformat(sep=" ", timespec="seconds"),
                                    seconds=launch.wait_seconds, **_inspect(profile, later, preview))
    return result
