from __future__ import annotations

import asyncio
import json
import os
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from pydantic import BaseModel, Field

from .events import EventBus
from .host_commands import is_docker_command, spawn_command
from .models import EmulatorLaunchConfig, EventRecord, SchedulerConfig, TimerSlot
from .run_guard import ReviewRequired, RunGuard
from .schedule_policy import plan_minute, requires_once_confirmation, resolve_once_at
from .storage import _replace_with_retry


_HISTORY_LIMIT = 50


class SchedulerConflict(ValueError):
    """The caller must refresh the schedule before applying this edit."""


class _Dispatch(BaseModel):
    scheduled_at: str
    slot_index: int
    profile_name: str
    status: str = "pending"
    message: str = "等待派发"


class _Runtime(BaseModel):
    # A full history must not evict a claim for the current minute.
    fired: dict[str, set[int]] = Field(default_factory=dict)
    history: list[_Dispatch] = Field(default_factory=list)


class SchedulerService:
    """Atomically claim each local minute and dispatch at most one slot."""

    def __init__(
        self,
        events: EventBus,
        config_path: Path,
        run_callback: Any = None,
        preflight: Callable[[str], None] | None = None,
        guard: RunGuard | None = None,
    ) -> None:
        self._events = events
        self._config_path = config_path
        self._run_callback = run_callback
        self._preflight = preflight
        self._guard = guard or RunGuard()
        self._config = SchedulerConfig(revision=0)
        self._runtime = _Runtime()
        self._task: asyncio.Task[None] | None = None
        self._dispatches: dict[asyncio.Task[tuple[str, str]], _Dispatch] = {}
        self.load_config()

    @property
    def config(self) -> SchedulerConfig:
        return self._config.model_copy(deep=True)

    @property
    def history(self) -> list[dict[str, Any]]:
        return [entry.model_dump(mode="json") for entry in self._runtime.history]

    def update_config(self, config: SchedulerConfig) -> SchedulerConfig:
        revision = self._config.revision or 0
        if config.revision is not None and config.revision != revision:
            raise SchedulerConflict("定时配置已变更，请刷新后重试")
        updated = config.model_copy(deep=True)
        now = datetime.now()
        for index, slot in enumerate(updated.slots):
            old = self._config.slots[index] if index < len(self._config.slots) else None
            if old == slot:
                continue  # Includes post-action saves of an unchanged legacy rule.
            slot.once_at = resolve_once_at(slot, old, now, self._runtime.fired)
        if config.revision is None and requires_once_confirmation(self._config.slots, updated.slots):
            raise SchedulerConflict("请刷新定时配置后再重新启用或修改单次定时")
        updated.revision = revision + 1
        self._save_config(updated, self._runtime)
        self._config = updated
        self._events.publish(EventRecord.now("scheduler.config.updated", "Scheduler config updated."))
        return self.config

    def start(self) -> None:
        if self._task and not self._task.done():
            return
        self._task = asyncio.create_task(self._tick_loop())
        self._events.publish(EventRecord.now("scheduler.started", "Scheduler started."))

    async def stop(self) -> None:
        tasks: list[asyncio.Task[Any]] = [*self._dispatches]
        if self._task is not None:
            tasks.append(self._task)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._task = None
        self._events.publish(EventRecord.now("scheduler.stopped", "Scheduler stopped."))

    def load_config(self) -> None:
        if not self._config_path.exists():
            return
        try:
            data = json.loads(self._config_path.read_text(encoding="utf-8"))
            config = SchedulerConfig.model_validate(data)
            runtime = _Runtime.model_validate(data.get("_runtime", {}))
        except (OSError, ValueError):
            self._events.publish(EventRecord.now("scheduler.error", "无法加载定时配置或触发记录", level="error"))
            return
        if config.revision is None:
            config.revision = 0
        runtime.history = runtime.history[:_HISTORY_LIMIT]
        for entry in runtime.history:
            if entry.status == "pending":
                entry.status, entry.message = "interrupted", "服务重启，派发结果未知，不再补跑"
        self._config, self._runtime = config, runtime

    def _save_config(self, config: SchedulerConfig, runtime: _Runtime) -> None:
        # Config (including once disablement) and claims must commit together.
        path = self._config_path
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = config.model_dump(mode="json")
        payload["_runtime"] = runtime.model_dump(mode="json")
        tmp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
        try:
            with tmp:
                json.dump(payload, tmp, ensure_ascii=False, indent=2)
                tmp.write("\n")
                tmp.flush()
                os.fsync(tmp.fileno())
            _replace_with_retry(Path(tmp.name), path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)

    async def _tick_loop(self) -> None:
        while True:
            try:
                self._tick(datetime.now())
            except Exception as exc:
                self._events.publish(EventRecord.now("scheduler.error", f"Scheduler error: {exc}", level="error"))
            await asyncio.sleep(15)

    def _tick(self, now: datetime) -> None:
        if not self._config.enabled:
            return
        snapshot = self._config
        plan = plan_minute(snapshot.slots, now, self._runtime.fired)
        if not plan.claimed and not plan.disable:
            return

        # Keep the pending winner ahead of skipped entries when history is full.
        entries = []
        if plan.dispatch is not None:
            entries.append(_Dispatch(
                scheduled_at=plan.minute, slot_index=plan.dispatch,
                profile_name=snapshot.slots[plan.dispatch].profile_name,
            ))
        for indices, status, message in (
            (plan.conflicts, "conflict", "同一分钟仅执行首个到期项，已跳过"),
            (plan.expired, "expired", "已错过单次定时，已停用，不再补跑"),
            (plan.review, "review", "单次定时缺少有效日期，已停用，请复核后重新启用"),
        ):
            for index in indices:
                slot = snapshot.slots[index]
                entries.append(_Dispatch(
                    scheduled_at=slot.once_at if status == "expired" and slot.once_at else plan.minute,
                    slot_index=index, profile_name=slot.profile_name, status=status, message=message,
                ))

        # No await between checking, durably claiming, and scheduling. Even a
        # review/expiry-only tick must commit before a possible clock rollback.
        updated = self.config
        if plan.disable:
            for index in plan.disable:
                updated.slots[index].enabled = False
            updated.revision = (snapshot.revision or 0) + 1
        cutoff = (now.date() - timedelta(days=7)).isoformat()
        claims = {key: value for key, value in self._runtime.fired.items() if key >= cutoff}
        if plan.claimed:
            claims[plan.minute] = claims.get(plan.minute, set()).union(plan.claimed)
        runtime = _Runtime(fired=claims, history=(entries + self._runtime.history)[:_HISTORY_LIMIT])
        self._save_config(updated, runtime)
        self._config, self._runtime = updated, runtime
        for entry in entries:
            if entry.status != "pending":
                self._publish_result(entry)
                continue
            slot = snapshot.slots[entry.slot_index]
            task = asyncio.create_task(self._fire_slot(slot, snapshot.emulator_launch, self._guard.epoch))
            self._dispatches[task] = entry
            task.add_done_callback(self._finish_dispatch)
            self._events.publish(EventRecord.now(
                "scheduler.fire", f"定时 {entry.slot_index + 1} 已触发：{slot.profile_name}",
                detail=entry.model_dump(),
            ))

    def _finish_dispatch(self, task: asyncio.Task[tuple[str, str]]) -> None:
        entry = self._dispatches.pop(task)
        try:
            entry.status, entry.message = task.result()
        except asyncio.CancelledError:
            entry.status, entry.message = "cancelled", "服务停止，已取消派发"
        except Exception as exc:
            entry.status, entry.message = "error", f"派发异常：{type(exc).__name__}"
        try:
            self._save_config(self._config, self._runtime)
        except OSError:
            self._events.publish(EventRecord.now("scheduler.error", "无法保存定时派发结果", level="error"))
        self._publish_result(entry)

    def _publish_result(self, entry: _Dispatch) -> None:
        self._events.publish(EventRecord.now(
            f"scheduler.fire.{entry.status}", f"定时 {entry.slot_index + 1}：{entry.message}",
            level="info" if entry.status == "dispatched" else (
                "warning" if entry.status in ("busy", "cancelled", "conflict", "expired", "review") else "error"
            ),
            detail=entry.model_dump(),
        ))

    async def _fire_slot(self, slot: TimerSlot, launch: EmulatorLaunchConfig, epoch: int) -> tuple[str, str]:
        if not slot.profile_name.strip():
            return "missing_profile", "未选择配置，已跳过"
        if self._run_callback is None:
            return "error", "未配置派发回调"
        try:
            self._guard.check(epoch)
            if self._preflight is not None:
                self._preflight(slot.profile_name)
            if slot.start_emulator and launch.enabled and launch.command.strip():
                try:
                    await self._launch_emulator(launch)
                except ValueError:
                    return "policy_rejected", "安全策略拒绝启动命令"
                except Exception as exc:
                    return "launch_failed", f"模拟器或容器启动失败：{type(exc).__name__}"
            self._guard.check(epoch)
            await self._run_callback(slot.profile_name, force_start=slot.force_start)
        except FileNotFoundError:
            return "missing_profile", "配置不存在，已跳过"
        except ReviewRequired:
            return "review", "触发执行保护，已跳过，不会补跑"
        except RuntimeError:
            return "busy", "已有任务运行，已跳过"
        except ValueError:
            return "policy_rejected", "运行策略拒绝派发"
        return "dispatched", "已派发"

    async def _launch_emulator(self, cfg: EmulatorLaunchConfig) -> None:
        self._events.publish(EventRecord.now(
            "scheduler.emulator.launch", "正在启动模拟器或容器", detail={"wait_seconds": cfg.wait_seconds},
        ))
        proc = await spawn_command(
            cfg.command, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
        docker = is_docker_command(cfg.command)
        try:
            remaining = cfg.wait_seconds
            while remaining > 0 and proc.returncode in (None, 0):
                self._events.publish(EventRecord.now(
                    "scheduler.emulator.waiting", f"等待模拟器就绪: 还剩 {remaining}s",
                    detail={"remaining": remaining},
                ))
                step = min(10, remaining)
                await asyncio.sleep(step)
                remaining -= step
            # An emulator can stay running. The Docker CLI, however, must
            # complete successfully, even when the configured wait is zero.
            returncode = proc.returncode
            if docker and returncode is None:
                returncode = await asyncio.wait_for(proc.wait(), timeout=30)
            if returncode not in (None, 0):
                raise RuntimeError(f"启动命令退出码：{returncode}")
        finally:
            if docker and proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                await proc.wait()
        self._events.publish(EventRecord.now("scheduler.emulator.ready", "模拟器等待完成，开始执行任务"))
