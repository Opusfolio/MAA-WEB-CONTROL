function renderGameSection() {
  const pause = SETTINGS_STATE.deploymentWithPause === true;
  const touch = touchModeLabel(SETTINGS_STATE.touchMode);
  const pauseNote = deploymentPauseNote(touch, pause);
  const clientType = typeof canonicalClientType === "function" ? canonicalClientType(SETTINGS_STATE.clientType) : SETTINGS_STATE.clientType;
  const clientOptions = typeof clientTypeOptionsList === "function" ? clientTypeOptionsList() : [
    { label: "官服", value: "Official" },
    { label: "Bilibili服", value: "Bilibili" },
    { label: "国际服 (YostarEN)", value: "YoStarEN" },
    { label: "日服 (YostarJP)", value: "YoStarJP" },
    { label: "韩服 (YostarKR)", value: "YoStarKR" },
    { label: "繁中服 (txwy)", value: "txwy" }
  ];
  const overseasTip = clientType && !["Official", "Bilibili"].includes(clientType)
    ? '<p class="settingsLineText">海外服资源适配提示</p>'
    : "";
  const yostarTip = clientType === "YoStarEN"
    ? '<p class="settingsLineText">YoStarEN 需要使用 1920x1080 分辨率。</p>'
    : "";
  return settingsColumn(`
    ${fieldRow("客户端类型", selectBox(clientOptions, clientType, "clientType"))}
    ${yostarTip}
    ${overseasTip}
    ${checkLine("划火柴模式（实验性）", pause, "自动战斗部署干员时尝试暂停游戏，方便连续部署。效果不稳定，默认关闭。",
      "deploymentWithPause", !pause && touch === TOUCH_MODES[2])}
    ${pauseNote ? `<p class="settingsLineText" role="status" data-pause-note>${escapeHtml(pauseNote)}</p>` : ""}
    <button type="button" class="settingsButtonSmall" data-reporting-open aria-haspopup="dialog" aria-controls="reportingDialog">管理企鹅物流与一图流上报</button>
  `);
}
