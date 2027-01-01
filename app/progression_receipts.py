"""Match one OperProgress chain to its submitted targets, without using historical maxima."""
from __future__ import annotations

import re
from collections import Counter
from copy import deepcopy

from .progression import compile_progression, progress_action


def read_growth_runs(rows: list) -> list[dict]:
    result = []
    for row in rows[-100:] if isinstance(rows, list) else ():
        if not isinstance(row, dict) or not isinstance(row.get("run_id"), str) or not re.fullmatch(
            "[0-9a-f]{32}", row["run_id"]
        ):
            continue
        entry = {"run_id": row["run_id"], "verified": False}
        counts = {key: row.get(key) for key in ("total", "reached", "training")}
        if (row.get("verified") is True and all(type(n) is int and n >= 0 for n in counts.values())
                and counts["total"] and counts["reached"] + counts["training"] <= counts["total"]):
            entry.update(verified=True, **counts)
        result.append(entry)
    return result


def _levels(plan: dict) -> dict[str, int]:
    goals = {key: plan[key] for key in ("elite", "skill_level") if key in plan}
    for i, n in enumerate(plan.get("skill_mastery", [])):
        if n:
            goals[str(i)] = n
    return goals


class ProgressionReceipt:
    """A successful training start is included in Core's finished list, but is not a level."""

    def __init__(self, plans: list[dict]) -> None:
        self.plans = deepcopy(plans)
        self.counts: Counter[str] = Counter()
        self.roles: dict[int, str] = {}
        self.reported: dict[tuple[int, str], int] = {}
        self.training: set[tuple[int, str]] = set()
        self.valid = True
        self.verified = False

    def _index(self, action: dict) -> int | None:
        for i, plan in enumerate(self.plans):
            if plan["name"] == action.get("name") and plan.get("role", action.get("role")) == action.get("role"):
                if self.roles.setdefault(i, action["role"]) == action["role"]:
                    return i
        return None

    def observe(self, what: str, detail: dict) -> None:
        if not self.valid or what not in ("OperProgressSummary", "OperProgressDetail"):
            return
        if self.verified or not isinstance(detail, dict):
            self.valid = False
            return
        if what == "OperProgressSummary":
            self.verified = self._matches(detail)
            self.valid = self.verified
            return
        action = progress_action(detail, self.plans)
        if not action or (index := self._index(action)) is None:
            self.valid = False
            return
        self.counts[action["result"].lower()] += 1
        if action["result"] != "Success":
            return
        if not action["result_detail"] or len(detail.keys() & {"elite", "skill_level", "skill_mastery"}) != 1:
            self.valid = False
            return
        training = action.get("training_mastery")
        levels = _levels({"skill_mastery": training} if training else action)
        if len(levels) != 1:
            self.valid = False
            return
        field, level = next(iter(levels.items()))
        key = index, field
        if key in self.reported:
            self.valid = False
            return
        self.reported[key] = level
        if training:
            self.training.add(key)

    def _matches(self, summary: dict) -> bool:
        for key in ("success", "failed", "skipped"):
            if type(summary.get(key)) is not int or summary[key] != self.counts[key]:
                return False
        rows = summary.get("finished")
        if not isinstance(rows, list) or len(rows) > len(self.plans):
            return False
        reported = {}
        seen = set()
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("role"), str):
                return False
            index = self._index(row)
            if index is None or index in seen:
                return False
            seen.add(index)
            try:
                normalized = compile_progression({"plans": [row]})["plans"][0]
            except ValueError:
                return False
            for field, level in _levels(normalized).items():
                reported[index, field] = level
        return reported == self.reported

    def result(self) -> dict | None:
        if not self.verified or not self.valid:
            return None
        # References are positions within the exact compiled plan, never names from another run.
        cleared = [
            (i, field) for i, plan in enumerate(self.plans) for field, target in _levels(plan).items()
            if (i, field) not in self.training and self.reported.get((i, field), 0) >= target
        ]
        return {"plans": self.plans, "cleared": cleared, "training": len(self.training),
                "total": sum(len(_levels(plan)) for plan in self.plans)}
