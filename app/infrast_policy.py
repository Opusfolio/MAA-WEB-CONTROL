"""Compile Web/legacy infrastructure settings without accessing plans or state."""

from __future__ import annotations

import re
from copy import deepcopy
from typing import Any


_MODES = {"常规模式": 0, "自定义基建配置": 10000, "队列轮换": 20000}
# WPF _normalFacilityOrder. Only the normal mode sorts the selected subset.
INFRAST_FACILITY_VALUES = {
    "发电站": "Power", "办公室": "Office", "控制中枢": "Control", "制造站": "Mfg",
    "贸易站": "Trade", "会客室": "Reception", "回收站": "Recycle", "宿舍": "Dorm",
    "加工站": "Processing", "训练室": "Training", "更换助理": "AssistantChange",
}
_DRONES = {
    "不使用无人机": "_NotUse", "贸易站-龙门币": "Money", "贸易站-合成玉": "SyntheticJade",
    "制造站-经验书": "CombatRecord", "制造站-赤金": "PureGold",
    "制造站-源石碎片": "OriginStone", "制造站-芯片组": "Chip",
}
_TARGETS = {
    "清流", "可露希尔", "但书", "巫恋", "龙舌兰", "歌蕾蒂娅",
    "琴柳", "承曦格雷伊", "温蒂", "槐琥", "至简", "旅骨",
}
_COMBOS = ("use_pinus_sylvestris", "use_perception_information", "use_worldly_plight", "use_abyssal_hunter")


def _flag(value: Any, label: str) -> bool:
    if type(value) is not bool:
        raise ValueError(f"基建{label}开关须为布尔值。")
    return value


def infrast_weekdays(p: dict) -> list[int] | None:
    """None means unrestricted; an explicitly empty list skips the whole week."""
    enabled = _flag(p.get("weekly_schedule", False), "周计划")
    days = p.get("weekdays", list(range(7)))
    if (not isinstance(days, list) or any(type(d) is not int or not 0 <= d <= 6 for d in days)
            or len(days) != len(set(days))):
        raise ValueError("基建周计划只接受不重复的 0–6 星期列表。")
    return list(days) if enabled else None


def _mode(value: Any) -> int:
    if isinstance(value, str):
        value = int(value) if value in ("0", "10000", "20000") else _MODES.get(value)
    if type(value) is not int or value not in _MODES.values():
        raise ValueError("未知的基建模式，请选择常规、自定义或队列轮换。")
    return value


def _facilities(values: Any, mode: int) -> list[str]:
    if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
        raise ValueError("基建设施须为名称列表。")
    selected = [INFRAST_FACILITY_VALUES.get(v, v) for v in values]
    normal_order = INFRAST_FACILITY_VALUES.values()
    if any(v not in normal_order for v in selected) or len(set(selected)) != len(selected):
        raise ValueError("基建设施包含未知或重复项，请重新选择。")
    # Empty legacy drafts can still be compiled. Queue validation blocks dispatch.
    return [v for v in normal_order if v in selected] if mode == 0 else selected


def _threshold(p: dict) -> float:
    # mood is always a percentage. Legacy threshold > 1 was also a percentage.
    value = p.get("mood", p.get("threshold", 0.3))
    if type(value) not in (int, float) or not 0 <= value <= 100:
        raise ValueError("基建心情阈值须为 0–100 的数字。")
    return value / 100 if "mood" in p or value > 1 else float(value)


def _targets(values: Any) -> list[str]:
    if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
        raise ValueError("菲亚梅塔恢复目标须为干员名称列表。")
    targets = [v.strip() for v in values if v.strip()]
    if not 1 <= len(targets) <= 3 or len(set(targets)) != len(targets) or not set(targets) <= _TARGETS:
        raise ValueError("请从菲亚梅塔恢复候选中选择 1–3 名不重复的干员。")
    return targets


def _custom_plan(p: dict) -> dict:
    filename = p.get("filename", p.get("custom_infrast_file", ""))
    if not isinstance(filename, str):
        raise ValueError("基建排班文件名须为字符串。")
    mode = p.get("plan_mode", "fixed")
    if mode not in ("fixed", "rotate", "period"):
        raise ValueError("未知的基建排班方式。")
    index = p.get("plan_index", 0)
    if isinstance(index, str) and re.fullmatch(r"[0-9]{1,10}", index):
        index = int(index)
    if type(index) is not int or not 0 <= index <= 2147483647:
        raise ValueError("基建班次索引必须是 0–2147483647 的整数。")
    result = {"filename": filename, "plan_mode": mode, "plan_index": index}
    if "inline_plan" in p:
        if not isinstance(p["inline_plan"], dict) or filename:
            raise ValueError("内嵌基建排班须为 JSON 对象，且不能同时指定排班文件。")
        result["inline_plan"] = deepcopy(p["inline_plan"])
    return result


def infrast_params(p: dict) -> dict:
    """Whitelist core fields plus the custom plan inputs needed by the ledger."""
    if not isinstance(p, dict):
        raise ValueError("基建设置须为对象。")
    infrast_weekdays(p)
    mode = _mode(p.get("mode", 0))
    facilities = _facilities(p.get("facilities", p.get("facility", [])), mode)
    drone = p.get("drone", p.get("drones", "_NotUse"))
    if not isinstance(drone, str) or (drone not in _DRONES and drone not in _DRONES.values()):
        raise ValueError("未知的基建无人机用途，请重新选择。")
    recovery = _flag(p.get("fiammetta_recovery_enabled", False), "菲亚梅塔恢复")
    result = {
        "mode": mode, "facility": facilities, "threshold": _threshold(p),
        "drones": "_NotUse" if mode == 10000 else _DRONES.get(drone, drone),
        "fiammetta_recovery_enabled": recovery and mode == 0 and "Dorm" in facilities,
        "continue_training": _flag(p.get("continue_training", False), "继续专精"),
    }
    # The historical mapper gives protocol switches precedence over Web aliases.
    for key, alias, default, label in (
        ("dorm_trust_enabled", "dorm_trust", False, "宿舍信赖"),
        ("dorm_notstationed_enabled", "skip_entered", False, "未进驻筛选"),
        ("replenish", "stone_fragment", False, "源石碎片补货"),
        ("reception_message_board", "collect_credit", True, "信息板信用"),
        ("reception_clue_exchange", "clue_exchange", True, "线索交流"),
        ("reception_send_clue", "send_clue", True, "赠送线索"),
    ):
        result[key] = _flag(p.get(key, p.get(alias, default)), label)
    for key in _COMBOS:
        result[key] = _flag(p.get(key, False), "跨设施组合") and mode == 0
    if result["fiammetta_recovery_enabled"]:
        result["fiammetta_targets"] = _targets(p.get("fiammetta_targets", []))
    if "enable" in p:
        result["enable"] = _flag(p["enable"], "任务")
    if mode == 10000:
        result.update(_custom_plan(p))
    return result
