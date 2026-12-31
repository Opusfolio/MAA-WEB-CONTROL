"""Private MaaCore ReportRequest transport. Only the result label may enter the Web log."""
from __future__ import annotations

import http.client
import json
import re
from dataclasses import dataclass
from typing import Any

from .reporting import REPORT_TARGETS


_PENGUIN = "ReportToPenguinStats"
_PENGUIN_ADDR = ("penguin-stats.io", "/PenguinStats/api/v2/report")
_YITU = "ReportToYituliu"
_TARGETS = {
    ("Fight", _PENGUIN): _PENGUIN_ADDR,
    ("Recruit", _PENGUIN): _PENGUIN_ADDR,
    ("Fight", _YITU): ("backend.yituliu.cn", "/maa/upload/stageDrop"),
    ("Recruit", _YITU): ("backend.yituliu.cn", "/maa/upload/recruit"),
}
_SOURCE = "MaaAssistantArknights"
_LIMIT = 512 * 1024


@dataclass(frozen=True, repr=False)
class ReportOptions:
    chain: str
    server: str
    penguin: str | None
    yituliu: str | None

    @classmethod
    def from_task(cls, chain: str, params: dict, client: str) -> ReportOptions | None:
        if chain not in ("Fight", "Recruit"):
            return None
        penguin = params.get("report_to_penguin") is True and client != "txwy"
        yitu = params.get("report_to_yituliu") is True
        if not penguin and not yitu:
            return None
        return cls(chain, params.get("server", "CN"),
                   params.get("penguin_id", "") if penguin else None,
                   params.get("yituliu_id", "") if yitu else None)


def _text(value: Any, size: int = 100) -> bool:
    return isinstance(value, str) and 0 < len(value) <= size and value.isprintable()


def _number(value: Any, high: int) -> bool:
    return type(value) is int and 1 <= value <= high


def _tags(values: Any) -> bool:
    return isinstance(values, list) and 1 <= len(values) <= 5 and all(_text(tag, 40) for tag in values)


def _recruit(body: dict) -> bool:
    if not _tags(body.get("tags")) or not _number(body.get("level"), 6):
        return False
    results = body.get("result")
    if not isinstance(results, list) or not 1 <= len(results) <= 32:
        return False
    for combo in results:
        if (not isinstance(combo, dict) or set(combo) != {"tags", "opers", "level"}
                or not _tags(combo["tags"]) or not _number(combo["level"], 6)
                or not isinstance(combo["opers"], list) or not 1 <= len(combo["opers"]) <= 512):
            return False
        for oper in combo["opers"]:
            if (not isinstance(oper, dict) or set(oper) != {"id", "name", "level"}
                    or not _text(oper["id"]) or not _text(oper["name"]) or not _number(oper["level"], 6)):
                return False
    return True


def _drops(body: dict, chain: str) -> bool:
    stage, drops = body.get("stageId"), body.get("drops")
    if (not _text(stage) or (stage == "recruit") != (chain == "Recruit")
            or not isinstance(drops, list) or len(drops) > 256):
        return False
    if "times" in body and (chain != "Fight" or type(body["times"]) is not int or not 0 <= body["times"] <= 6):
        return False
    return bool(drops) and all(
        isinstance(item, dict) and set(item) == {"dropType", "itemId", "quantity"}
        and item["dropType"] in ("NORMAL_DROP", "EXTRA_DROP", "SPECIAL_DROP", "FURNITURE")
        and _text(item["itemId"]) and _number(item["quantity"], 2_147_483_647) for item in drops
    )


@dataclass(frozen=True, repr=False)
class Report:
    service: str
    host: str
    path: str
    headers: dict[str, str]
    content: bytes


def prepare_report(data: dict, task_id: int, options: ReportOptions) -> Report | None:
    """Match the active task before interpreting the private payload. Do not forward arbitrary headers."""
    name = data.get("subtask")
    if not isinstance(name, str) or (options.chain, name) not in _TARGETS:
        return None
    host, path = _TARGETS[options.chain, name]
    identity = options.penguin if name == _PENGUIN else options.yituliu
    if (identity is None or (identity != "" and not _text(identity, 128))
            or data.get("url") != f"https://{host}{path}"
            or data.get("taskchain", options.chain) != options.chain
            or type(data.get("taskid", task_id)) is not int or data.get("taskid", task_id) != task_id):
        return None
    raw = data.get("body")
    if not isinstance(raw, str) or len(raw) > _LIMIT:
        return None
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    if (not isinstance(body, dict) or body.get("server") != options.server
            or options.server not in ("CN", "US", "JP", "KR") or body.get("source") != _SOURCE
            or not isinstance(body.get("version"), str)
            or not re.fullmatch(r"[a-zA-Z0-9_.+# -]{1,96}", body["version"])):
        return None
    base = {"server", "source", "version"}
    if options.chain == "Recruit" and name == _YITU:
        if body.keys() - base != {"tags", "level", "result", "uuid"} or not _recruit(body):
            return None
        body["uuid"] = identity
    elif body.keys() - base - {"stageId", "drops", "times"} or not _drops(body, options.chain):
        return None
    headers = {"Content-Type": "application/json; charset=utf-8"}
    if name == _PENGUIN:
        incoming = data.get("headers")
        key = incoming.get("X-Penguin-Idempotency-Key") if isinstance(incoming, dict) else None
        if not isinstance(key, str) or not re.fullmatch(r"MAA[a-f0-9]{1,64}", key):
            return None
        headers["X-Penguin-Idempotency-Key"] = key
        if identity:
            if not re.fullmatch(r"[0-9]{1,128}", identity):
                return None
            headers["Authorization"] = "PenguinID " + identity
    if name == _PENGUIN or options.chain == "Fight":
        version = body["version"].removeprefix("v").replace(" ", "")
        headers["User-Agent"] = f"{_SOURCE}/{version}"
    content = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(content) > _LIMIT:
        return None
    return Report(REPORT_TARGETS[name], host, path, headers, content)


def deliver(report: Report) -> bool:
    """No redirects or response bodies. Only Penguin's keyed POST can use its backup domain."""
    hosts = (report.host, "penguin-stats.cn") if report.host == _PENGUIN_ADDR[0] else (report.host,)
    for host in hosts:
        connection = http.client.HTTPSConnection(host, timeout=6)
        try:
            connection.request("POST", report.path, body=report.content, headers=report.headers)
            with connection.getresponse() as response:
                if response.status < 500:
                    return response.status == 200
        except (OSError, http.client.HTTPException):
            pass
        finally:
            connection.close()
    return False
