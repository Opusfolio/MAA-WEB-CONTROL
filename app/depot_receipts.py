"""Validate native DepotInfo receipts separately from legacy display data."""
from __future__ import annotations

import json
from typing import Any


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("仓库回执包含重复物品")
        result[key] = value
    return result


def _valid(items: Any) -> bool:
    return bool(isinstance(items, dict) and items and all(
        isinstance(k, str) and k and k == k.strip() and k.isprintable()
        and type(v) is int and 0 <= v <= 2147483647 for k, v in items.items()
    ))


def depot_counts(data: Any) -> dict[str, int] | None:
    """Accept an object or a JSON-encoded object, never a partial inventory."""
    if isinstance(data, str):
        try:
            data = json.loads(data, object_pairs_hook=_unique)
        except (ValueError, RecursionError, OverflowError):
            return None
    return dict(data) if _valid(data) else None


def depot_log_counts(details: dict[str, Any]) -> dict[str, int] | None:
    """A legacy ArkPlanner payload can inform logs but cannot authorize inventory use."""
    if "data" in details:
        return depot_counts(details["data"])
    planner = details.get("arkplanner")
    obj = planner.get("object") if isinstance(planner, dict) else None
    rows = obj.get("items") if isinstance(obj, dict) else None
    if not isinstance(rows, list):
        return None
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            return None
        key, count = row.get("id"), row.get("have")
        if not isinstance(key, str) or key in result:
            return None
        if isinstance(count, str) and len(count) <= 10 and count.isascii() and count.isdecimal():
            count = int(count)
        result[key] = count
    return result if _valid(result) else None
