function renderConfigSection() {
  const options = configOptions(SETTINGS_STATE.currentConfig);
  const label = profileSession?.labelDraft ?? state.profile?.display_name ?? "";
  const unavailable = !state.profile ? " disabled" : "";
  return `<div class="configReplica">
    <div class="settingsField">
      <label for="settingsCurrentConfig">当前配置</label>
      <span class="settingsComboLine">
        <select id="settingsCurrentConfig" data-settings-current-config>${options}</select>
        <button class="settingsIconButton" type="button" title="删除配置" aria-label="删除配置" data-settings-delete-config${SETTINGS_STATE.configs.length < 2 ? " disabled" : unavailable}>×</button>
      </span>
    </div>
    <div class="settingsAddLine">
      <input data-profile-label value="${escapeHtml(label)}" autocomplete="off" aria-label="当前配置显示名" placeholder="中文显示名（可选）"${unavailable} />
      <button type="button" data-save-profile-label aria-label="保存显示名"${unavailable}>保存</button>
    </div>
    <p class="configHint">显示名可重复，留空恢复 ID。更改显示名不会改变定时或执行记录的归属。</p>
    <div class="settingsAddLine">
      <input data-settings-new-config value="${escapeHtml(SETTINGS_STATE.newConfigName)}" autocomplete="off" aria-label="新配置 ID" placeholder="新 ID，如 daily-2" />
      <button type="button" data-settings-add-config>新建</button>
    </div>
    <button type="button" data-settings-copy-config${unavailable}>按新 ID 另存当前配置</button>
    <p class="configHint">另存会复制任务、账号和连接，不复制定时与账本。分享请用下方模板。</p>
    <div class="configTransferActions">
      <button type="button" data-profile-transfer="export" aria-haspopup="dialog"${unavailable}>导出模板</button>
      <button type="button" data-profile-transfer="import" aria-haspopup="dialog">导入新配置</button>
    </div>
  </div>`;
}

async function saveProfileLabel() {
  const session = profileSession;
  if (!session || session.savingLabel || isSettingsEditingLocked()) return;
  checkProfileSession(session);
  const input = document.querySelector("[data-profile-label]");
  const label = checkedDisplayName(input.value);
  // Use the existing serialized writer. Do not reapply unrelated connection
  // settings or edit the stored profile key to change a label.
  session.savingLabel = true;
  session.labelDraft = label;
  cancelProfileTimers();
  state.profile.display_name = label;
  const version = bumpProfileEditVersion();
  try {
    const saved = await persistProfile(false, version);
    if (session !== profileSession || version !== profileEditVersion) return;
    if ((saved.display_name || "") !== label) throw new Error("服务端未保留显示名，请检查服务版本。");
    if (session.labelDraft === label) {
      delete session.labelDraft;
      const activeInput = document.querySelector("[data-profile-label]");
      if (activeInput) activeInput.value = label;
    }
    for (const option of document.querySelectorAll("[data-settings-current-config] option, [data-timer-config] option")) {
      if (option.value === session.name) option.textContent = profileLabel(session.name);
    }
    for (const button of document.querySelectorAll("[data-timer-show-config]")) {
      if (SETTINGS_STATE.timers[button.dataset.timerShowConfig]?.config === session.name) {
        button.textContent = profileLabel(session.name);
      }
    }
    renderWindowTitle();
    setText("viewSubtitle", profileLabel(session.name));
    showToast(label ? "显示名已保存" : "已恢复显示配置 ID", "success");
  } finally {
    session.savingLabel = false;
  }
}
