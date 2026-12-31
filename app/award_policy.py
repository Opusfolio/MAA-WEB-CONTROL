"""Award actions, monthly store selections and their native receipt boundaries."""

AWARD_LABELS: dict[str, str] = {
    "award": "日周任务",
    "mail": "邮件",
    "recruit": "免费单抽",
    "orundum": "幸运墙",
    "mining": "限时开采",
    "specialaccess": "赠送月卡",
    "signinevent": "限时签到",
}

AWARD_ENTRIES: dict[str, str] = {
    "AwardBegin": "award",
    "MailBegin": "mail",
    "RecruitingActivitiesBegin": "recruit",
    "OrundumActivitiesBegin": "orundum",
    "MiningActivitiesBegin": "mining",
    "SpecialAccessActivitiesBegin": "specialaccess",
    "SignInEventBegin": "signinevent",
}

_ALIASES = {"award": "daily", "recruit": "free_gacha", "mining": "limited_orundum", "specialaccess": "monthly_card"}

# Only AwardTask >= 6.24 can select individual items. Never substitute Custom.
MONTHLY_EXCHANGES = {
    "green_ticket_floor1": "绿票一层全部商品",
    "green_ticket_floor2_headhunting_permit": "绿票二层寻访凭证",
    "green_ticket_floor2_recruitment_permit": "绿票二层招聘许可",
    "yellow_ticket_headhunting_permit": "黄票寻访凭证",
    "yellow_ticket_module_data_block": "黄票模组数据块",
    "red_ticket_module_data_block": "红票模组数据块",
}


MONTHLY_NODES = {
    "green": "MonthlyGreenTicketFloor2",
    "yellow": "MonthlyYellowTicketSelected",
    "red": "MonthlyRedTicketYellowSelected",
}
MONTHLY_COMPLETED = {f"Monthly{store.title()}TicketCompleted": store for store in MONTHLY_NODES}


def monthly_groups(p: dict) -> dict[str, list[str]]:
    groups = {}
    for key, label in MONTHLY_EXCHANGES.items():
        value = p.get(key, False)
        if type(value) is not bool:
            raise ValueError(f"月度兑换的{label}开关必须是布尔值。")
        if value and p.get("enable") is not False:
            groups.setdefault(key.split("_", 1)[0], []).append(key)
    return groups


def monthly_risks(p: dict) -> list[str]:
    groups = monthly_groups(p)
    if not groups:
        return []
    items = "、".join(MONTHLY_EXCHANGES[k] for keys in groups.values() for k in keys)
    risks = [f"月度兑换将消耗凭证，请核对当前账号和商品（{items}）。"]
    if any(k.startswith("green_ticket_floor2") for k in groups.get("green", [])):
        risks.append("绿票二层须先买空一层，未勾选一层时不会代买。")
    if p.get("yellow_ticket_headhunting_permit"):
        risks.append("全套寻访凭证需 258 张黄票，单抽已售罄时需 190 张。余额不足时不购买，买空后才会兑换勾选的模组。")
    if p.get("yellow_ticket_module_data_block"):
        risks.append("模组数据块每个 20 张黄票，每月最多 4 个，余额不足时尽量兑换。")
    if "yellow" in groups:
        risks.append("黄票商店不保留余额。")
    if "red" in groups:
        risks.append("红票模组数据块每月最多 4 个，余额不足时尽量兑换。")
    return risks


def bind_monthly_reviews(calls, state: dict, month: str, messages: list[str], *, available: bool) -> None:
    """Filter only confirmed stores. Bind the reviewed game month to the one-shot approval."""
    requested = set()
    keep = []
    for call in calls:
        p = call.params
        if call.type == "Award" and (groups := monthly_groups(p)):
            if not available:
                raise ValueError("月度兑换需要可用的执行记录，请先核实本月兑换情况。")
            if requested.intersection(groups):
                raise ValueError("队列中同一票据商店只能出现一次，请合并月度兑换选项。")
            requested.update(groups)
            for store, keys in groups.items():
                if state.get("monthly_exchanges", {}).get(store) == {"month": month, "items": keys}:
                    messages.append("本月已收到商店完成回执，跳过" + "、".join(MONTHLY_EXCHANGES[k] for k in keys) + "。")
                    for key in keys:
                        p.pop(key)
            if monthly_groups(p):
                p["_monthly_review"] = month
            elif not any(p.get(key) for key in AWARD_LABELS):
                continue
        keep.append(call)
    calls[:] = keep


def award_params(p: dict) -> dict:
    """Only missing keys use the web spelling or a default; never coerce a switch."""
    if not isinstance(p, dict):
        raise ValueError("领取奖励参数必须是对象。")
    result = {key: True for keys in monthly_groups(p).values() for key in keys}
    for key, label in AWARD_LABELS.items():
        source = key if key in p else _ALIASES.get(key, key)
        value = p.get(source, key == "award")
        if type(value) is not bool:
            raise ValueError(f"领取奖励的{label}开关必须是布尔值。")
        result[key] = value
    if "enable" in p:
        if type(p["enable"]) is not bool:
            raise ValueError("领取奖励的任务开关必须是布尔值。")
        result["enable"] = p["enable"]
    if result.get("enable", True) and not any(result.get(key) for key in (*AWARD_LABELS, *MONTHLY_EXCHANGES)):
        raise ValueError("领取奖励请至少选择一项，或停用该任务。")
    return result
