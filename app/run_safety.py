"""One-shot approval at the execution boundary, never in a saved profile."""
from __future__ import annotations

import hashlib
import json
import secrets
import time
from typing import TYPE_CHECKING

from .award_policy import award_params, monthly_groups, monthly_risks
from .custom_policy import RED_MODULES, YELLOW_MODULES, YELLOW_PERMITS, check_custom_mode, custom_params
from .inventory import normalize_inventory_params
from .progression import compile_progression
from .queue_rules import inventory_allowance
from .resource_paths import normalize_client_type
from .roguelike_policy import compile_roguelike

if TYPE_CHECKING:
    from .models import AppendCall, Profile


# Custom may reference the Award draw entry or a prefixed subnode directly.
_DRAW_NODES = ("freerecruit", "recruitingactivities")
_STORE_NODES = {"greenticket": "绿票商店", "yellowticket": "黄票商店", "redticket": "红票商店"}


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
        # At schedule creation keep rejecting either spelling in the source,
        # even if a conflicting core key would currently shadow the UI key.
        if task.type == "Award":
            if monthly_groups(task.params):
                raise ValueError("定时配置不能包含月度兑换，请手动确认后运行。")
            if task.params.get("free_gacha") or task.params.get("recruit"):
                raise ValueError("定时配置不能包含每日免费单抽。")
        if task.type == "OperProgress" and task.params.get("enable") is not False:
            if any(plan.get("elite") == 2 for plan in compile_progression(task.params)["plans"]):
                raise ValueError("定时配置不能包含精二培养，可能使用采购凭证并操作制造站。")
        if task.type == "DepotMaintain" and task.params.get("enable") is not False:
            if inventory_allowance(normalize_inventory_params(task.params), "stone"):
                raise ValueError("定时库存保持不能使用源石，请关闭源石或改用手动确认。")
        if task.type == "Roguelike":
            p = compile_roguelike(task.params, client=normalize_client_type(profile.adb.client_type))
            if p.get("enable", True) and p["starts_count"] >= 99999:
                raise ValueError("定时肉鸽的探索次数须小于 99999，请改用有限次数。")
        if (task.type == "Recruit" and task.params.get("enable", True) is not False
                and task.params.get("expedite", task.params.get("auto_expedited", False))):
            raise ValueError("定时配置不能包含自动加急公招，核心不限制加急许可用量。")
        if task.type == "Custom":
            names = str(custom_params(task.params)["task_names"]).casefold()
            if any(name in names for name in ("gacha", *_DRAW_NODES, *_STORE_NODES)):
                raise ValueError("定时配置不能包含寻访或票据商店任务。")


def risk_reasons(calls: list[AppendCall]) -> list[str]:
    reasons = []
    draws = 0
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
        elif call.type == "Award":
            award = award_params(p)
            reasons.extend(monthly_risks(award))
            if award.get("enable", True) and award["recruit"]:
                draws += 1
        elif call.type == "Roguelike" and p.get("enable", True) and p.get("starts_count", 1) >= 99999:
            reasons.append(f"肉鸽最多开始探索 {p['starts_count']} 次，可能长时间占用设备。建议在手动队列临时限次。")
        elif call.type == "OperProgress" and p.get("enable", True):
            if any(plan.get("elite") == 2 for plan in p["plans"]):
                reasons.append("精二培养缺少双芯片时可能在凭证商店花费采购凭证、切换制造站产线。请确认材料与排班，执行后复核产线。")
        elif call.type == "DepotMaintain" and p.get("use_stone"):
            total = inventory_allowance(p, "stone")
            if total:
                reasons.append(f"库存保持允许消耗至多 {total} 颗至纯源石。")
        elif call.type == "Custom":
            check_custom_mode(p)
            names = p.get("task_names", [])
            if not isinstance(names, list) or any(not isinstance(n, str) for n in names):
                raise ValueError("自定义任务名必须是字符串列表。")
            for name in names:
                folded = name.casefold()
                if "webgameupdate" in folded:
                    raise ValueError("资源包识别仅允许通过开始唤醒运行。")
                if any(node in folded for node in _DRAW_NODES):
                    draws += 1
                if name == YELLOW_PERMITS:
                    reasons.append("黄票商店将兑换寻访凭证，请确认至少有 258 张黄票。")
                    continue
                if name == YELLOW_MODULES:
                    reasons.append("黄票商店将尽量兑换模组数据块，每个 20 张黄票，每月最多 4 个。")
                    continue
                if name == RED_MODULES:
                    reasons.append("红票商店将消耗采购凭证尽量兑换模组数据块，每月最多 4 个。请核对账号和余额，本次不写入领取奖励的月度记录。")
                    continue
                for key, label in (*_STORE_NODES.items(), ("gacha", "干员寻访")):
                    if key in folded:
                        reasons.append(f"将执行{label}，可能消耗现有票据或寻访资源。")
    if draws:
        reasons.append(f"队列含 {draws} 项限定池每日免费单抽（免费寻访），识别错误可能消耗寻访资源。"
                       "请核对免费次数；禁止定时和远控执行。")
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
