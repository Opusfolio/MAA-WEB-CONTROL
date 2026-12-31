function customCandidates(p) {
  const value = Object.hasOwn(p, "task_names") ? p.task_names : (Object.hasOwn(p, "custom_tasks") ? p.custom_tasks : []);
  const names = typeof value === "string" ? value.split(/[,，;；]/).map(s => s.trim()).filter(Boolean) : value;
  if (!Array.isArray(names) || names.some(s => typeof s !== "string" || !s.trim() || /[\0\r\n]/.test(s))) {
    throw new Error("每个任务名须为非空字符串，不能包含换行或空字符。");
  }
  return names.map(s => s.trim());
}

function supportsCustomSequence() {
  return UI_OPTIONS?.custom?.sequential === true;
}

function checkCustomMode(p) {
  if (Object.hasOwn(p, "sequential") && typeof p.sequential !== "boolean") {
    throw new Error("请在高级设置中将 sequential 改为布尔值 true 或 false。");
  }
}

function customInputParams(previous) {
  const field = $("paramCustomTaskNames");
  if (!field) {
    let data;
    try { data = JSON.parse($("taskParamsInput").value); }
    catch { throw new Error("请填写完整的自定义任务参数 JSON。"); }
    if (!data || typeof data !== "object" || Array.isArray(data)) throw new Error("自定义任务参数须为 JSON 对象。");
    return data;
  }
  const text = field.value.trim();
  let names = text;
  if (text.startsWith("[")) {
    try { names = JSON.parse(text); }
    catch { throw new Error("任务列表须为完整的 JSON 字符串数组。"); }
  }
  const p = {...previous, task_names:names};
  const mode = $("paramCustomMode");
  if (mode && (mode.value === "sequence" || Object.hasOwn(p, "sequential"))) {
    p.sequential = mode.value === "sequence";
  }
  return p;
}

function customCandidateSummary(p) {
  try {
    checkCustomMode(p);
    const warning = p.sequential && !supportsCustomSequence()
      ? "未确认 MaaCore v6.24.0 或以上，无法顺序执行。请更新核心或拆成多条任务。\n" : "";
    const names = customCandidates(p);
    if (!names.length) return warning + "尚未填写任务名，运行前至少需要一项。";
    const repeated = names.length - new Set(names).size;
    const duplicates = repeated ? `，含 ${repeated} 项重复` : "";
    if (p.sequential) {
      return warning + `按顺序执行 ${names.length} 项任务${duplicates}\n` +
        names.map((name, i) => `${i + 1}. ${name}`).join("\n");
    }
    return `${names.length} 个候选${duplicates}，只执行首个匹配项及其后续步骤。\n${JSON.stringify(names)}`;
  } catch (error) { return error.message; }
}

function renderCustomSummary(p, escapeHtml) {
  return `<p class="formNote customCandidateSummary" id="customCandidateSummary" role="status">${escapeHtml(customCandidateSummary(p))}</p>`;
}

function syncCustomSummary(target) {
  if (!["paramCustomTaskNames", "paramCustomMode", "taskParamsInput"].includes(target.id)) return;
  const output = $("customCandidateSummary");
  if (!output) return;
  try { output.textContent = customCandidateSummary(customInputParams(selectedTask()?.params)); }
  catch (error) { output.textContent = error.message; }
}

function renderCustomGeneral(p, escapeHtml) {
  let text;
  try {
    checkCustomMode(p);
    const names = customCandidates(p);
    // Joining literal delimiters in a native array would create extra candidates.
    text = names.some(name => /[,，;；]/.test(name)) || names[0]?.startsWith("[")
      ? JSON.stringify(names) : names.join(", ");
  } catch {
    return `<p class="formNote">原有参数格式无效，请在高级设置中修正。</p>${renderCustomSummary(p, escapeHtml)}`;
  }
  const supported = supportsCustomSequence();
  return `
    <div class="maaParams wideForm">
      <label for="paramCustomMode">执行方式</label>
      <select id="paramCustomMode" aria-describedby="customCandidateSummary">
        <option value="match">匹配首项</option>
        <option value="sequence"${p.sequential ? " selected" : ""}${supported ? "" : " disabled"}>顺序执行${supported ? "" : "（需 MaaCore v6.24.0+）"}</option>
      </select>
      <label for="paramCustomTaskNames">任务名</label>
      <textarea class="wideInput" rows="2" id="paramCustomTaskNames" placeholder="TaskA, TaskB" aria-describedby="customCandidateSummary">${escapeHtml(text)}</textarea>
      ${renderCustomSummary(p, escapeHtml)}
      <p class="formNote">用中英文逗号或分号分隔，也可粘贴 JSON 字符串数组。所有名称都须存在。顺序执行时，重复的任务会再次运行。</p>
    </div>
  `;
}

function collectCustomParams(previous) {
  if (!$("paramCustomTaskNames") && !$("taskParamsInput")) return previous;
  const p = customInputParams(previous);
  checkCustomMode(p);
  if (p.sequential && previous?.sequential !== true && !supportsCustomSequence()) {
    throw new Error("顺序执行需要 MaaCore v6.24.0 或以上，请先更新核心并刷新页面。");
  }
  p.task_names = customCandidates(p);
  delete p.custom_tasks;
  return p;
}
