"""Award's seven switches and ProcessTask entry points, in core execution order."""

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

# dev-v2 fields absent from the supported 6.23.x AwardTask. Never emulate
# an item-specific purchase with a legacy whole-store Custom chain.
MONTHLY_EXCHANGES = {
    "green_ticket_floor1": "绿票一层全部商品",
    "green_ticket_floor2_headhunting_permit": "绿票二层寻访凭证",
    "green_ticket_floor2_recruitment_permit": "绿票二层招聘许可",
    "yellow_ticket_headhunting_permit": "黄票寻访凭证",
    "yellow_ticket_module_data_block": "黄票模组数据块",
    "red_ticket_module_data_block": "红票模组数据块",
}


def check_monthly_exchanges(p: dict) -> None:
    for key, label in MONTHLY_EXCHANGES.items():
        value = p.get(key, False)
        if type(value) is not bool:
            raise ValueError(f"月度兑换的{label}开关必须是布尔值。")
        if value:
            raise ValueError(f"当前 Web 版尚不支持月度兑换（{label}）。请在领取奖励中清除月度兑换设置后再运行。")


def award_params(p: dict) -> dict:
    """Only missing keys use the web spelling or a default; never coerce a switch."""
    if not isinstance(p, dict):
        raise ValueError("领取奖励参数必须是对象。")
    check_monthly_exchanges(p)
    result = {}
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
    if result.get("enable", True) and not any(result[key] for key in AWARD_LABELS):
        raise ValueError("领取奖励请至少选择一项，或停用该任务。")
    return result
