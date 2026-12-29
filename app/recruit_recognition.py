"""Strict evidence for the two interactive tools used by recruitment review."""

from __future__ import annotations

from typing import Any


def _text(value: Any) -> bool:
    return isinstance(value, str) and 0 < len(value) <= 128 and value.strip() == value and value.isprintable()


def _tags(value: Any, limit: int = 5) -> bool:
    return (isinstance(value, list) and 0 < len(value) <= limit and all(map(_text, value))
            and len(value) == len(set(value)))


def _level(n: Any) -> bool:
    return type(n) is int and 1 <= n <= 6


def parse_recruit_combinations(details: Any) -> list[dict]:
    """Never hide a malformed candidate (which could raise the apparent floor)."""
    rows = details.get("result") if isinstance(details, dict) else None
    if not isinstance(rows, list) or len(rows) > 25:
        return []
    combinations = []
    for row in rows:
        if not isinstance(row, dict) or not _level(row.get("level")) or not _tags(row.get("tags"), 3):
            return []
        candidates = row.get("opers")
        if not isinstance(candidates, list) or not 1 <= len(candidates) <= 512:
            return []
        opers = []
        for op in candidates:
            if (not isinstance(op, dict) or not _level(op.get("level"))
                    or not _text(op.get("name")) or not _text(op.get("id"))):
                return []
            opers.append({k: op[k] for k in ("id", "name", "level")})
        levels = [op["level"] for op in opers]
        # The core prefers the 9h minimum without removing 1/2-star candidates.
        if row["level"] != min((level for level in levels if level >= 3), default=min(levels)):
            return []
        combinations.append({"tags": row["tags"].copy(), "level": row["level"], "opers": opers})
    return combinations


def _roster(d: dict) -> dict | None:
    if d.get("done") is not True:
        return None
    roster, owned = d.get("all_opers"), d.get("own_opers")

    def valid(row: Any) -> bool:
        return (isinstance(row, dict) and _text(row.get("id")) and _text(row.get("name"))
                and type(row.get("own")) is bool)

    for rows in (roster, owned):
        if (not isinstance(rows, list) or not 1 <= len(rows) <= 4096 or not all(map(valid, rows))
                or len({op["id"] for op in rows}) != len(rows)):
            return None
    # OperBoxRecognitionTask keys the scan by canonical name. all_opers may
    # mark several forms owned while own_opers describes just the scanned ID.
    catalogue = {op["id"]: op for op in roster}
    names = {op["name"] for op in owned}
    for op in owned:
        original = catalogue.get(op["id"])
        if not op["own"] or not original or not original["own"] or original["name"] != op["name"]:
            return None
    if any(op["own"] and op["name"] not in names for op in roster):
        return None

    def operator(op: dict) -> dict:
        item = {k: op[k] for k in ("id", "name", "own")}
        for key, low, high in (("rarity", 1, 6), ("potential", 1, 6), ("level", 1, 90), ("elite", 0, 2)):
            if key != "rarity" and not op["own"]:
                continue
            value = op.get(key)
            if type(value) is int and low <= value <= high:
                item[key] = value
        return item

    # Do not synthesize extra owned IDs or copy progression between forms.
    missing = [operator(op) for op in roster if not op["own"] and op["name"] not in names]
    return {"own": [operator(op) for op in owned], "not_own": missing}


class RecognitionResult:
    """One isolated native task. Publish only after both chain success and native idle."""

    def __init__(self, core_id: int, chain: str):
        self.core_id = core_id
        self.chain = chain
        self.key = "recruit" if chain == "Recruit" else "operbox"
        self.started = self.ended = False
        self.tags: list[str] = []
        self.special = ""
        self.result: dict | None = None

    def observe(self, message: int, outer: Any) -> None:
        if (self.ended or type(message) is not int or not isinstance(outer, dict) or type(outer.get("taskid")) is not int
                or outer["taskid"] != self.core_id or outer.get("taskchain") != self.chain):
            return
        if message == 10001 and not self.started:
            self.started = True
        elif message in (10000, 10001, 10002, 10004):
            self.ended = True
            if message != 10002:
                self.result = None
        elif self.started and message == 20003:
            what = outer.get("what")
            d = outer.get("details")
            d = d if isinstance(d, dict) else {}
            if self.chain == "OperBox":
                if what == "OperBoxInfo":
                    self.result = _roster(d)
            elif what == "RecruitTagsDetected":
                self.tags = d["tags"].copy() if _tags(d.get("tags")) else []
                self.special = ""
                self.result = None
            elif what == "RecruitSpecialTag" and d.get("tag") in self.tags:
                self.special = d["tag"]
            elif what == "RecruitResult":
                self.result = None
                rows = parse_recruit_combinations(d)
                if (rows and self.tags and d.get("tags") == self.tags and _level(d.get("level"))
                        and d["level"] == rows[0]["level"] and all(set(r["tags"]) <= set(self.tags) for r in rows)):
                    self.result = {"tags": self.tags, "level": d["level"],
                                   "special": self.special, "result": rows}

    def finish(self, completed: bool) -> dict | None:
        return self.result if self.ended and completed else None
