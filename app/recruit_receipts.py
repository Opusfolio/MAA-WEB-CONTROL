"""Bounded daily Recruit evidence. A click is not a hire or a permit charge."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any
from uuid import uuid4


MAX_RECEIPTS = 30
MAX_EVENTS = 40
_END = {10000: "failed", 10002: "completed", 10004: "stopped"}
_ROLL_END = {"confirm", "reserved", "permit_unknown", "no_permit", "refreshed", "error"}
_ERRORS = {"recognition error": "recognition", "refresh count reached the limit": "refresh_limit"}
_EXTRA = {
    "RecruitTagsDetected": "detected", "RecruitTagsSelected": "selected", "RecruitResult": "result",
    "RecruitSpecialTag": "special", "RecruitRobotTag": "special", "RecruitPreservedTag": "preserved",
    "RecruitNoPermit": "no_permit", "RecruitPermitReserved": "reserved",
    "RecruitPermitCountRecognitionFailed": "permit_unknown", "RecruitTagsRefreshed": "refreshed",
}


def daily_recruit(task_id: str, params: dict) -> bool:
    # AutoRecruitTask::is_calc_only_task checks for -1 anywhere, not times == 0.
    levels = params.get("confirm", [])
    return (task_id != "tool-recruit_calc" and params.get("enable", True) is True
            and isinstance(levels, list) and len(levels) <= 6
            and all(type(n) is int and 1 <= n <= 6 for n in levels))


def _tags(value: Any, low: int, high: int) -> bool:
    return (isinstance(value, list) and low <= len(value) <= high
            and all(isinstance(t, str) and 0 < len(t) <= 32 and t.strip() == t
                    and t.replace(" ", "").replace("-", "").removesuffix("+").isalpha() for t in value)
            and len(set(value)) == len(value))


def _level(n: Any) -> bool:
    return type(n) is int and 1 <= n <= 6


def _limit(value: Any) -> bool:
    return type(value) is int and 1 <= value <= 999


def public_recruit_error(data: dict) -> dict:
    if data.get("taskchain") != "Recruit" or data.get("what") != "RecruitError":
        return data
    result: dict[str, Any] = {"taskchain": "Recruit", "what": "RecruitError", "details": {}}
    if data.get("subtask") == "AutoRecruitTask":
        result["subtask"] = "AutoRecruitTask"
    if "taskid" in data:
        result["taskid"] = data["taskid"] if type(data["taskid"]) is int else None
    why, inner = data.get("why"), data.get("details")
    if isinstance(why, str) and why in _ERRORS:
        result["why"] = why
        if _ERRORS[why] == "refresh_limit" and isinstance(inner, dict) and _limit(inner.get("refresh_limit")):
            result["details"]["refresh_limit"] = inner["refresh_limit"]
    return result


def recruit_error_message(data: dict) -> str:
    if data.get("taskchain") != "Recruit" or data.get("what") != "RecruitError":
        return ""
    if data.get("why") == "recognition error":
        return "自动公招识别失败，请检查招募画面、标签和截图。"
    if data.get("why") == "refresh count reached the limit":
        limit = public_recruit_error(data)["details"].get("refresh_limit")
        return "公招标签刷新已达到上限" + (f"（核心上限 {limit}）" if limit else "") + "。"
    return "自动公招子任务报错，请核对招募画面。"


def refresh_prompt(outer: dict, detail: dict) -> bool:
    return (outer.get("taskchain") == "Recruit" and outer.get("subtask") == "ProcessTask"
            and detail.get("task") == "RecruitRefreshConfirm" and detail.get("action") == "ClickSelf")


def refresh_message(data: dict) -> str:
    # AutoRecruitTask increments the counter even when refresh() returned false.
    if event := _event("refreshed", data, native=True):
        limit = f"（核心上限 {event['refresh_limit']}）" if "refresh_limit" in event else ""
        return f"核心报告尝试刷新公招标签 {event['count']} 次{limit}，请以重新识别结果为准。"
    return "收到公招标签刷新回执，次数待核对。"


def _event(kind: str, d: dict, *, native: bool = False) -> dict | None:
    """Use the same projection for incoming events and untrusted ledger files."""
    tags = d.get("tags")
    if kind == "error":
        event: dict[str, Any] = {"kind": "error"}
        reason = _ERRORS.get(d["why"]) if native and isinstance(d.get("why"), str) else None
        if not native and d.get("reason") in _ERRORS.values():
            reason = d["reason"]
        if reason:
            event["reason"] = reason
            if reason == "refresh_limit" and _limit(d.get("refresh_limit")):
                event["refresh_limit"] = d["refresh_limit"]
        return event
    if kind in ("confirm", "permit_unknown", "refresh_request"):
        return {"kind": kind}
    if (kind == "detected" and _tags(tags, 1 if native else 0, 5)) or (kind == "selected" and _tags(tags, 0, 3)):
        return {"kind": kind, "tags": tags.copy()}
    if kind in ("special", "preserved") and (_tags([d.get("tag")], 1, 1) or not native and d.get("tag") == ""):
        return {"kind": kind, "tag": d["tag"]}
    if kind == "no_permit" and type(d.get("continue")) is bool:
        return {"kind": kind, "continue": d["continue"]}
    if kind == "reserved" and type(d.get("current")) is int and 0 <= d["current"] <= 99999:
        return {"kind": kind, "current": d["current"]}
    if kind == "refreshed" and type(d.get("count")) is int:
        # Core checks > limit *before* incrementing. count is not a delta.
        if "refresh_limit" not in d and _limit(d["count"]):
            event = {"kind": kind, "count": d["count"]}
        elif _limit(d.get("refresh_limit")) and 1 <= d["count"] <= d["refresh_limit"] + 1:
            event = {"kind": kind, "count": d["count"], "refresh_limit": d["refresh_limit"]}
        else:
            return None
        if not native and d.get("requested") is True:
            event["requested"] = True
        return event
    if kind == "result" and _level(d.get("level")) and _tags(tags, 0, 5):
        options = d.get("result" if native else "combinations")
        combos = []
        if isinstance(options, list):
            for option in options[:3]:
                if (isinstance(option, dict) and _level(option.get("level")) and _tags(option.get("tags"), 1, 3)
                        and set(option["tags"]).issubset(tags)):
                    combos.append({"level": option["level"], "tags": option["tags"].copy()})
        return {"kind": kind, "tags": tags.copy(), "level": d["level"], "combinations": combos}
    return None


def _timestamp(value: Any) -> bool:
    try:
        return isinstance(value, str) and len(value) <= 40 and datetime.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def read_receipts(value: Any) -> list[dict]:
    result = []
    seen = set()
    if not isinstance(value, list):
        return result
    for row in value[:MAX_RECEIPTS]:
        if (not isinstance(row, dict) or not isinstance(row.get("id"), str) or not re.fullmatch("[a-f0-9]{32}", row["id"])
                or row["id"] in seen or row.get("status") not in _END.values() or type(row.get("truncated")) is not bool
                or not _timestamp(row.get("started_at")) or not _timestamp(row.get("ended_at"))
                or not isinstance(row.get("events"), list) or len(row["events"]) > MAX_EVENTS):
            continue
        seen.add(row["id"])
        events = [event for d in row["events"] if isinstance(d, dict) and (event := _event(d.get("kind"), d))]
        result.append(dict(id=row["id"], status=row["status"], started_at=row["started_at"], ended_at=row["ended_at"],
                           truncated=row["truncated"], events=events))
        if isinstance(row.get('run_id'), str) and re.fullmatch(r'[0-9a-f]{32}', row['run_id']):
            result[-1]['run_id'] = row['run_id']
    return result


class RecruitReceipts:
    """Collect only admitted events, using the current batch's local resource vocabulary."""

    def __init__(self, tags: set[str] | None = None) -> None:
        self._allowed = set(tags) if isinstance(tags, (set, frozenset)) and len(tags) <= 256 else set()
        self._current: dict | None = None
        self._seen: set[str] = set()
        self._detected: list[str] = []

    def pending_counts_source(self) -> dict | None:
        if self._current is None:
            return None
        return {'events': [{'kind': e['kind']} for e in self._current['events']],
                'truncated': self._current['truncated']}

    def record(self, message: int, outer: dict, detail: dict, now: datetime, state: dict) -> bool:
        if message == 10001:
            self._current = dict(id=uuid4().hex, started_at=now.isoformat(), events=[], truncated=False)
            self._seen.clear()
            self._detected = []
        elif self._current is not None:
            if message in _END:
                self._current.update(status=_END[message], ended_at=now.isoformat())
                rows = state.setdefault("recruit_receipts", [])
                rows.insert(0, self._current)
                del rows[MAX_RECEIPTS:]
                self._current = None
                return True
            what = outer.get("what")
            if message == 20001 and refresh_prompt(outer, detail):
                self._add("refresh_request", detail)
            elif message == 20001 and outer.get("subtask") == "ProcessTask" and detail.get("task") == "RecruitConfirm":
                self._add("confirm", detail)
            elif message == 20000 and what == "RecruitError":
                self._add("error", {"why": outer.get("why"), "refresh_limit": detail.get("refresh_limit")})
            elif message == 20003 and isinstance(what, str) and what in _EXTRA:
                self._add(_EXTRA[what], detail)
        return False

    def _add(self, kind: str, detail: dict) -> None:
        if kind == "result" and "tags" not in detail:
            detail = {"tags": self._detected, "level": detail.get("level"), "result": detail.get("result")}
        event = _event(kind, detail, native=True)
        if event is None or self._current is None:
            return
        # Never show a partial combination that could imply a different rarity.
        if "tag" in event and event["tag"] not in self._allowed:
            event["tag"] = ""
        if "tags" in event and not self._allowed.issuperset(event["tags"]):
            event["tags"] = []
            if kind == "result":
                event["combinations"] = []
        # No slot ID in these callbacks. Preserve separate rolls but count a
        # repeated notification or confirmation only once per detection.
        if kind == "detected":
            if self._detected == event["tags"] and self._seen == {"detected"}:
                return
            self._detected = event["tags"]
            self._seen.clear()
        if kind in self._seen or not self._seen.isdisjoint(_ROLL_END):
            return
        if self._detected and ((kind in ("special", "preserved") and event["tag"] not in self._detected)
                               or (kind == "selected" and not set(event["tags"]).issubset(self._detected))
                               or (kind == "result" and set(event["tags"]) != set(self._detected))):
            return
        self._seen.add(kind)
        # One roll, one slot in the bounded history. A stop or error before
        # the count arrives leaves the prompt visible without counting a refresh.
        events = self._current["events"]
        if (kind == "refreshed" and "refresh_request" in self._seen and events
                and events[-1]["kind"] == "refresh_request" and not self._current["truncated"]):
            events[-1] = {**event, "requested": True}
            return
        if len(self._current["events"]) < MAX_EVENTS:
            self._current["events"].append(event)
        else:
            self._current["truncated"] = True
