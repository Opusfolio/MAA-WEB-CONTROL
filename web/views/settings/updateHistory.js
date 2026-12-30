// 历史只读，不参与当前版本判断或授权。显示和下载共用同一份白名单投影，不收集表单、日志或请求信息。
const updateHistory = {request:null, entries:null, notice:""};
const HISTORY_COMPONENTS = {web:"Web", core:"核心", resource:"资源"};
const HISTORY_ACTIONS = {check:"检查", download:"下载", install:"安装", rollback:"回滚"};
const HISTORY_TRIGGERS = {manual:"手动", startup:"启动时", scheduled:"定时", automatic:"自动"};
const HISTORY_STATUS = {
  running:"进行中", ok:"成功", failed:"失败", blocked:"已阻止", interrupted:"已中断",
  pending_restart:"待重启核对", rolled_back:"已回滚"
};

function historyVersion(component, value) {
  if (typeof value !== "string" || value.length > 48) return "";
  if (component === "resource") return resourceStamp(value);
  if (component === "web") return webOrder(value.replace(/^v/, ""))?.build === "release" ? value : "";
  return reviewVersion(value) && /^v?\d{1,6}\.\d{1,6}\.\d{1,6}(?:-(?:alpha|beta|rc)\.\d{1,6})?(?:\+build\.(?:0|[1-9]\d{0,5}))?$/.test(value) ? value : "";
}

function projectUpdateEntry(row) {
  if (!updateCode(HISTORY_COMPONENTS, row?.component) || !updateCode(HISTORY_ACTIONS, row.action) ||
      !updateCode(HISTORY_STATUS, row.status)) return null;
  const {component, action, status, trigger, stage, reason, started_at, finished_at, http_status, attempts} = row;
  return {
    component, action, status, trigger:updateCode(HISTORY_TRIGGERS, trigger) ? trigger : "",
    started_at:webUtc(started_at) ? started_at : "", finished_at:webUtc(finished_at) ? finished_at : "",
    current:historyVersion(component, row.current), target:historyVersion(component, row.target),
    stage:updateCode(UPDATE_STAGES, stage) ? stage : "", reason:updateCode(UPDATE_REASONS, reason) ? reason : "",
    http_status:Number.isInteger(http_status) && http_status >= 100 && http_status <= 599 ? http_status : null,
    attempts:Number.isInteger(attempts) && attempts >= 0 && attempts <= 99 ? attempts : null
  };
}

function updateHistoryJson() {
  return JSON.stringify({entries:updateHistory.entries}, null, 2);
}

function updateHistoryRows(entries) {
  const time = stamp => stamp.slice(0, 19).replace("T", " ");
  const summary = ["ok", "failed"].map(status => {
    const row = entries.find(entry => entry.status === status);
    if (!row) return "";
    return `<p>最近${HISTORY_STATUS[status]}：${HISTORY_COMPONENTS[row.component]}${HISTORY_ACTIONS[row.action]} · ${time(row.finished_at || row.started_at) || "时间未知"}</p>`;
  });
  const rows = entries.map(row => {
    const {component, action, status, trigger, current, target, started_at, finished_at} = row;
    const versions = [current && `${current}${component === "resource" ? "（主机）" : ""}`,
      target && `目标 ${target}${component === "resource" ? (action === "check" ? " UTC" : "（主机）") : ""}`].filter(Boolean).join(" → ");
    const details = [time(started_at) || "开始时间未知", finished_at && `结束 ${time(finished_at)}`, versions, updateDiagnostic(row)];
    const tone = status === "ok" ? "ok" : status === "failed" ? "err" : "webReleaseWarning";
    return `<li><strong>${HISTORY_COMPONENTS[component]}${HISTORY_ACTIONS[action]}</strong> · ${HISTORY_TRIGGERS[trigger] || "触发方式未知"} ·
      <span class="${tone}">${HISTORY_STATUS[status]}</span><br>${escapeHtml(details.filter(Boolean).join(" · "))}</li>`;
  });
  return `<p>操作时间为 UTC，按开始时间倒序。检查成功不代表已安装。</p>${summary.join("")}
    <ol tabindex="0" aria-label="更新记录">${rows.join("")}</ol>
    <details><summary>预览脱敏 JSON（${entries.length} 条）</summary>
      <p>仅含操作、版本、时间和诊断代码，分享前请核对。</p>
      <pre tabindex="0">${escapeHtml(updateHistoryJson())}</pre>
      <button type="button" data-update-history="export">导出这份预览</button>
    </details>`;
}

function renderUpdateHistory() {
  const {request, entries, notice} = updateHistory;
  if (!request && !entries && !notice) return "";
  return `<div class="webReleaseActions"><strong>更新历史</strong>
    <button type="button" data-update-history="read"${request ? " disabled" : ""}>刷新记录</button>
    <button type="button" data-update-history="close">收起</button></div>
    <div role="status">${request ? "正在读取本地更新记录…" : escapeHtml(notice)}</div>
    ${entries?.length ? updateHistoryRows(entries) : ""}`;
}

function refreshUpdateHistory() {
  const panel = document.querySelector("[data-update-history-panel]");
  if (panel) panel.innerHTML = renderUpdateHistory();
}

function clearUpdateHistory(notice = "") {
  const {request} = updateHistory;
  Object.assign(updateHistory, {request:null, entries:null, notice});
  if (request) {
    clearTimeout(request.timer);
    request.controller.abort();
  }
  refreshUpdateHistory();
}

async function runUpdateHistoryAction(button) {
  if (!button.isConnected || button.disabled || !webUpdateVisible()) return;
  const action = button.dataset.updateHistory;
  if (action === "close") return clearUpdateHistory();
  if (updateHistory.request) return;
  if (action === "export" && updateHistory.entries?.length && button.closest("details[open]")) {
    return saveSupportBlob(new Blob([updateHistoryJson()], {type:"application/json"}), "maa-update-history.json");
  }
  if (action !== "read") return;
  const request = {controller:new AbortController()};
  Object.assign(updateHistory, {request, entries:null, notice:""});
  refreshUpdateHistory();
  document.querySelector("[data-update-history-panel]")?.scrollIntoView?.({block:"nearest"});
  request.timer = setTimeout(() => {
    if (request === updateHistory.request) clearUpdateHistory("读取超时，请稍后重新查看。");
  }, 18000);
  try {
    const data = await api("/api/update/history", {method:"GET", cache:"no-store", redirect:"error", signal:request.controller.signal});
    if (request !== updateHistory.request) return;
    if (data?.available !== true || !Array.isArray(data.entries) || data.entries.length > 60) {
      updateHistory.notice = "本地记录不可用，请核对服务版本、存储和权限。";
    } else {
      updateHistory.entries = data.entries.map(projectUpdateEntry).filter(Boolean);
      if (!data.entries.length) updateHistory.notice = "暂无更新记录。";
      else if (data.entries.length !== updateHistory.entries.length) updateHistory.notice = "已略过无法核对的记录。";
    }
  } catch {
    if (request === updateHistory.request) updateHistory.notice = "无法读取更新记录，请检查连接和访问权限。";
  } finally {
    clearTimeout(request.timer);
    if (request === updateHistory.request) {
      updateHistory.request = null;
      if (webUpdateVisible()) refreshUpdateHistory();
      else clearUpdateHistory();
    }
  }
}
