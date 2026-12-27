"""One MaaCore AsstStart batch. All state changes run on its asyncio loop."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable
from typing import Any, Literal


Uncertainty = Literal["disconnected", "missing_receipt", "stop_failed"]
_ERRORS = {
    "disconnected": "MaaCore 连接已失效，无法确认任务结果。",
    "missing_receipt": "MaaCore 任务回执不完整或核心异常，无法确认任务结果。",
    "stop_failed": "MaaCore 未确认停止，请重启服务后复核任务结果。",
}


def require_native_bool(value: Any) -> bool:
    # A missing response is not an idle or successful acknowledgment. Older
    # ctypes wrappers may expose a C boolean as the integer 0 or 1.
    if type(value) not in (bool, int) or value not in (0, 1):
        raise RuntimeError("MaaCore 未返回有效状态。")
    return bool(value)


class CallbackBarrier:
    def __init__(self, ids: Iterable[int] = (), *, switch_ids: Iterable[int] = ()) -> None:
        self.ids = frozenset(ids)
        self._switch_ids = frozenset(switch_ids)
        self._switch_started: set[int] = set()
        self.reason: Uncertainty | None = None
        self._succeeded: set[int] = set()
        self._failed: set[int] = set()
        self._diagnostic_failure = False
        self._stopped = False
        self._finished = False
        self._ready = asyncio.Event()

    @property
    def status(self) -> str | None:
        if self.reason:
            return "Failed"
        if self._stopped:
            return "Stopped"
        if self._failed or self._diagnostic_failure:
            return "Failed"
        return "Completed" if self._finished else None

    @property
    def completed_with_errors(self) -> bool:
        return bool(self._finished and not self.reason and self._failed and self._succeeded)

    def task_completed(self, task_id: int) -> bool:
        return not self.reason and type(task_id) is int and task_id in self._succeeded

    def invalidate(self, reason: Uncertainty) -> None:
        if not self.reason or reason == "stop_failed":
            self.reason = reason
        self._ready.set()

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
        if self._ready.is_set():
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
            self._ready.set()
        elif message == 10004:
            # The native worker's catch-all can emit {} after losing the chain.
            if task_id is None:
                self.invalidate("missing_receipt")
                return False
            self._stopped = True
            self._ready.set()
        elif message in (10000, 10002):
            error = data.get("details")
            fatal = (message == 10000 and isinstance(error, dict)
                     and error.get("error") in ("OutOfMemory", "GpuDeviceRemoved"))
            if fatal:
                # These clear the native queue without AllTasksCompleted. Never retry.
                self.invalidate("missing_receipt")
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

    async def wait(self, running: Callable[[], bool], *, poll: float, timeout: float) -> None:
        """Both native idle and a matching terminal event are required, in either order."""
        loop = asyncio.get_running_loop()
        deadline = None
        while True:
            self.check()
            try:
                busy = require_native_bool(await asyncio.to_thread(running))
            except Exception as exc:
                self.invalidate("missing_receipt")
                raise RuntimeError("无法确认 MaaCore 是否空闲。") from exc
            self.check()
            delay = max(poll, .01)
            if busy:
                deadline = None
            elif self._ready.is_set():
                return
            else:
                if deadline is None:
                    deadline = loop.time() + timeout
                delay = min(delay, deadline - loop.time())
                if delay <= 0:
                    self.invalidate("missing_receipt")
                    self.check()
            if self._ready.is_set():
                await asyncio.sleep(min(delay, .5))
            else:
                try:
                    await asyncio.wait_for(self._ready.wait(), delay)
                except TimeoutError:
                    pass

    async def stop(self, stop: Callable[[], bool], running: Callable[[], bool], *,
                   started: bool, poll: float, timeout: float) -> None:
        """A rejected, timed-out or interrupted native stop poisons the handle."""
        try:
            async with asyncio.timeout(timeout):
                if not require_native_bool(await asyncio.to_thread(stop)):
                    raise RuntimeError("MaaCore 拒绝了停止请求。")
                if started:
                    while require_native_bool(await asyncio.to_thread(running)):
                        await asyncio.sleep(max(poll, .01))
                    # stop can clear the queue before the first TaskChainStart.
                    self._stopped = True
                    self._finished = False
                    self._ready.set()
        except asyncio.CancelledError:
            self.invalidate("stop_failed")
            raise
        except Exception as exc:
            self.invalidate("stop_failed")
            raise RuntimeError(_ERRORS["stop_failed"]) from exc
