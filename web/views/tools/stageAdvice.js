// The control service only sees the requested IDs. Keep quantities, purposes,
// ranking and all estimates on this side of the scoped inventory request.
function stageChoice(row, gap, asOf, history) {
  const integer = (n, max) => Number.isSafeInteger(n) && n > 0 && n <= max;
  if (!row || typeof row.code !== "string" || !/^(?:[A-Z0-9]{1,5}-){1,3}[0-9]{1,3}(?:-HARD)?$/.test(row.code)) return null;
  const {code, until, source, runs, sessions, battles, unit, amount, elapsed_ms:elapsed} = row;
  const windowSeconds = until === null ? Infinity : runSeconds({started_at:asOf, ended_at:until});
  if (!(windowSeconds > 0) || !integer(gap, 49999950) || !runTime(asOf)) return null;
  if (source === "calendar" && until) return {code, until, reason:"日历标注掉落，没有足够的可核实结算"};
  if (history !== true) return null;
  if (source === "observed") return {code, until, reason:"曾记录掉落，缺少逐轮核验或有效耗时"};
  if (source === "changed") return {code, until, reason:"历史单场理智不一致，未合并估算"};
  if (source !== "verified" || !integer(runs, 200) || !integer(sessions, 1000) || runs > sessions ||
      !integer(battles, sessions * 99999) || battles < sessions || !integer(unit,9999) ||
      !integer(amount, sessions * 2147483647) || !integer(elapsed, sessions * 86400000) || elapsed < 1000 * sessions) return null;
  const observed = {code, until, runs, sessions, battles, unit, amount};
  if (runs < 3 || battles < 5) return {...observed, reason:"样本不足，暂不估算"};
  const count = Math.ceil(gap * battles / amount);
  if (count > 9999) return {...observed, reason:"估算超过 9999 场，请拆分需求"};
  const seconds = Math.ceil(count * elapsed / (battles * 1000));
  if (seconds >= windowSeconds) return {...observed, reason:"预计触及或跨过开放边界，请届时重新核对"};
  const finish = new Date(Date.parse(asOf) + seconds * 1000);
  if (finish.getUTCFullYear() > 9999) return null;
  return {...observed, count, cost:count * unit, seconds, finish:finish.toISOString().replace(/\.\d+Z$/, "Z")};
}

function stageChoices(rows, gap, asOf, history) {
  if (!Array.isArray(rows) || rows.length > 32) return null;
  const choices = [], codes = new Set();
  for (const row of rows) {
    const choice = stageChoice(row, gap, asOf, history);
    if (!choice || codes.has(choice.code)) return null;
    codes.add(choice.code);
    choices.push(choice);
  }
  return choices.sort((a,b) => Number(!!a.reason) - Number(!!b.reason) || (a.cost ?? 0) - (b.cost ?? 0) ||
    (a.seconds ?? 0) - (b.seconds ?? 0) || (b.runs ?? 0) - (a.runs ?? 0) || a.code.localeCompare(b.code));
}

function stageChoiceText(row, first) {
  const {code, runs, sessions, battles, amount, unit, count, cost, seconds, finish, until, reason} = row;
  const rate = amount ? unit * battles / amount : null;
  const sample = runs ? `<p>${runs} 次运行 · ${sessions} 段作战 · ${battles} 场掉 ${amount} 件 · 每场 ${unit} 理智</p>` : "";
  const estimate = reason ? `<p>${reason}</p>` : `<p>历史每件 ${rate < 0.01 ? "不足 0.01" : rate.toFixed(2)} 理智 · 预计 ${count} 场，需 ${cost} 理智</p>
      <p>连续作战约 ${Math.ceil(seconds/60)} 分钟 · 预计完成 ${finish}</p>`;
  return `<div class="stageOption"><strong>${first && !reason ? "优先参考 · " : ""}${code}</strong>${sample}${estimate}
    ${until ? `<p class="materialWarn">仅核对到 ${until}，届时请重查开放状态。</p>` : ""}</div>`;
}

function materialStageSummary(result, names, advice) {
  if (!result.summary.some(row => row.gap > 0)) return "";
  const unavailable = '<p class="materialWarn">关卡资料不可核对，保留库存结果，不推荐关卡。</p>';
  if (!advice || typeof advice.day !== "string" || !validFightDay(advice.day) || typeof advice.history !== "boolean" ||
      !Array.isArray(advice.rows) || advice.rows.length !== result.summary.length ||
      advice.rows.some((r,i) => r?.item_id !== result.summary[i].key)) return unavailable;
  let body = "";
  for (const [i, row] of result.summary.entries()) {
    const {key, gap} = row;
    if (!(gap > 0)) continue;
    const title = names.get(key) ? `${escapeHtml(names.get(key))}（${key}）` : `ID ${key}`;
    const entries = stageChoices(advice.rows[i].stages, gap, result.asOf, advice.history);
    if (entries === null) return unavailable;
    const more = entries.length > 1 ? `<details><summary>其余 ${entries.length-1} 个候选</summary>
      ${entries.slice(1).map(c => stageChoiceText(c, false)).join("")}</details>` : "";
    body += `<div class="stageMaterial"><strong>${title} · 缺 ${gap}</strong>
      ${entries.length ? stageChoiceText(entries[0], true) : "<p>本地开放日历中没有匹配的掉落线索。</p>"}${more}</div>`;
  }
  return `<section class="stageAdvice"><h3>关卡建议 · 游戏日 ${advice.day}</h3>
    <p>只看有明确缺口的材料。先比预计总理智，再比耗时。每种材料单独试算，未抵扣副产物，不要直接相加。</p>
    ${advice.history ? "" : '<p class="materialWarn">历史不可用，仅列活动日历线索。</p>'}
    <p>按读取时刻起算（UTC），假设理智充足、连续作战。掉落有波动，不保证刷够；本地日历不能证明实际开放或已经解锁。</p>
    ${body}<details><summary>样本与算法</summary><p>取近 30 个游戏日、同配置身份、非模拟且已完成的可核实三星普通作战。至少 3 次运行、合计 5 场才估算。未掉目标材料的有效样本也算场次；旧战报只有线索。</p>
    <p>场次 = 缺口 × 样本总场次 ÷ 总掉落，向上取整。耗时按完整作战步骤的每场均值推算，含步骤内导航和结算，不计排队、补理智或其他任务。到达日历边界前可能刷不完的候选不参与排序推荐。</p></details></section>`;
}
