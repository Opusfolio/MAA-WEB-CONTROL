"""Desktop event-shop exclusions, localized for the game client."""
from __future__ import annotations

from typing import Any

from .resource_paths import resource_client_type

_PRESETS = ("instrument", "stick", "lmd", "furniture")
_WORDS = {
    "Official": ("数据增补仪", "数据增补条", "龙门币", "家具"),
    "YoStarEN": ("Data Supplement Instrument", "Data Supplement Stick", "LMD", "Furniture Part"),
    "YoStarJP": ("データ補完マシン", "データ補完チップ", "龍門幣", "家具"),
    "YoStarKR": ("데이터 리더기", "데이터 메모리", "용문폐", "가구 부품"),
    "txwy": ("數據增補儀", "數據增補條", "龍門幣", "傢俱"),
}


def event_shop_options(client: str) -> dict[str, Any]:
    words = _WORDS.get(resource_client_type(client))
    if words is None:
        raise ValueError("活动商店不支持该区服。")
    return {"client_type": client, "presets": [
        {"value": key, "label": label, "keyword": word}
        for key, label, word in zip(_PRESETS, _WORDS["Official"], words, strict=True)
    ]}


def event_shop_params(params: dict[str, Any]) -> dict[str, Any]:
    if set(params) != {"client_type", "presets", "custom", "reviewed"}:
        raise ValueError("活动商店参数不完整，请重新核对黑名单。")
    client = params["client_type"]
    if not isinstance(client, str) or client not in (*_WORDS, "Bilibili"):
        raise ValueError("活动商店区服无效。")
    presets, custom = params["presets"], params["custom"]
    if not isinstance(presets, list) or any(name not in _PRESETS for name in presets):
        raise ValueError("活动商店黑名单预设无效。")
    if not isinstance(custom, list) or any(not isinstance(s, str) or not s.strip() or
                                           any(ch in s for ch in "\r\n\x00;；") for s in custom):
        raise ValueError("活动商店自定义关键词无效。")
    # Preserve the desktop order: user entries first, then checked presets.
    words = [s.strip() for s in custom]
    words.extend(row["keyword"] for row in event_shop_options(client)["presets"] if row["value"] in presets)
    blacklist = list(dict.fromkeys(words))
    if blacklist != params["reviewed"]:
        raise ValueError("活动商店黑名单与预览不一致，请刷新后重新核对。")
    return {"task_names": ["SS@Store@Begin"], "params": {"event_shop": {"blacklist": blacklist}}}
