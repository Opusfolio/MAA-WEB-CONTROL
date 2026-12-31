// Draft controls never enter the saved collection. Only an explicit confirmation
// creates a target, and preview is a read of the saved task, not a local estimate.
const inventoryFlags = [
  ["stockRefresh", "update_depot", "开始前重新识别仓库"],
  ["stockSort", "sort_by_progress", "达成率低的优先（相同按列表顺序）"],
  ["stockFirst", "only_first", "只执行首个开放且不足的目标"],
  ["stockChips", "count_dual_chips", "双芯片折算为芯片组（不合成）"],
  ["stockAuto", "use_auto_series", "AUTO 代理倍率（可能超出目标）"],
  ["stockActivity", "skip_during_activity", "SideStory 活动期间跳过"],
  ["stockResource", "skip_during_resource_collection", "资源全开放期间跳过"],
  ["stockMedicine", "use_medicine", "允许使用药剂"],
  ["stockStone", "use_stone", "允许使用源石"],
  ["stockExpiring", "use_expiring_medicine", "全部目标可用 48 小时内临期药剂"],
  ["stockActivityExpire", "use_activity_expire", "活动剩余不足 48 小时时可用本周到期药剂"]
];
const inventoryResources = [["medicine", "药剂"], ["stone", "源石"]];
// Same exclusions as the server's drop selector, also for manually typed IDs.
const inventoryExcluded = new Set("3213 3223 3233 3243 3253 3263 3273 3283 7001 7002 7003 7004 4004 4005 3105 3131 3132 3133 6001 3141 4002 32001 30115 30125 30135 30145 30155 30165".split(" "));

function inventoryItem(value) {
  return /^[1-9]\d{0,15}$/.test(value) && !inventoryExcluded.has(value);
}

function inventoryStage(value) {
  const stage = fightStageInputValue(value);
  if (!stage || /^(?:当前(?:\/上次)?$|上次$|currentstage$|ssreopen)/i.test(stage)) throw new Error("库存保持请指定单个关卡，不能选择当前/上次或复刻连战。");
  return stage;
}

// A calendar is specific to the selected server. An unlisted manual stage
// may still be valid, so only mark closures explicitly reported by that server.
const inventoryAnnihilation = /(?:^|@)annihilation$/i;

function inventoryStageChoices(rows = []) {
  const calendar = selectedStageCalendar(), stages = new Map();
  const add = (option, note = "") => {
    const {value, label} = normalizeOption(option);
    if (!value || /^(currentstage$|ssreopen)/i.test(value) || inventoryAnnihilation.test(value) || stages.has(value)) return;
    stages.set(value, {label: note ? `${label}（${note}）` : label, note});
  };
  const opened = Array.isArray(calendar?.stages) ? calendar.stages : STAGE_OPTIONS;
  for (const option of opened) add(option);
  if (Array.isArray(calendar?.closed_stages)) {
    for (const option of calendar.closed_stages) add(option, "今日未开放");
  }
  for (const row of rows) {
    if (typeof row?.stage === "string" && expiredFightStage(row.stage.trim())) add(row.stage.trim(), "活动已结束");
  }
  return stages;
}

function inventoryStageNote(stage, stages) {
  if (!stage) return "";
  const code = normalizeStageValue(stage);
  if (inventoryAnnihilation.test(code)) return "剿灭关卡不在库存保持候选中，请核对";
  if (autoSupplyStage(code) && !stages.has(code)) return "自动选关需要 MaaCore v6.24.0 或以上及对应导航资源";
  return stages.get(code)?.note ?? (expiredFightStage(code) ? "活动已结束" : "");
}

function inventoryNumber(value, fallback) {
  return value === undefined ? fallback : Number.isSafeInteger(value) ? value : "";
}

function inventoryQuantityLimit(item) {
  return item === "4001" ? 5000000 : 999999;
}

function inventoryPresets() {
  return Array.isArray(UI_OPTIONS?.inventory_presets) ? UI_OPTIONS.inventory_presets : [];
}

function inventoryPresetTargets(preset, current) {
  if (!Array.isArray(preset?.targets) || !preset.targets.length) throw Error("预设已失效，请刷新。");
  const seen = new Set(current.map(row => String(row.item_id).trim()));
  const additions = [], skipped = [];
  for (const row of preset.targets) {
    const item = row?.item_id;
    if (typeof item !== "string" || !inventoryItem(item) || !Number.isSafeInteger(row.quantity) ||
        row.quantity < 1 || row.quantity > inventoryQuantityLimit(item) || typeof row.stage !== "string") {
      throw Error("预设中包含无效目标，未添加。");
    }
    const stage = inventoryStage(row.stage);
    if (seen.has(item)) {
      skipped.push(item);
      continue;
    }
    seen.add(item);
    additions.push({item_id:item, stage, quantity:row.quantity, medicine:0, stone:0, use_medicine:false, use_stone:false});
  }
  checkInventoryRows([...current, ...additions]);
  return {additions, skipped};
}

function inventoryPresetButtons(p, esc) {
  const presets = inventoryPresets();
  const disabled = (p.targets !== undefined && !Array.isArray(p.targets)) || p.targets?.length >= 100;
  return `<fieldset><legend>快速添加目标</legend><div class="inventoryActions">
    ${presets.map((preset, i) => `<button type="button" data-inventory-action="preset" data-preset-index="${i}"
      ${disabled ? "disabled" : ""}>${esc(preset.label)}</button>`).join("")}
    <button type="button" data-inventory-action="activities" ${disabled ? "disabled" : ""}>查询活动预设</button>
    </div><div data-inventory-activities role="status"></div>
    <div data-inventory-preset-review role="status"></div></fieldset>`;
}

async function readInventoryActivities(form, task, button, request) {
  const client = activeClientType(), profile = state.profile, version = profileEditVersion;
  const values = taskFormValues();
  const current = () => form.inventoryRequest === request && button.isConnected && form === $("inventoryForm") &&
    !isProfileEditingLocked() && state.currentView === "basement" && state.profile === profile &&
    selectedTask() === task && activeClientType() === client && version === profileEditVersion &&
    values === taskFormValues();
  try {
    const data = await api(`/api/options/inventory-activities?client_type=${encodeURIComponent(client)}`, {cache:"no-store"});
    if (!current()) return null;
    if (data?.client_type !== client || !Array.isArray(data.presets) || data.presets.some(p =>
        typeof p?.key !== "string" || typeof p.label !== "string" || !Array.isArray(p.targets))) {
      throw Error("活动预设与当前区服不符，请重新查询。");
    }
    return data;
  } catch (error) {
    if (current()) throw error;
    return null;
  }
}

function displayInventoryActivities(host, data) {
  host.snapshot = data;
  host.innerHTML = data.presets.length ? `<div class="inventoryActions">${data.presets.map((p, i) =>
    `<button type="button" data-inventory-action="preset" data-activity="true" data-preset-index="${i}">${escapeHtmlFallback(p.label)}</button>`
  ).join("")}</div>` : "<small>当前区服没有可用的活动材料预设，请核对本地活动日历和物品资源。</small>";
  if (Number.isSafeInteger(data.version_skipped) && data.version_skipped > 0) {
    host.innerHTML += `<small>有 ${data.version_skipped} 关未通过核心版本核对，已略过。请查看今日关卡提示。</small>`;
  }
}

function reviewInventoryPreset(host, index, preset, params, changes) {
  const {additions, skipped} = changes;
  const names = new Map(dropOptions().map(normalizeOption).map(o => [o.value, o.label]));
  const name = id => escapeHtmlFallback(names.get(id) || id);
  const esc = escapeHtmlFallback;
  const activity = typeof preset.key === "string";
  const stages = inventoryStageChoices(additions);
  const stageName = stage => {
    const note = inventoryStageNote(stage, stages);
    return esc(note ? `${stage}（${note}）` : stage);
  };
  host.reviewed = JSON.stringify([index, preset, params, changes]);
  host.innerHTML = `<strong>${esc(preset.label)} · 待追加 ${additions.length} 项</strong>
    ${activity && params.skip_during_activity ? '<p class="inventoryConflict">已开启活动期间跳过，当前活动期间不会执行这些目标。请核对该开关。</p>' : ""}
    ${additions.length ? `<ol>${additions.map(row => `<li>${name(row.item_id)} · ${stageName(row.stage)} · 目标 ${row.quantity}</li>`).join("")}</ol>` : ""}
    ${skipped.length ? `<p>略过重复材料，保留原目标。${skipped.map(name).join("、")}</p>` : ""}
    <small>新增目标不开普通药剂和源石，沿用每项场次上限${params.max_times === 2147483647 ? "（不限次数）" : ` ${params.max_times} 次`}。${params.use_expiring_medicine || params.use_activity_expire ? "全局临期药剂已开启，仍可能消耗临期药剂。" : ""}</small>
    <div class="inventoryActions"><button type="button" data-inventory-action="applyPreset" data-activity="${activity}" data-preset-index="${index}" ${additions.length ? "" : "disabled"}>确认追加</button>
      <button type="button" data-inventory-action="cancelPreset" data-activity="${activity}" data-preset-index="${index}">取消</button></div>`;
  host.querySelector("button:not(:disabled)")?.focus();
}

function inventoryCheck(key, label, value, id) {
  const invalid = value !== undefined && typeof value !== "boolean";
  return `<label class="toggleRow"><input type="checkbox" ${id ? `id="${id}"` : `data-stock-field="${key}"`}
    ${checked(value === true)} ${invalid ? 'data-invalid-stock="true" aria-invalid="true"' : ""} />${label}${invalid ? "（原开关无效，请重新选择）" : ""}</label>`;
}

function inventoryBudget(p, row) {
  const caps = inventoryResources.map(([key, label]) => {
    const flag = `use_${key}`;
    const active = p[flag] === true && row[flag] === true;
    const amount = inventoryNumber(row[key], 0);
    return `${label} ${active ? amount === "" || amount < 0 || amount > 999 ? "无效" : amount : 0}`;
  });
  const expiry = p.use_activity_expire === true
    ? (p.use_expiring_medicine === true ? "另计（48 小时与活动期限取较长者）" : "另计（按活动期限）")
    : p.use_expiring_medicine === true ? "另计（48 小时内）" : "关闭";
  return `本项有效上限：${caps.join(" · ")} · 临期药剂${expiry}`;
}

function inventoryRowLabel(name, stage, quantity) {
  return `${name || "未选材料"} · ${stage || "未选关卡"} · 目标 ${inventoryNumber(quantity, "") || "待核对"}`;
}

function inventoryRow(p, row, index, names, escape, stages = inventoryStageChoices()) {
  const draft = index === null;
  const item = typeof row.item_id === "string" || Number.isSafeInteger(row.item_id) ? String(row.item_id).trim() : "";
  const stage = typeof row.stage === "string" && !/[\r\n]/.test(row.stage) ? savedSupplyDisplay(row.stage) : "";
  const legacy = supplyAbbreviation(row.stage) ? `旧简称 ${row.stage.trim()} 仍指 ${stage}。` : "";
  const stageNote = `<small class="inventoryConflict" data-inventory-stage-note>${escape(legacy + inventoryStageNote(stage, stages))}</small>`;
  const action = (key, label, disabled = false) => `<button type="button" data-inventory-action="${key}" ${draft ? "" : `data-row-index="${index}"`} ${disabled ? "disabled" : ""}>${label}</button>`;
  const heading = draft ? '<fieldset data-inventory-draft><legend>新目标 · 确认后加入末尾</legend>' :
    `<details data-inventory-row="${index}" open>
      <summary>#${index + 1} <span data-inventory-label>${escape(inventoryRowLabel(names.get(item) || item, stage, row.quantity))}</span>
        ${stageNote}
        <small data-inventory-budget>${inventoryBudget(p, row)}</small>
        <span data-inventory-reading hidden><span></span><progress hidden></progress></span>
      </summary>`;
  return `${heading}
    <div class="inventoryGrid">
      <label>材料 <span data-inventory-name>${escape(names.get(item) || "")}</span><input type="text" list="inventoryItems" data-stock-field="item_id" value="${escape(item)}" placeholder="名称或材料 ID" autocomplete="off" /></label>
      <label>保持数量<input type="text" inputmode="numeric" data-stock-field="quantity" value="${inventoryNumber(row.quantity, "")}" placeholder="1–${inventoryQuantityLimit(item)}" /></label>
      <label>关卡<input type="text" list="inventoryStages" data-stock-field="stage" value="${escape(stage)}" placeholder="如 CE 自动、CE-5 固定" autocomplete="off" /></label>
    </div>
    <div class="inventoryGrid">${inventoryResources.map(([key, label]) => `<div class="inventoryCap">
      ${inventoryCheck(`use_${key}`, `本项用${label}`, row[`use_${key}`])}
      <label>${label}上限<input type="text" inputmode="numeric" data-stock-field="${key}" value="${inventoryNumber(row[key], 0)}" placeholder="0–999" /></label>
    </div>`).join("")}</div>
    ${draft ? `${stageNote}<small data-inventory-budget>${inventoryBudget(p, row)}</small>` : ""}
    <div class="inventoryActions">${draft ? action("confirm", "确认添加") + action("cancel", "取消") :
      action("up", "上移", index === 0) + action("down", "下移", index === p.targets.length - 1) + action("remove", "删除本行")}</div>
    ${draft ? '<div role="alert" data-inventory-error></div></fieldset>' : "</details>"}`;
}

function renderDepotMaintainGeneral(p, escapeHtml) {
  const rows = Array.isArray(p.targets) ? p.targets : [];
  const broken = p.targets !== undefined && !Array.isArray(p.targets);
  const names = new Map(dropOptions().map(normalizeOption).filter(o => inventoryItem(o.value)).map(o => [o.value, o.label]));
  const stages = inventoryStageChoices(rows);
  const option = (value, label) => `<option value="${escapeHtml(value)}" label="${escapeHtml(label)}"></option>`;
  const flags = inventoryFlags.map(([id, key, label]) => inventoryCheck(key, label, p[key] === undefined && key === "update_depot" ? true : p[key], id));
  return `<div class="inventoryForm" id="inventoryForm">
    ${p.enable === false ? '<p role="status">旧档内部开关已关闭，勾选队列仍会跳过此项。请在高级参数中核对 enable。</p>' : ""}
    ${broken ? '<p role="alert">原有 targets 格式错误，已保留原值。请先在高级参数中核对材料列表。</p>' : ""}
    <datalist id="inventoryItems">${Array.from(names, ([id, name]) => option(id, name)).join("")}</datalist>
    <datalist id="inventoryStages">${Array.from(stages, ([code, stage]) => option(code, stage.label)).join("")}</datalist>
    <fieldset><legend>补足顺序与关卡</legend>
      <div class="inventoryGrid">${flags.slice(0, 7).join("")}
        <label>每项场次上限<input id="stockMaxTimes" type="text" inputmode="numeric" value="${inventoryNumber(p.max_times, 2147483647)}" /></label>
      </div>
      <small>2147483647 表示不限场次。关闭前置识别时沿用同配置账面库存；离线消耗后请重新识别。缺少读数不会按 0 补足。</small>
    </fieldset>
    <fieldset><legend>理智恢复</legend><div class="inventoryGrid">${flags.slice(7).join("")}</div>
      ${activityExpiryHint(escapeHtml)}
      <small>普通药剂和源石须同时开启总开关和本项开关，每项独立计数。两种临期药剂可单独开启，同时开启时取较长的期限，不受普通药剂数量上限约束。请在队列预览中核对实际天数。</small>
    </fieldset>
    <div class="inventoryActions"><strong>材料目标 · ${rows.length}/100</strong>
      <button type="button" data-inventory-action="preview" ${rows.length ? "" : "disabled"}>按上次确认库存试算</button></div>
    <div data-inventory-result role="status"></div>
    ${inventoryPresetButtons(p, escapeHtml)}
    <small>默认依次补足开放且不足的目标。按名称或代码筛选后选择候选，也可直接填材料 ID 和关卡代码。请核对关卡是否掉落对应材料。</small>
    ${rows.length ? `<div class="inventoryActions">
      <button type="button" data-inventory-action="collapse">全部收起</button>
      <button type="button" data-inventory-action="expand">全部展开</button>
      <button type="button" data-inventory-action="clear">清空目标</button>
    </div>` : ""}
    ${rows.map((row, index) => inventoryRow(p, row || {}, index, names, escapeHtml, stages)).join("")}
    <button type="button" data-inventory-action="add" ${broken || rows.length >= 100 ? "disabled" : ""}>添加材料目标</button>
  </div>`;
}

function inventoryInteger(input, min, max, label) {
  const text = input.value.trim();
  if (!/^(0|[1-9]\d*)$/.test(text) || Number(text) < min || Number(text) > max) throw new Error(`${label}须为 ${min}–${max} 的整数。`);
  return Number(text);
}

function inventoryFlag(input) {
  if (input.hasAttribute("data-invalid-stock")) throw new Error("库存保持存在无效开关，请重新选择。");
  return input.checked;
}

function collectInventoryRow(row, previous = {}) {
  const field = key => row.querySelector(`[data-stock-field="${key}"]`);
  const item = normalizeDropValue(field("item_id").value.trim());
  if (!inventoryItem(item)) throw new Error("请选择可作战掉落的材料或填写正确的材料 ID。");
  const target = {...previous, item_id: item, stage: inventoryStage(newSupplyCode(field("stage").value)),
    quantity: inventoryInteger(field("quantity"), 1, inventoryQuantityLimit(item), "保持数量")};
  for (const [key, label] of inventoryResources) {
    target[key] = inventoryInteger(field(key), 0, 999, `${label}上限`);
    target[`use_${key}`] = inventoryFlag(field(`use_${key}`));
  }
  return target;
}

function checkInventoryRows(rows) {
  if (rows.length > 100) throw new Error("库存保持最多添加 100 项目标。");
  if (new Set(rows.map(row => row.item_id)).size !== rows.length) throw new Error("同一材料不能重复添加，请合并库存目标。");
}

function collectDepotMaintainParams() {
  const previous = typeof selectedTask === "function" ? selectedTask()?.params?.targets : undefined;
  if (previous !== undefined && !Array.isArray(previous)) throw new Error("请先在高级参数中核对原有 targets 列表。");
  const targets = Array.from(document.querySelectorAll("[data-inventory-row]"), (row, index) => collectInventoryRow(row, previous?.[index]));
  checkInventoryRows(targets);
  const params = {targets, max_times: inventoryInteger($("stockMaxTimes"), 1, 2147483647, "每项场次上限")};
  for (const [id, key] of inventoryFlags) params[key] = inventoryFlag($(id));
  return params;
}

function handleInventoryDraft(input) {
  if (!input.closest?.("#inventoryForm")) return false;
  input.removeAttribute("data-invalid-stock");
  input.removeAttribute("aria-invalid");
  const draft = input.closest("[data-inventory-draft]");
  if (!draft) return false;
  draft.querySelector("[data-inventory-error]").textContent = "";
  syncInventoryBudget(draft, selectedTask().params);
  return true;
}

function syncInventoryBudget(row, p, stages = inventoryStageChoices()) {
  const item = normalizeDropValue(row.querySelector('[data-stock-field="item_id"]').value.trim());
  row.querySelector('[data-stock-field="quantity"]').placeholder = `1–${inventoryQuantityLimit(item)}`;
  const label = row.querySelector("[data-inventory-budget]");
  const name = row.querySelector("[data-inventory-name]");
  const summary = row.querySelector("[data-inventory-label]");
  const stage = row.querySelector('[data-stock-field="stage"]').value;
  const meaning = supplyAbbreviation(stage) ? `${newSupplyCode(stage)} · 最高可代理关 ` : "";
  row.querySelector("[data-inventory-stage-note]").textContent = meaning + inventoryStageNote(newSupplyCode(stage), stages);
  name.textContent = "";
  try {
    const target = collectInventoryRow(row);
    name.textContent = dropOptions().map(normalizeOption).find(o => o.value === target.item_id)?.label || "";
    if (summary) summary.textContent = inventoryRowLabel(name.textContent || target.item_id, target.stage, target.quantity);
    label.textContent = inventoryBudget(p, target);
  } catch (error) {
    if (summary) summary.textContent = "请核对目标";
    label.textContent = error.message;
  }
}

function syncInventoryForm(input) {
  const form = $("inventoryForm");
  if (!form) return;
  clearInventoryReadings(form);
  const edited = input?.closest?.("[data-inventory-row]");
  if (edited) return syncInventoryBudget(edited, selectedTask().params);
  const stages = inventoryStageChoices();
  for (const row of form.querySelectorAll("[data-inventory-row],[data-inventory-draft]")) syncInventoryBudget(row, selectedTask().params, stages);
}

function clearInventoryReadings(form) {
  form.inventoryRead = null;
  form.querySelector("[data-inventory-result]").textContent = "";
  for (const row of document.querySelectorAll("[data-inventory-row]")) {
    const reading = row.querySelector("[data-inventory-reading]");
    if (reading) reading.hidden = true;
  }
}

function inventoryProjection(data, targets) {
  const labels = {closed: "关卡未开放", unknown: "库存未知", skipped: "整项暂停", met: "已达标", deferred: "本轮暂缓"};
  const mismatch = () => { throw new Error("试算结果与当前目标不符，请重新核对。"); };
  if (!Array.isArray(data?.rows) || data.rows.length !== targets.length || typeof data.trusted !== "boolean") mismatch();
  const scanned = data.trusted && typeof data.scanned_at === "string" && Number.isFinite(Date.parse(data.scanned_at));
  const names = new Map(dropOptions().map(normalizeOption).map(o => [o.value, o.label]));
  const readings = [];
  const rows = data.rows.map((row, i) => {
    const target = targets[i];
    // The preview returns the compiled native stage. Only an explicit AUTO
    // target can match that unnumbered stage, never its numbered counterpart.
    const automatic = autoSupplyStage(target.stage);
    const expectedStage = automatic ? target.stage.split("-", 1)[0] : target.stage;
    if (row?.index !== i || row.item_id !== target.item_id || row.stage !== expectedStage || row.quantity !== target.quantity) mismatch();
    const running = row.status === "run";
    if (running ? !Number.isInteger(row.priority) || row.priority < 1 || !(row.deficit > 0) : !Object.hasOwn(labels, row.status)) mismatch();
    const status = running ? `优先级 ${row.priority}` : labels[row.status];
    if (row.current === null) {
      if (row.deficit !== null || !["unknown", "closed", "skipped"].includes(row.status)) mismatch();
      if (row.raw != null && (!scanned || !Number.isSafeInteger(row.raw) || row.raw < 0)) mismatch();
    } else if (!scanned || !Number.isSafeInteger(row.current) || !Number.isSafeInteger(row.raw) || row.raw < 0 ||
               row.current < row.raw || row.deficit !== Math.max(0, target.quantity - row.current)) mismatch();
    if (row.current !== null && (row.status === "unknown" || (row.status === "met" && row.deficit) ||
        (row.status === "deferred" && !row.deficit))) mismatch();
    const partial = row.raw == null ? "库存未知" : `原有 ${row.raw}，折算待核`;
    const stock = row.current === null ? `${partial} / 目标 ${row.quantity}，不按 0 计算` :
      `库存 ${row.current}${row.current !== row.raw ? `（原有 ${row.raw} + 折算 ${row.current - row.raw}）` : ""} / ${row.quantity} · 缺 ${row.deficit}`;
    // Truncate instead of rounding so a nonzero deficit never displays as 100%.
    const percent = row.current === null ? null : Math.floor(Math.min(row.current, row.quantity) * 1000 / row.quantity) / 10;
    readings.push({label:`${status} · ${stock}${percent === null ? "" : ` · ${percent}%`}`,
      value:row.current, max:row.quantity, name:names.get(row.item_id) || row.item_id});
    const days = row.medicine_expire_days ?? 0;
    if (!Number.isInteger(days) || days < 0 || days > 7) mismatch();
    const stage = automatic ? `${row.stage}（最高可代理关）` : row.stage;
    return `#${i + 1} ${names.get(row.item_id) || row.item_id} · ${stage} · ${status}\n${stock} · 药剂 ${row.medicine} / 源石 ${row.stone}${days ? ` + 临期药 ${days} 天` : " · 不用临期药"}`;
  });
  const date = scanned ?
    `仓库识别：${new Date(data.scanned_at).toLocaleString()}` : "无可信仓库记录，请先识别";
  const order = data.rows.filter(row => row.status === "run").sort((a, b) => a.priority - b.priority).map(row => `#${row.index + 1}`);
  const title = data.paused ? "活动策略命中，整项暂停" : `预计顺序：${order.join(" → ") || "无可试算目标"}`;
  const text = [date, title, ...rows, `仅供参考，显示各项预算上限。${data.update_depot ? "开始前会重新识别。" : ""}派发时按最新库存复核。`].join("\n");
  return {text, readings};
}

function inventorySummary(data, targets) {
  return inventoryProjection(data, targets).text;
}

function showInventoryReadings(readings) {
  document.querySelectorAll("[data-inventory-row]").forEach((row, index) => {
    const host = row.querySelector("[data-inventory-reading]");
    const reading = readings[index];
    if (!host || !reading) return;
    host.querySelector("span").textContent = reading.label;
    const bar = host.querySelector("progress");
    bar.hidden = reading.value === null;
    if (!bar.hidden) {
      bar.max = reading.max;
      bar.value = Math.min(reading.value, reading.max);
      bar.setAttribute("aria-label", `${reading.name}库存达成率`);
      bar.setAttribute("aria-valuetext", reading.label);
    }
    host.hidden = false;
  });
}

async function previewInventory(button, task) {
  const form = $("inventoryForm");
  const output = form.querySelector("[data-inventory-result]");
  clearInventoryReadings(form);
  const request = form.inventoryRead = Symbol();
  const session = profileSession, version = profileEditVersion, id = task.id;
  checkProfileSession(session);
  const tag = session.tag, values = taskFormValues(), original = JSON.stringify(task.params);
  const current = () => button.isConnected && form.inventoryRead === request && selectedTask() === task && task.id === id && task.type === "DepotMaintain"
    && state.currentView === "basement" && !isProfileEditingLocked() && profileSession === session && state.profile.name === session.name
    && profileEditVersion === version && session.tag === tag && !session.conflict && !session.pending && session.savedVersion === version
    && !$("inventoryForm").querySelector("[data-inventory-draft]") && taskFormValues() === values && JSON.stringify(task.params) === original;
  if (!current() || values !== lastTaskForm) {
    output.textContent = "请等待当前配置自动保存完成后重新试算。";
    return;
  }
  const {targets} = collectDepotMaintainParams();
  button.disabled = true;
  output.textContent = "正在核对已保存目标…";
  try {
    const data = await profileRequest(session, `${profileUrl(session.name)}/inventory-preview`, {
      method: "POST", body: JSON.stringify({task_id: id}), redirect: "error", cache: "no-store"
    });
    if (current()) {
      const projection = inventoryProjection(data, targets);
      refreshActivityExpiry(form, data);
      output.textContent = projection.text;
      showInventoryReadings(projection.readings);
    }
  } catch (error) {
    if (current()) output.textContent = error.message;
  } finally {
    if (form.inventoryRead === request && !current()) output.textContent = "配置或输入已变化，请重新试算。";
    if (button.dataset.lockDisabled === "1") button.dataset.lockDisabled = "0";
    if (button.isConnected && !isProfileEditingLocked()) button.disabled = false;
  }
}

function redrawInventoryTargets() {
  // Keep collapsed targets by material even when insertions or removals
  // change their row numbers. This is local UI state only.
  const collapsed = new Set();
  const itemId = row => normalizeDropValue(row.querySelector('[data-stock-field="item_id"]').value.trim());
  for (const row of document.querySelectorAll("[data-inventory-row]")) {
    if (row.open === false) collapsed.add(itemId(row));
  }
  renderEditor();
  if (collapsed.size) {
    for (const row of document.querySelectorAll("[data-inventory-row]")) {
      if (collapsed.has(itemId(row))) row.open = false;
    }
  }
  renderTasks();
  scheduleSave();
}

function clearInventoryTargets(button, task, form) {
  const targets = task.params.targets;
  if (!Array.isArray(targets) || !targets.length) return;
  const version = profileEditVersion, profile = state.profile, original = JSON.stringify(task.params);
  const values = taskFormValues();
  if (values !== lastTaskForm) throw Error("请先完成本次编辑，再清空目标。");
  const message = `确认清空本任务的全部 ${targets.length} 项材料目标？将自动保存，保留任务开关、补足设置和识别记录。\n目标为空时不能运行库存保持，请添加新目标或停用此任务。`;
  if (!window.confirm(message) || !button.isConnected || button.disabled || isProfileEditingLocked() ||
      state.currentView !== "basement" || state.profile !== profile || task !== selectedTask() ||
      task.type !== "DepotMaintain" || form !== $("inventoryForm") || version !== profileEditVersion ||
      taskFormValues() !== values || JSON.stringify(task.params) !== original || form.querySelector("[data-inventory-draft]")) return;
  task.params.targets = [];
  redrawInventoryTargets();
  $("inventoryForm").querySelector('[data-inventory-action="add"]').focus();
}

async function editInventoryTargets(button) {
  const task = selectedTask();
  if (task?.type !== "DepotMaintain" || isProfileEditingLocked() || button.disabled || !button.isConnected || state.currentView !== "basement") return;
  const action = button.dataset.inventoryAction;
  const form = $("inventoryForm");
  if (action === "collapse" || action === "expand") {
    for (const row of form.querySelectorAll("[data-inventory-row]")) row.open = action === "expand";
    return;
  }
  const request = form.inventoryRequest = Symbol();
  const draft = form.querySelector("[data-inventory-draft]");
  try {
    if (action === "cancel") {
      draft?.remove();
      $("inventoryForm").querySelector('[data-inventory-action="add"]').focus();
      return;
    }
    if (draft && action !== "confirm" && action !== "add") throw new Error("请先确认添加或取消新目标。");
    if (action === "clear") return clearInventoryTargets(button, task, form);
    const review = form.querySelector("[data-inventory-preset-review]");
    const activities = form.querySelector("[data-inventory-activities]");
    const activity = button.dataset.activity === "true";
    if (action === "activities") {
      review.replaceChildren();
      delete review.reviewed;
      activities.replaceChildren();
      delete activities.snapshot;
      const data = await readInventoryActivities(form, task, button, request);
      if (data) displayInventoryActivities(activities, data);
      return;
    }
    if (action === "cancelPreset" && review) {
      review.replaceChildren();
      delete review.reviewed;
      (activity ? activities : form).querySelector(`[data-inventory-action="preset"][data-preset-index="${Number(button.dataset.presetIndex)}"]`)?.focus();
      return;
    }
    if (action === "preset" || action === "applyPreset") {
      const index = Number(button.dataset.presetIndex);
      const preset = activity ? activities.snapshot?.presets[index] : inventoryPresets()[index];
      if (!review || !preset || !Number.isInteger(index)) return;
      if (activity && activities.snapshot.client_type !== activeClientType()) throw Error("区服已变化，请重新查询活动。");
      if (activity && action === "applyPreset") {
        const data = await readInventoryActivities(form, task, button, request);
        if (!data) return;
        const fresh = data.presets.find(p => p.key === preset.key);
        if (JSON.stringify(fresh) !== JSON.stringify(preset)) {
          review.replaceChildren();
          delete review.reviewed;
          displayInventoryActivities(activities, data);
          showNotice("活动已结束或关卡掉落有变化，未追加，请重新选择。", "warning");
          return;
        }
      }
      const params = collectDepotMaintainParams();
      const changes = inventoryPresetTargets(preset, params.targets);
      if (action === "preset" || review.reviewed !== JSON.stringify([index, preset, params, changes])) {
        reviewInventoryPreset(review, index, preset, params, changes);
        if (action !== "preset") showNotice("计划或预设已变化，请重新核对。", "warning");
        return;
      }
      if (!changes.additions.length) return;
      collectTaskForm();
      const current = task.params.targets || [];
      task.params.targets = [...current, ...changes.additions];
      redrawInventoryTargets();
      $("inventoryForm").querySelector(`[data-inventory-row="${current.length}"] input`)?.focus();
      return;
    }
    if (review?.reviewed) {
      review.replaceChildren();
      delete review.reviewed;
    }
    if (action === "preview") return await previewInventory(button, task);
    if (action === "add") {
      if (!draft) button.insertAdjacentHTML("beforebegin", inventoryRow(task.params, {quantity: 100}, null, new Map(), escapeHtmlFallback));
      $("inventoryForm").querySelector("[data-inventory-draft] input").focus();
      return;
    }
    // Deleting a malformed legacy row (including a duplicate) must be
    // possible without first parsing that very row or rewriting its peers.
    const untouched = taskFormValues() === lastTaskForm;
    const rows = action === "remove" && untouched ? [...task.params.targets] : collectDepotMaintainParams().targets;
    let index = Number(button.dataset.rowIndex);
    if (action === "confirm" && draft) {
      index = rows.length;
      rows.push(collectInventoryRow(draft));
      checkInventoryRows(rows);
    } else {
      if (!/^(0|[1-9]\d*)$/.test(button.dataset.rowIndex) || index >= rows.length) return;
      if (action === "remove") rows.splice(index, 1);
      else {
        if (action !== "up" && action !== "down") return;
        const next = index + (action === "up" ? -1 : 1);
        if (next < 0 || next >= rows.length) return;
        [rows[index], rows[next]] = [rows[next], rows[index]];
        index = next;
      }
    }
    if (!untouched) collectTaskForm();
    task.params.targets = rows;
    redrawInventoryTargets();
    const updated = $("inventoryForm");
    const next = updated.querySelector(`[data-inventory-row="${Math.min(index, rows.length - 1)}"]`);
    (next?.querySelector?.(next.open ? "input" : "summary") || updated.querySelector('[data-inventory-action="add"]')).focus();
  } catch (error) {
    if (draft) draft.querySelector("[data-inventory-error]").textContent = error.message;
    else showError(error);
  }
}
