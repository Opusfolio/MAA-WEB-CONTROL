"""Candidate resolution after applying the game-day plan, before any device work."""
from __future__ import annotations

import re
from collections.abc import Callable, Collection


UNLIMITED_TASK_TIMES = 99999
FOLLOW_REGULAR = "@regular"  # A whole weekday value, never a stage inside a list.

# Profiles already use bare CE/LS/etc. as aliases for the numbered stages.
# Only an explicit -AUTO choice compiles to the native unnumbered stage.
SUPPLIES = {"CE-6": "CE", "LS-6": "LS", "CA-5": "CA", "AP-5": "AP", "SK-5": "SK"}
SUPPLY_CALENDAR = {prefix: numbered for numbered, prefix in SUPPLIES.items()}
AUTO_SUPPLIES = {f"{prefix}-AUTO": prefix for prefix in SUPPLY_CALENDAR}
SUPPLY_LEVELS = {prefix: tuple(f"{prefix}-{n}" for n in range(int(top[-1]), 0, -1))
                 for prefix, top in SUPPLY_CALENDAR.items()}
LOWER_SUPPLIES = {stage: prefix for prefix, levels in SUPPLY_LEVELS.items() for stage in levels[1:]}
ORDINARY_STAGE = re.compile(r"([A-Z]{2})-([1-9][0-9]?)")


def calendar_key(stage: str, known: Collection[str]) -> str | None:
    """None means no valid calendar entry for a numbered event or supply stage."""
    if stage in LOWER_SUPPLIES:
        return SUPPLY_CALENDAR[LOWER_SUPPLIES[stage]]
    if stage in SUPPLY_CALENDAR:
        return SUPPLY_CALENDAR[stage]
    if re.fullmatch(r"[A-Z]{2}-[0-9]+", stage) and stage != "OF-1":
        if stage not in SUPPLIES and (stage[:2] in SUPPLY_CALENDAR or stage not in known):
            return None
    return stage


def supply_label(stage: str) -> str:
    return f"{stage}（最高可代理关）" if stage in SUPPLY_CALENDAR else stage


def fight_for_day(params: dict, weekday: int) -> dict | None:
    """Resolve the same weekday for real fights and out-of-scope credit guards."""
    if not params.get("weekly_schedule"):
        return params.copy()
    plan = params.get("weekly_plan", {})
    if not isinstance(plan, dict) or any(day not in set("0123456") for day in plan):
        raise ValueError("作战周计划只接受 0–6 的星期键。")
    if any(row != FOLLOW_REGULAR and (not isinstance(row, list) or any(not isinstance(stage, str) for stage in row))
           for row in plan.values()):
        raise ValueError("周计划须为每日关卡列表或跟随常规候选。")
    stages = plan.get(str(weekday), [])
    if stages == FOLLOW_REGULAR:
        # Use the ordinary plan unchanged, including an explicitly empty plan
        # and the switch that limits candidate selection to its first entry.
        return dict(params, weekly_schedule=False)
    return dict(params, stage_plan=stages, stage=stages[0]) if stages else None


def select_stage(params: dict, availability: dict[str, bool], normalize: Callable[[str], str],
                 report: Callable[[str], None] | None = None) -> bool:
    # Missing stage: old profiles mean current/last. Empty list: explicitly
    # skip. Malformed data must never become an implicit current-stage run.
    plan = params.get("stage_plan", [params.get("stage", "")])
    if not isinstance(plan, list):
        raise ValueError("候选关卡须为关卡列表。")
    if params.get("use_alternate_stage") is False and not params.get("weekly_schedule"):
        plan = plan[:1]
    candidates = []
    for value in plan:
        if (not isinstance(value, str) or value.strip() == FOLLOW_REGULAR or (value and not value.strip())
                or re.search(r"[,;，；\x00-\x1f\x7f-\x9f\u2028\u2029]", value)):
            raise ValueError("每个候选只填一个关卡，不能仅填空格或分隔符；要使用当前关卡请选择「当前/上次」。")
        stage = normalize(value.strip())
        if stage.lower().startswith("ssreopen"):
            if not re.fullmatch(r"SSReopen-[A-Za-z]{2}", stage):
                raise ValueError("复刻连战关卡应为 SSReopen-XX，末尾为两个活动字母。")
            stage = "SSReopen-" + stage[-2:].upper()
        candidates.append(stage)
    if "stage_plan" in params:
        params["stage_plan"] = candidates
    for index, stage in enumerate(candidates):
        key = calendar_key(stage, availability)
        if key is None or not availability.get(key, True):
            continue
        params["stage"] = stage
        if index and report:
            report(f"关卡 {'、'.join(candidates[:index])} 未开放，改用 {stage or '当前/上次'}。")
        return True
    if report:
        report(f"没有开放的候选关卡（{'、'.join(candidates) or '空计划'}），跳过本项作战。")
    return False


def fight_limit(params: dict, unlimited: int) -> int | None:
    if "has_times_limited" not in params and "times" not in params:
        return None
    enabled = params.get("has_times_limited", True)
    if enabled is False:
        return unlimited
    count = params.get("times")
    if isinstance(count, str) and re.fullmatch(r"[0-9]{1,10}", count.strip()):
        count = int(count)
    if enabled is not True or type(count) is not int or not 0 <= count <= 2_147_483_647:
        raise ValueError("指定作战次数须为有效整数，不能把无效输入改成不限次数。")
    return count
