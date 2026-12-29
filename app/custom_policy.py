"""Custom candidate lists shared by profile compilation and tool requests."""
from __future__ import annotations

import re
from typing import Any


def check_custom_mode(params: dict[str, Any]) -> None:
    # dev-v2 has sequential, but v6.23.5 silently ignores it. Never turn a
    # requested sequence into one candidate match on an older core.
    if params.get("sequential", False) is not False:
        raise ValueError("当前 MaaCore v6.23.5 不支持自定义任务顺序执行。请将 sequential 设为 false 或拆成多条任务。")


def custom_params(params: dict[str, Any], *, native: bool = False) -> dict[str, Any]:
    check_custom_mode(params)
    value = params.get("task_names", [] if native else params.get("custom_tasks", []))
    if isinstance(value, str) and not native:
        value = [part.strip() for part in re.split("[,，;；]", value) if part.strip()]
    if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip()
                                          or re.search(r"[\x00\r\n]", item) for item in value):
        raise ValueError("自定义任务 task_names 须为非空任务名组成的字符串列表，不能含换行或空字符。")
    if not value:
        raise ValueError("Custom 任务未填写任务名（task_names），请在任务配置中填写至少一个任务名。")
    result = dict(params)
    result.pop("custom_tasks", None)
    result.pop("sequential", None)
    result["task_names"] = [name.strip() for name in value]
    return result
