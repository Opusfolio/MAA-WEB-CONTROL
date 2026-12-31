// 只索引固定名称与别名。普通键对应 data-settings-field；特殊控件明确指定选择器。
// 动态渠道、快照和操作按钮只定位到分区，不扫描表单、配置或渲染文本。
const SETTINGS_SEARCH_GROUPS = {
  config: [
    ["", "profile 导入 导出 模板 import export 删除"],
    ["[data-settings-current-config]", "当前配置", "profile"],
    ["[data-profile-label]", "当前配置显示名", "别名 label"],
    ["[data-settings-new-config]", "新配置 ID", "新建 另存 复制 copy"]
  ],
  timer: [
    ["", "定时任务 计划 调度 快照 绑定 派发历史 预览未来七天 冲突 核对队列 消耗 schedule snapshot history forecast"],
    ['[data-settings-flag="forceStart"]', "强制定时启动", "force start"],
    ['[data-settings-flag="customConfig"]', "显示配置选择", "profile config"],
    ["[data-timer-hour]", "定时时间 · 小时", "hour"],
    ["[data-timer-minute]", "定时时间 · 分钟", "minute"],
    ["[data-timer-once]", "仅一次", "once"],
    ["[data-timer-weekday]", "重复星期", "周 weekday"]
  ],
  game: [
    ["", "游戏 运行 上报 企鹅物流 一图流 PenguinStats Yituliu"],
    ["clientType", "客户端类型", "区服 官服 渠道服 海外服 server"],
    ["[data-duration-enabled]", "运行时长上限", "时限 到点停止 后置动作 分钟 duration limit"],
    ["deploymentWithPause", "划火柴模式", "自动战斗 暂停部署 pressEsc"]
  ],
  performance: [
    ["", "性能", "OCR 自检 兼容性 检测设备 Vulkan 识别 置信度"],
    ["inference.backend", "推理后端", "显卡 CPU GPU WebGPU"],
    ["inference.device", "设备序号", "GPU 显卡"]
  ],
  connection: [
    ["", "自动检测连接 截图测试 redroid 容器"],
    ["adbAddress", "ADB 连接地址", "端口 IP port adb地址 最近连接 历史地址"],
    ["adbPath", "ADB 路径", "adb路径"],
    ["connectConfig", "连接配置", "通用ADB 快速ADB General ModifiedADB 快速截图 原生截图"],
    ["touchMode", "触控模式", "触摸 minitouch maatouch adb input maaframework maafwadb"],
    ["killAdbOnExit", "退出时释放 ADB"],
    ["adbLiteEnabled", "使用 ADB Lite"],
    ["allowAdbRestart", "连接失败后重启 ADB Server"],
    ["allowAdbHardRestart", "连接失败后强制结束 ADB 进程"]
  ],
  maacore: [
    ["", "核心"],
    ["maaAdapterType", "适配器类型", "模拟运行 dryrun official"],
    ["maaCoreDir", "MaaCore 目录", "安装路径 核心路径 libMaaCore.so path"]
  ],
  startup: [
    ["", "启动"],
    ["emulatorLaunchEnabled", "自动启动 redroid 容器", "模拟器启动 docker"],
    ["emulatorLaunchCommand", "启动命令", "模拟器 容器 docker"],
    ["emulatorLaunchWait", "等待秒数", "模拟器 容器"]
  ],
  ui: [
    ["", "外观 appearance"],
    ["uiTheme", "界面主题", "深色 浅色 暗色 夜间 dark light"],
    ["operatorLanguage", "干员名称显示语言", "干员语言"],
    ["dateFormat", "日期格式", "时间 time"],
    ["useCardLog", "使用卡片样式日志", "日志卡片"],
    ["logThumbnailMax", "日志缩略图最大数量"]
  ],
  background: [
    ["", "背景图片 壁纸 上传 wallpaper"],
    ["backgroundEnabled", "显示自定义背景"],
    ["monetMode", "莫奈取色", "自动取色 背景主色 自选颜色 保持面板中性色 Monet"],
    ["backgroundOpacity", "不透明度", "背景透明度"],
    ["backgroundBlur", "模糊半径", "背景模糊"],
    ["backgroundFit", "填充模式", "裁剪 平铺 拉伸"]
  ],
  remote: [
    ["", "远控 设备标识符", "刷新远控状态 最近指令 汇报重试"],
    ["remote.enabled", "启用远程控制"],
    ["remote.profile_name", "使用配置", "核对选关范围 周计划 Settings-Stage1"],
    ["remote.poll_url", "获取任务端点", "轮询地址"],
    ["remote.report_url", "汇报任务端点", "汇报地址"],
    ["remote.interval_ms", "轮询间隔"],
    ["remote.user", "用户标识符", "用户ID"]
  ],
  notification: [
    ["", "通知渠道 消息推送 发送测试 邮件 钉钉 SMTP Telegram Bark Gotify Qmsg ServerChan Discord DingTalk"],
    ["notification.enabled", "启用外部通知", "推送开关 push"],
    ["notification.send_on_start", "任务开始前通知"],
    ["notification.send_on_complete", "任务完成时通知"],
    ["notification.send_on_error", "任务失败时通知"],
    ["notification.send_on_stopped", "任务被停止时通知"],
    ["taskTimeoutMinutes", "任务超时（分钟）", "超时时间"],
    ["notification.send_on_timeout", "任务超时时通知"],
    ["notification.send_daily", "昨日游戏日报", "每日汇总 订阅 预览日报"],
    ["notification.send_anomalies", "运行异常与长时间无进展提醒", "掉线 登录失效 基建异常 结算 卡顿"],
    ["notification.quiet_mode", "无进展提醒", "静默 停滞 卡住 自动判断"],
    ["notification.quiet_after_minutes", "首次提醒（分钟）", "静默时长 停滞超时"],
    ["notification.quiet_repeat_minutes", "重复间隔（分钟）", "静默 重复提醒"],
    ["notification.send_dispatch", "定时派发异常提醒", "定时冲突 错过 漏跑"],
    ["notification.send_advance", "定时任务提前提醒", "提前通知"],
    ["notification.advance_minutes", "提前分钟数"],
    ["notification.include_details", "附带任务详情"],
    ["notification.log_count", "每 N 条日志通知"],
    ["notification.log_pattern", "日志触发正则", "regex"],
    ["notification.history_lines", "附带最近日志条数"],
    ["notification.history_minutes", "日志时间范围（分钟）"],
    ["notification.filter_history", "附带日志仅保留正则匹配项"],
    ["notification.blacklist", "黑名单关键词"],
    ["notification.webhook.enabled", "启用 Webhook"],
    ["notification.webhook.url", "Webhook URL", "地址"],
    ["notification.webhook.method", "HTTP 方法"],
    ["notification.webhook.headers", "自定义请求头"],
    ["notification.webhook.body_template", "Webhook JSON 模板"]
  ],
  update: [
    ["", "核心更新 资源更新 回滚 备份 更新历史 维护记录 脱敏导出 诊断 rollback resource history"],
    ["[data-web-channel]", "Web 版本检查", "自动下载源 腾讯 CNB GH-Proxy 镜像 加速 安装包 进度 速度 自更新 安装预检 维护窗口 托管 启动 定时 自动安装 发行版 稳定版 更新说明 预发布 GitHub Releases Beta RC SHA256"],
    ["startupUpdateCheck", "启动时检查更新"],
    ["scheduledUpdateCheck", "定时检查更新"],
    ["autoDownloadUpdatePackage", "自动下载更新包"],
    ["autoInstallUpdatePackage", "自动安装更新包"],
    ["forceGithubGlobalSource", "强制使用 GitHub"],
    ["updateChannel", "更新渠道", "版本"],
    ["updateSource", "更新源", "自动加速 失败回退 镜像 GitHub GH-Proxy CNB Mirror酱 MirrorChyan"],
    ["mirrorChyanCdk", "Mirror酱 CDK", "密钥"],
    ["proxyType", "Proxy 类型", "代理类型 SOCKS5 HTTP"],
    ["proxyAddress", "Proxy 地址", "代理地址"]
  ],
  issue: [["", "常见问题 清空日志 图片缓存 下载日志 压缩包 诊断摘要 离线备份 FAQ feedback bug cache logs support backup"]],
  about: [["", "官网 源码 许可证 最新版本 GitHub license version"]]
};

function settingsSearchResults(query) {
  const normalize = text => text.normalize("NFKC").toLowerCase();
  const terms = normalize(query).trim().split(/\s+/).filter(Boolean);
  return SETTINGS_DISPLAY_ORDER.flatMap(({ key, title, advanced }) => {
    const rows = SETTINGS_SEARCH_GROUPS[key] || [];
    return (terms.length ? rows : rows.slice(0, 1)).flatMap(([target, label, aliases = ""]) => {
      const field = target.startsWith("[") ? "" : target;
      const keywords = normalize(`${title} ${key} ${label} ${aliases} ${field}${advanced ? " 高级设置 advanced" : ""}`);
      if (!terms.every(term => keywords.includes(term))) return [];
      const selector = field ? `[data-settings-field="${field}"]` : target;
      return [{ key, title, label: selector ? label : title, selector }];
    });
  });
}

function setAdvancedSettingsVisible(visible) {
  const root = $("settingsViewRoot");
  const button = root.querySelector("[data-advanced-settings-toggle]");
  SETTINGS_STATE.showAdvancedSettings = visible;
  for (const el of root.querySelectorAll("[data-advanced-settings]")) el.hidden = !visible;
  button.setAttribute("aria-expanded", String(visible));
  button.textContent = visible ? "隐藏高级设置" : "显示高级设置";
  if (!visible && SETTINGS_SECTIONS[SETTINGS_STATE.selected]?.advanced) {
    SETTINGS_STATE.selected = SETTINGS_BASIC.at(-1).index;
    syncSettingsNavActive();
  }
}

function setSettingsFoldExpanded(key, expanded) {
  if (!Object.hasOwn(SETTINGS_STATE.expanded, key)) return;
  const fold = $("settingsViewRoot")?.querySelector(`[data-settings-section="${key}"]`);
  if (expanded && fold?.hidden && fold.hasAttribute("data-advanced-settings")) setAdvancedSettingsVisible(true);
  const head = fold?.querySelector(".settingsFoldHead");
  const body = fold?.querySelector(".settingsFoldBody");
  SETTINGS_STATE.expanded[key] = expanded;
  if (!head || !body) return;
  body.hidden = !expanded;
  head.setAttribute("aria-expanded", String(expanded));
  const icon = head.querySelector("span");
  if (icon) icon.textContent = expanded ? "⌃" : "⌄";
  if (key === "update" && typeof ensureWebUpdateState === "function") {
    if (expanded) ensureWebUpdateState();
    else clearWebReleases();
  }
  return {head, body};
}

function locateSettingsResult({ key, selector }) {
  if (state.currentView !== "settings") return;
  const index = SETTINGS_SECTIONS.findIndex(section => section.key === key);
  if (index < 0) return;
  const fold = setSettingsFoldExpanded(key, true);
  if (!fold) return;
  const {head, body} = fold;

  // 仅同步导航和折叠状态，不走重绘、持久化、点击或解锁流程。
  SETTINGS_STATE.selected = index;
  syncSettingsNavActive();
  suppressSettingsScroll(SETTINGS_AUTO_SCROLL_SUPPRESS_MS);
  const control = selector && body.querySelector(selector);
  const target = control && !control.matches(":disabled") && control.getClientRects().length ? control : head;
  target.focus({ preventScroll: true });
  target.scrollIntoView({ block: "center", inline: "nearest", behavior: "instant" });
}

function openSettingsSearch() {
  const root = $("settingsViewRoot");
  if (!root || state.currentView !== "settings" || document.querySelector("dialog[open]")) return;
  const previous = document.activeElement;
  const dialog = document.createElement("dialog");
  dialog.id = "settingsSearchDialog";
  dialog.setAttribute("aria-labelledby", "settingsSearchTitle");
  dialog.innerHTML = `
    <header><strong id="settingsSearchTitle">搜索设置</strong><button type="button">关闭</button></header>
    <input autofocus type="text" role="combobox" aria-label="搜索设置" aria-expanded="true"
      aria-autocomplete="list" aria-controls="settingsSearchList" autocomplete="off" spellcheck="false"
      maxlength="120" placeholder="输入设置名称，如 主题、ADB、通知" />
    <div role="status"></div>
    <div id="settingsSearchList" role="listbox" aria-label="设置搜索结果"></div>
    <footer>↑ ↓ 选择 · Enter 定位 · Esc 关闭。隐藏或锁定的选项仅定位到分区。</footer>`;
  const input = dialog.querySelector("input");
  const list = dialog.querySelector("[role=listbox]");
  const status = dialog.querySelector("[role=status]");
  let composing = false;
  let results = [];
  let active = 0;

  function finish(result) {
    dialog.close();
    dialog.remove();
    if (state.currentView !== "settings") return;
    if (result) return locateSettingsResult(result);
    const opener = previous?.isConnected && root.contains(previous) ? previous : root.querySelector("[data-settings-search]");
    opener?.focus({ preventScroll: true });
  }

  function select(index) {
    if (!results.length) return;
    list.children[active].setAttribute("aria-selected", "false");
    active = (index + results.length) % results.length;
    const option = list.children[active];
    option.setAttribute("aria-selected", "true");
    input.setAttribute("aria-activedescendant", option.id);
    option.scrollIntoView({ block: "nearest" });
  }

  function refresh() {
    results = settingsSearchResults(input.value);
    active = 0;
    input.removeAttribute("aria-activedescendant");
    list.replaceChildren();
    status.textContent = !results.length ? "未找到设置，请尝试其他关键词。"
      : input.value.trim() ? `找到 ${results.length} 项` : "快速定位分区";
    results.forEach((result, index) => {
      const option = document.createElement("div");
      option.id = `settingsSearchOption${index}`;
      option.setAttribute("role", "option");
      option.setAttribute("aria-selected", "false");
      option.textContent = result.label;
      const section = document.createElement("small");
      section.textContent = result.selector ? result.title : "分区";
      option.append(section);
      option.addEventListener("click", () => finish(result));
      list.append(option);
    });
    select(0);
  }

  input.addEventListener("compositionstart", () => { composing = true; });
  input.addEventListener("compositionend", () => { composing = false; refresh(); });
  input.addEventListener("input", event => { if (!composing && !event.isComposing) refresh(); });
  dialog.addEventListener("keydown", event => {
    event.stopPropagation();
    if (composing || event.isComposing || event.keyCode === 229) return;
    if (event.key === "Escape") {
      event.preventDefault();
      finish();
    } else if (event.target === input && ["ArrowUp", "ArrowDown", "Enter"].includes(event.key)) {
      event.preventDefault();
      if (event.key !== "Enter") select(active + (event.key === "ArrowDown" ? 1 : -1));
      else if (results.length && !event.repeat) finish(results[active]);
    }
  });
  dialog.addEventListener("cancel", event => {
    event.preventDefault();
    if (!composing) finish();
  });
  dialog.querySelector("button").addEventListener("click", () => finish());
  document.body.append(dialog);
  dialog.showModal();
  input.focus();
  refresh();
}
