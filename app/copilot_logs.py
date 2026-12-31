"""Readable diagnostics for prechecks, formation failures and battle steps."""
from __future__ import annotations

import re

from .logs import MaaLogService


_ACTIONS = {
    "Deploy": "部署", "UseSkill": "使用技能", "Retreat": "撤退", "SkillDaemon": "开始挂机",
    "SwitchSpeed": "切换倍速", "SkillUsage": "调整技能用法", "BulletTime": "进入子弹时间",
    "Output": "输出说明", "MoveCamera": "移动镜头", "DrawCard": "调配干员",
    "CheckIfStartOver": "检查是否重开", "ResetStopwatch": "重置全局计时器",
    "Click": "点击", "Swipe": "滑动", "SetUnitLocation": "设置单位坐标",
}
_REQUIREMENTS = {"elite": "精英阶段", "level": "等级", "skill_level": "技能等级", "module": "模组"}
_REASONS = {"Missing": "未匹配", "Unavailable": "条件不满足", "Unchecked": "未检查"}
_DOC_COLORS = {
    "red": "ErrorLogBrush", "orange": "WarningLogBrush", "yellow": "WarningLogBrush",
    "blue": "InfoLogBrush", "green": "SuccessLogBrush",
}


def _label(value: object) -> str:
    return " ".join(value.split())[:100] if isinstance(value, str) else ""


def _filename(value: object) -> str:
    if not isinstance(value, str):
        return ""
    leaf = re.split(r"[?#]", value, maxsplit=1)[0].replace("\\", "/").rsplit("/", 1)[-1]
    return _label(leaf) if ":" not in leaf else ""


def public_copilot_file(receipt: dict) -> dict:
    """Only a file label belongs in event history, including the raw log tab."""
    values = receipt.get("details")
    if not isinstance(values, dict):
        return receipt
    return {**receipt, "details": {key: _filename(value) if key in ("filename", "file_name") else value
                                    for key, value in values.items()}}


_SETUP_ERRORS = {
    "UserAdditionalOperInvalid": ("name", "核心无法识别追加干员{}，请核对干员名、区服和资源版本。"),
    "CopilotFileReadError": ("", "核心无法读取或解析作业，请检查文件格式和干员要求。"),
    "CopilotStageNotSupported": ("stage_name", "当前核心不支持作业关卡{}，请核对关卡编号和地图资源。"),
    "OperboxDataParseFailed": ("", "核心无法读取一图流练度，请核对资源并重新同步后再试。"),
}


def _setup_kind(data: dict) -> str:
    what = data.get("what")
    if not isinstance(what, str) or what not in _SETUP_ERRORS:
        return ""
    chain, subtask = data.get("taskchain"), data.get("subtask")
    if chain not in (None, "", "Copilot"):
        return ""
    if subtask not in (None, "", "CopilotTask", "asst::CopilotTask", "class asst::CopilotTask"):
        return ""
    # Legacy OperboxDataParseFailed may omit both chain and subtask.
    return what if chain or subtask or what == "OperboxDataParseFailed" else ""


def _setup_value(data: dict, key: str) -> str:
    values = data.get("details")
    value = values.get(key) if key and isinstance(values, dict) else None
    if isinstance(value, str) and re.fullmatch(r"[\w·・'’()（） -]{1,64}", value):
        return value.strip()
    return ""


def public_copilot_error(data: dict) -> dict:
    """Keep only a display name or stage, before publishing even the raw event."""
    kind = _setup_kind(data)
    if not kind:
        return data
    key, _ = _SETUP_ERRORS[kind]
    value = _setup_value(data, key)
    clean = {k: data[k] for k in ("taskchain", "subtask", "what") if k in data}
    if "taskid" in data:
        clean["taskid"] = data["taskid"] if type(data["taskid"]) is int else None
    return {**clean, "details": {key: value} if value else {}}


def copilot_setup_message(data: dict) -> str:
    kind = _setup_kind(data)
    if not kind:
        return ""
    key, template = _SETUP_ERRORS[kind]
    value = _setup_value(data, key)
    return template.format(f"「{value}」" if value else "")


def missing_operators(log: MaaLogService, data: dict, raw: dict) -> bool:
    if data.get("why") != "OperatorMissing":
        return False
    subtask = _label(data.get("subtask")).split("::")[-1]
    if subtask != "BattleFormationTask":
        return False
    values = data.get("details")
    groups = values.get("opers") if isinstance(values, dict) else None
    if not isinstance(groups, dict) or not groups:
        return False
    rows = []
    for group, choices in groups.items():
        if not _label(group) or not isinstance(choices, list):
            continue
        names = []
        for item in choices[:16]:
            if isinstance(item, dict) and (name := _label(item.get("name"))):
                reason = _REASONS.get(_label(item.get("reason")), "待核对")
                names.append(f"{name}（{reason}）")
        if len(choices) > 16:
            names.append("…")
        rows.append(f"{_label(group)} → " + (" / ".join(names) or "无候选信息"))
        if len(rows) == 16:
            break
    if not rows:
        return False
    hint = "仅缺一组时可核对助战设置。" if len(groups) == 1 else "多组缺员，单个助战无法全部补齐。"
    if len(groups) > 16:
        rows.append("…")
    message = "\n".join(["自动编队缺员，每组需要一名可用干员", *rows, "请检查练度和「特别关注」标记。" + hint])
    log.append(message, color_key="ErrorLogBrush", weight="Bold", raw=raw)
    return True


def append_copilot_log(log: MaaLogService, what: str, values: dict, raw: dict, *, ignore: bool) -> bool:
    if what == "CopilotAction":
        doc = values.get("doc")
        if isinstance(doc, str) and doc.strip():
            color = _label(values.get("doc_color"))
            key = _DOC_COLORS.get(color.lower(), "MessageLogBrush")
            if color in ("MessageLogBrush", "WarningLogBrush", "ErrorLogBrush", "InfoLogBrush", "SuccessLogBrush"):
                key = color
            extra = {"doc_color": color} if re.fullmatch(r"#[a-fA-F0-9]{6}", color) else {}
            log.append(doc, color_key=key, raw={**raw, **extra})
        action = _label(values.get("action")) or "未知动作"
        target = _label(values.get("target"))
        step = _ACTIONS.get(action, action) + (f"（{target}）" if target else "")
        # BattleHelper::elapsed_time is a resettable stopwatch in ms, -1 if off.
        elapsed = values.get("elapsed_time")
        if isinstance(elapsed, str) and re.fullmatch(r"[0-9]{1,10}", elapsed):
            elapsed = int(elapsed)
        if type(elapsed) is int and 0 <= elapsed <= 2_147_483_647:
            step += f" · 计时器 {elapsed} ms"
        log.append(f"当前步骤：{step}", raw=raw)
        return True
    if what in ("CopilotPrecheckFile", "CopilotListLoadTaskFileSuccess"):
        check = what == "CopilotPrecheckFile"
        file = _filename(values.get("filename" if check else "file_name"))
        stage = _label(values.get("nav_name" if check else "stage_name"))
        status = "预检作业" if check else "作业解析成功"
        text = " · ".join(item for item in (status, stage, file) if item)
        log.append(text, color_key="InfoLogBrush", raw=raw)
        return True
    if what == "BattleFormationOperboxMatched":
        matches = values.get("matched_groups")
        rows = []
        for match in matches[:32] if isinstance(matches, list) else []:
            if isinstance(match, dict):
                group, name = _label(match.get("group_name")), _label(match.get("oper_name"))
                if group and name:
                    rows.append(f"{group} → {name}")
        if rows:
            log.append("核心编队预匹配\n" + "\n".join(rows), color_key="InfoLogBrush", raw=raw)
        return True
    if what == "BattleFormationOperbox1Unmatched":
        group, name = _label(values.get("group_name")), _label(values.get("may_borrow_oper"))
        if group and name:
            log.append(f"{group} 需要助战，核心建议借用 {name}，实际人选以助战列表为准。",
                       color_key="WarningLogBrush", raw=raw)
        return True
    if what == "BattleFormationOperUnavailable":
        name = _label(values.get("oper_name")) or "未知干员"
        req = _label(values.get("requirement_type"))
        label = _REQUIREMENTS.get(req, "未知要求")
        warning = ignore and req in ("level", "module", "skill_level")
        hint = "（已启用忽略属性要求）" if warning else ""
        log.append(f"干员条件不满足：{name} · {label}{hint}",
                   color_key="WarningLogBrush" if warning else "ErrorLogBrush", raw=raw)
        return True
    return False
