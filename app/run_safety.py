"""One-shot approval at the execution boundary, never in a saved profile."""
from __future__ import annotations

import hashlib
import json
import secrets
import time
from typing import TYPE_CHECKING

from .queue_rules import inventory_allowance

if TYPE_CHECKING:
    from .models import AppendCall, Profile


class ConfirmationRequired(ValueError):
    def __init__(self, token: str, reasons: list[str]) -> None:
        super().__init__("请确认本次操作：\n" + "\n".join(reasons))
        self.token = token


def check_scheduled_profile(profile: Profile) -> None:
    # Reject at schedule creation and again *before* launching a container. The
    # runner checks the compiled calls once more in case the file changed meanwhile.
    for task in profile.tasks:
        if not task.enabled:
            continue
        if task.type == "Award" and (task.params.get("free_gacha") or task.params.get("recruit")):
            raise ValueError("定时配置不能包含每日免费单抽。")
        if (task.type == "Recruit" and task.params.get("enable", True) is not False
                and task.params.get("expedite", task.params.get("auto_expedited", False))):
            raise ValueError("定时配置不能包含自动加急公招，核心不限制加急许可用量。")
        if task.type == "Custom":
            names = str(task.params.get("task_names", task.params.get("custom_tasks", []))).casefold()
            if any(name in names for name in ("gacha", "freerecruit", "greenticket", "yellowticket")):
                raise ValueError("定时配置不能包含寻访或票据商店任务。")


def risk_reasons(calls: list[AppendCall]) -> list[str]:
    reasons = []
    for call in calls:
        p = call.params
        if call.type == "Fight":
            if p.get("stone"):
                reasons.append(f"理智作战允许消耗 {p['stone']} 颗至纯源石。")
            if str(p.get("stage", "")).lower().startswith("ssreopen"):
                reasons.append("SS 复刻将连续代理普通关卡，无固定关数上限，可能耗尽理智。")
        elif call.type == "Recruit" and p.get("enable", True) is not False:
            if any(str(x) == "6" for x in p.get("confirm", [])):
                reasons.append("公招将自动确认六星，可能错过手动选择标签的机会。")
            if p.get("expedite"):
                reasons.append("公招开启自动加急，核心不限制加急许可用量，可能超过招募次数。")
        elif call.type == "Award" and p.get("recruit"):
            reasons.append("领取奖励将尝试限定池每日免费单抽，禁止定时执行。")
        elif call.type == "DepotMaintain" and p.get("use_stone"):
            total = inventory_allowance(p, "stone")
            if total:
                reasons.append(f"库存保持允许消耗至多 {total} 颗至纯源石。")
        elif call.type == "Custom":
            names = p.get("task_names", [])
            if not isinstance(names, list) or any(not isinstance(n, str) for n in names):
                raise ValueError("自定义任务名必须是字符串列表。")
            for name in names:
                if "webgameupdate" in name.casefold():
                    raise ValueError("资源包识别仅允许通过开始唤醒运行。")
                for key, label in (("GreenTicket", "绿票商店"), ("YellowTicket", "黄票商店"),
                                   ("Gacha", "干员寻访"), ("FreeRecruit", "免费单抽")):
                    if key.casefold() in name.casefold():
                        reasons.append(f"将执行{label}，可能消耗现有票据或寻访资源。")
    return reasons


class RunApprovals:
    """Single event-loop owner. Bind a challenge to the *compiled* calls and target."""

    def __init__(self) -> None:
        self._pending: dict[str, tuple[float, bytes]] = {}

    def check(self, profile: Profile | None, calls: list[AppendCall], token: str = "", *,
              interactive: bool = False) -> None:
        reasons = risk_reasons(calls)
        if not reasons:
            return
        if not interactive:
            raise ValueError("高风险操作仅允许手动确认后运行：" + " ".join(reasons))
        payload = [profile.model_dump(mode="json") if profile else None,
                   [call.model_dump(mode="json") for call in calls]]
        binding = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).digest()
        now = time.monotonic()
        pending = self._pending.pop(token, None)
        if pending and pending[0] > now and pending[1] == binding:
            return
        while self._pending:
            first = next(iter(self._pending))
            if len(self._pending) < 128 and self._pending[first][0] > now:
                break
            del self._pending[first]
        challenge = secrets.token_urlsafe(24)
        self._pending[challenge] = now + 90, binding
        raise ConfirmationRequired(challenge, reasons)
