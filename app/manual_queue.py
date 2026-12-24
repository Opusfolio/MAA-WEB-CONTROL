"""Prepare an ephemeral profile for both manual preview and submission.

No I/O, mapping, dispatch, or persistence. Keep disabled rows: the execution
ledger takes its identity from the first configured StartUp, even when skipped.
"""
from __future__ import annotations

import json

from .schedule_snapshots import snapshot_identity_changed, validate_candidate


class ManualQueueError(ValueError):
    """A fixed, public explanation of a manual selection error."""


class ManualSourceChanged(ManualQueueError):
    """The manual copy no longer identifies the saved profile's target."""


_FIELDS = {
    "Fight": {"times", "series", "medicine", "stone", "expire_days", "natural"},
    "DepotMaintain": {"natural"},
    "Recruit": {"expedite_times"},
}
_LIMITS = {
    "times": (1, 9999, "作战次数"), "series": (1, 10, "代理倍率"),
    "medicine": (0, 999, "理智药数量"), "stone": (0, 999, "源石数量"),
    "expire_days": (0, 999, "临期药天数"), "expedite_times": (0, 999, "加急次数"),
}


def _validated_edits(overrides: list[dict], tasks: dict[str, dict]) -> dict[str, dict]:
    if type(overrides) is not list:
        raise ManualQueueError("本次调整须为列表。")
    edits = {}
    for edit in overrides:
        if type(edit) is not dict or type(edit.get("id")) is not str or edit["id"] not in tasks:
            raise ManualQueueError("本次调整的任务编号缺失或不存在。")
        key = edit["id"]
        if key in edits:
            raise ManualQueueError("同一任务不能重复提交本次调整。")
        if edit.keys() - {"id", "enabled"} - _FIELDS.get(tasks[key]["type"], set()):
            raise ManualQueueError("任务含有不支持的本次调整字段。")
        for flag in ("enabled", "natural"):
            if flag in edit and type(edit[flag]) is not bool:
                raise ManualQueueError("临时勾选和仅用自然理智必须为布尔值。")
        for field, (low, high, label) in _LIMITS.items():
            if field in edit and (type(edit[field]) is not int or not low <= edit[field] <= high):
                raise ManualQueueError(f"{label}须为 {low}–{high} 的整数。")
        if edit.get("natural") and {"medicine", "stone", "expire_days"}.intersection(edit):
            raise ManualQueueError("仅用自然理智不能同时设置理智药、临期药或源石。")
        edits[key] = edit
    return edits


def _expiry(params: dict, days: int) -> None:
    # The activity extension runs *after* the normal expiry cap in the mapper.
    params.update(use_activity_expire=False, use_expiring_medicine=days > 0, medicine_expire_days=days)
    params.pop("medicine_expire_hours", None)
    params.pop("expiring_medicine", None)


def _natural(params: dict, inventory: bool) -> None:
    _expiry(params, 0)
    params.update(use_medicine=False, medicine=0, use_stone=False, stone=0)
    if inventory:
        targets = params.get("targets", [])
        if type(targets) is not list or any(type(row) is not dict for row in targets):
            raise ManualQueueError("库存保持的目标格式不正确，请检查配置。")
        for row in targets:
            row.update(use_medicine=False, medicine=0, use_stone=False, stone=0)


def _parameters(task: dict, edit: dict, notes: list[str]) -> None:
    params = task.get("params", {})
    if edit.keys() - {"id", "enabled"}:
        task["params"] = params
    if "times" in edit:
        params.update(has_times_limited=True, times=edit["times"])
        notes.append(f"指定作战 {edit['times']} 次")
    if "series" in edit:
        params["series"] = edit["series"]
        notes.append(f"{edit['series']} 倍代理")
    if edit.get("natural"):
        _natural(params, task["type"] == "DepotMaintain")
        notes.append("仅用自然理智")
    for field, label in (("medicine", "理智药"), ("stone", "源石")):
        if field in edit:
            params[field] = edit[field]
            params[f"use_{field}"] = edit[field] > 0
            notes.append(f"{label} {edit[field]}")
    if "expire_days" in edit:
        days = edit["expire_days"]
        _expiry(params, days)
        notes.append(f"临期药 {days} 天（不延长）" if days else "关闭临期药及活动延长")
    if "expedite_times" in edit:
        count = edit["expedite_times"]
        params.update(expedite=count > 0, auto_expedited=count > 0, expedite_times=count)
        notes.append(f"加急计划 {count} 次（不保证耗券上限）" if count else "关闭加急")
    if task["type"] == "Fight" and params.get("has_times_limited", True) is True:
        times, series = params.get("times"), params.get("series")
        if (type(times) is int and 0 < times < 99999 and type(series) is int and 1 < series <= 10
                and times % series):
            notes.append(f"按普通连战计算为 {times // series} 整轮，余 {times % series} 次")


def _check_switch(tasks: list[dict], first_selected: dict) -> None:
    wakeups = [task for task in tasks if task["type"] == "StartUp"]
    active = sum(task["enabled"] for task in wakeups)
    for index, task in enumerate(wakeups):
        # The first row defines the ledger account regardless of its switch.
        # Later disabled wake-ups neither affect that identity nor run.
        if index and not task["enabled"]:
            continue
        params = task.get("params", {})
        account = params.get("account_name", params.get("account", ""))
        if type(account) is not str or (account and not account.strip()):
            raise ManualQueueError("唤醒账号格式无效，请先检查配置。")
        if params.get("switch_account") and not account:
            raise ManualQueueError("切换账号缺少目标，请先检查开始唤醒设置。")
        if account and (index or task is not first_selected or active != 1 or params.get("enable", True) is not True):
            raise ManualQueueError("配置了切换账号，须将对应的开始唤醒作为本次首项启用，不能跳过或重复唤醒。")


def prepare_manual(source: dict, baseline: dict, scope: str, anchor: str | None,
                   overrides: list[dict]) -> tuple[dict, list[str]]:
    """Apply only in-scope overrides, validating even those outside this run."""
    try:
        validate_candidate(source)
        validate_candidate(baseline)
    except ValueError:
        raise ManualQueueError("配置数据无效，请检查任务编号是否为空、重复及字段格式。") from None
    if snapshot_identity_changed(baseline, source):
        raise ManualSourceChanged("连接、账号或唤醒设置已变化，请重新核对并保存配置后再运行。")

    # A JSON copy also separates references shared by different input rows.
    result = json.loads(json.dumps(source, ensure_ascii=False, allow_nan=False))
    tasks = result.get("tasks", [])
    by_id = {task["id"]: task for task in tasks}
    if type(scope) is not str or scope not in ("all", "single", "from"):
        raise ManualQueueError("无效的手动执行范围。")
    if scope == "all":
        if anchor is not None:
            raise ManualQueueError("整队运行不能指定起始任务。")
        start, changes = 0, ["本次范围：整队。"]
    else:
        if type(anchor) is not str or anchor not in by_id:
            raise ManualQueueError("指定的起始任务不存在，请重新选择。")
        start = list(by_id).index(anchor)
        changes = [f"本次范围：仅第 {start + 1} 项。" if scope == "single" else f"本次范围：从第 {start + 1} 项开始。"]
    edits = _validated_edits(overrides, by_id)
    first_selected = None
    for index, task in enumerate(tasks):
        if index < start or (scope == "single" and index != start):
            task["enabled"] = False
            continue
        edit = edits.get(task["id"], {})
        previous = task.get("enabled", True)
        task["enabled"] = scope == "single" or edit.get("enabled", previous)
        notes = []
        if task["enabled"] != previous:
            notes.append("临时加入" if task["enabled"] else "临时跳过")
        if scope == "single" and edit.get("enabled") is False:
            notes.append("单项运行忽略临时跳过")
        if task["enabled"]:
            if first_selected is None:
                first_selected = task
            _parameters(task, edit, notes)
        if notes:
            changes.append(f"第 {index + 1} 项：{'，'.join(notes)}。")
    if first_selected is None:
        raise ManualQueueError("本次范围内没有启用的任务。")
    _check_switch(tasks, first_selected)
    return result, changes
