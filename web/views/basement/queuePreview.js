function queuePreviewProfile() {
  if (!state.profile) throw new Error("请先加载配置。");
  const original = state.profile;
  const profile = cloneObject(original);
  // 沿用真实运行的表单校验，只在同步采集期间操作副本。StartUp 还会同步设置，
  // StartUp / Fight 会调整控件；即使策略 JSON 解析失败也要还原，不能影响自动保存。
  const { clientType, touchMode } = SETTINGS_STATE;
  const update = $("auto_update_game");
  const updateState = update && { disabled: update.disabled, checked: update.checked };
  const warning = $("fightDropWarning");
  const hidden = warning?.hidden;
  const previousForm = typeof lastTaskForm === "undefined" ? undefined : lastTaskForm;
  try {
    state.profile = profile;
    collectTaskForm();
    return profile;
  } finally {
    state.profile = original;
    if (previousForm !== undefined) lastTaskForm = previousForm;
    Object.assign(SETTINGS_STATE, { clientType, touchMode });
    if (update) Object.assign(update, updateState);
    if (warning) warning.hidden = hidden;
  }
}

async function requestQueuePreview(profile, signal) {
  // 通用 api() 会对 428 弹出执行确认并重发；只读校验不接受挑战或重定向。
  const response = await fetch(appUrl("/api/queue/preview"), {
    method: "POST", mode: "same-origin", redirect: "error", cache: "no-store", signal,
    headers: { "Content-Type": "application/json" }, body: JSON.stringify({ profile })
  });
  if (response.status === 401) throw new Error("登录已过期，请刷新页面后重试。");
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 400 && typeof data?.detail === "string") {
      const error = new Error(data.detail);
      error.taskPosition = data.task_position;
      throw error;
    }
    throw new Error(`校验请求失败（HTTP ${response.status}）。`);
  }
  return data;
}

function queueProblemRow(profile, position) {
  if (!Number.isSafeInteger(position) || position < 1) return null;
  const task = profile?.tasks?.[position - 1];
  if (!task) return null;
  const name = String(task.name || task.type || "").replace(/\s+/g, " ").trim().slice(0, 60);
  return { index: position - 1, id: task.id, title: `第 ${position} 项${name ? "「" + name + "」" : ""}` };
}

function queuePreviewMarkup(data) {
  const { rows, warnings, risks, budget } = data || {};
  const labels = { ready: "预计执行", skipped: "跳过", conditional: "条件执行" };
  const strings = (items) => Array.isArray(items) && items.every((item) => typeof item === "string");
  const validRow = (row) => row && strings([row.id, row.name, row.type, row.detail, row.status])
    && Object.hasOwn(labels, row.status);
  // 不将缺失或未知的预算、风险等误报为零。
  if (!data || !strings([data.client_type, data.game_day, data.post_action]) || !strings(warnings) || !strings(risks)
      || !Array.isArray(rows) || !rows.every(validRow)
      || !budget || ![budget.medicine, budget.stone, budget.recruit].every((n) => Number.isSafeInteger(n) && n >= 0)
      || ![budget.expiring, budget.expedited, budget.shopping, budget.unlimited, budget.unknown].every((flag) => typeof flag === "boolean")) {
    throw new Error("校验结果不完整，请刷新页面后重试。");
  }

  const list = (items) => `<ul>${items.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul>`;
  const flag = (enabled) => enabled ? "已启用" : "未启用";
  const tasks = rows.map((row) => `<li>
    <div class="queuePreviewTask">
      <strong>${escapeHtml(row.name || row.id)}</strong>
      <span class="${row.status}">${labels[row.status]}</span>
    </div>
    <p class="queuePreviewMeta">${escapeHtml(row.type)} · ${escapeHtml(row.id)}</p>
    <p>${escapeHtml(row.detail)}</p>
  </li>`).join("");

  return `<section>
    <h3>资源预算 · 已知配置上限</h3>
    <dl>
      <div><dt>普通理智药</dt><dd>${budget.medicine} 瓶</dd></div>
      <div><dt>源石</dt><dd>${budget.stone} 颗</dd></div>
      <div><dt>公招</dt><dd>${budget.recruit} 次</dd></div>
      <div><dt>临期理智药</dt><dd>${flag(budget.expiring)}</dd></div>
      <div><dt>加急许可</dt><dd>${flag(budget.expedited)}</dd></div>
      <div><dt>信用购物</dt><dd>${flag(budget.shopping)}</dd></div>
    </dl>
    <p>以上不是实际消耗，运行时可能另有动态消耗。</p>
    ${budget.unlimited ? '<p class="queuePreviewWarning">部分作战没有常规次数上限。</p>' : ""}
    ${budget.unknown ? '<p class="queuePreviewWarning">部分消耗无法预估。</p>' : ""}
  </section>
  <section>
    <h3>风险提示</h3>
    ${risks.length ? `<div class="queuePreviewRisk">${list(risks)}</div>` : "<p>本次模拟未列出风险项。</p>"}
    <h3>提醒与未核实项</h3>
    <p>本次校验不连接设备，未核实游戏状态和实际库存。</p>
    ${warnings.length ? list(warnings) : ""}
  </section>
  <section>
    <h3>模拟队列 · ${rows.length} 项</h3>
    ${rows.length ? `<ol>${tasks}</ol>` : "<p>队列为空。</p>"}
  </section>`;
}

function wireQueuePreview() {
  const button = $("queuePreviewButton");
  const dialog = $("queuePreviewDialog");
  if (!button || !dialog?.showModal) return;
  const status = $("queuePreviewStatus");
  const result = $("queuePreviewResult");
  let active = null;

  function reset() {
    active?.abort();
    active = null;
    result.replaceChildren();
    status.className = "";
    status.textContent = "";
  }

  $("queuePreviewClose").addEventListener("click", () => dialog.close());
  // 原生 dialog 也支持 Esc / 系统返回键；旧的 close 事件可能在再次打开后才到达。
  dialog.addEventListener("close", () => { if (!dialog.open) reset(); });
  button.hidden = false;
  button.addEventListener("click", async () => {
    if (dialog.open || state.currentView !== "basement") return;
    if (typeof manualQueueActive === "function" && manualQueueActive()) return openManualQueue({ preview: true });
    reset();
    dialog.showModal();
    $("queuePreviewBody").scrollTop = 0;
    status.textContent = "正在校验当前队列…";
    const request = new AbortController();
    active = request;
    const source = () => JSON.stringify([
      state.currentView, state.selectedTask, state.settingMode, profileEditVersion, state.profile, state.postAction?.type
    ]);
    const initial = source();
    function current() {
      if (active !== request || !dialog.open) return false;
      if (source() === initial) return true;
      status.textContent = "配置已变化，请关闭后重新校验。";
      return false;
    }

    let profile;
    try {
      profile = queuePreviewProfile();
      const data = await requestQueuePreview(profile, request.signal);
      if (!current()) return;
      result.innerHTML = queuePreviewMarkup(data);
      status.textContent = `${profile.name} · 区服 ${data.client_type} · 游戏日 ${data.game_day} · 完成后：${data.post_action}`;
    } catch (error) {
      if (!current()) return;
      status.className = "err";
      status.textContent = error instanceof SyntaxError ? "请检查任务参数和策略 JSON 的格式。" : `无法校验队列：${error.message}`;
      const row = queueProblemRow(profile, error.taskPosition);
      if (!row || profile.tasks[row.index].enabled === false) return;
      status.textContent = `${row.title}：${error.message}`;
      const locate = document.createElement("button");
      locate.type = "button";
      locate.textContent = `定位第 ${error.taskPosition} 项`;
      locate.addEventListener("click", () => {
        if (!current()) return;
        if (isProfileEditingLocked()) {
          status.textContent = "当前配置不可编辑，请稍后重新校验。";
          return;
        }
        selectTaskIndex(row.index);
        dialog.close();
        const target = $("taskList").querySelector(`[data-task-select="${row.index}"]`);
        target?.focus({ preventScroll: true });
        target?.scrollIntoView({ block: "nearest" });
      });
      result.replaceChildren(locate);
    }
  });
}
