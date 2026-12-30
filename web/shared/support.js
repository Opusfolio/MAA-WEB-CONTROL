// A diagnostic export is not a data backup. Never collect form fields, local logs or browser storage.
const supportGroups = {
  core: ["核心", "核对核心版本和资源是否匹配"], queue: ["队列", "先校验队列，再核对失败步骤"],
  connection: ["连接", "检查设备、ADB 配置与唤醒"], runner: ["运行", "核对当前状态与待复核提示，不要重复启动"],
  scheduler: ["定时", "检查派发记录、时间和快照来源"], ledger: ["记录", "检查存储空间、权限和账本状态"],
  notification: ["通知", "核对通知渠道与发送状态"], update: ["更新", "核对更新源、版本与代理"],
  remote: ["远控", "核对远控连接和最近汇报"], other: ["其他", "在本地查看近期告警"]
};
const supportLevels = {debug:"调试", info:"信息", warning:"警告", error:"错误", other:"其他"};
const supportFiles = {scheduler:"定时", execution_ledger:"执行账本", run_history:"逐轮战报", notifications:"通知", tools_state:"工具历史（可选）"};
let supportPanel = null;

function supportFields(obj, keys) {
  return obj && typeof obj === "object" && !Array.isArray(obj) && Object.keys(obj).length === keys.length && keys.every(k => Object.hasOwn(obj, k));
}
function supportCount(n) { return Number.isSafeInteger(n) && n >= 0; }
function supportSummary(result) {
  const p = result?.preview, groups = Object.keys(supportGroups), levels = Object.keys(supportLevels);
  const counts = (map, keys, total) => supportFields(map, keys) && keys.every(k => supportCount(map[k])) &&
    keys.reduce((sum,k) => sum + map[k], 0) === total;
  if (!supportFields(result, ["preview_id", "preview"]) || typeof result.preview_id !== "string" || !/^[0-9a-f]{32}$/.test(result.preview_id) ||
      !supportFields(p, ["schema", "web_version", "cards", "events", "levels", "categories", "errors", "advice"]) || p.schema !== 1 ||
      typeof p.web_version !== "string" || !/^[a-zA-Z0-9][a-zA-Z0-9.+_-]{0,63}$/.test(p.web_version) ||
      !supportCount(p.cards) || !supportCount(p.events) || p.events > 300 || !counts(p.levels,levels,p.events) ||
      !counts(p.categories,groups,p.events) || !counts(p.errors,groups,p.levels.error) || groups.some(k => p.errors[k] > p.categories[k]) ||
      !Array.isArray(p.advice) || p.advice.length > groups.length || new Set(p.advice).size !== p.advice.length ||
      !p.advice.every(code => groups.some(k => code === `check_${k}`))) throw new Error("invalid preview");
  const lines = groups.filter(k => p.categories[k]).map(k => `${supportGroups[k][0]} ${p.categories[k]}（错误 ${p.errors[k]}）`);
  const advice = p.advice.map(code => `<li>${supportGroups[code.slice(6)][1]}</li>`).join("");
  return `<p><strong>Web ${p.web_version} · ${p.cards} 张卡片 · ${p.events} 条事件</strong></p>
    <p>${levels.map(k => `${supportLevels[k]} ${p.levels[k]}`).join(" · ")}</p>
    <p>${lines.join(" · ") || "暂无事件"}</p>${advice ? `<ul>${advice}</ul>` : ""}`;
}

function supportScopeDescription(scope) {
  const keys = Object.keys(supportFiles);
  if (!supportFields(scope, ["files", "profiles", ...keys]) || !supportCount(scope.files) || !supportCount(scope.profiles) ||
      !keys.every(k => typeof scope[k] === "boolean") || scope.files !== scope.profiles + keys.filter(k => scope[k]).length) throw new Error("invalid scope");
  const names = keys.filter(k => scope[k]).map(k => supportFiles[k]);
  return `默认候选 ${scope.files - Number(scope.tools_state)} 个文件，其中配置 ${scope.profiles} 份。已发现的其他类型：${names.join("、") || "无"}。`;
}

function supportActive(panel) {
  return supportPanel === panel && $("supportDialog").open;
}
function clearSupportPreview() {
  $("supportDownload").disabled = true;
  $("supportSummary").replaceChildren();
  const box = $("supportJson");
  box.open = false;
  box.hidden = true;
  box.querySelector("pre").textContent = "";
}
async function loadSupport(panel) {
  const read = ++panel.read;
  panel.id = null;
  clearSupportPreview();
  $("supportStatus").textContent = "正在读取诊断摘要…";
  try {
    const result = await api("/api/logs/support", {cache:"no-store", signal:panel.abort.signal});
    if (!supportActive(panel) || read !== panel.read) return;
    $("supportSummary").innerHTML = supportSummary(result);
    $("supportJson").querySelector("pre").textContent = JSON.stringify(result.preview, null, 2);
    $("supportJson").hidden = false;
    panel.id = result.preview_id;
    $("supportDownload").disabled = false;
    $("supportStatus").textContent = "仅下载已预览的内容。预览最长保留 5 分钟，过期后请重新预览。";
  } catch {
    if (supportActive(panel) && read === panel.read) $("supportStatus").textContent = "无法取得有效摘要，请检查连接后重新预览。";
  }
}
async function readSupportScope(panel) {
  $("supportScopeRead").disabled = true;
  $("supportScope").textContent = "正在核对…";
  try {
    const data = await api("/api/backup/scope", {cache:"no-store", signal:panel.abort.signal});
    if (supportActive(panel)) $("supportScope").textContent = supportScopeDescription(data);
  } catch {
    if (supportActive(panel)) $("supportScope").textContent = "无法安全核对范围，请在停服后检查目录、权限和文件。";
  } finally {
    if (supportActive(panel)) $("supportScopeRead").disabled = false;
  }
}
function saveSupportBlob(blob, filename) {
  const url = URL.createObjectURL(blob), link = document.createElement("a");
  link.download = filename;
  link.href = url;
  try { link.click(); } finally { setTimeout(() => URL.revokeObjectURL(url), 1000); }
}
async function downloadSupport(panel, detailed) {
  if (!supportActive(panel) || panel.busy || (!detailed && !panel.id)) return;
  if (detailed) {
    if (!$("supportDetailed").open || !$("supportConsent").checked) return;
    $("supportConsent").checked = false;
    $("supportLogs").disabled = true;
    if (!window.confirm("将单独下载最新的详细网页日志，内容与摘要不同，仍可能含私人信息。确认仅在本地核查？")) return;
  }
  panel.busy = true;
  const status = $(detailed ? "supportLogStatus" : "supportStatus");
  status.textContent = "正在准备下载…";
  for (const key of ["supportDownload", "supportLogs", "supportRefresh", "supportConsent"]) $(key).disabled = true;
  const options = {signal:panel.abort.signal, cache:"no-store", redirect:"error", credentials:"same-origin"};
  if (!detailed) Object.assign(options, {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({preview_id:panel.id})});
  try {
    const res = await fetch(appUrl(detailed ? "/api/logs/archive" : "/api/logs/support"), options);
    if (!supportActive(panel)) return;
    if (res.status === 401 && typeof promptForAccess === "function") promptForAccess();
    if (!res.ok || res.headers.get("content-type")?.split(";",1)[0] !== "application/zip") throw new Error();
    const blob = await res.blob();
    if (!supportActive(panel)) return;
    if (!blob.size) throw new Error();
    saveSupportBlob(blob, detailed ? "maa-logs.zip" : "maa-support.zip");
    status.textContent = detailed ? "已请求下载详细日志，请勿直接分享。" : "已请求下载本次预览的摘要。";
  } catch {
    if (!supportActive(panel)) return;
    if (!detailed) panel.id = null;
    status.textContent = detailed ? "详细日志下载失败，未重试。" : "下载失败或预览已过期，请重新预览。";
  } finally {
    panel.busy = false;
    if (supportActive(panel)) {
      $("supportConsent").disabled = $("supportRefresh").disabled = false;
      $("supportLogs").disabled = !$("supportConsent").checked;
      $("supportDownload").disabled = !panel.id;
    }
  }
}
function openSupport(trigger) {
  const dialog = $("supportDialog");
  if (dialog.open || document.querySelector("dialog[open]")) return;
  supportPanel?.abort.abort();
  supportPanel = {trigger, read:0, abort:new AbortController(), busy:false, id:null};
  $("supportDetailed").open = $("supportBackup").open = false;
  $("supportConsent").checked = false;
  $("supportLogs").disabled = true;
  $("supportConsent").disabled = $("supportRefresh").disabled = $("supportScopeRead").disabled = false;
  $("supportScope").textContent = $("supportLogStatus").textContent = "";
  dialog.showModal();
  $("supportBody").scrollTop = 0;
  loadSupport(supportPanel);
}
function wireSupport() {
  const dialog = $("supportDialog");
  $("supportClose").addEventListener("click", () => dialog.close());
  $("supportRefresh").addEventListener("click", () => loadSupport(supportPanel));
  $("supportScopeRead").addEventListener("click", () => readSupportScope(supportPanel));
  $("supportDownload").addEventListener("click", () => downloadSupport(supportPanel, false));
  $("supportLogs").addEventListener("click", () => downloadSupport(supportPanel, true));
  $("supportConsent").addEventListener("change", () => { $("supportLogs").disabled = !$("supportConsent").checked; });
  $("supportDetailed").addEventListener("toggle", () => {
    if (!$("supportDetailed").open) { $("supportConsent").checked = false; $("supportLogs").disabled = true; }
  });
  dialog.addEventListener("close", () => {
    if (dialog.open || !supportPanel) return;
    const {trigger, abort} = supportPanel;
    supportPanel = null;
    abort.abort();
    clearSupportPreview();
    $("supportScope").textContent = "";
    $("supportConsent").checked = false;
    if (!document.querySelector("dialog[open]")) (trigger?.isConnected ? trigger : document.querySelector(".view.active [data-support-open]"))?.focus({preventScroll:true});
  });
}
