const POST_ACTION_OPTIONS = [
  { label: "无动作", value: "none" },
  { label: "退出游戏", value: "exit_game" },
  { label: "停止 redroid 容器", value: "stop_redroid" },
  { label: "自定义命令…", value: "run_command" }
];
const POST_ACTION_VALUES = new Set(POST_ACTION_OPTIONS.map((option) => option.value));
const COMMAND_STOP_OPTIONS = [
  ["skip", "手动停止时跳过命令"],
  ["legacy", "仅立即停止时沿用旧设置"],
  ["manual", "手动停止时也执行命令"]
];
// Opening the editor does not opt a stored command back in. The wire value
// remains "none" while paused, including for older scheduler versions.
let postCommandEditing = false;

function normalizePostAction(action = {}) {
  const source = action && typeof action === "object" ? action : {};
  const type = POST_ACTION_VALUES.has(source.type) ? source.type : "none";
  const timeout = Number(source.command_timeout_seconds);
  const policy = !Object.hasOwn(source, "command_stop_policy") && type === "run_command" ? "legacy" : source.command_stop_policy;
  return {
    type,
    command_stop_policy: type === "run_command" && COMMAND_STOP_OPTIONS.some(([key]) => key === policy) ? policy : "skip",
    only_if_no_other_maa: Boolean(source.only_if_no_other_maa),
    command: typeof source.command === "string" ? source.command : "",
    command_timeout_seconds: Number.isFinite(timeout) ? Math.max(1, Math.min(3600, Math.round(timeout))) : 60
  };
}

function renderPostActionControl() {
  const root = document.querySelector(".afterRun");
  if (!root) return;
  const action = normalizePostAction(state.postAction);
  const enabled = action.type === "run_command";
  const showCommand = enabled || (action.type === "none" && postCommandEditing);
  const current = showCommand ? "run_command" : action.type;
  const disabled = isRunnerBusy() ? ' disabled data-lock-disabled="0"' : "";
  const toggleDisabled = !enabled && !action.command.trim() ? " disabled" : disabled;
  root.innerHTML = `<label class="afterRunLabel" for="postActionInput">完成后</label>
    <select id="postActionInput" class="afterRunSelect" title="退出游戏和停止 redroid 容器只在本轮成功后执行。停止容器会影响使用同一容器的所有会话。"${disabled}>
      ${POST_ACTION_OPTIONS.map((option) => {
        const selected = option.value === current ? " selected" : "";
        return `<option value="${escapeHtml(option.value)}"${selected}>${escapeHtml(option.label)}</option>`;
      }).join("")}
    </select>
    ${showCommand ? `<input id="postActionCommandInput" class="afterRunCommand" aria-label="后置命令" placeholder="docker stop redroid" value="${escapeHtml(action.command)}"${disabled} />
    <div class="afterRunCommandOptions"><label><input id="postActionCommandEnabled" type="checkbox"${enabled ? " checked" : ""}${toggleDisabled}>启用命令</label>
      <label><input id="postActionTimeoutInput" class="afterRunTimeout" type="number" min="1" max="3600" value="${action.command_timeout_seconds}"${disabled} aria-label="命令超时秒数" /> 秒</label></div>
    ${enabled ? `<select id="postActionStopPolicy" class="afterRunSelect" aria-label="手动停止时的命令规则"
      title="手动停止包括立即停止、远控停止和战斗后停止。旧设置只适用于立即停止和远控停止。"${disabled}>
      ${COMMAND_STOP_OPTIONS.filter(([key]) => key !== "legacy" || action.command_stop_policy === key)
        .map(([key, label]) => `<option value="${key}"${key === action.command_stop_policy ? " selected" : ""}>${label}</option>`).join("")}
    </select><small>任务失败后也可能执行命令</small>` : "<small>未启用，完成后无动作</small>"}` :
      current === "none" && action.command.trim() ? "<small>已保留未启用的命令</small>" : ""}`;
}

async function loadPostActionConfig() {
  try {
    state.postAction = normalizePostAction(await api("/api/post-action"));
    renderPostActionControl();
  } catch (error) {
    addLocalLog("warning", "ui.post_action", "后置动作配置加载失败，已使用无动作。");
  }
}

async function savePostAction(type) {
  if (isRunnerBusy()) return;
  state.postAction = normalizePostAction({ ...state.postAction, type, command_stop_policy: "skip" });
  renderPostActionControl();
  return savePostActionFull();
}

let postActionEdit = 0;

async function savePostActionFull() {
  if (isRunnerBusy()) return;
  const edit = ++postActionEdit;
  const body = JSON.stringify(state.postAction);
  // This endpoint and the timer form update the same scheduler document.
  // Queue both on one chain, but never send an entire timer draft here.
  const save = schedulerSave.then(async () => {
    if (schedulerEditingBlocked()) throw new Error("请先重新载入定时配置，再修改后置动作。");
    const revision = schedulerRevision;
    let next;
    const action = await api("/api/post-action", {
      method: "PUT", body, headers: { "X-MAA-Scheduler-Revision": String(revision) }
    }, response => { next = response.headers.get("X-MAA-Scheduler-Revision"); });
    if (!schedulerLegacy) {
      if (schedulerRevision !== revision || next !== String(revision + 1)) {
        throw new Error("后置动作的保存版本无法核实，请重新载入定时配置。");
      }
      schedulerRevision = revision + 1;
    }
    if (edit === postActionEdit) {
      state.postAction = normalizePostAction(action);
      renderPostActionControl();
    }
  });
  schedulerSave = save.catch(async () => {
    // A lost PUT response is also ambiguous. Do not let a later timer edit
    // commit the unsaved action or overwrite another tab using a guessed revision.
    schedulerConflict = true;
    if (state.currentView === "settings") renderSettingsView();
    await loadPostActionConfig();
  });
  return save;
}

function onPostActionChange(event) {
  if (event.target.disabled || isRunnerBusy()) return;
  const select = event.target.closest("#postActionInput");
  if (select) {
    postCommandEditing = select.value === "run_command";
    if (postCommandEditing && state.postAction.type === "none") return renderPostActionControl();
    savePostAction(postCommandEditing ? "none" : select.value).catch(showError);
    return;
  }
  const enabled = event.target.closest("#postActionCommandEnabled");
  if (enabled) {
    if (!["none","run_command"].includes(state.postAction.type) ||
        (enabled.checked && !state.postAction.command?.trim())) return renderPostActionControl();
    postCommandEditing = true;
    savePostAction(enabled.checked ? "run_command" : "none").catch(showError);
    return;
  }
  const stopPolicy = event.target.closest("#postActionStopPolicy");
  if (stopPolicy) {
    if (state.postAction.type !== "run_command" || !["skip","manual"].includes(stopPolicy.value)) return renderPostActionControl();
    state.postAction = normalizePostAction({ ...state.postAction, command_stop_policy: stopPolicy.value });
    savePostActionFull().catch(showError);
    return;
  }
  const command = event.target.closest("#postActionCommandInput");
  if (command) {
    state.postAction = normalizePostAction({ ...state.postAction, command: command.value, command_stop_policy: "skip" });
    if (!command.value.trim() && state.postAction.type === "run_command") {
      postCommandEditing = true;
      state.postAction.type = "none";
    }
    savePostActionFull().catch(showError);
    return;
  }
  const timeout = event.target.closest("#postActionTimeoutInput");
  if (timeout) {
    state.postAction = normalizePostAction({ ...state.postAction, command_timeout_seconds: timeout.value });
    savePostActionFull().catch(showError);
  }
}
