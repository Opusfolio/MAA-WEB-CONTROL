"""Format the v6.23.5 workshop and operator scan events for the Web log."""
from typing import Any

from .logs import MaaLogService


_FAILURES = {
    "insufficient_resources": "缺少原料或达到本次处理上限",
    "operator_unavailable": "未找到心情充足的加工站干员",
    "unsupported": "无法识别材料或配方",
    "navigation_failed": "未能识别或操作加工站页面",
    "cancelled": "任务已取消",
}

_MATERIAL_STEPS = {
    "MaterialSynthesisMaterial", "MaterialSynthesisIngredient", "MaterialSynthesisIngredientUnavailable",
    "MaterialSynthesisOperator", "MaterialSynthesisCraft", "MaterialSynthesisReturn",
}


def _number(value: Any, minimum: int = 1, maximum: int = 2**31 - 1) -> bool:
    return type(value) is int and minimum <= value <= maximum


def _material_step(what: str, data: dict[str, Any]) -> tuple[str, str]:
    material = data.get("material")
    if not isinstance(material, str) or not material.strip() or len(material) > 100 or not material.isprintable():
        material = "当前材料"
    count, depth, slot = data.get("count"), data.get("depth"), data.get("ingredient")
    if what == "MaterialSynthesisMaterial" and _number(count) and _number(depth, 0, 7):
        return f"第 {depth + 1} 层配方，{material} 还需合成 {count} 个", "InfoLogBrush"
    if what == "MaterialSynthesisIngredient" and _number(slot, 1, 3):
        return f"正在补充 {material} 的第 {slot} 种原料", "InfoLogBrush"
    if what == "MaterialSynthesisIngredientUnavailable" and _number(slot, 1, 3):
        return f"{material} 的第 {slot} 种原料无法合成", "WarningLogBrush"
    if what == "MaterialSynthesisOperator":
        reason = data.get("reason")
        prefix = "干员心情不足，" if reason == "low_mood" else "工位空缺，" if reason == "missing" else ""
        return f"{prefix}正在为 {material} 选择加工站干员", "InfoLogBrush"
    if what == "MaterialSynthesisCraft" and _number(count, 1, 24):
        return f"正在合成 {material} × {count}", "InfoLogBrush"
    if what == "MaterialSynthesisReturn":
        return f"{material} 已满足需求，返回上级配方", "InfoLogBrush"
    return "无法读取材料合成进度", "WarningLogBrush"


def append_workshop_log(logs: MaaLogService, what: str, data: dict[str, Any], raw: dict[str, Any]) -> bool:
    if what == "MaterialSynthesisStart":
        logs.append("开始自动合成材料", color_key="InfoLogBrush", split_mode="Before", raw=raw)
        return True
    if what in _MATERIAL_STEPS:
        text, color = _material_step(what, data)
    elif what == "MaterialSynthesisCompleted":
        text, color = "材料合成完成", "SuccessLogBrush"
    elif what == "MaterialSynthesisFailed":
        result = data.get("result")
        reason = _FAILURES.get(result) if isinstance(result, str) else None
        text, color = f"材料合成已停止，{reason or '原因未知'}", "ErrorLogBrush"
    elif what in ("AutoRaisePotentialTotal", "AutoRaisePotentialProgress"):
        current, total, available = data.get("current"), data.get("total"), data.get("has_potential")
        if not _number(total, 1, 512):
            text, color = "无法读取升潜干员总数", "WarningLogBrush"
        elif what == "AutoRaisePotentialTotal":
            text, color = f"自动升潜，识别到 {total} 位待检查干员", "InfoLogBrush"
        elif not _number(current, 1, total) or type(available) is not bool:
            text, color = "无法读取升潜检查进度", "WarningLogBrush"
        else:
            # PotentialFound fires before the confirmation action. It is not a receipt.
            result = "发现可提升的潜能" if available else "暂无可提升的潜能"
            text = f"第 {current}/{total} 位干员，{result}"
            color = "SuccessLogBrush" if available else "TraceLogBrush"
    else:
        return False
    logs.append(text, color_key=color, raw=raw)
    return True
