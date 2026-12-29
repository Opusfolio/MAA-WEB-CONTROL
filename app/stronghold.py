"""Read-only Regulation priority preview and native StrongholdProtocol progress."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from .resource_paths import CLIENT_OPTIONS, resource_incremental_roots, resource_client_type

_KEYS = ("priority", "squad_blacklist", "substitutes", "forms")
_ROLES = {"CASTER", "MEDIC", "PIONEER", "SNIPER", "SPECIAL", "SUPPORT", "TANK", "WARRIOR"}
_LANG = {"YoStarEN": "en", "YoStarJP": "jp", "YoStarKR": "kr", "txwy": "tw"}


def stronghold_progress(what: str, details: dict[str, Any]) -> tuple[str, str]:
    """A strategy's historical clears and the session's victories are separate counts."""
    invalid = ("卫戍协议进度数据无效，请核对游戏内结算。", "WarningLogBrush")

    def number(v: Any, minimum: int = 0) -> bool:
        return type(v) is int and minimum <= v <= 2_147_483_647

    def label(key: str) -> str:
        value = details.get(key)
        return value.strip() if isinstance(value, str) and value.isprintable() and len(value) <= 100 else ""

    if what == "StrongholdSettlement":
        cleared = details.get("cleared")
        progress, total = details.get("progress"), details.get("total")
        if (type(cleared) is not bool or not number(progress, int(cleared)) or not number(total, 1)
                or progress > total or (not cleared and progress == total)):
            return invalid
        result = "本局通关" if cleared else "本局未通关"
        parts = ["卫戍协议", label("strategy"), result, f"本次胜场 {progress}/{total}"]
        if "attempted" in details:
            attempted = details["attempted"]
            if not number(attempted, progress + int(not cleared)):
                return invalid
            parts.append(f"累计尝试 {attempted} 局（未通关 {attempted - progress} 局）")
        return " · ".join(filter(None, parts)), "SuccessLogBrush" if cleared else "WarningLogBrush"

    target = details.get("target")
    if type(target) is not int or target not in (3, 6):
        return invalid
    if what == "StrongholdStrategiesCompleted":
        return f"卫戍协议 · 所有策略均已达到 {target} 次通关目标", "SuccessLogBrush"
    passed, name = details.get("passed"), label("name")
    if what != "StrongholdStrategy" or not name or not number(passed) or passed >= target:
        return invalid
    return f"卫戍协议 · 选用「{name}」 · 此策略已通关 {passed}/{target} 次", "InfoLogBrush"


def _resolve(entries: Any, key: str, chars: dict, language: str) -> list[tuple[str, str, bool]]:
    if not isinstance(entries, list):
        raise ValueError
    seen = set()
    result = []
    for item in entries:
        if key == "priority":
            if not isinstance(item, dict) or type(item.get("squad", False)) is not bool:
                raise ValueError
            code, squad = item.get("id"), item.get("squad", False)
        else:
            code, squad = item, False
        op = chars.get(code) if isinstance(code, str) else None
        if (not isinstance(op, dict) or not isinstance(op.get("name"), str) or not op["name"].strip()
                or op["name"] in seen or op.get("profession") not in _ROLES
                or ((squad or key == "substitutes") and op.get("rarity") != 6)):
            raise ValueError
        name = op["name"]
        seen.add(name)
        alias = op.get(f"name_{language}") if language and not op.get(f"name_{language}_unavailable") else None
        result.append((name, alias.strip() if isinstance(alias, str) and alias.strip() else name, squad))
    return result


def _guide(source: Path, client: str, read: Callable[[Path], dict]) -> dict:
    # Like ResourceLoader, apply the base file and then the root-level custom
    # file in each loaded resource directory. Custom arrays replace by key.
    data = {}
    custom = False
    found = False
    battle_file = None
    for root in [source, *resource_incremental_roots(source, client)]:
        resource = root / "resource"
        for path in (resource / "battle_data.json", resource / "battle_data_custom.json"):
            if path.is_file():
                battle_file = path
        base = resource / "stronghold_protocol" / "regulation" / "purchase.json"
        for path in (base, resource / "purchase_custom.json"):
            if not path.is_file():
                continue
            config = read(path)
            if path == base:
                found, data, custom = True, {}, False
            elif any(key in config for key in _KEYS):
                custom = True
            for key in _KEYS:
                if key in config:
                    chars = read(battle_file).get("chars") if battle_file else {}
                    if not isinstance(chars, dict):
                        raise ValueError
                    data[key] = _resolve(config[key], key, chars, _LANG.get(client, ""))
    if not found:
        return {"status": "missing"}
    # The core excludes substitutes and blacklisted names before ranking
    # squad candidates, even if a priority entry specifies squad=true.
    blocked = {name for key in ("squad_blacklist", "substitutes") for name, _, _ in data.get(key, [])}
    rows = data.get("priority", [])
    return {"status": "ok", "custom": custom,
            "shop": [label for _, label, _ in rows],
            "squad": [label for name, label, squad in rows if squad and name not in blocked],
            "substitutes": [label for _, label, _ in data.get("substitutes", [])],
            "excluded": [label for _, label, _ in data.get("squad_blacklist", [])],
            "forms": [label for _, label, _ in data.get("forms", [])]}


def stronghold_guides(source: Path) -> dict[str, dict]:
    documents = {}

    def read(path: Path) -> dict:
        if path in documents:
            return documents[path]
        doc = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(doc, dict):
            raise ValueError
        documents[path] = doc
        return doc

    guides = {}
    for row in CLIENT_OPTIONS:
        client = resource_client_type(row["value"])
        if client in guides:
            continue
        try:
            guides[client] = _guide(source, client, read)
        except (OSError, TypeError, ValueError, RecursionError):
            guides[client] = {"status": "invalid"}
    return guides
