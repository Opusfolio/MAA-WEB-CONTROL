// Only this tab owns the frozen source and the short-lived overrides. Neither
// belongs in state.profile, the auto-save queue, localStorage or a schedule.
let manualSessionDraft = null;
let manualPanel = null;

function emptyManualDraft() {
  return { scope: "all", anchor: null, post_action: null, overrides: [] };
}

function manualQueueActive() {
  return Boolean(manualSessionDraft && manualSessionDraft.session === profileSession);
}

function rememberManual(panel, draft) {
  if (panel.session !== profileSession) return;
  const active = panel.fixed || draft.scope !== "all" || draft.overrides.length || draft.post_action || draft.duration_limit;
  manualSessionDraft = active ? {
    session: panel.session, fixed: panel.fixed, draft, tasks: JSON.stringify(panel.profile.tasks)
  } : null;
}

function remainingManualDraft(profile, draft) {
  // A successful submission consumes only adjustments in its submitted range,
  // even if some of those rows will be skipped by a weekly plan or the core.
  const start = profile.tasks.findIndex(t => t.id === draft.anchor);
  const ids = new Set(profile.tasks.filter((_, i) => draft.scope === "all" ||
    (draft.scope === "single" ? i === start : i >= start)).map(t => t.id));
  return { ...emptyManualDraft(), overrides: draft.overrides.filter(row => !ids.has(row.id)) };
}

function clearManualSession() {
  manualSessionDraft = null;
  if (manualPanel) dismissManual(manualPanel);
}

function manualMessage(text, error = false) {
  const status = $("manualStatus");
  status.textContent = text;
  status.classList.toggle("err", error);
}

function invalidateManual(panel) {
  panel.request?.abort();
  panel.request = null;
  panel.review = null;
  panel.invalidRow?.classList.remove("manualInvalid");
  panel.invalidRow = null;
  $("manualResult").replaceChildren();
  manualMessage("调整只影响手动执行，请先校验本次队列。");
}

function syncManualQueue() {
  const button = $("manualQueueButton");
  if (!button) return;
  const selected = manualQueueActive() ? manualSessionDraft : null;
  const seconds = state.durationRemaining;
  $("manualQueueBadge").textContent = state.runnerStatusReady && isRunnerBusy() && Number.isInteger(seconds)
    ? (seconds ? `本轮余约 ${Math.ceil(seconds/60)} 分` : "本轮已到时")
    : selected?.fixed ? "已固定" : (selected ? "有临时调整" : "仅本次调整");
  button.classList.toggle("active", Boolean(selected));
  button.disabled = !state.profile || runRequestPending;
  const panel = manualPanel;
  if (!panel) return;
  const { saving, review } = panel;
  if (review && !saving && review.generation !== runnerStartGeneration) {
    invalidateManual(panel);
    manualMessage("运行状态已改变，请重新校验。", true);
  }
  $("manualForm").inert = saving;
  for (const id of ["manualClose", "manualPin", "manualUpdate", "manualReset"]) $(id).disabled = saving;
  $("manualPreview").disabled = saving || Boolean(panel.request);
  $("manualStart").disabled = !panel.review?.ready || runRequestPending || isRunnerBusy() || runnerStartBlocked()
    || !state.runnerStartToken || saving;
}

function showManualForm(panel, draft) {
  const form = $("manualForm");
  form.innerHTML = manualFormMarkup(panel.profile, draft);
  syncManualForm(form, panel.profile);
  const pinned = Boolean(panel.fixed);
  $("manualSourceLabel").textContent = `${panel.session.name} · ${pinned ? "已固定" : "跟随本页配置"}`;
  $("manualPin").textContent = pinned ? "改回跟随" : "固定当前队列";
  $("manualUpdate").hidden = !pinned;
  $("manualSourceHint").textContent = pinned
    ? `固定副本可重复使用，执行后仍保留。${JSON.stringify(state.profile) === JSON.stringify(panel.profile)
      ? "" : "本页配置与固定副本不同。"}日期、库存和后置动作不随队列固定。`
    : "使用本页已应用的编辑。原编辑器的自动保存照常进行。";
  invalidateManual(panel);
  $("manualBody").scrollTop = 0;
  syncManualQueue();
}

function changeManualSource(action) {
  const panel = manualPanel;
  if (!panel || panel.saving) return;
  try {
    const pin = action === "pin" && !panel.fixed;
    const draft = pin ? readManualForm($("manualForm")) : emptyManualDraft();
    if (!pin && !window.confirm("此操作将清除本页的临时调整，恢复来源中的用药、源石等设置。是否继续？")) return;
    if (action !== "reset") {
      if (!pin) panel.profile = cloneObject(state.profile);
      panel.fixed = pin || action === "update" ? panel.profile : null;
    }
    showManualForm(panel, draft);
  } catch (error) { manualMessage(error.message, true); }
}

function dismissManual(panel) {
  if (panel !== manualPanel) return;
  manualPanel = null;
  invalidateManual(panel);
  $("manualForm").replaceChildren();
  $("manualQueueDialog").close();
  syncRunnerControls();
  if (state.currentView === "basement" && !$("profileConflictDialog").open) $("manualQueueButton").focus();
}

function closeManual() {
  const panel = manualPanel;
  if (!panel || panel.saving) return;
  try {
    rememberManual(panel, readManualForm($("manualForm")));
  } catch (error) {
    manualMessage(error.message, true);
    if (!window.confirm("有无效输入。放弃这次打开面板后的修改并关闭？")) return;
  }
  dismissManual(panel);
}

function openManualQueue({ scope, index, preview = false } = {}) {
  if (manualPanel || runRequestPending || !state.profile || state.currentView !== "basement") return;
  try {
    const session = profileSession;
    checkProfileSession(session);
    const selected = manualQueueActive() ? manualSessionDraft : null;
    const fixed = selected?.fixed || null;
    const profile = fixed || cloneObject(state.profile);
    let draft = selected ? cloneObject(selected.draft) : emptyManualDraft();
    if (!fixed && selected && selected.tasks !== JSON.stringify(profile.tasks)) {
      // Never transfer a temporary allowance to a renamed/reused task id.
      if (!window.confirm("队列已编辑。清除旧临时调整，改用本页最新任务和资源设置？取消不会启动。")) return;
      draft = emptyManualDraft();
      manualSessionDraft = null;
    }
    if (scope) {
      const row = state.profile.tasks[index];
      if (!row || !profile.tasks.some(t => t.id === row.id && t.type === row.type)) {
        throw new Error("固定队列中找不到该任务，请在手动队列中重新选择范围。");
      }
      draft = { ...draft, scope, anchor: row.id };
    }
    manualPanel = { session, fixed, profile, version: profileEditVersion, saving: false };
    showManualForm(manualPanel, draft);
    $("manualQueueDialog").showModal();
    if (preview) return previewManual();
  } catch (error) {
    if (manualPanel) dismissManual(manualPanel);
    showError(error);
  }
}

function manualBody(panel) {
  if (panel !== manualPanel || !$("manualQueueDialog").open || state.currentView !== "basement"
      || panel.version !== profileEditVersion || panel.session !== profileSession || panel.session.conflict
      || (!panel.fixed && JSON.stringify(panel.profile) !== JSON.stringify(state.profile))) {
    throw new Error("配置已变化，请关闭并重新核对手动队列。");
  }
  return JSON.stringify({ profile: panel.profile, ...readManualForm($("manualForm")) });
}

function manualProblem(error) {
  if (error.status === 400 || error.status === 409) {
    try {
      const data = JSON.parse(error.message);
      if (typeof data?.detail === "string") return data;
    } catch { /* no raw response text */ }
  }
}

function manualError(error) {
  const problem = manualProblem(error);
  if (problem) return problem.detail;
  if (error.status === 404) return "服务端不支持手动队列，请先更新服务。";
  if (error.status) return `手动队列请求失败（HTTP ${error.status}），请先核实状态。`;
  return error.message || "操作未完成，请重新核对。";
}

async function previewManual() {
  const panel = manualPanel;
  if (!panel || panel.saving || panel.request) return;
  invalidateManual(panel);
  const request = panel.request = new AbortController();
  manualMessage("正在校验手动队列…");
  syncManualQueue();
  try {
    if (panel.session.deferred) {
      manualMessage("正在等待已有配置自动保存…");
      const sent = await panel.session.deferred.done;
      if (panel.request !== request) return;
      if (!sent) throw new Error("配置保存已取消或未完成，请核对配置后重试。");
    }
    if (panel.session.pending) await panel.session.pending;
    if (panel.request !== request) return;
    const body = manualBody(panel);
    const tag = panel.session.tag;
    const generation = runnerStartGeneration;
    function current() {
      if (panel.request !== request) return false;
      if (manualBody(panel) !== body || tag !== panel.session.tag || generation !== runnerStartGeneration) {
        throw new Error("校验期间配置或状态已变化，请重新校验。");
      }
      return true;
    }
    let result;
    try {
      result = await profileRequest(panel.session, "/api/queue/manual/preview", {
        method: "POST", redirect: "error", cache: "no-store", signal: request.signal, body
      });
    } catch (error) {
      const problem = error.status === 400 && manualProblem(error);
      if (!problem || !current()) throw error;
      const row = queueProblemRow(panel.profile, problem.task_position);
      if (!row) throw error;
      const section = $("manualForm").querySelector(`[data-manual-row="${row.index}"]`);
      if (!section || section.dataset.manualId !== row.id) throw error;
      panel.invalidRow = section;
      section.classList.add("manualInvalid");
      manualMessage(`${row.title}：${problem.detail}`, true);
      section.querySelector('[data-manual-field="enabled"]').focus({ preventScroll: true });
      section.scrollIntoView({ block: "start" });
      return;
    }
    if (!current()) return;
    if (!/^[a-f0-9]{64}$/.test(result?.plan_id) || typeof result.can_run !== "boolean"
        || !Array.isArray(result.changes) || !result.changes.every(line => typeof line === "string")) {
      throw new Error("校验结果不完整，请重新核对。");
    }
    const data = result.preview;
    const markup = queuePreviewMarkup(data);
    const target = $("manualResult");
    const requestData = JSON.parse(body);
    const limit = requestData.duration_limit ?? requestData.profile.duration_limit;
    const allowPost = limit?.execute_post_actions && requestData.post_action !== "none";
    const summary = `游戏日 ${data.game_day} · ${data.client_type} · 完成后：${data.post_action}` +
      (limit ? ` · ${requestData.duration_limit ? "仅本次" : "沿用配置"} ${limit.minutes} 分钟，到点${allowPost ? "按条件执行后置动作" : "无后置动作"}` : "");
    target.innerHTML = `<h3>本次调整</h3><p>${escapeHtml(summary)}</p>
      <ul>${result.changes.map(line => `<li>${escapeHtml(line)}</li>`).join("")}</ul>${markup}`;
    const ready = result.can_run && data.rows.some(r => r.status !== "skipped");
    const fightIds = new Set(data.rows.filter(row => row.type === "Fight" && row.status !== "skipped").map(row => row.id));
    panel.review = { body, tag, generation, ready, id: result.plan_id, summary, fightIds,
      count: data.rows.filter(r => r.status !== "skipped").length, budget: data.budget };
    manualMessage(!ready ? "没有可执行的任务。" : runnerStartBlocked() || isRunnerBusy() || !state.runnerStartToken
      ? "仅校验，当前不能启动。请先核查运行状态。" : "请核对范围、消耗和后置动作，确认后才会启动。");
    target.focus({ preventScroll: true });
    target.scrollIntoView({ block: "start" });
  } catch (error) {
    if (panel.request === request) manualMessage(manualError(error), true);
  } finally {
    if (panel.request === request) { panel.request = null; syncManualQueue(); }
  }
}

async function startManual() {
  const panel = manualPanel;
  const review = panel?.review;
  if (!review?.ready || panel.saving || runRequestPending || isRunnerBusy() || !state.runnerStartToken) return;
  const verify = () => {
    checkRunnerStart(review.generation);
    if (panel.review !== review || manualBody(panel) !== review.body || panel.session.tag !== review.tag
         || panel.session.pending || panel.session.deferred || isRunnerBusy()) throw new Error("配置或状态已变化，请重新校验。");
  };
  try {
    verify();
    const { budget, summary, count } = review;
    const request = JSON.parse(review.body);
    const drops = request.overrides.filter(change => review.fightIds.has(change.id) && (change.target_stock || change.drop_targets));
    const warning = drops.length ? `\n${drops.length} 项将替换或清空原材料停止条件，可能增加消耗。` : "";
    if (!window.confirm(`启动${panel.fixed ? "固定" : "手动"}队列「${panel.session.name}」？\n${summary}\n预计或条件执行 ${count} 项。普通药最多 ${budget.medicine} 瓶，源石最多 ${budget.stone} 颗。${budget.expiring ? "另含临期药。" : ""}${budget.unknown ? "部分消耗未知。" : ""}${warning}\n请先核实设备及游戏账号。`)) return;
    verify();
    panel.saving = runRequestPending = true;
    syncRunnerControls();
    manualMessage("正在提交，若断线请核查运行状态，不要重复启动。");
    const status = await profileRequest(panel.session, "/api/queue/manual/run", {
      method: "POST", body: JSON.stringify({ ...request, plan_id: review.id }),
      signal: globalThis.AbortSignal?.timeout?.(60000), beforeStart: verify
    });
    if (!/^[0-9a-f]{32}$/.test(status?.run_id) || status.current_profile !== panel.session.name) {
      reconcileRunnerStart();
      throw new Error("启动结果未确认，请查看状态与执行日志，不要重复提交。");
    }
    rememberManual(panel, remainingManualDraft(panel.profile, request));
    dismissManual(panel);
    await refreshRunnerStatus().catch(showError);
  } catch (error) {
    if (manualPanel === panel) {
      invalidateManual(panel);
      manualMessage(manualError(error), true);
    } else showError(error);
  } finally {
    if (panel.saving) panel.saving = runRequestPending = false;
    syncRunnerControls();
  }
}

function wireManualQueue() {
  const dialog = $("manualQueueDialog");
  if (!dialog?.showModal || typeof manualFormMarkup !== "function") return;
  $("manualQueueButton").hidden = false;
  $("manualQueueButton").addEventListener("click", () => openManualQueue());
  $("manualClose").addEventListener("click", closeManual);
  dialog.addEventListener("cancel", event => { event.preventDefault(); closeManual(); });
  for (const name of ["Pin", "Update", "Reset"]) {
    $("manual" + name).addEventListener("click", () => changeManualSource(name.toLowerCase()));
  }
  const form = $("manualForm");
  const changed = event => {
    if (!manualPanel || manualPanel.saving) return;
    if (event?.type === "change" && event.target.dataset.manualField === "pickDrop") pickManualDrop(event.target);
    invalidateManual(manualPanel);
    syncManualForm(form, manualPanel.profile);
    syncManualQueue();
  };
  for (const type of ["input", "change"]) form.addEventListener(type, changed);
  form.addEventListener("click", event => {
    const button = event.target.closest("[data-manual-series], [data-budget-apply]");
    if (!button || button.disabled || !manualPanel || manualPanel.saving) return;
    const row = button.closest("[data-manual-row]");
    const item = manualSelection(form).rows.find(entry => entry.row === row);
    if (Object.hasOwn(button.dataset, "budgetApply")) {
      if (item && applyManualBudget(item, manualPanel.profile)) changed();
      return;
    }
    const context = manualSeriesContext(item, manualPanel.profile);
    if (context && typeof editFightSeries === "function" && editFightSeries(button, context)) changed();
  });
  $("manualPreview").addEventListener("click", previewManual);
  $("manualStart").addEventListener("click", startManual);
}
