"""Read-only stock projection and one-run Fight stop conditions. No device I/O."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Callable

from .fight_attempts import FightAttempts
from .fight_stages import SUPPLY_LEVELS
from .options import EXCLUDED_DROP_IDS

if TYPE_CHECKING:
    from .models import AppendCall


def valid_item(key: object) -> bool:
    return (isinstance(key, str) and re.fullmatch(r"[1-9][0-9]{0,15}", key) is not None
            and key not in EXCLUDED_DROP_IDS)


def valid_targets(value: object, *, stock: bool) -> bool:
    return (type(value) is dict and (len(value) == 1 if stock else len(value) <= 100)
            and all(valid_item(k) and type(n) is int and 1 <= n <= 999999 for k, n in value.items()))


@dataclass(frozen=True)
class StockReading:
    count: int
    scanned: str


def read_inventory(inventory: dict) -> tuple[dict[str, int] | None, str | None]:
    """Verified quantities, including non-droppable products needed for chip conversion."""
    if not isinstance(inventory, dict) or inventory.get("trusted") is not True:
        return None, None
    unbased = inventory.get("unscanned_items", [])
    if (not isinstance(unbased, list) or not all(isinstance(v, str) for v in unbased)
            or inventory.get("uncertain_drops") or inventory.get("pending_batch")):
        return None, None
    items, scanned = inventory.get("items"), inventory.get("updated_at")
    if not isinstance(items, dict) or not items or not isinstance(scanned, str):
        return None, None
    try:
        when = datetime.fromisoformat(scanned)
    except ValueError:
        return None, None
    if when.tzinfo is None:
        return None, None
    unknown = set(unbased)
    counts = {k: n for k, n in items.items() if isinstance(k, str) and k not in unknown
              and type(n) is int and 0 <= n <= 2_147_483_647}
    return (counts, when.isoformat()) if counts else (None, None)


def read_stock(inventory: dict, key: str) -> StockReading | None:
    # Zero is a reading. Absence (including in a completed scan) isn't one.
    if not valid_item(key):
        return None
    counts, scanned = read_inventory(inventory)
    return StockReading(counts[key], scanned) if counts and key in counts else None


@dataclass(frozen=True)
class StockGoal:
    item: str
    total: int
    initial: StockReading | None

    @property
    def gap(self) -> int:
        return max(0, self.total - self.initial.count) if self.initial else 0

    def describe(self) -> str:
        label = f"材料 {self.item} 目标库存 {self.total}"
        if not self.initial:
            return label + "，无可信数量记录，跳过"
        state = f"缺 {self.gap}，派发前复核" if self.gap else "已达标，跳过"
        return f"{label} · 账面 {self.initial.count}（仓库识别 {self.initial.scanned}）· {state}"

    def dispatch(self, current: StockReading | None, *, confirmed: bool) -> tuple[dict[str, int], str]:
        if not confirmed:
            return {}, "此前作战未确认成功或掉落回执不完整，跳过本次库存目标。"
        if (not self.initial or not current or current.scanned != self.initial.scanned
                or current.count < self.initial.count):
            return {}, "库存基准已变化或不可用，跳过本次库存目标。"
        gap = self.total - current.count
        if gap <= 0:
            return {}, f"材料 {self.item} 库存已达标，跳过本次作战。"
        return {self.item: gap}, f"材料 {self.item} 账面 {current.count}/{self.total}，本次掉落目标 {gap}。"


def bind_stock_goals(calls: list[AppendCall], overrides: list[dict],
                     lookup: Callable[[str], StockReading | None]) -> tuple[list[AppendCall], dict[str, StockGoal]]:
    """Use only selected, compiled Fight calls. The input is never a saved task field."""
    by_id = {edit["id"]: edit["target_stock"] for edit in overrides if "target_stock" in edit}
    effective, goals = [], {}
    for call in calls:
        if call.type != "Fight" or call.task_id not in by_id:
            effective.append(call)
            continue
        target = by_id[call.task_id]
        times = call.params.get("times")
        if (not valid_targets(target, stock=True) or call.params.get("drops") != dict.fromkeys(target, 1)
                or call.params.get("enable", True) is not True
                or type(times) is not int or not 1 <= times <= 9999
                or str(call.params.get("stage")).lower().startswith("ssreopen")):
            raise ValueError("本次库存目标需要单一材料、普通关卡和有效次数上限。")
        item, total = next(iter(target.items()))
        goal = goals[call.task_id] = StockGoal(item, total, lookup(item))
        if goal.gap:
            copy = call.model_copy(deep=True)
            copy.params["drops"] = {item: goal.gap}
            effective.append(copy)
    return effective, goals


def _receipt_amounts(rows, key):
    if not isinstance(rows, list):
        return None
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            return None
        item, n = row.get("itemId"), row.get(key)
        if (not isinstance(item, str) or not item or type(n) is not int or n < 0
                or (key == "addQuantity" and item in result)):
            return None
        result[item] = result.get(item, 0) + n
    return {item: n for item, n in result.items() if n}


def complete_drop_list(detail: dict) -> bool:
    """Report coverage only. An explicit empty list is distinct from a missing receipt."""
    stage = detail.get("stage")
    code = stage.get("stageCode") if isinstance(stage, dict) else stage
    drops = _receipt_amounts(detail.get("drops"), "quantity")
    return (isinstance(code, str) and bool(code.strip()) and drops is not None
            and ("stats" not in detail or drops == _receipt_amounts(detail["stats"], "addQuantity")))


def _confirmed_delta(detail: dict) -> bool:
    # Inventory requires a positive delta corroborated by stats.addQuantity.
    # stats.quantity is cumulative and cannot confirm this settlement.
    drops = _receipt_amounts(detail.get("drops"), "quantity")
    return bool(drops) and drops == _receipt_amounts(detail.get("stats"), "addQuantity")


def settled_unit(pending: dict, detail: dict, requested: object) -> int:
    """Additional evidence for projections only; never authorize stock or dispatch.

    Called before the ledger consumes the intent. Any ambiguous price, stage,
    multiplier or rating poisons the entire sample, including earlier rounds.
    FightReceipts separately checks deltas and boundary order through terminal.
    """
    stage = detail.get('stage')
    code = stage.get('stageCode') if isinstance(stage, dict) else None
    series, cost = pending.get('series'), pending.get('sanity_cost')
    actual = detail.get('cur_times', 1 if series == 1 else None)
    # Auto-navigation dispatches a bare category. Attribute the sample to the
    # actual numbered stage only. Explicitly numbered requests stay exact.
    automatic = isinstance(requested, str) and code in SUPPLY_LEVELS.get(requested, ())
    if (not isinstance(code, str) or not code or (not automatic and requested not in ('', None, code))
            or type(detail.get('stars')) is not int or detail['stars'] != 3
            or type(actual) is not int or actual != series or not 1 <= actual <= 10
            or type(cost) is not int or not 1 <= cost <= 9999 or cost % actual):
        return 0
    unit = cost // actual
    return unit if pending.get('yield_unit', unit) == unit else 0


@dataclass
class _FightProgress:
    attempts: FightAttempts
    started: bool = False
    rounds: int = 0
    settlements: int = 0
    missions: int = 0
    unmatched_stage: str = ""

    def start_round(self) -> bool:
        # A series is one settlement. The previous round must be complete
        # before opening another; no receipts may precede the first boundary.
        complete = self.settlements == self.rounds and self.missions in (0, self.rounds)
        self.rounds += 1
        return complete

    def record(self, *, mission: bool, stage: object) -> bool:
        if mission:
            self.missions += 1
            count, opposite = self.missions, self.settlements
        else:
            self.settlements += 1
            count, opposite = self.settlements, self.missions
        if self.rounds and count != self.rounds:
            return False

        # Queue and drop can arrive in either order. Without FightTimes,
        # allow repeated drops alone, but never retrospectively pair a backlog.
        code = stage if isinstance(stage, str) else ""
        if mission:
            code = code.strip()
            if not code:
                return False
        if count == opposite:
            return bool(code) and code == self.unmatched_stage
        if self.missions and count != opposite + 1:
            return False
        self.unmatched_stage = code
        return True


class FightReceipts:
    """Conservative run-local prerequisite; never infer success from an idle adapter."""
    def __init__(self) -> None:
        self._pending: dict[int, _FightProgress] = {}
        self._failed = False

    def expect(self, core_id: int, params: dict | None = None) -> None:
        if core_id in self._pending:
            self._failed = True
        self._pending[core_id] = _FightProgress(FightAttempts(params or {}))

    def reduce_limit(self, core_id: int, times: int) -> None:
        if progress := self._pending.get(core_id):
            progress.attempts.reduce_limit(times)

    def withdraw_navigation(self, core_id: int) -> None:
        # Only after the controller proved this exact attempt never reached
        # combat. Do not reset any previous uncertainty or infer a settlement.
        progress = self._pending.get(core_id)
        if (progress and progress.started and not progress.rounds and not progress.settlements
                and not progress.missions and not progress.attempts.data):
            self._pending.pop(core_id)

    def rescan(self, remaining: set[int]) -> None:
        # A new, completed Depot supersedes all prior uncertain increments, but
        # cannot certify any Fight still queued behind that scan.
        self._failed = False
        self._pending = {key: value for key, value in self._pending.items() if key in remaining}

    def observe(self, core_id: int, message: int, outer: dict, detail: dict) -> bool:
        """Return a round mismatch on this chain, not the run-wide stock failure."""
        progress = self._pending.get(core_id)
        if progress is None:
            return False
        mismatch = False
        if outer.get("taskchain") != "Fight":
            self._failed = True
        if message == 10001:
            if progress.started:
                self._failed = True
            progress.started = True
        elif not progress.started:
            self._failed = True
        evidence = progress.attempts.observe(message, outer, detail)
        if evidence == 'conflict':
            mismatch = True
        if evidence == 'retire' and progress.rounds == progress.settlements + 1 and not progress.missions:
            # Never remove a settled boundary or clear an earlier mismatch.
            progress.rounds -= 1
        if message == 20003:
            what = outer.get("what")
            if what == "StageDrops":
                stage = detail.get("stage")
                code = stage.get("stageCode") if isinstance(stage, dict) else stage
                mismatch = not progress.record(mission=False, stage=code) or mismatch
                if not _confirmed_delta(detail):
                    self._failed = True
                    # A provisional single needs a valid settlement, too.
                    mismatch = mismatch or evidence == 'pending'
            elif what == "FightTimes" and evidence != 'limit':
                mismatch = not progress.start_round() or mismatch
            elif what == "StageQueueMissionCompleted":
                mismatch = not progress.record(mission=True, stage=detail.get("stage_code")) or mismatch
        if message in (10000, 10002, 10004):
            self._pending.pop(core_id)
            # A normal stop can leave an open round without casting doubt on
            # earlier results. A completed chain must reconcile every boundary.
            if message == 10002:
                mismatch = (mismatch or progress.rounds not in (0, progress.settlements)
                            or progress.missions not in (0, progress.settlements))
            if message != 10002 or not progress.settlements:
                self._failed = True
        if mismatch:
            self._failed = True
        return mismatch

    @property
    def failed(self) -> bool:
        return self._failed

    @property
    def confirmed(self) -> bool:
        return not self._pending and not self._failed
