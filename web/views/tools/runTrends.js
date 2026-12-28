// Input is the deduplicated, projected selection, before history pagination.
function renderRunTrends(runs) {
  if (!runs.length) return "";
  const real = runs.filter(run => run.simulated === false && validFightDay(run.day));
  if (!real.length) return '<p class="runTrends">近 7 个游戏日：当前筛选没有可定位游戏日的非模拟轮次。</p>';

  const latest = real.reduce((day, run) => run.day > day ? run.day : day, "");
  // Calendar arithmetic only; day already reflects the server's reset boundary.
  const end = Date.parse(latest + "T00:00:00Z");
  const empty = () => ({ total: 0, success: 0, elapsed: 0, timed: 0, base: 0, steps: 0 });
  const days = new Map();
  for (let i = 6; i >= 0; i--) {
    days.set(new Date(end - i * 86400000).toISOString().slice(0, 10), empty());
  }

  let longest = null;
  for (const run of real) {
    const stats = days.get(run.day);
    if (!stats || !["completed", "partial", "failed", "stopped", "interrupted"].includes(run.status)) continue;
    stats.total++;
    if (run.status === "completed") stats.success++;
    const elapsed = runSeconds(run);
    if (elapsed !== null) {
      stats.elapsed += elapsed;
      stats.timed++;
    }
    for (const step of run.steps) {
      if (step.kind !== "Infrast" || step.status !== "completed") continue;
      const value = runSeconds(step);
      if (value === null) continue;
      stats.base += value;
      stats.steps++;
      if (!longest || value > longest.value) longest = { day: run.day, value };
    }
  }

  const sum = empty();
  for (const day of days.values()) {
    for (const key of Object.keys(sum)) sum[key] += day[key];
  }
  const secondsText = value => value > 0 && value < 0.1 ? "&lt;0.1" : Number(value.toFixed(1));
  const mean = (value, count, unit) => count ? `${secondsText(value / count)}<small>${count} ${unit}</small>` : "—";
  function cells(s) {
    const rate = s.total ? `${Number((100 * s.success / s.total).toFixed(1))}%<small>${s.success}/${s.total}</small>` : "—";
    const errors = s.total - s.success;
    return `<td>${rate}</td><td>${errors ? `<strong>${errors}</strong>` : s.total ? 0 : "—"}</td>
      <td>${mean(s.elapsed, s.timed, "轮")}</td><td>${mean(s.base, s.steps, "步")}</td>`;
  }
  const rows = [...days].map(([day, stats]) => `<tr><th scope="row"><time datetime="${day}">${day.slice(5).replace("-", "/")}</time></th>${cells(stats)}</tr>`).join("");
  return `<section class="runTrends" aria-label="近 7 个游戏日运行趋势">
    <h4>近 7 个游戏日 · 截至 ${latest}</h4>
    <p>以筛选中最新非模拟轮次的开始游戏日为准。仅统计当前筛选下保留的历史，非全量。— 表示无可用样本。</p>
    <table aria-label="逐日成功率、异常轮数与平均耗时（秒）">
      <thead><tr><th scope="col">日期</th><th scope="col">成功率</th><th scope="col">异常</th><th scope="col">整轮<small>平均秒数</small></th><th scope="col">基建<small>平均秒数</small></th></tr></thead>
      <tbody>${rows}</tbody><tfoot><tr><th scope="row">七日</th>${cells(sum)}</tr></tfoot>
    </table>
    ${loginTrend(real.filter(run => days.has(run.day)))}
    <p>${longest ? `基建单步最长 ${secondsText(longest.value)} 秒 · ${longest.day}（共 ${sum.steps} 步）` : "暂无可计时的已完成基建步骤。"}</p>
    <details><summary>成功率与耗时口径</summary>
      <p>成功率 = 已完成轮数 /（已完成 + 异常）。部分完成、失败、已停止、已中断各计一次异常。模拟、跳过、执行中、待复核和未确认等不计入。</p>
      <p>登录失效另按轮计，包括执行中和待复核的定时轮次。同轮再次失效只计一轮需核对。受阻项恢复不等于整轮成功。</p>
      <p>整轮取上述轮次，基建只取其中已列出且已完成的换班步骤，分别按有效样本求平均。起止时间缺失或倒序不计时。</p>
    </details></section>`;
}
