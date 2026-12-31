"""Public projection of a compiled queue. Never invoke the runner or an adapter here."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .award_policy import AWARD_LABELS, MONTHLY_EXCHANGES
from .reporting import reporting_summary
from .fight_stages import SUPPLY_CALENDAR, fight_limit, supply_label
from .fight_targets import StockGoal
from .infrast_policy import INFRAST_FACILITY_VALUES
from .inventory import CORE_UNLIMITED_TIMES, inventory_medicine_days
from .mall_policy import daily_for, has_daily_limit
from .queue_rules import (
    UNLIMITED_TASK_TIMES, checked_count, empty_scan_reason, game_day, inventory_allowance,
    mall_params, scan_skip_reason, selected_plan, use_sync_for_period,
)
from .resource_paths import normalize_client_type
from .roguelike_policy import describe_roguelike
from .run_safety import check_scheduled_profile, risk_reasons
from .startup_policy import allow_post_action, switching

if TYPE_CHECKING:
    from .models import AppendCall, PostAction, Profile


POST_ACTIONS = {
    "none": "无", "exit_game": "退出游戏", "stop_redroid": "停止 redroid 容器",
    "run_command": "运行宿主机命令",
}


def roster_only(rows: list[dict]) -> bool:
    return any(r["type"] == "Yituliu" for r in rows) and all(
        r["type"] == "Yituliu" or (r["status"] == "skipped" and r["type"] in ("Depot", "OperBox", "UserDataUpdate"))
        for r in rows)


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
    stage = supply_label(p.get("stage") or "当前/上次")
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
    if p.get("DrGrandet") and p.get("stone", 0) > 0:
        parts.append("饿朗台模式（碎石前等待理智恢复）")
    if p.get("medicine_expire_days", 0) > 0:
        parts.append(f"临期药期限 {p['medicine_expire_days']} 天")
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
        parts.append("候选顺序：" + " → ".join(supply_label(s) or "当前/上次" for s in plan))
        if p.get("stage") in plan:
            parts.append(f"选中第 {plan.index(p['stage']) + 1} 项；进图失败不自动换关")
    if p.get("use_remaining_sanity_stage"):
        parts.append("剩余理智：" + supply_label(p.get("remaining_sanity_stage") or "当前/上次"))
        budget["unknown"] = True
    return " · ".join(parts)


def _inventory(p: dict, budget: dict) -> str:
    for key in ("medicine", "stone"):
        budget[key] += inventory_allowance(p, key)
    days = inventory_medicine_days(p, p.get("medicine_expire_days", 0))
    budget["expiring"] |= days > 0
    unlimited = p["max_times"] == CORE_UNLIMITED_TIMES
    budget["unlimited"] |= unlimited
    budget["unknown"] = True
    parts = [f"{len(p['targets'])} 个目标", "先识别仓库" if p["update_depot"] else "需要可信库存",
             "各项不限次" if unlimited else f"每项至多 {p['max_times']} 次"]
    automatic = sorted({row["stage"] for row in p["targets"] if row.get("stage") in SUPPLY_CALENDAR})
    if automatic:
        parts.append("最高可代理关 " + "、".join(automatic))
    if days:
        parts.append(f"临期药期限最多 {days} 天")
    if p.get("use_activity_expire"):
        parts.append("派发前复核活动期限，不增加天数" if days else "活动临期条件未满足，本次不用临期药")
    if p["only_first"]:
        parts.append("只打首个可执行目标，药、石分别取最大值")
    if p.get("sort_by_progress"):
        parts.append("达成率低的优先")
    if p.get("count_dual_chips"):
        parts.append("折算双芯片")
    if p.get("skip_during_activity") or p.get("skip_during_resource_collection"):
        parts.append("活动策略命中则整项暂停")
    parts.append("运行时按开放关卡、实际库存与回执计算缺口，缺少读数的目标跳过")
    return " · ".join(parts)


def _mall(p: dict, daily: dict, budget: dict, warnings: list[str]) -> str:
    actual = mall_params(p, daily)
    parts = []
    for flag, label in (("visit_friends", "访问好友"), ("credit_fight", "信用作战 OF-1")):
        if actual.get(flag):
            if flag == "credit_fight":
                formation = actual.get("formation_index", 0)
                label += f"（第 {formation} 编队）" if formation else "（当前编队）"
                warnings.append("信用作战会尝试借助战打 OF-1，可能改变上次关卡；派发前区服换日将跳过。")
            if p.get(flag + "_once"):
                label += " · 每日一次"
            parts.append(label)
        elif p.get(flag):
            parts.append(f"{label}今日已完成")
    parts.append("进入信用交易所")
    if actual.get("shopping"):
        budget["shopping"] = True
        first, blocked = p.get("buy_first", []), p.get("blacklist", [])
        if first:
            parts.append(f"优先购买 {len(first)} 项")
            warnings.append("优先购买不受黑名单、折扣和保留信用限制。")
            if len(set(first)) != len(first):
                warnings.append("优先清单有重复项，请核对顺序。")
            if set(first) & set(blocked):
                warnings.append("信用购物的优先购买与黑名单存在相同商品，请复核。")
            if any(a != b and (a in b or b in a) for a in first for b in blocked):
                warnings.append("优先清单与黑名单存在子串冲突，仍可能买到排除项。")
        normal = [f"黑名单 {len(blocked)} 项"]
        if actual.get("only_buy_discount"):
            normal.append("无折扣时停止")
        if actual.get("reserve_max_credit"):
            normal.append("购买前 ≤300 停止")
            warnings.append("普通轮只在购买前检查信用，最后一笔仍可能使余额低于 300。")
        parts.append("普通购买（" + "，".join(normal) + "）")
        if actual.get("force_shopping_if_credit_full"):
            parts.append("余额 >300 时溢出补购")
            warnings.append("溢出补购不受黑名单、折扣和保留信用限制，可能买到干员。")
    else:
        parts.append("不自动购物")
    return " · ".join(parts)


def _describe(call: AppendCall, state: dict, day: str, root: Path, now: datetime,
              budget: dict, warnings: list[str]) -> tuple[str, str]:
    p, kind = call.params, call.type
    if p.get("enable") is False:
        return "skipped", "核心任务开关已关闭"
    if kind == "Fight":
        return "ready", _fight(p, budget, warnings) + reporting_summary(p)
    if kind == "SwitchTheme":
        names = p.get("themes", [])
        if not names:
            return "skipped", "未填写候选主题，核心跳过更换"
        count = len(set(names))
        detail = "固定使用一个主题" if count == 1 else f"共 {count} 种主题，随机抽取一项"
        if count != len(names):
            detail += f" · {len(names)} 项含重复名称，每项单独参与抽取"
        return "conditional", detail + " · 未找到目标时不改选"
    if kind == "DepotMaintain":
        return "conditional", _inventory(p, budget)
    if kind == "Mall":
        detail = _mall(p, daily_for(state, day) if has_daily_limit(p) else {}, budget, warnings)
        if has_daily_limit(p):
            return "conditional", detail + "；派发前复核当日回执"
        if p.get("credit_fight"):
            return "conditional", detail + "；派发前复核区服游戏日"
        return "ready", detail
    if kind == "Award":
        items = [label for key, label in AWARD_LABELS.items() if p.get(key, key == "award")]
        if p.get("mail"):
            warnings.append("邮件将尝试全部领取，不能指定单封。")
        if p.get("recruit"):
            budget["unknown"] = True
        if any(p.get(key) for key in ("recruit", "orundum", "mining", "specialaccess", "signinevent")):
            warnings.append("活动奖励依赖区服、开放时间和识别结果；流程进入不证明已到账。")
        detail = f"领取奖励 {len(items)}/7：" + " → ".join(items) if items else ""
        monthly = [label for key, label in MONTHLY_EXCHANGES.items() if p.get(key)]
        if monthly:
            budget["unknown"] = True
            detail = (detail + " · " if detail else "") + "月度兑换：" + " → ".join(monthly)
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
        return "ready", detail + reporting_summary(p)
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
    if kind == "Roguelike":
        budget["unknown"] = True
        return "conditional", describe_roguelike(p, warnings)
    if kind == "OperProgress":
        plans = p["plans"]
        budget["unknown"] = True
        e1, e2 = (sum(row.get("elite") == level for row in plans) for level in (1, 2))
        skills = sum("skill_level" in row for row in plans)
        mastery = sum(n > 0 for row in plans for n in row.get("skill_mastery", []))
        warnings.append("培养可能消耗材料、作战记录和龙门币，之后使用库存目标前须重新识别仓库。")
        return "conditional", (f"顺序培养 {len(plans)} 项 · 精一 {e1} / 精二 {e2} · 技能升级 {skills} / 专精 {mastery} 槽"
                               + (" · 精二可能花费采购凭证并操作制造站" if e2 else ""))
    if kind == "Reclamation":
        budget["unknown"] = True
        if p.get("theme") == "RelaunchAnchor":
            stage = {16: "RA-1", 32: "RA-15", 48: "RA-4"}.get(p.get("mode"), "请核对关卡")
            return "conditional", f"重启锚点 · {stage}"
        if p.get("mode", 0) == 0:
            warnings.append("生息演算采用无存档策略，可能删除现有存档。请先核实游戏内存档状态。")
            return "conditional", "沙洲遗闻 · 无存档 · " + ("结束后购买商店" if p.get("clear_store") else "不购买商店")
        count = len(p.get("tools_to_craft", []))
        batches = p.get("num_craft_batches", 16)
        if not count or not batches:
            warnings.append("生息演算道具列表为空或组装轮数为 0，本次可能不会组装。")
        method = "长按" if p.get("increment_mode") == 1 else "连点"
        return "conditional", f"沙洲遗闻 · 有存档 · {count} 项支援道具 · 每项最多 {batches} 轮 · {method}"
    if kind in {"Custom", "Copilot", "SSSCopilot"}:
        budget["unknown"] = True
        detail = "消耗由任务脚本或局内情况决定，未计入固定预算"
        if kind == "Custom":
            count = len(p["task_names"])
            mode = f"按顺序执行 {count} 项任务" if p.get("sequential") else f"{count} 个候选，仅执行首个匹配项及其后续步骤"
            detail = mode + " · " + detail
        return "conditional", detail
    if kind == "Yituliu":
        return "ready", "通过主机凭据读取一图流练度，不进入游戏识别干员"
    return "ready", {"Depot": "识别仓库", "OperBox": "识别干员", "CloseDown": "关闭游戏"}.get(kind, "按所选参数执行")


def queue_preview(profile: Profile, calls: list[AppendCall], *, state: dict, source_dir: Path,
                  now: datetime, messages: list[str], post_action: PostAction,
                  stock_goals: dict[str, StockGoal] | None = None, synced_day: str | None = None) -> dict[str, Any]:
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
    earlier_scans = set()
    rows = []
    for task in profile.tasks:
        if not task.enabled:
            continue
        ids = [task.id]
        why = {"Fight": "今日周计划为空或无开放候选关卡", "Infrast": "今日不在换班计划内",
               "Award": "本月已收到所选商店的完成回执"}.get(task.type, "没有展开步骤")
        if task.type == "UserDataUpdate":
            ids = [task.id + ":depot", task.id + ":operbox"]
            why = empty_scan_reason(task.params) or "本周期已更新"
        matching = [by_id[key] for key in ids if key in by_id]
        goal = (stock_goals or {}).get(task.id) if task.type == "Fight" else None
        if not matching:
            if goal:
                why = goal.describe()
            elif task.type in ("OperProgress", "DepotMaintain", "SwitchTheme") and task.params.get("enable") is False:
                why = "任务内开关关闭"
            elif task.type == "SwitchTheme":
                why = "未填写候选主题"
            elif task.type == "Roguelike":
                why = "任务内开关关闭" if task.params.get("enable") is False else "指定探索次数为 0"
            elif task.type == "Fight" and task.params.get("times") in (0, "0") and fight_limit(task.params, UNLIMITED_TASK_TIMES) == 0:
                why = "指定作战次数为 0"
            rows.append(dict(id=task.id, name=task.name or task.type, type=task.type, status="skipped", detail=why))
        for call in matching:
            status, detail = _describe(call, state, day, source_dir, now, budget, warnings)
            if task.type == "UserDataUpdate" and status != "skipped":
                interval = task.params.get("trigger_interval", "EveryTime")
                skip = scan_skip_reason(state, task.id, call.type, day, interval,
                                        synced_day=synced_day if use_sync_for_period(task.params) else None)
                if skip:
                    status, detail = "skipped", f"{detail} · {skip}"
                else:
                    if call.type in earlier_scans and interval in ("Daily", "Weekly"):
                        status, detail = "conditional", f"{detail} · 前序同类识别成功后跳过"
                    earlier_scans.add(call.type)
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
    shops = [c.params for c in calls if c.type == "Mall" and c.params.get("enable", True)]
    if len(shops) > 1:
        warnings.append("多项信用任务共用同一身份的当日回执；只有设为每日一次的动作会跳过，购物不受日限保护。")
    action = post_action.type
    if roster_only(rows):
        action = "none"
    if not any(row["status"] != "skipped" for row in rows) and any(
            row["type"] in ("Roguelike", "OperProgress", "DepotMaintain", "SwitchTheme", "UserDataUpdate",
                            "Depot", "OperBox") for row in rows):
        action = "none"
    if switching(calls):
        warnings.append("只检查本次换号唤醒链的回执，不验证游戏内实际账号。请确认登录名片段唯一。")
        if (not any(row["type"] != "StartUp" and row["status"] != "skipped" for row in rows)
                or not allow_post_action(calls, "Completed", stopped=False, errors=False)):
            action = "none"
            warnings.append("仅换号唤醒，不执行全局后置动作。")
        elif action != "none":
            warnings.append("换号队列仅在后续任务也顺利完成时执行后置动作。")
    elif action in ("exit_game", "stop_redroid"):
        warnings.append("只有本轮任务顺利完成才执行后置动作。")
    elif action != "none" and any(c.type == "Infrast" and c.params.get("mode") == 10000
                                  and c.params.get("enable") is not False for c in calls):
        warnings.append("含自定义排班，只有整轮顺利完成才执行全局后置动作。")
    elif action == "run_command":
        stop_message = {
            "skip": "手动停止时跳过命令。",
            "legacy": "沿用旧设置，立即停止后可能执行命令，战斗后停止时跳过。",
            "manual": "立即停止或战斗后停止时也可能执行命令。",
        }[post_action.command_stop_policy]
        warnings.append("已设置宿主机命令，任务失败后也可能执行。" + stop_message)
    if action == "stop_redroid":
        warnings.append("将停止 Web 主机 Docker 中名为 redroid 的容器，影响共享该容器的所有会话。")
    return dict(client_type=client, game_day=day, rows=rows, warnings=list(dict.fromkeys(warnings)),
                risks=risks, budget=budget, post_action=POST_ACTIONS[action])
