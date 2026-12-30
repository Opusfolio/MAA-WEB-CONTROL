function renderGameSection() {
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
    ${checkLine("划火柴模式（自动战斗相关）（不稳定，暂不推荐开启）", false, "", "deploymentWithPause")}
    <button type="button" class="settingsButtonSmall" data-reporting-open aria-haspopup="dialog" aria-controls="reportingDialog">管理企鹅物流与一图流上报</button>
  `);
}
