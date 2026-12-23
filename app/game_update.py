"""Opt-in, StartUp-only resource-pack confirmation for the CN 6.23.5 task graph."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from .resource_paths import CLIENT_OPTIONS, normalize_client_type, resource_incremental_roots


_LOG = logging.getLogger(__name__)
_ENTRY = "StartUp@StartUpThemes"
_PROMPT = "StartUp@WebGameUpdatePrompt"
_CONFIRM = "StartUp@WebGameUpdateConfirm"
_WAIT = "StartUp@WebGameUpdateWait"
_HELPERS = (_PROMPT, _CONFIRM, _WAIT)
_RESERVED = {_ENTRY, *_HELPERS, *(name.removeprefix("StartUp@") for name in _HELPERS)}


def _simple_edge(name: Any) -> bool:
    return (
        isinstance(name, str)
        and not name.startswith(("StartUpThemes", "WebGameUpdate"))
        and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*(?:#next)?", name) is not None
    )


def _startup_next(core_dir: Path, client_type: str) -> list[str]:
    # Mirror ResourceLoader's tasks/ precedence and the adapter's cache/region order.
    # Never guess the result of conflicting overrides or rewrite complex DSL expressions.
    chain = None
    for root in (core_dir, *resource_incremental_roots(core_dir, client_type)):
        resource = root / "resource"
        folder = resource / "tasks"
        legacy = resource / "tasks.json"
        files = folder.rglob("*.json") if folder.is_dir() else ([legacy] if legacy.is_file() else [])
        found = False
        for path in files:
            tasks = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(tasks, dict) or not _RESERVED.isdisjoint(tasks):
                raise ValueError(f"Invalid or conflicting StartUp tasks: {path}")
            if "StartUpThemes" not in tasks:
                continue
            node = tasks["StartUpThemes"]
            if not isinstance(node, dict) or "baseTask" in node:
                raise ValueError(f"Unsupported StartUpThemes definition: {path}")
            if "next" not in node:  # A partial cache/region override inherits the prior next.
                continue
            names = node["next"]
            if found or not isinstance(names, list) or not names or not all(map(_simple_edge, names)):
                raise ValueError(f"Invalid or ambiguous StartUpThemes.next: {path}")
            found = True
            chain = names
        if chain is None:
            raise ValueError(f"Missing base StartUpThemes.next: {root}")

    # An explicit @ override must keep the prefix on every inherited edge, including #next.
    return [f"StartUp@{name}" for name in chain]


def _overlay(original: list[str], enabled: bool) -> dict[str, Any]:
    if not enabled:
        # TaskData is process-wide. Disconnect the branch AND disarm any cached helper.
        idle = {"algorithm": "JustReturn", "action": "DoNothing", "next": [], "exceededNext": []}
        return {_ENTRY: {"next": original}, **dict.fromkeys(_HELPERS, idle)}
    if not {"StartUp@GameStartUpdateOCR", "StartUp@MainThemes#next"}.issubset(original):
        raise ValueError("StartUp is missing the download wait or main-screen route")

    # Two distinct parts of the same mandatory-update line, in the 1280x720 game frame.
    # Wi-Fi is only a recommendation in this dialog, not proof of the device's network.
    return {
        _ENTRY: {"next": [_PROMPT, *original]},
        _PROMPT: {
            "algorithm": "OcrDetect", "action": "DoNothing",
            "roi": [242, 282, 240, 44], "text": ["检测到新的资源包"],
            "next": [_CONFIRM],
        },
        _CONFIRM: {
            "algorithm": "OcrDetect", "roi": [732, 282, 306, 44],
            "text": ["需要更新后才能进行游戏"],
            "action": "ClickRect", "specificRect": [839, 491, 8, 8],
            "maxTimes": 1, "exceededNext": original, "postDelay": 5000,
            "next": [_WAIT, f"{_ENTRY}#next"],
        },
        _WAIT: {
            "algorithm": "OcrDetect", "action": "DoNothing",
            "roi": [555, 640, 170, 55], "text": ["正在获取更新"],
            "postDelay": 5000, "next": ["#self", f"{_ENTRY}#next"],
        },
    }


def load_game_update(
    asst_cls: type[Any], core_dir: Path, user_dir: Path, enabled: bool, *, client_type: str = "Official",
) -> bool:
    """Load after the main and regional resources, only while the core is idle.

    After the first enable, call again on every reload (including False and client
    changes). A failed load must block dispatch: the previous graph may still exist.
    """
    if not isinstance(enabled, bool) or not isinstance(client_type, str) or not client_type:
        return False
    client = normalize_client_type(client_type)
    if client not in {option["value"] for option in CLIENT_OPTIONS}:
        return False
    if enabled and client not in {"Official", "Bilibili"}:
        return False
    try:
        if user_dir.resolve().is_relative_to(core_dir.resolve()):
            raise ValueError("Game update resources must be outside the MaaCore directory")
        tasks = _overlay(_startup_next(core_dir, client), enabled)
        user_dir.mkdir(parents=True, exist_ok=True)
        # TaskData loads synchronously. A fresh isolated root cannot import stale task files.
        with TemporaryDirectory(prefix="game-update-", dir=user_dir) as folder:
            root = Path(folder)
            path = root / "resource" / "tasks" / "tasks.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(tasks, ensure_ascii=False), encoding="utf-8")
            return bool(asst_cls.load(core_dir, incremental_path=root))
    except (OSError, ValueError) as exc:
        _LOG.warning("Cannot configure game resource updates: %s", exc)
        return False
