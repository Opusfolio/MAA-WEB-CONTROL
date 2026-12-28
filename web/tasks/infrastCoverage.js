// Use the host's half-open partition. Never select a plan from the browser clock.
function shiftCoverage(windows, count) {
  let cursor = 0;
  const totals = {single:0, gap:0, overlap:0};
  if (!Array.isArray(windows) || !windows.length || windows.length > 1440) return null;
  for (const row of windows) {
    if (row?.start !== cursor || !Number.isInteger(row.end) || row.end <= cursor || row.end > 1440 ||
        !Array.isArray(row.choices) || row.choices.length > count || new Set(row.choices).size !== row.choices.length ||
        !row.choices.every(i => Number.isInteger(i) && i >= 0 && i < count)) return null;
    totals[row.choices.length === 1 ? "single" : row.choices.length ? "overlap" : "gap"] += row.end - cursor;
    cursor = row.end;
  }
  return cursor === 1440 ? totals : null;
}

function renderShiftCoverage({plans, windows, mode, source}, title) {
  const totals = shiftCoverage(windows, plans.length);
  if (!totals) {
    // Resource clocks can be invalid in a legacy fixed or rotating file. The
    // backend then returns a warning and no partition, not 24 hours of gaps.
    if (source === "resource" && !windows.length) return '<p class="shiftWarn">时段表不可用，无法统计空档和重叠。</p>';
    throw new Error("全天时段表不完整，请重新核对，未应用。");
  }
  if (!plans.some(p => p.period?.length) && mode !== "period") return "<p>未设置时段，当前选班策略不使用时段表。</p>";
  const problems = totals.gap || totals.overlap;
  const stripes = windows.map(({start, end, choices}) => {
    const [type, height] = !choices.length ? ["gap", 4] : choices.length === 1 ? ["single", 12] : ["overlap", 20];
    return `<rect class="${type}" x="${start}" y="${(20 - height) / 2}" width="${end - start}" height="${height}"/>`;
  }).join("");
  return `<section class="shiftCoverage" aria-label="主机全天时段覆盖">
    <h3>主机全天时段${mode === "period" ? "" : " · 当前策略不使用"}</h3>
    <svg viewBox="0 0 1440 20" preserveAspectRatio="none" aria-hidden="true">${stripes}</svg>
    <div class="shiftTicks" aria-hidden="true"><span>00</span><span>06</span><span>12</span><span>18</span><span>24</span></div>
    <p>单班覆盖 ${totals.single} 分钟 · <span class="${totals.gap ? "shiftWarn" : ""}">空档 ${totals.gap} 分钟</span> · <span class="${totals.overlap ? "shiftOverlap" : ""}">重叠 ${totals.overlap} 分钟</span></p>
    <details class="shiftWindows" ${problems ? "open" : ""}>
      <summary>全天时段表 · ${problems ? "有空档或重叠" : "完整覆盖"}</summary>
      <p>按主机钟面统计，含开始、不含结束。同班重叠只算一次。按时段选班时遇到空档或多班同时命中会中止，不改用第一班。</p>
      ${windows.map(w => `<div class="shiftSlot ${w.choices.length === 1 ? "" : "shiftWarn"}">
        <span>${shiftClock(w.start)}–${shiftClock(w.end)}</span><span>${w.choices.length ? (w.choices.length > 1 ? "重叠：" : "") + w.choices.map(title).join("、") : "空档"}</span></div>`).join("")}
    </details></section>`;
}
