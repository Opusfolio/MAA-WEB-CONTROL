"""Prepare an ephemeral profile for both manual preview and submission.

No I/O, mapping, dispatch, or persistence. Keep disabled rows: the execution
ledger takes its identity from the first configured StartUp, even when skipped.
"""
from __future__ import annotations

import json

from .award_policy import MONTHLY_EXCHANGES
from .fight_stages import FOLLOW_REGULAR
from .fight_targets import valid_targets
from .roguelike_policy import investment_limit
from .schedule_snapshots import snapshot_identity_changed, validate_candidate
from .startup_policy import validate_switch


class ManualQueueError(ValueError):
    """A fixed, public explanation of a manual selection error."""

    position: int | None = None


class ManualSourceChanged(ManualQueueError):
    """The manual copy no longer identifies the saved profile's target."""


_SKIPS = {
    "Mall": {"skip_shopping": ("自动购物", ("shopping",)), "skip_credit_fight": ("信用作战", ("credit_fight",)),
             "skip_visits": ("访问好友", ("visit_friends",))},
    "Award": {"skip_free_gacha": ("免费单抽", ("recruit", "free_gacha")), "skip_mail": ("全部邮件", ("mail",)),
              "skip_monthly_exchanges": ("月度兑换", tuple(MONTHLY_EXCHANGES))},
    "Roguelike": {"skip_investment": ("源石锭投资", ("investment_enabled",))},
}
_FIELDS = {
    **{kind: set(options) for kind, options in _SKIPS.items()},
    "Fight": {"times", "series", "medicine", "stone", "expire_days", "natural", "drop_targets", "target_stock"},
    "DepotMaintain": {"natural"},
    "Recruit": {"expedite_times"},
    "Roguelike": {"starts_count", "investments_count", *_SKIPS["Roguelike"]},
}
_LIMITS = {
    "times": (1, 9999, "作战次数"), "series": (0, 10, "代理倍率"),
    "medicine": (0, 999, "理智药数量"), "stone": (0, 999, "源石数量"),
    "expire_days": (0, 999, "临期药天数"), "expedite_times": (0, 999, "加急次数"),
    "starts_count": (1, 9999, "探索次数"), "investments_count": (1, 9999, "源石锭投资次数"),
}


def _check_edit(edit: dict, kind: str, *, duplicate: bool) -> None:
    if duplicate:
        raise ManualQueueError("同一任务不能重复提交本次调整。")
    if edit.keys() - {"id", "enabled"} - _FIELDS.get(kind, set()):
        raise ManualQueueError("任务含有不支持的本次调整字段。")
    for flag in _SKIPS.get(kind, {}):
        if flag in edit and edit[flag] is not True:
            raise ManualQueueError("分项只能临时跳过，未勾选请沿用配置。")
    for flag in ("enabled", "natural"):
        if flag in edit and type(edit[flag]) is not bool:
            raise ManualQueueError("临时勾选和仅用自然理智必须为布尔值。")
    for field, (low, high, label) in _LIMITS.items():
        if field in edit and (type(edit[field]) is not int or not low <= edit[field] <= high):
            raise ManualQueueError(f"{label}须为 {low}–{high} 的整数。")
    if edit.get("natural") and {"medicine", "stone", "expire_days"}.intersection(edit):
        raise ManualQueueError("仅用自然理智不能同时设置理智药、临期药或源石。")
    if edit.get("skip_investment") and "investments_count" in edit:
        raise ManualQueueError("跳过投资时不能同时设置投资次数。")
    if "drop_targets" in edit and "target_stock" in edit:
        raise ManualQueueError("本次掉落与目标库存不能同时设置。")
    for field in ("drop_targets", "target_stock"):
        if field in edit and not valid_targets(edit[field], stock=field == "target_stock"):
            raise ManualQueueError("请填写有效材料 ID 和 1–999999 的整数数量；目标库存仅限一种材料。")


def _validated_edits(overrides: list[dict], tasks: dict[str, dict]) -> dict[str, dict]:
    if type(overrides) is not list:
        raise ManualQueueError("本次调整须为列表。")
    edits = {}
    for edit in overrides:
        if type(edit) is not dict or type(edit.get("id")) is not str or edit["id"] not in tasks:
            raise ManualQueueError("本次调整的任务编号缺失或不存在。")
        key = edit["id"]
        try:
            _check_edit(edit, tasks[key]["type"], duplicate=key in edits)
        except ManualQueueError as exc:
            exc.position = list(tasks).index(key) + 1
            raise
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


def _has_reopen(params: dict) -> bool:
    # Selection by date and availability happens later in the mapper. Never
    # imply that the ordinary count limits a possible SSReopen chain.
    week = params.get("weekly_plan")
    rows = list(week.values()) if isinstance(week, dict) and params.get("weekly_schedule") else []
    stages = [s for row in rows if isinstance(row, list) for s in row]
    if not params.get("weekly_schedule") or FOLLOW_REGULAR in rows:
        plan = params.get("stage_plan")
        regular = [s for s in plan if s is not None] if isinstance(plan, list) else [params.get("stage")]
        stages.extend(regular[:1] if params.get("use_alternate_stage") is False else regular)
    if params.get("custom_annihilation"):
        stages.append(params.get("annihilation_stage"))
    return any(isinstance(s, str) and s.strip().lower().startswith("ssreopen") for s in stages)


def _parameters(task: dict, edit: dict, notes: list[str]) -> None:
    params = task.get("params", {})
    if edit.keys() - {"id", "enabled"}:
        task["params"] = params
    for field, (label, keys) in _SKIPS.get(task["type"], {}).items():
        if edit.get(field):
            params.update(dict.fromkeys(keys, False))
            notes.append(f"本次跳过{label}")
    if "starts_count" in edit:
        params["starts_count"] = edit["starts_count"]
        notes.append(f"探索上限 {edit['starts_count']} 次")
    if edit.get("skip_investment") and params.get("blackflow_strategy") == "burn_with_investment":
        params["blackflow_strategy"] = "burn"
        notes.append("刷分路线改为不投资")
    if "investments_count" in edit:
        try:
            maximum = investment_limit(params)
        except ValueError as exc:
            raise ManualQueueError(str(exc)) from exc
        if params.get("investment_enabled") is not True or maximum and edit["investments_count"] > maximum:
            raise ManualQueueError("投资次数只能收紧已开启的源石锭投资上限。")
        params["investments_count"] = edit["investments_count"]
        notes.append(f"源石锭投资上限 {edit['investments_count']} 次")
    if "times" in edit:
        params.update(has_times_limited=True, times=edit["times"])
        notes.append(f"指定作战 {edit['times']} 次")
    if "series" in edit:
        params["series"] = edit["series"]
        notes.append(f"{edit['series']} 倍代理" if edit["series"] else "AUTO（自动倍率）")
    if "drop_targets" in edit or "target_stock" in edit:
        stock = "target_stock" in edit
        targets = edit["target_stock" if stock else "drop_targets"]
        times = params.get("times")
        if (params.get("has_times_limited", True) is not True or type(times) is not int
                or not 1 <= times <= 9999 or _has_reopen(params)):
            raise ManualQueueError("本次调整或清空材料须先限制次数为 1–9999，不适用于复刻连战。")
        for key in ("drop", "drop_count", "drop_quantity"):
            params.pop(key, None)
        # Never put a stock total in the native drops field. Use a minimum
        # stop value for mapper validation; bind_stock_goals sets the real gap.
        params.update(use_drops=bool(targets), drops=dict.fromkeys(targets, 1) if stock else dict(targets))
        notes.append("本次按目标库存补缺，替换原材料停止条件" if stock else
                     (f"本次替换掉落目标（{len(targets)} 项）" if targets else "本次清空材料停止条件，仅按次数限制"))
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
        notes.append("开启自动加急（不保证耗券上限）" if count else "关闭加急")
    if task["type"] == "Fight" and params.get("has_times_limited", True) is True:
        times, series = params.get("times"), params.get("series")
        if (type(times) is int and 0 < times < 99999 and type(series) is int and 1 < series <= 10
                and times % series and not _has_reopen(params)):
            notes.append(f"按普通连战计算为 {times // series} 整轮，余 {times % series} 次")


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
    if baseline.get("duration_limit") != source.get("duration_limit"):
        raise ManualSourceChanged("配置运行时限或到点动作已变化，请更新手动队列来源后重新校验。")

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
            try:
                _parameters(task, edit, notes)
            except ManualQueueError as exc:
                exc.position = index + 1
                raise
        if notes:
            changes.append(f"第 {index + 1} 项：{'，'.join(notes)}。")
    if first_selected is None:
        raise ManualQueueError("本次范围内没有启用的任务。")
    try:
        validate_switch(((t["enabled"], t is first_selected, t.get("params", {}))
                         for t in tasks if t["type"] == "StartUp"), result.get("adb", {}).get("client_type", "Official"))
    except ValueError as exc:
        raise ManualQueueError(str(exc)) from exc
    return result, changes
