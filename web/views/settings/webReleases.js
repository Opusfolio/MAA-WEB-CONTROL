// 不写入 SETTINGS_STATE、核心设置或浏览器存储。手动查询结果本身没有安装权限。
const webReleases = {channel:"stable", snapshot:null, request:null, error:""};
const webUpdate = {local:null, draft:null, request:null, notice:"", poll:null, polls:0, checkDenied:false};
// 下载在主机后台执行（总预算 1200 秒）。另给交接及重启留出时间，不延长提交请求或手动查版的等待时间。
const WEB_POLL_INTERVAL = 3000;
const WEB_POLL_LIMIT = (1200 + 120) * 1000 / WEB_POLL_INTERVAL;
const WEB_PHASES = {
  idle:"", downloading:"正在下载并校验安装包", restarting:"正在重启，重连后核对结果",
  updated:"Web 已更新", rolled_back:"Web 已回滚，请核对当前版本", failed:"Web 更新失败"
};
const WEB_INSTANCES = {production:"正式实例", test:"测试实例", standalone:"独立实例"};
const WEB_OPTIONS = {
  startup:"启动时检查更新", scheduled:"定时检查更新", auto_install:"自动安装 Web"
};
const WEB_TIPS = {
  startup:"Web 服务启动时检查新版本。",
  scheduled:"每天北京时间 04:00、22:00 检查 Web 更新。",
  auto_install:"仅托管实例可用。需在主机上通过 approval.json 按版本和 SHA256 单次预授权。"
};

function webOrder(label) {
  if (typeof label !== "string" || label.length > 96) return null;
  const m = /^(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})(?:-(beta|rc)\.(0|[1-9]\d{0,5}))?([.-]dev\d{1,9}\+g[a-f0-9]{7,64}(\.dirty)?)?$/.exec(label);
  if (!m || (m[6] && m[6][0] !== (m[4] ? "." : "-"))) return null;
  if (m[7]) return {build:"dirty"};
  if (m[6] && !m[4] && label.startsWith("0.0.0-")) return null;
  const rank = m[4] === "beta" ? 1 : m[4] === "rc" ? 2 : m[6] ? 0 : 3;
  return {build:m[6] ? "development" : "release", key:[+m[1], +m[2], +m[3], rank, Number(m[5] || 0), m[6] ? 0 : 1]};
}

function webCompare(a, b) {
  if (!a || !b) return "unknown";
  for (let i = 0; i < a.length; i++) {
    if (a[i] !== b[i]) return a[i] > b[i] ? "newer" : "older";
  }
  return "same";
}

function webUtc(value) {
  if (typeof value !== "string" || !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|\+00:00)$/.test(value)) return false;
  const time = Date.parse(value);
  return Number.isFinite(time) && new Date(time).toISOString().slice(0, 19) === value.slice(0, 19);
}

function reviewedWebReleases(data, current) {
  const local = webOrder(current);
  if (!data || !reviewVersion(current) || data.current !== current || data.build !== (local?.build ?? "unknown") ||
      !webUtc(data.checked_at)) return null;
  const result = {current, build:data.build, checked:data.checked_at};
  if (data.fallback !== undefined) {
    if (!["GHProxy", "CNB"].includes(data.fallback)) return null;
    result.fallback = data.fallback;
  }
  for (const channel of ["stable", "preview"]) {
    const item = data[channel];
    if (item === null) { result[channel] = null; continue; }
    if (typeof item?.tag !== "string" || !item.tag.startsWith("v")) return null;
    const {tag, published_at:published, notes, truncated, comparison} = item;
    const release = webOrder(tag.slice(1));
    if (release?.build !== "release" || (channel === "stable" && release.key[3] !== 3) ||
        webCompare(release.key, local?.key) !== comparison) return null;
    if (result.fallback) {
      if (Object.keys(item).some(key => !["tag", "comparison"].includes(key))) return null;
      result[channel] = {tag, comparison, key:release.key};
      continue;
    }
    if (!webUtc(published) ||
        Date.parse(published) > Date.parse(result.checked) || typeof notes !== "string" || notes.length > 8192 ||
        [...notes].length > 4096 || /[\p{Cf}\p{Cs}\x00-\x08\x0b-\x1f\x7f-\x9f]/u.test(notes) || typeof truncated !== "boolean") return null;
    result[channel] = {tag, published, notes, truncated, comparison, key:release.key};
    if (item.asset != null) {
      const {id, size, sha256} = item.asset;
      if (!Number.isSafeInteger(id) || id <= 0 || !Number.isSafeInteger(size) || size <= 0 || size > 24 * 1024 * 1024 ||
          typeof sha256 !== "string" || !/^[0-9a-f]{64}$/.test(sha256)) return null;
      result[channel].asset = {id, size, sha256};
    }
  }
  const {stable, preview} = result;
  if (result.fallback && !preview) return null;
  if (stable && (!preview || webCompare(preview.key, stable.key) === "older")) return null;
  if (preview?.key[3] === 3 && JSON.stringify(stable) !== JSON.stringify(preview)) return null;
  return result;
}

function webReleaseResult() {
  const {channel, request, error, snapshot} = webReleases;
  if (request) return "正在查询本项目的公开发行列表…";
  if (error) return `<p class="webReleaseWarning">${escapeHtml(error)}</p>`;
  if (!snapshot) return webUpdate.local?.checked_reason || webUpdate.local?.invalidSnapshot
    ? "暂无可核对的检查结果。" : "尚未检查。切换渠道不联网。";
  if (snapshot.current !== SETTINGS_STATE.webVersion) return "当前 Web 版本已变化，请重新检查。";
  const build = {release:"发行版本号", development:"开发版，仅比较版本号", dirty:"有未提交改动，无法判断升级关系", unknown:"版本来源不明，无法判断升级关系"};
  const time = value => value.slice(0, 19).replace("T", " ") + " UTC";
  const title = `<p>最近成功检查 ${time(snapshot.checked)} · ${build[snapshot.build]}</p>`;
  const item = snapshot[channel];
  if (snapshot.fallback) {
    const source = snapshot.fallback === "CNB" ? "CNB 标签" : "GH-Proxy 发行列表";
    const hint = item ? `当前 ${snapshot.current} · ${source} ${item.tag}` : "备用来源未找到稳定版";
    return title + `<p><strong>${hint}</strong></p>
      <p class="webReleaseWarning">GitHub 拒绝请求或已限流。备用版本可能滞后，仅供参考。请在 GitHub 恢复后重新检查，再安装更新。</p>`;
  }
  if (!item) return title + (channel === "stable" ? "未找到公开稳定版，可切换到含预发布的范围。" : "未找到可比较的公开发行版。");
  const comparison = {newer:"有更高版本可供核对", older:"公开版本号低于当前版本，不建议降级", same:"版本号一致，未核对文件内容", unknown:"仅列出公开版本，不判断是否更新"};
  const url = `https://github.com/Opusfolio/MAA-WEB-CONTROL/releases/tag/${item.tag}`;
  const asset = item.asset ? `<details><summary>安装包 ${(item.asset.size / 1048576).toFixed(2)} MiB · SHA256</summary>
    <p>${item.asset.size} 字节</p><code>${item.asset.sha256}</code></details>`
    : "<p>未提供可校验的 Web 安装包。</p>";
  const install = item.asset && item.comparison === "newer";
  return title + `<p><strong>${snapshot.current} → ${item.tag} · ${comparison[item.comparison]}</strong></p>
    <p>发布于 ${time(item.published)} · ${item.key[3] === 3 ? "稳定版" : "预发布版"}</p>
    <details><summary>查看此版本的更新说明${item.truncated ? "（已截断）" : ""}</summary>
      <pre tabindex="0">${escapeHtml(item.notes || "该版本未提供说明。")}</pre>
    </details>
    ${asset}
    <a href="${url}" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">打开 GitHub 发行页（外部）</a>
    ${install ? "<p>安装前请备份数据，避开定时任务，再点上方「Web 更新」。</p>" : ""}`;
}

function reviewedWebPreflight(data) {
  if (data === undefined) return null; // 旧服务仍以 can_install 为准。
  const invalid = {allowed:false, invalid:true};
  if (typeof data?.allowed !== "boolean" || !Array.isArray(data.checks) || data.checks.length > 20 ||
      !Number.isInteger(data.budget_minutes) || data.budget_minutes < 1 || data.budget_minutes > 1440) return invalid;
  const {next_dispatch, budget_minutes} = data;
  if (next_dispatch !== null && (typeof next_dispatch !== "string" || !/^\d{4}-\d\d-\d\d \d\d:\d\d$/.test(next_dispatch) ||
      !webUtc(next_dispatch.replace(" ", "T") + ":00Z"))) return invalid;
  const checks = [];
  for (const row of data.checks) {
    if (![true,false,null].includes(row?.ok) || !updateMessage(row.label) || row.label.length > 40 ||
        typeof row.message !== "string" || (row.message && !updateMessage(row.message))) return invalid;
    checks.push({label:row.label, ok:row.ok, message:row.message});
  }
  return {checks, next_dispatch, budget_minutes, allowed:data.allowed && !next_dispatch && !checks.some(row => row.ok === false)};
}

function webPreflightText(preflight) {
  if (!preflight) return "";
  if (preflight.invalid) return '<p class="webReleaseWarning">无法核对安装条件，请刷新本地状态。</p>';
  const {checks, next_dispatch, budget_minutes, allowed} = preflight;
  const blockers = checks.filter(row => row.ok === false).map(row => row.label);
  const summary = allowed ? "通过" : `未通过${blockers.length ? " · " + blockers.join("、") : ""}`;
  const rows = checks.map(({label, ok, message}) => `<li${ok === false ? ' class="webReleaseWarning"' : ""}>
    <strong>${escapeHtml(label)}</strong> · ${ok === true ? "通过" : ok === false ? "受限" : "不适用"}　${escapeHtml(message)}</li>`);
  return `<details class="webPreflight"><summary>安装预检：${escapeHtml(summary)}（${budget_minutes} 分钟窗口）</summary>
    <ul>${rows.join("")}</ul></details>${next_dispatch ? `<p class="webReleaseWarning">窗口内下次派发：${next_dispatch}（主机时间），请避开此时段。</p>` : ""}`;
}

function reviewedWebUpdateState(data) {
  const config = data?.config;
  if (!config || !reviewVersion(data.current) || typeof data.revision !== "string" || !/^[0-9a-f]{32}$/.test(data.revision) ||
      typeof data.instance !== "string" || !Object.hasOwn(WEB_INSTANCES, data.instance) ||
      typeof data.phase !== "string" || !Object.hasOwn(WEB_PHASES, data.phase) ||
      !["stable", "preview"].includes(config.channel) || (config.source !== undefined && config.source !== "github") ||
      Object.keys(WEB_OPTIONS).some(key => typeof config[key] !== "boolean") ||
      ["managed", "allow_preview", "can_configure", "can_install", "checking"].some(key => typeof data[key] !== "boolean") ||
      ["reason", "message", "checked_reason"].some(key => typeof data[key] !== "string" || data[key].length > 1024)) return null;
  const snapshot = reviewedWebReleases(data.snapshot, data.current);
  const {startup, scheduled, channel, auto_install} = config;
  const {current, revision, instance, phase, managed, allow_preview, can_configure, can_install, checking, reason, message, checked_reason} = data;
  return {current, revision, instance, phase, managed, allow_preview, can_configure, can_install, checking, reason, message, checked_reason,
    can_check:data.can_check === undefined || data.can_check === true, preflight:reviewedWebPreflight(data.preflight),
    config:{startup, scheduled, channel, auto_install}, progress:data.progress, fallbacks:data.fallbacks,
    automatic_source:data.automatic_source === true,
    snapshot, invalidSnapshot:data.snapshot !== null && !snapshot};
}

function webUpdateVisible() {
  return state.currentView === "settings" && SETTINGS_STATE.expanded?.update && !state.eventsDisconnected &&
    document.querySelector("#view-settings.active #settingsFold-update:not([hidden]) [data-web-result]") &&
    !document.querySelector("#accessDialog[open]");
}

function webRequestBusy() {
  return Boolean(state.eventsDisconnected || webReleases.request || webUpdate.request);
}

function webMaintenance() {
  return webUpdate.local?.checking || ["downloading", "restarting"].includes(webUpdate.local?.phase);
}

function webStateBusy() {
  return webRequestBusy() || webMaintenance() || Boolean(webUpdate.local && webUpdate.local.current !== SETTINGS_STATE.webVersion);
}

function webCheckBlocked() {
  return webStateBusy() || webUpdate.local?.can_check === false || webUpdate.checkDenied;
}

function sameWebConfig(a, b) {
  return a.channel === b.channel &&
    Object.keys(WEB_OPTIONS).every(key => a[key] === b[key]);
}

function webConfigDirty() {
  const {draft, local} = webUpdate;
  return draft && !sameWebConfig(draft, local.config);
}

function webConfigProblem() {
  const {draft, local} = webUpdate;
  if (draft.channel === "preview" && !local.allow_preview) return "本机不允许保存预发布渠道，可临时查看。";
  if (draft.auto_install && !local.managed) return "非托管实例不能启用自动安装。";
  if (draft.auto_install && !draft.startup && !draft.scheduled) return "自动安装需开启启动检查或定时检查。";
  return "";
}

function webCanEdit() {
  return webUpdate.local?.can_configure && !webStateBusy() && !webReleases.error && !SETTINGS_STATE.updateBusy &&
    !(typeof isSettingsEditingLocked === "function" && isSettingsEditingLocked());
}

function webOptionDisabled(key) {
  return !webCanEdit() || (key === "auto_install" && !webUpdate.local.managed && !webUpdate.draft.auto_install);
}

function webCanSave() {
  return webCanEdit() && webConfigDirty() && !webConfigProblem();
}

function webSourceHint() {
  if (webUpdate.local && !webUpdate.local.managed) return "仅托管实例支持在线安装。";
  return "自动选源 · CNB → GH-Proxy → GitHub";
}

function webDownloadPlan() {
  return "优先从 CNB 下载，失败时依次尝试 GH-Proxy、GitHub。";
}

function webReviewOpen() {
  const local = webUpdate.local;
  return Boolean(webReleases.request || webReleases.error || webReleases.snapshot?.fallback || webUpdate.notice || local?.phase === "failed" ||
    local?.phase === "rolled_back" || webReleases.snapshot?.[webReleases.channel]?.comparison === "newer");
}

function webAvailability() {
  const {snapshot, channel, error, request} = webReleases;
  const local = webUpdate.local;
  if (request || webMaintenance()) return "";
  if (error || webUpdate.notice && !local) return "请查看 Web 更新详情";
  if (snapshot?.fallback && snapshot.current === SETTINGS_STATE.webVersion) {
    const tag = snapshot[channel]?.tag;
    return tag ? `Web 备用检查 · ${tag}（仅供参考）` : "备用来源未找到稳定版";
  }
  if (!local || local.current !== SETTINGS_STATE.webVersion) return "请刷新本地状态";
  const item = snapshot?.[channel];
  if (!item || snapshot.current !== local.current) return "请先检查 Web 版本";
  if (item.comparison === "same") return "Web 已是最新版";
  if (item.comparison === "unknown") return "无法比较 Web 版本，请查看详情";
  if (item.comparison !== "newer") return "未发现更高的 Web 版本";
  if (webCanInstall()) return local.phase === "failed" ? "可重试 Web 更新" : `Web 可更新至 ${item.tag}`;
  return `Web ${item.tag} 暂不可安装，请查看详情`;
}

function webCanInstall() {
  const {local} = webUpdate;
  const {snapshot, channel} = webReleases;
  const item = snapshot?.[channel];
  return webCanEdit() && local.managed && local.can_install && local.preflight?.allowed !== false && !webConfigDirty() && !webConfigProblem() &&
    local.snapshot === snapshot && !snapshot?.fallback && local.config.channel === channel && item?.comparison === "newer" && Boolean(item.asset) &&
    (item.key[3] === 3 || local.allow_preview);
}

function webUpdateOptions() {
  const {draft, local} = webUpdate;
  if (!local) return "";
  return Object.entries(WEB_OPTIONS).map(([key, label]) => `<span class="settingsCheckLine">
    <label class="settingsCheck">
      <input type="checkbox" data-web-option="${key}"${draft[key] ? " checked" : ""}${webOptionDisabled(key) ? " disabled" : ""}>
      <span>${label}</span>
    </label>${settingsTip(WEB_TIPS[key])}</span>`).join("");
}

function webUpdateStatus() {
  const {local, request, notice} = webUpdate;
  if (state.eventsDisconnected) return "连接已断开。重连后仅读取本地状态，不会重发安装或保存请求。";
  const progress = {state:"正在读取本地状态…", config:"正在保存 Web 设置…", install:"正在提交安装请求，请勿重复操作…"};
  const lines = [notice, progress[request?.kind]];
  let guidance = "";
  let instance = "";
  if (local) {
    const source = {startup:"启动检查", scheduled:"定时检查", manual:"手动检查"};
    const origin = Object.hasOwn(source, local.checked_reason) ? source[local.checked_reason] : "";
    instance = `<p>${WEB_INSTANCES[local.instance]} · ${local.managed ? "托管" : "未托管"}${origin ? " · " + origin : ""}</p>`;
    if (!local.can_check) lines.push("主机不允许手动检查 Web 版本。");
    if (!local.can_configure) lines.push(`${local.can_check ? "可手动检查版本" : "仅可查看"}，不能保存设置或安装。`);
    if (webReleases.error) lines.push("请刷新本地状态后再保存或安装。");
    else {
      lines.push(WEB_PHASES[local.phase], local.message, local.reason,
        local.checking ? "主机正在检查 Web 版本" : origin ? "" : local.checked_reason);
      if (local.phase === "downloading") lines.push("下载最多等待 20 分钟，请勿重复提交。");
      if (local.phase === "failed" && local.managed) lines.push("请核对版本后手动重试。");
    }
    if (local.current !== SETTINGS_STATE.webVersion) lines.push(`主机当前版本为 ${local.current}，请刷新页面后再操作。`);
    if (local.invalidSnapshot) lines.push("上次检查结果与当前版本或来源不符，请重新检查。");
    if (local.can_configure && webConfigProblem()) lines.push(webConfigProblem());
    else if (local.can_configure && webConfigDirty()) lines.push("Web 设置未保存，保存后才能安装。");
    else if (!local.can_install && !local.reason && !local.preflight && local.snapshot?.[webReleases.channel]?.asset) lines.push("当前不满足安装条件。");
    if (!local.managed || !local.can_configure) {
      guidance = `<p>${!local.managed ? "未托管实例不能在线安装，需手动维护。" : "也可由管理员手动维护。"}请先备份数据、停服，核对发行包与 SHA256 后按部署说明升级。
        <a href="https://github.com/Opusfolio/MAA-WEB-CONTROL/releases" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">项目发行页（外部）</a></p>`;
    }
  }
  const message = escapeHtml(lines.filter(Boolean).join(" · "));
  const status = local?.phase === "failed" ? `<span class="err">${message}</span>` : message;
  return instance + status + (webReleases.error ? "" : webPreflightText(local?.preflight)) + guidance;
}

function syncWebUpdateButtons() {
  const setDisabled = (selector, disabled) => {
    const element = document.querySelector(selector);
    if (element) element.disabled = disabled;
  };
  const availability = document.querySelector("[data-web-availability]");
  if (availability) availability.textContent = webAvailability();
  setDisabled("[data-web-check]", webCheckBlocked());
  setDisabled('[data-web-action="refresh"]', webRequestBusy());
  setDisabled('[data-web-action="save"]', !webCanSave());
  setDisabled('[data-web-action="install"]', !webCanInstall());
  for (const key of Object.keys(WEB_OPTIONS)) {
    setDisabled(`[data-web-option="${key}"]`, webOptionDisabled(key));
  }
}

function refreshWebReleaseResult({options = false, result = true} = {}) {
  const channel = document.querySelector("[data-web-channel]");
  if (channel) channel.value = webReleases.channel;
  if (typeof refreshUpdateProgress === "function") refreshUpdateProgress("web");
  const details = document.querySelector(".webVersionReview");
  if (details && webReviewOpen()) details.open = true;
  const hint = document.querySelector("[data-web-source-hint]");
  if (hint) hint.textContent = webSourceHint();
  const controls = document.querySelector("[data-web-options]");
  if (options && controls) controls.innerHTML = webUpdateOptions();
  const status = document.querySelector("[data-web-status]");
  if (status) status.innerHTML = webUpdateStatus();
  const output = document.querySelector("[data-web-result]");
  if (result && output) output.innerHTML = webReleaseResult();
  syncWebUpdateButtons();
}

function selectWebChannel(value) {
  if (value !== "stable" && value !== "preview") return;
  webReleases.channel = value;
  if (webUpdate.draft) {
    webUpdate.draft.channel = value;
    webUpdate.notice = "";
  }
  refreshWebReleaseResult();
}

function editWebUpdateOption(target) {
  const key = target.dataset.webOption;
  if (!Object.hasOwn(WEB_OPTIONS, key) || !target.isConnected || target.disabled || webOptionDisabled(key) || !webUpdateVisible()) return;
  if (key === "auto_install" && !webUpdate.local.managed && target.checked) return;
  webUpdate.draft[key] = target.checked;
  webUpdate.notice = "";
  refreshWebReleaseResult({result:false});
}

function clearWebReleases(error = "") {
  if (!error && typeof clearUpdateHistory === "function") clearUpdateHistory();
  const pending = [webReleases.request, webUpdate.request];
  clearTimeout(webUpdate.poll);
  if (webUpdate.local) webReleases.channel = "stable";
  Object.assign(webUpdate, {local:null, draft:null, notice:"", request:null, poll:null, polls:0,
    checkDenied:Boolean(error && webUpdate.checkDenied)});
  Object.assign(webReleases, {snapshot:null, request:null, error});
  for (const request of pending) {
    if (!request) continue;
    clearTimeout(request.timer);
    request.controller.abort();
  }
  refreshWebReleaseResult({options:true});
}

// 仅打开更新设置或重连时自动读取一次本地状态。普通重绘、展开说明和切换渠道都不发请求。
function ensureWebUpdateState() {
  if (!webUpdate.local && !webUpdate.notice && !webReleases.error) return requestWebUpdate("state");
}

function runWebUpdateAction(button) {
  const {local, draft} = webUpdate;
  const ready = () => button.isConnected && !button.disabled && !webRequestBusy() && webUpdateVisible() && local === webUpdate.local;
  if (!ready()) return;
  switch (button.dataset.webAction) {
    case "refresh":
      if (webConfigDirty() && !window.confirm("放弃未保存的 Web 设置，重新读取本地状态？")) return;
      if (ready()) return requestWebUpdate("state");
      break;
    case "save": {
      if (!webCanSave()) return;
      const config = {...draft};
      const times = [config.startup && "服务启动时", config.scheduled && "每天北京时间 04:00、22:00"].filter(Boolean);
      const check = times.length ? `${times.join("及")}由主机访问 api.github.com 检查本项目的公开发行版，限流时依次查询 GH-Proxy 和 CNB，可使用 Web 专用代理。` : "不自动检查。";
      const install = config.auto_install ? "仅对主机已按版本和 SHA256 预授权的更新自动下载、校验、备份、安装并重启服务。" : "不自动安装。";
      if (!window.confirm(`保存${WEB_INSTANCES[local.instance]}的 Web 设置？\n渠道：${config.channel === "stable" ? "稳定版" : "稳定版及 Beta / RC"}\n${check}\n${webDownloadPlan()}\n${install}`)) return;
      if (!ready() || !webCanSave() || !sameWebConfig(config, draft)) return;
      return requestWebUpdate("config", {revision:local.revision, config, confirm:"web-settings"});
    }
    case "install": {
      if (!webCanInstall()) return;
      const item = local.snapshot[local.config.channel];
      const {tag, asset:{sha256, size}} = item;
      if (!window.confirm(`确认更新${WEB_INSTANCES[local.instance]}的 Web 控制台？\n${local.current} → ${tag}（${size} 字节）\nSHA256: ${sha256}\n\n${webDownloadPlan()}校验后备份、安装并重启 Web 服务。连接会暂时中断，请勿重复提交。`)) return;
      if (!ready() || !webCanInstall()) return;
      return requestWebUpdate("install", {revision:local.revision, tag, sha256, confirm:"install-web"});
    }
  }
}

function webUpdateFailure(kind, status) {
  if (status === 403) return "无权使用 Web 自更新。可尝试手动检查公开发行版。";
  if (status === 404 || status === 405) return "当前服务不支持 Web 自更新，仍可手动检查版本。";
  if (status === 409 || status === 412) return "设置、版本或维护状态已变化，未自动重发。请刷新本地状态后重新核对。";
  if (kind !== "state") return "操作结果未确认，未自动重发。请刷新本地状态核对结果，勿重复提交。";
  return "无法读取完整的 Web 更新状态。请稍后刷新本地状态。";
}

async function requestWebUpdate(kind, payload, manual = null) {
  if (webRequestBusy() || !webUpdateVisible()) return;
  const previous = webUpdate.local;
  if (kind !== "state" && (!previous || payload?.revision !== previous.revision ||
      !(kind === "config" ? webCanSave() : kind === "install" && webCanInstall()))) return;
  const request = {kind, controller:new AbortController()};
  clearTimeout(webUpdate.poll);
  Object.assign(webUpdate, {request, notice:"", poll:null});
  request.timer = setTimeout(() => {
    if (webUpdate.request === request) clearWebReleases(webUpdateFailure(kind));
  }, 18000);
  refreshWebReleaseResult({result:false});
  try {
    const data = await api(`/api/update/web/${kind}`, {
      method:kind === "state" ? "GET" : kind === "config" ? "PUT" : "POST",
      cache:"no-store", redirect:"error", signal:request.controller.signal,
      ...(payload ? {body:JSON.stringify(payload)} : {})
    });
    if (webUpdate.request !== request) return;
    if (!webUpdateVisible()) return clearWebReleases();
    if (data?.can_check !== undefined && data.can_check !== true) webUpdate.checkDenied = true;
    const local = reviewedWebUpdateState(data);
    if (!local || (payload && local.instance !== previous.instance) ||
        (kind === "config" && !sameWebConfig(local.config, payload.config))) {
      throw new Error("Invalid Web update state");
    }
    // 仅手动检查后的只读同步保留同一实例、同一配置上的草稿。绝不把旧草稿套用到别的配置。
    const keep = manual && previous.instance === local.instance && sameWebConfig(local.config, previous.config);
    if (!keep) webUpdate.draft = {...local.config};
    webUpdate.local = local;
    webUpdate.checkDenied = !local.can_check;
    if (kind === "config") webUpdate.notice = "Web 设置已保存";
    // 旧端可能没有缓存这次检查，仍可阅读说明，但不能用手动结果取得安装权限。
    const snapshot = manual && (!local.snapshot || Date.parse(manual.checked) > Date.parse(local.snapshot.checked)) ? manual : local.snapshot;
    Object.assign(webReleases, {channel:webUpdate.draft.channel, snapshot, error:""});
  } catch (error) {
    if (webUpdate.request !== request) return;
    Object.assign(webUpdate, {local:null, draft:null, notice:webUpdateFailure(kind, error?.status)});
    Object.assign(webReleases, {snapshot:manual, error:""});
  } finally {
    clearTimeout(request.timer);
    if (webUpdate.request === request) {
      webUpdate.request = null;
      // 维护期间只轮询本地 GET；断线、离开、失败、达到上限均停止，写入永不重放。
      if (!webMaintenance()) webUpdate.polls = 0;
      else if (++webUpdate.polls <= (webUpdate.local.checking ? 120 : WEB_POLL_LIMIT)) {
        const timer = setTimeout(() => {
          if (webUpdate.poll === timer) return requestWebUpdate("state");
        }, WEB_POLL_INTERVAL);
        webUpdate.poll = timer;
      } else {
        webUpdate.notice = "等待超时，请稍后刷新本地状态。";
        webUpdate.local.progress = null;
      }
      refreshWebReleaseResult({options:true});
    }
  }
}

async function checkWebReleases(button) {
  const current = SETTINGS_STATE.webVersion;
  const local = webUpdate.local;
  const ready = () => !webCheckBlocked() && !button.disabled && button.isConnected && state.currentView === "settings" &&
    SETTINGS_STATE.expanded?.update !== false && current === SETTINGS_STATE.webVersion && local === webUpdate.local &&
    !document.querySelector("#accessDialog[open]");
  if (state.eventsDisconnected) return clearWebReleases();
  if (!ready()) return;
  if (!reviewVersion(current)) return clearWebReleases("当前 Web 版本未载入，未发起检查。请刷新后重试。");
  if (!window.confirm("允许控制台主机访问 api.github.com，读取 Opusfolio/MAA-WEB-CONTROL 的公开发行列表？\n若请求被拒绝或限流，将依次查询 GH-Proxy 发行列表和 CNB 标签。\n可使用 Web 专用代理，不使用核心更新代理或凭据，不上传配置，不下载或安装。")) return;
  if (!ready()) return;
  const request = {controller:new AbortController()};
  Object.assign(webReleases, {request, error:"", snapshot:null});
  request.timer = setTimeout(() => {
    if (webReleases.request === request) clearWebReleases("检查超时，未判断更新。请稍后手动重试。");
  }, 18000);
  refreshWebReleaseResult();
  try {
    const data = await api("/api/update/web/check", {method:"POST", cache:"no-store", redirect:"error",
      signal:request.controller.signal, body:JSON.stringify({confirm:"github-releases"})});
    if (webReleases.request !== request) return;
    webReleases.snapshot = current === SETTINGS_STATE.webVersion ? reviewedWebReleases(data, current) : null;
    if (!webReleases.snapshot) webReleases.error = "Web 版本、渠道或来源不符，无法判断更新。请刷新后重试。";
  } catch (error) {
    if (webReleases.request !== request) return;
    webReleases.error = ({401:"请先完成访问验证，再手动检查。", 403:"主机不允许手动检查，请联系管理员。",
      429:"正在检查或检查过于频繁，请间隔 15 秒。", 502:"未取得完整的公开发行列表，请核对主机网络和 Web 专用代理。",
      503:"GitHub 拒绝请求或已限流，请稍后再试。",
      504:"检查 Web 版本超时，请稍后重试。"})[error?.status] || "未取得完整的公开发行列表，无法判断更新。";
  } finally {
    clearTimeout(request.timer);
    if (webReleases.request === request) {
      webReleases.request = null;
      refreshWebReleaseResult();
      if (webReleases.snapshot && webUpdate.local) await requestWebUpdate("state", null, webReleases.snapshot);
    }
  }
}
