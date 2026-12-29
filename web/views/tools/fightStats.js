// Reports always come from the caller's scoped snapshot. Only a boolean
// chart preference is shared across browser sessions.
const FIGHT_COLLAPSE_KEY = "maa-web.fightChartCollapsed";
let fightChartCollapsed = typeof MaaStorage!=="undefined" && MaaStorage.get(FIGHT_COLLAPSE_KEY)==="true";
let fightChartPreview = false;
const fightPeriods = { day: "游戏日", week: "游戏周（周一开始）", month: "游戏月", year: "游戏年", all: "不分期" };
const fightPeriodTitles = { day: "作战日报", week: "作战周报", month: "作战月报", year: "作战年报", all: "期间汇总" };
const fightMetrics = { battles: "场次", rounds: "轮次", sanity: "理智", medicine: "药剂", expiring_medicine: "临期药", stone: "源石" };
let fightFilter, fightItem, fightHeatYear, fightHeatReturn, fightPage, fightByItem;
function resetFightStats() {
  fightByItem = false;
  fightChartPreview = false;
  fightPage = 0;
  fightHeatYear = "";
  fightHeatReturn = null;
  fightItem = "";
  fightFilter = { period: "day", from: "", to: "", stage: "" };
}
resetFightStats();

function validFightDay(day) {
  if (typeof day !== "string" || !/^\d{4}-\d\d-\d\d$/.test(day) || day.startsWith("0000")) return false;
  const date = new Date(day + "T00:00:00Z");
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === day;
}

function fightPeriodKey(day, period) {
  if (period === "all") return "筛选期间";
  if (period === "year") return day.slice(0, 4);
  if (period === "month") return day.slice(0, 7);
  if (period !== "week") return day;
  // UTC is used only for calendar arithmetic on an already server-adjusted game day.
  const date = new Date(day + "T00:00:00Z");
  date.setUTCDate(date.getUTCDate() - (date.getUTCDay() + 6) % 7);
  return date.toISOString().slice(0, 10);
}

function fightWindow(day, period, step, today) {
  if (!validFightDay(day) || !validFightDay(today) || ![-1,0,1].includes(step) ||
      !Object.hasOwn(fightPeriods,period) || period === "all") return null;
  const date = new Date(day+"T00:00:00Z");
  if (period === "year") date.setUTCFullYear(date.getUTCFullYear()+step,0,1);
  else if (period === "month") date.setUTCMonth(date.getUTCMonth()+step,1);
  else if (period === "week") date.setUTCDate(date.getUTCDate()-(date.getUTCDay()+6)%7+step*7);
  else date.setUTCDate(date.getUTCDate()+step);
  const from = date.toISOString().split("T")[0];
  if (!validFightDay(from) || from > today) return null;
  if (period === "year") date.setUTCMonth(11,31);
  if (period === "month") date.setUTCMonth(date.getUTCMonth()+1,0);
  if (period === "week") date.setUTCDate(date.getUTCDate()+6);
  const last = date.toISOString().split("T")[0];
  return {from, to:validFightDay(last) && last < today ? last : today};
}

function fightRangeAction(action, today) {
  const {period,from,to} = fightFilter;
  if (action === "clearDates") return {from:"",to:""};
  if (action === "current") return fightWindow(today,period,0,today);
  if (action === "align" && from) return fightWindow(from,period,0,today);
  if (action === "previous" || action === "next") {
    return fightWindow(from || to || today,period,action==="previous" ? -1 : 1,today);
  }
  return null;
}

function fightNavigation(today) {
  if (!validFightDay(today)) return "";
  const {period,from,to} = fightFilter;
  const unit = {day:"日",week:"周",month:"月",year:"年"}[period];
  const actions = unit ? [["previous","上一"+unit],["current",period==="day" ? "今天" : "本"+unit],
    ["next","下一"+unit],["align","按开始日定位"]] : [];
  actions.push(["clearDates","全部日期"]);
  return `<div class="fightActions fightNav" role="group" aria-label="切换统计日期">${actions.map(([key,title])=>
    `<button type="button" data-fight-action="${key}"${fightRangeAction(key,today) ? "" : " disabled"}>${title}</button>`).join("")}
    <span role="status">${from || "不限"} 至 ${to || "不限"} · 刷新时游戏日 ${today}</span></div>`;
}

function fightCount(value) {
  return Number.isSafeInteger(value) && value >= 0;
}

function fightSessions(reports) {
  const sessions = new Map();
  for (const row of Array.isArray(reports) ? reports : []) {
    if (!validFightDay(row?.day) || !fightCount(row.battles) || !fightCount(row.rounds)) continue;
    // A stopped chain may only have consumables, without a single settlement.
    if (!row.battles && !row.rounds && ![row.medicine, row.expiring_medicine, row.stone].some(n => fightCount(n) && n)) continue;
    const stage = typeof row.stage === "string" && row.stage.trim() ? row.stage : "未知关卡";
    const id = typeof row.id === "string" && row.id.trim() ? row.id : row;
    sessions.set(id, { row, stage });
  }
  return [...sessions.values()];
}

function addFightMetrics(total, row) {
  if (row.uncertain_rounds === true) total.uncertain_rounds = true;
  for (const key of Object.keys(fightMetrics)) {
    const value = row[key];
    const partial = key === "sanity" && row.sanity_known !== true;
    if (partial || !fightCount(value)) {
      if (!total.unknown.includes(key)) total.unknown.push(key);
      // The ledger retains the known subtotal even when some rounds have no cost.
      if (!fightCount(value) || !value) continue;
    }
    total[key] = (total[key] ?? 0) + value;
  }
}

function fightTotals(label) {
  return { label, battles: null, rounds: null, sanity: null, medicine: null, expiring_medicine: null, stone: null, unknown: [] };
}

function completeFightDrops(row) {
  return row.rounds > 0 && row.battles >= row.rounds && row.drop_rounds === row.rounds &&
    !row.uncertain_rounds && row.drops && typeof row.drops === "object" && !Array.isArray(row.drops) &&
    Object.entries(row.drops).every(([id,drop]) => id.trim() && fightCount(drop?.quantity));
}

function fightItemQuantity(row, id) {
  const count = row.drops?.[id]?.quantity;
  return fightCount(count) ? count : 0;
}

function fightDropRates(metrics,quantity,partial) {
  const known = !partial && metrics.battles>0 && !metrics.uncertain_rounds && quantity>0;
  return {
    per100: known ? 100*quantity/metrics.battles : null,
    cost: known && !metrics.unknown.includes("sanity") && metrics.sanity>0 ? metrics.sanity/quantity : null
  };
}

function fightSources(entries, item, stages) {
  const counts = new Map(), missing = new Set();
  for (const {row,stage} of entries) {
    counts.set(stage, (counts.get(stage) || 0) + fightItemQuantity(row, item.id));
    if ((row.battles || row.rounds) && !completeFightDrops(row)) missing.add(stage);
  }
  const sources = stages.filter(s => counts.get(s.label)).map(s => {
    const quantity = counts.get(s.label);
    return { ...s, quantity, ...fightDropRates(s,quantity,missing.has(s.label)) };
  });
  return { ...item, sources: sources.sort((a,b) => b.quantity - a.quantity) };
}

function fightMatches({row,stage}, filter) {
  return (!filter.stage || stage === filter.stage) && (!filter.from || row.day >= filter.from) && (!filter.to || row.day <= filter.to);
}

function addFightItems(materials,row) {
  if (!row.drops || typeof row.drops !== "object" || Array.isArray(row.drops)) return;
  for (const [id, drop] of Object.entries(row.drops)) {
    if (!id.trim() || !fightCount(drop?.quantity) || !drop.quantity) continue;
    const name = typeof drop.name === "string" && drop.name.trim() ? drop.name : id;
    const item = materials.get(id) || { id, name, quantity: 0 };
    item.quantity += drop.quantity;
    if (row.uncertain_rounds === true) item.uncertain_rounds = true;
    materials.set(id, item);
  }
}

function buildFightStats(sessions) {
  const { period } = fightFilter;
  const matching = sessions.filter(entry => fightMatches(entry, fightFilter));
  const total = fightTotals("合计");
  const periods = new Map(), stages = new Map(), materials = new Map();
  for (const entry of matching) {
    const { row } = entry;
    const date = fightPeriodKey(row.day, period);
    if (!periods.has(date)) periods.set(date, fightTotals(date));
    if (!stages.has(entry.stage)) stages.set(entry.stage, fightTotals(entry.stage));
    for (const group of [total, periods.get(date), stages.get(entry.stage)]) addFightMetrics(group, row);
    addFightItems(materials,row);
  }
  const stats = {
    filter: { ...fightFilter }, total,
    periods: [...periods.values()].sort((a, b) => b.label.localeCompare(a.label)),
    stages: [...stages.values()].sort((a, b) => b.battles - a.battles || a.label.localeCompare(b.label)),
    materials: [...materials.values()].sort((a, b) => b.quantity - a.quantity || a.id.localeCompare(b.id))
  };
  const item = materials.get(fightItem);
  if (item) stats.focus = fightSources(matching, item, stats.stages);
  return stats;
}

function fightValue(row, key) {
  if (row[key] === null || (!row[key] && row.unknown.includes(key))) return "未知";
  return row.unknown.includes(key) ? `${row[key]}（部分未知）` : String(row[key]);
}

function fightStatsCsv(stats) {
  const rows = [["汇总类型", "分组", ...Object.values(fightMetrics), "材料 ID", "材料名称", "掉落数量"]];
  // Keep the original columns for unaffected exports. Never silently remove
  // consumables or present a potentially duplicated settlement as exact.
  if (stats.total.uncertain_rounds) rows[0].push("回执核对");
  const flag = row => stats.total.uncertain_rounds ? [row.uncertain_rounds ? "结算待核" : ""] : [];
  const append = (kind, row) => rows.push([kind, row.label, ...Object.keys(fightMetrics).map(k => fightValue(row, k)), "", "", "", ...flag(row)]);
  append("总计", stats.total);
  stats.periods.forEach(row => append(fightPeriods[stats.filter.period], row));
  stats.stages.forEach(row => append("关卡", row));
  stats.materials.forEach(item => rows.push(["材料", "", ...Object.keys(fightMetrics).map(() => ""), item.id, item.name, item.quantity, ...flag(item)]));
  if (stats.focus) {
    rows.forEach((row,i) => row.push(...(i ? ["",""] : ["每百场件数","每件理智"])));
    const {id, name, sources} = stats.focus;
    for (const row of sources) rows.push(["材料来源", row.label, ...Object.keys(fightMetrics).map(k => fightValue(row,k)),
      id, name, row.quantity, ...flag(row), fightRatio(row.per100), fightRatio(row.cost)]);
  }
  const cell = value => {
    const text = String(value);
    const guard = /^[\s\p{Cc}\p{Cf}]*[=+@\-＝＋＠－]/u.test(text) ? "'" : "";
    return `"${guard}${text.replaceAll('"', '""')}"`;
  };
  return "\ufeff" + rows.map(row => row.map(cell).join(",")).join("\r\n");
}

function fightTable(kind, heading, headers, rows) {
  const cells = values => values.map(text => `<td>${escapeHtml(text)}</td>`).join("");
  return `<div data-fight-summary="${kind}"><h4>${heading}</h4>${rows.length ? `
    <div class="fightTableScroll" tabindex="0" role="region" aria-label="${heading}">
      <table class="recordsTable" aria-label="${heading}"><thead><tr>${headers.map(title => `<th scope="col">${title}</th>`).join("")}</tr></thead>
      <tbody>${rows.map(values => `<tr>${cells(values)}</tr>`).join("")}</tbody></table>
    </div>` : "<p>无已识别掉落</p>"}</div>`;
}

function fightRatio(value) {
  return Number.isFinite(value) ? value.toFixed(2) : "未核实";
}

function fightMaterialPanel(stats) {
  const {materials,focus} = stats;
  if (!materials.length) return "";
  const select = `<div class="fightFilters fightMaterial"><label>查看材料来源（共 ${materials.length} 种）
    <select data-fight-filter="item">${option("", "全部材料", fightItem)}${materials.map(m =>
      option(m.id,`${m.name} · ${m.id} × ${m.quantity}`,fightItem)).join("")}</select></label></div>`;
  if (!focus) return select;
  return select + fightTable("sources","材料来源",["关卡","件数","场次","每百场件数","每件理智"],
    focus.sources.map(s => [s.label + (s.uncertain_rounds ? "（结算待核）" : ""), s.quantity, s.battles, fightRatio(s.per100), fightRatio(s.cost)])) +
    '<p class="formNote">按筛选期间各来源关卡的全部场次计算，含未掉落该材料的场次。旧记录、结算待核或掉落回执不全时仅列小计，理智不全时不计算每件消耗。</p>';
}

function fightCharts(stats,sessions,today,offset,highlight) {
  const expanded = !fightChartCollapsed || fightChartPreview;
  return `<div class="fightActions fightNav"><button type="button" data-fight-action="toggleCharts"
    aria-expanded="${expanded}">${expanded ? "折叠图表" : "展开图表"}</button>
    ${fightChartPreview && fightChartCollapsed ? "<span>此次临时展开，已保留折叠偏好。</span>" : ""}</div>` +
    (expanded ? fightTrendPanel(stats,sessions,today,offset) +
      (stats.focus ? fightRanking(stats,sessions,highlight) : "") : "");
}

function fightResults(sessions, today, offset, highlight) {
  if (!sessions.length) {
    fightByItem = false;
    fightChartPreview = false;
    fightPage = 0;
    fightHeatYear = "";
    fightHeatReturn = null;
  }
  const stats = buildFightStats(sessions);
  if (!stats.focus) {
    fightItem = "";
    fightChartPreview = false;
  }
  const { from, to, period } = stats.filter;
  const empty = !stats.periods.length;
  const disabled = empty ? " disabled" : "";
  const actions = `<div class="fightActions"><button type="button" data-fight-action="csv"${disabled}>导出 CSV</button>
    <button type="button" data-fight-action="json"${disabled}>导出 JSON</button></div>`;
  if (empty) {
    const reason = to && from > to ? "开始日不能晚于结束日。" : sessions.length ? "筛选范围内没有作战记录。" : "暂无作战结算记录。";
    return `${fightNavigation(today)}<p role="status">${reason}</p>${actions}`;
  }
  const summary = Object.entries(fightMetrics).map(([key, label]) => `<div><dt>${label}</dt><dd>${fightValue(stats.total, key)}</dd></div>`).join("");
  const marked = (label, row) => row.uncertain_rounds ? `${label}（结算待核）` : label;
  const metrics = rows => rows.map(row => [marked(row.label, row), `${row.battles} / ${row.rounds}`, fightValue(row, "sanity"),
    ["medicine", "expiring_medicine", "stone"].map(k => fightValue(row, k)).join(" / ")]);
  const columns = ["场次 / 轮次", "理智", "药剂 / 临期药 / 源石"];
  return `${fightHeatReturn ? '<button type="button" data-fight-action="heatBack">返回年度热力图</button>' : ""}
    ${fightNavigation(today)}<dl class="fightTotals" aria-label="筛选合计">${summary}</dl>
    ${stats.total.uncertain_rounds ? '<p class="fightWarning">结算待核：轮次、关卡或掉落回执不一致。标记项和合计仅为回执小计，可能重复或缺失。</p>' : ""}
    ${stats.total.unknown.length ? '<p class="fightWarning">存在未知消耗，仅汇总已知部分，不按零估算。</p>' : ""}
    ${actions}
    ${fightMaterialPanel(stats)}
    ${fightCharts(stats,sessions,today,offset,highlight)}
    ${fightDetailsPanel(stats,sessions,offset)}
    ${fightTable("periods", fightPeriodTitles[period], [fightPeriods[period], ...columns], metrics(stats.periods))}
    ${fightTable("stages", "关卡汇总", ["关卡", ...columns], metrics(stats.stages))}
    ${fightTable("materials", "材料汇总", ["材料名称", "材料 ID", "掉落数量"], stats.materials.map(item => [marked(item.name, item), item.id, item.quantity]))}`;
}

function renderFightStats(reports, today, offset) {
  const sessions = fightSessions(reports);
  const stages = new Set(sessions.map(entry => entry.stage));
  const { period, from, to, stage } = fightFilter;
  if (stage) stages.add(stage);
  return `<section class="fightStats" aria-label="作战结算统计">
    <h3>作战结算统计</h3>
    <p class="formNote">按游戏日筛选，含起止两日，留空不限。仅统计和导出当前保存的记录，筛选不影响「最近关卡与掉落」。</p>
    <div class="fightFilters">
      <label>统计周期<select data-fight-filter="period">${Object.entries(fightPeriods).map(([key, label]) => option(key, label, period)).join("")}</select></label>
      <label>开始日<input type="date" data-fight-filter="from" value="${from}"></label>
      <label>结束日<input type="date" data-fight-filter="to" value="${to}"></label>
      <label>关卡<select data-fight-filter="stage">${option("", "全部关卡", stage)}${[...stages].sort().map(name => option(name, name, stage)).join("")}</select></label>
      <button type="button" data-fight-action="reset">重置筛选</button>
    </div>
    <div data-fight-results>${fightResults(sessions,today,offset)}</div>
  </section>`;
}

function onFightStatsChange(event, reports, today, offset) {
  const { dataset, value } = event.target;
  const key = dataset.fightFilter;
  if (key !== "item" && key !== "heat" && !Object.hasOwn(fightFilter, key)) return false;
  if (key === "period" && !Object.hasOwn(fightPeriods, value)) return false;
  if ((key === "from" || key === "to") && value && !validFightDay(value)) return false;
  if (key === "item") {
    fightItem = value;
    if (!value) fightChartPreview = false;
  }
  else if (key === "heat") fightHeatYear = value;
  else {
    fightHeatReturn = null;
    fightPage = 0;
    fightFilter[key] = value;
  }
  const root = event.target.closest(".fightStats");
  root.querySelector("[data-fight-results]").innerHTML = fightResults(fightSessions(reports),today,offset);
  if (key === "item" || key === "heat") root.querySelector(`[data-fight-filter="${key}"]`)?.focus?.({preventScroll:true});
  return true;
}

function onFightStatsClick(event, reports, today, offset) {
  const button = event.target.closest("[data-fight-action]");
  if (!button) return false;
  const action = button.dataset.fightAction;
  if (action === "groupStages" || action === "groupItems") {
    const root = button.closest(".fightStats");
    const next = action==="groupItems";
    if (!next && fightByItem) {
      fightItem = "";
      fightChartPreview = false;
    }
    fightByItem = next;
    root.querySelector("[data-fight-results]").innerHTML = fightResults(fightSessions(reports),today,offset);
    root.querySelector(`[data-fight-action="${action}"]`)?.focus?.({preventScroll:true});
  } else if (action === "toggleCharts") {
    const root = button.closest(".fightStats");
    fightChartCollapsed = !fightChartCollapsed || fightChartPreview;
    fightChartPreview = false;
    MaaStorage.set(FIGHT_COLLAPSE_KEY,String(fightChartCollapsed));
    root.querySelector("[data-fight-results]").innerHTML = fightResults(fightSessions(reports),today,offset);
    root.querySelector('[data-fight-action="toggleCharts"]')?.focus?.({preventScroll:true});
  } else if (["inspectDrop","showRank","backPage","forwardPage"].includes(action)) {
    fightBreakdownAction(button,reports,today,offset);
  } else if (action === "heatDay" || action === "heatBack") {
    fightHeatAction(button,reports,today,offset);
  } else if (action === "reset") {
    resetFightStats();
    button.closest(".fightStats").outerHTML = renderFightStats(reports,today,offset);
  } else if (action === "csv" || action === "json") {
    const stats = buildFightStats(fightSessions(reports));
    if (stats.periods.length) downloadTextFile(action === "csv" ? fightStatsCsv(stats) : JSON.stringify(stats, null, 2), `fight-stats-${stats.filter.period}.${action}`);
  } else {
    const range = fightRangeAction(action,today);
    if (!range) return true;
    fightPage = 0;
    fightHeatReturn = null;
    Object.assign(fightFilter,range);
    const root = button.closest(".fightStats");
    for (const key of ["from","to"]) root.querySelector(`[data-fight-filter="${key}"]`).value = range[key];
    root.querySelector("[data-fight-results]").innerHTML = fightResults(fightSessions(reports),today,offset);
    const next = root.querySelector(`[data-fight-action="${action}"]:enabled`) || root.querySelector('[data-fight-action="current"]');
    next?.focus?.({preventScroll:true});
  }
  return true;
}
