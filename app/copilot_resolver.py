from __future__ import annotations

import hashlib
import json
import re
import threading
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import Any
from urllib import request as urlrequest
from urllib.error import URLError

from .copilot_files import (
    MAX_FILE, MAX_JOBS, CopilotFileError, decode_document, publish_cache_index, read_document, store_document,
)
from .copilot_review import declared_difficulty, inspect_job
from .models import CopilotInfo, CopilotOperatorInfo


PRTS_PLUS_API = "https://prts.maa.plus/copilot/get/{id}"
PRTS_SET_API = "https://prts.maa.plus/set/get?id={id}"
SET_LIMIT = 256 * 1024
PRTS_PLUS_URL_PATTERNS = [
    re.compile(r"^prts://([1-9][0-9]{0,8})$", re.IGNORECASE | re.ASCII),
    re.compile(r"^maa://([0-9]{1,9})(?=$|\s|[/?#])", re.IGNORECASE),
    re.compile(r"^(?:https?://)?prts\.(?:maa\.)?plus/(?:copilot/operation|copilots?)/([0-9]{1,9})(?=$|[/?#])", re.IGNORECASE),
    re.compile(r"^copilot[_-]?id[=:]([0-9]{1,9})$", re.IGNORECASE),
    re.compile(r"^([0-9]{1,9})$"),
]


class CopilotResolveError(RuntimeError):
    """Raised when a copilot code cannot be resolved into a usable file."""


_refresh_lock = threading.Lock()
_refreshing: set[tuple[Path, int]] = set()


@contextmanager
def _single_refresh(cache_dir: Path, operation: int):
    key = cache_dir.absolute(), operation
    with _refresh_lock:
        if key in _refreshing:
            raise CopilotResolveError("其他页面正在重新获取这份作业，请稍后再解析。")
        _refreshing.add(key)
    try:
        yield
    finally:
        with _refresh_lock:
            _refreshing.discard(key)


class _NoRedirect(urlrequest.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def resolve_set(code: str) -> dict:
    """Fetch only the index. Members are resolved individually after explicit import."""
    match = re.fullmatch(r"(?:prts://)?s([1-9][0-9]{0,8})", code.strip(), re.ASCII | re.IGNORECASE)
    if not match:
        raise CopilotResolveError("请使用 s12345 或 prts://s12345 形式的作业集代码。")
    set_id = int(match[1])
    req = urlrequest.Request(PRTS_SET_API.format(id=set_id), headers={"User-Agent": "maa-web-control/1.0"})
    try:
        with urlrequest.build_opener(_NoRedirect()).open(req, timeout=15) as response:
            raw = response.read(SET_LIMIT + 1)
    except Exception as exc:
        raise CopilotResolveError("读取作业集失败，请检查连接或稍后重试。") from exc
    try:
        wrapper = decode_document(raw, SET_LIMIT)
    except CopilotFileError as exc:
        raise CopilotResolveError("作业集响应无效或过大。") from exc
    data = wrapper.get("data")
    if str(wrapper.get("status_code")) != "200" or not isinstance(data, dict):
        raise CopilotResolveError("未取得作业集，请检查代码与可见性。")
    if str(data.get("id")) != str(set_id):
        raise CopilotResolveError("作业集编号与请求不符。")
    ids = data.get("copilot_ids")
    if not isinstance(ids, list) or not 1 <= len(ids) <= MAX_JOBS:
        raise CopilotResolveError(f"作业集须含 1 至 {MAX_JOBS} 份作业，不会截断导入。")
    if any(type(item) is not int or not 1 <= item <= 999_999_999 for item in ids):
        raise CopilotResolveError("作业集包含无效的作业编号。")
    name = data.get("name")
    return {"set_id": set_id, "name": name.strip()[:128] if isinstance(name, str) else "", "copilot_ids": ids}


def extract_copilot_id(code: str) -> int | None:
    text = (code or "").strip()
    if not text:
        return None
    for pattern in PRTS_PLUS_URL_PATTERNS:
        match = pattern.search(text)
        if match:
            try:
                return int(match.group(1))
            except (TypeError, ValueError):
                continue
    return None


def resolve(code: str, cache_dir: Path, *, refresh: bool = False) -> tuple[Path, CopilotInfo]:
    """Resolve a mystery code or local path to a JSON file + extracted metadata.

    - "maa://12345" / "12345" / "https://prts.plus/copilot/12345" → download from prts.plus.
    - Anything else is treated as a local path; the file must already exist.
    """
    raw = (code or "").strip()
    if not raw:
        raise CopilotResolveError("作业路径或神秘代码不能为空。")
    copilot_id = extract_copilot_id(raw)
    if refresh and not copilot_id:
        raise CopilotResolveError("只能重新获取单份在线作业。")
    if copilot_id is not None:
        try:
            with _single_refresh(cache_dir, copilot_id) if refresh else nullcontext():
                path, meta, retrieval = _download_copilot(copilot_id, cache_dir, refresh=refresh)
                info = _parse_copilot_metadata(path, meta)
        except (CopilotFileError, OSError, UnicodeError) as exc:
            raise CopilotResolveError("无法读取或保存有效的作业缓存。") from exc
        info.source = "prts.plus"
        info.retrieval = retrieval
        info.upstream_id = copilot_id
        return path, info
    candidate = Path(raw)
    info = _parse_copilot_metadata(candidate)
    info.source = "local"
    return candidate, info


def _download_copilot(copilot_id: int, cache_dir: Path, *, refresh: bool) -> tuple[Path, dict | None, str]:
    target = cache_dir / f"maa-prts-{copilot_id}.json"
    index = target.with_suffix(".latest.json")
    if not refresh and index.exists():
        _, meta = read_document(index)
        digest = meta.get("sha256")
        if meta.get("id") != copilot_id or not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
            raise CopilotResolveError("作业缓存索引无效，请从作业站重新获取。")
        snapshot = cache_dir / f"maa-prts-{copilot_id}-{digest}.json"
        return snapshot, meta, "cached"
    if not refresh and target.exists() and target.stat().st_size > 0:
        return target, None, "cached"
    url = PRTS_PLUS_API.format(id=copilot_id)
    req = urlrequest.Request(url, headers={"User-Agent": "maa-web-control/1.0"})
    try:
        if refresh:
            req.add_header("Cache-Control", "no-cache")
        with urlrequest.build_opener(_NoRedirect()).open(req, timeout=15) as response:
            payload_bytes = response.read(2 * MAX_FILE + 1)
    except URLError as exc:
        raise CopilotResolveError('作业站请求失败，请检查连接。') from exc
    except Exception as exc:
        raise CopilotResolveError('作业站响应读取失败。') from exc
    try:
        wrapper = decode_document(payload_bytes, 2 * MAX_FILE)
    except CopilotFileError as exc:
        raise CopilotResolveError("作业站返回内容无效或过大。") from exc
    status_code = wrapper.get("status_code")
    if status_code not in (None, 200, '200'):
        msg = _str(wrapper.get("message"))[:160] or '作业站返回异常状态。'
        raise CopilotResolveError(f"作业 #{copilot_id} 拉取失败：{msg}")
    data = wrapper.get("data")
    if not isinstance(data, dict):
        raise CopilotResolveError("作业站返回缺少 data 字段。")
    if 'id' in data and str(data['id']) != str(copilot_id):
        raise CopilotResolveError("作业编号与请求不符。")
    if refresh and (status_code is None or "id" not in data or data.get("available", True) is not True):
        raise CopilotResolveError("未能确认作业站返回的版本，已保留原缓存。")
    content = data.get("content")
    if isinstance(content, str):
        if not content.strip():
            raise CopilotResolveError(f"作业 #{copilot_id} 内容为空。")
        try:
            copilot_json = decode_document(content.encode('utf-8'))
        except CopilotFileError as exc:
            raise CopilotResolveError(f"作业 #{copilot_id} 内容不是合法 JSON。") from exc
    elif isinstance(content, dict):
        copilot_json = content
    else:
        raise CopilotResolveError(f"作业 #{copilot_id} content 字段类型未知。")
    raw = json.dumps(copilot_json, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    sidecar_payload: dict[str, Any] = {"id": copilot_id}
    if type(data.get("rating_level")) is int:
        sidecar_payload["rating_level"] = data["rating_level"]
    if isinstance(data.get("uploader"), str):
        sidecar_payload["uploader"] = _str(data["uploader"])
    if isinstance(copilot_json, dict) and isinstance(copilot_json.get("stage_name"), str):
        sidecar_payload["stage_name"] = _str(copilot_json["stage_name"])
    if refresh:
        try:
            inspect_job(copilot_json, _operation_type(copilot_json))
        except CopilotFileError as exc:
            raise CopilotResolveError("新版作业未通过校验，已保留原缓存。") from exc
        digest = hashlib.sha256(raw).hexdigest()
        snapshot = store_document(cache_dir, raw, name=f"maa-prts-{copilot_id}-{digest}.json")
        sidecar_payload["sha256"] = digest
        publish_cache_index(cache_dir, copilot_id, sidecar_payload)
        return snapshot, sidecar_payload, "refreshed"
    target = store_document(cache_dir, raw, name=target.name)
    if len(sidecar_payload) > 1:
        store_document(cache_dir, json.dumps(sidecar_payload, ensure_ascii=False).encode('utf-8'),
                       name=target.with_suffix('.meta.json').name)
    return target, None, "downloaded"


def _operation_type(data: dict) -> str:
    return 'SSSCopilot' if 'stages' in data or data.get('type') == 'SSS' else 'Copilot'


def _parse_copilot_metadata(path: Path, meta: dict | None = None) -> CopilotInfo:
    try:
        raw, data = read_document(path)
    except CopilotFileError as exc:
        raise CopilotResolveError(str(exc)) from exc
    if meta is not None and hashlib.sha256(raw).hexdigest() != meta["sha256"]:
        raise CopilotResolveError("作业缓存内容已变化，请从作业站重新获取。")
    info = CopilotInfo()
    info.operation_type = _operation_type(data)
    try:
        overview = inspect_job(data, info.operation_type)
        info.action_count = overview['actions']
    except CopilotFileError as exc:
        info.validation = str(exc)
    info.stage_name = _str(data.get("stage_name"))
    doc = data.get("doc") if isinstance(data.get("doc"), dict) else {}
    info.title = _str(doc.get("title"))
    info.details = _str(doc.get("details"))
    minimum_required = _str(data.get("minimum_required"))
    info.minimum_required = minimum_required
    info.difficulty = declared_difficulty(data)
    opers_raw = data.get("opers")
    if isinstance(opers_raw, list):
        opers: list[CopilotOperatorInfo] = []
        for item in opers_raw[:128]:
            if isinstance(item, dict):
                name = _str(item.get("name"))
                skill = item.get("skill")
                opers.append(CopilotOperatorInfo(
                    name=name,
                    skill=skill if type(skill) is int and 0 <= skill <= 3 else 0,
                ))
        info.opers = opers
    if isinstance(data.get("groups"), list):
        info.group_count = sum(1 for item in data["groups"] if isinstance(item, dict))
    if isinstance(data.get("actions"), list) and info.operation_type != 'SSSCopilot':
        info.action_count = sum(1 for item in data["actions"] if isinstance(item, dict))
    if meta is None:
        try:
            _, meta = read_document(path.with_suffix(".meta.json"))
        except CopilotFileError:
            meta = {}
    if isinstance(meta.get("rating_level"), int):
        info.rating_level = int(meta["rating_level"])
    info.uploader = _str(meta.get("uploader"))
    if not info.stage_name:
        info.stage_name = _str(meta.get("stage_name"))
    return info


def _str(value: Any) -> str:
    return value[:4096] if isinstance(value, str) else ""
