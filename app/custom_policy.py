"""Custom candidate lists and ordered sequences for profiles and tools."""
from __future__ import annotations

import re
from typing import Any

YELLOW_PERMITS = "YellowTicket@Store@Begin"
YELLOW_MODULES = "YellowTicketModuleDataBlock@Store@Begin"
RED_MODULES = "Monthly@RedTicket@Store@Begin"


def check_custom_mode(params: dict[str, Any]) -> None:
    if type(params.get("sequential", False)) is not bool:
        raise ValueError("自定义任务 sequential 必须是布尔值 true 或 false。")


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
    # Omit the default on legacy cores. The runner checks native support
    # for a requested sequence before dispatching the entire queue.
    if not result.get("sequential"):
        result.pop("sequential", None)
    result["task_names"] = [name.strip() for name in value]
    # v6.23.5 accepts arbitrary suffixes and silently uses ending E for an
    # unknown token. Keep the legacy bare Begin (its documented-in-code default).
    for name in result["task_names"]:
        if name.startswith("MiniGame@SecretFront@Begin") or name == "MiniGame@SecretFront":
            if not re.fullmatch(r"MiniGame@SecretFront@Begin(?:@Ending[A-E](?:@(?:支援作战平台|游侠|诡影迷踪))?)?", name):
                raise ValueError("隐秘战线任务名无效，请重新选择结局 A–E 和优先系列事件。")
    return result
