"""Stable profile and task keys, kept distinct from display labels."""
from __future__ import annotations

import re
import unicodedata


# Python's Unicode \w is letters, numbers and underscore. Keep in sync with web/core/state.js.
PROFILE_NAME_PATTERN = re.compile(r"^[\w.-]+\Z")
# Windows also treats superscript 1, 2 and 3 as device numbers.
_DEVICE = re.compile(r"CON|PRN|AUX|NUL|(?:COM|LPT)[1-9¹²³]", re.IGNORECASE)


def profile_key(value: str, *, legacy_posix: bool = False) -> str:
    # New files must travel to Windows; an existing POSIX key such as
    # 'aux' is still a regular file. The .json suffix takes five bytes.
    if (type(value) is not str or not value.strip(".") or len(value) > 250
            or not PROFILE_NAME_PATTERN.fullmatch(value)
            or len(value.encode("utf-8")) > 250
            or (not legacy_posix and _DEVICE.fullmatch(value.split(".")[0]))):
        raise ValueError("配置 ID 仅限中文等 Unicode 字母、数字、点、横线和下划线，UTF-8 最多 250 字节，不能为空、仅有点或使用设备名。")
    return value


def display_label(value: str) -> str:
    if (type(value) is not str or len(value) > 48
            or any(unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for c in value)):
        raise ValueError("显示名限 48 个字符，不允许控制符、换行或隐藏方向标记。")
    return value.strip()


MAX_RUN_MINUTES = 11451


def duration_summary(value: object) -> str:
    """Validate stored limits even in standalone recovery without Pydantic."""
    if value is None:
        return "关闭"
    if (type(value) is not dict or value.keys() - {"minutes", "execute_post_actions"}
            or type(value.get("minutes")) is not int or not 1 <= value["minutes"] <= MAX_RUN_MINUTES
            or type(value.get("execute_post_actions", False)) is not bool):
        raise ValueError("运行时长上限无效。")
    policy = "按条件执行后置动作" if value.get("execute_post_actions") else "跳过后置动作"
    return f'{value["minutes"]} 分钟，到点{policy}'


def remaining_sanity(task_id: str) -> bool:
    """Never treat a leftover slot as the main remote combat slot."""
    return task_id == "remaining-sanity" or bool(re.fullmatch(
        r"portable-remaining-[0-9a-f]{16}-[1-9][0-9]*|copy-remaining-[0-9a-f]{32}", task_id))


def task_step_ids(key: str, kind: str, params: dict) -> set[str]:
    """IDs that could receive callbacks after expanding this row."""
    ids = {key}
    if kind == "UserDataUpdate":
        ids.update((key + ":depot", key + ":operbox"))
    elif kind == "DepotMaintain":
        ids.add(key + ":depot")
        targets = params.get("targets")
        if isinstance(targets, list):
            ids.update(f"{key}:fight-{i}" for i in range(min(len(targets), 100)))
    return ids


def remote_selectable(task_id: str, enabled: bool) -> bool:
    # Preserve legacy LinkStart-* selection but don't implicitly activate a new
    # row that the user hasn't reviewed. Neither kind of leftover is a primary.
    return not remaining_sanity(task_id) and (enabled or not re.fullmatch(
        r"(?:new|copy)-[0-9a-f]{32}|portable-[0-9a-f]{16}-[1-9][0-9]*", task_id))
