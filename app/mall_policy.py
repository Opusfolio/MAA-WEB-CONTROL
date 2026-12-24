"""Credit shop protocol, preflight and last-moment narrowing. No ledger writes."""
from __future__ import annotations

import re
from collections.abc import Callable
from typing import TYPE_CHECKING

from .fight_stages import UNLIMITED_TASK_TIMES, fight_for_day, fight_limit, select_stage
from .resource_paths import normalize_client_type

if TYPE_CHECKING:
    from .models import AppendCall


# WPF MallTaskUserControlModel appends these at dispatch, not when editing.
MALL_OPERATORS = {
    "Official": ("讯使", "嘉维尔", "坚雷"),
    "Bilibili": ("讯使", "嘉维尔", "坚雷"),
    "YoStarEN": ("Courier", "Gavial", "Dur-nar"),
    "YoStarJP": ("クーリエ", "ガヴィル", "ジュナー"),
    "YoStarKR": ("쿠리어", "가비알", "듀나"),
    "txwy": ("訊使", "嘉維爾", "堅雷"),
}
_FLAGS = {
    "visit_friends": (None, True), "shopping": (None, True), "credit_fight": (None, False),
    "force_shopping_if_credit_full": ("overflow_blacklist", False),
    "only_buy_discount": ("discount_only", False), "reserve_max_credit": ("stop_if_low", False),
    "visit_friends_once": ("visit_once", False), "credit_fight_once": ("mall_fight_once", False),
    "exclude_operators": (None, False), "enable": (None, True),
}
_LIMITS = {"visit_friends": "visit_once", "credit_fight": "mall_fight_once"}


def _words(value: object, label: str) -> list[str]:
    if isinstance(value, str):
        value = re.split(r"[;；,，]", value)
    if not isinstance(value, list) or not all(isinstance(part, str) for part in value):
        raise ValueError(f"信用购物{label}须为文本列表或用分号分隔的文字。")
    parts = [part.strip() for part in value if part.strip()]
    if len(parts) > 100 or any(len(word) > 64 or re.search(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]", word)
                               for word in parts):
        raise ValueError(f"信用购物{label}最多 100 项，每项最多 64 字，不能含控制字符或无效文字。")
    return parts


def compile_mall(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("信用收支参数必须是对象。")
    out = {}
    for key, (alias, fallback) in _FLAGS.items():
        value = raw.get(key, raw.get(alias, fallback) if alias else fallback)
        if type(value) is not bool:
            raise ValueError(f"信用收支开关 {key} 必须为布尔值。")
        out[key] = value
    formation = raw.get("formation_index", raw.get("select_formation", 0))
    if isinstance(formation, str) and re.fullmatch(r"0*[0-4]", formation.strip()):
        formation = int(formation.strip()[-1])
    if type(formation) is not int or not 0 <= formation <= 4:
        raise ValueError("信用作战编队应为当前编队（0）或第 1–4 编队。")
    out["formation_index"] = formation
    out["buy_first"] = _words(raw.get("buy_first", []), "优先清单")
    blocked = _words(raw.get("blacklist", []), "黑名单")
    if out.pop("exclude_operators"):
        operators = MALL_OPERATORS.get(normalize_client_type(raw.get("client_type")))
        if not operators:
            raise ValueError("无法识别信用商店区服，不能安全排除干员。")
        blocked.extend(operators)
    out["blacklist"] = list(dict.fromkeys(blocked))
    return out


def _uses_current(p: dict, normalize: Callable[[str], str]) -> bool:
    if p.get("enable") is False:
        return False
    if not p.get("stage"):
        return True
    if p["stage"] == "Annihilation" and p.get("custom_annihilation"):
        replacement = p.get("annihilation_stage", "")
        if not isinstance(replacement, str) or (replacement.strip() and not normalize(replacement.strip())):
            return True
    if p.get("use_remaining_sanity_stage"):
        remaining = p.get("remaining_sanity_stage", "")
        return not isinstance(remaining, str) or not normalize(remaining.strip())
    return False


def guard_credit_fights(calls: list[AppendCall], excluded: list[dict], weekday: int,
                        availability: Callable[[], dict], normalize: Callable[[str], str],
                        report: Callable[[str], None] | None) -> None:
    """An isolated Mall run must not change the next enabled Fight's last stage."""
    shopping = [c for c in calls if c.type == "Mall" and c.params.get("credit_fight")
                and c.params.get("enable") is not False]
    if not shopping:
        return
    reason = ""
    if any(c.type == "Fight" and _uses_current(c.params, normalize) for c in calls):
        reason = "理智作战可能使用当前/上次关卡"
    else:
        for raw in excluded:
            if raw.get("enable") is False:
                continue
            try:
                p = fight_for_day(raw, weekday)
                if (p is not None and fight_limit(p, UNLIMITED_TASK_TIMES) != 0 and select_stage(p, availability(), normalize)
                        and _uses_current(p, normalize)):
                    reason = "本次范围外的已启用作战可能使用当前/上次关卡"
                    break
            except ValueError:
                reason = "无法判断范围外已启用作战的关卡"
                break
    if reason:
        for call in shopping:
            call.params["credit_fight"] = False
        if report:
            report(f"{reason}，本次跳过信用作战 OF-1，避免改变上次关卡。")


def has_daily_limit(p: dict) -> bool:
    return p.get("enable") is not False and any(
        p.get(key, key == "visit_friends") and p.get(key + "_once", p.get(alias)) for key, alias in _LIMITS.items()
    )


def daily_for(state: dict, day: str) -> dict:
    records = state.get("daily", {})
    record = records.get(day, {}) if isinstance(records, dict) else None
    if not isinstance(record, dict) or any(type(record.get(key, False)) is not bool for key in _LIMITS):
        raise ValueError("信用限次记录损坏，请先核对执行记录。")
    return record


def mall_params(params: dict, daily: dict, *, day: str = "") -> dict:
    result = params.copy()
    review = result.pop("_mall_review", {})
    for flag, alias in _LIMITS.items():
        legacy = result.pop(alias, False)
        once = result.pop(flag + "_once", legacy)
        if once and (daily.get(flag) or flag in review.get("blocked", ())):
            result[flag] = False
    # A new day may select a different stage. Never expand a reviewed queue or
    # change the last stage because an earlier job ran across a server reset.
    if day and review.get("day", day) != day and result.get("credit_fight"):
        result["credit_fight"] = False
    return result


def bind_mall_reviews(calls: list[AppendCall], state: dict, day: str, *, available: bool) -> None:
    for call in calls:
        p = call.params
        if call.type != "Mall" or p.get("enable") is False:
            continue
        if has_daily_limit(p) and not available:
            raise ValueError("信用每日限次记录不可用，请先核对执行记录。")
        # Unlimited actions also produce receipts. Reject malformed records
        # before dispatch, instead of discovering them after a real action.
        if p.get("credit_fight") or p.get("visit_friends", True):
            daily = daily_for(state, day)
            if p.get("credit_fight") or has_daily_limit(p):
                blocked = [key for key in _LIMITS if p.get(key + "_once") and daily.get(key)]
                p["_mall_review"] = {"day": day, "blocked": blocked}
