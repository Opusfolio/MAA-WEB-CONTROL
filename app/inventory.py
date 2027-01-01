from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from typing import Any

from .fight_stages import calendar_key
from .fight_targets import read_inventory, valid_item
from .inventory_presets import inventory_quantity_limit
from .options import (
    _activity_is_open, _load_activity_stages, _load_drop_options, _read_json, _stage_client_data,
    activity_expiry_window, activity_group_stages, activity_stage_warning, orundum_rate, stage_availability,
)
from .resource_paths import CLIENT_OPTIONS, normalize_client_type, resource_client_type


CORE_UNLIMITED_TIMES = 2147483647


def activity_inventory_presets(source: Path, client: str, *, now_utc: datetime | None = None,
                               core_version: str = "") -> dict:
    """Read the current local calendar and item list, without starting any tasks."""
    client = normalize_client_type(client)
    if client not in {option["value"] for option in CLIENT_OPTIONS}:
        raise ValueError("当前客户端无法识别，请先核对区服。")
    now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    groups = _stage_client_data(source, client).get("sideStoryStage")
    result = {"client_type": client, "presets": []}
    if not isinstance(groups, dict):
        return result
    known = {row["value"] for row in _load_drop_options(source, client) if valid_item(row["value"])}
    for key, group in groups.items():
        if not isinstance(group, dict):
            continue
        window = group.get("Activity") or group.get("activity")
        if not _activity_is_open(window, now):
            continue
        targets = []
        for stage in activity_group_stages(group):
            if not isinstance(stage, dict) or orundum_rate(stage) != "":
                continue
            if not _activity_is_open(stage.get("Activity") or stage.get("activity") or window, now):
                continue
            drop = str(stage.get("Drop", "")).strip()
            value = stage.get("Value")
            if drop not in known or not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)+", value):
                continue
            if value.casefold().startswith("ssreopen"):
                continue
            if activity_stage_warning(group, stage, core_version):
                result["version_skipped"] = result.get("version_skipped", 0) + 1
                continue
            targets.append({"item_id": drop, "stage": value, "quantity": 200})
        if targets:
            label = window.get("StageName")
            result["presets"].append({"key": key, "label": label.strip() if isinstance(label, str) and label.strip() else key,
                                      "targets": targets})
    return result


def inventory_definitions(source: Path) -> dict[str, Any]:
    definitions = _read_json(source / "resource" / "item_index.json")
    return definitions if isinstance(definitions, dict) else {}


def inventory_context(source: Path, client: str) -> dict[str, Any]:
    client = resource_client_type(client)
    now = datetime.now(timezone.utc)
    activity = _stage_client_data(source, client)
    availability = stage_availability(source, client, now)
    window = activity_expiry_window(activity, client, now)
    return {
        "open_stages": {stage for stage, available in availability.items() if available},
        "known_stages": set(availability),
        "activity_open": bool(_load_activity_stages(activity, now)),
        "activity_expire_days": window["medicine_days"] if window else 0,
        "activity_expiry": window,
        "resource_open": _activity_is_open(activity.get("resourceCollection"), now),
        "items": inventory_definitions(source),
    }


_FLAGS = (
    "update_depot", "sort_by_progress", "only_first", "count_dual_chips", "use_auto_series",
    "use_medicine", "use_stone", "use_expiring_medicine", "use_activity_expire", "skip_during_activity",
    "skip_during_resource_collection",
)
_INVALID_STAGE = re.compile(r"[,;，；\x00-\x1f\x7f-\x9f\u2028\u2029]")


def _flag(data: dict, key: str) -> bool:
    value = data.get(key, key == "update_depot")
    if type(value) is not bool:
        raise ValueError(f"库存保持开关 {key} 必须为布尔值。")
    return value


def _integer(value: Any, low: int, high: int, label: str) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"库存保持{label}须为 {low}–{high} 的整数。")
    return value


def _stage(value: Any, normalize: Callable[[str], str] | None) -> str:
    if not isinstance(value, str) or _INVALID_STAGE.search(value):
        raise ValueError("每个库存目标须单独指定一个关卡。")
    stage = normalize(value.strip()) if normalize else value.strip()
    # Empty stage starts LastOrCurBattleBegin. SSReopen uses its own battle
    # task, rather than the normal single-stage Fight drop stop condition.
    if (not isinstance(stage, str) or _INVALID_STAGE.search(stage)
            or stage.strip().casefold() in {"", "当前", "上次", "当前/上次", "currentstage"}
            or stage.strip().lower().startswith("ssreopen")):
        raise ValueError("库存保持须指定单个关卡，不支持当前/上次或复刻连战。")
    return stage.strip()


def normalize_inventory_params(params: dict, *, normalize_stage: Callable[[str], str] | None = None) -> dict:
    """Validate the entire plan before any Depot or Fight can be dispatched."""
    rows = params.get("targets") if isinstance(params, dict) else None
    if not isinstance(rows, list) or not 1 <= len(rows) <= 100:
        raise ValueError("库存保持需要 1–100 项材料目标。")
    if "enable" in params:
        _flag(params, "enable")
    result = {key: _flag(params, key) for key in _FLAGS}
    result["max_times"] = _integer(params.get("max_times", CORE_UNLIMITED_TIMES), 1, CORE_UNLIMITED_TIMES, "场次上限")
    targets = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("库存目标必须包含材料 ID、目标数量、关卡。")
        item = row.get("item_id")
        if type(item) is int and 0 < item < 10**16:
            item = str(item)
        if not isinstance(item, str) or not valid_item(item.strip()):
            raise ValueError("该材料不能作为库存保持的作战掉落目标。")
        item = item.strip()
        if item in seen:
            raise ValueError("库存保持的材料不能重复，请合并同一材料的目标。")
        seen.add(item)
        target = {"item_id": item, "stage": _stage(row.get("stage"), normalize_stage),
                  "quantity": _integer(row.get("quantity"), 1, inventory_quantity_limit(item), "目标数量")}
        for key in ("medicine", "stone"):
            target[key] = _integer(row.get(key, 0), 0, 999, "药剂/源石数量")
            target[f"use_{key}"] = _flag(row, f"use_{key}")
        targets.append(target)
    return {**result, "targets": targets}


def _stock(items: dict | None, key: str) -> int:
    value = items.get(key) if isinstance(items, dict) else None
    if type(value) is not int or not 0 <= value <= CORE_UNLIMITED_TIMES:
        raise RuntimeError(f"材料 {key} 缺少可信库存，不能按零补足，请重新识别仓库。")
    return value


def stock_with_dual_chips(item_id: str, items: dict[str, int] | None, definitions: dict[str, Any], convert: bool) -> int:
    count = _stock(items, item_id)
    if not convert:
        return count
    if not isinstance(definitions, dict):
        raise RuntimeError("双芯片配方数据无效。")
    matched = False
    for product_id, definition in definitions.items():
        formula = definition.get("formula") if isinstance(definition, dict) else None
        if not isinstance(formula, dict) or "32001" not in formula or item_id not in formula:
            continue
        ratio = formula[item_id]
        if type(ratio) is not int or not 1 <= ratio <= CORE_UNLIMITED_TIMES:
            raise RuntimeError("双芯片折算比例无效。")
        matched = True
        count += _stock(items, product_id) * ratio
    if not matched and re.fullmatch(r"32[1-8]2", item_id):
        raise RuntimeError("缺少双芯片折算配方。")
    return count


def review_chip_totals(inventory: dict | None, definitions: dict[str, Any]) -> dict[str, dict[str, int]]:
    """Read the same snapshot shown in history, without crediting unscanned products."""
    counts, _ = read_inventory(inventory)
    totals = {}
    if not counts or not definitions:
        return totals
    for job in range(1, 9):
        key = f"32{job}2"
        if key not in counts:
            continue
        try:
            current = stock_with_dual_chips(key, counts, definitions, True)
        except RuntimeError:
            continue  # A missing recipe or product leaves just this pack unconfirmed.
        totals[key] = {"raw": counts[key], "current": current}
    return totals


def inventory_target_label(row: dict, definitions: dict) -> str:
    """Keep the editor's row number even when dispatch is sorted by deficit."""
    key = row["item_id"]
    item = definitions.get(key)
    name = item.get("name") if isinstance(item, dict) else None
    label = f"#{row['index'] + 1} "
    if isinstance(name, str) and name.isprintable() and 0 < len(name) <= 64 and name.strip() not in ("", key):
        return f"{label}{name.strip()} ({key})"
    return label + key


def inventory_reading(row: dict, current: int, raw: int) -> str:
    adjustment = f"（原有 {raw} + 折算 {current - raw}）" if current > raw else ""
    return f"{current}/{row['quantity']}{adjustment}"


def inventory_medicine_days(params: dict, activity_days: int = 0) -> int:
    fixed = 2 if params.get("use_expiring_medicine") is True else 0
    if params.get("use_activity_expire") is True and type(activity_days) is int and 0 < activity_days <= 7:
        return max(fixed, activity_days)
    return fixed


def inventory_paused(params: dict, context: dict) -> bool:
    return ((params.get("skip_during_activity") is True and context.get("activity_open") is True)
            or (params.get("skip_during_resource_collection") is True and context.get("resource_open") is True))


def inventory_stage_closed(stage: str, context: dict) -> bool:
    known = context.get("known_stages", ())
    key = calendar_key(stage, known)
    return key is None or (key in known and key not in context.get("open_stages", ()))


def inventory_plan(params: dict, items: dict[str, int] | None, context: dict) -> list[dict]:
    """Project mapped targets in display order, given only confirmed item counts.

    Priority is the execution order, not a promise of a Fight. Recheck stock
    immediately before dispatch because earlier battles may also drop this item.
    """
    params = normalize_inventory_params(params)
    paused = inventory_paused(params, context)
    expiry = inventory_medicine_days(params, context.get("activity_expire_days", 0))
    rows = []
    for index, target in enumerate(params["targets"]):
        key, stage, goal = target["item_id"], target["stage"], target["quantity"]
        raw = current = deficit = None
        try:
            raw = _stock(items, key)
            current = stock_with_dual_chips(key, items, context.get("items", {}), params["count_dual_chips"])
            deficit = max(0, goal - current)
        except RuntimeError:
            # A missing product can leave raw known but converted stock unknown.
            pass
        if paused:
            status = "skipped"
        elif inventory_stage_closed(stage, context):
            status = "closed"
        elif deficit is None:
            status = "unknown"
        else:
            status = "run" if deficit else "met"
        row = dict(index=index, item_id=key, stage=stage, quantity=goal, raw=raw, current=current,
                   deficit=deficit, status=status, priority=None,
                   medicine_expire_days=expiry)
        for resource in ("medicine", "stone"):
            flag = f"use_{resource}"
            row[resource] = target[resource] if params[flag] and target[flag] else 0
        rows.append(row)
    candidates = [row for row in rows if row["status"] == "run"]
    if params["sort_by_progress"]:
        candidates.sort(key=lambda row: Fraction(row["current"], row["quantity"]))
    for priority, row in enumerate(candidates, 1):
        if priority > 1 and params["only_first"]:
            row["status"] = "deferred"
        else:
            row["priority"] = priority
    return rows


def inventory_recheck(params: dict, skipped: dict[int, int], items: dict[str, int] | None, context: dict) -> list[str]:
    """A later scan may invalidate a previous skip. Only warn, never re-dispatch a reviewed budget."""
    rows = inventory_plan({**params, "only_first": False}, items, context)
    changed = [row for row in rows if row["index"] in skipped and row["status"] == "run"
               and skipped[row["index"]] >= row["quantity"]]
    changed.sort(key=lambda row: row["priority"])
    notes = []
    for row in changed:
        label = inventory_target_label(row, context.get("items", {}))
        new = inventory_reading(row, row["current"], row["raw"])
        notes.append(f"库存保持：{label} 此前按库存 {skipped[row['index']]} 跳过，"
                     f"重新识别后为 {new}，还差 {row['deficit']}，本轮不自动补刷。")
        if params.get("only_first"):
            break
    return notes
