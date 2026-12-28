// Deliberately outside SETTINGS_STATE: checking and switching Web channels
// never saves updater settings, credentials, release notes or a candidate.
const webReleases = {channel:"stable", snapshot:null, request:null, error:""};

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
  for (const channel of ["stable", "preview"]) {
    const item = data[channel];
    if (item === null) { result[channel] = null; continue; }
    if (typeof item?.tag !== "string" || !item.tag.startsWith("v")) return null;
    const {tag, published_at:published, notes, truncated, comparison} = item;
    const release = webOrder(tag.slice(1));
    if (release?.build !== "release" || (channel === "stable" && release.key[3] !== 3) ||
        webCompare(release.key, local?.key) !== comparison || !webUtc(published) ||
        Date.parse(published) > Date.parse(result.checked) || typeof notes !== "string" || notes.length > 8192 ||
        [...notes].length > 4096 || /[\p{Cf}\p{Cs}\x00-\x08\x0b-\x1f\x7f-\x9f]/u.test(notes) || typeof truncated !== "boolean") return null;
    result[channel] = {tag, published, notes, truncated, comparison, key:release.key};
  }
  const {stable, preview} = result;
  if (stable && (!preview || webCompare(preview.key, stable.key) === "older")) return null;
  if (preview?.key[3] === 3 && JSON.stringify(stable) !== JSON.stringify(preview)) return null;
  return result;
}

function webReleaseResult() {
  const {channel, request, error, snapshot} = webReleases;
  if (request) return "正在查询本项目的公开发行列表…";
  if (error) return `<p class="webReleaseWarning">${escapeHtml(error)}</p>`;
  if (!snapshot) return "尚未检查。切换范围不联网。";
  if (snapshot.current !== SETTINGS_STATE.webVersion) return "当前 Web 版本已变化，请重新检查。";
  const build = {release:"发行版本号", development:"开发版，仅比较版本号", dirty:"有未提交改动，无法判断升级关系", unknown:"版本来源不明，无法判断升级关系"};
  const time = value => value.slice(0, 19).replace("T", " ") + " UTC";
  const title = `<p>检查时间 ${time(snapshot.checked)} · ${build[snapshot.build]}</p>`;
  const item = snapshot[channel];
  if (!item) return title + (channel === "stable" ? "未找到公开稳定版，可切换到含预发布的范围。" : "未找到可比较的公开发行版。");
  const comparison = {newer:"有更高版本可供核对", older:"公开版本号低于当前版本，不建议降级", same:"版本号一致，未核对文件内容", unknown:"仅列出公开版本，不判断是否更新"};
  const url = `https://github.com/Opusfolio/MAA-WEB-CONTROL/releases/tag/${item.tag}`;
  return title + `<p><strong>${item.tag} · ${comparison[item.comparison]}</strong></p>
    <p>发布于 ${time(item.published)} · ${item.key[3] === 3 ? "稳定版" : "预发布版"}</p>
    <details><summary>查看此版本的更新说明${item.truncated ? "（已截断）" : ""}</summary>
      <pre tabindex="0">${escapeHtml(item.notes || "该版本未提供说明。")}</pre>
    </details>
    <a href="${url}" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">打开 GitHub 发行页（外部）</a>
    <p>未下载或安装，也未验证兼容性。更换 Web 前请先停服、备份程序和数据。</p>`;
}

function refreshWebReleaseResult() {
  const button = document.querySelector("[data-web-check]");
  if (button) button.disabled = Boolean(webReleases.request);
  const output = document.querySelector("[data-web-result]");
  if (output) output.innerHTML = webReleaseResult();
}

function selectWebChannel(value) {
  if (value !== "stable" && value !== "preview") return;
  webReleases.channel = value;
  refreshWebReleaseResult();
}

function clearWebReleases(error = "") {
  const {request} = webReleases;
  Object.assign(webReleases, {snapshot:null, request:null, error});
  if (request) {
    clearTimeout(request.timer);
    request.controller.abort();
  }
  refreshWebReleaseResult();
}

async function checkWebReleases(button) {
  const current = SETTINGS_STATE.webVersion;
  if (webReleases.request || button.disabled || !button.isConnected || state.currentView !== "settings") return;
  if (state.eventsDisconnected) return clearWebReleases("控制台连接已断开，请重连后再检查。");
  if (!reviewVersion(current)) return clearWebReleases("当前 Web 版本未载入，未发起检查。请刷新后重试。");
  if (!window.confirm("允许控制台主机直接连接 api.github.com，读取 Opusfolio/MAA-WEB-CONTROL 的公开发行列表？\n不使用核心更新代理或凭据，不上传配置，不下载或安装。")) return;
  if (webReleases.request || !button.isConnected || current !== SETTINGS_STATE.webVersion) return;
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
    webReleases.error = ({429:"正在检查或检查过于频繁，请间隔 15 秒。", 503:"GitHub 拒绝请求或已限流，请稍后再试。",
      504:"检查 Web 版本超时，请稍后重试。"})[error?.status] || "未取得完整的公开发行列表，无法判断更新。";
  } finally {
    clearTimeout(request.timer);
    if (webReleases.request === request) {
      webReleases.request = null;
      refreshWebReleaseResult();
    }
  }
}
