// Restrict suggestions, not the existing free-form ADB address or custom paths.
function isRecentAdbAddress(value) {
  if (typeof value !== "string" || value.length > 255) return false;
  const match = /^(?:[A-Za-z0-9_][A-Za-z0-9._-]*|\[[0-9A-Fa-f:]+\])(?::([0-9]{1,5}))?$/.exec(value);
  return Boolean(match && (!match[1] || (Number(match[1]) >= 1 && Number(match[1]) <= 65535)));
}

function recentAdbAddresses(profile) {
  // An explicit [] means the user removed even the current suggestion.
  const rows = profile?.adb_address_history ?? [profile?.adb?.address];
  return Array.isArray(rows) ? [...new Set(rows.filter(isRecentAdbAddress))].slice(0, 5) : [];
}

// Both editors can be mounted. A hidden editor must not invalidate the other
// editor's controls or carry an old session into the active profile.
const adbHistoryViews = {
  settings: { input: '[data-settings-field="adbAddress"]', root: "[data-adb-history]", revision: 0 },
  basement: { input: "#paramAdbAddress", root: "[data-startup-history]", revision: 0 }
};

function renderAdbHistory(view = "settings") {
  const editor = adbHistoryViews[view];
  editor.session = typeof profileSession !== "undefined" && profileSession;
  const revision = ++editor.revision;
  const rows = recentAdbAddresses(state.profile);
  if (!rows.length) return "";
  return `<details class="adbHistory"><summary>最近连接地址（${rows.length}）</summary>
    ${rows.map(value => {
      const address = escapeHtml(value);
      const data = `type="button" data-adb-choice="${address}" data-adb-revision="${revision}"`;
      return `<div><button ${data} aria-label="使用 ${address}">${address}</button>
        <button ${data} data-adb-remove aria-label="移除 ${address}">移除</button></div>`;
    }).join("")}</details>`;
}

function canChangeAdbAddress(view = "settings") {
  return Boolean(state.currentView === view && state.profile && profileSession && profileSession === adbHistoryViews[view].session &&
    profileSession.name === state.profile.name && !profileSession.conflict && !isSettingsEditingLocked());
}

function refreshAdbHistory(view) {
  const root = document.querySelector(adbHistoryViews[view].root);
  if (!root) return;
  const open = root.querySelector("details")?.open;
  root.innerHTML = renderAdbHistory(view);
  const details = root.querySelector("details");
  if (open && details) details.open = true;
}

function commitAdbAddress(raw, input, view = "settings") {
  if (!canChangeAdbAddress(view)) {
    if (input) input.value = state.profile?.adb?.address ?? "";
    return false;
  }
  const normalized = raw.trim().replaceAll(" ", "").replace(/[：；;]/g, ":");
  const address = isRecentAdbAddress(normalized) ? normalized : raw;
  if (input) input.value = address;
  clearAdbScan();
  if (address === state.profile.adb?.address) return true;
  if (isRecentAdbAddress(address)) {
    const others = recentAdbAddresses(state.profile).filter(value => value !== address);
    state.profile.adb_address_history = [address, ...others].slice(0, 5);
  }
  SETTINGS_STATE.adbAddress = address;
  SETTINGS_STATE.adbDetectResult = "";
  document.querySelector("[data-adb-detection]")?.remove();
  const screenshot = document.querySelector("#screenshotTestResult");
  if (screenshot) {
    screenshot.textContent = "连接地址已更改，请重新进行截图测试。";
    screenshot.classList.remove("err", "slow");
  }
  saveSettingsProfile({ immediate: true, field: "adbAddress" });
  refreshAdbHistory(view);
  return true;
}

function chooseAdbAddress(button, view = "settings") {
  const {adbChoice, adbRevision} = button.dataset;
  const editor = adbHistoryViews[view];
  const rows = recentAdbAddresses(state.profile);
  if (!canChangeAdbAddress(view) || adbRevision !== String(editor.revision) || !rows.includes(adbChoice)) return;
  const input = document.querySelector(editor.input);
  if (button.hasAttribute("data-adb-remove")) {
    state.profile.adb_address_history = rows.filter(value => value !== adbChoice);
    saveSettingsProfile({ immediate: true, field: "adbAddressHistory" });
    refreshAdbHistory(view);
    const summary = document.querySelector(editor.root + " summary");
    if (summary) return summary.focus();
  } else {
    commitAdbAddress(adbChoice, input, view);
  }
  input?.focus();
}

let adbScan = null, adbScanId = 0;

function clearAdbScan() {
  if (!adbScan) return;
  adbScan = null;
  document.querySelector("[data-adb-scan]")?.remove();
}

function currentAdbScan(scan) {
  return scan && scan === adbScan && scan.session === profileSession && scan.version === profileEditVersion &&
    canChangeAdbAddress();
}

function renderAdbScan() {
  if (!currentAdbScan(adbScan)) {
    adbScan = null;
    return "";
  }
  const {id, devices} = adbScan;
  if (!devices) return '<p data-adb-scan role="status">正在扫描可用设备……</p>';
  const button = (value, label) => `<button type="button" data-adb-scan-id="${id}" data-adb-device="${value}">${label}</button>`;
  return `<div data-adb-scan class="adbDeviceList" role="group" aria-label="选择在线设备">
    <p role="status">检测到多个在线设备，请选择连接地址。当前配置尚未更改。</p>
    ${devices.map(address => button(escapeHtml(address), escapeHtml(address) +
       (address === state.profile.adb?.address ? "（当前）" : ""))).join("")}
    ${button("", "取消")}</div>`;
}

function chooseDetectedDevice(button) {
  const {adbDevice, adbScanId: id} = button.dataset;
  if (!currentAdbScan(adbScan) || id !== String(adbScan.id) || !adbScan.devices) return;
  if (!adbDevice) {
    clearAdbScan();
    document.querySelector('[data-settings-action="detectAdb"]')?.focus();
    return;
  }
  if (!adbScan.devices.includes(adbDevice)) return;
  const input = document.querySelector(adbHistoryViews.settings.input);
  if (commitAdbAddress(adbDevice, input)) input?.focus();
}

function renderConnectionSection() {
  const detectResult = SETTINGS_STATE.adbDetectResult || "";
  const modified = SETTINGS_STATE.connectConfig === "ModifiedADB";
  const touch = touchModeLabel(SETTINGS_STATE.touchMode);
  const pauseNote = SETTINGS_STATE.deploymentWithPause && deploymentPauseNote(touch, true);
  const choices = TOUCH_MODES.includes(touch) ? TOUCH_MODES : [touch, ...TOUCH_MODES];
  const presets = [{label: "通用ADB", value: "General"}, {label: "快速ADB", value: "ModifiedADB"}];
  if (SETTINGS_STATE.connectConfig === "Custom") presets.push({label: "自定义（保留）", value: "Custom"});
  const bridge = typeof profileSession !== "undefined" && profileSession?.adbBridge;
  const legacyFast = modified && ["fast", "direct-fast"].includes(bridge);
  const unavailable = modified && bridge === "unavailable";
  const note = legacyFast ? "当前沿用旧版快速ADB。宿舍和助理的原生截图需要新版宿主入口。"
    : unavailable ? "宿主机尚未配置快速ADB，请配置截图入口或选择通用ADB。"
    : "快速ADB 默认使用快速截图，宿舍换班和更换助理时改用原生截图。启用后会关闭 ADB Lite。";
  return settingsColumn(`
    <div class="settingsInlinePair">
      <button class="settingsButtonSmall" type="button" data-settings-action="detectAdb">自动检测连接</button>
      <button class="settingsButtonSmall" type="button" data-settings-action="redroidStatus">检查 redroid 容器</button>
    </div>
    ${renderAdbScan()}
    ${detectResult ? `<p data-adb-detection class="settingsLineText ${SETTINGS_STATE.adbDetectLevel || ""}">${escapeHtml(detectResult)}</p>` : ""}
    ${fieldRow("连接配置", selectBox(presets, SETTINGS_STATE.connectConfig, "connectConfig"),
      "通用ADB 使用下方填写的路径。快速ADB 使用宿主机配置的截图入口。切换后重新连接生效。", "settingsControlXL")}
    ${modified ? `<p class="settingsLineText ${unavailable ? "err" : ""}" role="status">${note}</p>` : ""}
    ${fieldRow("连接地址", textBox(SETTINGS_STATE.adbAddress, "settingsControlXL", "adbAddress", ' autocomplete="off"'), "仅保存到当前配置。选择最近地址后请核对设备和账号。")}
    <div data-adb-history>${renderAdbHistory()}</div>
    ${fieldRow("ADB 路径", textBox(modified ? "由宿主机管理" : SETTINGS_STATE.adbPath, "settingsControlXL", "adbPath", modified ? " readonly" : ""))}
    ${fieldRow("触控模式", selectBox(choices, touch, "touchMode"), "更改后下次连接生效。ADB Input 滑动较慢，精确操作容易失败。")}
    ${pauseNote ? `<p class="settingsLineText" role="status" data-pause-note>${escapeHtml(pauseNote)}</p>` : ""}
    ${legacyTouchMode(state.profile?.adb?.touch_mode || firstTaskParams("StartUp")?.touch_mode) ?
      '<p class="settingsLineText" role="status">旧实验触控模式已停用，此配置按 Minitouch 连接。</p>' : ""}
    <div class="settingsInlinePair">${checkLine("退出时释放 ADB", false, "", "killAdbOnExit")}${checkLine("使用 ADB Lite（实验性功能）", false, "", "adbLiteEnabled", modified)}</div>
    ${checkLine("连接失败后重启 ADB Server", true, "MaaCore 第一次连接失败时自动执行 adb kill-server 后重试。", "allowAdbRestart")}
    ${checkLine("连接失败后强制结束 ADB 进程", false, "Linux 上执行 pkill -9 adb，会中断本机其他 ADB 会话。", "allowAdbHardRestart")}
    <button class="settingsButtonSmall" type="button" data-settings-action="screenshotTest">截图测试</button>
    <p class="settingsLineText" id="screenshotTestResult" role="status">点击「截图测试」检查当前连接，查看核心最近回报的分辨率、帧率和截图耗时。</p>
  `);
}

async function settingsAdbRequest(path) {
  const session = typeof profileSession !== "undefined" && profileSession;
  if (!session) return api(path, {method: "POST"});
  const version = profileEditVersion;
  if (session.deferred) await session.deferred.done;
  if (session.pending) await session.pending;
  const current = () => session === profileSession && version === profileEditVersion && session.savedVersion === version;
  if (!current()) throw new Error("连接配置尚未保存或已切换，请重试。");
  const result = await profileRequest(session, path + "?profile_name=" + encodeURIComponent(session.name), {method: "POST"});
  if (!current()) throw new Error("连接配置已变化，请重新检测。");
  return result;
}

async function runSettingsScreenshotTest() {
  if (typeof api !== "function") return;
  const resultEl = document.getElementById("screenshotTestResult");
  if (resultEl?.getAttribute("aria-busy") === "true") return;
  resultEl?.setAttribute("aria-busy", "true");
  resultEl?.classList?.remove("err", "slow");
  if (resultEl) resultEl.textContent = "截图测试中……";
  try {
    const t0 = Date.now();
    const result = await settingsAdbRequest("/api/adb/test-screenshot");
    const elapsed = Date.now() - t0;
    if (resultEl) {
      const ms = screenshotBenchmarkMs(result.benchmark?.cost);
      if (!result.ok || (result.benchmark && ms === null)) resultEl.classList?.add("err");
      else if (ms > 400) resultEl.classList?.add("slow");
      resultEl.textContent = result.ok
        ? [`截图成功（请求往返 ${elapsed} ms）`, formatScreenshotBenchmark(result.benchmark),
           ...formatConnectionMetrics(result.metrics)].filter(Boolean).join(" · ")
        : `截图失败: ${result.message || "未知错误"}`;
    }
  } catch (error) {
    resultEl?.classList?.add("err");
    if (resultEl) resultEl.textContent = `截图失败: ${error.message || "请求错误"}`;
  } finally {
    resultEl?.removeAttribute("aria-busy");
  }
}

function formatConnectionMetrics(metrics) {
  const { resolution, fps, cost } = metrics || {};
  const lines = [];
  const positive = value => Number.isSafeInteger(value) && value > 0;
  if (positive(resolution?.width) && positive(resolution?.height)) {
    lines.push(`分辨率 ${resolution.width} × ${resolution.height}`);
  }
  if (positive(fps)) lines.push(`设备帧率 ${fps} FPS${fps === 60 ? "" : "（建议 60 FPS）"}`);
  const duration = value => Number.isSafeInteger(value) && value >= 0 && value <= 3600000;
  if (cost && [cost.min, cost.avg, cost.max].every(duration) && cost.min <= cost.avg && cost.avg <= cost.max &&
      (cost.fault_times === undefined || (duration(cost.fault_times) && cost.fault_times < 30))) {
    lines.push(`近期截图平均 ${cost.avg} ms（${cost.min}–${cost.max} ms）`);
    if (positive(cost.fault_times)) lines.push(`近期截图失败 ${cost.fault_times} 次`);
  }
  return lines;
}

function screenshotBenchmarkMs(value) {
  if (typeof value === "string" && /^[0-9]{1,7}$/.test(value)) value = Number(value);
  return Number.isSafeInteger(value) && value >= 0 && value <= 3600000 ? value : null;
}

function formatScreenshotBenchmark(benchmark) {
  if (!benchmark || typeof benchmark !== "object") return "";
  const ms = screenshotBenchmarkMs(benchmark.cost);
  if (ms === null) return "核心截图测速不可用";
  const method = benchmark.method || "Unknown";
  return `核心最快方式 ${method} ${ms.toLocaleString("zh-CN")} ms${ms > 400 ? "（截图偏慢）" : ""}`;
}

async function runSettingsAdbDetect() {
  if (typeof api !== "function" || !canChangeAdbAddress()) return;
  const scan = { session: profileSession, version: profileEditVersion, id: ++adbScanId };
  adbScan = scan;
  SETTINGS_STATE.adbDetectResult = "";
  SETTINGS_STATE.adbDetectLevel = "";
  renderSettingsView();
  try {
    const result = await settingsAdbRequest("/api/adb/detect");
    if (!currentAdbScan(scan)) return;
    // Older services may still nominate the first serial when several are online.
    const rows = Array.isArray(result.devices) ? result.devices : [];
    const devices = [...new Set(rows)].filter(value => value !== "1234567890ABCDEF");
    if (result.ok && devices.length && !devices.every(isRecentAdbAddress)) {
      throw Error("检测到非常规设备地址，请核对后手动填写。");
    }
    if (result.ok && devices.length > 1) {
      scan.devices = devices;
      renderSettingsView();
      document.querySelector("[data-adb-device]")?.focus();
      return;
    }
    if (result.ok && devices.length === 1 && !result.requires_selection) {
      commitAdbAddress(devices[0]);
      SETTINGS_STATE.adbDetectResult = `检测到 ${devices[0]}，已填入连接地址`;
      SETTINGS_STATE.adbDetectLevel = "ok";
      if (typeof showToast === "function") showToast(SETTINGS_STATE.adbDetectResult, "success");
    } else {
      SETTINGS_STATE.adbDetectResult = (!result.ok && result.message) || "未检测到可用设备";
      SETTINGS_STATE.adbDetectLevel = "err";
      if (typeof showToast === "function") showToast(SETTINGS_STATE.adbDetectResult, "warning");
    }
  } catch (error) {
    if (!currentAdbScan(scan)) return;
    SETTINGS_STATE.adbDetectResult = `检测失败：${error.message || "请求错误"}`;
    SETTINGS_STATE.adbDetectLevel = "err";
    showError(error);
  } finally {
    if (adbScan === scan && (!scan.devices || !currentAdbScan(scan))) clearAdbScan();
  }
  renderSettingsView();
}

async function runSettingsRedroidStatus() {
  if (typeof api !== "function") return;
  clearAdbScan();
  try {
    const result = await api("/api/redroid/status");
    SETTINGS_STATE.adbDetectResult = result.message || "";
    SETTINGS_STATE.adbDetectLevel = result.available ? "ok" : "err";
    if (typeof showToast === "function") showToast(result.message || "已查询容器状态", result.available ? "success" : "warning");
  } catch (error) {
    SETTINGS_STATE.adbDetectResult = `查询失败：${error.message || "请求错误"}`;
    SETTINGS_STATE.adbDetectLevel = "err";
    showError(error);
  }
  renderSettingsView();
}
