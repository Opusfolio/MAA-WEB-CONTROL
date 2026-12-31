function renderSettingsView() {
  const root = $("settingsViewRoot");
  if (!root) return;
  syncSettingsConfigs();
  syncSettingsFromProfile();
  // 整页 innerHTML 重建会丢焦点并把滚动条弹回折叠块顶部，重建前后要还原。
  const restore = captureSettingsFocus();
  root.innerHTML = `
    <aside class="settingsSideNav" aria-label="设置分区">
      <button type="button" data-settings-search aria-haspopup="dialog"><svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><circle cx="6.5" cy="6.5" r="4.7"/><path d="m10 10 4.5 4.5"/></svg>搜索设置</button>
      ${SETTINGS_BASIC.map(settingsNavButton).join("")}
      <button type="button" data-advanced-settings-toggle aria-expanded="${SETTINGS_STATE.showAdvancedSettings}"
        aria-controls="${SETTINGS_ADVANCED.map(section => "advanced-" + section.key).join(" ")}"
        title="${SETTINGS_ADVANCED.map(section => section.title).join("、")}">${SETTINGS_STATE.showAdvancedSettings ? "隐藏高级设置" : "显示高级设置"}</button>
      ${SETTINGS_ADVANCED.map(settingsNavButton).join("")}
    </aside>
    <section class="settingsContent">
      ${SETTINGS_DISPLAY_ORDER.map((section) => settingsSection(section, section.render())).join("")}
    </section>
  `;
  const settingsContent = root.querySelector(".settingsContent");
  if (settingsContent) settingsContent.addEventListener("scroll", onSettingsScroll, { passive: true });
  syncSettingsEditingLock();
  if (typeof ensureWebUpdateState === "function") ensureWebUpdateState();
  if ($("timerSnapshotDialog")?.open || $("timerForecastDialog")?.open || $("profileTransferDialog")?.open || $("settingsSearchDialog")?.open ||
      $("quickDialog")?.open || $("supportDialog")?.open) return; // 弹窗关闭时聚焦新渲染的原控件。
  const restored = restoreSettingsFocus(restore);
  if (!restored && typeof state !== "undefined" && state.currentView === "settings") {
    requestAnimationFrame(() => {
      if (state.currentView === "settings" && settingsContent?.isConnected && settingsScrollContainer() === settingsContent &&
          !document.querySelector("dialog[open]") &&
          !settingsContent.contains(document.activeElement)) scrollSettingsSection(SETTINGS_STATE.selected, "auto");
    });
  }
}

function captureSettingsFocus() {
  const active = document.activeElement;
  const field = active?.dataset?.settingsField;
  if (!field) return null;
  const scroller = typeof settingsScrollContainer === "function" ? settingsScrollContainer() : document.querySelector(".content");
  return {
    field,
    scrollTop: scroller ? scroller.scrollTop : 0,
    selectionStart: typeof active.selectionStart === "number" ? active.selectionStart : null,
    selectionEnd: typeof active.selectionEnd === "number" ? active.selectionEnd : null
  };
}

function restoreSettingsFocus(snapshot) {
  if (!snapshot) return false;
  const next = document.querySelector(`[data-settings-field="${snapshot.field}"]`);
  if (!next) return false;
  const scroller = typeof settingsScrollContainer === "function" ? settingsScrollContainer() : document.querySelector(".content");
  if (scroller) scroller.scrollTop = snapshot.scrollTop;
  next.focus({ preventScroll: true });
  if (snapshot.selectionStart !== null && typeof next.setSelectionRange === "function") {
    try {
      next.setSelectionRange(snapshot.selectionStart, snapshot.selectionEnd);
    } catch {
      // number/select 类型不支持选区，忽略
    }
  }
  return true;
}

function wireSettingsView() {
  const root = $("settingsViewRoot");
  if (!root || settingsWired) return;
  root.addEventListener("click", onSettingsClick);
  root.addEventListener("change", onSettingsChange);
  root.addEventListener("input", onSettingsInput);
  wireTimerSnapshot();
  wireTimerForecast();
  window.addEventListener("scroll", onSettingsScroll, { passive: true });
  settingsWired = true;
}

function settingsAdvancedAttributes(section) {
  if (!section.advanced) return "";
  return " data-advanced-settings" + (SETTINGS_STATE.showAdvancedSettings ? "" : " hidden");
}

function settingsNavButton(section) {
  const index = section.index;
  const active = SETTINGS_STATE.selected === index ? " active" : "";
  return `<button class="settingsNavItem${active}" type="button" data-settings-nav="${index}"${settingsAdvancedAttributes(section)}${active ? ' aria-current="location"' : ''}>${escapeHtml(section.title)}</button>`;
}

function settingsSection(section, body) {
  const expanded = SETTINGS_STATE.expanded[section.key];
  const icon = expanded ? "⌃" : "⌄";
  const hidden = expanded ? "" : " hidden";
  const group = section.advanced ? ` id="advanced-${section.key}"${settingsAdvancedAttributes(section)}` : "";
  return `<section class="settingsFold" data-settings-section="${section.key}"${group}>
    <button class="settingsFoldHead" type="button" data-settings-toggle="${section.key}" aria-expanded="${!!expanded}" aria-controls="settingsFold-${section.key}">
      <strong>${escapeHtml(section.title)}</strong><span>${icon}</span>
    </button>
    <div id="settingsFold-${section.key}" class="settingsFoldBody"${hidden}>${body}</div>
  </section>`;
}

const SETTINGS_ACTION_NAMES = ["selectSection", "toggleSection", "addConfig", "deleteConfig", "persist"];
const SETTINGS_ACTIONS = Object.fromEntries(
  SETTINGS_ACTION_NAMES.map((action) => [action, (payload) => runSettingsAction(action, payload)])
);

if (window.MaaFeatures) {
  window.MaaFeatures.register("settings", {
    id: "settings",
    order: 3,
    title: "设置",
    render: renderSettingsView,
    wire: wireSettingsView,
    actions: SETTINGS_ACTIONS,
    getState: () => SETTINGS_STATE,
    persist: persistSettingsState
  });
}
