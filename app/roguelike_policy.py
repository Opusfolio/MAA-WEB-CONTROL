"""Compile the effective v6.23.5 Roguelike parameters, not the editor's whole draft."""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable

INT_MAX = 2_147_483_647
THEMES = {"Phantom": "傀影", "Mizuki": "水月", "Sami": "萨米", "Sarkaz": "萨卡兹",
          "JieGarden": "界园", "BlackFlow": "黑流树海"}
DIFFICULTY = dict(Phantom=15, Mizuki=18, Sami=15, Sarkaz=18, JieGarden=18, BlackFlow=16)
MODES = {0: "刷等级", 1: "刷源石锭", 4: "刷开局", 5: "刷坍缩范式", 6: "刷月度小队", 7: "刷深入调查",
         10001: "快速通过第一层", 20001: "刷常乐节点", 30001: "刷襁褓动物", 30003: "黑流树海刷开局"}
SPECIAL = {5: "Sami", 10001: "Sarkaz", 20001: "JieGarden", 30001: "BlackFlow", 30003: "BlackFlow"}
ANIMAL_NAMES = {
    "swaddled_cat": "襁褓猫", "swaddled_dog": "襁褓犬",
    "swaddled_cerberus": "襁褓三头犬", "swaddled_feathered_serpent": "襁褓羽蛇",
}
ANIMALS = tuple(ANIMAL_NAMES)
# In native filter bit order. Utopia priority uses the same keys in user order.
REWARD_LABELS = {
    "unnumbered_item": "未编号物", "survey_advance": "调查预付款", "space_lease": "空间租赁",
    "regression_compensation": "退行补偿", "forest_ride": "林间代步", "nest_parasitism": "巢寄生",
    "pegasus": "襁褓天马", "hippogriff": "襁褓骏鹰", "dragon": "襁褓巨龙",
    "hydra": "襁褓九头蛇", "bai_ze": "襁褓白泽", "golden_crow": "襁褓金乌",
}
REWARDS = tuple(REWARD_LABELS)
ROUTES = {"ending1": "第一结局", "ending2": "第二结局", "ending3": "第三结局", "burn": "快速刷分",
          "burn_with_investment": "刷分并投资"}
AWARDS = {"hot_water": ("热水壶", "热水"), "shield": ("护盾", "盾"), "ingot": ("源石锭",),
          "hope": ("希望",), "random": ("随机",), "key": ("钥匙",), "dice": ("骰子",),
          "ideas": ("思绪", "构想"), "ticket": ("票券", "入场券")}


def _number(value, label: str, low: int = 0, high: int = INT_MAX) -> int:
    if isinstance(value, str) and re.fullmatch(r"-?[0-9]{1,10}", value.strip()):
        value = int(value.strip())
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"肉鸽{label}须为 {low}–{high} 的整数。")
    return value


def _bool(value) -> bool:
    if type(value) is not bool:
        raise ValueError("肉鸽开关须为布尔值。")
    return value


def _text(value) -> str:
    if (not isinstance(value, str) or len(value) > 100
            or re.search(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]", value)):
        raise ValueError("肉鸽名称或目标应为不含控制字符的简短文本。")
    return value.strip()


def _list(value) -> list[str]:
    if isinstance(value, str):
        value = re.split(r"[,;，；、\r\n]+", value)
    if not isinstance(value, list) or len(value) > 100:
        raise ValueError("肉鸽目标列表格式无效或超过 100 项。")
    return list(dict.fromkeys(item for v in value if (item := _text(v))))


def _roles(value) -> str:
    return re.split(r"[（(]", _text(value), maxsplit=1)[0].strip()


def _mode(p: dict, theme: str) -> int:
    if "mode" in p:
        mode = _number(p["mode"], "策略编号", 0, 30003)
    else:
        label = re.split(r"[,，]", _text(p.get("strategy", "刷等级")), maxsplit=1)[0].strip()
        mode = next((i for i, name in MODES.items() if label == name), None)
    if mode not in MODES:
        raise ValueError("自动肉鸽策略无效或已移除，请重新选择。")
    if mode in SPECIAL and SPECIAL[mode] != theme:
        raise ValueError(f"肉鸽{MODES[mode]}仅支持 {THEMES[SPECIAL[mode]]}（{SPECIAL[mode]}）主题。")
    if theme == "BlackFlow" and mode not in (0, 1, 30001, 30003):
        raise ValueError("黑流树海仅支持刷等级、刷源石锭、刷襁褓动物或黑流树海刷开局。")
    return mode


def _difficulty(value, theme: str) -> int:
    value = value.strip() if isinstance(value, str) else value
    if isinstance(value, str) and re.fullmatch(r"MAX(?:\s*\([0-9]{1,2}\))?", value):
        return INT_MAX
    if value in ("不切换 (-1)", "不切换", "当前 (-1)"):
        return -1
    if value in ("MIN (0)", "MIN"):
        return 0
    if type(value) in (int, str) and value in (INT_MAX, str(INT_MAX)):
        return INT_MAX
    return _number(value, "难度", -1, DIFFICULTY[theme])


def _operators(value) -> list[dict]:
    if not isinstance(value, list) or len(value) > 3:
        raise ValueError("开局干员最多三位，必须是列表。")
    result = []
    for row in value:
        if not isinstance(row, dict) or not (name := _text(row.get("name"))):
            raise ValueError("开局干员须填写中文姓名，不可留空。")
        if any(prev["name"] == name for prev in result):
            raise ValueError("开局干员不能重复。")
        result.append({"name": name, "use_support": _bool(row.get("use_support", False))})
    return result


def _opening(p: dict, result: dict) -> None:
    # The presence of an array, even [], overrides the legacy single operator.
    if result["mode"] == 6:
        return
    if "squad" in p:
        result["squad"] = _text(p["squad"])
    if "roles" in p:
        result["roles"] = _roles(p["roles"])
    if "core_char_list" in p:
        result["core_char_list"] = _operators(p["core_char_list"])
    elif "core_char" in p or "operator" in p:
        result["core_char"] = _text(p.get("core_char", p.get("operator")))
        result["use_support"] = _bool(p.get("use_support", p.get("use_support_unit", False)))
    if "use_nonfriend_support" in p:
        result["use_nonfriend_support"] = _bool(p["use_nonfriend_support"])
    if result["mode"] in (4, 30003) and (squad := _text(p.get("collectible_mode_squad", ""))):
        result["collectible_mode_squad"] = squad


def _verify_roles(result: dict, operators: Iterable[dict]) -> None:
    roles: dict[str, set[str]] = {}
    for oper in operators:
        roles.setdefault(oper["name"], set()).add(oper["role"])
    for key in ("core_char_list", "collectible_mode_core_char_list"):
        used = set()
        for char in result.get(key, []):
            known = roles.get(char["name"], set())
            # Do not guess the profession of an ambiguous or unavailable name.
            if len(known) == 1:
                if used & known:
                    raise ValueError("开局干员职业不能重复。")
                used.update(known)


def _collectible(p: dict, result: dict) -> None:
    elite = _bool(p.get("start_with_elite_two", False))
    only = _bool(p.get("only_start_with_elite_two", False))
    result.update(start_with_elite_two=elite, only_start_with_elite_two=elite and only)
    first = result.get("core_char_list") or []
    if elite and (first[0]["use_support"] if first else result.get("core_char") and result.get("use_support")):
        raise ValueError("第一顺位借助战不能与凹精二直升同时启用。")
    if "collectible_mode_shopping" in p:
        result["collectible_mode_shopping"] = _bool(p["collectible_mode_shopping"])
    if "collectible_mode_start_list" in p:
        awards = p["collectible_mode_start_list"]
        if not isinstance(awards, dict):
            awards = dict.fromkeys(_list(awards), True)
        options = {}
        for name, aliases in AWARDS.items():
            for key in (name, *aliases):
                if key in awards:
                    options[name] = _bool(awards[key])
                    break
        result["collectible_mode_start_list"] = options
    if result["theme"] == "Sami":
        plate = p.get("first_floor_foldartal", p.get("sami_first_floor_foldartal", False))
        name = _text(plate) if isinstance(plate, str) else _text(p.get("first_floor_foldartal_name", "")) if _bool(plate) else ""
        if name:
            result["first_floor_foldartal"] = name
        plates = _list(p.get("start_foldartal_list", p.get("first_floor_foldartals", p.get("sami_first_floor_foldartals", []))))
        if plates:
            result["start_foldartal_list"] = plates


def _blackflow(p: dict, out: dict) -> None:
    mode = out["mode"]
    fast = mode in (0, 30003) and _bool(p.get("blackflow_fast_pass", False))
    if mode == 1:
        out["blackflow_strategy"] = "investment"
    elif mode == 30001:
        animal = p.get("blackflow_cultivation_target", ANIMALS[0])
        if animal not in ANIMALS:
            raise ValueError("黑流树海的襁褓动物目标无效。")
        out.update(blackflow_strategy="baby_animal", blackflow_cultivation_target=animal)
    elif mode == 0 and not fast:
        strategy = _text(p.get("blackflow_strategy", "ending1"))
        if strategy not in ROUTES:
            raise ValueError("黑流树海刷等级策略无效。")
        if strategy == "burn_with_investment" and not out["investment_enabled"]:
            raise ValueError("刷分并投资须显式开启投资，或改用快速刷分。")
        out["blackflow_strategy"] = strategy
    elif mode == 30003:
        animals = p.get("blackflow_start_animals", [])
        if not isinstance(animals, list) or len(animals) > 2 or any(a not in ANIMALS for a in animals):
            raise ValueError("开局动物最多两只，须为猫、犬、三头犬或羽蛇。")
        if animals.count(ANIMALS[-1]) > 1:
            raise ValueError("开局最多携带一只羽蛇。")
        mask = _number(p.get("blackflow_start_rewards", 0), "开局奖励", 0, 4095)
        # A serpent-only request must not silently become 'accept anything'.
        if ANIMALS[-1] not in animals and mask and not mask & 63:
            raise ValueError("只选羽蛇专属奖励时，请先在准备局要求一只羽蛇。")
        out.update(blackflow_start_animals=list(animals), blackflow_start_rewards=mask)
        if _bool(p.get("blackflow_start_utopia", False)):
            if out["difficulty"] < 6:
                raise ValueError("凹实托邦的目标难度必须至少为 6。")
            priority = p.get("blackflow_start_reward_priority")
            if (not isinstance(priority, list) or not 1 <= len(priority) <= len(REWARDS)
                    or any(v not in REWARDS for v in priority) or len(set(priority)) != len(priority)):
                raise ValueError("凹实托邦需要非空、不重复的奖励优先级。")
            out.update(blackflow_start_utopia=True, blackflow_start_reward_priority=list(priority))
        if not fast:
            if roles := _roles(p.get("collectible_mode_roles", "")):
                out["collectible_mode_roles"] = roles
            if p.get("collectible_mode_core_char_list") is not None:
                out["collectible_mode_core_char_list"] = _operators(p["collectible_mode_core_char_list"])
    if fast:
        prefix = "collectible_mode_" if mode == 30003 else ""
        out[prefix + "squad"] = "特勤分队"
        out[prefix + "roles"] = "稳扎稳打"
        out[prefix + "core_char_list"] = [{"name": "机械师", "use_support": False}]
        if not prefix:
            out.pop("core_char", None)
            out.pop("use_support", None)


def investment_limit(p: dict) -> int:
    return _number(p.get("investments_count", p.get("invest_count", 0)), "最大投资次数")


def compile_roguelike(p: dict, *, client: str = "Official", operators: Callable[[], Iterable[dict]] | None = None,
                      warn: Callable[[str], None] | None = None) -> dict:
    if not isinstance(p, dict):
        raise ValueError("自动肉鸽参数必须是对象。")
    label = _text(p.get("theme", "Phantom"))
    theme = next((key for key, name in THEMES.items() if label in (key, name)), None)
    if theme is None:
        raise ValueError("自动肉鸽主题无效，请重新选择。")
    if theme == "BlackFlow" and client == "YoStarKR":
        if p.get("kr_blackflow_enabled") is not True:
            raise ValueError("黑流树海默认支持官服和 B 服。韩服请在常规设置中启用韩服黑流树海（实验性）。")
        if warn:
            warn("韩服黑流树海为实验性功能，请先观察一次探索并核对识别与路线。")
    elif theme == "BlackFlow" and client not in ("Official", "Bilibili"):
        raise ValueError("黑流树海支持官服、B 服和实验性韩服，当前区服暂不支持。")
    mode = _mode(p, theme)
    out = dict(theme=theme, mode=mode, difficulty=_difficulty(p.get("difficulty", -1), theme),
               starts_count=_number(p.get("starts_count", 1), "开始探索次数"),
               investment_enabled=_bool(p.get("investment_enabled", False)))
    if "enable" in p:
        out["enable"] = _bool(p["enable"])
    if warn and ("starts_count" not in p or "investment_enabled" not in p):
        warn("旧肉鸽配置缺少次数或投资开关，缺失的值分别按探索 1 次、关闭投资处理。")
    count = investment_limit(p)
    if count:  # In this Web UI zero has always meant 'no investment count limit'.
        out["investments_count"] = count
    for key, alias in (("stop_at_max_level", "stop_when_level_max"), ("stop_at_final_boss", "stop_at_final_boss"),
                       ("stop_when_investment_full", "stop_when_deposit_full"),
                       ("investment_with_more_score", "invest_with_more_score")):
        if key in p or alias in p:
            out[key] = _bool(p.get(key, p.get(alias)))
    _opening(p, out)
    if mode == 4:
        _collectible(p, out)
    if theme == "BlackFlow":
        _blackflow(p, out)
    if operators and (out.get("core_char_list") or out.get("collectible_mode_core_char_list")):
        _verify_roles(out, operators())
    if mode == 20001:
        target = p.get("find_playTime_target", 1)
        out["find_playTime_target"] = 1 if target is True else _number(target, "常乐节点", 1, 3)
    if theme == "Mizuki" and "refresh_trader_with_dice" in p:
        out["refresh_trader_with_dice"] = _bool(p["refresh_trader_with_dice"])
    if theme == "Sami":
        for key in ("use_foldartal", "check_collapsal_paradigms", "double_check_collapsal_paradigms"):
            if key in p:
                out[key] = _bool(p[key])
    if "expected_collapsal_paradigms" in p and (theme == "Sami" or "theme" not in p):
        values = _list(p["expected_collapsal_paradigms"])
        if values:
            out["expected_collapsal_paradigms"] = values
    if mode == 5 and not out.get("check_collapsal_paradigms", True):
        raise ValueError("刷坍缩范式必须启用范式检测。")
    for key in {6: ("monthly_squad_auto_iterate", "monthly_squad_check_comms"),
                7: ("deep_exploration_auto_iterate",)}.get(mode, ()):
        if key in p:
            out[key] = _bool(p[key])
    seed = p.get("start_with_seed", False)
    if not isinstance(seed, str):
        seed = p.get("seed", "") if _bool(seed) else ""
    if seed := _text(seed):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", seed) or seed.casefold() in ("true", "false"):
            raise ValueError("请检查肉鸽种子，仅支持 1–64 位英文字母、数字、下划线或短横线。")
        # The native input plugin does not enforce the supported combinations itself.
        if theme == "Sarkaz" and mode == 1 and out.get("squad") in ("点刺成锭分队", "后勤分队"):
            out["start_with_seed"] = seed
        elif warn:
            warn("固定种子仅用于萨卡兹刷源石锭的点刺成锭或后勤分队，本次不输入种子。")
    return out


def describe_roguelike(p: dict, warnings: list[str]) -> str:
    """Public projection: no free-text operator, seed, squad or recognition content."""
    theme, mode = p["theme"], p["mode"]
    difficulty = {-1: "不切换", INT_MAX: "已解锁最高"}.get(p["difficulty"], str(p["difficulty"]))
    parts = [THEMES[theme], MODES[mode], f"难度 {difficulty}", f"开始探索上限 {p['starts_count']} 次"]
    if p["investment_enabled"]:
        limit = p.get("investments_count", INT_MAX)
        parts.append("源石锭投资不设次数上限" if limit == INT_MAX else f"源石锭投资上限 {limit} 次")
        if p.get("stop_when_investment_full"):
            parts.append("投资满后停止")
        if mode == 1 and p.get("investment_with_more_score"):
            parts.append("投资后尝试购物")
    else:
        parts.append("不投资")
        if mode == 1:
            warnings.append("刷源石锭策略未开启投资，仍可能开始探索、在局内购物。")
    if p.get("stop_at_final_boss"):
        if theme == "Phantom":
            warnings.append("傀影主题不支持在第五层首领前停止。")
        else:
            parts.append("第五层首领前停止")
    if p.get("stop_at_max_level"):
        parts.append("满级后停止")
    if p.get("start_with_seed"):
        parts.append("指定种子")
    if p.get("core_char_list") or p.get("core_char"):
        opening = p.get("core_char_list") or [p]
        parts.append(f"开局指定 {len(opening)} 位，其中助战 {sum(bool(x.get('use_support')) for x in opening)} 位")
    if theme == "BlackFlow" and mode == 0:
        parts.append(ROUTES.get(p.get("blackflow_strategy"), "机械师快速飞三层"))
    if mode == 30003:
        mask = p["blackflow_start_rewards"]
        if ANIMALS[-1] not in p["blackflow_start_animals"] and mask > 63:
            warnings.append("准备局未要求羽蛇，忽略羽蛇专属奖励的命中条件。")
            mask &= 63
        animals = p["blackflow_start_animals"]
        names = "、".join(ANIMAL_NAMES[a] for a in animals)
        parts.append(f"准备局动物 {len(animals)} 只（{names}）" if animals else "准备局不指定动物")
        matches = [label for i, label in enumerate(REWARD_LABELS.values()) if mask & (1 << i)]
        parts.append(f"目标局奖励 {len(matches)} 项，命中任一项（{'、'.join(matches)}）" if matches else "不限奖励")
        if p.get("blackflow_start_utopia"):
            priority = " → ".join(REWARD_LABELS[key] for key in p["blackflow_start_reward_priority"])
            parts.append(f"凹第一层实托邦，按顺序选卡（{priority}）")
        else:
            parts.append("在支援页保留目标局")
    if mode == 30001:
        target = p["blackflow_cultivation_target"]
        parts.append("培育目标 " + ANIMAL_NAMES[target])
        if target in ("swaddled_cerberus", "swaddled_feathered_serpent"):
            parts.append("需通过前两层，使用第三层培育策略")
    if mode == 4:
        if p.get("start_with_elite_two"):
            parts.append("只凹精二直升" if p.get("only_start_with_elite_two") else "同时凹精二直升")
        if p.get("start_foldartal_list") and p.get("squad") != "生活至上分队":
            warnings.append("凹开局密文板需要生活至上分队，否则可能无法达成。")
        if p.get("collectible_mode_start_list", {}).get("random"):
            warnings.append("随机收藏品可能消耗全部局内源石锭。")
    if mode in (4, 30003) and not p.get("only_start_with_elite_two"):
        warnings.append("凹开局可能反复放弃并重新探索；准备局和目标局均计入开始次数，一次探索可能只够准备局。")
    if mode == 5:
        parts.append(f"范式目标 {len(p['expected_collapsal_paradigms'])} 项" if p.get("expected_collapsal_paradigms") else "使用核心稀有范式目标")
    if mode == 6:
        parts.append("游戏预设小队，忽略自选开局")
    if mode == 20001:
        parts.append(("令", "黍", "年")[p["find_playTime_target"] - 1] + "的常乐节点")
    return " · ".join(parts)
