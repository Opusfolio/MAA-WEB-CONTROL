// 顺序与 infrast_policy 对齐。常规模式只改变展示和下发顺序，不重写手动顺序。
const INFRAST_ROOMS = {
  Power: "发电站", Office: "办公室", Control: "控制中枢", Mfg: "制造站", Trade: "贸易站",
  Reception: "会客室", Recycle: "回收站", Dorm: "宿舍", Processing: "加工站", Training: "训练室", AssistantChange: "更换助理"
};
const INFRAST_DRONES = {
  _NotUse: "不使用无人机", Money: "贸易站-龙门币", SyntheticJade: "贸易站-合成玉", CombatRecord: "制造站-经验书",
  PureGold: "制造站-赤金", OriginStone: "制造站-源石碎片", Chip: "制造站-芯片组"
};
const INFRAST_SWITCHES = [
  ["dorm_trust", "dorm_trust_enabled", "宿舍空余位置蹭信赖", false],
  ["skip_entered", "dorm_notstationed_enabled", "不将已进驻的干员放入宿舍", false],
  ["stone_fragment", "replenish", "源石碎片自动补货（消耗材料）", false],
  ["collect_credit", "reception_message_board", "会客室信息板收取信用", true],
  ["clue_exchange", "reception_clue_exchange", "进行线索交流", true],
  ["send_clue", "reception_send_clue", "赠送线索", true],
  ["continue_training", "continue_training", "继续专精当前技能（消耗材料）", false]
];
const INFRAST_COMBOS = {
  use_pinus_sylvestris: "红松骑士团", use_abyssal_hunter: "深海猎人",
  use_perception_information: "感知信息", use_worldly_plight: "人间烟火"
};
const INFRAST_TARGETS = ["清流", "可露希尔", "但书", "巫恋", "龙舌兰", "歌蕾蒂娅", "琴柳", "承曦格雷伊", "温蒂", "槐琥", "至简", "旅骨"];
const INFRAST_DAYS = [0, 1, 2, 3, 4, 5, 6];

function infrastField(p, key, alias, fallback) {
  if (Object.hasOwn(p, key)) return p[key];
  return Object.hasOwn(p, alias) ? p[alias] : fallback;
}

function infrastMode({ mode = 0 }) {
  if (mode === 0 || mode === "0") return "常规模式";
  if (mode === 10000 || mode === "10000") return "自定义基建配置";
  if (mode === 20000 || mode === "20000") return "队列轮换";
  return INFRAST_MODES.includes(mode) ? mode : "";
}

function infrastLabel(table, value) {
  if (typeof value !== "string") return "";
  return Object.hasOwn(table, value) ? table[value] : Object.values(table).includes(value) ? value : "";
}

function infrastCode(table, label) {
  return Object.keys(table).find(code => table[code] === label);
}

function infrastMood(p) {
  const value = infrastField(p, "mood", "threshold", 30);
  if (typeof value !== "number" || !(value >= 0 && value <= 100)) return "";
  return !Object.hasOwn(p, "mood") && value <= 1 ? Number((value * 100).toPrecision(15)) : value;
}

function infrastFacilities(p) {
  const raw = infrastField(p, "facilities", "facility", []);
  const selected = Array.isArray(raw) ? raw.map(v => infrastLabel(INFRAST_ROOMS, v)) : [];
  const names = [...new Set(selected.filter(Boolean))];
  return { names, invalid: !Array.isArray(raw) || names.length !== selected.length };
}

function infrastFacilityPatch(previous, names) {
  const patch = { facilities: names };
  if (Object.hasOwn(previous, "facility")) patch.facility = names.map(name => infrastCode(INFRAST_ROOMS, name));
  return patch;
}

function infrastFacilityKey(p) {
  const { names, invalid } = infrastFacilities(p);
  return [infrastMode(p), invalid, ...names].join("|");
}

function renderInfrastFacilities(p) {
  const { names, invalid } = infrastFacilities(p);
  const manual = ["自定义基建配置", "队列轮换"].includes(infrastMode(p));
  const all = Object.values(INFRAST_ROOMS);
  const order = manual ? [...names, ...all.filter(name => !names.includes(name))] : all;
  const rows = order.map((name, i) => {
    const selected = names.includes(name);
    const check = checkRow(`facility-${name}`, name, selected);
    if (!manual || !selected) return check;
    const move = (action, label, disabled) => `<button type="button" data-facility-action="${action}" data-facility-name="${name}"
      aria-label="${label}${name}"${disabled || invalid ? " disabled" : ""}>${label}</button>`;
    return `<div class="infrastRoom">${check}${move("up", "上移", i === 0)}${move("down", "下移", i === names.length - 1)}</div>`;
  });
  return `<strong class="sectionTitle">设施 · 已选 ${names.length}/${all.length}</strong>
    <p class="infrastNote">${manual ? "按勾选顺序提交，可上下调整。建议把宿舍放在换人设施之后。" : "常规模式按默认顺序提交，具体步骤由核心安排。切回其他模式会保留手动顺序。"}</p>
    ${invalid ? '<p class="infrastWarning">旧配置含未知或重复设施，请重新勾选。</p>' : !names.length ? '<p class="infrastWarning">执行前请至少选择一项设施。</p>' : ""}
    <div class="infrastRooms${manual ? " manual" : ""}">${rows.join("")}</div>
    <div class="infrastBulk"><button type="button" data-facility-action="all"${!invalid && names.length === all.length ? " disabled" : ""}>全选</button>
    <button type="button" data-facility-action="none"${!invalid && !names.length ? " disabled" : ""}>清空</button></div>`;
}

function renderInfrastGeneral(p, escapeHtml = escapeHtmlFallback) {
  const mode = infrastMode(p), custom = mode === "自定义基建配置";
  const drone = infrastLabel(INFRAST_DRONES, infrastField(p, "drone", "drones", "_NotUse"));
  const options = (items, value) => selectOptions(value ? items : [{label: "请重新选择", value: ""}, ...items], value, escapeHtml);
  return `<div class="maaParams wideForm infrastForm">
      <label>基建模式<select id="paramInfrastMode">${options(INFRAST_MODES, mode)}</select></label>
      ${mode === "队列轮换" ? '<p class="infrastNote">先在游戏内设置队列。此处调用核心的队列轮换，不会按排班文件切换班次。</p>' : ""}
      <label>无人机用途<select id="paramDrone"${custom ? " disabled" : ""}>${options(DRONE_OPTIONS, drone)}</select></label>
      ${custom ? '<p class="infrastNote">在高级设置中选择排班。上面的无人机设置在自定义模式下无效，排班文件仍可能使用无人机。</p>' : ""}
      <label class="infrastMood">工作心情阈值（%）<input id="paramMood" type="number" min="0" max="100" step="any" value="${infrastMood(p)}" /></label>
      ${custom ? '<p class="infrastNote">自定义换班时，心情阈值仅用于自动填充和使用干员编组的房间。</p>' : ""}
      <div id="infrastFacilities" data-order="${infrastFacilityKey(p)}">${renderInfrastFacilities(p)}</div>
      <p class="infrastWarning" id="infrastAdvice" role="status">${infrastAdvice(p)}</p>
    </div>`;
}

function infrastTargets(p) {
  return Array.isArray(p.fiammetta_targets) ? p.fiammetta_targets.map(v => typeof v === "string" ? v.trim() : "").filter(Boolean) : [];
}

function infrastTargetError(targets) {
  if (!targets.length || targets.length > 3 || new Set(targets).size !== targets.length || targets.some(v => !INFRAST_TARGETS.includes(v))) {
    return "请为菲亚梅塔选择 1–3 名不重复的恢复目标。";
  }
  return "";
}

function infrastAdvice(p) {
  const warnings = [];
  if (p.weekly_schedule === true && Array.isArray(p.weekdays) && !p.weekdays.length) warnings.push("周计划未选执行日，本项将整周跳过。");
  if (infrastMode(p) === "常规模式") {
    if (p.fiammetta_recovery_enabled === true) {
      if (!infrastFacilities(p).names.includes("宿舍")) warnings.push("未选择宿舍，菲亚梅塔恢复不会生效。");
      else if (Array.isArray(p.fiammetta_targets) && p.fiammetta_targets.some(v => typeof v !== "string")) warnings.push("请重新选择菲亚梅塔恢复目标。");
      else warnings.push(infrastTargetError(infrastTargets(p)));
    }
    if (p.use_pinus_sylvestris === true && p.use_abyssal_hunter === true) warnings.push("红松骑士团与深海猎人不会同时参与排班。");
    if (p.use_perception_information === true && p.use_worldly_plight === true) warnings.push("感知信息优先于人间烟火。");
  }
  return warnings.filter(Boolean).join(" ");
}

function renderInfrastCombos(p) {
  const targets = infrastTargets(p);
  const options = [{ label: "无", value: "" }, ...INFRAST_TARGETS];
  return `<strong class="sectionTitle">常规模式 · 菲亚梅塔</strong>
    ${checkRow("fiammetta_recovery_enabled", "换班前使用菲亚梅塔恢复心情", p.fiammetta_recovery_enabled === true)}
    <p class="infrastNote">需勾选宿舍。选择 1–3 名不同干员作为恢复候选，由核心按心情和可用性选择。</p>
    ${[0, 1, 2].map(i => `<label class="infrastTarget">候选 ${i + 1}<select id="paramFiammettaTarget${i + 1}">${selectOptions(options, targets[i] || "", escapeHtmlFallback)}</select></label>`).join("")}
    <strong class="sectionTitle">常规模式 · 跨设施组合</strong>
    ${Object.entries(INFRAST_COMBOS).map(([key, label]) => checkRow(key, label, p[key] === true)).join("")}`;
}

function renderInfrastAdvanced(p) {
  const mode = infrastMode(p);
  const weekdays = Array.isArray(p.weekdays) ? p.weekdays : INFRAST_DAYS;
  return `<div class="maaParams wideForm infrastForm">
      ${checkRow("infrastWeeklySchedule", "启用基建周计划（按区服 04:00 换日）", p.weekly_schedule === true)}
      <div class="infrastDays">${[..."一二三四五六日"].map((day, i) => checkRow(`infrastWeek${i}`, `周${day}`, weekdays.includes(i))).join("")}</div>
      <p class="infrastNote">仅影响这项基建任务。启用后只在勾选的游戏日执行，全不选则跳过。</p>
      ${mode === "自定义基建配置" ? renderInfrastFilePicker(p) : ""}
      ${mode === "队列轮换" ? '<p class="infrastNote">此模式使用核心的队列轮换。要按文件轮换排班，请改选「自定义基建配置」。</p>' : ""}
      <strong class="sectionTitle">设施选项</strong>
      ${INFRAST_SWITCHES.map(([key, alias, label, fallback]) => checkRow(key, label, infrastField(p, alias, key, fallback) === true)).join("")}
      ${mode === "常规模式" ? renderInfrastCombos(p) : ""}
      <p class="infrastWarning" id="infrastAdvice" role="status">${infrastAdvice(p)}</p>
    </div>`;
}

function syncInfrastForm(p) {
  const advice = $("infrastAdvice");
  if (advice) advice.textContent = infrastAdvice(p);
  const list = $("infrastFacilities");
  if (list && list.dataset.order !== infrastFacilityKey(p)) {
    const focus = list.ownerDocument?.activeElement?.id;
    list.dataset.order = infrastFacilityKey(p);
    list.innerHTML = renderInfrastFacilities(p);
    if (focus?.startsWith("facility-")) $(focus)?.focus({preventScroll: true});
  }
}

function editInfrastFacilities(button) {
  const task = selectedTask();
  if (task?.type !== "Infrast" || isProfileEditingLocked() || button.disabled || button.isConnected === false) return;
  if (state.settingMode === "advanced" || (state.currentView && state.currentView !== "basement")) return;
  const { facilityAction: action, facilityName: name } = button.dataset;
  if (!["up", "down", "all", "none"].includes(action)) return;
  try {
    collectTaskForm();
  } catch (error) {
    showError(error);
    return;
  }
  const { names, invalid } = infrastFacilities(task.params);
  if (action === "all") {
    const rest = Object.values(INFRAST_ROOMS).filter(item => !names.includes(item));
    if (!invalid && !rest.length) return;
    names.push(...rest);
  } else if (action === "none") {
    if (!invalid && !names.length) return;
    names.length = 0;
  } else {
    if (invalid || !["自定义基建配置", "队列轮换"].includes(infrastMode(task.params))) return;
    const index = names.indexOf(name), target = index + (action === "up" ? -1 : 1);
    if (index < 0 || target < 0 || target >= names.length) return;
    [names[index], names[target]] = [names[target], names[index]];
  }
  task.params = { ...task.params, ...infrastFacilityPatch(task.params, names) };
  renderEditor();
  scheduleSave();
  if (action === "up" || action === "down") {
    const move = $("infrastFacilities")?.querySelector(`[data-facility-name="${name}"][data-facility-action="${action}"]:not(:disabled)`);
    (move || $(`facility-${name}`))?.focus();
  }
}

function onInfrastFileSelect(select) {
  const input = $("paramInfrastFilename");
  if (input) input.value = select.value;
}

function collectInfrastParams(previous = {}) {
  const params = {};
  const mode = $("paramInfrastMode")?.value;
  if (mode && mode !== infrastMode(previous)) params.mode = mode;
  const drone = $("paramDrone");
  if (drone && !drone.disabled && drone.value && drone.value !== infrastLabel(INFRAST_DRONES, infrastField(previous, "drone", "drones", "_NotUse"))) {
    params.drone = drone.value;
    if (Object.hasOwn(previous, "drones")) params.drones = infrastCode(INFRAST_DRONES, drone.value);
  }
  const mood = $("paramMood")?.value;
  if (mood !== undefined && mood !== String(infrastMood(previous))) {
    if (!mood.trim() || !(Number(mood) >= 0 && Number(mood) <= 100)) throw new Error("工作心情阈值须为 0–100 的数字。");
    params.mood = Number(mood);
    if (Object.hasOwn(previous, "threshold")) params.threshold = params.mood / 100;
  }
  const { names } = infrastFacilities(previous);
  const next = new Set(names);
  for (const name of Object.values(INFRAST_ROOMS)) {
    const field = $(`facility-${name}`);
    if (field) field.checked ? next.add(name) : next.delete(name);
  }
  if (next.size !== names.length || names.some(name => !next.has(name))) Object.assign(params, infrastFacilityPatch(previous, [...next]));
  for (const [key, alias, , fallback] of INFRAST_SWITCHES) {
    if (!$(key) || boolOf(key) === (infrastField(previous, alias, key, fallback) === true)) continue;
    params[key] = boolOf(key);
    if (Object.hasOwn(previous, alias)) params[alias] = params[key];
  }
  for (const key of ["fiammetta_recovery_enabled", ...Object.keys(INFRAST_COMBOS)]) {
    if ($(key) && boolOf(key) !== (previous[key] === true)) params[key] = boolOf(key);
  }
  if ($("paramFiammettaTarget1")) {
    const targets = [1, 2, 3].map(i => valueOf(`paramFiammettaTarget${i}`, "")).filter(Boolean);
    if (JSON.stringify(targets) !== JSON.stringify(infrastTargets(previous).slice(0, 3))) {
      const error = infrastTargetError(targets);
      if (targets.length && error) throw new Error(error);
      params.fiammetta_targets = targets;
    }
  }
  const filename = $("paramInfrastFilename")?.value;
  if (filename !== undefined && filename !== infrastField(previous, "filename", "custom_infrast_file", "")) {
    params.filename = filename;
    if (Object.hasOwn(previous, "custom_infrast_file")) params.custom_infrast_file = filename;
  }
  const strategy = $("paramInfrastPlanMode")?.value;
  if (strategy && strategy !== (previous.plan_mode ?? "fixed")) params.plan_mode = strategy;
  const shift = $("paramInfrastPlanIndex")?.value;
  if (shift !== undefined && shift !== String(previous.plan_index ?? 0)) {
    if (!/^\d+$/.test(shift) || Number(shift) > 31) throw new Error("固定或初始索引须为 0–31 的整数。");
    params.plan_index = Number(shift);
  }
  if ($("infrastWeeklySchedule") && boolOf("infrastWeeklySchedule") !== (previous.weekly_schedule === true)) params.weekly_schedule = boolOf("infrastWeeklySchedule");
  if ($("infrastWeek0")) {
    const days = INFRAST_DAYS.filter(day => boolOf(`infrastWeek${day}`));
    const old = Array.isArray(previous.weekdays) ? previous.weekdays : INFRAST_DAYS;
    if ((params.weekly_schedule && !Object.hasOwn(previous, "weekdays")) ||
        INFRAST_DAYS.some(day => old.includes(day) !== days.includes(day))) params.weekdays = days;
  }
  return params;
}


function renderInfrastFilePicker(p) {
  const inline = Object.hasOwn(p, "inline_plan");
  const current = String(infrastField(p, "filename", "custom_infrast_file", ""));
  const files = activeClientOptions()?.infrast?.custom_files || UI_OPTIONS?.infrast?.custom_files || [];
  const options = [{ label: "（手动填写路径）", value: "" }, ...files.map(normalizeOption)];
  const known = !current || options.some((option) => String(option.value) === current);
  const modes = [
    { label: "固定计划", value: "fixed" },
    { label: "成功后轮换", value: "rotate" },
    { label: "按文件时段", value: "period" }
  ];
  const source = inline ? `<p class="infrastNote">已随配置保存导入排班 · ${Array.isArray(p.inline_plan?.plans) ? p.inline_plan.plans.length : 0} 班。移除后可改用资源文件。</p>` : `
    <label>主机资源文件<select id="paramInfrastFileSelect">${selectOptions(options, known ? current : "", escapeHtmlFallback)}</select></label>
    <label>相对路径<input id="paramInfrastFilename" value="${escapeHtmlFallback(current)}" placeholder="resource/custom_infrast 下的 JSON" /></label>`;
  const validMode = modes.some(item => item.value === (p.plan_mode ?? "fixed"));
  if (!validMode) modes.unshift({label:"请重新选择", value:""});
  return `<strong class="sectionTitle">自定义排班</strong>${source}
    <label>排班方式<select id="paramInfrastPlanMode">${selectOptions(modes, validMode ? p.plan_mode ?? "fixed" : "", escapeHtmlFallback)}</select></label>
    <label>固定索引 / 初始索引<input id="paramInfrastPlanIndex" type="number" min="0" max="31" value="${escapeHtmlFallback(p.plan_index ?? 0)}" ${p.plan_mode === "period" ? "disabled" : ""} /></label>
    <div class="shiftActions">
      <button type="button" data-shift-action="preview" aria-haspopup="dialog">预览与试算</button>
      <button type="button" data-shift-action="new" aria-haspopup="dialog">新建排班</button>
      <button type="button" data-shift-action="import" aria-haspopup="dialog">导入排班</button>
      ${inline ? '<button type="button" data-shift-action="remove">移除导入</button>' : ""}
    </div>
    <p class="infrastNote">索引 0 是第 1 班。仅成功回执推进轮换；同一配置身份、任务、方案和起点会接续原进度。修改起点会切换进度，不会删除旧进度。</p>
    <p class="infrastNote">按时段时忽略索引，按服务器本地时间匹配（含开始、不含结束，可跨午夜）。无匹配或多班重叠时中止。</p>`;
}
