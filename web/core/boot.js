function syncTaskFormOptions() {
  if (typeof setTaskFormOptions === "function") {
    setTaskFormOptions({ ...(state.options || {}), capabilities: state.capabilities });
  }
}

function wireEnabledFeatures() {
  window.MaaFeatures?.list().forEach((feature) => {
    if (wiredFeatureIds.has(feature.id)) return;
    window.MaaFeatures.wire(feature.id, FEATURE_CONTEXT);
    wiredFeatureIds.add(feature.id);
  });
}

async function loadCapabilities() {
  try {
    const result = await api("/api/capabilities");
    state.capabilities = result && typeof result === "object" && !Array.isArray(result) ? result : null;
    if (!state.capabilities) throw new Error("无效的 capabilities 响应");
    window.MaaFeatures?.configure(state.capabilities);
    if (!window.MaaFeatures?.isEnabled(state.currentView)) {
      state.currentView = window.MaaFeatures?.firstId() || DEFAULT_VIEW;
      persistCurrentView();
    }
  } catch (error) {
    state.capabilities = null;
    window.MaaFeatures?.configure(null);
    addLocalLog("warning", "ui.capabilities", "能力配置加载失败，已回退到内置功能。");
  }
  syncTaskFormOptions();
  wireEnabledFeatures();
}

async function loadOptions() {
  try {
    state.options = await api("/api/options");
  } catch (error) {
    state.options = null;
    addLocalLog("warning", "ui.options", "动态选项加载失败，已使用内置选项。");
  }
  syncTaskFormOptions();
  window.MaaFeatures?.call("copilot", "setOptions", state.options);
}

function profileLabel(name) {
  if (!name) return "";
  const title = state.profile?.name === name ? state.profile.display_name : state.profileLabels?.get(name);
  return title && title !== name ? `${title}（${name}）` : name;
}

let profileCatalogRequest = 0;
async function loadProfiles({ selectInitial = true } = {}) {
  const request = ++profileCatalogRequest;
  const result = await api("/api/profiles", { cache: "no-store" });
  if (request !== profileCatalogRequest) return;
  state.profiles = Array.isArray(result.profiles) ? result.profiles : [];
  state.profileLabels = new Map(Object.entries(result.display_names || {})
    .filter(([, label]) => typeof label === "string" && label));
  if (selectInitial && !state.profile && state.profiles.length) await loadProfile(state.profiles[0]);
  renderProfiles();
}

async function loadLogCards() {
  try {
    const logView = getMaaLogView();
    if (!logView) return;
    const result = await api("/api/logs/cards?run_id=current");
    const cards = Array.isArray(result.cards) ? result.cards : [];
    cards.forEach((card) => logView.upsertLogCard(state.logCards, card));
  } catch (error) {
    state.logCards = [];
    addLocalLog("warning", "ui.logs", "卡片日志加载失败，已回退到事件列表。");
  }
}

function renderAll() {
  if (typeof applyAppearance === "function") applyAppearance();
  renderWindowTitle();
  renderView();
}

function renderMainNav() {
  const nav = document.querySelector(".mainNav");
  if (!nav) return;
  nav.innerHTML = window.MaaFeatures?.list().map((feature) => {
    const active = feature.id === state.currentView;
    const id = escapeHtml(feature.id);
    return `<button id="nav-${id}" class="navButton${active ? " active" : ""}" type="button" role="tab" aria-selected="${active}" tabindex="${active ? 0 : -1}" aria-controls="view-${id}" data-view="${id}">${escapeHtml(feature.title)}</button>`;
  }).join("") || "";
}

// 标题栏之前是硬编码的假信息（版本/设备/服务器都可能是错的）。
function renderWindowTitle() {
  const el = $("windowTitleText");
  if (!el) return;
  const version = SETTINGS_STATE?.webVersion && SETTINGS_STATE.webVersion !== "—" ? ` - v${String(SETTINGS_STATE.webVersion).replace(/^v/, "")}` : "";
  const client = typeof activeClientType === "function" ? activeClientType() : "";
  const clientLabel = { Official: "官服", Bilibili: "B服", txwy: "繁中服", YoStarEN: "国际服", YoStarJP: "日服", YoStarKR: "韩服" }[client] || client;
  const profile = state.profile?.name ? ` - ${profileLabel(state.profile.name)}` : "";
  el.textContent = `MAA Web${version}${profile}${clientLabel ? ` - ${clientLabel}` : ""}`;
  el.title = el.textContent;
}

function renderView() {
  if (!window.MaaFeatures?.isEnabled(state.currentView) || !window.MaaFeatures?.has(state.currentView) || !$(`view-${state.currentView}`)) {
    state.currentView = window.MaaFeatures?.firstId() || DEFAULT_VIEW;
    persistCurrentView();
  }
  document.querySelectorAll(".view").forEach((view) => view.classList.remove("active"));
  document.querySelectorAll(".navButton").forEach((button) => {
    button.classList.remove("active");
    button.setAttribute("aria-selected", "false");
    button.tabIndex = -1;
  });
  $(`view-${state.currentView}`).classList.add("active");
  const activeNav = document.querySelector(`[data-view="${state.currentView}"]`);
  activeNav?.classList.add("active");
  activeNav?.setAttribute("aria-selected", "true");
  if (activeNav) activeNav.tabIndex = 0;
  setText("viewTitle", window.MaaFeatures?.title(state.currentView) || state.currentView);
  setText("viewSubtitle", profileLabel(state.profile?.name || ""));
  window.MaaFeatures?.render(state.currentView, FEATURE_CONTEXT);
  renderLogs();
}

function switchView(event) {
  const button = event.target.closest("[data-view]");
  if (button && !button.disabled) navigateToView(button.dataset.view);
}

const viewScroll = new WeakMap();
function navigateToView(id) {
  if (!window.MaaFeatures?.has(id) || !window.MaaFeatures.isEnabled(id) || !$(`view-${id}`)) return false;
  closeTaskMenus();
  if (id === state.currentView) return true; // Do not destroy the current editor just to focus a section.
  if (state.currentView === "basement" && typeof canLeaveTaskEditor === "function" && !canLeaveTaskEditor()) return false;
  if (state.currentView === "copilot" && typeof leaveCopilotView === "function" && !leaveCopilotView()) return false;
  const scroller = document.querySelector(".content");
  const positions = viewScroll.get(state.profile) || new Map();
  if (scroller && state.profile) {
    positions.set(state.currentView, scroller.scrollTop);
    viewScroll.set(state.profile, positions);
  }
  // 离开小工具页要停掉截图流，否则后端会一直抓屏。
  if (state.currentView === "tools") {
    if (typeof stopPeepStream === "function") stopPeepStream();
    if (typeof resetRecognitionReview === "function") resetRecognitionReview();
  }
  if (state.currentView === "settings" && typeof clearReportPreview === "function") clearReportPreview();
  if (state.currentView === "settings" && typeof clearWebReleases === "function") clearWebReleases();
  if (state.currentView === "basement" && typeof dismissInfrastSchedule === "function") dismissInfrastSchedule();
  if (typeof closeSanityPlanner === "function") closeSanityPlanner();
  if (typeof closeMaterialPlanner === "function") closeMaterialPlanner();
  state.currentView = id;
  persistCurrentView();
  renderView();
  if (scroller) scroller.scrollTop = positions.get(id) || 0;
  return state.currentView === id;
}

function wireLayoutToggle() {
  const button = $("layoutToggle");
  const shell = document.querySelector(".windowShell");
  const key = "maa-web.pageFit";
  function apply(fit) {
    shell.classList.toggle("pageFit", fit);
    button.title = fit ? "恢复居中" : "铺满页面";
    button.setAttribute("aria-label", button.title);
    button.setAttribute("aria-pressed", String(fit));
  }
  apply(MaaStorage.get(key) === "true");
  button.addEventListener("click", () => {
    const fit = !shell.classList.contains("pageFit");
    apply(fit);
    MaaStorage.set(key, String(fit));
  });
}

function wireEvents() {
  wireLayoutToggle();
  if (typeof wireSupport === "function") wireSupport();
  if (typeof wireQueuePreview === "function") wireQueuePreview();
  if (typeof wireProfileConflict === "function") wireProfileConflict();
  wireRunReview();
  document.querySelector(".mainNav").addEventListener("click", switchView);
  $("refreshButton").addEventListener("click", () => boot().catch(showError));
  document.addEventListener("click", onDocumentClick);
  document.addEventListener("keydown", onDocumentKeyDown);
  wireSettingsContentScroll();
}

function wireSettingsContentScroll() {
  const content = document.querySelector(".content");
  if (content && typeof onSettingsScroll === "function") {
    content.addEventListener("scroll", onSettingsScroll, { passive: true });
  }
}

function onDocumentClick(event) {
  const material = event.target.closest("[data-material-open]");
  if (material) return openMaterialPlanner(material);
  const sanity = event.target.closest("[data-sanity-open]");
  if (sanity) return openSanityPlanner(sanity);
  const supportButton = event.target.closest("[data-support-open]");
  if (supportButton) return openSupport(supportButton);
  const thumbnail = event.target.closest("[data-log-thumbnail]");
  if (thumbnail) {
    openLogThumbnail(thumbnail.dataset.logThumbnail);
    return;
  }

  const tooltipBtn = event.target.closest("[data-log-tooltip]");
  if (tooltipBtn) {
    toggleLogTooltipPopup(tooltipBtn);
    return;
  }

  if (!event.target.closest(".maaLogTooltipPopup")) {
    closeLogTooltipPopup();
  }

  const addType = event.target.closest("[data-task-add-type]");
  if (addType) {
    if (!isProfileEditingLocked()) {
      try { runFeatureAction("basement", "addTask", { type: addType.dataset.taskAddType }); }
      catch (error) { showError(error); }
    }
    closeTaskTypeMenu();
    return;
  }

  const contextAction = event.target.closest("[data-task-context-action]");
  if (contextAction) {
    if (contextAction.dataset.taskContextAction === "runOnce" && runnerStartBlocked()) {
      showNotice("新任务已暂停，请先核查运行状态。", "warning");
    } else if (!isProfileEditingLocked()) {
      runTaskContextAction(contextAction.dataset.taskContextAction);
    }
    closeTaskContextMenu();
    return;
  }

  if (!event.target.closest("#taskTypeMenu") && !event.target.closest("#addTaskButton")) closeTaskTypeMenu();
  if (!event.target.closest("#taskContextMenu")) closeTaskContextMenu();
}

function onDocumentKeyDown(event) {
  if (event.defaultPrevented || event.isComposing || event.keyCode === 229) return;
  if (typeof handleQuickKey === "function" && handleQuickKey(event)) return;
  if (event.key !== "Escape") return;
  closeLogThumbnail();
  closeLogTooltipPopup();
  closeTaskMenus();
}

let eventSocket = null;

function connectEvents() {
  const protocol = location.protocol === "https:" ? "wss:" : "ws:";
  const socket = new WebSocket(`${protocol}//${location.host}${appUrl("/api/events")}`);
  eventSocket = socket;
  socket.onopen = () => {
    if (eventSocket !== socket || !state.eventsDisconnected) return;
    state.eventsDisconnected = false;
    renderRunnerConnection();
    // Reconnect is read-only. Never replay a start, stop or review request.
    refreshRunnerStatus().catch(showError);
    if (typeof ensureWebUpdateState === "function") ensureWebUpdateState();
  };
  socket.onmessage = (message) => {
    if (eventSocket !== socket) return;
    try {
      addLogItem(JSON.parse(message.data));
    } catch (error) {
      addLocalLog("error", "ui.websocket", "事件解析失败", { message: error.message || String(error) });
    }
    scheduleRefreshStatus();
  };
  socket.onclose = () => {
    if (eventSocket !== socket) return;
    eventSocket = null;
    state.eventsDisconnected = true;
    if (typeof syncMaterialPlanner === "function") syncMaterialPlanner();
    if (typeof dismissInfrastSchedule === "function") dismissInfrastSchedule();
    if (typeof clearReportPreview === "function") clearReportPreview();
    if (typeof clearWebReleases === "function") clearWebReleases();
    if (typeof pauseDaily === "function") pauseDaily("事件连接已断开，重连后请刷新。");
    if (typeof disconnectRunMonitor === "function") disconnectRunMonitor();
    renderRunnerConnection();
    if (typeof invalidateTimerForecast === "function") invalidateTimerForecast("事件连接已断开，原预览已清除。请刷新列表核对。");
    if (typeof syncCopilotReview === "function") syncCopilotReview();
    setTimeout(reconnectEvents, 2000);
  };
}

async function reconnectEvents() {
  try {
    if (await checkAccess()) connectEvents();
  } catch {
    setTimeout(reconnectEvents, 2000);
  }
}

async function boot() {
  await ensureMaaLogView();
  await loadCapabilities();
  renderMainNav();
  await loadOptions();
  await loadProfiles();
  await refreshStatus().catch(showError);
  await loadLogCards();
  if (typeof loadSchedulerConfig === "function") await loadSchedulerConfig();
  await loadPostActionConfig();
  if (typeof loadUpdateConfig === "function") await loadUpdateConfig();
  if (typeof loadVersionInfo === "function") await loadVersionInfo();
  if (typeof loadAdapterConfig === "function") await loadAdapterConfig();
  if (typeof loadNotificationConfig === "function") loadNotificationConfig();
  if (typeof loadInferenceConfig === "function") loadInferenceConfig();
  if (typeof loadRemoteConfig === "function") loadRemoteConfig();
  if (typeof loadRunnerConfig === "function") loadRunnerConfig();
  renderAll();
}

async function startConsole() {
  wireAccess();
  if (!await checkAccess()) return;
  patchSettingsInternalScroll();
  registerAppFeatures();
  wireEvents();
  connectEvents();
  await boot();
  if (typeof wireQuickActions === "function") wireQuickActions();
}

startConsole().catch(showError);
