// Copy a single stored row without fetching a second private profile into
// this editor. Source conflicts freeze this tab, target conflicts do not.
let taskCopyPanel = null;

function taskCopyMessage(message, error = false) {
  const status = $("taskCopyStatus");
  status.textContent = message;
  status.classList.toggle("err", error);
}

function resetTaskCopy(panel) {
  panel.review = null;
  panel.request?.abort();
  panel.request = null;
  $("taskCopyReview").hidden = true;
  $("taskCopyPosition").replaceChildren();
  $("taskCopyWarnings").replaceChildren();
  taskCopyMessage("");
}

function closeTaskCopy(panel) {
  if (panel !== taskCopyPanel || panel.saving) return;
  taskCopyPanel = null;
  resetTaskCopy(panel);
  const dialog = $("taskCopyDialog");
  dialog.oncancel = dialog.onclose = null;
  for (const id of ["taskCopyTarget", "taskCopyClose", "taskCopyPreview", "taskCopyApply"]) {
    $(id).onclick = $(id).onchange = null;
  }
  $("taskCopySource").textContent = "";
  $("taskCopyTarget").replaceChildren();
  dialog.close();
  if (state.currentView === "basement" && !$("profileConflictDialog").open) $("taskMoreButton").focus();
}

function taskCopySourceCurrent(panel) {
  return panel.session === profileSession && !panel.session.conflict && state.currentView === "basement"
    && state.profile?.name === panel.session.name && panel.version === profileEditVersion
    && state.profile.tasks[panel.index]?.id === panel.id;
}

function syncTaskCopy() {
  const panel = taskCopyPanel;
  if (!panel) return;
  if (!taskCopySourceCurrent(panel) && !panel.saving) return closeTaskCopy(panel);
  const blocked = isProfileEditingLocked() || panel.uncertain;
  $("taskCopyClose").disabled = panel.saving;
  $("taskCopyTarget").disabled = blocked || panel.saving;
  $("taskCopyPosition").disabled = blocked || panel.saving;
  $("taskCopyPreview").disabled = blocked || !$("taskCopyTarget").value || Boolean(panel.request);
  $("taskCopyApply").disabled = blocked || !panel.review || Boolean(panel.request);
}

function openTaskCopy(index) {
  const row = state.profile?.tasks[index];
  if (!row || taskCopyPanel || isProfileEditingLocked() || ["StartUp", "CloseDown"].includes(row.type)) return;
  checkProfileSession(profileSession);
  const names = state.profiles.filter(name => name.toLowerCase() !== profileSession.name.toLowerCase());
  if (!names.length) return showNotice("请先在设置中新建其他配置。", "warning");
  const dialog = $("taskCopyDialog");
  const panel = taskCopyPanel = { session: profileSession, index, id: row.id, type: row.type,
    version: profileEditVersion, saving: false, uncertain: false };
  const target = $("taskCopyTarget");
  target.replaceChildren(new Option("请选择配置", ""), ...names.map(name => new Option(profileLabel(name), name)));
  $("taskCopySource").textContent = `${profileLabel(profileSession.name)} · ${index + 1}. ${row.name || row.type}（${row.type}）`;
  target.onchange = () => {
    if (panel !== taskCopyPanel || panel.saving) return;
    resetTaskCopy(panel);
    syncTaskCopy();
  };
  $("taskCopyClose").onclick = dialog.onclose = () => closeTaskCopy(panel);
  dialog.oncancel = e => { e.preventDefault(); closeTaskCopy(panel); };
  $("taskCopyPreview").onclick = () => requestTaskCopy(panel, false);
  $("taskCopyApply").onclick = () => requestTaskCopy(panel, true);
  resetTaskCopy(panel);
  dialog.showModal();
  $("taskCopyBody").scrollTop = 0;
  syncTaskCopy();
}

function displayTaskCopy(panel, target, data) {
  if (!/^"[0-9a-f]{64}"$/.test(data?.target_etag) || typeof data.name !== "string" || data.type !== panel.type ||
      !Array.isArray(data.rows) || data.rows.length >= 128 || !Array.isArray(data.warnings) ||
      !data.rows.every(row => typeof row?.name === "string" && typeof row.type === "string")) throw new Error();
  const position = $("taskCopyPosition");
  const lastWake = data.rows.reduce((i, row, j) => row.type === "StartUp" ? j : i, -1);
  for (let i = lastWake + 1; i <= data.rows.length; i++) {
    const row = data.rows[i];
    position.add(new Option(row ? `放在第 ${i + 1} 项「${row.name}」之前` : `队尾（第 ${i + 1} 项）`, String(i)));
  }
  position.value = String(data.rows.length);
  for (const message of data.warnings) {
    const li = document.createElement("li");
    li.textContent = message;
    $("taskCopyWarnings").appendChild(li);
  }
  taskCopyMessage(`将向 ${profileLabel(target)} 添加「${data.name}」`);
  $("taskCopyReview").hidden = false;
  panel.review = { target, tag: panel.session.tag, data, lastWake };
  $("taskCopyStatus").scrollIntoView({ block: "nearest" });
}

async function requestTaskCopy(panel, apply) {
  if (panel !== taskCopyPanel || panel.request || panel.uncertain || isProfileEditingLocked()) return;
  const target = $("taskCopyTarget").value;
  if (!target || !taskCopySourceCurrent(panel)) return;
  const review = panel.review;
  const body = { target, task_id: panel.id };
  if (apply) {
    const position = Number($("taskCopyPosition").value);
    if (!review || target !== review.target || panel.session.tag !== review.tag || !Number.isInteger(position)
        || position <= review.lastWake || position > review.data.rows.length) return;
    if (!window.confirm(`确认向「${target}」第 ${position + 1} 项插入停用副本「${review.data.name}」？`)) return;
    if (panel !== taskCopyPanel || panel.review !== review || !taskCopySourceCurrent(panel)
        || isProfileEditingLocked() || panel.session.tag !== review.tag || panel.session.pending
        || target !== $("taskCopyTarget").value || position !== Number($("taskCopyPosition").value)) return;
    Object.assign(body, { position, target_etag: review.data.target_etag });
  } else {
    resetTaskCopy(panel);
  }
  panel.saving = apply;
  const request = panel.request = new AbortController();
  const current = () => panel === taskCopyPanel && request === panel.request;
  const timer = setTimeout(() => request.abort(), 15000);
  taskCopyMessage(apply ? "正在插入…" : "正在核对已保存的任务…");
  syncTaskCopy();
  try {
    if (!apply && panel.session.pending) await panel.session.pending;
    if (!current() || !taskCopySourceCurrent(panel) || isProfileEditingLocked()) return;
    if (panel.session.savedVersion !== panel.version) {
      taskCopyMessage("来源修改尚未保存。等待自动保存后再核对；如保存失败，请先处理。", true);
      return;
    }
    const path = `${profileUrl(panel.session.name)}/task-copy/${apply ? "apply" : "preview"}`;
    const data = await profileRequest(panel.session, path, {
      method: "POST", body: JSON.stringify(body), signal: request.signal, redirect: "error"
    });
    if (!current()) return;
    if (!apply) {
      if (taskCopySourceCurrent(panel) && target === $("taskCopyTarget").value) displayTaskCopy(panel, target, data);
      return;
    }
    if (data?.target !== target || data.position !== body.position || data.enabled !== false ||
        data.target_etag === body.target_etag || !/^"[0-9a-f]{64}"$/.test(data.target_etag)) throw new Error();
    panel.saving = false;
    closeTaskCopy(panel);
    showToast(`已向 ${target} 插入停用副本，请在启用前核对参数。`, "success");
  } catch (error) {
    if (!current()) return;
    resetTaskCopy(panel);
    panel.uncertain = apply && !panel.session.conflict && (!error.status || error.status >= 500);
    taskCopyMessage(panel.uncertain ? "复制结果未确认，请先检查目标配置，勿重复提交。" :
      error.status === 409 ? "目标已变化或任务运行中，请重新核对。" :
      "无法复制，请检查来源是否已保存、任务编号和目标队列容量。", true);
  } finally {
    clearTimeout(timer);
    if (current()) panel.request = null;
    if (apply) panel.saving = false;
    if (panel === taskCopyPanel) syncTaskCopy();
  }
}
