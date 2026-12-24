"""Compile daily recruitment and the interactive recognition tool separately."""

from __future__ import annotations

import re
from typing import Any


def _number(value: Any, low: int, high: int, label: str) -> int:
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,10}", value.strip()):
        value = int(value)
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{label}须为 {low}–{high} 的整数。")
    return value


def _switch(value: Any) -> bool:
    if type(value) is bool:
        return value
    if type(value) is int and value in (0, 1):
        return bool(value)
    raise ValueError("公招开关须为布尔值，请检查加急、确认、刷新和上报设置。")


def _levels(value: Any, minimum: int = 1) -> list[int]:
    if not isinstance(value, list):
        raise ValueError("公招星级须为列表。")
    return list(dict.fromkeys(_number(level, minimum, 6, "公招星级") for level in value))


def _tags(value: Any) -> list[str]:
    # Keep substring matching and order, but never ask the core to click the same
    # exact word twice. Localized names (e.g. Top Operator) may contain spaces.
    if isinstance(value, str):
        value = re.split(r"[;；,，\r\n]", value)
    if not isinstance(value, list) or not all(isinstance(t, str) for t in value):
        raise ValueError("公招标签须为文字或文字列表。")
    tags = list(dict.fromkeys(t.strip() for t in value if t.strip()))
    if len(tags) > 64 or any(len(t) > 64 or not t.isprintable() for t in tags):
        raise ValueError("公招每组至多 64 个词，各限 64 个可显示字符。")
    return tags


def _times(p: dict) -> dict[str, int]:
    raw = p.get("recruitment_time", {})
    if not isinstance(raw, dict):
        raise ValueError("公招时限须按星级填写。")
    result = {}
    for level in (3, 4, 5, 6):
        label = f"{level} 星公招时限（分钟）"
        value = p.get(f"time{level}", raw.get(str(level), 540))
        if isinstance(value, str) and (match := re.fullmatch(r"([0-9]{1,2}):([0-5][0-9])", value.strip())):
            value = int(match[1]) * 60 + int(match[2])
        minutes = _number(value, 60, 540, label)
        if minutes % 10:
            raise ValueError(f"{label}须为 10 的倍数。")
        result[str(level)] = minutes
    return result


def recruit_params(p: dict) -> dict:
    """Explicit protocol arrays override UI checkboxes, including empty arrays."""
    confirm = (_levels(p["confirm"]) if "confirm" in p else
               [n for n in (6, 5, 4, 3) if _switch(p.get(f"confirm_{n}", False))])
    select = _levels(p["select"]) if "select" in p else [n for n in confirm if n >= 4]
    if "preserve_tags" in p:
        preserve = _tags(p["preserve_tags"])
    else:
        preserve = ["支援机械"] if _switch(p.get("skip_robot", p.get("reserve_level_1", True))) else []
    times = _number(p.get("max_times", p.get("times", 0)), 0, 9999, "公招次数")
    refresh = _switch(p.get("refresh", False))
    reserve = p.get("level3_recruitment_permit_reserve", 0)
    if type(reserve) is not int or not 0 <= reserve <= 99999:
        raise ValueError("三星招聘许可保留数量必须是 0–99999 的整数。")
    params = {
        "select": select, "confirm": confirm, "times": times, "preserve_tags": preserve,
        "first_tags": _tags(p.get("extra_tags", p.get("first_tags", []))),
        "extra_tags_mode": _number(p.get("extra_tags_mode", 0), 0, 2, "公招多选策略"),
        "level3_recruitment_permit_reserve": reserve if 3 in confirm else 0,
        "set_time": _switch(p.get("set_time", True)), "recruitment_time": _times(p),
        "refresh": refresh, "force_refresh": refresh and _switch(p.get("force_refresh", True)),
        "expedite": _switch(p.get("expedite", p.get("auto_expedited", False))),
        # Retained for old clients. This field is NOT a limit on voucher use.
        "expedite_times": _number(p.get("expedite_times", times), 0, 2**31 - 1, "加急次数"),
    }
    for key in ("enable", "report_to_penguin", "report_to_yituliu"):
        if key in p:
            params[key] = _switch(p[key])
    for key in ("server", "penguin_id", "yituliu_id"):
        if key in p:
            params[key] = str(p[key])
    return params


def recognition_params(p: dict) -> dict:
    """A zero count alone still runs hire_all. Never merge a tool payload into Recruit."""
    confirm = p.get("confirm", [])
    if (p.keys() - {"select", "confirm", "times", "set_time", "recruitment_time"}
            or confirm not in ([], [-1]) or (confirm and type(confirm[0]) is not int)
            or type(p.get("times", 0)) is not int or p.get("times", 0) != 0):
        raise ValueError("公招识别不接受自动确认、刷新、加急或招募参数。")
    return {"select": _levels(p.get("select", []), 3), "confirm": [-1], "times": 0,
            "refresh": False, "force_refresh": False, "set_time": _switch(p.get("set_time", False)),
            "recruitment_time": _times(p)}
