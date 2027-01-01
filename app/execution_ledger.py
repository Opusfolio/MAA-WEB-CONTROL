from __future__ import annotations

import hashlib
import json
from collections import deque
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Any, Callable, Iterator
from uuid import uuid4

from .award_policy import MONTHLY_EXCHANGES, monthly_groups
from .batch_receipts import BatchReceipts
from .callback_safety import subtask_abort, task_issue
from .depot_receipts import depot_counts
from .events import EventBus
from .fight_attempts import medicine_count
from .fight_targets import FightReceipts, StockReading, complete_drop_list, read_inventory, read_stock, settled_unit
from .infrast_receipts import InfrastReceipts, infrast_warning
from .infrast_plans import InfrastPlan, native_schedule
from .mall_policy import daily_for, has_daily_limit
from .progression import progress_action
from .progression_receipts import ProgressionReceipt, read_growth_runs
from .queue_rules import game_day, mall_params, scan_due, scan_skip_reason, selected_plan, use_sync_for_period, userdata_due
from .recruit_receipts import RecruitReceipts, daily_recruit, read_receipts
from .recruit_recognition import RecognitionResult
from .resource_paths import normalize_client_type, resolve_maa_root
from .routine_receipts import RoutineReceipts, read_monthly, read_routines
from .run_summary import summarize_run
from .startup_policy import configured_account
from .storage import _replace_bytes
from .tools_state import record_depot, record_recognition, roster_sync_time

if TYPE_CHECKING:
    from .models import AppendCall, EventRecord, Profile, TaskDefinition


MAX_REPORT_SESSIONS = 1000


def _may_consume_stock(call: AppendCall) -> bool:
    if call.type == "Award":
        return bool(monthly_groups(call.params))
    return call.type == "OperProgress" or (call.type == "Custom" and any(
        "materialsynthesis" in str(name).casefold() for name in call.params.get("task_names", [])
    ))


def profile_identity(profile: Profile) -> str:
    account = configured_account(profile)
    identity = [profile.name, profile.adb.address, profile.adb.client_type, account]
    return hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()


class ExecutionLedger:
    """单一原始回调入口；库存、限次、培养和日报按配置/设备/区服/账号隔离。"""

    def __init__(self, path: Path, events: EventBus, *, now: Callable[[], datetime] | None = None,
                 tools_root: Path | None = None, item_names: Callable[[], dict[str, str]] | None = None) -> None:
        self.path = path
        self._tools_root = tools_root
        self._item_names = item_names
        self._events = events
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._lock = Lock()
        self._data: dict[str, Any] = {"profiles": {}}
        self.available = True
        if path.exists():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(loaded, dict) or not isinstance(loaded.get("profiles"), dict):
                    raise ValueError("invalid ledger")
                for record in loaded["profiles"].values():
                    if not isinstance(record, dict):
                        raise ValueError("invalid profile ledger")
                    if "recruit_receipts" in record:
                        record["recruit_receipts"] = read_receipts(record["recruit_receipts"])
                    if "routine_receipts" in record:
                        record["routine_receipts"] = read_routines(record["routine_receipts"])
                    if "monthly_exchanges" in record:
                        record["monthly_exchanges"] = read_monthly(record["monthly_exchanges"])
                    if "progression_runs" in record:
                        record["progression_runs"] = read_growth_runs(record["progression_runs"])
                self._data = loaded
            except (OSError, ValueError, TypeError, RecursionError):
                self.available = False
                events.emit("ledger.error", "执行记录无法读取，已保留原文件并停用账本功能；普通任务仍可运行。", level="error")
        self._profile: Profile | None = None
        self._run = ""
        self._bindings: dict[int, AppendCall] = {}
        self._started: set[int] = set()
        self._succeeded: dict[str, bool] = {}
        self._task_issues: set[int] = set()
        self._growth: dict[str, set[str]] = {}
        self._publication_errors: set[str] = set()
        self._roster_payloads: set[str] = set()
        self._stock_steps: set[int] = set()
        self._stock_bound = False
        self._depot_pending: dict[int, dict[str, int]] = {}
        self._prepared_plans: dict[str, tuple[str, InfrastPlan]] = {}
        self._rotations: dict[int, InfrastPlan] = {}
        self._infrast_checks: dict[int, InfrastReceipts] = {}
        self._shift_warnings: dict[str, tuple[str, str]] = {}
        self._completed_shifts: dict[str, InfrastPlan] = {}
        self._batch = BatchReceipts()
        self._pending_fights: dict[int, dict[str, Any]] = {}
        self._fight_receipts = FightReceipts()
        self._recruits = RecruitReceipts()
        self._routines = RoutineReceipts()
        self._monthly_rows: dict[str, dict] = {}
        self._progression: dict[int, ProgressionReceipt] = {}
        self._verified_growth: dict[str, dict] = {}
        self._recognition: RecognitionResult | None = None
        self._pending_rosters: set[str] = set()
        self._prior_roster: tuple[RecognitionResult, set[str]] | None = None
        self._sessions: dict[int, dict[str, Any]] = {}
        self._error: str | None = None
        self._switch_task: str | None = None
        self.account_verified = False
        events.add_listener(self._on_event)

    def begin(self, profile: Profile, *, run_id: str | None = None) -> None:
        self._profile = profile.model_copy(deep=True)
        self._run = run_id or uuid4().hex
        self._bindings.clear()
        self._started.clear()
        self._succeeded.clear()
        self._task_issues.clear()
        self._shift_warnings.clear()
        self._growth.clear()
        self._progression.clear()
        self._verified_growth.clear()
        self._publication_errors.clear()
        self._roster_payloads.clear()
        self._stock_steps.clear()
        self._stock_bound = False
        self._depot_pending.clear()
        self._discard_shifts()
        self._batch = BatchReceipts()
        self._pending_fights.clear()
        self._fight_receipts = FightReceipts()
        self._recruits = RecruitReceipts()
        self._routines = RoutineReceipts()
        self._monthly_rows.clear()
        self._discard_recognition()
        self._sessions.clear()
        self._error = None
        self._switch_task = (next(t.id for t in profile.tasks if t.type == "StartUp")
                             if configured_account(profile) else None)
        # A successful chain in another run never authorizes this run's records.
        self.account_verified = self._switch_task is None

    def end(self) -> None:
        self._progression.clear()
        self._verified_growth.clear()
        self.account_verified = False
        self._profile = None
        self._discard_recognition()
        self._bindings.clear()
        self._batch.reset()
        self._depot_pending.clear()
        self._discard_shifts()

    def _discard_shifts(self) -> None:
        self._prepared_plans.clear()
        self._rotations.clear()
        self._infrast_checks.clear()
        self._completed_shifts.clear()

    def bind(self, core_id: int, call: AppendCall) -> dict[str, list[str]] | None:
        """Bind the native task and return only the matched shift's anonymous room intents."""
        if call.type == "StartUp" and self._switch_task is not None:
            self.account_verified = False
            # No delayed receipt or pre-bound work may cross attempt boundaries.
            self._bindings.clear()
            self._started.clear()
            self._batch.reset()
            self._discard_shifts()
            self._discard_recognition()
            self._succeeded.pop(self._switch_task, None)
            if call.task_id != self._switch_task:
                raise RuntimeError("唤醒编号与账本来源不一致。")
        elif self._switch_task is not None and not self.account_verified:
            self._rotations.pop(core_id, None)
            self._bindings.pop(core_id, None)
            return
        self._bindings[core_id] = call.model_copy(deep=True)
        self._progression.pop(core_id, None)
        if call.type == "OperProgress":
            self._growth.pop(call.task_id, None)
            self._verified_growth.pop(call.task_id, None)
            self._progression[core_id] = ProgressionReceipt(call.params.get("plans", []))
        self._task_issues.discard(core_id)
        if call.type != "StartUp" or self._switch_task is None:
            self._batch.bind(core_id, call.params.get("enable", True) is not False)
        if (call.params.get("enable", True) is not False
                and (call.type in ("Depot", "Fight") or _may_consume_stock(call))):
            self._stock_bound = True
        if call.type == "Fight" and call.params.get("enable", True) is not False:
            self._fight_receipts.expect(core_id, call.params)
        self._started.discard(core_id)
        if call.type == "Award":
            self._monthly_rows.pop(call.task_id, None)
        if call.type in ("Depot", "OperBox"):
            self._publication_errors.discard(call.task_id)
            self._roster_payloads.discard(call.task_id)
            self._succeeded.pop(call.task_id, None)
        self._depot_pending.pop(core_id, None)
        self._pending_fights.pop(core_id, None)
        self._sessions.pop(core_id, None)
        self._rotations.pop(core_id, None)
        if call.type == "Infrast":
            self._shift_warnings.pop(call.task_id, None)
            planned = None
            prepared = self._prepared_plans.pop(call.task_id, None)
            if prepared:
                filename, plan = prepared
                if (call.params.get("mode") == 10000
                        and call.params.get("filename") == filename and call.params.get("plan_index") == plan.index):
                    if plan.next_index is not None:
                        self._rotations[core_id] = plan
                    facilities = call.params.get('facility')
                    if isinstance(facilities, list) and call.params.get('enable', True) is not False:
                        planned = {k: list(entries) for k, entries in plan.intents if k in facilities} or None
            self._infrast_checks[core_id] = InfrastReceipts(call.params, planned)
            return planned
        return None

    def dispatch_batch(self, *, tags: set[str] | None = None, monitored: bool = False) -> None:
        """Release only the newly bound queue immediately before native start."""
        ids = self._batch.dispatch(monitored=monitored)
        self._stock_steps = {key for key in ids if self._bindings[key].type in ("Depot", "Fight")
                             or _may_consume_stock(self._bindings[key])}
        if self._stock_bound and not self._stock_steps:
            raise RuntimeError("库存相关任务编号无效或重复，未派发本批任务。")
        self._stock_bound = False
        if self._stock_steps and self.account_verified and self.available:
            # Persist the fence *before* start. A crash, loss of the first callback
            # or an incomplete terminal must never leave a usable old stock reading.
            inventory = self._state().get("inventory")
            if isinstance(inventory, dict) and inventory.get("trusted") is True:
                if inventory.get("pending_batch"):
                    inventory["uncertain_drops"] = True
                inventory["pending_batch"] = True
                try:
                    self._save()
                except (OSError, ValueError, TypeError, RecursionError) as exc:
                    raise RuntimeError("无法保存库存保护标记，未启动本批任务。") from exc
        self._recruits = RecruitReceipts(tags)

    def settle_monitored(self, *, returned: bool, login_expired: bool, before_battle: int | None) -> None:
        event = self._batch.take_terminal()
        if event is None:
            return
        raw, outer = event.detail, event.detail['details']
        if (before_battle is not None and returned and login_expired and not self._batch.stopping
                and outer.get('taskid') == before_battle and outer.get('taskchain') == 'Fight'):
            self._fight_receipts.withdraw_navigation(before_battle)
        # Keep actual costs, visits, drops and recruit actions. An expired
        # chain cannot commit success, a plan advance or a fresh stock scan.
        if raw['message'] == 10002 and (login_expired or not returned):
            raw = {**raw, 'message': 10000}  # Accounting only; never alter the original event.
        self._consume_checked(raw)

    def dispatch_recognition(self, core_id: int) -> None:
        # Explicitly armed only for a single external tool, never daily or nested calls.
        call = self._bindings.get(core_id)
        if not call or len(self._bindings) != 1 or not self.account_verified or core_id in self._started:
            return
        if ((call.type == "Recruit" and call.task_id == "tool-recruit_calc" and call.params.get("confirm") == [-1])
                or (call.type == "OperBox" and call.task_id == "tool-operbox")):
            self._recognition = RecognitionResult(core_id, call.type)

    def _discard_recognition(self) -> None:
        self._recognition = None
        self._prior_roster = None
        self._pending_rosters.clear()

    def finish_recognition(self, status: str) -> dict | None:
        recognition = self._recognition
        # A subsequent admitted start proves the previous chain drained. An
        # aggregate failure alone never authorizes the last chain or a tool.
        pending = self._pending_rosters.copy()
        confirmed = status == "Completed"
        if status == "Failed" and self._prior_roster is not None:
            recognition, pending = self._prior_roster
            confirmed = True
        self._discard_recognition()
        if recognition is None or self._profile is None:
            return None
        identity = profile_identity(self._profile)
        info = {"identity": identity, "tool": recognition.key, "saved": False}
        if not confirmed or not self.account_verified or self._error:
            return info
        if self._tools_root is None:
            # Ledger-only consumers track native receipts, never publish a roster.
            if recognition.key == "operbox" and pending & self._roster_payloads and self.available:
                self._save_userdata_date("userdata_sync", "OperBox", self._day())
            self._succeeded.update(dict.fromkeys(pending, True))
            return info
        result = recognition.finish(True)
        if result:
            try:
                completed = self._now()
                record_recognition(self._tools_root, identity, recognition.key, result, completed.isoformat())
                info["saved"] = True
                # Never advance a stored scan until the roster is durable.
                if recognition.key == "operbox":
                    if pending and self.available:
                        day = game_day(self._profile.adb.client_type, completed).isoformat()
                        self._save_userdata_date("userdata_sync", "OperBox", day)
                    self._succeeded.update(dict.fromkeys(pending, True))
            except (OSError, ValueError, TypeError, RecursionError, OverflowError):
                info["write_failed"] = True
                self._publication_errors.update(pending)
        return info

    def verified_growth(self) -> dict[str, dict]:
        if not self.account_verified or not self.available or self._error:
            return {}
        return deepcopy(self._verified_growth)

    def growth_training_started(self) -> bool:
        return any(row["training"] for row in self._verified_growth.values())

    def growth_note(self, task_id: str) -> str:
        results = self._growth.get(task_id, set())
        if "Failed" in results:
            return "干员培养有操作失败，请检查材料和任务明细"
        if "Skipped" in results:
            return "干员培养有操作跳过，请检查训练室和任务明细"
        evidence = self._verified_growth.get(task_id)
        if not evidence:
            return "干员培养明细与汇总未核实，请复核后再执行"
        pending = evidence["total"] - len(evidence["cleared"]) - evidence["training"]
        if pending:
            return f"干员培养还有 {pending} 个目标未核实，请检查训练室和任务明细"
        return ""

    def snapshot(self, profile: Profile) -> dict[str, Any]:
        result = deepcopy(self._data["profiles"].get(profile_identity(profile), {}))
        if (self._error or not self.available) and isinstance(result.get("inventory"), dict):
            result["inventory"]["trusted"] = False
        return result

    def run_summary(self, identity: str, run_id: str) -> dict | None:
        if not self.available or self._error or not identity or not run_id:
            return None
        current = (self.account_verified and self._profile is not None and self._run == run_id
                   and profile_identity(self._profile) == identity)
        pending = self._recruits.pending_counts_source() if current else None
        return summarize_run(self._data['profiles'].get(identity, {}), run_id, pending)

    def daily_receipts(self, identity: str) -> dict | None:
        """Borrow only these two arrays for synchronous projections, never expose raw records."""
        if not self.available or self._error or not identity:
            return None
        record = self._data['profiles'].get(identity, {})
        return {key: record.get(key, []) for key in ('reports', 'recruit_receipts')}

    def shift_warning(self, task_id: str) -> str:
        return self._shift_warnings.get(task_id, ('', ''))[1]

    def monthly_warning(self, call: AppendCall) -> str:
        if self._error:
            return "月度兑换记录写入失败，请核实游戏内库存后再试"
        row = self._monthly_rows.get(call.task_id, {})
        missing = []
        for store, keys in monthly_groups(call.params).items():
            if all(key in row.get("seen", []) for key in keys):
                continue
            reason = row.get("incomplete", {}).get(store)
            note = {"underfunded": "凭证不足", "unrecognized": "余额识别失败"}.get(reason, "未收到完成节点")
            missing.append("、".join(MONTHLY_EXCHANGES[key] for key in keys) + f"（{note}）")
        return "月度兑换待核实：" + "、".join(missing) if missing else ""

    def missing_evidence(self, call: AppendCall) -> str:
        """Do not mistake the end of a recognition chain for its payload."""
        if call.type == "Infrast":
            return self._shift_warnings.get(call.task_id, ('', ''))[0]
        if call.type == "Award" and monthly_groups(call.params):
            if self._error:
                return "storage_error"
            return "missing_receipt" if self.monthly_warning(call) else ""
        if call.task_id in self._publication_errors:
            return "storage_error"
        if call.type == "OperBox" and call.task_id not in self._roster_payloads:
            return "missing_receipt"
        if call.type in ("Depot", "OperBox") and not self.task_succeeded(call.task_id):
            return "missing_receipt"
        if call.type == "OperProgress":
            if "Failed" in self._growth.get(call.task_id, set()):
                return "task_error"
            if self.growth_note(call.task_id):
                return "missing_receipt"
        return ""

    def planning_state(self, profile: Profile) -> dict[str, Any]:
        """Do not begin a run, create an account entry or copy private reports."""
        record = self._data["profiles"].get(profile_identity(profile), {})
        result = {key: deepcopy(record.get(key, {})) for key in ("daily", "infrast", "userdata")}
        if "monthly_exchanges" in record:
            result["monthly_exchanges"] = deepcopy(record["monthly_exchanges"])
        if "userdata_sync" in record:
            result["userdata_sync"] = deepcopy(record["userdata_sync"])
        return result

    def stock_reading(self, profile: Profile, item_id: str) -> StockReading | None:
        """Read one item without starting a run, creating a record or copying reports."""
        record = self._data["profiles"].get(profile_identity(profile))
        if self.available and not self._error and isinstance(record, dict):
            return read_stock(record.get("inventory"), item_id)
        return None

    def depot_gains(self, identity: str, depot: Any) -> dict[str, int] | None:
        """Only derive display deltas against the very same published scan."""
        if not identity or not self.available or self._error or not isinstance(depot, dict):
            return None
        record = self._data["profiles"].get(identity)
        inventory = record.get("inventory") if isinstance(record, dict) else None
        counts, _ = read_inventory(inventory)
        scan_id = depot.get("scan_id")
        if (counts is None or not isinstance(scan_id, str) or not scan_id
                or inventory.get("scan_id") != scan_id or inventory.get("updated_at") != depot.get("synced_at")):
            return None
        rows = depot.get("items")
        if not isinstance(rows, list) or len(rows) != len(counts):
            return None
        gains = {}
        seen = set()
        for row in rows:
            if not isinstance(row, dict):
                return None
            key, base = row.get("itemId"), row.get("count")
            if (not isinstance(key, str) or key not in counts or key in seen
                    or type(base) is not int or not 0 <= base <= counts[key]):
                return None
            seen.add(key)
            # Match desktop UpdateDepotFromDrops exclusions. A new ID
            # without a scanned baseline is never treated as starting at 0.
            if (key.isascii() and key.isdecimal() and len(key) <= 10 and int(key) <= 2147483647
                    and key not in {"3401", "3112", "3113", "3114", "5001"} and counts[key] > base):
                gains[key] = counts[key] - base
        return gains

    def confirmed_inventory(self, profile: Profile) -> tuple[dict[str, int] | None, str | None]:
        record = self._data["profiles"].get(profile_identity(profile))
        if self.available and not self._error and isinstance(record, dict):
            return read_inventory(record.get("inventory"))
        return None, None

    def dispatched_stock(self, item_id: str) -> StockReading | None:
        self.check()
        if self._profile is not None and self.account_verified:
            return self.stock_reading(self._profile, item_id)
        return None

    @property
    def earlier_fights_confirmed(self) -> bool:
        return self._fight_receipts.confirmed

    def reduce_fight_limit(self, core_id: int, times: int) -> None:
        self._fight_receipts.reduce_limit(core_id, times)

    def stock(self, item_id: str) -> int:
        items = self.inventory()
        if item_id not in items:
            raise RuntimeError("没有该材料的可信读数，请先重新识别仓库。")
        return items[item_id]

    def inventory(self) -> dict[str, int]:
        self.check()
        if not self.account_verified or not self._profile:
            raise RuntimeError("本次未确认账号唤醒链，请将唤醒与库存保持放入同一队列。")
        items, _ = self.confirmed_inventory(self._profile)
        if items is None:
            raise RuntimeError("没有成功识别的可信完整仓库，已停止库存保持。")
        return items

    def check(self) -> None:
        if self._error:
            raise RuntimeError(self._error)

    def prepare(self, call: AppendCall, *, source_dir: Path | None = None) -> AppendCall:
        self.check()
        result = call.model_copy(deep=True)
        if call.type == "Award" and (groups := monthly_groups(result.params)):
            month = result.params.pop("_monthly_review", None)
            if not self.available or not self.account_verified or month != self._day()[:7]:
                raise RuntimeError("月度兑换的账号、记录或游戏月份发生变化，请重新确认。")
            records = self._state().get("monthly_exchanges", {})
            if any(records.get(store) == {"month": month, "items": keys} for store, keys in groups.items()):
                raise RuntimeError("本月兑换记录已变化，请重新预览。")
        if call.type == "Mall":
            if has_daily_limit(result.params) and not self.available:
                raise RuntimeError("信用每日限次记录不可用，请先核对执行记录。")
            day = self._day()
            p = result.params
            tracks = p.get("enable", True) and (p.get("credit_fight") or p.get("visit_friends", True))
            daily = daily_for(self._state(), day) if tracks else {}
            result.params = mall_params(result.params, daily, day=day)
        if call.type == "Infrast":
            self._prepared_plans.pop(call.task_id, None)
            if result.params.get("enable") is False:
                result.params = {"enable": False}
                return result
            if result.params.get("mode") == 10000:
                root = source_dir or resolve_maa_root()
                now = self._now()
                reviewed_day = result.params.pop("_shift_day", None)
                if reviewed_day and reviewed_day != game_day(self._profile.adb.client_type, now).isoformat():
                    raise ValueError("区服已换日，未派发本项基建，请重新核对周计划。")
                plan = selected_plan(result, self._state(), root, now)
                result.params["filename"] = ("" if "inline_plan" in result.params else
                                             str((root / "resource" / "custom_infrast" / plan.filename).resolve()))
                result.params["plan_index"] = plan.index
                if plan.next_index is not None and not self.available:
                    raise RuntimeError("执行记录不可用，不能安全轮换基建计划。")
                self._prepared_plans[call.task_id] = (result.params["filename"], plan)
            for key in ("plan_mode", "weekly_schedule", "weekdays", "custom_infrast_file", "inline_plan", "_shift_review"):
                result.params.pop(key, None)
        return result

    @contextmanager
    def infrast_dispatch(self, call: AppendCall, source_dir: Path) -> Iterator[AppendCall]:
        target = self.prepare(call, source_dir=source_dir)
        prepared = self._prepared_plans.get(call.task_id)
        if not prepared:
            yield target
            return
        _, plan = prepared
        with native_schedule(plan) as path:
            target.params["filename"] = path
            self._prepared_plans[call.task_id] = (path, plan)
            yield target

    def finish_rotations(self, drained: bool, *, require_receipts: bool = False) -> None:
        """Run only after native idle. Never publish an in-memory advance on a failed replace."""
        if require_receipts and drained and self._rotations:
            self._error = "未收到完整的基建轮换回执，请核实本次实际换班。"
        pending = self._completed_shifts.copy()
        self._discard_shifts()
        if not pending or not drained or not self.account_verified or not self.available or self._error:
            return
        state = self._state()
        previous = state.get("infrast")
        updated = deepcopy(previous or {})
        for task_id, plan in pending.items():
            cursors = updated.setdefault(task_id, {})
            if plan.legacy:
                cursors.pop(plan.filename, None)
            cursors[plan.cursor_key] = plan.next_index
        state["infrast"] = updated
        try:
            self._save()
        except (OSError, TypeError, ValueError, RecursionError):
            if previous is None:
                state.pop("infrast", None)
            else:
                state["infrast"] = previous
            self._error = "基建轮换记录保存失败，请核实本次实际换班。"

    def userdata_due(self, task_id: str, interval: str, kind: str | None = None) -> bool:
        if kind is not None:
            return scan_due(self._state(), task_id, kind, self._day(), interval)
        last = self._state().get("userdata", {}).get(task_id)
        return userdata_due(last, self._day(), interval)

    @property
    def tools_root(self) -> Path | None:
        return self._tools_root

    def roster_sync_day(self, profile: Profile, at: datetime) -> str | None:
        if self._tools_root is None:
            return None
        stamp = roster_sync_time(self._tools_root, profile_identity(profile))
        if stamp is None or stamp > at or stamp > self._now():
            return None
        return game_day(profile.adb.client_type, stamp).isoformat()

    def scan_skip_reason(self, task: TaskDefinition, kind: str) -> str | None:
        now = self._now()
        state = self._state()
        assert self._profile is not None
        day = game_day(self._profile.adb.client_type, now).isoformat()
        synced_day = (self.roster_sync_day(self._profile, now)
                      if kind in ("OperBox", "Yituliu") and use_sync_for_period(task.params) else None)
        return scan_skip_reason(state, task.id, kind, day, task.params.get("trigger_interval", "EveryTime"),
                                synced_day=synced_day)

    def mark_userdata(self, task_id: str) -> None:
        if self._switch_task is not None and not self.account_verified:
            raise RuntimeError("未收到本次换号唤醒成功回执，不能更新识别周期。")
        if not self.available:
            return
        self._save_userdata_date("userdata", task_id, self._day())

    def _save_userdata_date(self, field: str, key: str, day: str) -> None:
        state = self._state()
        previous = state.get(field)
        if previous is not None and not isinstance(previous, dict):
            raise ValueError("识别周期记录损坏，请检查执行记录。")
        state[field] = {**(previous or {}), key: day}
        try:
            self._save()
        except (OSError, ValueError, TypeError, RecursionError):
            if previous is None:
                state.pop(field)
            else:
                state[field] = previous
            raise

    def task_succeeded(self, task_id: str) -> bool:
        return self._succeeded.get(task_id, False)

    def _state(self) -> dict[str, Any]:
        if self._profile is None:
            raise RuntimeError("执行记录没有活动配置。")
        return self._data["profiles"].setdefault(profile_identity(self._profile), {})

    def _day(self) -> str:
        client = self._profile.adb.client_type if self._profile else "Official"
        return game_day(client, self._now()).isoformat()

    def _save(self) -> None:
        if not self.available:
            return  # Do not overwrite a corrupt ledger with partial run data.
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            _replace_bytes(self.path, (json.dumps(self._data, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))

    def _save_routine(self, state: dict, update: dict) -> None:
        # Summary and daily eligibility are a single commit. A failed write
        # must not let later callbacks persist a false in-memory advancement.
        previous = {k: state[k] for k in update if k in state}
        state.update(update)
        try:
            self._save()
        except (OSError, ValueError, TypeError, RecursionError):
            for key in update:
                state.pop(key, None)
            state.update(previous)
            self._error = "信用或奖励回执保存失败，请先复核本次操作。"

    def _on_event(self, event: EventRecord) -> None:
        if self._profile is None:
            return
        if event.type in ("runner.appending", "runner.failed", "runner.stopped", "runner.timeout"):
            self._batch.reset()
            self._discard_shifts()
            self._discard_recognition()
        if event.type == "runner.stopping":
            self._batch.stopping = True
            self._discard_shifts()
            self._discard_recognition()
        if event.type != "maa.callback" or not isinstance(event.detail, dict):
            return
        if not self._batch.defer_terminal(event):
            self._consume_checked(event.detail)

    def _consume_checked(self, raw: dict[str, Any]) -> None:
        try:
            self._consume(raw)
        except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError):
            self._error = "执行记录更新失败，请核对本轮结果与库存。"
            self._state().setdefault("inventory", {})["trusted"] = False
            self._events.emit("ledger.error", self._error, level="error")

    def _consume(self, raw: dict[str, Any]) -> None:
        outer = raw.get("details")
        message = raw.get("message")
        if type(message) is int and (message in (0, 1, 3, 5)
                                     or message == 2 and isinstance(outer, dict)
                                     and outer.get("what") in ("Disconnect", "ResolutionChanged")):
            self._batch.reset()
            if message != 3:  # AllTasksCompleted is normal queue drainage, not a failure.
                self._discard_shifts()
                self._discard_recognition()
        if not isinstance(outer, dict):
            return
        core_id = outer.get("taskid")
        if type(core_id) is not int:
            return
        call = self._bindings.get(core_id)
        if call is None:
            return
        matches = outer.get("taskchain") == call.type
        if call.type == "StartUp":
            if not matches:
                return
        elif self._switch_task is not None and not self.account_verified:
            return
        admitted = self._batch.admit(core_id, message, matches)
        if call.type in ("Reclamation", "SwitchTheme") or (
                call.type == "Roguelike" and call.params.get("theme") == "BlackFlow"):
            if not admitted:
                return
            if task_issue(message, outer):
                self._task_issues.add(core_id)
        if (admitted and message == 10001 and self._recognition and self._recognition.ended
                and self._recognition.key == "operbox" and self._pending_rosters
                and (self._tools_root is None or self._recognition.finish(True))):
            self._prior_roster = self._recognition, self._pending_rosters.copy()
        if ((call.type in ("Infrast", "Mall", "Award", "Depot", "Fight") or _may_consume_stock(call))
                and (not admitted or not self.account_verified)):
            return
        if call.type == "OperBox":
            # UserDataUpdate expands to independent Depot and OperBox chains. The
            # last dispatched roster in a successful batch is the one to display.
            if message == 10001 and admitted and self.account_verified:
                self._recognition = RecognitionResult(core_id, call.type)
            if not matches or not self._recognition or self._recognition.core_id != core_id:
                return
        if call.type == "Infrast" and core_id in self._infrast_checks:
            checks = self._infrast_checks[core_id]
            if message in (20000, 20001, 20002, 20003):
                checks.observe(message, outer, self._now)
            elif message in (10000, 10002, 10004):
                self._infrast_checks.pop(core_id)
                if message == 10002 and (reason := checks.conclude()):
                    self._shift_warnings[call.task_id] = reason, infrast_warning(checks.data)
        if self._recognition:
            self._recognition.observe(message, outer)
        detail = outer.get("details", {})
        if call.type == "OperProgress" and message == 20003 and core_id in self._progression:
            self._progression[core_id].observe(outer.get("what"), detail)
        if not isinstance(detail, dict):
            if call.type in ("Recruit", "OperBox", "Mall", "Award", "OperProgress"):
                return  # Invalid optional evidence must not invalidate unrelated inventory.
            raise ValueError("核心回调 details 必须为对象")
        recruit = call.type == "Recruit" and daily_recruit(call.task_id, call.params)
        if call.type == "Recruit" and (not matches or type(message) is not int
                                       or recruit and not (admitted and self.account_verified)):
            return
        if raw.get("message") == 10001:
            self._started.add(core_id)
        if core_id not in self._started:
            return
        what = outer.get("what", "")
        state = self._state()
        changed = False
        if recruit:
            changed = self._recruits.record(message, outer, detail, self._now(), state)
            if changed:
                state['recruit_receipts'][0]['run_id'] = self._run
        if call.type == "StartUp" and call.params.get("enable", True) is True:
            if message == 10001:
                self.account_verified = False
            elif message == 10002:
                self.account_verified = (call.params.get("account_name", "") == configured_account(self._profile)
                                         and (self._switch_task is None or call.params.get("client_type")
                                              == normalize_client_type(self._profile.adb.client_type)))
        depot_complete = False
        if call.type == "Depot":
            saved = False
            if message == 10001:
                state["inventory"] = {"trusted": False, "items": {}}
                changed = True
            elif message == 20003 and what == "DepotInfo" and detail.get("done") is True:
                items = depot_counts(detail.get("data"))
                if core_id in self._depot_pending or items is None:
                    raise ValueError("仓库识别缺少完整物品映射或数量不是非负整数")
                self._depot_pending[core_id] = items
            elif message == 10002 and core_id in self._depot_pending and not self._error:
                items = self._depot_pending.pop(core_id)
                self._fight_receipts.rescan(self._stock_steps)
                state["inventory"] = {"trusted": True, "items": items, "updated_at": self._now().isoformat(),
                                      "pending_batch": True}
                if self.account_verified and self._tools_root is not None and not self._error:
                    identity = profile_identity(self._profile)
                    try:
                        saved = record_depot(self._tools_root, identity, f"{self._run}:{core_id}", items,
                                             state["inventory"]["updated_at"],
                                             item_names=self._item_names() if self._item_names else None)
                    except (OSError, ValueError, KeyError, TypeError, RecursionError, OverflowError):
                        saved = False
                    if saved is True:
                        state["inventory"]["scan_id"] = f"{self._run}:{core_id}"
                    else:
                        saved = False
                        self._publication_errors.add(call.task_id)
                        self._events.emit("ledger.error", "仓库历史未保存，识别周期未更新，请检查工具存储。", level="error")
                # Publication failure does not invalidate a complete inventory reading.
                depot_complete = self.available and (self._tools_root is None or saved)
                changed = True
            elif message in (10000, 10004):
                self._depot_pending.pop(core_id, None)
                state["inventory"] = {"trusted": False, "items": {}}
                changed = True
            if self._tools_root is not None and message in (10000, 10002, 10004):
                self._events.emit(
                    "maa.tools.depot_saved" if saved else "maa.tools.depot_skipped",
                    "仓库快照已保存。" if saved else "识别未成功、未确认账号或保存失败，保留上次完整识别结果。",
                    level="info" if saved else "warning", detail={"identity": profile_identity(self._profile)},
                )
        if (call.type in ("Mall", "Award") and call.params.get("enable", True) is True
                and self.available and not self._error):
            now = self._now()
            day = game_day(self._profile.adb.client_type, now).isoformat()
            update = self._routines.observe(call.type, call.params, message, outer, detail, now, day, state)
            if update:
                update['routine_receipts'][-1]['run_id'] = self._run
                self._save_routine(state, update)
                if call.type == "Award" and not self._error and monthly_groups(call.params):
                    self._monthly_rows[call.task_id] = update["routine_receipts"][-1]
        if _may_consume_stock(call) and message == 10001 and state.get("inventory"):
            # Even a failed promotion can consume EXP, LMD or crafting materials.
            state["inventory"]["trusted"] = False
            changed = True
        if call.type == "OperProgress" and message == 20003 and what == "OperProgressDetail":
            detail = progress_action(detail, call.params.get("plans", []))
            if not detail:
                return
            self._growth.setdefault(call.task_id, set()).add(detail['result'])
            detail['run_id'] = self._run
            progress = state.setdefault("progress", {})
            name = str(detail.get("name", ""))
            key = f"{detail.get('role', '')}:{name}"
            item = progress.setdefault(key, {"name": name, "role": detail.get("role", ""), "actions": []})
            item.update(result=detail.get("result"), result_detail=detail.get("result_detail"), updated_at=self._now().isoformat())
            for field in ("elite", "skill_level"):
                if type(detail.get(field)) is int:
                    item[field] = max(item.get(field, 0), detail[field])
            if isinstance(detail.get("skill_mastery"), list) and len(detail["skill_mastery"]) == 3:
                item["skill_mastery"] = [max(old, new) for old, new in zip(item.get("skill_mastery", [0, 0, 0]), detail["skill_mastery"])]
            item["actions"] = [*item.get("actions", []), detail][-30:]
            changed = True
        if call.type == "Fight":
            mismatch = self._fight_receipts.observe(core_id, message, outer, detail)
            inventory = state.get("inventory")
            if self._fight_receipts.failed and inventory and not inventory.get("uncertain_drops"):
                inventory["uncertain_drops"] = True
                changed = True
            changed = self._consume_fight(core_id, message, outer, detail) or changed
            pending = self._pending_fights[core_id]
            if mismatch and not pending.get("uncertain_rounds"):
                # A later receipt can contradict an earlier stage of this same
                # task. Keep the observed counts and costs, not a guessed repair.
                pending["uncertain_rounds"] = True
                for segment in pending.pop("segments", ()):
                    segment["uncertain_rounds"] = True
                    changed = True
            if message in (10000, 10002, 10004):
                if message == 10002 and not self._error and len(pending.get("segments", ())) == 1:
                    self._record_chain_time(pending)
                # Opt in only after the complete admitted chain. Older reports
                # lack per-settlement verification and stay observational.
                if (message == 10002 and not self._fight_receipts.failed and not self._error
                        and pending.get("yield_unit") and len(pending.get("segments", ())) == 1):
                    segment = pending["segments"][0]
                    if segment["status"] == "completed" and segment["sanity_known"]:
                        segment["yield_unit"] = pending["yield_unit"]
                self._pending_fights.pop(core_id)
        if message in (10000, 10002, 10004):
            if core_id in self._stock_steps:
                self._stock_steps.remove(core_id)
                inventory = state.get("inventory")
                if not self._stock_steps and inventory and inventory.pop("pending_batch", None):
                    changed = True
            plan = self._rotations.pop(core_id, None)
            verified = call.type != "Infrast" or call.task_id not in self._shift_warnings
            if core_id in self._task_issues:
                verified = False
            if call.type == "Award" and self.missing_evidence(call):
                verified = False
            if plan and verified and message == 10002 and self.account_verified and call.params.get("enable", True):
                self._completed_shifts[call.task_id] = plan
            self._succeeded[call.task_id] = verified and message == 10002 and call.type != "Depot"
            if call.type == "OperProgress" and (chain := self._progression.pop(core_id, None)):
                result = chain.result() if self._succeeded[call.task_id] else None
                row = {"run_id": self._run, "verified": result is not None}
                if result is not None:
                    self._verified_growth[call.task_id] = result
                    row.update(total=result["total"], reached=len(result["cleared"]), training=result["training"])
                state["progression_runs"] = [*state.get("progression_runs", []), row][-100:]
                changed = True
            if call.type == "OperBox":
                self._succeeded[call.task_id] = False
                if admitted and message == 10002 and self._recognition:
                    if self._recognition.finish(True):
                        self._roster_payloads.add(call.task_id)
                    # Ledger-only interval accounting historically accepts a native
                    # receipt, but the report still needs an actual roster.
                    if self._tools_root is None or call.task_id in self._roster_payloads:
                        self._pending_rosters.add(call.task_id)
            if call.task_id == self._switch_task:
                self._succeeded[call.task_id] = self.account_verified
            # Terminal events close this binding: no late subtask or duplicate
            # completion may consume another daily allowance or rotation.
            self._started.discard(core_id)
            self._bindings.pop(core_id, None)
        if depot_complete:
            # Commit the inventory and its eligibility date in one ledger write.
            completed = datetime.fromisoformat(state["inventory"]["updated_at"])
            day = game_day(self._profile.adb.client_type, completed).isoformat()
            self._save_userdata_date("userdata_sync", "Depot", day)
            self._succeeded[call.task_id] = True
        elif changed:
            self._save()

    def _record_chain_time(self, pending: dict[str, Any]) -> None:
        # The first settlement timestamp remains the ledger day anchor. Only a
        # single segment can be assigned the complete chain's elapsed time.
        segment = pending["segments"][0]
        start = pending.get("chain_start")
        if (not start or not segment["rounds"] or segment.get("uncertain_rounds")
                or segment["status"] != "completed"):
            return
        settled = datetime.fromisoformat(segment["started_at"])
        end = self._now()
        if (all(t.utcoffset() is not None for t in (start, settled, end))
                and start <= settled <= end and start < end):
            segment["chain_started_at"] = start.isoformat()
            segment["chain_ended_at"] = end.isoformat()

    def _consume_fight(self, core_id: int, message: int, outer: dict[str, Any], detail: dict[str, Any]) -> bool:
        pending = self._pending_fights.setdefault(core_id, {"medicine": 0, "expiring_medicine": 0, "stone": 0})
        what = outer.get("what")
        if message == 10001:
            pending["chain_start"] = self._now() if "chain_start" not in pending else None
            return False
        if subtask_abort(message, outer, monitored=self._batch.monitored) in ("battle_offline", "game_offline"):
            # The barrier will not admit a later terminal. Preserve observed
            # consumables now, without fabricating a round, sanity cost or drop.
            session = self._sessions.get(core_id)
            if session is None:
                session = self._report_session(core_id, str(self._bindings[core_id].params.get("stage") or "未结算"))
            self._flush_consumables(session, pending)
            session.update(status="failed", uncertain_rounds=True, sanity_known=False)
            pending.update(uncertain_rounds=True, yield_unit=0)
            return True
        if message == 20003 and what == "FightTimes":
            pending.pop("unpaired", None)
            # A replacement attempt must not inherit the rejected intent's cost.
            pending.pop("sanity_cost", None)
            pending.pop("series", None)
            series = detail.get("series", 1)
            if (type(detail.get("sanity_cost")) is int and detail["sanity_cost"] >= 0
                    and type(series) is int and 1 <= series <= 10):
                if "series" not in detail or "finished" in detail:
                    pending["yield_unit"] = 0
                pending["sanity_cost"] = detail["sanity_cost"]
                pending["series"] = series
            return False
        if message == 20003 and what == "UseMedicine":
            if reading := medicine_count(detail):
                count, expiring = reading
                pending["expiring_medicine" if expiring else "medicine"] += count
            return False
        if message == 20001 and outer.get("subtask") == "ProcessTask" and str(detail.get("task", "")).split("@")[-1] == "StoneConfirm":
            pending["stone"] += 1
            return False
        if message in (10000, 10002, 10004):
            session = self._sessions.get(core_id)
            if session is None and any(pending[key] for key in ("medicine", "expiring_medicine", "stone")):
                session = self._report_session(core_id, str(self._bindings[core_id].params.get("stage") or "未结算"))
            if session:
                self._flush_consumables(session, pending)
                if session.get("status") != "failed":
                    session["status"] = {10000: "failed", 10002: "completed", 10004: "stopped"}[message]
                return True
            return False
        if message != 20003 or what not in ("StageDrops", "StageQueueMissionCompleted"):
            return False
        if what == "StageQueueMissionCompleted":
            pending["yield_unit"] = 0
            stage = detail.get("stage_code")
            if not isinstance(stage, str) or not stage.strip():
                return False
            stage = stage.strip()
        else:
            pending["yield_unit"] = settled_unit(pending, detail, self._bindings[core_id].params.get("stage"))
            stage_info = detail.get("stage", {})
            previous = self._sessions.get(core_id, {})
            stage = str(stage_info.get("stageCode") or stage_info.get("stageId") or previous.get("stage") or "未知关卡") if isinstance(stage_info, dict) else str(stage_info)

        # A queue completion and its drop report can arrive in either order.
        # Pair only opposite receipt types for the same task and full stage code;
        # repeated StageDrops alone are separate rounds.
        unpaired = pending.setdefault("unpaired", {})
        receipt = unpaired.get(stage)
        if receipt and receipt[0] != what:
            _, session = unpaired.pop(stage)
        else:
            session = self._report_session(core_id, stage)
            unpaired[stage] = (what, session)
            series = pending.pop("series", 1)
            actual = max(1, int(detail.get("cur_times", series)))
            session["battles"] += actual
            session["rounds"] += 1
            cost = pending.pop("sanity_cost", None)
            if cost is not None:
                session["sanity"] += cost if actual == series else cost // series * actual
            else:
                session["sanity_known"] = False
            self._flush_consumables(session, pending)
        if what == "StageQueueMissionCompleted":
            if type(detail.get("stars")) is int:
                session["stars"] = detail["stars"]
            return True
        if type(detail.get("stars")) is int and 0 <= detail["stars"] <= 3:
            session["stars"] = detail["stars"]
        state = self._state()
        # drops 是单次结算；stats.quantity 是整段累计，绝不能相加。
        for drop in detail.get("drops", []):
            if not isinstance(drop, dict):
                raise ValueError("掉落回执格式无效")
            item_id = str(drop.get("itemId", ""))
            count = max(0, int(drop.get("quantity", 0)))
            if item_id:
                old = session["drops"].setdefault(item_id, {"name": drop.get("itemName", item_id), "quantity": 0})
                old["quantity"] += count
        if complete_drop_list(detail):
            session["drop_rounds"] += 1
        inventory = state.get("inventory", {})
        if inventory.get("trusted") and self.account_verified and not self._fight_receipts.failed:
            for stat in detail.get("stats", []):
                if not isinstance(stat, dict):
                    raise ValueError("掉落统计格式无效")
                item_id = str(stat.get("itemId", ""))
                if item_id:
                    items = inventory["items"]
                    # A delta alone does not establish the pre-fight stock.
                    if item_id not in items:
                        inventory.setdefault("unscanned_items", []).append(item_id)
                    items[item_id] = items.get(item_id, 0) + max(0, int(stat.get("addQuantity", 0)))
        return True

    def _report_session(self, core_id: int, stage: str) -> dict[str, Any]:
        session = self._sessions.get(core_id)
        if session is None or session["stage"] != stage or session["day"] != self._day():
            if session is not None:
                session["status"] = "continued"
            reports = self._state().setdefault("reports", [])
            session = {
                "id": uuid4().hex, "run_id": self._run, "day": self._day(),
                "stage": stage, "started_at": self._now().isoformat(), "battles": 0, "rounds": 0,
                "sanity": 0, "sanity_known": True, "medicine": 0, "expiring_medicine": 0,
                "stone": 0, "drops": {}, "drop_rounds": 0, "status": "running",
            }
            self._sessions[core_id] = session
            pending = self._pending_fights[core_id]
            if pending.get("uncertain_rounds"):
                session["uncertain_rounds"] = True
            else:
                pending.setdefault("segments", deque(maxlen=MAX_REPORT_SESSIONS)).append(session)
            reports.append(session)
            del reports[:-MAX_REPORT_SESSIONS]
        return session

    @staticmethod
    def _flush_consumables(session: dict[str, Any], pending: dict[str, Any]) -> None:
        for key in ("medicine", "expiring_medicine", "stone"):
            session[key] += pending[key]
            pending[key] = 0
