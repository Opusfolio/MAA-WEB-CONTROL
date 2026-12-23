let schedulerHistory = [];
let schedulerHistoryError = "";
let schedulerSave = Promise.resolve();

function timerWeekdays(timer) {
  return Array.isArray(timer.weekdays) ? TIMER_WEEKDAYS.filter((day) => timer.weekdays.includes(day)) : [...TIMER_WEEKDAYS];
}

function syncTimersToScheduler(target) {
  if (typeof api !== "function") return;
  if (target?.dataset.settingsFlag === "forceStart") {
    SETTINGS_STATE.timers.forEach((timer) => { timer.forceStart = SETTINGS_STATE.forceStart; });
  }
  const enabledIndex = Number(target?.dataset.timerEnabled);
  const config = {
    slots: SETTINGS_STATE.timers.map((t) => ({
      enabled: t.enabled,
      time: `${String(clampNumber(t.hour, 0, 23, 0)).padStart(2, "0")}:${String(clampNumber(t.minute, 0, 59, 0)).padStart(2, "0")}`,
      profile_name: t.config || "",
      force_start: Boolean(t.forceStart ?? SETTINGS_STATE.forceStart),
      start_emulator: t.startEmulator !== false,
      weekdays: timerWeekdays(t),
      once: Boolean(t.once)
    })),
    post_action: currentPostActionPayload(),
    emulator_launch: {
      enabled: Boolean(SETTINGS_STATE.emulatorLaunchEnabled),
      command: SETTINGS_STATE.emulatorLaunchCommand || "",
      wait_seconds: clampNumber(SETTINGS_STATE.emulatorLaunchWait, 0, 300, 60)
    }
  };
  // Serialize quick edits. A tab left open overnight must not rearm a consumed
  // one-shot when editing another timer or changing emulator settings.
  schedulerSave = schedulerSave.then(async () => {
    if (target?.dataset.timerOnce !== undefined || config.slots.some((slot) => slot.once && slot.enabled)) {
      const current = await api("/api/scheduler");
      config.slots.forEach((slot, index) => {
        const saved = current.slots[index];
        if (index !== enabledIndex && saved?.once && !saved.enabled && slot.enabled) {
          slot.enabled = false;
          SETTINGS_STATE.timers[index].enabled = false;
          persistSettingsState();
          if (state.currentView === "settings") renderSettingsView();
        }
      });
    }
    config.enabled = config.slots.some((slot) => slot.enabled);
    await api("/api/scheduler", { method: "PUT", body: JSON.stringify(config) });
  }).catch(showError);
  return schedulerSave;
}

function currentPostActionPayload() {
  const action = typeof state !== "undefined" ? state.postAction : null;
  if (typeof normalizePostAction === "function") return normalizePostAction(action);
  return {
    type: action?.type || "none",
    only_if_no_other_maa: Boolean(action?.only_if_no_other_maa)
  };
}

async function loadSchedulerConfig() {
  if (typeof api !== "function") return;
  await schedulerSave;
  await loadSchedulerHistory();
  try {
    const config = await api("/api/scheduler");
    if (!config || !Array.isArray(config.slots)) return;
    SETTINGS_STATE.timers.forEach((timer) => { timer.enabled = false; });
    config.slots.forEach((slot, index) => {
      const timer = SETTINGS_STATE.timers[index] ||= {};
      timer.enabled = Boolean(config.enabled && slot.enabled);
      timer.weekdays = timerWeekdays(slot);
      timer.once = Boolean(slot.once);
      timer.startEmulator = slot.start_emulator !== false;
      timer.forceStart = Boolean(slot.force_start);
      const [h, m] = (slot.time || "00:00").split(":");
      timer.hour = Math.min(23, Math.max(0, parseInt(h, 10) || 0));
      timer.minute = Math.min(59, Math.max(0, parseInt(m, 10) || 0));
      timer.config = slot.profile_name || "";
    });
    // 首次启动时 scheduler.json 还不存在，slots 为空数组，不能用它推翻用户已选的开关。
    if (config.slots.length) SETTINGS_STATE.forceStart = config.slots.some((s) => s.force_start);
    if (config.post_action && typeof state !== "undefined") {
      state.postAction = currentPostActionPayloadFrom(config.post_action);
      if (typeof renderPostActionControl === "function") renderPostActionControl();
    }
    if (config.emulator_launch && typeof config.emulator_launch === "object") {
      const el = config.emulator_launch;
      if (typeof el.enabled === "boolean") SETTINGS_STATE.emulatorLaunchEnabled = el.enabled;
      if (typeof el.command === "string") SETTINGS_STATE.emulatorLaunchCommand = el.command;
      if (Number.isFinite(el.wait_seconds)) {
        SETTINGS_STATE.emulatorLaunchWait = Math.max(0, Math.min(300, Math.round(el.wait_seconds)));
      }
    }
    persistSettingsState();
  } catch (e) { showError(e); }
}

async function loadSchedulerHistory() {
  try {
    const history = await api("/api/scheduler/history");
    schedulerHistory = Array.isArray(history) ? history : [];
    schedulerHistoryError = "";
  } catch (e) {
    schedulerHistoryError = e.message || "请求错误";
  }
}

function currentPostActionPayloadFrom(action) {
  if (typeof normalizePostAction === "function") return normalizePostAction(action);
  return {
    type: action?.type || "none",
    only_if_no_other_maa: Boolean(action?.only_if_no_other_maa)
  };
}

async function loadRunnerConfig() {
  if (typeof api !== "function") return;
  try {
    const data = await api("/api/runner/config");
    if (data && Number.isFinite(Number(data.task_timeout_minutes))) {
      SETTINGS_STATE.taskTimeoutMinutes = Math.max(0, Number(data.task_timeout_minutes));
      if (typeof state !== "undefined" && state.currentView === "settings") renderSettingsView();
    }
  } catch (e) { /* ignore */ }
}

async function saveRunnerConfig() {
  if (typeof api !== "function") return;
  try {
    await api("/api/runner/config", {
      method: "PUT",
      body: JSON.stringify({ task_timeout_minutes: Number(SETTINGS_STATE.taskTimeoutMinutes ?? 0) })
    });
    SETTINGS_STATE.taskTimeoutStatus = "已保存";
    SETTINGS_STATE.taskTimeoutStatusLevel = "ok";
    if (typeof showToast === "function") showToast("任务超时设置已保存", "success");
  } catch (e) {
    SETTINGS_STATE.taskTimeoutStatus = `保存失败：${e.message || "请求错误"}`;
    SETTINGS_STATE.taskTimeoutStatusLevel = "err";
    showError(e);
  }
  if (typeof state !== "undefined" && state.currentView === "settings") renderSettingsView();
}
