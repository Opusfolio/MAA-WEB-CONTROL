"""Offline package checks and same-filesystem, single-writer MaaCore switches.

The update service owns the writer lock. Never import a downloaded wrapper, load
a native library, or invoke a device when validating or rolling back a package.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import platform
import re
import shutil
import stat
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4


FULL_PACKAGE_KEEP = {"cache", "config", "data", "debug", "MAA.Updater.exe"}
_KEEP = {name.casefold() for name in FULL_PACKAGE_KEEP}
_LIBRARY = {"Linux": "libMaaCore.so", "Windows": "MaaCore.dll", "Darwin": "libMaaCore.dylib"}
_METHODS = {"load", "get_version", "connect", "append_task", "start", "running", "stop"}


def _check_entry(path: Path) -> None:
    meta = path.lstat()
    if (getattr(meta, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not (stat.S_ISDIR(meta.st_mode) or stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1)):
        raise RuntimeError("核心目录不允许链接、重解析点或特殊文件。")


def _entries(root: Path, *, keep: bool = True, skip: set[str] | None = None) -> Iterator[Path]:
    _check_entry(root)
    for entry in sorted(root.iterdir()):
        _check_entry(entry)
        if (keep and entry.name.casefold() in _KEEP) or (skip and entry.name in skip):
            continue  # Local state is moved intact, not opened, copied or included in backups.
        yield entry
        if entry.is_dir():
            yield from _entries(entry, keep=False)


def _json_object(path: Path) -> dict[str, Any]:
    try:
        _check_entry(path)
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (ValueError, OSError, RecursionError) as exc:
        raise RuntimeError(f"缺少或无法解析 {path.name}。") from exc
    if not isinstance(data, dict) or not data:
        raise RuntimeError(f"{path.name} 必须是非空 JSON 对象。")
    return data


def _library(root: Path) -> Path:
    name = _LIBRARY.get(platform.system())
    if not name or not (root / name).is_file() or not (root / name).stat().st_size:
        raise RuntimeError(f"缺少当前平台的非空核心库 {name or 'MaaCore'}。")
    return root / name


def validate_core_package(root: Path) -> None:
    """Check the on-disk integration contract, not native ABI or authenticity."""
    try:
        for _ in _entries(root):
            pass
        _library(root)
        resource = root / "resource"
        updated = _json_object(resource / "version.json").get("last_updated")
        if not isinstance(updated, str) or not updated.strip():
            raise RuntimeError("version.json 缺少有效的 last_updated。")
        tasks = resource / "tasks"
        _json_object((tasks if tasks.exists() else resource) / "tasks.json")
        wrapper = root / "Python" / "asst" / "asst.py"
        try:
            module = ast.parse(wrapper.read_text(encoding="utf-8-sig"))
        except (OSError, SyntaxError, ValueError, RecursionError) as exc:
            raise RuntimeError("缺少或无法解析 Python/asst/asst.py 包装器。") from exc
        cls = next((n for n in module.body if isinstance(n, ast.ClassDef) and n.name == "Asst"), None)
        methods = {n.name for n in cls.body if isinstance(n, ast.FunctionDef)} if cls else set()
        missing = _METHODS - methods
        if missing:
            raise RuntimeError("Python 包装器 Asst 缺少方法：" + ", ".join(sorted(missing)))
    except OSError as exc:
        raise RuntimeError("核心包无法读取。") from exc


def _digest(root: Path) -> str:
    digest = hashlib.sha256()
    for entry in _entries(root):
        digest.update(entry.relative_to(root).as_posix().encode("utf-8") + b"\0")
        if entry.is_dir():
            digest.update(b"d")
        else:
            with entry.open("rb") as stream:
                digest.update(b"f" + hashlib.file_digest(stream, "sha256").digest())
    return digest.hexdigest()


def _locations(core_dir: Path) -> tuple[Path, Path]:
    _check_entry(core_dir)
    core = core_dir.resolve(strict=True)
    if not core.is_dir() or core == core.parent or Path(__file__).resolve().is_relative_to(core):
        raise RuntimeError("不能替换根目录或 Web 控制台所在目录。")
    store = core.parent / f".{core.name}.maa-rollback"
    if os.path.lexists(store):
        _check_entry(store)
        if not store.is_dir():
            raise RuntimeError("回滚目录无效。")
    return core, store


def _previous(store: Path) -> tuple[Path, str]:
    data = _json_object(store / "previous.json")
    token, digest = data.get("backup"), data.get("sha256")
    if (data.get("version") != 1 or not isinstance(token, str) or not re.fullmatch("[a-f0-9]{32}", token)
            or not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest)):
        raise RuntimeError("回滚指针无效。")
    backup = store / token
    _check_entry(backup)
    if not backup.is_dir() or backup.resolve().parent != store:
        raise RuntimeError("回滚目录越界或已损坏。")
    return backup, digest


def rollback_status(core_dir: Path) -> dict[str, Any]:
    """Cheap UI hint; full content verification runs inside rollback_core."""
    try:
        _, store = _locations(core_dir)
        _previous(store)
    except (OSError, RuntimeError):
        return {"rollback_available": False, "message": "未找到有效的上一版核心指针。"}
    return {"rollback_available": True, "message": "已保留上一版核心，回滚前将校验完整性。"}


def _publish(store: Path, backup: Path, digest: str) -> None:
    pointer = store / "previous.json"
    temp = store / f".{uuid4().hex}.tmp"
    try:
        with temp.open("x", encoding="utf-8") as stream:
            json.dump({"version": 1, "backup": backup.name, "sha256": digest}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        temp.replace(pointer)
    finally:
        temp.unlink(missing_ok=True)


def _switch(core: Path, ready: Path, displaced: Path, commit: Callable[[], None]) -> None:
    """Each rename is atomic. Reverse completed steps if activation or pointer commit fails."""
    _check_entry(core)
    _check_entry(ready)
    moved: list[str] = []
    core.rename(displaced)
    try:
        for item in displaced.iterdir():
            if item.name.casefold() in _KEEP:
                _check_entry(item)
                item.rename(ready / item.name)
                moved.append(item.name)
        ready.rename(core)
        try:
            commit()
        except Exception:
            core.rename(ready)
            raise
    except Exception:
        for name in reversed(moved):
            (ready / name).rename(displaced / name)
        displaced.rename(core)
        raise


def _copy_components(source: Path, target: Path, *, skip: set[str] | None = None) -> None:
    for entry in _entries(source, skip=skip):
        relative = entry.relative_to(source)
        destination = target / relative
        if entry.is_dir():
            destination.mkdir(exist_ok=True)
        else:
            shutil.copy2(entry, destination)


def _new_directory(store: Path) -> Path:
    path = store / uuid4().hex
    path.mkdir()
    return path


def _preserve_plans(previous: Path, candidate: Path) -> None:
    # Local custom schedules can be referenced by enabled jobs even if no task
    # is running right now. Never borrow an old task table to fix a bad package.
    plans = previous / 'resource' / 'custom_infrast'
    if not plans.is_dir():
        return
    for plan in _entries(plans, keep=False):
        if plan.is_file() and plan.suffix.lower() == '.json':
            target = candidate / 'resource' / 'custom_infrast' / plan.relative_to(plans)
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.is_file() and os.path.lexists(target):
                raise RuntimeError('自定义排班与新版资源目录冲突。')
            shutil.copy2(plan, target)


def _discard(path: Path) -> None:
    # Never remove a partially recovered tree still holding user state.
    try:
        _check_entry(path)
        if path.is_dir() and not any(item.name.casefold() in _KEEP for item in path.iterdir()):
            shutil.rmtree(path, ignore_errors=True)
    except (RuntimeError, OSError):
        pass  # A cleanup failure must not undo a committed switch.


def install_package(
    core_dir: Path, *, payload: Path | None = None,
    cli_update: Callable[[], tuple[Path, Path]] | None = None,
) -> None:
    """Build and validate an isolated candidate; CLI may also mutate the live core."""
    try:
        core, store = _locations(core_dir)
        validate_core_package(core)
        if payload is not None:
            source = payload.resolve()
            if any(source.is_relative_to(root) or root.is_relative_to(source) for root in (core, store)):
                raise RuntimeError("核心安装包与运行目录或回滚目录不能互相包含。")
            validate_core_package(payload)
        store.mkdir(mode=0o700, exist_ok=True)
        previous = _previous(store)[0] if os.path.lexists(store / "previous.json") else None
        candidate = _new_directory(store)
        displaced = store / uuid4().hex
        backup = displaced
        snapshot = False
        try:
            if cli_update is not None:
                # The CLI does not reveal whether it updated this very directory
                # until after `update`. Make an independent snapshot beforehand.
                backup = _new_directory(store)
                _copy_components(core, backup)
                validate_core_package(backup)
                digest = _digest(backup)
                snapshot = True
                library, resource = cli_update()
                _stage_cli(core, library, resource, candidate)
            elif payload is not None:
                _copy_components(payload, candidate)
                # Do not lose unrelated local components such as the maa CLI.
                _copy_components(core, candidate, skip={entry.name for entry in candidate.iterdir()})
                digest = _digest(core)
            else:
                raise RuntimeError("未提供核心更新来源。")
            _preserve_plans(backup if snapshot else core, candidate)
            validate_core_package(candidate)
            _switch(core, candidate, displaced, lambda: _publish(store, backup, digest))
        except Exception:
            if snapshot and not os.path.lexists(core) and not displaced.exists():
                backup.rename(core)
            elif snapshot and core.is_dir() and not displaced.exists():
                # Failed out-of-tree sync must not even rename the live core.
                try:
                    unchanged = _digest(core) == digest
                except (OSError, RuntimeError):
                    unchanged = False
                if unchanged:
                    _discard(backup)
                else:
                    discarded = store / uuid4().hex
                    _switch(core, backup, discarded, lambda: None)
                    _discard(discarded)
            elif cli_update is not None and not snapshot and backup != displaced:
                _discard(backup)
            raise
        finally:
            _discard(candidate)
        if backup != displaced:
            _discard(displaced)
        if previous:
            _discard(previous)
    except OSError as exc:
        raise RuntimeError("核心切换失败，请检查目录权限、占用和剩余空间。") from exc


def _stage_cli(core: Path, library: Path, resource: Path, candidate: Path) -> None:
    for source in (library, resource):
        _check_entry(source)
        if not source.is_dir() or candidate.is_relative_to(source.resolve()):
            raise RuntimeError("maa-cli 返回的安装目录无效。")
    _library(library)
    _copy_components(core, candidate, skip={"resource"})
    if library.resolve() != core:
        _copy_components(library, candidate, skip={"resource"})
    # Do not merge stale resource files or let an old task table mask an incomplete update.
    for _ in _entries(resource, keep=False):
        pass
    shutil.copytree(resource, candidate / "resource")


def rollback_core(core_dir: Path) -> dict[str, Any]:
    try:
        core, store = _locations(core_dir)
        backup, digest = _previous(store)
        if any(item.name.casefold() in _KEEP for item in backup.iterdir()):
            raise RuntimeError("回滚备份含有不应覆盖的本地配置。")
        validate_core_package(backup)
        if _digest(backup) != digest:
            raise RuntimeError("上一版核心完整性校验失败，已取消回滚。")
        discarded = store / uuid4().hex
        _switch(core, backup, discarded, lambda: (store / "previous.json").unlink())
        _discard(discarded)
        return {"ok": True, "message": "已恢复上一版核心，重启服务后生效。", "rollback_available": False}
    except OSError as exc:
        raise RuntimeError("核心回滚失败，请检查备份、目录权限和占用。") from exc
