function supportsGameUpdate(clientType) {
  return ["Official", "Bilibili"].includes(canonicalClientType(clientType));
}

function supportsAccountSwitch(clientType) {
  return ["Official", "Bilibili", "txwy", "YoStarKR"].includes(canonicalClientType(clientType));
}

function startUpAccount(p) {
  // An explicitly empty account_name must never revive a legacy account.
  if (Object.hasOwn(p, "account_name")) return p.account_name;
  return Object.hasOwn(p, "account") ? p.account : "";
}

function startUpAccountPatch(previous, value) {
  const patch = {};
  if (Object.hasOwn(previous, "account_name")) patch.account_name = value;
  if (Object.hasOwn(previous, "account") || !Object.hasOwn(previous, "account_name")) patch.account = value;
  if (!value && Object.hasOwn(previous, "switch_account")) patch.switch_account = false;
  if (Object.hasOwn(previous, "kr_switch_enabled")) patch.kr_switch_enabled = false;
  return patch;
}

function startUpSwitchNote(p, client, profileClient) {
  if (!supportsAccountSwitch(client)) return "本控制台暂未开放此区服换号。如有旧片段，请清空或核对区服。";
  if (profileClient && client !== canonicalClientType(profileClient)) return "唤醒区服与当前配置不一致，请先核对下方客户端类型。";
  const account = startUpAccount(p);
  if (typeof account !== "string" || (!account && p.switch_account)) return "旧换号设置无效，请填入唯一片段或点击清空。";
  if (client === "YoStarKR" && account && p.kr_switch_enabled !== true) {
    return "请核对已登录账号的唯一片段并勾选「启用韩服换号」。未勾选时无法启动队列，请清空片段以取消换号。";
  }
  return "换号时须勾选「开始唤醒」，并将它排在所有有效任务之首。留空不换号。";
}

function startUpConnectionChoice(value) {
  // selectOptions 会补回列表以外的旧值。只映射通用和已移除的预设，保留其它自定义值。
  const key = String(value || "").replace(/\s/g, "").toLowerCase();
  if (!key || ["general", "ldplayer", "雷电模拟器", "mumuemulator12", "mumu模拟器", "mumuemulator", "mumu"].includes(key)) {
    return CONNECTION_PRESETS[0];
  }
  return value;
}

function directAdbEntry(adb) {
  return Boolean(adb?.adb_path && typeof profileSession !== "undefined" &&
    profileSession?.directAdbPath === adb.adb_path);
}

function profileAdbPreset(adb) {
  const config = adb?.connect_config || {};
  const preset = [config.name, config.config, config.preset].find(v => typeof v === "string" && v.trim());
  if (preset === "ModifiedADB") return preset;
  if (startUpConnectionChoice(preset) !== CONNECTION_PRESETS[0]) return "Custom";
  return directAdbEntry(adb) ? "ModifiedADB" : "General";
}

function setProfileAdbPreset(profile, preset) {
  if (!["General", "ModifiedADB"].includes(preset)) return;
  const adb = profile.adb ||= {};
  const config = adb.connect_config ||= {};
  // Older profiles may have a higher-priority name/config alias or point
  // straight at the host wrapper. Keep unrelated connection options.
  for (const key of ["name", "config"]) {
    if (typeof config[key] === "string" && config[key].trim()) config[key] = preset;
  }
  config.preset = preset;
  if (directAdbEntry(adb)) adb.adb_path = "adb";
  if (preset === "ModifiedADB") adb.adb_lite_enabled = false;
  for (const task of profile.tasks || []) {
    if (task.type === "StartUp") (task.params ||= {}).connection = preset === "ModifiedADB" ? preset : CONNECTION_PRESETS[0];
  }
}

function selectedStartUpConnection(value) {
  if (typeof state !== "undefined" && state.profile?.adb) {
    if (profileAdbPreset(state.profile.adb) === "ModifiedADB") return "ModifiedADB";
    if (value === "ModifiedADB") return CONNECTION_PRESETS[0];
  }
  return value === "ModifiedADB" ? value : CONNECTION_PRESETS[0];
}

function renderStartUpGeneral(p, escapeHtml) {
  const profileClient = typeof state !== "undefined" && state.profile?.adb?.client_type;
  const rawTouch = (typeof state !== "undefined" && state.profile?.adb?.touch_mode) || p.touch_mode;
  const touch = touchModeLabel(rawTouch);
  const pauseNote = typeof state !== "undefined" && state.profile?.adb?.deployment_with_pause &&
    deploymentPauseNote(touch, true);
  const client = canonicalClientType(p.client_type || profileClient || activeClientType());
  const account = startUpAccount(p);
  const supported = supportsGameUpdate(client);
  const updateTip = "仅限官服、B 服，且「开始唤醒」须为首项。识别到强制资源包更新时自动确认并等待下载，不检查 Wi-Fi，可能消耗移动流量。";
  return `
    <div class="maaParams wideForm">
      <label for="paramAccount">切换已登录账号 · 登录名唯一片段</label>
      <div class="startupAccount">
        <input id="paramAccount" type="password" autocomplete="off" autocapitalize="off" spellcheck="false"
          aria-describedby="startupSwitchNote" value="${escapeHtml(typeof account === "string" ? account : "")}" placeholder="留空不换号"${supportsAccountSwitch(client) ? "" : " readonly"} />
        <button type="button" data-startup-account="reveal" aria-controls="paramAccount" aria-pressed="false">查看</button>
        <button type="button" data-startup-account="clear" aria-controls="paramAccount">清空</button>
      </div>
      <div class="startupSwitchHelp" id="krSwitchRow"${client === "YoStarKR" ? "" : " hidden"}>
        <label><input id="krSwitchEnabled" type="checkbox"${p.kr_switch_enabled === true && account ? " checked" : ""}${account ? "" : " disabled"} /> 启用韩服换号</label>
        <p>请先更新韩服资源。更换区服或片段后需重新勾选。</p>
      </div>
      <p id="startupSwitchNote" class="startupSwitchHelp" role="status">${startUpSwitchNote(p, client, profileClient)}</p>
      <details class="startupSwitchHelp">
        <summary>换号规则与示例</summary>
        <p>本控制台目前开放官服、B服、繁中服和韩服。官服可填手机号尾号，B服可填昵称片段，繁中服和韩服可填账号列表中可见的唯一片段。片段保存在配置中，遮罩只隐藏屏幕显示。不要输入密码。</p>
        <p>区服跟随配置。换号时，单项运行、从此处运行和远控都不能跳过唤醒。仅需换号时，在此任务的「更多」里选「单次运行」。</p>
        <p>唤醒重试耗尽后不再继续。成功只表示核心唤醒链完成，不代表已核验实际登录账号。独立工具和作业不能沿用上次唤醒结果。</p>
      </details>
      ${checkRow("auto_update_game", `自动更新游戏资源包（官服、B 服）${hint(updateTip, escapeHtml)}`, supported && p.auto_update_game === true, "", !supported)}
      <strong class="sectionTitle">以下选项为多任务共用</strong>
      ${checkRow("start_game_enabled", "是否启动客户端", p.start_game_enabled ?? false)}
      <label for="paramClientType">客户端类型（与当前配置同步）</label><select id="paramClientType">${selectOptions(clientTypeOptionsList(), client, escapeHtml)}</select>
      <span>连接配置</span><select id="paramConnection">${selectOptions(CONNECTION_PRESETS.map(value =>
        value === "通用模式" ? {value, label:"通用ADB"} : value === "ModifiedADB" ? {value, label:"快速ADB"} : value
      ), selectedStartUpConnection(p.connection), escapeHtml)}</select>
      ${typeof renderAdbHistory === "function" && typeof state !== "undefined" && state.profile ? `
        <label for="paramAdbAddress">连接地址${hint("与连接设置共用，切换后请核对设备和账号。", escapeHtml)}</label>
        <input id="paramAdbAddress" type="text" spellcheck="false" autocomplete="off" value="${escapeHtml(state.profile.adb?.address ?? "127.0.0.1:5555")}" />
        <div class="startupSwitchHelp" data-startup-history>${renderAdbHistory("basement")}</div>` : ""}
      <label for="paramTouchMode">触控模式</label><select id="paramTouchMode" data-original-touch="${escapeHtml(touch)}">${selectOptions(TOUCH_MODES, touch, escapeHtml)}</select>
      ${pauseNote ? `<p class="formNote" role="status" data-pause-note>${escapeHtml(pauseNote)}</p>` : ""}
      ${legacyTouchMode(rawTouch) ? '<p class="formNote" role="status">旧实验触控模式已停用，此配置按 Minitouch 连接。</p>' : ""}
    </div>
  `;
}

function editStartUpAccount(button) {
  const input = $("paramAccount");
  const task = selectedTask();
  if (!input || task?.type !== "StartUp" || isProfileEditingLocked()) return;
  if (button.dataset.startupAccount === "reveal") {
    const reveal = input.type === "password";
    input.type = reveal ? "text" : "password";
    button.textContent = reveal ? "隐藏" : "查看";
    button.setAttribute("aria-pressed", String(reveal));
    return;
  }
  if (button.dataset.startupAccount !== "clear") return;
  const previous = task.params;
  if (!input.value && startUpAccount(previous) === "" && !previous.account && !previous.switch_account) return;
  if (!window.confirm("清空换号片段并自动保存？之后跟随配置的任务将不再要求换号，请核对当前登录账号。")) return;
  try {
    collectTaskForm();
  } catch (error) {
    showError(error);
    return;
  }
  // The visible field may already be empty with stale aliases or a legacy flag.
  Object.assign(task.params, startUpAccountPatch(task.params, ""));
  renderEditor();
  renderTasks();
  scheduleSave();
  $("paramAccount").focus();
}

function renderStartUpAdvanced(p, escapeHtml) {
  return `
    <div class="maaParams wideForm">
      <strong class="sectionTitle">开始唤醒失败重试</strong>
      <span>最大尝试次数${hint("包含第一次开始唤醒。填 3 表示最多执行 3 次 StartUp；某次成功后会直接进入后续任务。", escapeHtml)}</span>
      <input id="paramStartupRetryTimes" type="number" min="1" max="10" value="${numberValue(p.startup_retry_times, 1)}" />
      <span>失败后命令 A${hint("在失败的 StartUp 后执行，例如 docker stop redroid。命令为空时跳过。", escapeHtml)}</span>
      <input id="paramStartupRetryCommandA" class="wideInput" value="${escapeHtml(p.startup_retry_command_a || "")}" placeholder="docker stop redroid" />
      <span>命令 A 后等待</span>
      <div><input id="paramStartupRetryWaitA" type="number" min="0" max="3600" value="${numberValue(p.startup_retry_wait_a_seconds, 60)}" /><span class="unitLabel">秒</span></div>
      <span>恢复命令 B${hint("等待 A 后执行，例如 docker start redroid。命令为空时跳过；其他 Shell 命令默认禁用。", escapeHtml)}</span>
      <input id="paramStartupRetryCommandB" class="wideInput" value="${escapeHtml(p.startup_retry_command_b || "")}" placeholder="docker start redroid" />
      <span>命令 B 后等待</span>
      <div><input id="paramStartupRetryWaitB" type="number" min="0" max="3600" value="${numberValue(p.startup_retry_wait_b_seconds, 60)}" /><span class="unitLabel">秒</span></div>
    </div>
  `;
}

function collectStartUpParams(previous = {}) {
  const params = {};
  const profileClient = typeof state !== "undefined" && state.profile?.adb?.client_type;
  const originalClient = canonicalClientType(previous.client_type || profileClient || activeClientType());
  const client = canonicalClientType(valueOf("paramClientType", originalClient));
  if (client !== originalClient) params.client_type = client;
  const input = $("paramAccount");
  const account = startUpAccount(previous);
  if (input) {
    input.readOnly = !supportsAccountSwitch(client);
    if (input.value !== (typeof account === "string" ? account.replace(/[\r\n]/g, "") : "")) {
      Object.assign(params, startUpAccountPatch(previous, input.value.trim()));
    }
    const krRow = $("krSwitchRow"), krEnabled = $("krSwitchEnabled");
    if (krRow && krEnabled) {
      krRow.hidden = client !== "YoStarKR";
      krEnabled.disabled = krRow.hidden || !input.value.trim();
      if (krEnabled.disabled || client !== originalClient || input.value.trim() !== account) krEnabled.checked = false;
      if (krEnabled.checked !== (previous.kr_switch_enabled === true)) params.kr_switch_enabled = krEnabled.checked;
    }
    const note = $("startupSwitchNote");
    if (note) note.textContent = startUpSwitchNote({ ...previous, ...params }, client, params.client_type || profileClient);
  }
  const update = $("auto_update_game");
  if (update) {
    update.disabled = !supportsGameUpdate(client);
    if (update.disabled) update.checked = false;
    if (params.client_type || update.checked !== (supportsGameUpdate(originalClient) && previous.auto_update_game === true)) {
      params.auto_update_game = update.checked === true;
    }
  }
  // Editing the account must not materialize unrelated connection or retry
  // defaults, trim old commands or change touch mode on an existing profile.
  const start = $("start_game_enabled");
  if (start && start.checked !== Boolean(previous.start_game_enabled)) params.start_game_enabled = start.checked;
  const connection = $("paramConnection");
  if (connection && CONNECTION_PRESETS.includes(connection.value) && connection.value !== selectedStartUpConnection(previous.connection)) {
    params.connection = connection.value;
  }
  for (const [key, id, fallback] of [
    ["touch_mode", "paramTouchMode", TOUCH_MODES[0]],
    ["startup_retry_times", "paramStartupRetryTimes", 1],
    ["startup_retry_command_a", "paramStartupRetryCommandA", ""], ["startup_retry_wait_a_seconds", "paramStartupRetryWaitA", 60],
    ["startup_retry_command_b", "paramStartupRetryCommandB", ""], ["startup_retry_wait_b_seconds", "paramStartupRetryWaitB", 60]
  ]) {
    const field = $(id);
    if (!field) continue;
    if (typeof fallback === "number") {
      const value = numberInput(id, fallback);
      if (value !== numberValue(previous[key], fallback)) params[key] = value;
    } else if (key === "touch_mode") {
      const original = field.dataset?.originalTouch ?? touchModeLabel(previous[key] || fallback);
      if (field.value !== original) params[key] = field.value;
    } else if (field.value !== String(previous[key] || fallback).replace(/[\r\n]/g, "")) {
      params[key] = field.value.trim();
    }
  }
  return params;
}
