const SETTINGS_STORAGE_KEY = "maa-web.settingsState";
const SETTINGS_WRITE_SELECTOR = [
  "[data-adb-choice]", "[data-adb-device]", "[data-settings-action='detectAdb']",
  "[data-duration-form] input", "[data-duration-save]",
  "[data-reporting-open]",
  "[data-settings-action='bindReports']",
  "[data-settings-action='checkOcr']", "[data-settings-action='saveInference']", "[data-ocr-index]",
  "[data-settings-field]", "[data-settings-flag]", "[data-timer-enabled]", "[data-timer-once]",
  "[data-timer-weekday]", "[data-timer-hour]", "[data-timer-minute]", "[data-timer-config]", "[data-timer-show-config]",
  "[data-settings-current-config]", "[data-settings-new-config]", "[data-settings-add-config]", "[data-settings-delete-config]",
  "[data-settings-copy-config]", "[data-profile-label]", "[data-save-profile-label]", "[data-profile-transfer]"
].join(", ");
const TIMER_WEEKDAYS = [0, 1, 2, 3, 4, 5, 6]; // 周一到周日
const SETTINGS_CONDITIONAL_FIELDS = new Set([
  "connectConfig",
  "touchMode",
  "deploymentWithPause",
  "forceStart",
  "customConfig",
  "useCardLog",
  "proxyType",
  "updateSource",
  "maaAdapterType",
  "emulatorLaunchEnabled"
]);
const SETTINGS_PERSISTED_FIELDS = [
  "selected",
  "showAdvancedSettings",
  "expanded",
  "customConfig",
  "forceStart",
  "showBeforeForce",
  "clientType",
  "adbPath",
  "touchMode",
  "deploymentWithPause",
  "adbLiteEnabled",
  "killAdbOnExit",
  "allowAdbRestart",
  "allowAdbHardRestart",
  "useCardLog",
  "updateSource",
  "forceGithub",
  "startupUpdateCheck",
  "scheduledUpdateCheck",
  "autoDownloadUpdatePackage",
  "autoInstallUpdatePackage",
  "updateChannel",
  "forceGithubGlobalSource",
  "proxyType",
  "achievementPopupDisabled",
  "achievementPopupAutoClose",
  "logThumbnailMax",
  "maaAdapterType",
  "maaCoreDir",
  "timers",
  "emulatorLaunchEnabled",
  "emulatorLaunchCommand",
  "emulatorLaunchWait",
  "taskTimeoutMinutes",
  "uiTheme","dateFormat","operatorLanguage","backgroundEnabled","backgroundOpacity","backgroundBlur","backgroundFit","backgroundVersion",
  "monetMode","monetColor","monetNeutral"
];
const SETTINGS_AUTO_SCROLL_SUPPRESS_MS = 120;
const SETTINGS_SMOOTH_SCROLL_SUPPRESS_MS = 1200;

// Section keys, render functions resolved by name at render time
// to avoid load-order issues with sections/*.js files.
const SETTINGS_SECTION_KEYS = [
  { key: "config", title: "切换配置", renderName: "renderConfigSection", advanced: true },
  { key: "timer", title: "定时执行", renderName: "renderTimerSection" },
  { key: "game", title: "运行设置", renderName: "renderGameSection" },
  { key: "performance", title: "性能设置", renderName: "renderPerformanceSection", advanced: true },
  { key: "connection", title: "连接设置", renderName: "renderConnectionSection" },
  { key: "maacore", title: "MAA 核心", renderName: "renderMaaCoreSection" },
  { key: "startup", title: "启动设置", renderName: "renderStartupSection" },
  { key: "ui", title: "界面设置", renderName: "renderUiSection" },
  { key: "background", title: "背景设置", renderName: "renderBackgroundSection" },
  { key: "remote", title: "远程控制", renderName: "renderRemoteSection", advanced: true },
  { key: "notification", title: "外部通知", renderName: "renderNotificationSection" },
  { key: "update", title: "更新设置", renderName: "renderUpdateSection" },
  { key: "issue", title: "问题反馈", renderName: "renderIssueSection" },
  { key: "about", title: "关于我们", renderName: "renderAboutSection" }
];

// Stored navigation indices and extension actions use the original section order.
const SETTINGS_SECTIONS = SETTINGS_SECTION_KEYS.map((section, index) => ({
  ...section, index,
  render: () => (typeof window[section.renderName] === "function" ? window[section.renderName]() : "")
}));
const SETTINGS_BASIC = SETTINGS_SECTIONS.filter(section => !section.advanced);
const SETTINGS_ADVANCED = SETTINGS_SECTIONS.filter(section => section.advanced);
const SETTINGS_DISPLAY_ORDER = [...SETTINGS_BASIC, ...SETTINGS_ADVANCED];

const SETTINGS_STATE = {
  selected: SETTINGS_BASIC[0].index,
  showAdvancedSettings: false,
  expanded: Object.fromEntries(SETTINGS_SECTIONS.map((section) => [section.key, true])),
  customConfig: true,
  forceStart: false,
  showBeforeForce: false,
  clientType: "Official",
  connectConfig: "General",
  adbAddress: "127.0.0.1:5555",
  adbPath: "adb",
  touchMode: "Minitouch（默认）",
  deploymentWithPause: false,
  adbLiteEnabled: false,
  killAdbOnExit: false,
  allowAdbRestart: true,
  allowAdbHardRestart: false,
  useCardLog: true,
  logThumbnailMax: 100,
  startupUpdateCheck: true,
  scheduledUpdateCheck: false,
  autoDownloadUpdatePackage: true,
  autoInstallUpdatePackage: false,
  updateChannel: "stable",
  updateSource: "Github",
  forceGithub: false,
  forceGithubGlobalSource: false,
  mirrorChyanCdk: "",
  proxyType: "",
  proxyAddress: "",
  achievementPopupDisabled: true,
  achievementPopupAutoClose: true,
  webVersion: "—",
  coreVersion: "—",
  maaVersion: "—",
  resourceVersion: "—",
  resourceTime: "",
  updateState: null,
  updateStatus: "",
  updateBusy: "",
  maaAdapterType: "",
  maaCoreDir: "",
  maaActiveType: "dry-run",
  newConfigName: "",
  configs: [],
  currentConfig: "",
  configsDirty: false,
  configsSource: "",
  timers: Array.from({ length: 8 }, (_, index) => ({
    enabled: false,
    once: false,
    weekdays: [...TIMER_WEEKDAYS],
    hour: index * 3,
    minute: 0,
    config: ""
  })),
  emulatorLaunchEnabled: false,
  emulatorLaunchCommand: "",
  emulatorLaunchWait: 60,
  notification: null,
  notificationStatus: "",
  taskTimeoutMinutes: 0,
  taskTimeoutStatus: ""
  ,uiTheme:"system",dateFormat:"HH:mm:ss",operatorLanguage:"zh",
  backgroundEnabled:false,backgroundOpacity:50,backgroundBlur:12,backgroundFit:"cover",backgroundVersion:0,
  monetMode:"off",monetColor:"#326cf3",monetNeutral:false
};

Object.assign(SETTINGS_STATE, restoreSettingsState());

let settingsWired = false;
let settingsScrollRaf = 0;
let settingsProgrammaticScrollUntil = 0;
let settingsProgrammaticScrollTimer = 0;

function restoreSettingsState() {
  const parsed = readSettingsStorage();
  if (!parsed) return {};
  const restored = {};
  if (Number.isInteger(parsed.selected)) {
    restored.selected = Math.max(0, Math.min(parsed.selected, SETTINGS_SECTIONS.length - 1));
    // A returning browser may have been looking at a now advanced section.
    if (SETTINGS_SECTIONS[restored.selected].advanced) {
      if (parsed.showAdvancedSettings === false) restored.selected = SETTINGS_BASIC[0].index;
      else restored.showAdvancedSettings = true;
    }
  }
  MaaStorage.copyBoolean(parsed, restored, "showAdvancedSettings");
  if (MaaStorage.isObject(parsed.expanded)) {
    restored.expanded = Object.fromEntries(SETTINGS_SECTIONS.map((section) => [
      section.key,
      typeof parsed.expanded[section.key] === "boolean" ? parsed.expanded[section.key] : true
    ]));
  }
  [
    "customConfig",
    "forceStart",
    "showBeforeForce",
    "deploymentWithPause",
    "adbLiteEnabled",
    "killAdbOnExit",
    "allowAdbRestart",
    "allowAdbHardRestart",
    "useCardLog",
    "forceGithub",
    "startupUpdateCheck",
    "scheduledUpdateCheck",
    "autoDownloadUpdatePackage",
    "autoInstallUpdatePackage",
    "forceGithubGlobalSource",
    "achievementPopupDisabled",
    "achievementPopupAutoClose"
  ].forEach((field) => MaaStorage.copyBoolean(parsed, restored, field));
  ["clientType", "adbPath", "touchMode", "updateChannel", "updateSource", "proxyType", "maaAdapterType", "maaCoreDir"].forEach((field) => MaaStorage.copyString(parsed, restored, field));
  if (parsed?.logThumbnailMax !== undefined) restored.logThumbnailMax = clampNumber(parsed.logThumbnailMax, 1, 9999, SETTINGS_STATE.logThumbnailMax);
  if (Array.isArray(parsed.timers)) restored.timers = restoreTimers(parsed.timers);
  MaaStorage.copyBoolean(parsed, restored, "emulatorLaunchEnabled");
  MaaStorage.copyString(parsed, restored, "emulatorLaunchCommand");
  if (Number.isFinite(parsed.emulatorLaunchWait)) {
    restored.emulatorLaunchWait = Math.max(0, Math.min(300, Math.round(parsed.emulatorLaunchWait)));
  }
  if (Number.isFinite(Number(parsed.taskTimeoutMinutes))) {
    restored.taskTimeoutMinutes = Math.max(0, Math.min(999, Math.round(Number(parsed.taskTimeoutMinutes))));
  }
  if (["dark","light","system"].includes(parsed.uiTheme)) restored.uiTheme = parsed.uiTheme;
  if (["HH:mm:ss","HH:mm","yyyy-MM-dd HH:mm:ss"].includes(parsed.dateFormat)) restored.dateFormat = parsed.dateFormat;
  if (["zh","en","jp","kr","tw"].includes(parsed.operatorLanguage)) restored.operatorLanguage = parsed.operatorLanguage;
  if (["cover","contain","stretch","tile"].includes(parsed.backgroundFit)) restored.backgroundFit = parsed.backgroundFit;
  MaaStorage.copyBoolean(parsed,restored,"backgroundEnabled");
  MaaStorage.copyBoolean(parsed,restored,"monetNeutral");
  if (["off","auto","custom"].includes(parsed.monetMode)) restored.monetMode=parsed.monetMode;
  if (typeof parsed.monetColor==="string" && /^#[\da-f]{6}$/i.test(parsed.monetColor)) restored.monetColor=parsed.monetColor;
  restored.backgroundOpacity = clampNumber(parsed.backgroundOpacity,0,100,50);
  restored.backgroundBlur = clampNumber(parsed.backgroundBlur,0,40,12);
  restored.backgroundVersion = Number(parsed.backgroundVersion || 0);
  return restored;
}

function readSettingsStorage() {
  const parsed = MaaStorage.readObject(SETTINGS_STORAGE_KEY, null);
  // Drop obsolete device settings as well as credentials from earlier versions.
  const obsolete = Object.keys(parsed || {}).filter(key => !SETTINGS_PERSISTED_FIELDS.includes(key));
  if (obsolete.length) {
    for (const key of obsolete) delete parsed[key];
    MaaStorage.writeObject(SETTINGS_STORAGE_KEY, parsed);
  }
  return parsed;
}

function persistSettingsState() {
  // 凭据（代理地址、Mirror酱 CDK、Webhook 请求头）只保存在服务端，不写浏览器本地存储。
  const payload = MaaStorage.pick(SETTINGS_STATE, SETTINGS_PERSISTED_FIELDS);
  MaaStorage.writeObject(SETTINGS_STORAGE_KEY, payload);
}

function restoreTimers(timers) {
  return SETTINGS_STATE.timers.map((timer, index) => {
    const value = timers[index];
    if (!value || typeof value !== "object" || Array.isArray(value)) return timer;
    return {
      enabled: typeof value.enabled === "boolean" ? value.enabled : timer.enabled,
      once: typeof value.once === "boolean" ? value.once : timer.once,
      weekdays: Array.isArray(value.weekdays)
        ? TIMER_WEEKDAYS.filter((day) => value.weekdays.includes(day))
        : [...timer.weekdays],
      hour: clampNumber(value.hour, 0, 23, timer.hour),
      minute: clampNumber(value.minute, 0, 59, timer.minute),
      config: typeof value.config === "string" ? value.config : timer.config
    };
  });
}

function clampNumber(value, min, max, fallback) {
  const parsed = Number.parseInt(value, 10);
  if (Number.isNaN(parsed)) return fallback;
  return Math.min(max, Math.max(min, parsed));
}

function isSettingsEditingLocked() {
  return typeof isProfileEditingLocked === "function"
    ? isProfileEditingLocked()
    : typeof isRunnerBusy === "function" && isRunnerBusy();
}

function isSettingsWriteTarget(target) {
  return Boolean(target.closest(SETTINGS_WRITE_SELECTOR));
}

function syncSettingsEditingLock() {
  const root = $("settingsViewRoot");
  if (!root) return;
  const locked = isSettingsEditingLocked();
  const schedulerLocked = typeof schedulerEditingBlocked === "function" && schedulerEditingBlocked();
  if (typeof syncTimerSnapshotLock === "function") syncTimerSnapshotLock();
  if (typeof syncTimerForecast === "function") syncTimerForecast();
  if (typeof syncProfileTransferLock === "function") syncProfileTransferLock();
  if (typeof syncWebUpdateButtons === "function" && state.currentView === "settings") syncWebUpdateButtons();
  root.classList.toggle("settingsLocked", locked);
  root.querySelectorAll(SETTINGS_WRITE_SELECTOR).forEach((control) => {
    const data = control.dataset;
    const schedulerControl = schedulerLocked && (
      ["forceStart", "emulatorLaunchEnabled"].includes(data.settingsFlag) || data.settingsField?.startsWith("emulatorLaunch") ||
      Object.keys(data).some((key) => key.startsWith("timer"))
    );
    setSettingsLockDisabled(control, locked || schedulerControl);
  });
}

function setSettingsLockDisabled(element, locked) {
  if (!element) return;
  const key = "lockDisabled";
  if (locked) {
    if (!(key in element.dataset)) {
      element.dataset[key] = element.disabled ? "1" : "0";
    }
    element.disabled = true;
    return;
  }
  if (element.dataset[key] === "1") {
    element.disabled = true;
  } else if (element.dataset[key] === "0") {
    element.disabled = false;
  }
  delete element.dataset[key];
}
