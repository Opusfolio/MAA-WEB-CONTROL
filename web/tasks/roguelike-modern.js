const BLACKFLOW_REWARD_OPTIONS = [
  ["unnumbered_item", "未编号物", "获得 1 件普通收藏品"],
  ["survey_advance", "调查预付款", "获得 8 源石锭"],
  ["space_lease", "空间租赁", "花费 6 源石锭，零件箱容量 +2"],
  ["regression_compensation", "退行补偿", "目标生命值上限 −2，获得 1 件随机收藏品"],
  ["forest_ride", "林间代步", "获得 1 件加工品"],
  ["nest_parasitism", "巢寄生", "零件箱容量 −1，获得 1 件稀有收藏品"],
  ["pegasus", "襁褓天马", "每层额外获得 1 行动力"],
  ["hippogriff", "襁褓骏鹰", "初始希望 +1，前两层揭露全部视野"],
  ["dragon", "襁褓巨龙", "前两层敌人生命上限 −50%"],
  ["hydra", "襁褓九头蛇", "敌人攻击和生命 +30%，每进一层我方攻击和生命 +10%"],
  ["bai_ze", "襁褓白泽", "提高临时招募干员的出现概率"],
  ["golden_crow", "襁褓金乌", "进入第三层血色空脉时获得 3 件随机收藏品"]
];
const BLACKFLOW_PRIORITY = [6, 2, 4, 0, 1, 3, 5, 7, 8, 9, 10, 11].map(i => BLACKFLOW_REWARD_OPTIONS[i][0]);
const BLACKFLOW_SERPENT = "swaddled_feathered_serpent";
const BLACKFLOW_ANIMAL_OPTIONS = [
  { label: "襁褓猫", value: "swaddled_cat", effect: "下一局初始源石锭 +5" },
  { label: "襁褓犬", value: "swaddled_dog", effect: "下一局初始希望 +1" },
  { label: "襁褓三头犬", value: "swaddled_cerberus", effect: "下一局可多选一次支援，培育局须通过两层" },
  { label: "襁褓羽蛇", value: BLACKFLOW_SERPENT, effect: "下一局支援增加一个随机蓝色襁褓生灵，培育局须通过两层" }
];
const BLACKFLOW_STRATEGIES = [
  {label:"第一结局",value:"ending1"}, {label:"第二结局",value:"ending2"}, {label:"第三结局",value:"ending3"},
  {label:"快速刷分",value:"burn"}, {label:"刷分并投资",value:"burn_with_investment"}
];

function rogueOperators(p, preparation = false) {
  const key = preparation ? "collectible_mode_core_char_list" : "core_char_list";
  const list = Object.hasOwn(p, key) || preparation ? p[key] : [{ name: rogueValue(p, "core_char", ""), use_support: rogueValue(p, "use_support", false) }];
  if (!Array.isArray(list)) return [];
  return list.map(item => ({ name: typeof item?.name === "string" ? item.name.trim() : "", use_support: item?.use_support === true }));
}

function rogueOperatorRoles() {
  const available = activeClientOptions()?.operators ?? UI_OPTIONS?.operators;
  const roles = new Map();
  for (const {name, role} of Array.isArray(available) ? available : []) {
    roles.set(name, roles.has(name) && roles.get(name) !== role ? null : role);
  }
  return roles;
}

function roguelikeOperatorOptions(theme) {
  const dynamic = activeClientOptions()?.roguelike?.operators?.[theme] ?? UI_OPTIONS?.roguelike?.operators?.[theme];
  if (Array.isArray(dynamic) && dynamic.length) return dynamic;
  return ROGUELIKE_OPERATOR_OPTIONS[theme] || ["", "机械师", ...ROGUELIKE_OPERATOR_OPTIONS["萨卡兹"]];
}

function rogueOperatorError(list) {
  const names = new Set(), roles = new Set(), available = rogueOperatorRoles();
  if (list.length > 3) return "开局干员最多三位。";
  for (const { name } of list) {
    const role = available.get(name);
    if (names.has(name)) return "开局干员不能重复。";
    if (role && roles.has(role)) return "开局干员职业不能重复。";
    names.add(name);
    roles.add(role);
  }
  return "";
}

function renderRoguelikeStartOperators(v) {
  const elite = v.mode === 4 && v.start_with_elite_two;
  return rogueGroup("operators", "开局干员顺位", `
    <p class="rogueNote">最多三位，职业不能重复。建议高希望消耗的干员靠前；不指定或没找到时由核心自动招募。各服均保存中文名。</p>
    ${elite ? '<p class="rogueNote">已开启凹精二直升，不能借第一顺位助战。</p>' : ""}
    ${renderStartOperatorList(v.operators, v.theme, "startOper", elite)}
    ${checkRow("use_nonfriend_support", "允许非好友助战（所有顺位）", v.use_nonfriend_support, "", ![...v.operators, ...(v.mode === 30003 ? v.preparation : [])].some(o => o.name && o.use_support))}`);
}

function renderStartOperatorList(opers, theme, prefix, elite = false) {
  const available = rogueOperatorRoles();
  const roles = { Caster:"术师", Medic:"医疗", Pioneer:"先锋", Sniper:"狙击", Special:"特种", Support:"辅助", Tank:"重装", Warrior:"近卫" };
  const names = roguelikeOperatorOptions(theme).map(normalizeOption).map(x => x.value).filter(x => !available.size || available.has(x));
  // 旧档可能保存了不在当前资源推荐表内的干员；保留原名、可换位，不默认改派。
  const options = [{value:"",label:"不指定"}];
  for (const name of new Set([...names, ...opers.map(o => o.name)])) {
    if (!name) continue;
    const localized = typeof operatorDisplayName === "function" ? operatorDisplayName(name) : name;
    const role = roles[available.get(name)];
    options.push({value:name, label:`${localized}${role ? ` · ${role}` : ""}${names.includes(name) ? "" : "（旧配置）"}`});
  }
  const error = rogueOperatorError(opers.filter(o => o.name));
  return `${error ? `<p class="rogueAlert">${error}</p>` : ""}${[0, 1, 2].map(i => {
    const name = opers[i]?.name ?? "", support = opers[i]?.use_support;
    const disabled = !name && i > 0 && !opers[i-1]?.name;
    return `<div class="rogueOperator">
      ${rogueSelect(`${prefix}${i}`, `第 ${i + 1} 顺位`, options, name, disabled)}
      <div class="rogueActions">${checkRow(`${prefix}Support${i}`, "借助战", support, "", !name || (i === 0 && elite && !support))}
      ${i ? rogueAction(`${prefix}-up-${i}`, "上移", !name || !opers[i-1]?.name || (i === 1 && elite && support)) : ""}</div></div>`;
  }).join("")}`;
}

function collectRogueOperators(list, prefix, old, changed) {
  const result = [];
  let edited = false;
  for (let i = 0; i < 3; i++) {
    const item = list[i], id = `${prefix}${i}`, support = `${prefix}Support${i}`;
    const renamed = changed(id, item?.name ?? ""), toggled = changed(support, item?.use_support === true);
    edited ||= renamed || toggled;
    const name = renamed ? valueOf(id, "") : item?.name;
    if (!name) continue;
    const original = Array.isArray(old) ? old.find(o => o?.name === name) : null;
    result.push({ ...original, name, use_support: toggled ? boolOf(support) : item?.use_support === true });
  }
  if (!edited) return;
  const error = rogueOperatorError(result);
  if (error) throw new Error(error);
  return result;
}

function blackFlowPriorityText(list) {
  return list.map(key => BLACKFLOW_REWARD_OPTIONS.find(([id]) => id === key)?.[1] ?? String(key)).join("\n");
}

function rogueValidPriority(list) {
  return Array.isArray(list) && list.length && list.every(id => BLACKFLOW_PRIORITY.includes(id)) && new Set(list).size === list.length;
}

function parseBlackFlowPriority(text) {
  const keys = text.split(/\r?\n/).map(n => n.trim()).filter(Boolean)
    .map(n => BLACKFLOW_REWARD_OPTIONS.find(([id, label]) => n === id || n === label)?.[0]);
  if (!rogueValidPriority(keys)) throw new Error("实托邦优先级不能为空，奖励名须有效且不能重复。");
  return keys;
}

function blackFlowPriorityRows(keys) {
  if (!rogueValidPriority(keys)) return "";
  return keys.map((key, i) => {
    const [, label, effect] = BLACKFLOW_REWARD_OPTIONS.find(([id]) => id === key);
    const move = (direction, text, disabled) =>
      `<button type="button" data-rogue-action="priority-${direction}" aria-label="${text}${label}，当前第 ${i+1} 位"${disabled ? " disabled" : ""}>${text}</button>`;
    return `<li draggable="true" data-reward-key="${key}">
      <span title="${effect}">${i+1}. ${label}</span>
      ${move("up", "上移", i === 0)}${move("down", "下移", i === keys.length-1)}
    </li>`;
  }).join("");
}

function renderBlackFlowPriority(v) {
  const valid = v.priorityText && rogueValidPriority(v.priority);
  return `<strong>实托邦选卡优先级</strong>
    <p class="rogueNote">命中后从上往下选择在场的第一张卡。第一层未遇到实托邦时重开。可拖动或点按钮排序，蓝色奖励也可参与选卡。</p>
    <ol class="rewardOrder" id="blackflowOrder" aria-label="支援选卡顺序">${valid ? blackFlowPriorityRows(v.priority) : ""}</ol>
    <details id="rogue-priority-text"${valid ? "" : " open"}><summary>批量编辑顺序</summary>
      <label class="rogueField">每行一个奖励名，不可重复<textarea id="blackflowPriority" rows="7">${escapeHtmlFallback(v.priorityText)}</textarea></label>
    </details>
    ${rogueAction("priority", "恢复推荐顺序")}`;
}

function blackFlowAnimalTips(values) {
  return BLACKFLOW_ANIMAL_OPTIONS.filter(item => values.includes(item.value))
    .map(item => `<p class="rogueNote">${item.label} · ${item.effect}。</p>`).join("");
}

function normalizeBlackFlow(p, v) {
  v.blackflow_strategy = String(rogueValue(p, "blackflow_strategy", "ending1"));
  v.blackflow_cultivation_target = String(rogueValue(p, "blackflow_cultivation_target", "swaddled_cat"));
  if (v.mode === 0 && !v.blackflow_fast_pass && v.blackflow_strategy === "burn_with_investment" && !v.investment_enabled) {
    v.warnings.push("刷分并投资须显式开启投资，或改用快速刷分。");
  }
  if (v.mode !== 30003) return;
  const animals = rogueValue(p, "blackflow_start_animals", []);
  const mask = rogueInt(rogueValue(p, "blackflow_start_rewards", 0));
  v.animals = Array.isArray(animals) ? animals : [];
  v.hasSerpent = v.animals.includes(BLACKFLOW_SERPENT);
  v.rewards = mask !== null && mask >= 0 && mask <= 4095 ? mask : null;
  v.override = Array.isArray(p.collectible_mode_core_char_list);
  v.priority = rogueValue(p, "blackflow_start_reward_priority", BLACKFLOW_PRIORITY);
  v.priorityText = Array.isArray(v.priority) ? blackFlowPriorityText(v.priority) : "";
  v.canUtopia = v.difficulty.startsWith("MAX") || Number(v.difficulty) >= 6;
  if (!validBlackFlowAnimals(animals)) v.warnings.push("准备局动物无效：最多两只，羽蛇最多一只。");
  if (v.rewards === null) v.warnings.push("开局奖励掩码必须为 0 至 4095 的整数，请重新勾选。");
  if (!v.hasSerpent && (v.rewards & ~63)) v.warnings.push(v.rewards & 63 ? "准备局没有要求羽蛇，蓝色奖励不参与筛选。" : "只选蓝色奖励时须在准备局要求一只羽蛇。");
  if (v.blackflow_start_utopia && !v.canUtopia) v.warnings.push("实托邦要求目标难度至少为 6，请修改常规难度或关闭实托邦。");
  if (v.blackflow_start_utopia && (!Object.hasOwn(p, "blackflow_start_reward_priority") || !rogueValidPriority(v.priority))) {
    v.warnings.push("实托邦选卡优先级缺失或无效，请重新填写或恢复推荐顺序。");
    if (!Object.hasOwn(p, "blackflow_start_reward_priority")) v.priorityText = "";
  }
}

function validBlackFlowAnimals(animals) {
  return Array.isArray(animals) && animals.length <= 2 && animals.every(id => BLACKFLOW_ANIMAL_OPTIONS.some(o => o.value === id))
    && animals.filter(id => id === BLACKFLOW_SERPENT).length <= 1;
}

function renderBlackFlowFields(v) {
  const fast = checkRow("blackflow_fast_pass", "满天赋机械师快速飞三层", v.blackflow_fast_pass);
  const fastTip = '<p class="rogueNote">开启时固定使用特勤分队、稳扎稳打和自有机械师。请确认机械师已精二且天赋点满，可用「结构性原理」从第二层飞到第三层。关闭后恢复原配置。</p>';
  if (v.mode === 0) return rogueGroup("blackflow", "黑流树海 · 刷等级", `
    ${rogueSelect("blackflow_strategy", "刷等级目标", BLACKFLOW_STRATEGIES, v.blackflow_strategy, v.blackflow_fast_pass)}
    ${fast}${fastTip}<p class="rogueNote">准备局分队与奖励筛选仅用于黑流树海刷开局。</p>`);
  if (v.mode === 1) return '<p class="rogueNote">黑流树海沿短路线前往第一层普通商店。请检查投资开关和次数。</p>';
  if (v.mode === 30001) return rogueSelect("blackflow_cultivation_target", "培育目标", BLACKFLOW_ANIMAL_OPTIONS, v.blackflow_cultivation_target)
    + blackFlowAnimalTips([v.blackflow_cultivation_target]);
  if (v.mode !== 30003) return "";
  const inherit = { value: "", label: "沿用常规配置" };
  const animalOptions = [{value:"", label:"不指定"}, ...BLACKFLOW_ANIMAL_OPTIONS];
  return rogueGroup("preparation", "准备局 · 培育与开局", `
    <p class="rogueNote">指定难度时准备局使用 0 难度。可选 0 至 2 只动物，允许重复，羽蛇最多一只。全部满足并到第三层后重开。</p>
    ${[0, 1].map(i => rogueSelect(`blackflowAnimal${i}`, `准备局动物 ${i+1}`, animalOptions, v.animals[i] ?? "")).join("")}
    ${blackFlowAnimalTips(v.animals)}
    ${fast}${fastTip}
    ${v.blackflow_fast_pass ? "" : `
      ${rogueSelect("paramRoguelikeCollectibleSquad", "准备局分队", [inherit, ...roguelikeSquadOptions(v.theme, v.strategy)], v.collectible_mode_squad)}
      ${rogueSelect("blackflowPreparationRoles", "准备局职业组", [inherit, ...roguelikeRoleOptions(v.theme)], v.collectible_mode_roles)}
      ${checkRow("blackflowPreparationOverride", "准备局使用独立开局干员", v.override)}
      <p class="rogueNote">关闭则继承常规顺位；开启但留空则由核心自动招募。最多三位，职业不能重复。</p>
      ${v.override ? renderStartOperatorList(v.preparation, "黑流树海", "prepOper") : ""}`}`) +
    rogueGroup("rewards", "目标局 · 支援奖励", `
      <p class="rogueNote">命中任一奖励即保留目标局。未勾选有效奖励则不筛选。后六项蓝色奖励仅在准备局要求羽蛇时生效。</p>
      <div class="rogueChecks">${BLACKFLOW_REWARD_OPTIONS.map(([,label,effect], i) => checkRow(`blackflowReward${i}`, `<span title="${effect}">${label}</span>`, Boolean(v.rewards & (1 << i)), "", i >= 6 && !v.hasSerpent)).join("")}</div>
      <details id="rogue-reward-effects"><summary>查看 12 种奖励效果</summary>
        <div class="rogueBody">${BLACKFLOW_REWARD_OPTIONS.map(([,label,effect]) => `<p class="rogueNote">${label} · ${effect}</p>`).join("")}</div>
      </details>
      ${checkRow("blackflow_start_utopia", "凹第一层实托邦（目标难度至少 6）", v.blackflow_start_utopia, "", !v.canUtopia && !v.blackflow_start_utopia)}
      ${v.blackflow_start_utopia || !rogueValidPriority(v.priority) ? renderBlackFlowPriority(v)
        : '<p class="rogueNote">未开实托邦时，命中后停在选择支援页，不选卡。</p>'}`);
}

function collectRoguelikeModernParams(patch, old, v, changed) {
  const list = collectRogueOperators(v.operators, "startOper", old.core_char_list, changed);
  if (list) {
    patch.core_char_list = list;
    for (const key of ["core_char", "operator"]) if (Object.hasOwn(old, key)) patch[key] = list[0]?.name || "";
    for (const key of ["use_support", "use_support_unit"]) if (Object.hasOwn(old, key)) patch[key] = list[0]?.use_support === true;
  }
  if ((list || patch.start_with_elite_two || patch.mode === 4) && (patch.mode ?? v.mode) === 4 &&
      (patch.start_with_elite_two ?? v.start_with_elite_two) && (list ?? v.operators)[0]?.use_support) {
    throw new Error("第一顺位借助战与凹精二直升不能同时启用。");
  }
  for (const [key, options] of [["blackflow_strategy", BLACKFLOW_STRATEGIES], ["blackflow_cultivation_target", BLACKFLOW_ANIMAL_OPTIONS]]) {
    if (!changed(key, v[key])) continue;
    const value = valueOf(key, "");
    if (!options.some(o => o.value === value)) throw new Error("黑流树海目标无效。");
    patch[key] = value;
  }
  if (v.theme !== "黑流树海") return;
  if (v.mode === 0 && (patch.blackflow_strategy || patch.investment_enabled === false || patch.blackflow_fast_pass === false)
      && !(patch.blackflow_fast_pass ?? v.blackflow_fast_pass) && !(patch.investment_enabled ?? v.investment_enabled)
      && (patch.blackflow_strategy ?? v.blackflow_strategy) === "burn_with_investment") {
    throw new Error("刷分并投资须显式开启投资，或改用快速刷分。");
  }
  if (v.mode !== 30003) return;
  if (patch.difficulty && v.blackflow_start_utopia && !patch.difficulty.startsWith("MAX") && !(Number(patch.difficulty) >= 6)) {
    throw new Error("实托邦需要目标难度至少为 6，请先关闭实托邦。");
  }
  if (changed("blackflowPreparationRoles", v.collectible_mode_roles)) patch.collectible_mode_roles = valueOf("blackflowPreparationRoles", "").split("（")[0];
  if (changed("blackflowPreparationOverride", v.override)) {
    patch.collectible_mode_core_char_list = boolOf("blackflowPreparationOverride") ? [] : null;
  } else if (v.override) {
    const prep = collectRogueOperators(v.preparation, "prepOper", old.collectible_mode_core_char_list, changed);
    if (prep) patch.collectible_mode_core_char_list = prep;
  }
  if ([0,1].some(i => changed(`blackflowAnimal${i}`, v.animals[i] ?? ""))) {
    const animals = [0,1].map(i => valueOf(`blackflowAnimal${i}`, v.animals[i] ?? "")).filter(Boolean);
    if (!validBlackFlowAnimals(animals)) throw new Error("准备局最多两只动物，羽蛇最多一只。");
    patch.blackflow_start_animals = animals;
  }
  // 未要求羽蛇时仅禁用蓝色筛选，保留已有偏好；实托邦优先级不受限制。
  for (let i = 0; i < (v.hasSerpent ? 12 : 6); i++) {
    const bit = 1 << i, id = `blackflowReward${i}`;
    if (!changed(id, !!(v.rewards & bit))) continue;
    const mask = patch.blackflow_start_rewards ?? v.rewards ?? 0;
    patch.blackflow_start_rewards = boolOf(id) ? mask | bit : mask & ~bit;
  }
  const rewards = patch.blackflow_start_rewards ?? v.rewards;
  if ((patch.blackflow_start_animals || patch.blackflow_start_rewards) && rewards && !(rewards & 63)
      && !(patch.blackflow_start_animals ?? v.animals).includes(BLACKFLOW_SERPENT)) {
    throw new Error("只选蓝色奖励时须要求一只羽蛇。取消羽蛇前请先修改奖励筛选。");
  }
  if (patch.blackflow_start_utopia === true) {
    if (!v.canUtopia) throw new Error("实托邦需要目标难度至少为 6。");
    if (!Object.hasOwn(old, "blackflow_start_reward_priority")) patch.blackflow_start_reward_priority = [...BLACKFLOW_PRIORITY];
    else if (!rogueValidPriority(v.priority)) throw new Error("已保存的选卡顺序无效，请先修正优先级。");
  }
  if (changed("blackflowPriority", v.priorityText)) {
    patch.blackflow_start_reward_priority = parseBlackFlowPriority(valueOf("blackflowPriority", ""));
  }
}
