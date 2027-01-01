from __future__ import annotations

import asyncio
import ctypes
from contextlib import contextmanager
from copy import deepcopy
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Mapping

from .adb_connection import MODIFIED_ADB, connection_preset, connection_target, normalize_touch_mode
from .callback_privacy import decode_callback_details, login_callback, public_resource_fault
from .callback_safety import (CLIENT_FAILURES, NATIVE_FATAL, TASK_ISSUES, CallbackBarrier, client_failure,
                              offline_stop, reclamation_conflict, require_native_bool, resource_fault, task_issue)
from .connection_diagnostics import ConnectionDiagnostics, public_connection
from .copilot_logs import (
    append_copilot_log, copilot_setup_message, missing_operators, public_copilot_error, public_copilot_file,
)
from .depot_receipts import depot_log_counts
from .events import EventBus
from .execution_ledger import profile_identity
from .fight_logs import FightLog
from .game_update import load_game_update
from .image_codec import encode_log_preview
from .inference import prepare_inference, read_inference_config
from .infrast_receipts import layout_failure, layout_warning, room_action
from .infrast_capture import InfrastCapture
from .infrast_logs import append_assignment_log, append_recycle_log, public_recycle_product
from .login_screen import is_wake_screen, wake_template
from .logs import MaaLogService
from .models import AppendCall, EventRecord, InferenceConfig, Profile, retired_connection
from .progression_logs import append_progression_log
from .game_data_reporting import Report, ReportOptions, deliver, prepare_report
from .reporting import REPORT_TARGETS, drop_notice, public_drop_error
from .recruit_recognition import parse_recruit_combinations as _parse_recruit_combinations
from .recruit_receipts import public_recruit_error, recruit_error_message, refresh_message, refresh_prompt
from .resource_paths import normalize_client_type, resource_incremental_roots
from .blackflow_logs import public_strategy_result
from .roguelike_logs import append_roguelike_log, routing_restart
from .routine_receipts import visit_failed
from .runner import DryRunMaaAdapter, MaaAdapter
from .stronghold import stronghold_progress
from .workshop_logs import append_workshop_log


DEFAULT_MAA_PYTHON_DIR = Path(r"E:\Project\C\MaaAssistantArknights\src\Python")
TOUCH_MODE_OPTION = 2
DEPLOYMENT_WITH_PAUSE_OPTION = 3
ADB_LITE_ENABLED_OPTION = 4
KILL_ADB_ON_EXIT_OPTION = 5
CLIENT_TYPE_OPTION = 6
SCREENSHOT_BUFFER_SIZE = 32 * 1024 * 1024
LOG_THUMBNAIL_CAPTURE_DELAY = 0.4
CALLBACK_DRAIN_TIMEOUT_SECONDS = 10.0
TASK_CHAIN_EVENTS = {
    "TaskChainStart": ("maa.task_chain.start", "Task chain started.", "info"),
    "TaskChainCompleted": ("maa.task_chain.completed", "Task chain completed.", "info"),
    "TaskChainError": ("maa.task_chain.error", "Task chain failed.", "error"),
    "TaskChainStopped": ("maa.task_chain.stopped", "Task chain stopped.", "warning"),
    "AllTasksCompleted": ("maa.task_chain.completed", "All tasks completed.", "info"),
}
SUB_TASK_EVENTS = {
    "SubTaskStart": ("maa.sub_task.start", "Sub task started.", "info"),
    "SubTaskCompleted": ("maa.sub_task.completed", "Sub task completed.", "info"),
    "SubTaskError": ("maa.sub_task.error", "Sub task failed.", "error"),
}

# AsstMsg integer values → logical event name (from AsstMsg C++ enum)
# TaskChain lifecycle receipts must be dispatched by message number.
_MSG_EVENT_MAP: dict[int, str] = {
    3: "AllTasksCompleted",
    10000: "TaskChainError",
    10001: "TaskChainStart",
    10002: "TaskChainCompleted",
    10004: "TaskChainStopped",
    20000: "SubTaskError",
    20001: "SubTaskStart",
    20002: "SubTaskCompleted",
}
_MSG_CONNECTION_INFO = 2
_MSG_SUB_TASK_EXTRA_INFO = 20003


class OfficialMaaAdapter:
    supports_switch_receipts = True

    # TaskData is process-global, not scoped to one Asst handle. Once enabled,
    # every later connection must explicitly restore the correct client chain.
    _game_overlay_loaded = False

    def __init__(
        self,
        core_dir: Path,
        user_dir: Path,
        connect_config: str = "General",
        python_dir: Path | None = DEFAULT_MAA_PYTHON_DIR,
        asst_cls: type[Any] | None = None,
        events: EventBus | None = None,
        log_service: MaaLogService | None = None,
        poll_interval: float = 0.5,
        inference_config: InferenceConfig | None = None,
    ) -> None:
        self._core_dir = core_dir
        self._resource_roots = (core_dir,)
        self._python_dir = python_dir
        self._user_dir = user_dir
        self._connect_config = "General" if retired_connection(connect_config) else connect_config
        self._asst_cls = asst_cls
        self._asst: Any | None = None
        self._callback: Any | None = None
        self._events = events
        self._log_service = log_service
        self._fight_log = FightLog()
        self._callback_events: list[EventRecord] = []
        self._native_lock = asyncio.Lock()
        self._generation = object()
        self._thumbnail_epoch: object | None = object()
        self._receipts = CallbackBarrier()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._poll_interval = poll_interval
        self._infrast_capture = InfrastCapture(enabled=False)
        self._last_image_error: str | None = None
        self._screenshot_benchmark: dict[str, Any] | None = None
        self._connection_diagnostics = ConnectionDiagnostics()
        self._connected = False
        self._update_requested = False
        self._update_connection = False
        self._tools_identity = ""
        self.inference_config = inference_config or InferenceConfig()
        self._inference_library: Any = None
        self._inference_prepared = False
        self._queued_ids: set[int] = set()
        self._login_monitor: int | None = None
        self._queued_switches: set[int] = set()
        self._ignore_requirements_ids: set[int] = set()
        self._roguelike_themes: dict[int, str] = {}
        self._theme_candidates: dict[int, set[str]] = {}
        self._theme_targets: dict[int, str] = {}
        self._exhibitions: set[int] = set()
        self._recruit_confirms = 0
        self._refresh_prompt_seen = False
        self._report_options: dict[int, ReportOptions] = {}
        self._pending_reports: set[asyncio.Task] = set()
        self._last_task_id = 0
        self.connection_target: tuple[str, str, str] | None = None
        self.resources_loaded = False
        self._has_started = False
        self._faulted = False
        self._capture_results: dict[int, bool] = {}
        self._capture_result_changed = asyncio.Event()

    @property
    def callback_events(self) -> list[EventRecord]:
        return list(self._callback_events)

    @property
    def task_chain_status(self) -> str | None:
        return self._receipts.status

    @property
    def uncertain_reason(self) -> str | None:
        return self._receipts.reason

    @property
    def restart_required(self) -> bool:
        return self._faulted or self.uncertain_reason == "gpu_device_removed"

    def task_completed(self, task_id: int) -> bool:
        return self._receipts.task_completed(task_id)

    def request_battle_stop(self, task_id: int) -> None:
        # The owner of the current single-chain batch stops and drains it.
        # Never schedule a detached stop that could hit the next run.
        if self._has_started:
            self._receipts.request_interrupt(task_id)

    @contextmanager
    def monitor_login(self, task_id: int):
        """Only the runner's scheduled listener can own this one queued chain."""
        if (self._has_started or self._login_monitor is not None or type(task_id) is not int
                or self._queued_ids != {task_id} or self._queued_switches):
            raise RuntimeError("定时登录恢复与当前任务不匹配。")
        self._login_monitor = task_id
        try:
            yield
        finally:
            self._login_monitor = None

    def request_login_stop(self, task_id: int) -> None:
        # Called synchronously while publishing the admitted dialog on our loop.
        if self._has_started:
            self._receipts.request_interrupt(task_id)

    def login_stop_confirmed(self, task_id: int) -> bool:
        return not self._has_started and self._receipts.interrupted(task_id)

    async def confirm_login_screen(self, task_id: int) -> bool:
        """Two independently acknowledged, private captures after native idle."""
        batch, generation, asst = self._receipts, self._generation, self._asst
        target = self.connection_target

        def same_batch() -> bool:
            return (self.is_connected and self._asst is asst and self._generation is generation
                    and target is not None and self.connection_target == target and batch is self._receipts
                    and batch.ids == {task_id} and not self._queued_ids and not self._has_started
                    and batch.status in ('Completed', 'Failed'))

        if type(task_id) is not int or not same_batch():
            return False
        try:
            async with asyncio.timeout(CALLBACK_DRAIN_TIMEOUT_SECONDS):
                pattern = await asyncio.to_thread(wake_template, self._resource_roots)
                if pattern is None:
                    return False
                for sample in range(2):
                    if sample:
                        await asyncio.sleep(.25)
                    if not same_batch():
                        return False
                    frame = await self.capture_image()  # not the last cached frame
                    if not frame or not same_batch() or not await asyncio.to_thread(is_wake_screen, frame, pattern):
                        return False
                    del frame
                    if not same_batch():
                        return False
                    self._thumbnail_epoch = None
                return True
        except (RuntimeError, OSError, ValueError):
            # Never turn an unavailable capture into a login. RunGuard still
            # checks the connection after both a match and a failed probe.
            return False

    @property
    def completed_with_errors(self) -> bool:
        return self._receipts.completed_with_errors

    @property
    def task_issue(self) -> str:
        return next(iter(self._receipts.task_issues.values()), "")

    @property
    def is_connected(self) -> bool:
        # 不能只看 _asst 是否创建：_prepare_handle 在真正 connect 之前就已经赋值，
        # 连接失败后仍为非 None，会让小工具/自动战斗永远跳过重连。
        return self._asst is not None and self._connected and not self._update_connection and not self.uncertain_reason

    def invalidate_connection(self) -> None:
        """Retire a drained handle before deliberately stopping its container."""
        self._generation = object()  # Ignore late disconnects from this handle only.
        self._connected = False
        self.connection_target = None
        self._screenshot_benchmark = None

    @property
    def screenshot_benchmark(self) -> dict[str, Any] | None:
        if self._screenshot_benchmark is None:
            return None
        return deepcopy(self._screenshot_benchmark)

    @property
    def connection_metrics(self) -> dict[str, Any]:
        return deepcopy(self._connection_diagnostics.metrics) if self.is_connected else {}

    @property
    def last_image_error(self) -> str | None:
        return self._last_image_error

    async def connect_for_game_update(self, profile: Profile) -> bool:
        self._update_requested = True
        try:
            return await self.connect(profile)
        finally:
            self._update_requested = False

    async def connect(self, profile: Profile) -> bool:
        async with self._native_lock:
            if self._faulted:
                raise RuntimeError("MaaCore 上次停止结果未知，请重启服务后再连接。")
            if self.uncertain_reason == "gpu_device_removed":
                # Reconnecting the ADB handle cannot replace a lost process-wide GPU context.
                raise RuntimeError(NATIVE_FATAL["gpu_device_removed"])
            if self._has_started:
                raise RuntimeError("请在重新连接前先确认 MaaCore 已停止。")
            self._loop = asyncio.get_running_loop()
            self._generation = object()
            self._connection_diagnostics = ConnectionDiagnostics(normalize_client_type(profile.adb.client_type))
            self._fight_log = FightLog()
            self._screenshot_benchmark = None
            self._thumbnail_epoch = object()
            self._receipts = CallbackBarrier()
            self._queued_ids.clear()
            self._queued_switches.clear()
            self._ignore_requirements_ids.clear()
            self._roguelike_themes.clear()
            self._theme_candidates.clear()
            self._theme_targets.clear()
            self._exhibitions.clear()
            self._report_options.clear()
            self._last_task_id = 0
            self._capture_results.clear()
            self._capture_result_changed.set()
            self._connected = False
            self.connection_target = None
            target = connection_target(profile.adb)
            # Older profiles selected this same wrapper directly in adb_path.
            self._infrast_capture = InfrastCapture(enabled=target[0] == os.environ.get("MAA_WEB_ADB_PATH"))
            self._capture_hint(3, None)
            operation = asyncio.create_task(self._connect_with_retry(profile, target[0]))
            try:
                connected = await asyncio.shield(operation)
            except asyncio.CancelledError:
                await operation
                raise
            self._receipts.check()
            if connected:
                self.connection_target = target
                self._connected = True
            return connected

    async def append_task(self, call: AppendCall) -> int:
        async with self._native_lock:
            return await self._append_task(call)

    async def _append_task(self, call: AppendCall) -> int:
        asst = self._require_asst()
        if self._has_started:
            raise RuntimeError("MaaCore 当前批次尚未结束，不能追加任务。")
        operation = asyncio.create_task(asyncio.to_thread(asst.append_task, call.type, call.params))
        try:
            task_id = await asyncio.shield(operation)
        except asyncio.CancelledError:
            task_id = await operation
            if type(task_id) is int and task_id > 0:
                self._queued_ids.add(task_id)
                if call.type == "StartUp" and call.params.get("account_name"):
                    self._queued_switches.add(task_id)
            raise
        except Exception as exc:
            raise RuntimeError(f"MaaCore append_task failed for {call.type}.") from exc
        # AsstAppendTask 在参数校验失败时返回 0 而不是抛异常（Assistant.cpp:258-285），
        # 不检查就会出现「日志显示已添加、实际任务被静默丢弃」。
        self._receipts.check()
        if type(task_id) is not int or task_id <= 0:
            raise RuntimeError(
                f"MaaCore 拒绝了任务 {call.type}：参数校验未通过，请检查该任务的配置。"
            )
        if task_id <= self._last_task_id:
            self._receipts.invalidate("missing_receipt")
            raise RuntimeError("MaaCore 返回了重复或乱序的任务编号。")
        self._last_task_id = task_id
        if not self._queued_ids:
            self._ignore_requirements_ids.clear()
            self._roguelike_themes.clear()
            self._theme_candidates.clear()
            self._theme_targets.clear()
            self._exhibitions.clear()
            self._report_options.clear()
        if call.type == "SwitchTheme" and isinstance(call.params.get("themes"), list):
            self._theme_candidates[task_id] = {
                name.strip() for name in call.params["themes"] if isinstance(name, str)
                and 0 < len(name.strip()) <= 64 and name.strip().isprintable()
            }
        if call.type == "Custom" and call.params.get("task_names") == ["MiniGame@InteractiveExhibition@Begin"]:
            self._exhibitions.add(task_id)
        options = ReportOptions.from_task(call.type, call.params, self._connection_diagnostics.client_type)
        if options:
            self._report_options[task_id] = options
        if call.type == "Roguelike" and isinstance(call.params.get("theme"), str):
            self._roguelike_themes[task_id] = call.params["theme"]
        if call.type == "Copilot" and call.params.get("ignore_requirements") is True:
            self._ignore_requirements_ids.add(task_id)
        self._queued_ids.add(task_id)
        if call.type == "StartUp" and call.params.get("account_name"):
            self._queued_switches.add(task_id)
        return task_id

    async def reduce_fight(self, core_id: int, params: dict, current) -> bool:
        batch, generation = self._receipts, self._generation
        async with self._native_lock:
            if (not current() or not self._has_started or generation is not self._generation
                    or batch is not self._receipts or not batch.task_open(core_id)):
                return False
            setter = getattr(self._require_asst(), "set_task_params", None)
            if not callable(setter):
                return False
            operation = asyncio.create_task(asyncio.to_thread(setter, core_id, params))
            try:
                accepted = await asyncio.shield(operation)
            except asyncio.CancelledError:
                await operation
                raise
            return accepted is True and current() and batch.task_open(core_id)

    async def start(self, wait: bool = True) -> bool:
        """wait=False 用于小工具/自动战斗：立刻返回，不阻塞 HTTP 请求到任务链结束。"""
        # Keep stop behind the native start call, but never behind the idle wait.
        async with self._native_lock:
            asst = self._require_asst()
            if self._has_started or not self._queued_ids:
                raise RuntimeError("MaaCore 正在运行或没有已追加的任务。")
            self._loop = asyncio.get_running_loop()
            if self._queued_switches and (self._queued_switches != self._queued_ids or len(self._queued_ids) != 1):
                raise RuntimeError("切换账号必须单独执行开始唤醒。")
            self._receipts = CallbackBarrier(self._queued_ids, switch_ids=self._queued_switches,
                                             login_monitor=self._login_monitor)
            self._login_monitor = None
            self._queued_ids.clear()
            self._queued_switches.clear()
            self._has_started = True  # a throwing wrapper may already have started the worker
            operation = asyncio.create_task(asyncio.to_thread(asst.start))
            try:
                started = require_native_bool(await asyncio.shield(operation))
            except asyncio.CancelledError:
                await operation  # keep the idle-check requirement even on rejection
                raise
            except Exception as exc:
                self._receipts.invalidate("missing_receipt")
                raise RuntimeError("MaaCore start failed.") from exc
            # A false return means the native thread wasn't idle. Retain the
            # idle-check requirement until stop has positively confirmed it.
            self._receipts.check()
        if started and wait:
            await self.wait_until_idle()
        return started

    async def stop(self) -> bool:
        async with self._native_lock:
            if self._asst is None:
                return True
            if self._faulted:
                raise RuntimeError("MaaCore 上次停止结果未知，请重启服务。")
            self._queued_ids.clear()
            self._queued_switches.clear()
            self._report_options.clear()
            try:
                await self._receipts.stop(self._asst.stop, self._asst.running, started=self._has_started,
                                          poll=self._poll_interval, timeout=CALLBACK_DRAIN_TIMEOUT_SECONDS)
            finally:
                self._faulted = self.uncertain_reason == "stop_failed"
                self._capture_hint(3, None)
            self._has_started = False
            return True

    async def get_image(self) -> bytes | None:
        """Capture current screen image from MaaCore (returns PNG bytes).

        AsstGetImage writes cv::imencode(".png") output into a caller-supplied
        buffer.  The buffer needs to cover high-DPI emulator frames too; 5 MB
        is not enough for some 4K PNG captures.
        """
        generation = self._generation
        image = await self._read_image(self._require_asst())
        return image if generation is self._generation else None

    async def _read_image(self, asst: Any) -> bytes | None:
        get_img = getattr(asst, "get_image", None)
        self._last_image_error = None
        if not callable(get_img):
            self._last_image_error = "MaaCore get_image is not available."
            return None
        try:
            data = await asyncio.to_thread(get_img, SCREENSHOT_BUFFER_SIZE)
            return _normalize_image_data(data)
        except Exception as exc:
            self._last_image_error = f"{type(exc).__name__}: {exc}"
            return None

    async def capture_image(self) -> bytes | None:
        asst = self._require_asst()
        generation = self._generation
        target = self.connection_target

        def check_handle() -> None:
            if generation is not self._generation or self._asst is not asst or self.connection_target != target:
                raise RuntimeError("截图期间连接已改变，未发送画面。")
            self._receipts.check()

        call_id = await asyncio.to_thread(self._request_capture, asst)
        if call_id <= 0:
            raise RuntimeError("MaaCore 主动截图失败")
        deadline = asyncio.get_running_loop().time() + CALLBACK_DRAIN_TIMEOUT_SECONDS
        while call_id not in self._capture_results:
            check_handle()
            self._capture_result_changed.clear()
            try:
                await asyncio.wait_for(self._capture_result_changed.wait(), max(0, deadline - asyncio.get_running_loop().time()))
            except TimeoutError as exc:
                raise RuntimeError("主动截图没有返回成功确认，未发送缓存画面。") from exc
        check_handle()  # an old request must not consume the new handle's matching call ID
        if not self._capture_results.pop(call_id):
            raise RuntimeError("主动截图失败，未发送缓存画面。")
        image = await self._read_image(asst)
        check_handle()
        return image

    @staticmethod
    def _request_capture(asst: Any) -> int:
        # Keep the actual wrapper alive on the worker, even if the HTTP request is cancelled.
        # v6.22 官方 Python wrapper 未包装此导出；固定 ABI 为 (handle, bool) -> int。
        library = getattr(type(asst), "_Asst__lib", None)
        handle = getattr(asst, "_Asst__ptr", None)
        if library is None or handle is None:
            raise RuntimeError("当前核心包装器不支持主动截图")
        capture = library.AsstAsyncScreencap
        capture.argtypes = [ctypes.c_void_p, ctypes.c_bool]
        capture.restype = ctypes.c_int
        return capture(handle, False)

    def _prepare_handle(self, profile: Profile) -> bool:
        self._update_connection = self._update_requested
        self._tools_identity = profile_identity(profile)
        asst_cls = self._resolve_asst_cls()
        self._user_dir.mkdir(parents=True, exist_ok=True)
        try:
            if not self._load_resources(asst_cls, profile):
                return False
        except Exception as exc:
            raise RuntimeError(f"Failed to load MaaCore from MAA_CORE_DIR: {self._core_dir}") from exc
        # The wrapper can outlive our current handle during a thumbnail/capture.
        # Pin the ctypes callback through the old wrapper's destruction, too.
        callback = self._build_callback(asst_cls)
        instance = asst_cls(callback=callback)
        if hasattr(asst_cls, "CallBackType"):
            instance._maa_web_callback = callback
        self._asst = instance
        self._callback = callback
        try:
            self._set_instance_options(profile)
        except Exception as exc:
            raise RuntimeError(f"MaaCore connect failed for ADB address: {profile.adb.address}") from exc
        return True

    async def _connect_with_retry(self, profile: Profile, adb_path: str) -> bool:
        if not await asyncio.to_thread(self._prepare_handle, profile):
            return False
        if self._log_service is not None:
            self._log_service.set_thumbnail_callback(self._schedule_thumbnail_capture)
        adb = profile.adb
        attempts: list[bool | None] = [None]
        if adb.allow_adb_restart:
            attempts.append(False)
        if adb.allow_adb_hard_restart:
            attempts.append(True)
        for hard in attempts:
            self._receipts.check()
            if hard is not None:
                # EventBus, logs and the decision to retry all belong to the owner loop.
                self._publish_adb_event("adb.hard_restart" if hard else "adb.restart",
                                        "强制结束 ADB 进程后重试连接……" if hard else "重启 ADB 服务后重试连接……",
                                        level="warning")
                await asyncio.to_thread(self._restart_adb_server, adb_path, hard=hard)
                self._receipts.check()
            await asyncio.to_thread(self._ensure_adb_connected, adb_path, adb.address)
            self._receipts.check()
            try:
                if await asyncio.to_thread(self._asst.connect, adb_path, adb.address,
                                           _profile_connect_config(profile, self._connect_config)):
                    return True
            except Exception as exc:
                raise RuntimeError(f"MaaCore connect failed for ADB address: {adb.address}") from exc
        return False

    def _ensure_adb_connected(self, adb_path: str, address: str) -> None:
        address = address.strip()
        if not _looks_like_tcp_adb_address(address):
            return
        try:
            subprocess.run(
                [adb_path, "connect", address],
                capture_output=True,
                timeout=10,
                check=False,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass

    def _restart_adb_server(self, adb_path: str, *, hard: bool) -> None:
        if hard:
            kill_cmd: list[str]
            if sys.platform == "win32":
                kill_cmd = ["taskkill", "/F", "/IM", "adb.exe"]
            else:
                kill_cmd = ["pkill", "-9", "adb"]
            try:
                subprocess.run(kill_cmd, capture_output=True, timeout=5, check=False)
            except (FileNotFoundError, subprocess.TimeoutExpired):
                pass
        else:
            try:
                subprocess.run(
                    [adb_path or "adb", "kill-server"],
                    capture_output=True,
                    timeout=5,
                    check=False,
                )
            except (FileNotFoundError, subprocess.TimeoutExpired):
                pass

    def _publish_adb_event(self, event_type: str, message: str, *, level: str = "info") -> None:
        if self._events is None:
            return
        self._events.publish(EventRecord.now(event_type, message, level=level))  # type: ignore[arg-type]
        if self._log_service is not None:
            color_key = "WarningLogBrush" if level == "warning" else "MessageLogBrush"
            self._log_service.append(message, color_key=color_key)

    def _set_instance_options(self, profile: Profile) -> None:
        setter = getattr(self._asst, "set_instance_option", None)
        if not callable(setter):
            raise RuntimeError("MaaCore set_instance_option is not available.")
        options = [
            (TOUCH_MODE_OPTION, normalize_touch_mode(profile.adb.touch_mode), "touch mode"),
            (DEPLOYMENT_WITH_PAUSE_OPTION, _bool_option(profile.adb.deployment_with_pause), "deployment with pause"),
            (ADB_LITE_ENABLED_OPTION, _bool_option(profile.adb.adb_lite_enabled), "ADB Lite"),
            (KILL_ADB_ON_EXIT_OPTION, _bool_option(profile.adb.kill_adb_on_exit), "kill ADB on exit"),
            (CLIENT_TYPE_OPTION, _normalize_client_type(profile.adb.client_type), "client type"),
        ]
        for key, value, label in options:
            if setter(key, value) is False:
                raise RuntimeError(f"MaaCore rejected {label}: {value}")

    def _load_resources(self, asst_cls: type[Any], profile: Profile) -> bool:
        self.resources_loaded = False
        self.prepare_inference()
        if not asst_cls.load(self._core_dir, user_dir=self._user_dir):
            return False
        roots = resource_incremental_roots(self._core_dir, profile.adb.client_type)
        for root in roots:
            if not asst_cls.load(self._core_dir, incremental_path=root):
                return False
        self._resource_roots = (self._core_dir, *roots)
        if self._update_requested or OfficialMaaAdapter._game_overlay_loaded:
            OfficialMaaAdapter._game_overlay_loaded = True
            if not load_game_update(asst_cls, self._core_dir, self._user_dir, self._update_requested,
                                    client_type=normalize_client_type(profile.adb.client_type)):
                raise RuntimeError("无法加载或恢复游戏更新识别链；请检查核心资源版本。")
        self.resources_loaded = True
        return True

    def prepare_inference(self) -> None:
        if not self._inference_prepared:
            self._inference_library = prepare_inference(self._core_dir, self.inference_config, self._user_dir)
            self._inference_prepared = True

    def _resolve_asst_cls(self) -> type[Any]:
        if self._asst_cls is not None:
            return self._asst_cls
        if self._python_dir is not None:
            python_dir = str(self._python_dir)
            if python_dir not in sys.path:
                sys.path.insert(0, python_dir)
        try:
            from asst.asst import Asst
        except ImportError as exc:
            raise RuntimeError(
                "Failed to import official MAA Python wrapper. "
                "Set MAA_PYTHON_DIR to the directory containing asst/asst.py."
            ) from exc
        self._asst_cls = Asst
        return Asst

    def _build_callback(self, asst_cls: type[Any]) -> Any:
        generation = self._generation

        def callback(message: int, details: Any, arg: Any = None) -> None:
            self._handle_callback(message, details, arg, generation=generation)

        callback_type = getattr(asst_cls, "CallBackType", None)
        return callback if callback_type is None else callback_type(callback)

    def _handle_callback(self, message: int, details: Any, arg: Any = None, *, generation: object | None = None) -> None:
        # MaaCore has its own FIFO callback thread. Marshal the whole receipt,
        # including ledger publication, onto the loop that owns this handle.
        if generation is None:
            generation = self._generation
        if generation is not self._generation:
            return
        batch = self._receipts
        if message == 30000 and isinstance(details, (bytes, str)) and len(details) > 1024 * 1024:
            return
        # This same object feeds callback history, subscribers, ledger and log cards.
        decoded_details = decode_callback_details(details)
        if message == _MSG_SUB_TASK_EXTRA_INFO and _callback_what(decoded_details) == "PenguinId":
            return
        if message == _MSG_CONNECTION_INFO:
            decoded_details = public_connection(decoded_details)
        elif message == _MSG_SUB_TASK_EXTRA_INFO and _callback_what(decoded_details) == "FastestWayToScreencap":
            decoded_details = public_connection({**decoded_details, "what": "FastestWayToScreencap"},
                                                legacy_screenshot=True)
        elif message == 20003 and decoded_details.get("what") == "BlackFlowStrategyResult":
            decoded_details = public_strategy_result(decoded_details)
        elif message == 20003 and _callback_what(decoded_details) == "InfrastRecycleProduct":
            decoded_details = public_recycle_product(decoded_details)
            if decoded_details is None:
                return
        elif message in (20001, 20002) and reclamation_conflict(decoded_details):
            node = decoded_details["details"]["task"]
            decoded_details = {k: decoded_details.get(k) for k in ("taskid", "taskchain", "subtask")}
            decoded_details["details"] = {"task": node, "action": "DoNothing"}
        elif message == 20000 and isinstance(decoded_details, dict):
            if client_failure(decoded_details):
                decoded_details = {k: decoded_details.get(k) for k in ("taskid", "taskchain", "subtask")}
            decoded_details = public_recruit_error(decoded_details)
            decoded_details = public_resource_fault(public_copilot_error(public_drop_error(decoded_details)))
            if (attempts := layout_failure(message, decoded_details)) is not None:
                decoded_details = {**decoded_details, "details": {"attempts": attempts} if attempts else {}}
        elif message == _MSG_SUB_TASK_EXTRA_INFO and _callback_what(decoded_details) in (
                "CopilotPrecheckFile", "CopilotListLoadTaskFileSuccess"):
            decoded_details = public_copilot_file(decoded_details)
        loop = self._loop
        try:
            current = asyncio.get_running_loop()
        except RuntimeError:
            current = None
        if loop is None or current is loop:
            self._consume_callback(generation, batch, message, decoded_details)
        elif loop.is_running():
            try:
                loop.call_soon_threadsafe(self._consume_callback, generation, batch, message, decoded_details)
            except RuntimeError:
                pass  # loop closed during shutdown, never publish on the native thread

    def _consume_callback(self, generation: object, batch: CallbackBarrier, message: int, decoded_details: Any) -> None:
        if generation is not self._generation:
            return  # new handles may reuse IDs and the old handle emits Destroyed
        if batch is not self._receipts and (message == 3 or message >= 10000):
            return
        # ReportRequest is private. Process it in FIFO order before any event publication.
        if message == 30000:
            self._queue_report(batch, decoded_details)
            return
        if message == 20000 and (failure := client_failure(decoded_details)):
            active, key = batch.active_task, decoded_details.get("taskid")
            if not self._has_started or not active or active[1] != decoded_details["taskchain"] or type(key) is not int:
                return
            if key == 0 and failure == "start_game":
                # StartUpTask runs its plugin directly. Its ID may still be 0.
                # Show the diagnostic without inventing a receipt for the active ID.
                for diagnostic in self._semantic_callback_events(message, decoded_details):
                    self._publish_callback_event(diagnostic)
                return
            if key != active[0]:
                return
        if isinstance(decoded_details, dict) and task_issue(message, decoded_details):
            if not self._has_started or not batch.active_task:
                return
            if (decoded_details.get("taskchain") == "Roguelike"
                    and self._roguelike_themes.get(batch.active_task[0]) != "BlackFlow"):
                return
        accepted = self._receipts.accept(message, decoded_details)
        if self.uncertain_reason:
            self._connected = False
            self.connection_target = None
            self._capture_result_changed.set()
        if not accepted:
            return
        if isinstance(decoded_details, dict) and decoded_details.get("taskchain") == "SwitchTheme":
            decoded_details = self._theme_receipt(message, decoded_details, batch.active_task)
        if message == 20001 and batch.reason in ("battle_offline", "game_offline"):
            # Keep only the admitted cause. Do not expose match data, OCR or previous nodes.
            node = "OfflineConfirmAfterBattle" if batch.reason == "battle_offline" else "OfflineConfirm"
            decoded_details = {k: decoded_details[k] for k in ("taskid", "taskchain", "subtask")}
            decoded_details["details"] = {"task": node, "action": "Stop"}
        if self._has_started or self.uncertain_reason:
            self._capture_hint(message, decoded_details)
        # Error thumbnails run after a delay. Do not let a failed daily chain
        # photograph the subsequent login screen, even on this same handle.
        if (offline_stop(message, decoded_details) or offline_stop(message, decoded_details, "OfflineConfirmAfterBattle")
                or message == 10001 and login_callback(decoded_details)):
            self._thumbnail_epoch = None
        elif message == 10001 and self._thumbnail_epoch is None:
            self._thumbnail_epoch = object()
        event = EventRecord.now(
            "maa.callback",
            f"MAA callback {message}",
            detail={"message": message, "details": decoded_details},
        )
        self._callback_events.append(event)
        self._publish_callback_event(event)
        for semantic_event in self._semantic_callback_events(message, decoded_details):
            self._publish_callback_event(semantic_event)
        if message == 4 and isinstance(decoded_details, dict) and decoded_details.get("what") == "Screencap":
            self._accept_capture_result(decoded_details)

    def _theme_receipt(self, message: int, data: dict, active: tuple[int, str] | None) -> dict:
        """Only a name from this task's submitted candidates can label the outcome."""
        key = data.get("taskid")
        inner = _sub_details(data)
        node = inner.get("task")
        missing = message == 20003 and data.get("what") == "SwitchThemeNotFound"
        theme_node = isinstance(node, str) and (node == "SwitchThemeByNameSelectTheme" or node in SWITCH_THEME_RESULT_LOGS)
        if not missing and not (message in (20000, 20001, 20002) and theme_node):
            return data
        public = {k: data[k] for k in ("taskid", "taskchain", "subtask", "what") if k in data}
        public["details"] = {} if missing else {"task": node}
        if not missing and inner.get("action") in ("DoNothing", "ClickSelf"):
            public["details"]["action"] = inner["action"]
        if type(key) is not int or active != (key, "SwitchTheme"):
            return public
        selected = (message == 20002 and node == "SwitchThemeByNameSelectTheme" and
                    data.get("subtask") == "ProcessTask" and inner.get("action") == "ClickSelf")
        if missing or selected:
            self._theme_targets.pop(key, None)
            result = inner.get("result")
            name = inner.get("theme") if missing else (result.get("text") if isinstance(result, dict) else None)
            if isinstance(name, str) and name in self._theme_candidates.get(key, ()):
                self._theme_targets[key] = name
        if (missing or message == 20002 and node in SWITCH_THEME_RESULT_LOGS) and key in self._theme_targets:
            public["details"]["theme"] = self._theme_targets.pop(key)
        return public

    def _queue_report(self, batch: CallbackBarrier, data: dict) -> None:
        active = batch.active_task
        if not self._has_started or not active or not self._loop or not self._loop.is_running():
            return
        task_id, chain = active
        options = self._report_options.get(task_id)
        name = data.get("subtask")
        if not options or options.chain != chain or not isinstance(name, str) or name not in REPORT_TARGETS:
            return
        report = prepare_report(data, task_id, options)
        if report is None or len(self._pending_reports) >= 4:
            if self._log_service is not None:
                reason = "设置或请求不匹配" if report is None else "上报队列已满"
                self._log_service.append(f"{REPORT_TARGETS[name]}上报已跳过，{reason}。", color_key="WarningLogBrush")
            return
        task = self._loop.create_task(self._send_report(report, self._generation, batch))
        self._pending_reports.add(task)
        task.add_done_callback(self._pending_reports.discard)

    async def _send_report(self, report: Report, generation: object, batch: CallbackBarrier) -> None:
        if (generation is not self._generation or batch is not self._receipts
                or batch.reason or batch.interrupt_requested or batch.status == "Stopped"):
            return
        try:
            confirmed = await asyncio.to_thread(deliver, report)
        except Exception:
            confirmed = False  # Never surface transport exceptions with private request details.
        if (self._log_service is not None and generation is self._generation and batch is self._receipts
                and self._has_started and not confirmed):
            self._log_service.append(f"{report.service}上报未获确认，请核对服务状态。", color_key="WarningLogBrush")

    def _capture_hint(self, message: int, details: Any) -> None:
        try:
            self._infrast_capture.observe(message, details)
        except OSError:
            # A diagnostic bridge must never swallow the task callback or prevent shutdown.
            self._publish_adb_event("adb.capture_warning", "基建原生截图通道切换失败，请检查运行目录。", level="warning")

    def _accept_capture_result(self, details: dict[str, Any]) -> None:
        call_id = details.get("async_call_id")
        if type(call_id) is int:
            self._capture_results[call_id] = details.get("details", {}).get("ret") is True
            if len(self._capture_results) > 32:
                self._capture_results.pop(next(iter(self._capture_results)))
            self._capture_result_changed.set()

    def _semantic_callback_events(self, message: int, details: Any) -> list[EventRecord]:
        # Some SubTaskError receipts also identify a specific setup failure via "what".
        # TaskChainExtraInfo has a "what" field, unlike the lifecycle receipts.
        sub_what = _callback_what(details)
        detail = {"message": message, "details": details, "what": sub_what}

        if message == 10003 and isinstance(details, dict):
            if text := routing_restart(details, self._receipts.active_task):
                if self._log_service is not None:
                    self._log_service.append(text, color_key="WarningLogBrush", raw=detail)
                return [EventRecord.now("maa.task_chain.extra", text, level="warning", detail=detail)]
            return []

        if message == 20001 and isinstance(details, dict) and details.get("subtask") == "ProcessTask":
            if issue := reclamation_conflict(details):
                text = "生息演算未执行。" + TASK_ISSUES[issue] + "。"
                if self._log_service is not None:
                    self._log_service.append(text, color_key="ErrorLogBrush", weight="Bold", raw=detail)
                return [EventRecord.now("maa.sub_task.error", text, level="error", detail=detail)]
            if self.uncertain_reason in ("game_offline", "battle_offline"):
                text = NATIVE_FATAL[self.uncertain_reason]
                if self._log_service is not None:
                    self._log_service.append(text, color_key="ErrorLogBrush", weight="Bold", split_mode="Both")
                return [EventRecord.now("maa.task_chain.error", text, level="error", detail=detail)]
            active = self._receipts.active_task
            task = _sub_details(details).get("task")
            if (active and active[1] == "Recruit" and details.get("taskchain") == "Recruit"
                    and type(details.get("taskid")) is int and details["taskid"] == active[0] and self._log_service is not None):
                if task == "RecruitConfirm":
                    self._recruit_confirms += 1
                    self._log_service.append(f"公招发起第 {self._recruit_confirms} 次确认操作（不代表已获得干员）",
                                             color_key="MessageLogBrush", raw=detail)
                elif not self._refresh_prompt_seen and refresh_prompt(details, _sub_details(details)):
                    self._refresh_prompt_seen = True
                    self._log_service.append("公招发起标签刷新确认，等待核心回执。", color_key="MessageLogBrush")
            if (active and active[1] == "Custom" and active[0] in self._exhibitions
                    and details.get("taskchain") == "Custom" and details.get("taskid") == active[0]
                    and task in ("CheckEncounter-Uncollected", "MiniGame@InteractiveExhibition@CheckEncounter-Uncollected")):
                self._exhibitions.discard(active[0])
                text = "奇象巡展发现暂未收录的奇象，请返回游戏手动完成战斗。"
                if self._log_service is not None:
                    self._log_service.append(text, color_key="WarningLogBrush", weight="Bold", raw=detail)
                return [EventRecord.now("maa.sub_task.start", text, level="warning", detail=detail),
                        EventRecord.now("maa.tools.exhibition", text, level="warning", detail={})]

        if self._log_service is not None and isinstance(details, dict):
            if message == 10001:
                self._recruit_confirms = 0
                self._refresh_prompt_seen = False
                key = details.get("taskid") if details.get("taskchain") == "Fight" else None
                self._fight_log = FightLog(key if type(key) is int else None)
            elif message in (3, 10000, 10002, 10004):
                self._fight_log = FightLog()
            elif message in (20001, 20003):
                self._fight_log.observe(self._log_service, message, details, detail)
            if (details.get("taskchain") == "Roguelike" and message in (20001, 20002, 20003)
                    or message == 20003 and not details.get("taskchain") and sub_what == "BlackFlowStartRun"):
                task_id = details.get("taskid")
                theme = self._roguelike_themes.get(task_id, "") if type(task_id) is int else ""
                append_roguelike_log(self._log_service, message, details, detail, theme)

        if message in (_MSG_CONNECTION_INFO, _MSG_SUB_TASK_EXTRA_INFO) and sub_what == "FastestWayToScreencap":
            self._record_screenshot_benchmark(details, detail)
            return []

        # ── ConnectionInfo (msg=2): connection state and diagnostics ──
        if message == _MSG_CONNECTION_INFO:
            if isinstance(details, dict):
                if sub_what in ("ConnectFailed", "Disconnect", "ResolutionChanged", "Reconnecting"):
                    self._screenshot_benchmark = None
                notice = self._connection_diagnostics.observe(details)
                if notice and self._log_service is not None:
                    text, color = notice
                    self._log_service.append(text, color_key=color, raw=detail)
            return []

        # ── TaskChain events (10001 / 10002 / 10000 / 10004 / 3) ──────────────
        msg_name = _MSG_EVENT_MAP.get(message, "")
        if msg_name in TASK_CHAIN_EVENTS:
            if message == 10000 and self.uncertain_reason in NATIVE_FATAL:
                text = NATIVE_FATAL[self.uncertain_reason]
                if self._log_service is not None:
                    self._log_service.append(text, color_key="ErrorLogBrush", weight="Bold", split_mode="Both", chain=details)
                return [EventRecord.now("maa.task_chain.error", text, level="error", detail=detail)]
            if self._receipts.interrupt_requested and message in (10002, 10004, 3):
                # Preserve the raw native receipt, not its misleading green
                # completion or an apparent manual stop in the semantic log.
                text = '登录已失效，当前任务未确认完成。'
                if message != 3 and self._log_service is not None:
                    self._log_service.append(text, color_key='WarningLogBrush', raw=detail)
                return [EventRecord.now('maa.task_chain.error', text, level='warning', detail=detail)]
            if (message == 10002 and isinstance(details, dict) and type(details.get("taskid")) is int
                    and details["taskid"] in self._receipts.task_issues):
                issue = self._receipts.task_issues[details["taskid"]]
                return [EventRecord.now("maa.task_chain.error", TASK_ISSUES[issue] + "。", level="error", detail=detail)]
            if self._log_service is not None:
                self._append_task_chain_log(msg_name, details, detail)
            event_type, text, level = TASK_CHAIN_EVENTS[msg_name]
            if message == 3 and self.task_chain_status == "Failed":
                event_type, text, level = "maa.task_chain.error", "Queue drained with errors.", "error"
            return [EventRecord.now(event_type, text, level=level, detail=detail)]

        # ── SubTask Start / Completed / Error (20001 / 20002 / 20000) ─────────
        if msg_name in SUB_TASK_EVENTS:
            event_type, text, level = SUB_TASK_EVENTS[msg_name]
            setup = ""
            if message == 20000 and isinstance(details, dict):
                if notice := drop_notice(details):
                    text, level = notice
                    if self._log_service is not None:
                        color = "WarningLogBrush" if level == "warning" else "ErrorLogBrush"
                        self._log_service.append(text, color_key=color, raw=detail)
                    return [EventRecord.now(event_type, text, level=level, detail=detail)]
                field = resource_fault(details)
                if (attempts := layout_failure(message, details)) is not None:
                    setup = layout_warning(attempts) + "。请检查基建总览是否被遮挡、缩放是否正常，以及截图是否完整。"
                elif failure := client_failure(details):
                    setup = CLIENT_FAILURES[failure] + "。请检查区服、redroid 中的游戏安装情况和 ADB 连接。"
                elif field:
                    public = public_resource_fault(details)
                    names = "、".join(public["details"][field])
                    label = "仓库物品模板加载失败" if field == "item_ids" else "匹配流程引用了未定义的任务"
                    setup = label + (f"（{names}）" if names else "") + "。" + NATIVE_FATAL["resource_mismatch"]
                else:
                    setup = recruit_error_message(details) or copilot_setup_message(details)
            if self._log_service is not None:
                if setup:
                    self._log_service.append(setup, color_key="ErrorLogBrush", weight="Bold", raw=detail)
                else:
                    self._append_sub_task_log(msg_name, details, detail)
            return [EventRecord.now(event_type, setup or text, level=level, detail=detail)]

        # ── SubTaskExtraInfo (20003): "what" in JSON is the actual sub-type ───
        if message == _MSG_SUB_TASK_EXTRA_INFO:
            if self._log_service is not None:
                self._append_extra_info_log(sub_what, details, detail)
            return [EventRecord.now("maa.sub_task.extra", sub_what or "extra", level="debug", detail=detail)]

        return []

    def _record_screenshot_benchmark(self, details: dict, raw_detail: dict[str, Any]) -> None:
        # Both callback types pass through public_connection. A candidate's
        # cost cannot stand in for a missing measurement of the chosen method.
        payload = details["details"]
        cost = payload.get("cost", "???")
        method = payload["method"]
        benchmark = {"kind": "screenshot", "method": method, "cost": cost}
        if payload.get("alternatives"):
            benchmark["alternatives"] = payload["alternatives"]
        self._screenshot_benchmark = benchmark
        if self._log_service is None:
            return
        if cost == "???":
            text, color = f"截图测速不可用 ({method})", "ErrorLogBrush"
        else:
            ms = int(cost)
            text = f"最快截图耗时: {ms:,}ms ({method})"
            color = "WarningLogBrush" if ms > 400 else "TraceLogBrush"
        self._log_service.append(text, color_key=color, tooltip=benchmark, raw=raw_detail)

    def _append_task_chain_log(self, what: str, details: Any, raw_detail: dict[str, Any]) -> None:
        task_name = _task_name(details)
        if what == "TaskChainStart":
            self._log_service.append(
                f"开始任务: {task_name}",
                chain=details,
                color_key="MessageLogBrush",
                split_mode="Before",
                raw=raw_detail,
            )
            return
        if what == "TaskChainCompleted":
            if details.get("taskchain") == "Copilot":
                self._log_service.append("自动战斗任务链结束，通关结果请以结算回执为准。", color_key="MessageLogBrush", raw=raw_detail, chain=details)
                return
            if details.get("taskchain") == "Infrast":
                self._log_service.append("基建任务链结束，换班结果以房间和助理回执为准。", color_key="MessageLogBrush", raw=raw_detail, chain=details)
                return
            chain = details.get("taskchain")
            color = "MessageLogBrush"
            if chain == "Mall":
                message = "信用收支任务链结束，访友和信用作战结果请查看分项回执。"
            elif chain == "Fight":
                message = "理智作战任务链结束，实际次数请以结算回执为准。"
            else:
                message, color = f"完成任务: {task_name}", "SuccessLogBrush"
            sanity = _sanity_suffix(details)
            if sanity:
                message = f"{message}\n{sanity}"
            self._log_service.append(message, color_key=color, raw=raw_detail, chain=details)
            return
        if what == "TaskChainError":
            # A failed login can leave the list of accounts visible on the device.
            capture = self._thumbnail_epoch is not None and bool(details.get("taskchain")) and not login_callback(details)
            self._log_service.append(
                f"任务出错: {task_name}",
                chain=details,
                color_key="ErrorLogBrush",
                weight="Bold",
                split_mode="Both",
                thumbnail={"capture": True, "placeholder": True} if capture else None,
                raw=raw_detail,
            )
            return
        if what == "TaskChainStopped":
            self._log_service.append("已停止", color_key="WarningLogBrush", split_mode="Both", raw=raw_detail, chain=details)
            return
        if what == "AllTasksCompleted":
            return

    def _append_sub_task_log(self, what: str, details: Any, raw_detail: dict[str, Any]) -> None:
        if what == "SubTaskCompleted" and isinstance(details, dict) and details.get("taskchain") == "Infrast":
            if action := room_action(details):
                color = "WarningLogBrush" if action[1] == "recheck" else "MessageLogBrush"
                self._log_service.append(action[2], color_key=color, raw=raw_detail)
            return
        if what == "SubTaskCompleted" and isinstance(details, dict) and details.get("taskchain") == "SwitchTheme":
            result = SWITCH_THEME_RESULT_LOGS.get(str(_sub_details(details).get("task", "")))
            if result is not None:
                text, color = result
                if name := _sub_details(details).get("theme"):
                    text += f" · {name}"
                self._log_service.append(text, color_key=color, raw=raw_detail)
            return
        if what == "SubTaskError":
            if isinstance(details, dict) and visit_failed(20000, details):
                self._log_service.append("访问好友失败，核心可能继续执行信用收支的其他步骤。请核对访友回执。",
                                         color_key="WarningLogBrush", raw=raw_detail)
                return
            if isinstance(details, dict) and missing_operators(self._log_service, details, raw_detail):
                return
            if _sub_task_name(details) == "ProcessTask":
                return
            text = _sub_task_message(details, "任务出错")
            self._log_service.append(text, color_key="ErrorLogBrush", weight="Bold", raw=raw_detail)

    def _append_extra_info_log(self, extra_what: str, details: Any, raw_detail: dict[str, Any]) -> None:  # noqa: C901
        # SubTaskExtraInfo JSON: {"taskchain":..., "what":"StageDrops", "details":{...}}
        # Actual event payload lives in details["details"].
        d = _sub_details(details)
        ls = self._log_service

        if extra_what in ("OperProgressSummary", "OperProgressDetail"):
            if isinstance(details, dict) and details.get("taskchain") in (None, "", "OperProgress"):
                append_progression_log(ls, extra_what, d)
            return
        if extra_what.startswith(("MaterialSynthesis", "AutoRaisePotential")) and append_workshop_log(ls, extra_what, d, raw_detail):
            return
        if extra_what == "PixelPaintProgress":
            from .image_tools import GRID_SIZE, PIXEL_PALETTE

            done, total, color = d.get("done"), d.get("total"), d.get("color")
            if type(done) is not int or type(total) is not int or not 0 <= done <= total <= GRID_SIZE ** 2 or total == 0:
                ls.append("像素画进度数据无效", color_key="WarningLogBrush", raw=raw_detail)
            elif done == total:
                ls.append("像素画完成", color_key="SuccessLogBrush", raw=raw_detail)
            else:
                text = f"像素画 {done}/{total}"
                if type(color) is int and 0 <= color < len(PIXEL_PALETTE):
                    raw_detail = {**raw_detail, "pixel_color": "#%02x%02x%02x" % PIXEL_PALETTE[color]}
                    text += f" · 色号 {color}"
                ls.append(text, color_key="InfoLogBrush", raw=raw_detail)
            return
        if extra_what == "AnnihilationEntryNotFound":
            if (details.get("taskchain") == "Fight" and details.get("subtask") == "StageNavigationTask"
                    and type(details.get("taskid")) is int and details["taskid"] == self._fight_log.task_id):
                ls.append("未找到剿灭入口，本次跳过，请核对本周进度或入口识别。", color_key="WarningLogBrush", raw=raw_detail)
            return
        if extra_what == "InfrastRecycleProduct":
            if details.get("taskchain") == "Infrast":
                append_recycle_log(ls, d, raw_detail)
            return
        if extra_what in EXTRA_INFO_MESSAGES:
            keys = ("name", "facility", "itemName", "quantity", "count", "reason", "stage", "status", "phase", "tags", "tag", "message", "done", "total", "color")
            visible = {key: d[key] for key in keys if key in d}
            text = EXTRA_INFO_MESSAGES[extra_what]
            if visible:
                text += "\n" + json.dumps(visible, ensure_ascii=False)
            ls.append(text, color_key="WarningLogBrush" if "Failed" in extra_what or "Aborted" in extra_what else "InfoLogBrush", raw=raw_detail)
            return
        if extra_what == "SwitchThemeSkipped":
            ls.append("未填写候选主题，跳过更换主题", color_key="InfoLogBrush", raw=raw_detail)
            return
        if extra_what == "SwitchThemeNotFound":
            ls.append("未找到主题" + (f" · {d['theme']}" if d.get("theme") else ""), color_key="ErrorLogBrush", raw=raw_detail)
            return

        # ── 作战 ──────────────────────────────────────────────────────────────
        if extra_what == "StageDrops":
            stage_obj = d.get("stage") or {}
            stage_code = (stage_obj.get("stageCode") if isinstance(stage_obj, dict) else None) or "未知关卡"
            stats = d.get("stats") or []
            cur_times = int(d.get("cur_times") or 0)
            lines: list[str] = []
            if isinstance(stats, list):
                sorted_stats = sorted(
                    (s for s in stats if isinstance(s, dict)),
                    key=lambda s: (-(s.get("addQuantity") or 0), -(s.get("quantity") or 0)),
                )
                for s in sorted_stats:
                    name = s.get("itemName") or s.get("itemId") or "未知"
                    if name == "furni":
                        name = "家具"
                    total = s.get("quantity") or 0
                    add = s.get("addQuantity") or 0
                    lines.append(f"{name} : {total} (+{add})" if add > 0 else f"{name} : {total}")
            drop_text = "\n".join(lines) if lines else "无掉落"
            text = f"{stage_code} 掉落统计:\n{drop_text}"
            if cur_times > 0:
                text += f"\n当前次数 : {cur_times}"
            ls.append(text, color_key="InfoLogBrush", split_mode="Before",
                      thumbnail={"capture": True, "placeholder": True},
                      tooltip={"kind": "stage_drops", "stage": stage_code, "cur_times": cur_times},
                      raw=raw_detail)
            return

        if extra_what == "StageInfo":
            ls.append(f"开始战斗: {d.get('name', '')}", color_key="MessageLogBrush", raw=raw_detail)
            return

        if extra_what == "StageInfoError":
            ls.append("关卡识别错误", color_key="ErrorLogBrush", weight="Bold",
                      split_mode="Both", thumbnail={"capture": True, "placeholder": True}, raw=raw_detail)
            return

        if extra_what == "StageQueueStageNotFound":
            ls.append(f"关卡队列未找到 {d.get('stage_code', '')}", color_key="WarningLogBrush", raw=raw_detail)
            return
        if extra_what in ("StrongholdStrategy", "StrongholdStrategiesCompleted", "StrongholdSettlement"):
            text, color = stronghold_progress(extra_what, d)
            ls.append(text, color_key=color, raw=raw_detail)
            return

        if extra_what == "StageQueueUnableToAgent":
            ls.append(f"关卡队列 {d.get('stage_code', '')} 无法代理", color_key="InfoLogBrush", raw=raw_detail)
            return

        if extra_what == "StageQueueMissionCompleted":
            ls.append(f"关卡队列 {d.get('stage_code', '')} - {d.get('stars', 0)} ★",
                      color_key="InfoLogBrush", raw=raw_detail)
            return

        if extra_what in {"SanityBeforeStage", "FightTimes", "UseMedicine"}:
            return  # FightLog handles these measurements.

        if extra_what in {"DepotInfo", "Depot"}:
            items = _parse_depot_items(d)
            final = d.get("done") is True
            done = final and bool(items)
            title = "仓库识别中"
            if final:
                title = "仓库识别回执为空或格式异常，未确认库存"
                if items:
                    title = "仓库识别完成" if "data" in d and extra_what == "DepotInfo" else "旧版仓库回执（仅供查看）"
            if items:
                lines = [f"{item.get('itemName') or item['itemId']} × {item['count']}" for item in items[:30]]
                text = title + "\n" + "\n".join(lines)
                if len(items) > 30:
                    text += f"\n...共 {len(items)} 种"
            else:
                text = title
            ls.append(text, color_key="InfoLogBrush", split_mode="Before",
                      tooltip={"kind": "depot", "items": items, "done": done}, raw=raw_detail)
            self._publish_callback_event(EventRecord.now(
                "maa.tools.depot", title, level="warning" if final and not items else "info",
                detail={"done": done, "items": items},
            ))
            return

        # MaaCore 发的是 OperBoxInfo，details = {done, all_opers[], own_opers[]}
        # 未拥有列表由 all_opers 里 own=false 的项算出（OperBoxRecognitionTask.cpp:62-101）。
        if extra_what in {"OperBoxInfo", "OperBox"}:
            own, not_own = _split_oper_box(d)
            done = d.get("done") is True and isinstance(d.get("all_opers"), list) and bool(own)
            text = f"干员识别完成: 已拥有 {len(own)} 人，未拥有 {len(not_own)} 人" if done else "干员识别中…"
            ls.append(text, color_key="InfoLogBrush", split_mode="Before",
                      tooltip={"kind": "operbox", "own_count": len(own), "not_own_count": len(not_own), "done": done},
                      raw=raw_detail)
            return

        # ── 公招 ──────────────────────────────────────────────────────────────
        if extra_what == "RecruitTagsDetected":
            self._refresh_prompt_seen = False
            tags = d.get("tags") or []
            tag_text = "\n".join(str(t) for t in tags) if tags else "无"
            ls.append(f"公招识别结果:\n{tag_text}", color_key="InfoLogBrush", split_mode="Before",
                      thumbnail={"capture": True, "placeholder": True},
                      tooltip={"kind": "recruit_tags", "tags": tags}, raw=raw_detail)
            return

        if extra_what == "RecruitResult":
            level = d.get("level") if type(d.get("level")) is int else 0
            combinations = _parse_recruit_combinations(d)
            color_key = "RareOperatorLogBrush" if level >= 5 else "InfoLogBrush"
            ls.append(f"{level} ★ Tags", color_key=color_key,
                      weight="Bold" if level >= 5 else "Regular",
                      tooltip={"kind": "recruit_result", "level": level, "result": combinations},
                      raw=raw_detail)
            return

        if extra_what == "RecruitTagsSelected":
            tags = d.get("tags") or []
            tag_text = "\n".join(str(t) for t in tags) if tags else "无"
            ls.append(f"尝试点选标签:\n{tag_text}", color_key="MessageLogBrush", raw=raw_detail)
            return

        if extra_what == "RecruitTagsRefreshed":
            ls.append(refresh_message(d), color_key="MessageLogBrush", raw=raw_detail)
            return

        if extra_what == "RecruitConfirm":
            ls.append("公招确认操作（不代表已获得干员）", color_key="MessageLogBrush", raw=raw_detail)
            return

        if extra_what == "RecruitSpecialTag":
            tag = d.get("tag", "")
            ls.append(f"高稀有度 Tag: {tag}", color_key="RareOperatorLogBrush",
                      weight="Bold", raw=raw_detail)
            return

        if extra_what == "RecruitRobotTag":
            ls.append(f"支援机械 Tag: {d.get('tag', '')}", color_key="InfoLogBrush", raw=raw_detail)
            return

        if extra_what == "RecruitSupportOperator":
            ls.append(f"使用助战干员: {d.get('name', '')}", color_key="InfoLogBrush", raw=raw_detail)
            return

        if extra_what == "RecruitNoPermit":
            msg = "继续刷新" if bool(d.get("continue")) else "招募许可证不足"
            ls.append(msg, color_key="MessageLogBrush", raw=raw_detail)
            return

        if extra_what == "RecruitSlotCompleted":
            ls.append("当前公招位完成", color_key="SuccessLogBrush", raw=raw_detail)
            return

        # ── 基建 ──────────────────────────────────────────────────────────────
        if extra_what == "EnterFacility":
            facility = _facility_name(d)
            index = _index_one_based(d.get("index"))
            ls.append(f"当前设施: {facility} {index:02d}", color_key="MessageLogBrush",
                      split_mode="Before",
                      tooltip={"kind": "facility", "facility": facility, "index": index},
                      raw=raw_detail)
            return

        if extra_what.startswith(("CustomInfrast", "ProductChangeFail")) and append_assignment_log(
                ls, extra_what, d, raw_detail, _facility_name(d)):
            return

        if extra_what == "ProductIncorrect":
            ls.append("产品识别错误", color_key="ErrorLogBrush", raw=raw_detail)
            return

        if extra_what == "ProductUnknown":
            ls.append("未知产品类型", color_key="ErrorLogBrush", raw=raw_detail)
            return

        if extra_what == "ProductChanged":
            ls.append("产品已更换", color_key="InfoLogBrush", raw=raw_detail)
            return

        if extra_what == "ProductOfFacility":
            ls.append(f"产品: {d.get('product', '')}", color_key="MessageLogBrush", raw=raw_detail)
            return

        if extra_what == "InfrastConfirmButton":
            # No text; only signals a screenshot update.
            ls.append("", color_key="MessageLogBrush", show_time=False,
                      thumbnail={"capture": True, "placeholder": True}, raw=raw_detail)
            return

        if extra_what == "NotEnoughStaff":
            facility = _facility_name(d)
            index = _index_one_based(d.get("index"))
            ls.append(f"可用干员不足: {facility} {index:02d}", color_key="ErrorLogBrush", raw=raw_detail)
            return

        if extra_what == "CustomInfrastRoomGroupsMatch":
            ls.append(f"选用编组: {d.get('group', '')}", color_key="MessageLogBrush", raw=raw_detail)
            return

        if extra_what == "CustomInfrastRoomGroupsMatchFailed":
            groups = d.get("groups") or []
            groups_text = ", ".join(str(g) for g in groups) if isinstance(groups, list) else str(groups)
            ls.append(f"编组匹配失败: {groups_text}", color_key="WarningLogBrush", raw=raw_detail)
            return

        if extra_what == "CustomInfrastRoomOperators":
            names = d.get("names") or []
            names_text = ", ".join(str(n) for n in names) if isinstance(names, list) else str(names)
            ls.append(f"上班干员: {names_text}", color_key="MessageLogBrush", raw=raw_detail)
            return

        if extra_what == "InfrastTrainingIdle":
            ls.append("当前无技能训练中", color_key="MessageLogBrush", raw=raw_detail)
            return

        if extra_what == "InfrastTrainingCompleted":
            op = d.get("operator", "")
            skill = d.get("skill", "")
            level = d.get("level", 0)
            ls.append(f"[{op}] {skill}\n训练等级: {level} 训练完成", color_key="InfoLogBrush", raw=raw_detail)
            return

        if extra_what == "InfrastTrainingTimeLeft":
            op = d.get("operator", "")
            skill = d.get("skill", "")
            level = d.get("level", 0)
            time_left = d.get("time", "")
            ls.append(f"[{op}] {skill}\n训练等级: {level}\n剩余时间: {time_left}",
                      color_key="InfoLogBrush", raw=raw_detail)
            return

        if extra_what == "CreditFullOnlyBuyDiscount":
            ls.append(f"信用已满，仅购买折扣品 ({d.get('credit', 0)})",
                      color_key="MessageLogBrush", raw=raw_detail)
            return

        # ── 作战指挥 (Copilot) ────────────────────────────────────────────────
        if extra_what == "BattleFormation":
            formation = d.get("formation") or []
            opers = ", ".join(str(o) for o in formation) if isinstance(formation, list) else str(formation)
            ls.append(f"编队阵容:\n[{opers}]", color_key="MessageLogBrush", raw=raw_detail)
            return

        if extra_what == "BattleFormationParseFailed":
            ls.append("编队文件解析失败", color_key="ErrorLogBrush", raw=raw_detail)
            return

        if extra_what == "BattleFormationSelected":
            selected = d.get("selected", "")
            group = d.get("group_name", "")
            text = f"{group} => {selected}" if group and group != selected else selected
            ls.append(f"已选干员: {text}", color_key="MessageLogBrush", raw=raw_detail)
            return

        if extra_what.startswith(("BattleFormation", "Copilot")):
            task_id = details.get("taskid") if isinstance(details, dict) else None
            ignore = type(task_id) is int and task_id in self._ignore_requirements_ids
            if append_copilot_log(ls, extra_what, d, raw_detail, ignore=ignore):
                return

        # ── 保全导航 (SSS) ────────────────────────────────────────────────────
        if extra_what == "SSSStage":
            ls.append(f"当前关卡: {d.get('stage', '')}", color_key="InfoLogBrush", raw=raw_detail)
            return

        if extra_what == "SSSSettlement":
            why = d.get("why", "")
            ls.append(why or "保全导航结算", color_key="InfoLogBrush", raw=raw_detail)
            return

        if extra_what == "SSSGamePass":
            ls.append("保全导航通过！", color_key="RareOperatorLogBrush", weight="Bold", raw=raw_detail)
            return

        if extra_what == "UnsupportedLevel":
            ls.append(f"不支持的关卡: {d.get('level', '')}", color_key="ErrorLogBrush", raw=raw_detail)
            return

        # ── 生息演算 ──────────────────────────────────────────────────────────
        if extra_what == "ReclamationReport":
            ls.append(
                f"演算完成\n勋章: {d.get('total_badges', 0)}(+{d.get('badges', 0)})"
                f"\n建设点: {d.get('total_construction_points', 0)}(+{d.get('construction_points', 0)})",
                color_key="MessageLogBrush", raw=raw_detail)
            return

        if extra_what == "ReclamationProcedureStart":
            ls.append(f"任务开始 {int(d.get('times') or 0)} 次", color_key="InfoLogBrush", raw=raw_detail)
            return

        if extra_what == "ReclamationSmeltGold":
            ls.append(f"黄金提炼 {int(d.get('times') or 0)} 次", color_key="MessageLogBrush", raw=raw_detail)
            return

    def _schedule_thumbnail_capture(self, card_id: str) -> None:
        """Pin the generation so a delayed thumbnail never uses a new connection."""
        loop = self._loop
        if loop is not None and loop.is_running() and self._thumbnail_epoch is not None:
            asyncio.run_coroutine_threadsafe(
                self._capture_and_attach_thumbnail(card_id, self._generation, self._thumbnail_epoch), loop
            )

    async def _capture_and_attach_thumbnail(self, card_id: str, generation: object | None = None,
                                            epoch: object | None = None) -> None:
        """Capture a real screenshot and replace the placeholder on the given card."""
        if self._log_service is None or self._asst is None:
            return
        if generation is None:
            generation = self._generation
        if epoch is None:
            epoch = self._thumbnail_epoch
        try:
            await asyncio.sleep(LOG_THUMBNAIL_CAPTURE_DELAY)
            if generation is not self._generation or epoch is None or epoch is not self._thumbnail_epoch:
                return
            image_data = await self.get_image()
            if image_data:
                # A direct return to the title can precede TaskChainError by
                # seconds without any OfflineConfirm. Never publish this frame.
                pattern = await asyncio.to_thread(wake_template, self._resource_roots)
                if pattern is not None and await asyncio.to_thread(is_wake_screen, image_data, pattern):
                    return
                preview_image = await asyncio.to_thread(encode_log_preview, image_data)
                if generation is self._generation and epoch is self._thumbnail_epoch and not self.uncertain_reason:
                    self._log_service.attach_real_thumbnail(card_id, image_data, preview_image)
        except Exception:
            pass

    def _publish_callback_event(self, event: EventRecord) -> None:
        if self._events is None:
            return
        if event.type.startswith("maa.tools.") and self._tools_identity:
            event.detail["identity"] = self._tools_identity
        # Do not defer this a second time: the ledger must consume all preceding
        # callbacks before the task waiting for terminal confirmation can resume.
        self._events.publish(event)

    async def wait_until_idle(self) -> None:
        asst = self._require_asst()
        batch = self._receipts
        generation = self._generation

        async def interrupt() -> None:
            async with self._native_lock:
                if (batch is not self._receipts or generation is not self._generation
                        or asst is not self._asst or not self._has_started and batch.needs_interrupt):
                    batch.invalidate('missing_receipt')
                    batch.check()
                try:
                    await batch.stop(asst.stop, asst.running, started=self._has_started, interrupt=True,
                                     poll=self._poll_interval, timeout=CALLBACK_DRAIN_TIMEOUT_SECONDS)
                finally:
                    self._faulted = batch.reason == 'stop_failed'

        await batch.wait(asst.running, poll=self._poll_interval, timeout=CALLBACK_DRAIN_TIMEOUT_SECONDS,
                         interrupt=interrupt)
        if batch is self._receipts:
            self._capture_hint(3, None)
            self._report_options.clear()
            self._has_started = False

    def _require_asst(self) -> Any:
        self._receipts.check()
        if self._asst is None:
            raise RuntimeError("MaaCore is not connected.")
        return self._asst


def create_maa_adapter(
    project_root: Path,
    events: EventBus,
    env: Mapping[str, str] | None = None,
    asst_cls: type[Any] | None = None,
    log_service: MaaLogService | None = None,
) -> MaaAdapter:
    source_env = os.environ if env is None else env
    adapter_name = ""
    core_dir_str = ""

    if env is None:
        config_file = project_root / "data" / "adapter.json"
        if config_file.exists():
            try:
                file_cfg = json.loads(config_file.read_text(encoding="utf-8"))
                adapter_name = str(file_cfg.get("adapter", "")).strip().lower()
                core_dir_str = str(file_cfg.get("core_dir", "")).strip()
            except Exception:
                pass

    if not adapter_name:
        adapter_name = source_env.get("MAA_ADAPTER", "").strip().lower()
    if not core_dir_str:
        core_dir_str = source_env.get("MAA_CORE_DIR", "").strip()

    if adapter_name not in {"official", "real"}:
        return DryRunMaaAdapter()

    if not core_dir_str:
        raise RuntimeError("MAA_CORE_DIR is required when MAA_ADAPTER=official or real.")

    core_path = Path(core_dir_str)
    python_dir = _resolve_python_dir(source_env.get("MAA_PYTHON_DIR"), core_path)
    user_dir = _optional_path(source_env.get("MAA_USER_DIR"), project_root / "data" / "runtime" / "maa")
    return OfficialMaaAdapter(
        core_dir=core_path,
        python_dir=python_dir,
        user_dir=user_dir,
        connect_config=source_env.get("MAA_CONNECT_CONFIG", "General"),
        asst_cls=asst_cls,
        events=events,
        log_service=log_service,
        inference_config=read_inference_config(project_root),
    )


def _optional_path(value: str | None, default: Path) -> Path:
    if value is None or not value.strip():
        return default
    return Path(value)


def _resolve_python_dir(value: str | None, core_dir: Path) -> Path:
    if value is not None and value.strip():
        return Path(value)
    bundled_python_dir = core_dir / "Python"
    if bundled_python_dir.exists():
        return bundled_python_dir
    return DEFAULT_MAA_PYTHON_DIR


def _profile_connect_config(profile: Profile, default: str) -> str:
    value = connection_preset(profile.adb, default)
    return "General" if value == MODIFIED_ADB else value


def _normalize_client_type(value: Any) -> str:
    return normalize_client_type(value)


def _bool_option(value: Any) -> str:
    return "1" if bool(value) else "0"


def _callback_what(details: Any) -> str:
    if isinstance(details, dict):
        value = details.get("what") or details.get("type") or details.get("event")
        return str(value or "")
    return ""


TASK_DISPLAY_NAMES = {
    "StartUp": "开始唤醒",
    "Fight": "理智作战",
    "Infrast": "基建换班",
    "Recruit": "自动公招",
    "Mall": "信用收支",
    "Award": "领取奖励",
    "Copilot": "自动战斗",
    "Roguelike": "肉鸽",
    "Reclamation": "生息演算",
    "SwitchTheme": "更换主题",
    "OperProgress": "干员培养",
    "CloseDown": "关闭游戏",
}

EXTRA_INFO_MESSAGES = {
    "RecruitPreservedTag": "公招保留命中标签的槽位",
    "RecruitPermitReserved": "公招：招聘许可达到保留阈值",
    "RecruitPermitCountRecognitionFailed": "招聘许可数量识别失败，本次跳过三星招募",
    "BlackFlowScrapTradeAborted": "黑流树海交易终止",
    "VisitFriendsFailed": "拜访好友未完成",
    "MaterialSynthesis": "材料合成进度",
}

SWITCH_THEME_RESULT_LOGS = {
    "SwitchThemeByNameConfirmTheme": ("已更换主题", "SuccessLogBrush"),
    "SwitchThemeByNameAlreadySet": ("已是目标主题，无需更换", "InfoLogBrush"),
    "SwitchThemeByNameLockedTheme": ("目标主题尚未解锁，未更换", "ErrorLogBrush"),
}

FACILITY_DISPLAY_NAMES = {
    "Mfg": "制造站",
    "Manufacture": "制造站",
    "Trade": "贸易站",
    "Power": "发电站",
    "Control": "控制中枢",
    "Reception": "会客室",
    "Office": "办公室",
    "Dorm": "宿舍",
    "Dormitory": "宿舍",
    "Training": "训练室",
    "Processing": "加工站",
    "Recycle": "回收站",
    "AssistantChange": "更换助理",
}


def _nested_what(details: Any) -> str:
    if isinstance(details, dict):
        for key in ("details", "detail", "data", "info"):
            nested = details.get(key)
            if isinstance(nested, dict):
                what = _callback_what(nested)
                if what:
                    return what
    return _callback_what(details)


def _item_id_to_name_map() -> dict[str, str]:
    """resource/item_index.json: {itemId: {name: ...}}，用于把仓库识别的纯 id 换成物品名。"""
    from .mapper import _drop_name_to_id_map

    try:
        return {item_id: name for name, item_id in _drop_name_to_id_map().items()}
    except Exception:
        return {}


def _parse_depot_items(details: Any) -> list[dict[str, Any]]:
    """Display only. The ledger separately requires a complete modern receipt."""
    if not isinstance(details, dict):
        return []
    data = depot_log_counts(details)
    if data is None:
        return []
    names = _item_id_to_name_map()
    return [{"itemId": key, "count": count, "itemName": names.get(key, "")} for key, count in data.items()]


def _split_oper_box(details: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """OperBoxInfo 只给 all_opers/own_opers，未拥有列表由 all_opers 的 own 标志算出。"""
    if not isinstance(details, dict):
        return [], []
    own_raw = details.get("own_opers")
    all_raw = details.get("all_opers")
    own = [item for item in own_raw if isinstance(item, dict)] if isinstance(own_raw, list) else []
    all_opers = [item for item in all_raw if isinstance(item, dict)] if isinstance(all_raw, list) else []
    owned_ids = {str(item.get("id") or item.get("name")) for item in own}
    owned_names = {item["name"] for item in own if isinstance(item.get("name"), str) and item["name"]}
    not_own = [
        item for item in all_opers
        if item.get("own") is False and str(item.get("id") or item.get("name")) not in owned_ids
        and str(item.get("name") or "") not in owned_names
    ]
    return own, not_own


def _task_name(details: Any) -> str:
    value = _nested_value(details, "taskchain", "task_chain", "task", "name", "task_id", "id")
    text = str(value or "未知任务")
    return TASK_DISPLAY_NAMES.get(text, text)


def _facility_name(details: Any) -> str:
    value = _nested_value(details, "facility", "facility_type", "name", "type")
    text = str(value or "设施")
    return FACILITY_DISPLAY_NAMES.get(text, text)


def _sub_task_message(details: Any, prefix: str) -> str:
    return f"{prefix}: {_sub_task_name(details)}"


def _sub_task_name(details: Any) -> str:
    value = _nested_value(details, "subtask", "task", "name", "what") or "子任务"
    return str(value)


def _sanity_suffix(details: Any) -> str:
    current = _nested_value(details, "current_sanity", "sanity_current", "current")
    maximum = _nested_value(details, "max_sanity", "sanity_max", "max")
    if current is None or maximum is None:
        return ""
    return f"理智: {current}/{maximum}"


def _sub_details(details: Any) -> Any:
    """Extract inner 'details' dict from a SubTaskExtraInfo callback payload.

    SubTaskExtraInfo JSON: {"taskchain":..., "what":"StageDrops", "details":{actual data}}
    """
    if isinstance(details, dict):
        inner = details.get("details")
        if isinstance(inner, dict):
            return inner
    return {}


def _normalize_image_data(data: Any) -> bytes | None:
    if not data:
        return None
    if isinstance(data, bytes):
        image = data
    elif isinstance(data, bytearray):
        image = bytes(data)
    elif isinstance(data, memoryview):
        image = data.tobytes()
    else:
        return None
    if not any(image):
        return None
    return _trim_png_buffer(image)


def _trim_png_buffer(image: bytes) -> bytes:
    if not image.startswith(b"\x89PNG\r\n\x1a\n"):
        return image
    offset = 8
    while offset + 8 <= len(image):
        chunk_len = int.from_bytes(image[offset:offset + 4], "big")
        chunk_type = image[offset + 4:offset + 8]
        chunk_end = offset + 12 + chunk_len
        if chunk_end > len(image):
            return image
        if chunk_type == b"IEND":
            return image[:chunk_end]
        offset = chunk_end
    return image


def _index_one_based(value: Any) -> int:
    try:
        return int(value) + 1
    except (TypeError, ValueError):
        return 0


def _nested_value(details: Any, *keys: str) -> Any:
    if not isinstance(details, dict):
        return None
    for key in keys:
        found = _find_key(details, key)
        if found is not None:
            return found
    return None


def _find_key(value: Any, key: str) -> Any:
    if isinstance(value, dict):
        if key in value and value[key] not in (None, ""):
            return value[key]
        for nested in value.values():
            found = _find_key(nested, key)
            if found is not None:
                return found
    if isinstance(value, list):
        for nested in value:
            found = _find_key(nested, key)
            if found is not None:
                return found
    return None


def _string_lines(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, dict):
        return [_drop_line(key, item) for key, item in value.items()]
    if isinstance(value, list):
        return [_line_from_value(item) for item in value]
    text = str(value)
    return [line for line in text.splitlines() if line]


def _drop_line(key: Any, value: Any) -> str:
    if isinstance(value, dict):
        total = value.get("quantity") or value.get("count") or value.get("total") or value.get("number") or 0
        delta = value.get("add") or value.get("increment") or value.get("delta") or value.get("new") or 0
        return f"{value.get('name') or key} : {total} (+{delta})"
    return f"{key} : {value}"


def _line_from_value(value: Any) -> str:
    if isinstance(value, dict):
        name = value.get("name") or value.get("itemName") or value.get("id") or "物品"
        total = value.get("quantity") or value.get("count") or value.get("total") or value.get("number")
        delta = value.get("add") or value.get("increment") or value.get("delta") or value.get("new")
        if total is not None:
            suffix = f" (+{delta or 0})" if delta is not None else ""
            return f"{name} : {total}{suffix}"
        return str(name)
    return str(value)


def _looks_like_tcp_adb_address(address: str) -> bool:
    host, sep, port = address.rpartition(":")
    return bool(host and sep and port.isdigit())
