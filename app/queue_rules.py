"""Read-only rules shared by preflight, submission and last-moment dispatch."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .host_commands import validate_adb_path, validate_command
from .infrast_plans import InfrastPlan, select_infrast_plan
from .inventory import CORE_UNLIMITED_TIMES
from .options import CLIENT_TIMEZONE_OFFSETS, YJ_DAY_START_HOUR
from .profile_metadata import task_step_ids
from .resource_paths import normalize_client_type
from .startup_policy import validate_switch, validate_switch_calls

if TYPE_CHECKING:
    from .models import AppendCall, Profile


UNLIMITED_TASK_TIMES = 99999


def game_day(client: str, now: datetime) -> date:
    offset = CLIENT_TIMEZONE_OFFSETS.get(normalize_client_type(client), 8)
    return (now.astimezone(timezone.utc) + timedelta(hours=offset - YJ_DAY_START_HOUR)).date()


def validate_queue_source(profile: Profile) -> None:
    validate_adb_path(profile.adb.adb_path)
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
            call.type == "DepotMaintain"
            or (call.type == "Infrast" and p.get("mode") == 10000)
            or (call.type == "Mall" and (p.get("visit_friends_once") or p.get("credit_fight_once")))
        ):
            raise ValueError("执行记录不可用，无法安全处理库存保持、自定义排班或每日限次。")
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


def mall_params(params: dict[str, Any], daily: dict[str, Any]) -> dict[str, Any]:
    result = params.copy()
    for flag, alias in (("visit_friends", "visit_once"), ("credit_fight", "mall_fight_once")):
        legacy = result.pop(alias, False)
        once = bool(result.pop(f"{flag}_once", legacy))
        if once and daily.get(flag):
            result[flag] = False
    return result


def selected_plan(call: AppendCall, state: dict[str, Any], source_dir: Path, now: datetime) -> InfrastPlan:
    cursors = state.get("infrast", {}).get(call.task_id, {})
    return select_infrast_plan(source_dir, call.params, now.astimezone(), cursors)
