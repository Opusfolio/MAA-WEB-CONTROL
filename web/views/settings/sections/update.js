const CORE_UPDATE_POLL_INTERVAL_MS = 2000;
const CORE_UPDATE_POLL_LIMIT = 690;
const RESOURCE_UPDATE_POLL_INTERVAL_MS = 3000;
const RESOURCE_UPDATE_POLL_LIMIT = 480;
// Source-level reference for this Web branch, not a minimum or release feed.
const CORE_REFERENCE = "6.24.0";
// Keep this threshold aligned with supports_core_624 even as the baseline advances.
const CORE_FEATURE_MINIMUM = "6.24.0";
let lastResourceJobId = "";
let versionRequest = 0;
let showCoreCheck = false;

const UPDATE_STAGES = {
  connect:"连接更新源", fetch:"拉取镜像", package:"生成安装包", metadata:"同步资源信息", tasks:"同步任务",
  check:"检查", download:"下载", verify:"校验", extract:"解压", backup:"备份", install:"安装",
  reload:"重载资源", rollback:"回滚", restart:"重启", handoff:"交接", health:"健康检查"
};
const UPDATE_REASONS = {
  busy:"任务或维护占用中", stopping:"服务正在停止", policy:"受策略限制", unavailable:"不可用",
  no_update:"未发现更新", no_package:"没有可用的安装包", requires_cdk:"需配置 Mirror酱 CDK",
  timeout:"请求超时", network:"网络连接异常", http:"更新源请求失败", rate_limited:"请求受限，请稍后重试",
  invalid_response:"响应无效", invalid_package:"安装包不符合要求", permission:"权限不足", storage:"存储异常",
  reload_failed:"资源文件已安装，但核心重载失败，请重启服务并核对资源版本",
  approval:"缺少安装授权", conflict:"当前状态冲突", cancelled:"已取消", interrupted:"操作中断", unknown:"原因未知"
};

function updateCode(labels, key) {
  return typeof key === "string" && Object.hasOwn(labels, key) ? labels[key] : "";
}

function updateDiagnostic(item, message = "") {
  const {stage, reason, http_status, attempts} = item;
  return [updateCode(UPDATE_STAGES, stage), message || (item.ok === false && reason === "no_update") ? "" : updateCode(UPDATE_REASONS, reason),
    Number.isInteger(http_status) && http_status >= 100 && http_status <= 599 ? `HTTP ${http_status}` : "",
    Number.isInteger(attempts) && attempts > 0 && attempts <= 99 ? `尝试 ${attempts} 次` : ""
  ].filter(part => part && !message.includes(part)).join(" · ");
}

const UPDATE_SOURCES = {MaaApi:"Maa API", MaaApi2:"MAA 备用接口", GithubManifest:"GitHub 官方清单", GithubContents:"GitHub 备用接口", CNB:"CNB", Github:"GitHub", GHProxy:"GH-Proxy", MirrorChyan:"Mirror酱", cli:"maa-cli"};

function updateSourceName(source) {
  return updateCode(UPDATE_SOURCES, source) || "来源未知";
}

// 新服务只返回安全文案。旧端可能带下载地址、凭据、本机路径或原始异常，不能把它们当操作提示。
function updateMessage(value) {
  if (typeof value !== "string" || value.length > 300 || /[\\/@=<>\p{C}]|(?:token|password|secret|authorization|bearer)\b/iu.test(value)) return "";
  if (/HTTPError/i.test(value)) return "更新源请求失败，请检查网络、代理和更新源后重试";
  return value.trim();
}

function updateFailureText(item, fallback) {
  const message = updateMessage(item.message);
  const hint = /已是最新|未发现更新|没有更新版本/.test(message) ? "" : message;
  return [hint || fallback, updateDiagnostic(item, hint)].filter(Boolean).join(" · ");
}

function updateRequestError(error) {
  if (error instanceof UpdateActionError) return error.message;
  const status = error?.status;
  if (status === 401 || status === 403) return "无权操作，请核对访问权限";
  if (status === 409) return "维护状态已变化，请刷新确认";
  return Number.isInteger(status) && status >= 400 && status <= 599
    ? `请求失败（HTTP ${status}），请刷新确认` : "请求结果未确认，请检查连接并刷新";
}

class UpdateActionError extends Error {}

function resourceStamp(value) {
  if (typeof value !== "string" || !/^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d(?:\.\d{1,6})?$/.test(value)) return "";
  const iso = value.slice(0, 19).replace(" ", "T");
  const time = Date.parse(iso + "Z");
  return Number.isFinite(time) && new Date(time).toISOString().slice(0, 19) === iso ? value : "";
}

function updateCheckFailed(item) {
  if (!item) return false;
  return item.ok !== undefined ? item.ok !== true : Number.isInteger(item.http_status) && item.http_status >= 400;
}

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
  const source = updateSourceName(core.source);
  if (updateCheckFailed(core)) return `检查失败（${source}）· ${updateFailureText(core, "无法判断，请稍后重试")}`;
  if (!current || !latest || typeof core.has_update !== "boolean") return `版本信息不足，无法判断（${source}）`;
  if (!loaded || current.replace(/^v/, "") !== loaded.replace(/^v/, "")) return `基于 ${current}，请重新检查（${source}）`;
  if (core.has_update && current.replace(/^v/, "") === latest.replace(/^v/, "")) return "检查结果冲突，请重新检查";
  if (core.has_update && core.package_available === false) return `${latest} 暂无适合本机的 Linux 安装包（${source}）`;
  const status = core.has_update ? "候选" : "未发现更新，源版本";
  return `${status} ${latest}（${source}）${core.requires_cdk ? " · 需配置 CDK" : ""}`;
}

function resourceCandidateText(resource) {
  if (!resource) return "尚无记录，可手动检查更新";
  const source = updateSourceName(resource.source);
  if (updateCheckFailed(resource)) return `检查失败（${source}）· ${updateFailureText(resource, "无法判断，请稍后重试")}`;
  const current = resourceStamp(resource.current), latest = resourceStamp(resource.latest);
  const loaded = resourceStamp(SETTINGS_STATE.resourceTime);
  if (!current || !latest || typeof resource.has_update !== "boolean") return `版本信息不足，无法判断（${source}）`;
  if (loaded && loaded !== current) return `基于 ${current}，请重新检查（${source}）`;
  // 本地版本是主机时间，上游版本是 UTC，不能按字符串比较先后。
  if (resource.source === "CNB") return `CNB 备用版本 ${latest} UTC · 镜像可能延迟`;
  const result = resource.has_update ? "新资源" : "未发现资源更新，源版本";
  return `${result} ${latest} UTC（${source}）${resource.requires_cdk ? " · 需配置 CDK" : ""}`;
}

function coreActionText(action) {
  if (!action) return "";
  const name = action.rollback === true ? "回滚" : "更新";
  const target = reviewVersion(action.version);
  const prefix = target ? `${name}目标 ${target}` : name;
  if (action.state === "failed" || action.ok === false) return `${prefix}失败 · ${updateFailureText(action, "请核对本机状态")}`;
  if (action.updater_started === true) return `${prefix} · 核心更新器已启动，请停服，确认安装完成后再启动 Web`;
  if (action.restart_required === true || action.state === "restarting") {
    const scheduled = action.restart_scheduled === true || action.state === "restarting";
    return `${prefix} · ${scheduled ? "等待服务重启" : "需手动重启服务"}，重启后核对加载版本`;
  }
  if (action.state === "running") return `${prefix} · 进行中`;
  if (action.reason === "no_update") return "未发现更新，未安装新版本";
  if (action.downloaded === true || action.package) return `${prefix} · 已下载，未确认安装版本`;
  return `${prefix} · 未确认安装版本`;
}

// Only compare the last reported version. A download, pending restart or
// resource installation is not proof that a running core can use a feature.
function coreFeatureReview(loaded, update) {
  const action = update?.core_action, resource = update?.resource_action;
  if (action?.restart_required || ["running","restarting"].includes(action?.state)) return "核心切换中，重启后请重新核对";
  if (resource?.reason === "reload_failed") return "资源重载失败，重启服务后请重新核对";
  if (resource?.state === "running") return "资源正在更新，请在完成后核对";
  const features = "资源关自动选关、一图流辅助编队和红票商店";
  const requirement = `${features}需 v${CORE_FEATURE_MINIMUM} 或以上`;
  if (!loaded) return `${requirement}，当前核心版本未知`;
  const tag = loaded.replace(/^v/, "").split("+")[0];
  const parts = tag.split("-")[0].split(".").map(Number);
  const minimum = CORE_FEATURE_MINIMUM.split(".").map(Number);
  const diff = parts.findIndex((part,i) => part !== minimum[i]);
  if (diff < 0 ? tag.includes("-") : parts[diff] < minimum[diff]) {
    return `${requirement}。旧版可继续使用原有功能`;
  }
  return `${features}已达到版本要求，仍需核对区服、导航和商店资源`;
}

function resourceMetadataDetails(action) {
  return [["stage_activity", "活动关卡表"], ["incremental_tasks", "任务增量"]].map(([key, label]) => {
    const result = action?.[key];
    if (typeof result?.ok !== "boolean") return "";
    const origin = updateCode(UPDATE_SOURCES, result.source);
    const text = result.ok ? "同步成功" + (origin ? " · " + origin : "") : "同步失败，请核对缓存";
    return `<dt>${label}</dt><dd${result.ok ? "" : ' class="err"'} data-version-review="${key}">${text}</dd>`;
  }).join("");
}

function renderVersionReview() {
  const update = SETTINGS_STATE.updateState;
  const loaded = reviewVersion(SETTINGS_STATE.coreVersion);
  const action = coreActionText(update?.core_action);
  const resource = update?.resource_action;
  const resourceFailed = resource?.state === "failed" || resource?.ok === false;
  const pointer = update?.rollback?.rollback_available;
  const report = loaded ? `${loaded} · 核心上次报告${pointer == null ? "（可能为缓存）" : ""}` : "未知，未获取可靠版本";
  const match = !loaded ? "无法比较" : loaded.replace(/^v/, "").split("+")[0] === CORE_REFERENCE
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
      <dt>新功能</dt><dd data-version-review="features">${escapeHtml(coreFeatureReview(loaded,update))}</dd>
      <dt>核心检查</dt><dd${updateCheckFailed(update?.core) ? ' class="err"' : ""} data-version-review="candidate">${escapeHtml(coreCandidateText(update?.core, loaded) + (update?.core ? checked : ""))}</dd>
      <dt>资源检查</dt><dd${updateCheckFailed(update?.resource) ? ' class="err"' : ""} data-version-review="resource">${escapeHtml(resourceCandidateText(update?.resource) + (update?.resource ? checked : ""))}</dd>
      ${action ? `<dt>核心操作</dt><dd${update?.core_action?.state === "failed" ? ' class="err"' : ""} data-version-review="action">${escapeHtml(action)}</dd>` : ""}
      ${resourceFailed ? `<dt>资源操作</dt><dd class="err" data-version-review="resource-action">失败 · ${escapeHtml(updateFailureText(resource, "请核对本机状态"))}</dd>` : ""}
      ${resourceMetadataDetails(resource)}
      <dt>本地回滚</dt><dd data-version-review="rollback">${rollback}</dd>
    </dl>
    <p>未独立核验磁盘版本。候选不代表已安装或已验证兼容，切换渠道或来源后请重新检查。</p>
    <p>资源可单独更新。核心安装可能重启服务并带回包内的旧资源，建议先更新核心，重启后再检查资源。回滚会一并恢复核心和资源。请先备份并避开定时任务。</p>
  </section>`;
}

// The release ZIP and its Git mirror are exported from the same commit.
const WEB_BUILD_EPOCH = "$Format:%ct$";
function webBuildTime() {
  if (!/^\d{9,11}$/.test(WEB_BUILD_EPOCH)) return "—";
  return new Date(Number(WEB_BUILD_EPOCH) * 1000).toLocaleString("sv-SE", {timeZone:"Asia/Shanghai"}).replaceAll("-", "/");
}

function updateBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  return bytes < 1048576 ? `${(bytes / 1024).toFixed(1)} KiB` : `${(bytes / 1048576).toFixed(2)} MiB`;
}

function updateFallbackNote(kind, name, rows) {
  if (!Array.isArray(rows)) return "";
  const issues = [];
  for (const row of rows.slice(0, 2)) {
    const source = row?.source;
    const tree = kind === "resource" && source === "GithubTree";
    if (!tree && source !== "CNB" && source !== "GHProxy") continue;
    const status = row.http_status;
    const reason = updateCode(UPDATE_REASONS, row.reason) || "不可用";
    const detail = Number.isInteger(status) && status >= 100 && status <= 599 ? `HTTP ${status}` : reason;
    issues.push(tree ? `GitHub 资源校验信息获取失败（${detail}），跳过镜像` : `${updateSourceName(source)}（${detail}）`);
  }
  return issues.length ? `<div class="updateMeter"><small>${name}换源原因 · ${issues.join("、")}</small></div>` : "";
}

function updateProgressContent(kind) {
  const name = {web:"Web", core:"核心", resource:"资源"}[kind];
  let progress, fallback, routes;
  if (kind === "web") {
    if (typeof webUpdate === "undefined") return "";
    const local = webUpdate.local;
    routes = local?.fallbacks;
    if (webReleases.request || local?.checking) fallback = "检查";
    else if (webUpdate.request?.kind === "install") fallback = "提交安装请求";
    else if (["downloading", "restarting"].includes(local?.phase)) {
      progress = local.progress;
      fallback = local.phase === "restarting" ? "重启" : "准备下载";
    }
  } else {
    const busy = SETTINGS_STATE.updateBusy;
    const action = SETTINGS_STATE.updateState?.[kind + "_action"];
    routes = action?.fallbacks;
    if (busy === "check") fallback = "检查";
    if (busy === kind) {
      if (action?.state === "running") progress = action.progress;
      fallback = action?.state === "restarting" ? "重启" : "等待状态";
    }
  }
  const note = updateFallbackNote(kind, (progress ? "" : "上次") + (kind === "web" ? " Web " : name), routes);
  if (!fallback) return note;
  const {stage, source, downloaded, total, speed, elapsed, attempt} = progress || {};
  const count = n => Number.isSafeInteger(n) && n >= 0;
  const receiving = stage === "download" && count(downloaded);
  const percent = receiving && count(total) && total > 0 && downloaded <= total ? Math.floor(downloaded * 100 / total) : null;
  const phase = updateCode(UPDATE_STAGES, stage) || fallback;
  const origin = updateCode(UPDATE_SOURCES, source);
  const info = [origin];
  if (count(attempt) && attempt > 1) info.push(`第 ${attempt} 次`);
  if (receiving) {
    info.push(updateBytes(downloaded) + (percent === null ? "" : ` / ${updateBytes(total)}`));
    if (count(speed)) info.push(`${updateBytes(speed)}/s`);
  }
  if (count(elapsed)) info.push(`${Math.floor(elapsed / 60)}:${String(elapsed % 60).padStart(2, "0")}`);
  const label = `${name} · ${phase}`;
  return `<div class="updateMeter"><div>${label}<strong>${percent === null ? "" : percent + "%"}</strong></div>
    <progress aria-label="${label}" max="100"${percent === null ? "" : ` value="${percent}"`}></progress>
    <small>${info.filter(Boolean).join(" · ")}</small></div>${note}`;
}

function updateMeter(kind) {
  return `<div data-update-progress="${kind}">${updateProgressContent(kind)}</div>`;
}

function refreshUpdateProgress(kind) {
  const node = document.querySelector(`[data-update-progress="${kind}"]`);
  if (node) node.innerHTML = updateProgressContent(kind);
}

function githubAccessText(status) {
  switch (status) {
    case "configured": return "主机已配置 GitHub 凭据，尚未验证。";
    case "accepted": return "上次 GitHub 请求已使用主机凭据。";
    case "unavailable": return "主机 GitHub 凭据文件不可用，使用匿名请求。";
    case "rejected": return "GitHub 拒绝了主机凭据，已改用匿名请求。请在主机更换令牌。";
    case "limited": return "GitHub 限制了带凭据的请求，请稍后再试或核对访问权限。";
    default: return "";
  }
}

function renderUpdateSection() {
  const isGithub = SETTINGS_STATE.updateSource === "Github";
  const githubAccess = isGithub && githubAccessText(SETTINGS_STATE.updateState?.github_access);
  const isMirror = SETTINGS_STATE.updateSource === "MirrorChyan";
  const busy = Boolean(SETTINGS_STATE.updateBusy);
  const status = updateStatusText();
  const web = typeof webReleaseResult === "function";
  return `<div class="settingsReplica settingsUpdates">
    <section class="settingsSplit settingsUpdateGrid" aria-label="Web、MaaCore 与资源更新">
      <div class="settingsColumn updateChoices">
        <h3 class="settingsUpdateTitle">MaaCore 与资源</h3>
        ${checkLine("启动时检查更新", true, "", "startupUpdateCheck")}
        ${checkLine("定时检查更新", false, "鹰角历 0:00 / 18:00 检查更新。", "scheduledUpdateCheck")}
        ${checkLine("自动下载更新包", true, "", "autoDownloadUpdatePackage")}
        ${checkLine("自动安装更新包", false, "", "autoInstallUpdatePackage")}
        ${isGithub ? checkLine("强制使用 GitHub", false, "核心和资源都跳过加速镜像，直接从 GitHub 下载。", "forceGithubGlobalSource") : ""}
        ${fieldRow("更新渠道", selectBox([
          { label: "稳定版", value: "stable" },
          { label: "公测版", value: "beta" },
          { label: "内测版", value: "alpha" }
        ], SETTINGS_STATE.updateChannel, "updateChannel", "settingsControlL"))}
        ${fieldRow("更新源", selectBox([
          { label: "自动加速（GitHub）", value: "Github" },
          { label: "Mirror酱", value: "MirrorChyan" }
        ], SETTINGS_STATE.updateSource, "updateSource", "settingsControlL"))}
        ${isGithub ? `<p class="webSourceHint">${SETTINGS_STATE.forceGithubGlobalSource ? "核心与资源直接从 GitHub 下载" :
          "稳定版核心和资源优先用 CNB，其次用 GH-Proxy，最后回退 GitHub。"}</p>` : ""}
        ${githubAccess ? `<p class="webSourceHint" data-core-github-access>${githubAccess}</p>` : ""}
        ${isMirror ? fieldRow("Mirror酱 CDK", textBox(SETTINGS_STATE.mirrorChyanCdk, "settingsControlL", "mirrorChyanCdk", ' type="password" autocomplete="off"'), "CDK 保存在服务端，不写入浏览器本地存储。") : ""}
        <h3 class="settingsUpdateTitle">Web 更新设置</h3>
        <div data-web-options>${web ? webUpdateOptions() : ""}</div>
        ${fieldRow("Web 渠道", selectBox([
          {label:"稳定版", value:"stable"}, {label:"稳定版及 Beta / RC", value:"preview"}
        ], web && webReleases.channel === "preview" ? 1 : 0, "", "settingsControlL", " data-web-channel"))}
        <p class="webSourceHint" data-web-source-hint>${web ? webSourceHint() : ""}</p>
        <button class="settingsButtonSmall" type="button" data-web-action="save"${!web || !webCanSave() ? " disabled" : ""}>保存 Web 设置</button>
      </div>
      <div class="settingsColumn settingsVersionColumn">
        ${fieldRow("Proxy 类型", selectBox([
          { label: SETTINGS_STATE.updateState?.host_proxy ? "使用主机代理" : "不使用", value: "" },
          { label: "HTTP Proxy", value: "http" },
          { label: "SOCKS5 Proxy", value: "socks5" }
        ], SETTINGS_STATE.proxyType, "proxyType"))}
        ${SETTINGS_STATE.proxyType ? fieldRow("Proxy 地址", textBox(SETTINGS_STATE.proxyAddress, "settingsControlL", "proxyAddress", ' autocomplete="off" spellcheck="false"'), "代理地址只保存在服务端，不用于 Web 版本检查。") : ""}
        ${badgeRow("Web 版本", reviewVersion(SETTINGS_STATE.webVersion) || "—")}
        ${badgeRow("核心版本", SETTINGS_STATE.coreVersion || SETTINGS_STATE.maaVersion || "—")}
        ${badgeRow("资源版本", SETTINGS_STATE.resourceVersion || "—")}
        <div title="Web 发行提交时间（北京时间）">${badgeRow("构建日期", webBuildTime())}</div>
        <div title="资源时间（主机）">${badgeRow("资源日期", SETTINGS_STATE.resourceTime?.replaceAll("-", "/") || "—")}</div>
        <div class="settingsInlinePair">
          <button class="settingsButtonSmall" type="button" data-web-check${!web || webCheckBlocked() ? " disabled" : ""}>检查 Web 版本</button>
          <button class="settingsButtonSmall" type="button" data-settings-action="checkUpdate"${busy ? " disabled" : ""}>检查核心与资源</button>
          <button class="settingsButtonSmall" type="button" data-update-history="read">更新日志</button>
        </div>
        <div class="updateActions" role="group" aria-label="安装更新">
          <button class="settingsButtonSmall" type="button" data-web-action="install"${web && webCanInstall() ? "" : " disabled"}>Web 更新</button>
          <button class="settingsButtonSmall" type="button" data-settings-action="coreUpdate"${busy ? " disabled" : ""}>核心更新</button>
          <button class="settingsButtonSmall" type="button" data-settings-action="resourceUpdate"${busy ? " disabled" : ""}>资源更新</button>
        </div>
        <p class="settingsLineText" role="status" data-web-availability>${web ? webAvailability() : ""}</p>
        ${updateMeter("web")}
        ${updateMeter("core")}
        ${updateMeter("resource")}
        <p class="settingsLineText updateStatusLine ${SETTINGS_STATE.updateStatusLevel || ""}" role="status">${escapeHtml(status)}</p>
        <details class="versionReview webVersionReview"${web && webReviewOpen() ? " open" : ""}>
          <summary>Web 更新详情</summary>
          <button class="settingsButtonSmall" type="button" data-web-action="refresh"${!web || webRequestBusy() ? " disabled" : ""}>刷新本地状态</button>
          <div data-web-status role="status">${web ? webUpdateStatus() : ""}</div>
          <div data-web-result role="status">${web ? webReleaseResult() : "请刷新页面后重试。"}</div>
        </details>
        <details class="coreVersionReview"${showCoreCheck || SETTINGS_STATE.updateStatusLevel === "err" ? " open" : ""}>
          <summary>核心与资源详情</summary>
          ${renderVersionReview()}
          <button class="settingsButtonSmall" type="button" data-settings-action="coreRollback"${busy || !SETTINGS_STATE.rollbackAvailable ? " disabled" : ""}>回滚上一版核心</button>
        </details>
      </div>
    </section>
    ${typeof renderUpdateHistory === "function" ? `<section class="webReleaseReview updateHistory" aria-label="更新历史" data-update-history-panel>${renderUpdateHistory()}</section>` : ""}
  </div>`;
}

async function loadVersionInfo(manual = null) {
  if (typeof api !== "function") return;
  const request = ++versionRequest;
  const client = updateClientType();
  try {
    const data = await api(`/api/version?client_type=${encodeURIComponent(client)}`, {cache:"no-store", redirect:"error"});
    if (request !== versionRequest || client !== updateClientType()) return;
    if (!data || typeof data !== "object") throw new Error();
    applyVersionInfo(data);
    // 本地版本读取不是新检查，不可把手动检查的局部失败替换成旧快照。
    if (manual && !(Date.parse(data.update?.checked_at) > Date.parse(manual.checked_at))) applyUpdateResult("check", manual);
    const resource = data.update?.resource_action;
    const core = data.update?.core_action;
    if (!SETTINGS_STATE.updateBusy && ["running", "restarting"].includes(core?.state)) {
      void updateCoreNow(false, true);
    } else if (!SETTINGS_STATE.updateBusy && resource?.job_id && resource.job_id !== lastResourceJobId) {
      void followResourceUpdate(resource);
    }
    renderSettingsView();
  } catch (e) {
    if (request !== versionRequest || client !== updateClientType()) return;
    // Do not keep a previous client's candidate or rollback pointer on screen.
    applyVersionInfo({});
    if (manual) applyUpdateResult("check", manual);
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
      method: "PUT", redirect:"error",
      body: JSON.stringify(updateConfigPayload())
    });
    applyUpdateConfig(result);
    SETTINGS_STATE.updateStatus = "更新设置已保存";
    SETTINGS_STATE.updateStatusLevel = "ok";
  } catch (e) {
    SETTINGS_STATE.updateStatus = `更新设置保存失败：${updateRequestError(e)}`;
    SETTINGS_STATE.updateStatusLevel = "err";
  }
  // 只刷状态行：整页重渲染会销毁正在输入的 CDK / Proxy 输入框。
  refreshUpdateStatusLine();
}

function refreshUpdateStatusLine() {
  if (SETTINGS_STATE.updateBusy === "core") refreshUpdateProgress("core");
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
  showCoreCheck = true;
  SETTINGS_STATE.updateBusy = "check";
  SETTINGS_STATE.updateStatus = "正在检查更新……";
  SETTINGS_STATE.updateStatusLevel = "";
  renderSettingsView();
  try {
    const result = await api("/api/update/check", {
      method: "POST", redirect:"error", cache:"no-store",
      body: JSON.stringify({ client_type: client })
    });
    if (request !== versionRequest || client !== updateClientType()) {
      SETTINGS_STATE.updateStatus = "";
      return;
    }
    if (!result?.checking && !result?.core && !result?.resource) throw new UpdateActionError("未取得有效检查结果");
    applyUpdateResult("check", result);
    await loadVersionInfo(result);
  } catch (e) {
    if (request !== versionRequest || client !== updateClientType()) {
      SETTINGS_STATE.updateStatus = "";
      return;
    }
    applyUpdateResult("check", {});
    SETTINGS_STATE.updateStatus = `检查失败：${updateRequestError(e)}`;
    SETTINGS_STATE.updateStatusLevel = "err";
  } finally {
    SETTINGS_STATE.updateBusy = "";
    renderSettingsView();
  }
}

async function updateCoreNow(rollback = false, resume = false) {
  if (typeof api !== "function" || SETTINGS_STATE.updateBusy) return;
  if (rollback && (!SETTINGS_STATE.rollbackAvailable || !window.confirm("将用上次本地备份替换当前核心和资源，需重启服务后生效。确认回滚？"))) return;
  const request = ++versionRequest;
  const client = updateClientType();
  const previousVersion = SETTINGS_STATE.coreVersion;
  showCoreCheck = false;
  SETTINGS_STATE.updateBusy = "core";
  SETTINGS_STATE.updateStatus = resume ? "核心正在后台更新……" : rollback ? "正在核验并回滚上一版核心……" : "正在启动核心更新……";
  SETTINGS_STATE.updateStatusLevel = "";
  renderSettingsView();
  try {
    if (!resume) {
      const result = await api(rollback ? "/api/update/core/rollback" : "/api/update/core", {
        method: "POST", redirect:"error",
        body: JSON.stringify(rollback ? { confirm: true } : { client_type: client })
      });
      if (request !== versionRequest || client !== updateClientType()) throw new UpdateActionError("状态已变化，请刷新确认操作结果");
      if (!result || result.accepted === false || result.ok === false || result.state === "failed") {
        throw new UpdateActionError(updateFailureText(result || {}, "无法启动核心更新"));
      }
      applyUpdateResult("core", result);
      SETTINGS_STATE.updateState = {...SETTINGS_STATE.updateState, core_action:result};
      refreshUpdateProgress("core");
    }
    await waitForCoreUpdate(previousVersion);
  } catch (e) {
    SETTINGS_STATE.updateStatus = `${rollback ? "回滚" : "核心更新"}失败：${updateRequestError(e)}`;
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
  const request = ++versionRequest;
  const client = updateClientType();
  const verify = () => {
    if (request !== versionRequest || client !== updateClientType()) throw new UpdateActionError("资源状态已变化，请刷新确认结果");
  };
  const versionAlreadyLoaded = action?.state === "completed";
  showCoreCheck = false;
  SETTINGS_STATE.updateBusy = "resource";
  SETTINGS_STATE.updateStatus = "";
  SETTINGS_STATE.updateStatusLevel = "";
  renderSettingsView();
  try {
    if (!action) {
      action = await api("/api/update/resource", {
        method: "POST", redirect:"error",
        body: JSON.stringify({ client_type: client })
      });
    }
    verify();
    const jobId = action?.job_id;
    for (let poll = 0; action?.state === "running"; poll++) {
      SETTINGS_STATE.updateState = {...SETTINGS_STATE.updateState, resource_action:action};
      refreshUpdateProgress("resource");
      if (!jobId || poll >= RESOURCE_UPDATE_POLL_LIMIT) throw new UpdateActionError("无法确认资源更新进度，请稍后刷新");
      await new Promise((resolve) => setTimeout(resolve, RESOURCE_UPDATE_POLL_INTERVAL_MS));
      verify();
      const result = await api("/api/update/state", {cache:"no-store", redirect:"error"});
      verify();
      action = result?.resource_action;
      if (action?.job_id !== jobId) throw new UpdateActionError("资源更新任务已变化，请刷新确认结果");
    }
    if (jobId) lastResourceJobId = jobId;
    if (action) SETTINGS_STATE.updateState = {...SETTINGS_STATE.updateState, resource_action:action};
    if (action?.state !== "completed" || action.ok !== true) {
      throw new UpdateActionError(updateFailureText(action || {}, "资源更新未完成"));
    }
    SETTINGS_STATE.updateStatus = updateMessage(action.message) || "资源已更新";
    SETTINGS_STATE.updateStatusLevel = SETTINGS_STATE.updateStatus.includes("同步失败") ? "err" : "ok";
    if (!versionAlreadyLoaded) await loadVersionInfo();
    if (typeof loadOptions === "function") await loadOptions();
    if (typeof renderAll === "function") renderAll();
  } catch (e) {
    SETTINGS_STATE.updateStatus = updateRequestError(e);
    SETTINGS_STATE.updateStatusLevel = "err";
  } finally {
    SETTINGS_STATE.updateBusy = "";
    renderSettingsView();
  }
}

async function waitForCoreUpdate(previousVersion) {
  const request = ++versionRequest;
  const client = updateClientType();
  const verify = () => {
    if (request !== versionRequest || client !== updateClientType()) throw new UpdateActionError("核心状态已变化，请刷新确认结果");
  };
  for (let attempt = 0; attempt < CORE_UPDATE_POLL_LIMIT; attempt += 1) {
    await new Promise((resolve) => setTimeout(resolve, CORE_UPDATE_POLL_INTERVAL_MS));
    let data;
    verify();
    try {
      data = await api(`/api/version?client_type=${encodeURIComponent(client)}`, {cache:"no-store", redirect:"error"});
    } catch (e) {
      verify();
      if (e?.status === 401 || e?.status === 403) throw e;
      SETTINGS_STATE.updateStatus = "暂时无法读取版本，等待服务响应……";
      refreshUpdateStatusLine();
      continue;
    }
    verify();
    if (!data) continue;
    applyVersionInfo(data);
    const action = data.update?.core_action;
    if (action?.state === "failed" || action?.ok === false) {
      throw new UpdateActionError(updateFailureText(action, "核心更新失败"));
    }
    if (action?.state === "completed") {
      SETTINGS_STATE.updateStatus = action.restart_required ? coreActionText(action) : updateMessage(action.message) || coreActionText(action);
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
  throw new UpdateActionError("等待核心更新结果超时，请刷新确认");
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
        ...SETTINGS_STATE.updateState, core: result?.core, resource: result?.resource, checked_at: result?.checked_at,
        github_access: result?.github_access
      };
    }
    SETTINGS_STATE.updateStatus = result?.checking ? "检查或维护正在进行，请稍候。" : "";
    return;
  }
  if (result && typeof result === "object") {
    SETTINGS_STATE.updateStatus = updateMessage(result.message) || "已提交更新请求";
  }
}

function updateCheckSummary(result) {
  const failed = [updateCheckFailed(result?.core) && "核心", updateCheckFailed(result?.resource) && "资源"].filter(Boolean);
  return failed.length ? `${failed.join("、")}检查失败，请核对上方原因后重试。` : "";
}

function updateStatusText() {
  if (SETTINGS_STATE.updateStatus || SETTINGS_STATE.updateBusy) return SETTINGS_STATE.updateStatus;
  return updateCheckSummary(SETTINGS_STATE.updateState);
}

function updateClientType() {
  return typeof canonicalClientType === "function" ? canonicalClientType(SETTINGS_STATE.clientType) : SETTINGS_STATE.clientType;
}
