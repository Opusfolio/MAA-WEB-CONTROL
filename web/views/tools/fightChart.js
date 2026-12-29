// Calendar arithmetic uses ledger day labels. Only the hourly view converts
// a timestamp, using the saved profile's UTC offset rather than browser time.
function fightHour(row,offset) {
  if (!Number.isInteger(offset) || Math.abs(offset)>14 || typeof row.started_at !== "string" ||
      !/^\d{4}-\d\d-\d\dT(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d+)?)?(?:Z|[+-]\d\d:\d\d)$/.test(row.started_at) ||
      !validFightDay(row.started_at.slice(0,10))) return null;
  const stamp = Date.parse(row.started_at);
  if (!Number.isFinite(stamp)) return null;
  const game = new Date(stamp+(offset-4)*3600000);
  return game.toISOString().slice(0,10) === row.day ? game.getUTCHours() : null;
}

function fightDatePlus(from,days) {
  return new Date(Date.parse(from+"T00:00:00Z") + days * 86400000).toISOString().slice(0,10);
}

function fightChartBuckets(from,to,period) {
  const span = (Date.parse(to)-Date.parse(from))/86400000+1;
  const buckets = [];
  if (period==="day" && span===1) {
    for (let i=0;i<24;i++) {
      const tick = String((i+4)%24).padStart(2,"0");
      buckets.push({from, tick, label:(i>=20 ? "次日 " : "") + tick + ":00"});
    }
    return {unit:"小时",buckets};
  }
  if (period!=="year" && period!=="all" && span<=31) {
    for(let i=0;i<span;i++) {
      const day = fightDatePlus(from,i);
      buckets.push({from:day,tick:day.slice(5),label:day});
    }
    return {unit:"日",buckets};
  }
  const month = day => Number(day.slice(0,4))*12+Number(day.slice(5,7))-1;
  for(const step of [1,3]) {
    const start = Math.floor(month(from)/step), end = Math.floor(month(to)/step);
    if (end-start>=30) continue;
    for(let i=start;i<=end;i++) {
      const year = String(Math.floor(i*step/12)).padStart(4,"0");
      const m = i*step%12;
      const first = year + "-" + String(m+1).padStart(2,"0");
      const tick = step===3 ? "Q"+(m/3+1) : first.slice(5)+"月";
      buckets.push({from:first+"-01",tick:!m ? year : tick,label:step===3 ? year+" "+tick : first});
    }
    return {unit:step===1 ? "月" : "季度",buckets};
  }
  for (let i=0;i<30;i++) {
    const start = fightDatePlus(from,Math.floor(i*span/30));
    const end = fightDatePlus(from,Math.floor((i+1)*span/30)-1);
    buckets.push({from:start,tick:start.slice(0,4),label:start+" 至 "+end});
  }
  return {unit:"等分时段",buckets};
}

function fightChartMetric(row,item) {
  if (item) {
    const n = fightItemQuantity(row,item.id);
    const partial = !!(row.battles || row.rounds) && !completeFightDrops(row);
    return {n:partial && !n ? null : n, partial};
  }
  const partial = !fightCount(row.sanity) || row.sanity_known !== true || !!row.uncertain_rounds;
  return {n:fightCount(row.sanity) && (row.sanity || !partial) ? row.sanity : null, partial};
}

function fightChartData(stats,sessions,today,offset) {
  const entries = sessions.filter(e=>fightMatches(e,stats.filter) && (!validFightDay(today) || e.row.day<=today));
  if (!entries.length) return null;
  const days = entries.map(e=>e.row.day).sort();
  const from = stats.filter.from || days[0];
  const end = stats.filter.to || days.at(-1);
  const to = validFightDay(today) && end>today ? today : end;
  const {unit,buckets} = fightChartBuckets(from,to,stats.filter.period);
  let skipped = 0;
  for (const {row} of entries) {
    const i = unit==="小时" ? fightHour(row,offset) : buckets.findLastIndex(b=>b.from<=row.day);
    const b = buckets[i];
    if (!b) { skipped++; continue; }
    const {n,partial} = fightChartMetric(row,stats.focus);
    b.present = true;
    if (partial) b.partial = true;
    if (n!==null) b.value = (b.value ?? 0) + n;
    if (stats.focus) continue;
    for (const [key,parts] of [["medicine",[row.medicine,row.expiring_medicine]],["stone",[row.stone]]]) {
      if (b[key]===null || !parts.every(fightCount)) b[key] = null;
      else b[key] = (b[key] ?? 0) + parts.reduce((a,c)=>a+c);
    }
  }
  return {unit,buckets,skipped,from,to};
}

function fightAxisMax(n) {
  let scale = 1;
  while(scale*10<n) scale *= 10;
  return [1,2,5,10].find(s=>s*scale>=n)*scale;
}

function fightChartValue(b) {
  return !b.present ? "无记录" : b.value===undefined ? "未知" : String(b.value)+(b.partial ? "（待核）" : "");
}

function fightPlot(buckets,metric) {
  const main = Math.max(1,...buckets.map(b=>b.value??0));
  const colors = {medicine:"药剂（含临期）",stone:"源石"};
  const lines = Object.keys(colors).filter(key=>buckets.some(b=>b[key]>0));
  const axis = fightAxisMax(Math.max(0,...lines.flatMap(key=>buckets.map(b=>b[key]??0))));
  const step = 44, width = Math.max(1,buckets.length)*step;
  const bars = buckets.map((b,i)=>{
    const x = step*(i+0.5), h = (b.value??0)/main*106;
    const tip = [b.label,metric+" "+fightChartValue(b),...lines.map(k=>colors[k]+" "+(b[k]??"—"))].join(" · ");
    return `<g><title>${escapeHtml(tip)}</title><rect x="${x-step/2}" width="${step}" height="136" fill="transparent"/>
      <rect class="fightBar" x="${x-13}" y="${116-h}" width="26" height="${h}" opacity="${b.partial ? .35 : .75}"/>
      <text x="${x}" y="133">${b.tick}</text>
      ${b.partial ? `<text x="${x}" y="14">?</text>` : ""}</g>`;
  }).join("");
  const overlays = lines.map(key=>{
    const y = b => 116-b[key]/axis*106;
    return `<g class="fightLine ${key}">${buckets.map((b,i)=>{
      if (!fightCount(b[key])) return "";
      const x = step*(i+0.5), prev = buckets[i-1];
      return (fightCount(prev?.[key]) ? `<line x1="${x-step}" y1="${y(prev)}" x2="${x}" y2="${y(b)}"/>` : "") +
        `<circle cx="${x}" cy="${y(b)}" r="3"/>`;
    }).join("")}</g>`;
  }).join("");
  return `<p class="fightChartLegend">柱高上限 ${main}${lines.length ? ` · 折线上限 ${axis} ${lines.map(k=>
    `<span class="fightLine ${k}">${k==="stone" ? "┄" : "━"} ${colors[k]}</span>`).join(" ") }` : ""}</p>
    <div class="fightChartScroll" role="region" tabindex="0" aria-label="作战趋势图">
      <svg role="img" aria-label="${escapeHtml(metric)}趋势，具体数值见下方数据表" viewBox="0 0 ${width} 142" width="${width}" height="142">
        <path d="M0 116 H${width}" stroke="currentColor" opacity=".45"/>${bars}${overlays}</svg>
    </div>
    <details><summary>查看趋势数值</summary>${fightTable("chart","时段明细",["时段","数值",...lines.map(k=>colors[k])],
      buckets.map(b=>[b.label, fightChartValue(b), ...lines.map(k=>b[k]??(b.present?"未知":"无记录"))]))}</details>`;
}

function fightChart(stats,sessions,today,offset) {
  const chart = fightChartData(stats,sessions,today,offset);
  if (!chart) return "";
  const {unit,buckets,skipped,from,to} = chart;
  const metric = stats.focus ? stats.focus.name+"（件）" : "理智";
  return `<section class="fightChart" aria-label="作战趋势"><h4>${escapeHtml(metric)}趋势 · 按${unit}</h4>
    <p class="formNote">${from} 至 ${to}${unit==="小时" ? " · 按区服时间从 04:00 开始，每段归到首次结算所在小时。" : ""}
      ${skipped ? `有 ${skipped} 段时间无法核对，未计入小时图。` : ""}
      ${buckets.some(b=>b.partial) ? "问号表示回执不全或待核，仅显示已知小计。" : ""}</p>
    ${buckets.some(b=>b.present) ? fightPlot(buckets,metric) : ""}</section>`;
}
