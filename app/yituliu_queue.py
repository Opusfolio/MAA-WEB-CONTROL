"""Opt-in, identity-scoped Yituliu reads for a Linux service.

Only the service administrator supplies credentials. Never accept a path, URL
or token from a queue, or expose the credential contents to a browser.
"""
from __future__ import annotations

import os
import re
import stat
from pathlib import Path
from typing import Callable

from .mini_preferences import PreferenceConflict
from .tools_state import read_tools_state, save_yituliu
from .yituliu import SyncError, import_roster


UNAVAILABLE = "当前配置未绑定可用的一图流主机凭据，请检查服务配置或切回游戏识别。"


def _credential(identity: str) -> Path:
    directory = Path(os.environ.get("MAA_WEB_YITULIU_DIR") or os.environ.get("CREDENTIALS_DIRECTORY", ""))
    if not directory.is_absolute() or not re.fullmatch(r"[0-9a-f]{64}", identity):
        raise SyncError(UNAVAILABLE)
    return directory / ("yituliu-" + identity)


def _valid(info: os.stat_result) -> bool:
    return (stat.S_ISREG(info.st_mode) and 0 < info.st_size <= 1026
            and (os.name != "posix" or not (info.st_mode & 0o077)))


def available(identity: str) -> bool:
    """Previews can check the binding but never read a secret or contact a service."""
    try:
        return _valid(_credential(identity).lstat())
    except (ValueError, OSError):
        return False


def _token(identity: str) -> str:
    path = _credential(identity)
    if not _valid(path.lstat()):
        raise SyncError(UNAVAILABLE)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        if not _valid(os.fstat(stream.fileno())):
            raise SyncError(UNAVAILABLE)
        return stream.read(1027).removesuffix(b"\n").removesuffix(b"\r").decode("ascii")


def fetch_update(root: Path, source: Path, identity: str, client: str, *,
                 expected_version: str | None = None) -> tuple[str, dict]:
    """Blocking read only. A stopped or timed-out worker cannot publish late results."""
    try:
        prior = read_tools_state(root, identity=identity).get("yituliu")
        expected = prior["version"] if prior is not None else ""
        if expected_version is not None and expected_version != expected:
            raise PreferenceConflict()
        record = import_roster(_token(identity), source, client)
        if record["skipped"]:
            raise SyncError("一图流返回了本区服未收录的干员，请更新资源并核对账号。")
        return expected, record
    except (SyncError, PreferenceConflict):
        raise
    except Exception:
        raise SyncError("一图流自动同步失败，请核对主机凭据、工具数据与网络。") from None


def publish_update(root: Path, identity: str, expected: str, record: dict, cancelled: Callable[[], bool]) -> bool:
    try:
        return save_yituliu(root, identity, record, expected, cancelled=cancelled) is not None
    except PreferenceConflict:
        raise SyncError("同步期间练度记录已变化，未覆盖新记录。") from None
    except Exception:
        raise SyncError("一图流练度写入失败，请检查主机存储。") from None
