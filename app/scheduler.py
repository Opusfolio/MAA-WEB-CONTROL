from __future__ import annotations

import asyncio
import json
import os
import re
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Callable

from pydantic import AfterValidator, BaseModel, Field

from .daily_schedule import daily_schedule
from .events import EventBus
from .host_commands import is_docker_command, spawn_command
from .models import EmulatorLaunchConfig, EventRecord, Profile, SchedulerConfig, SnapshotChange, TimerSlot
from .run_guard import ReviewRequired, RunGuard
from .schedule_forecast import candidate_time, forecast, inspect_queue
from .schedule_policy import (UNARMED_REVIEW, claims_minute, plan_minute, requires_once_confirmation,
                              resolve_once_at, validate_minute_key)
from .schedule_snapshots import validate_snapshots, validate_transition
from .slot_binding import DispatchSource, Inspect, SchedulerConflict, SlotBinding, Source
from .storage import ProfileStore, _replace_with_retry


_HISTORY_LIMIT = 50
_Minute = Annotated[str, AfterValidator(validate_minute_key)]
_Index = Annotated[int, Field(strict=True, ge=0)]


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate fields")
    return result


def _slots(config: SchedulerConfig) -> list[dict]:
    return [slot.model_dump(mode="json") for slot in config.slots]


def profile_source(store: ProfileStore) -> Source:
    def load(name: str) -> tuple[dict, str]:
        try:
            profile, etag = store.load_versioned(name)
            return profile.model_dump(mode="json"), etag
        except FileNotFoundError:
            raise
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            raise ValueError("来源配置无法读取或字段无效。") from exc

    return load


class _Dispatch(BaseModel):
    scheduled_at: _Minute
    slot_index: _Index
    profile_name: str
    status: str = "pending"
    message: str = "等待派发"
    run_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")


class _Runtime(BaseModel):
    # A full history must not evict a claim for the current minute.
    fired: dict[_Minute, set[_Index]] = Field(default_factory=dict)
    history: list[_Dispatch] = Field(default_factory=list)


class SchedulerService:
    """Atomically claim each local minute and dispatch at most one slot."""

    def __init__(
        self,
        events: EventBus,
        config_path: Path,
        run_callback: Any = None,
        preflight: Callable[..., bool | None] | None = None,
        guard: RunGuard | None = None,
        profile_store: ProfileStore | None = None,
        include_run_origin: bool = False,
    ) -> None:
        self._events = events
        self._config_path = config_path
        self._run_callback = run_callback
        self._include_run_origin = include_run_origin
        self._preflight = preflight
        self._guard = guard or RunGuard()
        self._load_source = profile_source(profile_store) if profile_store is not None else None
        self._snapshots: dict[str, dict] = {}
        self._edit_generation = 0
        self._coverage: tuple[datetime, datetime] | None = None
        self._read_failed = False
        self._require_revision = False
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
        return [entry.model_dump(mode="json", exclude_none=True) for entry in self._runtime.history]

    def check_readable(self) -> None:
        if self._read_failed:
            raise SchedulerConflict("定时配置、快照或运行记录损坏，已暂停定时且禁止覆盖。请保留原件并离线核查。")

    def blocks_web_restart(self, now: datetime) -> bool:
        return self.maintenance_window(now, minutes=3)["blocked"]

    def upcoming_slot(self, at: datetime, profile_name: str) -> tuple[str, int] | None:
        """Observe only the winning slot. A notification never makes a scheduling claim."""
        self.check_readable()
        if not self._config.enabled or self._guard.blocked:
            return None
        plan = plan_minute(self._config.slots, at, self._runtime.fired)
        index = plan.dispatch
        if index is None or self._config.slots[index].profile_name != profile_name:
            return None
        return plan.minute, index

    def maintenance_window(self, now: datetime, minutes: int = 10) -> dict:
        """Check the current host minute through +minutes, inclusive, without claiming slots."""
        if minutes < 0:
            raise ValueError("维护时长不能为负数。")
        if self._read_failed:
            return dict(blocked=True, next_dispatch=None)
        if self._config.enabled:
            # Keep this local state read bounded by the maintenance budget. Use the
            # same weekday, legacy time, one-shot and claim rules as a live tick.
            for offset in range(minutes + 1):
                at = now + timedelta(minutes=offset)
                plan = plan_minute(self._config.slots, at, self._runtime.fired)
                if plan.dispatch is not None:
                    return dict(blocked=True, next_dispatch=plan.minute)
        # A dispatch can still be launching an emulator even after the slot was disabled.
        return dict(blocked=bool(self._dispatches), next_dispatch=None)

    def _check_revision(self, revision: int) -> None:
        self.check_readable()
        if revision != self._config.revision:
            raise SchedulerConflict("定时配置已变更，请重新载入并核对。")

    def forecast(self, revision: int) -> dict:
        self._check_revision(revision)
        return forecast(self._config, datetime.now(), self._runtime.fired, blocked=self._guard.blocked)

    def daily(self, profile: Profile, day: date, now: datetime, runs: list[dict] | None) -> dict:
        self.check_readable()
        return daily_schedule(name=profile.name, client=profile.adb.client_type, day=day, now=now,
                              config=self._config, fired=self._runtime.fired, history=self.history,
                              runs=runs, coverage=self._coverage, blocked=self._guard.blocked)

    def forecast_detail(self, revision: int, index: int, at: str, load: Source, preview: Callable) -> dict:
        instant = candidate_time(self.forecast(revision), index, at)
        slot = self._config.slots[index]
        try:
            if not slot.profile_name.strip():
                raise FileNotFoundError
            profile, etag = self.resolve(slot, load)
        except FileNotFoundError:
            result = dict(status="missing", summary=None)
        except SchedulerConflict:
            result = dict(status="binding", summary=None)
        except (OSError, TypeError, ValueError, KeyError, RecursionError):
            result = dict(status="invalid", summary=None)
        else:
            launch = self._config.emulator_launch if slot.start_emulator else None
            result = inspect_queue(profile, instant, launch, preview)
            try:
                self.resolve(slot, load, previous_etag=etag)
            except (OSError, TypeError, ValueError, KeyError, RecursionError) as exc:
                raise SchedulerConflict("核对期间来源配置已变化，请重新预览。") from exc
        # A recurring dispatch can claim the minute without changing revision.
        current = self.forecast(revision)
        candidate_time(current, index, at)
        return dict(revision=revision, slot_index=index, at=at, profile_name=slot.profile_name,
                    mode="snapshot" if slot.snapshot_id else "follow", blocked=current["blocked"], **result)

    def binding(self, index: int, revision: int) -> SlotBinding:
        self._check_revision(revision)
        return SlotBinding(revision, index, _slots(self._config), self._snapshots)

    def update_binding(self, index: int, change: SnapshotChange, load: Source, inspect: Inspect) -> SchedulerConfig:
        binding = self.binding(index, change.revision)
        slots, records = binding.change(action=change.action, snapshot_id=change.snapshot_id,
                                        source_etag=change.source_etag, load=load, inspect=inspect)
        updated = self.config
        updated.slots = [TimerSlot.model_validate(slot) for slot in slots]
        updated.enabled = updated.enabled and any(slot.enabled for slot in updated.slots)
        updated.revision = change.revision + 1
        self._save_config(updated, self._runtime, records=records)
        self._config, self._snapshots = updated, records
        self._coverage = None
        self._edit_generation += 1
        self._events.publish(EventRecord.now("scheduler.binding.updated", f"定时 {index + 1} 已变更绑定并停用。"))
        return self.config

    def check_update(self, config: SchedulerConfig) -> None:
        self.check_readable()
        revision = self._config.revision or 0
        if (config.revision is not None or self._snapshots or self._require_revision) and config.revision != revision:
            raise SchedulerConflict("定时配置已变更，请刷新后重试")
        try:
            validate_transition(_slots(self._config), _slots(config))
        except ValueError as exc:
            raise SchedulerConflict("普通保存不能更改快照绑定，请先在对应定时项中核对。") from exc

    def resolve(self, slot: TimerSlot, load: Source, *, generation: int | None = None,
                previous_etag: str | None = None) -> tuple[Profile, str]:
        self.check_readable()
        binding = DispatchSource(slot.profile_name, slot.snapshot_id,
                                 self._edit_generation if generation is None else generation)
        payload, etag = binding.resolve(self._edit_generation, self._snapshots, load, previous_etag=previous_etag)
        return Profile.model_validate(payload), etag

    def update_config(self, config: SchedulerConfig) -> SchedulerConfig:
        self.check_update(config)
        revision = self._config.revision or 0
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
        self._coverage = None
        self._edit_generation += 1
        self._events.publish(EventRecord.now("scheduler.config.updated", "Scheduler config updated."))
        return self.config

    def start(self) -> None:
        if self._task and not self._task.done():
            return
        self._coverage = None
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
        self._coverage = None
        try:
            data = json.loads(self._config_path.read_text(encoding="utf-8"), object_pairs_hook=_unique)
            config = SchedulerConfig.model_validate(data, context={"from_disk": True})
            records = data.get("_snapshots", {})
            validate_snapshots(_slots(config), records)
            for record in records.values():
                Profile.model_validate(record["profile"])
            runtime = _Runtime.model_validate(data.get("_runtime", {}))
        except FileNotFoundError:
            return
        except (OSError, ValueError, TypeError, RecursionError):
            self._read_failed = True
            self._events.publish(EventRecord.now("scheduler.error", "无法加载定时配置、快照或触发记录，定时已暂停。", level="error"))
            return
        if config.revision is None:
            config.revision = 0
        # Recover missing claims before truncation. Only expiry and unarmed
        # one-shot diagnostics are not claims; dispatch can also return review.
        for entry in runtime.history:
            if not claims_minute(entry.status, entry.message):
                continue
            runtime.fired.setdefault(entry.scheduled_at, set()).add(entry.slot_index)
            if entry.status == "pending":
                entry.status, entry.message = "interrupted", "服务重启，派发结果未知，不再补跑"
        runtime.history = runtime.history[:_HISTORY_LIMIT]
        self._config, self._runtime, self._snapshots = config, runtime, records
        self._require_revision = "_require_revision" in data
        self._read_failed = False
        self._edit_generation += 1

    def _save_config(self, config: SchedulerConfig, runtime: _Runtime, *, records: dict | None = None) -> None:
        # Config (including once disablement) and claims must commit together.
        self.check_readable()
        path = self._config_path
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = config.model_dump(mode="json")
        if self._require_revision:
            payload["_require_revision"] = True
        payload["_runtime"] = runtime.model_dump(mode="json", exclude_none=True)
        snapshots = self._snapshots if records is None else records
        if snapshots:
            payload["_snapshots"] = snapshots
        tmp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
        try:
            with tmp:
                # Indentation can multiply a deeply nested queue far beyond the
                # backup limit. Keep large embedded records in their bounded form.
                if snapshots:
                    json.dump(payload, tmp, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
                else:
                    json.dump(payload, tmp, ensure_ascii=False, allow_nan=False, indent=2)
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
        if self._read_failed or not self._config.enabled:
            return
        # In-memory observation only. Never make a claim, replay, or disable a
        # slot on the basis of this range. A backwards clock starts a new range.
        minute = now.replace(second=0, microsecond=0)
        first = self._coverage[0] if self._coverage and self._coverage[1] <= minute else minute
        self._coverage = first, minute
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
            (plan.review, "review", UNARMED_REVIEW),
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
            task = asyncio.create_task(self._fire_slot(slot, snapshot.emulator_launch, self._guard.epoch,
                                                       self._edit_generation, entry))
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
        except (OSError, SchedulerConflict):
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

    async def _fire_slot(self, slot: TimerSlot, launch: EmulatorLaunchConfig, epoch: int,
                         generation: int, entry: _Dispatch) -> tuple[str, str]:
        if not slot.profile_name.strip():
            return "missing_profile", "未选择配置，已跳过"
        if self._run_callback is None:
            return "error", "未配置派发回调"
        try:
            self._guard.check(epoch)
            self.check_readable()
            # Production dispatch passes the actual checked profile, not a name
            # the callback could silently load again. A legacy callback without
            # a store may still run a follow slot, never a fixed one.
            target: str | Profile = slot.profile_name
            etag = None
            if self._load_source:
                target, etag = self.resolve(slot, self._load_source, generation=generation)
            elif slot.snapshot_id:
                raise SchedulerConflict()
            # Legacy preflight callbacks return None. False explicitly requests a host-only run.
            needs_device = self._preflight is None or self._preflight(target) is not False
            if needs_device and slot.start_emulator and launch.enabled and launch.command.strip():
                try:
                    await self._launch_emulator(launch)
                except ValueError:
                    return "policy_rejected", "安全策略拒绝启动命令"
                except Exception as exc:
                    return "launch_failed", f"容器启动失败：{type(exc).__name__}"
                self._guard.check(epoch)
                if self._load_source:
                    target, _ = self.resolve(slot, self._load_source, generation=generation, previous_etag=etag)
                    if self._preflight is not None:
                        self._preflight(target)
            self._guard.check(epoch)
            kwargs: dict[str, Any] = {"force_start": slot.force_start}
            if self._include_run_origin:
                kwargs["schedule"] = dict(slot=entry.slot_index + 1, time=slot.time, once=slot.once,
                                          mode="snapshot" if slot.snapshot_id else "follow", force=slot.force_start)
            if slot.force_start and self._load_source:
                # Stopping the previously running task can take seconds. During
                # that await, another tab may disable this timer or change devices.
                def before_claim() -> None:
                    self._guard.check(epoch)
                    latest, _ = self.resolve(slot, self._load_source, generation=generation, previous_etag=etag)
                    if self._preflight is not None:
                        self._preflight(latest)

                kwargs["before_claim"] = before_claim
            status = await self._run_callback(target, **kwargs)
            run_id = getattr(status, "run_id", None) if self._include_run_origin else None
            if isinstance(run_id, str) and re.fullmatch(r"[0-9a-f]{32}", run_id):
                entry.run_id = run_id
        except FileNotFoundError:
            return "missing_profile", "配置不存在，已跳过"
        except SchedulerConflict:
            return "review", "定时、来源或快照不再匹配，请复核后再执行"
        except ReviewRequired:
            return "review", "触发执行保护，已跳过，不会补跑"
        except RuntimeError:
            return "busy", "已有任务运行，已跳过"
        except ValueError:
            return "policy_rejected", "运行策略拒绝派发"
        return "dispatched", "已派发"

    async def _launch_emulator(self, cfg: EmulatorLaunchConfig) -> None:
        self._events.publish(EventRecord.now(
            "scheduler.emulator.launch", "正在启动容器", detail={"wait_seconds": cfg.wait_seconds},
        ))
        proc = await spawn_command(
            cfg.command, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
        docker = is_docker_command(cfg.command)
        try:
            remaining = cfg.wait_seconds
            while remaining > 0 and proc.returncode in (None, 0):
                self._events.publish(EventRecord.now(
                    "scheduler.emulator.waiting", f"等待容器就绪，还剩 {remaining} 秒",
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
        self._events.publish(EventRecord.now("scheduler.emulator.ready", "容器启动等待结束，开始执行任务"))
