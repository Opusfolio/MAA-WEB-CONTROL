let draggedTaskIndex = null;
let draggedTaskId = "";

function renderTasks() {
  const tasks = state.profile?.tasks || [];
  closeTaskContextMenu();
  taskUndoState(tasks);
  $("taskList").innerHTML = tasks.map((task, index) => taskListItem(task, index)).join("");
}

function taskListItem(task, index) {
  const active = index === state.selectedTask ? " active" : "";
  const disabled = task.enabled ? "" : " disabled";
  const locked = isProfileEditingLocked();
  const lockedClass = locked ? " locked" : "";
  const draggable = locked ? "false" : "true";
  const title = task.name || task.id;
  const checked = task.enabled ? " checked" : "";
  return `<div class="taskItem${active}${disabled}${lockedClass}" data-task-index="${index}" data-task-id="${escapeHtml(task.id || "")}" draggable="${draggable}">
    <input class="taskEnable" type="checkbox" aria-label="启用${escapeHtml(title)}" data-task-enable="${index}"${checked} />
    <button class="taskNameButton" type="button" data-task-select="${index}">
      <strong>${escapeHtml(title)}</strong>
      <span class="meta">${escapeHtml(task.type)} · ${escapeHtml(task.id)}</span>
    </button>
    <button class="taskConfigButton" type="button" data-task-select="${index}" title="任务设置">⚙</button>
  </div>`;
}

function onTaskClick(event) {
  const target = event.target.closest("[data-task-select]");
  if (!target) return;
  selectTaskIndex(Number(target.dataset.taskSelect));
}

function selectTaskIndex(index) {
  if (!state.profile?.tasks?.[index]) return;
  if (!isProfileEditingLocked()) collectTaskForm();
  state.selectedTask = index;
  persistSelectedTask();
  renderTasks();
  renderEditor();
}

function onTaskEnableChange(event) {
  const checkbox = event.target.closest("[data-task-enable]");
  if (!checkbox) return;
  if (isProfileEditingLocked()) {
    const task = state.profile?.tasks?.[Number(checkbox.dataset.taskEnable)];
    checkbox.checked = Boolean(task?.enabled);
    return;
  }
  setTaskEnabled(Number(checkbox.dataset.taskEnable), checkbox.checked);
}

function setTaskEnabled(index, enabled) {
  applyTaskSelection((row, i) => i === index ? Boolean(enabled) : row.enabled);
}

const BUILTIN_TASK_IDS = new Set([
  "startup", "recruit", "infrast", "fight", "remaining-sanity", "mall", "award", "roguelike", "reclamation"
]);

// Keep one undo of each kind per load, never in saved files or localStorage.
const queueUndo = new WeakMap();
function taskUndoState(tasks) {
  const owner = typeof profileSession !== "undefined" ? profileSession : state.profile;
  if (!owner) return {};
  const signature = JSON.stringify(tasks.map(t => [t.id, t.type]));
  const previous = queueUndo.get(owner);
  if (previous?.signature === signature) return previous;
  const fresh = { signature };
  queueUndo.set(owner, fresh);
  return fresh;
}

function applyTaskSelection(choose) {
  const tasks = state.profile?.tasks;
  if (isProfileEditingLocked() || !tasks) return;
  const next = tasks.map(choose);
  if (!tasks.some((t, i) => t.enabled !== next[i])) return;
  taskUndoState(tasks).selection = tasks.map(t => t.enabled);
  tasks.forEach((task, i) => { task.enabled = next[i]; });
  renderTasks();
  scheduleSave();
}

function undoTaskSelection() {
  const tasks = state.profile?.tasks;
  if (isProfileEditingLocked() || !tasks) return;
  const undo = taskUndoState(tasks);
  if (!undo.selection) return;
  tasks.forEach((task, i) => { task.enabled = undo.selection[i]; });
  delete undo.selection;
  renderTasks();
  scheduleSave();
}

function insertTaskRow(index, row) {
  state.profile.tasks.splice(index, 0, row);
  state.selectedTask = index;
  persistSelectedTask();
  renderTasks();
  renderEditor();
  scheduleSave();
  document.querySelector?.(`[data-task-index="${index}"]`)?.scrollIntoView({ block: "nearest" });
}

function addTask(type) {
  if (isProfileEditingLocked() || !state.profile) return;
  collectTaskForm();
  const tasks = state.profile.tasks;
  if (tasks.length >= 128) return showNotice("队列已满，最多新增至 128 项。", "warning");
  if (type === "StartUp" && tasks.some(t => t.type === type)) return showNotice("队列已有开始唤醒。", "warning");
  const row = defaultTask(type);
  if (type === "StartUp") {
    row.params.client_type = state.profile.adb?.client_type || "Official";
    if (state.profile.adb?.touch_mode) row.params.touch_mode = state.profile.adb.touch_mode;
  }
  insertTaskRow(type === "StartUp" ? 0 : tasks.length, row);
}

function openRemainingSanity(button) {
  const tasks = state.profile?.tasks, source = tasks?.[state.selectedTask];
  if (source?.type !== "Fight" || isRemainingSanityTask(source) || state.currentView !== "basement" ||
      state.settingMode !== "advanced" || isProfileEditingLocked() || button.disabled || !button.isConnected) return;
  const id = button.dataset.remainingId;
  if (taskFormRejected || taskFormValues() !== lastTaskForm) {
    return showNotice("请先完成当前任务的修改并修正无效输入。", "warning");
  }
  if (id) {
    const matches = tasks.filter(t => t.id === id);
    if (matches.length !== 1 || !isRemainingSanityTask(matches[0])) return showNotice("任务已变化，请重新选择。", "warning");
    state.settingMode = "general";
    persistSettingMode();
    selectTaskIndex(tasks.indexOf(matches[0]));
  } else {
    if (tasks.some(t => isRemainingSanityTask(t) || t.id === "remaining-sanity")) {
      return showNotice("剩余理智任务或同名编号已存在，请核对队列。", "warning");
    }
    if (tasks.length >= 128) return showNotice("队列已满，无法新增剩余理智。", "warning");
    const row = {id:"remaining-sanity", name:"剩余理智", type:"Fight", enabled:false, strategy:{},
      params:{...defaultParams("Fight"), stage:"", stage_plan:[], use_medicine:false, use_stone:false,
        use_expiring_medicine:false, use_activity_expire:false, weekly_schedule:false}};
    state.profile.hidden_builtins = (state.profile.hidden_builtins || []).filter(key => key !== row.id);
    state.settingMode = "general";
    persistSettingMode();
    insertTaskRow(state.selectedTask + 1, row);
    showNotice("已在当前任务后新增停用的剩余理智任务。请先添加候选关卡，再按需启用。", "success");
  }
  $("taskEditor")?.scrollTo?.(0, 0);
  const stage = $("fightStageList")?.querySelector?.('[name="paramStagePlan"]');
  (stage || $("taskEditor")?.querySelector?.('[data-stage-action="add"]'))?.focus();
}

function duplicateTask(index) {
  const tasks = state.profile?.tasks;
  if (isProfileEditingLocked() || !tasks?.[index]) return;
  collectTaskForm();
  const source = tasks[index];
  if (source.type === "StartUp") return showNotice("队列已有开始唤醒。", "warning");
  if (tasks.length >= 128) return showNotice("队列已满，无法复制。", "warning");
  const row = cloneObject(source);
  const remaining = isRemainingSanityTask(source);
  row.id = freshTaskId(remaining ? "copy-remaining-" : "copy-");
  row.enabled = false;
  const names = new Set(tasks.map(t => t.name || t.type));
  const base = (source.name || source.type).replace(/ \([0-9]+\)$/, "");
  let n = 2;
  do { row.name = `${base} (${n++})`; } while (names.has(row.name));
  insertTaskRow(index + 1, row);
  showNotice("副本已插入原任务后，默认停用。启用前请核对参数。", "success");
}

function deleteTask(index) {
  if (isProfileEditingLocked()) return;
  const tasks = state.profile?.tasks || [];
  if (!tasks[index]) return;
  collectTaskForm();
  const task = tasks[index];
  const note = task.type === "StartUp" ? "\n删除唤醒会改变账号判断和记录归属，请核对换号及定时。" : "";
  if (!window.confirm(`删除「${task.name || task.id}」？此操作会自动保存。${note}`)) return;
  const [removed] = tasks.splice(index, 1);
  // 内置任务要记进 hidden_builtins，否则后端 complete_profile_tasks 会把它补回来。
  if (removed && BUILTIN_TASK_IDS.has(removed.id)) {
    const hidden = Array.isArray(state.profile.hidden_builtins) ? state.profile.hidden_builtins : [];
    if (!hidden.includes(removed.id)) hidden.push(removed.id);
    state.profile.hidden_builtins = hidden;
  }
  taskUndoState(tasks).deletion = { index, removed };
  state.selectedTask = preferredTaskIndex(tasks, state.selectedTask - (index < state.selectedTask ? 1 : 0));
  persistSelectedTask();
  renderTasks();
  renderEditor();
  scheduleSave();
  showNotice("任务已删除，可在「更多」中撤销。", "info");
}

function undoTaskDeletion() {
  if (isProfileEditingLocked() || !state.profile) return;
  collectTaskForm();
  const tasks = state.profile.tasks;
  const entry = taskUndoState(tasks).deletion;
  if (!entry) return;
  const { index, removed } = entry;
  if (tasks.some(t => t.id === removed.id || (removed.type === "StartUp" && t.type === "StartUp"))) {
    return showNotice("任务编号或唤醒设置已冲突，不能恢复。", "warning");
  }
  if ((removed.enabled || removed.type === "StartUp") && !window.confirm(
    `恢复「${removed.name || removed.id}」及其原有设置？${removed.enabled ? "将恢复勾选，跟随配置的定时也会生效。" : "请复核唤醒账号。"}`)) return;
  if (BUILTIN_TASK_IDS.has(removed.id)) {
    state.profile.hidden_builtins = (state.profile.hidden_builtins || []).filter(id => id !== removed.id);
  }
  insertTaskRow(index, removed);
}

function renameTask(index) {
  if (isProfileEditingLocked()) return;
  const task = state.profile?.tasks?.[index];
  if (!task) return;
  collectTaskForm();
  const currentName = task.name || task.id;
  const nextName = prompt("重命名任务", currentName);
  if (nextName === null) return;
  const trimmed = nextName.trim();
  if (!trimmed || trimmed === currentName) return;
  task.name = trimmed;
  renderTasks();
  renderEditor();
  scheduleSave();
}

async function runTaskOnce(index) {
  if (isRunnerBusy()) {
    addLocalLog("warning", "task.once", "当前有任务在运行，请先停止");
    return;
  }
  try {
    const generation = checkRunnerStart();
    if (typeof manualQueueActive === "function" && manualQueueActive()) {
      return openManualQueue({ scope: "single", index, preview: true });
    }
    // 先收集屏幕上的表单，否则单次运行用的是上一次保存的旧参数。
    collectTaskForm();
    const task = state.profile?.tasks?.[index];
    if (!task) return;
    // Preserve the first configured StartUp even before autosave: the server
    // must see a disabled named wake-up, not infer an anonymous single run.
    const onceProfile = { ...state.profile, tasks: state.profile.tasks
      .map((t, i) => ({ ...t, enabled: i === index }))
      .filter(t => t.enabled || t.type === "StartUp") };
    const session = profileSession;
    checkProfileSession(session);
    const version = profileEditVersion;
    if (session.pending) await session.pending;
    if (version !== profileEditVersion || isRunnerBusy()) throw new Error("配置或运行状态已变化，请重新核对。");
    checkRunnerStart(generation);
    addLocalLog("info", "task.once", `单次运行：${task.name || task.id}`);
    await profileRequest(session, "/api/run", {
      method: "POST",
      body: JSON.stringify({ profile: onceProfile })
    });
    await refreshStatus();
  } catch (error) {
    showError(error);
  }
}

function reorderTask(from, target, insertAfter) {
  if (isProfileEditingLocked()) return;
  const tasks = state.profile?.tasks || [];
  if (!tasks[from] || !tasks[target]) return;
  let to = insertAfter ? target + 1 : target;
  if (from < to) to -= 1;
  if (from === to) return;
  collectTaskForm();
  const [task] = tasks.splice(from, 1);
  tasks.splice(to, 0, task);
  // Legacy duplicate IDs can make even a real reorder look identical.
  const undo = taskUndoState(tasks);
  delete undo.selection;
  delete undo.deletion;
  updateSelectedTaskAfterReorder(from, to);
  persistSelectedTask();
  renderTasks();
  renderEditor();
  scheduleSave();
}

function updateSelectedTaskAfterReorder(from, to) {
  if (state.selectedTask === from) {
    state.selectedTask = to;
  } else if (from < state.selectedTask && state.selectedTask <= to) {
    state.selectedTask -= 1;
  } else if (to <= state.selectedTask && state.selectedTask < from) {
    state.selectedTask += 1;
  }
}

function clearTasks() {
  applyTaskSelection(() => false);
}

function selectAllTasks() {
  applyTaskSelection(row => row.type === "Roguelike" ? row.enabled : true);
}

function invertTasks() {
  applyTaskSelection(row => row.type === "Roguelike" ? row.enabled : !row.enabled);
}

function onAddTaskButtonClick(event) {
  event.preventDefault();
  event.stopPropagation();
  closeTaskContextMenu();
  if (isProfileEditingLocked()) return;
  toggleTaskTypeMenu(event.currentTarget);
}

function addTaskTypeOptions() {
  return ADD_TASK_TYPES
    .filter(type => type !== "StartUp" || !state.profile?.tasks?.some(t => t.type === type))
    .filter((type) => typeof taskDefinition !== "function" || taskDefinition(type).enabled !== false)
    .map((type) => ({
      id: type,
      title: taskMenuTitle(type)
    }));
}

function taskMenuTitle(type) {
  const localizedTitle = typeof TASK_NAMES !== "undefined" && TASK_NAMES ? TASK_NAMES[type] : "";
  if (typeof localizedTitle === "string" && localizedTitle) return localizedTitle;
  if (typeof taskDefinition === "function") {
    const definition = taskDefinition(type);
    if (typeof definition?.title === "string" && definition.title) return definition.title;
  }
  return type;
}

function toggleTaskTypeMenu(anchor) {
  if ($("taskTypeMenu")) {
    closeTaskTypeMenu();
    return;
  }
  const menu = document.createElement("div");
  menu.id = "taskTypeMenu";
  menu.className = "taskPopupMenu taskTypeMenu";
  menu.innerHTML = addTaskTypeOptions().map((task) => (
    `<button type="button" data-task-add-type="${escapeHtml(task.id)}">
      <strong>${escapeHtml(task.title)}</strong>
      <span>${escapeHtml(task.id)}</span>
    </button>`
  )).join("");
  document.body.appendChild(menu);
  placeMenu(menu, anchor.getBoundingClientRect().left, anchor.getBoundingClientRect().bottom + 4);
}

function onTaskContextMenu(event) {
  const item = event.target.closest("[data-task-index]");
  if (!item) return;
  event.preventDefault();
  if (isProfileEditingLocked()) return;
  closeTaskTypeMenu();
  showTaskContextMenu(Number(item.dataset.taskIndex), event.clientX, event.clientY);
}

function openTaskActions(event) {
  event.stopPropagation();
  closeTaskTypeMenu();
  if (isProfileEditingLocked() || !state.profile) return;
  if ($("taskContextMenu")) return closeTaskContextMenu();
  const anchor = event.currentTarget.getBoundingClientRect();
  showTaskContextMenu(state.selectedTask, anchor.left, anchor.bottom + 4);
  $("taskContextMenu").querySelector("button:not(:disabled)")?.focus({ preventScroll: true });
}

function showTaskContextMenu(index, x, y) {
  closeTaskContextMenu();
  const tasks = state.profile.tasks;
  const row = tasks[index];
  const undo = taskUndoState(tasks);
  const menu = document.createElement("div");
  menu.id = "taskContextMenu";
  menu.className = "taskPopupMenu taskContextMenu";
  menu.dataset.taskIndex = index;
  const action = (key, text, disabled = false) => `<button type="button" data-task-context-action="${key}"
    ${key === "delete" ? 'class="danger"' : ""}${disabled ? " disabled" : ""}>${text}</button>`;
  const canCopy = row && row.type !== "StartUp";
  menu.innerHTML = `<div class="taskMenuNote">全选和反选保持肉鸽勾选不变</div>
    ${action("invert", "反选", !tasks.length)}
    ${action("undoSelection", "撤销勾选", !undo.selection)}
    ${action("undoDelete", "撤销删除", !undo.deletion)}
    ${row ? `<div class="taskMenuNote">${index + 1}. ${escapeHtml(row.name || row.id)}</div>
    ${action("up", "上移", index === 0)}${action("down", "下移", index === tasks.length - 1)}
    ${action("rename", "重命名")}${action("delete", "删除")}
    ${action("copy", "复制到本队列", !canCopy || tasks.length >= 128)}
    ${action("copyTo", "复制到其他配置…", !canCopy || row.type === "CloseDown" || state.profiles.length < 2)}
    ${action("runOnce", "单次运行")}${action("runFrom", "从此处运行…")}` : ""}`;
  document.body.appendChild(menu);
  $("taskMoreButton").setAttribute("aria-expanded", "true");
  placeMenu(menu, x, y);
}

function runTaskContextAction(action) {
  const index = Number($("taskContextMenu")?.dataset.taskIndex);
  if (isProfileEditingLocked() || !Number.isInteger(index)) return;
  try {
    if (action === "invert") invertTasks();
    if (action === "undoSelection") undoTaskSelection();
    if (action === "undoDelete") undoTaskDeletion();
    if (action === "up") reorderTask(index, index - 1, false);
    if (action === "down") reorderTask(index, index + 1, true);
    if (action === "copy") duplicateTask(index);
    if (action === "copyTo") openTaskCopy(index);
    if (action === "runOnce") runTaskOnce(index);
    if (action === "runFrom") openManualQueue({ scope: "from", index });
    if (action === "rename") renameTask(index);
    if (action === "delete") deleteTask(index);
  } catch (error) { showError(error); }
}

function placeMenu(menu, x, y) {
  const margin = 8;
  const left = Math.min(x, window.innerWidth - menu.offsetWidth - margin);
  const top = Math.min(y, window.innerHeight - menu.offsetHeight - margin);
  menu.style.left = `${Math.max(margin, left)}px`;
  menu.style.top = `${Math.max(margin, top)}px`;
}

function closeTaskMenus() {
  closeTaskTypeMenu();
  closeTaskContextMenu();
}

function closeTaskTypeMenu() {
  $("taskTypeMenu")?.remove();
}

function closeTaskContextMenu() {
  const menu = $("taskContextMenu");
  if (!menu) return;
  if (menu.contains(document.activeElement)) $("taskMoreButton").focus({ preventScroll: true });
  menu.remove();
  $("taskMoreButton").setAttribute("aria-expanded", "false");
}

function onTaskDragStart(event) {
  const item = event.target.closest("[data-task-index]");
  if (!item) return;
  if (isProfileEditingLocked()) {
    event.preventDefault();
    return;
  }
  const index = Number(item.dataset.taskIndex);
  const task = state.profile?.tasks?.[index];
  if (!task) {
    event.preventDefault();
    return;
  }
  draggedTaskIndex = index;
  draggedTaskId = String(task.id || item.dataset.taskId || "");
  item.classList.add("dragging");
  event.dataTransfer.effectAllowed = "move";
  event.dataTransfer.setData("text/plain", String(draggedTaskIndex));
}

function onTaskDragOver(event) {
  if (isProfileEditingLocked()) return;
  const item = event.target.closest("[data-task-index]");
  if (!item || draggedTaskIndex === null) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = "move";
  markTaskDropTarget(item, event.clientY);
}

function onTaskDragLeave(event) {
  const item = event.target.closest("[data-task-index]");
  if (item && !item.contains(event.relatedTarget)) clearTaskDropMarks(item);
}

function onTaskDrop(event) {
  if (isProfileEditingLocked()) return;
  const item = event.target.closest("[data-task-index]");
  if (!item || draggedTaskIndex === null) return;
  event.preventDefault();
  event.stopPropagation();
  const from = resolveDraggedTaskIndex();
  const target = resolveTaskIndex(item.dataset.taskId || "", Number(item.dataset.taskIndex));
  const insertAfter = isAfterTaskMidline(item, event.clientY);
  resetTaskDragState();
  clearAllTaskDragState();
  reorderTask(from, target, insertAfter);
}

function onTaskDragEnd() {
  resetTaskDragState();
  clearAllTaskDragState();
}

function resolveDraggedTaskIndex() {
  return resolveTaskIndex(draggedTaskId, draggedTaskIndex);
}

function resolveTaskIndex(taskId, fallbackIndex) {
  const tasks = state.profile?.tasks || [];
  const id = String(taskId || "");
  if (id) {
    const matches = tasks
      .map((task, index) => (String(task.id || "") === id ? index : -1))
      .filter((index) => index >= 0);
    if (matches.length === 1) return matches[0];
  }
  return Number.isInteger(fallbackIndex) ? fallbackIndex : -1;
}

function resetTaskDragState() {
  draggedTaskIndex = null;
  draggedTaskId = "";
}

function markTaskDropTarget(item, y) {
  document.querySelectorAll(".taskItem.dropBefore, .taskItem.dropAfter").forEach(clearTaskDropMarks);
  item.classList.toggle("dropAfter", isAfterTaskMidline(item, y));
  item.classList.toggle("dropBefore", !isAfterTaskMidline(item, y));
}

function isAfterTaskMidline(item, y) {
  const rect = item.getBoundingClientRect();
  return y > rect.top + rect.height / 2;
}

function clearTaskDropMarks(item) {
  item.classList.remove("dropBefore", "dropAfter");
}

function clearAllTaskDragState() {
  document.querySelectorAll(".taskItem").forEach((item) => {
    item.classList.remove("dragging", "dropBefore", "dropAfter");
  });
}
