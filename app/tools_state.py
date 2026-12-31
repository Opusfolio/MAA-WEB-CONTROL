"""Shared tools state. Browser replays cannot advance server-owned recognition snapshots."""

from __future__ import annotations

import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import Any, Callable, Iterator
from uuid import UUID, uuid4

from .mini_preferences import PreferenceConflict, public_preferences, read_preference, validate_preference


TOOLS_STATE_KEYS = {"depot", "operbox", "recruit"}
_LOCK = Lock()
_MAX_COUNT = 2**53 - 1  # Counts must round-trip exactly through the browser.


def _path(project_root: Path | None) -> Path:
    return (project_root or Path(".")) / "data" / "tools_state.json"


@contextmanager
def _locked(path: Path) -> Iterator[None]:
    # The JSON inode is replaced on every save. Lock a stable sibling, never the target.
    with _LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.with_suffix(".lock").open("a+b") as handle:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
                try:
                    yield
                finally:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX)
                yield  # Closing the handle releases flock, including on exceptions.


def _load(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict) or not isinstance(data.get("_profiles", {}), dict):
        raise ValueError("工具状态文件格式错误，已保留原文件。")
    return data


def _save(path: Path, data: dict[str, Any]) -> None:
    text = json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    tmp = NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, prefix=".tools-", suffix=".tmp", delete=False)
    try:
        with tmp:
            tmp.write(text)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def _scope(data: dict[str, Any], identity: str) -> dict[str, Any]:
    # Existing unscoped files stay usable, but are never attributed to a particular account.
    if identity == "":
        return data
    if not isinstance(identity, str) or not identity.strip():
        raise ValueError("工具状态缺少有效的配置身份。")
    scoped = data.setdefault("_profiles", {}).setdefault(identity, {})
    if not isinstance(scoped, dict):
        raise ValueError("配置的工具状态格式错误，已保留原文件。")
    return scoped


def _public(state: dict[str, Any]) -> dict[str, Any]:
    return {key: state[key] for key in TOOLS_STATE_KEYS if key in state}


def read_tools_state(project_root: Path | None, *, identity: str = "") -> dict[str, Any]:
    path = _path(project_root)
    with _locked(path):
        state = _scope(_load(path), identity)
        result = _public(state)
        if identity and "_yituliu" in state:
            result["yituliu"] = state["_yituliu"]
        if identity and "_mini_preferences" in state:
            result["mini_preferences"] = public_preferences(state)
        return result


def roster_sync_time(project_root: Path, identity: str) -> datetime | None:
    """Read only the private import. An atomic replacement is safe to read without creating a lock in preview."""
    if not identity:
        return None
    try:
        record = _scope(_load(_path(project_root)), identity).get("_yituliu")
        if not isinstance(record, dict) or type(record.get("skipped")) is not int or record["skipped"]:
            return None
        rows = record.get("operators")
        if not isinstance(rows, list) or not 1 <= len(rows) <= 4096:
            return None
        seen = set()
        for row in rows:
            key = row.get("id") if isinstance(row, dict) else None
            if not isinstance(key, str) or not key.strip() or key in seen:
                return None
            if not (type(row.get("elite")) is int and 0 <= row["elite"] <= 2
                    and type(row.get("level")) is int and 1 <= row["level"] <= 90):
                return None
            seen.add(key)
        version = record.get("version")
        if not isinstance(version, str) or UUID(version).hex != version:
            return None
        stamp = datetime.fromisoformat(record.get("synced_at"))
        return stamp if stamp.tzinfo == timezone.utc and stamp.year > 1 else None
    except (OSError, TypeError, ValueError, OverflowError, RecursionError):
        return None


def save_yituliu(project_root: Path | None, identity: str, record: dict | None, expected: str,
                 *, cancelled: Callable[[], bool] | None = None) -> dict | None:
    """External data must never qualify as a completed device scan."""
    if not identity:
        raise ValueError("缺少配置身份。")
    path = _path(project_root)
    with _locked(path):
        data = _load(path)
        state = _scope(data, identity)
        if state.get("_yituliu", {}).get("version", "") != expected:
            raise PreferenceConflict("一图流记录已变化，请刷新后重新核对。")
        if cancelled and cancelled():
            return None
        if record is None:
            state.pop("_yituliu", None)
        else:
            record = {**record, "version": uuid4().hex, "synced_at": datetime.now(timezone.utc).isoformat()}
            state["_yituliu"] = record
        _save(path, data)
        return record


def save_mini_preference(project_root: Path | None, identity: str, kind: str, value: dict, expected: str) -> dict:
    if not identity:
        raise ValueError("保存小游戏设置需要配置身份。")
    value = validate_preference(kind, value)
    path = _path(project_root)
    with _locked(path):
        data = _load(path)
        state = _scope(data, identity)
        previous = read_preference(state, kind)
        if expected != (previous["version"] if previous else ""):
            raise PreferenceConflict()
        if previous and previous["value"] == value:
            return previous
        item = {"version": uuid4().hex, "value": value}
        state.setdefault("_mini_preferences", {})[kind] = item
        _save(path, data)
        return item


def read_completed_roster(project_root: Path | None, identity: str) -> dict | None:
    """Legacy PUT display rows aren't identification evidence. No lock file on read."""
    if not identity or project_root is None:
        return None
    from .recruit_recognition import _roster

    # Writers atomically replace the whole file. Do not create a directory on a GET.
    scoped = _scope(_load(_path(project_root)), identity)
    record = scoped.get('operbox')
    if scoped.get('_completed_operbox') is not True or not isinstance(record, dict):
        return None
    own, absent, synced = (record.get(key) for key in ('own', 'not_own', 'synced_at'))
    if not (isinstance(own, list) and isinstance(absent, list) and isinstance(synced, str)):
        return None
    result = _roster(dict(done=True, all_opers=own + absent, own_opers=own))
    return {**result, 'synced_at': _scan_time(synced).isoformat()} if result else None


def write_tools_state(project_root: Path | None, payload: dict[str, Any], *, identity: str = "") -> dict[str, Any]:
    """Merge a legacy PUT. Browser replays cannot create or edit authenticated snapshots."""
    path = _path(project_root)
    with _locked(path):
        data = _load(path)
        state = _scope(data, identity)
        allowed = TOOLS_STATE_KEYS - {"depot"} if identity else TOOLS_STATE_KEYS
        if identity:
            # Keep the old API for legacy records, but never downgrade an authoritative result.
            allowed = {key for key in allowed if not state.get("_completed_" + key)}
        changes = {key: value for key, value in payload.items() if key in allowed and state.get(key) != value}
        if changes:
            state.update(changes)
            _save(path, data)
        return _public(state)


def record_recognition(project_root: Path, identity: str, kind: str, result: dict, synced_at: str) -> None:
    """The ledger calls this once, only after observing successful native completion."""
    if not identity or kind not in ("recruit", "operbox"):
        raise ValueError("无效的识别来源。")
    path = _path(project_root)
    with _locked(path):
        data = _load(path)
        state = _scope(data, identity)
        state[kind] = {**result, "synced_at": synced_at}
        state["_completed_" + kind] = True
        _save(path, data)


def _depot_items(items: Any, item_names: dict[str, str]) -> list[dict[str, Any]] | None:
    if isinstance(items, dict):
        items = [{"itemId": key, "count": value} for key, value in items.items()]
    if not isinstance(items, list) or not items:
        return None
    seen = set()
    rows = []
    for item in items:
        if not isinstance(item, dict):
            return None
        key, count = item.get("itemId"), item.get("count")
        if not isinstance(key, str) or not key or key != key.strip() or key in seen:
            return None
        if type(count) is not int or not 0 <= count <= _MAX_COUNT:
            return None
        seen.add(key)
        name = item.get("itemName") or item_names.get(key, "")
        rows.append({"itemId": key, "count": count, "itemName": name if isinstance(name, str) else ""})
    return rows


def _scan_time(value: str) -> datetime:
    stamp = datetime.fromisoformat(value)
    return stamp if stamp.tzinfo is not None else stamp.replace(tzinfo=timezone.utc)


def record_depot(
    project_root: Path | None, identity: str, scan_id: str, items: Any, synced_at: str,
    *, item_names: dict[str, str] | None = None,
) -> bool:
    """Commit after DepotInfo.done AND the matching successful task-chain receipt.

    scan_id is the ledger run UUID plus Core task id. Equal counts in two real
    scans are meaningful; only repeated receipts and stale results are ignored.
    """
    if not all(isinstance(value, str) and value.strip() for value in (identity, scan_id, synced_at)):
        return False
    rows = _depot_items(items, item_names or {})
    if rows is None:
        return False
    try:
        stamp = _scan_time(synced_at)
    except ValueError:
        return False

    path = _path(project_root)
    with _locked(path):
        data = _load(path)
        state = _scope(data, identity)
        recent = state.get("_recent_depot_ids", [])
        if not isinstance(recent, list):
            raise ValueError("仓库识别记录格式错误，已保留原文件。")
        if scan_id in recent:
            return False
        current = state.get("depot")
        snapshot = {"items": rows, "synced_at": synced_at, "scan_id": scan_id}
        if current is not None:
            if (not isinstance(current, dict) or not isinstance(current.get("synced_at"), str)
                    or not current.get("scan_id") or not _depot_items(current.get("items"), {})):
                raise ValueError("仓库快照格式错误，已保留原文件。")
            if current["scan_id"] == scan_id or stamp < _scan_time(current["synced_at"]):
                return False
            snapshot["previous"] = {key: current[key] for key in ("items", "synced_at", "scan_id")}
        state["depot"] = snapshot
        state["_recent_depot_ids"] = [*recent[-31:], scan_id]
        _save(path, data)
        return True
