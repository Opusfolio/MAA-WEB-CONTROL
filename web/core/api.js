async function api(path, options = {}, onResponse = null) {
  const headers = { "Content-Type": "application/json", ...options.headers };
  let response = await fetch(path, { ...options, headers });
  // Challenges are bound to this exact request and are never saved with profiles.
  if (response.status === 428 && options.method === "POST") {
    const { detail } = await response.json();
    if (!detail?.confirmation || !window.confirm(`${detail.message}\n\n仅批准本次执行？`)) {
      throw new Error("已取消高风险操作，未执行任务。");
    }
    headers["X-MAA-Confirmation"] = detail.confirmation;
    response = await fetch(path, { ...options, headers });
    if (response.status === 428) throw new Error("确认已失效或配置已变化，请重新检查后启动。");
  }
  if (response.status === 401 && typeof promptForAccess === "function") promptForAccess();
  if (!response.ok) {
    const error = new Error(await response.text() || response.statusText);
    error.status = response.status;
    throw error;
  }
  const data = await response.json();
  if (onResponse) onResponse(response);
  return data;
}

function statusMessage(status, unavailableText) {
  if (status?.message) return status.message;
  return status?.available ? "可用" : unavailableText;
}

let refreshStatusTimer = null;

function scheduleRefreshStatus() {
  if (refreshStatusTimer) return;
  refreshStatusTimer = setTimeout(() => {
    refreshStatusTimer = null;
    refreshStatus().catch(showError);
  }, 600);
}

async function refreshStatus() {
  const [status, adb] = await Promise.all([
    api("/api/status"),
    api("/api/adb/devices")
  ]);
  state.runnerState = status.state || "Idle";
  setText("runnerState", status.state);
  setText("sideRunnerState", status.state);
  setText("taskProgress", `${status.appended_tasks} / ${status.total_tasks}`);
  setText("sideTaskProgress", `${status.appended_tasks} / ${status.total_tasks}`);
  setText("adbStatus", statusMessage(adb, "未配置"));
  setText("toolsAdbStatus", statusMessage(adb, "未配置"));
  syncRunnerControls();
  if (typeof syncCopilotRunState === "function") syncCopilotRunState(state.runnerState);
}
