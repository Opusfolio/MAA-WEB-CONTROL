function renderBackgroundSection() {
  const practice=typeof MaaTutorial!=="undefined" && MaaTutorial.themeChoices();
  const mode=SETTINGS_STATE.monetMode;
  const opacity=SETTINGS_STATE.backgroundOpacity;
  return settingsColumn(`
    <p class="settingsGlobalTip">背景图片保存在服务器；显示偏好保存在当前浏览器，不修改任务配置。</p>
    ${practice?.options?.length?fieldRow("互动背景",selectBox([{label:"关闭",value:""},...practice.options],practice.selected,"practiceTheme")):""}
    <p class="settingsGlobalTip">在「小工具 → 交互教程」中兑换互动背景。显示自定义背景时，互动背景暂停。</p>
    ${checkLine("显示自定义背景",SETTINGS_STATE.backgroundEnabled,"","backgroundEnabled")}
    ${fieldRow("上传图片",'<input id="backgroundUpload" type="file" accept="image/png,image/jpeg,image/webp"/>')}
    <div class="settingsFieldRow">
      <label class="settingsFieldText" for="backgroundSlider">不透明度（%）</label>
      <span class="settingsControlLine">
        <input id="backgroundSlider" type="range" min="0" max="100" data-settings-field="backgroundOpacity" value="${opacity}">
        ${numberBox(String(opacity),"settingsControlS","backgroundOpacity",' min="0" max="100" aria-label="背景不透明度百分比"')}
      </span>
    </div>
    ${fieldRow("模糊半径（0–40 px）",numberBox(String(SETTINGS_STATE.backgroundBlur),"settingsControlS","backgroundBlur"))}
    ${fieldRow("填充模式",selectBox([{label:"裁剪填满",value:"cover"},{label:"完整适应",value:"contain"},{label:"拉伸",value:"stretch"},{label:"平铺",value:"tile"}],SETTINGS_STATE.backgroundFit,"backgroundFit"))}
    ${fieldRow("莫奈取色",selectBox([{value:"off",label:"关闭"},{value:"auto",label:"跟随背景"},{value:"custom",label:"自选颜色"}],mode,"monetMode"))}
    <div id="monetOptions" ${mode==="off"?"hidden":""}>
      <div id="monetManual" ${mode==="custom"?"":"hidden"}>
        ${fieldRow("主色",textBox(SETTINGS_STATE.monetColor,"settingsControlL","monetColor",' type="color"'))}
      </div>
      ${checkLine("保持面板中性色",SETTINGS_STATE.monetNeutral,"仅调整强调色，不给面板染色。","monetNeutral")}
      <p id="monetStatus" class="settingsGlobalTip" role="status">${escapeHtml(typeof MaaMonet!=="undefined"?MaaMonet.status():"")}</p>
    </div>
  `);
}
