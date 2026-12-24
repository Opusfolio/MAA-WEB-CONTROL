"""Bounded daily Recruit evidence. A click is not a hire or a permit charge."""
from __future__ import annotations

import re
from collections import deque
from datetime import datetime
from typing import Any
from uuid import uuid4


MAX_RECEIPTS = 30
MAX_EVENTS = 40
_END = {10000: "failed", 10002: "completed", 10004: "stopped"}
_ROLL_END = {"confirm", "reserved", "permit_unknown", "no_permit", "refreshed", "error"}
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


def _event(kind: str, d: dict, *, native: bool = False) -> dict | None:
    """Use the same projection for incoming events and untrusted ledger files."""
    tags = d.get("tags")
    if kind in ("confirm", "permit_unknown", "error"):
        return {"kind": kind}
    if (kind == "detected" and _tags(tags, 1 if native else 0, 5)) or (kind == "selected" and _tags(tags, 0, 3)):
        return {"kind": kind, "tags": tags.copy()}
    if kind in ("special", "preserved") and (_tags([d.get("tag")], 1, 1) or not native and d.get("tag") == ""):
        return {"kind": kind, "tag": d["tag"]}
    if kind == "no_permit" and type(d.get("continue")) is bool:
        return {"kind": kind, "continue": d["continue"]}
    if kind == "reserved" and type(d.get("current")) is int and 0 <= d["current"] <= 99999:
        return {"kind": kind, "current": d["current"]}
    if (kind == "refreshed" and type(d.get("count")) is int and type(d.get("refresh_limit")) is int
            and 1 <= d["refresh_limit"] <= 999 and 1 <= d["count"] <= d["refresh_limit"] + 1):
        # Core checks > limit *before* incrementing. count is not a delta.
        return {"kind": kind, "count": d["count"], "refresh_limit": d["refresh_limit"]}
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
    return result


class RecruitReceipts:
    """Mirror append order only for Recruit; never release another task's ledger gates."""

    def __init__(self) -> None:
        self._bound: set[int] = set()
        self.reset_batch()

    def reset_batch(self) -> None:
        self._queue: deque[int] = deque()
        self._allowed: set[str] = set()
        self._invalid = self._dispatched = self._started = self.stopping = False
        self._current: dict | None = None
        self._seen: set[str] = set()
        self._detected: list[str] = []

    def bind(self, core_id: int, enabled: bool) -> None:
        if self._dispatched:
            self.reset_batch()
        if type(core_id) is not int or not 0 < core_id <= 2_147_483_647 or core_id in self._bound:
            self._invalid = True
            return
        self._bound.add(core_id)
        if enabled:
            self._queue.append(core_id)

    def dispatch(self, tags: set[str] | None) -> None:
        if self._dispatched:
            return
        if self._invalid:
            self._queue.clear()
        self._allowed = set(tags) if isinstance(tags, (set, frozenset)) and len(tags) <= 256 else set()
        self._dispatched = True

    def admit(self, core_id: int, message: int, chain_matches: bool) -> bool:
        if (not self._dispatched or not self._queue or self._queue[0] != core_id or not chain_matches
                or type(message) is not int or self.stopping and message != 10004):
            return False
        if message == 10001:
            if self._started:
                return False
            self._started = True
        if not self._started:
            return False
        if message in _END:
            self._started = False
            self._queue.popleft()
            if message == 10004:
                self._queue.clear()
        return True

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
            if message == 20001 and outer.get("subtask") == "ProcessTask" and detail.get("task") == "RecruitConfirm":
                self._add("confirm", detail)
            elif message == 20000 and what == "RecruitError":
                self._add("error", detail)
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
        if len(self._current["events"]) < MAX_EVENTS:
            self._current["events"].append(event)
        else:
            self._current["truncated"] = True
