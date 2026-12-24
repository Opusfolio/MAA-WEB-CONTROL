"""Public projection of a compiled queue. Never invoke the runner or an adapter here."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .fight_stages import fight_limit
from .fight_targets import StockGoal
from .infrast_policy import INFRAST_FACILITY_VALUES
from .inventory import CORE_UNLIMITED_TIMES
from .queue_rules import (
    UNLIMITED_TASK_TIMES, checked_count, game_day, inventory_allowance, mall_params, selected_plan, userdata_due,
)
from .resource_paths import normalize_client_type
from .run_safety import check_scheduled_profile, risk_reasons
from .startup_policy import allow_post_action, switching

if TYPE_CHECKING:
    from .models import AppendCall, PostAction, Profile


POST_ACTIONS = {
    "none": "无", "exit_game": "请求停止核心（不保证退出游戏）",
    "exit_emulator": "请求停止核心（不保证关闭模拟器）", "exit_maa": "退出 MAA（当前未执行）",
    "shutdown": "宿主机关机", "sleep": "宿主机睡眠", "hibernate": "宿主机休眠",
    "run_command": "运行宿主机命令",
}


def require_unattended_queue(profile: Profile, preview: dict[str, Any]) -> None:
    """Before any scheduled host command, not instead of final run validation."""
    check_scheduled_profile(profile)
    if preview.get("blocker"):
        raise ValueError(preview["blocker"])
    if preview["risks"]:
        raise ValueError("队列包含需手动确认的操作，已阻止定时派发。")
    if not any(row["status"] in ("ready", "conditional") for row in preview["rows"]):
        raise ValueError("本次没有可执行的定时任务。")


def _fight(p: dict, budget: dict, warnings: list[str]) -> str:
    for key, label in (("medicine", "药剂数量"), ("stone", "源石数量")):
        budget[key] += checked_count(p.get(key, 0), label)
    budget["expiring"] |= p.get("medicine_expire_days", 0) > 0
    stage = p.get("stage") or "当前/上次"
    times = checked_count(p.get("times", CORE_UNLIMITED_TIMES), "作战次数")
    if stage.startswith("SSReopen-"):
        limit = "复刻连续代理，不受普通次数限制"
        budget["unlimited"] = budget["unknown"] = True
    elif times in (CORE_UNLIMITED_TIMES, UNLIMITED_TASK_TIMES):
        limit = "未限制次数"
        budget["unlimited"] = True
    else:
        limit = f"指定 {times} 次"
    series = p.get("series", 0)
    parts = [stage, limit, {0: "自动倍率", -1: "不切换倍率"}.get(series, f"{series} 倍代理")]
    if p.get("drops"):
        parts.append("掉落目标 " + "、".join(f"{key} × {n}" for key, n in p["drops"].items()))
        if len(p["drops"]) > 1:
            parts.append("任一达标即停止")
    if 1 < series <= 10 and 0 < times < UNLIMITED_TASK_TIMES and not stage.startswith("SSReopen-"):
        full, rest = divmod(times, series)
        parts.append(f"{full} 整轮，余 {rest} 次")
        if rest:
            warnings.append(f"{stage}：指定 {times} 次、固定 {series} 倍，余 {rest} 次不足一轮，"
                            + ("可能提前停止。" if full else "可能无法开始作战。"))
    plan = p.get("stage_plan")
    if isinstance(plan, list) and len(plan) > 1:
        parts.append("候选顺序：" + " → ".join(s or "当前/上次" for s in plan))
        if p.get("stage") in plan:
            parts.append(f"选中第 {plan.index(p['stage']) + 1} 项；进图失败不自动换关")
    if p.get("use_remaining_sanity_stage"):
        parts.append("剩余理智：" + (p.get("remaining_sanity_stage") or "当前/上次"))
        budget["unknown"] = True
    return " · ".join(parts)


def _inventory(p: dict, budget: dict) -> str:
    for key in ("medicine", "stone"):
        budget[key] += inventory_allowance(p, key)
    budget["expiring"] |= bool(p["use_expiring_medicine"])
    unlimited = p["max_times"] == CORE_UNLIMITED_TIMES
    budget["unlimited"] |= unlimited
    budget["unknown"] = True
    parts = [f"{len(p['targets'])} 个目标", "先识别仓库" if p["update_depot"] else "需要可信库存",
             "各项不限次" if unlimited else f"每项至多 {p['max_times']} 次"]
    if p["only_first"]:
        parts.append("只打首个可执行目标，药、石分别取最大值")
    parts.append("运行时按开放关卡、实际库存与回执计算缺口")
    return " · ".join(parts)


def _mall(p: dict, daily: dict, budget: dict, warnings: list[str]) -> str:
    actual = mall_params(p, daily)
    parts = []
    for flag, label in (("visit_friends", "访问好友"), ("credit_fight", "信用作战 OF-1"), ("shopping", "信用购物")):
        if actual.get(flag):
            parts.append(label)
        elif p.get(flag):
            parts.append(f"{label}今日已完成")
    if actual.get("shopping"):
        budget["shopping"] = True
        if actual.get("only_buy_discount"):
            parts.append("只买折扣")
        if actual.get("reserve_max_credit"):
            parts.append("保留信用")
        if set(p.get("buy_first", [])) & set(p.get("blacklist", [])):
            warnings.append("信用购物的优先购买与黑名单存在相同商品，请复核。")
        if actual.get("force_shopping_if_credit_full"):
            warnings.append("信用溢出时允许突破黑名单。")
    return " · ".join(parts) or "未开启访问、购物或信用作战"


def _describe(call: AppendCall, state: dict, day: str, root: Path, now: datetime,
              budget: dict, warnings: list[str]) -> tuple[str, str]:
    p, kind = call.params, call.type
    if p.get("enable") is False:
        return "skipped", "核心任务开关已关闭"
    if kind == "Fight":
        return "ready", _fight(p, budget, warnings)
    if kind == "DepotMaintain":
        return "conditional", _inventory(p, budget)
    if kind == "Mall":
        detail = _mall(p, state.get("daily", {}).get(day, {}), budget, warnings)
        if p.get("visit_friends_once") or p.get("credit_fight_once"):
            return "conditional", detail + "；派发前复核当日回执"
        return "ready", detail
    if kind == "Recruit":
        count = checked_count(p.get("times", 0), "公招次数")
        budget["recruit"] += count
        def levels(key: str) -> str:
            return "/".join(str(n) for n in sorted(p.get(key, []))) or "无"

        detail = f"公招 {count} 次 · 点选星级 {levels('select')} · 确认星级 {levels('confirm')}"
        if not count:
            warnings.append("公招 0 次仍可能领取已完成的招募。仅识别请使用公招识别工具。")
        if p.get("refresh"):
            detail += " · 刷新三星" + ("（无许可也尝试）" if p.get("force_refresh") else "")
        if p.get("level3_recruitment_permit_reserve"):
            detail += f" · 三星保留 {p['level3_recruitment_permit_reserve']} 张许可"
        if p.get("preserve_tags"):
            detail += f" · 保留标签 {len(p['preserve_tags'])} 个"
        if p.get("first_tags"):
            detail += f" · 三星首选词 {len(p['first_tags'])} 个"
            warnings.append("命中首选词时即使不勾选点选三星也可能选词；重叠片段可能重复点击。")
        if p.get("extra_tags_mode"):
            warnings.append("公招额外选择的标签可能冲突，请检查多选策略。")
        if 5 in p.get("confirm", []):
            warnings.append("公招允许自动确认五星，若要手动选择请先取消。")
        if p.get("expedite"):
            budget["expedited"] = True
            detail += " · 自动加急（无用券上限）"
        return "ready", detail
    if kind == "Infrast":
        names = {code: label for label, code in INFRAST_FACILITY_VALUES.items()}
        rooms = " → ".join(names.get(code, "未知") for code in p.get("facility", []))
        parts = ["设施：" + rooms] if rooms else []
        if type(p.get("threshold")) in (float, int) and 0 <= p["threshold"] <= 1:
            parts.append(f"心情阈值 {p['threshold'] * 100:g}%")
        if p.get("replenish") and "Mfg" in p.get("facility", []):
            warnings.append("开启源石碎片自动补货，可能消耗生产材料。")
        if p.get("continue_training") and "Training" in p.get("facility", []):
            warnings.append("训练完成后可能继续专精并消耗材料。")
        if p.get("mode") == 10000:
            plan = selected_plan(call, state, root, now)
            mode = {"period": "主机时段", "rotate": "成功后轮换"}.get(p.get("plan_mode"), "固定")
            parts.insert(0, f"{mode} · 当前匹配第 {plan.index + 1} 班（共 {plan.count} 班）")
            if plan.next_index is not None:
                parts.append(f"成功后下次第 {plan.next_index + 1} 班")
            if plan.legacy:
                warnings.append("基建沿用旧文件名轮换进度，首次成功前请核实排班未被替换。")
            if plan.incomplete_day:
                warnings.append("基建当前时段可用，但其他时间有空档或重叠，请在排班预览中核对定时时刻。")
            if plan.drones:
                parts.append("班内开启无人机")
            if plan.recovery:
                parts.append("班内开启菲亚梅塔")
            return "conditional", " · ".join(parts) + "；派发前复核，排班或班次变化则中止"
        parts.insert(0, "核心队列轮换" if p.get("mode") == 20000 else "常规换班")
        if p.get("drones", "_NotUse") != "_NotUse":
            parts.append("允许使用无人机")
        if p.get("fiammetta_recovery_enabled"):
            parts.append("菲亚梅塔恢复心情")
        return "ready", " · ".join(parts)
    if kind == "StartUp":
        parts = ["启动唤醒"]
        if p.get("account_name"):
            parts.append("指定账号，须本次唤醒链成功才继续，未验证登录状态")
        if p.get("auto_update_game") is True:
            parts.append("允许游戏内资源下载")
        if p.get("startup_retry_command_a") or p.get("startup_retry_command_b"):
            parts.append("重试时可能执行宿主机命令")
        return "ready", " · ".join(parts)
    if kind in {"Custom", "Copilot", "SSSCopilot", "Roguelike", "Reclamation"}:
        budget["unknown"] = True
        return "conditional", "消耗由任务脚本或局内情况决定，未计入固定预算"
    return "ready", {"Depot": "识别仓库", "OperBox": "识别干员", "CloseDown": "关闭游戏",
                     "Award": "领取所选奖励"}.get(kind, "按所选参数执行")


def queue_preview(profile: Profile, calls: list[AppendCall], *, state: dict, source_dir: Path,
                  now: datetime, messages: list[str], post_action: PostAction,
                  stock_goals: dict[str, StockGoal] | None = None) -> dict[str, Any]:
    client = normalize_client_type(profile.adb.client_type)
    day = game_day(client, now).isoformat()
    warnings = list(messages)
    risks = risk_reasons(calls)
    try:
        check_scheduled_profile(profile)
    except ValueError as exc:
        warnings.append(str(exc))
    if risks:
        warnings.append("高风险操作只能手动确认，不能通过定时或远程直接执行。")
    budget = dict(medicine=0, stone=0, expiring=False, recruit=0, expedited=False,
                  shopping=False, unlimited=False, unknown=False)
    by_id = {call.task_id: call for call in calls}
    rows = []
    for task in profile.tasks:
        if not task.enabled:
            continue
        ids = [task.id]
        why = {"Fight": "今日周计划为空或无开放候选关卡", "Infrast": "今日不在换班计划内"}.get(task.type, "没有展开步骤")
        if task.type == "UserDataUpdate":
            ids = [task.id + ":depot", task.id + ":operbox"]
            last = state.get("userdata", {}).get(task.id)
            if not userdata_due(last, day, task.params.get("trigger_interval", "EveryTime")):
                ids = []
            why = "本周期已更新或未勾选识别项"
        matching = [by_id[key] for key in ids if key in by_id]
        goal = (stock_goals or {}).get(task.id) if task.type == "Fight" else None
        if not matching:
            if goal:
                why = goal.describe()
            elif task.type == "Fight" and task.params.get("times") in (0, "0") and fight_limit(task.params, UNLIMITED_TASK_TIMES) == 0:
                why = "指定作战次数为 0"
            rows.append(dict(id=task.id, name=task.name or task.type, type=task.type, status="skipped", detail=why))
        for call in matching:
            status, detail = _describe(call, state, day, source_dir, now, budget, warnings)
            if goal:
                status, detail = "conditional", f"{detail} · {goal.describe()}"
                warnings.append("目标库存按保存的识别记录估算，可能过时。派发前仅扣减已确认的新增掉落；重新识别、记录失效或前序作战缺掉落凭据时跳过。")
            rows.append(dict(id=call.task_id, name=task.name or task.type, type=call.type, status=status, detail=detail))
    if not any(row["status"] != "skipped" for row in rows):
        warnings.append("当前没有可执行的任务，请检查启用项、周计划与更新间隔。")
    if budget["expiring"]:
        warnings.append("临期药按期限使用，不受普通药剂数量限制。")
    if budget["shopping"]:
        warnings.append("信用点实际支出取决于商店、折扣和余额，无法离线计算金额。")
    action = post_action.type
    if switching(calls):
        warnings.append("只检查本次换号唤醒链的回执，不验证游戏内实际账号。请确认登录名片段唯一。")
        if (not any(row["type"] != "StartUp" and row["status"] != "skipped" for row in rows)
                or not allow_post_action(calls, "Completed", stopped=False, errors=False)):
            action = "none"
            warnings.append("仅换号唤醒，不执行全局后置动作。")
        elif action != "none":
            warnings.append("换号队列仅在后续任务也顺利完成时执行后置动作。")
    elif action != "none" and any(c.type == "Infrast" and c.params.get("mode") == 10000
                                  and c.params.get("enable") is not False for c in calls):
        warnings.append("含自定义排班，只有整轮顺利完成才执行全局后置动作。")
    elif action != "none":
        warnings.append("已设置全局后置动作，停止或失败后也可能触发，请在启动前核对。")
    return dict(client_type=client, game_day=day, rows=rows, warnings=list(dict.fromkeys(warnings)),
                risks=risks, budget=budget, post_action=POST_ACTIONS[action])
