// 表单 ID、核心键、显示名和说明。只把固定文案及布尔值投影到界面。
const AWARD_FIELDS = [
  ["daily", "award", "日周任务", "领取每日和每周任务奖励。"],
  ["mail", "mail", "邮件", "领取所有可领的邮件附件。"],
  ["free_gacha", "recruit", "每日免费单抽", "尝试限定池赠送的免费寻访，不是公开招募。"],
  ["orundum", "orundum", "幸运墙", "领取幸运墙每日合成玉。"],
  ["limited_orundum", "mining", "限时开采", "领取限时开采许可的每日合成玉。"],
  ["monthly_card", "specialaccess", "赠送月卡", "领取周年活动赠送的月卡奖励。"],
  ["signinevent", "signinevent", "限时签到", "领取限时签到活动奖励。"]
];

const AWARD_EXCHANGES = {
  green_ticket_floor1: "绿票一层全部商品",
  green_ticket_floor2_headhunting_permit: "绿票二层寻访凭证",
  green_ticket_floor2_recruitment_permit: "绿票二层招聘许可",
  yellow_ticket_headhunting_permit: "黄票寻访凭证",
  yellow_ticket_module_data_block: "黄票模组数据块",
  red_ticket_module_data_block: "红票模组数据块"
};

function awardExchangeKeys(p) {
  return Object.keys(AWARD_EXCHANGES).filter(key => Object.hasOwn(p, key) && p[key] !== false);
}

function awardStoreReady(key) {
  const stores = typeof UI_OPTIONS !== "undefined" && UI_OPTIONS?.award?.monthly_stores;
  return Array.isArray(stores) && stores.includes(key.split("_")[0]);
}

function renderAwardExchanges(p, exchanges) {
  const keys = Object.keys(AWARD_EXCHANGES);
  const selected = new Set(exchanges.filter(key => p[key] === true));
  const available = keys.some(awardStoreReady);
  const rows = store => keys.filter(key => key.startsWith(store + "_")).map(key =>
    checkRow(key, AWARD_EXCHANGES[key], selected.has(key), "", !awardStoreReady(key))).join("");
  return `<details class="awardMonthly"${exchanges.length ? " open" : ""}>
    <summary>月度兑换 <span id="awardExchangeCount">${selected.size} / ${keys.length} 项</span></summary>
    <p class="awardWarning">消耗凭证，不预留余额。仅限手动确认。相同配置和账号下，本月已收到完成回执的相同商店选项会跳过。</p>
    ${keys.every(awardStoreReady) ? "" : "<small>灰色选项需要 MaaCore v6.24.0 及对应商店资源，请更新后刷新。</small>"}
    ${available || exchanges.length ? `<button type="button" id="awardClearExchanges" data-award-action="clear-exchanges"${exchanges.length ? "" : " disabled"}>清除月度兑换设置</button>` : ""}
    <fieldset><legend>绿票</legend>${rows("green")}
      <small>二层每月需先买空一层才能解锁。只选二层不会代买一层。</small></fieldset>
    <fieldset><legend>黄票</legend>${rows("yellow")}
      <small>全套寻访凭证需 258 张，单抽已售罄时需 190 张。模组每个 20 张，每月最多 4 个。同时勾选时先买空寻访凭证，再换模组。</small></fieldset>
    <fieldset><legend>红票</legend>${rows("red")}<small>在余额范围内尽量兑换，每月最多 4 个。</small></fieldset>
  </details>`;
}

function awardView(p = {}) {
  const flags = {};
  const invalidParams = !p || typeof p !== "object" || Array.isArray(p);
  if (invalidParams) p = {};
  let invalid = invalidParams, conflict = false;
  for (const [id, key] of AWARD_FIELDS) {
    const core = Object.hasOwn(p, key), web = Object.hasOwn(p, id);
    const value = core ? p[key] : web ? p[id] : !invalidParams && id === "daily";
    flags[id] = value === true;
    if (typeof value !== "boolean") invalid = true;
    if (core && web && p[key] !== p[id]) conflict = true;
  }
  const notices = [];
  const exchanges = awardExchangeKeys(p);
  const unavailable = exchanges.filter(key => p[key] !== true || !awardStoreReady(key));
  if (unavailable.length) {
    notices.push("以下月度兑换设置无效或缺少支持，请清除或停用本任务。" +
      unavailable.map(key => AWARD_EXCHANGES[key]).join("、") + "。");
  }
  if (invalid) notices.push("奖励开关格式有误，无效项按关闭显示。请重新选择并核对。");
  if (conflict) notices.push("旧配置的开关不一致，按核心设置显示。仅同步你修改的选项。");
  const enabled = Object.hasOwn(p, "enable") ? p.enable : true;
  if (typeof enabled !== "boolean") notices.push("任务总开关无效，请修复配置后再运行。");
  const count = Object.values(flags).filter(Boolean).length;
  const monthly = exchanges.filter(key => p[key] === true).length;
  const summary = `${enabled === false ? "核心任务已停用 · " : ""}已选 ${count} / 7 项` +
    (monthly ? ` · 月度兑换 ${monthly} 项` : "");
  // 即使核心键显式关闭，旧的 free_gacha 仍可能触发定时保护。
  const canCancel = ["free_gacha", "recruit"].some(key => Object.hasOwn(p, key) && p[key] !== false);
  if (canCancel && !flags.free_gacha) notices.push("旧的单抽设置可能阻止定时运行，请点「取消免费单抽」清除。");
  return { flags, count, summary, canCancel, exchanges, monthly, warning: notices.join("") };
}

function renderAwardGeneral(p) {
  const { flags, count, summary, canCancel, exchanges, monthly, warning } = awardView(p);
  const row = ([id, , title, note]) => checkRow(id, `<span>${title}<small>${note}</small></span>`, flags[id]);
  return `
    <div class="maaParams wideForm awardForm">
      <div class="awardOverview">
        <strong id="awardSummary" role="status">${summary}</strong>
        <div class="awardActions">
          <button type="button" id="awardDailyOnly" data-award-action="daily-only">仅日周</button>
          <button type="button" id="awardCancelGacha" data-award-action="cancel-gacha"${canCancel ? "" : " disabled"}>取消免费单抽</button>
        </div>
      </div>
      <p class="awardWarning" id="awardInvalidWarning" role="status"${warning ? "" : " hidden"}>${warning}</p>
      <p class="awardWarning" id="awardEmptyWarning" role="status"${count || monthly ? " hidden" : ""}>未选择任何奖励。启用任务前请至少勾选一项。</p>
      <fieldset><legend>日常领取</legend>${AWARD_FIELDS.slice(0, 2).map(row).join("")}</fieldset>
      <fieldset><legend>限定寻访</legend>
        ${row(AWARD_FIELDS[2])}
        <p class="awardWarning" id="awardGachaWarning" role="alert"${flags.free_gacha ? "" : " hidden"}>识别错误可能消耗寻访资源。保存不等于授权，运行时须手动确认，禁止定时和远控执行。</p>
      </fieldset>
      <fieldset><legend>限时活动</legend>${AWARD_FIELDS.slice(3).map(row).join("")}</fieldset>
      ${renderAwardExchanges(p, exchanges)}
    </div>`;
}

function awardEditable(control) {
  return !!control && !control.disabled && control.isConnected !== false && $(control.id) === control &&
    selectedTask()?.type === "Award" && !isProfileEditingLocked() && state.settingMode !== "advanced" &&
    (!state.currentView || state.currentView === "basement");
}

// 仅给当前控件的下一次表单收集放行。不能通过改名、切换任务或自动保存绕过开关警告。
const awardEditChecks = new WeakMap();

function confirmAwardChange(input) {
  if (!input) return false;
  if (Object.hasOwn(AWARD_EXCHANGES, input.id)) {
    if (!awardEditable(input) || !awardStoreReady(input.id)) return false;
    const task = selectedTask(), params = task.params;
    awardEditChecks.set(input, previous => previous === params && awardEditable(input) && selectedTask() === task);
    return true;
  }
  if (input.id !== "free_gacha") return true;
  awardEditChecks.delete(input);
  if (!awardEditable(input) || typeof input.checked !== "boolean") return false;
  const task = selectedTask(), { id, params } = task, profile = state.profile;
  if (!input.checked || awardView(params).flags.free_gacha) return true;
  input.checked = false;
  const current = () => awardEditable(input) && state.profile === profile && selectedTask() === task &&
    task.id === id && task.params === params;
  try {
    const answer = window.prompt("要开启限定池每日免费单抽吗？\n请核实活动和免费次数。识别错误可能消耗寻访资源。\n" +
      "仅保存设置，不授权执行。运行时仍须手动确认，禁止定时和远控。\n输入「开启单抽」确认，留空或取消则不修改。", "");
    if (answer !== "开启单抽" || !current()) return false;
  } catch {
    return false;
  }
  input.checked = true;
  awardEditChecks.set(input, previous => previous === params && current());
  return true;
}

function awardPatch(previous, flags) {
  const patch = {};
  for (const [id, key] of AWARD_FIELDS) {
    if (!Object.hasOwn(flags, id)) continue;
    patch[id] = flags[id];
    if (Object.hasOwn(previous ?? {}, key)) patch[key] = flags[id];
  }
  return patch;
}

function collectAwardParams(previous = {}) {
  // 编辑器总会传入原参数。改名等无关编辑不能清理旧值，从而意外解除保护。
  const snapshot = arguments.length === 0;
  const before = awardView(previous).flags;
  const flags = {};
  for (const [id] of AWARD_FIELDS) {
    const input = $(id);
    if (!input || input.disabled || input.isConnected === false) continue;
    if (typeof input.checked !== "boolean") throw new Error("奖励开关无效，请重新选择。");
    if (!snapshot && id === "free_gacha") {
      const confirmed = awardEditChecks.get(input);
      awardEditChecks.delete(input);
      if (input.checked && !before.free_gacha && !confirmed?.(previous)) {
        throw new Error("请先确认每日免费单抽设置。");
      }
    }
    if (snapshot || input.checked !== before[id]) flags[id] = input.checked;
  }
  const patch = awardPatch(previous, flags);
  for (const key of Object.keys(AWARD_EXCHANGES)) {
    const input = $(key);
    if (!input || input.disabled || input.isConnected === false || !awardStoreReady(key)) continue;
    const checked = input.checked === true;
    if (!snapshot) {
      const edited = awardEditChecks.get(input);
      awardEditChecks.delete(input);
      if (checked === (previous?.[key] === true)) continue;
      if (!edited?.(previous)) throw new Error("请在月度兑换中逐项选择。");
    }
    patch[key] = checked;
  }
  return patch;
}

function syncAwardForm(p) {
  const { flags, count, summary, canCancel, exchanges, monthly, warning } = awardView(p);
  if ($("awardSummary")) $("awardSummary").textContent = summary;
  if ($("awardEmptyWarning")) $("awardEmptyWarning").hidden = count + monthly > 0;
  if ($("awardClearExchanges")) $("awardClearExchanges").disabled = exchanges.length === 0;
  if ($("awardExchangeCount")) $("awardExchangeCount").textContent = `${monthly} / ${Object.keys(AWARD_EXCHANGES).length} 项`;
  if ($("awardGachaWarning")) $("awardGachaWarning").hidden = !flags.free_gacha;
  if ($("awardCancelGacha")) $("awardCancelGacha").disabled = !canCancel;
  if ($("awardInvalidWarning")) {
    $("awardInvalidWarning").textContent = warning;
    $("awardInvalidWarning").hidden = !warning;
  }
}

function editAward(button) {
  if (!awardEditable(button)) return;
  const action = button.dataset?.awardAction;
  if (!["daily-only", "cancel-gacha", "clear-exchanges"].includes(action)) return;
  const task = selectedTask();
  try {
    collectTaskForm();
  } catch (error) {
    renderEditor();
    showError(error);
    return;
  }
  if (!awardEditable(button) || selectedTask() !== task) return;
  const flags = action === "daily-only" ? Object.fromEntries(AWARD_FIELDS.map(([id]) => [id, id === "daily"]))
    : action === "cancel-gacha" ? { free_gacha: false } : {};
  const patch = awardPatch(task.params, flags);
  if (action !== "cancel-gacha") {
    for (const key of awardExchangeKeys(task.params)) patch[key] = false;
  }
  if (Object.keys(patch).every(key => task.params?.[key] === patch[key])) return;
  task.params = { ...task.params, ...patch };
  renderEditor();
  scheduleSave();
  $(action === "cancel-gacha" ? "free_gacha" : "awardDailyOnly")?.focus();
}
