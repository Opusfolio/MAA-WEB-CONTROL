"""Chinese calendar labels for the Web tools. Never use translated text as a task name."""

_PREFIX = "Toolbox.MiniGame."
_CITY_TIP = "手动跳过教程对话并退出，回到右下角显示「加入赛事」的活动主页后开始。"
_GAMES = {
    "AT.ConversationRoom": ("AT-相谈室", "回到活动主页，确认右下角出现「开始营业」。"),
    "All.GreenGrass": ("争锋频道·青草城", _CITY_TIP),
    "All.HoneyFruit": ("争锋频道·蜜果城", _CITY_TIP),
    "All.IvyVine": ("争锋频道·绿藤城", _CITY_TIP),
    "InteractiveExhibition": ("奇象巡展·寻找未收录生物",
                              "将角色移到所选地图高级区草地的右下角。只有在草地上才能遇敌，发现未收录生物后请手动战斗。"),
    "OS": ("OS-喀兰贸易技术研发部", "在活动主页右下角看到「开始重建」后启动。"),
    "PF": ("阵地足球锦标赛", "先完成教程，在 PF-1 手动编队，只放入克洛丝。回到活动关卡页，点选 PF-1 后启动。"),
    "PV": ("PV-烟花筹委会", "第一关从活动页最左侧开始。其余关卡请先进入上一关再返回，校准位置后启动。"),
    "RMTR1": ("次生预案 RM-TR-1", "完成教程后进入前哨支点，将地图滑到最左侧。"),
    "RM1": ("次生预案 RM-1", "先在 RM-TR-1 积累资源并点满石材开采。特约任命维什戴尔，推荐精二、1 技能专三。"
            "满编 12 人，其余干员费用均须低于维什戴尔。各带一个生产模块，手动进关再退出，将 RM-1 移到屏幕中央。"),
    "TL.WartimePressCommittee": ("战时新闻委员会", "进入报纸选择页，确认能看到报纸名称和「开始组版」按钮。"),
    "AutoRaisePotential": ("自动提升潜能", "从干员列表开始。请先核对是否允许使用普通信物。"),
    "CursedRelic": ("刷傀影维多利亚皇冠", "在傀影肉鸽主菜单看到「探索」后开始。未命中会放弃本次探索。"),
    "MaterialSynthesis": ("缺口材料合成", "从培养缺料弹窗进入加工站合成页，再核对合成设置。"),
    "PixelPaint": ("像素画自动填色", "先进入游戏内的 24 × 24 像素画编辑页，再打开导入和预览。"),
    "Reclamation.Title": ("生息演算", ""),
    "SecretFront": ("隐秘战线", "请先完成教程，从选择小队页面开始。若已有存档，请自行决定是否保留。"),
    "SPA": ("卫戍协议", "在可以选择「极速模拟」的活动主页开始。"),
    "StrongholdProtocol": ("卫戍协议", ""),
    "Name.GreenTicketStore": ("绿票商店", "第一层全买，第二层兑换寻访凭证和招聘许可。"),
    "Name.RAStore": ("生息演算商店", "从活动商店页面开始。"),
    "Name.RedTicketStore": ("红票商店", "只兑换模组数据块，请先核对本月剩余额度和可用红票。"),
    "Name.SsStore": ("活动商店", "从活动商店页开始，不购买无限池商品。"),
    "Name.YellowTicketStore": ("黄票商店", ""),
}
_LABELS = {_PREFIX + name: label for name, (label, _) in _GAMES.items()}
_TIPS = {_PREFIX + name + ".Tip": tip for name, (_, tip) in _GAMES.items() if tip}


def game_text(value: str, display: str, display_key: str, tip: str, tip_key: str) -> tuple[str, str]:
    # ToolboxViewModel resolves a dedicated tip first, then inline text, then the conventional key.
    label = _LABELS.get(display_key) or display or value
    return label, _TIPS.get(tip_key) or tip or _TIPS.get(display_key + ".Tip") or ""
