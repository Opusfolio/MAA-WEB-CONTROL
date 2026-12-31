function renderRemoteSection() {
  const config = SETTINGS_STATE.remote || {enabled:false,poll_url:"",report_url:"",interval_ms:1000,user:"",device:"",profile_name:""};
  return settingsColumn(`
    <p class="settingsGlobalTip">MAA 出站轮询协议；默认关闭。不开放匿名入站执行接口，不接受远端脚本和任意核心参数。</p>
    <p class="settingsLineText">注意：随意填入未知来源的地址可能会导致您的账户受到损失。</p>
    ${checkLine("启用远程控制",config.enabled,"仅允许可信服务下发固定指令。寻访等需要手动确认的操作无法通过远控授权。","remote.enabled")}
    ${fieldRow("使用配置",selectBox([{label:"请选择配置",value:""},...(state.profiles || []).map((name)=>({label:name,value:name}))],config.profile_name,"remote.profile_name"))}
    <p class="formNote">远控选关会把常规候选替换为一关。固定周计划和跳过日保持原样。</p>
    <button class="settingsButtonSmall" type="button" data-settings-action="previewRemoteStage">核对选关范围</button>
    <div class="settingsLineText" role="status" data-remote-stage-preview></div>
    <p class="formNote">已保存的服务地址和用户标识以掩码显示；保留掩码表示不修改，清空表示删除。</p>
    ${fieldRow("获取任务端点", textBox(config.poll_url, "settingsControlXL", "remote.poll_url"))}
    ${fieldRow("汇报任务端点", textBox(config.report_url, "settingsControlXL", "remote.report_url"))}
    ${fieldRow("轮询间隔 (ms)", numberBox(String(config.interval_ms), "settingsControlS", "remote.interval_ms"))}
    ${fieldRow("用户标识符", textBox(config.user,"settingsControlL","remote.user"))}
    ${fieldRow("设备标识符（只读）", textBox(config.device,"settingsControlL",""," readonly"))}
    <button class="settingsButtonSmall" type="button" data-settings-action="saveRemote">保存远控配置</button>
    <button class="settingsButtonSmall" type="button" data-settings-action="refreshRemoteStatus">刷新远控状态</button>
    <div role="status" data-remote-state class="settingsLineText">${remoteStateMarkup()}</div>
    <a class="settingsLink" href="https://maa.plus/docs/开发文档/远程控制协议.html" target="_blank" rel="noreferrer">远程控制功能开发者文档</a>
  `);
}

let remotePreviewRevision = 0;

function clearRemoteStagePreview() {
  remotePreviewRevision++;
  document.querySelector("[data-remote-stage-preview]")?.replaceChildren();
}

async function previewRemoteStage() {
  const target = document.querySelector("[data-remote-stage-preview]");
  const name = document.querySelector('[data-settings-field="remote.profile_name"]')?.value;
  const revision = ++remotePreviewRevision;
  if (!name) {
    target.textContent = "请先选择配置。";
    return;
  }
  target.textContent = "正在核对已保存配置…";
  try {
    const result = await api("/api/remote/stage-preview?profile_name=" + encodeURIComponent(name));
    if (!target.isConnected || revision !== remotePreviewRevision) return;
    if (result.mode === "regular") {
      target.textContent = "已保存配置未启用周计划，每天都使用常规候选。";
      return;
    }
    const labels = {follow:"跟随常规",fixed:"固定不变",skip:"跳过"};
    if (result.mode !== "weekly" || !Array.isArray(result.days) || result.days.length !== 7 ||
        result.days.some(day => !Object.hasOwn(labels, day))) throw Error("Invalid preview");
    target.textContent = result.days.includes("follow") ? "按已保存周计划" : "本周计划没有跟随日，远控选关不影响排期。";
    for (const [key, label] of Object.entries(labels)) {
      const days = result.days.flatMap((day,i) => day === key ? ["周" + "一二三四五六日"[i]] : []);
      if (!days.length) continue;
      const row = document.createElement("div");
      row.textContent = label + " · " + days.join("、");
      target.append(row);
    }
  } catch (error) {
    if (target.isConnected && revision === remotePreviewRevision) {
      target.textContent = "无法核对，请检查配置是否存在、理智作战任务是否唯一，以及周计划格式。";
    }
  }
}

let remoteStateRevision = 0;

function remoteStateMarkup() {
  const info = SETTINGS_STATE.remoteSnapshot;
  const status = escapeHtml(SETTINGS_STATE.remoteStatus || "");
  if (!info || !Array.isArray(info.recent)) return status;
  const outcomes = {PENDING:"待处理或运行中", SUCCESS:"成功", FAILED:"失败"};
  const reports = {waiting:"待结果", sent:"已汇报", pending:"待汇报", retry:"汇报重试中"};
  const items = info.recent.slice(0,5).map(row => {
    const fail = row.status === "FAILED", retry = row.report === "retry";
    const result = escapeHtml(outcomes[row.status] || "未知");
    const report = escapeHtml(reports[row.report] || "未知");
    return `<div class="settingsLineText ${fail ? "err" : retry ? "slow" : ""}">${escapeHtml(row.command)} · ${result} · ${report}</div>`;
  }).join("");
  return `${status}
    <div>顺序任务${info.active_task ? "处理中" : "空闲"} · 排队 ${Number(info.queued)} 条</div>
    <div>待汇报 ${Number(info.pending_reports)} 条，其中重试 ${Number(info.retrying_reports)} 条</div>
    ${items ? `<details><summary>最近指令（不含心跳）</summary>${items}
      <p class="formNote">按接收顺序显示最近五条。汇报重试不会重新执行指令。停止请求请结合运行状态核实。</p></details>` : ""}`;
}

function setRemoteSnapshot(result, saved = false) {
  SETTINGS_STATE.remoteSnapshot = result.state;
  SETTINGS_STATE.remoteStatus = result.state.last_error || (saved ? "已保存 · " : "") +
    (result.config.enabled ? "远控已启用" : "远控已关闭");
}

async function loadRemoteConfig(statusOnly = false) {
  const revision = ++remoteStateRevision;
  try {
    const result = await api("/api/remote");
    if (revision !== remoteStateRevision) return;
    setRemoteSnapshot(result);
    if (!statusOnly) SETTINGS_STATE.remote = result.config;
  } catch (error) {
    if (revision !== remoteStateRevision) return;
    SETTINGS_STATE.remoteSnapshot = null;
    SETTINGS_STATE.remoteStatus = "远控状态读取失败，请重试。";
  }
  const target = document.querySelector("[data-remote-state]");
  if (target) target.innerHTML = remoteStateMarkup();
}

async function saveRemoteConfig() {
  try {
    const result = await api("/api/remote",{method:"PUT",body:JSON.stringify(SETTINGS_STATE.remote)});
    remoteStateRevision++;
    SETTINGS_STATE.remote = result.config;
    setRemoteSnapshot(result, true);
  } catch (error) { showError(error); }
  renderSettingsView();
}
