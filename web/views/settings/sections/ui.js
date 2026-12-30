function renderUiSection() {
  return settingsColumn(`
    <p class="settingsGlobalTip">此选项页为全局配置</p>
    <div class="settingsSplit">
      <div class="settingsColumn">
        ${checkLine("使用卡片样式日志", true, "以任务卡片形式展示运行日志（推荐）。", "useCardLog")}
        ${SETTINGS_STATE.useCardLog ? fieldRow("日志缩略图最大数量", numberBox(String(SETTINGS_STATE.logThumbnailMax), "settingsControlL", "logThumbnailMax")) : ""}
        ${fieldRow("日期格式",selectBox(["HH:mm:ss","HH:mm","yyyy-MM-dd HH:mm:ss"],SETTINGS_STATE.dateFormat,"dateFormat"))}
      </div>
      <div class="settingsColumn">
        <p class="settingsLineText">网页界面语言：简体中文。干员名称可使用核心资源中的其他语言。</p>
        ${fieldRow("干员名称显示语言",selectBox([{label:"简体中文",value:"zh"},{label:"English",value:"en"},{label:"日本語",value:"jp"},{label:"한국어",value:"kr"},{label:"繁體中文",value:"tw"}],SETTINGS_STATE.operatorLanguage,"operatorLanguage"))}
        ${fieldRow("界面主题",selectBox([{label:"与系统同步",value:"system"},{label:"深色",value:"dark"},{label:"浅色",value:"light"}],SETTINGS_STATE.uiTheme,"uiTheme"))}
      </div>
    </div>
  `);
}
