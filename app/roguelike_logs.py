"""Roguelike callback display. Never infer task success from a single combat."""
from __future__ import annotations

import re

from .blackflow_logs import append_blackflow_log
from .logs import MaaLogService
from .roguelike_policy import DIFFICULTY, THEMES


_NODES = {
    "StageTrader": "诡意行商", "StageSafeHouse": "安全的角落", "StageFilterTruth": "去伪存真",
    "StageCombatOps": "普通作战", "StageEmergencyOps": "紧急作战",
    "StageDreadfulFoe": "险路恶敌", "StageDreadfulFoe-5": "险路恶敌",
}
_FLAGS = {
    "MissionCompletedFlag": ("本场战斗完成", "SuccessLogBrush"),
    "MissionFailedFlag": ("本场战斗失败", "ErrorLogBrush"),
    "GamePass": ("本次探索通关", "RareOperatorLogBrush"),
    "StageTraderInvestSystemFull": ("行商投资已达上限", "InfoLogBrush"),
    "StageTraderSpecialShoppingAfterRefresh": ("行商刷新后购买特殊商品", "RareOperatorLogBrush"),
    "DeepExplorationNotUnlockedComplain": ("深入调查尚未解锁", "WarningLogBrush"),
}
_BOSKY = {
    "Omissions": "拾遗", "Legend": "传说", "OldShop": "故肆", "YiTrader": "易与",
    "Scheme": "筹谋", "Playtime": "常乐", "Doubts": "杂疑", "Disaster": "灾祸",
}
_TARGETS = {"Ling": "令", "Shu": "黍", "Nian": "年"}


def _number(n: object) -> bool:
    return type(n) is int and 0 <= n <= 2_147_483_647


def routing_restart(data: dict, active: tuple[int, str] | None) -> str:
    # The current native callback omits both taskchain and taskid.
    if (not active or active[1] != "Roguelike" or data.get("taskchain", active[1]) != active[1]
            or data.get("taskid", active[0]) != active[0]
            or data.get("what") != "RoutingRestart" or data.get("why") != "TooManyBattlesAhead"):
        return ""
    # One planner weighs ordinary battles at 10 and emergencies at 11.
    cost = data.get("node_cost")
    label = f"（路线代价 {cost}）" if _number(cost) and 0 < cost < 10000 else ""
    return f"肉鸽前方战斗过多{label}，核心计划重开路线。"


def _text(value: object) -> str:
    return " ".join(value.split())[:120] if isinstance(value, str) else ""


def _paradigm(values: dict) -> str:
    direction = values.get("deepen_or_weaken")
    before, after = values.get("prev"), values.get("cur")
    if not isinstance(before, str) or not isinstance(after, str) or type(direction) not in (str, int):
        return ""
    before, after = _text(before), _text(after)
    if direction in (1, "1") and after:
        return f"坍缩范式加深 · {before} → {after}" if before else f"获得坍缩范式 · {after}"
    if direction in (-1, "-1") and before:
        return f"坍缩范式减弱 · {before} → {after}" if after else f"坍缩范式消退 · {before}"
    return ""


def _settlement(data: dict, theme: str) -> str:
    passed = data.get("game_pass")
    label = "通关" if passed is True else "未通关" if passed is False else "结果待核对"
    lines = [f"{THEMES.get(theme, '肉鸽')}结算 · {label}"]
    n = data.get("difficulty")
    limit = DIFFICULTY.get(theme, 20)
    if _number(n):
        if n <= limit:
            lines[0] += f" · 难度 N{n}"
        elif n % 10 == 0 and n // 10 <= limit:
            lines[0] += f" · 疑似 N{n // 10}（识别值 {n}）"
        else:
            lines[0] += " · 难度待核对"
    for fields in ((("floor", "层数"), ("step", "步数"), ("score", "得分")),
                   (("combat", "作战"), ("emergency", "紧急"), ("boss", "首领")),
                   (("recruit", "招募"), ("collection", "收藏品"))):
        group = [f"{name} {data[key]}" for key, name in fields if _number(data.get(key))]
        if group:
            lines.append(" · ".join(group))
    rewards = []
    for key, name in (("exp", "经验"), ("skill", "技能点")):
        value = data.get(key)
        if _number(value) or isinstance(value, str) and re.fullmatch(r"\+?[0-9]{1,10}(?:/[0-9]{1,10})?", value):
            rewards.append(f"{name} {value}")
    if rewards:
        lines.append(" · ".join(rewards))
    return "\n".join(lines)


def append_roguelike_log(log: MaaLogService, message: int, outer: dict, raw: dict, theme: str) -> None:
    data = outer.get("details")
    values = data if isinstance(data, dict) else {}
    what = outer.get("what")
    text, color = "", "InfoLogBrush"
    split = False
    if message in (20001, 20002):
        if outer.get("subtask") != "ProcessTask":
            return
        task = _text(values.get("task")).rsplit("@", 1)[-1]
        if message == 20002:
            if task == "StartExplore":
                times = values.get("exec_times")
                text = f"已开始第 {times} 次探索" if _number(times) and times else "已开始探索"
                split = True
            elif task == "AbandonConfirm":
                text, color = "已放弃本次探索", "WarningLogBrush"
        elif task in _FLAGS:
            text, color = _FLAGS[task]
        else:
            base = task[:-2] if task.endswith(("HD", "CR")) else task
            if base in _NODES:
                text = "探索节点 · " + _NODES[base]
    elif message != 20003:
        return
    elif isinstance(what, str) and what.startswith("BlackFlow"):
        append_blackflow_log(log, what, values, raw)
        return
    elif what == "RoguelikeSettlement":
        text, split = _settlement(values, theme), True
        color = "SuccessLogBrush" if values.get("game_pass") is True else "MessageLogBrush"
    elif what == "RoguelikeInvestment":
        parts = [f"{title} {values[key]}" for key, title in
                 (("count", "本次"), ("total", "累计"), ("deposit", "存款")) if _number(values.get(key))]
        if parts:
            text = "源石锭投资 · " + " · ".join(parts)
    elif what == "RoguelikeInvestmentReachFull":
        text = "源石锭存款已满，停止探索"
    elif what == "RoguelikeInvestmentReachLimit":
        limit = values.get("limit")
        count = f"（{limit} 次）" if _number(limit) and limit else ""
        text = f"投资达到设定上限{count}，停止探索"
    elif what == "RoguelikeEvent":
        name = _text(values.get("name"))
        if name:
            text = "遭遇事件 · " + name
    elif what == "RoguelikeEncounterOptions":
        options = values.get("options")
        if isinstance(options, list) and options:
            rows = []
            for index, option in enumerate(options[:16], 1):
                if not isinstance(option, dict):
                    continue
                enabled = option.get("enabled")
                label = "可选" if enabled is True else "不可选" if enabled is False else "状态未知"
                rows.append(f"{index}. {label} · {_text(option.get('text')) or '文字未识别'}")
            if rows:
                text = "事件选项\n" + "\n".join(rows + (["…"] if len(options) > 16 else []))
    elif what == "RoguelikeEventSelected":
        option = _text(values.get("option_text"))
        fallback = values.get("used_fallback")
        if option:
            text = ("兜底选择" if fallback is True else "事件选择") + " · " + option
            if fallback is True:
                color = "WarningLogBrush"
            elif fallback is False and (reason := _text(values.get("rule_description"))):
                text += "\n选择依据：" + reason
    elif what == "EncounterOcrError":
        text, color = "事件选项识别失败，请检查当前画面。", "ErrorLogBrush"
    elif what == "BoskyPassageNode":
        node = _text(values.get("node_type"))
        text = "界园节点 · " + _BOSKY.get(node, "未识别")
        if node == "Disaster":
            color = "WarningLogBrush"
    elif what == "RoguelikeJieGardenTargetFound":
        target = _TARGETS.get(_text(values.get("target_subtype")))
        if target:
            text, color = f"发现目标常乐节点 · {target}", "SuccessLogBrush"
        else:
            text, color = "常乐节点目标待核对", "WarningLogBrush"
    elif what == "RoguelikeCoppersRecognitionError":
        name = _text(values.get("recognized_name"))
        text, color = "通宝识别失败" + (f" · {name}" if name else ""), "ErrorLogBrush"
    elif what == "RoguelikeCoppersExchangeInfo":
        # The core emits this before clicking to confirm the exchange.
        old, new = _text(values.get("to_discard")), _text(values.get("to_pickup"))
        if old and new:
            text = f"准备交换通宝 · {old} → {new}"
    elif what == "RoguelikeCollapsalParadigms":
        text = _paradigm(values)
    elif what == "FoldartalGainOcrNextLevel":
        if slab := _text(values.get("foldartal")):
            text = f"下一层密文板预见 · {slab}"
    elif what == "MonthlySquadCompleted":
        text, color = "月度小队已全部完成", "RareOperatorLogBrush"
    elif what == "DeepExplorationCompleted":
        text, color = "深入调查已全部完成", "RareOperatorLogBrush"
    if text:
        log.append(text, color_key=color, split_mode="Before" if split else "None", raw=raw)
