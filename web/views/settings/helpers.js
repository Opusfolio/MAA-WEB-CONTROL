function settingsCheck(key, label, title = "") {
  const checked = SETTINGS_STATE[key] ? " checked" : "";
  return `<span class="settingsCheckLine">
    <label class="settingsCheck">
      <input type="checkbox" data-settings-flag="${key}"${checked} />
      <span>${escapeHtml(label)}</span>
    </label>
    ${settingsTip(title)}
  </span>`;
}

function timerRow(timer, index) {
  const checked = timer.enabled ? " checked" : "";
  const configSelect = SETTINGS_STATE.customConfig ? timerConfigSelect(timer, index)
    : `<button type="button" class="timerConfigSelect" data-timer-show-config="${index}" title="显示配置选择">
        ${escapeHtml(timer.config ? configCaption(timer.config) : "选择配置")}
      </button>`;
  const binding = schedulerBindings[index];
  const review = !schedulerLegacy && binding?.id !== undefined;
  const disabled = schedulerEditingBlocked() || !binding?.name || binding.name !== timer.config;
  return `<div class="timerItem">
    <label class="settingsCheck">
      <input type="checkbox" data-timer-enabled="${index}"${checked} />
      <span>定时 ${index + 1}</span>
    </label>
    <span class="timerTime">
      <input type="number" min="0" max="23" aria-label="定时 ${index + 1} 时" value="${escapeHtml(timer.hour)}" data-timer-hour="${index}" />
      <span>:</span>
      <input type="number" min="0" max="59" aria-label="定时 ${index + 1} 分" value="${escapeHtml(timer.minute)}" data-timer-minute="${index}" />
    </span>
    <label class="settingsCheck">
      <input type="checkbox" data-timer-once="${index}"${timer.once ? " checked" : ""} />
      <span>仅一次</span>
    </label>
    ${configSelect}
    ${renderTimerWeekdays(timer, index)}
    ${renderTimerStatus(timer)}
    ${review ? `<button type="button" data-timer-snapshot="${index}" aria-haspopup="dialog"
      aria-controls="timerSnapshotDialog"${disabled ? " disabled" : ""}>
      ${binding.id ? "已固定快照" : "跟随配置"} · ${timer.config ? "核对计划" : "请先选择配置"}
    </button>` : ""}
  </div>`;
}

function configCaption(name) {
  return typeof profileLabel === "function" ? profileLabel(name) : name;
}

function profileOption(name, current) {
  return `<option value="${escapeHtml(name)}"${name === current ? " selected" : ""}>${escapeHtml(configCaption(name))}</option>`;
}

function timerConfigSelect(timer, index) {
  const current = timer.config || "";
  const names = SETTINGS_STATE.configs;
  const missing = current && !names.includes(current);
  return `<select class="timerConfigSelect" data-timer-config="${index}" aria-label="定时 ${index + 1} 配置"${schedulerBindings[index]?.id ? " disabled" : ""}>
    <option value=""${current ? "" : " selected"}>未配置</option>
    ${missing ? `<option value="${escapeHtml(current)}" selected>${escapeHtml(current)}（缺失）</option>` : ""}
    ${names.map((name) => profileOption(name, current)).join("")}
  </select>`;
}

function settingsTip(text = "") {
  if (!text) return "";
  return `<span class="copilotTipIcon settingsTipIcon" tabindex="0" data-tip="${escapeHtml(text)}">?</span>`;
}

function settingsColumn(content) {
  return `<div class="settingsReplica">${content}</div>`;
}

function fieldRow(label, control, tip = "") {
  return `<label class="settingsFieldRow">
    <span class="settingsFieldText">${escapeHtml(label)}</span>
    <span class="settingsControlLine">${control}${settingsTip(tip)}</span>
  </label>`;
}

// key 支持 "notification.webhook.enabled" 这种点分路径，否则通知节的勾选框永远画不出 checked。
function settingsValueAt(key) {
  return String(key).split(".").reduce((node, part) => (node && typeof node === "object" ? node[part] : undefined), SETTINGS_STATE);
}

function checkLine(label, checked = false, tip = "", key = "", disabled = false) {
  const value = key ? settingsValueAt(key) ?? checked : checked;
  const attr = key ? ` data-settings-field="${key}"` : "";
  const disabledAttr = disabled ? " disabled" : "";
  return `<span class="settingsCheckLine">
    <label class="settingsCheck">
      <input type="checkbox"${attr}${value ? " checked" : ""}${disabledAttr} />
      <span>${escapeHtml(label)}</span>
    </label>
    ${settingsTip(tip)}
  </span>`;
}

function textBox(value = "", className = "settingsControlL", key = "", attrs = "") {
  const attr = key ? ` data-settings-field="${key}"` : "";
  const type = attrs.includes("type=") ? "" : ' type="text"';
  return `<input class="${className}"${type} value="${escapeHtml(value)}"${attr}${attrs} />`;
}

function numberBox(value = "", className = "settingsControlS", key = "", attrs = "") {
  const attr = key ? ` data-settings-field="${key}"` : "";
  return `<input class="${className}" type="number" value="${escapeHtml(value)}"${attr}${attrs} />`;
}

function selectBox(options, selected = 0, key = "", className = "settingsControlL", attrs = "") {
  const attr = key ? ` data-settings-field="${key}"` : "";
  return `<select class="${className}"${attr}${attrs}>${options.map((option, index) => {
    const normalized = typeof option === "object" ? option : { label: option, value: option };
    const isSelected = key
      ? String(normalized.value) === String(selected)
      : index === Number(selected);
    return `<option value="${escapeHtml(normalized.value)}"${isSelected ? " selected" : ""}>${escapeHtml(normalized.label)}</option>`;
  }).join("")}</select>`;
}

function inputButton(value, label, className = "settingsControlL", attrs = "") {
  return `${textBox(value, className, "", attrs)}<button class="settingsButtonSmall" type="button"${attrs}>${escapeHtml(label)}</button>`;
}

function sliderRow(label, value) {
  return `<label class="settingsSliderRow">
    <span>${escapeHtml(label)}</span>
    <input type="range" min="0" max="100" value="${value}" />
  </label>`;
}

function chipsBox(labels) {
  return `<div class="settingsChips">${labels.map((label) => `<span>${escapeHtml(label)} ×</span>`).join("")}</div>`;
}

function badgeRow(label, value) {
  return `<span class="settingsBadgeRow"><span>${escapeHtml(label)}</span><strong>${escapeHtml(value)}</strong></span>`;
}

function configOptions(selectedValue) {
  if (!state.profile) {
    return '<option value="" selected disabled>选择配置</option>' + state.profiles.map(name => profileOption(name, "")).join("");
  }
  const names = SETTINGS_STATE.configs.length ? SETTINGS_STATE.configs : ["Default"];
  const current = selectedValue || state.profile?.name || names[0];
  const missing = names.includes(current) ? "" : `<option value="${escapeHtml(current)}" selected>${escapeHtml(current)}（缺失）</option>`;
  return missing + names.map((name) => profileOption(name, current)).join("");
}

function defaultNotificationState() {
  return {
    enabled: false,
    send_on_complete: true,
    send_on_error: true,
    send_on_stopped: false,
    send_on_timeout: true,
    send_daily: false, send_dispatch: false, send_advance:false, advance_minutes:5, send_anomalies: false, report_profile: "",
    quiet_mode: "adaptive", quiet_after_minutes: 30, quiet_repeat_minutes: 0,
    include_details: true,
    send_on_start: false, log_count: 0, log_pattern: "", history_lines: 0, history_minutes:0, filter_history:false, blacklist: [], channels: [],
    webhook: { enabled: false, url: "", method: "POST", headers: {}, body_template: "" }
  };
}

function formatHeadersForInput(headers) {
  if (!headers || typeof headers !== "object") return "";
  return Object.entries(headers)
    .filter(([k, v]) => k && v !== undefined && v !== null)
    .map(([k, v]) => `${k}: ${v}`)
    .join("\n");
}

function parseHeadersFromInput(text) {
  const map = {};
  String(text || "").split(/\r?\n/).forEach((line) => {
    const trimmed = line.trim();
    if (!trimmed) return;
    const idx = trimmed.indexOf(":");
    if (idx <= 0) return;
    const key = trimmed.slice(0, idx).trim();
    const value = trimmed.slice(idx + 1).trim();
    if (key) map[key] = value;
  });
  return map;
}

function mergeNotificationState(data) {
  const base = defaultNotificationState();
  if (!data || typeof data !== "object") return base;
  return {
    enabled: Boolean(data.enabled),
    send_on_complete: data.send_on_complete !== false,
    send_on_error: data.send_on_error !== false,
    send_on_stopped: Boolean(data.send_on_stopped),
    send_on_timeout: data.send_on_timeout !== false,
    send_daily: data.send_daily === true,
    send_dispatch: data.send_dispatch === true,
    send_advance: data.send_advance === true,
    advance_minutes: Number(data.advance_minutes ?? 5),
    send_anomalies: data.send_anomalies === true,
    quiet_mode: data.quiet_mode ?? base.quiet_mode,
    quiet_after_minutes: Number(data.quiet_after_minutes ?? base.quiet_after_minutes),
    quiet_repeat_minutes: Number(data.quiet_repeat_minutes ?? base.quiet_repeat_minutes),
    report_profile: typeof data.report_profile === "string" ? data.report_profile : "",
    include_details: data.include_details !== false,
    send_on_start: Boolean(data.send_on_start),
    log_count: Number(data.log_count || 0),
    log_pattern: String(data.log_pattern || ""),
    history_lines: Number(data.history_lines || 0),
    history_minutes: Number(data.history_minutes || 0),
    filter_history: data.filter_history === true,
    blacklist: Array.isArray(data.blacklist) ? data.blacklist : [],
    channels: Array.isArray(data.channels) ? data.channels.map((item)=>({...item, options:{...(item.options || {})}})) : [],
    webhook: {
      enabled: Boolean(data.webhook?.enabled),
      url: typeof data.webhook?.url === "string" ? data.webhook.url : "",
      method: data.webhook?.method === "PUT" ? "PUT" : "POST",
      headers: data.webhook?.headers && typeof data.webhook.headers === "object" ? { ...data.webhook.headers } : {},
      body_template: String(data.webhook?.body_template || "")
    }
  };
}
