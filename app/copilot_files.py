"""Bounded local JSON and immutable, content-addressed copies for Copilot.

No resolution, uploads, resource loading or native calls take place on a read.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import stat
import tempfile
from pathlib import Path
from typing import Any


MAX_FILE = 2 * 1024 * 1024
MAX_BATCH = 16 * 1024 * 1024
MAX_JOBS = 64


class CopilotFileError(ValueError):
    pass


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise CopilotFileError("作业 JSON 有重复字段。")
    return data


def _number(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise CopilotFileError("作业包含无效数值。")
    return value


def decode_document(raw: bytes, limit: int = MAX_FILE) -> dict[str, Any]:
    if len(raw) > limit:
        raise CopilotFileError("作业超过大小限制。")
    try:
        data = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=_unique,
                          parse_constant=_number, parse_float=_number)
        # Reject lone surrogates, including escapes in keys, before JSON serialization by the API.
        json.dumps(data, ensure_ascii=False, allow_nan=False).encode('utf-8')
    except CopilotFileError:
        raise
    except (ValueError, RecursionError, OverflowError) as exc:
        raise CopilotFileError("作业不是有效的 UTF-8 JSON。") from exc
    if not isinstance(data, dict):
        raise CopilotFileError("作业根节点必须是对象。")
    return data


def _local(path: Path) -> None:
    # Never probe a UNC share while checking a local-only plan.
    if str(path).startswith(('\\\\', '//')) or (os.name == 'nt' and (':' in str(path)[len(path.drive):] or path.is_reserved())):
        raise CopilotFileError("请选择本机普通 JSON 文件。")
    for part in (*reversed(path.parents), path):
        if part.is_symlink() or (getattr(part, 'is_junction', None) and part.is_junction()):
            raise CopilotFileError("作业路径不能经过链接。")


def read_document(path: Path) -> tuple[bytes, dict[str, Any]]:
    try:
        if path.suffix.lower() != '.json':
            raise CopilotFileError("请先解析代码，或选择服务端 JSON 作业。")
        _local(path)
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FILE:
            raise CopilotFileError("请选择不超过 2 MiB 的普通作业文件。")
        with path.open('rb') as stream:
            raw = stream.read(MAX_FILE + 1)
    except CopilotFileError:
        raise
    except FileNotFoundError as exc:
        raise CopilotFileError('作业文件不存在。') from exc
    except (OSError, ValueError, OverflowError) as exc:
        raise CopilotFileError("无法读取作业，请检查文件是否存在且有权限。") from exc
    return raw, decode_document(raw)


def store_document(directory: Path, raw: bytes, *, name: str | None = None) -> Path:
    """Publish complete bytes only. Never follow or overwrite an existing destination."""
    if name is not None and (Path(name).name != name or not name.endswith('.json') or '\\' in name):
        raise CopilotFileError('作业副本名称无效。')
    decode_document(raw)
    digest = hashlib.sha256(raw).hexdigest()
    try:
        _local(directory)
        directory.mkdir(parents=True, exist_ok=True)
        result = directory / (name or f'{digest}.json')
        _local(result)
        if not result.exists():
            temp = tempfile.NamedTemporaryFile(dir=directory, delete=False)
            staging = Path(temp.name)
            try:
                with temp:
                    temp.write(raw)
                    temp.flush()
                    os.fsync(temp.fileno())
                try:
                    os.link(staging, result)
                except FileExistsError:
                    pass  # Concurrent publisher. Check its bytes below.
            finally:
                staging.unlink(missing_ok=True)
        if read_document(result)[0] != raw:
            raise CopilotFileError("作业副本内容有变化，请核对后重试。")
        return result.absolute()
    except (OSError, ValueError) as exc:
        raise CopilotFileError("作业副本无法安全保存，请检查空间、权限和已有文件。") from exc


def publish_cache_index(directory: Path, operation: int, metadata: dict[str, Any]) -> None:
    """Only the small lookup record is mutable. Never replace a reviewed operation."""
    index = directory / f"maa-prts-{operation}.latest.json"
    _local(index)
    temp = tempfile.NamedTemporaryFile(dir=directory, delete=False)
    staging = Path(temp.name)
    try:
        with temp as stream:
            stream.write(json.dumps(metadata, ensure_ascii=False).encode())
            stream.flush()
            os.fsync(stream.fileno())
        staging.replace(index)
    finally:
        staging.unlink(missing_ok=True)


def save_upload(directory: Path, name: str, text: str) -> dict[str, Any]:
    try:
        raw = text.encode('utf-8')
    except UnicodeError as exc:
        raise CopilotFileError("作业不是有效的 UTF-8 JSON。") from exc
    # The original name is a display label only; same names must not alias different jobs.
    label = name.replace('\\', '/').split('/')[-1].strip() or 'copilot.json'
    if not label.lower().endswith('.json'):
        label += '.json'
    path = store_document(directory, raw)
    return {'ok': True, 'path': str(path), 'name': label[:256]}
