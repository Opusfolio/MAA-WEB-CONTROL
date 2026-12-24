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


def award_params(p: dict) -> dict:
    """Only missing keys use the web spelling or a default; never coerce a switch."""
    if not isinstance(p, dict):
        raise ValueError("领取奖励参数必须是对象。")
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
