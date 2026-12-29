// As in MAA's DailyReportRankRowViewModel, each settlement segment is one
// sample. Consecutive battles within it need not be independent.
function fightRankError(samples, quantity, battles) {
  const k = samples.length;
  if (k < 5) return 1.96 / Math.sqrt(Math.max(1, Math.min(quantity,battles)));
  const critical = [null,12.706,4.303,3.182,2.776,2.571,2.447,2.365,2.306,2.262,2.228,
    2.201,2.179,2.160,2.145,2.131,2.120,2.110,2.101,2.093,2.086,
    2.080,2.074,2.069,2.064,2.060,2.056,2.052,2.048,2.045,2.042];
  const rate = quantity / battles;
  const deviation = samples.reduce((n,s) => n + (s.quantity - rate * s.battles) ** 2, 0);
  return (critical[k-1] ?? 1.96) * Math.sqrt(deviation * k / (k-1)) / quantity;
}

function fightRankHistory(sessions, visible, id) {
  const groups = new Map();
  for (const {row,stage} of sessions) {
    if (!row.battles && !row.rounds) continue;
    if (!groups.has(stage)) groups.set(stage, {stage, samples:[], quantity:0, battles:0, sanity:0});
    const group = groups.get(stage);
    if (!completeFightDrops(row) || row.sanity_known !== true || !fightCount(row.sanity) ||
        stage === "未知关卡" || stage === "未结算") group.missing = true;
    const quantity = fightItemQuantity(row,id);
    group.samples.push({quantity, battles:row.battles});
    group.quantity += quantity;
    group.battles += row.battles;
    group.sanity += fightCount(row.sanity) ? row.sanity : 0;
  }
  const ranked = [], omitted = [];
  for (const {stage,samples,quantity,battles,sanity,missing} of groups.values()) {
    if (missing || !sanity) {
      if (visible.has(stage)) omitted.push(stage);
      continue;
    }
    if (!quantity) continue;
    const error = fightRankError(samples,quantity,battles);
    ranked.push({stage, quantity, battles, cost:sanity/quantity, error, reliable:quantity>=10 && error<=0.3});
  }
  ranked.sort((a,b) => Number(b.reliable) - Number(a.reliable) || a.cost - b.cost || a.stage.localeCompare(b.stage));
  const best = ranked.find(row => row.reliable);
  return { rows:ranked.filter(row => visible.has(row.stage)), omitted,
    outside:best && !visible.has(best.stage) ? best : null };
}

function fightRankErrorText(row) {
  return row.error < 0.0001 ? "<0.01%" : "±" + (row.error * 100).toFixed(2) + "%";
}

function fightRankBody(rows,highlight) {
  if (!rows.length) return "<p>当前关卡尚无可比较的历史掉落。</p>";
  const reliable = rows.filter(row => row.reliable);
  const basis = reliable.length ? reliable : rows;
  const best = basis[0].cost;
  const scale = Math.max(1,...basis.filter(r => r.error<1).map(r => best / r.cost / (1-r.error)));
  const bar = row => {
    const width = 100 * best / row.cost / scale;
    const left = Math.min(100, width / (1+row.error));
    const right = row.error >= 1 ? 100 : Math.min(100,width / (1-row.error));
    return `<svg class="fightRankBar" viewBox="0 0 100 10" aria-hidden="true" preserveAspectRatio="none">
      <rect width="${Math.min(100,width)}" height="10" opacity=".35"/>
      <rect x="${left}" width="${right-left}" y="3" height="4"/>
      <rect x="${Math.min(99,width)}" width="1" height="10"/></svg>`;
  };
  return `<div class="fightTableScroll" tabindex="0" role="region" aria-label="历史单件理智排名">
    <table class="recordsTable"><thead><tr>${["关卡","每件理智","95% 估计区间","相对误差","件数 / 场次","样本"].map(h =>
      `<th scope="col">${h}</th>`).join("")}</tr></thead><tbody>${rows.map(row =>
      `<tr${row.stage===highlight ? ' aria-current="true"' : ""}><th scope="row">${escapeHtml(row.stage)}${row.stage===highlight ? "（来源）" : ""}</th><td>${fightRatio(row.cost)}${bar(row)}</td>
      <td>${fightRatio(row.cost*Math.max(0,1-row.error))} – ${fightRatio(row.cost*(1+row.error))}</td>
      <td>${escapeHtml(fightRankErrorText(row))}</td><td>${row.quantity} / ${row.battles}</td>
      <td>${row.reliable ? "充足" : "不足"}</td></tr>`).join("")}</tbody></table></div>`;
}

function canRankFightItem(id) {
  const client = typeof activeClientType === "function" ? activeClientType() : "";
  const ids = typeof UI_OPTIONS !== "undefined" ? UI_OPTIONS?.by_client?.[client]?.report_material_ids : null;
  return Array.isArray(ids) && ids.includes(id);
}

function fightRanking(stats,sessions,highlight) {
  if (!stats.focus || !canRankFightItem(stats.focus.id)) return "";
  const visible = new Set(stats.stages.map(s=>s.label));
  const {rows,omitted,outside} = fightRankHistory(sessions,visible,stats.focus.id);
  const index = rows.findIndex(r=>r.stage===highlight);
  const summary = index>=0 && rows.length>=2 ?
    `<p role="status">${escapeHtml(highlight)} · 排名 ${index+1} / ${rows.length} · ${escapeHtml(fightRankErrorText(rows[index]))}${rows[index].reliable?"":" · 样本不足"}</p>` : "";
  return `<details class="fightRank"${highlight ? " open" : ""}><summary>${escapeHtml(stats.focus.name)} · 历史单件理智排名</summary>
    ${summary}
    <p class="formNote">列出筛选中出现的关卡，按当前配置全部留存历史计算，含零掉落场次。累计至少 10 件且相对误差不超过 30% 的关卡优先，其余仅供参考。横条越长，单件理智越少，深色线表示误差范围。</p>
    ${fightRankBody(rows,highlight)}
    ${outside ? `<p>列表外的历史最优关卡：${escapeHtml(outside.stage)}，每件 ${fightRatio(outside.cost)} 理智（${escapeHtml(fightRankErrorText(outside))}）。</p>` : ""}
    ${omitted.length ? `<p>历史回执或理智不足，未纳入排名：${escapeHtml(omitted.join("、"))}</p>` : ""}
    <p class="formNote">排名仅供查看，不计入筛选导出。</p></details>`;
}
