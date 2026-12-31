function onSettingsClick(event) {
  const detected = event.target.closest("[data-adb-device]");
  if (detected) return chooseDetectedDevice(detected);
  const choice = event.target.closest("[data-adb-choice]");
  if (choice) return chooseAdbAddress(choice);
  if (event.target.closest("[data-reporting-open]")) return openReporting();
  const webCheck = event.target.closest("[data-web-check]");
  if (webCheck) return checkWebReleases(webCheck);
  const webAction = event.target.closest("[data-web-action]");
  if (webAction) return runWebUpdateAction(webAction);
  const historyAction = event.target.closest("[data-update-history]");
  if (historyAction) return runUpdateHistoryAction(historyAction);
  if (event.target.closest("[data-settings-search]")) return openSettingsSearch();
  if (event.target.closest("[data-advanced-settings-toggle]")) {
    setAdvancedSettingsVisible(!SETTINGS_STATE.showAdvancedSettings);
    persistSettingsState();
    return;
  }
  if (event.target.closest("[data-timer-forecast]")) return openTimerForecast();
  const snapshot = event.target.closest("[data-timer-snapshot]");
  if (snapshot) return openTimerSnapshot(Number(snapshot.dataset.timerSnapshot));
  const source = event.target.closest("[data-timer-show-config]");
  if (source) {
    if (isSettingsEditingLocked()) return;
    const index = Number(source.dataset.timerShowConfig);
    SETTINGS_STATE.customConfig = true;
    persistSettingsState();
    renderSettingsView();
    const key = schedulerBindings[index]?.id ? "snapshot" : "config";
    document.querySelector(`[data-timer-${key}="${index}"]`)?.focus();
    return;
  }
  if (event.target.closest("[data-scheduler-refresh]")) {
    loadSchedulerConfig().then(renderSettingsView).catch(showError);
    return;
  }
  const device = event.target.closest("[data-ocr-index]");
  if (device && !device.disabled && !ocrProbe.busy && !ocrProbe.saving && !isSettingsEditingLocked()) {
    const index = device.dataset.ocrIndex;
    SETTINGS_STATE.inference = index === "cpu" ? {backend:"cpu",device:0} : {backend:"webgpu",device:Number(index)};
    if (!sameOcrSelection(ocrProbe.report?.config)) ocrProbe.report=null;
    ocrProbe.error = "";
    renderSettingsView();
    return;
  }
  const probe = event.target.closest("[data-settings-action]")?.dataset.settingsAction;
  if (probe === "previewRemoteStage") return previewRemoteStage();
  if (probe === "refreshRemoteStatus") return loadRemoteConfig(true);
  if (["detectDevices","checkOcr","copyOcr"].includes(probe)) return runInferenceProbe(probe);
  if (event.target.closest("[data-settings-action='saveInference']")) {
    return saveInferenceConfig();
  }
  if (event.target.closest("[data-settings-action='saveRemote']")) {
    saveRemoteConfig();
    return;
  }
  if (event.target.closest("[data-notification-add]")) {
    if (isSettingsEditingLocked()) return;
    SETTINGS_STATE.notification ||= defaultNotificationState();
    SETTINGS_STATE.notification.channels.push({type:"telegram",enabled:false,options:{}});
    renderSettingsView();
    return;
  }
  const removeChannel = event.target.closest("[data-notification-remove]");
  if (removeChannel) {
    if (isSettingsEditingLocked()) return;
    SETTINGS_STATE.notification.channels.splice(Number(removeChannel.dataset.notificationRemove),1);
    renderSettingsView();
    return;
  }
  const nav = event.target.closest("[data-settings-nav]");
  if (nav) {
    runSettingsAction("selectSection", { index: Number(nav.dataset.settingsNav) });
    return;
  }
  const toggle = event.target.closest("[data-settings-toggle]");
  if (toggle) {
    if (toggle.dataset.settingsToggle === "notification" && typeof clearReportPreview === "function") clearReportPreview();
    runSettingsAction("toggleSection", { key: toggle.dataset.settingsToggle });
    return;
  }
  if (isSettingsEditingLocked() && (event.target.closest("[data-settings-add-config]") || event.target.closest("[data-settings-delete-config]"))) {
    return;
  }
  const transfer = event.target.closest("[data-profile-transfer]");
  if (transfer) {
    openProfileTransfer(transfer.dataset.profileTransfer);
    return;
  }
  const durationSave = event.target.closest("[data-duration-save]");
  if (durationSave) {
    saveProfileDuration(durationSave.closest("[data-duration-form]")).catch(showError);
    return;
  }
  if (event.target.closest("[data-save-profile-label]")) {
    saveProfileLabel().catch(showError);
    return;
  }
  if (event.target.closest("[data-settings-copy-config]")) {
    if (isSettingsEditingLocked()) return;
    copyCurrentProfile(SETTINGS_STATE.newConfigName).then(() => {
      SETTINGS_STATE.newConfigName = "";
      renderSettingsView();
    }).catch(showError);
    return;
  }
  if (event.target.closest("[data-settings-add-config]")) {
    runSettingsAction("addConfig")?.catch(showError);
    return;
  }
  if (event.target.closest("[data-settings-delete-config]")) {
    runSettingsAction("deleteConfig")?.catch(showError);
    return;
  }
  if (event.target.closest("[data-settings-action='screenshotTest']")) {
    runSettingsScreenshotTest();
    return;
  }
  if (event.target.closest("[data-settings-action='clearLogCache']")) {
    clearLogs().then(() => showNotice("已清空日志与图片缓存", "success")).catch(showError);
    return;
  }
  if (event.target.closest("[data-settings-action='detectAdb']")) {
    runSettingsAdbDetect();
    return;
  }
  if (event.target.closest("[data-settings-action='redroidStatus']")) {
    runSettingsRedroidStatus();
    return;
  }
  if (event.target.closest("[data-settings-action='applyAdapter']")) {
    if (isSettingsEditingLocked()) {
      showNotice("任务运行中，无法切换 MAA 核心", "warning");
      return;
    }
    applyAdapterConfig();
    return;
  }
  if (event.target.closest("[data-settings-action='bindReports']")) {
    if (!isSettingsEditingLocked()) bindReports();
    return;
  }
  if (event.target.closest("[data-settings-action='previewReport']")) {
    previewReport();
    return;
  }
  if (event.target.closest("[data-settings-action='previewHistory']")) {
    previewNotificationHistory();
    return;
  }
  if (event.target.closest("[data-settings-action='saveNotification']")) {
    saveNotificationConfig();
    return;
  }
  if (event.target.closest("[data-settings-action='testNotification']")) {
    testNotificationConfig();
    return;
  }
  if (event.target.closest("[data-settings-action='checkUpdate']")) {
    checkUpdateNow();
    return;
  }
  if (event.target.closest("[data-settings-action='coreUpdate']")) {
    updateCoreNow();
    return;
  }
  if (event.target.closest("[data-settings-action='coreRollback']")) {
    updateCoreNow(true);
    return;
  }
  if (event.target.closest("[data-settings-action='resourceUpdate']")) {
    updateResourceNow();
  }
}

function onSettingsChange(event) {
  if (event.target.matches("[data-web-channel]")) return selectWebChannel(event.target.value);
  if (event.target.matches("[data-web-option]")) return editWebUpdateOption(event.target);
  if (event.target.id === "backgroundUpload") {
    uploadBackground(event.target.files?.[0]).catch(showError);
    return;
  }
  if (isSettingsEditingLocked() && isSettingsWriteTarget(event.target)) {
    syncSettingsEditingLock();
    return;
  }
  if (event.target.matches("[data-settings-current-config]")) {
    SETTINGS_STATE.currentConfig = event.target.value;
    persistSettingsState();
    if (typeof switchProfileConfig === "function") {
      switchProfileConfig(event.target.value).catch(error => {
        SETTINGS_STATE.currentConfig = state.profile?.name || "";
        event.target.value = SETTINGS_STATE.currentConfig;
        persistSettingsState();
        showError(error);
      });
    }
    return;
  }
  const flag = event.target.closest("[data-settings-flag]");
  if (flag) {
    SETTINGS_STATE[flag.dataset.settingsFlag] = flag.checked;
    persistSettingsState();
    if (["forceStart", "emulatorLaunchEnabled"].includes(flag.dataset.settingsFlag)) syncTimersToScheduler(flag);
    else if (flag.dataset.settingsFlag !== "customConfig") saveSettingsProfile();
    renderSettingsView();
    return;
  }
  if (updateSettingsField(event.target)) {
    const field = event.target.dataset.settingsField;
    if (field && field.startsWith("emulatorLaunch")) syncTimersToScheduler();
    return;
  }
  if (updateTimerField(event.target)) {
    persistSettingsState();
    syncTimersToScheduler(event.target);
    renderSettingsView();
  }
}

function onSettingsInput(event) {
  if (isSettingsEditingLocked() && isSettingsWriteTarget(event.target)) {
    syncSettingsEditingLock();
    return;
  }
  if (event.target.matches("[data-duration-form] input")) {
    if (profileSession) editProfileDuration(event.target.closest("[data-duration-form]"));
    return;
  }
  if (event.target.matches("[data-profile-label]")) {
    if (profileSession) profileSession.labelDraft = event.target.value;
    return;
  }
  if (event.target.matches("[data-settings-new-config]")) {
    SETTINGS_STATE.newConfigName = event.target.value;
    return;
  }
  // 输入过程中只更新本地状态：逐字符落库会整页重渲染，输入框会掉焦点。
  if (updateSettingsField(event.target, { commit: false })) return;
  if (updateTimerField(event.target)) persistSettingsState();
}

function runSettingsAction(action, payload = {}) {
  const value = payload && typeof payload === "object" ? payload : { value: payload };
  if (action === "selectSection") return selectSettingsSection(Number(value.index ?? value.value));
  if (action === "toggleSection") return toggleSettingsSection(value.key ?? value.value);
  if (action === "addConfig") return addLocalConfig();
  if (action === "deleteConfig") return deleteLocalConfig();
  if (action === "persist") return persistSettingsState();
  return undefined;
}

function selectSettingsSection(index) {
  if (!Number.isInteger(index) || !SETTINGS_SECTIONS[index]) return;
  SETTINGS_STATE.selected = index;
  const key = SETTINGS_SECTIONS[index].key;
  const fold = setSettingsFoldExpanded(key, true);
  persistSettingsState();
  syncSettingsNavActive();
  fold?.head.focus({preventScroll:true});
  requestAnimationFrame(() => {
    if (state.currentView === "settings" && fold?.head.isConnected && !document.querySelector("dialog[open]") &&
        SETTINGS_STATE.selected === index) scrollSettingsSection(index);
  });
}

function toggleSettingsSection(key) {
  if (!Object.hasOwn(SETTINGS_STATE.expanded, key)) return;
  setSettingsFoldExpanded(key, !SETTINGS_STATE.expanded[key]);
  persistSettingsState();
}

function updateTimerField(target) {
  const timerKey = Object.keys(target.dataset).find((key) => /^timer(Enabled|Once|Hour|Minute|Weekday|Config)$/.test(key));
  if (!timerKey) return false;
  const index = Number(target.dataset[timerKey]);
  const field = timerKey.replace("timer", "").toLowerCase();
  const timer = SETTINGS_STATE.timers[index];
  if (!timer || schedulerSnapshotSaving || (field === "config" && schedulerBindings[index]?.id)) return false;
  if (field === "weekday") {
    const selected = timerWeekdays(timer);
    const day = Number(target.value);
    timer.weekdays = TIMER_WEEKDAYS.filter((value) => value === day ? target.checked : selected.includes(value));
  } else {
    timer[field] = target.type === "checkbox" ? target.checked : target.value;
  }
  return true;
}

const SETTINGS_NUMBER_RANGES = {
  logThumbnailMax: [1, 9999],
  taskTimeoutMinutes: [0, 999],
  emulatorLaunchWait: [0, 300],
  backgroundOpacity: [0, 100],
  backgroundBlur: [0, 40]
};

function settingsFieldValue(field, target) {
  if (target.type === "checkbox") return target.checked;
  const range = SETTINGS_NUMBER_RANGES[field];
  // 数字字段必须存成 number：存字符串会让 localStorage 回读时的类型校验直接丢弃。
  if (range) return clampNumber(target.value, range[0], range[1], Number(SETTINGS_STATE[field]) || range[0]);
  return target.value;
}

let appearanceFrame = 0;
function updateAppearanceField(field, target, commit) {
  if (field==="monetMode") {
    $("monetOptions").hidden=SETTINGS_STATE.monetMode==="off";
    $("monetManual").hidden=SETTINGS_STATE.monetMode!=="custom";
  } else if (field==="backgroundOpacity") {
    for (const input of document.querySelectorAll('[data-settings-field="backgroundOpacity"]')) {
      if (input!==target || commit) input.value=String(SETTINGS_STATE.backgroundOpacity);
    }
  }
  if (!commit && (field==="backgroundOpacity" || field==="monetColor")) {
    if (!appearanceFrame) appearanceFrame=requestAnimationFrame(()=>{
      appearanceFrame=0;
      applyAppearance();
    });
    return;
  }
  if (appearanceFrame) cancelAnimationFrame(appearanceFrame);
  appearanceFrame=0;
  persistSettingsState();
  applyAppearance();
  if (field==="dateFormat") renderLogs();
}

function updateSettingsField(target, { commit = true } = {}) {
  const field = target.dataset.settingsField;
  if (!field) return false;
  if (isSettingsEditingLocked()) return true;
  if (field === "adbAddress") {
    clearAdbScan();
    if (commit) commitAdbAddress(target.value, target);
    return true;
  }
  if (field === "touchMode") {
    // A select emits input before change. Do not save the draft before consent.
    if (!commit || !confirmTouchMode(target, touchModeLabel(SETTINGS_STATE.touchMode))) return true;
  }
  if (field==="practiceTheme") {
    if (commit && !MaaTutorial.selectTheme(target.value)) {
      target.value=MaaTutorial.themeChoices().selected;
      showNotice("互动背景未保存，请检查本地存储和兑换记录。","error");
    }
    return true;
  }
  if (field.startsWith("notification.")) {
    if (field === "notification.quiet_mode") {
      if (!commit) return true;
      updateNotificationField(field, target);
      const config = SETTINGS_STATE.notification;
      if (config.quiet_mode !== "fixed" && !validQuietTimes(config)) {
        config.quiet_after_minutes = 30;
        config.quiet_repeat_minutes = 0;
      }
      renderSettingsView();
      return true;
    }
    return updateNotificationField(field, target);
  }
  if (field.startsWith("remote.") || field.startsWith("inference.")) {
    if (field === "remote.profile_name") clearRemoteStagePreview();
    const [group,key] = field.split(".");
    SETTINGS_STATE[group] ||= {};
    SETTINGS_STATE[group][key] = target.type === "checkbox" ? target.checked : target.type === "number" ? Number(target.value) : target.value;
    if (group === "inference" && typeof ocrProbe !== "undefined") {
      if (!sameOcrSelection(ocrProbe.report?.config)) {
        ocrProbe.report = null;
        document.querySelector("[data-ocr-report]")?.remove();
      }
      syncInferenceHints();
    }
    return true;
  }
  SETTINGS_STATE[field] = settingsFieldValue(field, target);
  if (typeof APPEARANCE_FIELDS !== "undefined" && APPEARANCE_FIELDS.has(field)) {
    updateAppearanceField(field, target, commit);
    return true;
  }
  if (field === "forceGithubGlobalSource") SETTINGS_STATE.forceGithub = SETTINGS_STATE.forceGithubGlobalSource;
  persistSettingsState();
  if (!commit) return true;
  if (isUpdateSettingsField(field)) {
    saveUpdateConfig();
    if (SETTINGS_CONDITIONAL_FIELDS.has(field)) renderSettingsView();
    return true;
  }
  if (field === "taskTimeoutMinutes") {
    saveRunnerConfig();
    return true;
  }
  if (!field.startsWith("emulatorLaunch")) saveSettingsProfile({field});
  if (SETTINGS_CONDITIONAL_FIELDS.has(field)) renderSettingsView();
  return true;
}

function isUpdateSettingsField(field) {
  return [
    "startupUpdateCheck",
    "scheduledUpdateCheck",
    "autoDownloadUpdatePackage",
    "autoInstallUpdatePackage",
    "updateChannel",
    "updateSource",
    "forceGithubGlobalSource",
    "mirrorChyanCdk",
    "proxyType",
    "proxyAddress"
  ].includes(field);
}

function updateNotificationField(field, target) {
  if (typeof clearReportPreview==="function") clearReportPreview();
  if (!SETTINGS_STATE.notification) SETTINGS_STATE.notification = defaultNotificationState();
  const path = field.split(".").slice(1);
  let node = SETTINGS_STATE.notification;
  for (let i = 0; i < path.length - 1; i++) {
    const key = path[i];
    if (!node[key] || typeof node[key] !== "object") node[key] = {};
    node = node[key];
  }
  const leaf = path[path.length - 1];
  if (leaf === "headers") {
    node.headers = parseHeadersFromInput(target.value);
  } else if (leaf === "blacklist") {
    node.blacklist = target.value.split(/[;\n]/).map((word)=>word.trim()).filter(Boolean);
  } else if (["log_count", "history_lines", "history_minutes", "advance_minutes",
              "quiet_after_minutes", "quiet_repeat_minutes", "port", "topic_id"].includes(leaf)) {
    node[leaf] = target.value === "" ? "" : Number(target.value);
  } else if (target.type === "checkbox") {
    node[leaf] = target.checked;
  } else {
    node[leaf] = target.value;
  }
  persistSettingsState();
  if (leaf === "type" && path[0] === "channels") renderSettingsView();
  return true;
}
