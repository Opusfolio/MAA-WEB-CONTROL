// 与快照编辑共享保存顺序，但预览本身从不入写队列。只允许一个在途读取。
let timerForecast = null;

function resetForecastView(message, detail = false) {
  $("timerForecastBack").hidden = !detail;
  $("timerForecastTitle").textContent = detail ? "预计队列" : "未来七天";
  $("timerForecastFilter").hidden = true;
  $("timerForecastBody").scrollTop = 0;
  $("timerForecastWarning").textContent = "";
  $("timerForecastStatus").textContent = message;
  $("timerForecastResult").replaceChildren();
}

function discardTimerForecast() {
  const panel = timerForecast;
  timerForecast = null;
  panel?.controller?.abort();
  if (panel) clearTimeout(panel.alarm);
}

function invalidateTimerForecast(message) {
  if (typeof invalidateMonitorForecast === "function") invalidateMonitorForecast(message);
  // 等待自身保存时也可能收到 config.updated；此时尚无任何预览可失效。
  if (!timerForecast || timerForecast.revision === undefined) return;
  discardTimerForecast();
  resetForecastView(message);
  if ($("timerForecastDialog").open) $("timerForecastRefresh").focus({ preventScroll: true });
}

function forecastCurrent(panel, controller = panel?.controller) {
  if (!panel || timerForecast !== panel || !$("timerForecastDialog").open || controller !== panel.controller) return false;
  if (state.currentView === "settings" && !schedulerLegacy && !schedulerEditingBlocked() && !schedulerSnapshotSaving
      && !schedulerValidationMessage && panel.save === schedulerSave && panel.request === schedulerRequest
      && panel.revision === schedulerRevision && panel.bindings === schedulerBindings && schedulerSavedInputs === schedulerInputs()
      && panel.postAction === JSON.stringify(currentPostActionPayload())) return true;
  invalidateTimerForecast("定时设置已变化或未保存。请关闭后核对设置，再重新预览。");
  return false;
}

function forecastWarning(panel) {
  const warnings = [];
  if (panel.plan.blocked || state.runReview) warnings.push("执行保护已开启，未解除时定时会跳过，不补跑。");
  if (state.eventsDisconnected) warnings.push("事件连接已断开，结果仅代表本次读取。");
  if (panel.aged) warnings.push("列表已打开超过一分钟，时间或队列可能已变化，请刷新。");
  const warning = $("timerForecastWarning"), text = warnings.join(" ");
  if (warning.textContent !== text) warning.textContent = text;
}

function syncTimerForecast() {
  const panel = timerForecast;
  if (panel?.revision !== undefined && forecastCurrent(panel) && panel.plan) forecastWarning(panel);
}

function showForecastWeek(panel, back = false) {
  if (!forecastCurrent(panel) || !panel.plan) return;
  panel.controller?.abort();
  panel.controller = null;
  const row = panel.row;
  panel.row = null;
  const { status, html } = forecastWeekView(panel.plan, panel.filtered);
  resetForecastView(status);
  forecastWarning(panel);
  const filter = $("timerForecastFilter");
  filter.hidden = !panel.plan.rows.length;
  filter.setAttribute("aria-pressed", String(panel.filtered));
  $("timerForecastResult").innerHTML = html;
  if (back) {
    $("timerForecastBody").scrollTop = panel.scroll;
    $("timerForecastResult").querySelector(`[data-forecast-check="${row}"]`)?.focus({ preventScroll: true });
  }
}

async function readForecastPage(panel, row = null) {
  if (!forecastCurrent(panel)) return;
  const detail = row !== null;
  const candidate = panel.plan?.rows[row];
  let url = `/api/scheduler/forecast?revision=${panel.revision}`;
  let slot, at;
  if (detail) {
    if (panel.row !== null || candidate?.status !== "candidate") return;
    slot = panel.plan.byIndex.get(candidate.slot_index);
    at = candidate.scheduled_at + candidate.offset;
    url = `/api/scheduler/forecast/${slot.slot_index}?revision=${panel.revision}&at=${encodeURIComponent(at)}`;
    panel.row = row;
    panel.scroll = $("timerForecastBody").scrollTop;
    resetForecastView("正在按预计触发时刻核对队列…", true);
    $("timerForecastBack").focus({ preventScroll: true });
  }
  const controller = panel.controller = new AbortController();
  try {
    const data = await api(url, { cache: "no-store", redirect: "error", signal: controller.signal });
    if (!forecastCurrent(panel, controller)) return;
    if (!detail) {
      panel.plan = readTimerForecast(data, panel.revision);
      panel.alarm = setTimeout(() => {
        if (!forecastCurrent(panel)) return;
        panel.aged = true;
        forecastWarning(panel);
      }, 60000);
      showForecastWeek(panel);
    } else {
      const { status, html } = forecastQueueView(data, slot, at, panel.revision);
      panel.plan.blocked = data.blocked;
      forecastWarning(panel);
      $("timerForecastStatus").textContent = status;
      $("timerForecastResult").innerHTML = html;
    }
  } catch (error) {
    if (!forecastCurrent(panel, controller)) return;
    let message = "预览不可用或返回结果不完整，请刷新后重试。";
    if (error?.status === 409) message = detail ? "时刻已过、已占用或来源已变化，请刷新列表核对。"
      : "定时版本或记录已变化，请关闭后刷新定时配置。";
    if (error?.status === 400 && !detail) message = "预览最多支持 128 条启用的定时，不影响实际调度。";
    if ([404, 501].includes(error?.status)) message = "当前服务端不支持定时预览。";
    invalidateTimerForecast(message);
  }
}

async function refreshTimerForecast() {
  if (!$("timerForecastDialog").open) return;
  discardTimerForecast();
  resetForecastView("正在读取已保存的定时…");
  const panel = timerForecast = { save: schedulerSave, request: schedulerRequest, row: null, filtered: false };
  await panel.save;
  if (panel !== timerForecast) return;
  panel.revision = schedulerRevision;
  panel.bindings = schedulerBindings;
  panel.postAction = JSON.stringify(currentPostActionPayload());
  return readForecastPage(panel);
}

function openTimerForecast() {
  const dialog = $("timerForecastDialog");
  if (!dialog?.showModal || dialog.open || schedulerLegacy || schedulerEditingBlocked() || schedulerSnapshotSaving) return;
  dialog.showModal();
  return refreshTimerForecast();
}

function closeTimerForecast() {
  discardTimerForecast();
  resetForecastView("");
  const dialog = $("timerForecastDialog");
  if (dialog.open) dialog.close();
  const target = schedulerEditingBlocked() ? "[data-scheduler-refresh]" : "[data-timer-forecast]";
  if (state.currentView === "settings") document.querySelector(target)?.focus();
}

function wireTimerForecast() {
  const dialog = $("timerForecastDialog");
  $("timerForecastClose").addEventListener("click", closeTimerForecast);
  dialog.addEventListener("cancel", event => { event.preventDefault(); closeTimerForecast(); });
  dialog.addEventListener("close", () => { if (!dialog.open && timerForecast) closeTimerForecast(); });
  $("timerForecastRefresh").addEventListener("click", refreshTimerForecast);
  $("timerForecastBack").addEventListener("click", () => showForecastWeek(timerForecast, true));
  $("timerForecastFilter").addEventListener("click", () => {
    if (!timerForecast?.plan || timerForecast.row !== null) return;
    timerForecast.filtered = !timerForecast.filtered;
    showForecastWeek(timerForecast);
    if (timerForecast) $("timerForecastFilter").focus({ preventScroll: true });
  });
  $("timerForecastResult").addEventListener("click", event => {
    const button = event.target.closest("[data-forecast-check]");
    if (button) return readForecastPage(timerForecast, Number(button.dataset.forecastCheck));
  });
}
