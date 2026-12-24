"""Private, read-only shift inspection. Unlike queue summaries this view includes the roster."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from .infrast_plans import _minute, choose, coverage, import_schedule, load_schedule
from .infrast_policy import infrast_params, infrast_weekdays
from .queue_rules import game_day, shift_cursors


def preview_shifts(profile: Any, request: dict, source_dir: Path, state: dict, now: datetime,
                   *, available: bool) -> dict:
    if (not isinstance(request, dict) or request.keys() - {"task_id", "at", "document"}
            or not isinstance(request.get("task_id"), str) or not request["task_id"].strip()):
        raise ValueError("请选择当前已保存的基建任务。")
    rows = [task for task in profile.tasks if task.id == request["task_id"]]
    if len(rows) != 1 or rows[0].type != "Infrast":
        raise ValueError("基建任务编号不存在或重复。")
    task = rows[0]
    raw = task.params.copy()
    if "document" in request:
        raw.pop("custom_infrast_file", None)
        raw.update(filename="", inline_plan=import_schedule(request["document"]))
    p = infrast_params(raw)
    if p["mode"] != 10000:
        raise ValueError("请先选择自定义基建配置。")
    schedule = load_schedule(source_dir, p)
    local = now.astimezone()
    if "at" in request:
        minute = _minute(request["at"])
        # Use the host's civil day, not the browser's timezone or a client-provided offset.
        trial = local.replace(tzinfo=None, hour=minute // 60, minute=minute % 60, second=0, microsecond=0)
        local = trial.astimezone()
        if local.replace(tzinfo=None) != trial or trial.replace(fold=1).astimezone() != trial.replace(fold=0).astimezone():
            raise ValueError("该试算时刻在服务器本地存在夏令时跳转或重复，请换一个时刻。")
    day = game_day(profile.adb.client_type, local)
    weekdays = infrast_weekdays(raw)
    mode = p.get("plan_mode", "fixed")
    warnings = []
    if not task.enabled or p.get("enable") is False:
        warnings.append("任务已停用，以下仅试算选班。")
    if not p.get("facility"):
        warnings.append("未选设施，运行前请至少选择一项。")
    if weekdays is not None and day.weekday() not in weekdays:
        warnings.append("该游戏日不在周计划内，实际会跳过本项。")
    try:
        windows = coverage(schedule.plans)
    except ValueError as exc:
        windows = []
        warnings.append(str(exc))
    selected = following = None
    try:
        if mode == "rotate" and not available:
            raise ValueError("执行记录不可用，不能安全轮换。")
        cursors = shift_cursors(state, task.id) if mode == "rotate" else {}
        plan = choose(schedule, p, local, cursors)
        selected, following = plan.index, plan.next_index
        if plan.legacy:
            warnings.append("本次沿用旧文件名轮换进度，无法验证旧文件内容，首次成功后绑定内容及起点。")
    except ValueError as exc:
        warnings.append(str(exc))
    return dict(plans=schedule.plans, facilities=p["facility"], windows=windows, warnings=list(dict.fromkeys(warnings)),
                selected=selected, following=following, mode=mode, start=p.get("plan_index", 0),
                local=local.isoformat(timespec="minutes"), game_day=day.isoformat(), weekday=day.weekday(),
                source="upload" if "document" in request else "inline" if "inline_plan" in p else "resource")
