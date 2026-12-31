const RUN_REVIEW_REASONS = {
  interrupted: "上次执行中断，结果未确认。",
  disconnected: "执行期间设备连接中断，结果未确认。",
  battle_offline: "战斗后掉线，结算未确认。请返回游戏核对掉落、理智和药石消耗，确认无误后再解除保护。不会自动重试。",
  game_offline: "游戏掉线，任务进度未确认。请检查游戏登录状态，核对已执行的任务和消耗后再解除保护。不会自动重试。",
  missing_receipt: "未收到完整的任务回执。",
  gpu_device_removed: "GPU 推理设备失效，剩余任务已中止。请核查驱动和本轮消耗。",
  out_of_memory: "核心内存不足，剩余任务已中止。请核查主机内存、容器限制和本轮消耗。",
  resource_mismatch: "任务节点未定义或仓库模板加载失败。请先核对本轮消耗，暂停相关定时任务。解除保护后检查自定义任务名，或在更新设置中核对核心与资源版本，再手动运行。",
  stop_failed: "未能确认任务已停止。",
  timeout: "任务超时，结果未确认。",
  storage_error: "执行记录读写失败，无法核实结果。",
  cancelled: "执行被取消，结果未确认。",
  unknown: "上次执行结果未确认。"
};

function renderRunnerConnection() {
  if (typeof syncQuickStatus === "function") syncQuickStatus();
  const hints = [];
  if (state.eventsDisconnected) hints.push("网页事件连接中断，正在重连。服务器上的任务可能仍在运行，不会自动重发启动请求。");
  if (state.runnerStatusUnavailable) hints.push("暂时无法读取运行状态，显示的是上次已知状态。请刷新后再启动。");
  $("eventConnectionWarning").hidden = !hints.length;
  const hint = $("runnerConnectionHint");
  const message = hints.join(" ");
  if (hint.textContent !== message) hint.textContent = message;
}

function reviewWaitMessage(review) {
  if (state.reviewPending) return "正在提交复核，请勿重复操作。";
  if (state.runnerStatusReady === false) return "尚未确认最新状态，请刷新状态后再核查。";
  if (typeof review.id !== "string" || !/^[0-9a-f]{32}$/.test(review.id)) return "复核标识无效，请刷新状态。";
  if (review.can_acknowledge !== true || isRunnerBusy()) {
    if (review.reason === "gpu_device_removed") return "请重启 Web 服务并刷新页面，然后核对任务结果。可在性能设置中运行 OCR 自检。";
    return "暂不能解除。请等待任务停止或维护结束后刷新状态；如仍无法解除，请先检查服务是否需要重启。";
  }
  return "";
}

function syncSingleRunControl() {
  const once = document.querySelector('[data-task-context-action="runOnce"]');
  if (once) setLockDisabled(once, runnerStartBlocked());
}

function renderRunReview() {
  renderRunnerConnection();
  syncSingleRunControl();
  const review = state.runReview;
  $("runReviewPanel").hidden = !review;
  if (!review) return;
  const reason = Object.hasOwn(RUN_REVIEW_REASONS, review.reason) ? RUN_REVIEW_REASONS[review.reason] : RUN_REVIEW_REASONS.unknown;
  const label = $("runReviewReason");
  if (label.textContent !== reason) label.textContent = reason;
  const since = typeof review.since === "string" ? Date.parse(review.since) : NaN;
  const time = $("runReviewSince");
  time.dateTime = Number.isFinite(since) ? new Date(since).toISOString() : "";
  time.textContent = time.dateTime ? `记录时间：${time.dateTime.slice(0, 19).replace("T", " ")} UTC` : "";
  const wait = reviewWaitMessage(review);
  const note = $("runReviewWait");
  note.hidden = !wait;
  if (note.textContent !== wait) note.textContent = wait;
  $("runReviewAcknowledge").disabled = Boolean(wait);
  $("runReviewRefresh").disabled = Boolean(state.reviewPending);
}

async function acknowledgeRunReview() {
  const review = state.runReview;
  if (!review || reviewWaitMessage(review)) return;
  if (!window.confirm("已核查设备、游戏内任务进度和资源消耗，确认可以解除保护？\n\n解除后允许新任务启动，包括之后到期的定时任务。不会重试、续跑上次任务或触发其后置动作。")) return;
  if (review !== state.runReview || reviewWaitMessage(review)) return;
  try {
    await submitRunnerReview(review.id);
    if (!state.runReview) showNotice("执行保护已解除，未重试或续跑上次任务。", "success");
  } catch (error) {
    if (error.status !== 409) throw error;
    showNotice("复核状态已变化，已重新读取。未重发确认，请重新核查。", "warning");
  }
}

function wireRunReview() {
  state.runnerStatusReady = false;
  $("runReviewAcknowledge").addEventListener("click", () => acknowledgeRunReview().catch(showError));
  for (const id of ["runReviewRefresh", "runnerConnectionRefresh"]) {
    $(id).addEventListener("click", () => refreshRunnerStatus().catch(showError));
  }
  // The context menu is created on demand by the task list's own listener.
  document.addEventListener("contextmenu", syncSingleRunControl);
}
