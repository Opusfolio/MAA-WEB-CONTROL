// Use only filteredRuns' closed, identity-scoped projection. No live plan or cached selection.
function infrastSamples(runs) {
  const items = [];
  let listed = 0;
  // runTime has already required UTC. Keep the fractional ordering across formats.
  const stamp = t => t.slice(0, 19) + (t.match(/\.(\d+)/)?.[1] || "").padEnd(9, "0");
  for (const run of runs) {
    if (run.simulated !== false) continue;
    const steps = run.steps.filter(s => s.kind === "Infrast");
    listed += steps.length;
    if (!steps.length || run.omitted !== 0 || !(runSeconds(run) > 0) ||
        !["completed", "partial", "failed", "stopped", "interrupted"].includes(run.status)) continue;
    const completed = steps.filter(s => s.status === "completed" || s.chainEnded);
    // The executor is serial. Don't choose between duplicate completions or
    // overlapping chains. A recovered attempt is not itself a completion.
    if (new Set(completed.map(s => s.order)).size !== completed.length ||
        completed.some((s, i) => i && stamp(s.started_at) < stamp(completed[i - 1].ended_at))) continue;
    for (const step of completed) {
      const data = step.infrast, seconds = runSeconds(step);
      if (!data || data.truncated || !(seconds > 0) || stamp(step.started_at) < stamp(run.started_at) ||
          stamp(step.ended_at) > stamp(run.ended_at)) continue;
      const known = data.rooms.reduce((sum, room) => sum + (room.elapsed_ms ?? 0), 0);
      if (known > seconds * 1000 + 1e-6) continue; // Visits cannot outlast their chain.
      // This is an intent pattern, NOT a fingerprint of names, products or the schedule file.
      const plan = data.planned && JSON.stringify([data.plan_index, Object.keys(data.planned).sort().map(k => [k, data.planned[k]])]);
      const rooms = data.rooms.map(r => `${r.facility}:${r.index}:` +
        (!r.assistant_visits ? "regular" : r.assistant_visits === r.visits ? "assistant" : "both")).sort().join(";");
      items.push({ run, step, data, plan, rooms, ms:seconds * 1000, end:stamp(step.ended_at),
        runStart:stamp(run.started_at), runEnd:stamp(run.ended_at) });
    }
  }
  items.sort((a, b) => a.end === b.end ? 0 : a.end > b.end ? -1 : 1);
  return { items, excluded:listed - items.length };
}

function infrastComparison(items, current) {
  const peers = new Map();
  if (current.plan) {
    for (const row of items) {
      if (row.plan !== current.plan || row.runEnd > current.runStart || peers.has(row.run.id)) continue;
      peers.set(row.run.id, row); // Newest matching step only, one vote per earlier run.
    }
  }
  const history = { count:peers.size, shifts:0, visited:0, confirmed:0 };
  const durations = [], times = new Map();
  for (const row of peers.values()) {
    const signals = infrastShiftSignals(row.data);
    for (const key of ["shifts", "visited", "confirmed"]) history[key] += signals[key].length;
    if (!current.rooms || row.rooms !== current.rooms) continue;
    durations.push(row.ms);
    for (const r of row.data.rooms) {
      if (r.elapsed_ms === null) continue;
      const key = `${r.facility}:${r.index}`;
      if (!times.has(key)) times.set(key, []);
      times.get(key).push(r.elapsed_ms);
    }
  }
  const median = values => {
    if (!values?.length) return null;
    values.sort((a, b) => a - b);
    const mid = Math.floor(values.length / 2);
    return { count:values.length, ms:values.length % 2 ? values[mid] : (values[mid - 1] + values[mid]) / 2 };
  };
  const ranking = current.data.rooms.map(room => ({room, reference:median(times.get(`${room.facility}:${room.index}`))}));
  ranking.sort((a, b) => (b.room.elapsed_ms ?? -1) - (a.room.elapsed_ms ?? -1));
  return { history, reference:median(durations), ranking, signals:infrastShiftSignals(current.data) };
}

function infrastMillis(ms) {
  if (ms === null) return "耗时未知";
  if (ms < 1) return "不足 1 毫秒";
  return ms < 1000 ? `${Number(ms.toFixed(1))} 毫秒` : `${Number((ms / 1000).toFixed(2))} 秒`;
}

function infrastBaseline(ms, ref) {
  if (!ref) return "无可比计时";
  const label = `此前 ${ref.count} 轮中位 ${infrastMillis(ref.ms)}`;
  if (ms === null) return label;
  const delta = ms - ref.ms;
  const change = Math.abs(delta) < 1e-6 ? "持平" : `${delta > 0 ? "多" : "少"} ${infrastMillis(Math.abs(delta))}`;
  return `${label} · ${change}`;
}

function infrastSampleLabel({run, step, data}) {
  const shift = data.plan_index === null ? "未记班号" : `派发班次 #${data.plan_index + 1}`;
  const started = step.started_at.slice(0, 19).replace("T", " ");
  return `游戏日 ${run.day} · ${shift} · 第 ${step.order} 步第 ${step.attempt} 次 · ${started} UTC`;
}

function renderInfrastCoverage(data, signals, history) {
  const { shifts, visited, confirmed } = signals;
  if (!shifts.length) return `<p>${data.planned ? "这一步没有计划换人的房间。" : "未留存派发时的房间安排，不能计算换班信号覆盖率或做历史对比。"}</p>`;
  const meter = (title, count, previous) => `<div>${title} <b>${count}/${shifts.length} 间</b>
    <progress max="${shifts.length}" value="${count}" aria-hidden="true"></progress>
    ${history.count ? `<small>此前 ${history.count} 轮合计 ${previous}/${history.shifts} 间次</small>` : ""}</div>`;
  const missing = (label, list) => list.length ? `<p>${label}：${list.map(infrastRoomName).join("、")}</p>` : "";
  return `<h4>计划换人 · ${shifts.length} 间</h4>
    <div class="shiftCoverage">${meter("进房", visited.length, history.visited)}${meter("见确认信号", confirmed.length, history.confirmed)}</div>
    <p>按房间计，扣除助理操作。确认信号不代表换班成功。</p>
    ${missing("未见进房", shifts.filter(r => !r.observed))}
    ${missing("已进房、未见确认", visited.filter(r => !confirmed.includes(r)))}`;
}

function renderInfrastAnalysis(samples, index) {
  const current = samples.items[index];
  if (!current) return "<p>没有可分析的回执，请刷新记录。</p>";
  const { data, run, ms } = current;
  const { ranking, reference, history, signals } = infrastComparison(samples.items, current);
  const max = ranking[0]?.room.elapsed_ms;
  const pending = data.process.reduce((n, p) => n + p.errors - p.recovered, 0);
  const rooms = ranking.map(({room:r, reference:ref}) => {
    const remarks = [`进房 ${r.visits} 次`, r.assistant_visits && `含助理 ${r.assistant_visits} 次`,
      r.swipes && `列表滑动 ${r.swipes} 次`, r.kept && `曾保持原样：${infrastKept[r.kept]}`];
    return `<li><div><b>${infrastRoomName(r)}</b> · ${infrastMillis(r.elapsed_ms)}
      ${r.elapsed_ms === null ? "" : `<progress max="${max}" value="${r.elapsed_ms}" aria-hidden="true"></progress>`}</div>
      <div>${infrastBaseline(r.elapsed_ms, ref)}<small>${remarks.filter(Boolean).join(" · ")}</small>
      ${r.issues.length ? `<strong>需核对：${r.issues.map(i => infrastReviewIssues[i]).join("、")}</strong>` : ""}</div></li>`;
  }).join("");
  return `<p>${infrastSampleLabel(current)} · 整轮：${runStatuses[run.status]}</p>
    <div class="infrastStepTime"><b>基建步骤 ${infrastMillis(ms)}</b> · ${infrastBaseline(ms, reference)}</div>
    ${pending ? `<strong>流程异常 ${pending} 次未见对应子链完成，请核对步骤回执。</strong>` : ""}
    ${renderInfrastCoverage(data, signals, history)}
    <h4>房间累计耗时 · 从长到短</h4>
    <p>从进房到下次进房或任务链结束，含切换等待和重进。条长相对本步最久的已计时房间。</p>
    ${rooms ? `<ol>${rooms}</ol>` : "<p>未见进房回执，不代表没有执行。</p>"}`;
}

function renderInfrastInsights(runs, index = 0) {
  const samples = infrastSamples(runs);
  const { items, excluded } = samples;
  if (!items.length && !excluded) return "";
  const title = `基建耗时与换班信号 · ${items.length ? `${items.length} 步可查看` : "暂无可分析步骤"}`;
  return `<details class="infrastInsights"><summary>${title}</summary>
    <p>取筛选后所有页的非模拟记录，按基建完成时间从新到旧排列。未纳入 ${excluded} 条已列基建记录（如轮次执行中或待核、步骤跳过或未完成、回执截断或计时异常）。</p>
    ${!items.length ? "" : `<div class="runFilters"><label>选择步骤<select data-infrast-sample>
      ${items.map((s, i) => option(i, infrastSampleLabel(s), index)).join("")}</select></label>
      <button type="button" data-run-action="locate-infrast">定位到步骤回执</button></div>
    <p>参考本轮开始前已结束、班号和各房间安排类别相同的轮次，每轮取最近匹配的一步。耗时还须进过相同房间，助理参与情况一致。未对比名单或文件，不保证方案相同。</p>
    <div data-infrast-analysis aria-live="polite">${renderInfrastAnalysis(samples, index)}</div>`}
  </details>`;
}
