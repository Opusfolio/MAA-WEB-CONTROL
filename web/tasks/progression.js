const OPER_ROLES = [
  ["", "自动识别"], ["Pioneer", "先锋"], ["Warrior", "近卫"], ["Tank", "重装"],
  ["Sniper", "狙击"], ["Caster", "术师"], ["Medic", "医疗"], ["Support", "辅助"], ["Special", "特种"]
].map(([value, label]) => ({ value, label }));
const PROGRESS_FIELDS = ["name", "role", "elite", "skill_level", "skill_mastery"];
const progressionRole = (role) => OPER_ROLES.find(option => option.value === role)?.label;

function progressionOperators() {
  // A different client's catalogue cannot establish available forms or skills.
  const clients = UI_OPTIONS?.by_client;
  const operators = clients ? clients[activeClientType()]?.operators : activeClientOptions()?.operators;
  return Array.isArray(operators) ? operators.filter(o =>
    o?.name && o.is_virtual !== true && o.role && progressionRole(o.role)) : [];
}

// The desktop picker excludes these unverified forms, but saved plans and
// clipboard imports still need the full catalogue for role validation.
const PROGRESS_UNVERIFIED = new Set(["char_002_amiya", "char_1001_amiya2", "char_1037_amiya3"]);
const progressionCollator = new Intl.Collator(undefined, {sensitivity:"accent"});
const progressionRarity = op => Number.isInteger(op.rarity) && op.rarity >= 1 && op.rarity <= 6 ? op.rarity : 0;

function progressionDisplay(op) {
  const language = typeof SETTINGS_STATE !== "undefined" && SETTINGS_STATE.operatorLanguage;
  const alias = language && op.names?.[language];
  return typeof alias === "string" && alias.trim() ? alias : op.name;
}

function progressionCandidateLabel(op) {
  const display = progressionDisplay(op), rarity = progressionRarity(op);
  const name = display === op.name ? op.name : `${display}（${op.name}）`;
  return `${rarity ? rarity + "★ " : ""}${name} · ${progressionRole(op.role)}`;
}

function progressionCandidates(operators, query = "") {
  const term = query.trim().toLowerCase();
  const matches = [];
  for (const op of operators) {
    if (PROGRESS_UNVERIFIED.has(op.id)) continue;
    const terms = [op.name, op.id, progressionRole(op.role), ...Object.values(op.names || {})]
      .filter(value => typeof value === "string").map(value => value.toLowerCase());
    if (term && !terms.some(value => value.includes(term))) continue;
    matches.push({op, display:progressionDisplay(op), exact:Number(!!term && terms.includes(term))});
  }
  return matches.sort((a,b) => b.exact - a.exact || progressionRarity(b.op) - progressionRarity(a.op) ||
    progressionCollator.compare(a.display, b.display)).map(match => match.op);
}

const progressionMatches = (operators, query) => progressionCandidates(operators, query).slice(0, 8);

// Never coerce a malformed legacy selector to the first option or silently truncate its array.
function progressionFormatError(plan) {
  if (!plan || typeof plan !== "object" || Array.isArray(plan)) return "计划不是对象";
  if (Object.keys(plan).some(key => !PROGRESS_FIELDS.includes(key))) return "含不支持的字段";
  if (typeof plan.name !== "string" || /[\x00-\x1f]/.test(plan.name)) return "干员名格式错误";
  if ("role" in plan && !progressionRole(plan.role)) return "职业无效";
  const valid = (n, low, high) => Number.isInteger(n) && n >= low && n <= high;
  if ("elite" in plan && !valid(plan.elite, 1, 2)) return "精英化须为 1–2 的整数";
  if ("skill_level" in plan && !valid(plan.skill_level, 2, 7)) return "技能等级须为 2–7 的整数";
  const levels = plan.skill_mastery;
  if ("skill_mastery" in plan && (!Array.isArray(levels) || levels.length !== 3 || !levels.every(n => valid(n, 0, 3)))) {
    return "专精须为三个 0–3 的整数";
  }
  return "";
}

function progressionSkillCount(plan, operators) {
  const name = plan.name.trim();
  const matches = operators.filter(op => op.name === name && (!plan.role || op.role === plan.role));
  const count = matches.length === 1 ? matches[0].skill_count : undefined;
  return Number.isInteger(count) && count >= 0 && count <= 3 ? count : 3;
}

function progressionError(plan, others, operators) {
  const format = progressionFormatError(plan);
  if (format) return format;
  const name = plan.name.trim();
  if (!name) return "请填写干员中文名";
  if (!plan.elite && !plan.skill_level && !plan.skill_mastery?.some(Boolean)) return "请至少指定一个目标，专精全零表示不指定";
  if (others.some(o => typeof o?.name === "string" && o.name.trim() === name && (!plan.role || !o.role || o.role === plan.role))) {
    return "干员重复，请合并目标或区分同名干员的职业";
  }
  if (operators.length) {
    const roles = new Set(operators.filter(o => o.name === name).map(o => o.role));
    if (!roles.size || (plan.role && !roles.has(plan.role))) return "干员名或职业与当前客户端资源不匹配";
    if (!plan.role && roles.size > 1) return "存在同名干员，请指定职业";
    const count = progressionSkillCount(plan, operators);
    if (plan.skill_mastery?.slice(count).some(Boolean)) return `指定了不存在的技能，当前形态有 ${count} 个技能。请改为不指定`;
  }
  return "";
}

function progressionSummary(plan) {
  const goals = [];
  if (plan.elite) goals.push(`精英化 ${plan.elite}`);
  if (plan.skill_level) goals.push(`技能等级 ${plan.skill_level}`);
  plan.skill_mastery?.forEach((n, i) => { if (n) goals.push(`技能 ${i + 1} 专精 ${n}`); });
  return `${plan.name}（${progressionRole(plan.role || "")}） · ${goals.join(" → ")}`;
}

function progressionCaption(plan, index, operators) {
  const prefix = `计划 ${index + 1} · `;
  const issue = progressionFormatError(plan);
  if (issue) return prefix + "需复核 · " + issue;
  const matches = operators.filter(op => op.name === plan.name.trim() && (!plan.role || op.role === plan.role));
  const display = matches.length === 1 ? progressionDisplay(matches[0]) : plan.name;
  const label = display === plan.name ? plan.name : `${display}（${plan.name}）`;
  return prefix + progressionSummary({...plan, name:label});
}

function progressionRisk(plans) {
  if (!plans.some(plan => plan?.elite === 1 || plan?.elite === 2)) return "";
  let risk = "晋升前会升满当前阶段，消耗作战记录和龙门币。";
  if (plans.some(plan => plan?.elite === 2)) {
    risk += "五星、六星精二缺双芯片时，核心可能切换制造站产线，并花费凭证购买芯片助剂。";
  }
  return risk;
}

function progressionSkillConflict(plan) {
  return Number.isInteger(plan?.skill_level) && plan.skill_level >= 2 && plan.skill_level < 7 &&
    Array.isArray(plan.skill_mastery) && plan.skill_mastery.some(n => n > 0);
}

function progressionPreview(plans, operators, esc) {
  if (!plans.length) return "暂无计划。请添加干员并指定目标后再启用。";
  const items = plans.map((plan, i) => {
    const error = progressionError(plan, plans.filter((_, j) => i !== j), operators);
    if (error) return `<li class="progressionError">${esc(error)}</li>`;
    const warning = progressionSkillConflict(plan)
      ? '<div class="progressionRisk">技能目标低于 7 级，若实际等级不足将无法专精。可在「检索 / 编辑」中调整。</div>' : "";
    return `<li>${esc(progressionSummary(plan))}${warning}</li>`;
  });
  const risk = progressionRisk(plans);
  return `<strong>执行顺序 · ${plans.length} 项</strong><ol>${items.join("")}</ol>${risk ? `<div class="progressionRisk">${risk}</div>` : ""}`;
}

function progressionSlotHint(unavailable, value) {
  return unavailable ? (value ? "（请清除旧值）" : "（无此技能）") : "";
}

function syncProgressionSkills(row, plan, operators) {
  if (progressionFormatError(plan)) return;
  const count = progressionSkillCount(plan, operators);
  for (let i = 0; i < 3; i++) {
    const select = row.querySelector(`[data-plan-mastery="${i}"]`);
    const hint = row.querySelector(`[data-plan-slot-hint="${i}"]`);
    const value = plan.skill_mastery?.[i];
    // A saved nonzero value stays editable so it can be cleared explicitly.
    if (select) select.disabled = i >= count && !value;
    if (hint) hint.textContent = progressionSlotHint(i >= count, value);
  }
}

function progressionFields(plan, esc, operators = progressionOperators()) {
  const count = progressionSkillCount(plan, operators);
  const choices = (labels, start = 1, empty = "") => [{ value: empty, label: "不指定" },
    ...labels.map((label, i) => ({ value: i + start, label }))];
  const select = (key, label, options) => `<label>${label}<select data-plan-field="${key}">${selectOptions(options, plan[key] ?? "", esc)}</select></label>`;
  return `<div class="progressionFields">
    <label>干员中文名<input type="text" data-plan-field="name" list="progressOperatorNames" value="${esc(plan.name)}" autocomplete="off" /></label>
    ${select("role", "职业（同名必选）", OPER_ROLES)}
    ${select("elite", "精英化目标", choices(["精一", "精二"]))}
    ${select("skill_level", "技能等级目标", choices([2, 3, 4, 5, 6, 7], 2))}
  </div><div class="progressionSkills">${[0, 1, 2].map(i => {
    const value = plan.skill_mastery?.[i] ?? 0;
    return `<label><span>技能 ${i + 1} 专精<small data-plan-slot-hint="${i}">${progressionSlotHint(i >= count, value)}</small></span>
      <select data-plan-mastery="${i}"${i >= count && !value ? " disabled" : ""}>${selectOptions(choices(["专一", "专二", "专三"], 1, 0), value, esc)}</select></label>`;
  }).join("")}</div>`;
}

function progressionButton(action, label, index = -1, disabled = false) {
  return `<button type="button" data-progress-action="${action}" data-plan-index="${index}"${disabled ? " disabled" : ""}>${label}</button>`;
}

function parseProgressionBatch(text, previous, operators) {
  if (!operators.length) throw Error("请先加载当前客户端的干员目录，或改用逐项添加。");
  if (!text.trim()) throw Error("请粘贴培养计划 JSON 数组。");
  if (text.length > 262144) throw Error("内容过长，请分批粘贴。");
  let rows;
  try { rows = JSON.parse(text); } catch { throw Error("JSON 格式无效，请检查双引号、逗号和括号。"); }
  if (!Array.isArray(rows) || !rows.length) throw Error("请提供至少一项计划的 JSON 数组。");
  if (rows.length > operators.length) throw Error("行数超过本服干员目录数量，请检查重复项。");
  const additions = [];
  for (const [i, row] of rows.entries()) {
    const fail = message => { throw Error(`第 ${i + 1} 行，${message}。`); };
    if (!row || typeof row !== "object" || Array.isArray(row)) fail("计划须为对象");
    const plan = {...row};
    // Desktop input uses zero or null for omitted goals and pads short mastery arrays.
    if (plan.role === "Unknown" || plan.role === null) delete plan.role;
    for (const key of ["elite", "skill_level"]) if (plan[key] === 0 || plan[key] === null) delete plan[key];
    if (plan.skill_mastery === null) delete plan.skill_mastery;
    if (Array.isArray(plan.skill_mastery) && plan.skill_mastery.length < 3) {
      while (plan.skill_mastery.length < 3) plan.skill_mastery.push(0);
    }
    const issue = progressionFormatError(plan);
    if (issue) fail(issue);
    const term = plan.name.trim().toLowerCase();
    if (!term) fail("缺少干员名称");
    const matches = new Map();
    for (const op of operators) {
      if (plan.role && op.role !== plan.role) continue;
      if ([op.name, ...Object.values(op.names || {})].some(n => typeof n === "string" && n.toLowerCase() === term)) {
        matches.set(JSON.stringify([op.name,op.role]), op);
      }
    }
    if (!matches.size) fail("名称或职业与当前客户端资源不匹配");
    if (matches.size !== 1) fail("存在同名干员，请填写中文名及职业");
    const op = matches.values().next().value;
    plan.name = op.name;
    plan.role = op.role;
    if (plan.skill_mastery && !plan.skill_mastery.some(Boolean)) delete plan.skill_mastery;
    const error = progressionError(plan, [...previous, ...additions], operators);
    if (error) fail(error);
    additions.push(plan);
  }
  return additions;
}

function progressionExport(plans, operators) {
  if (!plans.length) throw Error("暂无可复制的培养计划。");
  plans.forEach((row, i) => {
    const error = progressionError(row, plans.filter((_, j) => i !== j), operators);
    if (error) throw Error(`第 ${i + 1} 行，${error}。`);
  });
  return JSON.stringify(plans, null, 2);
}

function previewProgressionBatch(draft, plans, operators) {
  const status = draft.querySelector("[data-progress-status]");
  const button = draft.querySelector('[data-progress-action="append"]');
  draft.reviewedPlans = null;
  button.disabled = true;
  try {
    const additions = parseProgressionBatch(draft.querySelector("textarea").value, plans, operators);
    status.innerHTML = progressionPreview(additions, operators, escapeHtml);
    status.classList.remove("progressionError");
    draft.reviewedPlans = JSON.stringify([plans, additions]);
    button.disabled = false;
  } catch (error) {
    status.textContent = error.message;
    status.classList.add("progressionError");
  }
}

function renderOperProgressGeneral(p, esc) {
  const operators = progressionOperators();
  const plans = Array.isArray(p.plans) ? p.plans : [];
  const invalidList = "plans" in p && !Array.isArray(p.plans);
  const unknown = Object.keys(p).filter(k => !["plans", "enable", "remove_finished"].includes(k));
  const invalidCleanup = "remove_finished" in p && typeof p.remove_finished !== "boolean";
  return `<section class="wideForm progressionForm">
    <label class="toggleRow"><input type="checkbox" id="progressRemoveFinished"${p.remove_finished === true ? " checked" : ""}${invalidCleanup ? " disabled" : ""}> 完成后自动清理已达目标</label>
    <small>仅清理本轮核实的目标，专精开训仍保留。全部达成后保留任务并取消勾选。临时队列不写回。</small>
    ${invalidCleanup ? '<div class="progressionError">旧档 remove_finished 不是布尔值，请核对原配置。</div>' : ""}
    <p class="formNote">按顺序消耗龙门币与材料，缺料时可能自动合成，不会自动刷取。不指定的目标不会自动补齐。专精需要精二、技能 7 级；开始训练或训练室占用后，本轮跳过后续专精。</p>
    ${operators.length ? "" : '<small>当前客户端未加载干员目录，可手填中文名和职业，由核心核对。</small>'}
    ${unknown.length ? `<div class="progressionError">保留了不支持的旧字段：${esc(unknown.join("、"))}。运行前请核对原配置。</div>` : ""}
    ${"enable" in p && p.enable !== true ? `<div class="progressionError">${p.enable === false ? "旧档 enable 为 false，核心不会执行此项。" : "旧档 enable 不是布尔值，请核对原配置。"}</div>` : ""}
    <datalist id="progressOperatorNames">${progressionCandidates(operators).map(o => `<option value="${esc(o.name)}" label="${esc(progressionCandidateLabel(o))}"></option>`).join("")}</datalist>
    ${invalidList ? '<div class="progressionError">旧档 plans 不是列表，已保留原值。确认清空后才能重新添加。</div>' : `<div data-progression-preview aria-live="polite">${progressionPreview(plans, operators, esc)}</div>`}
    <div class="progressionActions">
      ${progressionButton("add", "添加干员计划", -1, invalidList)}
      ${progressionButton("import", "粘贴计划", -1, invalidList || !operators.length)}
      ${progressionButton("export", "复制计划 JSON", -1, !plans.length)}
      ${plans.length ? progressionButton("collapse", "全部折叠") + progressionButton("expand", "全部展开") : ""}
      ${progressionButton("clear", "清空计划", -1, !invalidList && !plans.length)}
    </div>
    <div data-progress-draft-host></div>
    ${plans.map((plan, i) => {
      const issue = progressionFormatError(plan);
      return `<details data-oper-plan="${i}" open>
        <summary>${esc(progressionCaption(plan, i, operators))}</summary>
        <fieldset aria-label="计划 ${i + 1}">
        ${issue ? `<div class="progressionError">${esc(issue)}，已保留原值。请核对后重建或删除。<code>${esc(JSON.stringify(plan))}</code></div>` : progressionFields(plan, esc, operators)}
        <div class="progressionActions">${progressionButton("edit", issue ? "重建" : "检索 / 编辑", i)}${progressionButton("copy", "复制", i, !!issue)}${progressionButton("up", "上移", i, i === 0)}${progressionButton("down", "下移", i, i === plans.length - 1)}${progressionButton("remove", "删除本行", i)}</div>
        </fieldset>
      </details>`;
    }).join("")}
  </section>`;
}

function readProgressionRow(row, previous = {}) {
  const value = key => row.querySelector(`[data-plan-field="${key}"]`).value;
  const plan = { name: value("name") };
  for (const key of ["role", "elite", "skill_level"]) {
    const raw = value(key);
    if (raw !== "") plan[key] = key === "role" ? raw : Number(raw);
    else if (key === "role" && previous.role === "") plan.role = "";
  }
  const levels = [0, 1, 2].map(i => Number(row.querySelector(`[data-plan-mastery="${i}"]`).value));
  if (levels.some(n => n !== 0) || previous.skill_mastery) plan.skill_mastery = levels;
  return plan;
}

function progressionRows(previous, validate) {
  const rows = [...document.querySelectorAll("[data-oper-plan]")];
  if (rows.length !== previous.length) throw new Error("培养计划已变更，请重新打开任务。");
  const plans = rows.map((row, i) => progressionFormatError(previous[i]) ? previous[i] : readProgressionRow(row, previous[i]));
  if (validate) {
    const operators = progressionOperators();
    plans.forEach((plan, i) => {
      if (plan === previous[i] || PROGRESS_FIELDS.every(k => JSON.stringify(plan[k]) === JSON.stringify(previous[i][k]))) {
        plans[i] = previous[i];
        return;
      }
      const error = progressionError(plan, plans.filter((_, j) => j !== i), operators);
      if (error) throw new Error(`培养计划第 ${i + 1} 行：${error}。`);
      plan.name = plan.name.trim();
    });
  }
  return plans;
}

function collectOperProgressParams(previous = selectedTask()?.params || {}) {
  if (!Array.isArray(previous.plans)) return previous;
  const params = { ...previous, plans: progressionRows(previous.plans, true) };
  const cleanup = document.querySelector("#progressRemoveFinished");
  if (cleanup && !cleanup.disabled && (cleanup.checked || typeof previous.remove_finished === "boolean")) {
    params.remove_finished = cleanup.checked;
  }
  return params;
}

function refreshProgressionPreview() {
  const task = selectedTask();
  if (task?.type !== "OperProgress") return;
  const operators = progressionOperators();
  const preview = document.querySelector("[data-progression-preview]");
  if (!preview) return;
  const plans = progressionRows(task.params.plans || [], false);
  preview.innerHTML = progressionPreview(plans, operators, escapeHtml);
  document.querySelectorAll("[data-oper-plan]").forEach((row, i) => {
    syncProgressionSkills(row, plans[i], operators);
    const caption = row.querySelector("summary");
    if (caption) caption.textContent = progressionCaption(plans[i], i, operators);
  });
  const draft = document.querySelector("[data-progress-draft]");
  if (!draft) return;
  if (draft.dataset.progressDraft === "batch") return previewProgressionBatch(draft, plans, operators);
  const plan = readProgressionRow(draft);
  syncProgressionSkills(draft, plan, operators);
  const prerequisite = draft.querySelector("[data-progress-prerequisite]");
  if (prerequisite) prerequisite.hidden = !progressionSkillConflict(plan);
  const error = progressionError(plan, plans.filter((_, i) => i !== Number(draft.dataset.progressDraft)), operators);
  const status = draft.querySelector("[data-progress-status]");
  status.textContent = error || [progressionSummary(plan), progressionRisk([plan])].filter(Boolean).join(" · ");
  status.classList.toggle("progressionError", !!error);
  draft.querySelector('[data-progress-action="commit"]').disabled = !!error;
  const matches = progressionMatches(operators, plan.name);
  const results = draft.querySelector("[data-progress-matches]");
  const markup = matches.map(o => progressionButton("pick", escapeHtml(progressionCandidateLabel(o)), operators.indexOf(o))).join("");
  // Blur can fire change between pointerdown and click; keep the candidate button alive.
  if (results.innerHTML !== markup) results.innerHTML = markup;
}

function editProgressPlans(button) {
  const task = selectedTask();
  if (task?.type !== "OperProgress" || button.disabled || button.isConnected === false || isProfileEditingLocked()) return;
  const action = button.dataset.progressAction, index = Number(button.dataset.planIndex);
  if (action === "collapse" || action === "expand") {
    // Never collect fields or rebuild the form for a presentation-only change.
    for (const card of document.querySelectorAll("[data-oper-plan]")) card.open = action === "expand";
    return;
  }
  const host = document.querySelector("[data-progress-draft-host]");
  if (!host) return;
  const draft = host.querySelector("[data-progress-draft]");
  if (draft && action === "cancel") { host.innerHTML = ""; return; }
  if (draft?.dataset.progressDraft === "batch") {
    if (action !== "append") return showNotice("请先确认或取消批量导入。", "warning");
    try {
      collectTaskForm();
      const plans = task.params.plans ?? [];
      const operators = progressionOperators();
      const items = parseProgressionBatch(draft.querySelector("textarea").value, plans, operators);
      if (draft.reviewedPlans !== JSON.stringify([plans, items])) {
        previewProgressionBatch(draft, plans, operators);
        return showNotice("计划或目录有变化，请重新核对预览。", "warning");
      }
      task.params.plans = [...plans, ...items];
      renderEditor();
      renderTasks();
      scheduleSave();
    } catch (error) { showError(error); }
    return;
  }
  if (draft && (action === "raiseSkill" || action === "clearMastery")) {
    // An adjustment can consume more materials or remove goals. Apply it
    // only to this draft, after an explicit choice, and keep Cancel available.
    if (!progressionSkillConflict(readProgressionRow(draft))) return;
    if (action === "raiseSkill") {
      draft.querySelector('[data-plan-field="skill_level"]').value = "7";
    } else {
      for (const i of [0, 1, 2]) draft.querySelector(`[data-plan-mastery="${i}"]`).value = "0";
    }
    refreshProgressionPreview();
    draft.querySelector('[data-plan-field="skill_level"]').focus();
    return;
  }
  if (draft && action === "pick") {
    const operator = progressionOperators()[index];
    if (!operator || PROGRESS_UNVERIFIED.has(operator.id)) return;
    for (const field of ["name", "role"]) draft.querySelector(`[data-plan-field="${field}"]`).value = operator[field];
    refreshProgressionPreview();
    return;
  }
  if (draft && action !== "commit") return showNotice("请先确认或取消培养草稿。", "warning");
  try {
    collectTaskForm();
    const plans = task.params.plans ?? [];
    if (action === "export" && Array.isArray(plans)) {
      const text = progressionExport(plans, progressionOperators());
      copyTextToClipboard(text).then(ok => showNotice(ok ? "已复制培养计划。" : "复制失败，请检查剪贴板权限。", ok ? "info" : "warning")).catch(showError);
      return;
    }
    if (action === "import" && Array.isArray(plans)) {
      host.innerHTML = `<fieldset data-progress-draft="batch"><legend>批量追加培养计划</legend>
        <label>粘贴桌面端格式的 JSON 数组<textarea rows="5" spellcheck="false" placeholder='[{"name":"陈","role":"Warrior","skill_level":7}]'></textarea></label>
        <small>按当前区服目录匹配中文名和译名。同名须填职业。全部有效并确认后才追加，不覆盖已有计划。</small>
        <div data-progress-status aria-live="polite"></div>
        <div class="progressionActions">${progressionButton("append", "确认追加", -1, true)}${progressionButton("cancel", "取消")}</div></fieldset>`;
      refreshProgressionPreview();
      host.querySelector("textarea").focus();
      return;
    }
    if (action === "clear") {
      if (!window.confirm("确定清空全部干员培养计划？此操作不可恢复。")) return;
      task.params.plans = [];
    } else {
      if (!Array.isArray(plans)) return;
      if (!["add", "commit"].includes(action) && (!Number.isInteger(index) || index < 0 || index >= plans.length)) return;
      if (["add", "edit", "copy"].includes(action)) {
        const replace = action === "edit";
        const source = action === "add" || progressionFormatError(plans[index]) ? { name: "" } : plans[index];
        host.innerHTML = `<fieldset data-progress-draft="${replace ? index : -1}"><legend>${replace ? `修改计划 ${index + 1}` : action === "copy" ? "复制计划 · 请更换干员" : "新增计划"}</legend>
          <small>输入中文名、译名、形态 ID 或职业检索，点击候选填入干员和职业。阿米娅三种形态的培养流程尚未验证，已从新版目录候选中隐藏。草稿确认前不保存。</small>
          <div class="progressionActions" data-progress-matches></div>${progressionFields(source, escapeHtml)}
          <div data-progress-prerequisite hidden>
            <p class="progressionRisk" role="status">专精要求技能 7 级。当前目标不足 7 级，提高目标会额外消耗材料。若已满足条件，可将技能等级改为「不指定」。</p>
            <div class="progressionActions">${progressionButton("raiseSkill", "技能目标调至 7 级")}${progressionButton("clearMastery", "保留等级，清除本行专精")}</div>
          </div>
          <div data-progress-status aria-live="polite"></div><div class="progressionActions">${progressionButton("commit", replace ? "确认替换" : "确认加入")}${progressionButton("cancel", "取消")}</div></fieldset>`;
        refreshProgressionPreview();
        host.querySelector('[data-plan-field="name"]').focus();
        return;
      }
      if (action === "commit" && draft) {
        const target = Number(draft.dataset.progressDraft);
        if (!Number.isInteger(target) || target < -1 || target >= plans.length) return;
        const plan = readProgressionRow(draft);
        const error = progressionError(plan, plans.filter((_, i) => i !== target), progressionOperators());
        if (error) throw new Error(error);
        plan.name = plan.name.trim();
        if (target === -1) plans.push(plan);
        else plans[target] = plan;
      } else if (action === "remove") {
        if (!window.confirm(`确定删除第 ${index + 1} 项培养计划？`)) return;
        plans.splice(index, 1);
      } else if (action === "up" || action === "down") {
        const next = index + (action === "up" ? -1 : 1);
        if (next < 0 || next >= plans.length) return;
        [plans[index], plans[next]] = [plans[next], plans[index]];
      } else return;
      task.params.plans = plans;
    }
    renderEditor();
    renderTasks();
    scheduleSave();
  } catch (error) {
    showError(error);
  }
}
