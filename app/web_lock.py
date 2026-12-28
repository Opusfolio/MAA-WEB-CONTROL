"""A local, single-service lease shared with the offline Web maintenance tools."""
from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import BinaryIO


LOCK_NAME = ".web-instance.lock"


class WebLeaseError(RuntimeError):
    pass


def _plain(info: os.stat_result, *, directory: bool = False) -> None:
    valid = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    if not valid or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise WebLeaseError("Web 数据目录或锁不是普通本地目录和文件。")


def web_lease(data: Path, *, initialize: bool = False) -> BinaryIO:
    """Hold the returned handle until exit. Never unlink the lock or use a PID as proof."""
    handle = None
    try:
        if initialize:
            data.mkdir(mode=0o700, exist_ok=True)
        _plain(data.lstat(), directory=True)
        lock = data / LOCK_NAME
        try:
            _plain(lock.lstat())
        except FileNotFoundError:
            pass
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        handle = os.fdopen(os.open(lock, flags, 0o600), "r+b", buffering=0)
        info = os.fstat(handle.fileno())
        _plain(info)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        check_lease(data, handle)
        return handle
    except BaseException as exc:
        if handle is not None:
            handle.close()
        if isinstance(exc, OSError):
            raise WebLeaseError("无法取得 Web 独占锁，请确认服务和维护工具已退出，并检查目录权限。") from None
        raise


def check_lease(data: Path, handle: BinaryIO) -> None:
    _plain(data.lstat(), directory=True)
    info = (data / LOCK_NAME).lstat()
    _plain(info)
    if not os.path.samestat(os.fstat(handle.fileno()), info):
        raise WebLeaseError("Web 锁文件发生变化，请保持停服并检查目录。")
