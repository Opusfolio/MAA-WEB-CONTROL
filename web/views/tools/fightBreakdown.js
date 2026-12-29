// Rebuild each page from the current scope. Do not retain callbacks or export
// per-session times, run identifiers or raw drop objects with the summary.
function fightTimeLabel(row,offset) {
  const hour = fightHour(row,offset);
  if (hour===null) return "时间未核实";
  const minute = new Date(row.started_at).getUTCMinutes();
  return (hour>=20 ? "次日 " : "") + String((hour+4)%24).padStart(2,"0")+":"+String(minute).padStart(2,"0");
}

function fightTiming(row) {
  if (row.status!=="completed" || row.uncertain_rounds || !row.rounds || row.rounds>row.battles) return null;
  const times = [row.chain_started_at,row.started_at,row.chain_ended_at];
  if (!times.every(fightValidTimestamp)) return null;
  const [start,settled,end] = times.map(t=>Date.parse(t));
  return start<=settled && settled<=end && end>start ? {start,end,elapsed:end-start} : null;
}

function fightAverageTime(segments) {
  let elapsed=0, rounds=0, count=0;
  for(const row of segments) {
    const timing = fightTiming(row);
    if (!timing) continue;
    elapsed+=timing.elapsed;
    rounds+=row.rounds;
    count++;
  }
  if (!rounds) return "";
  const raw = elapsed / rounds / 1000;
  // Match Math.Round's even midpoint in the desktop report.
  const seconds = raw % 2 === 0.5 ? Math.floor(raw) : Math.round(raw);
  if (!seconds) return "";
  const duration = Math.floor(seconds/60)+":"+String(seconds%60).padStart(2,"0");
  return ` · 每轮 ${duration}${count<segments.length ? "（计时 "+count+"/"+segments.length+" 段）" : ""}`;
}

function fightRangeText(row,offset) {
  const timing = fightTiming(row);
  if (!timing || fightHour(row,offset)===null) return "";
  const local = stamp=>new Date(stamp+offset*3600000).toISOString().slice(0,19).replace("T"," ");
  return `<p>任务链起止（区服时间） ${local(timing.start)} 至 ${local(timing.end)}</p>`;
}

function fightBreakdownGroups(entries,period,offset) {
  const groups = new Map();
  for (const {stage,row} of entries) {
    const key = period==="day" ? row : stage;
    if (!groups.has(key)) groups.set(key,{stage,metrics:fightTotals(stage),items:new Map(),segments:[]});
    const group = groups.get(key);
    group.segments.push(row);
    addFightMetrics(group.metrics,row);
    if ((row.battles || row.rounds) && !completeFightDrops(row)) group.partial = true;
    addFightItems(group.items,row);
  }
  if (period!=="day") return [...groups.values()].sort((a,b)=>
    (b.metrics.sanity??-1)-(a.metrics.sanity??-1) || a.stage.localeCompare(b.stage));
  const time = row => fightHour(row,offset)===null ? Infinity : Date.parse(row.started_at);
  return [...groups.values()].sort((a,b)=>{
    const left = a.segments[0], right = b.segments[0];
    return right.day.localeCompare(left.day) || time(left)-time(right);
  });
}

function fightBreakdownCard(group,daily,offset,focus) {
  const {stage,metrics,items,segments,partial} = group;
  const row = segments[0];
  const status = {running:"执行中",failed:"失败",completed:"已完成",stopped:"已停止",continued:"已分段"};
  const stars = fightCount(row.stars) && row.stars<=3 ? " · "+row.stars+" ★" : "";
  const state = Object.hasOwn(status,row.status) ? " · "+status[row.status] : "";
  const when = daily ? row.day+" · "+fightTimeLabel(row,offset)+" · " : "";
  const quantity = focus ? items.get(focus.id)?.quantity ?? (partial ? "未知" : 0) : null;
  const picked = focus ? ` · ${escapeHtml(focus.name)} × ${quantity}${partial?"（待核）":""}` : "";
  const drops = [...items.values()].sort((a,b)=>b.quantity-a.quantity || a.id.localeCompare(b.id));
  const controls = drops.map(d=>{
    const {per100,cost} = fightDropRates(metrics,d.quantity,partial);
    const rate = per100===null ? "未核实" : fightRatio(per100/100);
    const rank = canRankFightItem(d.id) ? `<button type="button" data-fight-action="showRank"
      data-report-item="${escapeHtml(d.id)}" data-report-stage="${escapeHtml(stage)}"
      aria-label="${escapeHtml(d.name)} · ${escapeHtml(stage)} 查看历史排名">查看历史排名</button>` : "";
    return `<div class="fightActions fightDropRow"><button type="button" data-fight-action="inspectDrop"
      data-report-item="${escapeHtml(d.id)}" aria-pressed="${d.id===focus?.id}">${escapeHtml(d.name)} · ${escapeHtml(d.id)} × ${d.quantity}</button>
      <span>每场件数 ${rate} · 每件理智 ${fightRatio(cost)}</span>${rank}</div>`;
  });
  return `<details><summary>${when}<strong>${escapeHtml(stage)}</strong>${daily ? state+stars : " · "+segments.length+" 段"}
    · ${metrics.battles} 场 / ${metrics.rounds} 轮 · 理智 ${fightValue(metrics,"sanity")}${fightAverageTime(segments)}${metrics.uncertain_rounds?" · 结算待核":""}${picked}</summary>
    ${daily ? fightRangeText(row,offset) : ""}
    <p>药剂 ${fightValue(metrics,"medicine")} · 临期药 ${fightValue(metrics,"expiring_medicine")} · 源石 ${fightValue(metrics,"stone")}</p>
    ${partial ? "<p>掉落清单不全或待核，仅列已识别数量。</p>" : ""}
    ${controls.join("") || "<p>无已识别掉落</p>"}</details>`;
}

function fightBreakdown(stats,sessions,offset) {
  const entries = sessions.filter(e=>fightMatches(e,stats.filter));
  const daily = stats.filter.period==="day";
  const groups = fightBreakdownGroups(entries,stats.filter.period,offset);
  const size = 10, pages = Math.ceil(groups.length/size);
  fightPage = Math.max(0,Math.min(fightPage,pages-1));
  const page = groups.slice(fightPage*size,(fightPage+1)*size);
  const controls = pages>1 ? `<div class="fightActions fightNav">
    <button type="button" data-fight-action="backPage"${fightPage===0?" disabled":""}>上一页</button>
    <span role="status">第 ${fightPage+1} / ${pages} 页</span>
    <button type="button" data-fight-action="forwardPage"${fightPage+1>=pages?" disabled":""}>下一页</button></div>` : "";
  return `<section class="fightBreakdown" aria-label="筛选明细"><h4>${daily ? "逐段结算" : "各关卡掉落"}（${groups.length}）</h4>
    <p class="formNote">${daily ? "按游戏日从近到远，同一天按区服首次结算时间排列。" : "按关卡已知理智小计从高到低排列。"}展开后选择掉落可查看该物品的来源与趋势。</p>
    ${entries.some(e=>fightTiming(e.row)) ? '<p class="formNote">每轮耗时按完整单段任务链的总时长除以轮次，含用药与页面切换。连战倍率不增加轮次。</p>' : ""}
    ${controls}${page.map(group=>fightBreakdownCard(group,daily,offset,stats.focus)).join("")}</section>`;
}

function fightMaterialList(stats,sessions) {
  const client = typeof activeClientType==="function" ? activeClientType() : "";
  const ids = typeof UI_OPTIONS!=="undefined" ? UI_OPTIONS?.by_client?.[client]?.report_item_order : null;
  const order = new Map((Array.isArray(ids) ? ids : []).map((id,index)=>[id,index]));
  const priority = item=>order.get(item.id)??Infinity;
  const sorted = [...stats.materials].sort((a,b)=>priority(a)-priority(b) || a.id.localeCompare(b.id));
  const sources = new Map(sorted.map(m=>[m.id,new Map()]));
  for (const entry of sessions) {
    const {row,stage} = entry;
    if (!fightMatches(entry,stats.filter) || !row.drops || typeof row.drops!=="object" || Array.isArray(row.drops)) continue;
    for (const [id,drop] of Object.entries(row.drops)) {
      const map = sources.get(id);
      if (map && fightCount(drop?.quantity) && drop.quantity) map.set(stage,(map.get(stage)??0)+drop.quantity);
    }
  }
  const cards = sorted.map(item=>{
    const lines = [...sources.get(item.id)].sort(([a,x],[b,y])=>y-x || a.localeCompare(b))
      .map(([stage,n])=>stage+" × "+n);
    const label = item.name+" · "+item.id+" × "+item.quantity+(item.uncertain_rounds ? "（结算待核）" : "");
    return `<button type="button" data-fight-action="inspectDrop" data-report-item="${escapeHtml(item.id)}"
      aria-pressed="${stats.focus?.id===item.id}" title="${escapeHtml([label,...lines].join("\n"))}">
      <strong>${escapeHtml(item.name)}</strong><span>${escapeHtml(item.id)} × ${item.quantity}${item.uncertain_rounds?"（结算待核）":""}</span>
      <span>${lines.length} 个来源关卡</span></button>`;
  });
  return `<section class="fightBreakdown" aria-label="按材料查看"><h4>筛选内掉落（${cards.length} 种）</h4>
    <p class="formNote">按区服资源顺序排列。点选材料查看来源和趋势，再点一次取消。</p>
    <div class="fightMaterialList">${cards.join("")}</div></section>`;
}

function fightDetailsPanel(stats,sessions,offset) {
  const items = stats.materials.length>0;
  const byItem = fightByItem && items;
  const controls = items ? `<div class="fightActions fightNav" role="group" aria-label="明细分组">
    <button type="button" data-fight-action="groupStages" aria-pressed="${!byItem}">按关卡</button>
    <button type="button" data-fight-action="groupItems" aria-pressed="${byItem}">按材料</button></div>` : "";
  return controls + (byItem ? fightMaterialList(stats,sessions) : fightBreakdown(stats,sessions,offset));
}

function fightBreakdownAction(button,reports,today,offset) {
  const sessions = fightSessions(reports);
  const stats = buildFightStats(sessions);
  const root = button.closest(".fightStats");
  const action = button.dataset.fightAction;
  let highlight;
  if (action==="showRank") {
    const {reportItem:id,reportStage:stage} = button.dataset;
    if (canRankFightItem(id) && sessions.some(e=>e.stage===stage && fightMatches(e,stats.filter) && fightItemQuantity(e.row,id)>0)) {
      fightItem = id;
      highlight = stage;
      fightChartPreview = fightChartCollapsed;
    }
  } else if (action==="inspectDrop") {
    const id = button.dataset.reportItem;
    if (stats.materials.some(m=>m.id===id)) {
      fightItem = fightItem===id ? "" : id;
      fightChartPreview = !!fightItem && fightChartCollapsed;
    }
  } else if (action==="backPage" || action==="forwardPage") {
    if (stats.periods.length) {
      fightPage += action==="backPage" ? -1 : 1;
      root.querySelector(".fightBreakdown").outerHTML = fightBreakdown(stats,sessions,offset);
      const target = root.querySelector(`[data-fight-action="${action}"]:enabled`) || root.querySelector(".fightBreakdown button:enabled");
      target?.focus();
      return;
    }
  }
  root.querySelector("[data-fight-results]").innerHTML = fightResults(sessions,today,offset,highlight);
  root.querySelector(highlight ? ".fightRank summary" : '[data-fight-filter="item"]')?.focus();
}
