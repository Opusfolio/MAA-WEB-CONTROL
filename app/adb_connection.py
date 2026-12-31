"""Web ADB presets select a host executable, independently of MaaCore's templates."""
from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

from .host_commands import validate_adb_path

if TYPE_CHECKING:
    from .models import AdbConfig


MODIFIED_ADB = "ModifiedADB"


_TOUCH_MODES = {
    "minitouch（默认）": "minitouch", "minitouch": "minitouch",
    "maatouch（实验功能）": "maatouch", "maatouch": "maatouch",
    "adb input（不推荐使用）": "adb", "adb": "adb",
    # Match the desktop migration for regular ADB. Both Web presets use
    # the same controller, only the host-side screenshot path differs.
    "maaframework（实验功能）": "minitouch", "maaframework": "minitouch",
    "maafwadb": "minitouch", "maafwadb（实验功能）": "minitouch", "3": "minitouch",
}


def normalize_touch_mode(value: object) -> str:
    text = str(value or "").strip()
    return _TOUCH_MODES.get(text.lower(), text or "minitouch")


def connection_preset(adb: AdbConfig, default: str = "General") -> str:
    config = getattr(adb, "connect_config", {})
    for key in ("name", "config", "preset"):
        value = config.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return default


def _modified_entry() -> tuple[str, bool]:
    # Only the host can select the wrapper and its delegate. Never interpret a
    # preset, imported profile field or browser input as a new executable.
    pinned = os.environ.get("MAA_WEB_ADB_PATH", "")
    entry = Path(pinned)
    delegate = os.environ.get("MAA_WEB_FAST_ADB_PATH")
    directory = os.environ.get("MAA_WEB_ADB_CAPTURE_DIR")
    # Existing fast-only installations predate the selective PNG wrapper.
    if not delegate and not directory and entry.name == "maa-adb-fast" and entry.is_absolute():
        if entry.is_file() and os.access(entry, os.X_OK):
            return pinned, False
    fast, folder = Path(delegate or ""), Path(directory or "")
    if not all(p.is_absolute() for p in (entry, fast, folder)):
        raise ValueError("快速ADB 尚未配置，请检查宿主机的基建截图入口或选择通用ADB。")
    if not all(p.is_file() and os.access(p, os.X_OK) for p in (entry, fast)) or entry.samefile(fast):
        raise ValueError("快速ADB 需要两个不同且可执行的宿主入口。")
    if not folder.is_dir() or not os.access(folder, os.W_OK | os.X_OK):
        raise ValueError("快速ADB 的截图运行目录不可用。")
    return pinned, True


def bridge_status(adb: AdbConfig) -> str:
    """Describe an existing direct path on load without sending host paths to the UI."""
    direct = adb.adb_path == os.environ.get("MAA_WEB_ADB_PATH")
    try:
        _, hybrid = _modified_entry()
    except (OSError, ValueError):
        return "unavailable"
    if not hybrid:
        return "direct-fast" if direct else "fast"
    return "direct" if direct else "ready"


def adb_executable(adb: AdbConfig) -> str:
    validate_adb_path(adb.adb_path)
    if connection_preset(adb) != MODIFIED_ADB:
        return adb.adb_path
    if adb.adb_lite_enabled:
        raise ValueError("快速ADB 需要关闭 ADB Lite。")
    try:
        return _modified_entry()[0]
    except OSError as exc:
        raise ValueError("无法检查快速ADB 的宿主配置。") from exc


def connection_target(adb: AdbConfig) -> tuple[str, str, str]:
    return adb_executable(adb), adb.address, adb.client_type
