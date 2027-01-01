let profileEditVersion = 0;
let profileLoadRequest = 0;
let profileSession = null;

function profileUrl(name) {
  return `/api/profiles/${encodeURIComponent(name)}`;
}

function newProfileId(name) {
  if (typeof name !== "string" || !PROFILE_NAME_PATTERN.test(name) || new TextEncoder().encode(name).length > 250 ||
      /^\.+$/.test(name) || /^(CON|PRN|AUX|NUL|(?:COM|LPT)[1-9¹²³])(?:\.|$)/i.test(name)) {
    throw new Error("配置 ID 仅限中文等 Unicode 字母、数字、点、横线和下划线，UTF-8 最多 250 字节，不能为空、仅有点或使用设备名。");
  }
  if (state.profiles.some(key => key.toLowerCase() === name.toLowerCase())) {
    throw new Error("同名配置已存在，请换一个配置 ID。要切换请使用配置列表。");
  }
  return name;
}

function checkedDisplayName(value) {
  const label = value.trim();
  if ([...label].length > 48 || /[\p{Cc}\p{Cf}\p{Cs}\p{Zl}\p{Zp}]/u.test(value)) {
    throw new Error("显示名最多 48 个字符，不能含控制符或隐藏方向标记。");
  }
  return label;
}

function cancelProfileTimers() {
  profileSession?.deferred?.cancel();
  clearTimeout(state.saveTimer);
  if (typeof settingsSaveTimer !== "undefined") clearTimeout(settingsSaveTimer);
}

function responseRevision(response) {
  const raw = response.headers.get("X-Profile-ETag") || response.headers.get("ETag") || "";
  const tag = raw.replace(/^W\//i, "");
  if (!tag || !/^"[0-9a-f]{64}"$/.test(tag)) throw new Error("未取得配置版本，请刷新后重试。未尝试无条件写入。");
  return tag;
}

function checkProfileSession(session) {
  if (!session || session !== profileSession || session.name !== state.profile?.name || !session.tag) {
    throw new Error("配置已切换或没有有效版本，请重新载入。");
  }
  if (session.conflict) {
    showProfileConflict();
    throw new Error("配置发生冲突，已暂停保存和启动。请先处理本页草稿。");
  }
}

async function profileRequest(session, path, options) {
  checkProfileSession(session);
  try {
    return await api(path, { ...options, headers: { "If-Match": session.tag } }, response => {
      if (options.method === "PUT") session.tag = responseRevision(response);
    });
  } catch (error) {
    if (error.status !== 412 || session !== profileSession) throw error;
    session.conflict = true;
    cancelProfileTimers();
    showProfileConflict();
    throw new Error("配置已在别处修改或删除。本页草稿保留，未覆盖服务器配置。");
  }
}

function showProfileConflict() {
  if (typeof closeMaterialPlanner === "function") closeMaterialPlanner();
  if (typeof closeSanityPlanner === "function") closeSanityPlanner();
  if (typeof dismissInfrastSchedule === "function") dismissInfrastSchedule();
  const dialog = $("profileConflictDialog");
  $("profileConflictButton").hidden = false;
  if (dialog.open) return;
  $("profileConflictName").value = `${profileSession.name}-copy`;
  $("profileConflictStatus").textContent = "";
  dialog.showModal();
}

function wireProfileConflict() {
  const dialog = $("profileConflictDialog");
  $("profileConflictButton").addEventListener("click", showProfileConflict);
  $("profileConflictKeep").addEventListener("click", () => dialog.close());
  async function resolveConflict(copy) {
    const buttons = dialog.querySelectorAll("button");
    if (!profileSession?.conflict || isProfileEditingLocked()) {
      $("profileConflictStatus").textContent = "任务运行中，请在结束后处理。";
      return;
    }
    buttons.forEach(button => { button.disabled = true; });
    try {
      if (copy) {
        await copyCurrentProfile($("profileConflictName").value);
      } else {
        if (!window.confirm("丢弃本页未保存的修改并重新载入服务器上的配置？")) return;
        const name = profileSession.name;
        await loadProfiles();
        const target = state.profiles.includes(name) ? name : state.profiles[0];
        if (!target) throw new Error("服务器上没有可载入的配置，请另存草稿。");
        await loadProfile(target);
      }
    } catch (error) {
      $("profileConflictStatus").textContent = error.message;
    } finally {
      buttons.forEach(button => { button.disabled = false; });
    }
  }
  $("profileConflictCopy").addEventListener("click", () => resolveConflict(true));
  $("profileConflictReload").addEventListener("click", () => resolveConflict(false));
}

function profileStorageKey(profile = state.profile) {
  return profile?.name || FALLBACK_PROFILE_KEY;
}

function restoreSelectedTask(profile) {
  const values = MaaStorage.readObject(SELECTED_TASK_KEY, {});
  const value = values[profileStorageKey(profile)] ?? values[FALLBACK_PROFILE_KEY];
  return Number.isInteger(value) && value >= 0 ? value : 0;
}

function persistSelectedTask() {
  const values = MaaStorage.readObject(SELECTED_TASK_KEY, {});
  values[profileStorageKey()] = state.selectedTask;
  MaaStorage.writeObject(SELECTED_TASK_KEY, values);
}

async function syncProgressionCleanup(status) {
  const session = profileSession, change = status.progression_cleanup;
  if (!session || !["Completed", "Partial"].includes(status.state) || status.review ||
      status.current_profile !== session.name || !session.tag || session.tag !== change.previous ||
      !/^"[0-9a-f]{64}"$/.test(change.revision) || change.revision === change.previous ||
      !Number.isSafeInteger(change.removed) || change.removed < 1 || session.cleanup === change.revision) return;
  const version = profileEditVersion, request = profileLoadRequest;
  const safe = () => session === profileSession && session.name === state.profile?.name &&
    version === profileEditVersion && version === session.savedVersion && request === profileLoadRequest &&
    session.tag === change.previous && !session.conflict && !session.pending && !session.deferred &&
    !isProfileEditingLocked() && !manualQueueActive() && !document.querySelector("[data-progress-draft]") &&
    (selectedTask()?.type !== "OperProgress" || lastTaskForm === taskFormValues());
  const warn = () => {
    if (session === profileSession && session.tag === change.previous) {
      showNotice("服务器已清理培养目标。已保留本地内容，请核对草稿后重新载入配置。", "warning");
    }
  };
  session.cleanup = change.revision;
  if (!safe()) return warn();
  let tag, loaded;
  try {
    loaded = await api(profileUrl(session.name), { cache: "no-store" }, r => { tag = responseRevision(r); });
  } catch { return warn(); }
  if (!safe() || tag !== change.revision || loaded?.name !== session.name ||
      loaded.tasks?.length !== state.profile.tasks.length ||
      !loaded.tasks.every((t, i) => t.id === state.profile.tasks[i].id && t.type === state.profile.tasks[i].type)) return warn();
  // Keep unrelated forms and their drafts mounted. Only the verified revision can advance this tab's ETag.
  loaded.tasks.forEach((task, i) => {
    if (task.type === "OperProgress") state.profile.tasks[i] = task;
  });
  session.tag = tag;
  session.savedVersion = bumpProfileEditVersion();
  renderTasks();
  if (selectedTask()?.type === "OperProgress") renderEditor();
  showNotice(`已同步培养计划，清理了 ${change.removed} 个已达目标。`);
}

async function loadProfile(name) {
  const request = ++profileLoadRequest;
  const version = profileEditVersion;
  const session = { name, tag: null, pending: null, conflict: false };
  const loaded = await api(profileUrl(name), { cache: "no-store" }, response => {
    session.tag = responseRevision(response);
    session.adbBridge = response.headers.get("X-MAA-ADB-Bridge");
  });
  if (request !== profileLoadRequest) return;
  if (version !== profileEditVersion) throw new Error("载入期间草稿有变化，已取消配置切换。");
  if (loaded.name !== name || !session.tag) throw new Error("配置名称或版本不一致，已取消切换。");
  applyLoadedProfile(loaded, session);
}

function applyLoadedProfile(loaded, session) {
  cancelProfileTimers();
  if (typeof clearManualSession === "function") clearManualSession();
  profileSession = session;
  if (["direct-fast", "direct"].includes(session.adbBridge)) session.directAdbPath = loaded.adb?.adb_path;
  state.profile = loaded;
  state.profileLabels?.set(session.name, loaded.display_name || "");
  $("profileConflictButton").hidden = true;
  if ($("profileConflictDialog").open) $("profileConflictDialog").close();
  session.savedVersion = bumpProfileEditVersion();
  if (typeof loadToolsStateFromServer === "function") loadToolsStateFromServer();
  state.selectedTask = preferredTaskIndex(state.profile.tasks, restoreSelectedTask(state.profile));
  persistSelectedTask();
  if (typeof loadVersionInfo === "function") loadVersionInfo();
  renderAll();
}

async function switchProfileConfig(name) {
  if (isProfileEditingLocked() || !name || state.profile?.name === name) return;
  await flushProfileSave();
  await loadProfile(name);
}

async function flushProfileSave() {
  if (isProfileEditingLocked() || !state.profile) return;
  cancelProfileTimers();
  collectTaskForm();
  const version = bumpProfileEditVersion();
  await persistProfile(false, version);
  if (version !== profileEditVersion) throw new Error("保存期间草稿有变化，请重新操作。");
}

function buildProfile(name) {
  return {
    name,
    description: "",
    adb: { address: "127.0.0.1:5555", adb_path: "adb", client_type: "Official", connect_config: {} },
    tasks: BUILTIN_PROFILE_TASKS.map(([id]) => builtInProfileTask(id))
  };
}

function builtInProfileTask(id) {
  const [, type, name] = BUILTIN_PROFILE_TASKS.find((task) => task[0] === id);
  return {
    id,
    type,
    enabled: DEFAULT_ENABLED_PROFILE_TASKS.has(id),
    name,
    params: defaultParams(type),
    strategy: {}
  };
}

async function deleteProfile(name) {
  if (isProfileEditingLocked() || !name || state.profiles.length <= 1) return false;
  const session = profileSession;
  checkProfileSession(session);
  if (name !== session.name) throw new Error("只能删除当前载入的配置。");
  cancelProfileTimers();
  if (session.pending) await session.pending;
  await profileRequest(session, profileUrl(name), { method: "DELETE" });
  if (profileSession !== session) return true;
  if (typeof clearManualSession === "function") clearManualSession();
  profileSession = null;
  bumpProfileEditVersion();
  const nextProfiles = state.profiles.filter((profileName) => profileName !== name);
  state.profiles = nextProfiles;
  state.profileLabels?.delete(name);
  if (state.profile?.name === name) {
    state.profile = null;
    if (nextProfiles.length) await loadProfile(nextProfiles[0]);
  } else {
    await loadProfiles();
  }
  renderAll();
  return true;
}

async function createProfile(name = "") {
  if (isProfileEditingLocked()) return;
  const profileName = newProfileId(name);
  await flushProfileSave();
  await createProfileFrom(buildProfile(profileName));
}

async function copyCurrentProfile(name) {
  if (isProfileEditingLocked() || !state.profile) throw new Error("当前不能复制配置。");
  const target = newProfileId(name);
  collectTaskForm();
  const copy = cloneObject(state.profile);
  copy.name = target;
  delete copy.adb_address_history;
  if (!profileSession?.conflict) await flushProfileSave();
  await createProfileFrom(copy);
}

async function createProfileFrom(profile) {
  const { name } = profile;
  if (isProfileEditingLocked()) throw new Error("任务运行中，请稍后再新建配置。");
  const session = { name, tag: null, pending: null, conflict: false };
  const version = profileEditVersion;
  const request = ++profileLoadRequest;
  let saved;
  try {
    saved = await api(profileUrl(name), {
      method: "PUT", headers: { "If-None-Match": "*" }, body: JSON.stringify(profile)
    }, response => {
      session.tag = responseRevision(response);
      session.adbBridge = response.headers.get("X-MAA-ADB-Bridge");
    });
  } catch (error) {
    if (error.status === 412) throw new Error("同名配置已经存在，请换一个名称。原配置未被覆盖。");
    if (error.status === 409) throw new Error("请检查定时或远控是否仍引用此 ID，或使用其他新 ID。");
    throw error;
  }
  if (request !== profileLoadRequest || version !== profileEditVersion) {
    throw new Error(`已创建 ${name}；本页草稿有变化，未自动切换。`);
  }
  if (!session.tag || saved.name !== name) throw new Error("新配置响应无效，请刷新列表确认。");
  applyLoadedProfile(saved, session);
  await loadProfiles();
  renderAll();
}

async function saveProfile() {
  if (isProfileEditingLocked()) return state.profile;
  cancelProfileTimers();
  collectTaskForm();
  const version = bumpProfileEditVersion();
  const saved = await persistProfile(true, version);
  if (version !== profileEditVersion) throw new Error("保存期间配置发生变化，请确认后重新启动。");
  return saved;
}

async function persistProfile(withFeedback, editVersion = profileEditVersion, draft = state.profile) {
  const session = profileSession;
  checkProfileSession(session);
  const name = session.name;
  if (draft?.name !== name) throw new Error("配置已变化，请重新载入。");
  const body = JSON.stringify(draft);
  // Queue frozen bodies, not references. Only advance this session's tag after
  // each successful write; a conflict blocks all queued writes, including Start.
  const send = () => profileRequest(session, profileUrl(name), { method: "PUT", body });
  const pending = session.pending ? session.pending.then(send) : send();
  session.pending = pending;
  let savedProfile;
  try { savedProfile = await pending; }
  finally { if (session.pending === pending) session.pending = null; }
  const applied = editVersion === profileEditVersion && profileSession === session;
  if (applied) {
    state.profile = savedProfile;
    session.savedVersion = editVersion;
    state.profileLabels?.set(name, savedProfile.display_name || "");
    if (typeof refreshToolsIdentity === "function") refreshToolsIdentity();
  }
  if (withFeedback) {
    await loadProfiles();
    addLocalLog("info", "profile.saved", applied ? `已保存 ${name}` : `已保存 ${name}，但本地还有未同步修改`);
  }
  return savedProfile;
}

// A read-only review must not create a write, or race a write which is already
// scheduled but has not yet reached persistProfile(). Superseded waits fail closed.
function deferProfileSave(session, delay, flush) {
  if (!session) return setTimeout(flush, delay);
  session.deferred?.cancel();
  let settle;
  const done = new Promise(resolve => { settle = resolve; });
  const token = { done, cancel() {
    clearTimeout(timer);
    if (session.deferred === token) session.deferred = null;
    settle(false);
  } };
  session.deferred = token;
  const timer = setTimeout(() => {
    if (session.deferred !== token) return;
    session.deferred = null;
    // A successful flush queues session.pending synchronously.
    try { settle(flush() === true); }
    catch (error) { settle(false); showError(error); }
  }, delay);
  return timer;
}

function scheduleSave() {
  if (isProfileEditingLocked()) return;
  const editVersion = bumpProfileEditVersion();
  clearTimeout(state.saveTimer);
  const session = profileSession;
  if (session?.conflict) return;
  state.saveTimer = deferProfileSave(session, 500, () => {
    if (isProfileEditingLocked() || session !== profileSession || editVersion !== profileEditVersion) return;
    try {
      collectTaskForm();
    } catch (error) {
      showError(error);
      return;
    }
    persistProfile(false, editVersion).catch(showError);
    return true;
  });
}

function bumpProfileEditVersion() {
  if (typeof resetStageStock === "function") resetStageStock();
  if (typeof closeMaterialPlanner === "function") closeMaterialPlanner();
  if (typeof closeSanityPlanner === "function") closeSanityPlanner();
  if (typeof dismissInfrastSchedule === "function") dismissInfrastSchedule();
  if (typeof clearReportPreview === "function") clearReportPreview();
  if (typeof closeDaily === "function") closeDaily();
  if (typeof closeRunMonitor === "function") closeRunMonitor();
  profileSession?.deferred?.cancel();
  profileEditVersion += 1;
  return profileEditVersion;
}

// 配置的新建/切换/删除统一由设置页「切换配置」节负责（views/settings/profileSync.js）。
function renderProfiles() {
  syncProfileEditingControls();
}

function isProfileEditingLocked(value = state.runnerState) {
  return isRunnerBusy(value);
}

function syncProfileEditingControls() {
  const locked = isProfileEditingLocked();
  if (locked && $("inventoryForm")?.inventoryRead) clearInventoryReadings($("inventoryForm"));
  if (locked && typeof dismissInfrastSchedule === "function") dismissInfrastSchedule();
  if (typeof syncTaskCopy === "function") syncTaskCopy();
  setDisabledByIds(["addTaskButton", "deleteTaskButton", "moveUpButton", "taskMoreButton", "postActionInput",
    "postActionCommandInput", "postActionTimeoutInput", "postActionCommandEnabled", "postActionStopPolicy"], locked);
  document.querySelectorAll("#taskList [data-task-index]").forEach((item) => {
    item.classList.toggle("locked", locked);
    item.draggable = !locked;
  });
  document.querySelectorAll("[data-task-enable]").forEach((checkbox) => {
    setLockDisabled(checkbox, locked);
  });
  const editor = $("taskEditor");
  if (editor) {
    editor.classList.toggle("locked", locked);
    editor.querySelectorAll("input, select, textarea, button").forEach((control) => {
      setLockDisabled(control, locked);
    });
  }
  if (locked) closeTaskMenus();
  renderSettingModeButtons();
}

function setDisabledByIds(ids, disabled) {
  ids.forEach((id) => {
    const element = $(id);
    if (element) setLockDisabled(element, disabled);
  });
}

function setLockDisabled(element, locked) {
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

function onProfileClick(event) {
  if (isProfileEditingLocked()) return;
  const button = event.target.closest("[data-profile]");
  if (button) switchProfileConfig(button.dataset.profile).catch(showError);
}
