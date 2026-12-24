// A template is a projection of a saved profile, never a copy of the editor.
// Keep file contents and the one reviewed request inside this dialog only.
let profileTransfer = null;
const PROFILE_TRANSFER_LIMIT = 512 * 1024;

function profileTransferMarkup(importing) {
  return `<header>
    <h2 id="profileTransferTitle">${importing ? "导入为新配置" : "导出任务模板"}</h2>
    <button id="profileTransferClose" type="button" autofocus>关闭</button>
  </header>
  <div id="profileTransferBody" tabindex="0">
    <p>模板只保留白名单内的任务参数，不包含账号、设备、命令、路径或凭据，会移除个性化字段并关闭危险选项。不能替代完整备份。</p>
    ${importing ? `<p class="transferWarning" id="profileTransferConsent">旧配置可能含敏感信息。选择文件不会上传；点击预览后，文件原文将提交给当前服务。请仅向可信的后端提交。</p>
      <label>任务模板或单份旧配置（UTF-8 JSON，最多 512 KiB）
        <input id="profileTransferFile" type="file" accept=".json,application/json" aria-describedby="profileTransferConsent" />
      </label>
      <div class="transferNames">
        <label>新配置 ID<input id="profileTransferName" type="text" autocomplete="off" spellcheck="false" placeholder="支持中文，UTF-8 最多 250 字节" /></label>
        <label>显示名（可选）<input id="profileTransferDisplayName" type="text" autocomplete="off" placeholder="支持中文，最多 48 个字符" /></label>
      </div>
      <p>新配置沿用默认连接，所有任务停用。不会覆盖原配置、切换当前配置或启动任务。</p>
      <button id="profileTransferPreview" type="button">提交文件并预览</button>`
      : `<p>只读取服务器已保存的配置，不包含未保存的编辑和临时调整。分享前请逐项核对下方 JSON。</p>`}
    <p id="profileTransferLocked" class="transferWarning" hidden>任务运行中，请稍后操作。</p>
    <p id="profileTransferStatus" role="status"></p>
    <div id="profileTransferResult"></div>
    ${importing ? `<button id="profileTransferCreate" type="button" hidden disabled>创建新配置</button>`
      : `<button id="profileTransferDownload" type="button" hidden disabled>下载模板 JSON</button>`}
  </div>`;
}

function transferSummary(data) {
  if (!Array.isArray(data?.rows) || !data.rows.every(row => typeof row?.type === "string" && row.type
      && Number.isSafeInteger(row.fields) && row.fields >= 0)
      || !Array.isArray(data.warnings) || !data.warnings.every(item => typeof item === "string")) throw new Error();
  const rows = data.rows.map((row, i) => {
    const remaining = data.document?.tasks?.[i]?.role === "remaining" ? "（剩余理智）" : "";
    return `<li>${escapeHtml(row.type)}${remaining} · 保留 ${row.fields} 个参数</li>`;
  });
  const warnings = data.warnings.map(item => `<li>${escapeHtml(item)}</li>`);
  return `<h3>任务顺序 · ${rows.length} 项</h3><ol>${rows.join("")}</ol>
    ${warnings.length ? `<h3>请核对</h3><ul class="transferWarning">${warnings.join("")}</ul>` : ""}`;
}

function transferTemplateJson(data) {
  const doc = data.document;
  // Reject a full profile or a changed response shape. The server owns the
  // per-task allowlist. Download exactly the object shown, not the envelope.
  if (doc?.format !== "maa-web-control-template" || doc.version !== 1 || Object.keys(doc).length !== 3
      || !Array.isArray(doc.tasks) || !doc.tasks.length || doc.tasks.length !== data.rows.length
      || !doc.tasks.every((task, i) => task?.type === data.rows[i].type
        && (Object.keys(task).length === 2 || (Object.keys(task).length === 3 && task.type === "Fight" && task.role === "remaining"))
        && task.params && typeof task.params === "object" && !Array.isArray(task.params)
        && Object.keys(task.params).length === data.rows[i].fields)) throw new Error();
  const pretty = JSON.stringify(doc, null, 2) + "\n";
  if (new Blob([pretty]).size <= PROFILE_TRANSFER_LIMIT) return pretty;
  const compact = JSON.stringify(doc);
  if (new Blob([compact]).size > PROFILE_TRANSFER_LIMIT) throw new Error();
  return compact;
}

function transferMessage(text, error = false) {
  const status = $("profileTransferStatus");
  status.textContent = text;
  status.classList.toggle("err", error);
}

function closeProfileTransfer(panel) {
  if (profileTransfer !== panel) return;
  profileTransfer = null;
  panel.review = null;
  for (const field of panel.fields) field.value = "";
  panel.fields = [];
  panel.request?.abort();
  clearTimeout(panel.timer);
  const dialog = $("profileTransferDialog");
  dialog.onclose = dialog.oncancel = null;
  if (dialog.open) dialog.close();
  dialog.replaceChildren();
  if (state.currentView === "settings" && !$("profileConflictDialog")?.open) {
    document.querySelector(`[data-profile-transfer="${panel.mode}"]`)?.focus();
  }
}

function transferCurrent(panel, request = panel.request) {
  if (profileTransfer !== panel || panel.request !== request) return false;
  if (state.currentView !== "settings" || profileSession !== panel.session || state.profile?.name !== panel.name
      || !$("profileTransferDialog").open) {
    closeProfileTransfer(panel);
    return false;
  }
  return true;
}

function clearTransferReview(panel) {
  panel.review = null;
  $("profileTransferResult").replaceChildren();
  panel.action.hidden = true;
  panel.action.disabled = true;
}

function syncProfileTransferLock() {
  const panel = profileTransfer;
  if (!panel || !transferCurrent(panel)) return;
  const locked = isSettingsEditingLocked();
  $("profileTransferLocked").hidden = !locked;
  $("profileTransferClose").disabled = panel.creating;
  if (panel.importing) {
    for (const field of panel.fields) field.disabled = locked || panel.creating || panel.uncertain;
    $("profileTransferPreview").disabled = locked || Boolean(panel.request) || panel.uncertain;
  } else if (panel.review && (panel.session.conflict || panel.session.tag !== panel.review.tag)) {
    clearTransferReview(panel);
    transferMessage("配置版本已变化，请关闭后重新导出。", true);
  }
  panel.action.disabled = locked || Boolean(panel.request) || !panel.review || panel.uncertain;
}

function transferFailure(panel, status) {
  if (panel.created) {
    panel.uncertain = true;
    return "新配置已创建，但列表刷新超时。请刷新页面核实连接，不要重复创建。";
  }
  if (panel.creating && ![400, 409, 412, 422].includes(status)) {
    panel.uncertain = true;
    return "创建结果未确认，未自动重试。请关闭后刷新配置列表，先核实是否已经创建。";
  }
  if (!panel.importing && (panel.session?.conflict || status === 409 || status === 412)) {
    return "配置已在其他页面修改或删除，请处理版本冲突后重新导出。";
  }
  if (status === 412) return "此配置 ID 已存在，请换一个 ID 重新预览。未覆盖原配置。";
  if (status === 409) return "导入条件已变化或该 ID 仍被定时或远控引用，请核查后重新预览。";
  if (status === 400 || status === 422) return "配置格式或参数无效，请检查文件、任务类型和配置名称。";
  if (status === 401) return "登录已过期，请重新登录。";
  return panel.importing ? "无法预览，请检查文件编码、格式与服务连接。" : "无法读取已保存的模板，请核实配置版本及服务连接。";
}

async function transferRequest(panel, work, creating = false) {
  if (!transferCurrent(panel) || panel.request || panel.uncertain || isSettingsEditingLocked()) return;
  const request = panel.request = new AbortController();
  panel.creating = creating;
  syncProfileTransferLock();
  const current = () => transferCurrent(panel, request);
  const finish = () => {
    clearTimeout(panel.timer);
    panel.request = null;
    panel.creating = false;
    syncProfileTransferLock();
  };
  // The file read and an earlier pending profile save may not be abortable.
  panel.timer = setTimeout(() => {
    if (!current()) return;
    request.abort();
    clearTransferReview(panel);
    transferMessage(creating ? transferFailure(panel) : "请求超时，请重新核对。", true);
    finish();
  }, 30000);
  try {
    await work(current, { method: "POST", redirect: "error", cache: "no-store", signal: request.signal });
  } catch (error) {
    if (!current()) return;
    clearTransferReview(panel);
    transferMessage(transferFailure(panel, error?.status), true);
  } finally {
    if (current()) finish();
  }
}

function previewProfileExport(panel) {
  transferMessage("正在读取已保存的配置…");
  return transferRequest(panel, async (current, options) => {
    const session = panel.session;
    if (session?.pending) await session.pending;
    if (!current()) return;
    checkProfileSession(session);
    const tag = session.tag;
    const data = await profileRequest(session, `${profileUrl(session.name)}/template`, options);
    if (!current()) return;
    const summary = transferSummary(data);
    const text = transferTemplateJson(data);
    $("profileTransferResult").innerHTML = summary + '<h3>模板内容</h3><pre id="profileTransferJson" tabindex="0"></pre>';
    $("profileTransferJson").textContent = text;
    transferMessage(`已保存配置：${session.name}`);
    panel.review = { tag, text };
    panel.action.hidden = false;
  });
}

function transferFieldsMatch(panel, review) {
  const [file, id, label] = panel.fields;
  return file.files?.[0] === review.file && id.value === review.id && label.value === review.label;
}

function editProfileImport(panel) {
  if (!transferCurrent(panel) || panel.creating || panel.uncertain) return;
  panel.request?.abort();
  panel.request = null;
  clearTimeout(panel.timer);
  clearTransferReview(panel);
  transferMessage("请核对文件和名称后预览。");
  syncProfileTransferLock();
}

function previewProfileImport(panel) {
  if (!transferCurrent(panel) || panel.request || panel.uncertain || isSettingsEditingLocked()) return;
  clearTransferReview(panel);
  const [picker, id, label] = panel.fields;
  const file = picker.files?.[0];
  if (!file || !/\.json$/i.test(file.name) || !file.size || file.size > PROFILE_TRANSFER_LIMIT) {
    return transferMessage("请选择非空的 JSON 文件，最多 512 KiB。", true);
  }
  let name, display_name;
  try {
    name = newProfileId(id.value);
    display_name = checkedDisplayName(label.value);
  } catch (error) {
    return transferMessage(error.message, true);
  }
  const review = { file, id: id.value, label: label.value };
  transferMessage("正在核对文件和目标配置…");
  return transferRequest(panel, async (current, options) => {
    const bytes = await file.arrayBuffer();
    if (!current()) return;
    if (!transferFieldsMatch(panel, review) || isSettingsEditingLocked()) return editProfileImport(panel);
    if (bytes.byteLength !== file.size) throw new Error();
    const document = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
    const payload = { document, name, display_name };
    const data = await api("/api/profile-import/preview", { ...options, body: JSON.stringify(payload) });
    if (!current()) return;
    if (!transferFieldsMatch(panel, review)) return editProfileImport(panel);
    if (data?.name !== name || data.display_name !== display_name || !data.rows?.length
        || typeof data.plan_id !== "string" || !/^[a-f0-9]{64}$/.test(data.plan_id)) throw new Error();
    const summary = transferSummary(data);
    const text = transferTemplateJson(data);
    $("profileTransferResult").innerHTML = summary + `<details>
      <summary>核对保留的模板参数（JSON）</summary><pre id="profileTransferJson" tabindex="0"></pre>
    </details>`;
    $("profileTransferJson").textContent = text;
    transferMessage(`将创建：${display_name ? `${display_name}（${name}）` : name} · 全部停用`);
    panel.review = { ...review, payload, plan_id: data.plan_id };
    panel.action.hidden = false;
    $("profileTransferStatus").scrollIntoView({ block: "nearest" });
  });
}

function createProfileImport(panel) {
  const review = panel.review;
  if (!transferCurrent(panel) || !review || panel.request || isSettingsEditingLocked()) return;
  if (!transferFieldsMatch(panel, review)) return editProfileImport(panel);
  const { name, display_name } = review.payload;
  if (!window.confirm(`确认新建配置「${name}」？\n使用默认连接，全部任务停用。创建后请核实连接和任务参数。`)) return;
  if (!transferCurrent(panel) || panel.review !== review || panel.request || isSettingsEditingLocked()) return;
  if (!transferFieldsMatch(panel, review)) return editProfileImport(panel);
  transferMessage("正在创建新配置…");
  return transferRequest(panel, async (current, options) => {
    const result = await api("/api/profile-import/create", {
      ...options, headers: { "If-None-Match": "*" },
      body: JSON.stringify({ ...review.payload, plan_id: review.plan_id })
    });
    if (!current()) return;
    if (result?.name !== name || result.display_name !== display_name) throw new Error();
    panel.created = true;
    clearTransferReview(panel);
    panel.fields[0].value = "";
    let refreshed = false;
    try {
      await loadProfiles({ selectInitial: false });
      if (!current()) return;
      renderSettingsView();
      refreshed = true;
    } catch { /* A failed refresh is not a failed creation. Never replay it. */ }
    if (!current()) return;
    closeProfileTransfer(panel);
    showToast(refreshed ? "新配置已创建，全部任务停用。请先核实连接和任务参数。"
      : "新配置已创建，但列表刷新失败。请刷新页面核实连接，不要重复创建。", refreshed ? "success" : "warning");
  }, true);
}

function openProfileTransfer(mode) {
  const dialog = $("profileTransferDialog");
  if (!dialog?.showModal || dialog.open || profileTransfer || !["export", "import"].includes(mode)
      || state.currentView !== "settings" || isSettingsEditingLocked()) return;
  const importing = mode === "import";
  dialog.innerHTML = profileTransferMarkup(importing);
  const panel = profileTransfer = {
    mode, importing, session: profileSession, name: state.profile?.name, creating: false, uncertain: false,
    action: $(importing ? "profileTransferCreate" : "profileTransferDownload"),
    fields: importing ? [$("profileTransferFile"), $("profileTransferName"), $("profileTransferDisplayName")] : []
  };
  dialog.oncancel = event => { event.preventDefault(); if (!panel.creating) closeProfileTransfer(panel); };
  dialog.onclose = () => { if (!dialog.open) closeProfileTransfer(panel); };
  $("profileTransferClose").onclick = () => { if (!panel.creating) closeProfileTransfer(panel); };
  dialog.showModal();
  if (importing) {
    for (const field of panel.fields) field.onchange = field.oninput = () => editProfileImport(panel);
    $("profileTransferPreview").onclick = () => previewProfileImport(panel);
    panel.action.onclick = () => createProfileImport(panel);
    syncProfileTransferLock();
  } else {
    panel.action.onclick = () => {
      if (!transferCurrent(panel)) return;
      syncProfileTransferLock();
      if (panel.action.disabled) return;
      try { downloadTextFile(panel.review.text, "maa-web-control-template.json"); }
      catch { transferMessage("无法开始下载，请检查浏览器的下载权限。", true); }
    };
    return previewProfileExport(panel);
  }
}
