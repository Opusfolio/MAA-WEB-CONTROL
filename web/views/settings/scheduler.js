let schedulerHistory = [];
let schedulerHistoryError = "";
let schedulerSave = Promise.resolve();
let schedulerRevision = null; // Only a successful load establishes the initial revision.
let schedulerLegacy = false;
let schedulerConflict = false;
let schedulerValidationMessage = "";
let schedulerRequest = 0;
// 服务端绑定不属于本地定时草稿；旧服务缺少 snapshot_id，不等于已确认的跟随模式。
let schedulerBindings = [];
let schedulerSavedInputs = null;
let schedulerSnapshotSaving = false;
const SCHEDULER_CONFLICT_MESSAGE = "定时配置版本冲突或保存结果未确认。请重新载入定时配置，核查后再编辑。";

function timerWeekdays(timer) {
  return Array.isArray(timer.weekdays) ? TIMER_WEEKDAYS.filter((day) => timer.weekdays.includes(day)) : [...TIMER_WEEKDAYS];
}

function schedulerEditingBlocked() {
  return schedulerConflict || schedulerRevision === null;
}

function schedulerInputs() {
  return JSON.stringify([SETTINGS_STATE.timers, SETTINGS_STATE.forceStart, SETTINGS_STATE.emulatorLaunchEnabled,
    SETTINGS_STATE.emulatorLaunchCommand, SETTINGS_STATE.emulatorLaunchWait]);
}

function readSchedulerBindings(slots) {
  return slots.map(slot => {
    const { profile_name, snapshot_id } = slot;
    if (snapshot_id != null && (typeof snapshot_id !== "string" || !/^[0-9a-f]{32}$/.test(snapshot_id))) {
      throw new Error("定时快照标识无效，请重新载入定时配置。");
    }
    return {
      name: profile_name || "", id: snapshot_id, enabled: slot.enabled, onceAt: slot.once_at ?? null,
      timing: JSON.stringify([slot.time, slot.weekdays, slot.once, slot.force_start, slot.start_emulator])
    };
  });
}

function schedulerValidationHint(error) {
  // 服务端校验错误可能包含命令、路径甚至整段输入，只展示固定提示。
  const detail = error.message || "";
  if (/每日免费单抽/.test(detail)) return "定时配置不能包含每日免费单抽。";
  if (/月度兑换/.test(detail)) return "定时配置不能包含月度兑换。请清除兑换设置，或改为手动运行。";
  if (/寻访|票据商店/.test(detail)) return "定时配置不能包含寻访或票据商店任务。";
  if (/宿主机命令|docker |emulator_launch|post_action/.test(detail)) return "请检查容器启动命令和后置动作是否符合宿主机限制。";
  if (/Profile not found|来源配置/.test(detail)) return "来源配置缺失或不匹配，请检查已启用定时的配置。";
  return "请检查定时参数、已启用的来源配置及任务限制。";
}

function schedulerPayload() {
  return {
    slots: SETTINGS_STATE.timers.map((t, index) => ({
      enabled: t.enabled,
      time: `${String(clampNumber(t.hour, 0, 23, 0)).padStart(2, "0")}:${String(clampNumber(t.minute, 0, 59, 0)).padStart(2, "0")}`,
      profile_name: schedulerBindings[index]?.id ? schedulerBindings[index].name : t.config || "",
      snapshot_id: schedulerBindings[index]?.id,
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
}

function syncTimersToScheduler(target) {
  if (typeof api !== "function" || schedulerEditingBlocked() || schedulerSnapshotSaving) return schedulerSave;
  const edit = target?.dataset || {};
  if (edit.settingsFlag === "forceStart") {
    SETTINGS_STATE.timers.forEach((timer) => { timer.forceStart = SETTINGS_STATE.forceStart; });
  }
  const changed = edit.timerEnabled ?? edit.timerOnce ?? edit.timerWeekday ?? edit.timerHour ?? edit.timerMinute;
  if (changed !== undefined) SETTINGS_STATE.timers[changed].onceAt = null;
  const request = ++schedulerRequest;
  const config = schedulerPayload();
  const timerInputs = schedulerInputs();
  schedulerSave = schedulerSave.then(async () => {
    if (schedulerConflict) return;
    // Use the revision of the loaded config or our previous successful write,
    // never a fresh GET's revision with an older tab's contents.
    const revision = schedulerRevision;
    let slots = config.slots;
    if (schedulerLegacy && (edit.timerOnce !== undefined || slots.some((slot) => slot.once && slot.enabled))) {
      // Older servers have no revision guard. Only an explicit enable can rearm a consumed slot.
      const current = await api("/api/scheduler");
      slots = slots.map((slot, index) => {
        const saved = current.slots[index];
        return index !== Number(edit.timerEnabled) && saved?.once && !saved.enabled ? { ...slot, enabled: false } : slot;
      });
    }
    const body = JSON.stringify({ ...config, slots, enabled: slots.some((slot) => slot.enabled), revision });
    const saved = await api("/api/scheduler", { method: "PUT", body });
    if (!Array.isArray(saved?.slots) || saved.slots.length !== slots.length
        || (!schedulerLegacy && (!Number.isSafeInteger(saved.revision) || saved.revision !== revision + 1))) {
      throw new Error(SCHEDULER_CONFLICT_MESSAGE);
    }
    const bindings = readSchedulerBindings(saved.slots);
    if (slots.some((slot, index) => (bindings[index].id ?? null) !== (slot.snapshot_id ?? null)
        || bindings[index].name !== slot.profile_name)) {
      throw new Error(SCHEDULER_CONFLICT_MESSAGE);
    }
    if (Number.isSafeInteger(saved?.revision) && saved.revision > revision) {
      schedulerRevision = saved.revision;
      schedulerLegacy = false;
    }
    schedulerSavedInputs = null;
    // Input events change local fields before the change event queues the next save.
    if (request !== schedulerRequest || timerInputs !== schedulerInputs()) return;
    let updated = Boolean(schedulerValidationMessage) || bindings.some((item, i) =>
      item.id !== schedulerBindings[i]?.id || item.name !== schedulerBindings[i]?.name);
    schedulerValidationMessage = "";
    schedulerBindings = bindings;
    saved.slots.forEach((slot, index) => {
      const timer = SETTINGS_STATE.timers[index];
      if (timer && syncTimerStatus(timer, saved, slot)) updated = true;
    });
    schedulerSavedInputs = schedulerInputs();
    if (updated) {
      persistSettingsState();
      if (state.currentView === "settings") renderSettingsView();
    }
  }).catch((error) => {
    if (error?.status === 400 || error?.status === 422) {
      schedulerValidationMessage = `定时修改未保存。${schedulerValidationHint(error)}`;
      if (state.currentView === "settings") renderSettingsView();
      return showError(new Error(schedulerValidationMessage));
    }
    // 断网或异常响应也可能已落库，不能让队列中的下一份草稿继续写入。
    schedulerConflict = true;
    if (state.currentView === "settings") renderSettingsView();
    showError(new Error(SCHEDULER_CONFLICT_MESSAGE));
  });
  return schedulerSave;
}

function syncTimerStatus(timer, config, slot) {
  const enabled = Boolean(config.enabled && slot.enabled);
  const onceAt = enabled && slot.once && typeof slot.once_at === "string" ? slot.once_at : null;
  if (timer.enabled === enabled && timer.onceAt === onceAt) return false;
  timer.enabled = enabled;
  timer.onceAt = onceAt;
  return true;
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
  if (typeof api !== "function" || schedulerSnapshotSaving) return;
  const request = ++schedulerRequest;
  const inputs = () => JSON.stringify([schedulerInputs(), currentPostActionPayload()]);
  const before = inputs();
  await schedulerSave;
  const loadedRevision = schedulerRevision;
  await loadSchedulerHistory(request);
  try {
    const config = await api("/api/scheduler");
    if (request !== schedulerRequest || loadedRevision !== schedulerRevision || before !== inputs()) return;
    if (!config || !Array.isArray(config.slots)) return;
    const revision = config.revision ?? 0;
    if (!Number.isSafeInteger(revision) || revision < 0) throw new Error("定时配置版本无效");
    const bindings = readSchedulerBindings(config.slots);
    SETTINGS_STATE.timers.forEach((timer) => {
      timer.enabled = false;
      timer.onceAt = null;
    });
    config.slots.forEach((slot, index) => {
      const timer = SETTINGS_STATE.timers[index] ||= {};
      syncTimerStatus(timer, config, slot);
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
    schedulerRevision = revision;
    schedulerLegacy = config.revision == null;
    schedulerConflict = false;
    schedulerValidationMessage = "";
    schedulerBindings = bindings;
    schedulerSavedInputs = schedulerInputs();
    persistSettingsState();
  } catch (e) { showError(e); }
}

async function loadSchedulerHistory(request) {
  try {
    const history = await api("/api/scheduler/history");
    if (request !== schedulerRequest) return;
    schedulerHistory = Array.isArray(history) ? history : [];
    schedulerHistoryError = "";
  } catch (e) {
    if (request === schedulerRequest) schedulerHistoryError = e.message || "请求错误";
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
