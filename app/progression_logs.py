"""Format OperProgress callbacks for the live log, independently of saved plan evidence."""

from typing import Any

from .logs import MaaLogService


_ROLES = {"Pioneer": "先锋", "Warrior": "近卫", "Tank": "重装", "Sniper": "狙击",
          "Caster": "术师", "Medic": "医疗", "Support": "辅助", "Special": "特种"}
_FAILURES = {"ResourceInsufficient": "材料不足", "OperatorNotFound": "未找到干员",
             "PrerequisiteNotMet": "前置条件未满足", "ChipNotCraftable": "无法制造芯片",
             "FormulaLocked": "配方未解锁", "Unsupported": "暂不支持", "RecognitionFailed": "识别失败",
             "Interrupt": "执行中断"}


def _summary(data: dict[str, Any]) -> tuple[str, str]:
    # Core increments these once per action. Its finished array is grouped by
    # operator and can include training just started, so do not count its rows.
    counts = [data.get(key) for key in ("success", "failed", "skipped")]
    if not all(type(n) is int and 0 <= n <= 2_147_483_647 for n in counts):
        return "干员培养汇总数据不完整，请核对执行记录", "WarningLogBrush"
    success, failed, skipped = counts
    return (f"干员培养操作汇总 · 成功 {success} · 失败 {failed} · 跳过 {skipped}",
            "WarningLogBrush" if failed else "InfoLogBrush")


def _detail(data: dict[str, Any]) -> tuple[str, str]:
    name, role = data.get("name"), data.get("role")
    if not isinstance(name, str) or not name.strip() or len(name) > 64 or not name.isprintable():
        name = "未知干员"
    job = _ROLES.get(role) if isinstance(role, str) else None
    label = f"干员培养 · {name.strip()}" + (f"（{job}）" if job else "") + " · "
    result, reason = data.get("result"), data.get("result_detail")
    if result == "Failed":
        hint = _FAILURES.get(reason) if isinstance(reason, str) else None
        return label + "失败" + (" · " + hint if hint else ""), "ErrorLogBrush"
    if result == "Skipped":
        return label + ("跳过 · 训练室被占用" if reason == "TrainingRoomBusy" else "跳过"), "InfoLogBrush"
    unknown = label + "结果待核对", "WarningLogBrush"
    if result != "Success" or reason not in (None, "AlreadySatisfied", "Completed", "PrerequisiteTraining"):
        return unknown
    if sum(key in data for key in ("elite", "skill_level", "skill_mastery")) != 1:
        return unknown
    elite, level, mastery = (data.get(key) for key in ("elite", "skill_level", "skill_mastery"))
    status = "已满足" if reason == "AlreadySatisfied" else "操作成功"
    if isinstance(mastery, list) and len(mastery) == 3 and any(mastery) and all(
            type(n) is int and 0 <= n <= 3 for n in mastery):
        target = "、".join(f"技能 {i} 专精 {n}" for i, n in enumerate(mastery, 1) if n)
        if reason == "PrerequisiteTraining":
            status = "已启动前置专精，目标尚未达成"
        elif reason == "Completed":
            status = "已启动训练，结束后请复核"
        elif reason is None:
            status = "操作成功，训练状态待核对"
    elif reason == "PrerequisiteTraining":
        return unknown
    elif type(elite) is int and 1 <= elite <= 2:
        target = f"精英化 {elite}"
    elif type(level) is int and 2 <= level <= 7:
        target = f"技能等级 {level}"
    else:
        return unknown
    return label + target + " · " + status, "InfoLogBrush"


def append_progression_log(logs: MaaLogService, what: str, data: dict[str, Any]) -> None:
    text, color = _summary(data) if what == "OperProgressSummary" else _detail(data)
    logs.append(text, color_key=color, raw={"message": 20003, "what": what})
