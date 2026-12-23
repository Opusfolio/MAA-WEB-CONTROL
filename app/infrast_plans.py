"""Select a MaaCore custom infrastructure plan without advancing its rotation."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PureWindowsPath
from typing import Any


@dataclass(frozen=True)
class InfrastPlan:
    filename: str
    index: int
    next_index: int | None = None


def _load_plans(source_dir: Path, filename: str) -> tuple[str, list[dict[str, Any]]]:
    if not isinstance(filename, str) or not filename.strip():
        raise ValueError("自定义基建需要指定排班文件。")
    relative = Path(filename.replace("\\", "/"))
    if (PureWindowsPath(filename).anchor or ".." in relative.parts or ":" in filename
            or relative.suffix.lower() != ".json"):
        raise ValueError("排班文件须是 resource/custom_infrast 下的相对 JSON 路径。")
    root = (source_dir / "resource" / "custom_infrast").resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError("基建排班文件不存在或超出 custom_infrast 目录。")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (ValueError, OSError) as exc:
        raise ValueError("基建排班文件不是可读的 JSON。") from exc
    plans = data.get("plans") if isinstance(data, dict) else None
    if not isinstance(plans, list) or not plans or not all(isinstance(plan, dict) for plan in plans):
        raise ValueError("基建排班文件的 plans 必须是非空计划数组。")
    return path.relative_to(root).as_posix(), plans


def _minute(value: Any, *, end: bool = False) -> int:
    if end and value == "24:00":
        return 24 * 60
    if not isinstance(value, str) or not re.fullmatch(r"(?:[01]?[0-9]|2[0-3]):[0-5][0-9]", value):
        raise ValueError("基建排班时段必须使用 HH:MM 时间。")
    hour, minute = value.split(":")
    return int(hour) * 60 + int(minute)


def _period_index(plans: list[dict[str, Any]], now: datetime) -> int:
    minute = now.hour * 60 + now.minute
    matches = set()
    for index, plan in enumerate(plans):
        periods = plan.get("period", [])
        if not isinstance(periods, list):
            raise ValueError(f"基建计划 {index} 的 period 必须是时段数组。")
        for period in periods:
            if not isinstance(period, list) or len(period) != 2:
                raise ValueError(f"基建计划 {index} 的每个时段须为 [开始时间, 结束时间]。")
            start, end = _minute(period[0]), _minute(period[1], end=True)
            if start == end:
                raise ValueError(f"基建计划 {index} 的开始时间与结束时间相同。")
            if start <= minute < end or (start > end and (minute >= start or minute < end)):
                matches.add(index)
    if len(matches) != 1:
        raise ValueError(f"服务器本地时间 {now:%H:%M} 匹配 {len(matches)} 个基建计划，请检查 period 时段。")
    return matches.pop()


def select_infrast_plan(
    source_dir: Path, params: dict[str, Any], now: datetime, cursors: dict[str, int],
) -> InfrastPlan:
    mode = params.get("plan_mode", "fixed")
    if mode not in ("fixed", "rotate", "period"):
        raise ValueError("未知基建计划模式，请选择固定、成功后轮换或按时段。")
    filename, plans = _load_plans(source_dir, params.get("filename", ""))
    if mode == "period":
        return InfrastPlan(filename, _period_index(plans, now))
    start = params.get("plan_index", 0)
    if type(start) is not int or not 0 <= start < len(plans):
        raise ValueError(f"基建计划索引须在 0–{len(plans) - 1} 之间。")
    if mode == "fixed":
        return InfrastPlan(filename, start)
    index = cursors.get(filename, start)
    if type(index) is not int or not 0 <= index < len(plans):
        raise ValueError("已保存的基建轮换索引超出排班文件范围，请检查计划数量。")
    return InfrastPlan(filename, index, (index + 1) % len(plans))
