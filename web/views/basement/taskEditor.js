// Don't round-trip UI defaults into older files just by selecting or copying.
let lastTaskForm = null;
let taskFormRejected = false;

function canLeaveTaskEditor() {
  // A failed change deliberately leaves some free-form inputs in place. Do not
  // let a view change silently discard that correction or schedule a save.
  if (!taskFormRejected || taskFormValues() === lastTaskForm) return true;
  return window.confirm("当前任务有未通过校验的输入。切换页面将丢弃这部分输入，不会保存。仍要离开吗？");
}
function taskFormValues() {
  const controls = $("taskEditor")?.querySelectorAll?.("input,select,textarea");
  return controls ? JSON.stringify(Array.from(controls).filter(c => c.id !== "fightStageDraft" && c.id !== "paramAdbAddress" && !c.hasAttribute?.("data-stock-total")
    && !c.hasAttribute?.("data-theme-name") && !c.closest?.("[data-progress-draft], [data-inventory-draft]"))
    .map(c => c.dataset?.fightStages !== undefined ? [c.id, c.value, c.checked, c.readOnly] : [c.id || c.name, c.value, c.checked])) : null;
}

function collectStageChange(task, values) {
  if (task.type !== "Fight" || !lastTaskForm || !values) return false;
  const rows = JSON.parse(values);
  const stages = rows.filter(([field]) => field === "paramStagePlan");
  if (!stages.length) return false;
  // Preserve absent legacy fields (times, medicine, drops) when only changing
  // the stage. Any other pending edit must still pass the full form validator.
  const rest = fields => JSON.stringify(fields.filter(([field]) => field !== "paramStagePlan"));
  if (rest(rows) !== rest(JSON.parse(lastTaskForm))) return false;
  const plan = collectFightStageValues(task.params, stages.map(([, value]) => value));
  task.params = {...task.params, stage_plan:plan, stage:plan[0]};
  return true;
}

function renderEditor() {
  const task = selectedTask();
  if (task && state.settingMode === "advanced" && !taskSupportsAdvanced(task.type)) {
    state.settingMode = "general";
    persistSettingMode();
  }
  $("taskEditor").className = task ? "taskEditor" : "taskEditor empty";
  $("taskEditor").innerHTML = renderTaskEditor(task, escapeHtml, state.settingMode);
  lastTaskForm = taskFormValues();
  taskFormRejected = false;
  renderSettingModeButtons();
  syncProfileEditingControls();
}

function selectedTask() {
  return state.profile?.tasks?.[state.selectedTask] || null;
}

function preferredTaskIndex(tasks, index = state.selectedTask) {
  if (!tasks?.length) return 0;
  return Math.max(0, Math.min(index, tasks.length - 1));
}

function collectTaskForm() {
  // The hidden basement DOM may still belong to the previous profile. Its
  // change handler already collected edits before navigating to Settings.
  if (state.currentView && state.currentView !== "basement") return;
  const task = selectedTask();
  if (isProfileEditingLocked() || !task || !$("taskIdInput")) return;
  const values = taskFormValues();
  if (values !== null && values === lastTaskForm) return;
  if (!collectStageChange(task, values)) collectTaskEditor(task);
  lastTaskForm = values;
  return true;
}

function switchSettingMode(event) {
  const button = event.target.closest("[data-setting-mode]");
  if (!button || button.disabled) return;
  setSettingMode(button.dataset.settingMode);
}

function setSettingMode(mode) {
  if (mode !== "general" && mode !== "advanced") return;
  if (isProfileEditingLocked()) return;
  const changed = collectTaskForm();
  state.settingMode = mode;
  persistSettingMode();
  renderEditor();
  if (changed) scheduleSave();
}

function renderSettingModeButtons() {
  const task = selectedTask();
  const supportsAdvanced = task ? taskSupportsAdvanced(task.type) : false;
  const locked = isProfileEditingLocked();
  document.querySelectorAll("[data-setting-mode]").forEach((button) => {
    button.classList.toggle("active", button.dataset.settingMode === state.settingMode);
    button.disabled = locked || (button.dataset.settingMode === "advanced" && !supportsAdvanced);
  });
}

function onTaskEditorChange(event) {
  if (isProfileEditingLocked()) {
    event.preventDefault();
    renderEditor();
    return;
  }
  if (selectedTask()?.type === "DepotMaintain" && handleInventoryDraft(event.target)) return;
  if (event.target.id === "paramAdbAddress" && selectedTask()?.type === "StartUp") {
    return commitAdbAddress(event.target.value, event.target, "basement");
  }
  if (event.target.id === "paramTouchMode" && !confirmTouchMode(event.target,
      touchModeLabel(state.profile?.adb?.touch_mode || selectedTask()?.params?.touch_mode))) return;
  if (selectedTask()?.type === "SwitchTheme") syncSwitchThemeForm(event.target);
  if (selectedTask()?.type === "Custom") syncCustomSummary(event.target);
  if (selectedTask()?.type === "OperProgress" && event.target.closest?.("[data-progress-draft]")) {
    refreshProgressionPreview();
    return;
  }
  if (event.target.id === "paramInfrastFileSelect" && typeof onInfrastFileSelect === "function") {
    onInfrastFileSelect(event.target);
  }
  if (event.target.id === "paramInfrastFilename" && $("paramInfrastFileSelect")) {
    const files = $("paramInfrastFileSelect");
    files.value = Array.from(files.options).some(row => row.value === event.target.value) ? event.target.value : "";
  }
  if (event.target.hasAttribute?.("data-stock-total")) return;
  if (event.target.id !== "taskTypeInput") {
    if (selectedTask()?.type === "Award" && !confirmAwardChange(event.target)) {
      renderEditor();
      return;
    }
    const fight = selectedTask()?.type === "Fight";
    if (fight) clearFightPlan();
    if (fight && (event.target.dataset.fightDay !== undefined || event.target.dataset.fightStages !== undefined)) {
      updateFightWeek(event.target);
    }
    try {
      collectTaskForm();
      taskFormRejected = false;
    } catch (error) {
      taskFormRejected = true;
      // 严格校验失败时撤销本次输入，不能把无效/重复目标写入自动保存队列。
      if (fight && event.target.closest('[data-drop-row], #paramSeries, #paramTimes, [name="paramStagePlan"], [data-fight-stages]')) renderEditor();
      if (["Recruit", "Infrast", "Mall", "Award", "Roguelike", "Reclamation", "OperProgress", "DepotMaintain"].includes(selectedTask()?.type)) renderEditor();
      showError(error);
      return;
    }
    if (["paramReclamationTheme","paramReclamationStrategy"].includes(event.target.id)) {
      renderEditor();
      $(event.target.id)?.focus({preventScroll:true});
    }
    if (event.target.id === "paramTouchMode") {
      renderEditor();
      $("paramTouchMode")?.focus({preventScroll:true});
    }
    if (selectedTask()?.type === "Recruit") {
      syncRecruitForm(selectedTask().params);
      lastTaskForm = taskFormValues();
    }
    if (selectedTask()?.type === "UserDataUpdate" && $("userDataSummary")) {
      const params = selectedTask().params;
      const option = $("skip_if_yituliu_synced");
      $("paramOperBoxSource").disabled = !(params.update_oper_box ?? true);
      refreshUserDataBinding();
      option.disabled = !canUseSyncedRoster(params);
      option.checked = !option.disabled && params.skip_if_yituliu_synced === true;
      $("userDataSummary").textContent = userDataSummary(params);
      lastTaskForm = taskFormValues();
    }
    if (selectedTask()?.type === "Mall") {
      syncMallForm(selectedTask().params);
      lastTaskForm = taskFormValues();
    }
    if (selectedTask()?.type === "Award") {
      syncAwardForm(selectedTask().params);
      lastTaskForm = taskFormValues();
    }
    if (selectedTask()?.type === "Roguelike") {
      syncRoguelikeForm(selectedTask().params, event.target);
      lastTaskForm = taskFormValues();
    }
    if (selectedTask()?.type === "OperProgress") {
      refreshProgressionPreview();
      lastTaskForm = taskFormValues();
    }
    if (selectedTask()?.type === "DepotMaintain") {
      syncInventoryForm(event.target);
      lastTaskForm = taskFormValues();
    }
    if (selectedTask()?.type === "Infrast") {
      if (event.target.id === "paramInfrastMode") renderEditor();
      else {
        syncInfrastForm(selectedTask().params);
        if ($("paramInfrastPlanIndex")) $("paramInfrastPlanIndex").disabled = $("paramInfrastPlanMode").value === "period";
        lastTaskForm = taskFormValues();
      }
    }
    if (fight) {
      if ($("fightWeek0")) {
        syncFightWeek(selectedTask().params);
        lastTaskForm = taskFormValues();
      }
      if (event.target.id === "paramSeries") $("fightSeriesWarning")?.remove();
      const note = $("fightReopenNote");
      if (note) note.innerHTML = fightReopenNote(selectedTask().params);
      const advice = $("fightStageAdvice"), series = $("fightSeriesAdvice");
      if (advice) advice.innerHTML = fightStageAdvice(selectedTask().params);
      if (series && typeof fightSeriesAdvice === "function") {
        const markup = fightSeriesAdvice(selectedTask().params);
        if (series.innerHTML !== markup) series.innerHTML = markup;
      }
    }
    renderTasks();
    renderStageTips();
    scheduleSave();
    return;
  }
  const task = selectedTask();
  if (event.target.value === "StartUp" && state.profile.tasks.some(row => row !== task && row.type === "StartUp")) {
    event.target.value = task.type;
    showNotice("队列已有开始唤醒，请直接编辑原任务。", "warning");
    return;
  }
  task.type = event.target.value;
  task.params = defaultParams(task.type);
  renderEditor();
  renderTasks();
  renderStageTips();
  scheduleSave();
}

function onTaskEditorClick(event) {
  if (isProfileEditingLocked()) {
    event.preventDefault();
    return;
  }
  const accountAction = event.target.closest("[data-startup-account]");
  const address = event.target.closest("[data-adb-choice]");
  if (address && selectedTask()?.type === "StartUp") return chooseAdbAddress(address, "basement");
  const theme = event.target.closest("[data-theme-edit]");
  if (theme && selectedTask()?.type === "SwitchTheme") return editSwitchTheme(theme);
  if (accountAction && selectedTask()?.type === "StartUp") return editStartUpAccount(accountAction);
  const recruit = event.target.closest("[data-recruit-action]");
  if (recruit && selectedTask()?.type === "Recruit") return editRecruit(recruit);
  const mall = event.target.closest("[data-mall-action]");
  if (mall && selectedTask()?.type === "Mall") return editMall(mall);
  const award = event.target.closest("[data-award-action]");
  if (award && selectedTask()?.type === "Award") return editAward(award);
  const rogue = event.target.closest("[data-rogue-action]");
  if (rogue && selectedTask()?.type === "Roguelike") return editRoguelike(rogue);
  if (selectedTask()?.type === "Infrast") {
    const shift = event.target.closest("[data-shift-action]");
    if (shift) return editInfrastSchedule(shift);
    const facility = event.target.closest("[data-facility-action]");
    if (facility) return editInfrastFacilities(facility);
  }
  if (event.target.closest("[data-fight-preview]") && selectedTask()?.type === "Fight") return previewFightPlan();
  const remaining = event.target.closest("[data-remaining-id]");
  if (remaining) return openRemainingSanity(remaining);
  const expired = event.target.closest("[data-expired-stage]");
  if (expired && selectedTask()?.type === "Fight") return resetExpiredFightStage(expired);
  const series = event.target.closest("[data-fight-series]");
  if (series && selectedTask()?.type === "Fight") return editFightSeries(series);
  const stock = event.target.closest("[data-fight-stock]");
  if (stock && selectedTask()?.type === "Fight") return editFightStock(stock);
  const dropButton = event.target.closest("[data-drop-action]");
  const weekButton = event.target.closest("[data-fight-week]");
  if (dropButton || weekButton) {
    if (selectedTask()?.type !== "Fight") return;
    try {
      if (dropButton) editFightDrops(dropButton);
      if (weekButton) {
        if (updateFightWeek(weekButton) === false) return;
        collectTaskForm();
        renderEditor();
        scheduleSave();
      }
    } catch (error) {
      renderEditor();
      showError(error);
    }
    return;
  }
  const progressButton = event.target.closest("[data-progress-action]");
  if (progressButton) {
    editProgressPlans(progressButton);
    return;
  }
  const inventoryButton = event.target.closest("[data-inventory-action]");
  if (inventoryButton) {
    editInventoryTargets(inventoryButton);
    return;
  }
  const stageButton = event.target.closest("[data-stage-action]");
  if (stageButton) {
    updateStagePlan(stageButton);
    return;
  }

}

function resetExpiredFightStage(button) {
  const task = selectedTask(), params = task?.params;
  const index = Number(button.dataset.expiredStage);
  if (task?.type !== "Fight" || !params || params.custom_stage_code || !Number.isInteger(index) || index < 0) return;
  if (params.stage_plan !== undefined && !Array.isArray(params.stage_plan)) return;
  const plan = storedFightStages(params);
  if (plan.length !== (params.stage_plan?.length ?? 1) || !expiredFightStage(plan[index])) return;
  const client = activeClientType();
  const current = () => !button.disabled && button.isConnected && !isProfileEditingLocked() && client === activeClientType() &&
    state.currentView === "basement" && state.settingMode === "general" && selectedTask() === task &&
    task.params === params && !taskFormRejected && taskFormValues() === lastTaskForm &&
    !$("fightStageDraft") && expiredFightStage(plan[index]) && storedFightStages(params)[index] === plan[index];
  if (!current()) {
    if (button.isConnected && ($("fightStageDraft") || taskFormRejected || taskFormValues() !== lastTaskForm)) {
      showError(new Error("请先完成候选编辑或修正无效输入。"));
    }
    return;
  }
  if (!window.confirm(`将常规候选第 ${index + 1} 项 ${plan[index]} 改为「当前/上次」？\n这会保存到配置，可能优先于后面的关卡实际作战并消耗理智。跟随常规的日期也会变更，固定周计划保持不变。`) || !current()) return;
  plan[index] = "";
  task.params = { ...params, stage_plan: plan, stage: plan[0] };
  renderEditor();
  scheduleSave();
  focusFightStage(index);
}

function updateStagePlan(button) {
  const task = selectedTask();
  if (task?.type !== "Fight" || isProfileEditingLocked() || button.disabled || button.isConnected === false) return;
  if (state.settingMode === "advanced" || (state.currentView && state.currentView !== "basement")) return;
  const { stageAction: action, stageIndex } = button.dataset;
  if (action === "add") return openFightStageDraft(task.params);
  const draft = $("fightStageDraft");
  if (action === "cancel") {
    draft?.closest(".fightStageDraft").remove();
    $("taskEditor")?.querySelector('[data-stage-action="add"]')?.focus();
    return;
  }

  const adding = action === "confirm" || action === "fallback";
  if (action === "confirm" && !draft?.value.trim()) return draft?.focus();
  if (!adding && (!["first", "up", "down", "remove"].includes(action) || !/^(0|[1-9]\d*)$/.test(stageIndex))) return;
  let value;
  try {
    if (adding) value = action === "fallback" ? "CurrentStage" : fightStageInputValue(newSupplyCode(draft.value));
    collectTaskForm();
  } catch (error) {
    if (action === "confirm") draft.focus();
    showError(error);
    return;
  }
  const plan = currentStagePlan(task.params);
  const index = Number(stageIndex);
  let target;
  if (adding) {
    if (value === "CurrentStage") {
      const existing = plan.findIndex(stage => normalizeStageValue(stage) === "CurrentStage");
      if (existing >= 0) {
        if (action === "confirm") draft.closest(".fightStageDraft").remove();
        return focusFightStage(existing);
      }
    }
    target = plan.length;
    plan.push(value === "CurrentStage" ? "" : value);
  } else {
    if (plan.length <= 1 || index >= plan.length) return;
    if (action === "remove") {
      plan.splice(index, 1);
      target = Math.min(index, plan.length - 1);
    } else {
      target = action === "first" ? 0 : index + (action === "up" ? -1 : 1);
      if (target < 0 || target >= plan.length || target === index) return;
      const [stage] = plan.splice(index, 1);
      plan.splice(target, 0, stage);
    }
  }

  // 编辑列表不能隐式打开已停用的备选，也不能改动独立的周计划。
  task.params = { ...task.params, stage_plan: plan, stage: plan[0] };
  renderEditor();
  scheduleSave();
  focusFightStage(target, action);
}

function currentStagePlan(params) {
  return storedFightStages(params);
}
