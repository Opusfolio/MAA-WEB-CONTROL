from __future__ import annotations

import io
import json
import re
import time
from collections import deque
from copy import deepcopy
from pathlib import Path
from typing import Any
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from .version import WEB_VERSION


SECRET_KEYS = re.compile(r"token|passw(?:or)?d|secret|authorization|api.?key|webhook|credential|cookie|private.?key|jwt|account(?:_name)?|session.?id", re.I)
JWT = re.compile(r"\beyJ[\w-]+\.[\w-]+\.[\w-]*")
BEARER = re.compile(r"\bBearer\s+[^\s,;]+", re.I)
COOKIE_LINE = re.compile(r'''(\b(?:set-)?cookie["']?[ \t]*[:=])[^\r\n]*''', re.I)
SECRET_ASSIGNMENT = re.compile(
    rf"""((?:{SECRET_KEYS.pattern})["']?\s*[=:]\s*)("[^"]*"|'[^']*'|[^\r\n,;]+)""", re.I,
)
URL = re.compile(r"(?:https?|wss?)://[^\s<>\"']+", re.I)


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: "[REDACTED]" if SECRET_KEYS.search(str(key)) or key in ("raw", "detail", "details", "tooltip", "queue_label")
                else redact(item) for key, item in value.items()}
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, str):
        value = COOKIE_LINE.sub(r"\1 [REDACTED]", value)
        text = URL.sub("[URL REDACTED]", BEARER.sub("[REDACTED]", JWT.sub("[REDACTED]", value)))
        return SECRET_ASSIGNMENT.sub(r"\1[REDACTED]", text)
    return value


_LEVELS = ("debug", "info", "warning", "error", "other")
_GROUPS = {
    "core": ("maa.callback", "maa.sub_task.start", "maa.sub_task.completed", "maa.sub_task.error",
             "maa.tools.recognition", "maa.tools.depot", "maa.tools.exhibition"),
    "queue": ("runner.appending", "task.appended", "maa.task_chain.start", "maa.task_chain.completed",
              "maa.task_chain.error", "maa.task_chain.stopped", "maa.task_chain.extra"),
    "connection": ("runner.connecting", "runner.startup_retry.attempt", "runner.startup_retry.exhausted",
                   "runner.startup_retry.recovery", "runner.startup_retry.command_error", "runner.startup_retry.waiting"),
    "runner": ("runner.running", "runner.stopped", "runner.stopping", "runner.stop_failed", "runner.timeout",
               "runner.completed", "runner.completed_with_errors", "runner.failed", "runner.review",
               "runner.review.cleared", "runner.post_action.error", "runner.post_action.skipped"),
    "scheduler": ("scheduler.started", "scheduler.stopped", "scheduler.error", "scheduler.fire", "scheduler.binding.updated",
                  "scheduler.config.updated", "scheduler.emulator.ready"),
    "ledger": ("ledger.error", "history.error"),
    "notification": ("runner.notification.error", "notification.sent", "notification.failed", "notification.skipped",
                     "notification.pattern_timeout"),
    "update": ("update.error", "update.core.failed", "update.core.started", "update.core.updated",
               "update.core.restart_failed", "update.resource.updated", "update.resource.failed"),
    "remote": ("remote.error", "remote.config_error", "remote.report_failed", "remote.stop_failed",
               "remote.command.start", "remote.command.completed", "remote.command.failed"),
    "other": (),
}
_EVENT_GROUP = {kind: group for group, kinds in _GROUPS.items() for kind in kinds}


def build_support_preview(cards: list | int, events: list[dict[str, Any]]) -> dict[str, Any]:
    """Classify events without examining message, detail, timestamps or card data."""
    levels = dict.fromkeys(_LEVELS, 0)
    categories = dict.fromkeys(_GROUPS, 0)
    errors = categories.copy()
    attention = set()
    for event in events:
        if not isinstance(event, dict):
            event = {}
        level, kind = event.get("level"), event.get("type")
        level = level if type(level) is str and level in levels else "other"
        group = _EVENT_GROUP.get(kind, "other") if type(kind) is str else "other"
        levels[level] += 1
        categories[group] += 1
        if level == "error":
            errors[group] += 1
        if level in ("error", "warning"):
            attention.add(group)
    return {
        "schema": 1, "web_version": WEB_VERSION, "cards": cards if type(cards) is int else len(cards), "events": len(events),
        "levels": levels, "categories": categories, "errors": errors,
        "advice": [f"check_{group}" for group in _GROUPS if group in attention],
    }


def build_support_archive(preview: dict[str, Any]) -> bytes:
    """Package a server-generated snapshot, without sampling events again."""
    invalid = "诊断预览格式无效"
    if type(preview) is not dict:
        raise ValueError(invalid)
    report = preview.copy()
    template = build_support_preview([], [])
    if (report.keys() != template.keys() or type(report["schema"]) is not int or report["schema"] != 1
            or type(report["web_version"]) is not str or report["web_version"] != WEB_VERSION
            or type(report["advice"]) is not list):
        raise ValueError(invalid)
    counts = [report["cards"], report["events"]]
    for field in ("levels", "categories", "errors"):
        if type(report[field]) is not dict:
            raise ValueError(invalid)
        report[field] = report[field].copy()
        if report[field].keys() != template[field].keys():
            raise ValueError(invalid)
        counts.extend(report[field].values())
    advice = report["advice"] = report["advice"].copy()
    if (not all(type(n) is int and 0 <= n < 2**53 for n in counts)
            or report["events"] > 300
            or sum(report["levels"].values()) != report["events"]
            or sum(report["categories"].values()) != report["events"]
            or sum(report["errors"].values()) != report["levels"]["error"]
            or any(report["errors"][key] > report["categories"][key] for key in _GROUPS)
            or advice != [f"check_{key}" for key in _GROUPS if f"check_{key}" in advice]):
        raise ValueError(invalid)
    affected = {key for key in _GROUPS if f"check_{key}" in advice}
    errors = {key for key in _GROUPS if report["errors"][key]}
    if (not errors <= affected or len(affected - errors) > report["levels"]["warning"]
            or any(not report["categories"][key] for key in affected)
            or sum(report["categories"][key] - report["errors"][key] for key in affected) < report["levels"]["warning"]):
        raise ValueError(invalid)
    output = io.BytesIO()
    with ZipFile(output, "w") as archive:
        archive.writestr(ZipInfo("support.json"), json.dumps(report, indent=2), compress_type=ZIP_DEFLATED)
    return output.getvalue()


class SupportPreviews:
    """Keep only short-lived, fixed-schema summaries; never accept client-supplied ZIP content."""
    def __init__(self, *, now=time.monotonic):
        self._now = now
        self._recent = deque(maxlen=32)

    def issue(self, card_count: int, events: list[dict[str, Any]]) -> dict:
        preview = build_support_preview(card_count, events)
        key = uuid4().hex
        self._recent.append((key, self._now() + 300, preview))
        return {"preview_id": key, "preview": deepcopy(preview)}

    def download(self, key: str) -> bytes | None:
        now = self._now()
        for issued, expiry, preview in reversed(self._recent):
            if issued == key and expiry > now:
                return build_support_archive(preview)
        return None


def build_log_archive(cards: list[dict[str, Any]], events: list[dict[str, Any]], core_dir: Path | None) -> bytes:
    """Legacy detailed export. Free text still requires manual privacy review."""
    output = io.BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("web-logs.json", json.dumps(redact({"version": WEB_VERSION, "cards": cards, "events": events}), ensure_ascii=False, indent=2))
        archive.writestr("README.txt", "本包是详细网页日志，不含核心原始日志、配置文件或截图。已过滤回调详情并尝试遮盖常见凭据和 URL。自由文本仍可能包含设备、路径、账号或其他隐私，请逐项核查，勿直接公开。\n")
    return output.getvalue()
