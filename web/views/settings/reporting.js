// Only write the fields explicitly selected in this dialog. Never copy a stored
// identifier into the dialog, search index, confirmation text or localStorage.
const REPORTING_SERVICES = [["penguin", "企鹅物流"], ["yituliu", "一图流"]];

function reportingRows(profile, scope) {
  return (profile?.tasks || []).filter(t => ["Fight", "Recruit"].includes(t.type) &&
    (scope === "all" || t.type === scope));
}

function reportingDraft(profile, scope, edits) {
  const selected = new Set(reportingRows(profile, scope));
  const changes = {}, actions = [];
  for (const [key, title] of REPORTING_SERVICES) {
    const {mode, idMode, id} = edits[key];
    if (!["keep", "on", "off"].includes(mode) || !["keep", "auto", "replace"].includes(idMode)) {
      throw new Error("请选择有效的上报设置。");
    }
    if (mode !== "keep") {
      changes["report_to_" + key] = mode === "on";
      actions.push((mode === "on" ? "开启" : "关闭") + title + "上报");
    }
    if (idMode === "keep") continue;
    const value = idMode === "auto" ? "" : id.trim();
    if (idMode === "replace" && (!value || value.length > 128 || /[\s\p{C}]/u.test(value) ||
        (key === "penguin" && !/^[0-9]+$/.test(value)))) {
      throw new Error(key === "penguin" ? "企鹅物流 ID 请只填写数字。" : "请填写有效的一图流上报 ID。");
    }
    changes[key + "_id"] = value;
    actions.push((value ? "替换" : "清除") + title + " ID");
  }
  let count = 0;
  const tasks = profile.tasks.map(task => {
    if (!selected.has(task) || Object.keys(changes).every(key => task.params?.[key] === changes[key])) return task;
    count++;
    return {...task, params:{...task.params, ...changes}};
  });
  return {draft:{...profile,tasks}, count, actions};
}

function reportingFields([key, title]) {
  return `<fieldset data-service="${key}"><legend>${title}</legend>
    <p data-summary></p>
    <label>上报开关<select data-mode aria-label="${title}上报开关">
      <option value="keep">保留各自设置</option><option value="on">开启</option><option value="off">关闭</option>
    </select></label>
    <label>上报 ID<select data-id-mode aria-label="${title} ID 设置">
      <option value="keep">保留各自 ID</option><option value="auto">清除已填 ID</option>
      <option value="replace">统一替换</option>
    </select></label>
    <label hidden>新 ID<input type="password" autocomplete="off" data-id maxlength="128"
      aria-label="${title}新 ID" placeholder="${key === "penguin" ? "仅数字" : "仅上报 ID，勿填 API 令牌"}" /></label>
  </fieldset>`;
}

function openReporting() {
  const dialog = $("reportingDialog"), session = profileSession, profile = state.profile;
  if (!dialog || dialog.open || isSettingsEditingLocked()) return;
  const version = profileEditVersion, tag = session?.tag;
  const current = () => state.currentView === "settings" && !isSettingsEditingLocked() &&
    profile && state.profile === profile && session && session === profileSession && session.name === profile.name &&
    tag && tag === session.tag && !session.conflict && !session.pending && !session.deferred &&
    session.savedVersion === version && profileEditVersion === version;
  if (!current()) return showNotice("请等当前配置保存完成后再管理上报，若有冲突请先重新载入。", "warning");
  dialog.innerHTML = `<h2 id="reportingTitle">管理数据上报</h2>
    <p>当前配置 · ${escapeHtml(profile.name)}。保存只修改所选任务。执行时，Web 可按已开启的服务发送掉落或公招数据和对应的上报 ID。繁中服跳过企鹅物流。</p>
    <label>应用范围<select id="reportingScope"><option value="all">作战与公招</option>
      <option value="Fight">作战（含剩余理智）</option><option value="Recruit">公招</option></select></label>
    <p id="reportingCount"></p>
    ${REPORTING_SERVICES.map(reportingFields).join("")}
    <p id="reportingStatus" role="status"></p>
    <footer><button type="button" id="reportingCancel">取消</button>
      <button type="button" id="reportingSave">核对并保存</button></footer>`;
  const scope = $("reportingScope"), save = $("reportingSave"), status = $("reportingStatus");
  const fields = REPORTING_SERVICES.map(([key]) => {
    const group = dialog.querySelector(`[data-service="${key}"]`);
    return {key, mode:group.querySelector("[data-mode]"), idMode:group.querySelector("[data-id-mode]"),
      input:group.querySelector("[data-id]"), summary:group.querySelector("[data-summary]")};
  });
  let pending = false;
  const refresh = () => {
    if (pending) return;
    const tasks = reportingRows(profile, scope.value);
    $("reportingCount").textContent = `共 ${tasks.length} 项，含停用 ${tasks.filter(t => !t.enabled).length} 项。不会更改任务勾选状态。`;
    for (const {key, idMode, input, summary} of fields) {
      const flags = tasks.map(t => t.params?.["report_to_" + key]);
      const enabled = flags.filter(flag => flag === true || flag === 1).length;
      const invalid = flags.filter(flag => ![true,false,1,0,undefined].includes(flag)).length;
      const ids = tasks.filter(t => String(t.params?.[key + "_id"] ?? "").trim()).length;
      summary.textContent = `已开启 ${enabled} 项 · 已填 ID ${ids} 项` + (invalid ? ` · 异常开关 ${invalid} 项` : "");
      input.parentElement.hidden = idMode.value !== "replace";
      if (input.parentElement.hidden) input.value = "";
    }
    status.textContent = "";
    save.disabled = !tasks.length || !fields.some(f => f.mode.value !== "keep" || f.idMode.value !== "keep");
  };
  dialog.onchange = refresh;
  dialog.oncancel = event => { if (pending) event.preventDefault(); };
  dialog.onclose = () => {
    for (const {input} of fields) input.value = "";
    dialog.replaceChildren();
    dialog.onchange = dialog.onclose = dialog.oncancel = null;
  };
  $("reportingCancel").onclick = () => { if (!pending) dialog.close(); };
  save.onclick = async () => {
    if (!dialog.open || pending || save.disabled) return;
    if (!current()) return void (status.textContent = "配置或运行状态已变化，请关闭后重新打开。");
    const edits = Object.fromEntries(fields.map(f => [f.key, {mode:f.mode.value, idMode:f.idMode.value, id:f.input.value}]));
    let plan;
    try { plan = reportingDraft(profile, scope.value, edits); }
    catch (error) { status.textContent = error.message; return; }
    if (!plan.count) return void (status.textContent = "所选任务已经使用这些设置。");
    const message = `确认修改「${profile.name}」的 ${plan.count} 项任务？\n${plan.actions.join("、")}。\n启用上报后，后续执行可能向对应第三方发送作战或公招数据。跟随此配置的定时任务也会使用新设置。`;
    if (!window.confirm(message) || !current() || !dialog.open) return;
    pending = true;
    dialog.querySelectorAll("input,select,button").forEach(field => {field.disabled = true;});
    status.textContent = "正在保存…";
    try {
      const saved = await persistProfile(false, version, plan.draft);
      if (session !== profileSession || version !== profileEditVersion || state.profile !== saved) {
        status.textContent = "保存期间配置已变化，请重新载入核对。";
        return;
      }
      session.savedVersion = bumpProfileEditVersion();
      dialog.close();
      showNotice(`已更新 ${plan.count} 项任务的上报设置。`, "success");
    } catch {
      status.textContent = "未确认保存结果，请重新载入配置后核对。";
    } finally {
      pending = false;
      if (dialog.open) $("reportingCancel").disabled = false;
    }
  };
  refresh();
  dialog.showModal();
}
