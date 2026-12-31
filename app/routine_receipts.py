"""Minimal native evidence, not an estimate of rewards received or credit spent."""
from __future__ import annotations

import re
from datetime import date, datetime

from .award_policy import AWARD_ENTRIES, AWARD_LABELS, MONTHLY_COMPLETED, MONTHLY_EXCHANGES, MONTHLY_NODES, monthly_groups
from .mall_policy import daily_for


MAX_ROUTINES = 40
_AWARD_STEPS = (*AWARD_LABELS, *MONTHLY_EXCHANGES)
_INCOMPLETE = {f"Monthly{store.title()}TicketUnderfunded": (store, "underfunded") for store in MONTHLY_NODES}
_INCOMPLETE["MonthlyYellowTicketBalanceUnrecognized"] = ("yellow", "unrecognized")
_TERMINAL = {10002: "completed", 10000: "failed", 10004: "stopped"}
_DAILY = {"VisitLimited": "visit_friends", "VisitNextBlack": "visit_friends", "StageDrops-Stars-3": "credit_fight"}
_MALL_STEPS = ("visit_friends", "credit_fight", "mall", "shopping", "priority", "only_buy_discount",
               "reserve_max_credit", "force_shopping_if_credit_full")


def visit_failed(message: int, outer: dict) -> bool:
    """Mall can ignore this optional failure and still complete the chain."""
    first = outer.get("first")
    return (message == 20000 and outer.get("taskchain") == "Mall"
            and outer.get("subtask") == "ProcessTask" and outer.get("what") in (None, "")
            and isinstance(first, list) and "VisitBegin" in first)


def _selected(kind: str, p: dict) -> list[str]:
    if kind == "Award":
        return [key for key in _AWARD_STEPS if p.get(key, key == "award") is True]
    # MallBegin is independent of all three configurable sub-tasks.
    steps = [key for key in ("visit_friends", "credit_fight") if p.get(key, key == "visit_friends") is True]
    steps.append("mall")
    if p.get("shopping", True) is True:
        steps.append("shopping")
        if p.get("buy_first"):
            steps.append("priority")
        steps.extend(k for k in _MALL_STEPS[5:] if p.get(k) is True)
    return steps


def _day(value: object) -> bool:
    try:
        return isinstance(value, str) and len(value) == 10 and date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _canonical(row: dict) -> dict | None:
    kind, status, start = row.get("kind"), row.get("status"), row.get("started_at")
    if kind not in ("Award", "Mall") or status not in ("unconfirmed", *_TERMINAL.values()):
        return None
    if not _day(row.get("day")) or not isinstance(start, str) or len(start) > 40:
        return None
    try:
        if datetime.fromisoformat(start).isoformat() != start:
            return None
    except ValueError:
        return None
    allowed = _MALL_STEPS if kind == "Mall" else _AWARD_STEPS
    steps, seen = row.get("steps"), row.get("seen")
    if (not isinstance(steps, list) or not 0 < len(steps) <= len(allowed)
            or steps != [key for key in allowed if key in steps]
            or not isinstance(seen, list) or len(seen) > len(steps)
            or seen != [key for key in steps if key in seen]):
        return None
    clean = dict(kind=kind, day=row["day"], started_at=start, status=status, steps=steps.copy(), seen=seen.copy())
    if isinstance(row.get('run_id'), str) and re.fullmatch(r'[0-9a-f]{32}', row['run_id']):
        clean['run_id'] = row['run_id']
    if kind == "Award" and isinstance(row.get("incomplete"), dict):
        clean["incomplete"] = {store: reason for store, reason in row["incomplete"].items()
                               if (store, reason) in _INCOMPLETE.values()}
    if kind == "Mall":
        if ("mall" not in steps or ("shopping" not in steps and any(k in steps for k in _MALL_STEPS[4:]))
                or any(k not in _MALL_STEPS[:3] for k in seen)):
            return None
        dates = row.get("confirmed_days")
        if (not isinstance(dates, dict) or set(dates) != set(seen) - {"mall"}
                or not all(_day(day) for day in dates.values())):
            return None
        clean["confirmed_days"] = dates.copy()
        if "visit_friends" in steps and row.get("visit_failed") is True:
            clean["visit_failed"] = True
        full = row.get("credit_full")
        if type(full) is not bool or full and ("only_buy_discount" not in steps or "force_shopping_if_credit_full" in steps):
            return None
        clean["credit_full"] = full
    return clean


def read_monthly(records: object) -> dict:
    """Keep one bounded, canonical item selection per store beyond history rotation."""
    result = {}
    if isinstance(records, dict):
        for store in MONTHLY_NODES:
            entry = records.get(store)
            if not isinstance(entry, dict):
                continue
            month, items = entry.get("month"), entry.get("items")
            if (isinstance(month, str) and _day(month + "-01") and isinstance(items, list) and 0 < len(items) <= 3
                    and items == [k for k in MONTHLY_EXCHANGES if k.startswith(store + "_") and k in items]):
                result[store] = {"month": month, "items": items.copy()}
    return result


def read_routines(rows: object) -> list[dict]:
    if not isinstance(rows, list):
        return []
    return [clean for row in rows[-MAX_ROUTINES:] if isinstance(row, dict) and (clean := _canonical(row))]


class RoutineReceipts:
    """Called only after batch, chain, task ID and account admission, in serial order."""

    def __init__(self) -> None:
        self._row: dict | None = None
        self._stored = False

    def observe(self, kind: str, params: dict, message: int, outer: dict, detail: dict,
                now: datetime, day: str, state: dict) -> dict | None:
        if message == 10001:
            self._stored = False
            self._row = dict(kind=kind, day=day, started_at=now.isoformat(), steps=_selected(kind, params),
                             seen=[], status="unconfirmed")
            if kind == "Mall":
                self._row.update(confirmed_days={}, credit_full=False)
            return None
        row = self._row
        if not row or row["kind"] != kind or not row["steps"]:
            return None
        steps = row["steps"]
        update = {}
        if message in _TERMINAL:
            row["status"] = _TERMINAL[message]
            self._row = None
        elif (kind == "Mall" and "visit_friends" in steps and not row.get("visit_failed")
              and visit_failed(message, outer)):
            # Keep both pieces of evidence if a visit node was also confirmed.
            # Only the normal completion branch can advance the daily limit.
            row["visit_failed"] = True
        elif (kind == "Mall" and message == 20003 and outer.get("what") == "CreditFullOnlyBuyDiscount"
              and "only_buy_discount" in steps and "force_shopping_if_credit_full" not in steps
              and not row["credit_full"] and type(detail.get("credit")) is int and 300 < detail["credit"] <= 2_147_483_647):
            row["credit_full"] = True
        elif message in (20001, 20002) and outer.get("subtask") == "ProcessTask":
            node, first = detail.get("task"), outer.get("first")
            if not isinstance(node, str) or not node.strip() or len(node) > 512:
                return None
            key = None
            if kind == "Award" and (node in MONTHLY_COMPLETED or node in _INCOMPLETE):
                if message != 20002 or day[:7] != row["day"][:7]:
                    return None
                store = MONTHLY_COMPLETED.get(node) or _INCOMPLETE[node][0]
                selected = monthly_groups(params).get(store)
                if (not selected or selected[0] in row["seen"] or store in row.get("incomplete", {})
                        or first is not None and first != [f"Monthly@{store.title()}Ticket@Store@Begin"]):
                    return None
                if node in _INCOMPLETE:
                    row["incomplete"] = {**row.get("incomplete", {}), store: _INCOMPLETE[node][1]}
                else:
                    row["seen"] = [k for k in steps if k in selected or k in row["seen"]]
                    update["monthly_exchanges"] = {**state.get("monthly_exchanges", {}),
                                                   store: {"month": day[:7], "items": selected}}
            else:
                if kind == "Award":
                    if isinstance(first, list) and len(first) == 1 and isinstance(first[0], str):
                        key = AWARD_ENTRIES.get(first[0])
                elif message == 20002 and (flag := _DAILY.get(node.rsplit("@", 1)[-1])):
                    key = flag
                elif first == ["MallBegin"]:
                    key = "mall"
                if key not in steps or key in row["seen"]:
                    return None
                row["seen"] = [k for k in steps if k == key or k in row["seen"]]
            if kind == "Mall" and key in _DAILY.values():
                # First valid proof per action, not per node or calendar day.
                # A duplicate after 04:00 cannot consume the next allowance.
                row["confirmed_days"] = {**row["confirmed_days"], key: day}
                today = daily_for(state, day)
                daily = {**state.get("daily", {}), day: {**today, key: True}}
                keep = sorted(k for k in daily if k != day)[-7:]
                update["daily"] = {k: daily[k] for k in [*keep, day]}
        else:
            return None
        records = state.get("routine_receipts", [])
        prefix = records[:-1] if self._stored else records
        update["routine_receipts"] = [*prefix[-(MAX_ROUTINES - 1):], row.copy()]
        self._stored = True
        return update
