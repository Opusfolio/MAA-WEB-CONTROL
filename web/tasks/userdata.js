function canUseSyncedRoster(p) {
  return (p.update_oper_box ?? true) === true && ["Daily", "Weekly"].includes(p.trigger_interval);
}

function userDataSummary(p) {
  const wanted = [];
  if (p.update_depot ?? true) wanted.push("仓库");
  if (p.update_oper_box ?? true) wanted.push("干员箱");
  if (!wanted.length) return "未勾选识别项，本任务将跳过。";
  const target = wanted.join("、");
  if (p.trigger_interval === "Daily" || p.trigger_interval === "Weekly") {
    const boundary = p.trigger_interval === "Daily" ? "每天" : "每周一";
    const note = canUseSyncedRoster(p) && p.skip_if_yituliu_synced === true
      ? "本周期已手动同步一图流且无跳过条目时，免扫干员箱。其他情况按游戏识别记录判断。"
      : "队列预览可查看每项是否需要更新。";
    return `${target}按各自的成功记录判断，到区服时间${boundary} 04:00 开始新周期。${note}`;
  }
  const legacy = p.trigger_interval != null && p.trigger_interval !== "EveryTime";
  return (legacy ? "原周期无法识别，按每次执行处理。" : "") + `每次执行都识别${target}。`;
}

function renderUserDataUpdateGeneral(p) {
  const interval = p.trigger_interval || "EveryTime";
  return `
    <div class="maaParams wideForm">
      ${checkRow("update_oper_box", "更新干员箱数据", p.update_oper_box ?? true)}
      ${checkRow("update_depot", "更新仓库数据", p.update_depot ?? true)}
      <label for="paramUserDataInterval">触发周期</label>
      <select id="paramUserDataInterval">
        <option value="EveryTime" ${interval === "EveryTime" ? "selected" : ""}>每次执行 (EveryTime)</option>
        <option value="Daily" ${interval === "Daily" ? "selected" : ""}>每日一次 (Daily)</option>
        <option value="Weekly" ${interval === "Weekly" ? "selected" : ""}>每周一次 (Weekly)</option>
      </select>
      ${checkRow("skip_if_yituliu_synced", "本周期已同步一图流时跳过干员箱识别",
        canUseSyncedRoster(p) && p.skip_if_yituliu_synced === true, "", !canUseSyncedRoster(p))}
      <p id="userDataSummary" class="formNote" role="status">${userDataSummary(p)}</p>
      <p class="formNote">一图流选项仅用于每日或每周更新干员箱。请在小工具中核对账号并手动同步。队列不会保存令牌或自动请求一图流。</p>
      <p class="formNote">同一配置、设备、区服与账号下，手动工具和队列共用识别记录。选每日或每周时，若只成功更新了仓库，周期内下次只补干员箱。</p>
    </div>
  `;
}

function collectUserDataUpdateParams() {
  const params = {};
  addBool(params, "update_oper_box", "update_oper_box");
  addBool(params, "update_depot", "update_depot");
  addValue(params, "trigger_interval", "paramUserDataInterval", "EveryTime");
  if ($("skip_if_yituliu_synced")) {
    params.skip_if_yituliu_synced = canUseSyncedRoster(params) && boolOf("skip_if_yituliu_synced");
  }
  return params;
}
