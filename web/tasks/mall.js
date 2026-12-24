// id 默认就是 Web 保存字段。preferred 在 mapper 中优先于它，legacy 则只在它缺失时生效。
const MALL_SWITCHES = [
  { id: "visit_friends", fallback: true },
  { id: "paramVisitOnce", key: "visit_once", preferred: "visit_friends_once", parent: "visit_friends" },
  { id: "credit_fight" },
  { id: "credit_fight_once", legacy: "mall_fight_once", parent: "credit_fight" },
  { id: "shopping", fallback: true },
  { id: "exclude_operators", parent: "shopping" },
  { id: "overflow_blacklist", preferred: "force_shopping_if_credit_full", parent: "shopping" },
  { id: "discount_only", preferred: "only_buy_discount", parent: "shopping" },
  { id: "stop_if_low", preferred: "reserve_max_credit", parent: "shopping" }
];
const MALL_LISTS = { buy_first: "paramBuyFirst", blacklist: "paramBlacklist" };

// 与 Python str.strip() 对齐：保留内部空格，不把 BOM 当作空白。
function mallTrim(text) {
  const space = /[\p{White_Space}\x1c-\x1f]/u;
  let start = 0, end = text.length;
  while (start < end && space.test(text[start])) start++;
  while (end > start && space.test(text[end - 1])) end--;
  return text.slice(start, end);
}

function mallSettings(p) {
  const invalid = [], flags = {};
  for (const { id, key = id, preferred, legacy, fallback = false } of MALL_SWITCHES) {
    const source = [preferred, key, legacy].find(name => name && Object.hasOwn(p, name));
    const value = source ? p[source] : fallback;
    if (typeof value !== "boolean") invalid.push(source);
    flags[id] = value === true;
  }
  const index = Object.hasOwn(p, "formation_index") ? p.formation_index : Object.hasOwn(p, "select_formation") ? p.select_formation : 0;
  const number = typeof index === "string" ? mallTrim(index) : typeof index === "number" ? String(index) : "";
  const formation = /^0*[0-4]$/.test(number) ? number.slice(-1) : "";
  const warnings = [];
  if (invalid.length) warnings.push(`开关 ${invalid.join("、")} 不是布尔值，暂显示为未勾选，原值未改。`);
  if (!formation) warnings.push("原编队无效，请在高级设置中选择 0–4。");
  return { ...flags, formation, warning: warnings.join(" ") };
}

// 只有旧字符串按中英文逗号、分号拆分。数组中的分隔符属于商品名，不能在下一次编辑时拆开。
function mallList(raw = []) {
  const values = typeof raw === "string" ? raw.split(/[;,；，]/) : raw;
  const valid = Array.isArray(values) && values.every(item => typeof item === "string");
  const items = valid ? values.map(mallTrim).filter(Boolean) : [];
  let error = "";
  if (!valid) error = "清单须为文本或字符串数组。";
  else if (items.length > 100 || items.some(item => [...item].length > 64)) error = "每份清单最多 100 项，每项最多 64 个字符。";
  else if (items.some(item => /[\x00-\x1f\x7f-\x9f\ud800-\udfff]/u.test(item))) error = "清单含控制字符或无效字符。";
  // 非法旧值也按原文展示，不用空白输入框覆盖。特殊数组可显式编辑为另一个 JSON 数组。
  const json = !valid || items.some(item => /[;,；，\x00-\x1f\x7f-\x9f\ud800-\udfff]/u.test(item));
  const text = json ? JSON.stringify(valid ? items : raw) : items.join(";");
  return { items: error ? [] : items, text, json, error };
}

function mallOperators() {
  const client = activeClientType();
  const options = UI_OPTIONS?.by_client ? UI_OPTIONS.by_client[client] :
    UI_OPTIONS?.resource?.default_client === client ? UI_OPTIONS : null;
  const names = options?.mall?.operators;
  return Array.isArray(names) && names.every(name => typeof name === "string" && name.trim()) ? names : [];
}

function mallPlan(p) {
  const settings = mallSettings(p);
  const buy = mallList(p.buy_first), blacklist = mallList(p.blacklist), operators = mallOperators();
  const blocked = settings.exclude_operators ? [...blacklist.items, ...operators] : blacklist.items;
  const conflicts = new Map();
  for (const item of buy.items) {
    const match = blocked.find(name => name.includes(item) || item.includes(name));
    if (match) conflicts.set(item, match);
  }
  return { ...settings, buy_first: buy, blacklist, operators, conflicts };
}

function mallSummary(plan) {
  if (!plan.shopping) return "购物已关闭：仍会进入信用交易所（MallBegin），但不会购买商品。";
  if (plan.buy_first.error || plan.blacklist.error) return "购物清单无效，请在高级设置中修复。";
  const steps = [plan.buy_first.items.length && "优先", "普通", plan.overflow_blacklist && "溢出"].filter(Boolean);
  return `购物顺序：${steps.join(" → ")}。` + (steps.length > 1 ? "优先和溢出不受黑名单、折扣和保留信用限制。" : "");
}

function renderMallGeneral(p) {
  const plan = mallPlan(p);
  return `<div class="maaParams wideForm mallForm">
    <p class="mallWarning" id="mallWarning" role="status">${plan.warning}</p>
    <div class="mallGroup">
      ${checkRow("visit_friends", "访问好友", plan.visit_friends)}
      ${checkRow("paramVisitOnce", "访问好友每日一次", plan.paramVisitOnce, "mallDaily", !plan.visit_friends)}
    </div>
    <div class="mallGroup">
      ${checkRow("credit_fight", "借助战打 OF-1，赚取次日信用", plan.credit_fight)}
      ${checkRow("credit_fight_once", "信用战斗每日一次", plan.credit_fight_once, "mallDaily", !plan.credit_fight)}
      <p class="mallNote" id="mallFightNote"${plan.credit_fight ? "" : " hidden"}>启用的理智作战可能使用「当前/上次」关卡时，会跳过 OF-1，以免更改上次关卡。</p>
    </div>
    <p class="mallNote">按区服 04:00 换日。好友访问完成和信用战斗三星结算分别记账，没收到对应成功回执时可重试。日限不影响购物。</p>
    ${checkRow("shopping", "信用交易所自动购物（消耗信用）", plan.shopping)}
    <p class="mallSummary" id="mallSummary" role="status">${mallSummary(plan)}</p>
    <p class="mallNote">在高级设置中调整编队和购物规则。会客室信息板收取信用、线索交流和赠送线索请在「基建换班」中设置。</p>
  </div>`;
}

function mallListPreview(plan, key) {
  const { items, json, error } = plan[key];
  const first = key === "buy_first";
  const format = json ? ' 此栏用 JSON 字符串数组，例：["A,B","C"]。填 [] 清空。' : "";
  const status = text => `<p class="${error ? "mallWarning" : "mallNote"}" id="${MALL_LISTS[key]}Status" role="status">${text}${format}</p>`;
  if (error) return status(`${error}原值未改，请修复。`);
  if (!items.length) return status(first ? "清单为空，跳过优先轮。" : "没有手动排除的商品。");
  const seen = new Set();
  const rows = items.map((item, index) => {
    const duplicate = seen.has(item) ? " · 重复" : "";
    seen.add(item);
    const conflict = first && plan.conflicts.get(item);
    const note = conflict ? ` · 与「${escapeHtmlFallback(conflict)}」冲突` : "";
    return `<li>${index + 1}. <bdi>${escapeHtmlFallback(item)}</bdi><span>${duplicate}${note}</span></li>`;
  });
  const action = (name, label) => `<button type="button" data-mall-action="${name}"${plan.shopping ? "" : " disabled"}>${label}</button>`;
  const repeats = items.length - seen.size, conflicts = first ? plan.conflicts.size : 0;
  const summary = [`${items.length} 项`, repeats && `${repeats} 项重复`, conflicts && `${conflicts} 个冲突词`].filter(Boolean).join(" · ");
  const dedupe = repeats ? action(first ? "dedupe-first" : "dedupe-blacklist", first ? "优先清单去重，顺序不变" : "黑名单去重，顺序不变") : "";
  const conflict = conflicts ? `<p class="mallWarning">优先轮仍可能买到黑名单商品。移除冲突词只会缩小优先清单，不会更改黑名单或关闭溢出购买。</p>
    ${action("remove-conflicts", "从优先清单移除冲突词")}` : "";
  return `${status(summary)}<ol class="mallItems" aria-label="${first ? "优先购买" : "手动黑名单"}顺序">${rows.join("")}</ol>${dedupe}${conflict}`;
}

function mallListField(plan, key, label) {
  const id = MALL_LISTS[key], list = plan[key];
  return `<label for="${id}">${label}</label>
    <input id="${id}" type="text" value="${escapeHtmlFallback(list.text)}" spellcheck="false" autocapitalize="off" data-mall-json="${list.json}"
      aria-describedby="mallListHelp ${id}Status" aria-invalid="${!!list.error}"${plan.shopping ? "" : " disabled"} />
    <div class="mallGroup" id="${id}Preview">${mallListPreview(plan, key)}</div>`;
}

function renderMallAdvanced(p, escapeHtml = escapeHtmlFallback) {
  const plan = mallPlan(p);
  const formations = [{ value: 0, label: "0 · 当前编队" }, 1, 2, 3, 4];
  if (!plan.formation) formations.unshift({ value: "", label: "请重新选择编队" });
  const names = plan.operators.length ? `本服干员：${plan.operators.map(escapeHtml).join("、")}。勾选后执行时去重合并，不写入手动清单。` :
    "本服干员名单未加载，无法预览相关冲突。";
  return `<div class="maaParams wideForm mallForm">
    <p class="mallWarning" id="mallWarning" role="status">${plan.warning}</p>
    <label>信用战斗编队${plan.credit_fight ? "" : "（常规中未开启作战）"}
      <select id="paramMallFormation"${plan.credit_fight ? "" : " disabled"}>${selectOptions(formations, plan.formation, escapeHtml)}</select>
    </label>
    ${plan.shopping ? "" : `<p class="mallSummary">${mallSummary(plan)}在常规设置中开启购物后可编辑。</p>`}
    <p class="mallNote" id="mallListHelp">按本服商品名子串匹配，区分大小写。用中英文逗号或分号分隔，保留名称内的空格。每栏最多 100 项，每项 64 个字符。</p>
    <section class="mallGroup" aria-labelledby="mallFirst">
      <strong class="sectionTitle" id="mallFirst">1 · 优先购买</strong>
      <p class="mallNote">先买清单匹配的商品，不受黑名单、折扣和保留信用限制。清单为空只跳过本轮。</p>
      ${mallListField(plan, "buy_first", "优先清单")}
    </section>
    <section class="mallGroup" aria-labelledby="mallNormal">
      <strong class="sectionTitle" id="mallNormal">2 · 普通购买</strong>
      ${mallListField(plan, "blacklist", "黑名单（移除条目可能扩大购买范围）")}
      ${checkRow("exclude_operators", "将本服干员加入黑名单", plan.exclude_operators, "", !plan.shopping)}
      <p class="mallNote">${names}</p>
      ${checkRow("discount_only", "只买折扣商品，未识别到折扣即停止", plan.discount_only, "", !plan.shopping)}
      ${checkRow("stop_if_low", "购买前信用 ≤ 300 时停止", plan.stop_if_low, "", !plan.shopping)}
      <p class="mallNote">只检查购买前的余额，最后一笔仍可能让信用低于 300。</p>
    </section>
    <section class="mallGroup" aria-labelledby="mallOverflow">
      <strong class="sectionTitle" id="mallOverflow">3 · 溢出购买</strong>
      ${checkRow("overflow_blacklist", "普通轮后信用 > 300 时继续购买", plan.overflow_blacklist, "", !plan.shopping)}
      <p class="mallWarning">溢出轮不受黑名单、折扣和保留信用限制，可能买到干员。每笔买后检查，信用 ≤ 300 时停止。</p>
    </section>
  </div>`;
}

function syncMallForm(p) {
  const plan = mallPlan(p);
  for (const { id, parent } of MALL_SWITCHES) {
    const field = $(id);
    if (!field) continue;
    field.checked = plan[id];
    if (parent) field.disabled = !plan[parent];
  }
  const formation = $("paramMallFormation");
  if (formation) {
    formation.disabled = !plan.credit_fight;
    formation.value = plan.formation;
  }
  if ($("mallFightNote")) $("mallFightNote").hidden = !plan.credit_fight;
  if ($("mallWarning")) $("mallWarning").textContent = plan.warning;
  if ($("mallSummary")) $("mallSummary").textContent = mallSummary(plan);
  for (const [key, id] of Object.entries(MALL_LISTS)) {
    const input = $(id), preview = $(`${id}Preview`);
    if (!input) continue;
    input.disabled = !plan.shopping;
    input.value = plan[key].text;
    input.setAttribute?.("data-mall-json", String(plan[key].json));
    input.setAttribute?.("aria-invalid", String(!!plan[key].error));
    const markup = mallListPreview(plan, key);
    if (preview && preview.innerHTML !== markup) preview.innerHTML = markup;
  }
}

function editMall(button) {
  const task = selectedTask();
  if (task?.type !== "Mall" || isProfileEditingLocked() || button.disabled || button.isConnected === false) return;
  if (state.settingMode !== "advanced" || (state.currentView && state.currentView !== "basement")) return;
  const action = button.dataset.mallAction;
  if (!["dedupe-first", "dedupe-blacklist", "remove-conflicts"].includes(action)) return;
  const plan = mallPlan(task.params);
  const key = action === "dedupe-blacklist" ? "blacklist" : "buy_first";
  const input = $(MALL_LISTS[key]), list = plan[key];
  if (!input || input.disabled || !plan.shopping || list.error || input.value !== list.text) return;
  const next = action === "remove-conflicts" ? list.items.filter(item => !plan.conflicts.has(item)) : [...new Set(list.items)];
  if (next.length === list.items.length) return;
  input.value = list.json ? JSON.stringify(next) : next.join(";");
  input.dispatchEvent(new Event("change", { bubbles: true }));
  $(MALL_LISTS[key])?.focus();
}

function collectMallParams(previous) {
  // 独立调用仍支持读取现有控件；任务编辑器传入旧参数，只返回当前面板的真实变更。
  const snapshot = previous === undefined;
  const old = previous ?? {}, settings = mallSettings(old), patch = {};
  for (const { id, key = id, preferred, legacy, parent } of MALL_SWITCHES) {
    const field = $(id);
    if (!field || field.disabled || typeof field.checked !== "boolean") continue;
    if (!snapshot && (field.checked === settings[id] || (parent && !(patch[parent] ?? settings[parent])))) continue;
    patch[key] = field.checked;
    const alias = preferred || legacy;
    if (alias && (key === "visit_once" || Object.hasOwn(old, alias))) patch[alias] = field.checked;
  }
  const formation = $("paramMallFormation");
  if (formation && !formation.disabled && (snapshot || settings.credit_fight) && (snapshot || formation.value !== settings.formation)) {
    if (!/^[0-4]$/.test(formation.value)) throw new Error("信用战斗编队须为 0–4 的整数。");
    patch.formation_index = Number(formation.value);
    if (Object.hasOwn(old, "select_formation")) patch.select_formation = patch.formation_index;
  }
  if (!snapshot && !settings.shopping) return patch;
  for (const [key, id] of Object.entries(MALL_LISTS)) {
    const field = $(id);
    if (!field || field.disabled || typeof field.value !== "string") continue;
    const before = mallList(old[key]);
    if (!snapshot && field.value === before.text) continue;
    let value = field.value;
    if (before.json || (snapshot && field.dataset?.mallJson === "true")) {
      try { value = JSON.parse(value); } catch { value = null; }
      if (!Array.isArray(value)) throw new Error("此栏请填写 JSON 字符串数组。清空请填 []。");
    }
    const next = mallList(value);
    if (next.error) throw new Error(next.error);
    if (snapshot || before.error || JSON.stringify(next.items) !== JSON.stringify(before.items)) patch[key] = next.items;
  }
  return patch;
}
