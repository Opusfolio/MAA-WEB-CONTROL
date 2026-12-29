function customCandidates(p) {
  const value = Object.hasOwn(p, "task_names") ? p.task_names : (Object.hasOwn(p, "custom_tasks") ? p.custom_tasks : []);
  const names = typeof value === "string" ? value.split(/[,，;；]/).map(s => s.trim()).filter(Boolean) : value;
  if (!Array.isArray(names) || names.some(s => typeof s !== "string" || !s.trim() || /[\0\r\n]/.test(s))) {
    throw new Error("每个候选任务名须为非空字符串，不能包含换行或空字符。");
  }
  return names.map(s => s.trim());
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
    catch { throw new Error("候选列表须为完整的 JSON 字符串数组。"); }
  }
  return {...previous, task_names:names};
}

function customCandidateSummary(p) {
  try {
    if (Object.hasOwn(p, "sequential") && p.sequential !== false) {
      return "当前核心不支持顺序执行。请拆成多条任务，或在高级设置中将 sequential 改为 false 后按候选运行。";
    }
    const names = customCandidates(p);
    if (!names.length) return "尚未填写候选任务名，运行前至少需要一项。";
    const repeated = names.length - new Set(names).size;
    return `${names.length} 个候选${repeated ? `，含 ${repeated} 项重复` : ""} · ${JSON.stringify(names)}`;
  } catch (error) { return error.message; }
}

function renderCustomSummary(p, escapeHtml) {
  return `<p class="formNote customCandidateSummary" id="customCandidateSummary" role="status">${escapeHtml(customCandidateSummary(p))}</p>`;
}

function syncCustomSummary(target) {
  if (!["paramCustomTaskNames", "taskParamsInput"].includes(target.id)) return;
  const output = $("customCandidateSummary");
  if (!output) return;
  try { output.textContent = customCandidateSummary(customInputParams(selectedTask()?.params)); }
  catch (error) { output.textContent = error.message; }
}

function renderCustomGeneral(p, escapeHtml) {
  let text;
  try {
    const names = customCandidates(p);
    // Joining literal delimiters in a native array would create extra candidates.
    text = names.some(name => /[,，;；]/.test(name)) || names[0]?.startsWith("[")
      ? JSON.stringify(names) : names.join(", ");
  } catch {
    return `<p class="formNote">原有候选格式无效，请在高级设置中修正 task_names。</p>${renderCustomSummary(p, escapeHtml)}`;
  }
  return `
    <div class="maaParams wideForm">
      <label for="paramCustomTaskNames">候选任务名</label>
      <textarea class="wideInput" rows="2" id="paramCustomTaskNames" placeholder="TaskA, TaskB" aria-describedby="customCandidateSummary">${escapeHtml(text)}</textarea>
      ${renderCustomSummary(p, escapeHtml)}
      <p class="formNote">用中英文逗号或分号分隔，也可以粘贴 JSON 字符串数组。所有名称都须存在。只执行首个匹配项和它的后续步骤。若要连续运行，请添加多条自定义任务。</p>
    </div>
  `;
}

function collectCustomParams(previous) {
  if (!$("paramCustomTaskNames") && !$("taskParamsInput")) return previous;
  const p = customInputParams(previous);
  if ($("taskParamsInput") && Object.hasOwn(p, "sequential") && p.sequential !== false) {
    throw new Error(customCandidateSummary(p));
  }
  p.task_names = customCandidates(p);
  delete p.custom_tasks;
  return p;
}
