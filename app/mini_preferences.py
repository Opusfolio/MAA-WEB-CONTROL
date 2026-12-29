"""Explicit, per-profile toolbox preferences. Never accept device commands or job state."""
from __future__ import annotations

from typing import Any

from .event_shop import event_shop_options


MINI_KINDS = ("stronghold", "event_shop")
_SHOP_KEYS = tuple(row["value"] for row in event_shop_options("Official")["presets"])


class PreferenceConflict(Exception):
    pass


def validate_preference(kind: str, value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("小游戏设置格式错误。")
    if kind == "stronghold":
        from .tool_tasks import stronghold_params

        if set(value) != {"mode", "target", "runs", "attempts"} or value["mode"] not in ("badge", "score"):
            raise ValueError("规程设置不完整，请检查模式和局数。")
        # Keep badge fields while in score mode. Only the active mode is sent at launch.
        stronghold_params({**value, "mode": "badge"})
    elif kind == "event_shop":
        if set(value) != {"presets", "other", "text"} or type(value["other"]) is not bool:
            raise ValueError("商店设置不完整。")
        presets, text = value["presets"], value["text"]
        if (not isinstance(presets, list) or len(presets) > len(_SHOP_KEYS)
                or not all(key in _SHOP_KEYS for key in presets) or len(set(presets)) != len(presets)):
            raise ValueError("商店预设未知或重复。")
        if (not isinstance(text, str) or len(text) > 4096 or any(ord(c) < 32 and c not in "\r\n\t" for c in text)
                or any(0xD800 <= ord(c) <= 0xDFFF for c in text)):
            raise ValueError("自填关键词含无效字符或超过 4096 字。")
    else:
        raise ValueError("无法识别的小游戏设置。")
    return dict(value)


def read_preference(state: dict, kind: str) -> dict | None:
    saved = state.get("_mini_preferences", {})
    if not isinstance(saved, dict):
        raise ValueError("小游戏设置已损坏。")
    if kind not in saved:
        return None
    item = saved[kind]
    if not isinstance(item, dict) or set(item) != {"version", "value"}:
        raise ValueError("小游戏设置记录格式错误。")
    version = item["version"]
    if not isinstance(version, str) or len(version) != 32 or any(c not in "0123456789abcdef" for c in version):
        raise ValueError("小游戏设置版本无效。")
    return {"version": version, "value": validate_preference(kind, item["value"])}


def public_preferences(state: dict) -> dict:
    result = {}
    for kind in MINI_KINDS:
        try:
            item = read_preference(state, kind)
        except ValueError:
            # A damaged preference must not conceal valid recognition snapshots.
            result[kind] = {"invalid": True}
        else:
            if item is not None:
                result[kind] = item
    return result
