"""Names displayed to people are never filesystem, ledger or schedule keys."""
from __future__ import annotations

import re
import unicodedata


PROFILE_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+$")
_DEVICE = re.compile(r"CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]", re.IGNORECASE)


def profile_key(value: str, *, legacy_posix: bool = False) -> str:
    # New files must travel to Windows; an existing POSIX key such as
    # 'aux' is still a regular file. The .json suffix takes five bytes.
    if (type(value) is not str or not value.strip(".") or len(value) > 250
            or not PROFILE_NAME_PATTERN.fullmatch(value)
            or (not legacy_posix and _DEVICE.fullmatch(value.split(".")[0]))):
        raise ValueError("配置 ID 只能包含英文字母、数字、点、横线和下划线，不能是设备名或仅有点。")
    return value


def display_label(value: str) -> str:
    if (type(value) is not str or len(value) > 48
            or any(unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for c in value)):
        raise ValueError("显示名限 48 个字符，不允许控制符、换行或隐藏方向标记。")
    return value.strip()


def remaining_sanity(task_id: str) -> bool:
    """Never treat an imported leftover slot as the main remote combat slot."""
    return task_id == "remaining-sanity" or bool(re.fullmatch(r"portable-remaining-[0-9a-f]{16}-[1-9][0-9]*", task_id))
