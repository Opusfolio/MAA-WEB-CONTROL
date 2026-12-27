"""Server-owned timer bindings. No draft profile or executable payload crosses the edit API."""
from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from .schedule_snapshots import (
    make_snapshot, snapshot_changes, snapshot_identity_changed, validate_candidate, validate_snapshots,
)


class SchedulerConflict(ValueError):
    """The caller must refresh the schedule before applying this edit."""


Source = Callable[[str], tuple[dict, str]]
Inspect = Callable[[dict], tuple[dict, bool]]


def scheduled_summary(preview: dict) -> dict:
    # Never echo arbitrary metadata, task IDs, retry commands, exception strings,
    # connection settings or mapper warnings (which can contain paths).
    warnings = []
    budget = preview["budget"]
    if budget.get("expiring"):
        warnings.append("临期药不受普通药剂数量限制。")
    if budget.get("shopping"):
        warnings.append("信用支出与商店、折扣和余额有关。")
    if budget.get("unknown"):
        warnings.append("部分任务消耗无法离线计算。")
    rows = [{key: row[key] for key in ("type", "status", "detail")} for row in preview["rows"]]
    if not any(row["status"] in ("ready", "conditional") for row in rows):
        warnings.append("当前没有可执行任务，到期会重新检查。")
    return {"client_type": preview["client_type"], "game_day": preview["game_day"],
            "post_action": preview["post_action"], "rows": rows, "budget": budget,
            "warnings": warnings, "risks": preview["risks"]}


def resolve_binding(name: str, record: dict | None, load: Source) -> tuple[dict, str]:
    """A fixed queue never falls back to live contents, even after a deletion."""
    source, etag = load(name)
    if source.get("name") != name:
        raise ValueError("来源配置名称不符，未派发。")
    if record is None:
        return source, etag
    fixed = record["profile"]
    if fixed.get("name") != name or snapshot_identity_changed(fixed, source):
        raise SchedulerConflict("来源的连接或账号设置已变化，请重新核对快照。")
    return deepcopy(fixed), etag


@dataclass(frozen=True)
class DispatchSource:
    """Recheck the same binding on both sides of a potentially long host launch."""

    name: str
    snapshot_id: str | None
    generation: int

    def resolve(self, current_generation: int, records: dict, load: Source, *,
                previous_etag: str | None = None) -> tuple[dict, str]:
        if self.generation != current_generation:
            raise SchedulerConflict("等待期间定时配置已变化。")
        if self.snapshot_id is not None and self.snapshot_id not in records:
            raise SchedulerConflict("快照已失效。")
        target, etag = resolve_binding(self.name, records.get(self.snapshot_id), load)
        # A change of task parameters in the source must not rewrite the fixed
        # copy. Connection/identity changes are rejected above for both reads.
        if not self.snapshot_id and previous_etag is not None and previous_etag != etag:
            raise SchedulerConflict("等待期间来源配置已变化。")
        return target, etag


@dataclass(frozen=True)
class SlotBinding:
    """One observed slot. Edit only copies, then atomically commit with its scheduler."""

    revision: int
    index: int
    slots: list[dict]
    records: dict[str, dict]

    def __post_init__(self) -> None:
        if not 0 <= self.index < len(self.slots) or not self.slots[self.index].get("profile_name"):
            raise SchedulerConflict("定时槽位不存在或尚未选择来源，请重新载入。")

    @property
    def slot(self) -> dict:
        return self.slots[self.index]

    def _read_source(self, load: Source) -> tuple[dict | None, str | None, str]:
        name = self.slot["profile_name"]
        try:
            source, etag = load(name)
            validate_candidate(source)
            if source["name"] != name:
                raise ValueError("name mismatch")
        except FileNotFoundError:
            return None, None, "missing"
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            return None, None, "invalid"
        return source, etag, "available"

    @staticmethod
    def _inspect(profile: dict, inspect: Inspect, label: str, blockers: list[str]) -> tuple[dict | None, bool]:
        try:
            preview, allowed = inspect(deepcopy(profile))
            result = scheduled_summary(preview)
        except (OSError, RuntimeError, TypeError, KeyError, ValueError, OverflowError, RecursionError):
            blockers.append(f"{label}无法通过队列校验，请检查任务、资源和命令设置。")
            return None, False
        if not any(task.get("enabled", True) for task in profile.get("tasks", [])):
            blockers.append(f"{label}没有启用的任务。")
            return result, False
        if not allowed or result["risks"]:
            blockers.append(f"{label}包含定时不允许或需人工批准的操作。")
            return result, False
        return result, True

    def compare(self, load: Source, inspect: Inspect) -> dict[str, Any]:
        source, etag, state = self._read_source(load)
        key = self.slot.get("snapshot_id")
        record = self.records[key] if key else None
        blockers: list[str] = []
        changes: list[str] = []
        current = latest = None
        can_sync = False
        if record:
            current, _ = self._inspect(record["profile"], inspect, "固定快照", blockers)
        if source is None:
            blockers.append("来源配置缺失或无法读取，不能派发或同步。")
        else:
            if record:
                changes = snapshot_changes(record["profile"], source)
                if snapshot_identity_changed(record["profile"], source):
                    blockers.append("来源的连接或账号设置已变化，原快照不会派发。请核实设备和登录账号。")
            latest, can_sync = self._inspect(source, inspect, "来源配置", blockers)
            if can_sync and record and not changes:
                can_sync = False
            if can_sync:
                try:
                    self._stage(source)
                except ValueError:
                    blockers.append("来源不满足快照格式、数量或大小限制。")
                    can_sync = False
        return dict(revision=self.revision, slot_index=self.index, profile_name=self.slot["profile_name"],
                    snapshot_id=key, created_at=record["created_at"] if record else None,
                    source_etag=etag, source_state=state, can_sync=can_sync, blockers=blockers,
                    changes=changes, current=current, source=latest)

    def _stage(self, profile: dict | None) -> tuple[list[dict], dict]:
        slots = deepcopy(self.slots)
        records = dict(self.records)
        slot = slots[self.index]
        previous = slot.get("snapshot_id")
        if previous:
            del records[previous]
        new_id = None
        if profile is not None:
            new_id, record = make_snapshot(self.index, profile)
            records[new_id] = record
        slot.update(snapshot_id=new_id, enabled=False, once_at=None)
        validate_snapshots(slots, records)
        return slots, records

    def change(self, *, action: str, snapshot_id: str | None, source_etag: str | None,
               load: Source, inspect: Inspect) -> tuple[list[dict], dict]:
        if (self.slot.get("snapshot_id") != snapshot_id or
                action not in (("sync", "follow") if snapshot_id else ("pin",))):
            raise SchedulerConflict("快照或绑定方式已变化，请重新载入并核对。")
        source, etag, _ = self._read_source(load)
        if etag != source_etag:
            raise SchedulerConflict("来源配置已变化，请重新查看差异。")
        if action == "follow":
            # Also the escape hatch for a deleted or invalid source. Never enables it.
            return self._stage(None)
        if not source or not etag:
            raise ValueError("来源配置尚不可用，未更新快照。")
        blockers: list[str] = []
        if not self._inspect(source, inspect, "来源配置", blockers)[1]:
            raise ValueError(blockers[0])
        if snapshot_id and not snapshot_changes(self.records[snapshot_id]["profile"], source):
            raise SchedulerConflict("来源和快照没有差异，未执行更新。")
        return self._stage(source)
