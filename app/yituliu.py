"""Read-only one-shot import. Never accept a custom upstream or follow a redirect."""
from __future__ import annotations

import http.client
import json
import re
from pathlib import Path

from .options import operator_options

MAX_RESPONSE = 2 * 1024 * 1024


class SyncError(ValueError):
    pass


def fetch(token: str) -> list:
    if not isinstance(token, str) or not re.fullmatch(r"[!-~]{1,1024}", token):
        raise SyncError("请填写有效的一图流 OpenAPI 令牌。")
    connection = http.client.HTTPSConnection("backend.yituliu.cn", timeout=12)
    try:
        connection.request("GET", "/open-api/operator/info", headers={
            "Authorization": token, "Accept": "application/json", "Accept-Encoding": "identity",
        })
        reply = connection.getresponse()
        if reply.status != 200:
            raise SyncError("一图流请求未成功，请核对网络和令牌。")
        raw = reply.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise SyncError("一图流返回数据过大，已停止同步。")
        result = json.loads(raw)
    except SyncError:
        raise
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        raise SyncError("一图流连接失败或返回数据异常，请稍后重试。") from None
    finally:
        connection.close()
    code = result.get("code") if isinstance(result, dict) else None
    if code == 20010:
        raise SyncError("令牌没有读取权限，请在一图流启用读取干员练度。")
    if code == 20027:
        raise SyncError("令牌无效或已过期。")
    if code != 200 or not isinstance(result.get("data"), list) or len(result["data"]) > 4096:
        raise SyncError("一图流返回数据异常，未更改原有练度。")
    return result["data"]


def _number(value, low, high):
    return value if type(value) is int and low <= value <= high else None


def _modules(equips) -> dict:
    # The API uses letter codes. Duplicate or absent types prove nothing.
    result = {}
    if isinstance(equips, list) and len(equips) <= 8:
        for row in equips:
            kind = row.get("type") if isinstance(row, dict) else None
            if kind in ("X", "Y", "A", "D", "B"):
                result[kind] = None if kind in result else _number(row.get("level"), 0, 3)
    return result


def _export_ids(row: dict, op: dict, token: str) -> None:
    """Only keep recognized game identifiers for optional desktop export."""
    match = re.fullmatch(r"char_[0-9]+_([A-Za-z0-9_]{1,48})", op["id"])
    if not match:
        return
    code = match.group(1)

    def identifier(item, pattern):
        value = item.get("id") if isinstance(item, dict) else None
        return value if isinstance(value, str) and token not in value and re.fullmatch(pattern, value) else None

    # A partial list would renumber skills during a round trip.
    if op["mastery"] and None not in op["mastery"]:
        ids = [identifier(s, rf"skchr_{code}_[1-3]|skcom_[a-z0-9_]{{1,48}}") for s in row["skills"]]
        if all(ids) and len(ids) == len(set(ids)):
            op["skill_ids"] = ids
    if op["modules"]:
        ids = {}
        for equip in row["equips"]:
            kind = equip.get("type") if isinstance(equip, dict) else None
            if isinstance(kind, str) and op["modules"].get(kind) is not None:
                ids[kind] = identifier(equip, rf"uniequip_[0-9]{{3}}_{code}")
        if ids and all(ids.values()) and len(ids) == len(set(ids.values())):
            op["module_ids"] = ids


def import_roster(token: str, source: Path, client: str) -> dict:
    rows = fetch(token)
    if not rows:
        raise SyncError("令牌可读取，但没有练度记录。请检查一图流是否已绑定账号并导入练度。")
    catalogue = {op["id"]: op for op in operator_options(source, client, include_ids=True)
                 if "id" in op and not op.get("is_virtual")}
    seen, operators = set(), []
    for row in rows:
        key = row.get("id") if isinstance(row, dict) else None
        if not isinstance(key, str) or not key or key in seen:
            raise SyncError("练度记录缺少干员编号或有重复，未更改原有练度。")
        seen.add(key)
        if key not in catalogue:
            continue
        # Only local resources provide operator identifiers and names. Keep missing
        # attributes unknown and never store upstream messages or free text.
        skills = row.get("skills")
        mastery = [_number(s.get("level"), 0, 3) if isinstance(s, dict) else None for s in skills] \
            if isinstance(skills, list) and len(skills) <= 3 else []
        op = dict(id=key, name=catalogue[key]["name"], elite=_number(row.get("evolvePhase"), 0, 2),
                  level=_number(row.get("level"), 1, 90), potential=_number(row.get("potentialRank"), 1, 6),
                  skill=_number(row.get("mainSkillLevel"), 1, 7), mastery=mastery,
                  modules=_modules(row.get("equips")))
        if op["elite"] is None or op["level"] is None:
            raise SyncError("干员精英阶段或等级无效，未更改原有练度。")
        _export_ids(row, op, token)
        operators.append(op)
    if not operators:
        raise SyncError("本地区服资源没有匹配的干员，请核对区服并更新资源。")
    return {"operators": operators, "skipped": len(rows) - len(operators)}
