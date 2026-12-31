// A binding is an explicit draft, not whatever profile is selected at save time.
let reportBinding = null, reportPreview = null, reportRevision = "", reportPaused = false;

function validQuietTimes({quiet_after_minutes: after, quiet_repeat_minutes: repeat}) {
  return Number.isInteger(after) && after >= 1 && after <= 11451 &&
    Number.isInteger(repeat) && repeat >= 0 && repeat <= 11451;
}

function renderNotificationSection() {
  const notif = SETTINGS_STATE.notification || defaultNotificationState();
  const quietAttrs = ' max="11451" step="1"' + (notif.quiet_mode === "fixed" ? "" : " disabled");
  const webhook = notif.webhook || {};
  const status = SETTINGS_STATE.notificationStatus || "";
  const headersText = formatHeadersForInput(webhook.headers);
  return settingsColumn(`
    <p class="settingsGlobalTip">通知由服务端发送，可同时启用多个渠道；密钥只保存于服务端，不写浏览器缓存。</p>
    ${checkLine("启用外部通知", notif.enabled, "全局开关；关闭时即使运行结束也不发送。", "notification.enabled")}
    <fieldset class="reportSubscription">
      <legend>按配置订阅</legend>
      <p class="formNote">${reportBinding ? "待保存的来源" : "已绑定来源"}：${escapeHtml(notif.report_profile || "未绑定")}。切换配置不会自动更换订阅。</p>
      ${!reportBinding && reportPaused ? '<p class="settingsLineText err">来源不存在或身份已变，订阅暂停。请核对后重新绑定。</p>' : ""}
      <div class="settingsInlinePair">
        <button class="settingsButtonSmall" type="button" data-settings-action="bindReports">绑定当前配置</button>
        <button class="settingsButtonSmall" type="button" data-settings-action="previewReport">仅预览当前日报</button>
      </div>
      <p id="reportPreviewText" role="status" hidden></p>
      ${checkLine("昨日游戏日报", notif.send_daily, "区服 04:05 至 04:10 尝试一次，错过不补发。", "notification.send_daily")}
      ${checkLine("运行异常与长时间无进展提醒", notif.send_anomalies, "异常每轮最多一次。无进展提醒只发消息，不会停止任务。", "notification.send_anomalies")}
      ${fieldRow("无进展提醒", selectBox([
        {label:"自动判断，每轮一次", value:"adaptive"},
        {label:"自定义时间", value:"fixed"},
        {label:"关闭，仅报运行异常", value:"off"}
      ], notif.quiet_mode ?? "adaptive", "notification.quiet_mode"), "需勾选上方订阅。自动判断会参考任务类型和历史耗时。")}
      ${fieldRow("首次提醒（分钟）", numberBox(String(notif.quiet_after_minutes ?? 30), "settingsControlS",
        "notification.quiet_after_minutes", ' min="1"' + quietAttrs), "连续未见进展 1–11451 分钟后提醒，检测到进展会重新计时。")}
      ${fieldRow("重复间隔（分钟）", numberBox(String(notif.quiet_repeat_minutes ?? 0), "settingsControlS",
        "notification.quiet_repeat_minutes", ' min="0"' + quietAttrs), "填 1–11451 可在持续无进展时重复提醒。")}
      ${notif.quiet_mode === "fixed" ? '<p class="formNote">重复间隔填 0 时，每轮最多提醒一次。长时间作战也可能触发提醒。</p>' : ""}
      ${checkLine("定时派发异常提醒", notif.send_dispatch, "按同名配置通知新发现的单次错过、跳过或启动异常，不推算往期漏跑。", "notification.send_dispatch")}
      ${checkLine("定时任务提前提醒", notif.send_advance, "只提醒同名配置在该分钟排到的首项。错过提醒不补发。", "notification.send_advance")}
      ${fieldRow("提前分钟数", numberBox(String(notif.advance_minutes ?? 5), "settingsControlS", "notification.advance_minutes"), "1–1440，按主机时间计算")}
      <p class="formNote">绑定后勾选并保存，需开启外部通知与目标渠道。订阅只发摘要，不附配置名、日志或任务详情。下方任务和日志通知对所有配置生效，可能另发带配置名的消息；只需摘要时请关闭它们。</p>
    </fieldset>
    ${checkLine("任务完成时通知", notif.send_on_complete, "", "notification.send_on_complete")}
    ${checkLine("任务失败时通知", notif.send_on_error, "", "notification.send_on_error")}
    ${checkLine("任务超时时通知", notif.send_on_timeout, "需开启「任务超时」并设置非零分钟数。", "notification.send_on_timeout")}
    ${checkLine("任务被停止时通知", notif.send_on_stopped, "默认关闭：手动停止通常不需要通知。", "notification.send_on_stopped")}
    ${checkLine("任务开始前通知", notif.send_on_start, "", "notification.send_on_start")}
    ${fieldRow("每 N 条日志通知", numberBox(String(notif.log_count || 0), "settingsControlS", "notification.log_count"), "0 为关闭")}
    ${fieldRow("日志触发正则", textBox(notif.log_pattern || "", "settingsControlL", "notification.log_pattern"), "留空关闭；匹配日志后发送。")}
    ${fieldRow("附带最近日志条数", numberBox(String(notif.history_lines || 0), "settingsControlS", "notification.history_lines"), "0 为关闭，最多 100 条")}
    ${fieldRow("日志时间范围（分钟）", numberBox(String(notif.history_minutes || 0), "settingsControlS", "notification.history_minutes"), "0 不限时间，最多 10080 分钟")}
    ${checkLine("附带日志仅保留正则匹配项", notif.filter_history, "正则留空时不附带日志。黑名单始终生效。", "notification.filter_history")}
    ${fieldRow("黑名单关键词", textBox((notif.blacklist || []).join(";"), "settingsControlL", "notification.blacklist"), "分号分隔，命中内容不发送")}
    <button class="settingsButtonSmall" type="button" data-settings-action="previewHistory">预览已保存的日志筛选</button>
    <p class="settingsGlobalTip" id="notificationHistoryPreview" role="status" hidden></p>
    ${fieldRow("任务超时（分钟）", numberBox(String(SETTINGS_STATE.taskTimeoutMinutes ?? 0), "settingsControlS", "taskTimeoutMinutes"), "0 = 关闭。任务执行超过该分钟数时，runner 会自动调用 stop 并发出 timeout 通知。")}
    ${checkLine("附带任务详情", notif.include_details, "在 JSON 内附 details（profile/state/task counts/last_error）。", "notification.include_details")}
    <p class="formNote">已保存的凭据以掩码显示，原样保存会保留；清空字段可删除。配置只保存在服务端，不存入浏览器缓存。</p>
    ${checkLine("启用 Webhook", webhook.enabled, "", "notification.webhook.enabled")}
    ${fieldRow("Webhook URL", textBox(webhook.url || "", "settingsControlL", "notification.webhook.url"))}
    ${fieldRow("HTTP 方法", selectBox([
      { label: "POST", value: "POST" },
      { label: "PUT", value: "PUT" }
    ], webhook.method || "POST", "notification.webhook.method", "settingsControlS"))}
    ${fieldRow("自定义请求头", `<textarea class="settingsControlL settingsTextarea" data-settings-field="notification.webhook.headers" placeholder="Authorization: Bearer xxx&#10;X-Custom: foo">${escapeHtml(headersText)}</textarea>`, "每行 一个 Header。格式：Key: Value")}
    ${fieldRow("Webhook JSON 模板（可选）", `<textarea class="settingsControlL settingsTextarea" data-settings-field="notification.webhook.body_template">${escapeHtml(webhook.body_template || "")}</textarea>`, "可用 {title}、{content}、{time}，放在 JSON 字符串内部；留空保持旧版格式。")}
    ${renderNotificationChannels(notif.channels || [])}
    <button class="settingsButtonSmall" type="button" data-notification-add>添加通知渠道</button>
    <div class="settingsInlinePair">
      <button class="settingsButtonSmall" type="button" data-settings-action="saveNotification">保存通知配置</button>
      <button class="settingsButtonSmall" type="button" data-settings-action="testNotification">发送测试</button>
    </div>
    ${status ? `<p class="settingsLineText ${SETTINGS_STATE.notificationStatusLevel || ""}">${escapeHtml(status)}</p>` : ""}
    ${SETTINGS_STATE.taskTimeoutStatus ? `<p class="settingsLineText ${SETTINGS_STATE.taskTimeoutStatusLevel || ""}">任务超时：${escapeHtml(SETTINGS_STATE.taskTimeoutStatus)}</p>` : ""}
  `);
}

function currentReportSource() {
  if (typeof monitorScope !== "function" || state.eventsDisconnected || !monitorScope()) return null;
  return {name:profileSession.name, session:profileSession, scope:monitorScope(),
    headers:{"If-Match":profileSession.tag,"X-MAA-Tools-Identity":toolsIdentity}};
}

function sameReportSource(value) {
  const current = currentReportSource();
  return current && current.session === value.session && current.scope === value.scope && current.name === value.name;
}

function bindReports() {
  const source = currentReportSource();
  if (!source) return showNotice("请等待当前配置保存、载入并确认连接后再绑定。", "warning");
  if (!window.confirm(`将订阅绑定到当前配置「${source.name}」及其设备、区服和账号？\n确认后还需勾选订阅并保存通知配置。`)) return;
  SETTINGS_STATE.notification ||= defaultNotificationState();
  SETTINGS_STATE.notification.report_profile = source.name;
  reportBinding = source;
  SETTINGS_STATE.notificationStatus = "请勾选需要的订阅，并保存通知配置。";
  SETTINGS_STATE.notificationStatusLevel = "";
  renderSettingsView();
}

function clearReportPreview() {
  if (!reportPreview) return;
  const {node, controller, timer} = reportPreview;
  reportPreview = null;
  clearTimeout(timer);
  controller.abort();
  node.textContent = "";
  node.hidden = true;
}

function historyPreviewText(data) {
  const counts=[data.cached,data.recent,data.eligible,data.attached];
  if (![...counts,data.limit].every(n=>Number.isInteger(n) && n>=0 && n<=100) ||
      counts.some((n,i)=>i>0 && n>counts[i-1]) || data.attached!==Math.min(data.limit,data.eligible) ||
      !Number.isInteger(data.minutes) || data.minutes<0 || data.minutes>10080 ||
      ![data.active,data.filtered,data.timeout,data.pattern].every(v=>typeof v==="boolean")) throw new Error();
  const label="已保存的全局设置 · 仅预览，不发送。";
  if (!data.active) return label+"通知或渠道未启用，当前不收集日志。";
  if (!data.limit) return label+"附带条数为 0，常规通知不附带日志。";
  const period=data.minutes?`最近 ${data.minutes} 分钟`:"不限时间";
  const pattern=data.filtered?`，正则筛选后 ${data.eligible} 条`:"";
  const warning=data.filtered && !data.pattern?"未填写正则，新日志不会匹配。":
    data.filtered && data.timeout?"正则已超时，重新保存前新日志不会匹配。":"";
  return label+`黑名单过滤后缓存 ${data.cached} 条，${period}保留 ${data.recent} 条${pattern}。常规通知预计附带 ${data.attached} 条，上限 ${data.limit} 条。`+warning;
}

async function previewNotificationHistory() {
  clearReportPreview();
  const revision=reportRevision, node=$("notificationHistoryPreview");
  if (!revision || !node || document.hidden || state.eventsDisconnected)
    return showNotice("请先载入通知设置并确认连接。","warning");
  return readNotificationPreview(node, "/api/notifications/history-preview", {"X-MAA-Report-Revision":revision},
    "正在核对已保存的日志筛选，不发送…", data=>{
      if (revision!==reportRevision) throw new Error();
      return historyPreviewText(data);
    });
}

async function previewReport() {
  clearReportPreview();
  const source = currentReportSource(), node = $("reportPreviewText");
  if (!source || !node || document.hidden) return showNotice("请先载入已保存的当前配置。", "warning");
  return readNotificationPreview(node, `/api/notifications/preview?profile_name=${encodeURIComponent(source.name)}`,
    source.headers, "正在读取昨日回执，不发送…", value=>{
      if (!sameReportSource(source) || typeof value?.message !== "string" ||
          !value.message || value.message.length > 400) throw new Error();
      return `仅预览 · ${source.name} · 不发送\n${value.message}`;
    });
}

async function readNotificationPreview(node, url, headers, pending, format) {
  const request = reportPreview = {node,controller:new AbortController()};
  const current = () => reportPreview === request && node.isConnected && !document.hidden && state.currentView === "settings";
  node.hidden = false;
  node.textContent = pending;
  request.timer = setTimeout(() => request.controller.abort(),10000);
  try {
    const value = await api(url, {cache:"no-store",redirect:"error",headers,signal:request.controller.signal});
    if (!current()) return;
    if (request.controller.signal.aborted || state.eventsDisconnected) throw new Error();
    node.textContent = format(value);
  } catch {
    if (current()) node.textContent = "预览不可用，请核对当前配置和连接。未发送通知。";
  } finally {
    clearTimeout(request.timer);
    if (reportPreview === request) request.timer = setTimeout(clearReportPreview,60000);
  }
}

if (typeof document !== "undefined") document.addEventListener?.("visibilitychange", () => { if (document.hidden) clearReportPreview(); });

function applyNotificationConfig(data) {
  SETTINGS_STATE.notification = mergeNotificationState(data);
  reportRevision = typeof data.report_revision === "string" ? data.report_revision : "";
  reportPaused = data.report_paused === true;
}

async function loadNotificationConfig() {
  if (typeof api !== "function") return;
  try {
    const data = await api("/api/notifications", {cache:"no-store"});
    if (data && typeof data === "object" && !reportBinding) {
      applyNotificationConfig(data);
      if (typeof state !== "undefined" && state.currentView === "settings") renderSettingsView();
    }
  } catch (e) { /* ignore */ }
}

async function saveNotificationConfig() {
  if (typeof api !== "function") return;
  const config = SETTINGS_STATE.notification || defaultNotificationState();
  const binding = reportBinding;
  const subscribed = config.send_daily || config.send_dispatch || config.send_anomalies || config.send_advance;
  if (config.quiet_mode === "fixed" && !validQuietTimes(config)) {
    showNotice("首次提醒请填 1 到 11451 的整数分钟，重复间隔可填 0 到 11451。", "warning");
    return;
  }
  if (subscribed && (!config.report_profile || (binding && !sameReportSource(binding)))) {
    showNotice("订阅尚未绑定或配置已变化，请重新绑定当前配置。", "warning");
    return;
  }
  SETTINGS_STATE.notificationStatus = "正在保存……";
  renderSettingsView();
  try {
    const result = await api("/api/notifications", {
      method: "PUT", redirect:"error", headers:{...(subscribed && binding ? binding.headers : {}),
        ...(reportRevision ? {"X-MAA-Report-Revision":reportRevision} : {})},
      body: JSON.stringify(config)
    });
    if (reportBinding !== binding) return;
    reportBinding = null;
    if (result && typeof result === "object") applyNotificationConfig(result);
    SETTINGS_STATE.notificationStatus = "已保存";
    SETTINGS_STATE.notificationStatusLevel = "ok";
    if (typeof showToast === "function") showToast("通知配置已保存", "success");
  } catch (e) {
    SETTINGS_STATE.notificationStatus = [409,412].includes(e?.status) ? "通知或订阅来源已变化，请刷新页面并核对后再保存。" : "保存失败，请检查通知设置。";
    SETTINGS_STATE.notificationStatusLevel = "err";
    if (typeof showToast === "function") showToast(SETTINGS_STATE.notificationStatus, "error");
  }
  renderSettingsView();
}

async function testNotificationConfig() {
  if (typeof api !== "function") return;
  if (!window.confirm("这会按表单中的渠道实际发送测试消息，已填写的 Webhook 即使未勾选也会尝试。继续发送？")) return;
  SETTINGS_STATE.notificationStatus = "正在发送测试……";
  renderSettingsView();
  try {
    const config = SETTINGS_STATE.notification || defaultNotificationState();
    const result = await api("/api/notifications/test", {
      method: "POST",
      body: JSON.stringify({ config })
    });
    SETTINGS_STATE.notificationStatus = result?.ok ? "测试已发送" : "至少一个渠道发送失败或未配置，请检查配置与日志";
    SETTINGS_STATE.notificationStatusLevel = result?.ok ? "ok" : "err";
    if (typeof showToast === "function") showToast(SETTINGS_STATE.notificationStatus, result?.ok ? "success" : "error");
  } catch (e) {
    SETTINGS_STATE.notificationStatus = `测试失败：${e.message || "请求错误"}`;
    SETTINGS_STATE.notificationStatusLevel = "err";
    showError(e);
  }
  renderSettingsView();
}

const NOTIFICATION_CHANNEL_FIELDS = {
  smtp: ["server", "port", "username", "password", "from", "to", "use_ssl", "starttls", "requires_authentication"],
  telegram: ["bot_token", "chat_id", "topic_id"],
  bark: ["server", "send_key", "group", "icon"],
  gotify: ["server", "token"],
  qmsg: ["server", "key", "user", "bot"],
  serverchan: ["send_key"],
  discord: ["bot_token", "user_id"],
  dingtalk: ["access_token", "secret"]
};

function renderNotificationChannels(channels) {
  return channels.map((channel,index)=>`<fieldset class="planRow">
    <legend>渠道 ${index+1}</legend>
    ${checkLine("启用此渠道", channel.enabled, "", `notification.channels.${index}.enabled`)}
    ${fieldRow("类型", selectBox(Object.keys(NOTIFICATION_CHANNEL_FIELDS), channel.type, `notification.channels.${index}.type`))}
    ${(NOTIFICATION_CHANNEL_FIELDS[channel.type] || []).map((key)=>{
      const field = `notification.channels.${index}.options.${key}`;
      const value = channel.options?.[key];
      if (["use_ssl","starttls","requires_authentication"].includes(key)) return checkLine(key,value ?? true,"",field);
      const secret = /token|secret|password|key/.test(key);
      return fieldRow(key, `<input class="settingsControlL" data-settings-field="${field}" type="${secret ? "password" : "text"}" autocomplete="off" value="${escapeHtml(value ?? "")}"/>`);
    }).join("")}
    <button type="button" class="settingsButtonSmall" data-notification-remove="${index}">移除此渠道</button>
  </fieldset>`).join("");
}
