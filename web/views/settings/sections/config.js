function renderConfigSection() {
  const options = configOptions(SETTINGS_STATE.currentConfig);
  return `<div class="configReplica">
    <label class="settingsField">
      <span>配置名称</span>
      <span class="settingsComboLine">
        <select data-settings-current-config>${options}</select>
        <button class="settingsIconButton" type="button" title="删除配置" data-settings-delete-config>×</button>
      </span>
    </label>
    <div class="settingsAddLine">
      <input data-settings-new-config value="${escapeHtml(SETTINGS_STATE.newConfigName)}" autocomplete="off" aria-label="新配置名称" placeholder="新配置名称" />
      <button type="button" data-settings-add-config>添加</button>
    </div>
    <button type="button" data-settings-copy-config${isSettingsEditingLocked() ? " disabled" : ""}>将当前配置另存为上面的名称</button>
  </div>`;
}
