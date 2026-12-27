// Mirror the archive's closed projection, not raw callback fields or the current plan.
const infrastReviewNames = {
  Mfg: "制造站", Trade: "贸易站", Power: "发电站", Control: "控制中枢", Reception: "会客室",
  Office: "办公室", Dorm: "宿舍", Processing: "加工站", Training: "训练室", Recycle: "回收站", AssistantChange: "更换助理"
};
const infrastReviewIssues = { staff: "可用干员不足", product: "产品不符或识别、切换异常", group: "编组匹配失败" };

function projectInfrast(value) {
  const shape = (v, keys) => v && typeof v === "object" && !Array.isArray(v) &&
    Object.keys(v).length === keys.length && keys.every(key => Object.hasOwn(v, key));
  const count = (v, min = 0, max = 9999) => Number.isSafeInteger(v) && v >= min && v <= max;
  const known = v => typeof v === "string" && Object.hasOwn(infrastReviewNames, v);
  if (!shape(value, ["plan_index", "rooms", "process", "truncated"])) return null;
  const { plan_index, rooms, process, truncated } = value;
  if (!(plan_index === null || count(plan_index, 0, 2147483647)) || typeof truncated !== "boolean" ||
      !Array.isArray(rooms) || rooms.length > 32 || !Array.isArray(process) ||
      process.length > Object.keys(infrastReviewNames).length + 1 || !(rooms.length || process.length)) return null;
  const data = { plan_index, rooms: [], process: [], truncated };
  for (const room of rooms) {
    if (!shape(room, ["facility", "index", "visits", "elapsed_ms", "operators", "confirms", "issues"])) return null;
    const { facility, index, visits, elapsed_ms, operators, confirms, issues } = room;
    if (!known(facility) || !count(index, 0, 31) || !count(visits, 1) || !count(operators) || !count(confirms) ||
        !(elapsed_ms === null || count(elapsed_ms, 1, 86400000)) || !Array.isArray(issues) || issues.length > 3 ||
        new Set(issues).size !== issues.length || ![...issues].every(i => typeof i === "string" && Object.hasOwn(infrastReviewIssues, i)) ||
        data.rooms.some(r => r.facility === facility && r.index === index)) return null;
    data.rooms.push({ facility, index, visits, elapsed_ms, operators, confirms, issues: [...issues] });
  }
  for (const item of process) {
    if (!shape(item, ["facility", "errors", "recovered"])) return null;
    const { facility, errors, recovered } = item;
    if (!(known(facility) || facility === "unknown" && recovered === 0) || !count(errors, 1) || !count(recovered, 0, errors) ||
        data.process.some(p => p.facility === facility)) return null;
    data.process.push({ facility, errors, recovered });
  }
  return data;
}

function infrastSummary({ plan_index, rooms, process, truncated }) {
  const total = key => rooms.reduce((n, r) => n + r[key], 0);
  const review = rooms.filter(r => r.issues.length).length;
  const recovered = process.reduce((n, p) => n + p.recovered, 0);
  const pending = process.reduce((n, p) => n + p.errors, 0) - recovered;
  return [plan_index !== null && `派发班次 #${plan_index + 1}`, `${rooms.length} 间 · 进房 ${total("visits")} 次`,
    `排班 ${total("operators")} 次`, `确认信号 ${total("confirms")} 次`, review && `${review} 间需核对`,
    pending && `流程异常 ${pending} 次待核对`, recovered && `流程异常 ${recovered} 次后续子链完成`,
    truncated && "部分回执未计入"].filter(Boolean).join(" · ");
}

function infrastBrief(value) {
  const data = projectInfrast(value);
  return data ? infrastSummary(data) : "";
}

function renderInfrastReview(value) {
  const data = projectInfrast(value);
  if (!data) return "";
  const name = r => `${infrastReviewNames[r.facility]} ${String(r.index + 1).padStart(2, "0")}`;
  const time = ms => ms === null ? "耗时未知" : ms < 1000 ? `约 ${ms} 毫秒` : `约 ${+(ms / 1000).toFixed(1)} 秒`;
  const longest = Math.max(...data.rooms.map(r => r.elapsed_ms || 0));
  const slow = data.rooms.filter(r => r.elapsed_ms === longest);
  const cards = data.rooms.map(r => `<li><div><strong>${name(r)}</strong> · ${time(r.elapsed_ms)}</div>
    <div>进房 ${r.visits} 次 · 排班 ${r.operators} 次 · 确认信号 ${r.confirms} 次</div>
    ${r.issues.length ? `<strong>需核对：${r.issues.map(i => infrastReviewIssues[i]).join("、")}</strong>` : ""}</li>`).join("");
  const signals = data.process.map(p => {
    const pending = p.errors - p.recovered;
    return `<div>${infrastReviewNames[p.facility] || "设施未定位"} · 流程异常 ${p.errors} 次` +
      (p.recovered ? `，其中 ${p.recovered} 次后对应子链完成（可能已恢复）` : "") +
      (pending ? `，<strong>${pending} 次未见对应子链完成，需核对</strong>` : "") + "</div>";
  }).join("");
  return `<section class="infrastReview" aria-label="基建房间回执">
    <strong>${infrastSummary(data)}</strong>${signals}
    ${longest ? `<div>已计时房间中累计耗时最长：${slow.map(name).join("、")} · ${time(longest)}</div>` : ""}
    ${cards ? `<ul>${cards}</ul>` : ""}
    <small>耗时按进房到下次进房或任务链结束估算，含切换等待。排班与确认按钮仅为信号，不代表换班成功。</small>
  </section>`;
}
