from __future__ import annotations

import asyncio
from contextlib import nullcontext, suppress
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from inspect import isawaitable
from pathlib import Path
from threading import Event
from typing import Any, Awaitable, Callable, Protocol

from . import yituliu_queue
from .adb_connection import connection_target
from .copilot_operbox import check_operbox_core, operbox_call
from .copilot_receipts import CopilotReceipts, numbered_jobs
from .callback_safety import TASK_ISSUES
from .custom_policy import RED_MODULES, YELLOW_MODULES
from .events import EventBus
from .execution_ledger import ExecutionLedger, profile_identity
from .storage import ProfileStore
from .fight_stages import LOWER_SUPPLIES, ORDINARY_STAGE, SUPPLY_CALENDAR
from .fight_targets import StockGoal, bind_stock_goals
from .fight_limits import FightLimit, LimitConflict, ReduceFight
from .host_commands import spawn_command, stop_redroid, validate_command
from .inventory import (
    inventory_context, inventory_medicine_days, inventory_paused, inventory_plan,
    inventory_reading, inventory_recheck, inventory_stage_closed, inventory_target_label, stock_with_dual_chips,
)
from .login_recovery import ChainReceipt, ScheduledLogin, monitored_chain
from .resource_paths import CLIENT_OPTIONS, normalize_client_type, resolve_maa_root
from .logs import MaaLogService
from .award_policy import bind_monthly_reviews, monthly_groups
from .mall_policy import bind_mall_reviews, has_daily_limit, mall_params
from .manual_review import ManualReview
from .mapper import TaskMappingError, profile_to_append_calls
from .models import AppendCall, BattleStopRequest, EventRecord, PostAction, Profile, RunnerStatus, TaskDefinition
from .options import (auto_supply_entries, generic_story_navigation, has_korean_blackflow_resources,
                      has_korean_switch_resources, has_red_module_entry, has_yellow_module_entry,
                      monthly_stores, story_navigation, supports_core_624)
from .queue_preview import queue_preview
from .queue_rules import (bind_shift_reviews, empty_scan_reason, game_day, roster_due, use_sync_for_period,
                          validate_compiled_calls, validate_queue_source)
from .recruit_calc import recruit_tags
from .roguelike_stop import BattleStop, battle_groups
from .run_duration import RunDeadline, RunDurationLimit
from .run_guard import ReviewRequired, RunGuard
from .run_reports import RunReports
from .run_safety import RunApprovals
from .startup_policy import (RunStopped, StartupRetryConfig, allow_post_action, configured_account,
                             run_startup_attempts, switching, validate_switch_context)


RunEventCallback = Callable[[str, dict[str, Any]], Awaitable[None]]
CommandRunner = Callable[[str, int], Any]
SleepRunner = Callable[[float], Any]
STARTUP_RETRY_PARAM_KEYS = {
    "auto_update_game",
    "startup_retry_times",
    "startup_retry_command_a",
    "startup_retry_wait_a_seconds",
    "startup_retry_command_b",
    "startup_retry_wait_b_seconds",
}
STARTUP_RETRY_COMMAND_TIMEOUT_SECONDS = 60
GAME_UPDATE_TIMEOUT_SECONDS = 30 * 60
LOGIN_RECOVERY_TIMEOUT_SECONDS = 5 * 60


@dataclass(frozen=True)
class CompiledQueue:
    calls: list[AppendCall]
    messages: list[str]
    before_dispatch: list[Callable[[], None]]
    source_dir: Path
    now: datetime
    stock_goals: dict[str, StockGoal]
    synced_day: str | None


def _userdata_sources(profile: Profile) -> dict[str, TaskDefinition]:
    return {f"{task.id}:{step}": task for task in profile.tasks if task.enabled and task.type == "UserDataUpdate"
            for step in ("depot", "operbox")}


def _check_core_features(calls: list[AppendCall], adapter: Any, *, connected: bool,
                         source: Path | None = None, client_type: str = "Official") -> str:
    """Validate v6.24 features of the calls that can actually be dispatched."""
    stages = set()
    sequential = False
    modules = False
    red_modules = False
    stores = set()
    kr_modes = set()
    for call in calls:
        if (call.type == "Roguelike" and call.params.get("theme") == "BlackFlow"
                and normalize_client_type(client_type) == "YoStarKR"):
            kr_modes.add(call.params["mode"])
        if (call.type == "StartUp" and call.params.get("client_type") == "YoStarKR"
                and call.params.get("account_name")
                and not has_korean_switch_resources(source or resolve_maa_root(adapter=adapter))):
            raise TaskMappingError("韩服换号缺少登录识别区域或账号列表导航，请先更新韩服资源。")
        if call.type == "Fight":
            stages.add(call.params.get("stage"))
            if call.params.get("use_remaining_sanity_stage"):
                stages.add(call.params.get("remaining_sanity_stage"))
        elif call.type == "DepotMaintain":
            stages.update(row["stage"] for row in call.params["targets"])
        elif call.type == "Award":
            stores.update(monthly_groups(call.params))
        elif call.type == "Custom":
            sequential |= call.params.get("sequential") is True
            names = call.params.get("task_names")
            modules |= isinstance(names, list) and YELLOW_MODULES in names
            red_modules |= isinstance(names, list) and RED_MODULES in names
    required = stages.intersection(SUPPLY_CALENDAR)
    numbered = {LOWER_SUPPLIES[s] for s in stages.intersection(LOWER_SUPPLIES)}
    story = False
    if source:
        for stage in stages:
            match = ORDINARY_STAGE.fullmatch(stage or "")
            if match and match[1] not in SUPPLY_CALENDAR:
                tasks = story_navigation(source, match[1])
                if stage not in tasks and generic_story_navigation(tasks, match[1]):
                    story = True
                    break
    if not any((required, numbered, story, sequential, modules, red_modules, stores, kr_modes)):
        return ""
    entries = auto_supply_entries(source) if source and (required or numbered) else set()
    if not required <= entries:
        raise TaskMappingError("资源关自动选关缺少对应的导航资源，请先更新资源，或改选带编号的关卡。")
    if not numbered <= entries:
        raise TaskMappingError("指定编号资源关缺少对应的导航资源，请更新资源后重试。")
    features = []
    if kr_modes:
        root = source or resolve_maa_root(adapter=adapter)
        if not all(has_korean_blackflow_resources(root, mode) for mode in kr_modes):
            raise TaskMappingError("韩服黑流树海缺少主题入口、地图导航或策略识别资源，请更新韩服资源后重试。")
        features.append("韩服黑流树海")
    if numbered:
        features.append("指定编号资源关")
    if story:
        features.append("活动普通关通用导航")
    if stores:
        if not stores <= monthly_stores(source or resolve_maa_root(adapter=adapter)):
            raise TaskMappingError("所选月度兑换缺少专用商店资源或完成节点，请更新资源后重试。")
        features.append("月度兑换")
    if required:
        features.append("资源关自动选关")
    if sequential:
        features.append("自定义任务顺序执行")
    if modules:
        if not has_yellow_module_entry(source or resolve_maa_root(adapter=adapter)):
            raise TaskMappingError("未找到黄票商店模组数据块的独立兑换入口，请更新资源后重试。")
        features.append("黄票兑换模组数据块")
    if red_modules:
        if not has_red_module_entry(source or resolve_maa_root(adapter=adapter)):
            raise TaskMappingError("缺少红票商店的独立模组入口或黄票防误购检查，请更新资源。")
        features.append("红票兑换模组数据块")
    message = "、".join(features) + "需要 MaaCore v6.24.0 或以上"
    # A cold scheduler may not have loaded MaaCore yet. Never load it for a
    # preview. Recheck the connected core before appending even the first task.
    from .maa_versions import MISSING_VERSION, read_core_version
    version = read_core_version(adapter, load_if_missing=False)
    if version == MISSING_VERSION and not connected:
        return message + "，连接后将再次检查版本。"
    if not supports_core_624(version):
        hint = "请更新核心或改选带编号的关卡。" if features == ["资源关自动选关"] else "请更新核心后重试。"
        raise TaskMappingError(message + "，" + hint)
    return ""


class BattleStopped(Exception):
    """A requested stop whose isolated native chain already drained."""


class MaaAdapter(Protocol):
    supports_switch_receipts: bool

    @property
    def task_chain_status(self) -> str | None: ...

    @property
    def is_connected(self) -> bool: ...

    async def connect(self, profile: Profile) -> bool: ...

    async def append_task(self, call: AppendCall) -> int: ...

    async def start(self, wait: bool = True) -> bool: ...

    async def stop(self) -> bool: ...


class DryRunMaaAdapter:
    supports_switch_receipts = False

    def __init__(self) -> None:
        self._connected = False

    @property
    def task_chain_status(self) -> str | None:
        return "Completed"

    @property
    def is_connected(self) -> bool:
        return self._connected

    async def connect(self, profile: Profile) -> bool:
        await asyncio.sleep(0.05)
        self._connected = True
        return True

    async def connect_for_game_update(self, profile: Profile) -> bool:
        return await self.connect(profile)

    def task_completed(self, task_id: int) -> bool:
        return self.task_chain_status == "Completed"

    async def append_task(self, call: AppendCall) -> int:
        await asyncio.sleep(0.02)
        return abs(hash((call.task_id, call.type))) % 100000 + 1

    async def start(self, wait: bool = True) -> bool:
        await asyncio.sleep(0.1)
        return True

    async def stop(self) -> bool:
        await asyncio.sleep(0.02)
        return True


class MaaRunnerService:
    def __init__(
        self,
        adapter: MaaAdapter,
        events: EventBus,
        log_service: MaaLogService | None = None,
        *,
        userdata_state_path: Path | None = None,
        run_event_callback: RunEventCallback | None = None,
        task_timeout_minutes: int = 0,
        command_runner: CommandRunner | None = None,
        sleep: SleepRunner | None = None,
        ledger: ExecutionLedger | None = None,
        guard: RunGuard | None = None,
        profile_store: ProfileStore | None = None,
    ) -> None:
        self._adapter = adapter
        self._events = events
        self._logs = log_service or MaaLogService(events)
        self._status = RunnerStatus()
        self._profile: Profile | None = None
        self._profile_store = profile_store
        self._growth_binding: tuple[str, set[str]] | None = None
        self._inventory_skips: list[tuple[dict, dict[int, int]]] = []
        self._task: asyncio.Task[None] | None = None
        self._stop_requested = False
        self._host_only = False
        self._post_action: PostAction = PostAction()
        self._userdata_state_path = userdata_state_path
        self._run_event_callback = run_event_callback
        self._task_timeout_minutes = max(0, int(task_timeout_minutes))
        self._timed_out = False
        self._command_runner = command_runner
        self._sleep = sleep
        self._stop_wakeup = asyncio.Event()
        self.ledger = ledger if ledger is not None and ledger.available else None
        self.reports = RunReports(ledger.path.with_name("run_history.json") if ledger else None, events)
        self._run_had_errors = False
        self._partial_warning = ""
        self._appended_work = False
        self._last_close: tuple[str, int] | None = None
        self._ownership = asyncio.Lock()
        self._switching = False
        self._maintenance = False
        self._fight_limits: dict[int, FightLimit] = {}
        self._adjustable: dict[str, AppendCall] = {}
        self._battle_ids: set[str] = set()
        self._battle: BattleStop | None = None
        self._deadline: RunDeadline | None = None
        self._battle_wait = False
        self._shutting_down = False
        self._approvals = RunApprovals()
        self._external_reserved = False
        self._external_task: asyncio.Task[None] | None = None
        self.guard = guard or RunGuard()
        self._stop_tasks: set[asyncio.Task[None]] = set()
        self._stop_lock = asyncio.Lock()
        self._stop_unconfirmed = False
        if self.guard.blocked:
            self._announce_review()

    def set_run_event_callback(self, callback: RunEventCallback | None) -> None:
        self._run_event_callback = callback

    def set_task_timeout_minutes(self, minutes: int) -> None:
        self._task_timeout_minutes = max(0, int(minutes))

    @property
    def task_timeout_minutes(self) -> int:
        return self._task_timeout_minutes

    def status(self) -> RunnerStatus:
        battle = self._active_battle()
        return self._status.model_copy(update={"review": self.guard.review(idle=self._review_ready()),
                                               "duration_remaining_seconds": self._deadline.remaining() if self._deadline else None,
                                               "battle_stop": battle.view() if battle else None,
                                               "start_token": self.guard.start_token})

    def _active_battle(self) -> BattleStop | None:
        if (self._status.state == "Running" and not self._stop_requested and not self._timed_out
                and not self._switching and not self.guard.blocked and not getattr(self._adapter, "uncertain_reason", None)):
            return self._battle
        return None

    def stop_after_battle(self, request: BattleStopRequest) -> RunnerStatus:
        battle = self._active_battle()
        if not battle or request.run_id != self._status.run_id:
            raise ValueError("当前没有可等待的肉鸽战斗，请刷新运行状态。")
        if battle.request(request.battle_id):
            self._battle_wait = True
            self._logs.append("等待本场战斗结束后停止，最多等待 10 分钟。仍可立即停止。", color_key="WarningLogBrush")
        return self.status()

    def _interrupt_battle(self, core_id: int, timeout: bool) -> None:
        battle = self._active_battle()
        if battle and battle.core_id == core_id:
            self._status.state = "Stopping"
            self._adapter.request_battle_stop(core_id)
            self._logs.append("已等待 10 分钟，正在停止。" if timeout else "本场战斗结束，正在停止。")

    def _active_limit(self, identity: str, run_id: str):
        if (not self._fight_limits or self._status.state != "Running" or self._status.run_id != run_id
                or self._stop_requested or self._timed_out or self.guard.blocked or self._switching):
            return None
        active = [(key, item) for key, item in self._fight_limits.items()
                  if self.reports.running_fight(run_id, identity, key)]
        return active[0] if len(active) == 1 else None

    def fight_limit_view(self, identity: str, run_id: str) -> dict | None:
        active = self._active_limit(identity, run_id)
        return active[1].view() if active and not active[1].busy else None

    async def reduce_fight(self, identity: str, request: ReduceFight) -> None:
        active = self._active_limit(identity, request.run_id)
        if not active:
            raise LimitConflict("本轮没有可调整的普通作战，请刷新摘要。")
        key, item = active
        params = item.reduced(request)
        item.busy = True

        def current():
            match = self._active_limit(identity, request.run_id)
            return match is not None and match[0] == key and match[1] is item

        try:
            accepted = await self._adapter.reduce_fight(key, params, current)
            if accepted is not True or not current():
                raise LimitConflict("未确认核心接受调整，请核对任务状态。")
            if request.times < item.view()["times"]:
                self.reports.reduce_fight_limit(key, request.times)
                if self.ledger:
                    self.ledger.reduce_fight_limit(key, request.times)
            if replacement := FightLimit.offer(params):
                self._fight_limits[key] = replacement
            count = "不限" if request.times in (99999, 2147483647) else f"{request.times} 次"
            self._logs.append(f"核心已接受本轮作战上限调整，作战次数 {count}，普通药剂最多 {request.medicine} 个。")
        except LimitConflict:
            raise
        except Exception:
            raise LimitConflict("调整结果未确认，已停用本项调整，请核对任务状态。") from None
        finally:
            # Never retry or restore the previous cap after an ambiguous native call.
            if self._fight_limits.get(key) is item:
                self._fight_limits.pop(key)

    def _review_ready(self) -> bool:
        return (not self.is_running() and not self._stop_unconfirmed
                and getattr(self._adapter, "restart_required", False) is not True)

    def acknowledge_review(self, review_id: str) -> RunnerStatus:
        self.guard.acknowledge(review_id, idle=self._review_ready())
        self._events.publish(EventRecord.now("runner.review.cleared", "复核已确认，未重试任何任务。"))
        return self.status()

    def _announce_review(self) -> None:
        self._approvals = RunApprovals()
        message = "执行结果待复核，已暂停启动新任务。核查设备和消耗后，请在一键长草解除保护。"
        if getattr(self._adapter, "restart_required", False) is True:
            message = "已暂停启动新任务。请重启 Web 服务，核查设备和消耗后在一键长草解除保护。"
        self._logs.append(message, color_key="WarningLogBrush", split_mode="Both")
        self._events.publish(EventRecord.now("runner.review", message, level="warning"))

    def _settle_execution(self) -> None:
        # An HTTP stop may still be running after the queue coroutine returns.
        if self._ownership.locked() or self._stop_tasks:
            return
        self._logs.set_queue()
        self.guard.finish()
        self.reports.finish(self._status.state, self.guard.review(idle=True), partial=self._run_had_errors)
        if self.guard.blocked:
            self._announce_review()

    def _execution_done(self, task: asyncio.Task[None]) -> None:
        self._host_only = False
        if task.cancelled() or task.exception() is not None:
            self.guard.protect("cancelled" if task.cancelled() else "unknown")
            self._external_reserved = False
            self._status.state = "Failed"
            self._status.last_error = "执行被中断，结果待复核。"
        self._ownership.release()
        self._settle_execution()

    def _external_done(self, task: asyncio.Task[None], started: asyncio.Future[dict[str, Any]]) -> None:
        self._execution_done(task)
        if not started.done():  # even cancellation before the coroutine's first instruction
            started.set_exception(ReviewRequired("外部任务中断，启动结果未确认。"))

    async def _issue_stop(self) -> None:
        async with self._stop_lock:
            try:
                if not await self._adapter.stop():
                    raise RuntimeError("停止未获确认。")
            except Exception as exc:
                self._stop_unconfirmed = True
                self.guard.protect("stop_failed")
                message = "核心未确认停止。请先检查设备并重启服务，随后复核运行结果。"
                self._events.publish(EventRecord.now("runner.stop_failed", message, level="error"))
                raise ReviewRequired(message) from exc

    def _stop_done(self, task: asyncio.Task[None]) -> None:
        self._stop_tasks.discard(task)
        if task.cancelled():
            self._stop_unconfirmed = True
            self.guard.protect("stop_failed")
        else:
            task.exception()  # also consume errors if the HTTP caller disconnected
        self._settle_execution()

    def _begin_adapter_stop(self) -> asyncio.Task[None] | None:
        if self._host_only:
            return None
        task = asyncio.create_task(self._issue_stop())
        self._stop_tasks.add(task)
        task.add_done_callback(self._stop_done)
        return task

    async def _stop_adapter(self) -> None:
        if task := self._begin_adapter_stop():
            await asyncio.shield(task)

    async def _cleanup_after_error(self) -> None:
        with suppress(ReviewRequired):
            await self._stop_adapter()
        with suppress(ReviewRequired):
            self.guard.check_adapter(self._adapter)

    def profile(self) -> Profile | None:
        return self._profile.model_copy(deep=True) if self._profile is not None else None

    @property
    def log_service(self) -> MaaLogService:
        return self._logs

    @property
    def adapter(self) -> MaaAdapter:
        return self._adapter

    @property
    def events(self) -> EventBus:
        return self._events

    def set_adapter(self, adapter: MaaAdapter) -> None:
        self.guard.check()
        if self.is_running():
            raise RuntimeError("Cannot change adapter while a run is in progress.")
        self._adapter = adapter

    @property
    def post_action(self) -> PostAction:
        return self._post_action.model_copy()

    def set_post_action(self, action: PostAction) -> PostAction:
        self._post_action = action.model_copy()
        return self.post_action

    async def _claim(self) -> None:
        # Fail fast rather than queueing requests that may no longer be safe later.
        self.guard.check()
        if self.is_running():
            raise RuntimeError("Runner is busy.")
        await self._ownership.acquire()

    def _compile_queue(self, profile: Profile, manual: ManualReview | None = None,
                       context: Profile | None = None, *, preview_at: datetime | None = None) -> CompiledQueue:
        validate_queue_source(profile)
        source_dir = resolve_maa_root(adapter=self._adapter)
        now = preview_at.astimezone(timezone.utc) if preview_at is not None else datetime.now(timezone.utc)
        messages: list[str] = []
        before_dispatch: list[Callable[[], None]] = []
        if any(t.enabled and t.type in ("Mall", "Award") for t in profile.tasks):
            if manual and "profile" in manual.request:
                context = Profile.model_validate(manual.request["profile"])
            if context and profile_identity(context) != profile_identity(profile):
                raise ValueError("信用或奖励任务的连接、区服或账号已变化，请先核实并保存配置。")
        try:
            calls = profile_to_append_calls(
                profile, state_path=None if self.ledger else self._userdata_state_path,
                source_dir=source_dir, report_stage=messages.append, defer_save=before_dispatch, now_utc=now,
                credit_context=context,
            )
        except TaskMappingError:
            raise
        except (TypeError, AttributeError, ValueError, KeyError, OverflowError) as exc:
            # Built-in conversion errors can contain raw values from private parameters.
            raise ValueError("任务参数格式无效，请检查数值、列表和开关。") from exc
        goals = {}
        if manual:
            calls, goals = bind_stock_goals(calls, manual.request.get("overrides", []),
                                             lambda item: self.ledger.stock_reading(profile, item) if self.ledger else None)
            for goal in goals.values():
                if not goal.gap:
                    messages.append(goal.describe())
        validate_compiled_calls(profile, calls, has_ledger=self.ledger is not None)
        if any(c.type == "Yituliu" for c in calls):
            original = (Profile.model_validate(manual.request["profile"])
                        if manual and "profile" in manual.request else context)
            if original and profile_identity(original) != profile_identity(profile):
                raise ValueError("自动同步的配置、设备、区服或账号已变化，请核实后重新保存。")
        if any(c.type == "Award" and monthly_groups(c.params) for c in calls):
            bind_monthly_reviews(calls, self.ledger.planning_state(profile) if self.ledger else {},
                                 game_day(profile.adb.client_type, now).isoformat()[:7], messages,
                                 available=bool(self.ledger and self.ledger.available))
        if note := _check_core_features(calls, self._adapter, source=source_dir, connected=False,
                                        client_type=profile.adb.client_type):
            messages.append(note)
        if any(c.type == "Mall" for c in calls):
            bind_mall_reviews(calls, self.ledger.planning_state(profile) if self.ledger else {},
                              game_day(profile.adb.client_type, now).isoformat(),
                              available=bool(self.ledger and self.ledger.available))
        if self.ledger and any(c.type == "Infrast" and c.params.get("mode") == 10000 for c in calls):
            bind_shift_reviews(calls, self.ledger.planning_state(profile), source_dir, now,
                               available=self.ledger.available, profile=profile)
        # Preview and credential preflight must see the same identity-scoped record.
        # Re-evaluate at dispatch in case another scan or a server reset intervened.
        synced_day = None
        if self.ledger and any(t.enabled and t.type == "UserDataUpdate" and use_sync_for_period(t.params)
                               for t in profile.tasks):
            synced_day = self.ledger.roster_sync_day(profile, now)
        return CompiledQueue(calls, messages, before_dispatch, source_dir, now, goals, synced_day)

    def preview(self, profile: Profile, *, manual: ManualReview | None = None,
                context_profile: Profile | None = None, at: datetime | None = None) -> dict[str, Any]:
        # Only a server-resolved calendar occurrence can override the preview
        # clock; no manual review, approval or actual run accepts that instant.
        if at is not None and (at.utcoffset() is None or manual is not None or context_profile is not None):
            raise ValueError("定时试算需要带时区的独立时刻。")
        profile = profile.model_copy(deep=True)
        plan = self._compile_queue(profile, manual, context_profile, preview_at=at)
        action = self._manual_action(manual) if manual else self._post_action
        return self._describe_queue(profile, plan, action, manual)

    def _manual_action(self, manual: ManualReview) -> PostAction:
        # A one-off choice can suppress the global action, never supply a new
        # command. Hold this value on the execution task, not shared settings.
        return PostAction() if manual.request["post_action"] == "none" else self.post_action

    def _switch_blocker(self, calls: list[AppendCall]) -> str:
        if switching(calls) and getattr(self._adapter, "supports_switch_receipts", False) is not True:
            return "当前适配器不能确认换号回执（含模拟模式），仅可预检。"
        return ""

    def sync_available(self, identity: str) -> bool:
        return bool(self.ledger and self.ledger.tools_root is not None
                    and not isinstance(self._adapter, DryRunMaaAdapter) and yituliu_queue.available(identity))

    def _queue_blocker(self, profile: Profile, plan: CompiledQueue) -> str:
        calls = plan.calls
        if any(c.type == "Yituliu" for c in calls):
            if isinstance(self._adapter, DryRunMaaAdapter):
                return "模拟模式不会请求一图流，请切回游戏识别或仅预检。"
            sources = _userdata_sources(profile)
            day = game_day(profile.adb.client_type, plan.now).isoformat()
            reads = [sources[c.task_id].params for c in calls if c.type == "Yituliu"]
            due = any(not use_sync_for_period(p) or roster_due(plan.synced_day, day, p["trigger_interval"])
                      for p in reads)
            if due and not self.sync_available(profile_identity(profile)):
                return yituliu_queue.UNAVAILABLE
        return self._switch_blocker(calls)

    @staticmethod
    def _queue_limit(profile: Profile, manual: ManualReview | None) -> RunDurationLimit | None:
        # An override replaces both fields. Never inherit permission to run
        # a post-action from a different time limit.
        return (manual.duration_limit if manual else None) or profile.duration_limit

    def _describe_queue(self, profile: Profile, plan: CompiledQueue, action: PostAction,
                        manual: ManualReview | None) -> dict[str, Any]:
        # In particular, do not prepare on the live ledger or touch pending approvals.
        state = self.ledger.planning_state(profile) if self.ledger else {}
        preview = queue_preview(profile, plan.calls, state=state, source_dir=plan.source_dir,
                                now=plan.now, messages=plan.messages, post_action=action, stock_goals=plan.stock_goals,
                                synced_day=plan.synced_day)
        if blocker := self._queue_blocker(profile, plan):
            preview["blocker"] = blocker
            preview["warnings"].append(blocker)
        if limit := self._queue_limit(profile, manual):
            origin = "本次" if manual and manual.request.get("duration_limit") else "配置"
            note = f"{origin}运行时长上限 {limit.minutes} 分钟，从首项启动后计时。到点停止，肉鸽按设置等待当前战斗。"
            if limit.execute_post_actions and action.type != "none":
                if action.type == "run_command" and action.command_stop_policy != "manual":
                    note += "命令未明确允许手动停止后执行，到点跳过。"
                else:
                    note += "确认停止且符合执行条件时，执行所选后置动作。"
            else:
                note += "到点不执行后置动作。"
            preview["warnings"].append(note)
        if manual:
            return manual.describe(preview=preview, calls=plan.calls, action=action)
        return preview

    async def run(self, profile: Profile, *, context_profile: Profile | None = None,
                  confirmation: str | None = None, force_start: bool = False,
                  before_claim: Callable[[], None] | None = None, manual: ManualReview | None = None,
                  schedule: dict | None = None, remote: bool = False) -> RunnerStatus:
        self.guard.check()
        if self._maintenance or self._switching or (self.is_running() and not force_start):
            raise RuntimeError("Runner is busy.")
        # Validate before interrupting a live run. Freeze the exact approved queue,
        # including stage fallback and day-dependent plans, across any await below.
        profile = profile.model_copy(deep=True)
        context = context_profile.model_copy(deep=True) if context_profile is not None else profile
        if context_profile is not None:
            validate_switch_context(profile, context)
            if configured_account(profile) != configured_account(context):
                raise ValueError("唤醒账号与执行记录来源不一致。")
        plan = self._compile_queue(profile, manual, context)
        calls = plan.calls
        if (remote or schedule is not None) and any(c.type == "Award" and monthly_groups(c.params) for c in calls):
            raise ValueError("月度兑换仅限手动确认，不能定时或远程执行。")
        if remote and any(c.type == "Yituliu" for c in calls):
            raise ValueError("远程任务不能触发一图流自动同步。")
        if blocker := self._queue_blocker(profile, plan):
            raise ValueError(blocker)
        reviewed_action = self.post_action
        if manual:
            if force_start or context_profile is not None or confirmation is None:
                raise ValueError("临时队列只能由当前页面直接确认执行。")
            reviewed_action = self._manual_action(manual)
            manual.verify(self._describe_queue(profile, plan, reviewed_action, manual))
        limit = self._queue_limit(profile, manual)
        approved_profile = profile if limit == profile.duration_limit else profile.model_copy(update={"duration_limit": limit})
        self._approvals.check(approved_profile, calls, confirmation or "", interactive=confirmation is not None)
        if self.is_running():
            if not calls or (self._external_reserved and not self._external_task):
                raise RuntimeError("Runner is busy.")
            self._switching = True
            try:
                await self.stop()
                await asyncio.wait_for(self.wait_for_completion(), timeout=30)
            except TimeoutError as exc:
                self.guard.protect("timeout")
                raise RuntimeError("未确认旧任务退出，拒绝强制启动。") from exc
            finally:
                self._switching = False
            if before_claim is not None:
                before_claim()
                # Recompile an unattended queue only: the old run may just have
                # advanced a daily limit, a shift, or the current game day.
                plan = self._compile_queue(profile, context=context)
                calls = plan.calls
                if blocker := self._queue_blocker(profile, plan):
                    raise ValueError(blocker)
                self._approvals.check(profile, calls, "", interactive=False)
                if not calls:
                    raise ValueError("停止旧任务后已无可执行项，未启动。")
        await self._claim()
        try:
            run_id = self.guard.begin()
            self._stop_requested = False
            self._stop_wakeup.clear()
            self._shutting_down = False
            self._timed_out = False
            self._profile = context
            self._host_only = bool(calls) and all(c.type == "Yituliu" for c in calls)
            self._run_had_errors = False
            self._partial_warning = ""
            self._appended_work = False
            self._last_close = None
            self._logs.clear()
            self._logs.set_queue(profile.tasks)
            self._logs.append(_build_resource_log(), color_key="TraceLogBrush")
            for warning in plan.messages:
                self._logs.append(warning, color_key="WarningLogBrush")
            self._status = RunnerStatus(state="Connecting", current_profile=profile.name, run_id=run_id)
            self._growth_binding = None
            if manual is None and not remote and (schedule is None or schedule.get("mode") == "follow"):
                self._bind_growth(profile, context)
            source = ("scheduled" if schedule is not None else "remote" if remote else "manual" if manual
                      else "single" if context_profile is not None else "queue")
            self._fight_limits.clear()
            self._adjustable = ({c.task_id: c for c in calls if c.type == "Fight" and c.task_id not in plan.stock_goals}
                                if source in ("manual", "single", "queue") and callable(getattr(self._adapter, "reduce_fight", None))
                                else {})
            self._battle_wait = False
            self._battle_ids = ({t.id for t in profile.tasks if t.enabled and t.type == "Roguelike"
                                 and t.params.get("delay_abort") is True}
                                if callable(getattr(self._adapter, "request_battle_stop", None)) else set())
            self.reports.begin(run_id, profile_identity(context), game_day(context.adb.client_type, datetime.now(timezone.utc)).isoformat(),
                               calls, tasks=profile.tasks, source=source, schedule=schedule,
                               post_action=not self._host_only and reviewed_action.type != "none",
                               simulated=isinstance(self._adapter, DryRunMaaAdapter))
            login = None
            if (schedule is not None and not remote and manual is None and context_profile is None
                    and confirmation is None and self.ledger and not isinstance(self._adapter, DryRunMaaAdapter)
                    and callable(getattr(self._adapter, 'task_completed', None))):
                login = ScheduledLogin.for_queue(profile, calls, plan.now)
            self._task = asyncio.create_task(self._run_profile(profile, plan, reviewed_action, login=login, limit=limit))
        except BaseException:
            self._host_only = False
            self._ownership.release()
            self._settle_execution()
            raise
        self._task.add_done_callback(self._execution_done)
        return self.status()

    def is_running(self) -> bool:
        return self._maintenance or self._switching or self._ownership.locked() or bool(self._stop_tasks)

    def begin_maintenance(self) -> bool:
        # Synchronous event-loop reservation: no gap before the worker is scheduled.
        if self.is_running() or self.guard.blocked:
            return False
        self._maintenance = True
        return True

    def end_maintenance(self) -> None:
        self._maintenance = False

    async def wait_for_completion(self) -> RunnerStatus:
        status = self._status
        task = self._external_task if self._external_reserved else self._task
        if task:
            await asyncio.shield(task)
        return status.model_copy(update={"review": self.guard.review(idle=self._review_ready())})

    async def capture_image(self, profile: Profile) -> bytes | None:
        self.guard.check()
        if self._maintenance:
            raise RuntimeError("核心维护期间不能截图。")
        getter = getattr(self._adapter, "capture_image", None)
        if getter is None:
            raise RuntimeError("当前适配器不支持截图")
        target = connection_target(profile.adb)
        matched = self._adapter.is_connected and getattr(self._adapter, "connection_target", None) == target
        if self.is_running():
            if not matched:
                raise RuntimeError("当前运行连接与远控配置不同或尚未连接，无法截图")
            return await getter()
        await self._claim()
        self._external_task = None
        self._external_reserved = True
        try:
            if not matched:
                await self._connect(profile)
            return await getter()
        finally:
            self._external_reserved = False
            self._ownership.release()

    async def run_external(self, profile: Profile | None, call: AppendCall, *,
                           confirmation: str | None = None, remote: bool = False,
                           operbox: Callable[[], bytes] | None = None) -> dict[str, Any]:
        # 在首次 await 之前占用，同样保护连接/追加期间，不能只检查 Core.running。
        self.guard.check()
        if self.is_running():
            raise RuntimeError("已有任务正在运行，请先停止。")
        if profile is None and (not self._adapter.is_connected or getattr(self._adapter, "connection_target", None)):
            raise RuntimeError("没有可用的配置，无法连接 Android 设备。")
        context = profile or self._profile
        if context is not None:
            validate_switch_context(None, context)
        if call.type in ("Yituliu", "UserDataUpdate"):
            raise ValueError("更新用户数据必须通过配置队列执行。")
        if call.type == "StartUp":
            raise ValueError("开始唤醒必须通过配置队列执行。")
        if call.type == "Copilot" and ("operbox_data_path" in call.params or "operbox_version" in call.params):
            raise ValueError("请通过作业核对选择一图流练度。")
        if operbox and (remote or profile is None or call.type != "Copilot" or call.params.get("formation") is not True):
            raise ValueError("辅助编队仅支持手动核对的普通自动编队作业。")
        if call.type == "Roguelike":
            raise ValueError("自动肉鸽须经配置队列核对主题、区服与探索次数。")
        if call.type in ("OperProgress", "DepotMaintain"):
            raise ValueError("干员培养和库存保持须经配置队列核对计划与消耗。")
        if call.type == "Mall":
            raise ValueError("信用收支须通过配置队列校验关卡和每日限次。")
        if call.type == "Award" and monthly_groups(call.params):
            raise ValueError("月度兑换须通过配置队列核对账号、商店和当月回执。")
        if call.type == "Custom":
            _check_core_features([call], self._adapter, connected=False)
        self._approvals.check(profile, [call], confirmation or "", interactive=confirmation is not None)
        target = profile.model_copy(deep=True) if profile else None
        status = RunnerStatus(state="Connecting", current_profile=profile.name if profile else None,
                              current_task=call.task_id, total_tasks=1,
                              copilot=call.type in ("Copilot", "SSSCopilot", "ParadoxCopilot"))
        started: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        await self._claim()
        try:
            status.run_id = self.guard.begin()
            self._run_had_errors = False
            self._partial_warning = ""
            if target is not None:
                source = "remote" if remote else "copilot" if status.copilot else "tool"
                self.reports.begin(status.run_id, profile_identity(target), game_day(target.adb.client_type, datetime.now(timezone.utc)).isoformat(),
                                   [call], source=source, simulated=isinstance(self._adapter, DryRunMaaAdapter))
            self._external_task = asyncio.create_task(self._run_external(target, call, started, operbox))
        except BaseException:
            self._ownership.release()
            self._settle_execution()
            raise
        self._external_reserved = True
        self._stop_requested = False
        self._profile = target
        self._status = status
        job = self._external_task
        job.add_done_callback(lambda task: self._external_done(task, started))
        try:
            return await asyncio.shield(started)
        except asyncio.CancelledError:
            # A cancelled HTTP handshake is not a stop for any subsequent job.
            if not job.done() and self._external_task is job:
                self._stop_requested = True
                if self._status.state == "Running":
                    await self._cleanup_after_error()
            await asyncio.shield(job)
            if started.done() and not started.cancelled():
                started.exception()
            raise

    async def _run_external(self, profile: Profile | None, call: AppendCall, started: asyncio.Future[dict[str, Any]],
                            operbox: Callable[[], bytes] | None = None) -> None:
        ledger_active = self.ledger is not None and profile is not None
        try:
            if ledger_active:
                self.ledger.begin(profile, run_id=self._status.run_id)
            if profile is not None:
                await self._connect(profile)
            if self._stop_requested:
                raise RunStopped("任务已停止。")
            if call.type == "Custom":
                _check_core_features([call], self._adapter, connected=True)
            data = None
            if operbox:
                check_operbox_core(self._adapter, connected=True)
                data = await asyncio.to_thread(operbox)
                if self._stop_requested:
                    raise RunStopped("任务已停止。")
            task_id = await self._append_call(call, operbox=data)
            if self._stop_requested:
                raise RunStopped("任务已停止。")
            if ledger_active:
                self.ledger.dispatch_batch()
                if call.type in ("Recruit", "OperBox"):
                    self.ledger.dispatch_recognition(task_id)

            def announce_start() -> None:
                self._status.state = "Running"
                self._status.appended_tasks = 1
                receipt = {"ok": True, "task_id": task_id}
                if self._status.copilot:
                    receipt.update(run_id=self._status.run_id, current_profile=self._status.current_profile)
                started.set_result(receipt)

            total = 0 if isinstance(self._adapter, DryRunMaaAdapter) else numbered_jobs(call)
            receipts = CopilotReceipts(self._status, task_id, total, self.reports.copilot_progress) if total else None
            try:
                async with asyncio.timeout(self._task_timeout_minutes * 60 or None):
                    with self._events.listening(receipts.observe) if receipts else nullcontext():
                        status = await self._execute_native(started=announce_start)
            except TimeoutError as exc:
                self.guard.protect("timeout")
                raise ReviewRequired("执行超时，结果待复核。") from exc
            if not started.done():
                raise RunStopped("任务已停止。")
            if ledger_active:
                publication = self._finish_recognition(status) if call.type in ("Recruit", "OperBox") else ""
                reason = publication or self.ledger.missing_evidence(call)
                self.reports.evidence(call.task_id, reason)
                if call.type == "Infrast" and reason and status == "Completed":
                    self._status.last_error = self.ledger.shift_warning(call.task_id)
                    status = "Partial"
                if reason == "storage_error":
                    self._status.last_error = "识别历史或周期写入失败，请检查存储。"
                    status = "Failed"
            progress = self._status.copilot_progress
            if progress and status == "Completed" and len(progress.cleared) < progress.total:
                self.reports.evidence(call.task_id, "missing_receipt")
                self._status.last_error = (f"作业列表仅确认通关 {len(progress.cleared)}/{progress.total}，"
                                           "请核对其余关卡的结算结果后再运行。")
                self._logs.append(self._status.last_error, color_key="WarningLogBrush")
                status = "Partial"
            self._status.state = status
            self._status.current_task = None
            self._events.publish(EventRecord.now("tool.finished", status))
        except asyncio.CancelledError:
            self.guard.protect("cancelled")
            await self._cleanup_after_error()
            if not started.done():
                started.set_exception(ReviewRequired("外部任务被中断，结果待复核。"))
            raise
        except Exception as exc:
            # Always settle the start handshake, even on an unexpected adapter error.
            await self._cleanup_after_error()
            self._stop(str(exc)) if isinstance(exc, RunStopped) else self._fail(str(exc))
            if not started.done():
                started.set_exception(exc)
        finally:
            if ledger_active:
                self.ledger.end()
            self._external_reserved = False

    async def stop(self) -> RunnerStatus:
        # An idle stop must not race a subsequent start or stop a capture-only lease.
        if (not self._ownership.locked() or (self._external_reserved and self._external_task is None)
                or self._status.state in ("Stopped", "Failed", "Completed")):
            return self.status()
        if self._deadline:
            self._deadline.close()
            self._deadline.allow_post = False
            # An immediate stop cancels pending post-actions, but need not
            # send a second stop while the first one is still in flight.
            if self._stop_requested and self._deadline.stop_task:
                await asyncio.shield(self._deadline.stop_task)
                return self.status()
        self._mark_stopping()
        await self._stop_adapter()
        return self.status()

    def _mark_stopping(self) -> None:
        self._stop_requested = True
        self._stop_wakeup.set()
        if self._battle:
            self._battle.close()
        self._status.state = "Stopping"
        self._logs.append("正在停止……", color_key="WarningLogBrush", split_mode="Before")
        self._events.publish(EventRecord.now("runner.stopping", "Stop requested."))

    def _deadline_reached(self, deadline: RunDeadline) -> None:
        # Consume synchronously on the owning loop. A delayed coroutine must
        # never be able to issue a stop against the next run or its post-action.
        if (deadline is not self._deadline or not self._ownership.locked() or self._stop_requested
                or self._timed_out or self._battle_wait or self._shutting_down or self._switching
                or self._status.state not in ("Running", "Connecting", "AppendingTasks")):
            return
        deadline.reached = True
        deadline.allow_post = deadline.limit.execute_post_actions and self._status.state == "Running"
        message = f"已达到运行时长上限（{deadline.limit.minutes} 分钟），停止本轮任务。"
        self._logs.append(message, color_key="WarningLogBrush")
        self._events.emit("runner.duration_limit", message, level="warning")
        battle = self._active_battle()
        if battle and (view := battle.view()) and battle.request(view.battle_id):
            self._battle_wait = True
            self._logs.append("等待本场战斗结束后停止，最多等待 10 分钟。仍可立即停止。", color_key="WarningLogBrush")
            return
        self._mark_stopping()
        deadline.stop_task = self._begin_adapter_stop()

    async def shutdown(self) -> None:
        self._shutting_down = True
        if self._stop_tasks:
            await asyncio.gather(*self._stop_tasks, return_exceptions=True)
        if self._external_reserved:
            await self.stop()
            if self._external_task:
                await self._external_task
        task = self._task
        if task is None or task.done():
            return
        if self._status.state != "Stopping":
            await self.stop()
        with suppress(Exception):
            await task

    def _skip_scan(self, call: AppendCall, reason: str) -> None:
        self.reports.skip(call.task_id, "not_due")
        target = {"Depot": "仓库识别", "Yituliu": "一图流同步"}.get(call.type, "干员箱识别")
        self._logs.append(f"跳过{target}：{reason}。")

    async def _run_profile(self, profile: Profile, plan: CompiledQueue,
                           reviewed_action: PostAction, *, login: ScheduledLogin | None = None,
                           limit: RunDurationLimit | None = None) -> None:
        calls = plan.calls
        self._deadline = RunDeadline(limit, self._deadline_reached) if limit else None
        run_post_action = True
        try:
            for task in profile.tasks:
                if task.enabled and task.type == "UserDataUpdate" and (reason := empty_scan_reason(task.params)):
                    self._logs.append(f"{reason}。")
            if self.ledger:
                self.ledger.begin(self._profile or profile, run_id=self._status.run_id)
                # For a scan-only queue, skip before connecting. Mixed queues
                # recheck each scan at dispatch after earlier receipts arrive.
                sources = _userdata_sources(profile)
                if calls and all(c.task_id in sources for c in calls):
                    reasons = [self.ledger.scan_skip_reason(sources[c.task_id], c.type) for c in calls]
                    if all(reasons):
                        for call, reason in zip(calls, reasons):
                            self._skip_scan(call, reason)
                        run_post_action = False
                        self._stop("所选数据在本周期内均已更新。")
                        await self._fire_run_event("stopped", "所选数据在本周期内均已更新。")
                        return
                    if all(reason or c.type == "Yituliu" for c, reason in zip(calls, reasons)):
                        # A completed depot scan must not turn an API read into a device session.
                        self._host_only = True
                        run_post_action = False
                        for call, reason in zip(calls, reasons):
                            if reason and call.type != "Yituliu":
                                self._skip_scan(call, reason)
                        calls = [c for c in calls if c.type == "Yituliu"]
                        plan = replace(plan, calls=calls)
            if (not any(c.params.get("enable") is not False for c in calls)
                    and any(task.enabled and task.type in ("Fight", "Infrast", "Mall", "Award", "Roguelike",
                                                           "OperProgress", "DepotMaintain", "SwitchTheme", "UserDataUpdate")
                            for task in profile.tasks)):
                run_post_action = False
                self._stop("今日没有已启用且可执行的任务。")
                await self._fire_run_event("stopped", "今日没有已启用且可执行的任务。")
                return
            await self._fire_run_event("start", "任务即将开始。")
            update_game = bool(calls and calls[0].type == "StartUp" and calls[0].params.get("auto_update_game") is True)
            if not self._host_only:
                await self._connect(profile, update_game=update_game)
            try:
                _check_core_features(calls, self._adapter, source=plan.source_dir, connected=True,
                                     client_type=profile.adb.client_type)
                if self._adjustable:
                    from .maa_versions import read_core_version
                    if not supports_core_624(read_core_version(self._adapter, load_if_missing=False)):
                        self._adjustable.clear()
            except TaskMappingError:
                run_post_action = False
                raise
            if self._task_timeout_minutes > 0:
                try:
                    await asyncio.wait_for(
                        self._run_calls_and_finish(profile, plan, login, reviewed_action),
                        timeout=self._task_timeout_minutes * 60,
                    )
                except asyncio.TimeoutError:
                    self._timed_out = True
                    await self._handle_timeout()
            else:
                await self._run_calls_and_finish(profile, plan, login, reviewed_action)
        except asyncio.CancelledError:
            self.guard.protect("cancelled")
            await self._cleanup_after_error()
            raise
        except BattleStopped as exc:
            self._stop(str(exc))
            await self._fire_run_event("stopped", str(exc))
        except RunStopped as exc:
            await self._cleanup_after_error()
            self._stop(str(exc))
            await self._fire_run_event("stopped", str(exc))
        except Exception as exc:
            await self._cleanup_after_error()
            self._fail(str(exc))
            await self._fire_run_event("error", str(exc))
        finally:
            if self._deadline:
                self._deadline.close()
                if self._deadline.reached:
                    run_post_action = False  # handled once, before releasing the live session
                self._deadline = None
            self._adjustable.clear()
            self._fight_limits.clear()
            self._battle_ids.clear()
            self._inventory_skips.clear()
            self._battle = None
            if self.ledger:
                self.ledger.end()
            # A disconnect can arrive while the terminal notification is in flight.
            if self._status.appended_tasks:
                with suppress(ReviewRequired):
                    self.guard.check_adapter(self._adapter)
            if run_post_action and reviewed_action.type in ("none", "run_command"):
                await self._finish_non_device_action(plan, login, reviewed_action)

    async def _finish_non_device_action(self, plan: CompiledQueue, login: ScheduledLogin | None, action: PostAction) -> None:
        if self._status.state == "Partial" and any(c.type == "OperProgress" and c.params.get("enable", True)
                                                   for c in plan.calls):
            if action.type == "run_command":
                self._events.emit("runner.post_action.skipped", "培养队列部分完成，未执行自定义命令。")
            return
        stopped = self._stop_requested or self._battle_wait
        if action.type == "run_command" and (stopped or self._status.state == "Stopped"):
            policy = action.command_stop_policy
            if (not stopped or self._status.state != "Stopped" or policy == "skip"
                    or (self._battle_wait and policy != "manual")):
                self._events.emit("runner.post_action.skipped", "本轮停止后不执行自定义命令。")
                return
            # The run may drain before an HTTP stop has returned. Only an
            # explicit opt-in can wait for a pending stop to be confirmed.
            if policy == "manual" and self._stop_tasks:
                await asyncio.gather(*(asyncio.shield(task) for task in self._stop_tasks), return_exceptions=True)
                # gather() may return inline for completed tasks. Their _stop_done
                # callbacks must run before consulting the guard and stop set.
                await asyncio.sleep(0)
        if self._may_run_post(plan, login, self._status.state):
            await self._execute_post_action(action)

    def _may_run_post(self, plan: CompiledQueue, login: ScheduledLogin | None, status: str) -> bool:
        calls = plan.calls
        needs_work = (switching(calls) or plan.stock_goals or any(c.type == "DepotMaintain" for c in calls)
                      or (bool(calls) and all(c.type in ("Depot", "OperBox", "Yituliu") for c in calls)))
        return (not self.guard.blocked and not self._switching and not self._shutting_down and not self._stop_tasks
                and not (login and login.interrupted) and (self._appended_work or not needs_work)
                and allow_post_action(calls, status, stopped=self._stop_requested, errors=self._run_had_errors))

    def _task_issue_warning(self) -> str:
        issue = getattr(self._adapter, "task_issue", "")
        return TASK_ISSUES.get(issue, "") if isinstance(issue, str) else ""

    async def _execute_native(self, *, started: Callable[[], None] | None = None,
                              require_task: int | None = None, monitor: ChainReceipt | None = None) -> str:
        verify = self.ledger.check if self.ledger and self._profile is not None else None
        self.reports.dispatch(monitored=monitor is not None)
        status = None
        battle = self._battle
        if self._deadline and started is None:
            if callable(getattr(self._adapter, "wait_until_idle", None)):
                started = self._deadline.arm
            else:
                # Blocking adapters have no separate start acknowledgement.
                self._deadline.arm()
        try:
            with self._events.listening(battle.observe) if battle else nullcontext():
                result = await self.guard.execute(self._adapter, started=started, stopped=lambda: self._stop_requested,
                                                  require_task=require_task, verify=verify)
            if monitor and monitor.needs_title_check(result):
                # A cancellation midway must not release any post-actions.
                monitor.checking_screen = True
                await self._check_login_screen(monitor, result)
                monitor.checking_screen = False
            status = result  # do not commit a successful drain if inspection was cancelled
            if status == 'Stopped' and monitor and monitor.offline and not self._stop_requested and not self._timed_out:
                confirmed = getattr(self._adapter, 'login_stop_confirmed', None)
                monitor.interrupt_confirmed = callable(confirmed) and confirmed(monitor.core_id) is True
        finally:
            if battle:
                battle.close()
                self._battle = None
            self._fight_limits.clear()
            expired = monitor is not None and monitor.offline
            self.reports.drained(returned=status is not None, login_expired=expired)
            if monitor and self.ledger:
                # Settle observed actions even if the final drain was lost. A
                # missing drain cannot commit success or certify zero battles.
                before_battle = status is not None and monitor.kind == 'Fight' and monitor.can_resume(status)
                self.ledger.settle_monitored(returned=status is not None, login_expired=expired,
                                             before_battle=monitor.core_id if before_battle else None)
        if monitor and self.ledger:
            self.guard.check_receipts(self.ledger.check)
        if status == "Failed" and (warning := self._task_issue_warning()):
            self._partial_warning = warning
            self._run_had_errors = True
        if battle and battle.requested:
            # A natural terminal can win the race with the interrupt. Do not
            # start a queued suffix, retry a login or disguise a failed chain.
            if status == "Failed":
                raise RuntimeError("等待战斗结束时肉鸽任务失败，已取消后续任务。")
            raise BattleStopped("已按请求停止肉鸽及后续任务。")
        return status

    async def _check_login_screen(self, receipt: ChainReceipt, status: str) -> None:
        probe = getattr(self._adapter, 'confirm_login_screen', None)
        if self._stop_requested or self._timed_out:
            raise RunStopped('任务已停止，取消登录复核。')
        if not callable(probe):
            return
        assert self._profile and self.ledger
        adb = self._profile.adb
        target = connection_target(adb)
        if getattr(self._adapter, 'connection_target', None) != target:
            raise RuntimeError('连接目标已改变，未复核登录状态。')
        matched = await probe(receipt.core_id)
        self.guard.check_adapter(self._adapter)
        self.guard.check_receipts(self.ledger.check)
        if self._stop_requested or self._timed_out:
            raise RunStopped('任务已停止，取消登录复核。')
        if not self._adapter.is_connected or self._adapter.connection_target != target:
            raise RuntimeError('登录复核期间连接已改变，未继续定时任务。')
        if matched is True and receipt.confirm_title(status):
            message = '连续两次确认游戏已回到开始唤醒页，暂停后续任务。'
            self._logs.append(message, color_key='WarningLogBrush')
            self._events.emit('runner.login_title', message, level='warning', detail={'type': receipt.kind})

    def _finish_recognition(self, status: str) -> str:
        """Return the publication failure reason, including for single-tool recruitment."""
        assert self.ledger is not None
        info = self.ledger.finish_recognition(status)
        if not info:
            return "missing_receipt"
        message = "未收到完整的识别回执，未覆盖上次记录。"
        if info["saved"] and info.get("write_failed"):
            message = "识别结果已保存，但识别周期写入失败，下次可能再次识别。"
        elif info["saved"]:
            message = "识别结果已保存。"
        elif info.get("write_failed"):
            message = "写入失败，保留上次识别结果。"
        self._events.emit("maa.tools.recognition", message,
                          level="info" if info["saved"] and not info.get("write_failed") else "warning", detail=info)
        if info.get("write_failed"):
            return "storage_error"
        return "" if info["saved"] else "missing_receipt"

    def _bind_growth(self, profile: Profile, context: Profile) -> None:
        if not self._profile_store or not self.ledger or isinstance(self._adapter, DryRunMaaAdapter):
            return
        requested = {t.id: t.params for t in profile.tasks if t.type == "OperProgress" and t.enabled
                     and t.params.get("remove_finished") is True and t.params.get("enable", True) is True}
        if not requested:
            return
        try:
            saved, revision = self._profile_store.load_versioned(profile.name)
            targets = {t.id for t in saved.tasks if t.type == "OperProgress" and t.enabled
                       and t.params.get("remove_finished") is True and requested.get(t.id) == t.params}
            if targets and profile_identity(saved) == profile_identity(context):
                self._growth_binding = revision, targets
        except (ValueError, OSError, TypeError, RecursionError, OverflowError):
            self._logs.append("无法核对已保存的培养计划，本轮不自动清理。", color_key="WarningLogBrush")

    def _prune_growth(self, profile: Profile) -> None:
        if (not self._growth_binding or not self._profile_store or not self.ledger or self._stop_requested
                or self._timed_out or self.guard.blocked or getattr(self._adapter, "uncertain_reason", None)):
            return
        revision, targets = self._growth_binding
        self._growth_binding = None
        receipts = {k: v for k, v in self.ledger.verified_growth().items() if k in targets and v["cleared"]}
        if not receipts:
            return
        try:
            result = self._profile_store.prune_growth(profile.name, revision, receipts)
        except (ValueError, OSError, TypeError, RecursionError, OverflowError):
            self._logs.append("配置已变更或写入失败，未自动清理培养计划。", color_key="WarningLogBrush")
            return
        if result:
            self._status.progression_cleanup = result
            self._logs.append(f"已清理 {result['removed']} 个已达培养目标，取消勾选 {result['disabled']} 个空任务。")

    async def _run_calls_and_finish(self, profile: Profile, plan: CompiledQueue, login: ScheduledLogin | None,
                                    action: PostAction) -> None:
        deadline = self._deadline
        try:
            status = await self._run_calls(profile, plan, login)
        except (RunStopped, BattleStopped):
            if not deadline or not deadline.reached:
                raise
            status = "Stopped"
        finally:
            if deadline:
                deadline.close()
        if deadline and deadline.reached:
            await self._finish_duration_stop(deadline, plan, login, action, status)
            return
        # Device actions need the live session, the run guard and the task timeout.
        # Wait for their own confirmation before sending a completion notification.
        error = None
        if (action.type in ("exit_game", "stop_redroid") and status == "Completed"
                and not self._run_had_errors and not self._stop_requested
                and self._status.appended_tasks and self._may_run_post(plan, login, status)):
            error = await self._execute_post_action(action)
            if self._stop_requested:
                raise RunStopped("后置动作期间收到停止请求。")
        await self._finish_from_status(status, post_error=error)

    async def _finish_duration_stop(self, deadline: RunDeadline, plan: CompiledQueue,
                                    login: ScheduledLogin | None, action: PostAction, status: str) -> None:
        if deadline.stop_task:
            await asyncio.shield(deadline.stop_task)
            await asyncio.sleep(0)  # allow _stop_done to settle the guard
        self.guard.check_adapter(self._adapter)
        if status == "Failed":
            raise RuntimeError("达到运行时长上限时任务失败，已取消后置动作。")
        message = f"已达到 {deadline.limit.minutes} 分钟的运行时长上限，本轮已停止。"
        if (deadline.allow_post and status == "Stopped" and self._appended_work and not self._host_only
                and not self._run_had_errors and action.type != "none" and not self._timed_out
                and (action.type != "run_command" or action.command_stop_policy == "manual")
                and self._may_run_post(plan, login, "Stopped")):
            # The timed stop was confirmed. A new explicit stop can still
            # interrupt the post-action, which runs under the hard timeout.
            self._stop_requested = False
            self._status.state = "Stopping"
            error = await self._execute_post_action(action)
            if error:
                message += error
                self._status.last_error = error
        elif action.type != "none":
            self._events.emit("runner.post_action.skipped", "本次运行到时停止，未执行后置动作。")
        self._stop(message)
        await self._fire_run_event("stopped", message)

    async def _run_calls(self, profile: Profile, plan: CompiledQueue, login: ScheduledLogin | None) -> str:
        calls = plan.calls
        if not calls:
            raise RunStopped("No enabled tasks selected.")
        remaining = calls
        cfg = StartupRetryConfig.from_params(calls[0].params) if calls[0].type == "StartUp" else None
        if cfg and (cfg.require_receipt or cfg.attempts > 1):
            status = await self._run_startup_with_retry(profile, calls[0], cfg)
            remaining = calls[1:]
            if not remaining:
                return status
            # Keep the same handle after a switch. Only the update overlay must
            # be unloaded; preserve legacy retry reconnects for unnamed logins.
            if cfg.auto_update_game or not cfg.switch_account:
                await self._connect(profile)
        if self._stop_requested:
            raise RunStopped("任务已停止。")
        self.guard.check_adapter(self._adapter)
        # Legacy interval writes must not advance on a failed or stopped login.
        for save in plan.before_dispatch:
            save()
        if self.ledger:
            await self._run_tracked_calls(profile, remaining, plan.stock_goals, login)
            return "Completed"
        if any(call.type == "DepotMaintain" for call in remaining):
            raise RuntimeError("库存保持需要启用执行记录服务。")
        # Even with the optional ledger disabled, re-check the game day when
        # appending OF-1, not before starting an unrelated lengthy fight.
        start = 0
        for index, call in enumerate(remaining):
            credit = call.type == "Mall" and call.params.get("credit_fight")
            if index and (credit or call.task_id in self._battle_ids or remaining[index - 1].task_id in self._battle_ids):
                if await self._run_batch(remaining[start:index]) != "Completed":
                    raise RuntimeError("前序任务未完成，不继续信用作战。" if credit else "前序任务未完成，不继续后续任务。")
                start = index
        await self._append_tasks(remaining[start:])
        self._status.state = "Running"
        self._logs.append("正在运行中……", color_key="MessageLogBrush")
        self._events.publish(EventRecord.now("runner.running", "MaaCore start requested."))
        return await self._execute_native()

    async def _sync_roster(self, call: AppendCall, *, parallel: bool = False) -> None:
        assert self.ledger and self._profile and self.ledger.tools_root is not None
        if self._stop_requested:
            raise RunStopped("一图流同步已停止。")
        if not self.ledger.account_verified:
            raise ValueError("尚未确认切换账号，未请求一图流。")
        identity, root = profile_identity(self._profile), self.ledger.tools_root
        client = self._profile.adb.client_type
        source = resolve_maa_root(adapter=self._adapter)
        if not parallel:
            self._status.state, self._status.current_task = "Running", call.task_id
        if self._deadline:
            self._deadline.arm()
        self.reports.roster_sync(call.task_id, "running")
        self._logs.append("正在同步一图流练度……")
        # The network worker only reads. A stop can return promptly even if the socket is slow.
        abandoned = Event()
        fetch = asyncio.create_task(asyncio.to_thread(yituliu_queue.fetch_update, root, source, identity, client))
        stop = asyncio.create_task(self._stop_wakeup.wait())
        try:
            done, _ = await asyncio.wait((fetch, stop), timeout=30, return_when=asyncio.FIRST_COMPLETED)
            if self._stop_requested:
                raise RunStopped("一图流同步已停止。")
            if fetch not in done:
                raise yituliu_queue.SyncError("一图流请求超时，未更改练度。")
            expected, record = fetch.result()
            saved = await asyncio.to_thread(yituliu_queue.publish_update, root, identity, expected, record,
                                            lambda: abandoned.is_set() or self._stop_requested)
            if not saved:
                raise RunStopped("一图流同步已停止。")
        except (RunStopped, asyncio.CancelledError):
            self.reports.roster_sync(call.task_id, "stopped")
            raise
        except Exception as exc:
            self.reports.roster_sync(call.task_id, "failed")
            if isinstance(exc, yituliu_queue.SyncError):
                raise
            raise ValueError("一图流自动同步失败，请检查主机配置和网络。") from None
        finally:
            abandoned.set()
            fetch.cancel()
            stop.cancel()
            await asyncio.gather(fetch, stop, return_exceptions=True)
        self.reports.roster_sync(call.task_id, "completed")
        message = f"一图流已同步 {len(record['operators'])} 名干员的练度。"
        self._logs.append(message)
        self._events.emit("maa.tools.yituliu", message, detail={"identity": identity})
        if self._stop_requested:
            raise RunStopped("同步后已停止后续任务。")

    async def _sync_with_depot(self, roster: AppendCall, depot: AppendCall,
                               scan: Callable[[], Awaitable[None]]) -> None:
        """Overlap only the two reads of one task. The native scan owns device state and stop handling."""
        assert self.ledger
        if not self.ledger.account_verified:
            raise ValueError("尚未确认切换账号，未请求一图流。")
        sync = asyncio.create_task(self._sync_roster(roster, parallel=True))
        try:
            # A failed network read must not interrupt a native chain in progress.
            await scan()
            if self._stop_requested:
                raise RunStopped("更新用户数据已停止。")
            if not sync.done():
                self._status.current_task = roster.task_id
            await sync
            if not self.ledger.task_succeeded(depot.task_id):
                raise RuntimeError("仓库识别缺少完整回执，已保留一图流结果并停止后续任务。")
        finally:
            sync.cancel()
            await asyncio.gather(sync, return_exceptions=True)

    async def _run_tracked_calls(self, profile: Profile, calls: list[AppendCall],
                                 goals: dict[str, StockGoal], login: ScheduledLogin | None) -> None:
        assert self.ledger is not None
        sources = _userdata_sources(profile)
        batch: list[AppendCall] = []
        userdata_steps: dict[str, list[str]] = {}
        for call in calls:
            if call.task_id in sources:
                userdata_steps.setdefault(sources[call.task_id].id, []).append(call.task_id)
        batch_sources: set[str] = set()
        scan_warnings: dict[str, str] = {}

        async def flush(*, final: bool = False) -> None:
            if not batch:
                return
            # Keep the original logical batch's ordinary partial-error policy.
            # Only a login interruption may suspend it and insert a recovery.
            failed = succeeded = False
            for group in login.groups(batch) if login else battle_groups(batch, self._battle_ids):
                if login and len(group) == 1 and monitored_chain(group[0]):
                    status = await self._run_scheduled_chain(group[0], login)
                else:
                    status = await self._run_batch(group)
                # Inspect final receipts after any login recovery. A native
                # success alone cannot confirm a saved user-data snapshot.
                if (status == "Completed" and self.ledger.tools_root is not None
                        and not isinstance(self._adapter, DryRunMaaAdapter)):
                    for step in group:
                        if step.task_id in sources and (reason := self.ledger.missing_evidence(step)):
                            self._run_had_errors = True
                            name = "仓库识别" if step.type == "Depot" else "干员箱识别"
                            if reason == "storage_error":
                                scan_warnings[name] = "结果或周期写入失败"
                            else:
                                scan_warnings.setdefault(name, "缺少完整回执")
                failed |= status != 'Completed'
                succeeded |= status == 'Completed' or getattr(self._adapter, 'completed_with_errors', False) is True
            batch.clear()
            # Require every compiled step, but not a successful enclosing queue.
            for source in batch_sources:
                if all(self.ledger.task_succeeded(task_id) for task_id in userdata_steps[source]):
                    self.ledger.mark_userdata(source)
            batch_sources.clear()
            if final and failed and succeeded:
                self._run_had_errors = True
            elif failed:
                if warning := self._task_issue_warning():
                    raise RuntimeError(warning + "。")
                raise RuntimeError("任务队列执行失败，未启动后续动态任务。")

        for call in calls:
            if self._stop_requested:
                raise RunStopped("Run stopped.")
            if call.type == "Infrast" and call.params.get("enable") is False:
                # Even disabled chains may parse their filename during native append.
                continue
            source = sources.get(call.task_id)
            if source:
                interval = str(source.params.get("trigger_interval", "EveryTime"))
                if (call.type == "Depot" and source.params.get("oper_box_source") == "yituliu"
                        and source.params.get("update_oper_box", True)):
                    # Drain preceding work, including a possible account switch, before either read.
                    await flush()
                if (call.type == "Yituliu" and len(batch) == 1 and batch[0].type == "Depot"
                        and sources.get(batch[0].task_id) is source
                        and not self.ledger.scan_skip_reason(source, call.type)):
                    await self._sync_with_depot(call, batch[0], flush)
                    continue
                # Resolve a previous scan of this kind before checking its
                # period. The other half of a combined scan is independent.
                if call.type == "Yituliu" or (interval in ("Daily", "Weekly") and any(c.type == call.type for c in batch)):
                    await flush()
                reason = self.ledger.scan_skip_reason(source, call.type)
                if reason:
                    self._skip_scan(call, reason)
                    continue
                if call.type == "Yituliu":
                    await self._sync_roster(call)
                    continue
            if call.type == "DepotMaintain":
                await flush()
                await self._maintain_inventory(call, login)
                continue
            if call.type == "Fight" and call.task_id in goals:
                await flush()
                goal = goals[call.task_id]
                current = self.ledger.dispatched_stock(goal.item)
                confirmed = self.ledger.earlier_fights_confirmed
                drops, note = goal.dispatch(current, confirmed=confirmed)
                self._logs.append(note)
                if not drops:
                    met = confirmed and goal.initial and current and current.scanned == goal.initial.scanned and current.count >= goal.total
                    self.reports.skip(call.task_id, "stock_met" if met else "stock_unknown")
                    continue
                call = call.model_copy(deep=True)
                call.params["drops"] = drops
            if call.type == "Award" and monthly_groups(call.params):
                # A long fight can cross a store reset. Check eligibility at
                # dispatch and start the approved native Award on its own.
                await flush()
                _check_core_features([call], self._adapter, connected=True)
                batch.append(self.ledger.prepare(call))
                await flush()
                continue
            if ((call.type == "Infrast" and call.params.get("mode") == 10000)
                    or (call.type == "Mall" and (has_daily_limit(call.params) or call.params.get("credit_fight")))):
                # Don't queue a day-dependent decision behind a long fight.
                await flush()
            elif call.type in {"Mall", "Infrast"}:
                # 重复的每日任务需要先消费此前同类的成功回调，再应用每日限次。
                if any(previous.type == call.type for previous in batch):
                    await flush()
            # Read custom plans at the actual append boundary, not while building the batch.
            batch.append(call if call.type in {"Infrast", "Mall"} else self.ledger.prepare(call))
            if call.type == "Infrast" and call.params.get("mode") == 10000:
                # Drain this shift before starting unrelated work; a later stop must
                # not silently discard an already confirmed rotation.
                await flush()
            if source:
                batch_sources.add(source.id)
        await flush(final=True)
        if scan_warnings:
            warning = "、".join(name + detail for name, detail in scan_warnings.items())
            self._partial_warning = "，".join(filter(None, (self._partial_warning, warning)))
            self._logs.append(warning, color_key="WarningLogBrush")

    async def _run_segment(self, call: AppendCall, login: ScheduledLogin | None) -> str:
        if login:
            # Inventory decisions depend on a live deficit. Never replay a
            # previously computed target, even when its stage looks ordinary.
            return await self._run_scheduled_chain(call, login, allow_replay=False)
        return await self._run_batch([call])

    def _check_login_context(self, login: ScheduledLogin) -> None:
        assert self.ledger and self._profile
        if not login.wake:
            raise RuntimeError('此定时队列未授权自动重登。')
        if self._stop_requested or self._timed_out:
            raise RunStopped('任务已停止，取消登录恢复。')
        self.guard.check_adapter(self._adapter)
        self.guard.check_receipts(self.ledger.check)
        adb = self._profile.adb
        target = connection_target(adb)
        if (getattr(self._adapter, 'is_connected', False) is not True
                or getattr(self._adapter, 'connection_target', None) != target
                or not self.ledger.available or not self.ledger.account_verified
                or not self.ledger.task_succeeded(login.wake.task_id)):
            raise RuntimeError('当前连接或唤醒回执不匹配，未继续定时任务。')
        if game_day(adb.client_type, datetime.now(timezone.utc)) != login.day:
            raise RuntimeError('登录恢复时区服已换日，未重试旧计划。')

    async def _run_scheduled_chain(self, call: AppendCall, login: ScheduledLogin, *, allow_replay: bool = True) -> str:
        """Run a single native chain, never re-submit a prefix or an entire schedule."""
        assert self.ledger
        receipt = ChainReceipt()
        try:
            status = await self._run_batch([call], receipt=receipt)
        finally:
            if receipt.offline or receipt.checking_screen:
                login.interrupted = True  # Also suppress post-actions if stopped during the drain.
        if not receipt.offline:
            return status

        if login.used:
            raise RuntimeError('本轮已尝试重新登录，再次出现登录失效，停止后续任务。')
        if not login.wake or not allow_replay or not receipt.entry:
            raise RuntimeError('检测到登录失效，当前任务不支持自动重登重试，已停止后续任务。')
        if not receipt.can_resume(status):
            raise RuntimeError('检测到登录失效，无法确认任务尚未操作，为避免重复消耗已停止。')
        self._check_login_context(login)
        login.used = True
        message = '确认当前任务只做了导航，在原连接上重新登录一次。'
        self._logs.append(message, color_key='WarningLogBrush', split_mode='Before')
        self._events.emit('runner.login_recovery', message, level='warning', detail={'type': call.type})
        wake = ChainReceipt()
        try:
            status = await asyncio.wait_for(self._run_batch([login.wake], receipt=wake, recovery=login),
                                            LOGIN_RECOVERY_TIMEOUT_SECONDS)
        except TimeoutError as exc:
            self.guard.protect('timeout')
            raise RuntimeError('重新登录超时，已取消后续任务。') from exc
        if status != 'Completed':
            raise RuntimeError('重新登录失败，未重试原任务，已取消后续任务。')
        if not wake.confirmed(10002) or not self.ledger.account_verified:
            self.guard.protect('missing_receipt')
            raise ReviewRequired('重新登录回执不完整，已暂停后续任务。')
        self._check_login_context(login)
        self._logs.append('重新登录成功，仅重试受阻的当前任务。', color_key='InfoLogBrush')
        retry = ChainReceipt()
        status = await self._run_batch([call], receipt=retry, recovery=login)
        if status != 'Completed' or retry.offline:
            raise RuntimeError('重新登录后原任务仍未成功，已停止，不再重试。')
        if not retry.confirmed(10002) or not self.ledger.task_succeeded(call.task_id):
            self.guard.protect('missing_receipt')
            raise ReviewRequired('重试回执不完整，已暂停后续任务。')
        self.reports.login_recovered(call.task_id)
        self._check_login_context(login)  # The retry itself may have crossed the 04:00 reset.
        login.interrupted = False
        message = '登录失效已恢复，受阻任务重试成功，继续未执行的任务。'
        self._logs.append(message, color_key='InfoLogBrush')
        self._events.emit('runner.login_recovered', message, detail={'type': call.type})
        return status

    async def _run_batch(self, calls: list[AppendCall], *, receipt: ChainReceipt | None = None,
                         recovery: ScheduledLogin | None = None) -> str:
        tags = set()
        if self.ledger and self._profile and any(c.type == "Recruit" for c in calls):
            options = await asyncio.to_thread(recruit_tags, resolve_maa_root(adapter=self._adapter),
                                              self._profile.adb.client_type)
            tags = {word for option in options for word in option.values()}
        if self._stop_requested:
            raise RunStopped("Run stopped.")
        await self._append_tasks(calls, receipt=receipt)
        if recovery:
            # Reading the tag dictionary or appending the task may span a reset.
            # The task has not started yet; cleanup can still discard it safely.
            self._check_login_context(recovery)
        monitor = receipt if receipt and receipt.kind != 'StartUp' else None
        if self.ledger:
            self.ledger.dispatch_batch(tags=tags, monitored=monitor is not None)
        self._status.state = "Running"
        if receipt is None:
            status = await self._execute_native()
        else:
            assert len(calls) == 1 and receipt.core_id is not None
            def observe(event: EventRecord) -> None:
                already_offline = receipt.offline
                receipt.observe(event)
                if not already_offline and receipt.offline and not self._stop_requested:
                    request = getattr(self._adapter, 'request_login_stop', None)
                    if callable(request):
                        request(receipt.core_id)
                    self._logs.append('检测到登录失效，暂停下发后续任务，等待核心确认。', color_key='WarningLogBrush')

            owner = getattr(self._adapter, "monitor_login", None)
            scope = owner(receipt.core_id) if monitor and callable(owner) else nullcontext()
            with self._events.listening(observe), scope:
                status = await self._execute_native(require_task=receipt.core_id, monitor=monitor)
        if status == 'Stopped' and not (receipt and receipt.interrupt_confirmed):
            raise RunStopped('Run stopped.')
        if receipt and receipt.offline and not receipt.valid:
            self.guard.protect('missing_receipt')
            raise ReviewRequired('登录失效前后的核心回执不匹配，已暂停后续任务。')
        if self.ledger and any(c.type == "Infrast" for c in calls):
            drained = status == "Completed" or (
                status == "Failed" and getattr(self._adapter, "completed_with_errors", False) is True)
            # A Stop can count as native success without ever reaching the base.
            if receipt and receipt.offline:
                drained = False
            self.ledger.finish_rotations(drained, require_receipts=not isinstance(self._adapter, DryRunMaaAdapter))
            self.guard.check_receipts(self.ledger.check)
        if self.ledger and any(c.type == "OperBox" for c in calls):
            self._finish_recognition('Failed' if receipt and receipt.offline else status)
        if (self._inventory_skips and self.ledger and self.ledger.account_verified and status == "Completed"
                and not (receipt and receipt.offline) and any(c.type == "Depot" and self.ledger.task_succeeded(c.task_id)
                                                             for c in calls)):
            await self._review_inventory_skips()
        if self.ledger:
            for call in calls:
                reason = self.ledger.missing_evidence(call)
                self.reports.evidence(call.task_id, reason)
                if (reason and call.type == "OperProgress" and call.params.get("enable", True)
                        and not isinstance(self._adapter, DryRunMaaAdapter) and not (receipt and receipt.offline)):
                    self._run_had_errors = True
                    self._partial_warning = self.ledger.growth_note(call.task_id) or "干员培养记录未核实"
                    self._logs.append(self._partial_warning, color_key="WarningLogBrush")
                elif reason and call.type in ("Award", "Infrast"):
                    self._run_had_errors = True
                    self._partial_warning = (self.ledger.monthly_warning(call) if call.type == "Award"
                                             else self.ledger.shift_warning(call.task_id))
                    self._logs.append(self._partial_warning, color_key="WarningLogBrush")
                elif reason == "storage_error":
                    self._run_had_errors = True
                    self._logs.append("识别历史或周期写入失败，下次执行可能再次识别，请检查存储。",
                                      color_key="WarningLogBrush")
        return status

    async def _review_inventory_skips(self) -> None:
        assert self.ledger and self._profile
        skipped, self._inventory_skips = self._inventory_skips, []
        if not any(previous for _, previous in skipped):
            return
        items, _ = self.ledger.confirmed_inventory(self._profile)
        if not items:
            return
        try:
            root = resolve_maa_root(adapter=self._adapter)
            context = await asyncio.to_thread(inventory_context, root, self._profile.adb.client_type)
            for params, previous in skipped:
                for note in inventory_recheck(params, previous, items, context):
                    self._logs.append(note, color_key="WarningLogBrush")
        except (ValueError, OSError, TypeError, RuntimeError):
            self._logs.append("无法复核此前跳过的库存目标，请手动核对仓库。", color_key="WarningLogBrush")

    async def _maintain_inventory(self, call: AppendCall, login: ScheduledLogin | None) -> None:
        assert self.ledger is not None
        assert self._profile is not None
        params = call.params
        root, client = resolve_maa_root(adapter=self._adapter), self._profile.adb.client_type
        context = await asyncio.to_thread(inventory_context, root, client)
        if inventory_paused(params, context):
            self.reports.skip_inventory(call.task_id, "paused")
            self._logs.append("当前活动满足跳过条件，跳过库存保持。")
            return
        if params["update_depot"]:
            key = f"{call.task_id}:depot"
            status = await self._run_segment(AppendCall(task_id=key, type="Depot", params={}), login)
            if status != "Completed" or not self.ledger.task_succeeded(key):
                raise RuntimeError("本次仓库识别缺少完整成功回执，未执行库存保持。")
        rows = inventory_plan(params, self.ledger.inventory(), context)
        skipped = {row["index"]: row["current"] for row in rows if row["status"] == "met"}
        self._inventory_skips.append((params, skipped))
        expiry_cap = inventory_medicine_days(params, params.get("medicine_expire_days", 0))
        pending = sorted((r for r in rows if r["priority"]), key=lambda r: r["priority"])
        labels = [inventory_target_label(row, context["items"]) for row in rows]
        if params["sort_by_progress"] and len(rows) > 1 and pending:
            order = " → ".join(f"#{row['index'] + 1}" for row in pending)
            self._logs.append(f"库存保持按达成率从低到高安排，本轮预计顺序：{order}")
        for row in rows:
            label = labels[row["index"]]
            reason = {"unknown": "stock_unknown", "closed": "closed", "met": "stock_met", "deferred": "deferred"}.get(row["status"])
            if reason:
                self.reports.skip(f"{call.task_id}:fight-{row['index']}", reason)
            if row["status"] == "unknown":
                self._logs.append(f"{label} 库存或折算读数未知，跳过。", color_key="WarningLogBrush")
            elif row["status"] == "closed":
                self._logs.append(f"{label} 今日关卡 {row['stage']} 未开放，跳过。", color_key="WarningLogBrush")
            elif row["status"] == "met":
                self._logs.append(f"{label} 库存已达标，{inventory_reading(row, row['current'], row['raw'])}。")
            elif row["status"] == "deferred":
                self._logs.append(f"{label} 本轮暂缓，仅执行首个库存不足的目标。")
        for row in pending:
            label = labels[row["index"]]
            key = f"{call.task_id}:fight-{row['index']}"
            if self._stop_requested:
                raise RunStopped("Run stopped.")
            context = await asyncio.to_thread(inventory_context, root, client)
            if inventory_paused(params, context):
                self.reports.skip_inventory(call.task_id, "paused")
                self._logs.append("活动已变化，暂停剩余库存目标。")
                return
            if inventory_stage_closed(row["stage"], context):
                self.reports.skip(key, "closed")
                self._logs.append(f"{label} 关卡 {row['stage']} 已关闭，跳过。", color_key="WarningLogBrush")
                continue
            stock = self.ledger.inventory()
            current = stock_with_dual_chips(row["item_id"], stock, context["items"], params["count_dual_chips"])
            reading = inventory_reading(row, current, stock[row["item_id"]])
            deficit = row["quantity"] - current
            if deficit <= 0:
                skipped[row["index"]] = current
                self.reports.skip(key, "stock_met")
                self._logs.append(f"{label} 复核库存已达标，{reading}。")
                continue
            if deficit > row["deficit"] or not self.ledger.earlier_fights_confirmed:
                raise RuntimeError("库存缺口扩大或前序掉落未确认，已停止后续目标。")
            # Neither a game-day rollover nor a newly active window may
            # expand the allowance after this queue has been reviewed.
            expiry = min(expiry_cap, row["medicine_expire_days"],
                         inventory_medicine_days(params, context.get("activity_expire_days", 0)))
            self._logs.append(f"库存保持：{label} 库存 {reading}，还需 {deficit}，关卡 {row['stage']}"
                              + (f"，临期药期限 {expiry} 天" if expiry else "，不用临期药"))
            status = await self._run_segment(AppendCall(
                task_id=key, type="Fight",
                params={"stage": row["stage"], "drops": {row["item_id"]: deficit},
                        "times": params["max_times"],
                        "medicine": row["medicine"], "stone": row["stone"],
                        "medicine_expire_days": expiry,
                        "series": 0 if params["use_auto_series"] else 1},
            ), login)
            if status != "Completed":
                raise RuntimeError("库存保持作战失败，已停止后续目标。")
            if not self.ledger.earlier_fights_confirmed:
                self.reports.evidence(key, "missing_receipt")
                raise RuntimeError("未收到完整的作战与掉落回执，已停止后续库存目标，请重新识别。")
            stock = self.ledger.inventory()
            after = stock_with_dual_chips(row["item_id"], stock, context["items"], params["count_dual_chips"])
            reading = inventory_reading(row, after, stock[row["item_id"]])
            if after < row["quantity"]:
                self.reports.evidence(key, "insufficient")
                self._logs.append(f"{label} 库存尚未达标，{reading}，还需 {row['quantity'] - after}。", color_key="WarningLogBrush")
            else:
                self._logs.append(f"{label} 作战后库存已达标，{reading}。", color_key="SuccessLogBrush")
            if params["only_first"]:
                return

    async def _handle_timeout(self) -> None:
        message = f"任务执行超过 {self._task_timeout_minutes} 分钟，已请求停止，结果待复核。"
        self.guard.protect("timeout")
        await self._cleanup_after_error()
        self._fail(message)
        self._events.publish(EventRecord.now("runner.timeout", message, level="error"))
        await self._fire_run_event("timeout", message)

    async def _connect(self, profile: Profile, *, update_game: bool = False) -> None:
        capture_only = self._external_reserved and self._external_task is None
        if self._stop_requested and not capture_only:
            raise RunStopped("任务已停止，未重新连接。")
        self.guard.check()
        self._logs.append("正在连接 Android 设备……", color_key="MessageLogBrush")
        self._events.publish(EventRecord.now("runner.connecting", "Connecting to Android device."))
        connect = self._adapter.connect
        if update_game:
            connect = getattr(self._adapter, "connect_for_game_update", None)
            if not callable(connect):
                raise RuntimeError("适配器不支持游戏资源更新识别。")
            self._logs.append("已启用游戏内资源包确认，等待唤醒成功后再继续任务。", color_key="WarningLogBrush")
        try:
            connected = await connect(profile)
        except Exception:
            if not capture_only:
                self.guard.check_adapter(self._adapter)
            raise
        if not capture_only:
            self.guard.check_adapter(self._adapter)
        if not connected:
            raise RuntimeError("MaaCore connect failed.")

    async def _append_tasks(self, calls: list[AppendCall], *, receipt: ChainReceipt | None = None) -> None:
        if not calls:
            return
        self._status.state = "AppendingTasks"
        self._status.total_tasks = self._status.appended_tasks + len(calls)
        self._events.publish(EventRecord.now("runner.appending", f"Appending {len(calls)} tasks."))
        for call in calls:
            if self._stop_requested:
                raise RunStopped("Run stopped before start.")
            self._status.current_task = call.task_id
            task_id = await self._append_call(call, receipt=receipt)
            if call.type == "Roguelike" and call.task_id in self._battle_ids:
                if len(calls) != 1:
                    raise RuntimeError("等待战斗结束需要单独执行肉鸽任务。")
                self._battle = BattleStop(task_id, self._interrupt_battle)
            # Ledger.prepare deep-copies the approved call. Match its full value,
            # never just the task id of a dynamically generated step.
            if self._adjustable.get(call.task_id) == call and (offer := FightLimit.offer(call.params)):
                self._fight_limits[task_id] = offer
            self._status.appended_tasks += 1
            detail = {"task_id": call.task_id, "maa_task_id": task_id, "type": call.type}
            self._events.publish(EventRecord.now("task.appended", f"Appended {call.type}.", detail=detail))

    async def _append_call(self, call: AppendCall, *, receipt: ChainReceipt | None = None,
                           operbox: bytes | None = None) -> int:
        if call.type == "Yituliu":
            raise ValueError("一图流同步不能提交给 MaaCore。")
        self.guard.check_adapter(self._adapter)
        self.reports.appending(call)
        target = call
        if call.type == "StartUp":
            target = call.model_copy(deep=True)
            target.params = _strip_startup_retry_params(target.params)
        if call.type == "Mall":
            if self.ledger:
                target = self.ledger.prepare(call)
            else:
                target = call.model_copy(deep=True)
                day = game_day(self._profile.adb.client_type, datetime.now(timezone.utc)).isoformat()
                target.params = mall_params(call.params, {}, day=day)
            for key, label in (("credit_fight", "信用作战 OF-1"), ("visit_friends", "访问好友")):
                if call.params.get(key) and not target.params.get(key):
                    self._logs.append(f"根据当日回执或区服换日保护，本次跳过{label}。")
        native = (self.ledger.infrast_dispatch(target, resolve_maa_root(adapter=self._adapter))
                  if self.ledger and target.type == "Infrast" else nullcontext(target))
        try:
            # Keep the transient roster path out of the ledger and run reports.
            with native as target, (operbox_call(target, operbox) if operbox else nullcontext(target)) as request:
                core_id = await self._adapter.append_task(request)
        except Exception:
            self.guard.check_adapter(self._adapter)
            raise
        self.guard.check_adapter(self._adapter)
        if self._stop_requested:
            raise RunStopped("任务已停止，未启动刚追加的任务。")
        if type(core_id) is not int or core_id <= 0:
            raise RuntimeError(f"MaaCore append failed: {target.type}")
        self._logs.bind_queue_step(core_id, call.task_id, target.type)
        if target.params.get("enable", True) is not False:
            if target.type != "StartUp":
                self._appended_work = True
            self._last_close = ((normalize_client_type(target.params.get("client_type")), core_id)
                                if target.type == "CloseDown" else None)
        planned_rooms = None
        if self.ledger and self._profile is not None:
            planned_rooms = self.ledger.bind(core_id, target)
        self.reports.bound(core_id, target, planned_rooms=planned_rooms)
        if receipt:
            receipt.bind(core_id, target)
        return core_id

    async def _run_startup_with_retry(self, profile: Profile, startup: AppendCall, cfg: StartupRetryConfig) -> str:
        status = await run_startup_attempts(
            cfg, guard=self.guard, timeout=GAME_UPDATE_TIMEOUT_SECONDS, stopped=lambda: self._stop_requested,
            run=lambda number, strict: self._run_single_startup(startup, number, cfg.attempts, require_receipt=strict),
            recover=lambda number: self._run_startup_recovery(profile, cfg, number),
        )
        if status == "Failed":
            self._events.publish(EventRecord.now(
                "runner.startup_retry.exhausted", "StartUp retry attempts exhausted; continuing remaining tasks.",
                level="warning", detail={"attempts": cfg.attempts},
            ))
            self._logs.append("开始唤醒重试次数已用完，继续后续任务。", color_key="WarningLogBrush")
            self._run_had_errors = True
        return status

    async def _run_single_startup(self, call: AppendCall, attempt: int, attempts: int, *,
                                  require_receipt: bool = False) -> str:
        self._status.state = "AppendingTasks"
        self._status.total_tasks = self._status.appended_tasks + 1
        self._status.current_task = call.task_id
        task_id = await self._append_call(call)
        self._status.appended_tasks += 1
        self._events.publish(EventRecord.now(
            "task.appended",
            f"Appended {call.type}.",
            detail={"task_id": call.task_id, "maa_task_id": task_id, "type": call.type},
        ))
        self._status.state = "Running"
        self._logs.append(f"开始唤醒尝试 {attempt}/{attempts}……", color_key="MessageLogBrush", split_mode="Before")
        self._events.publish(EventRecord.now(
            "runner.startup_retry.attempt",
            f"StartUp attempt {attempt}/{attempts}.",
            detail={"attempt": attempt, "attempts": attempts},
        ))
        status = await self._execute_native(require_task=task_id if require_receipt else None)
        if require_receipt and status == "Completed":
            if call.params.get("account_name") and self.ledger and not self.ledger.account_verified:
                self.guard.protect("missing_receipt")
                raise ReviewRequired("换号唤醒回执与执行记录不一致，已暂停后续任务。")
            self._logs.append("已收到本次开始唤醒链成功回执。", color_key="InfoLogBrush")
        return status

    async def _run_startup_recovery(self, profile: Profile, cfg: StartupRetryConfig, attempt: int) -> None:
        self._events.publish(EventRecord.now(
            "runner.startup_retry.recovery",
            f"StartUp failed; running recovery before attempt {attempt + 1}.",
            level="warning",
            detail={"attempt": attempt, "next_attempt": attempt + 1},
        ))
        self._logs.append("开始唤醒失败，执行恢复命令后重试。", color_key="WarningLogBrush", split_mode="Both")
        await self._run_retry_command("A", cfg.command_a)
        await self._wait_retry_interval("A", cfg.wait_a_seconds)
        await self._run_retry_command("B", cfg.command_b)
        await self._wait_retry_interval("B", cfg.wait_b_seconds)
        self.guard.check_adapter(self._adapter)
        await self._connect(profile, update_game=cfg.auto_update_game)

    async def _run_retry_command(self, label: str, command: str) -> None:
        self.guard.check_adapter(self._adapter)
        if self._stop_requested:
            raise RunStopped("任务已停止，取消后续恢复命令。")
        command = (command or "").strip()
        if not command:
            return
        self._logs.append(f"执行开始唤醒恢复命令 {label}。", color_key="WarningLogBrush")
        try:
            await self._execute_shell_command(command, STARTUP_RETRY_COMMAND_TIMEOUT_SECONDS, log_output=False)
        except Exception:
            self._events.publish(EventRecord.now(
                "runner.startup_retry.command_error",
                f"StartUp recovery command {label} failed.",
                level="error",
                detail={"label": label},
            ))
            self._logs.append(f"开始唤醒恢复命令 {label} 失败，请核对命令和宿主机状态。", color_key="ErrorLogBrush")

    async def _wait_retry_interval(self, label: str, seconds: int) -> None:
        wait = max(0, int(seconds or 0))
        if wait <= 0:
            return
        self._events.publish(EventRecord.now(
            "runner.startup_retry.waiting",
            f"Waiting {wait}s after StartUp recovery command {label}.",
            detail={"label": label, "seconds": wait},
        ))
        self._logs.append(f"开始唤醒恢复等待 {label}: {wait}s", color_key="WarningLogBrush")
        if self._sleep is None:
            with suppress(TimeoutError):
                await asyncio.wait_for(self._stop_wakeup.wait(), wait)
        else:
            result = self._sleep(wait)
            if isawaitable(result):
                await result
        if self._stop_requested:
            raise RunStopped("任务已停止，取消后续恢复命令。")

    async def _finish_from_status(self, final_status: str, *, post_error: str | None = None) -> None:
        self.guard.check_adapter(self._adapter)
        if final_status not in ("Completed", "Failed", "Stopped"):
            self.guard.protect("missing_receipt")
            raise ReviewRequired("未收到明确的结束回执，结果待复核。")
        if final_status == "Completed" and self._profile is not None:
            self._prune_growth(self._profile)
        if final_status == "Failed" and getattr(self._adapter, "completed_with_errors", False) is True:
            self._run_had_errors = True
            final_status = "Completed"
        if final_status == "Failed":
            warning = self._task_issue_warning()
            message = warning + "。" if warning else "MaaCore task chain failed."
            self._fail(message)
            await self._fire_run_event("error", message)
            return
        if final_status == "Stopped":
            self._stop("MaaCore task chain stopped.")
            await self._fire_run_event("stopped", "MaaCore task chain stopped.")
            return
        self._status.state = "Completed"
        self._status.current_task = None
        if self._run_had_errors or post_error:
            self._run_had_errors = True
            message = "任务队列已完成，但部分任务失败，请检查日志。"
            if post_error:
                self._status.state = "Partial"
                message = f"任务队列部分完成，{post_error}"
            elif self._partial_warning:
                self._status.state = "Partial"
                message = f"任务队列部分完成，{self._partial_warning}。"
            self._status.last_error = message
            self._logs.complete_run(f"{message}\n(用时 {self._logs.elapsed_text()})")
            self._events.publish(EventRecord.now("runner.completed_with_errors", message, level="warning"))
            await self._fire_run_event("completed_with_errors", message)
            return
        training = self.ledger and self.ledger.growth_training_started()
        message = "本轮操作已完成，专精已开训，等级仍需核实。" if training else "任务已全部完成！"
        self._logs.complete_run(f"{message}\n(用时 {self._logs.elapsed_text()})")
        self._events.publish(EventRecord.now("runner.completed", "Run completed."))
        await self._fire_run_event("complete", "Run completed.")

    def _stop(self, message: str) -> None:
        self._status.state = "Stopped"
        self._status.current_task = None
        if not self._logs.has_last_content_prefix("已停止"):
            self._logs.append("已停止", color_key="WarningLogBrush", split_mode="After")
        self._events.publish(EventRecord.now("runner.stopped", message, detail={"stopped": True}))

    def _fail(self, message: str) -> None:
        self._status.state = "Failed"
        self._status.last_error = message
        if not self._logs.has_last_content_prefix("任务出错"):
            self._logs.append(f"任务出错: {message}", color_key="ErrorLogBrush", weight="Bold", split_mode="Both")
        self._events.publish(EventRecord.now("runner.failed", message, level="error"))

    async def _fire_run_event(self, event_type: str, message: str) -> None:
        callback = self._run_event_callback
        if callback is None:
            return
        payload = {
            "profile": self._profile.name if self._profile else None,
            "message": message,
            "state": self._status.state,
            "total_tasks": self._status.total_tasks,
            "appended_tasks": self._status.appended_tasks,
            "current_task": self._status.current_task,
            "last_error": self._status.last_error,
        }
        try:
            await callback(event_type, payload)
        except Exception as exc:
            self._events.publish(
                EventRecord.now(
                    "runner.notification.error",
                    f"Notification callback failed: {exc}",
                    level="error",
                )
            )

    async def _exit_game(self) -> None:
        assert self._profile is not None
        client = normalize_client_type(self._profile.adb.client_type)
        if client not in {option["value"] for option in CLIENT_OPTIONS}:
            raise RuntimeError("当前区服无法确认。")
        if self._last_close and self._last_close[0] == client:
            completed = getattr(self._adapter, "task_completed", None)
            if not callable(completed) or completed(self._last_close[1]) is not True:
                self.guard.protect("missing_receipt")
                raise ReviewRequired("末项退出游戏缺少成功回执，请先复核。")
            return
        # A separate native batch keeps the user's task counts and receipts intact.
        call = AppendCall(task_id="post:close", type="CloseDown", params={"client_type": client})
        task_id = await self._adapter.append_task(call)
        self.guard.check_adapter(self._adapter)
        if type(task_id) is not int or task_id <= 0:
            raise RuntimeError("核心未接受退出游戏任务。")
        if self._post_action.type != "exit_game":
            raise RuntimeError("后置动作已变化，取消退出游戏。")
        status = await self.guard.execute(self._adapter, stopped=lambda: self._stop_requested, require_task=task_id)
        if status != "Completed":
            raise RuntimeError("核心未确认退出游戏。")

    async def _execute_post_action(self, action: PostAction) -> str | None:
        if action.type == "none":
            return None
        if action != self._post_action:
            self._events.emit("runner.post_action.skipped", "后置动作已变化，本次不执行。", level="warning")
            return None
        device = action.type in ("exit_game", "stop_redroid")
        if device and isinstance(self._adapter, DryRunMaaAdapter):
            self._events.emit("runner.post_action.skipped", "模拟运行不执行设备后置动作。")
            return None
        self.guard.check_adapter(self._adapter)
        self._events.emit("runner.post_action", f"Executing post-action: {action.type}", detail={"action": action.type})
        try:
            if action.type == "run_command":
                await self._run_post_command(action.command, action.command_timeout_seconds)
                return None
            if action.type == "exit_game":
                await self._exit_game()
                message = "MaaCore 已确认退出游戏任务完成。"
            elif action.type == "stop_redroid":
                def on_target() -> None:
                    self.guard.check_adapter(self._adapter)
                    if self._stop_requested or self._switching:
                        raise RunStopped("已取消停止 redroid 容器。")
                    if self._post_action != action:
                        raise RuntimeError("后置动作已变化，未执行停止命令。")
                    # Invalidate before the intentional disconnect, even if Docker later times out.
                    invalidate = getattr(self._adapter, "invalidate_connection", None)
                    if callable(invalidate):
                        invalidate()

                await stop_redroid(on_target)
                message = "已确认 redroid 容器停止。"
            else:
                raise RuntimeError("未知的后置动作。")
            self._logs.append(message)
            self._events.emit("runner.post_action.completed", message)
        except RunStopped:
            raise
        except ReviewRequired:
            self._events.emit("runner.post_action.error", "后置动作结果待复核。", level="error")
            raise
        except Exception as exc:
            if action.type == "exit_game":
                await self._cleanup_after_error()
                message = "退出游戏未获确认，请检查设备。"
            elif action.type == "stop_redroid":
                message = f"停止 redroid 容器失败。{exc}"
            else:
                message = f"Post-action failed: {exc}"
            self._events.emit("runner.post_action.error", message, level="error")
            return message
        return None

    async def _run_post_command(self, command: str, timeout_seconds: int) -> None:
        command = (command or "").strip()
        if not command:
            self._logs.append("后置动作: 自定义命令为空，已跳过", color_key="WarningLogBrush")
            return
        timeout = max(1, int(timeout_seconds or 60))
        self._logs.append(f"后置动作: 执行自定义命令 → {command}", color_key="WarningLogBrush")
        await self._execute_shell_command(command, timeout)

    async def _execute_shell_command(self, command: str, timeout: int, *, log_output: bool = True) -> None:
        validate_command(command)
        if self._command_runner is not None:
            result = self._command_runner(command, timeout)
            if isawaitable(result):
                await result
            return
        try:
            proc = await spawn_command(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            except (TimeoutError, asyncio.CancelledError) as exc:
                if proc.returncode is None:
                    with suppress(ProcessLookupError):
                        proc.kill()
                with suppress(Exception):
                    await asyncio.wait_for(proc.communicate(), 5)
                if isinstance(exc, asyncio.CancelledError):
                    raise
                raise RuntimeError(f"自定义命令超时（>{timeout}s）") from exc
        except FileNotFoundError as exc:
            raise RuntimeError(f"自定义命令找不到可执行：{exc}") from exc
        stdout = stdout_b.decode("utf-8", errors="replace").strip() if stdout_b else ""
        stderr = stderr_b.decode("utf-8", errors="replace").strip() if stderr_b else ""
        rc = proc.returncode or 0
        if stdout and log_output:
            self._logs.append(f"  ↳ stdout: {stdout[:512]}", color_key="MessageLogBrush")
        if stderr and log_output:
            self._logs.append(f"  ↳ stderr: {stderr[:512]}", color_key="ErrorLogBrush" if rc else "TraceLogBrush")
        if rc != 0:
            raise RuntimeError(f"自定义命令退出码 {rc}")


def _build_resource_log() -> str:
    now = datetime.now()
    stamp = f"{now.year}/{now.month}/{now.day} {now:%H:%M:%S}"
    return f"Build Time:\n{stamp}\nResource Time:\n{stamp}"


def _strip_startup_retry_params(params: dict[str, Any]) -> dict[str, Any]:
    stripped = dict(params)
    for key in STARTUP_RETRY_PARAM_KEYS:
        stripped.pop(key, None)
    return stripped
