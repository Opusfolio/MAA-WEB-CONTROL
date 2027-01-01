// A start waiting on a profile save or approval must not cross an execution hold,
// even if another tab has already acknowledged it by the time the wait ends.
let runnerStartGeneration = 0;

function runnerStartBlocked() {
  return typeof state !== "undefined" && Boolean(state.runReview || state.reviewPending ||
    state.runnerStatusReady === false || state.runnerStartToken === null);
}

function checkRunnerStart(generation = runnerStartGeneration) {
  if (runnerStartBlocked()) {
    throw new Error(state.runReview ? "新任务已暂停，请先到一键长草复核上次执行。" : "运行状态未确认，请先刷新状态。");
  }
  if (generation !== runnerStartGeneration) throw new Error("等待期间执行保护状态已变化，请核查后重新启动。");
  return generation;
}

async function api(path, options = {}, onResponse = null) {
  // Include single-task, tool and copilot starts, but never gate stop, preview or editing.
  const start = options.method === "POST" && /^\/api\/(?:run|queue\/manual\/run|profiles\/[^/]+\/run|tools\/run|copilot\/(?:start|run))\/?(?:\?.*)?$/.test(path);
  const generation = start && checkRunnerStart();
  const headers = { "Content-Type": "application/json", ...options.headers };
  if (start && typeof state !== "undefined" && state.runnerStartToken) {
    headers["X-MAA-Start-Token"] = state.runnerStartToken;
  }
  const lostResponse = error => {
    if (!start) throw error;
    reconcileRunnerStart();
    throw new Error("启动请求的结果未确认，任务可能已开始。请核查运行状态，未自动重发。");
  };
  const { beforeStart, ...transport } = options;
  const send = () => {
    if (start) beforeStart?.(); // Also recheck a manual plan before a 428 retry.
    return fetch(appUrl(path), { ...transport, headers, ...(start ? { redirect: "error" } : {}) }).catch(lostResponse);
  };
  let response = await send();
  // Challenges are bound to this exact request and are never saved with profiles.
  if (response.status === 428 && start) {
    const { detail } = await response.json().catch(lostResponse);
    checkRunnerStart(generation);
    if (!detail?.confirmation || !window.confirm(`${detail.message}\n\n仅批准本次执行？`)) {
      throw new Error("已取消高风险操作，未执行任务。");
    }
    checkRunnerStart(generation);
    headers["X-MAA-Confirmation"] = detail.confirmation;
    response = await send();
    if (response.status === 428) throw new Error("确认已失效或配置已变化，请重新检查后启动。");
  }
  if (response.status === 401 && typeof promptForAccess === "function") promptForAccess();
  if (!response.ok) {
    if (start && (response.status === 409 || response.status >= 500)) reconcileRunnerStart();
    const error = new Error(await response.text() || response.statusText);
    error.status = response.status;
    throw error;
  }
  const data = await response.json().catch(lostResponse);
  if (onResponse) onResponse(response);
  return data;
}

function statusMessage(status, unavailableText) {
  if (status?.message) return status.message;
  return status?.available ? "可用" : unavailableText;
}

let refreshStatusTimer = null;

function scheduleRefreshStatus() {
  if (refreshStatusTimer) return;
  refreshStatusTimer = setTimeout(() => {
    refreshStatusTimer = null;
    refreshStatus().catch(showError);
  }, 600);
}

let runnerStatusRequest = 0;
let adbStatusRequest = 0;
let refreshAfterReview = false;
let settleTimer = null;

function invalidateRunnerStatus() {
  ++runnerStartGeneration;
  state.runnerStatusReady = false;
  state.runnerStatusUnavailable = true;
  syncRunnerControls();
  if (typeof syncCopilotRunState === "function") syncCopilotRunState(state.runnerState);
}

function reconcileRunnerStart() {
  // The POST may already have reached the runner. Invalidate the previous idle
  // display and read only status, even if the interrupted POST was a 428 approval.
  invalidateRunnerStatus();
  refreshRunnerStatus().catch(showError);
}

function applyRunnerStatus(status) {
  // Older servers may omit review, but a missing field cannot clear a known hold.
  if (typeof status?.state !== "string" || !status.state || (state.runReview && !Object.hasOwn(status, "review")) ||
      (state.runnerStartToken !== undefined && !Object.hasOwn(status, "start_token")) ||
      (status.start_token != null && (typeof status.start_token !== "string" || !/^[0-9a-f]{32}$/.test(status.start_token))) ||
      (status.review != null && typeof status.review !== "object")) {
    throw new Error("运行状态不完整，请刷新状态后再核查。");
  }
  state.runnerStatusReady = true;
  state.runnerStatusUnavailable = false;
  if ((status.review && !state.runReview) || state.runnerStartToken !== status.start_token) ++runnerStartGeneration;
  state.runnerStartToken = status.start_token;
  state.runReview = status.review ?? null;
  state.runnerState = status.state;
  state.durationRemaining = !status.review && !status.copilot && ["Running","AppendingTasks","Connecting","Stopping"].includes(status.state) &&
    typeof status.run_id === "string" && /^[0-9a-f]{32}$/.test(status.run_id) && Number.isInteger(status.duration_remaining_seconds) &&
    status.duration_remaining_seconds >= 0 && status.duration_remaining_seconds <= 11451 * 60
    ? status.duration_remaining_seconds : null;
  state.battleStop = status.state === "Running" && !status.review &&
      typeof status.run_id === "string" && /^[0-9a-f]{32}$/.test(status.run_id) &&
      typeof status.battle_stop?.battle_id === "string" && /^[0-9a-f]{32}$/.test(status.battle_stop.battle_id) &&
      typeof status.battle_stop.waiting === "boolean"
    ? { run_id: status.run_id, battle_id: status.battle_stop.battle_id, waiting: status.battle_stop.waiting } : null;
  if (typeof notifyRunMonitor === "function") notifyRunMonitor(status);
  state.runnerCopilotRunId = status.copilot === true && typeof status.run_id === "string" && /^[0-9a-f]{32}$/.test(status.run_id) ? status.run_id : "";
  const stateLabel = status.state === "Partial" ? "部分完成" : status.state;
  setText("runnerState", stateLabel);
  setText("sideRunnerState", stateLabel);
  setText("taskProgress", `${status.appended_tasks} / ${status.total_tasks}`);
  setText("sideTaskProgress", `${status.appended_tasks} / ${status.total_tasks}`);
  syncRunnerControls();
  const listChanged = typeof applyCopilotProgress === "function" && applyCopilotProgress(status);
  if (typeof syncCopilotRunState === "function") syncCopilotRunState(state.runnerState, true, listChanged);
  if (status.progression_cleanup && typeof syncProgressionCleanup === "function") {
    syncProgressionCleanup(status).catch(showError);
  }
  // A terminal task-chain event may precede cleanup or a long post-action.
  if (state.runnerStartToken === null && !state.runReview && !isRunnerBusy() && !settleTimer) {
    settleTimer = setTimeout(() => {
      settleTimer = null;
      if (state.runnerStartToken === null && !state.runReview) refreshRunnerStatus().catch(showError);
    }, 1500);
  }
}

async function refreshRunnerStatus() {
  if (state.reviewPending) {
    refreshAfterReview = true;
    return;
  }
  const request = ++runnerStatusRequest;
  try {
    const status = await api("/api/status", { cache: "no-store" });
    if (request === runnerStatusRequest) applyRunnerStatus(status);
  } catch (error) {
    if (request !== runnerStatusRequest) return;
    invalidateRunnerStatus();
    throw error;
  }
}

async function submitRunnerReview(id) {
  // Invalidate reads already on the wire. Coalesce event-driven reads until the
  // single POST has settled, then reconcile any intervening events or lost reply.
  if (state.reviewPending) return;
  ++runnerStatusRequest;
  state.reviewPending = true;
  syncRunnerControls();
  try {
    const status = await api("/api/runner/review", {
      method: "POST", redirect: "error", body: JSON.stringify({ id })
    });
    applyRunnerStatus(status);
  } catch (error) {
    state.runnerStatusReady = false;
    refreshAfterReview = true;
    throw error;
  } finally {
    state.reviewPending = false;
    syncRunnerControls();
    if (refreshAfterReview) {
      refreshAfterReview = false;
      await refreshRunnerStatus();
    }
  }
}

async function refreshAdbStatus() {
  const request = ++adbStatusRequest;
  let message;
  try {
    message = statusMessage(await api("/api/adb/devices"), "未配置");
  } catch {
    message = "设备状态读取失败";
  }
  if (request !== adbStatusRequest) return;
  setText("adbStatus", message);
  setText("toolsAdbStatus", message);
}

async function refreshStatus() {
  // A slow or unavailable ADB endpoint must not delay the execution hold.
  await Promise.all([refreshRunnerStatus(), refreshAdbStatus()]);
}
