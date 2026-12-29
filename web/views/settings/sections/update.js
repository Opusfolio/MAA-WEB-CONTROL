const CORE_UPDATE_POLL_INTERVAL_MS = 2000;
const CORE_UPDATE_POLL_LIMIT = 300;
const RESOURCE_UPDATE_POLL_INTERVAL_MS = 3000;
// Source-level reference for this Web branch, not a minimum or release feed.
const CORE_REFERENCE = "6.23.5";
let lastResourceJobId = "";
let versionRequest = 0;

// 只展示完整版本标签，不从错误文本、包名或资源名里截取数字。
function reviewVersion(value) {
  if (typeof value !== "string" || value.length > 96) return "";
  const match = /^v?(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)(?:-([a-zA-Z0-9.-]+))?(?:\+([a-zA-Z0-9.-]+))?$/.exec(value);
  if (!match || match[1]?.split(".").some(part => !part || /^0\d+$/.test(part))
      || match[2]?.split(".").includes("")) return "";
  return value;
}

function coreCandidateText(core, loaded) {
  if (!core) return "尚无记录，可手动检查更新";
  const current = reviewVersion(core.current);
  const latest = reviewVersion(core.latest);
  const source = core.source === "MaaApi" ? "Maa API" : core.source === "MirrorChyan" ? "Mirror酱" : "来源未知";
  if (!current || !latest || typeof core.has_update !== "boolean") return `版本信息不足，无法判断（${source}）`;
  if (!loaded || current.replace(/^v/, "") !== loaded.replace(/^v/, "")) return `基于 ${current}，请重新检查（${source}）`;
  if (core.has_update && current.replace(/^v/, "") === latest.replace(/^v/, "")) return "检查结果冲突，请重新检查";
  const status = core.has_update ? "候选" : "未发现更新，源版本";
  return `${status} ${latest}（${source}）`;
}

function coreActionText(action) {
  if (!action) return "";
  const name = action.rollback === true ? "回滚" : "更新";
  const target = reviewVersion(action.version);
  const prefix = target ? `${name}目标 ${target}` : name;
  if (action.state === "failed" || action.ok === false) return `${prefix} · 失败，请核对本机状态`;
  if (action.updater_started === true) return `${prefix} · 核心更新器已启动，请停服，确认安装完成后再启动 Web`;
  if (action.restart_required === true || action.state === "restarting") {
    const scheduled = action.restart_scheduled === true || action.state === "restarting";
    return `${prefix} · ${scheduled ? "等待服务重启" : "需手动重启服务"}，重启后核对加载版本`;
  }
  if (action.state === "running") return `${prefix} · 进行中`;
  if (action.package) return `${prefix} · 已下载，未确认安装版本`;
  return `${prefix} · 未确认安装版本`;
}

function renderVersionReview() {
  const update = SETTINGS_STATE.updateState;
  const loaded = reviewVersion(SETTINGS_STATE.coreVersion);
  const action = coreActionText(update?.core_action);
  const pointer = update?.rollback?.rollback_available;
  const report = loaded ? `${loaded} · 核心上次报告${pointer == null ? "（可能为缓存）" : ""}` : "未知，未获取可靠版本";
  const match = !loaded ? "无法比较" : loaded.replace(/^v/, "") === CORE_REFERENCE
    ? "版本号一致，仍需核对资源" : "版本号不同，请核对任务参数与资源后再运行";
  const rollback = pointer === true ? "有上一版指针，回滚前才校验备份（版本未知）" : pointer === false ? "无有效的上一版指针" : "未确认备份状态";
  const time = update?.checked_at;
  const checked = typeof time === "string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|\+00:00)$/.test(time)
    ? ` · ${time.slice(0, 16).replace("T", " ")} UTC` : "";
  return `<section class="versionReview" aria-label="升级前核对">
    <strong>升级前核对</strong>
    <dl>
      <dt>核心报告</dt><dd data-version-review="loaded">${escapeHtml(report)}</dd>
      <dt>开发基线</dt><dd data-version-review="reference">MaaCore v${CORE_REFERENCE} · ${match}</dd>
      <dt>上次检查</dt><dd data-version-review="candidate">${escapeHtml(coreCandidateText(update?.core, loaded) + checked)}</dd>
      ${action ? `<dt>核心操作</dt><dd data-version-review="action">${escapeHtml(action)}</dd>` : ""}
      <dt>本地回滚</dt><dd data-version-review="rollback">${rollback}</dd>
    </dl>
    <p>未独立核验磁盘版本。候选不代表已安装或已验证兼容，切换渠道或来源后请重新检查。</p>
    <p>资源可单独更新。回滚会一并恢复上一版核心和资源，需重启服务。</p>
  </section>`;
}

function renderUpdateSection() {
  const isGithub = SETTINGS_STATE.updateSource === "Github";
  const isMirror = SETTINGS_STATE.updateSource === "MirrorChyan";
  const busy = Boolean(SETTINGS_STATE.updateBusy);
  const status = updateStatusText();
  const web = typeof webReleaseResult === "function";
  return settingsColumn(`
    <section class="webReleaseReview" aria-label="Web 控制台更新">
      <strong>Web 控制台 · ${escapeHtml(reviewVersion(SETTINGS_STATE.webVersion) || "版本未载入")}</strong>
      <p>从本项目的 GitHub 发行页检查更新，不使用核心的代理或凭据。切换渠道只预览，保存后生效。</p>
      <div class="webReleaseActions"><label>Web 渠道 <select data-web-channel>
        <option value="stable">仅稳定版</option>
        <option value="preview"${web && webReleases.channel === "preview" ? " selected" : ""}>稳定版及 Beta / RC</option>
      </select></label><button type="button" data-web-check${!web || webCheckBlocked() ? " disabled" : ""}>检查 Web 版本</button>
      <button type="button" data-web-action="refresh"${!web || webRequestBusy() ? " disabled" : ""}>刷新本地状态</button></div>
      <div data-web-options>${web ? webUpdateOptions() : ""}</div>
      <div data-web-status role="status">${web ? webUpdateStatus() : ""}</div>
      <div data-web-result role="status">${web ? webReleaseResult() : "请刷新页面后重试。"}</div>
    </section>
    <p class="settingsGlobalTip">以下是 MaaCore 与资源更新设置，自动检查、下载和安装选项不适用于 Web。</p>
    <div class="settingsSplit settingsUpdateGrid">
      <div class="settingsColumn">
        ${checkLine("启动时检查更新", true, "", "startupUpdateCheck")}
        ${checkLine("定时检查更新", false, "鹰角历 0:00 / 18:00 检查更新。", "scheduledUpdateCheck")}
        ${checkLine("自动下载更新包", true, "", "autoDownloadUpdatePackage")}
        ${checkLine("自动安装更新包", false, "", "autoInstallUpdatePackage")}
        ${checkLine("显示 MAA.Updater 控制台输出", false, "", "showUpdaterConsole")}
        ${isGithub ? checkLine("强制使用 GitHub", false, "忽略 Maa API 返回的镜像下载地址。", "forceGithubGlobalSource") : ""}
        ${fieldRow("更新渠道", selectBox([
          { label: "稳定版", value: "stable" },
          { label: "公测版", value: "beta" },
          { label: "内测版", value: "alpha" }
        ], SETTINGS_STATE.updateChannel, "updateChannel", "settingsControlL"))}
        ${fieldRow("更新源", selectBox([
          { label: "GitHub", value: "Github" },
          { label: "Mirror酱", value: "MirrorChyan" }
        ], SETTINGS_STATE.updateSource, "updateSource", "settingsControlL"))}
        ${isMirror ? fieldRow("Mirror酱 CDK", textBox(SETTINGS_STATE.mirrorChyanCdk, "settingsControlL", "mirrorChyanCdk", ' type="password" autocomplete="off"'), "CDK 只保存在服务端 data/update.json，不写入浏览器本地存储。") : ""}
        ${fieldRow("Proxy 类型", selectBox([
          { label: "不使用", value: "" },
          { label: "HTTP Proxy", value: "http" },
          { label: "SOCKS5 Proxy", value: "socks5" }
        ], SETTINGS_STATE.proxyType, "proxyType"))}
        ${SETTINGS_STATE.proxyType ? fieldRow("Proxy 地址", textBox(SETTINGS_STATE.proxyAddress, "settingsControlL", "proxyAddress")) : ""}
      </div>
      <div class="settingsColumn settingsVersionColumn">
        ${badgeRow("Web 版本", SETTINGS_STATE.webVersion)}
        ${badgeRow("核心版本", SETTINGS_STATE.coreVersion || SETTINGS_STATE.maaVersion)}
        ${badgeRow("资源版本", SETTINGS_STATE.resourceVersion)}
        ${SETTINGS_STATE.resourceTime ? `<p class="settingsLineText">资源时间：${escapeHtml(SETTINGS_STATE.resourceTime)}</p>` : ""}
        ${renderVersionReview()}
        <p class="settingsLineText updateStatusLine ${SETTINGS_STATE.updateStatusLevel || ""}" role="status">${escapeHtml(status)}</p>
        <div class="settingsInlinePair">
          <button class="settingsButtonSmall" type="button" data-settings-action="checkUpdate"${busy ? " disabled" : ""}>检查核心与资源</button>
          <button class="settingsButtonSmall" type="button" data-settings-action="coreUpdate"${busy ? " disabled" : ""}>核心更新</button>
        </div>
        <button class="settingsButtonSmall" type="button" data-settings-action="resourceUpdate"${busy ? " disabled" : ""}>资源更新</button>
        <button class="settingsButtonSmall" type="button" data-settings-action="coreRollback"${busy || !SETTINGS_STATE.rollbackAvailable ? " disabled" : ""}>回滚上一版核心</button>
      </div>
    </div>
  `);
}

async function loadVersionInfo() {
  if (typeof api !== "function") return;
  const request = ++versionRequest;
  const client = updateClientType();
  try {
    const data = await api(`/api/version?client_type=${encodeURIComponent(client)}`);
    if (request !== versionRequest || client !== updateClientType() || !data) return;
    applyVersionInfo(data);
    const resource = data.update?.resource_action;
    if (!SETTINGS_STATE.updateBusy && resource?.job_id && resource.job_id !== lastResourceJobId) {
      void followResourceUpdate(resource);
    }
    renderSettingsView();
  } catch (e) {
    if (request !== versionRequest || client !== updateClientType()) return;
    // Do not keep a previous client's candidate or rollback pointer on screen.
    applyVersionInfo({});
    renderSettingsView();
  }
}

async function loadUpdateConfig() {
  if (typeof api !== "function") return;
  try {
    const data = await api("/api/update/config");
    applyUpdateConfig(data);
    renderSettingsView();
  } catch (e) { /* ignore */ }
}

async function saveUpdateConfig() {
  if (typeof api !== "function") return;
  try {
    const result = await api("/api/update/config", {
      method: "PUT",
      body: JSON.stringify(updateConfigPayload())
    });
    applyUpdateConfig(result);
    SETTINGS_STATE.updateStatus = "更新设置已保存";
    SETTINGS_STATE.updateStatusLevel = "ok";
  } catch (e) {
    SETTINGS_STATE.updateStatus = `更新设置保存失败：${e.message || "请求错误"}`;
    SETTINGS_STATE.updateStatusLevel = "err";
    showError(e);
  }
  // 只刷状态行：整页重渲染会销毁正在输入的 CDK / Proxy 输入框。
  refreshUpdateStatusLine();
}

function refreshUpdateStatusLine() {
  const line = document.querySelector(".updateStatusLine");
  const text = updateStatusText();
  if (!line) {
    if (typeof state !== "undefined" && state.currentView === "settings") renderSettingsView();
    return;
  }
  line.textContent = text;
  line.classList.toggle("ok", SETTINGS_STATE.updateStatusLevel === "ok");
  line.classList.toggle("err", SETTINGS_STATE.updateStatusLevel === "err");
}

async function checkUpdateNow() {
  if (typeof api !== "function" || SETTINGS_STATE.updateBusy) return;
  const request = ++versionRequest;
  const client = updateClientType();
  SETTINGS_STATE.updateBusy = "check";
  SETTINGS_STATE.updateStatus = "正在检查更新……";
  SETTINGS_STATE.updateStatusLevel = "";
  renderSettingsView();
  try {
    const result = await api("/api/update/check", {
      method: "POST",
      body: JSON.stringify({ client_type: client })
    });
    if (request === versionRequest && client === updateClientType()) applyUpdateResult("check", result);
    else SETTINGS_STATE.updateStatus = "";
    await loadVersionInfo();
  } catch (e) {
    SETTINGS_STATE.updateStatus = `检查失败：${e.message || "请求错误"}`;
    SETTINGS_STATE.updateStatusLevel = "err";
  } finally {
    SETTINGS_STATE.updateBusy = "";
    renderSettingsView();
  }
}

async function updateCoreNow(rollback = false) {
  if (typeof api !== "function" || SETTINGS_STATE.updateBusy) return;
  if (rollback && (!SETTINGS_STATE.rollbackAvailable || !window.confirm("将用上次本地备份替换当前核心和资源，需重启服务后生效。确认回滚？"))) return;
  ++versionRequest;
  const previousVersion = SETTINGS_STATE.coreVersion;
  SETTINGS_STATE.updateBusy = "core";
  SETTINGS_STATE.updateStatus = rollback ? "正在核验并回滚上一版核心……" : "正在启动核心更新……";
  SETTINGS_STATE.updateStatusLevel = "";
  renderSettingsView();
  try {
    const result = await api(rollback ? "/api/update/core/rollback" : "/api/update/core", {
      method: "POST",
      body: JSON.stringify(rollback ? { confirm: true } : { client_type: updateClientType() })
    });
    if (result?.accepted === false) throw new Error(result.message || "无法启动核心更新");
    applyUpdateResult("core", result);
    await waitForCoreUpdate(previousVersion);
  } catch (e) {
    SETTINGS_STATE.updateStatus = `更新失败：${e.message || "请求错误"}`;
    SETTINGS_STATE.updateStatusLevel = "err";
  }
  SETTINGS_STATE.updateBusy = "";
  renderSettingsView();
}

async function updateResourceNow() {
  return followResourceUpdate();
}

async function followResourceUpdate(action) {
  if (typeof api !== "function" || SETTINGS_STATE.updateBusy) return;
  ++versionRequest;
  const versionAlreadyLoaded = action?.state === "completed";
  SETTINGS_STATE.updateBusy = "resource";
  SETTINGS_STATE.updateStatus = "资源正在后台更新……";
  SETTINGS_STATE.updateStatusLevel = "";
  renderSettingsView();
  try {
    if (!action) {
      action = await api("/api/update/resource", {
        method: "POST",
        body: JSON.stringify({ client_type: updateClientType() })
      });
    }
    const jobId = action.job_id;
    while (action.state === "running") {
      await new Promise((resolve) => setTimeout(resolve, RESOURCE_UPDATE_POLL_INTERVAL_MS));
      const result = await api("/api/update/state");
      action = result?.resource_action;
      if (!jobId || action?.job_id !== jobId) {
        throw new Error("资源更新任务已变化，请刷新确认结果");
      }
    }
    if (jobId) lastResourceJobId = jobId;
    if (action.state !== "completed" || !action.ok) {
      throw new Error(action.message || "资源更新未完成");
    }
    SETTINGS_STATE.updateStatus = action.message || "资源已更新";
    SETTINGS_STATE.updateStatusLevel = "ok";
    if (!versionAlreadyLoaded) await loadVersionInfo();
    if (typeof loadOptions === "function") await loadOptions();
    if (typeof renderAll === "function") renderAll();
  } catch (e) {
    SETTINGS_STATE.updateStatus = e.message || "无法获取资源更新结果，请刷新确认";
    SETTINGS_STATE.updateStatusLevel = "err";
  } finally {
    SETTINGS_STATE.updateBusy = "";
    renderSettingsView();
  }
}

async function waitForCoreUpdate(previousVersion) {
  for (let attempt = 0; attempt < CORE_UPDATE_POLL_LIMIT; attempt += 1) {
    await new Promise((resolve) => setTimeout(resolve, CORE_UPDATE_POLL_INTERVAL_MS));
    let data;
    const request = ++versionRequest;
    const client = updateClientType();
    try {
      data = await api(`/api/version?client_type=${encodeURIComponent(client)}`);
    } catch (e) {
      if (request !== versionRequest || client !== updateClientType()) continue;
      SETTINGS_STATE.updateStatus = "暂时无法读取版本，等待服务响应……";
      refreshUpdateStatusLine();
      continue;
    }
    if (request !== versionRequest || client !== updateClientType() || !data) continue;
    applyVersionInfo(data);
    const action = data.update?.core_action;
    if (action?.state === "failed") {
      throw new Error(action.message || "核心更新失败");
    }
    if (action?.state === "completed") {
      SETTINGS_STATE.updateStatus = action.restart_required ? coreActionText(action) : action.message || "核心更新完成";
      SETTINGS_STATE.updateStatusLevel = "ok";
      return;
    }
    // 轮询仍兼容短标签；没有可靠的更新前版本时，只报告重启后读到的版本。
    const version = data.core_version;
    const shortTags = [previousVersion, version].every(value => typeof value === "string" && /^v\d{1,9}$/.test(value));
    if (!action && (shortTags || reviewVersion(version)) && previousVersion && version !== previousVersion) {
      const changed = shortTags || reviewVersion(previousVersion) && previousVersion.replace(/^v/, "") !== version.replace(/^v/, "");
      SETTINGS_STATE.updateStatus = changed ? `核心已更新到 ${version}` : `当前加载 ${version}，请核对操作结果`;
      SETTINGS_STATE.updateStatusLevel = changed ? "ok" : "";
      return;
    }
    SETTINGS_STATE.updateStatus = action?.state === "restarting"
      ? coreActionText(action)
      : "核心正在后台更新……";
    refreshUpdateStatusLine();
  }
  throw new Error("等待核心更新结果超时");
}

function applyVersionInfo(data) {
  if (!data || typeof data !== "object") return;
  SETTINGS_STATE.rollbackAvailable = data.update?.rollback?.rollback_available === true;
  // 每次响应是完整快照；维护期间可能只有操作状态，不沿用前一客户端的版本。
  const previous = SETTINGS_STATE.webVersion;
  SETTINGS_STATE.webVersion = reviewVersion(data.web_version) || "—";
  if (previous !== SETTINGS_STATE.webVersion && typeof clearWebReleases === "function") clearWebReleases();
  SETTINGS_STATE.coreVersion = reviewVersion(data.core_version ?? data.maa_version) || "—";
  SETTINGS_STATE.maaVersion = SETTINGS_STATE.coreVersion;
  SETTINGS_STATE.resourceVersion = typeof data.resource_version === "string" && data.resource_version ? data.resource_version : "—";
  SETTINGS_STATE.resourceTime = typeof data.resource_time === "string" ? data.resource_time : "";
  SETTINGS_STATE.updateState = data.update || null;
}

function applyUpdateConfig(data) {
  if (!data || typeof data !== "object") return;
  SETTINGS_STATE.startupUpdateCheck = Boolean(data.startup_update_check);
  SETTINGS_STATE.scheduledUpdateCheck = Boolean(data.scheduled_update_check);
  SETTINGS_STATE.autoDownloadUpdatePackage = data.auto_download_update_package !== false;
  SETTINGS_STATE.autoInstallUpdatePackage = Boolean(data.auto_install_update_package);
  SETTINGS_STATE.showUpdaterConsole = Boolean(data.show_updater_console);
  SETTINGS_STATE.updateChannel = data.update_channel || "stable";
  SETTINGS_STATE.updateSource = data.update_source === "MirrorChyan" ? "MirrorChyan" : "Github";
  SETTINGS_STATE.forceGithubGlobalSource = Boolean(data.force_github_global_source);
  SETTINGS_STATE.forceGithub = SETTINGS_STATE.forceGithubGlobalSource;
  SETTINGS_STATE.mirrorChyanCdk = data.mirror_chyan_cdk || "";
  SETTINGS_STATE.proxyType = data.proxy_type || "";
  SETTINGS_STATE.proxyAddress = data.proxy || "";
  persistSettingsState();
}

function updateConfigPayload() {
  return {
    startup_update_check: Boolean(SETTINGS_STATE.startupUpdateCheck),
    scheduled_update_check: Boolean(SETTINGS_STATE.scheduledUpdateCheck),
    auto_download_update_package: Boolean(SETTINGS_STATE.autoDownloadUpdatePackage),
    auto_install_update_package: Boolean(SETTINGS_STATE.autoInstallUpdatePackage),
    show_updater_console: Boolean(SETTINGS_STATE.showUpdaterConsole),
    update_channel: SETTINGS_STATE.updateChannel || "stable",
    update_source: SETTINGS_STATE.updateSource === "MirrorChyan" ? "MirrorChyan" : "Github",
    force_github_global_source: Boolean(SETTINGS_STATE.forceGithubGlobalSource || SETTINGS_STATE.forceGithub),
    mirror_chyan_cdk: SETTINGS_STATE.mirrorChyanCdk || "",
    proxy_type: SETTINGS_STATE.proxyType || "",
    proxy: SETTINGS_STATE.proxyAddress || ""
  };
}

function applyUpdateResult(kind, result) {
  if (kind === "check") {
    if (!result?.checking) {
      SETTINGS_STATE.updateState = {
        ...SETTINGS_STATE.updateState, core: result?.core, resource: result?.resource, checked_at: result?.checked_at
      };
    }
    SETTINGS_STATE.updateStatus = result?.checking ? "检查或维护正在进行，请稍候。" : "";
    return;
  }
  if (result && typeof result === "object") {
    SETTINGS_STATE.updateStatus = result.message || "更新请求已完成";
  }
}

function updateCheckSummary(result) {
  const resource = result?.resource;
  if (!resource) return "";
  if (resource.has_update === true) return `上次检查发现新资源：${resource.release_note || resource.latest || "版本未知"}`;
  return resource.has_update === false && resource.current && /^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d+$/.test(resource.latest)
    ? "上次检查未发现资源更新" : "资源版本信息不足";
}

function updateStatusText() {
  if (SETTINGS_STATE.updateStatus) return SETTINGS_STATE.updateStatus;
  return updateCheckSummary(SETTINGS_STATE.updateState);
}

function updateClientType() {
  return typeof canonicalClientType === "function" ? canonicalClientType(SETTINGS_STATE.clientType) : SETTINGS_STATE.clientType;
}
