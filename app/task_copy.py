"""Copy a stored row between private profiles, never a completed queue or a run."""
from __future__ import annotations

from copy import deepcopy
from uuid import uuid4

from .profile_metadata import remaining_sanity, task_step_ids
from .schedule_snapshots import validate_candidate


class CopyError(ValueError):
    """Public messages must not interpolate private profile or task data."""


def _occupied(profile: dict) -> set[str]:
    try:
        validate_candidate(profile)
    except ValueError:
        raise CopyError("配置格式无效，请检查任务编号是否为空、重复及字段类型。") from None
    occupied = set()
    for task in profile.get("tasks", []):
        ids = task_step_ids(task["id"], task["type"], task.get("params", {}))
        if occupied.intersection(ids):
            raise CopyError("任务编号与其他任务的展开步骤重复，请先检查队列。")
        occupied.update(ids)
    return occupied


def _label(task: dict) -> str:
    return task.get("name", "").strip() or task["type"]


def _prepare(source: dict, target: dict, task_id: str) -> tuple[dict, str, set[str]]:
    # Common built-in IDs in different profiles are expected, not conflicts.
    occupied = _occupied(source) | _occupied(target)
    if source["name"].casefold() == target["name"].casefold():
        raise CopyError("请选择不同的目标配置。")
    rows = target.get("tasks", [])
    if len(rows) >= 128:
        raise CopyError("目标配置最多保留 128 项任务，无法继续插入。")
    task = next((row for row in source.get("tasks", []) if row["id"] == task_id), None)
    if task is None:
        raise CopyError("来源配置中没有已保存的对应任务，请重新选择。")
    if task["type"] == "StartUp":
        raise CopyError("开始唤醒涉及账号、连接、宿主命令和账本身份，不能跨配置复制。")
    if task["type"] == "CloseDown":
        raise CopyError("关闭游戏与目标客户端绑定，不能跨配置复制。")
    taken = {_label(row) for row in rows}
    base = name = _label(task)
    suffix = 2
    while name in taken:
        name = f"{base} ({suffix})"
        suffix += 1
    return task, name, occupied


def _remaining(task: dict) -> bool:
    return task["type"] == "Fight" and remaining_sanity(task["id"])


def review_copy(source: dict, target: dict, task_id: str) -> dict:
    """Project only the display fields needed to choose an insertion point."""
    task, name, _ = _prepare(source, target, task_id)
    rows = [{"name": _label(row), "type": row["type"]} for row in target.get("tasks", [])]
    warnings = [
        "仅限同一私有服务内使用。副本默认停用，保留原参数和策略，不带轮班记录。",
        "启用前请复核目标账号、区服、策略和上报设置，以及理智药、源石、加急、寻访等高风险选项。",
    ]
    if source.get("adb", {}).get("client_type", "Official") != target.get("adb", {}).get("client_type", "Official"):
        warnings.append("来源与目标区服不同，跨区服时关卡、周计划和本地化名称可能不适用。")
    kind = task["type"]
    if kind == "Infrast":
        warnings.append("如使用自定义排班，副本仍引用原计划文件，请核对目标账号的干员和起始班次。")
    elif kind in {"Copilot", "SSSCopilot", "ParadoxCopilot"}:
        warnings.append("副本仍引用原作业文件，请复核文件内容、编队和循环次数。")
    elif kind == "Custom":
        warnings.append("自定义任务可能消耗票据或寻访资源，请逐项核对实际操作。")
    if kind == "Fight" and not _remaining(task):
        warnings.append("启用后，若有多项普通作战，远控单项运行或改关时将无法唯一定位任务。")
    elif kind in {"Infrast", "Recruit", "Mall", "Award", "Roguelike", "Reclamation"}:
        warnings.append("启用后，若有多项同类型任务，远控单项运行时将无法唯一定位任务。")
    return {"name": name, "type": kind, "rows": rows, "warnings": warnings}


def insert_copy(source: dict, target: dict, task_id: str, position: int) -> dict:
    """Return a detached target with exactly one new, disabled task."""
    task, name, occupied = _prepare(source, target, task_id)
    rows = target.get("tasks", [])
    if type(position) is not int or not 0 <= position <= len(rows):
        raise CopyError("插入位置无效，请重新选择。")
    if any(row["type"] == "StartUp" for row in rows[position:]):
        raise CopyError("副本必须放在开始唤醒之后。")
    prefix = "copy-remaining-" if _remaining(task) else "copy-"
    key = prefix + uuid4().hex
    if occupied.intersection(task_step_ids(key, task["type"], task.get("params", {}))):
        raise CopyError("副本编号与已有任务或展开步骤冲突，请重试。")
    result = deepcopy(target)
    copied = deepcopy(task)
    copied.update(id=key, name=name, enabled=False)
    result.setdefault("tasks", []).insert(position, copied)
    return result
