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
  ["stockExpiring", "use_expiring_medicine", "全部目标可用 48 小时内临期药剂"]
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

function inventoryNumber(value, fallback) {
  return value === undefined ? fallback : Number.isSafeInteger(value) ? value : "";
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
  return `本项有效上限：${caps.join(" · ")} · 临期药剂${p.use_expiring_medicine === true ? "另计（48 小时内）" : "关闭"}`;
}

function inventoryRow(p, row, index, names, escape) {
  const draft = index === null;
  const item = typeof row.item_id === "string" || Number.isSafeInteger(row.item_id) ? String(row.item_id).trim() : "";
  const stage = typeof row.stage === "string" && !/[\r\n]/.test(row.stage) ? row.stage : "";
  const action = (key, label, disabled = false) => `<button type="button" data-inventory-action="${key}" ${draft ? "" : `data-row-index="${index}"`} ${disabled ? "disabled" : ""}>${label}</button>`;
  return `<fieldset ${draft ? "data-inventory-draft" : `data-inventory-row="${index}"`}>
    <legend>${draft ? "新目标 · 确认后加入末尾" : `目标 ${index + 1}`}</legend>
    <div class="inventoryGrid">
      <label>材料 <span data-inventory-name>${escape(names.get(item) || "")}</span><input type="text" list="inventoryItems" data-stock-field="item_id" value="${escape(item)}" placeholder="名称或材料 ID" autocomplete="off" /></label>
      <label>保持数量<input type="text" inputmode="numeric" data-stock-field="quantity" value="${inventoryNumber(row.quantity, "")}" placeholder="1–999999" /></label>
      <label>关卡<input type="text" list="inventoryStages" data-stock-field="stage" value="${escape(stage)}" placeholder="筛选或输入代码" autocomplete="off" /></label>
    </div>
    <div class="inventoryGrid">${inventoryResources.map(([key, label]) => `<div class="inventoryCap">
      ${inventoryCheck(`use_${key}`, `本项用${label}`, row[`use_${key}`])}
      <label>${label}上限<input type="text" inputmode="numeric" data-stock-field="${key}" value="${inventoryNumber(row[key], 0)}" placeholder="0–999" /></label>
    </div>`).join("")}</div>
    <small data-inventory-budget>${inventoryBudget(p, row)}</small>
    <div class="inventoryActions">${draft ? action("confirm", "确认添加") + action("cancel", "取消") :
      action("up", "上移", index === 0) + action("down", "下移", index === p.targets.length - 1) + action("remove", "删除本行")}</div>
    ${draft ? '<div role="alert" data-inventory-error></div>' : ""}
  </fieldset>`;
}

function renderDepotMaintainGeneral(p, escapeHtml) {
  const rows = Array.isArray(p.targets) ? p.targets : [];
  const broken = p.targets !== undefined && !Array.isArray(p.targets);
  const names = new Map(dropOptions().map(normalizeOption).filter(o => inventoryItem(o.value)).map(o => [o.value, o.label]));
  const stages = stageOptionsList().map(normalizeOption).filter(o => o.value && !/^(currentstage$|ssreopen)/i.test(o.value));
  const option = (value, label) => `<option value="${escapeHtml(value)}" label="${escapeHtml(label)}"></option>`;
  const flags = inventoryFlags.map(([id, key, label]) => inventoryCheck(key, label, p[key] === undefined && key === "update_depot" ? true : p[key], id));
  return `<div class="inventoryForm" id="inventoryForm">
    ${p.enable === false ? '<p role="status">旧档内部开关已关闭，勾选队列仍会跳过此项。请在高级参数中核对 enable。</p>' : ""}
    ${broken ? '<p role="alert">原有 targets 格式错误，已保留原值。请先在高级参数中核对材料列表。</p>' : ""}
    <datalist id="inventoryItems">${Array.from(names, ([id, name]) => option(id, name)).join("")}</datalist>
    <datalist id="inventoryStages">${stages.map(o => option(o.value, o.label)).join("")}</datalist>
    <fieldset><legend>补足顺序与关卡</legend>
      <div class="inventoryGrid">${flags.slice(0, 7).join("")}
        <label>每项场次上限<input id="stockMaxTimes" type="text" inputmode="numeric" value="${inventoryNumber(p.max_times, 2147483647)}" /></label>
      </div>
      <small>2147483647 表示不限场次。关闭前置识别时沿用同配置账面库存；离线消耗后请重新识别。缺少读数不会按 0 补足。</small>
    </fieldset>
    <fieldset><legend>理智恢复</legend><div class="inventoryGrid">${flags.slice(7).join("")}</div>
      <small>普通药剂和源石须同时开启总开关和本项开关，每项独立计数。临期药剂不受普通药剂开关和上限约束。</small>
    </fieldset>
    <div class="inventoryActions"><strong>材料目标 · ${rows.length}/100</strong>
      <button type="button" data-inventory-action="preview" ${rows.length ? "" : "disabled"}>按上次确认库存试算</button></div>
    <div data-inventory-result role="status"></div>
    <small>默认依次补足开放且不足的目标。按名称或代码筛选后选择候选，也可直接填材料 ID 和关卡代码。请核对关卡是否掉落对应材料。</small>
    ${rows.map((row, index) => inventoryRow(p, row || {}, index, names, escapeHtml)).join("")}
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
  const target = {...previous, item_id: item, stage: inventoryStage(field("stage").value),
    quantity: inventoryInteger(field("quantity"), 1, 999999, "保持数量")};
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

function syncInventoryBudget(row, p) {
  const label = row.querySelector("[data-inventory-budget]");
  const name = row.querySelector("[data-inventory-name]");
  name.textContent = "";
  try {
    const target = collectInventoryRow(row);
    name.textContent = dropOptions().map(normalizeOption).find(o => o.value === target.item_id)?.label || "";
    label.textContent = inventoryBudget(p, target);
  } catch (error) { label.textContent = error.message; }
}

function syncInventoryForm() {
  const form = $("inventoryForm");
  if (!form) return;
  form.querySelector("[data-inventory-result]").textContent = "";
  for (const row of form.querySelectorAll("[data-inventory-row],[data-inventory-draft]")) syncInventoryBudget(row, selectedTask().params);
}

function inventorySummary(data, targets) {
  const labels = {closed: "关卡未开放", unknown: "库存未知", skipped: "整项暂停", met: "已达标", deferred: "本轮暂缓"};
  const mismatch = () => { throw new Error("试算结果与当前目标不符，请重新核对。"); };
  if (!Array.isArray(data?.rows) || data.rows.length !== targets.length || typeof data.trusted !== "boolean") mismatch();
  const scanned = data.trusted && typeof data.scanned_at === "string" && Number.isFinite(Date.parse(data.scanned_at));
  const names = new Map(dropOptions().map(normalizeOption).map(o => [o.value, o.label]));
  const rows = data.rows.map((row, i) => {
    const target = targets[i];
    if (row?.index !== i || row.item_id !== target.item_id || row.stage !== target.stage || row.quantity !== target.quantity) mismatch();
    const running = row.status === "run";
    if (running ? !Number.isInteger(row.priority) || row.priority < 1 || !(row.deficit > 0) : !Object.hasOwn(labels, row.status)) mismatch();
    const status = running ? `优先级 ${row.priority}` : labels[row.status];
    if (row.current === null) {
      if (row.deficit !== null) mismatch();
    } else if (!scanned || !Number.isSafeInteger(row.current) || !Number.isSafeInteger(row.raw) || row.raw < 0 ||
               row.current < row.raw || row.deficit !== Math.max(0, target.quantity - row.current)) mismatch();
    const stock = row.current === null ? `库存未知 / 目标 ${row.quantity}，不按 0 计算` :
      `库存 ${row.current}${row.current !== row.raw ? `（原有 ${row.raw} + 折算 ${row.current - row.raw}）` : ""} / ${row.quantity} · 缺 ${row.deficit}`;
    return `#${i + 1} ${names.get(row.item_id) || row.item_id} · ${row.stage} · ${status}\n${stock} · 药剂 ${row.medicine} / 源石 ${row.stone}${row.medicine_expire_days ? " + 临期 48 小时" : ""}`;
  });
  const date = scanned ?
    `仓库识别：${new Date(data.scanned_at).toLocaleString()}` : "无可信仓库记录，请先识别";
  const order = data.rows.filter(row => row.status === "run").sort((a, b) => a.priority - b.priority).map(row => `#${row.index + 1}`);
  const title = data.paused ? "活动策略命中，整项暂停" : `预计顺序：${order.join(" → ") || "无可试算目标"}`;
  return [date, title, ...rows, `仅供参考，显示各项预算上限。${data.update_depot ? "开始前会重新识别。" : ""}派发时按最新库存复核。`].join("\n");
}

async function previewInventory(button, task) {
  const output = $("inventoryForm").querySelector("[data-inventory-result]");
  const session = profileSession, version = profileEditVersion, id = task.id;
  checkProfileSession(session);
  const tag = session.tag, values = taskFormValues(), original = JSON.stringify(task.params);
  const current = () => button.isConnected && selectedTask() === task && task.id === id && task.type === "DepotMaintain"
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
    if (current()) output.textContent = inventorySummary(data, targets);
  } catch (error) {
    output.textContent = error.message;
  } finally {
    if (!current()) output.textContent = "配置或输入已变化，请重新试算。";
    if (button.dataset.lockDisabled === "1") button.dataset.lockDisabled = "0";
    if (button.isConnected && !isProfileEditingLocked()) button.disabled = false;
  }
}

async function editInventoryTargets(button) {
  const task = selectedTask();
  if (task?.type !== "DepotMaintain" || isProfileEditingLocked() || button.disabled || !button.isConnected || state.currentView !== "basement") return;
  const action = button.dataset.inventoryAction;
  const draft = $("inventoryForm").querySelector("[data-inventory-draft]");
  try {
    if (action === "cancel") {
      draft?.remove();
      $("inventoryForm").querySelector('[data-inventory-action="add"]').focus();
      return;
    }
    if (draft && action !== "confirm" && action !== "add") throw new Error("请先确认添加或取消新目标。");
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
    renderEditor();
    renderTasks();
    scheduleSave();
    const form = $("inventoryForm");
    (form.querySelector(`[data-inventory-row="${Math.min(index, rows.length - 1)}"] input`) || form.querySelector('[data-inventory-action="add"]')).focus();
  } catch (error) {
    if (draft) draft.querySelector("[data-inventory-error]").textContent = error.message;
    else showError(error);
  }
}
