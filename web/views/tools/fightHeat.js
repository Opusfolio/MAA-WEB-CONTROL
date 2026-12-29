// Yearly activity is computed from the latest scoped reports. Only the year
// and the controls needed to return from a day are retained by the UI.
function fightHeatData(entries,year,item,today) {
  if (!validFightDay(year+"-01-01") || !validFightDay(today) || year>today.slice(0,4)) return null;
  const daily = new Map();
  for(const {row} of entries) {
    if (row.day.slice(0,4)!==year || row.day>today) continue;
    const b = daily.get(row.day) || {present:true};
    const {n,partial} = fightChartMetric(row,item);
    if (partial) b.partial = true;
    if (n!==null) b.value = (b.value??0)+n;
    daily.set(row.day,b);
  }
  const values = [...daily.values()].filter(b=>!b.partial && b.value>0).map(b=>b.value).sort((a,b)=>a-b);
  const cuts = [0.25,0.5,0.75].map(q=>values[Math.floor((values.length-1)*q)]??0);
  for(const b of daily.values()) {
    b.level = b.partial ? "unknown" : !b.value ? 0 : 1+cuts.filter(c=>b.value>c).length;
  }
  const first = year+"-01-01";
  const lead = (new Date(first+"T00:00:00Z").getUTCDay()+6)%7;
  const count = (Date.parse(year+"-12-31")-Date.parse(first))/86400000+1;
  return {daily,lead,count,cuts};
}

function fightHeatGrid(entries,year,item,today) {
  const data = fightHeatData(entries,year,item,today);
  if (!data) return "";
  const {daily,lead,count} = data;
  const metric = item ? item.name+"（件）" : "理智";
  const days = Array.from({length:lead},()=>"");
  for(let i=0;i<count;i++) days.push(fightDatePlus(year+"-01-01",i));
  const cell = day=>{
    const b = daily.get(day);
    if (!b) return `<span class="fightHeatBlank" aria-hidden="true">${day && day<=today ? day.slice(-2) : ""}</span>`;
    const label = escapeHtml(day+" · "+metric+" "+fightChartValue(b));
    return `<button type="button" data-fight-action="heatDay" data-report-date="${day}" data-level="${b.level}"
      aria-label="${label}" title="${label}">${day.slice(-2)}${b.partial ? "?" : ""}</button>`;
  };
  const weeks = [];
  for(let i=0;i<days.length;i+=7) {
    const week = days.slice(i,i+7);
    const month = week.find(day=>day.endsWith("-01"));
    weeks.push(`<div class="fightHeatWeek"><strong>${month ? Number(month.slice(5,7))+"月" : ""}</strong>
      ${week.map(cell).join("")}</div>`);
  }
  return `<p class="formNote">${year} 年 · ${escapeHtml(metric)}。颜色按有记录的正值分四档，越深越多。问号表示未知或待核。选择带边框的日期查看日报。</p>
    <div class="fightHeatGrid" role="region" aria-label="年度作战热力图" tabindex="0">
      <div class="fightHeatWeek fightHeatAxis" aria-hidden="true"><strong></strong>${Array.from("一二三四五六日",d=>`<span>${d}</span>`).join("")}</div>
      ${weeks.join("")}</div>`;
}

function fightTrendPanel(stats,sessions,today,offset) {
  if (stats.filter.period!=="year" || !validFightDay(today)) return fightChart(stats,sessions,today,offset);
  const entries = sessions.filter(e=>fightMatches(e,stats.filter) && e.row.day<=today);
  const years = [...new Set(entries.map(e=>e.row.day.slice(0,4)))].sort().reverse();
  if (!years.length) return "";
  if (fightHeatYear && !years.includes(fightHeatYear)) fightHeatYear = years[0];
  return `<div class="fightFilters fightMaterial"><label>年度图表<select data-fight-filter="heat">
    ${option("", "趋势图",fightHeatYear)}${years.map(year=>option(year,year+" 年热力图",fightHeatYear)).join("")}
    </select></label></div>` +
    (fightHeatYear ? fightHeatGrid(entries,fightHeatYear,stats.focus,today) : fightChart(stats,sessions,today,offset));
}

function fightHeatAction(button,reports,today,offset) {
  const root = button.closest(".fightStats");
  const jump = button.dataset.fightAction==="heatDay";
  const day = jump ? button.dataset.reportDate : fightHeatReturn?.day;
  if (jump) {
    if (!validFightDay(day) || !validFightDay(today) || day>today || day.slice(0,4)!==fightHeatYear ||
        fightFilter.period!=="year" || !fightSessions(reports).some(e=>e.row.day===day && fightMatches(e,fightFilter))) return;
    fightHeatReturn = {filter:{...fightFilter},item:fightItem,day,page:fightPage};
    fightPage = 0;
    Object.assign(fightFilter,{period:"day",from:day,to:day});
  } else {
    if (!fightHeatReturn) return;
    fightFilter = fightHeatReturn.filter;
    fightItem = fightHeatReturn.item;
    fightPage = fightHeatReturn.page;
    fightHeatReturn = null;
  }
  const controls = root.querySelectorAll("[data-fight-filter]");
  for (const el of controls) {
    if (Object.hasOwn(fightFilter,el.dataset.fightFilter)) el.value = fightFilter[el.dataset.fightFilter];
  }
  root.querySelector("[data-fight-results]").innerHTML = fightResults(fightSessions(reports),today,offset);
  const target = jump ? '[data-fight-action="heatBack"]' : `[data-report-date="${day}"]`;
  root.querySelector(target)?.focus();
}
