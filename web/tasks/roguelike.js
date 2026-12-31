const ROGUE_THEMES = { Phantom: "傀影", Mizuki: "水月", Sami: "萨米", Sarkaz: "萨卡兹", JieGarden: "界园", BlackFlow: "黑流树海" };
const ROGUE_MODES = {
  "刷等级": 0, "刷源石锭": 1, "刷开局": 4, "刷坍缩范式": 5, "刷月度小队": 6, "刷深入调查": 7,
  "快速通过第一层": 10001, "刷常乐节点": 20001, "刷襁褓动物": 30001, "黑流树海刷开局": 30003
};
const ROGUE_MAX = 2147483647;
const ROGUE_ALIASES = {
  investments_count: ["invest_count"], investment_with_more_score: ["invest_with_more_score"],
  stop_when_investment_full: ["stop_when_deposit_full"], stop_at_max_level: ["stop_when_level_max"],
  first_floor_foldartal: ["sami_first_floor_foldartal"], start_foldartal_list: ["first_floor_foldartals", "sami_first_floor_foldartals"],
  core_char: ["operator"], use_support: ["use_support_unit"]
};
const ROGUE_FLAGS = [
  "investment_enabled", "stop_when_investment_full", "investment_with_more_score", "stop_at_final_boss", "stop_at_max_level",
  "use_nonfriend_support", "refresh_trader_with_dice", "use_foldartal", "check_collapsal_paradigms", "double_check_collapsal_paradigms",
  "monthly_squad_auto_iterate", "monthly_squad_check_comms", "deep_exploration_auto_iterate", "start_with_elite_two",
  "only_start_with_elite_two", "collectible_mode_shopping", "blackflow_fast_pass", "blackflow_start_utopia", "delay_abort",
  "kr_blackflow_enabled"
];

function rogueValue(p, key, fallback) {
  for (const name of [key, ...(ROGUE_ALIASES[key] || [])]) if (Object.hasOwn(p, name)) return p[name];
  return fallback;
}

function rogueInt(value) {
  if (typeof value === "string" && /^-?[0-9]{1,10}$/.test(value.trim())) value = Number(value);
  return Number.isInteger(value) && value >= -1 && value <= ROGUE_MAX ? value : null;
}

function rogueListText(value) {
  const text = Array.isArray(value) ? value.join(",") : typeof value === "string" ? value : "";
  return text.replace(/[\r\n]+/g, ","); // 单行输入框会吞掉换行，不能把相邻目标拼成一项。
}

function rogueSplit(text) {
  return text.split(/[,;，；、\r\n]/).map(x => x.trim()).filter(Boolean);
}

function roguelikeModeForStrategy(strategy) {
  const name = typeof strategy === "string" ? strategy.split(/[,，]/)[0].trim() : "";
  return Object.hasOwn(ROGUE_MODES, name) ? ROGUE_MODES[name] : undefined;
}

function roguelikeStrategyOptions(theme) {
  if (theme === "黑流树海") return [ROGUELIKE_STRATEGIES[0], ROGUELIKE_STRATEGIES[1], "刷襁褓动物", "黑流树海刷开局，准备奖励后停在目标局"];
  const extra = theme === "萨卡兹" ? ["快速通过第一层"] : ROGUELIKE_THEME_STRATEGIES[theme] || [];
  return [...ROGUELIKE_STRATEGIES, ...extra];
}

function roguelikeSquadOptions(theme, strategy) {
  const squads = theme === "萨卡兹" && roguelikeModeForStrategy(strategy) === 1
    ? ROGUELIKE_SARKAZ_INVESTMENT_SQUADS : ROGUELIKE_THEME_SQUADS[theme] || [];
  return [...squads, ...ROGUELIKE_COMMON_SQUADS.filter(s => theme !== "黑流树海" || s !== "高规格分队")];
}

function roguelikeRoleOptions(theme) {
  const extra = ["界园", "黑流树海"].includes(theme) ? ROGUELIKE_JIEGARDEN_ROLES : [];
  return [...ROGUELIKE_BASE_ROLES, ...extra, "随心所欲（三张随机）"];
}

function rogueRole(theme, value) {
  const raw = String(value ?? "").trim();
  return roguelikeRoleOptions(theme).find(role => role.split("（")[0] === raw.split(/[（(]/)[0].trim()) ?? raw;
}

function roguelikeDifficultyOptions(theme) {
  const max = theme === "黑流树海" ? 16 : ["傀影", "萨米"].includes(theme) ? 15 : 18;
  return ["不切换 (-1)", `MAX (${max})`, ...Array.from({ length: max }, (_, i) => String(max - i)), "MIN (0)"];
}

function rogueDifficulty(theme, value) {
  if (typeof value === "string") value = value.trim();
  const options = roguelikeDifficultyOptions(theme);
  const n = rogueInt(value);
  if (n === -1 || [options[0], "不切换", "当前 (-1)"].includes(value)) return options[0];
  if (n === ROGUE_MAX || (typeof value === "string" && /^MAX(?:\s*\(\d{1,2}\))?$/.test(value))) return options[1];
  if (n === 0 || value === "MIN (0)" || value === "MIN") return "MIN (0)";
  return n !== null && options.includes(String(n)) ? String(n) : "";
}

// 视图只读。核心键即使是 false、空字符串或空列表也优先，不从别名复活已清空的选择。
function normalizeRoguelikeParams(p) {
  const warnings = [];
  const raw = typeof p.theme === "string" ? p.theme.trim() : rogueValue(p, "theme", "Phantom");
  const theme = ROGUELIKE_THEMES.includes(raw) ? raw : typeof raw === "string" && Object.hasOwn(ROGUE_THEMES, raw) ? ROGUE_THEMES[raw] : "";
  const mode = Object.hasOwn(p, "mode") ? rogueInt(p.mode) : roguelikeModeForStrategy(rogueValue(p, "strategy", ROGUELIKE_STRATEGIES[0]));
  const strategy = roguelikeStrategyOptions(theme).find(s => roguelikeModeForStrategy(s) === mode) || "";
  const difficulty = rogueDifficulty(theme, rogueValue(p, "difficulty", -1));
  if (!theme) warnings.push(`未知主题 ${String(raw)}，请重新选择。`);
  if (!strategy) warnings.push(`当前主题不支持策略 ${String(Object.hasOwn(p, "mode") ? p.mode : p.strategy)}，请重新选择。`);
  if (!difficulty) warnings.push(`难度 ${String(p.difficulty)} 不适用，请重新选择。`);
  const v = {
    theme, mode, strategy, difficulty, warnings,
    squad: String(p.squad ?? "").trim(), roles: rogueRole(theme, p.roles),
    collectible_mode_squad: String(p.collectible_mode_squad ?? ""), collectible_mode_roles: rogueRole(theme, p.collectible_mode_roles),
    start_foldartal_list: rogueListText(rogueValue(p, "start_foldartal_list")),
    expected_collapsal_paradigms: rogueListText(p.expected_collapsal_paradigms),
    find_playTime_target: p.find_playTime_target === true ? "1" : String(rogueValue(p, "find_playTime_target", 1)),
    operators: rogueOperators(p), preparation: rogueOperators(p, true),
    awards: collectibleAwardState(p)
  };
  for (const key of ["starts_count", "investments_count"]) {
    const n = rogueInt(rogueValue(p, key, key === "starts_count" ? 1 : 0));
    v[key] = n === null || n < 0 ? "" : String(n);
    if (!v[key]) warnings.push(`${key === "starts_count" ? "探索" : "投资"}次数无效，请填写非负整数。`);
  }
  const defaults = { use_foldartal: mode !== 5, check_collapsal_paradigms: mode === 5, double_check_collapsal_paradigms: mode === 5 };
  for (const key of ROGUE_FLAGS) {
    const value = rogueValue(p, key, defaults[key] ?? false);
    v[key] = value === true;
    if (typeof value !== "boolean") warnings.push(`${key} 不是布尔值，请重新设置。`);
  }
  for (const [key, name] of [["start_with_seed", "seed"], ["first_floor_foldartal", "first_floor_foldartal_name"]]) {
    const value = rogueValue(p, key, false);
    v[name] = typeof value === "string" ? value.trim() : typeof p[name] === "string" ? p[name].trim() : "";
    v[key] = typeof value === "string" ? !!v[name] : value === true;
  }
  if (v.start_with_seed && v.seed && !validRogueSeed(v.seed)) {
    warnings.push("已保存的种子无效，请修改或清空种子。");
    v.start_with_seed = false;
  }
  if (mode === 4 && theme === "萨米" && v.start_foldartal_list && v.squad !== "生活至上分队") warnings.push("已指定开局密文板，需选择生活至上分队才能获得。");
  if (mode === 5 && !v.check_collapsal_paradigms) warnings.push("刷坍缩范式必须开启范式检测。");
  if (theme === "黑流树海") normalizeBlackFlow(p, v);
  return v;
}

function validRogueSeed(text) {
  return /^[A-Za-z0-9_-]{1,64}$/.test(text) && !/^(true|false)$/i.test(text);
}

function rogueSelect(id, label, options, value, disabled = false) {
  return `<label class="rogueField">${label}<select id="${id}"${disabled ? " disabled" : ""}>${selectOptions(options, value, escapeHtmlFallback)}</select></label>`;
}

function rogueText(id, label, value, placeholder, disabled = false) {
  return `<label class="rogueField">${label}<input id="${id}" type="text" value="${escapeHtmlFallback(value)}" placeholder="${placeholder}"${disabled ? " disabled" : ""} /></label>`;
}

function rogueChoices(options, current) {
  return current ? options : [{ value: "", label: "请重新选择" }, ...options];
}

function rogueGroup(id, title, body, open = true) {
  return `<details id="rogue-${id}"${open ? " open" : ""}><summary>${title}</summary><div class="rogueBody">${body}</div></details>`;
}

function rogueAction(action, text, disabled = false) {
  return `<button type="button" data-rogue-action="${action}"${disabled ? " disabled" : ""}>${text}</button>`;
}

function rogueNotice(v) {
  const notes = [...v.warnings];
  if (v.starts_count === "0") notes.push("开始次数为 0，本任务不运行。");
  if (Number(v.starts_count) >= 99999) notes.push("开始次数很大，可能长时间运行。请确认停止条件。");
  if (v.mode === 1 && !v.investment_enabled) notes.push("刷源石锭不会自动开启投资，请手动勾选投资源石锭。");
  if ([4, 30003].includes(v.mode) && !(v.mode === 4 && v.start_with_elite_two && v.only_start_with_elite_two)) notes.push("准备局和目标局均计入开始次数。仅 1 次可能只够准备局，未命中会放弃重开。");
  if (v.mode === 4 && v.awards.random) notes.push("随机收藏品可能消耗全部局内源石锭。");
  if (v.theme === "黑流树海") {
    const client = activeClientType();
    if (client === "YoStarKR") notes.push(v.kr_blackflow_enabled
      ? "韩服需 MaaCore v6.24.0 及适配资源。建议先观察一次探索，核对识别和路线。"
      : "韩服黑流树海默认关闭。请在常规设置中确认启用后再运行。");
    else if (!["Official", "Bilibili"].includes(client)) notes.push("黑流树海暂不支持当前区服。");
  }
  if (v.mode === 4 && v.start_with_elite_two && v.operators[0]?.use_support) notes.push("第一顺位助战与凹精二直升冲突，请关闭其中一项。");
  return notes.map(escapeHtmlFallback).join("<br>");
}

function rogueCounts(v, advanced) {
  return `<div class="rogueBody">
    <label class="rogueField">开始探索次数 · 0 不运行<input id="paramRoguelikeStarts" type="number" min="0" max="${ROGUE_MAX}" step="1" value="${v.starts_count}" required /></label>
    <div class="rogueActions">${[1, 5, 10].map(n => rogueAction(`starts-${n}`, `${n} 次`)).join("")}</div>
    ${checkRow("investment_enabled", "投资源石锭", v.investment_enabled)}
    ${v.investment_enabled ? `<label class="rogueField">投资次数上限 · 0 不设上限<input id="paramRoguelikeInvestCount" type="number" min="0" max="${ROGUE_MAX}" step="1" value="${v.investments_count}" required /></label>
      ${checkRow("stop_when_investment_full", "投资满后停止探索", v.stop_when_investment_full)}
      ${v.mode === 1 && v.theme !== "黑流树海" ? checkRow("investment_with_more_score", "投资后顺带购物", v.investment_with_more_score) : ""}` : ""}
    ${advanced && v.theme !== "傀影" ? checkRow("stop_at_final_boss", "在第五层 BOSS 前停止", v.stop_at_final_boss) : ""}
    ${advanced ? checkRow("stop_at_max_level", "满级后自动停止", v.stop_at_max_level) : ""}
    ${advanced ? checkRow("delay_abort", "战斗中显示「战斗后停止」", v.delay_abort) : ""}
    ${advanced && v.delay_abort ? '<p class="rogueNote">点击后最多等待 10 分钟，再停止整个队列。期间可立即停止。</p>' : ""}
  </div>`;
}

function renderRoguelikeGeneral(p) {
  const v = normalizeRoguelikeParams(p);
  const { theme, mode, difficulty, strategy } = v;
  const fast = theme === "黑流树海" && mode === 0 && v.blackflow_fast_pass;
  const skipRecruit = theme === "萨卡兹" && mode === 1 && v.squad === "点刺成锭分队";
  return `<div class="maaParams wideForm rogueForm" id="rogueForm">
    ${rogueSelect("paramRoguelikeTheme", "肉鸽主题", rogueChoices(ROGUELIKE_THEMES, theme), theme)}
    ${theme === "黑流树海" && activeClientType() === "YoStarKR" ? checkRow("kr_blackflow_enabled", "启用韩服黑流树海（实验性）", v.kr_blackflow_enabled) : ""}
    ${rogueSelect("paramRoguelikeStrategy", "策略", rogueChoices(roguelikeStrategyOptions(theme), strategy), strategy)}
    ${rogueSelect("paramRoguelikeDifficulty", "难度", rogueChoices(roguelikeDifficultyOptions(theme), difficulty), difficulty)}
    <p class="rogueNote">未解锁的难度按已解锁最高档执行。${mode === 4 && theme === "傀影" ? "傀影刷开局不切换难度。" : ""}</p>
    <p id="rogueWarning" role="status">${rogueNotice(v)}</p>
    ${rogueCounts(v, false)}
    ${mode === 6 ? '<p class="rogueNote">月度小队使用游戏预设，忽略常规分队、职业组和干员顺位。</p>' : fast ? '<p class="rogueNote">已在高级设置开启机械师快速飞三层，将覆盖常规分队、职业组和干员。</p>' : `
      ${rogueSelect("paramRoguelikeSquad", mode === 30003 ? "目标局分队" : "开局分队", [{value:"",label:"未指定（核心默认）"}, ...roguelikeSquadOptions(theme, strategy)], v.squad)}
      ${rogueSelect("paramRoguelikeRoles", "开局职业组", [{value:"",label:"未指定（核心默认）"}, ...roguelikeRoleOptions(theme)], v.roles)}
      ${skipRecruit ? '<p class="rogueNote">点刺成锭分队投资时直接放弃招募。</p>' : renderRoguelikeStartOperators(v)}`}
    ${mode === 30003 ? '<p class="rogueNote">高级设置可指定准备局、奖励与实托邦。准备局默认继承常规配置；目标局仅在凹实托邦时招募。</p>' : ""}
  </div>`;
}

function renderRoguelikeAdvanced(p) {
  const v = normalizeRoguelikeParams(p);
  const { theme, mode } = v;
  const seeded = theme === "萨卡兹" && mode === 1 && ["点刺成锭分队", "后勤分队"].includes(v.squad);
  return `<div class="maaParams wideForm rogueForm" id="rogueForm" data-advanced>
    <strong class="rogueHeading">${escapeHtmlFallback(`${theme} · ${v.strategy.split("，")[0]} · ${v.difficulty}`)}</strong>
    <p id="rogueWarning" role="status">${rogueNotice(v)}</p>
    ${rogueGroup("limits", "探索与停止条件", rogueCounts(v, true))}
    ${mode === 6 ? rogueGroup("monthly", "月度小队", checkRow("monthly_squad_auto_iterate", "自动切换月度小队", v.monthly_squad_auto_iterate) + checkRow("monthly_squad_check_comms", "检查小队通信解锁进度", v.monthly_squad_check_comms)) : ""}
    ${mode === 7 ? checkRow("deep_exploration_auto_iterate", "深入调查自动切换", v.deep_exploration_auto_iterate) : ""}
    ${theme === "水月" ? checkRow("refresh_trader_with_dice", "用骰子刷新商店", v.refresh_trader_with_dice) : ""}
    ${theme === "萨米" ? renderSami(v) : ""}
    ${theme === "界园" && mode === 20001 ? rogueSelect("find_playTime_target", "常乐节点目标", [{label:"令 · 掷地有声",value:1},{label:"黍 · 种因得果",value:2},{label:"年 · 三缺一",value:3}], v.find_playTime_target) : ""}
    ${theme === "黑流树海" ? renderBlackFlowFields(v) : mode === 4 ? renderRogueCollectible(v) : ""}
    ${seeded || v.seed || v.start_with_seed ? rogueGroup("seed", "种子开局", `
      <p class="rogueNote">仅萨卡兹刷源石锭且选择点刺成锭分队或后勤分队时生效。限 1–64 位字母、数字、下划线或短横线，不能为 true 或 false。留空不启用。</p>
      ${checkRow("start_with_seed", "使用指定种子", v.start_with_seed)}
      ${rogueText("paramRoguelikeSeed", "种子", v.seed, "请输入种子", !v.start_with_seed && (!v.seed || validRogueSeed(v.seed)))}`, seeded) : ""}
  </div>`;
}

function renderSami(v) {
  const collapse = v.mode === 5;
  return rogueGroup("sami", "密文板与坍缩范式", `
    ${checkRow("use_foldartal", "使用密文板", v.use_foldartal)}
    ${v.mode === 4 ? `${checkRow("first_floor_foldartal", "凹第一层远见密文板", v.first_floor_foldartal)}
      ${rogueText("paramRoguelikeFoldartalName", "期望的密文板名", v.first_floor_foldartal_name, "如：生命", !v.first_floor_foldartal)}
      ${v.squad === "生活至上分队" ? rogueText("paramRoguelikeFoldartals", "开局密文板 · 需全部获得", v.start_foldartal_list, "逗号分隔，如：风声,感知") : '<p class="rogueNote">选择生活至上分队后可指定开局密文板。</p>'}` : ""}
    ${checkRow("check_collapsal_paradigms", "检测坍缩范式", v.check_collapsal_paradigms, "", collapse && v.check_collapsal_paradigms)}
    ${v.check_collapsal_paradigms ? checkRow("double_check_collapsal_paradigms", "防漏检测（多检一次）", v.double_check_collapsal_paradigms) : ""}
    ${collapse && v.check_collapsal_paradigms ? rogueText("paramRoguelikeCollapsal", "期望坍缩范式 · 逗号分隔", v.expected_collapsal_paradigms, "如：目空一些,睁眼瞎") : ""}`);
}

const ROGUE_AWARDS = [
  ["hot_water", "热水壶", "热水"], ["shield", "护盾", "盾"], ["ingot", "源石锭"], ["hope", "希望"], ["random", "随机奖励", "随机"],
  ["key", "钥匙"], ["dice", "骰子"], ["ideas", "思绪", "构想"], ["ticket", "票券", "入场券"]
];

function collectibleAwardOptions(theme) {
  const extra = { 水月: ["key", "dice"], 萨卡兹: ["ideas"], 界园: ["ticket"] };
  return ROGUE_AWARDS.filter(([key], i) => i < 5 ? !(theme === "界园" && key === "hope") : extra[theme]?.includes(key));
}

function collectibleAwardState(p) {
  const raw = p.collectible_mode_start_list;
  const awards = typeof raw === "string" || Array.isArray(raw) ? Object.fromEntries(rogueSplit(rogueListText(raw)).map(key => [key, true])) : raw || {};
  return Object.fromEntries(ROGUE_AWARDS.map(([key, ...labels]) => [key, awards[[key, ...labels].find(k => Object.hasOwn(awards, k))] === true]));
}

function renderRogueCollectible(v) {
  const support = v.operators[0]?.use_support === true;
  return rogueGroup("start", "刷开局与烧水", `
    ${checkRow("start_with_elite_two", "凹精二直升开局", v.start_with_elite_two, "", support && !v.start_with_elite_two)}
    <p class="rogueNote">${support ? "请先关闭第一顺位助战。" : "建议使用水月或萨米的职业战术分队。"}</p>
    ${v.start_with_elite_two ? checkRow("only_start_with_elite_two", "仅凹精二直升，忽略其他开局条件", v.only_start_with_elite_two) : ""}
    ${v.start_with_elite_two && v.only_start_with_elite_two ? "" : `
      ${checkRow("collectible_mode_shopping", "烧水时购物", v.collectible_mode_shopping)}
      ${rogueSelect("paramRoguelikeCollectibleSquad", "烧水分队", [{value:"",label:"沿用开局分队"}, ...roguelikeSquadOptions(v.theme, v.strategy)], v.collectible_mode_squad)}
      <strong>期望的开局奖励</strong><div class="rogueChecks">${collectibleAwardOptions(v.theme).map(([key, label]) => checkRow(`collectibleAward_${key}`, label, v.awards[key])).join("")}</div>`}`);
}

// 与同一份视图值比较，不把未修改的默认值、隐藏项、旧键或展示名写回配置。
function rogueChanged(id, before, snapshot) {
  const field = $(id);
  if (!field || field.disabled) return false;
  const value = field.type === "checkbox" ? field.checked : field.value;
  return snapshot || value !== before;
}

function collectRoguelikeParams(previous) {
  const snapshot = previous === undefined, old = previous || {}, patch = {};
  const v = normalizeRoguelikeParams(old);
  const changed = (id, before) => rogueChanged(id, before, snapshot);
  const set = (key, value) => {
    patch[key] = value;
    for (const alias of ROGUE_ALIASES[key] || []) if (Object.hasOwn(old, alias)) patch[alias] = value;
  };
  if (changed("paramRoguelikeTheme", v.theme)) {
    patch.theme = valueOf("paramRoguelikeTheme", "");
    if (!ROGUELIKE_THEMES.includes(patch.theme)) throw new Error("请选择肉鸽主题。");
  }
  const theme = patch.theme ?? v.theme;
  const strategies = roguelikeStrategyOptions(theme);
  const strategyChanged = changed("paramRoguelikeStrategy", v.strategy);
  if (strategyChanged || (patch.theme && !strategies.includes(v.strategy))) {
    patch.strategy = strategyChanged ? valueOf("paramRoguelikeStrategy", strategies[0]) : strategies[0];
    if (!strategies.includes(patch.strategy)) throw new Error("请重新选择当前主题的策略。");
    patch.mode = roguelikeModeForStrategy(patch.strategy);
    if (patch.mode === 20001 && !Object.hasOwn(old, "find_playTime_target")) patch.find_playTime_target = 1;
    if (patch.mode === 30001 && !Object.hasOwn(old, "blackflow_cultivation_target")) patch.blackflow_cultivation_target = "swaddled_cat";
    if (patch.mode === 30003) {
      if (!Object.hasOwn(old, "blackflow_start_animals")) patch.blackflow_start_animals = [];
      if (!Object.hasOwn(old, "blackflow_start_rewards")) patch.blackflow_start_rewards = 0;
    }
  }
  const strategy = patch.strategy ?? v.strategy;
  if (changed("paramRoguelikeDifficulty", v.difficulty)) {
    patch.difficulty = valueOf("paramRoguelikeDifficulty", "");
    if (!roguelikeDifficultyOptions(theme).includes(patch.difficulty)) throw new Error("请选择有效难度。");
  } else if (patch.theme && v.difficulty) {
    const next = rogueDifficulty(theme, v.difficulty) || "不切换 (-1)";
    if (next !== v.difficulty) patch.difficulty = next;
  }
  for (const [key, id, fallback, options] of [
    ["squad", "paramRoguelikeSquad", "指挥分队", roguelikeSquadOptions(theme, strategy)],
    ["roles", "paramRoguelikeRoles", ROGUELIKE_BASE_ROLES[1], roguelikeRoleOptions(theme)]
  ]) {
    if (changed(id, v[key])) patch[key] = valueOf(id, "");
    else if (v[key] && (patch.theme || patch.strategy) && !options.includes(v[key])) {
      const prior = key === "squad" ? roguelikeSquadOptions(v.theme, v.strategy) : roguelikeRoleOptions(v.theme);
      if (prior.includes(v[key])) patch[key] = fallback;
    }
  }
  for (const [id, key] of [["paramRoguelikeStarts", "starts_count"], ["paramRoguelikeInvestCount", "investments_count"], ["find_playTime_target", "find_playTime_target"]]) {
    if (!changed(id, v[key])) continue;
    const n = rogueInt($(id).value);
    if (n === null || n < 0) throw new Error(`请填写 0 至 ${ROGUE_MAX} 的整数，不可留空。`);
    if (id === "find_playTime_target" && (n < 1 || n > 3)) throw new Error("请选择常乐节点目标。");
    set(key, n);
  }
  for (const key of ROGUE_FLAGS) if (changed(key, v[key])) set(key, boolOf(key));
  if (patch.start_with_elite_two === false && v.only_start_with_elite_two) patch.only_start_with_elite_two = false;
  for (const [key, name, id] of [["start_with_seed", "seed", "paramRoguelikeSeed"], ["first_floor_foldartal", "first_floor_foldartal_name", "paramRoguelikeFoldartalName"]]) {
    if (!changed(key, v[key]) && !changed(id, v[name])) continue;
    const text = valueOf(id, v[name]);
    if (/[\x00-\x1f\x7f-\x9f\u2028\u2029]/.test(text)) throw new Error("种子和密文板不能含控制字符。");
    const enabled = $(key) ? boolOf(key) : !!text;
    if (key === "start_with_seed" && text && !validRogueSeed(text)) throw new Error("种子限 1–64 位英文字母、数字、下划线或短横线，不能为 true 或 false。");
    set(key, enabled && text ? text : enabled);
    patch[name] = text;
  }
  for (const [key, id] of [["start_foldartal_list", "paramRoguelikeFoldartals"], ["expected_collapsal_paradigms", "paramRoguelikeCollapsal"]]) {
    if (changed(id, v[key])) set(key, rogueSplit($(id).value));
  }
  if (snapshot && patch.start_foldartal_list) patch.first_floor_foldartals = patch.start_foldartal_list;
  if (changed("paramRoguelikeCollectibleSquad", v.collectible_mode_squad)) patch.collectible_mode_squad = valueOf("paramRoguelikeCollectibleSquad", "");
  for (const [key] of collectibleAwardOptions(theme)) {
    const id = `collectibleAward_${key}`;
    if (!changed(id, v.awards[key])) continue;
    const awards = old.collectible_mode_start_list;
    patch.collectible_mode_start_list ??= snapshot ? {} : awards && typeof awards === "object" && !Array.isArray(awards) ? { ...awards } : { ...v.awards };
    patch.collectible_mode_start_list[key] = boolOf(id);
  }
  collectRoguelikeModernParams(patch, old, v, changed);
  return patch;
}

function syncRoguelikeForm(p, target) {
  const panel = $("rogueForm");
  if (!panel?.contains(target)) return;
  // 输入框失焦时不要替换下一次点击的目标；只有联动的选择和开关需要重建。
  if (target.tagName !== "SELECT" && target.type !== "checkbox") {
    $("rogueWarning").innerHTML = rogueNotice(normalizeRoguelikeParams(p));
    if (target.id === "blackflowPriority" && $("blackflowOrder")) {
      $("blackflowOrder").innerHTML = blackFlowPriorityRows(p.blackflow_start_reward_priority);
    }
    return;
  }
  const groups = [...panel.querySelectorAll("details")].map(d => [d.id, d.open]);
  const focused = document.activeElement === target;
  panel.outerHTML = panel.hasAttribute("data-advanced") ? renderRoguelikeAdvanced(p) : renderRoguelikeGeneral(p);
  for (const [id, open] of groups) if ($(id)) $(id).open = open;
  if (focused) $(target.id)?.focus({ preventScroll: true });
}

function moveBlackFlowReward(row, target, action) {
  const order = $("blackflowOrder"), input = $("blackflowPriority");
  if (!input || input.disabled || !order?.contains(row) || !order.contains(target) || row === target ||
      selectedTask()?.type !== "Roguelike" || isProfileEditingLocked() || state.currentView !== "basement") return;
  // Move only the currently rendered order. A stale drag must not overwrite
  // a new profile, a changed list or an uncommitted batch edit.
  const keys = [...order.children].map(item => item.dataset.rewardKey);
  if (!rogueValidPriority(keys) || JSON.stringify(keys) !== JSON.stringify(selectedTask().params.blackflow_start_reward_priority)) return;
  try {
    if (keys.join() !== parseBlackFlowPriority(input.value).join()) return;
  } catch { return; }
  const from = keys.indexOf(row.dataset.rewardKey), to = keys.indexOf(target.dataset.rewardKey);
  if (from < 0 || to < 0) return;
  keys.splice(to, 0, ...keys.splice(from, 1));
  input.value = blackFlowPriorityText(keys);
  input.dispatchEvent(new Event("change", {bubbles:true}));
  const moved = order.children[to];
  if (moved?.dataset.rewardKey !== keys[to]) return;
  const button = action && moved.querySelector(`[data-rogue-action="${action}"]:enabled`);
  (button || moved.querySelector("button:enabled"))?.focus();
}

function onBlackFlowDrag(event) {
  const order = $("blackflowOrder");
  if (!order) return;
  const row = event.target.closest("[data-reward-key]");
  const source = order.querySelector(".dragging");
  if (event.type === "dragend" || event.type === "drop") {
    source?.classList.remove("dragging");
    order.querySelector(".rewardTarget")?.classList.remove("rewardTarget");
  }
  if (!row || !order.contains(row)) return;
  if (event.type === "dragstart") {
    if (isProfileEditingLocked() || !event.dataTransfer) return event.preventDefault();
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("application/x-maa-reward", row.dataset.rewardKey);
    row.classList.add("dragging");
  } else if (source && event.type === "dragover") {
    event.preventDefault();
    order.querySelector(".rewardTarget")?.classList.remove("rewardTarget");
    if (source !== row) row.classList.add("rewardTarget");
  } else if (source && event.type === "drop") {
    event.preventDefault();
    if (event.dataTransfer?.getData("application/x-maa-reward") === source.dataset.rewardKey) {
      moveBlackFlowReward(source, row);
    }
  }
}

function editRoguelike(button) {
  if (selectedTask()?.type !== "Roguelike" || isProfileEditingLocked() || button.disabled || !$("rogueForm")?.contains(button)) return;
  if (state.currentView && state.currentView !== "basement") return;
  const action = button.dataset.rogueAction;
  if (action === "priority-up" || action === "priority-down") {
    const row = button.closest("[data-reward-key]");
    return moveBlackFlowReward(row, action === "priority-up" ? row.previousElementSibling : row.nextElementSibling, action);
  }
  let input;
  if (/^starts-(1|5|10)$/.test(action)) {
    input = $("paramRoguelikeStarts");
    input.value = action.slice(7);
  } else if (action === "priority") {
    input = $("blackflowPriority");
    if (!input || input.disabled) return;
    input.value = blackFlowPriorityText(BLACKFLOW_PRIORITY);
  } else {
    const move = /^(startOper|prepOper)-up-([12])$/.exec(action);
    if (!move) return;
    const [, prefix, index] = move;
    input = $(`${prefix}${index - 1}`);
    const next = $(`${prefix}${index}`);
    if (!input?.value || !next?.value || input.disabled || next.disabled) return;
    const first = $(`${prefix}Support${index - 1}`), second = $(`${prefix}Support${index}`);
    if (![...input.options].some(o => o.value === next.value) || ![...next.options].some(o => o.value === input.value)) return;
    [input.value, next.value] = [next.value, input.value];
    [first.checked, second.checked] = [second.checked, first.checked];
  }
  input.dispatchEvent(new Event("change", { bubbles: true }));
  if (action === "priority" && !$("rogue-priority-text")?.open) return;
  $(input.id)?.focus();
}
