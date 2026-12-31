from __future__ import annotations

import json
import re
from collections.abc import Callable
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Any

from .adb_connection import normalize_touch_mode
from .award_policy import award_params
from .custom_policy import custom_params
from .fight_stages import AUTO_SUPPLIES, fight_for_day, fight_limit, select_stage
from .fight_targets import valid_item
from .infrast_policy import infrast_params, infrast_weekdays
from .inventory import inventory_medicine_days, normalize_inventory_params
from .mall_policy import compile_mall, guard_credit_fights
from .models import AppendCall, Profile, TaskDefinition
from .options import (EXCLUDED_DROP_IDS, activity_medicine_days,
                      fight_series_max, operator_options, stage_availability)
from .progression import compile_progression
from .queue_rules import UNLIMITED_TASK_TIMES, game_day
from .recruit_policy import recruit_params
from .reporting import SERVICES, compile_reporting
from .resource_paths import normalize_client_type, resolve_maa_root
from .roguelike_policy import compile_roguelike


SUPPORTED_TASK_TYPES = {
    "StartUp",
    "Fight",
    "Infrast",
    "Recruit",
    "Mall",
    "Award",
    "SwitchTheme",
    "Roguelike",
    "Copilot",
    "SSSCopilot",
    "CloseDown",
    "Depot",
    "OperBox",
    "OperProgress",
    "DepotMaintain",
    "Reclamation",
    "Custom",
    "UserDataUpdate",
}

STARTUP_CLIENT_TYPES = {
    "官服": "Official",
    "B服": "Bilibili",
    "Bilibili服": "Bilibili",
    "国际服 (YostarEN)": "YoStarEN",
    "日服 (YostarJP)": "YoStarJP",
    "韩服 (YostarKR)": "YoStarKR",
    "繁中服 (txwy)": "txwy",
}

STAGE_VALUE_ALIASES = {
    **AUTO_SUPPLIES,
    "当前/上次": "",
    "当前": "",
    "上次": "",
    "CurrentStage": "",
    "CE": "CE-6",
    "龙门币": "CE-6",
    "龙门币-6/5": "CE-6",
    "LS": "LS-6",
    "经验": "LS-6",
    "经验-6/5": "LS-6",
    "狗粮": "LS-6",
    "CA": "CA-5",
    "技能": "CA-5",
    "技能-5": "CA-5",
    "AP": "AP-5",
    "红票": "AP-5",
    "红票-5": "AP-5",
    "SK": "SK-5",
    "碳": "SK-5",
    "碳-5": "SK-5",
    "炭": "SK-5",
    "AN": "Annihilation",
    "剿灭": "Annihilation",
    "剿灭模式": "Annihilation",
    "当期剿灭": "Annihilation",
    "Chernobog": "Chernobog@Annihilation",
    "切尔诺伯格": "Chernobog@Annihilation",
    "LungmenOutskirts": "LungmenOutskirts@Annihilation",
    "龙门外环": "LungmenOutskirts@Annihilation",
    "LungmenDowntown": "LungmenDowntown@Annihilation",
    "龙门市区": "LungmenDowntown@Annihilation",
    "奶/盾芯片": "PR-A-1",
    "奶/盾芯片组": "PR-A-2",
    "术/狙芯片": "PR-B-1",
    "术/狙芯片组": "PR-B-2",
    "先/辅芯片": "PR-C-1",
    "先/辅芯片组": "PR-C-2",
    "近/特芯片": "PR-D-1",
    "近/特芯片组": "PR-D-2",
}

MALL_DROP_FALLBACK = "不选择"
RECLAMATION_THEME_VALUES = {
    "沙洲遗闻": "Tales",
    "沙中之火": "Fire",
    "沙中之火（活动未开放）": "Fire",
    "重启锚点": "RelaunchAnchor",
}
RECLAMATION_STRATEGY_MODE_VALUES = {
    "无存档": 0,
    "有存档": 1,
}
RECLAMATION_INCREMENT_MODE_VALUES = {
    "连点": 0,
    "长按": 1,
}

class TaskMappingError(ValueError):
    """Raised when a web task cannot be translated to a MaaCore append call."""


class QueueTaskError(TaskMappingError):
    """One-based position in the original queue, before filtering and expansion."""

    def __init__(self, position: int, message: str):
        super().__init__(message)
        self.position = position


def task_to_append_call(task: TaskDefinition) -> AppendCall | None:
    calls = task_to_append_calls(task)
    return calls[0] if calls else None


def task_to_append_calls(task: TaskDefinition) -> list[AppendCall]:
    """一个 Web 任务可能展开成多个 MaaCore 任务（如 UserDataUpdate → Depot + OperBox）。"""
    if not task.enabled:
        return []
    if task.type == "UserDataUpdate":
        return _userdata_update_calls(task)
    call = _single_append_call(task)
    return [call] if call is not None else []


def _userdata_update_calls(task: TaskDefinition) -> list[AppendCall]:
    """MaaCore 没有 UserDataUpdate 任务类型，原版是在 GUI 层展开成 Depot 与 OperBox。"""
    params = deepcopy(task.params)
    calls: list[AppendCall] = []
    if bool(params.get("update_depot", True)):
        calls.append(AppendCall(task_id=f"{task.id}:depot", type="Depot", params={"enable": True}))
    if bool(params.get("update_oper_box", True)):
        source = params.get("oper_box_source", "game")
        if source not in ("game", "yituliu"):
            raise TaskMappingError("干员箱更新来源无效，请重新选择。")
        # This step is consumed by the Web runner, never appended to MaaCore.
        kind = "Yituliu" if source == "yituliu" else "OperBox"
        calls.append(AppendCall(task_id=f"{task.id}:operbox", type=kind, params={"enable": True}))
    return calls


def _single_append_call(
    task: TaskDefinition,
    *,
    availability: dict[str, bool] | None = None,
    report_stage: Callable[[str], None] | None = None,
    source_dir: Path | None = None,
    client_type: str | None = None,
    now: datetime | None = None,
) -> AppendCall | None:
    if task.type not in SUPPORTED_TASK_TYPES:
        raise TaskMappingError("不支持此任务类型，请检查任务设置。")

    params = deepcopy(task.params)
    _normalize_common_fields(params)
    if task.type == "Copilot":
        if params.get("operbox_data_path") or params.get("operbox_version"):
            raise TaskMappingError("请在自动战斗中核对一图流辅助编队，不支持从任务配置指定练度文件。")
        params.pop("operbox_data_path", None)
        params.pop("operbox_version", None)

    mapped_type = task.type
    if task.type == "Fight":
        source = source_dir or resolve_maa_root()
        client = normalize_client_type(client_type or params.get("client_type"))
        now = now or datetime.now(timezone.utc)
        if availability is None:
            availability = stage_availability(source, client, now)
        try:
            if not select_stage(params, availability, _normalize_stage_str, report_stage):
                return None
            limit = fight_limit(params, UNLIMITED_TASK_TIMES)
        except ValueError as exc:
            raise TaskMappingError(str(exc)) from exc
        if limit == 0:
            if report_stage:
                report_stage("指定作战次数为 0，跳过本项作战。")
            return None
        if limit is not None:
            params["times"] = limit
        _map_fight(params)
        if params["series"] > 6 and params["series"] > fight_series_max(source, client):
            raise TaskMappingError(f"{client} 当前资源仅支持最高 6 倍代理。")
        if params.pop("use_activity_expire", False) is True:
            params["medicine_expire_days"] = max(params["medicine_expire_days"], activity_medicine_days(source, client, now))
        stage = params["stage"]
        if stage.lower().startswith("ssreopen"):
            if not re.fullmatch(r"SSReopen-[A-Za-z]{2}", stage):
                raise TaskMappingError("复刻连战关卡应为 SSReopen-XX，末尾为两个活动字母。")
            params["stage"] = "SSReopen-" + stage[-2:].upper()
            if report_stage:
                report_stage("SS 复刻按地图连续代理，不受普通次数上限约束；缺地图数据时核心最多尝试 12 关。")
    elif task.type == "StartUp":
        _map_startup(params)
    elif task.type in ("Recruit", "Infrast", "Mall", "Award"):
        try:
            params = {"Recruit": recruit_params, "Infrast": infrast_params,
                      "Mall": compile_mall, "Award": award_params}[task.type](params)
        except ValueError as exc:
            raise TaskMappingError(str(exc)) from exc
    elif task.type == "SwitchTheme":
        themes = params.get("themes", [])
        if not isinstance(themes, list) or any(not isinstance(theme, str) for theme in themes):
            raise TaskMappingError("更换主题的 themes 必须是字符串列表。")
        if any(re.search(r"[\r\n\0]", theme.strip()) for theme in themes):
            raise TaskMappingError("每个游戏主题名须为单行且不能含空字符。")
        params = {
            "themes": [name for theme in themes if (name := theme.strip())],
            "enable": params.get("enable", True),
        }
    elif task.type == "OperProgress":
        if params.get("enable") is False:
            return None
        try:
            operators = operator_options(source_dir or resolve_maa_root(), normalize_client_type(client_type),
                                         strict=True, include_ids=True)
            params = compile_progression(params, operators)
        except ValueError as exc:
            raise TaskMappingError(str(exc)) from exc
    elif task.type == "DepotMaintain":
        if params.get("enable") is False:
            return None
        try:
            params = normalize_inventory_params(params, normalize_stage=_normalize_stage_str)
            if params["use_activity_expire"] and now is not None:
                # Only queue compilation binds the clock and client. A saved
                # inventory preview supplies its own resource snapshot.
                days = activity_medicine_days(source_dir or resolve_maa_root(), normalize_client_type(client_type), now)
                params["medicine_expire_days"] = inventory_medicine_days(params, days)
        except ValueError as exc:
            raise TaskMappingError(str(exc)) from exc
    elif task.type == "Roguelike":
        client = normalize_client_type(client_type)
        try:
            params = compile_roguelike(
                params, client=client, warn=report_stage,
                operators=lambda: operator_options(source_dir or resolve_maa_root(), client, strict=True),
            )
        except ValueError as exc:
            raise TaskMappingError(str(exc)) from exc
        if params.get("enable") is False or params["starts_count"] == 0:
            return None
    elif task.type == "Reclamation":
        _map_reclamation(params)
    elif task.type == "Custom":
        try:
            params = custom_params(params)
        except ValueError as exc:
            raise TaskMappingError(str(exc)) from exc
    elif task.type == "CloseDown":
        _map_closedown(params)

    params.setdefault("enable", True)
    return AppendCall(task_id=task.id, type=mapped_type, params=params)


def profile_to_append_calls(
    profile: Profile,
    *,
    state_path: Path | None = None,
    source_dir: Path | None = None,
    report_stage: Callable[[str], None] | None = None,
    defer_save: list[Callable[[], None]] | None = None,
    now_utc: datetime | None = None,
    credit_context: Profile | None = None,
) -> list[AppendCall]:
    state = _load_interval_state(state_path) if state_path else {}
    calls: list[AppendCall] = []
    now = now_utc or datetime.now(timezone.utc)
    today = now.astimezone().date()  # legacy interval file stores host dates
    client = normalize_client_type(profile.adb.client_type)
    weekday = game_day(client, now).weekday()
    availability = None

    def calendar() -> dict[str, bool]:
        nonlocal availability
        if availability is None:
            availability = stage_availability(source_dir or resolve_maa_root(), client, now)
        return availability

    state_changed = False

    def append_row(task: TaskDefinition) -> None:
        nonlocal state_changed
        if task.enabled and task.type == "StartUp" and "client_type" not in task.params:
            # The integration protocol requires a client; never let a partial
            # profile silently select a different default on the core side.
            task = task.model_copy(deep=True)
            task.params["client_type"] = client
        if task.enabled and task.type == "Mall" and task.params.get("exclude_operators"):
            task = task.model_copy(deep=True)
            task.params["client_type"] = profile.adb.client_type
        if task.enabled and task.type == "Reclamation" and task.params.get("theme") in ("重启锚点", "RelaunchAnchor") and profile.adb.client_type == "txwy":
            raise TaskMappingError("重启锚点尚未适配繁中服。")
        if task.enabled and task.type == "Infrast":
            try:
                days = infrast_weekdays(task.params)
            except ValueError as exc:
                raise TaskMappingError(str(exc)) from exc
            if days is not None and weekday not in days:
                if report_stage:
                    report_stage("今日不在基建周计划内，跳过本项换班。")
                return
        if task.enabled and task.type == "Fight" and task.params.get("weekly_schedule"):
            try:
                selected = fight_for_day(task.params, weekday)
            except ValueError as exc:
                raise TaskMappingError(str(exc)) from exc
            if selected is None:
                if report_stage:
                    report_stage("周计划未安排，跳过本项作战。")
                return
            task = task.model_copy(deep=True)
            task.params = selected
        if task.enabled and task.type in ("Fight", "Roguelike", "OperProgress", "DepotMaintain"):
            call = _single_append_call(task, availability=calendar() if task.type == "Fight" else None, report_stage=report_stage,
                                       source_dir=source_dir, client_type=client, now=now)
            if call is not None:
                calls.append(call)
            return
        if task.enabled and task.type == "SwitchTheme":
            # The desktop queue omits empty candidate lists. Keep the raw
            # task mapper compatible with the Core's explicit skip callback.
            call = task_to_append_call(task)
            if call and call.params["themes"] and call.params.get("enable") is not False:
                calls.append(call)
            elif report_stage:
                report_stage("更换主题已跳过，未填写有效候选或任务内开关已关闭。")
            return
        if task.enabled and task.type == "UserDataUpdate":
            interval = _userdata_interval(task.params)
            if state_path is not None and _interval_already_satisfied(state.get(task.id), interval, today):
                return
            expanded = task_to_append_calls(task)
            if expanded and state_path is not None:
                state[task.id] = today.isoformat()
                state_changed = True
            calls.extend(expanded)
            return
        calls.extend(task_to_append_calls(task))

    for position, task in enumerate(profile.tasks, 1):
        try:
            append_row(task)
        except TaskMappingError as exc:
            raise QueueTaskError(position, str(exc)) from exc
        except (TypeError, AttributeError, ValueError, KeyError, OverflowError) as exc:
            # Conversion exceptions may include the original private parameter.
            raise QueueTaskError(position, "任务参数格式无效，请检查数值、列表和开关。") from exc

    included = {task.id for task in profile.tasks if task.enabled and task.type == "Fight"}
    excluded = [t.params for t in (credit_context.tasks if credit_context else ())
                if t.enabled and t.type == "Fight" and t.id not in included]
    guard_credit_fights(calls, excluded, weekday, calendar, _normalize_stage_str, report_stage)
    if state_path is not None and state_changed:
        if defer_save is None:
            _save_interval_state(state_path, state)
        else:
            defer_save.append(lambda: _save_interval_state(state_path, state))
    return calls


def _interval_already_satisfied(last_iso: Any, interval: str, today: Any) -> bool:
    if not isinstance(last_iso, str) or not last_iso:
        return False
    try:
        last_date = datetime.fromisoformat(last_iso).date()
    except ValueError:
        return False
    if interval == "Daily":
        return last_date == today
    if interval == "Weekly":
        return last_date.isocalendar()[:2] == today.isocalendar()[:2]
    return False


def _load_interval_state(path: Path) -> dict[str, str]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, FileNotFoundError):
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): str(v) for k, v in data.items()}


def _save_interval_state(path: Path, state: dict[str, str]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def _normalize_common_fields(params: dict[str, Any]) -> None:
    if "account_name" not in params and isinstance(params.get("account"), str):
        params["account_name"] = params["account"]
    if "client_type" in params:
        params["client_type"] = _normalize_client_type(params.get("client_type"))


def _map_startup(params: dict[str, Any]) -> None:
    _normalize_common_fields(params)
    params.pop("account", None)
    params.pop("switch_account", None)
    params.pop("kr_switch_enabled", None)
    if "touch_mode" in params:
        params["touch_mode"] = normalize_touch_mode(params["touch_mode"])


def _map_fight(params: dict[str, Any]) -> None:
    params.pop("weekly_plan", None)
    params.pop("weekly_schedule", None)
    params.pop("hide_series", None)
    params.pop("hide_unavailable_stage", None)
    _apply_custom_annihilation(params)
    _map_fight_resources(params)
    _map_fight_reporting(params)


def _apply_custom_annihilation(params: dict[str, Any]) -> None:
    if not bool(params.pop("custom_annihilation", False)):
        params.pop("annihilation_stage", None)
        return
    target = str(params.pop("annihilation_stage", "") or "").strip()
    if not target or target == "Annihilation":
        return
    canonical = _normalize_stage_str(target)
    if params.get("stage") == "Annihilation":
        params["stage"] = canonical
    plan = params.get("stage_plan")
    if isinstance(plan, list):
        params["stage_plan"] = [canonical if stage == "Annihilation" else stage for stage in plan]


def _map_fight_resources(params: dict[str, Any]) -> None:
    if "use_medicine" in params:
        params["medicine"] = _int_or_default(params.get("medicine"), 0) if params.get("use_medicine") else 0
    if "use_stone" in params or "stone" in params:
        params["stone"] = (_require_int(params.get("stone", 0), 0, 999, "源石数量")
                           if params.get("use_stone", True) is True else 0)
    params["series"] = _require_int(params.get("series", 0), -1, 10, "代理倍率")
    grandet = params.get("DrGrandet", params.pop("dr_grandet", False))
    if not isinstance(grandet, bool):
        raise TaskMappingError("饿朗台模式必须是布尔值。")
    params["DrGrandet"] = grandet
    # MaaCore FightTask::set_params 优先读 medicine_expire_days，只有该键缺失时才回退到
    # 已废弃的 expiring_medicine（且只区分 0/非 0）。原版 WPF 也只下发 medicine_expire_days。
    params["medicine_expire_days"] = _medicine_expire_days(params)
    params.pop("expiring_medicine", None)

    drops = _build_drops(params)
    if drops:
        if len(drops) > 100 or any(not valid_item(key) for key in drops):
            raise TaskMappingError("作战掉落须为最多 100 个有效材料 ID。")
        params["drops"] = {key: _require_int(value, 1, 999999, "掉落数量") for key, value in drops.items()}
    elif params.get("use_drops"):
        raise TaskMappingError("已启用指定材料，请至少选择一个有效掉落目标。")
    else:
        params.pop("drops", None)


def _map_fight_reporting(params: dict[str, Any]) -> None:
    try:
        reporting = compile_reporting(params)
    except ValueError as exc:
        raise TaskMappingError(str(exc)) from exc
    for name, _ in SERVICES:
        params.pop(f"{name}_id", None)
    params.update(reporting)
    if "server" in params:
        params["server"] = str(params.get("server", "CN"))
    if "client_type" in params:
        params["client_type"] = _normalize_client_type(params.get("client_type"))
    if "use_remaining_sanity_stage" in params:
        params["use_remaining_sanity_stage"] = bool(params.get("use_remaining_sanity_stage", False))
    if "remaining_sanity_stage" in params:
        params["remaining_sanity_stage"] = _normalize_stage_str(str(params.get("remaining_sanity_stage", "")))


def _require_int(value: Any, minimum: int, maximum: int, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise TaskMappingError(f"{label} 必须是 {minimum}–{maximum} 的整数。")
    return value


def _map_reclamation(params: dict[str, Any]) -> None:
    if "theme" in params:
        theme = str(params.get("theme", ""))
        params["theme"] = RECLAMATION_THEME_VALUES.get(theme, theme)
    if params.get("theme") == "Fire":
        raise TaskMappingError("沙中之火已关闭，请改用沙洲遗闻或重启锚点。")
    if params.get("theme", "Tales") not in {"Tales", "RelaunchAnchor"}:
        raise TaskMappingError("请选择沙洲遗闻或重启锚点。")
    if params.get("theme") == "RelaunchAnchor":
        mode = _normalize_int_choice(params.get("mode", 16))
        if type(mode) is not int or mode not in {16, 32, 48}:
            raise TaskMappingError("重启锚点仅支持 RA-1、RA-15、RA-4。")
        params["mode"] = mode
        for key in ("tools_to_craft", "tool_to_craft", "increment_mode", "num_craft_batches", "max_craft_count", "clear_store", "strategy"):
            params.pop(key, None)
        return
    if "mode" in params:
        params["mode"] = _normalize_int_choice(params.get("mode"))
    elif "strategy" in params:
        mode = _mode_from_prefix(params.get("strategy"), RECLAMATION_STRATEGY_MODE_VALUES)
        if mode is None:
            raise TaskMappingError("请核对沙洲遗闻的存档策略。")
        params["mode"] = mode
    _require_int(params.get("mode", 0), 0, 1, "沙洲遗闻策略")
    if "tools_to_craft" in params or "tool_to_craft" in params:
        tools = params.get("tools_to_craft", params.get("tool_to_craft"))
        if isinstance(tools, str):
            tools = re.split(r"[;；\r\n]", tools)
        if not isinstance(tools, list) or any(not isinstance(item, str) for item in tools):
            raise TaskMappingError("支援道具应为分号分隔的名称或字符串列表。")
        names = [item.strip() for item in tools if item.strip()]
        if any(not name.isprintable() for name in names):
            raise TaskMappingError("支援道具名称含无效字符。")
        params["tools_to_craft"] = names
    if "num_craft_batches" in params or "max_craft_count" in params:
        batches = params.get("num_craft_batches", params.get("max_craft_count"))
        if isinstance(batches, str) and re.fullmatch(r"[0-9]{1,10}", batches.strip()):
            batches = int(batches)
        params["num_craft_batches"] = _require_int(batches, 0, 2**31 - 1, "单次最大组装轮数")
    if "increment_mode" in params:
        params["increment_mode"] = _require_int(_normalize_increment_mode(params["increment_mode"]), 0, 1, "增加方式")
    if "clear_store" in params:
        value = params["clear_store"]
        if type(value) not in (bool, int) or value not in (0, 1):
            raise TaskMappingError("生息演算清商店开关须为布尔值。")
        params["clear_store"] = bool(value)
    for legacy in ("tool_to_craft", "max_craft_count", "strategy"):
        params.pop(legacy, None)
    if params.get("mode") == 1:
        params.setdefault("tools_to_craft", [])
        params.setdefault("increment_mode", 0)
        params.setdefault("num_craft_batches", 16)


def _map_closedown(params: dict[str, Any]) -> None:
    client_type = _normalize_client_type(params.get("client_type") or "Official")
    params.clear()
    params["client_type"] = client_type


USERDATA_TRIGGER_INTERVALS = {"EveryTime", "Daily", "Weekly"}


def _userdata_interval(params: dict[str, Any]) -> str:
    interval = str(params.get("trigger_interval", "EveryTime"))
    return interval if interval in USERDATA_TRIGGER_INTERVALS else "EveryTime"


def _normalize_stage_str(stage: str) -> str:
    if re.fullmatch(r"[a-zA-Z]{2}-[0-9]+", stage):
        return stage.upper()
    return STAGE_VALUE_ALIASES.get(stage, stage)


def _normalize_client_type(value: Any) -> str:
    text = str(value or "")
    return STARTUP_CLIENT_TYPES.get(text, text)


def _normalize_int_choice(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    match = re.fullmatch(r"(?:([0-9]{1,10})|.*\(\s*([0-9]{1,10})\s*\))", value.strip())
    return int(match[1] or match[2]) if match else value


def _mode_from_prefix(value: Any, mapping: dict[str, int]) -> int | None:
    text = str(value)
    for prefix, mode in mapping.items():
        if text.startswith(prefix):
            return mode
    return None


def _normalize_increment_mode(value: Any) -> Any:
    normalized = _normalize_int_choice(value)
    if isinstance(normalized, int):
        return normalized
    return RECLAMATION_INCREMENT_MODE_VALUES.get(str(value), value)


def _int_or_default(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _medicine_expire_days(params: dict[str, Any]) -> int:
    if not params.get("use_expiring_medicine", "medicine_expire_days" in params):
        return 0
    value = params.get("medicine_expire_days")
    if value is not None:
        return _require_int(value, 0, 999, "临期药天数")
    raw = str(params.get("medicine_expire_hours", "48h")).lower().replace("小时", "h")
    digits = "".join(ch for ch in raw if ch.isdigit())
    if not digits:
        return 2
    hours = int(digits)
    return max(hours // 24, 0)


_drop_map_cache: dict[str, str] | None = None
_drop_map_mtime: float = 0.0
_drop_map_path: Path | None = None
_drop_map_lock = Lock()


def _drop_name_to_id_map() -> dict[str, str]:
    global _drop_map_cache, _drop_map_mtime, _drop_map_path
    path = resolve_maa_root() / "resource" / "item_index.json"
    try:
        current_mtime = path.stat().st_mtime
    except OSError:
        return _drop_map_cache or {}
    with _drop_map_lock:
        if _drop_map_cache is not None and current_mtime == _drop_map_mtime and path == _drop_map_path:
            return _drop_map_cache
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return _drop_map_cache or {}
        if not isinstance(data, dict):
            return _drop_map_cache or {}
        result: dict[str, str] = {}
        for item_id, item in data.items():
            if not str(item_id).isdigit() or str(item_id) in EXCLUDED_DROP_IDS:
                continue
            name = item.get("name") if isinstance(item, dict) else None
            if name:
                result[str(name)] = str(item_id)
        _drop_map_cache = result
        _drop_map_mtime = current_mtime
        _drop_map_path = path
        return result


def _build_drops(params: dict[str, Any]) -> dict[str, int]:
    if params.get("use_drops") is False:
        return {}
    if "drops" in params:
        if not isinstance(params["drops"], dict):
            raise TaskMappingError("作战掉落必须是材料 ID 到数量的字典。")
        return {str(key): value for key, value in params["drops"].items()}
    if not bool(params.get("use_drops", False)):
        return {}

    drop = params.get("drop", MALL_DROP_FALLBACK)
    def quantity(value: object) -> int:
        if isinstance(value, str) and re.fullmatch(r"[0-9]{1,6}", value.strip()):
            value = int(value)
        return _require_int(value, 1, 999999, "掉落数量")

    drop_count = params.get("drop_count", params.get("drop_quantity", 1))

    # Support list of drops
    if isinstance(drop, list):
        result: dict[str, int] = {}
        name_map = _drop_name_to_id_map()
        for item in drop:
            if isinstance(item, dict):
                name = str(item.get("item_id", item.get("name", "")))
                count = item.get("count", item.get("quantity", 1))
            else:
                name = str(item)
                count = drop_count
            item_id = name_map.get(name, name if name.isdigit() else "")
            if not item_id or item_id in result:
                raise TaskMappingError("旧版材料列表包含无效或重复目标，请核对后重选。")
            result[item_id] = quantity(count)
        return result

    drop_name = str(drop or MALL_DROP_FALLBACK)
    if drop_name == MALL_DROP_FALLBACK:
        return {}

    item_id = _drop_name_to_id_map().get(drop_name, drop_name if drop_name.isdigit() else "")
    if not item_id:
        return {}
    return {item_id: quantity(drop_count)}
