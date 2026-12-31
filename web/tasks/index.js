const TASK_TYPES = [
  "StartUp", "Recruit", "Infrast", "Fight", "Custom", "Mall",
  "Award", "Roguelike", "Reclamation", "OperProgress", "DepotMaintain", "SwitchTheme", "CloseDown", "UserDataUpdate"
];

const TASK_NAMES = {
  StartUp: "开始唤醒",
  Recruit: "自动公招",
  Infrast: "基建换班",
  Fight: "理智作战",
  Custom: "自定义任务",
  Mall: "信用收支",
  Award: "领取奖励",
  Roguelike: "自动肉鸽",
  Reclamation: "生息演算",
  OperProgress: "干员培养",
  DepotMaintain: "库存保持",
  SwitchTheme: "更换主题",
  CloseDown: "关闭游戏",
  UserDataUpdate: "更新数据"
};

const NO_ADVANCED_TASKS = new Set(["Award", "OperProgress", "DepotMaintain", "SwitchTheme", "CloseDown", "UserDataUpdate"]);
const REPLACE_COLLECTED_PARAM_TASKS = new Set(["CloseDown", "Reclamation", "Custom"]);
const STARTUP_CLIENT_TYPES = [
  { label: "官服", value: "Official" },
  { label: "Bilibili服", value: "Bilibili" },
  { label: "国际服 (YostarEN)", value: "YoStarEN" },
  { label: "日服 (YostarJP)", value: "YoStarJP" },
  { label: "韩服 (YostarKR)", value: "YoStarKR" },
  { label: "繁中服 (txwy)", value: "txwy" }
];
const CONNECTION_PRESETS = ["通用模式", "ModifiedADB"];
const TOUCH_MODES = ["Minitouch（默认）", "MaaTouch（实验功能）", "ADB Input（不推荐使用）"];
const TOUCH_MODE_LABELS = new Map([["minitouch", TOUCH_MODES[0]], ["maatouch", TOUCH_MODES[1]], ["adb", TOUCH_MODES[2]]]);
const LEGACY_TOUCH_MODES = new Set(["maaframework", "maaframework（实验功能）", "maafwadb", "maafwadb（实验功能）", "3"]);

function legacyTouchMode(value) {
  return LEGACY_TOUCH_MODES.has(String(value ?? "").trim().toLowerCase());
}

function touchModeLabel(value) {
  const text = String(value ?? "").trim();
  if (!text || legacyTouchMode(text)) return TOUCH_MODES[0];
  const key = text.toLowerCase();
  return TOUCH_MODE_LABELS.get(key) || TOUCH_MODES.find(label => label.toLowerCase() === key) || text;
}

function deploymentPauseNote(mode, enabled) {
  const touch = touchModeLabel(mode);
  if (touch === TOUCH_MODES[2]) return enabled
    ? "已保留划火柴模式，但 ADB Input 不支持暂停部署。可切换到 Minitouch 或 MaaTouch，也可在运行设置中关闭此项。"
    : "ADB Input 不支持暂停部署。请先在连接设置中选择 Minitouch 或 MaaTouch。";
  if (!enabled) return "";
  if (touch === TOUCH_MODES[0]) return "Minitouch 暂停部署依赖核心连接配置中的 pressEsc 命令。";
  if (touch === TOUCH_MODES[1]) return "MaaTouch 使用自身的按键通道请求暂停部署。";
  return "当前触控模式的暂停部署支持情况未知。";
}

function confirmTouchMode(target, previous) {
  if (target.value !== TOUCH_MODES[2] || previous === target.value) return true;
  if (window.confirm("ADB Input 仅建议在其他触控模式均无法使用时启用。滑动速度较慢，距离可能偏离，精确操作容易失败，且不支持划火柴模式的暂停部署。仍要切换吗？")) return true;
  target.value = previous;
  return false;
}
const INFRAST_MODES = ["常规模式", "队列轮换", "自定义基建配置"];
const DRONE_OPTIONS = ["不使用无人机", "贸易站-龙门币", "贸易站-合成玉", "制造站-经验书", "制造站-赤金", "制造站-源石碎片", "制造站-芯片组"];
const STAGE_OPTIONS = [
  { label: "当前/上次", value: "CurrentStage" },
  { label: "1-7", value: "1-7" },
  { label: "R8-11", value: "R8-11" },
  { label: "12-17-HARD", value: "12-17-HARD" },
  { label: "龙门币-6/5", value: "CE-6" },
  { label: "红票-5", value: "AP-5" },
  { label: "技能-5", value: "CA-5" },
  { label: "经验-6/5", value: "LS-6" },
  { label: "碳-5", value: "SK-5" },
  { label: "当期剿灭", value: "Annihilation" },
  { label: "切尔诺伯格", value: "Chernobog@Annihilation" },
  { label: "龙门外环", value: "LungmenOutskirts@Annihilation" },
  { label: "龙门市区", value: "LungmenDowntown@Annihilation" },
  { label: "奶/盾芯片", value: "PR-A-1" },
  { label: "奶/盾芯片组", value: "PR-A-2" },
  { label: "术/狙芯片", value: "PR-B-1" },
  { label: "术/狙芯片组", value: "PR-B-2" },
  { label: "先/辅芯片", value: "PR-C-1" },
  { label: "先/辅芯片组", value: "PR-C-2" },
  { label: "近/特芯片", value: "PR-D-1" },
  { label: "近/特芯片组", value: "PR-D-2" }
];
const DROP_OPTIONS = [{ label: "不选择", value: "" }];
const MEDICINE_EXPIRE_OPTIONS = ["24h", "48h", "72h", "96h", "120h", "144h", "168h"];
const ROGUELIKE_THEMES = ["傀影", "水月", "萨米", "萨卡兹", "界园", "黑流树海"];
const ROGUELIKE_STRATEGIES = ["刷等级，尽可能稳定地打更多层数", "刷源石锭，投资完成后自动退出", "刷开局，刷取热水壶或精二干员开局", "刷月度小队，尽可能稳定地打更多层数", "刷深入调查，尽可能稳定地打更多层数"];
const ROGUELIKE_THEME_STRATEGIES = {
  "萨米": ["刷坍缩范式，遇到非稀有坍缩范式后直接重开"],
  "界园": ["刷常乐节点，第一层进洞，找不到需要的节点就重开"]
};
const ROGUELIKE_COMMON_SQUADS = ["指挥分队", "后勤分队", "突击战术分队", "堡垒战术分队", "远程战术分队", "破坏战术分队", "高规格分队"];
const ROGUELIKE_THEME_SQUADS = {
  "黑流树海": ["特勤分队", "矛头分队", "高台突破分队", "地面突破分队", "本源研修分队", "文明开化分队", "开拓者分队", "多边贸易分队", "地质调查分队", "团结阵线分队", "踏足遍历分队"],
  "傀影": ["集群分队", "矛头分队", "研究分队"],
  "水月": ["集群分队", "矛头分队", "心胜于物分队", "物尽其用分队", "以人为本分队", "研究分队"],
  "萨米": ["集群分队", "矛头分队", "永恒狩猎分队", "生活至上分队", "科学主义分队", "特训分队"],
  "萨卡兹": ["集群分队", "矛头分队", "魂灵护送分队", "博闻广记分队", "蓝图测绘分队", "因地制宜分队", "异想天开分队", "点刺成锭分队", "拟态学者分队", "专业人士分队"],
  "界园": ["特勤分队", "高台突破分队", "地面突破分队", "游客分队", "司岁台分队", "天师府分队", "花团锦簇分队", "棋行险着分队", "岁影回音分队", "代理人分队", "知学分队", "商贾分队"]
};
const ROGUELIKE_SARKAZ_INVESTMENT_SQUADS = ["集群分队", "矛头分队", "博闻广记分队", "蓝图测绘分队", "点刺成锭分队", "拟态学者分队"];
const ROGUELIKE_BASE_ROLES = ["先手必胜（先锋、狙击、特种）", "稳扎稳打（重装、术师、狙击）", "取长补短（近卫、辅助、医疗）"];
const ROGUELIKE_JIEGARDEN_ROLES = ["灵活部署（先锋、辅助、特种）", "坚不可摧（重装、术师、医疗）"];
const ROGUELIKE_OPERATOR_OPTIONS = {
  "傀影": ["", "维什戴尔", "丰川祥子", "棘刺", "新约能天使", "蕾缪安", "圣聆初雪", "假日威龙陈", "焰影苇草", "乌尔比安", "圣约送葬人", "佩佩", "怒潮凛冬", "百炼嘉维尔", "海沫", "羽毛笔", "休谟斯", "锏", "山", "仇白", "煌", "艾丽妮", "帕拉斯", "风丸", "号角", "斑点", "石棉", "寒芒克洛丝", "克洛丝", "令", "稀音", "安赛尔", "凯尔希", "芬", "提丰", "银灰", "夜半"],
  "水月": ["", "维什戴尔", "百炼嘉维尔", "怒潮凛冬", "海沫", "羽毛笔", "休谟斯", "山", "风丸", "帕拉斯", "幽灵鲨", "归溟幽灵鲨", "令", "稀音", "号角", "新约能天使", "蕾缪安", "圣聆初雪", "丰川祥子", "棘刺", "仇白", "煌", "银灰", "锏", "艾丽妮", "月见夜", "阿米娅-WARRIOR", "寒芒克洛丝", "凯尔希", "安赛尔", "芬", "斑点", "石棉", "坚雷", "阿米娅", "史都华德", "克洛丝", "梓兰", "佩佩", "乌尔比安", "歌蕾蒂娅"],
  "萨米": ["", "维什戴尔", "焰影苇草", "凯尔希", "银灰", "锏", "假日威龙陈", "圣约送葬人", "怒潮凛冬", "百炼嘉维尔", "海沫", "羽毛笔", "休谟斯", "佩佩", "丰川祥子", "山", "仇白", "煌", "艾丽妮", "帕拉斯", "医生", "风丸", "号角", "斑点", "石棉", "新约能天使", "克洛丝", "令", "稀音", "安赛尔", "芬", "圣聆初雪", "林", "蕾缪安", "提丰"],
  "萨卡兹": ["", "维什戴尔", "焰影苇草", "凯尔希", "银灰", "锏", "假日威龙陈", "圣约送葬人", "怒潮凛冬", "百炼嘉维尔", "佩佩", "乌尔比安", "海沫", "丰川祥子", "山", "羽毛笔", "休谟斯", "仇白", "煌", "艾丽妮", "帕拉斯", "医生", "风丸", "号角", "古米", "石棉", "斑点", "新约能天使", "梅", "流星", "克洛丝", "令", "稀音", "苏苏洛", "嘉维尔", "安赛尔", "讯使", "芬", "圣聆初雪", "林", "蕾缪安", "提丰", "铅踝", "白雪", "锡人", "跃跃", "芳汀", "松果"],
  "界园": ["", "维什戴尔", "新约能天使", "电弧", "凯尔希", "银灰", "假日威龙陈", "圣约送葬人", "怒潮凛冬", "百炼嘉维尔", "锏", "佩佩", "乌尔比安", "海沫", "丰川祥子", "山", "羽毛笔", "休谟斯", "仇白", "煌", "艾丽妮", "帕拉斯", "风丸", "斩业星熊", "号角", "古米", "石棉", "斑点", "梅", "流星", "克洛丝", "令", "稀音", "苏苏洛", "嘉维尔", "清流", "安赛尔", "讯使", "芬", "圣聆初雪", "林", "蕾缪安", "提丰", "铅踝", "白雪", "罗小黑", "跃跃", "伊桑", "芳汀", "松果"]
};
const RECLAMATION_THEMES = [{ label: "沙洲遗闻", value: "沙洲遗闻" }, { label: "重启锚点（繁中服未适配）", value: "重启锚点" }];
const RECLAMATION_STRATEGIES = ["无存档，通过进出关卡刷生息点数", "有存档，通过组装支援道具刷生息点数"];
const RECLAMATION_INCREMENT_MODES = ["连点", "长按"];
const FIGHT_TOOLTIPS = {
  onceAsNull: "这里的修改会保存到配置。只改这一轮，请使用「手动队列」。",
  once: "启用后会保存到配置并消耗源石。要临时使用，请在「手动队列」中填写。",
  drops: "按本次任务掉落统计；不会自动计算最优关卡。勾选后请至少指定一种材料。",
  series: "AUTO 按剩余次数和关卡上限调整倍率。固定倍率不会拆分不足一轮的剩余次数；不切换时沿用游戏内设置。",
  customStage: "支持主线关卡名与列表关卡名（如 4-10、AP-5、H10-1-HARD）。\nSSReopen-XX 中 XX 为两个字母，如 SSReopen-IC；将连续代理复刻普通关，无固定关数上限。"
};

let UI_OPTIONS = null;
const CLIENT_TYPE_ALIASES = {
  "": "Official",
  "官服": "Official",
  "Bilibili": "Bilibili",
  "B服": "Bilibili",
  "Bilibili服": "Bilibili",
  "国际服 (YostarEN)": "YoStarEN",
  "日服 (YostarJP)": "YoStarJP",
  "韩服 (YostarKR)": "YoStarKR",
  "繁中服 (txwy)": "txwy"
};
const STAGE_VALUE_ALIASES = {
  "当前/上次": "CurrentStage",
  "当前": "CurrentStage",
  "上次": "CurrentStage",
  "CE": "CE-6",
  "龙门币": "CE-6",
  "龙门币-6/5": "CE-6",
  "LS": "LS-6",
  "经验": "LS-6",
  "经验-6/5": "LS-6",
  "狗粮": "LS-6",
  "CA": "CA-5",
  "技能": "CA-5",
  "技能-5": "CA-5",
  "AP": "AP-5",
  "红票": "AP-5",
  "红票-5": "AP-5",
  "SK": "SK-5",
  "碳": "SK-5",
  "碳-5": "SK-5",
  "炭": "SK-5",
  "AN": "Annihilation",
  "剿灭": "Annihilation",
  "剿灭模式": "Annihilation",
  "当期剿灭": "Annihilation",
  "Chernobog": "Chernobog@Annihilation",
  "切尔诺伯格": "Chernobog@Annihilation",
  "LungmenOutskirts": "LungmenOutskirts@Annihilation",
  "龙门外环": "LungmenOutskirts@Annihilation",
  "LungmenDowntown": "LungmenDowntown@Annihilation",
  "龙门市区": "LungmenDowntown@Annihilation",
  "奶/盾芯片": "PR-A-1",
  "奶/盾芯片组": "PR-A-2",
  "术/狙芯片": "PR-B-1",
  "术/狙芯片组": "PR-B-2",
  "先/辅芯片": "PR-C-1",
  "先/辅芯片组": "PR-C-2",
  "近/特芯片": "PR-D-1",
  "近/特芯片组": "PR-D-2"
};

function setTaskFormOptions(options) {
  UI_OPTIONS = options && typeof options === "object" ? options : null;
}

function taskCapabilities() {
  const capabilities = UI_OPTIONS?.capabilities;
  return capabilities && typeof capabilities === "object" ? capabilities : null;
}

function taskCapabilityMap() {
  const tasks = taskCapabilities()?.tasks;
  return tasks && typeof tasks === "object" ? tasks : null;
}

function taskDefinition(type, sequence = TASK_TYPES.indexOf(type)) {
  const capability = taskCapabilityMap()?.[type];
  const fallbackSequence = sequence >= 0 ? sequence : TASK_TYPES.length;
  return {
    id: type,
    title: typeof capability?.title === "string" && capability.title ? capability.title : TASK_NAMES[type] || type,
    order: Number.isFinite(Number(capability?.order)) ? Number(capability.order) : fallbackSequence,
    defaultParams: capability?.default_params,
    supportsAdvanced: capability?.supports_advanced,
    enabled: capability?.enabled,
    sequence: fallbackSequence
  };
}

function taskDefinitions() {
  const definitions = TASK_TYPES.map((type, index) => taskDefinition(type, index));
  const tasks = taskCapabilityMap();
  if (tasks) {
    Object.keys(tasks).forEach((type, index) => {
      if (TASK_TYPES.includes(type)) return;
      definitions.push(taskDefinition(type, TASK_TYPES.length + index));
    });
  }
  return definitions
    .filter((definition) => definition.enabled !== false)
    .sort((left, right) => left.order - right.order || left.sequence - right.sequence);
}

function firstTaskType() {
  return taskDefinitions()[0]?.id || "Fight";
}

function supportsVisitAsMallSubtask() {
  return taskCapabilities()?.supports_visit_as_mall_subtask !== false;
}

function cloneObject(value) {
  return JSON.parse(JSON.stringify(value));
}

function freshTaskId(prefix) {
  // IDs key rotation and interval records. Never recycle timestamps or built-ins.
  for (let i = 0; i < 4; i++) {
    const bytes = new Uint8Array(16);
    if (globalThis.crypto?.getRandomValues) crypto.getRandomValues(bytes);
    else for (let j = 0; j < bytes.length; j++) bytes[j] = Math.floor(Math.random() * 256);
    const id = prefix + Array.from(bytes, v => v.toString(16).padStart(2, "0")).join("");
    if (!state.profile?.tasks?.some(row => row.id === id || row.id?.startsWith(id + ":"))) return id;
  }
  throw new Error("无法分配独立任务编号，请重试。");
}

function isRemainingSanityTask(task) {
  return task?.type === "Fight" && /^(remaining-sanity|portable-remaining-[0-9a-f]{16}-[1-9][0-9]*|copy-remaining-[0-9a-f]{32})$/.test(task.id);
}

function defaultTask(type = firstTaskType()) {
  return { id: freshTaskId("new-"), type, enabled: false, name: taskDefinition(type).title, params: defaultParams(type), strategy: {} };
}

function defaultParams(type) {
  const defaults = builtinDefaultParams(type);
  const capabilityDefaults = taskDefinition(type).defaultParams;
  if (capabilityDefaults && typeof capabilityDefaults === "object") {
    return { ...defaults, ...cloneObject(capabilityDefaults) };
  }
  return defaults;
}

function taskSupportsAdvanced(type) {
  const capability = taskDefinition(type).supportsAdvanced;
  if (typeof capability === "boolean") return capability;
  return !NO_ADVANCED_TASKS.has(type);
}

function builtinDefaultParams(type) {
  if (type === "Fight") return {
    stage: "", stage_plan: [""], use_alternate_stage: false, use_remaining_sanity_stage: false,
    use_medicine: false, medicine: 0, use_stone: false, stone: 0, use_expiring_medicine: false, use_activity_expire: false,
    has_times_limited: false, times: 99999, series: 0, hide_series: false, hide_unavailable_stage: false,
    report_to_penguin: false, penguin_id: ""
  };
  if (type === "Custom") return { task_names: [] };
  if (type === "StartUp") return { client_type: "Official", start_game_enabled: true, auto_update_game: false, connection: CONNECTION_PRESETS[0], touch_mode: "Minitouch（默认）" };
  if (type === "Recruit") return {
    auto_expedited: false, refresh: true, force_refresh: true, confirm_3: true, confirm_4: true,
    max_times: 4, report_to_penguin: false, penguin_id: ""
  };
  if (type === "Infrast") return {
    mode: "常规模式", drone: "贸易站-龙门币", mood: 30, facilities: allFacilities(), dorm_trust: true,
    skip_entered: true, stone_fragment: true, collect_credit: true, clue_exchange: true, send_clue: true
  };
  if (type === "Mall") return {
    visit_friends: supportsVisitAsMallSubtask(), shopping: true, credit_fight: false, credit_fight_once: true,
    buy_first: ["招聘许可"], blacklist: ["碳", "家具", "加急许可"], exclude_operators: true
  };
  if (type === "Award") return {
    daily: true, mail: false, free_gacha: false, orundum: false, limited_orundum: false, monthly_card: false, signinevent: false
  };
  if (type === "Roguelike") return {
    theme: "萨卡兹", difficulty: "不切换 (-1)", strategy: ROGUELIKE_STRATEGIES[0], squad: "指挥分队",
    roles: "稳扎稳打（重装、术师、狙击）", starts_count: 1, investment_enabled: false, delay_abort: true
  };
  if (type === "Reclamation") return { theme: "沙洲遗闻", strategy: RECLAMATION_STRATEGIES[1], tool_to_craft: "荧光棒", increment_mode: "连点", max_craft_count: 16 };
  if (type === "SwitchTheme") return { themes: [] };
  if (type === "OperProgress") return { plans: [] };
  if (type === "DepotMaintain") return { targets: [], update_depot: true };
  if (type === "CloseDown") return { client_type: "Official" };
  if (type === "UserDataUpdate") return { update_oper_box: true, update_depot: true };
  return {};
}

function renderTaskEditor(task, escapeHtmlFn, mode = "general") {
  if (!task) return '<div class="taskEditor empty">请选择一个任务</div>';
  const params = mode === "advanced" ? renderAdvanced(task, escapeHtmlFn) : renderGeneral(task, escapeHtmlFn);
  const common = renderCommonFields(task, escapeHtmlFn);
  const strategy = escapeHtmlFn(formatJson(task.strategy || {}));
  return `${params}${common}<details class="advancedBlock"><summary>策略 JSON</summary><textarea id="taskStrategyInput">${strategy}</textarea></details>`;
}

function renderCommonFields(task, escapeHtmlFn) {
  // Built-ins would reappear under their old IDs, and a renamed generated
  // row could lose its remote-control or remaining-sanity role. Allow repair
  // of duplicate IDs in existing files, but keep normal generated IDs stable.
  const managed = /^(?:(?:new|copy|copy-remaining)-[a-f0-9]{32}|portable-(?:remaining-)?[a-f0-9]{16}-[1-9][0-9]*)$/.test(task.id)
    || (typeof BUILTIN_PROFILE_TASKS !== "undefined" && BUILTIN_PROFILE_TASKS.some(([id]) => id === task.id));
  const duplicate = typeof state !== "undefined" && state.profile?.tasks?.filter(t => t.id === task.id).length > 1;
  const stable = managed && !duplicate ? ' readonly title="此编号用于内置任务、执行记录或远控，请改名称而非编号。"' : "";
  return `
    <details class="advancedBlock">
      <summary>任务基础</summary>
      <div class="formGrid">
        <label>任务 ID<input id="taskIdInput" value="${escapeHtmlFn(task.id)}"${stable} /></label>
        <label>名称<input id="taskNameInput" value="${escapeHtmlFn(task.name || "")}" /></label>
        <label>类型<select id="taskTypeInput">${taskTypeOptions(task.type)}</select></label>
      </div>
    </details>
  `;
}

function renderGeneral(task, escapeHtmlFn) {
  const p = task.params || {};
  if (task.type === "Fight") return renderFightGeneral(p, escapeHtmlFn);
  if (task.type === "Custom") return renderCustomGeneral(p, escapeHtmlFn);
  if (task.type === "StartUp") return renderStartUpGeneral(p, escapeHtmlFn);
  if (task.type === "Recruit") return renderRecruitGeneral(p);
  if (task.type === "Infrast") return renderInfrastGeneral(p, escapeHtmlFn);
  if (task.type === "Mall") return renderMallGeneral(p);
  if (task.type === "Award") return renderAwardGeneral(p);
  if (task.type === "Roguelike") return renderRoguelikeGeneral(p, escapeHtmlFn);
  if (task.type === "Reclamation") return renderReclamationGeneral(p, escapeHtmlFn);
  if (task.type === "SwitchTheme") return renderSwitchThemeGeneral(p, escapeHtmlFn);
  if (task.type === "OperProgress") return renderOperProgressGeneral(p, escapeHtmlFn);
  if (task.type === "DepotMaintain") return renderDepotMaintainGeneral(p, escapeHtmlFn);
  if (task.type === "CloseDown") return renderCloseDownGeneral(p, escapeHtmlFn);
  if (task.type === "UserDataUpdate") return renderUserDataUpdateGeneral(p);
  return renderJsonParams(p, escapeHtmlFn);
}

function renderAdvanced(task, escapeHtmlFn) {
  const p = task.params || {};
  if (task.type === "Fight") return renderFightAdvanced(p, escapeHtmlFn);
  if (task.type === "Custom") return renderJsonParams(p, escapeHtmlFn) + renderCustomSummary(p, escapeHtmlFn);
  if (task.type === "StartUp") return renderStartUpAdvanced(p, escapeHtmlFn);
  if (task.type === "Recruit") return renderRecruitAdvanced(p, escapeHtmlFn);
  if (task.type === "Infrast") return renderInfrastAdvanced(p);
  if (task.type === "Mall") return renderMallAdvanced(p, escapeHtmlFn);
  if (task.type === "Roguelike") return renderRoguelikeAdvanced(p);
  if (task.type === "Reclamation") return renderReclamationAdvanced(p, escapeHtmlFn);
  return `<div class="maaParams"><label class="toggleRow mutedCheck"><input type="checkbox" disabled />高级设置</label></div>`;
}

function renderJsonParams(p, escapeHtmlFn) {
  return `<label>参数 JSON<textarea id="taskParamsInput">${escapeHtmlFn(formatJson(p))}</textarea></label>`;
}

function renderCloseDownGeneral(p, escapeHtmlFn) {
  const clientType = canonicalClientType(p.client_type || activeClientType());
  return `
    <div class="maaParams wideForm">
      <span>客户端类型</span><select id="paramCloseDownClientType">${selectOptions(clientTypeOptionsList(), clientType, escapeHtmlFn)}</select>
    </div>
  `;
}

function collectTaskEditor(task) {
  const id = $("taskIdInput").value.trim();
  if (id !== task.id && (!id || (typeof state !== "undefined" && state.profile?.tasks?.some(t => t !== task && t.id === id)))) {
    throw new Error("请填写非空且不与其他任务重复的编号。");
  }
  const strategy = parseJsonField("taskStrategyInput");
  const type = $("taskTypeInput").value;
  const params = collectParams(type, task.params);
  task.id = id;
  task.name = $("taskNameInput").value.trim();
  task.type = type;
  task.params = REPLACE_COLLECTED_PARAM_TASKS.has(task.type) ? params : { ...(task.params || {}), ...params };
  if (task.type === "Fight" && Object.hasOwn(params, "drops")) {
    // 多材料表单已成功收集；删空后也不能让旧单材料字段重新生效。
    delete task.params.drop;
    delete task.params.drop_count;
    delete task.params.drop_quantity;
  }
  syncProfileClientFromStartup(task, params);
  task.strategy = strategy;
}

function syncProfileClientFromStartup(task, changed = task.params) {
  if (task.type !== "StartUp" || typeof state === "undefined" || !state.profile) return;
  if (CONNECTION_PRESETS.includes(changed?.connection)) {
    setProfileAdbPreset(state.profile, changed.connection === "ModifiedADB" ? "ModifiedADB" : "General");
    task.params.connection = changed.connection;
  }
  if (changed?.client_type) {
    const client = canonicalClientType(changed.client_type);
    (state.profile.adb ||= {}).client_type = client;
    if (typeof SETTINGS_STATE !== "undefined") SETTINGS_STATE.clientType = client;
  }
  if (changed?.touch_mode) {
    (state.profile.adb ||= {}).touch_mode = changed.touch_mode;
    if (typeof SETTINGS_STATE !== "undefined") SETTINGS_STATE.touchMode = changed.touch_mode;
  }
}

function collectParams(type, previous) {
  if (type === "Fight") return collectFightParams(previous);
  if (type === "Custom") return collectCustomParams(previous);
  if (type === "StartUp") return collectStartUpParams(previous);
  if (type === "Recruit") return collectRecruitParams(previous);
  if (type === "Infrast") return collectInfrastParams(previous);
  if (type === "Mall") return collectMallParams(previous);
  if (type === "Award") return collectAwardParams(previous);
  if (type === "Roguelike") return collectRoguelikeParams(previous);
  if (type === "Reclamation") return collectReclamationParams(previous);
  if (type === "SwitchTheme") return collectSwitchThemeParams();
  if (type === "OperProgress") return collectOperProgressParams(previous);
  if (type === "DepotMaintain") return collectDepotMaintainParams();
  if (type === "CloseDown") return collectCloseDownParams();
  if (type === "UserDataUpdate") return collectUserDataUpdateParams();
  return $("taskParamsInput") ? parseJsonField("taskParamsInput") : {};
}

function collectCloseDownParams() {
  return { client_type: canonicalClientType(valueOf("paramCloseDownClientType", "Official")) };
}

function parseJsonField(id) {
  const text = $(id).value.trim();
  return text ? JSON.parse(text) : {};
}

function checkNumberRow(id, text, inputId, enabled, value, fallback) {
  return `<div class="paramRow"><label class="checkLabel"><input id="${id}" type="checkbox" ${checked(enabled)} />${text}</label><input id="${inputId}" type="number" min="0" value="${numberValue(value, fallback)}" /></div>`;
}

function checkRow(id, text, value, className = "", disabled = false) {
  const disabledAttr = disabled ? " disabled" : "";
  return `<label class="toggleRow ${className}"><input id="${id}" type="checkbox" ${checked(value)}${disabledAttr} />${text}</label>`;
}

function timeRow(id, value, disabled = false) {
  const [hour, minute] = String(value).split(":");
  const disabledAttr = disabled ? " disabled" : "";
  return `<div class="timeRow"><input id="${id}h" type="number" value="${hour || "09"}"${disabledAttr} /><span>:</span><input id="${id}m" type="number" value="${minute || "00"}"${disabledAttr} /></div>`;
}

function stageSelect(value, index, params, escapeHtmlFn, count) {
  const position = index + 1;
  const removable = count > 1, alternatesOff = params.use_alternate_stage === false;
  const label = index === 0 ? "首选" : alternatesOff ? "停用" : "备选";
  const field = `class="stagePlanSelect" name="paramStagePlan" aria-label="第 ${position} 项${label}关卡"`;
  const control = params.custom_stage_code
    ? `<input ${field} value="${escapeHtmlFn(value === "CurrentStage" ? "当前/上次" : value)}" />`
    : `<select ${field}>${selectOptions(fightStageOptions(params, value), value, escapeHtmlFn)}</select>`;
  const action = (id, text, title, disabled = false) => `<button type="button" data-stage-action="${id}" data-stage-index="${index}"
    title="${title}" aria-label="${title}"${disabled ? " disabled" : ""}>${text}</button>`;
  const actions = removable ? `<div class="fightStageActions">
    ${action("first", "置顶", `将第 ${position} 项设为首选`, index === 0)}
    ${action("up", "上移", `上移第 ${position} 项`, index === 0)}
    ${action("down", "下移", `下移第 ${position} 项`, position === count)}
    ${action("remove", "移除", index === 0 ? "移除首项，下一项将成为首选" : `移除第 ${position} 项`)}
  </div>` : "";
  return `<div class="fightStageRow" data-stage-row="${index}">
    <div class="fightStageField"><span>${position} · ${label}</span>${control}</div>${actions}
  </div>`;
}

function fightStageOptions(params, current) {
  const opened = stageOptionsList();
  const closed = (activeClientOptions() || UI_OPTIONS)?.closed_stages;
  if (current && expiredFightStage(current)) {
    return [...opened, {value:current, label:`${current}（活动已结束）`}];
  }
  if (!Array.isArray(closed)) return opened;
  // 旧任务未保存显示偏好时仍按当日过滤，已选的轮换关卡始终保留。
  const extra = closed.filter(item => params.hide_unavailable_stage === false || item.value === current)
    .map(({label, value}) => ({value, label: `${label}（${value}，今日未开放）`}));
  return [...opened, ...extra];
}

function selectedStageCalendar() {
  const client = activeClientType();
  return UI_OPTIONS?.by_client ? UI_OPTIONS.by_client[client] :
    (UI_OPTIONS?.resource?.default_client || "Official") === client ? UI_OPTIONS : null;
}

function expiredFightStage(value) {
  const options = selectedStageCalendar();
  return Array.isArray(options?.expired_stages) && options.expired_stages.includes(value);
}

function activityExpiryText(window) {
  if (window === null) return "当前区服日历未列出进行中的主活动，活动临期药条件未满足。";
  const stamp = value => typeof value === "string" && /^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$/.test(value);
  if (!window || !stamp(window.checked_at) || !stamp(window.expires_at) || typeof window.name !== "string" ||
      !Number.isInteger(window.remaining_days) || window.remaining_days < 0 || !Number.isInteger(window.medicine_days) ||
      window.medicine_days < 0 || window.medicine_days > 7 || (window.remaining_days < 2) !== (window.medicine_days > 0)) return "";
  const remaining = window.remaining_days ? `剩余 ${window.remaining_days} 天以上` : "剩余不足 1 天";
  const effect = window.medicine_days ? `距结束不足 48 小时，开启活动临期药后期限为 ${window.medicine_days} 天` :
    "距结束至少 48 小时，活动临期药条件未满足";
  return `区服日历（${window.checked_at}）· ${window.name || "未命名活动"} · ${window.expires_at} 结束，${remaining}。${effect}。`;
}

function activityExpiryHint(escape) {
  const text = activityExpiryText(selectedStageCalendar()?.activity_expiry);
  return `<p class="formNote" data-activity-expiry ${text ? "" : "hidden"}>${escape(text)}</p>`;
}

function refreshActivityExpiry(form, data) {
  if (!Object.hasOwn(data, "activity_expiry")) return;
  const node = form?.querySelector?.("[data-activity-expiry]");
  if (!node) return;
  node.textContent = activityExpiryText(data.activity_expiry);
  node.hidden = !node.textContent;
}

// 草稿不带 paramStagePlan 名称，未确认时不能被表单收集为「当前/上次」。
function openFightStageDraft(params = {}) {
  const list = $("fightStageList");
  if (!list) return;
  if (!$("fightStageDraft")) {
    const field = params.custom_stage_code
      ? '<input class="stagePlanSelect" id="fightStageDraft" placeholder="输入关卡名" />'
      : `<select class="stagePlanSelect" id="fightStageDraft">${selectOptions([{ label: "请选择关卡", value: "" }, ...fightStageOptions(params)], "", escapeHtmlFallback)}</select>`;
    list.insertAdjacentHTML("beforeend", `<div class="fightStageDraft">
      <label for="fightStageDraft">新候选 · 确认后添加到末尾</label>${field}
      <div class="fightStageActions">
        <button type="button" data-stage-action="confirm" title="确认添加候选关卡" aria-label="确认添加候选关卡">确认添加</button>
        <button type="button" data-stage-action="cancel" title="取消添加候选关卡" aria-label="取消添加候选关卡">取消</button>
      </div>
    </div>`);
    const draft = $("fightStageDraft");
    draft.addEventListener("change", event => event.stopPropagation());
    draft.addEventListener("keydown", event => {
      if (event.isComposing || !["Enter", "Escape"].includes(event.key)) return;
      if (event.key === "Enter" && !draft.value.trim()) return;
      event.preventDefault();
      const action = event.key === "Enter" ? "confirm" : "cancel";
      list.querySelector(`[data-stage-action="${action}"]`).click();
    });
  }
  $("fightStageDraft").focus();
}

function focusFightStage(index, action) {
  const row = $("fightStageList")?.querySelector(`[data-stage-row="${index}"]`);
  if (!row) return;
  const move = action === "up" || action === "down" ? row.querySelector(`[data-stage-action="${action}"]:not(:disabled)`) : null;
  (move || row.querySelector('[name="paramStagePlan"]'))?.focus();
}

function selectOptions(options, current, escapeHtmlFn) {
  const normalized = options.map(normalizeOption);
  const selectedValue = String(current ?? normalized[0]?.value ?? "");
  const merged = normalized.some((option) => option.value === selectedValue)
    ? normalized
    : [normalizeOption(selectedValue), ...normalized];
  return merged.map(({ label, value }) => {
    const selected = value === selectedValue ? " selected" : "";
    return `<option value="${escapeHtmlFn(value)}"${selected}>${escapeHtmlFn(label)}</option>`;
  }).join("");
}

function hint(text, escapeHtmlFn) {
  const escaped = escapeHtmlFn(text);
  return `<span class="hint" title="${escaped}" data-tip="${escaped}" aria-label="${escaped}" tabindex="0">?</span>`;
}

function normalizeOption(option) {
  if (option && typeof option === "object") {
    return { label: String(option.label ?? option.display ?? option.value ?? ""), value: String(option.value ?? option.label ?? option.display ?? "") };
  }
  return { label: String(option ?? ""), value: String(option ?? "") };
}

// [] 跳过作战；[""] 是明确的当前/上次。排序时保留原始别名，不把停用的尾项丢掉。
function storedFightStages(params) {
  return Array.isArray(params?.stage_plan) ? params.stage_plan.filter(stage => stage != null) : [params?.stage ?? ""];
}

function fightStageCandidates(params) {
  return storedFightStages(params).map(normalizeStageValue);
}

function stagePlanOf(params) {
  const candidates = fightStageCandidates(params);
  return params?.use_alternate_stage === false ? candidates.slice(0, 1) : candidates;
}

// Bare codes on disk predate automatic navigation. Convert only newly typed
// abbreviations, leaving imported JSON and dormant candidates unambiguous.
function supplyAbbreviation(text) {
  return typeof text === "string" && /^ *(CE|LS|AP|CA|SK) *$/.test(text);
}

function newSupplyCode(text) {
  return supplyAbbreviation(text) ? text.trim() + "-AUTO" : text;
}

function savedSupplyDisplay(text) {
  return supplyAbbreviation(text) ? STAGE_VALUE_ALIASES[text.trim()] : text;
}

function fightStageInputValue(text) {
  if (text.trim() === FOLLOW_REGULAR) throw new Error("请用「跟随常规」按钮，不能把跟随标记填作关卡。");
  if (!text.trim()) throw new Error("关卡名不能为空。请明确填写「当前/上次」或移除该项。");
  const invalid = /[,;，；\x00-\x1f\x7f-\x9f\u2028\u2029]/;
  const value = normalizeStageValue(text);
  if (invalid.test(text) || invalid.test(value)) throw new Error("每项只填一个关卡，不能包含逗号、分号或控制字符。");
  return value;
}

function collectFightStageValues(previous, values) {
  if (!values.length) return []; // 高级面板没有常规候选，保留原始字段。
  const stored = storedFightStages(previous);
  const edited = values.map((text, index) => {
    const value = fightStageInputValue(newSupplyCode(text));
    if (index < stored.length && normalizeStageValue(stored[index]) === value) return stored[index];
    return value === "CurrentStage" ? "" : value;
  });
  // 只有显式的移除动作才缩短列表，局部表单不得抹去停用项。
  return edited.concat(stored.slice(values.length));
}

const FOLLOW_REGULAR = "@regular";

function autoSupplyStage(value) {
  return /^(?:CE|LS|CA|AP|SK)-AUTO$/.test(value);
}

function fightStageAdvice(p) {
  const plan = stagePlanOf(p);
  const tips = [];
  const legacy = [...new Set(storedFightStages(p).filter(supplyAbbreviation).map(s=>s.trim()))];
  if (legacy.length) tips.push("旧配置沿用固定编号：" + legacy.map(code=>`${code} → ${savedSupplyDisplay(code)}`).join("、") +
    `。如需自动选关，改选「最高可代理关」或输入 ${newSupplyCode(legacy[0])}。`);
  if (p.custom_stage_code) tips.push("新输入 CE、LS、AP、CA、SK 会自动选最高可代理关。固定难度请带编号，如 CE-5。");
  const auto = plan.filter(autoSupplyStage);
  if (auto.length) {
    const options = fightStageOptions({...p, hide_unavailable_stage:false});
    tips.push(auto.some(value => !options.some(option => option.value === value))
      ? "自动选关需要 MaaCore v6.24.0 或以上及对应导航资源。请更新后刷新，或改选带编号的关卡。"
      : "自动选关由核心从高到低查找可代理的关卡。要固定难度，请选带编号的关卡。");
  }
  if (p.weekly_schedule) {
    const linked = Object.entries(p.weekly_plan || {}).filter(([, row]) => row === FOLLOW_REGULAR)
      .map(([i]) => FIGHT_WEEKDAYS[i]).filter(Boolean);
    tips.push(linked.length ? `周计划已开启，${linked.join("、")}跟随常规候选，其他日期不受常规修改影响。` :
      "周计划已开启：按当天的周计划选关，修改常规候选不会改动周计划。");
  }
  if (!plan.length) {
    tips.push("常规计划为空，使用常规候选的日期会跳过本项。可添加候选或明确选择当前/上次。");
  } else if (p.use_alternate_stage === false) {
    tips.push("备选已停用，常规计划只用首项。新增备选仅保存，可在高级设置中启用。移动或移除首项会更换执行关卡。");
  } else if (plan.length > 1) {
    tips.push("常规计划从上到下只选首个开放的关卡，并非逐个执行。全部未开放则跳过。");
    const always = ["CurrentStage", "1-7", "R8-11", "12-17-HARD", "LS-6", "LS-AUTO", "OF-1", "OF-F3"];
    const index = plan.findIndex(stage => always.includes(stage));
    if (index >= 0 && index < plan.length - 1) {
      const stage = plan[index] === "CurrentStage" ? "当前/上次" : `常驻关卡 ${plan[index]}`;
      tips.push(`第 ${index + 1} 项为${stage}，后续候选可能不会被选中。建议将它移到末尾。`);
    }
  }
  const note = tips.length ? `<p class="formNote fightStageAdvice">${tips.map(escapeHtmlFallback).join("<br>")}</p>` : "";
  if (p.custom_stage_code) return note;
  const expired = fightStageCandidates(p).map((value, i) => expiredFightStage(value)
    ? `<div class="fightExpired"><span>第 ${i + 1} 项 ${escapeHtmlFallback(value)} 活动已结束</span>
      <button type="button" data-expired-stage="${i}">重置为当前/上次</button></div>` : "").join("");
  return note + expired;
}

function stageOptionsList() {
  return dynamicOptions("stages", STAGE_OPTIONS);
}

function dropOptions() {
  return dynamicOptions("drops", DROP_OPTIONS);
}

function dynamicOptions(key, fallback) {
  if (key === "recruit_tags") {
    const client = activeClientType();
    const options = UI_OPTIONS?.by_client ? UI_OPTIONS.by_client[client] :
      (UI_OPTIONS?.resource?.default_client || "Official") === client ? UI_OPTIONS : null;
    const tags = options?.recruit?.tags;
    return Array.isArray(tags) ? tags : fallback;
  }
  const values = activeClientOptions()?.[key] || UI_OPTIONS?.[key];
  return Array.isArray(values) && values.length ? values : fallback;
}

function activeClientOptions() {
  const byClient = UI_OPTIONS?.by_client;
  if (!byClient || typeof byClient !== "object") return null;
  const active = activeClientType();
  const fallback = UI_OPTIONS?.resource?.default_client || "Official";
  return byClient[active] || byClient[fallback] || byClient.Official || null;
}

function activeClientType() {
  const profile = typeof state !== "undefined" ? state.profile : null;
  const startupClient = profile?.tasks?.find((task) => task.type === "StartUp")?.params?.client_type;
  const profileClient = profile?.adb?.client_type;
  return canonicalClientType(startupClient || profileClient || UI_OPTIONS?.resource?.default_client || "Official");
}

function canonicalClientType(value) {
  const text = String(value ?? "");
  return CLIENT_TYPE_ALIASES[text] || text || "Official";
}

function clientTypeOptionsList() {
  const clients = UI_OPTIONS?.resource?.clients;
  return Array.isArray(clients) && clients.length ? clients : STARTUP_CLIENT_TYPES;
}

function normalizeStageValue(value) {
  const text = String(value ?? "").trim() || "CurrentStage";
  return normalizeOptionValue(Object.hasOwn(STAGE_VALUE_ALIASES, text) ? STAGE_VALUE_ALIASES[text] : text, stageOptionsList());
}

function normalizeDropValue(value) {
  const text = String(value || "");
  if (text === "不选择") return "";
  return normalizeOptionValue(text, dropOptions());
}

function normalizeOptionValue(value, options) {
  const text = String(value ?? "");
  const normalized = options.map(normalizeOption);
  const option = normalized.find((item) => item.value === text || item.label === text);
  return option ? option.value : text;
}

function escapeHtmlFallback(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function taskTypeOptions(current) {
  const definitions = taskDefinitions();
  const options = current && !definitions.some((definition) => definition.id === current)
    ? [taskDefinition(current), ...definitions]
    : definitions;
  return options.map((definition) => {
    const selected = definition.id === current ? " selected" : "";
    return `<option value="${escapeHtmlFallback(definition.id)}"${selected}>${escapeHtmlFallback(definition.title)}</option>`;
  }).join("");
}

function fightSeriesMax() {
  // 不借用其他区服的资源能力。旧列表、繁中服和资源尚未加载时只开放到 6。
  const client = activeClientType();
  const profileClient = typeof state !== "undefined" && state.profile?.adb?.client_type;
  if (client === "txwy" || (profileClient && canonicalClientType(profileClient) !== client)) return 6;
  if (!UI_OPTIONS?.by_client && UI_OPTIONS?.resource?.default_client && UI_OPTIONS.resource.default_client !== client) return 6;
  const options = UI_OPTIONS?.by_client ? UI_OPTIONS.by_client[client] : UI_OPTIONS;
  return options?.fight?.series_max === 10 ? 10 : 6;
}

function validFightSeries(value) {
  return (typeof value === "string" || typeof value === "number") && /^(?:-1|[0-9]|10)$/.test(String(value)) && Number(value) <= fightSeriesMax();
}

function seriesOptions(current, escapeHtmlFn) {
  const max = fightSeriesMax();
  const options = [{ label: "AUTO", value: 0 }, ...Array.from({ length: max }, (_, i) => ({ label: String(max - i), value: max - i })), { label: "不切换", value: -1 }];
  const warning = validFightSeries(current ?? 0) ? "" : '<option value="" disabled selected>请重新选择</option>';
  return warning + options.map((option) => {
    const selected = !warning && Number(current ?? 0) === option.value ? " selected" : "";
    return `<option value="${option.value}"${selected}>${escapeHtmlFn(option.label)}</option>`;
  }).join("");
}

function allFacilities() {
  return ["制造站", "贸易站", "控制中枢", "发电站", "会客室", "办公室", "回收站", "宿舍", "加工站", "训练室", "更换助理"];
}

function checked(value) {
  return value ? "checked" : "";
}

function numberValue(value, fallback) {
  return Number.isFinite(Number(value)) ? Number(value) : fallback;
}

function numberInput(id, fallback) {
  const element = $(id);
  if (!element) return fallback;
  const value = Number(element.value);
  return Number.isFinite(value) ? value : fallback;
}

function boolOf(id) {
  const element = $(id);
  return element ? element.checked : false;
}

function valueOf(id, fallback) {
  const element = $(id);
  return element ? element.value.trim() : fallback;
}

function valuesByName(name) {
  return [...document.querySelectorAll(`[name="${name}"]`)].map((item) => item.value);
}

function listOf(id) {
  const text = valueOf(id, "");
  return text.split(/[;,；，]/).map((item) => item.trim()).filter(Boolean);
}

function addBool(target, key, id) {
  if ($(id)) target[key] = boolOf(id);
}

function addNumber(target, key, id, fallback) {
  if ($(id)) target[key] = numberInput(id, fallback);
}

function addValue(target, key, id, fallback) {
  if ($(id)) target[key] = valueOf(id, fallback);
}

function addList(target, key, id) {
  if ($(id)) target[key] = listOf(id);
}

function addTime(target, key, id) {
  const hour = $(`${id}h`);
  const minute = $(`${id}m`);
  if (!hour || !minute) return;
  target[key] = `${hour.value.padStart(2, "0")}:${minute.value.padStart(2, "0")}`;
}

function formatJson(value) {
  return JSON.stringify(value || {}, null, 2);
}
