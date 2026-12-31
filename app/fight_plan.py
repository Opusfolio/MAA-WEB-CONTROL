"""Read-only stage projection for a single unsaved Fight, using the queue compiler."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .fight_stages import FOLLOW_REGULAR, supply_label
from .mapper import profile_to_append_calls
from .models import AdbConfig, Profile, TaskDefinition
from .options import CLIENT_TIMEZONE_OFFSETS, _stage_client_data, activity_expiry_window
from .queue_rules import game_day


Stage = Annotated[str, Field(max_length=128)]
Plan = Annotated[list[Stage], Field(max_length=64)]
Weekday = Annotated[str, Field(pattern=r"^[0-6]$")]


class FightPlanRequest(BaseModel):
    # No profile, credentials, report IDs, stone/medicine counts or mutable task state.
    model_config = ConfigDict(extra="forbid", strict=True)

    client_type: str
    stage: Stage = ""
    stage_plan: Plan = Field(default_factory=list)
    use_alternate_stage: bool = True
    weekly_schedule: bool = False
    weekly_plan: dict[Weekday, Plan | Literal["@regular"]] = Field(default_factory=dict)
    custom_annihilation: bool = False
    annihilation_stage: Stage = ""
    has_times_limited: bool = False
    times: int | Annotated[str, Field(max_length=16)] = 0
    use_activity_expire: bool = False
    use_expiring_medicine: bool = False
    medicine_expire_hours: str = Field(default="48h", max_length=16)
    medicine_expire_days: int = Field(default=0, ge=0, le=999)


def preview_fight_plan(request: FightPlanRequest, source: Path, *, now: datetime | None = None) -> dict:
    client = request.client_type
    if client not in CLIENT_TIMEZONE_OFFSETS:
        raise ValueError("未知区服。")
    instant = now or datetime.now(timezone.utc)
    local = instant.astimezone(timezone(timedelta(hours=CLIENT_TIMEZONE_OFFSETS[client])))
    # Absence and empty lists have different meanings for old profiles.
    params = request.model_dump(exclude_unset=True, exclude={"client_type"})
    task = TaskDefinition(id="fight", type="Fight", params=params)
    draft = Profile(name="preview", adb=AdbConfig(client_type=client), tasks=[task])
    rows = []
    for offset in range(7):
        when = instant + timedelta(days=offset)
        day = game_day(client, when)
        notes = []
        calls = profile_to_append_calls(draft, source_dir=source, now_utc=when, report_stage=notes.append)
        if calls:
            effective = calls[0].params
            stage = supply_label(effective["stage"]) or "当前/上次"
            expire_days = effective["medicine_expire_days"]
            plan = effective.get("stage_plan", [])
            detail = f"第 {plan.index(effective['stage']) + 1} 项" if len(plan) > 1 else ""
        else:
            stage = None
            expire_days = 0
            detail = notes[-1] if notes else "周计划未安排"
        if request.weekly_schedule and request.weekly_plan.get(str(day.weekday())) == FOLLOW_REGULAR:
            detail = "跟随常规" + ("，" + detail if detail else "")
        rows.append(dict(day=day.isoformat(), weekday=day.weekday(), stage=stage, detail=detail,
                         medicine_expire_days=expire_days))
    window = activity_expiry_window(_stage_client_data(source, client), client, instant)
    return dict(client_type=client, local_time=local.strftime("%H:%M"), rows=rows, activity_expiry=window)
