function canUseSyncedRoster(p) {
  return p.oper_box_source !== "yituliu" && (p.update_oper_box ?? true) === true &&
    ["Daily", "Weekly"].includes(p.trigger_interval);
}

function userDataBindingNote() {
  if (typeof toolsReady !== "function" || !toolsReady() || !/^[a-f0-9]{64}$/.test(toolsIdentity)) {
    return "请保存当前配置并刷新，核对一图流主机凭据。";
  }
  if (TOOLS_STATE.yituliuQueueAvailable) return "已找到主机凭据，执行时核验读取权限。请确认绑定的是当前游戏账号。";
  return `未检测到可用凭据。仅当本轮需要同步一图流时才会拦截启动。请在主机配置 yituliu-${toolsIdentity}，或切回游戏识别。`;
}

function refreshUserDataBinding() {
  const note = $("userDataBinding");
  if (!note) return;
  const source = $("paramOperBoxSource");
  note.hidden = source.disabled || source.value !== "yituliu";
  note.textContent = note.hidden ? "" : userDataBindingNote();
}

function userDataSummary(p) {
  const wanted = [];
  const auto = (p.update_oper_box ?? true) && p.oper_box_source === "yituliu";
  if (p.update_depot ?? true) wanted.push("仓库");
  if (p.update_oper_box ?? true) wanted.push(auto ? "一图流练度" : "干员箱");
  if (!wanted.length) return "未勾选识别项，本任务将跳过。";
  const target = wanted.join("、");
  if (p.trigger_interval === "Daily" || p.trigger_interval === "Weekly") {
    const boundary = p.trigger_interval === "Daily" ? "每天" : "每周一";
    const note = canUseSyncedRoster(p) && p.skip_if_yituliu_synced === true
      ? "本周期已同步一图流且无跳过条目时，免扫干员箱。其他情况按游戏识别记录判断。"
      : auto ? "本周期已有完整一图流记录时跳过同步。" : "队列预览可查看每项是否需要更新。";
    return `${target}按各自的成功记录判断，到区服时间${boundary} 04:00 开始新周期。${note}`;
  }
  const legacy = p.trigger_interval != null && p.trigger_interval !== "EveryTime";
  return (legacy ? "原周期无法识别，按每次执行处理。" : "") + `每次执行都${auto ? "更新" : "识别"}${target}。`;
}

function renderUserDataUpdateGeneral(p) {
  const interval = p.trigger_interval || "EveryTime";
  const auto = p.oper_box_source === "yituliu";
  const showBinding = auto && (p.update_oper_box ?? true);
  return `
    <div class="maaParams wideForm">
      ${checkRow("update_oper_box", "更新干员箱数据", p.update_oper_box ?? true)}
      <label for="paramOperBoxSource">干员箱来源</label>
      <select id="paramOperBoxSource" ${(p.update_oper_box ?? true) ? "" : "disabled"}>
        <option value="game" ${!auto ? "selected" : ""}>游戏识别</option>
        <option value="yituliu" ${auto ? "selected" : ""}>一图流自动同步</option>
      </select>
      <p id="userDataBinding" class="formNote" role="status" ${showBinding ? "" : "hidden"}>${showBinding ? userDataBindingNote() : ""}</p>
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
      <p class="formNote">游戏识别可按周期免扫。一图流自动同步使用主机凭据读取练度。同一任务的仓库和一图流均到期时并行更新，分别保存成功结果，失败则停止后续任务。仅同步练度时不连接游戏，不执行后置动作。</p>
      <p class="formNote">同一配置、设备、区服与账号下，手动工具和队列共用识别记录。选每日或每周时，若只成功更新了仓库，周期内下次只补干员箱。</p>
    </div>
  `;
}

function collectUserDataUpdateParams() {
  const params = {};
  addBool(params, "update_oper_box", "update_oper_box");
  addBool(params, "update_depot", "update_depot");
  addValue(params, "trigger_interval", "paramUserDataInterval", "EveryTime");
  if ($("paramOperBoxSource")) params.oper_box_source = $("paramOperBoxSource").value;
  if ($("skip_if_yituliu_synced")) {
    params.skip_if_yituliu_synced = canUseSyncedRoster(params) && boolOf("skip_if_yituliu_synced");
  }
  return params;
}
