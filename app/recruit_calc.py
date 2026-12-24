"""Manual public recruitment, using the selected server's local MaaCore pool only."""

from __future__ import annotations

import json
from itertools import combinations
from pathlib import Path
from typing import Any

from .resource_paths import CLIENT_OPTIONS, resource_client_type


_CLIENTS = {resource_client_type(item["value"]) for item in CLIENT_OPTIONS}
_TOP = "高级资深干员"
_SENIOR = "资深干员"


def _pool_path(root: Path, client: str) -> Path:
    relative = Path("resource")
    if client != "Official":
        relative = relative / "global" / client / "resource"
    relative /= "recruitment.json"
    # Never substitute the CN roster for an absent overseas pool.
    cached = root / "cache" / relative
    return cached if cached.is_file() else root / relative


def _read_pool(root: Path, client: str) -> tuple[dict[str, str], list[dict[str, Any]]]:
    try:
        data = json.loads(_pool_path(root, client).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"无法读取 {client} 的公招数据，请检查本地 MaaCore 资源。") from exc
    labels = data.get("tags") if isinstance(data, dict) else None
    pool = data.get("operators") if isinstance(data, dict) else None
    if not isinstance(labels, dict) or not isinstance(pool, list) or not pool:
        raise ValueError("公招资源缺少标签或干员列表。")
    if not all(isinstance(s, str) and s.strip() for pair in labels.items() for s in pair):
        raise ValueError("公招标签名称无效。")

    # Skipping a malformed operator could incorrectly raise the minimum rarity.
    seen, used = set(), set()
    for op in pool:
        if not isinstance(op, dict) or not all(isinstance(op.get(k), str) and op[k].strip() for k in ("id", "name")):
            raise ValueError("公招干员编号或名称无效。")
        level, tags = op.get("rarity"), op.get("tags")
        if op["id"] in seen or type(level) is not int or not 1 <= level <= 6:
            raise ValueError("公招干员编号重复或星级无效。")
        if not isinstance(tags, list) or not tags or not all(isinstance(t, str) and t in labels for t in tags):
            raise ValueError("公招干员的标签数据无效。")
        if (_TOP in tags and level != 6) or (_SENIOR in tags and level != 5):
            raise ValueError("公招资历标签与干员星级不符。")
        seen.add(op["id"])
        used.update(tags)

    # Some translations include unused gender tags. Only offer actual pool tags.
    return {key: label for key, label in labels.items() if key in used}, sorted(pool, key=lambda op: -op["rarity"])


def recruit_tags(source: Path, client: str) -> list[dict[str, str]]:
    """No cross-server fallback, and never take a newly observed word as trusted."""
    client = resource_client_type(client)
    if client not in _CLIENTS:
        return []
    try:
        labels, _ = _read_pool(source, client)
    except ValueError:
        return []
    return [{"value": key, "label": label} for key, label in labels.items()]


def _rank(row: dict[str, Any]) -> tuple:
    # AutoRecruitTask: special tags, minimum, maximum, average, then fewer tags.
    tags, opers = row["tags"], row["opers"]
    average = sum(op["level"] for op in opers) / len(opers)
    return (_TOP not in tags and _SENIOR not in tags, -row["level"], -opers[0]["level"], -average, len(tags))


def calculate_recruit(source_dir: Path, payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict) or payload.keys() - {"client_type", "tags", "nine_hours"}:
        raise ValueError("公招计算参数无效。")
    client = payload.get("client_type", "Official")
    if not isinstance(client, str) or not client or resource_client_type(client) not in _CLIENTS:
        raise ValueError("公招服务器无效。")
    client = resource_client_type(client)
    selected = payload.get("tags", [])
    if not isinstance(selected, list) or len(selected) > 5 or not all(isinstance(t, str) for t in selected):
        raise ValueError("公招最多可选择 5 个标签。")
    nine_hours = payload.get("nine_hours", True)
    if type(nine_hours) is not bool:
        raise ValueError("9 小时选项必须是布尔值。")

    labels, pool = _read_pool(source_dir, client)
    # Operator tags are canonical Chinese keys, even on non-CN servers.
    aliases = {}
    for key, label in labels.items():
        aliases[label] = key if label not in aliases else None
    selected = [tag if tag in labels else aliases.get(tag) for tag in selected]
    if None in selected or len(set(selected)) != len(selected):
        raise ValueError("所选公招标签重复或不在当前服务器的招募池中。")

    rows = []
    for size in range(1, min(len(selected), 3) + 1):
        for tags in combinations(selected, size):
            required = set(tags)
            # Top Operator must be in this subset, not merely one of the five offered tags.
            opers = [
                {"id": op["id"], "name": op["name"], "level": op["rarity"]}
                for op in pool
                if (not nine_hours or op["rarity"] >= 3)
                and (op["rarity"] != 6 or _TOP in required)
                and required.issubset(op["tags"])
            ]
            if opers:
                rows.append({"tags": list(tags), "level": opers[-1]["level"], "opers": opers})
    return {
        "client_type": client, "pool_size": len(pool), "nine_hours": nine_hours,
        "tags": [{"value": key, "label": label} for key, label in labels.items()],
        "selected": selected, "combinations": sorted(rows, key=_rank),
    }
