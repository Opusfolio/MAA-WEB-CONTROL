// Only the fields listed here may become overrides. IDs are data, never object
// properties or CSS selectors. Keep the user's text intact until validation.
const MANUAL_NUMBERS = new Map([
  ["Fight", [
    ["times", "作战次数", 1, 9999], ["series", "代理倍率", 0, 10],
    ["medicine", "普通药", 0, 999], ["expire_days", "临期药天数", 0, 999], ["stone", "源石", 0, 999]
  ]],
  ["Recruit", [["expedite_times", "自动加急", 0, 999]]],
  ["Roguelike", [["starts_count", "探索上限", 1, 9999], ["investments_count", "投资上限", 1, 9999]]]
]);
const MANUAL_RESOURCES = new Set(["medicine", "expire_days", "stone"]);
const MANUAL_SKIPS = new Map([
  ["Mall", [["skip_shopping", "自动购物"], ["skip_credit_fight", "信用作战"], ["skip_visits", "访问好友"]]],
  ["Award", [["skip_free_gacha", "免费单抽"], ["skip_mail", "全部邮件"], ["skip_monthly_exchanges", "月度兑换"]]],
  ["Roguelike", [["skip_investment", "源石锭投资"]]]
]);
const MANUAL_SCOPES = new Map([
  ["all", "全部任务按本次选择执行。"],
  ["single", "只选中指定任务，忽略该行的配置开关和临时跳过。"],
  ["from", "从指定任务开始，按本次选择执行；起点若未选中也会跳过。"]
]);

function manualTaskId(id, seen) {
  if (typeof id !== "string" || !id.trim() || /[\x00-\x1f]/.test(id) ||
      id === "prototype" || Object.hasOwn(Object.prototype, id)) {
    throw new Error("任务 ID 为空或无效，请先修改配置。");
  }
  if (seen.has(id)) throw new Error("任务 ID 重复，无法区分本次参数。");
  return id;
}

function manualOptions(choices, selected) {
  return choices.map(([value, text]) =>
    `<option value="${escapeHtml(value)}"${value === selected ? " selected" : ""}>${escapeHtml(text)}</option>`
  ).join("");
}

function manualDropControls(params, override) {
  const mode = Object.hasOwn(override, "target_stock") ? "stock"
    : Object.hasOwn(override, "drop_targets") ? (Object.keys(override.drop_targets).length ? "fixed" : "clear") : "follow";
  const previous = typeof fightDropEntries === "function" && params ? fightDropEntries(params) : [];
  const fixed = mode === "fixed" ? Object.entries(override.drop_targets) : previous;
  const stock = mode === "stock" ? Object.entries(override.target_stock) : [];
  const content = entries => escapeHtml(entries.map(([key, amount]) => `${key}:${amount}`).join(";"));
  const options = typeof dropOptions === "function" ? dropOptions().map(normalizeOption)
    .filter(item => /^[1-9]\d{0,15}$/.test(item.value)).map(item => [item.value, `${item.label} · ${item.value}`]) : [];
  return `<div class="manualDrops">
    <label>材料停止条件<select data-manual-field="dropMode">${manualOptions([
      ["follow", "跟随配置"], ["fixed", "本次替换掉落量"], ["stock", "本次补到目标库存"], ["clear", "本次清空材料目标"]
    ], mode)}</select></label>
    <div data-drop-text>
      ${options.length ? `<label>按名称添加<select data-manual-field="pickDrop">${manualOptions([["", "选择材料…"], ...options], "")}</select></label>` : ""}
      <label data-fixed-label>材料 ID:本次掉落量<input type="text" autocomplete="off" data-manual-field="dropText"
        value="${content(fixed)}" placeholder="30012:5" maxlength="2500" /></label>
      <label data-stock-label>材料 ID:目标库存<input type="text" autocomplete="off" data-manual-field="stockText"
        value="${content(stock)}" placeholder="30012:50" maxlength="32" /></label>
    </div>
    <p class="manualHint" data-target-hint></p>
  </div>`;
}

function readManualDrops(field, index) {
  const mode = field("dropMode")?.value;
  if (mode === undefined || mode === "follow") return {};
  if (mode === "clear") return {drop_targets:{}};
  const parts = field(mode === "stock" ? "stockText" : "dropText").value.split(/[;；\n]/);
  if (!["stock", "fixed"].includes(mode) || parts.length > (mode === "stock" ? 1 : 100)) {
    throw new Error(`第 ${index + 1} 项目标库存限 1 种，固定掉落最多 100 种。`);
  }
  const targets = {};
  for (const part of parts) {
    const pair = part.trim().match(/^([1-9]\d{0,15})\s*[:：]\s*([1-9]\d{0,5})$/);
    if (!pair || Object.hasOwn(targets, pair[1])) {
      throw new Error(`第 ${index + 1} 项请按「材料 ID:数量」填写，数量 1–999999，不能重复或留空。`);
    }
    targets[pair[1]] = Number(pair[2]);
  }
  return mode === "stock" ? {target_stock:targets} : {drop_targets:targets};
}

function pickManualDrop(select) {
  const row = select.closest("[data-manual-row]");
  if (!row || select.disabled || !select.value) return;
  const stock = row.querySelector('[data-manual-field="dropMode"]').value === "stock";
  const text = row.querySelector(stock ? '[data-manual-field="stockText"]' : '[data-manual-field="dropText"]');
  const prefix = stock || !text.value.trim() ? "" : text.value.trim() + ";";
  text.value = prefix + select.value + ":1";
  select.value = "";
  text.focus();
  text.setSelectionRange(text.value.length - 1, text.value.length);
}

function syncManualDrops({ row, field, active }, summary) {
  const control = field("dropMode");
  if (!control) return;
  const mode = control.value, editing = mode === "fixed" || mode === "stock";
  control.disabled = !active;
  // Never reinterpret the saved stock total as a single-run drop quantity.
  field("dropText").disabled = !active || mode !== "fixed";
  field("stockText").disabled = !active || mode !== "stock";
  if (field("pickDrop")) field("pickDrop").disabled = !active || !editing;
  const group = row.querySelector("[data-drop-text]");
  if (group) group.hidden = !editing;
  const fixed = row.querySelector("[data-fixed-label]"), stock = row.querySelector("[data-stock-label]");
  if (fixed) fixed.hidden = mode !== "fixed";
  if (stock) stock.hidden = mode !== "stock";
  const hint = row.querySelector("[data-target-hint]");
  const messages = {
    stock: "单一材料，按当前配置已记录的库存补缺。缺数量、已达标、重新扫描或前序作战缺掉落回执时跳过。",
    fixed: "用分号分隔多项，如 30011:3;30012:5。任一达标就停止。",
    clear: "本次不再按掉落停止，仍可能消耗理智、药剂和源石。"
  };
  if (hint) hint.textContent = mode === "follow" ? "" : `${messages[mode]} 须有 1–9999 次上限，不适用于复刻连战。`;
  if (mode !== "follow") summary.push({fixed:"替换掉落", stock:"库存补缺", clear:"清空材料"}[mode]);
}

function manualParamsMarkup(type, override, params) {
  const numbers = MANUAL_NUMBERS.get(type) || [];
  const skips = MANUAL_SKIPS.get(type) || [];
  const natural = type === "Fight" || type === "DepotMaintain";
  const fields = new Set(["id", "enabled", ...numbers.map(([key]) => key)]);
  for (const [key] of skips) {
    fields.add(key);
    if (Object.hasOwn(override, key) && override[key] !== true) throw new Error("临时跳过选项无效。");
  }
  if (natural) fields.add("natural");
  if (type === "Fight") { fields.add("target_stock"); fields.add("drop_targets"); }
  if (Object.keys(override).some(key => !fields.has(key))) throw new Error("该任务不支持指定的临时参数。");
  const checkboxes = skips.map(([key, label]) => `<label class="manualNatural"><input type="checkbox" data-manual-field="${key}"${override[key] ? " checked" : ""}>本次跳过${label}</label>`).join("");
  if (skips.length && !numbers.length) {
    const note = type === "Mall" ? "关闭购物仍会进入交易所。要完全跳过，请跳过整项。" : "须保留至少一项奖励，否则请跳过整项。";
    return `<details${skips.some(([key]) => override[key]) ? " open" : ""}>
      <summary>临时跳过 · <span data-manual-summary>跟随配置</span></summary>
      ${checkboxes}
      <p class="manualHint">未勾选的分项沿用配置。${note}</p></details>`;
  }
  if (!natural && !numbers.length) return "";
  const open = override.natural || override.target_stock || override.drop_targets || override.skip_investment || numbers.some(([key]) => Object.hasOwn(override, key));
  const controls = numbers.map(([key, label, min, max]) => key === "expedite_times" ? `
    <label>${label}<select data-manual-field="expedite_times">${manualOptions([
      ["", "跟随配置"], ["0", "仅本次关闭"], [String(Number(override.expedite_times) || 1), "仅本次开启"]
    ], String(override.expedite_times ?? ""))}</select></label>` : `
    <label>${label}<input type="text" inputmode="numeric" autocomplete="off" data-manual-field="${key}"
      ${key === "investments_count" && params?.investment_enabled !== true ? 'data-invest-off' : ''}
      placeholder="${min}–${max}" value="${escapeHtml(override[key] ?? "")}" /></label>`).join("");
  return `<details${open ? " open" : ""}>
    <summary>临时参数 · <span data-manual-summary>跟随配置</span></summary>
    ${checkboxes}
    ${natural ? `<label class="manualNatural"><input type="checkbox" data-manual-field="natural"${override.natural ? " checked" : ""} />
      仅用自然理智</label><p class="manualHint">勾选后不使用普通药、临期药或源石，仍会消耗已有理智。</p>` : ""}
    ${controls ? `<div class="manualNumbers">${controls}</div>` : ""}
    ${type === "Fight" ? `<div data-manual-series-advice></div>
      <details class="manualBudget"><summary>按可用理智收紧次数</summary>
        <p class="manualHint">仅估算这一项。请扣除前序任务消耗，按实际关卡填写；不读取游戏，不计恢复。应用后仅用自然理智，仍需校验本次。</p>
        <div class="manualNumbers">
          <label>可用理智<input type="text" inputmode="numeric" autocomplete="off" data-manual-field="available" placeholder="如 15"></label>
          <label>单场理智<input type="text" inputmode="numeric" autocomplete="off" data-manual-field="cost" placeholder="如 6"></label>
        </div>
        <p class="manualHint" data-budget-hint role="status"></p>
        <button type="button" data-budget-apply disabled>应用到本次</button>
      </details>
      ${manualDropControls(params, override)}
      <p class="manualHint">次数、倍率和药石留空沿用配置。倍率填 0 为 AUTO（自动），1–10 为固定倍率，受区服资源限制。药剂、临期天数和源石填 0 禁用。</p>
      <p class="manualRisk">使用源石会消耗付费资源；复刻连战不受普通次数上限约束。</p>` : ""}
    ${type === "Recruit" ? `<p class="manualHint">开启需手动确认。核心不限制加急许可用量，可能超过招募次数。</p>` : ""}
    ${type === "Roguelike" ? `<p class="manualHint">留空沿用配置。投资使用局内源石锭，非至纯源石。${params?.investment_enabled === true ? "只能收紧投资上限；跳过投资仍可能在局内购物。" : "当前未开启投资。"}</p>` : ""}
  </details>`;
}

function manualFormMarkup(profile, draft = {}) {
  const { scope = "all", anchor = null, post_action = null, overrides = [] } = draft;
  const limit = draft.duration_limit;
  const configured = profile.duration_limit;
  if (!MANUAL_SCOPES.has(scope) || ![null, "none"].includes(post_action)) throw new Error("执行范围或后置动作无效。");
  const selected = new Map();
  for (const change of overrides) {
    const id = manualTaskId(change?.id, selected);
    if (Object.hasOwn(change, "enabled") && typeof change.enabled !== "boolean") throw new Error("临时开关无效。");
    if (Object.hasOwn(change, "natural") && change.natural !== true) throw new Error("自然理智设置无效。");
    selected.set(id, { ...change });
  }
  const tasks = new Map();
  const rows = profile.tasks.map((task, index) => {
    const id = manualTaskId(task.id, tasks);
    const title = `${index + 1}. ${task.name || id}`;
    tasks.set(id, title);
    const change = selected.get(id) || {};
    const enabled = change.enabled === undefined ? "follow" : change.enabled ? "run" : "skip";
    return `<section class="manualRow" data-manual-row="${index}" data-manual-id="${escapeHtml(id)}"
        data-manual-type="${escapeHtml(task.type)}" data-manual-saved="${task.enabled !== false}">
      <div class="manualRowHead">
        <div><strong>${escapeHtml(title)}</strong>
          <p class="manualHint">配置${task.enabled !== false ? "已启用" : "已停用"} · <span data-manual-status></span></p>
        </div>
        <select data-manual-field="enabled" aria-label="${escapeHtml(title)} 本次选择">
          ${manualOptions([["follow", "跟随配置"], ["run", "仅运行一次"], ["skip", "仅跳过一次"]], enabled)}
        </select>
      </div>
      ${manualParamsMarkup(task.type, change, task.params)}
    </section>`;
  });
  if (scope !== "all" && !tasks.has(anchor)) throw new Error("请指定有效的起始任务。");
  for (const id of selected.keys()) if (!tasks.has(id)) throw new Error("临时参数对应的任务已不存在。");
  return `<div class="manualControls">
    <label>执行范围<select id="manualScope">${manualOptions([
      ["all", "全部任务"], ["single", "仅此任务"], ["from", "从此处运行"]
    ], scope)}</select></label>
    <label>指定任务<select id="manualAnchor"${scope === "all" ? " disabled" : ""}>${manualOptions([...tasks], anchor)}</select></label>
    <label>后置动作<select id="manualPostAction">${manualOptions([
      ["follow", "沿用全局"], ["none", "仅本次无动作"]
    ], post_action ?? "follow")}</select></label>
  </div>
  <div class="manualDuration">
    <label class="manualNatural"><input type="checkbox" id="manualTimed"${limit ? " checked" : ""} />${configured ? "仅本次覆盖运行时限" : "仅本次限制运行时长"}</label>
    <label><input type="text" inputmode="numeric" id="manualMinutes" aria-label="本次运行时长上限（分钟）"
      value="${escapeHtml(String(limit?.minutes ?? configured?.minutes ?? 240))}" /> 分钟</label>
    <label class="manualNatural"><input type="checkbox" id="manualTimedPost"${limit?.execute_post_actions ? " checked" : ""} />到点停止后执行后置动作</label>
  </div>
  <p class="manualHint" id="manualTimedHint">${configured ? `未覆盖时沿用配置的 ${Number(configured.minutes)} 分钟，到点${configured.execute_post_actions ? "按条件执行后置动作" : "跳过后置动作"}。` : ""}首项启动后开始计时。到点按手动停止处理，肉鸽可等待当前战斗。全局任务超时仍然有效。</p>
  <p class="manualRange" aria-live="polite"><strong id="manualCount"></strong> <span id="manualScopeHint"></span></p>
  ${rows.join("") || '<p class="manualHint">当前配置没有任务。</p>'}`;
}

function manualSelection(root) {
  const scope = root.querySelector("#manualScope").value;
  const anchor = scope === "all" ? null : root.querySelector("#manualAnchor").value;
  const action = root.querySelector("#manualPostAction").value;
  if (!MANUAL_SCOPES.has(scope) || !["follow", "none"].includes(action)) throw new Error("执行范围或后置动作无效。");
  const seen = new Set();
  const rows = Array.from(root.querySelectorAll("[data-manual-row]"), row => {
    const id = manualTaskId(row.dataset.manualId, seen);
    seen.add(id);
    const field = key => row.querySelector(`[data-manual-field="${key}"]`);
    const choice = field("enabled").value;
    if (!["follow", "run", "skip"].includes(choice)) throw new Error("本次任务选择无效。");
    const forced = scope === "single" && id === anchor;
    const inside = scope === "all" || forced || (scope === "from" && seen.has(anchor));
    const selected = choice === "follow" ? row.dataset.manualSaved === "true" : choice === "run";
    const active = forced || (inside && selected);
    const natural = Boolean(field("natural")?.checked);
    const numbers = MANUAL_NUMBERS.get(row.dataset.manualType) || [];
    return { row, id, field, choice, forced, inside, active, natural, numbers };
  });
  if (scope !== "all" && !seen.has(anchor)) throw new Error("请指定有效的起始任务。");
  return { rows, scope, anchor, post_action: action === "none" ? "none" : null };
}

function manualInteger(text, min, max) {
  return /^(?:0|[1-9][0-9]{0,3})$/.test(text) && Number(text) >= min && Number(text) <= max;
}

// Use the panel's source (possibly pinned), not the page's live profile. Blank
// controls inherit for the estimate only and must stay blank in the draft.
function manualSeriesContext(item, profile) {
  if (!item?.active || item.row.dataset.manualType !== "Fight") return null;
  const task = profile?.tasks?.[Number(item.row.dataset.manualRow)];
  if (task?.type !== "Fight" || task.id !== item.id) return null;
  const params = { ...task.params };
  for (const [key, , min, max] of item.numbers) {
    if (key !== "times" && key !== "series") continue;
    const text = item.field(key).value;
    if (text === "") continue;
    if (!manualInteger(text, min, max)) return null;
    params[key] = Number(text);
    if (key === "times") params.has_times_limited = true;
  }
  return { params, field: item.field };
}

// The two readings never become overrides. Preserve the user's multiplier and
// any stricter count, including an already applied temporary cap.
function manualBudget(item, profile) {
  const context = manualSeriesContext(item, profile);
  if (!context) return { hint: item.active ? "请先核对次数和倍率。" : "未选择本项。" };
  const { params: p, field } = context;
  const stage = Array.isArray(p.stage_plan) ? p.stage_plan[0] : p.stage;
  if (p.weekly_schedule || p.custom_annihilation || (Array.isArray(p.stage_plan) && p.stage_plan.length !== 1) ||
      typeof stage !== "string" || !stage.trim() || /^(SSReopen|CurrentStage|LastStage)/i.test(stage.trim())) {
    return { hint: "仅适用于指定单一普通关卡，不适用于当前关卡、候选、周计划或复刻连战。" };
  }
  const series = p.series ?? 0;
  if (!Number.isInteger(series) || series < 0 || series > 10) return { hint: "请先指定 AUTO 或固定倍率。" };
  const available = field("available").value, cost = field("cost").value;
  if (!manualInteger(available, 0, 9999) || !manualInteger(cost, 1, 9999)) {
    return { hint: "输入可用理智（0–9999）和单场理智（1–9999）。" };
  }
  const limit = p.has_times_limited === false || (!Object.hasOwn(p, "times") && p.has_times_limited === undefined)
    ? 9999 : p.times;
  if (!Number.isSafeInteger(limit) || limit < 1) return { hint: "请先核对原次数限制。" };
  const cap = Math.min(limit, Math.floor(Number(available) / Number(cost)));
  const count = cap - cap % (series || 1);
  if (!count) return { hint: !cap ? "不足一场，建议本次跳过作战。" : "不足一个固定倍率整轮，可改用 AUTO 再估算。" };
  return { count, hint: `${stage} · 按本次上限和倍率估算 ${count} 场，需 ${count * cost} 理智，余 ${available - count * cost}。` };
}

function syncManualBudget(item, profile) {
  const button = item.row.querySelector("[data-budget-apply]");
  if (!button) return;
  const { count, hint } = manualBudget(item, profile);
  for (const key of ["available", "cost"]) item.field(key).disabled = !item.active;
  item.row.querySelector("[data-budget-hint]").textContent = hint;
  button.disabled = !count;
  button.textContent = count ? `仅用自然理智，设为 ${count} 次` : "应用到本次";
}

function applyManualBudget(item, profile) {
  const { count } = manualBudget(item, profile);
  if (!count || item.field("times").disabled || item.field("natural").disabled) return false;
  item.field("times").value = String(count);
  item.field("natural").checked = true;
  return true;
}

function syncManualForm(root, profile) {
  const { rows, scope } = manualSelection(root);
  const timed = root.querySelector("#manualTimed").checked;
  root.querySelector("#manualMinutes").disabled = !timed;
  const post = root.querySelector("#manualTimedPost");
  post.disabled = !timed || root.querySelector("#manualPostAction").value === "none";
  if (post.disabled) post.checked = false;
  root.querySelector("#manualAnchor").disabled = scope === "all";
  root.querySelector("#manualScopeHint").textContent = MANUAL_SCOPES.get(scope);
  root.querySelector("#manualCount").textContent = `已选 ${rows.filter(item => item.active).length} / ${rows.length} 项`;
  for (const item of rows) {
    const { row, field, forced, inside, active, natural, numbers } = item;
    field("enabled").disabled = forced || !inside;
    row.dataset.manualActive = String(active);
    row.querySelector("[data-manual-status]").textContent = forced ? "单项必选" : !inside ? "范围外" : active ? "已选" : "跳过";
    if (field("natural")) field("natural").disabled = !active;
    const summary = natural ? ["仅用自然理智"] : [];
    for (const [key, label] of MANUAL_SKIPS.get(row.dataset.manualType) || []) {
      field(key).disabled = !active;
      if (field(key).checked) summary.push(`跳过${label}`);
    }
    for (const [key, label, min, max] of numbers) {
      const input = field(key);
      const ignored = (natural && MANUAL_RESOURCES.has(key)) ||
        (key === "investments_count" && (field("skip_investment").checked || input.hasAttribute("data-invest-off")));
      input.disabled = !active || ignored;
      if (ignored || input.value === "") continue;
      const text = key === "expedite_times" ? (input.value === "0" ? "关闭" : "开启") :
        key === "series" && input.value === "0" ? "AUTO" : input.value;
      summary.push(`${label} ${manualInteger(input.value, min, max) ? text : "待修正"}`);
    }
    if (row.dataset.manualType === "Fight") {
      syncManualDrops(item, summary);
      syncManualBudget(item, profile);
    }
    const hint = row.querySelector("[data-manual-summary]");
    if (hint) hint.textContent = summary.join(" · ") || "跟随配置";
    const advice = row.querySelector("[data-manual-series-advice]");
    if (advice && typeof fightSeriesAdvice === "function") {
      const context = manualSeriesContext(item, profile);
      const markup = context ? fightSeriesAdvice(context.params, true) : "";
      // A blur/change just before click must not replace the pressed button.
      if (advice.innerHTML !== markup) advice.innerHTML = markup;
    }
  }
}

function readManualForm(root) {
  const { rows, scope, anchor, post_action } = manualSelection(root);
  const overrides = [];
  // Preserve every explicit choice across scope changes. The server enforces
  // the scope, including mandatory selection of the target in single mode.
  rows.forEach(({ row, id, field, choice, natural, numbers }, index) => {
    const change = { id };
    for (const [key] of MANUAL_SKIPS.get(row.dataset.manualType) || []) {
      if (field(key).checked) change[key] = true;
    }
    if (choice !== "follow") change.enabled = choice === "run";
    if (natural) change.natural = true;
    for (const [key, label, min, max] of numbers) {
      const value = field(key).value;
      if (value === "" || (natural && MANUAL_RESOURCES.has(key)) || (key === "investments_count" && change.skip_investment)) continue;
      if (!manualInteger(value, min, max)) {
        throw new Error(`第 ${index + 1} 项的${label}须为 ${min}–${max} 的整数，留空沿用配置。`);
      }
      change[key] = Number(value);
    }
    if (field("dropMode")) Object.assign(change, readManualDrops(field, index));
    if (Object.keys(change).length > 1) overrides.push(change);
  });
  const draft = { scope, anchor, post_action, overrides };
  if (root.querySelector("#manualTimed").checked) {
    const minutes = root.querySelector("#manualMinutes").value;
    if (!/^[1-9][0-9]{0,4}$/.test(minutes) || Number(minutes) > 11451) {
      throw new Error("本次运行时长上限须为 1–11451 的整数分钟。");
    }
    draft.duration_limit = { minutes: Number(minutes),
      execute_post_actions: post_action !== "none" && root.querySelector("#manualTimedPost").checked };
  }
  return draft;
}
