"""Shared policy for user-configured host commands, enforced again at spawn time."""

from __future__ import annotations

import asyncio
import os
import re


_DOCKER_COMMAND = re.compile(r"docker +(?:start|stop|restart) +[A-Za-z0-9][A-Za-z0-9_.-]*")


def arbitrary_shell_allowed() -> bool:
    return os.environ.get("MAA_WEB_ALLOW_ARBITRARY_SHELL") == "1"


def validate_adb_path(value: str) -> None:
    # Profiles and the device-status endpoint must not double as an arbitrary
    # executable selector. Non-PATH installations can be pinned by the host.
    pinned = os.environ.get("MAA_WEB_ADB_PATH", "")
    if value not in {"adb", "adb.exe"} and not (pinned and value == pinned) and not arbitrary_shell_allowed():
        raise ValueError("自定义 ADB 路径须与宿主机 MAA_WEB_ADB_PATH 一致。")


def is_docker_command(command: str) -> bool:
    return isinstance(command, str) and _DOCKER_COMMAND.fullmatch(command.strip(" ")) is not None


def _command_args(command: str) -> tuple[str, ...] | None:
    if not isinstance(command, str) or not command.strip() or "\0" in command:
        raise ValueError("宿主机命令无效或为空。")
    if is_docker_command(command):
        return tuple(command.split())
    if not arbitrary_shell_allowed():
        raise ValueError("默认仅允许 docker start|stop|restart 容器名；未启用 MAA_WEB_ALLOW_ARBITRARY_SHELL。")
    return None


def validate_command(command: str) -> None:
    _command_args(command)


async def spawn_command(command: str, **kwargs) -> asyncio.subprocess.Process:
    args = _command_args(command)
    if args is not None:
        return await asyncio.create_subprocess_exec(*args, **kwargs)
    return await asyncio.create_subprocess_shell(command, **kwargs)
