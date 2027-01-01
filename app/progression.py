"""Validate and compile ordered OperProgress plans without modifying saved profiles."""

from collections.abc import Iterable
from typing import Any


_ROLES = frozenset({"Pioneer", "Warrior", "Tank", "Sniper", "Caster", "Medic", "Support", "Special"})
_FIELDS = frozenset({"name", "role", "elite", "skill_level", "skill_mastery"})


def _target(value: Any, low: int, high: int, label: str) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{label} 必须是 {low}–{high} 的整数。")
    return value


def _plan(row: Any, index: int, catalog: dict[str, set[str]]) -> dict[str, Any]:
    label = f"培养计划第 {index} 行"
    if not isinstance(row, dict) or row.keys() - _FIELDS:
        raise ValueError(f"{label}格式错误或含不支持的字段。")
    name = row.get("name")
    if not isinstance(name, str) or not name.strip() or any(ord(c) < 32 for c in name):
        raise ValueError(f"{label}请填写有效的干员名。")
    name = name.strip()
    result: dict[str, Any] = {"name": name}
    # An empty string was the old selector's automatic-role sentinel.
    role = row.get("role", "")
    if not isinstance(role, str) or (role and role not in _ROLES):
        raise ValueError(f"{label}职业无效。")
    if role:
        result["role"] = role
    if catalog:
        roles = catalog.get(name, set())
        if not roles or (role and role not in roles):
            raise ValueError(f"{label}干员名或职业与当前客户端资源不匹配。")
        if not role and len(roles) > 1:
            raise ValueError(f"{label}存在同名干员，请指定职业。")

    if "elite" in row:
        result["elite"] = _target(row["elite"], 1, 2, f"{label}精英化")
    if "skill_level" in row:
        result["skill_level"] = _target(row["skill_level"], 2, 7, f"{label}技能等级")
    if "skill_mastery" in row:
        levels = row["skill_mastery"]
        if not isinstance(levels, list) or len(levels) != 3:
            raise ValueError(f"{label}技能专精目标必须包含三个技能的等级。")
        levels = [_target(n, 0, 3, f"{label}技能 {i} 专精") for i, n in enumerate(levels, 1)]
        # Old web forms always wrote three zeroes. WPF omits all-zero mastery.
        if any(levels):
            result["skill_mastery"] = levels
    if not result.keys() & {"elite", "skill_level", "skill_mastery"}:
        raise ValueError(f"{label}请至少指定一个培养目标，专精全零表示不指定。")
    return result


def compile_progression(
    params: dict[str, Any], operators: Iterable[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """Compile a Core payload. A missing/empty resource catalog leaves lookup to Core."""
    if not isinstance(params, dict) or params.keys() - {"plans", "enable", "remove_finished"}:
        raise ValueError("干员培养参数格式错误或含不支持的字段。")
    if type(params.get("remove_finished", False)) is not bool:
        raise ValueError("干员培养自动清理选项必须是布尔值。")
    enable = params.get("enable", True)
    if type(enable) is not bool:
        raise ValueError("干员培养 enable 必须是布尔值。")
    rows = params.get("plans")
    if not isinstance(rows, list) or not rows:
        raise ValueError("干员培养 plans 必须是非空列表，请添加培养计划。")
    catalog: dict[str, set[str]] = {}
    skill_counts: dict[tuple[str, str], int | None] = {}
    has_virtual = False
    for operator in operators or ():
        if operator.get("is_virtual") is True:
            has_virtual = True
            continue
        name, role = operator.get("name"), operator.get("role")
        if isinstance(name, str) and name and isinstance(role, str) and role in _ROLES:
            catalog.setdefault(name, set()).add(role)
            count = operator.get("skill_count")
            key = (name, role)
            # Duplicate or legacy records cannot establish a slot limit.
            skill_counts[key] = count if key not in skill_counts and type(count) is int and 0 <= count <= 3 else None

    if has_virtual and not catalog:
        raise ValueError("当前干员目录只有临时干员，请检查客户端资源。")
    plans = []
    seen: dict[str, set[str]] = {}
    for index, row in enumerate(rows, 1):
        item = _plan(row, index, catalog)
        roles = seen.setdefault(item["name"], set())
        role = item.get("role", "")
        if "skill_mastery" in item and catalog:
            resolved = role or next(iter(catalog[item["name"]]))  # _plan rejects ambiguous roles
            count = skill_counts[item["name"], resolved]
            if count is not None and any(item["skill_mastery"][count:]):
                raise ValueError(f"培养计划第 {index} 行指定了不存在的技能，当前形态有 {count} 个技能。")
        if roles and (not role or "" in roles or role in roles):
            raise ValueError(f"培养计划第 {index} 行干员重复，请合并目标或区分同名干员的职业。")
        roles.add(role)
        plans.append(item)
    return {"plans": plans, "enable": enable}


def prune_growth_tasks(tasks: list[dict], receipts: dict[str, dict]) -> tuple[int, int]:
    """Edit only a private copy of the exact stored revision, preserving raw legacy fields."""
    removed = disabled = 0
    ids = [task.get("id") for task in tasks]
    for task in tasks:
        key, params = task.get("id"), task.get("params", {})
        if (task.get("type") != "OperProgress" or task.get("enabled", True) is not True
                or not key or key not in receipts or ids.count(key) != 1
                or params.get("remove_finished") is not True or params.get("enable", True) is not True):
            continue
        receipt = receipts[key]
        if compile_progression(params)["plans"] != receipt["plans"]:
            continue
        cleared = set(receipt["cleared"])
        if not cleared:
            continue
        remaining = []
        for index, plan in enumerate(params["plans"]):
            for field in ("elite", "skill_level"):
                if (index, field) in cleared:
                    del plan[field]
                    removed += 1
            levels = plan.get("skill_mastery", [])
            for slot, value in enumerate(levels):
                if value and (index, str(slot)) in cleared:
                    levels[slot] = 0
                    removed += 1
            if "elite" in plan or "skill_level" in plan or any(levels):
                remaining.append(plan)
        params["plans"] = remaining
        if remaining:
            compile_progression(params)
        else:
            task["enabled"] = False
            disabled += 1
    return removed, disabled


_DETAILS = ("Completed", "AlreadySatisfied", "ResourceInsufficient", "OperatorNotFound", "PrerequisiteNotMet",
            "ChipNotCraftable", "FormulaLocked", "Unsupported", "RecognitionFailed", "TrainingRoomBusy",
            "PrerequisiteTraining", "Interrupt")


def progress_action(detail: dict, plans: list[dict]) -> dict | None:
    """Keep only bounded evidence matching an actual target, not free-form callback data."""
    name, role, result = (detail.get(key) for key in ("name", "role", "result"))
    if not isinstance(role, str) or role not in _ROLES or result not in ("Success", "Failed", "Skipped"):
        return None
    plan = next((p for p in plans if p.get("name") == name and p.get("role", role) == role), None)
    if not plan:
        return None
    reason = detail.get("result_detail")
    action = dict(name=name, role=role, result=result, result_detail=reason if reason in _DETAILS else None)
    if result != "Success":
        return action
    if reason is not None and reason not in ("AlreadySatisfied", "Completed", "PrerequisiteTraining"):
        return None
    levels = detail.get("skill_mastery")
    if reason == "PrerequisiteTraining" or (reason and "skill_mastery" in detail):
        # v6.23.5 reports one skill at a time. Completed starts training at
        # the target level. Only AlreadySatisfied reads a level already held.
        goals = plan.get("skill_mastery")
        if ("elite" in detail or "skill_level" in detail or not isinstance(goals, list) or len(goals) != 3
                or not isinstance(levels, list) or len(levels) != 3
                or not all(type(n) is int and 0 <= n <= 3 for n in levels) or sum(n > 0 for n in levels) != 1):
            return None
        slot = next(i for i, n in enumerate(levels) if n)
        reported, goal = levels[slot], goals[slot]
        if type(goal) is not int or not 1 <= goal <= 3:
            return None
        if reason == "AlreadySatisfied" and reported >= goal:
            action["skill_mastery"] = levels.copy()
        elif ((reason == "Completed" and reported == goal)
              or (reason == "PrerequisiteTraining" and reported < goal)):
            action["training_mastery"] = levels.copy()
        else:
            return None
        return action
    for key, minimum in (("elite", 1), ("skill_level", 2)):
        value = detail.get(key)
        if type(value) is int and minimum <= value <= plan.get(key, 0):
            action[key] = value
    # Keep the historical aggregate for older callbacks without a reason.
    if (isinstance(levels, list) and len(levels) == 3 and any(levels)
            and all(type(n) is int and 0 <= n <= goal
                    for n, goal in zip(levels, plan.get("skill_mastery", [0, 0, 0])))):
        action["skill_mastery"] = levels.copy()
    return action if action.keys() & {"elite", "skill_level", "skill_mastery"} else None
