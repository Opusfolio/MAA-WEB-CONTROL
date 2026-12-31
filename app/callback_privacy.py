"""Decode MaaCore callbacks before they can reach the event loop or web logs."""
from __future__ import annotations

import json
import re
from typing import Any

from .callback_safety import resource_fault


def _normalized(key: str) -> str:
    return key.casefold().replace("_", "").replace("-", "").replace(" ", "")


def _private_field(key: str) -> bool:
    name = _normalized(key)
    return "account" in name or name in {"loginname", "username", "uid", "userid", "email", "phone"}


def login_callback(data: dict) -> bool:
    if data.get("taskchain") == "StartUp":
        return True
    for field in ("what", "event", "type", "subtask", "taskchain"):
        value = data.get(field)
        if isinstance(value, str):
            name = _normalized(value)
            if "accountswitch" in name or "switchaccount" in name:
                return True
    return False


def offline_stop(message: int, data: dict) -> bool:
    """An authentication dialog may be visible outside the StartUp chain."""
    if message != 20001 or data.get('subtask') != 'ProcessTask':
        return False
    detail = data.get('details')
    task = detail.get('task') if isinstance(detail, dict) else None
    return isinstance(task, str) and task.rsplit('@', 1)[-1] == 'OfflineConfirm' and detail.get('action') == 'Stop'


_LOGIN_EVENTS = frozenset({"UnknownTask", "AccountSwitch", "SwitchAccount", "switch-account", "account_switch", "switch_account",
                            "SanityBeforeStage", "Disconnect", "ResolutionChanged"})
_LOGIN_SUBTASKS = frozenset({"ProcessTask", "StartGameTask", "AccountSwitchTask", "StartUpTask",
                              "class asst::AccountSwitchTask", "asst::AccountSwitchTask"})


def _login_receipt(data: dict) -> dict:
    # AccountSwitch carries OCR text, not necessarily the configured fragment.
    # Do not echo arbitrary login payloads, even under new or unexpected keys.
    receipt: dict[str, Any] = {}
    if data.get("taskchain") == "StartUp":
        receipt["taskchain"] = "StartUp"
    if isinstance(data.get("subtask"), str) and data["subtask"] in _LOGIN_SUBTASKS:
        receipt["subtask"] = data["subtask"]
    # Match the adapter's dispatch precedence without exposing additional text
    # carried in a non-routing field alongside the real event name.
    for key in ("what", "type", "event"):
        if isinstance(data.get(key), str) and data[key]:
            if data[key] in _LOGIN_EVENTS:
                receipt[key] = data[key]
            break
    if "taskid" in data:
        # An invalid ID must remain invalid, not become a missing (optional) ID.
        receipt["taskid"] = data["taskid"] if type(data["taskid"]) is int else None
    done = data.get("finished_tasks")
    if isinstance(done, list) and all(type(i) is int for i in done):
        receipt["finished_tasks"] = list(done)
    if "details" in data:
        inner = data["details"] if isinstance(data["details"], dict) else {}
        safe = {k: inner[k] for k in ("current_sanity", "max_sanity") if type(inner.get(k)) is int}
        # CallbackBarrier treats these failures as fatal even without a drain.
        if inner.get("error") in ("OutOfMemory", "GpuDeviceRemoved"):
            safe["error"] = inner["error"]
        receipt["details"] = safe
    return receipt


def _public(value: Any) -> Any:
    if isinstance(value, dict):
        if login_callback(value):
            return _login_receipt(value)
        return {k: _public(v) for k, v in value.items() if isinstance(k, str) and not _private_field(k)}
    if isinstance(value, list):
        return [_public(item) for item in value]
    return value


def public_resource_fault(data: dict) -> dict:
    """Omit paths, OCR, raw parameters and login task names from public diagnostics."""
    field = resource_fault(data)
    if not field:
        return data
    labels = []
    inner = data.get("details")
    names = inner.get(field) if isinstance(inner, dict) else None
    if isinstance(names, list) and not login_callback(data):
        for name in names[:32]:
            if isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_@#-]{1,80}", name) and name not in labels:
                labels.append(name)
                if len(labels) == 8:
                    break
    clean = {key: data[key] for key in ("what", "subtask", "taskchain") if isinstance(data.get(key), str)}
    if "taskid" in data:
        clean["taskid"] = data["taskid"] if type(data["taskid"]) is int else None
    return {**clean, "details": {field: labels}}


def decode_callback_details(raw: Any) -> dict:
    """Never use the raw string as a fallback: it may contain a partial login."""
    try:
        data = raw if isinstance(raw, dict) else json.loads(raw)
        return _public(data) if isinstance(data, dict) else {}
    except (ValueError, TypeError, RecursionError):
        return {}
