// Closed list: there is deliberately no shortcut to run, approve, save, stop or contact a device.
const quickChoices = [
  ["status", "basement", "运行状态", "查看断线、复核与进度"],
  ["preview", "basement", "校验队列", "只读检查当前或手动队列"],
  ["editor", "basement", "当前任务", "定位参数编辑区"],
  ["logs", "basement", "执行日志", "查看当前卡片与事件"],
  ["records", "tools", "执行战报", "逐轮结果与日周月统计"],
  ["copilot", "copilot", "自动战斗", "前往作业与编队"],
  ["search", "settings", "搜索设置", "按名称或别名查找"],
  ["timer", "settings", "定时计划", "查看跟随配置与快照"],
  ["connection", "settings", "连接设置", "查看 ADB 与模拟器配置"],
  ["support", "", "诊断预览", "核对摘要与备份范围"]
];

function quickStatusText() {
  const notices = [];
  if (state.runReview || state.reviewPending) notices.push("需复核");
  if (state.eventsDisconnected) notices.push("事件断开");
  if (state.runnerStatusUnavailable || state.runnerStatusReady === false) notices.push("状态未确认");
  if (notices.length) return {badge:notices[0], text:notices.join(" · ") + "，请到运行状态核查。", tone:"warn"};
  if (isRunnerBusy()) return {badge:"运行中", text:"正在执行或收尾，编辑限制仍然有效。", tone:"busy"};
  return {badge:"", text:"未检测到正在执行的任务。", tone:"normal"};
}

function syncQuickStatus() {
  const button = $("quickButton");
  if (!button) return;
  const info = quickStatusText();
  const badge = $("quickBadge"), status = $("quickStatus");
  if (badge.textContent !== info.badge) badge.textContent = info.badge;
  badge.hidden = !info.badge;
  button.dataset.tone = status.dataset.tone = info.tone;
  button.setAttribute("aria-label", info.badge ? `快捷操作，${info.badge}` : "快捷操作");
  if (status.textContent !== info.text) status.textContent = info.text;
}

function quickAllowed([key, view]) {
  if (view && !(window.MaaFeatures?.has(view) && window.MaaFeatures.isEnabled(view) && $(`view-${view}`))) return false;
  if (key === "preview") {
    const control = $("queuePreviewButton");
    return !!state.profile && !!control && !control.hidden && !control.disabled;
  }
  if (key === "records") return !!state.profile && typeof setToolsTab === "function";
  if (key === "search") return typeof openSettingsSearch === "function";
  if (key === "support") return typeof openSupport === "function";
  return true;
}

function openQuickActions() {
  const dialog = $("quickDialog");
  if ($("quickButton").disabled || document.querySelector("dialog[open], .maaLogPreview")) return;
  closeTaskMenus();
  closeLogTooltipPopup();
  syncQuickStatus();
  const options = $("quickChoices");
  options.innerHTML = quickChoices.filter(quickAllowed).map(([key, , title, description]) =>
    `<button type="button" data-quick-action="${key}"><strong>${title}</strong><span>${description}</span></button>`).join("");
  dialog.showModal();
  $("quickBody").scrollTop = 0;
  (options.querySelector("button") || $("quickClose")).focus({preventScroll:true});
}

function quickFocus(target) {
  if (!target || target.hidden) return;
  if (target.tabIndex < 0) target.setAttribute("tabindex", "-1");
  target.focus({preventScroll:true});
  target.scrollIntoView({block:"start", inline:"nearest", behavior:"instant"});
}

function activateQuickAction(key) {
  const dialog = $("quickDialog");
  if (!dialog.open || document.querySelector("dialog[open]:not(#quickDialog)")) return;
  const choice = quickChoices.find(([id]) => id === key);
  if (!choice || !quickAllowed(choice)) {
    $("quickStatus").textContent = "此操作已不可用，请关闭后重试。";
    return;
  }
  // Close before navigation. Native dialogs will return focus to the old view,
  // so set the new anchor explicitly without re-clicking a dangerous control.
  dialog.close();
  const view = choice[1];
  if (view && !navigateToView(view)) return;
  if (view) $("nav-" + view)?.focus({preventScroll:true});
  switch (key) {
    case "preview":
      if (quickAllowed(choice)) $("queuePreviewButton").click();
      break;
    case "status":
      quickFocus(!$("runReviewPanel").hidden ? $("runReviewPanel") : !$("eventConnectionWarning").hidden
        ? $("eventConnectionWarning") : document.querySelector("#view-basement .miniStatus"));
      break;
    case "editor": quickFocus($("taskEditor")); break;
    case "logs": quickFocus(document.querySelector("#view-basement .eventColumn")); break;
    case "records":
      setToolsTab(6);
      quickFocus($("toolsViewRoot"));
      break;
    case "copilot": quickFocus($("copilotViewRoot")); break;
    case "search": openSettingsSearch(); break;
    case "timer": case "connection": locateSettingsResult({key}); break;
    case "support": openSupport($("quickButton")); break;
  }
}

function quickShortcut(event) {
  if (event.defaultPrevented || event.repeat || event.isComposing || event.keyCode === 229 || event.altKey || event.shiftKey ||
      !!event.ctrlKey === !!event.metaKey || (event.key !== "/" && event.code !== "Slash")) return false;
  const editable = el => el?.isContentEditable || el?.closest?.('input, textarea, select, [role="textbox"], [role="combobox"], [contenteditable]:not([contenteditable="false"])');
  return !editable(event.target) && !editable(document.activeElement) && $("quickButton")?.disabled === false &&
    !document.querySelector("dialog[open], .maaLogPreview, .taskPopupMenu, .maaLogTooltipPopup, .copilotFilePopup, .miniComboMenu");
}

function moveQuickFocus(event, controls, index, columns) {
  if (index < 0 || !controls.length || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.isComposing || event.keyCode === 229) return false;
  const offsets = {ArrowRight:1, ArrowLeft:-1, ArrowDown:columns, ArrowUp:-columns, Home:-index, End:controls.length-1-index};
  if (!Object.hasOwn(offsets,event.key)) return false;
  const next = controls[(index + offsets[event.key] + controls.length) % controls.length];
  event.preventDefault();
  next.focus();
  return true;
}

function handleQuickKey(event) {
  if (quickShortcut(event)) {
    event.preventDefault();
    openQuickActions();
    return true;
  }
  if (!event.target?.closest?.(".mainNav [role=tab]") || document.querySelector("dialog[open]")) return false;
  const tabs = Array.from(document.querySelectorAll(".mainNav [role=tab]:not(:disabled)"));
  if (!moveQuickFocus(event, tabs, tabs.indexOf(event.target), 1)) return false;
  for (const tab of tabs) tab.tabIndex = tab === document.activeElement ? 0 : -1;
  return true; // Left/right move focus; native Enter and Space perform the view change.
}

function wireQuickActions() {
  const dialog = $("quickDialog"), button = $("quickButton");
  if (!button || !dialog?.showModal) return;
  button.disabled = false;
  syncQuickStatus();
  button.addEventListener("click", openQuickActions);
  $("quickClose").addEventListener("click", () => dialog.close());
  $("quickChoices").addEventListener("click", event => {
    const selected = event.target.closest("[data-quick-action]");
    if (selected && selected.isConnected) activateQuickAction(selected.dataset.quickAction);
  });
  dialog.addEventListener("keydown", event => {
    event.stopPropagation();
    const controls = Array.from(dialog.querySelectorAll("[data-quick-action]"));
    const cols = controls[0]?.offsetTop === controls[1]?.offsetTop ? 2 : 1;
    moveQuickFocus(event, controls, controls.indexOf(event.target), cols);
  });
}
