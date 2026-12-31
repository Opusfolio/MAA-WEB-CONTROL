let runRequestPending = false;
let stopRequestPending = false;
let battleStopPending = false;

async function runProfile() {
  if (isRunnerBusy() || runRequestPending || !state.profile) return;
  const generation = checkRunnerStart();
  if (typeof manualQueueActive === "function" && manualQueueActive()) return openManualQueue({ preview: true });
  runRequestPending = true;
  syncRunnerControls();
  try {
    const session = profileSession;
    checkProfileSession(session);
    const saved = await saveProfile();
    if (isRunnerBusy() || saved !== state.profile) throw new Error("配置或运行状态已变化，请重新核对。");
    checkRunnerStart(generation);
    await profileRequest(session, `${profileUrl(session.name)}/run`, { method: "POST" });
    await refreshStatus();
  } finally {
    runRequestPending = false;
    syncRunnerControls();
  }
}

async function stopAfterBattle() {
  const offer = state.battleStop;
  if (state.runnerState !== "Running" || !state.runnerStatusReady || !offer || offer.waiting ||
      battleStopPending || stopRequestPending) return;
  battleStopPending = true;
  syncRunnerControls();
  try {
    await api("/api/stop-after-battle", {
      method: "POST", redirect: "error", body: JSON.stringify({ run_id: offer.run_id, battle_id: offer.battle_id })
    });
  } finally {
    try { await refreshRunnerStatus(); } finally {
      battleStopPending = false;
      syncRunnerControls();
    }
  }
}

async function stopRun() {
  if (!isRunnerBusy() || stopRequestPending) return;
  stopRequestPending = true;
  syncRunnerControls();
  try {
    await api("/api/stop", { method: "POST" });
    await refreshStatus();
  } finally {
    stopRequestPending = false;
    syncRunnerControls();
  }
}

function isRunnerBusy(value = state.runnerState) {
  return BUSY_RUNNER_STATES.has(value);
}

function syncRunnerControls() {
  if (typeof syncStageStock === "function") syncStageStock();
  if (typeof syncMaterialPlanner === "function") syncMaterialPlanner();
  const runButton = $("runButton");
  const busy = isRunnerBusy();
  const waitButton = $("battleStopButton");
  if (waitButton) {
    const offer = state.runnerState === "Running" && state.runnerStatusReady && state.battleStop;
    waitButton.hidden = !offer;
    waitButton.disabled = !offer || offer.waiting || battleStopPending || stopRequestPending;
    waitButton.textContent = offer?.waiting ? "等待战斗结束 · 最多 10 分钟" : "战斗后停止";
  }
  if (runButton) {
    runButton.classList.toggle("stopStart", busy);
    runButton.disabled = stopRequestPending || state.runnerState === "Stopping" ||
      (!busy && (runRequestPending || runnerStartBlocked()));
    const normalText = typeof manualQueueActive === "function" && manualQueueActive() ? "核对手动队列" : "Link Start!";
    const startText = state.runReview ? "等待复核" : (runnerStartBlocked() ? "等待状态确认" : normalText);
    runButton.textContent = state.runnerState === "Stopping" ? "停止中" : (busy ? (state.battleStop ? "立即停止" : "停止") : startText);
  }
  renderRunReview();
  if (typeof syncManualQueue === "function") syncManualQueue();
  syncProfileEditingControls();
  if (typeof syncSettingsEditingLock === "function") syncSettingsEditingLock();
}
