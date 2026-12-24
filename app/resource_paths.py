from __future__ import annotations

import json
import logging
import math
import os
import re
import stat
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import Any, Mapping


FALLBACK_MAA_SOURCE_DIR = Path(r"E:\Project\C\MaaAssistantArknights")
DEFAULT_MAA_SOURCE_DIR = Path(os.environ.get("MAA_SOURCE_DIR", str(FALLBACK_MAA_SOURCE_DIR)))
DEFAULT_CLIENT_TYPE = "Official"

CLIENT_OPTIONS = [
    {"label": "官服", "value": "Official"},
    {"label": "Bilibili服", "value": "Bilibili"},
    {"label": "国际服 (YostarEN)", "value": "YoStarEN"},
    {"label": "日服 (YostarJP)", "value": "YoStarJP"},
    {"label": "韩服 (YostarKR)", "value": "YoStarKR"},
    {"label": "繁中服 (txwy)", "value": "txwy"},
]

CLIENT_TYPE_ALIASES = {
    "": DEFAULT_CLIENT_TYPE,
    "官服": "Official",
    "Bilibili": "Bilibili",
    "B服": "Bilibili",
    "Bilibili服": "Bilibili",
    "国际服 (YostarEN)": "YoStarEN",
    "日服 (YostarJP)": "YoStarJP",
    "韩服 (YostarKR)": "YoStarKR",
    "繁中服 (txwy)": "txwy",
}


def normalize_client_type(value: Any) -> str:
    text = str(value or DEFAULT_CLIENT_TYPE)
    return CLIENT_TYPE_ALIASES.get(text, text)


def resource_client_type(value: Any) -> str:
    client_type = normalize_client_type(value)
    return "Official" if client_type == "Bilibili" else client_type


def resolve_maa_root(
    adapter: Any | None = None,
    project_root: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> Path:
    adapter_root = getattr(adapter, "_core_dir", None)
    if adapter_root:
        return Path(adapter_root)

    configured_root = _configured_core_dir(project_root)
    if configured_root is not None:
        return configured_root

    source_env = os.environ if env is None else env
    for key in ("MAA_CORE_DIR", "MAA_SOURCE_DIR"):
        value = source_env.get(key, "").strip()
        if value:
            return Path(value)
    return DEFAULT_MAA_SOURCE_DIR


def resource_incremental_roots(
    core_dir: Path, client_type: Any, *, project_root: Path | None = None,
) -> list[Path]:
    roots: list[Path] = []
    cache_root = core_dir / "cache"
    if _has_resource_dir(cache_root):
        roots.append(cache_root)

    resource_client = resource_client_type(client_type)
    if resource_client != "Official" and re.fullmatch(r"[A-Za-z0-9_-]+", resource_client):
        global_root = core_dir / "resource" / "global" / resource_client
        global_cache_root = core_dir / "cache" / "resource" / "global" / resource_client
        if _has_resource_dir(global_root):
            roots.append(global_root)
        if _has_resource_dir(global_cache_root):
            roots.append(global_cache_root)
    project = project_root or Path(__file__).resolve().parents[1]
    try:
        with _OVERRIDE_LOCK:
            override = _prepare_overrides(project, [core_dir, *roots])
            if override is not None:
                roots.append(override)
    except (OSError, ValueError, RecursionError) as exc:
        logging.getLogger(__name__).warning("跳过本地资源覆盖：%s", exc)
    return roots


_OVERRIDE_LOCK = Lock()
_TASKS = Path("tasks/tasks.json")
_LEGACY = Path("tasks.json")
_OCR = Path("tasks/hotfix/ocr_replace.json")


def _exists(path: Path, *, directory: bool = False) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    # lstat identifies symlinks; on Windows reject junctions and other reparse points too.
    if (not expected(info.st_mode) or (not directory and info.st_nlink != 1)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError(f"不安全的资源路径：{path}")
    return True


def _finite_number(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("资源 JSON 包含非有限数值")
    return value


def _read_object(base: Path, relative: Path) -> dict[str, Any] | None:
    path = base / relative
    for parent in reversed(relative.parents):
        if not _exists(base / parent, directory=True):
            return None
    if not _exists(path):
        return None
    value = json.loads(path.read_text(encoding="utf-8-sig"), parse_float=_finite_number, parse_constant=_finite_number)
    if not isinstance(value, dict):
        raise ValueError(f"资源必须是 JSON 对象：{path}")
    return value


def _append_rules(node: dict[str, Any], change: Any) -> None:
    rules = node.get("ocrReplace")
    if not isinstance(rules, list) or not isinstance(change, list):
        raise ValueError("请为已有 OCR 任务指定替换对列表")
    seen = {}
    for pair in [*rules, *change]:
        if not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(v, str) for v in pair):
            raise ValueError("OCR 替换对必须包含两个字符串")
        seen[tuple(pair)] = pair
    node["ocrReplace"] = list(seen.values())


def _merge_nodes(roots: list[Path], relative: Path, changes: dict[str, Any]) -> tuple[Path, dict[str, Any]]:
    # Only emit patched nodes. Replaying the entire base table would undo unrelated OTA/region changes.
    nodes: dict[str, dict[str, Any]] = {name: {} for name in changes}
    target = relative
    for root in roots:
        resource = root.relative_to(roots[0]) / "resource"
        table = _read_object(roots[0], resource / relative)
        if table is not None:
            target = relative
        elif relative == _TASKS:
            table = _read_object(roots[0], resource / _LEGACY)
            if table is not None:
                target = _LEGACY
        if table is None:
            continue
        for name in nodes.keys() & table.keys():
            if not isinstance(table[name], dict):
                raise ValueError(f"任务不是 JSON 对象：{relative}")
            nodes[name].update(table[name])
    for name, change in changes.items():
        if not name.strip() or name in {".", ".."} or any(c in name for c in "/\\:\0"):
            raise ValueError("无效的资源任务名")
        node = nodes[name]
        if relative == _TASKS:
            if not isinstance(change, dict):
                raise ValueError("tasks 各项必须为 JSON 对象")
            templates = change.get("template", [])
            for template in templates if isinstance(templates, list) else [templates]:
                if (not isinstance(template, str) or template.startswith(("/", "\\"))
                        or ":" in template or ".." in template.replace("\\", "/").split("/")):
                    raise ValueError("无效的任务模板路径")
            node.update(change)
        else:
            _append_rules(node, change)
    return target, nodes


def _check_output(folder: Path, allowed: set[Path]) -> None:
    # MaaCore scans the whole resource directory, not just the files we write.
    if not _exists(folder, directory=True):
        return
    for child in folder.iterdir():
        if child in allowed:
            _exists(child)
        elif any(child in path.parents for path in allowed):
            _check_output(child, allowed)
        else:
            raise ValueError(f"覆盖目录有未管理的资源：{child}")


def _prepare_overrides(project: Path, roots: list[Path]) -> Path | None:
    relative = Path("data/resource_overrides")
    patch = _read_object(project, relative / "patches.json")
    if not patch:
        return None
    output = project / relative / "resource"
    generated = {}
    for key, target in (("tasks", _TASKS), ("ocr_replace_append", _OCR)):
        changes = patch.get(key, {})
        if not isinstance(changes, dict):
            raise ValueError(f"{key} 必须按任务名指定")
        if changes:
            target, nodes = _merge_nodes(roots, target, changes)
            generated[output / target] = json.dumps(nodes, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if not generated:
        return None
    if patch.get("tasks", {}).keys() & patch.get("ocr_replace_append", {}).keys():
        raise ValueError("同一任务不可在两个补丁中重复定义")
    # ResourceLoader prefers tasks/ over the legacy file whenever that directory exists.
    if output / _LEGACY in generated and output / _OCR in generated:
        generated[output / _TASKS] = generated[output / _LEGACY]
    allowed = {output / _TASKS, output / _OCR, output / _LEGACY}
    _check_output(output, allowed)
    for path, content in generated.items():
        if _exists(path) and path.read_bytes() == content:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = NamedTemporaryFile(dir=output.parent, delete=False)
        tmp = Path(temp.name)
        try:
            with temp:
                temp.write(content)
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
    for stale in allowed - generated.keys():
        stale.unlink(missing_ok=True)
    if output / _TASKS not in generated and output / _OCR not in generated:
        for directory in ((output / _OCR).parent, (output / _TASKS).parent):
            if _exists(directory, directory=True):
                directory.rmdir()
    return output.parent


def _configured_core_dir(project_root: Path | None) -> Path | None:
    root = project_root or Path(__file__).resolve().parents[1]
    config_file = root / "data" / "adapter.json"
    if not config_file.exists():
        return None
    try:
        data = json.loads(config_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    value = str(data.get("core_dir", "")).strip() if isinstance(data, dict) else ""
    return Path(value) if value else None


def _has_resource_dir(path: Path) -> bool:
    return (path / "resource").is_dir()
