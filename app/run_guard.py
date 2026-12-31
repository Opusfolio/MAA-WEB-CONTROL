"""Single-worker run marker. An uncertain execution must never be replayed.

The runner owns serialization on the event loop. This marker is intentionally
separate from user configuration, dispatch history and the accounting ledger:
it contains neither commands nor task parameters and cannot resume a job.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from .callback_safety import NATIVE_FATAL, require_native_bool
from .storage import _replace_with_retry


_REASONS = frozenset({*NATIVE_FATAL, "interrupted", "disconnected", "missing_receipt", "stop_failed",
                      "timeout", "storage_error", "cancelled", "unknown"})
_ID = re.compile(r"[0-9a-f]{32}")
_IDLE = {"version": 1, "phase": "idle"}
_BLOCKED = "执行结果待复核，已暂停启动。请先核实设备、任务进度和消耗，再到一键长草解除保护。"


class ReviewRequired(RuntimeError):
    """An HTTP or unattended caller must not retry this request."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("ambiguous marker")
    return result


def _validate(record: Any) -> None:
    if not isinstance(record, dict) or type(record.get("version")) is not int or record["version"] != 1:
        raise ValueError("invalid marker")
    if record == _IDLE:
        return
    if record.get("phase") not in ("running", "review"):
        raise ValueError("invalid phase")
    keys = {"version", "phase", "id", "since"}
    if record["phase"] == "review":
        keys.add("reason")
        if record.get("reason") not in _REASONS:
            raise ValueError("invalid reason")
    if record.keys() != keys or not _ID.fullmatch(record["id"]):
        raise ValueError("invalid marker fields")
    since = datetime.fromisoformat(record["since"])
    if since.tzinfo != timezone.utc or since.isoformat() != record["since"]:
        raise ValueError("invalid time")


class RunGuard:
    def __init__(self, path: Path | None = None) -> None:
        self._path = path
        self._active: str | None = None
        self._review: dict[str, str | None] | None = None
        self._start_token = uuid4().hex
        self.epoch = 0
        if path is None:
            return
        try:
            with path.open("rb") as src:
                content = src.read(2049)
            if len(content) > 2048:
                raise ValueError("oversized marker")
            record = json.loads(content, object_pairs_hook=_unique_fields)
            _validate(record)
        except FileNotFoundError:
            return  # First installation or upgrade from a version without markers.
        except (OSError, TypeError, ValueError, RecursionError):
            # Do not silently erase an unreadable marker on boot or expose its data.
            self._review = {"id": uuid4().hex, "reason": "storage_error", "since": None}
            return
        if record["phase"] != "idle":
            # Issue a fresh acknowledgement id on each process start. Never accept
            # a confirmation from a page that only observed the previous process.
            self._review = {"id": uuid4().hex, "reason": record.get("reason", "interrupted"),
                            "since": record["since"]}

    def _write(self, record: dict[str, Any]) -> None:
        path = self._path
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
        try:
            with tmp:
                tmp.write((json.dumps(record, separators=(",", ":")) + "\n").encode("ascii"))
                tmp.flush()
                os.fsync(tmp.fileno())
            _replace_with_retry(Path(tmp.name), path)
            if os.name == "posix":
                directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
        finally:
            Path(tmp.name).unlink(missing_ok=True)

    @property
    def blocked(self) -> bool:
        return self._review is not None

    @property
    def start_token(self) -> str | None:
        # Optimistic concurrency token, NOT an authorization credential.
        return None if self.blocked or self._active is not None else self._start_token

    def check_start(self, token: str | None) -> None:
        self.check()
        # Older clients can still start without a token. The Web client binds a
        # POST (including its 428 challenge) to the last idle state it observed.
        if token is not None and token != self.start_token:
            raise ReviewRequired("启动请求已失效或已被受理，请核对最新状态，不要重发。")

    def review(self, *, idle: bool) -> dict[str, Any] | None:
        if self._review is None:
            return None
        return {**self._review, "can_acknowledge": idle}

    def check(self, epoch: int | None = None) -> None:
        if self.blocked:
            raise ReviewRequired(_BLOCKED)
        if epoch is not None and epoch != self.epoch:
            # Work queued before/during a pause cannot slip through after a quick acknowledgement.
            raise ReviewRequired("此请求在上一次保护期间已失效，不会自动重试。")

    def begin(self) -> str:
        self.check()
        if self._active is not None:
            raise RuntimeError("运行记录仍占用中。")
        run_id = uuid4().hex
        try:
            self._write({"version": 1, "phase": "running", "id": run_id, "since": _now()})
        except OSError as exc:
            self.protect("storage_error", persist=False)
            raise ReviewRequired("无法写入运行保护记录，任务未启动。") from exc
        self._active = run_id
        self._start_token = uuid4().hex
        return run_id

    def protect(self, reason: str, *, persist: bool = True) -> None:
        if self.blocked:
            return  # First reason wins, even if the subsequent stop also fails.
        self.epoch += 1
        self._review = {"id": uuid4().hex, "reason": reason if reason in _REASONS else "unknown", "since": _now()}
        if persist:
            try:
                self._write({"version": 1, "phase": "review", **self._review})
            except OSError:
                # Original running marker still prevents dispatch on restart.
                self._review["reason"] = "storage_error"

    def finish(self) -> None:
        if self._active is None:
            return
        self._active = None
        if not self.blocked:
            try:
                self._write(_IDLE)
            except OSError:
                self.protect("storage_error", persist=False)

    def acknowledge(self, review_id: str, *, idle: bool) -> None:
        if not idle or self._active is not None:
            raise ReviewRequired("尚未确认空闲，不能解除保护。")
        if not self._review or self._review["id"] != review_id:
            raise ReviewRequired("待复核记录已变化，请刷新状态后重新核实。")
        try:
            self._write(_IDLE)
        except OSError as exc:
            raise ReviewRequired("无法保存复核结果，仍保持暂停。") from exc
        self._review = None
        self._start_token = uuid4().hex
        self.epoch += 1

    def check_adapter(self, adapter: Any) -> None:
        reason = getattr(adapter, "uncertain_reason", None)
        if isinstance(reason, str) and (reason in NATIVE_FATAL or reason in ("disconnected", "missing_receipt", "stop_failed")):
            self.protect(reason)
        self.check()

    def check_receipts(self, verify: Callable[[], None]) -> None:
        try:
            verify()
        except RuntimeError as exc:
            self.protect("unknown")
            raise ReviewRequired("任务回执未能正确记账，结果待复核。") from exc

    async def execute(self, adapter: Any, *, started: Callable[[], None] | None = None,
                      stopped: Callable[[], bool], require_task: int | None = None,
                      verify: Callable[[], None] | None = None) -> str:
        """One native start; handle both the blocking and external handshake paths.

        The adapter verifies task/queue ids. Unknown states, exceptions after
        entering start and absent startup receipts are not retryable failures.
        Cancellation is handled by the owning runner to distinguish timeouts.
        """
        self.check_adapter(adapter)
        if stopped():
            return "Stopped"
        try:
            receipt = await adapter.start() if started is None else await adapter.start(wait=False)
            self.check_adapter(adapter)
            # Alternate adapters may return an ambiguous receipt without raising.
            try:
                accepted = require_native_bool(receipt)
            except RuntimeError as exc:
                self.protect("missing_receipt")
                raise ReviewRequired(_BLOCKED) from exc
            if accepted and started is not None and not stopped():
                started()
                wait_idle = getattr(adapter, "wait_until_idle", None)
                if wait_idle is not None:
                    await wait_idle()
            self.check_adapter(adapter)
            # A user stop racing a failed write must not turn the run marker
            # back to idle: earlier daily actions may already have succeeded.
            if verify is not None:
                self.check_receipts(verify)
            status = adapter.task_chain_status
            if stopped():
                return "Stopped"
            if accepted:
                if status not in ("Completed", "Stopped", "Failed"):
                    self.protect("missing_receipt")
                if require_task is not None and status == "Completed":
                    completed = getattr(adapter, "task_completed", None)
                    if not callable(completed) or completed(require_task) is not True:
                        self.protect("missing_receipt")
                self.check()
                return status
        except ReviewRequired:
            raise
        except Exception as exc:
            reason = getattr(adapter, "uncertain_reason", None)
            self.protect(reason if isinstance(reason, str) else "unknown")
            raise ReviewRequired(_BLOCKED) from exc
        raise RuntimeError("MaaCore start failed.")
