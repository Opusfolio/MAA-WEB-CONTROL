from __future__ import annotations

import json
import re
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from .award_policy import MONTHLY_COMPLETED, MONTHLY_NODES
from .custom_policy import RED_MODULES, YELLOW_MODULES, YELLOW_PERMITS
from .event_shop import event_shop_options
from .fight_stages import LOWER_SUPPLIES, ORDINARY_STAGE, SUPPLIES, SUPPLY_CALENDAR, SUPPLY_LEVELS
from .infrast_plans import list_resources
from .inventory_presets import inventory_presets
from .mall_policy import MALL_OPERATORS
from .mini_game_text import game_text
from .models import AppendCall
from .recruit_calc import recruit_tags
from .resource_paths import (
    CLIENT_OPTIONS,
    DEFAULT_CLIENT_TYPE,
    normalize_client_type,
    resolve_maa_root,
    resource_client_type,
    resource_incremental_roots,
)
from .stronghold import stronghold_guides

DEFAULT_STAGE_OPTION = {"label": "当前/上次", "value": "CurrentStage"}
PERMANENT_STAGES = [
    {"label": "1-7", "value": "1-7"},
    {"label": "R8-11", "value": "R8-11"},
    {"label": "12-17-HARD", "value": "12-17-HARD"},
    {"label": "龙门币-6/5", "value": "CE-6", "days": [2, 4, 6, 0], "resource": True},
    {"label": "红票-5", "value": "AP-5", "days": [1, 4, 6, 0], "resource": True},
    {"label": "技能-5", "value": "CA-5", "days": [2, 3, 5, 0], "resource": True},
    {"label": "经验-6/5", "value": "LS-6", "days": [], "resource": True},
    {"label": "碳-5", "value": "SK-5", "days": [1, 3, 5, 6], "resource": True},
    {"label": "当期剿灭", "value": "Annihilation"},
    {"label": "奶/盾芯片", "value": "PR-A-1", "days": [1, 4, 5, 0], "resource": True},
    {"label": "奶/盾芯片组", "value": "PR-A-2", "days": [1, 4, 5, 0], "resource": True},
    {"label": "术/狙芯片", "value": "PR-B-1", "days": [1, 2, 5, 6], "resource": True},
    {"label": "术/狙芯片组", "value": "PR-B-2", "days": [1, 2, 5, 6], "resource": True},
    {"label": "先/辅芯片", "value": "PR-C-1", "days": [3, 4, 6, 0], "resource": True},
    {"label": "先/辅芯片组", "value": "PR-C-2", "days": [3, 4, 6, 0], "resource": True},
    {"label": "近/特芯片", "value": "PR-D-1", "days": [2, 3, 6, 0], "resource": True},
    {"label": "近/特芯片组", "value": "PR-D-2", "days": [2, 3, 6, 0], "resource": True},
]

EXCLUDED_DROP_IDS = {
    "3213", "3223", "3233", "3243",
    "3253", "3263", "3273", "3283",
    "7001", "7002", "7003", "7004",
    "4004", "4005",
    "3105", "3131", "3132", "3133",
    "6001",
    "3141", "4002",
    "32001",
    "30115", "30125", "30135", "30145", "30155", "30165",
}

ROGUELIKE_THEME_DIRS = {
    "傀影": "Phantom",
    "水月": "Mizuki",
    "萨米": "Sami",
    "萨卡兹": "Sarkaz",
    "界园": "JieGarden",
    "黑流树海": "BlackFlow",
}

YJ_DAY_START_HOUR = 4
CLIENT_TIMEZONE_OFFSETS = {
    "Official": 8,
    "Bilibili": 8,
    "txwy": 8,
    "YoStarEN": -7,
    "YoStarJP": 9,
    "YoStarKR": 9,
}
TODAY_STAGE_TITLE = "今日关卡小提示:"
PERMANENT_STAGE_TIPS = [
    {"days": [1], "tip": "周一了，可以打剿灭了~"},
    {"days": [0], "tip": "周日了，记得打剿灭哦~"},
    {"resource": True, "days": [2, 4, 6, 0], "tip": "CE-6: 龙门币", "stock": "CE-6"},
    {"resource": True, "days": [1, 4, 6, 0], "tip": "AP-5: 红票"},
    {"resource": True, "days": [2, 3, 5, 0], "tip": "CA-5: 技能", "stock": "CA-5"},
    {"resource": True, "days": [], "tip": "LS-6: 经验", "stock": "LS-6"},
    {"resource": True, "days": [1, 3, 5, 6], "tip": "SK-5: 碳"},
    {"resource": True, "days": [1, 4, 5, 0], "tip": "PR-A-1/2: 奶&盾芯片", "stock": "PR-A-1/2"},
    {"resource": True, "days": [1, 2, 5, 6], "tip": "PR-B-1/2: 术&狙芯片", "stock": "PR-B-1/2"},
    {"resource": True, "days": [3, 4, 6, 0], "tip": "PR-C-1/2: 先&辅芯片", "stock": "PR-C-1/2"},
    {"resource": True, "days": [2, 3, 6, 0], "tip": "PR-D-1/2: 近&特芯片", "stock": "PR-D-1/2"},
]


def build_ui_options(
    source_dir: Path | None = None,
    *,
    adapter: Any | None = None,
    project_root: Path | None = None,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    source = source_dir or resolve_maa_root(adapter=adapter, project_root=project_root)
    core_version = ""
    if adapter is not None:
        from .maa_versions import read_core_version
        core_version = read_core_version(adapter)
    by_client = {
        client["value"]: _build_client_options(source, client["value"], now_utc=now_utc, core_version=core_version)
        for client in CLIENT_OPTIONS
    }
    guides = stronghold_guides(source)
    for client, options in by_client.items():
        options["tools"]["stronghold"] = guides[resource_client_type(client)]
        _check_game_versions(options["tools"]["mini_games"], core_version)
    fallback = by_client[DEFAULT_CLIENT_TYPE]
    return {
        **fallback,
        "award": {"monthly_stores": sorted(monthly_stores(source)) if supports_core_624(core_version) else []},
        "custom": {
            "sequential": supports_core_624(core_version),
            "yellow_ticket_modules": supports_core_624(core_version) and has_yellow_module_entry(source),
            "red_ticket_modules": supports_core_624(core_version) and has_red_module_entry(source),
        },
        "inventory_presets": inventory_presets(),
        "resource": {
            "root": str(source),
            "clients": [dict(client) for client in CLIENT_OPTIONS],
            "default_client": DEFAULT_CLIENT_TYPE,
        },
        "by_client": by_client,
    }


def _build_client_options(source: Path, client_type: str, *, now_utc: datetime | None = None,
                          core_version: str = "") -> dict[str, Any]:
    resource_client = resource_client_type(client_type)
    drops, report_material_ids, report_item_order = _drop_catalog(source, resource_client)
    return {
        **_load_stage_options(source, resource_client, now_utc=now_utc, core_version=core_version),
        "stage_tips": _load_stage_tips(source, resource_client, now_utc=now_utc, core_version=core_version),
        "drops": drops,
        "report_material_ids": report_material_ids,
        "report_item_order": report_item_order,
        "copilot": {"files": _load_copilot_files(source)},
        "roguelike": {"operators": _load_roguelike_operators(source)},
        "infrast": {"custom_files": _load_custom_infrast_files(source)},
        "mall": {"operators": list(MALL_OPERATORS.get(client_type, ()))},
        "operators": operator_options(source, resource_client, include_ids=True),
        "recruit": {"tags": recruit_tags(source, resource_client)},
        "fight": {"series_max": fight_series_max(source, resource_client)},
        "tools": {"mini_games": _load_mini_games(source, resource_client, now_utc),
                  "event_shop": event_shop_options(client_type)},
    }


# MaaWpfGui DataHelper._virtualOperators (v6.23.5 and dev-v2 a85c5aff).
# Match full IDs, not names or numeric ranges: a recruitable operator can
# share a name and profession with an event-only unit.
_VIRTUAL_OPERATORS = frozenset({
    "char_504_rguard", "char_505_rcast", "char_506_rmedic", "char_507_rsnipe",
    "char_508_aguard", "char_509_acast", "char_510_amedic", "char_511_asnipe",
    "char_512_aprot", "char_513_apionr", "char_514_rdfend", "char_600_cpione",
    "char_601_cguard", "char_602_cdfend", "char_603_csnipe", "char_604_ccast",
    "char_605_cmedic", "char_606_csuppo", "char_607_cspec", "char_608_acpion",
    "char_609_acguad", "char_610_acfend", "char_611_acnipe", "char_612_accast",
    "char_613_acmedc", "char_614_acsupo", "char_615_acspec", "char_616_pithst",
    "char_617_sharp2", "char_618_acrbot",
})


def operator_options(source: Path, client_type: str, *, strict: bool = False,
                     include_ids: bool = False) -> list[dict[str, Any]]:
    return operator_records(battle_characters(source, strict=strict), client_type, include_ids=include_ids)


def battle_characters(source: Path, *, strict: bool = False) -> dict:
    path = source / "resource" / "battle_data.json"
    data = _read_json(path)
    if not isinstance(data, dict) or not isinstance(data.get("chars"), dict):
        if strict and path.exists():
            raise ValueError("无法读取干员职业数据，请检查当前核心的资源目录。")
        return {}
    return data["chars"]


def operator_records(chars: dict, client_type: str, *, include_ids: bool) -> list[dict[str, Any]]:
    suffix = {"YoStarEN": "en", "YoStarJP": "jp", "YoStarKR": "kr", "txwy": "tw"}.get(client_type)
    roles = {"CASTER": "Caster", "MEDIC": "Medic", "PIONEER": "Pioneer", "SNIPER": "Sniper",
             "SPECIAL": "Special", "SUPPORT": "Support", "TANK": "Tank", "WARRIOR": "Warrior"}
    result = []
    for char_id, item in chars.items():
        if (not isinstance(item, dict) or not isinstance(item.get("name"), str) or not item["name"]
                or not isinstance(item.get("profession"), str) or (suffix and item.get(f"name_{suffix}_unavailable"))):
            continue
        role = roles.get(item.get("profession"))
        if role:
            names = {}
            for code in ("en", "jp", "kr", "tw"):
                alias = item.get(f"name_{code}")
                if not item.get(f"name_{code}_unavailable") and isinstance(alias, str) and alias.strip():
                    names[code] = alias.strip()
            record = {"name": item["name"], "role": role, "names": names}
            if include_ids and isinstance(char_id, str) and char_id.startswith("char_"):
                record["id"] = char_id
                if char_id in _VIRTUAL_OPERATORS:
                    record["is_virtual"] = True
                rarity = item.get("rarity")
                if type(rarity) is int and 1 <= rarity <= 6:
                    record["rarity"] = rarity
                    # Match the desktop OperProgress picker. The caster
                    # form of Amiya is the five-star exception.
                    record["skill_count"] = 3 if char_id == "char_002_amiya" else (0, 0, 1, 2, 2, 3)[rarity - 1]
            result.append(record)
    return sorted(result, key=lambda item: (item["name"], item["role"]))


def _game_version(value: str) -> tuple | None:
    # Compare the release tuple and individual pre-release parts. In
    # particular rc.10 follows rc.2, but is earlier than the stable release.
    match = re.fullmatch(r"v?([0-9]+)\.([0-9]+)\.([0-9]+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?", value)
    if not match or len(value) > 128:
        return None
    major, minor, patch, pre = match.groups()
    parts = pre.split(".") if pre else []
    if any(not part or (part.isdigit() and len(part) > 1 and part.startswith("0"))
           for part in [major, minor, patch, *parts]):
        return None
    return (int(major), int(minor), int(patch), not pre,
            tuple((0, int(part)) if part.isdigit() else (1, part) for part in parts))


def _check_game_versions(games: list[dict], version: str) -> None:
    current = _game_version(version)
    for game in games:
        minimum = game["minimum_required"]
        if not minimum:
            continue
        required = _game_version(minimum)
        if not required:
            game.update(enabled=False, tip="本地资源中的最低核心版本格式无效。")
        elif not current or current < required:
            game.update(enabled=False, tip=f"需要 MaaCore {minimum} 或以上，请核对当前核心版本。")


def _calendar_games(client_data: dict, now: datetime) -> list[dict[str, Any]]:
    entries = client_data.get("miniGame", [])
    if not isinstance(entries, list):
        entries = [entries]
    result = []
    seen = set()
    for entry in entries:
        if isinstance(entry, str):
            entry = {"Value": entry}
        if not isinstance(entry, dict):
            continue
        start = _parse_activity_time(entry, "UtcStartTime")
        end = _parse_activity_time(entry, "UtcExpireTime")
        if ((entry.get("UtcStartTime") not in (None, "") and start is None)
                or (entry.get("UtcExpireTime") not in (None, "") and end is None)
                or (start and now <= start) or (end and now >= end)):
            continue
        value = entry.get("Value") or entry.get("value")
        if not isinstance(value, str) or not value.strip() or any(ch in value for ch in "\r\n\x00"):
            continue
        value = value.strip()
        if value in seen or value in {"MiniGame@SPA", "MiniGame@SPA@Begin"}:
            continue
        seen.add(value)

        def field(key: str) -> str:
            raw = entry.get(key)
            return raw.strip() if isinstance(raw, str) else ""

        category = {"Toolbox.MiniGame.Category.CurrentEvent": "限时活动",
                    "Toolbox.MiniGame.Category.Permanent": "常驻玩法",
                    "Toolbox.MiniGame.Category.PermanentFeature": "常驻功能"}.get(field("CategoryKey"))
        minimum = entry.get("MinimumRequired")
        label, tip = game_text(value, field("Display"), field("DisplayKey"), field("Tip"), field("TipKey"))
        result.append({"value": value, "label": label,
                       "tip": tip, "enabled": True, "activity": field("Activity"),
                       "category": category or field("Category") or ("限时活动" if start or end else "常驻玩法"),
                       "starts_at": start.isoformat() if start else "",
                       "expires_at": end.isoformat() if end else "",
                       "minimum_required": field("MinimumRequired") if isinstance(minimum, str)
                       else "" if minimum is None else "invalid"})
    return result


def _load_mini_games(source: Path, client: str, now: datetime | None) -> list[dict[str, Any]]:
    return _calendar_games(_stage_client_data(source, client), _aware_utc(now))


_PIXEL_GAMES = {"MiniGame@PixelPaint", "MiniGame@PixelPaint@Begin"}
_DEDICATED_GAMES = {
    "Reclamation", "StrongholdProtocol@Farm@Begin", "MiniGame@SecretFront", "SS@Store@Begin",
    YELLOW_PERMITS, YELLOW_MODULES, RED_MODULES, *_PIXEL_GAMES,
    "MiniGame@MaterialSynthesis@Begin", "MiniGame@AutoRaisePotential@Begin", "MiniGame@CursedRelic@Begin",
}


def check_tool_game_versions(source: Path, client: str, call: AppendCall, adapter: Any, *,
                             now_utc: datetime | None = None) -> None:
    """Check the compiled tool against active calendar overrides, including direct tool tabs."""
    if call.type == "StrongholdProtocol":
        names = {"StrongholdProtocol@Farm@Begin"}
    elif call.type == "Custom":
        names = set(call.params["task_names"])
        if any(name.startswith("MiniGame@SecretFront@Begin") for name in names):
            names.add("MiniGame@SecretFront")
        if names & _PIXEL_GAMES:
            names.update(_PIXEL_GAMES)
        names.intersection_update(_DEDICATED_GAMES | {"GreenTicket@Store@Begin", "RA@Store@Begin"})
    else:
        return
    if not names:
        return
    games = [game for game in _load_mini_games(source, client, now_utc)
             if game["value"] in names and game["minimum_required"]]
    if not games:
        return  # Legacy calendars do not require a core load.
    from .maa_versions import read_core_version
    _check_game_versions(games, read_core_version(adapter))
    for game in games:
        if not game["enabled"]:
            raise ValueError(game["tip"])


def reviewed_activity_game(source: Path, params: dict, adapter: Any, *, now_utc: datetime | None = None) -> str:
    client, reviewed = params.get("client_type"), params.get("game")
    if (set(params) != {"client_type", "game"} or client not in [c["value"] for c in CLIENT_OPTIONS]
            or not isinstance(reviewed, dict) or reviewed.get("enabled") is not True):
        raise ValueError("请重新选择当前区服开放的小游戏。")
    from .maa_versions import read_core_version
    version = read_core_version(adapter) if reviewed.get("minimum_required") else ""
    games = _load_mini_games(source, client, now_utc)
    _check_game_versions(games, version)
    if reviewed not in games:
        raise ValueError("小游戏已关闭、资源已变化或核心版本不满足要求，请重新载入后核对。")
    if reviewed["value"] in _DEDICATED_GAMES:
        raise ValueError("该小游戏需要在对应工具中核对参数，不能作为普通活动节点启动。")
    return reviewed["value"]


def fight_series_max(source: Path, client_type: str) -> int:
    """Only offer the new list when the selected resource stack contains it."""
    client = resource_client_type(client_type)
    if client not in {"Official", "YoStarEN", "YoStarJP", "YoStarKR"}:
        return 6
    new_list = False
    for base in [source, *resource_incremental_roots(source, client)]:
        root = base / "resource"
        # As in the Core resource loader, a tasks/ directory supersedes the
        # legacy file. A stale tasks.json alone must not unlock the new UI.
        path = (root / "tasks" if (root / "tasks").is_dir() else root) / "tasks.json"
        if not path.is_file():
            continue
        data = _read_json(path)
        if not isinstance(data, dict) or "FightSeries-OldMethodFlag" in data:
            return 6
        if "FightSeries-List-Multiply" in data:
            if not isinstance(data["FightSeries-List-Multiply"], dict):
                return 6
            if base == source:
                new_list = True
    return 10 if new_list else 6


def _load_drop_options(source: Path, client_type: str) -> list[dict[str, str]]:
    return _drop_catalog(source, client_type)[0]


def _drop_catalog(source: Path, client_type: str) -> tuple[list[dict[str, str]], list[str], list[str]]:
    directory = _client_resource_dir(source, client_type)
    local_index = resource_client_type(client_type) == "Official" or directory != source / "resource"
    data = _read_json(directory / "item_index.json")
    label_data = _read_json(source / "resource" / "item_index.json")
    if not isinstance(data, dict):
        return [{"label": "不选择", "value": ""}], [], []
    if not isinstance(label_data, dict):
        label_data = data

    items: list[tuple[int, dict[str, str]]] = []
    materials = []
    order = []
    for item_id, item in data.items():
        item_id = str(item_id)
        # Classification is scoped to the client, independent of the task target list.
        if local_index and item_id.strip() and isinstance(item, dict):
            if item.get("classifyType") == "MATERIAL":
                materials.append(item_id)
            if type(item.get("sortId")) is int:
                order.append((item["sortId"], item_id))
        if not item_id.isdigit() or item_id in EXCLUDED_DROP_IDS:
            continue
        label_item = label_data.get(item_id)
        name = label_item.get("name") if isinstance(label_item, dict) else None
        if not name:
            name = item.get("name") if isinstance(item, dict) else None
        if name:
            items.append((int(item_id), {"label": str(name), "value": item_id}))

    drops = [item for _, item in sorted(items)]
    choices = [{"label": "不选择", "value": ""}, *_unique_options(drops)]
    return choices, sorted(materials), [item_id for _, item_id in sorted(order)]


def _load_roguelike_operators(source: Path) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for theme, directory in ROGUELIKE_THEME_DIRS.items():
        data = _read_json(source / "resource" / "roguelike" / directory / "recruitment.json")
        names = _collect_start_operators(data)
        if names:
            result[theme] = ["", *_unique(names)]
    return result


def _collect_start_operators(value: Any) -> list[str]:
    if isinstance(value, dict):
        name = value.get("name")
        if value.get("is_start") is True and isinstance(name, str):
            return [name]
        names: list[str] = []
        for child in value.values():
            names.extend(_collect_start_operators(child))
        return names
    if isinstance(value, list):
        names: list[str] = []
        for child in value:
            names.extend(_collect_start_operators(child))
        return names
    return []


def supports_core_624(version: str) -> bool:
    current = _game_version(version)
    return bool(current and current >= (6, 24, 0, True, ()))


def has_korean_blackflow_resources(source: Path, mode: int) -> bool:
    """Require the KR overlay actually used by map recognition and the selected strategy."""
    prefix = "BlackFlow@Roguelike@"
    labels = ("SelectTheme", "CheckLevel", "NextLevel")
    translations = {
        "MapNodeName": {"作战", "紧急作战", "不期而遇"},
        "MovePreviewDisplayedName": {"作战", "紧急作战", "不期而遇"},
        "MovementPanelTitle": {"选择移动方式"},
    }
    if mode in (30001, 30003):
        translations["CultivateHarvestItems"] = {"襁褓中的猫", "襁褓羽蛇", "襁褓中的狗", "襁褓三头犬"}
    if mode == 30003:
        translations["StartRunSerpentRewardNames"] = {
            "襁褓天马", "襁褓骏鹰", "襁褓巨龙", "襁褓九头蛇", "襁褓白泽", "襁褓金乌"}
    nodes = {key: {} for key in (*labels, *translations, "StartAction")}
    template = prefix + "StartAction.png"
    start = None
    for root in (source, source / "cache"):
        resource = root / "resource/global/YoStarKR/resource"
        image = resource / "template/Roguelike/BlackFlow" / template
        if image.exists():
            start = image
        path = resource / "tasks/Roguelike/BlackFlow.json"
        if not path.exists():
            continue
        data = _read_json(path)
        if not isinstance(data, dict):
            return False
        for key, merged in nodes.items():
            node = data.get(prefix + key, {})
            if not isinstance(node, dict):
                return False
            merged.update(node)
    if nodes["StartAction"].get("template") != template or not start or not start.is_file():
        return False
    try:
        with start.open("rb") as stream:
            if stream.read(8) != b"\x89PNG\r\n\x1a\n":
                return False
    except OSError:
        return False
    for key in labels:
        texts = nodes[key].get("text")
        if not isinstance(texts, list) or not any(isinstance(t, str) and re.search("[가-힣]", t) for t in texts):
            return False
    for key, targets in translations.items():
        rules = nodes[key].get("ocrReplace")
        if not isinstance(rules, list):
            return False
        mapped = {row[1] for row in rules if isinstance(row, list) and len(row) == 2
                  and all(isinstance(v, str) for v in row) and re.search("[가-힣]", row[0])}
        if not targets <= mapped:
            return False
    return True


def has_korean_switch_resources(source: Path) -> bool:
    """Check KR login overlays, including the two recognition areas fixed upstream."""
    areas = ("StartUpNotification", "YostarStartToWakeUp", "AccountManagerYostar",
             "AccountCurrentOCR", "AccountManagerLoginButton", "AccountManagerListAccount")
    nodes = {name: {} for name in (*areas, "LoginOther")}
    for root in (source, source / "cache"):
        resource = root / "resource/global/YoStarKR/resource"
        path = resource / "tasks/tasks.json" if (resource / "tasks").is_dir() else resource / "tasks.json"
        if not path.exists():
            continue
        data = _read_json(path)
        if not isinstance(data, dict):
            return False
        for name, merged in nodes.items():
            node = data.get(name, {})
            if not isinstance(node, dict):
                return False
            merged.update(node)
    for name in areas:
        roi = nodes[name].get("roi")
        if not isinstance(roi, list) or len(roi) != 4 or not all(type(n) is int for n in roi):
            return False
        x, y, w, h = roi
        if not (0 <= x < x + w <= 1280 and 0 <= y < y + h <= 720):
            return False
    for name, required in (("YostarStartToWakeUp", "LoginOther"), ("LoginOther", "AccountManagerYostar")):
        edges = nodes[name].get("next")
        if not isinstance(edges, list) or required not in edges:
            return False
    return True


def monthly_stores(source: Path) -> set[str]:
    # Old resource packs can resolve a prefixed Begin to the whole store.
    tasks = _read_json(source / "resource/tasks/tasks.json")
    if not isinstance(tasks, dict):
        return set()
    return {store for completed, store in MONTHLY_COMPLETED.items()
            if all(isinstance(tasks.get(node), dict) and tasks[node] for node in (MONTHLY_NODES[store], completed))}


def has_yellow_module_entry(source: Path) -> bool:
    # Store@Begin is shared. A generic match alone does not select modules.
    tasks = _read_json(source / "resource/tasks/tasks.json")
    if not isinstance(tasks, dict):
        return False
    choice = tasks.get("YellowTicketModuleDataBlock@Store@ChooseTicketType")
    target = "MonthlyYellowTicketFindModuleDataBlock"
    return (isinstance(choice, dict) and isinstance(choice.get("next"), list)
            and target in choice["next"] and isinstance(tasks.get(target), dict) and bool(tasks[target]))


def has_red_module_entry(source: Path) -> bool:
    """A shared Store@Begin alone can reach a different ticket shop on old packs."""
    tasks = _read_json(source / "resource/tasks/tasks.json")
    if not isinstance(tasks, dict):
        return False
    choose = "Monthly@RedTicket@Store@ChooseTicketType"
    first = "Monthly@RedTicket@Store@EnterTicketStore@FirstGood"
    guard = "MonthlyRedTicketYellowSelected"
    find = "MonthlyRedTicketFindModuleDataBlock"
    click = "MonthlyRedTicketClickModuleDataBlock"
    completed = "MonthlyRedTicketCompleted"
    if not all(isinstance(tasks.get(node), dict) and tasks[node]
               for node in (choose, first, guard, find, click, completed)):
        return False
    # The yellow-tab check must run before the shared first-good match.
    candidates = tasks[choose].get("next")
    actions = tasks[find].get("next")
    return (isinstance(candidates, list) and candidates[:2] == [guard, first]
            and tasks[guard].get("next") == [choose] and tasks[first].get("next") == [find]
            and isinstance(actions, list) and click in actions and completed in actions
            and tasks[click].get("template") == "items/mod_unlock_token.png")


def auto_supply_entries(source: Path) -> set[str]:
    """v6.24 navigation starts at Resource-XX in the base supplies task file."""
    data = _read_json(source / "resource/tasks/Stages/Supplies.json")
    if not isinstance(data, dict):
        return set()
    return {code for code in SUPPLIES.values() if code not in data
            and isinstance(data.get(f"Resource-{code}"), dict)
            and data[f"Resource-{code}"].get("baseTask") == "ResourceStages"}


def selectable_supplies(source: Path, core_version: str) -> set[str]:
    return auto_supply_entries(source) if supports_core_624(core_version) else set()


def _load_stage_options(
    source: Path, client_type: str, *, now_utc: datetime | None = None, core_version: str = "",
) -> dict[str, Any]:
    now = _aware_utc(now_utc)
    client_data = _stage_client_data(source, client_type)
    day_of_week = _maa_day_of_week(client_type, now)
    resource_collection_open = _activity_is_open(client_data.get("resourceCollection"), now)
    opened = [dict(DEFAULT_STAGE_OPTION), *_load_activity_stages(client_data, now)]
    closed = []
    automatic = selectable_supplies(source, core_version)
    for stage in PERMANENT_STAGES:
        if stage.get("hidden"):
            continue
        target = opened if _permanent_stage_is_open(stage, day_of_week, resource_collection_open) else closed
        prefix = SUPPLIES.get(stage["value"])
        if prefix in automatic:
            name = stage["label"].split("-", 1)[0]
            target.append({"label": f"{name} · 最高可代理关", "value": f"{prefix}-AUTO"})
            target.extend({"label": f"{name} · {code}", "value": code} for code in SUPPLY_LEVELS[prefix])
        else:
            target.append(_stage_option(stage))
    # 只补充按周轮换的常驻关。活动可能临时开放同名关卡，开放状态优先。
    open_values = {option["value"] for option in opened}
    return {
        "stages": _unique_options(opened),
        "closed_stages": [option for option in closed if option["value"] not in open_values],
        "expired_stages": _expired_activity_codes(client_data, now),
        "activity_expiry": activity_expiry_window(client_data, client_type, now),
    }


def _expired_activity_codes(client_data: dict[str, Any], now: datetime) -> list[str]:
    # A removed calendar record is not evidence of expiry. A rerun, missing
    # window or permanent stage with the same ID also vetoes the reset offer.
    expired = set()
    keep = {stage["value"] for stage in PERMANENT_STAGES} | {DEFAULT_STAGE_OPTION["value"], *LOWER_SUPPLIES}
    for value, _, activity, _ in activity_stage_records(client_data):
        if not isinstance(value, str):
            continue
        start = _parse_activity_time(activity, "UtcStartTime") if isinstance(activity, dict) else None
        end = _parse_activity_time(activity, "UtcExpireTime") if isinstance(activity, dict) else None
        if start and end and start < end <= now:
            expired.add(value)
        else:
            keep.add(value)
    return sorted(expired - keep)


def _stage_client_data(source: Path, client_type: str) -> dict[str, Any]:
    data = _read_stage_activity_data(source)
    client_data = data.get(resource_client_type(client_type)) if isinstance(data, dict) else None
    return client_data if isinstance(client_data, dict) else {}


def activity_medicine_days(source: Path, client_type: str, now: datetime) -> int:
    """WPF FightTaskUserControlModel.GetActivityExpireMedicineDays, server day at 04:00."""
    return calendar_medicine_days(_stage_client_data(source, client_type), client_type, now)


def calendar_medicine_days(client_data: dict, client_type: str, now: datetime) -> int:
    window = activity_expiry_window(client_data, client_type, now)
    return window["medicine_days"] if window else 0


def activity_expiry_window(client_data: dict, client_type: str, now: datetime) -> dict | None:
    """Match the first active SideStory used by both Fight and DepotMaintain."""
    now = _aware_utc(now)
    groups = client_data.get("sideStoryStage")
    if not isinstance(groups, dict):
        return None
    for group in groups.values():
        if not isinstance(group, dict):
            continue
        activity = group.get("Activity") or group.get("activity")
        if not isinstance(activity, dict):
            continue
        start = _parse_activity_time(activity, "UtcStartTime")
        end = _parse_activity_time(activity, "UtcExpireTime")
        if start and end and start <= now < end:
            remaining = end - now
            days = (7 - _maa_day_of_week(client_type, now)) % 7 + 1 if remaining < timedelta(hours=48) else 0
            zone = timezone(timedelta(hours=CLIENT_TIMEZONE_OFFSETS.get(normalize_client_type(client_type), 8)))
            label = activity.get("StageName")
            if not isinstance(label, str) or not label.isprintable() or len(label) > 100:
                label = ""
            try:
                expires = end.astimezone(zone).strftime("%Y-%m-%d %H:%M:%S")
            except OverflowError:
                expires = ""
            return dict(name=label.strip(), remaining_days=remaining.days, medicine_days=days,
                        checked_at=now.astimezone(zone).strftime("%Y-%m-%d %H:%M:%S"), expires_at=expires)
    return None


def stage_availability(source: Path, client_type: str, now: datetime) -> dict[str, bool]:
    """与下拉框使用同一时间表，但保留已关闭关卡，供已保存的作战计划判断。"""
    client_data = _stage_client_data(source, client_type)
    resource_open = _activity_is_open(client_data.get("resourceCollection"), now)
    day = _maa_day_of_week(client_type, now)
    result = {s["value"]: _permanent_stage_is_open(s, day, resource_open) for s in PERMANENT_STAGES}
    for option, is_open in _activity_stage_entries(client_data, now):
        value = option["value"]
        result[value] = result.get(value, False) or is_open
    # A live farm list may only name the last few normal maps. Never infer
    # beyond a confirmed open number or override a stage-specific window.
    bounds = {}
    for code, opened in result.items():
        match = ORDINARY_STAGE.fullmatch(code)
        if opened and match and match[1] not in SUPPLY_CALENDAR:
            bounds[match[1]] = max(bounds.get(match[1], 0), int(match[2]))
    for prefix, limit in bounds.items():
        tasks = story_navigation(source, prefix)
        generic = generic_story_navigation(tasks, prefix)
        for n in range(1, limit):
            code = f"{prefix}-{n}"
            if generic or isinstance(tasks.get(code), dict):
                result.setdefault(code, True)
    return result


def story_navigation(source: Path, prefix: str) -> dict:
    tasks = _read_json(source / "resource/tasks/Stages" / f"{prefix}.json")
    return tasks if isinstance(tasks, dict) else {}


def generic_story_navigation(tasks: dict, prefix: str) -> bool:
    return (f"{prefix}-CustomStageNavFlag" not in tasks and
            isinstance(tasks.get(f"{prefix}-OpenOpt"), dict) and bool(tasks[f"{prefix}-OpenOpt"]))


def _load_activity_stages(client_data: dict[str, Any], now: datetime) -> list[dict[str, str]]:
    return [option for option, is_open in _activity_stage_entries(client_data, now) if is_open]


def _activity_stage_entries(client_data: dict[str, Any], now: datetime) -> Iterator[tuple[dict[str, str], bool]]:
    for value, stage, activity, _ in activity_stage_records(client_data):
        label = stage.get("Display") or value
        yield {"label": str(label), "value": str(value)}, _activity_is_open(activity, now)


def activity_group_stages(group: dict) -> list:
    rows = group.get("Stages", group.get("stages"))
    return rows if isinstance(rows, list) else []


def activity_stage_warning(group: dict, stage: dict, version: str) -> str:
    """Keep the calendar visible, but do not suggest drops the core cannot verify."""
    required = stage.get("MinimumRequired")
    if required is None:
        required = group.get("MinimumRequired", group.get("minimumRequired"))
    if required is None or required == "":
        return ""
    need = _game_version(required) if isinstance(required, str) else None
    if not need:
        return "最低核心版本格式无效"
    current = _game_version(version)
    return "" if current and current >= need else f"需要 MaaCore {required} 或以上"


def activity_stage_records(client_data: dict[str, Any]) -> Iterator[tuple[Any, dict, Any, dict]]:
    """Resolve stage overrides once for both the normal selector and read-only advice."""
    side_story = client_data.get("sideStoryStage")
    if not isinstance(side_story, dict):
        return

    for group in side_story.values():
        if not isinstance(group, dict):
            continue
        group_activity = group.get("Activity") or group.get("activity")
        for stage in activity_group_stages(group):
            if not isinstance(stage, dict):
                continue
            activity = stage.get("Activity") or stage.get("activity") or group_activity
            value = stage.get("Value") or stage.get("Display")
            if value:
                yield value, stage, activity, group


def _permanent_stage_is_open(stage: dict[str, Any], day_of_week: int, resource_collection_open: bool) -> bool:
    if stage.get("hidden"):
        return False
    if stage.get("resource") and resource_collection_open:
        return True
    days = stage.get("days")
    return not isinstance(days, list) or not days or day_of_week in days


def _stage_option(stage: dict[str, Any]) -> dict[str, str]:
    return {"label": str(stage["label"]), "value": str(stage["value"])}


def _load_stage_tips(source: Path, client_type: str, *, now_utc: datetime | None = None,
                     core_version: str = "", stock: dict[str, int] | None = None) -> dict[str, Any]:
    now = _aware_utc(now_utc)
    client = normalize_client_type(client_type)
    client_data = _stage_client_data(source, client)
    lines = _activity_tip_lines(source, client_data, now, core_version, stock)
    resource_line = _resource_collection_tip_line(client_data.get("resourceCollection"), now)
    lines.extend(_permanent_stage_tip_lines(_maa_day_of_week(client, now), bool(resource_line), stock))
    if resource_line:
        lines.insert(0, resource_line)
    return {"title": TODAY_STAGE_TITLE, "lines": lines, "text": "\n".join([TODAY_STAGE_TITLE, *lines])}


def _read_stage_activity_data(source: Path) -> Any:
    return _read_first_json(
        [
            source / "cache" / "gui" / "StageActivityV2.json",
            source / "resource" / "gui" / "StageActivityV2.json",
            source / "cache" / "StageActivityV2.json",
        ]
    )


def orundum_rate(stage: dict) -> str | None:
    """A positive display rate, empty text for materials, or None for unusable data."""
    raw = stage.get("OrundumEfficiency", stage.get("orundumEfficiency"))
    if raw is None or raw == "":
        return ""
    if type(raw) not in (str, int, float):
        return None
    text = str(raw).strip()
    if len(text) > 96 or not re.fullmatch(r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", text):
        return None
    try:
        amount = Decimal(text)
        if not amount:
            return ""
        # Match the desktop decimal range and bound fixed-point expansion
        # even when the calendar contains an extreme exponent.
        if not Decimal("1e-28") <= amount <= Decimal("79228162514264337593543950335"):
            return None
        decimal = format(amount, "f")
        return decimal.rstrip("0").rstrip(".") if "." in decimal else decimal
    except InvalidOperation:
        return None


def _activity_tip_lines(source: Path, client_data: dict[str, Any], now: datetime, version: str = "",
                        stock: dict[str, int] | None = None) -> list[str]:
    groups = client_data.get("sideStoryStage")
    if not isinstance(groups, dict):
        return []
    item_names = _item_names(source)
    lines: list[str] = []
    shown_activities: set[str] = set()
    games = _calendar_games(client_data, now)
    for group in groups.values():
        if not isinstance(group, dict):
            continue
        window = group.get("Activity") or group.get("activity")
        stages = activity_group_stages(group)
        # Keep a heading for activities with games but no named stages.
        for stage in stages or [{}]:
            if not isinstance(stage, dict):
                continue
            activity = stage.get("Activity") or stage.get("activity") or window
            if not _activity_is_open(activity, now):
                continue
            name = str(activity.get("StageName") or "")
            if name and name not in shown_activities:
                shown_activities.add(name)
                end = _parse_activity_time(activity, "UtcExpireTime")
                lines.append(f"[{name}] 剩余天数: {_days_left_text(end, now)}")
                lines.extend(f"小工具 → 小游戏 → {game['label']}" for game in games if game["activity"] == name)
            code = stage.get("Value") or stage.get("Display")
            if not isinstance(code, str) or not code.strip():
                continue
            warning = activity_stage_warning(group, stage, version)
            if warning:
                lines.append(f"{code}: {warning}")
                continue
            rate = orundum_rate(stage)
            drop = stage.get("Drop")
            if rate is None:
                lines.append(f"{code}: 合成玉效率数据无效")
            elif rate:
                lines.append(f"{code}: {rate} 合成玉/理智")
            elif type(drop) in (str, int) and drop:
                key = str(drop)
                suffix = ""
                if stock is not None and re.fullmatch("[1-9][0-9]{0,15}", key):
                    suffix = f"（库存 {stock.get(key, '未知')}）"
                lines.append(f"{code}: {item_names.get(key, key)}{suffix}")
    return lines


def _resource_collection_tip_line(value: Any, now: datetime) -> str:
    if not _activity_is_open(value, now):
        return ""
    tip = str(value.get("Tip") or "资源收集") if isinstance(value, dict) else "资源收集"
    expire_time = _parse_activity_time(value, "UtcExpireTime") if isinstance(value, dict) else None
    return f"[{tip}] 剩余天数: {_days_left_text(expire_time, now)}"


_CHIP_GROUPS = {
    "PR-A-1/2": ("326", "323"), "PR-B-1/2": ("325", "324"),
    "PR-C-1/2": ("321", "327"), "PR-D-1/2": ("322", "328"),
}

_RECORD_EXP = {"2001": 200, "2002": 400, "2003": 1_000, "2004": 2_000}


def _supply_stock_tip(code: str | None, stock: dict[str, int] | None) -> str:
    if not stock:
        return ""
    if code == "CE-6" and "4001" in stock:
        return f"（库存 {stock['4001']:,}）"
    if code == "LS-6":
        # The ledger omits unscanned items. Keep a confirmed zero distinct
        # from a missing grade, and never label a subtotal as the full EXP.
        known = _RECORD_EXP.keys() & stock.keys()
        if known:
            exp = sum(stock[key] * _RECORD_EXP[key] for key in known)
            coverage = "" if len(known) == len(_RECORD_EXP) else f"已知 {len(known)}/4 种，"
            return f"（{coverage}折算 {exp:,}）"
    return ""


def _permanent_stage_tip_lines(day_of_week: int, all_resources: bool = False,
                              stock: dict[str, int] | None = None) -> list[str]:
    lines = []
    for item in PERMANENT_STAGE_TIPS:
        if item["days"] and day_of_week not in item["days"] and not (all_resources and item.get("resource")):
            continue
        code = item.get("stock")
        lines.append(item["tip"] + _supply_stock_tip(code, stock))
        if not stock:
            continue
        if code == "CA-5":
            books = ("3301", "3302", "3303")
            if any(key in stock for key in books):
                lines.append("库存 · 卷 1/2/3：" + " / ".join(str(stock.get(k, "未知")) for k in books))
        elif code in _CHIP_GROUPS:
            groups = [(label, [prefix + digit for prefix in _CHIP_GROUPS[code]])
                      for digit, label in (("1", "芯片"), ("2", "芯片组"), ("3", "双芯片"))]
            if any(key in stock for _, keys in groups for key in keys):
                lines.append("库存 · " + " · ".join(
                    label + " " + "/".join(str(stock.get(key, "未知")) for key in keys)
                    for label, keys in groups))
    return lines


def _activity_is_open(value: Any, now: datetime) -> bool:
    if not isinstance(value, dict):
        return False
    start = _parse_activity_time(value, "UtcStartTime")
    expire = _parse_activity_time(value, "UtcExpireTime")
    return start is not None and expire is not None and now > start and now < expire


def _parse_activity_time(value: dict[str, Any], key: str) -> datetime | None:
    text = str(value.get(key) or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.strptime(text, "%Y/%m/%d %H:%M:%S")
        offset = int(value.get("TimeZone") or 0)
        return (parsed - timedelta(hours=offset)).replace(tzinfo=timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def _days_left_text(expire_time: datetime | None, now: datetime) -> str:
    if expire_time is None:
        return "不到 1 天"
    days_left = (expire_time - now).days
    return str(days_left) if days_left > 0 else "不到 1 天"


def _maa_day_of_week(client_type: str, now: datetime) -> int:
    offset = CLIENT_TIMEZONE_OFFSETS.get(normalize_client_type(client_type), 8)
    yj_time = now + timedelta(hours=offset - YJ_DAY_START_HOUR)
    return yj_time.isoweekday() % 7


def _aware_utc(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _item_names(source: Path) -> dict[str, str]:
    data = _read_json(source / "resource" / "item_index.json")
    if not isinstance(data, dict):
        return {}
    return {
        str(item_id): str(item.get("name"))
        for item_id, item in data.items()
        if isinstance(item, dict) and item.get("name")
    }


def _load_copilot_files(source: Path) -> list[dict[str, Any]]:
    root = source / "resource" / "copilot"
    if not root.exists():
        return []
    return _scan_copilot_dir(root, root)


def _load_custom_infrast_files(source: Path) -> list[dict[str, str]]:
    return [{"label": name, "value": name} for name in list_resources(source)]


def _client_resource_dir(source: Path, client_type: str) -> Path:
    resource_client = resource_client_type(client_type)
    if resource_client != "Official":
        global_dir = source / "resource" / "global" / resource_client / "resource"
        if global_dir.exists():
            return global_dir
    return source / "resource"


def _scan_copilot_dir(directory: Path, root: Path) -> list[dict[str, Any]]:
    files = [
        _copilot_file_item(path, root)
        for path in sorted(directory.glob("*.json"), key=lambda item: item.name.lower())
    ]
    folders: list[dict[str, Any]] = []
    old_folder: dict[str, Any] | None = None
    for child in sorted((item for item in directory.iterdir() if item.is_dir()), key=lambda item: item.name.lower()):
        item = _copilot_folder_item(child, root)
        if item is None:
            continue
        if child.name.lower() == "old":
            old_folder = item
        else:
            folders.append(item)
    if old_folder is not None:
        folders.append(old_folder)
    return [*files, *folders]


def _copilot_file_item(path: Path, root: Path) -> dict[str, Any]:
    return {
        "name": path.name,
        "path": str(path),
        "relative_path": str(path.relative_to(root)),
        "is_folder": False,
        "children": [],
    }


def _copilot_folder_item(path: Path, root: Path) -> dict[str, Any] | None:
    children = _scan_copilot_dir(path, root)
    if not children:
        return None
    return {
        "name": path.name,
        "path": str(path),
        "relative_path": str(path.relative_to(root)),
        "is_folder": True,
        "children": children,
    }


def _read_first_json(paths: list[Path]) -> Any:
    for path in paths:
        data = _read_json(path)
        if data is not None:
            return data
    return None


def _read_json(path: Path) -> Any:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def _unique(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def _unique_options(values: list[dict[str, str]]) -> list[dict[str, str]]:
    seen: set[str] = set()
    result: list[dict[str, str]] = []
    for item in values:
        value = item.get("value", "")
        if value in seen:
            continue
        seen.add(value)
        result.append(item)
    return result
