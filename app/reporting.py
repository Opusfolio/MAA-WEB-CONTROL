"""Third-party reporting fields shared by Fight and Recruit."""
from typing import Any


SERVICES = (("penguin", "企鹅物流"), ("yituliu", "一图流"))
REPORT_TARGETS = {"ReportToPenguinStats": "企鹅物流", "ReportToYituliu": "一图流"}
_SKIP_REASONS = {
    "UnknownStage": "无法确定关卡",
    "NotThreeStars": "未确认三星通关",
    "UnknownTimes": "无法识别作战次数",
    "UnknownDropType": "无法识别掉落类型",
    "UnknownDrops": "无法识别掉落物品",
}
_DROP_FAILURES = {
    "RecognizeDrops": "掉落识别失败，本次统计可能不完整。请检查结算截图和资源版本。",
    "CheckStageValid": "当前关卡没有常规奖励。请检查选关，确认是否误选了无掉落关卡。",
}


def public_drop_error(data: dict) -> dict:
    """Only publish known routing fields and reason codes, never a report payload."""
    name = data.get("subtask")
    if not isinstance(name, str) or name not in REPORT_TARGETS and name not in _DROP_FAILURES:
        return data
    safe = {"subtask": name}
    if "taskid" in data:
        safe["taskid"] = data["taskid"] if type(data["taskid"]) is int else None
    if "taskchain" in data:
        safe["taskchain"] = data["taskchain"] if data["taskchain"] in ("Fight", "Recruit") else "Other"
    why = data.get("why")
    if isinstance(why, str) and why in _SKIP_REASONS:
        safe["why"] = why
    return safe


def drop_notice(data: dict) -> tuple[str, str] | None:
    name = data.get("subtask")
    if not isinstance(name, str) or data.get("taskchain") not in (None, "", "Fight", "Recruit"):
        return None
    if name in REPORT_TARGETS:
        reason = _SKIP_REASONS.get(str(data.get("why")), "核心未提供可用原因")
        return f"{REPORT_TARGETS[name]}上报已跳过，{reason}。", "warning"
    if name in _DROP_FAILURES and data.get("taskchain") != "Recruit":
        return _DROP_FAILURES[name], "error"
    return None


def compile_reporting(p: dict[str, Any]) -> dict[str, Any]:
    result = {}
    for name, label in SERVICES:
        flag, key = f"report_to_{name}", f"{name}_id"
        if flag not in p:
            continue
        value = p[flag]
        if type(value) not in (bool, int) or value not in (0, 1):
            raise ValueError(f"{label}上报开关必须是布尔值。")
        result[flag] = bool(value)
        if not value or p.get(key) is None:
            continue
        raw = p[key]
        if type(raw) not in (str, int):
            raise ValueError(f"请检查{label}上报 ID。")
        identifier = str(raw).strip()
        if identifier:
            result[key] = identifier
    return result


def reporting_summary(p: dict[str, Any]) -> str:
    labels = [label for name, label in SERVICES if p.get(f"report_to_{name}") is True]
    return " · 已开启上报 " + "、".join(labels) if labels else ""
