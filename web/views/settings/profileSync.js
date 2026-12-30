function syncSettingsConfigs() {
  const source = state.profiles.join("\n") || state.profile?.name || "Default";
  if (SETTINGS_STATE.configsDirty) return;
  if (SETTINGS_STATE.configsSource !== source) {
    SETTINGS_STATE.configs = state.profiles.length ? [...state.profiles] : [source];
    SETTINGS_STATE.configsSource = source;
    // Never silently retarget a missing or unassigned schedule to a different account.
  }
  SETTINGS_STATE.currentConfig = state.profile?.name || SETTINGS_STATE.currentConfig || SETTINGS_STATE.configs[0];
}

function syncSettingsFromProfile() {
  const profile = typeof state !== "undefined" ? state.profile : null;
  if (!profile) return;
  const adb = profile.adb || {};
  SETTINGS_STATE.clientType = typeof canonicalClientType === "function"
    ? canonicalClientType(adb.client_type || SETTINGS_STATE.clientType)
    : (adb.client_type || SETTINGS_STATE.clientType);
  SETTINGS_STATE.adbAddress = adb.address || SETTINGS_STATE.adbAddress;
  SETTINGS_STATE.adbPath = adb.adb_path || "adb";
  const preset = profileAdbPreset(adb);
  if (SETTINGS_STATE.connectConfig !== preset) SETTINGS_STATE.adbDetectResult = "";
  SETTINGS_STATE.connectConfig = preset;
  SETTINGS_STATE.touchMode = touchModeLabel(adb.touch_mode) || SETTINGS_STATE.touchMode;
  SETTINGS_STATE.deploymentWithPause = Boolean(adb.deployment_with_pause);
  SETTINGS_STATE.adbLiteEnabled = Boolean(adb.adb_lite_enabled);
  SETTINGS_STATE.killAdbOnExit = Boolean(adb.kill_adb_on_exit);
  if (typeof adb.allow_adb_restart === "boolean") SETTINGS_STATE.allowAdbRestart = adb.allow_adb_restart;
  if (typeof adb.allow_adb_hard_restart === "boolean") SETTINGS_STATE.allowAdbHardRestart = adb.allow_adb_hard_restart;
  const startup = firstTaskParams("StartUp");
  if (startup) {
    SETTINGS_STATE.autoDetectConnection = startup.auto_detect ?? SETTINGS_STATE.autoDetectConnection;
    SETTINGS_STATE.detectEveryTime = startup.detect_every_time ?? SETTINGS_STATE.detectEveryTime;
    if (!adb.touch_mode) SETTINGS_STATE.touchMode = touchModeLabel(startup.touch_mode) || SETTINGS_STATE.touchMode;
  }
}

// profile 里存的可能是归一化后的 "minitouch"/"maatouch"，下拉框的值域却是中文标签。
const TOUCH_MODE_LABELS = {
  minitouch: "Minitouch（默认）",
  maatouch: "MaaTouch（实验功能）",
  adb: "ADB Input（不推荐使用）",
  maaframework: "MaaFramework（实验功能）"
};

function touchModeLabel(value) {
  const text = String(value || "");
  if (!text) return "";
  return TOUCH_MODE_LABELS[text.toLowerCase()] || text;
}

function firstTaskParams(type) {
  return state.profile?.tasks?.find((task) => task.type === type)?.params || null;
}

function applySettingsToProfile() {
  if (typeof state === "undefined" || !state.profile || isSettingsEditingLocked()) return;
  // A connection-only edit must not materialize unrelated StartUp defaults,
  // change the account scope or rewrite a custom ADB path.
  if (SETTINGS_STATE.connectConfig !== profileAdbPreset(state.profile.adb)) {
    setProfileAdbPreset(state.profile, SETTINGS_STATE.connectConfig);
    SETTINGS_STATE.adbDetectResult = "";
    syncSettingsFromProfile();
    return;
  }
  const clientType = typeof canonicalClientType === "function" ? canonicalClientType(SETTINGS_STATE.clientType) : SETTINGS_STATE.clientType;
  SETTINGS_STATE.clientType = clientType;
  state.profile.adb = state.profile.adb || {};
  state.profile.adb.client_type = clientType;
  state.profile.adb.address = SETTINGS_STATE.adbAddress;
  state.profile.adb.adb_path = SETTINGS_STATE.adbPath;
  state.profile.adb.touch_mode = SETTINGS_STATE.touchMode;
  state.profile.adb.deployment_with_pause = Boolean(SETTINGS_STATE.deploymentWithPause);
  state.profile.adb.adb_lite_enabled = Boolean(SETTINGS_STATE.adbLiteEnabled);
  state.profile.adb.kill_adb_on_exit = Boolean(SETTINGS_STATE.killAdbOnExit);
  state.profile.adb.allow_adb_restart = Boolean(SETTINGS_STATE.allowAdbRestart);
  state.profile.adb.allow_adb_hard_restart = Boolean(SETTINGS_STATE.allowAdbHardRestart);
  if (SETTINGS_STATE.connectConfig === "General") {
    const config = state.profile.adb.connect_config || {};
    for (const key of ["name", "config", "preset"]) {
      if (config[key] && startUpConnectionChoice(config[key]) === CONNECTION_PRESETS[0]) config[key] = "General";
    }
  }
  const startup = firstTaskParams("StartUp");
  if (startup) {
    startup.client_type = clientType;
    startup.connection = startUpConnectionChoice(startup.connection);
    startup.auto_detect = SETTINGS_STATE.autoDetectConnection;
    startup.detect_every_time = SETTINGS_STATE.detectEveryTime;
    startup.touch_mode = SETTINGS_STATE.touchMode;
  }
}

let settingsSaveTimer = 0;

// 每敲一个字符就 PUT 一次会把服务端旧快照写回 state.profile（绕过 editVersion 保护）。
function saveSettingsProfile({ immediate = false } = {}) {
  if (isSettingsEditingLocked()) return;
  applySettingsToProfile();
  if (typeof persistProfile !== "function") return;
  clearTimeout(settingsSaveTimer);
  const version = bumpProfileEditVersion();
  const session = profileSession;
  if (session?.conflict) return;
  const flush = () => {
    if (session !== profileSession || version !== profileEditVersion || isSettingsEditingLocked()) return;
    persistProfile(false, version).catch(showError);
    return true;
  };
  if (immediate) {
    flush();
    return;
  }
  settingsSaveTimer = deferProfileSave(session, 400, flush);
}

async function addLocalConfig() {
  if (isSettingsEditingLocked()) return;
  const name = SETTINGS_STATE.newConfigName;
  if (typeof createProfile === "function") {
    await createProfile(name);
    SETTINGS_STATE.configsDirty = false;
  } else {
    if (!SETTINGS_STATE.configs.includes(name)) SETTINGS_STATE.configs = [...SETTINGS_STATE.configs, name];
    SETTINGS_STATE.configsDirty = true;
  }
  SETTINGS_STATE.currentConfig = name;
  SETTINGS_STATE.newConfigName = "";
  persistSettingsState();
  renderSettingsView();
}

async function deleteLocalConfig() {
  if (isSettingsEditingLocked()) return;
  if (SETTINGS_STATE.configs.length <= 1) return;
  const name = SETTINGS_STATE.currentConfig;
  if (!confirm(`删除配置「${name}」？`)) return;
  if (typeof deleteProfile === "function") {
    await deleteProfile(name);
    SETTINGS_STATE.configsDirty = false;
    SETTINGS_STATE.configsSource = "";
    SETTINGS_STATE.currentConfig = state.profile?.name || state.profiles[0] || "";
  } else {
    SETTINGS_STATE.configs = SETTINGS_STATE.configs.filter((config) => config !== name);
    SETTINGS_STATE.configsDirty = true;
    SETTINGS_STATE.currentConfig = SETTINGS_STATE.configs[0];
  }
  persistSettingsState();
  renderSettingsView();
}
