"""Localize selected BlackFlow telemetry without displaying the planner's whole state."""
from __future__ import annotations

from .logs import MaaLogService
from .roguelike_policy import ANIMAL_NAMES, ANIMALS

_INFO, _WARN, _ERROR, _OK = "InfoLogBrush", "WarningLogBrush", "ErrorLogBrush", "SuccessLogBrush"
_PROFILES = {
    "ending1": "结局一", "ending2": "结局二", "ending3": "结局三", "investment": "投资",
    "burn": "刷等级", "burn_with_investment": "刷等级并投资", "baby_animal": "培育襁褓动物",
    "baby_animal_floor3": "第三层培育襁褓动物", "start_run_animals": "开局准备局",
    "start_run_rewards": "开局目标局", "start_run_rewards_with_investment": "开局目标局并投资",
}
_START = {
    "preparing": ("正在进行准备局", _INFO), "target_run": ("已进入目标局，等待检查奖励", _INFO),
    "reward_missed": ("开局奖励未命中，返回准备局", _INFO),
    "reward_picked": ("已选取奖励，准备检查第一层实托邦", _INFO),
    "completed": ("目标达成，已退出并保留本局", _OK),
    "reward_recognition_failed": ("奖励识别失败，已停止任务", _ERROR),
    "reward_page_missing": ("未找到奖励页，已停止任务", _ERROR),
    "reward_unrecognized": ("有奖励未能识别，已停在支援页", _ERROR),
}
_NODES = {
    "empty": "空节点", "combat": "作战", "boss": "险路恶敌", "emergency_combat": "紧急作战",
    "battle_shop": "普通商店", "scrap_shop": "秘境行商", "encounter": "不期而遇",
    "mysterious_presage": "未知的诡秘", "ferocious_presage": "未知的凶戾", "scout": "先行一步",
    "battle_savage": "居民据点", "resident_stronghold": "居民据点", "face_off": "狭路相逢",
    "emergency_aid": "应急助力", "rest": "休整", "feather_point": "羽瞰点", "winding_passage": "曲折密道",
    "sacrifice": "奉献", "wish": "得偿所愿", "bosky_passage": "误入奇境", "final": "险路尽头",
    "fate": "命运所指", "evacuate": "撤离点", "teleporter": "传送点", "other": "其他节点",
    "unclassified": "未知节点",
}
# Older callbacks and the current planner use different identifiers for
# the same map nodes. A concrete node_name from the core still wins.
_NODE_ALIASES = {
    "battle_normal": "combat", "battle_elite": "emergency_combat", "battle_boss": "boss",
    "shop": "battle_shop", "incident": "encounter", "hide_invisible": "mysterious_presage",
    "hide_battle": "ferocious_presage", "expedition": "scout", "duel": "face_off",
    "employ": "emergency_aid", "light": "feather_point", "door": "winding_passage", "portal": "bosky_passage",
}
_NODES.update({alias: _NODES[name] for alias, name in _NODE_ALIASES.items()})
_WARNINGS = {
    "map_rebuild_failed": "地图重建失败", "page_recovery_failed": "未能返回地图",
    "preview_cost_changed": "预览消耗发生变化", "route_blocked": "路线受阻",
    "insufficient_action_points": "行动力不足", "target_state_changed": "目标状态已改变",
    "target_unreachable": "目标无法抵达", "inferred_edge_selected": "路线包含推测的连接",
    "post_move_mismatch": "移动后的位置与预期不符", "identity_conflict": "节点识别结果冲突",
}
_GOALS = {
    "investment_shop": "第一层商店投资", "burn_floor1_shop": "第一层进入商店",
    "burn_floor1_final": "第一层抵达险路尽头", "burn_floor2_final": "第二层抵达险路尽头",
    "baby_check_seed_shop": "第一层检查商店种子", "baby_cultivate_scrap_shop": "在秘境行商培育种子",
    "baby_explore_hidden": "探索未知的诡秘，寻找秘境行商", "baby_visit_incident": "进入不期而遇",
    "baby_floor2_shops": "第二层商店获取种子", "baby_floor3_shops": "第三层商店获取种子",
    "baby_cultivate_scrap_shop_final": "第三层培育种子", "baby_cultivate_scrap_shop_transit": "培育种子后去往出口",
    "ending1_floor1_battles": "第一层优先作战", "ending1_floor1_hidden": "第一层探索未知的诡秘",
    "ending1_floor1_scrap_shop": "第一层秘境行商交易", "ending1_floor2_scrap_shop": "第二层寻找秘境行商",
    "ending1_floor2_expedition": "第二层先行一步", "ending1_floor2_hidden": "第二层探索未知的诡秘",
    "ending1_floor2_incident": "第二层不期而遇", "ending1_floor2_employ": "第二层应急助力",
    "ending1_floor2_light": "第二层羽瞰点", "ending1_floor2_wish": "第二层得偿所愿",
    "ending1_late_expedition": "第三至五层先行一步", "ending1_late_employ": "第三至五层应急助力",
    "ending1_late_hidden": "第三至五层探索未知的诡秘", "ending1_late_incident": "第三至五层不期而遇",
    "ending1_late_combat": "第三至五层作战", "ending1_late_light": "第三至五层羽瞰点",
    "ending1_late_wish": "第三至五层得偿所愿", "ending1_late_scrap_shop": "第三至五层寻找秘境行商",
    "ending1_late_duel": "第三至五层狭路相逢",
    "ending1_informant": "寻找线人事件", "ending2_sandtable_a": "取得沙盘 A", "ending2_sandtable_b": "取得沙盘 B",
    "ending2_fate": "第五层进入命运所指", "ending3_device_option2": "先行一步取得关键藏品",
    "ending3_relics": "收集三个特殊藏品", "ending3_floor5_boss": "完成第五层首领战", "ending3_floor6": "第六层完成结局三",
}
_RESULTS = {
    "strategy_completed": "策略完成", "start_run_prepared": "准备局完成",
    "start_run_utopia_missed": "第一层未遇实托邦", "investment_completed": "已完成投资",
    "investment_missed": "未完成投资", "burn_completed": "已到达第三层",
    "baby_cultivation_completed": "培育完成", "baby_cultivation_target_missed": "未取得目标动物",
    "baby_cultivation_unfinished": "培育未完成", "ending_prerequisite_failed": "结局前置条件未满足",
    "ending2_completed": "结局二完成", "ending3_completed": "结局三完成",
    "ending2_prerequisite_failed": "结局二前置条件未满足", "ending3_prerequisite_failed": "结局三前置条件未满足",
    "task_event_failed": "事件执行失败", "planning_failed": "路线规划失败", "planning_retry_exhausted": "规划重试已达上限",
    "move_preview_failed": "无法预览移动", "move_preview_rejected": "未通过移动预览",
    "move_confirmation_failed": "无法确认移动", "post_move_validation_failed": "移动后核对失败",
    "state_machine_dead_end": "当前状态无法继续", "map_recovery_exhausted": "地图恢复重试已达上限",
    "floor_recognition_failed": "楼层识别失败", "movement_inventory_observation_failed": "移动道具识别失败",
    "movement_selection_failed": "移动方式选择失败", "node_dispatch_failed": "节点执行失败",
    "node_result_failed": "节点结果核对失败", "internal_failure": "核心内部错误",
    "scrap_trade_aborted": "秘境行商交易已中止", "transaction_proposal_failed": "无法生成移动方案",
    "perception_port_missing": "地图识别不可用", **_WARNINGS,
}
_REASONS = {
    "start_run_prepared": "下一局将使用目标难度和分队", "first_floor_without_utopia": "需重新进行准备局",
    "investment_finished": "本次投资结束", "investment_shop_window_closed": "已错过投资商店",
    "third_floor_reached": "已抵达第三层", "cultivation_target_obtained": "取得目标动物",
    "cultivation_target_not_obtained": "未获得目标动物", "floor1_shop_has_no_seed": "第一层商店没有种子",
    "mandatory_prerequisite_missed": "已错过必要条件", "node_page_could_not_return_to_map": "未能返回地图",
    "third_floor_has_no_portal": "第三层未发现传送点", "third_floor_action_points_exhausted": "第三层行动力耗尽",
    "scrap_shop_never_reached": "未抵达秘境行商", "scrap_trade_inventory_incomplete": "零件库存识别不完整",
    "scrap_trade_market_unavailable": "交易页面不可用", "scrap_trade_page_switch_failed": "交易页面切换失败",
    "scrap_trade_purchase_failed": "购买失败", "scrap_trade_sale_failed": "出售失败",
    "scrap_trade_sale_search_failed": "未找到待售零件", "scrap_trade_sell_back_search_failed": "未找到回售零件",
    "map rebuild failed twice": "两次地图重建均失败",
    "cultivation_result_reported": "已收到培育结果",
    "strategy_terminal_reached": "已抵达策略终点",
    "ending2_terminal_completed": "结局二战斗已结束",
    "ending3_terminal_completed": "结局三战斗已结束",
    "fifth_floor_reached_without_valid_sandtable_payment": "抵达第五层时尚未满足结局二的沙盘条件",
    "fifth_floor_reached_without_special_device": "抵达第五层时尚未取得结局三所需藏品",
    "map recovery port is unavailable": "地图恢复接口不可用",
    "BlackFlow perception and task port is not attached": "地图识别与任务接口未连接",
    "preview replanning exceeded the finite candidate limit": "预览后重新规划路线已达上限",
}


def _label(data: dict, key: str) -> str:
    value = data.get(key)
    return " ".join(value.split())[:80] if isinstance(value, str) else ""


def public_strategy_result(outer: dict) -> dict:
    # Native diagnostics can include filesystem paths and inference errors.
    clean = {key: outer[key] for key in ("taskid", "taskchain", "what") if key in outer}
    raw = outer.get("details")
    result = {}
    if isinstance(raw, dict):
        for key, allowed in (("profile", _PROFILES), ("outcome", _RESULTS), ("termination_reason", _REASONS)):
            if isinstance(raw.get(key), str) and raw[key] in allowed:
                result[key] = raw[key]
        if type(raw.get("succeeded")) is bool:
            result["succeeded"] = raw["succeeded"]
        if raw.get("next_action") in ("stop_run", "restart_current_run"):
            result["next_action"] = raw["next_action"]
        count = raw.get("cultivated_animals")
        if type(count) is int and 0 <= count <= 3:
            result["cultivated_animals"] = count
        target = raw.get("cultivation_target")
        if target in ANIMALS:
            result["cultivation_target"] = target
        types = raw.get("cultivated_animal_types")
        if isinstance(types, list) and 0 < len(types) <= len(ANIMALS) and all(name in ANIMALS for name in types):
            result["cultivated_animal_types"] = types.copy()
    return {**clean, "details": result}


def _cultivation(data: dict) -> str:
    if data.get("profile") not in ("baby_animal", "baby_animal_floor3"):
        return ""
    parts = []
    target = data.get("cultivation_target")
    if target in ANIMALS:
        parts.append(f"培育目标 {ANIMAL_NAMES[target]}")
    count = data.get("cultivated_animals")
    if type(count) is int and 0 <= count <= 3:
        parts.append(f"已培育 {count} 只")
    # MaaCore reports distinct species for this strategy, not one entry per animal.
    types = data.get("cultivated_animal_types")
    if isinstance(types, list) and types and all(name in ANIMALS for name in types):
        parts.append("种类 " + "、".join(ANIMAL_NAMES[name] for name in types))
    return "\n" + " · ".join(parts) if parts else ""


def _route(data: dict) -> tuple[str, dict]:
    node = _label(data, "node_name") or _NODES.get(_label(data, "node_type"), "未知节点")
    movement = _label(data, "movement")
    mode = "徒步" if movement == "walk" else "使用加工品" if movement else "计划移动"
    floor, before, after = (data.get(k) for k in ("floor", "action_points_before", "action_points_after"))
    parts = ["黑流路线"]
    if type(floor) is int and floor > 0:
        parts.append(f"第 {floor} 层")
    parts.append(f"{mode}前往{node}")
    if type(before) is int and type(after) is int and min(before, after) >= 0:
        parts.append(f"行动力 {before} → 预计 {after}")
    # BlackFlowStateSpace.h uses INT_MAX / 4 to represent unreachable states.
    unreachable = 2_147_483_647 // 4
    margin = data.get("safety_margin")
    if type(margin) is int:
        parts.append("未找到安全路径" if margin <= -unreachable else f"安全余量 {margin}")
    fields = (("exact_cost", "移动消耗"), ("safe_requirement", "安全所需行动力"),
              ("path_edge_count", "路径段数"), ("total_candidates", "候选数"), ("eligible_candidates", "可选数"))
    metrics = {label: data[key] for key, label in fields if type(data.get(key)) is int and 0 <= data[key] < unreachable}
    return " · ".join(parts), metrics


def append_blackflow_log(log: MaaLogService, what: str, data: dict, raw: dict) -> None:
    status = _label(data, "status")
    color, metrics = _INFO, {}
    if what == "BlackFlowStartRun":
        label, color = _START.get(status, ("开局状态待核对", _WARN))
        text = "黑流开局 · " + label
        rewards = data.get("rewards")
        if isinstance(rewards, list):
            names = [" ".join(x.split())[:60] for x in rewards[:12] if isinstance(x, str) and x.strip()]
            if names:
                text += "\n支援页识别：" + "、".join(names)
    elif what == "BlackFlowStrategyStarted":
        text = "黑流策略启动 · " + _PROFILES.get(_label(data, "profile"), "未知策略")
    elif what == "BlackFlowStrategyResult":
        result = _RESULTS.get(_label(data, "outcome"), "结果待核对")
        reason = _REASONS.get(_label(data, "termination_reason"))
        succeeded = data.get("succeeded")
        status = "" if succeeded is True else "未成功 · " if succeeded is False else "状态待核对 · "
        text = "黑流策略结束 · " + status + result + (f"（{reason}）" if reason else "")
        if data.get("next_action") == "stop_run" and succeeded is False:
            text += " · 策略失败并停止，请核对游戏画面"
            color = _ERROR
        elif data.get("next_action") == "restart_current_run":
            text += " · 策略要求重开本局"
            color = _WARN if succeeded is not True else _INFO
        elif succeeded is not True:
            color = _WARN
        text += _cultivation(data)
    elif what == "BlackFlowInventoryCleanup":
        name = _label(data, "name")
        states = {"started": ("零件箱超载，正在清理", _WARN), "completed": ("零件箱清理完成", _OK),
                  "discarded": ("已丢弃零件" + (f" · {name}" if name else ""), _INFO),
                  "failed": ("零件箱清理失败", _ERROR)}
        if status not in states:
            return
        text, color = states[status]
    elif what == "BlackFlowRoutingDecision":
        text, metrics = _route(data)
    elif what == "BlackFlowRoutingWarning":
        text = "黑流路线 · " + _WARNINGS.get(_label(data, "code"), "路线异常，请核对当前地图")
        color = _WARN
    elif what == "BlackFlowMilestoneChanged":
        if status == "inactive":
            return
        goal = _GOALS.get(_label(data, "milestone_id"), "其他阶段目标")
        states = {"available": ("可执行", _INFO), "satisfied": ("已达成", _OK),
                  "missed": ("已错过", _WARN), "impossible": ("无法完成", _WARN)}
        label, color = states.get(status, ("进度待核对", _INFO))
        text = f"阶段目标 · {goal}（{label}）"
    else:
        return
    # A full routing receipt may contain the entire search graph. Do not duplicate
    # it into every log card re-render. The callback history retains the original.
    log.append(text, color_key=color, tooltip={"kind": "blackflow_route", **metrics} if metrics else None,
               raw={"what": what, "message": raw.get("message")})
