"""Read-only rules shared by preflight, submission and last-moment dispatch."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .adb_connection import adb_executable
from .fight_stages import UNLIMITED_TASK_TIMES as UNLIMITED_TASK_TIMES
from .host_commands import validate_command
from .infrast_plans import InfrastPlan, select_infrast_plan
from .inventory import CORE_UNLIMITED_TIMES
from .mall_policy import has_daily_limit, mall_params as mall_params
from .options import CLIENT_TIMEZONE_OFFSETS, YJ_DAY_START_HOUR
from .profile_metadata import task_step_ids
from .resource_paths import normalize_client_type
from .startup_policy import validate_switch, validate_switch_calls

if TYPE_CHECKING:
    from .models import AppendCall, Profile


def game_day(client: str, now: datetime) -> date:
    offset = CLIENT_TIMEZONE_OFFSETS.get(normalize_client_type(client), 8)
    return (now.astimezone(timezone.utc) + timedelta(hours=offset - YJ_DAY_START_HOUR)).date()


def validate_queue_source(profile: Profile) -> None:
    adb_executable(profile.adb)
    if normalize_client_type(profile.adb.client_type) not in CLIENT_TIMEZONE_OFFSETS:
        raise ValueError("连接区服无法识别，请先检查客户端设置。")
    first = next((t for t in profile.tasks if t.enabled), None)
    validate_switch(((t.enabled, t is first, t.params) for t in profile.tasks if t.type == "StartUp"),
                    profile.adb.client_type)
    # An expanded id must never be mistaken for a different task's receipt.
    occupied: set[str] = set()
    for task in profile.tasks:
        if not task.enabled:
            continue
        ids = task_step_ids(task.id, task.type, task.params)
        if not task.id.strip() or occupied.intersection(ids):
            raise ValueError("启用任务的编号为空或与其他任务、展开步骤重复，请检查队列。")
        occupied.update(ids)


def validate_compiled_calls(profile: Profile, calls: list[AppendCall], *, has_ledger: bool) -> None:
    validate_switch_calls(profile, calls)
    for index, call in enumerate(calls):
        p = call.params
        if not has_ledger and (
            call.type in ("DepotMaintain", "Yituliu")
            or (call.type == "Infrast" and p.get("mode") == 10000)
            or (call.type == "Mall" and has_daily_limit(p))
        ):
            raise ValueError("执行记录不可用，无法安全处理库存保持、自定义排班、自动同步或每日限次。")
        if call.type == "Infrast" and p.get("enable", True) and not p.get("facility"):
            raise ValueError("基建换班至少要选一项设施；不需换班请取消勾选该任务。")
        if call.type == "Fight":
            checked_count(p.get("medicine", 0), "药剂数量")
            checked_count(p.get("times", CORE_UNLIMITED_TIMES), "作战次数")
        if call.type == "Recruit":
            checked_count(p.get("times", 0), "公招次数")
            if p.get("expedite"):
                checked_count(p.get("expedite_times", 0), "加急次数")
        if call.type == "StartUp":
            if p.get("auto_update_game") is True:
                client = normalize_client_type(profile.adb.client_type)
                if index != 0 or client not in {"Official", "Bilibili"} or normalize_client_type(
                    p.get("client_type") or client
                ) != client:
                    raise ValueError("游戏资源自动更新仅支持首项开始唤醒，且须与连接的官服或 B 服一致。")
            for key in ("startup_retry_command_a", "startup_retry_command_b"):
                command = str(p.get(key) or "").strip()
                if command:
                    validate_command(command)


def checked_count(value: Any, label: str) -> int:
    if type(value) is not int or not 0 <= value <= CORE_UNLIMITED_TIMES:
        raise ValueError(f"{label}必须是非负整数，无法计算本次预算。")
    return value


def target_allowance(params: dict[str, Any], target: dict[str, Any], resource: str) -> int:
    enabled = f"use_{resource}"
    return target[resource] if params.get(enabled) and target.get(enabled) else 0


def inventory_allowance(params: dict[str, Any], resource: str) -> int:
    values = (target_allowance(params, row, resource) for row in params["targets"])
    return max(values, default=0) if params.get("only_first") else sum(values)


def userdata_due(last: str | None, day: str, interval: str) -> bool:
    if not last or interval == "EveryTime":
        return True
    previous = datetime.fromisoformat(last).date()
    current = date.fromisoformat(day)
    if interval == "Daily":
        return previous != current
    if interval == "Weekly":
        return previous.isocalendar()[:2] != current.isocalendar()[:2]
    return True


def scan_due(state: dict, task_id: str, kind: str, day: str, interval: str) -> bool:
    """Older ledgers only know when the whole configured task last completed."""
    if interval not in ("Daily", "Weekly"):
        return True
    if "userdata_sync" in state:
        dates = state["userdata_sync"]
        key = kind
    else:
        dates = state.get("userdata", {})
        key = task_id
    last = dates.get(key) if isinstance(dates, dict) else None
    if not isinstance(last, str):
        return True
    try:
        if date.fromisoformat(last).isoformat() != last or last > day:
            return True
    except ValueError:
        return True
    return userdata_due(last, day, interval)


def empty_scan_reason(params: dict) -> str | None:
    if params.get("update_depot", True) or params.get("update_oper_box", True):
        return None
    return "仓库和干员箱均未勾选，跳过更新数据"


def use_sync_for_period(params: dict) -> bool:
    return ((params.get("skip_if_yituliu_synced") is True or params.get("oper_box_source") == "yituliu")
            and params.get("update_oper_box", True) is True
            and params.get("trigger_interval") in ("Daily", "Weekly"))


def roster_due(synced_day: str | None, day: str, interval: str) -> bool:
    """Only the complete external record, never a previous game scan, can satisfy this read."""
    return not synced_day or synced_day > day or userdata_due(synced_day, day, interval)


def scan_skip_reason(state: dict, task_id: str, kind: str, day: str, interval: str,
                     *, synced_day: str | None = None) -> str | None:
    """Use the same server game day for the decision and its displayed boundary."""
    record = "（沿用旧任务记录）" if "userdata_sync" not in state else ""
    if kind == "Yituliu" or scan_due(state, task_id, kind, day, interval):
        if kind not in ("OperBox", "Yituliu") or roster_due(synced_day, day, interval):
            return None
        record = "（已同步一图流练度）" if kind == "Yituliu" else "（已同步一图流练度，跳过游戏识别）"
    current = date.fromisoformat(day)
    weekly = interval == "Weekly"
    following = current + timedelta(days=7 - current.weekday() if weekly else 1)
    period = "本周" if weekly else "本游戏日"
    return f"{period}已更新{record}，下个周期从区服时间 {following} {YJ_DAY_START_HOUR:02d}:00 开始"


def shift_cursors(state: dict, task_id: str) -> dict:
    shifts = state.get("infrast", {})
    if not isinstance(shifts, dict) or not isinstance(shifts.get(task_id, {}), dict):
        raise ValueError("基建轮换记录格式损坏，请先核对执行记录。")
    return shifts.get(task_id, {})


def selected_plan(call: AppendCall, state: dict[str, Any], source_dir: Path, now: datetime) -> InfrastPlan:
    cursors = shift_cursors(state, call.task_id) if call.params.get("plan_mode") == "rotate" else {}
    return select_infrast_plan(source_dir, call.params, now.astimezone(), cursors)


def bind_shift_reviews(calls: list[AppendCall], state: dict, source_dir: Path, now: datetime, *, available: bool,
                       profile: Profile) -> None:
    """Bind only the compiled copy. Manual review and approval include this private field."""
    weekly = {t.id for t in profile.tasks if t.enabled and t.type == "Infrast" and t.params.get("weekly_schedule")}
    for call in calls:
        p = call.params
        if call.type != "Infrast" or p.get("mode") != 10000 or p.get("enable") is False:
            continue
        if p.get("plan_mode") == "rotate" and not available:
            raise ValueError("执行记录不可用，不能安全轮换基建计划。")
        p["_shift_review"] = selected_plan(call, state, source_dir, now).review
        if call.task_id in weekly:
            p["_shift_day"] = game_day(profile.adb.client_type, now).isoformat()
