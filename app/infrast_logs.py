"""Display base receipts separately from real room visits and run history."""
from __future__ import annotations

import re
from typing import Any

from .logs import MaaLogService


_KEPT = {
    "facility_empty": ("这项设施没有排班，所有房间保持原样。", "请检查本班次的设施房间列表。"),
    "room_no_intent": ("本房间未指定换人，保持原样。", "请检查本班次是否指定了干员、候选或编组。"),
    "candidates_working": ("候选干员均在其他设施工作，房间保持原样。", "请检查同一班次的重复安排和在岗限制。"),
    "candidates_low_mood": ("候选干员的心情不符合要求，房间保持原样。", "请核对心情阈值、休息安排和备选名单。"),
    "candidates_unavailable": ("没有选到可用的候选干员，房间保持原样。", "请核对候选干员名称、持有情况和排班冲突。"),
}
_ASSIGNMENTS = {"CustomInfrastRoomKeptUnchanged", "CustomInfrastRoomsNotConfigured",
                "CustomInfrastTraineeNotFound", "CustomInfrastAssistantNotFound", "ProductChangeFail"}


def public_recycle_product(receipt: dict) -> dict | None:
    """Keep the Core's display order. This is an OCR hint, never a stock delta."""
    if receipt.get("taskchain") != "Infrast":
        return None
    public: dict[str, Any] = {"taskchain": "Infrast", "what": "InfrastRecycleProduct"}
    if "taskid" in receipt:
        public["taskid"] = receipt["taskid"] if type(receipt["taskid"]) is int else None
    if receipt.get("subtask") == "InfrastRewardRecycleProductTask":
        public["subtask"] = receipt["subtask"]
    data = receipt.get("details")
    data = data if isinstance(data, dict) else {}
    rows = data.get("drops", [data] if "itemName" in data or "itemId" in data else [])
    rows = rows if isinstance(rows, list) else []
    drops = []
    for row in rows[:32]:
        if not isinstance(row, dict):
            continue
        item, name, qty = row.get("itemId"), row.get("itemName"), row.get("quantity")
        if not isinstance(item, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", item):
            item = ""
        if (not isinstance(name, str) or len(name) > 80 or not name.isprintable()
                or any(c in name for c in "<>/\\")):
            name = ""
        if not item and not name.strip():
            continue
        drops.append({"itemId": item, "itemName": name.strip() or item,
                      "quantity": qty if type(qty) is int and 0 < qty <= 2_147_483_647 else None})
    public["details"] = {"drops": drops, "incomplete": len(drops) != len(rows)}
    return public


def append_recycle_log(logs: MaaLogService, data: dict, raw: dict) -> None:
    rows = data.get("drops") or []
    lines = ["回收站收获（核心识别）"]
    warning = not rows or data.get("incomplete") is True
    for row in rows:
        qty = row["quantity"]
        warning = warning or qty is None
        count = f"× {qty:,}" if qty is not None else "数量待核对"
        lines.append(f"{row['itemName']} {count}")
    if not rows:
        lines.append("没有可核对的材料明细。")
    elif data.get("incomplete"):
        lines.append("部分材料未显示，请核对游戏内收获。")
    logs.append("\n".join(lines), color_key="WarningLogBrush" if warning else "InfoLogBrush", raw=raw,
                tooltip={"kind": "infrast_recycle", "hint": "核心识别不到数量时可能按 1 件显示。库存以仓库识别为准。"})


def _names(value: Any) -> str:
    if not isinstance(value, list):
        return ""
    names = dict.fromkeys(v.strip() for v in value[:64]
                          if isinstance(v, str) and v.isprintable() and v.strip() and len(v) <= 64)
    return "、".join(names)


def _details(what: str, data: dict, number: int | None) -> tuple[str, str, str]:
    if what == "ProductChangeFail":
        return "切换产品或订单失败。", "ErrorLogBrush", "请核对房间配置的产品或订单以及游戏内实际生产状态。"
    if what == "CustomInfrastRoomsNotConfigured":
        start = f"从第 {number:02d} 间起" if number else "后续房间"
        return (f"{start}未配置排班，保持原样。", "MessageLogBrush", "请核对排班里的房间数量与游戏内实际数量。")
    if what == "CustomInfrastRoomKeptUnchanged":
        reason = data.get("reason")
        if isinstance(reason, str) and reason in _KEPT:
            text, hint = _KEPT[reason]
            level = "WarningLogBrush" if reason.startswith("candidates_") else "MessageLogBrush"
            return text, level, hint
        return "房间保持原样，原因未识别。", "MessageLogBrush", "请检查排班和当前房间状态。"

    names = _names(data.get("candidates"))
    suffix = f" 候选名单为 {names}。" if names else ""
    if what == "CustomInfrastTraineeNotFound":
        return ("未找到可用的受训干员，训练位保持原样。" + suffix, "WarningLogBrush",
                "请检查训练位候选名称、技能专精状态和游戏中的可选列表。")
    working, tired = _names(data.get("working_excluded")), _names(data.get("low_mood_excluded"))
    if working or tired:
        reasons = ([f"正在工作：{working}"] if working else []) + ([f"心情不足：{tired}"] if tired else [])
        return ("协助位保持原样。\n" + "\n".join(reasons), "WarningLogBrush", "请核对在岗情况和心情阈值。")
    return ("未找到可用的训练协助者，协助位保持原样。" + suffix, "WarningLogBrush",
            "请检查协助位候选名单和游戏内可用干员。")


def append_assignment_log(logs: MaaLogService, what: str, data: dict, raw: dict, facility: str) -> bool:
    if what not in _ASSIGNMENTS:
        return False
    index = data.get("index")
    number = index + 1 if type(index) is int and 0 <= index < 99 else None
    if what == "CustomInfrastRoomKeptUnchanged" and data.get("reason") == "facility_empty":
        number = None
    if not isinstance(data.get("facility"), str) or not facility.isprintable() or len(facility) > 48:
        facility = "训练室" if what in ("CustomInfrastAssistantNotFound", "CustomInfrastTraineeNotFound") else "基建"
    # The Core can report skipped rooms without EnterFacility. Never fabricate that event.
    header = {"kind": "facility", "facility": facility}
    if number is not None:
        header["index"] = number
    if not logs.current_card_has_header(header):
        label = f"{facility} {number:02d}" if number else facility
        logs.append(f"当前设施: {label}", split_mode="Before", tooltip=header, raw=raw)
    text, color, hint = _details(what, data, number)
    logs.append(text, color_key=color, tooltip={"kind": "infrast_assignment", "hint": hint}, raw=raw)
    return True
