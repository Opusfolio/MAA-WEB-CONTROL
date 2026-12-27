"""Read, review and select a custom infrastructure shift. No writes during planning."""

from __future__ import annotations

import hashlib
import json
import re
import stat
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from typing import Any, Iterator

from .infrast_rooms import room_intents, sanitize_schedule


IMPORT_LIMIT = 128 * 1024
RESOURCE_LIMIT = 1024 * 1024
_INLINE = "@inline"


@dataclass(frozen=True)
class InfrastPlan:
    filename: str
    index: int
    next_index: int | None
    count: int
    cursor_key: str
    legacy: bool
    payload: bytes = field(repr=False)
    drones: bool = False
    recovery: bool = False
    incomplete_day: bool = False
    intents: tuple[tuple[str, tuple[str, ...]], ...] = field(default=(), repr=False, compare=False)

    @property
    def review(self) -> str:
        # Bind even a fixed plan and a legacy cursor to the content seen at compile time.
        return f"{self.cursor_key}:{self.index}"


@dataclass(frozen=True)
class Schedule:
    filename: str
    plans: list[dict]
    payload: bytes = field(repr=False)


def _encode(value: Any) -> bytes:
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                          separators=(",", ":")).encode("utf-8")
    except (ValueError, TypeError, RecursionError) as exc:
        raise ValueError("基建排班包含无效字符、数值或过深的结构。") from exc


def _unique(items: list[tuple[str, Any]]) -> dict:
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("duplicate key")
    return result


def _decode(raw: bytes, limit: int) -> dict:
    if len(raw) > limit:
        raise ValueError(f"排班文件不得超过 {limit // 1024} KiB。")
    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
        _encode(data)
    except (ValueError, RecursionError) as exc:
        raise ValueError("基建排班须为 UTF-8 JSON，不能含重复键、无效字符或数值。") from exc
    if not isinstance(data, dict):
        raise ValueError("基建排班文件须为 JSON 对象。")
    return data


def import_schedule(text: str) -> dict:
    if not isinstance(text, str):
        raise ValueError("请选择本地 UTF-8 JSON 排班。")
    if len(text) > IMPORT_LIMIT:
        raise ValueError("导入排班不得超过 128 KiB。")
    try:
        data = _decode(text.encode("utf-8"), IMPORT_LIMIT)
    except UnicodeError as exc:
        raise ValueError("基建排班含无效字符。") from exc
    return {"plans": load_schedule(Path(), {"inline_plan": data}).plans}


def _ordinary(path: Path) -> bool:
    info = path.lstat()
    return not (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def list_resources(source_dir: Path) -> list[str]:
    """Bound the picker scan; never follow directory links or NTFS junctions."""
    directory = source_dir / "resource"
    root = directory / "custom_infrast"
    files: list[str] = []
    try:
        if not _ordinary(directory) or not _ordinary(root):
            return []
        pending = [root]
        visited = 0
        while pending and visited < 4096 and len(files) < 512:
            for path in pending.pop().iterdir():
                visited += 1
                if visited > 4096 or len(files) >= 512:
                    break
                if not _ordinary(path):
                    continue
                if path.is_dir():
                    pending.append(path)
                elif path.suffix.lower() == ".json" and path.is_file() and path.stat().st_nlink == 1:
                    files.append(path.relative_to(root).as_posix())
    except OSError:
        pass
    return sorted(files, key=str.casefold)


def _resource(source_dir: Path, filename: str) -> tuple[str, dict]:
    if not isinstance(filename, str) or not filename.strip():
        raise ValueError("自定义基建需要指定排班文件。")
    relative = Path(filename.replace("\\", "/"))
    if (not filename.isprintable() or len(filename) > 512 or PureWindowsPath(filename).anchor
            or relative.anchor or ".." in relative.parts or ":" in filename or relative.suffix.lower() != ".json"
            or any(p.endswith((" ", ".")) or re.match(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", p, re.I)
                   for p in relative.parts)):
        raise ValueError("排班文件须是 resource/custom_infrast 下的相对 JSON 路径。"
                         "请将原文件复制到 resource/custom_infrast/ 并改用相对路径，"
                         "或使用“导入排班”转为内嵌排班（inline_plan）。")
    try:
        path = source_dir.resolve(strict=True)
        for part in ("resource", "custom_infrast", *relative.parts):
            path /= part
            if not _ordinary(path):
                raise ValueError("不能通过链接或重解析点读取排班文件。")
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink > 1:
            raise ValueError("排班须为独立的普通文件。")
        with path.open("rb") as stream:
            raw = stream.read(RESOURCE_LIMIT + 1)
    except (RuntimeError, OSError) as exc:
        raise ValueError("基建排班文件不存在或无法读取。") from exc
    return relative.as_posix(), _decode(raw, RESOURCE_LIMIT)


def load_schedule(source_dir: Path, params: dict) -> Schedule:
    filename = params.get("filename", "")
    inline = "inline_plan" in params
    if inline:
        if filename or params.get("custom_infrast_file"):
            raise ValueError("请只选择导入排班或资源文件中的一种。")
        filename, raw = _INLINE, params["inline_plan"]
        if len(_encode(raw)) > IMPORT_LIMIT:
            raise ValueError("导入排班不得超过 128 KiB。")
    else:
        filename, raw = _resource(source_dir, filename)
    data = sanitize_schedule(raw, imported=inline)
    if inline:
        _windows(data["plans"])
    # Never edit a resource in place. Keep the existing core's handling of extra
    # resource fields; imported content, by contrast, is a strict projection.
    payload = _encode(data if inline else raw)
    if inline and len(payload) > IMPORT_LIMIT:
        raise ValueError("整理后的排班超过 128 KiB，请减少班次或字段。")
    return Schedule(filename, data["plans"], payload)


def _minute(value: Any, *, end: bool = False) -> int:
    if end and value == "24:00":
        return 24 * 60
    if not isinstance(value, str) or not re.fullmatch(r"(?:[01]?[0-9]|2[0-3]):[0-5][0-9]", value):
        raise ValueError("基建排班时段必须使用 HH:MM 时间。")
    hour, minute = value.split(":")
    return int(hour) * 60 + int(minute)


def _windows(plans: list[dict]) -> list[tuple[int, int, int]]:
    windows = []
    for index, plan in enumerate(plans):
        periods = plan.get("period", [])
        if not isinstance(periods, list) or len(periods) > 32:
            raise ValueError(f"第 {index + 1} 班的 period 必须是至多 32 项的时段数组。")
        for period in periods:
            if not isinstance(period, list) or len(period) != 2:
                raise ValueError(f"第 {index + 1} 班每个时段须为 [开始时间, 结束时间]。")
            start, end = _minute(period[0]), _minute(period[1], end=True)
            if start == end:
                raise ValueError(f"第 {index + 1} 班的开始时间与结束时间相同。")
            if start < end:
                windows.append((start, end, index))
            else:
                windows.append((start, 1440, index))
                if end:
                    windows.append((0, end, index))
    return windows


def coverage(plans: list[dict]) -> list[dict]:
    """Partition the whole day, counting overlapping periods of one shift just once."""
    events: dict[int, list[tuple[int, int]]] = {0: [], 1440: []}
    for start, end, index in _windows(plans):
        events.setdefault(start, []).append((index, 1))
        events.setdefault(end, []).append((index, -1))
    active = [0] * len(plans)
    rows = []
    times = sorted(events)
    for start, end in zip(times, times[1:]):
        for index, delta in events[start]:
            active[index] += delta
        choices = [index for index, count in enumerate(active) if count]
        if rows and rows[-1]["choices"] == choices:
            rows[-1]["end"] = end
        else:
            rows.append(dict(start=start, end=end, choices=choices))
    return rows


def choose(schedule: Schedule, params: dict, now: datetime, cursors: dict) -> InfrastPlan:
    mode = params.get("plan_mode", "fixed")
    if mode not in ("fixed", "rotate", "period"):
        raise ValueError("未知基建计划模式，请选择固定、成功后轮换或按时段。")
    plans, filename = schedule.plans, schedule.filename
    start = 0 if mode == "period" else params.get("plan_index", 0)
    if type(start) is not int or not 0 <= start < len(plans):
        raise ValueError(f"基建计划索引须在 0–{len(plans) - 1} 之间。")
    digest = hashlib.sha256(_encode([filename, start]) + b"\n" + schedule.payload).hexdigest()
    key = "v2:" + digest
    legacy, next_index = False, None
    index, incomplete = start, False
    if mode == "period":
        minute = now.hour * 60 + now.minute
        windows = coverage(plans)
        incomplete = any(len(row["choices"]) != 1 for row in windows)
        matches = next(row["choices"] for row in windows if row["start"] <= minute < row["end"])
        if len(matches) != 1:
            raise ValueError(f"服务器本地时间 {now:%H:%M} 匹配 {len(matches)} 个基建计划，请检查 period 时段。")
        index = matches[0]
    elif mode == "rotate":
        if not isinstance(cursors, dict):
            raise ValueError("基建轮换记录格式损坏，不能安全选班。")
        legacy = key not in cursors and filename != _INLINE and filename in cursors
        index = cursors.get(filename if legacy else key, start)
        if type(index) is not int or not 0 <= index < len(plans):
            raise ValueError("已保存的基建轮换索引超出排班文件范围，请检查计划数量。")
        next_index = (index + 1) % len(plans)
    shift = plans[index]
    drone, recovery = shift.get("drones", {}), shift.get("Fiammetta", {})
    return InfrastPlan(filename, index, next_index, len(plans), key, legacy, schedule.payload,
                       bool(drone.get("room") and drone.get("enable", True)),
                       bool(recovery.get("target") and recovery.get("enable", True)), incomplete,
                       room_intents(shift.get('rooms', {})))


def select_infrast_plan(source_dir: Path, params: dict[str, Any], now: datetime, cursors: dict) -> InfrastPlan:
    plan = choose(load_schedule(source_dir, params), params, now, cursors)
    if params.get("_shift_review", plan.review) != plan.review:
        raise ValueError("基建排班内容或命中班次已改变，未派发该项，请重新校验队列。")
    return plan


@contextmanager
def native_schedule(plan: InfrastPlan) -> Iterator[str]:
    """MaaCore parses the file synchronously in append_task, not on task start."""
    try:
        with TemporaryDirectory(prefix="maa-shift-") as folder:
            path = Path(folder) / "schedule.json"
            path.write_bytes(plan.payload)
            yield str(path)
    except OSError as exc:
        raise RuntimeError("无法安全写入、读取或清理临时基建排班，请检查主机临时目录。") from exc
