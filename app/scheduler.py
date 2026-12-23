from __future__ import annotations

import asyncio
import json
import os
import tempfile
from datetime import datetime, time as dt_time, timedelta
from pathlib import Path
from typing import Any, Callable

from pydantic import BaseModel, Field

from .events import EventBus
from .host_commands import is_docker_command, spawn_command
from .models import EmulatorLaunchConfig, EventRecord, SchedulerConfig, TimerSlot
from .storage import _replace_with_retry


_HISTORY_LIMIT = 50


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
    """Claim matching local minutes on the app loop; dispatch each slot independently."""

    def __init__(
        self,
        events: EventBus,
        config_path: Path,
        run_callback: Any = None,
        preflight: Callable[[str], None] | None = None,
    ) -> None:
        self._events = events
        self._config_path = config_path
        self._run_callback = run_callback
        self._preflight = preflight
        self._config = SchedulerConfig()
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
        updated = config.model_copy(deep=True)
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
        minute = now.strftime("%Y-%m-%d %H:%M")
        fired = self._runtime.fired.get(minute, set())
        due = [
            _Dispatch(scheduled_at=minute, slot_index=index, profile_name=slot.profile_name)
            for index, slot in enumerate(self._config.slots)
            if slot.enabled and index not in fired and now.weekday() in slot.weekdays
            and _parse_time(slot.time) == dt_time(now.hour, now.minute)
        ]
        if not due:
            return

        # No await between checking, durably claiming, and scheduling. Only the
        # observed minute is eligible, even after a pause or a clock jump.
        snapshot = self._config
        updated = self.config
        for entry in due:
            slot = updated.slots[entry.slot_index]
            if slot.once:
                slot.enabled = False
        cutoff = (now.date() - timedelta(days=7)).isoformat()
        claims = {key: value for key, value in self._runtime.fired.items() if key >= cutoff}
        claims[minute] = fired.union(entry.slot_index for entry in due)
        runtime = _Runtime(fired=claims, history=(due + self._runtime.history)[:_HISTORY_LIMIT])
        self._save_config(updated, runtime)
        self._config, self._runtime = updated, runtime
        for entry in due:
            slot = snapshot.slots[entry.slot_index]
            task = asyncio.create_task(self._fire_slot(slot, snapshot.emulator_launch))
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
        self._events.publish(EventRecord.now(
            f"scheduler.fire.{entry.status}", f"定时 {entry.slot_index + 1}：{entry.message}",
            level="info" if entry.status == "dispatched" else (
                "warning" if entry.status in ("busy", "cancelled") else "error"
            ),
            detail=entry.model_dump(),
        ))

    async def _fire_slot(self, slot: TimerSlot, launch: EmulatorLaunchConfig) -> tuple[str, str]:
        if not slot.profile_name.strip():
            return "missing_profile", "未选择配置，已跳过"
        if self._run_callback is None:
            return "error", "未配置派发回调"
        try:
            if self._preflight is not None:
                self._preflight(slot.profile_name)
            if slot.start_emulator and launch.enabled and launch.command.strip():
                try:
                    await self._launch_emulator(launch)
                except ValueError:
                    return "policy_rejected", "安全策略拒绝启动命令"
                except Exception as exc:
                    return "launch_failed", f"模拟器或容器启动失败：{type(exc).__name__}"
            await self._run_callback(slot.profile_name, force_start=slot.force_start)
        except FileNotFoundError:
            return "missing_profile", "配置不存在，已跳过"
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


def _parse_time(value: str) -> dt_time | None:
    try:
        parts = value.strip().split(":")
        if len(parts) > 2:
            return None
        return dt_time(hour=int(parts[0]), minute=int(parts[1]) if len(parts) > 1 else 0)
    except (ValueError, IndexError):
        return None
