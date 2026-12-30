// Only /execution/state supplies evidence. Tool display arrays and imported rows are never inputs to plans.
const reviewLimit = 1024 * 1024;
const reviewFields = {elite: [0, 2], level: [1, 90], potential: [1, 6], rarity: [1, 6]};
const reviewNumber = (n, min, max) => Number.isInteger(n) && n >= min && n <= max;
const reviewObject = value => value !== null && typeof value === "object" && !Array.isArray(value);
const reviewId = id => typeof id === "string" && /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$/.test(id);
let recognitionReview = null;

function resetRecognitionReview() {
  recognitionReview = null;
}

function reviewScope(data) {
  if (!state.profile?.name || !toolsReady() || !toolsIdentity || data?.identity !== toolsIdentity ||
      !profileSession?.tag || profileSession.name !== state.profile.name || profileSession.pending ||
      profileSession.conflict || profileSession.savedVersion !== profileEditVersion) return "";
  return JSON.stringify([currentToolsScope(), toolsIdentity, profileSession.tag, profileEditVersion]);
}

function reviewTime(value) {
  if (typeof value !== "string" || !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)$/.test(value) ||
      !Number.isFinite(Date.parse(value))) return "";
  return new Date(value).toLocaleString();
}

// Match read_inventory in fight_targets.py: a delta without a baseline is not stock.
function reviewInventory(inv) {
  const items = new Map();
  const time = reviewTime(inv?.updated_at);
  const missing = inv?.unscanned_items === undefined ? [] : inv.unscanned_items;
  const unsettled = [inv?.uncertain_drops, inv?.pending_batch].some(flag => flag !== undefined && flag !== false);
  if (inv?.trusted !== true || !time || unsettled || !reviewObject(inv.items) ||
      !Array.isArray(missing) || missing.some(id => typeof id !== "string")) {
    return {items, note: inv ? "库存未确认或结算未完成，请重新识别" : "仓库未识别"};
  }
  const skip = new Set(missing);
  for (const [id, count] of Object.entries(inv.items)) {
    if (reviewId(id) && !skip.has(id) && reviewNumber(count, 0, 2147483647)) items.set(id, count);
  }
  return {items, note: `仓库识别于 ${time}，含后续已确认掉落`};
}

function reviewRoster(box) {
  const operators = new Map(), names = new Map(), nameById = new Map();
  const empty = {operators: new Map(), names: new Map(), note: "干员未识别或记录不完整"};
  const time = reviewTime(box?.synced_at);
  if (!time || !Array.isArray(box.own) || !box.own.length || !Array.isArray(box.not_own) ||
      box.own.length + box.not_own.length > 4096) return empty;
  for (const own of [true, false]) {
    for (const op of own ? box.own : box.not_own) {
      if (!reviewId(op?.id) || operators.has(op.id) || op.own !== own ||
          typeof op.name !== "string" || !op.name.trim()) return empty;
      const row = {id:op.id, own};
      for (const [key, range] of Object.entries(reviewFields)) {
        if ((own || key === "rarity") && reviewNumber(op[key], ...range)) row[key] = op[key];
      }
      operators.set(op.id, row);
      // Keep identity checks separate from the fields allowed in anonymous exports.
      nameById.set(op.id, op.name);
      names.set(op.name, names.has(op.name) ? null : row);
    }
  }
  return {operators, names, nameById, note:`干员识别于 ${time}`};
}

function reviewStockTarget(row, convert, items, labels, totals) {
  const id = typeof row?.item_id === "string" ? row.item_id.trim() : Number.isSafeInteger(row?.item_id) ? String(row.item_id) : "";
  if (!inventoryItem(id) || !reviewNumber(row.quantity, 1, inventoryQuantityLimit(id))) return "库存目标格式异常，仍需复核";
  const count = items.get(id);
  let status = "库存未知（未确认或未扫描）";
  if (count !== undefined) {
    const conversion = convert !== false && convert !== undefined && /^32[1-8]2$/.test(id);
    const total = totals?.[id];
    if (conversion && (convert !== true || total?.raw !== count || !Number.isSafeInteger(total.current) || total.current < count)) {
      status = `原库存 ${count}，双芯片折算待核，请查看库存预览`;
    } else {
      const current = conversion ? total.current : count;
      const source = conversion ? `库存 ${current}（原有 ${count} + 折算 ${current - count}）` : `库存 ${current}`;
      status = `${source}，${current >= row.quantity ? "已达到" : `还缺 ${row.quantity - current}`}`;
    }
  }
  return `${labels.get(id) || id} · 目标 ${row.quantity} · ${status}`;
}

function reviewMasterySlot(receipt, slot) {
  if (!receipt) return {};
  const valid = levels => Array.isArray(levels) && levels.length === 3 &&
    levels.every(n => reviewNumber(n, 0, 3)) && levels[slot] > 0;
  // Older ledgers merged starts into skill_mastery. A later elite or skill
  // receipt must never promote that aggregate to proof of completed training.
  const actions = Array.isArray(receipt.actions) ? receipt.actions.slice(-30) : [];
  for (const action of actions.reverse()) {
    if (action?.name !== receipt.name || action.role !== receipt.role || action.result !== "Success") continue;
    const levels = action.training_mastery ?? action.skill_mastery;
    if (!valid(levels)) continue;
    if (action.result_detail === "AlreadySatisfied" && !Object.hasOwn(action, "training_mastery")) {
      return {level:levels[slot]};
    }
    if (action.result_detail === "PrerequisiteTraining") return {note:`已启动前置专精 ${levels[slot]}`};
    if (action.result_detail === "Completed") return {note:`已启动训练 ${levels[slot]}`};
    return {note:"训练状态未知"};
  }
  return valid(receipt.skill_mastery) ? {note:"仅有历史汇总，训练状态未知"} : {};
}

function reviewPlan(plan, plans, operators, roster, progress, forms) {
  const issue = progressionError(plan, plans.filter(other => other !== plan), operators);
  if (issue) return {text:`培养目标仍需复核：${issue}`};
  const name = plan.name.trim();
  const catalog = operators.filter(op => op.name === name);
  const role = plan.role || (catalog.length === 1 ? catalog[0].role : "");
  let op;
  if (forms) {
    // One exact form in this client's resources and in the confirmed scan.
    // An unscanned form cannot inherit a different form's level or ownership.
    const matches = catalog.filter(entry => entry.role === role);
    const form = matches[0];
    if (matches.length === 1 && forms.get(form.id) === form && roster.nameById?.get(form.id) === name) {
      op = roster.operators.get(form.id);
    }
  } else {
    const ambiguous = catalog.length > 1 || (plan.role && !catalog.length) ||
      plans.some(other => other !== plan && typeof other?.name === "string" && other.name.trim() === name);
    if (!ambiguous) op = roster.names.get(name);
  }
  const ownership = !roster.operators.size ? "未识别" : !op ? "归属未知" : op.own ? "已拥有" : "未拥有";
  const receipts = progress.filter(r => r?.name === name && (!role || r.role === role) &&
    r.role && progressionRole(r.role) && reviewTime(r.updated_at));
  const receipt = receipts.length === 1 ? receipts[0] : null;
  // Never promote a result label, a failed action or a zero-filled mastery slot to evidence.
  const success = receipt?.result === "Success" &&
    (receipt.result_detail == null || ["AlreadySatisfied", "Completed", "PrerequisiteTraining"].includes(receipt.result_detail)) ? receipt : null;
  const evidence = [];
  function compare(label, goal, scanned, recorded, note) {
    if (!goal) return;
    const values = [];
    if (scanned !== undefined) values.push(`识别 ${scanned}`);
    if (recorded !== undefined) values.push(`回执 ${recorded}`);
    const reached = values.length && op?.own !== false && [scanned, recorded].every(n => n === undefined || n >= goal);
    evidence.push(`${label}：${values.join(" / ") || note || "未知"}，${reached ? "已达到" : "仍需复核"}`);
    return Boolean(reached);
  }
  const remaining = {name, role};
  if (plan.elite && !compare("精英化", plan.elite, op?.elite,
      reviewNumber(success?.elite, 1, 2) ? success.elite : undefined)) remaining.elite = plan.elite;
  if (plan.skill_level && !compare("技能等级", plan.skill_level, undefined,
      reviewNumber(success?.skill_level, 2, 7) ? success.skill_level : undefined)) remaining.skill_level = plan.skill_level;
  const mastery = plan.skill_mastery?.map((n, i) => {
    const slot = reviewMasterySlot(success, i);
    return compare(`技能 ${i + 1} 专精`, n, undefined, slot.level, slot.note) ? 0 : n;
  });
  if (mastery?.some(Boolean)) remaining.skill_mastery = mastery;
  const stamp = receipt ? ` · 本地回执 ${reviewTime(receipt.updated_at)}${success ? "" : "（未成功）"}` : "";
  const text = `${progressionSummary(plan)} · ${ownership}${stamp}\n${evidence.join("；")}`;
  return {text, remaining:remaining.elite || remaining.skill_level || remaining.skill_mastery ? remaining : null};
}

function reviewGrowthTask(plans, data, roster) {
  const operators = progressionOperators();
  const forms = operators.some(o => Object.hasOwn(o, "id")) ? operCatalogue() : null;
  const progress = reviewObject(data.progress) ? Object.values(data.progress) : [];
  const rows = plans.map(plan => reviewPlan(plan, plans, operators, roster, progress, forms));
  // Never silently drop an unrecognised row, or generate plans using a fallback client's catalogue.
  if (data.ledger_available === false || !operators.length || !UI_OPTIONS?.by_client?.[activeClientType()]?.operators ||
      rows.some(row => row.remaining === undefined)) return {rows};
  const remaining = rows.map(row => row.remaining).filter(Boolean);
  if (!remaining.length) return {rows, remaining};
  try {
    const text = progressionExport(remaining, operators);
    // A valid Chinese name can also be another operator's translation. Check
    // the actual clipboard import path before offering a reusable plan.
    if (JSON.stringify(parseProgressionBatch(text, [], operators)) !== JSON.stringify(remaining)) return {rows};
    return {rows, remaining, text};
  } catch { return {rows}; }
}

function reviewTargets(data, roster, stock, panel) {
  const groups = [];
  panel.copies = new Map();
  const list = rows => `<ul>${rows.map(text => `<li>${escapeHtml(text)}</li>`).join("")}</ul>`;
  const labels = new Map(dropOptions().map(normalizeOption).map(o => [o.value, o.label]));
  for (const [index, task] of (state.profile.tasks || []).entries()) {
    const params = task?.params || {};
    const plans = task?.type === "OperProgress";
    if (!plans && task?.type !== "DepotMaintain") continue;
    const targets = plans ? params.plans : params.targets;
    const prefix = task.enabled === false || params.enable === false ? "已停用 · " : "";
    if (!Array.isArray(targets)) {
      if (targets !== undefined) groups.push("<p>目标列表异常，仍需复核</p>");
      continue;
    }
    if (!targets.length) continue;
    if (!plans) {
      groups.push(list(targets.map(target => prefix + reviewStockTarget(target, params.count_dual_chips,
        stock.items, labels, data.chip_totals))));
      continue;
    }
    const {rows, remaining, text} = reviewGrowthTask(targets, data, roster);
    groups.push(`<h4>${prefix}队列第 ${index + 1} 项 · 干员培养</h4>`, list(rows.map(row => row.text)));
    if (!remaining) {
      groups.push("<p>请核对计划、当前区服目录和执行记录，暂不能生成剩余计划。</p>");
    } else if (!remaining.length) {
      groups.push("<p>按当前记录，所有培养目标均已达到。原计划保持不变。</p>");
    } else {
      panel.copies.set(index, text);
      groups.push(`<details class="reviewRemaining"><summary>剩余培养计划 · ${remaining.length} / ${targets.length} 行</summary>
        ${list(remaining.map(progressionSummary))}
        <p>仅移除已达到的目标。训练已启动的技能仍列出，请在训练结束后核对。复制不改变原任务。</p>
        <div class="reviewActions"><button type="button" data-review-action="remaining" data-review-index="${index}">复制剩余计划 JSON</button></div>
        <p role="status" data-remaining-status></p></details>`);
    }
  }
  return groups.join("") || "<p>暂无已保存的培养或库存保持目标。</p>";
}

// Fixed, symmetric JSON schema. Never serialize raw records, names, timestamps, or imported content.
function reviewExport(stock, roster) {
  if (!stock.items.size && !roster.operators.size) return "";
  const items = Array.from(stock.items, ([id, count]) => ({id, count}));
  const text = JSON.stringify({format:"maa-recognition-v1", items, operators:[...roster.operators.values()]});
  return text.length <= reviewLimit ? text : ""; // all allowed characters are ASCII
}

function reviewParse(text) {
  const file = JSON.parse(text);
  // JSON.parse silently takes the last duplicate member. A comparison should
  // reject ambiguous counts instead, including escaped spellings of a key.
  const objects = [];
  for (const match of text.matchAll(/"(?:[^"\\]|\\.)*"(\s*:)?|[{}]/g)) {
    if (match[0] === "{") objects.push(new Set());
    else if (match[0] === "}") objects.pop();
    else if (match[1]) {
      const key = JSON.parse(match[0].slice(0, -match[1].length));
      const keys = objects.at(-1);
      if (keys.has(key)) throw new Error();
      keys.add(key);
    }
  }
  const only = (row, keys) => reviewObject(row) && Object.keys(row).every(key => keys.includes(key));
  if (!only(file, ["format", "items", "operators"]) || file.format !== "maa-recognition-v1" ||
      !Array.isArray(file.items) || !Array.isArray(file.operators) || file.operators.length > 4096 ||
      (!file.items.length && !file.operators.length)) throw new Error();
  const items = new Map(), operators = new Map();
  for (const item of file.items) {
    if (!only(item, ["id", "count"]) || !reviewId(item.id) || items.has(item.id) ||
        !reviewNumber(item.count, 0, 2147483647)) throw new Error();
    items.set(item.id, item.count);
  }
  for (const op of file.operators) {
    if (!only(op, ["id", "own", ...Object.keys(reviewFields)]) || !reviewId(op.id) ||
        operators.has(op.id) || typeof op.own !== "boolean") throw new Error();
    for (const [key, range] of Object.entries(reviewFields)) {
      if (key in op && ((!op.own && key !== "rarity") || !reviewNumber(op[key], ...range))) throw new Error();
    }
    operators.set(op.id, op);
  }
  if (operators.size && ![...operators.values()].some(op => op.own)) throw new Error();
  return {items, operators};
}

function reviewDiff(file, stock, roster) {
  if (!file) return "";
  const changes = [];
  const describe = op => `${op.own ? "拥有" : "未拥有"} · 星级 ${op.rarity ?? "?"}` +
    (op.own ? ` · 精英 ${op.elite ?? "?"} · 等级 ${op.level ?? "?"} · 潜能 ${op.potential ?? "?"}` : "");
  function compare(label, local, current, format) {
    for (const id of new Set([...local.keys(), ...current.keys()])) {
      const left = local.has(id) ? format(local.get(id)) : "未收录";
      const right = current.has(id) ? format(current.get(id)) : "未收录";
      if (left !== right) changes.push(`${label} ${id}：${left} → ${right}`);
    }
  }
  compare("材料", file.items, stock.items, String);
  compare("干员", file.operators, roster.operators, describe);
  return `<div data-review-diff><strong>本地文件 → 当前记录 · ${changes.length} 项差异</strong>
    <p>文件含 ${file.items.size} 种材料、${file.operators.size} 名干员。来源未经验证，未收录不代表 0 或未拥有，? 表示未知。${changes.length > 100 ? "仅列前 100 项。" : ""}</p>
    <ul>${changes.slice(0, 100).map(line => `<li>${escapeHtml(line)}</li>`).join("")}</ul></div>`;
}

function renderRecognitionReview(data) {
  const scope = reviewScope(data);
  if (!scope) {
    resetRecognitionReview();
    return '<section class="recognitionReview"><h3>识别与计划对照</h3><p>请保存当前配置并刷新记录，确认身份后再对照。</p></section>';
  }
  if (recognitionReview?.scope !== scope || recognitionReview.data !== data || recognitionReview.session !== profileSession) {
    recognitionReview = {scope, data, session:profileSession, file:null, read:0, status:""};
  }
  const panel = recognitionReview;
  const stock = reviewInventory(data.inventory), roster = reviewRoster(data.operbox);
  const text = reviewExport(stock, roster);
  return `<section class="recognitionReview"><h3>识别与计划对照</h3>
    <p>${escapeHtml(`${roster.note}；${stock.note}。`)}仅对照历史记录，回执不代表游戏实时状态。</p>
    ${reviewTargets(data, roster, stock, panel)}
    <h4>识别快照 · JSON</h4>
    <p>仅导出当前确认的 ${stock.items.size} 种材料（ID、数量）和 ${roster.operators.size} 名干员（ID、拥有状态、已知星级、精英化、等级、潜能）。不含身份、名称或回执，分享仍可能暴露养成情况。${text ? "" : "无可导出数据或超过大小限制。"}</p>
    <div class="reviewActions"><button type="button" data-review-action="export" ${text ? "" : "disabled"}>导出识别 JSON</button>
      <label>临时对照（本页格式，最多 1 MiB）<input type="file" data-review-file accept=".json,application/json"></label>
      <button type="button" data-review-action="clear">清空临时对照</button></div>
    <p>仅在本页读取，不上传、不保存，不修改任务或记录。刷新记录或离开本页后清空。</p>
    <p role="status" data-review-status>${escapeHtml(panel.status)}</p>${reviewDiff(panel.file, stock, roster)}</section>`;
}

function reviewCurrent(panel, data) {
  return panel && panel === recognitionReview && panel.data === data && panel.scope === reviewScope(data) &&
    panel.session === profileSession && state.currentView === "tools" && TOOLS_STATE.tab === 6;
}

function reviewRefresh() {
  const scroll = document.querySelector(".recognitionReview")?.closest(".toolsScroll")?.scrollTop;
  renderToolsView();
  const host = document.querySelector(".recognitionReview")?.closest(".toolsScroll");
  if (host && scroll !== undefined) host.scrollTop = scroll;
}

function onRecognitionReviewClick(event, data) {
  const button = event.target.closest("[data-review-action]");
  if (!button) return false;
  const panel = recognitionReview;
  if (!button.isConnected || !reviewCurrent(panel, data)) return true;
  if (button.dataset.reviewAction === "remaining") {
    const index = Number(button.dataset.reviewIndex);
    const task = state.profile.tasks?.[index];
    const plans = task?.params?.plans;
    const status = button.closest(".reviewRemaining")?.querySelector("[data-remaining-status]");
    if (!status || button.disabled) return true;
    const text = task?.type === "OperProgress" && Array.isArray(plans) &&
      reviewGrowthTask(plans, data, reviewRoster(data.operbox)).text;
    if (!text || panel.copies.get(index) !== text) {
      status.textContent = "记录或计划已变化，请刷新后核对。";
      return true;
    }
    button.disabled = true;
    const finish = ok => {
      if (!button.isConnected || !reviewCurrent(panel, data)) return;
      button.disabled = false;
      status.textContent = ok ? "已复制，可在空白培养任务中粘贴并预览。" : "复制失败，请检查剪贴板权限。";
    };
    copyTextToClipboard(text).then(finish, () => finish(false));
  } else if (button.dataset.reviewAction === "clear") {
    ++panel.read;
    panel.file = null;
    panel.status = "已清空临时对照。";
    reviewRefresh();
  } else if (button.dataset.reviewAction === "export") {
    const text = reviewExport(reviewInventory(data.inventory), reviewRoster(data.operbox));
    if (!text) return true;
    const link = document.createElement("a");
    const url = URL.createObjectURL(new Blob([text], {type:"application/json"}));
    link.download = "maa-recognition-v1.json";
    link.href = url;
    try { link.click(); } finally { setTimeout(() => URL.revokeObjectURL(url), 1000); }
  }
  return true;
}

function onRecognitionReviewChange(event, data) {
  const input = event.target;
  if (input.dataset.reviewFile === undefined) return false;
  const panel = recognitionReview;
  const file = input.files?.[0];
  input.value = "";
  if (!file || !input.isConnected || !reviewCurrent(panel, data)) return true;
  const read = ++panel.read;
  panel.file = null;
  panel.status = "正在读取本地文件…";
  reviewRefresh();
  async function load() {
    if (!/\.json$/i.test(file.name) || !reviewNumber(file.size, 1, reviewLimit)) throw new Error();
    const text = await file.text();
    if (text.length > reviewLimit) throw new Error();
    return reviewParse(text);
  }
  function finish(result) {
    if (panel.read !== read || !reviewCurrent(panel, data)) return;
    panel.file = result;
    panel.status = result ? "已读取本地文件，仅作临时对照。" : "读取失败，请选择本页导出的 JSON 文件（最多 1 MiB）。";
    reviewRefresh();
  }
  load().then(finish, () => finish(null));
  return true;
}
