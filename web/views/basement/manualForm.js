// Only the fields listed here may become overrides. IDs are data, never object
// properties or CSS selectors. Keep the user's text intact until validation.
const MANUAL_NUMBERS = new Map([
  ["Fight", [
    ["times", "作战次数", 1, 9999], ["series", "代理倍率", 1, 10],
    ["medicine", "普通药", 0, 999], ["expire_days", "临期药天数", 0, 999], ["stone", "源石", 0, 999]
  ]],
  ["Recruit", [["expedite_times", "计划加急次数", 0, 999]]]
]);
const MANUAL_RESOURCES = new Set(["medicine", "expire_days", "stone"]);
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

function manualParamsMarkup(type, override) {
  const numbers = MANUAL_NUMBERS.get(type) || [];
  const natural = type === "Fight" || type === "DepotMaintain";
  const fields = new Set(["id", "enabled", ...numbers.map(([key]) => key)]);
  if (natural) fields.add("natural");
  if (Object.keys(override).some(key => !fields.has(key))) throw new Error("该任务不支持指定的临时参数。");
  if (!natural && !numbers.length) return "";
  const open = override.natural || numbers.some(([key]) => Object.hasOwn(override, key));
  const controls = numbers.map(([key, label, min, max]) => `
    <label>${label}<input type="text" inputmode="numeric" autocomplete="off" data-manual-field="${key}"
      placeholder="${min}–${max}" value="${escapeHtml(override[key] ?? "")}" /></label>`).join("");
  return `<details${open ? " open" : ""}>
    <summary>临时参数 · <span data-manual-summary>跟随配置</span></summary>
    ${natural ? `<label class="manualNatural"><input type="checkbox" data-manual-field="natural"${override.natural ? " checked" : ""} />
      仅用自然理智</label><p class="manualHint">勾选后不使用普通药、临期药或源石，仍会消耗已有理智。</p>` : ""}
    ${controls ? `<div class="manualNumbers">${controls}</div>` : ""}
    ${type === "Fight" ? `<p class="manualHint">留空沿用配置；药剂、临期天数和源石填 0 禁用。倍率受当前区服资源限制。</p>
      <p class="manualRisk">使用源石会消耗付费资源；复刻连战不受普通次数上限约束。</p>` : ""}
    ${type === "Recruit" ? `<p class="manualHint">留空沿用配置，填 0 禁用加急。计划次数不是加急许可消耗的硬上限。</p>` : ""}
  </details>`;
}

function manualFormMarkup(profile, draft = {}) {
  const { scope = "all", anchor = null, post_action = null, overrides = [] } = draft;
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
      ${manualParamsMarkup(task.type, change)}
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

function syncManualForm(root) {
  const { rows, scope } = manualSelection(root);
  root.querySelector("#manualAnchor").disabled = scope === "all";
  root.querySelector("#manualScopeHint").textContent = MANUAL_SCOPES.get(scope);
  root.querySelector("#manualCount").textContent = `已选 ${rows.filter(item => item.active).length} / ${rows.length} 项`;
  for (const { row, field, forced, inside, active, natural, numbers } of rows) {
    field("enabled").disabled = forced || !inside;
    row.dataset.manualActive = String(active);
    row.querySelector("[data-manual-status]").textContent = forced ? "单项必选" : !inside ? "范围外" : active ? "已选" : "跳过";
    if (field("natural")) field("natural").disabled = !active;
    const summary = natural ? ["仅用自然理智"] : [];
    for (const [key, label, min, max] of numbers) {
      const input = field(key);
      const ignored = natural && MANUAL_RESOURCES.has(key);
      input.disabled = !active || ignored;
      if (ignored || input.value === "") continue;
      summary.push(`${label} ${manualInteger(input.value, min, max) ? input.value : "待修正"}`);
    }
    const hint = row.querySelector("[data-manual-summary]");
    if (hint) hint.textContent = summary.join(" · ") || "跟随配置";
  }
}

function readManualForm(root) {
  const { rows, scope, anchor, post_action } = manualSelection(root);
  const overrides = [];
  // Preserve every explicit choice across scope changes. The server enforces
  // the scope, including mandatory selection of the target in single mode.
  rows.forEach(({ id, field, choice, natural, numbers }, index) => {
    const change = { id };
    if (choice !== "follow") change.enabled = choice === "run";
    if (natural) change.natural = true;
    for (const [key, label, min, max] of numbers) {
      const value = field(key).value;
      if (value === "" || (natural && MANUAL_RESOURCES.has(key))) continue;
      if (!manualInteger(value, min, max)) {
        throw new Error(`第 ${index + 1} 项的${label}须为 ${min}–${max} 的整数，留空沿用配置。`);
      }
      change[key] = Number(value);
    }
    if (Object.keys(change).length > 1) overrides.push(change);
  });
  return { scope, anchor, post_action, overrides };
}
