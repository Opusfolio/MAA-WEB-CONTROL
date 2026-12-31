"""One MaaCore AsstStart batch. All state changes run on its asyncio loop."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable
from typing import Any, Literal


Uncertainty = Literal["disconnected", "missing_receipt", "stop_failed", "gpu_device_removed", "out_of_memory",
                      "resource_mismatch", "battle_offline", "game_offline"]
NATIVE_FATAL = {
    "gpu_device_removed": "MaaCore 的 GPU 推理设备已失效，剩余任务已中止。请检查驱动并重启 Web 服务后复核。",
    "out_of_memory": "MaaCore 内存不足，剩余任务已中止。请检查主机或容器内存限制，释放内存后复核。",
    "resource_mismatch": "MaaCore 资源缺失或版本不匹配，请核对任务和资源后再运行。",
    "battle_offline": "战斗后检测到掉线，结算未确认。请核对游戏内掉落、理智和药石消耗，避免重复作战。",
    "game_offline": "游戏掉线，当前任务未确认完成。请核对登录状态、任务进度和消耗。",
}
CLIENT_FAILURES = {"start_game": "启动游戏客户端失败", "stop_game": "退出游戏失败"}
TASK_ISSUES = {
    "blackflow_stopped": "黑流树海策略失败并停止，请核对当前游戏画面",
    "blackflow_reward": "黑流树海开局奖励识别失败，已停止探索",
    "theme_locked": "目标主题尚未解锁，未更换",
    "theme_missing": "未找到目标主题，请核对游戏内名称",
    "save_exists": "无存档策略遇到现有存档，请保留存档并核对策略",
    "save_missing": "有存档策略未找到可继续的演算，请核对存档和策略",
}
_ERRORS = {
    **NATIVE_FATAL,
    "disconnected": "MaaCore 连接已失效，无法确认任务结果。",
    "missing_receipt": "MaaCore 任务回执不完整或核心异常，无法确认任务结果。",
    "stop_failed": "MaaCore 未确认停止，请重启服务后复核任务结果。",
}


def fatal_reason(details: object) -> Uncertainty | None:
    inner = details.get("details") if isinstance(details, dict) else None
    code = inner.get("error") if isinstance(inner, dict) else None
    if code == "GpuDeviceRemoved":
        return "gpu_device_removed"
    if code == "OutOfMemory":
        return "out_of_memory"
    return None


def client_failure(data: dict) -> str:
    """Advisory SubTaskError only. The enclosing chain decides the outcome."""
    if data.get("taskchain") == "StartUp" and data.get("subtask") == "StartGameTask":
        return "start_game"
    if data.get("taskchain") == "CloseDown" and data.get("subtask") == "StopGameTask":
        return "stop_game"
    return ""


def reclamation_conflict(data: dict) -> str:
    """Tales stops without an error on either opposite-mode landing screen."""
    if data.get("taskchain") != "Reclamation" or data.get("subtask") != "ProcessTask":
        return ""
    inner = data.get("details")
    if not isinstance(inner, dict) or inner.get("action") != "DoNothing":
        return ""
    node = inner.get("task")
    if node in ("PNS-Resume", "RA@PNS-Resume", "Tales@RA@PNS-Resume"):
        return "save_exists"
    if node in ("PIS-Commence", "RA@PIS-Commence", "Tales@RA@PIS-Commence"):
        return "save_missing"
    return ""


def task_issue(message: int, data: dict) -> str:
    """Known failed operations, even if the native cleanup itself succeeds."""
    if message == 20001:
        return reclamation_conflict(data)
    if message == 20003 and data.get("taskchain") == "Roguelike":
        inner = data.get("details")
        if not isinstance(inner, dict):
            return ""
        # A failed run may be an intentional restart. Only an explicit
        # failure stop disables the native process and leaves it in place.
        if (data.get("what") == "BlackFlowStrategyResult" and inner.get("succeeded") is False
                and inner.get("next_action") == "stop_run"):
            return "blackflow_stopped"
        if data.get("what") == "BlackFlowStartRun" and inner.get("status") in (
                "reward_page_missing", "reward_unrecognized", "reward_recognition_failed"):
            return "blackflow_reward"
    if data.get("taskchain") == "SwitchTheme":
        inner = data.get("details")
        if (message == 20002 and data.get("subtask") == "ProcessTask" and isinstance(inner, dict)
                and inner.get("task") == "SwitchThemeByNameLockedTheme" and inner.get("action") == "DoNothing"):
            return "theme_locked"
        if message == 20003 and data.get("subtask") == "SwitchThemeTask" and data.get("what") == "SwitchThemeNotFound":
            return "theme_missing"
    return ""


def resource_fault(data: dict) -> str:
    """Two explicit SubTaskError codes for which the desktop GUI stops the queue."""
    if data.get("subtask") == "ProcessTask" and data.get("what") == "UnknownTask":
        return "tasks"
    if (data.get("taskchain") == "Depot" and data.get("subtask") == "DepotRecognitionTask"
            and data.get("what") == "DepotTemplateLoadError"):
        return "item_ids"
    return ""


def offline_stop(message: int, data: dict, node: str = "OfflineConfirm") -> bool:
    """An actual Stop, never a candidate, a login click or an OCR message."""
    if message != 20001 or data.get("subtask") != "ProcessTask" or data.get("taskchain") == "StartUp":
        return False
    detail = data.get("details")
    task = detail.get("task") if isinstance(detail, dict) else None
    return (isinstance(task, str) and task.rsplit("@", 1)[-1] == node
            and detail.get("action") == "Stop")


def subtask_abort(message: int, data: dict, *, monitored: bool) -> Uncertainty | None:
    if message == 20000 and resource_fault(data):
        return "resource_mismatch"
    if offline_stop(message, data, "OfflineConfirmAfterBattle"):
        return "battle_offline"
    if not monitored and offline_stop(message, data):
        return "game_offline"
    return None


def require_native_bool(value: Any) -> bool:
    # A missing response is not an idle or successful acknowledgment. Older
    # ctypes wrappers may expose a C boolean as the integer 0 or 1.
    if type(value) not in (bool, int) or value not in (0, 1):
        raise RuntimeError("MaaCore 未返回有效状态。")
    return bool(value)


class CallbackBarrier:
    def __init__(self, ids: Iterable[int] = (), *, switch_ids: Iterable[int] = (),
                 login_monitor: int | None = None) -> None:
        self.ids = frozenset(ids)
        self._switch_ids = frozenset(switch_ids)
        self._monitored = type(login_monitor) is int and self.ids == {login_monitor} and not self._switch_ids
        self._switch_started: set[int] = set()
        self._active_chain: tuple[int, str] | None = None
        self.reason: Uncertainty | None = None
        self._succeeded: set[int] = set()
        self.task_issues: dict[int, str] = {}
        self._failed: set[int] = set()
        self._diagnostic_failure = False
        self._stopped = False
        self._finished = False
        self._changed = asyncio.Event()
        self.interrupt_requested = self._interrupt_accepted = False

    @property
    def _ready(self) -> bool:
        return self._stopped or self._finished or self.reason is not None

    def request_interrupt(self, task_id: int) -> None:
        """Wake the owner of this single-task batch; never synthesize a terminal."""
        if (type(task_id) is int and self.ids == {task_id} and not self._ready
                and not self._succeeded and not self._failed and not self._switch_ids):
            self.interrupt_requested = True
            self._changed.set()

    @property
    def needs_interrupt(self) -> bool:
        return (self.interrupt_requested and not self._interrupt_accepted
                and not self._ready and not self._succeeded and not self._failed)

    def interrupted(self, task_id: int) -> bool:
        return (type(task_id) is int and self.ids == {task_id} and self._interrupt_accepted
                and self.status == 'Stopped' and not self._succeeded and not self._failed)

    @property
    def status(self) -> str | None:
        if self.reason:
            return "Failed"
        if self._stopped:
            return "Stopped"
        if self._failed or self._diagnostic_failure or self._succeeded.intersection(self.task_issues):
            return "Failed"
        return "Completed" if self._finished else None

    @property
    def completed_with_errors(self) -> bool:
        return bool(self._finished and not self.reason and (self._failed or self.task_issues)
                    and self._succeeded.difference(self.task_issues))

    def task_completed(self, task_id: int) -> bool:
        return (not self.reason and type(task_id) is int and task_id in self._succeeded
                and task_id not in self.task_issues)

    @property
    def active_task(self) -> tuple[int, str] | None:
        """ReportRequest has no task ID. Use the current FIFO chain, never guess from the queue."""
        active = self._active_chain
        if not active or self._ready or self.interrupt_requested or active[0] in self._failed | self._succeeded:
            return None
        return active

    def task_open(self, task_id: int) -> bool:
        return (type(task_id) is int and task_id in self.ids and not self._ready
                and not self.interrupt_requested and self.status is None and task_id not in self._succeeded)

    def invalidate(self, reason: Uncertainty) -> None:
        if not self.reason or reason == "stop_failed":
            self.reason = reason
        self._changed.set()

    def check(self) -> None:
        if self.reason:
            raise RuntimeError(_ERRORS[self.reason])

    def accept(self, message: int, details: Any) -> bool:
        """Return whether to publish this callback to logs and the execution ledger."""
        data = details if isinstance(details, dict) else {}
        if message == 2 and data.get("what") in ("Disconnect", "ResolutionChanged"):
            # Not Reconnecting, Reconnected, ScreencapFailed or a WebSocket event.
            self.invalidate("disconnected")
        elif message in (0, 1, 5):  # InternalError, InitFailed, current handle destroyed
            self.invalidate("missing_receipt")
        if message != 3 and not 10000 <= message < 30000:
            return True
        if not self.ids:
            # Allow pre-start diagnostics, never an unsolicited success.
            if message == 10000:
                self._diagnostic_failure = True
            return message not in (3, 10002)
        if self._ready:
            return False
        task_id = data.get("taskid")
        if "taskid" in data and (type(task_id) is not int or task_id not in self.ids):
            return False
        if task_id in self._switch_ids and message in (10001, 10000, 10002):
            # AccountSwitch is optional (the desired account may already be
            # selected). Only a matching StartUp chain can release the queue.
            started = task_id in self._switch_started
            if (data.get("taskchain") != "StartUp" or (message == 10001 and started)
                    or (message != 10001 and not started)):
                self.invalidate("missing_receipt")
                return False
            if message == 10001:
                self._switch_started.add(task_id)
        # A subtask diagnostic alone cannot stop a different chain, a later
        # attempt, or a batch for which the native start was never observed.
        chain = data.get("taskchain")
        if (message == 10001 and type(task_id) is int
                and task_id not in self._succeeded and task_id not in self._failed):
            self._active_chain = (task_id, chain) if isinstance(chain, str) and chain else None
        elif issue := task_issue(message, data):
            if self.active_task != (task_id, chain) or task_id in self.task_issues:
                return False
            # Keep native terminal IDs intact so missing drains and conflicting
            # terminals still hit the normal receipt checks.
            self.task_issues[task_id] = issue
        elif reason := subtask_abort(message, data, monitored=self._monitored):
            if self._active_chain != (task_id, chain):
                return False
            self.invalidate(reason)
        elif message in (10000, 10002, 10004) and self._active_chain and self._active_chain[0] == task_id:
            self._active_chain = None
        if message == 3:
            # Assistant::working_proc reports *failed* IDs in finished_tasks too.
            # Its FIFO message thread posts each outcome before this drain marker.
            done = data.get("finished_tasks")
            if (not isinstance(done, list) or len(done) != len(self.ids)
                    or any(type(i) is not int for i in done) or set(done) != self.ids
                    or (task_id is not None and task_id != done[-1])):
                return False
            if self.ids != self._succeeded | self._failed:
                self.invalidate("missing_receipt")
                return False
            self._finished = True
            self._changed.set()
        elif message == 10004:
            # The native worker's catch-all can emit {} after losing the chain.
            if task_id is None:
                self.invalidate("missing_receipt")
                return False
            self._stopped = True
            self._changed.set()
        elif message in (10000, 10002):
            fatal = fatal_reason(data) if message == 10000 else None
            if fatal:
                # These clear the native queue without AllTasksCompleted. Never retry.
                self.invalidate(fatal)
            if task_id is None:
                return False
            own, opposite = ((self._failed, self._succeeded) if message == 10000
                             else (self._succeeded, self._failed))
            if task_id in opposite:
                self.invalidate("missing_receipt")
                return False
            if task_id in own:
                return False
            own.add(task_id)
        return True

    async def wait(self, running: Callable[[], bool], *, poll: float, timeout: float,
                   interrupt: Callable[[], Awaitable[None]] | None = None) -> None:
        """Both native idle and a matching terminal event are required, in either order."""
        loop = asyncio.get_running_loop()
        deadline = None
        while True:
            self.check()
            self._changed.clear()
            try:
                busy = require_native_bool(await asyncio.to_thread(running))
            except Exception as exc:
                self.invalidate("missing_receipt")
                raise RuntimeError("无法确认 MaaCore 是否空闲。") from exc
            self.check()
            delay = max(poll, .01)
            if busy:
                deadline = None
                if interrupt is not None and self.needs_interrupt:
                    await interrupt()  # No detached worker that could stop the next batch.
                    continue
                if self._ready:
                    delay = min(delay, .5)
            elif self._ready:
                return
            else:
                if deadline is None:
                    deadline = loop.time() + timeout
                delay = min(delay, deadline - loop.time())
                if delay <= 0:
                    self.invalidate("missing_receipt")
                    self.check()
            try:
                await asyncio.wait_for(self._changed.wait(), delay)
            except TimeoutError:
                pass

    async def stop(self, stop: Callable[[], bool], running: Callable[[], bool], *,
                   started: bool, poll: float, timeout: float, interrupt: bool = False) -> None:
        """A rejected, timed-out or interrupted native stop poisons the handle."""
        if interrupt and not (started and self.needs_interrupt):
            return  # Natural outcome or user stop won the race for the native lock.
        self._interrupt_accepted = False
        try:
            async with asyncio.timeout(timeout):
                if not require_native_bool(await asyncio.to_thread(stop)):
                    raise RuntimeError("MaaCore 拒绝了停止请求。")
                if started:
                    while require_native_bool(await asyncio.to_thread(running)):
                        await asyncio.sleep(max(poll, .01))
                    if interrupt:
                        # Unlike a user stop, acceptance + idle alone cannot
                        # authorize another start. wait() still needs the FIFO
                        # TaskChainStopped, or a natural terminal and drain.
                        self._interrupt_accepted = True
                        return
                    # stop can clear the queue before the first TaskChainStart.
                    self._stopped = True
                    self._finished = False
                    self._changed.set()
        except asyncio.CancelledError:
            self.invalidate("stop_failed")
            raise
        except Exception as exc:
            self.invalidate("stop_failed")
            raise RuntimeError(_ERRORS["stop_failed"]) from exc
