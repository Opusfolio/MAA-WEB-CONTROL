// Mirror the archive's closed projection, not raw callback fields or the current plan.
const infrastReviewNames = {
  Mfg: "制造站", Trade: "贸易站", Power: "发电站", Control: "控制中枢", Reception: "会客室",
  Office: "办公室", Dorm: "宿舍", Processing: "加工站", Training: "训练室", Recycle: "回收站", AssistantChange: "更换助理"
};
const infrastReviewIssues = { staff: "可用干员不足", product: "产品不符或识别、切换异常", group: "编组匹配失败" };
const infrastIntents = { skip:"跳过", keep:"未指定换人", roster:"名单或候选", group:"干员编组", auto:"自动补位" };
const infrastKept = {
  facility_empty:"设施排班为空", room_no_intent:"未指定换人", candidates_working:"候选均在岗",
  candidates_low_mood:"候选心情不符", candidates_unavailable:"未选到可用候选，请核对名单"
};

const infrastActions = {
  Dorm: {transfer: "调动在岗干员二次确认"},
  Reception: {exchange: "点击开启交流", recheck: "仍见开启按钮，需复核", send: "进入赠送流程",
    send_confirm: "赠送确认操作", quick_send: "快捷传递重复线索操作"}
};

function projectInfrast(value) {
  const shape = (v, keys, optional = []) => v && typeof v === "object" && !Array.isArray(v) &&
    keys.every(key => Object.hasOwn(v, key)) && Object.keys(v).every(key => keys.includes(key) || optional.includes(key));
  const count = (v, min = 0, max = 9999) => Number.isSafeInteger(v) && v >= min && v <= max;
  const known = v => typeof v === "string" && Object.hasOwn(infrastReviewNames, v);
  if (!shape(value, ["plan_index", "rooms", "process", "truncated"], ["planned", "assistant", "layout_failed_attempts"])) return null;
  const { plan_index, rooms, process, truncated } = value;
  if (!(plan_index === null || count(plan_index, 0, 2147483647)) || typeof truncated !== "boolean" ||
      !Array.isArray(rooms) || rooms.length > 32 || !Array.isArray(process) ||
      process.length > Object.keys(infrastReviewNames).length + 1) return null;
  const data = { plan_index, rooms: [], process: [], truncated };
  if (Object.hasOwn(value, "layout_failed_attempts")) {
    if (!count(value.layout_failed_attempts, 0, 99)) return null;
    data.layout_failed_attempts = value.layout_failed_attempts;
  }
  if (Object.hasOwn(value, "assistant")) {
    if (!["failed", "unconfirmed"].includes(value.assistant)) return null;
    data.assistant = value.assistant;
  }
  if (Object.hasOwn(value, "planned")) {
    const plan = value.planned;
    if (!count(plan_index, 0, 31) || !plan || typeof plan !== "object" || Array.isArray(plan) ||
        !count(Object.keys(plan).length, 1, 10)) return null;
    data.planned = {};
    for (const [facility, entries] of Object.entries(plan)) {
      if (!known(facility) || facility === "AssistantChange" || !Array.isArray(entries) || !count(entries.length, 1, 9) ||
          ![...entries].every(i => typeof i === "string" && Object.hasOwn(infrastIntents, i))) return null;
      data.planned[facility] = [...entries];
    }
  }
  if (!(rooms.length || process.length || data.planned || data.assistant || Object.hasOwn(data, "layout_failed_attempts"))) return null;
  for (const room of rooms) {
    if (!shape(room, ["facility", "index", "visits", "elapsed_ms", "operators", "confirms", "issues"],
               ["swipes", "kept", "actions", "assistant_visits", "assistant_confirms"])) return null;
    const { facility, index, visits, elapsed_ms, operators, confirms, issues } = room;
    if (!known(facility) || !count(index, 0, 31) || !count(visits, 1) || !count(operators) || !count(confirms) ||
        !(elapsed_ms === null || count(elapsed_ms, 1, 86400000)) || !Array.isArray(issues) || issues.length > 3 ||
        new Set(issues).size !== issues.length || ![...issues].every(i => typeof i === "string" && Object.hasOwn(infrastReviewIssues, i)) ||
        data.rooms.some(r => r.facility === facility && r.index === index)) return null;
    const row = { facility, index, visits, elapsed_ms, operators, confirms, issues: [...issues] };
    if (Object.hasOwn(room, "actions")) {
      if (facility === "Reception" && index !== 0) return null;
      const allowed = Object.keys(infrastActions[facility] || {});
      if (!shape(room.actions, [], allowed) || !Object.keys(room.actions).length ||
          !Object.values(room.actions).every(n => count(n, 1))) return null;
      row.actions = {...room.actions};
    }
    const hasVisits = Object.hasOwn(room, "assistant_visits"), hasConfirms = Object.hasOwn(room, "assistant_confirms");
    if (hasVisits !== hasConfirms) return null;
    if (hasVisits) {
      if (facility !== "Control" || index !== 0 || !count(room.assistant_visits, 1, visits) ||
          !count(room.assistant_confirms, 0, confirms)) return null;
      row.assistant_visits = room.assistant_visits;
      row.assistant_confirms = room.assistant_confirms;
    }
    if (Object.hasOwn(room, "swipes")) {
      if (!count(room.swipes, 1)) return null;
      row.swipes = room.swipes;
    }
    if (Object.hasOwn(room, "kept")) {
      if (typeof room.kept !== "string" || !Object.hasOwn(infrastKept, room.kept)) return null;
      row.kept = room.kept;
    }
    data.rooms.push(row);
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

function plannedInfrastRooms({ planned, rooms }) {
  return Object.entries(planned || {}).flatMap(([facility, list]) => list.map((intent, index) => ({
    facility, index, intent, observed:rooms.find(r => r.facility === facility && r.index === index &&
      r.visits > (r.assistant_visits || 0))
  })));
}

function infrastRoomName(r) {
  return `${infrastReviewNames[r.facility]} ${String(r.index + 1).padStart(2, "0")}`;
}

function infrastShiftSignals(data) {
  const shifts = plannedInfrastRooms(data).filter(r => !["skip", "keep"].includes(r.intent));
  const visited = shifts.filter(r => r.observed);
  const confirmed = visited.filter(r => r.observed.confirms > (r.observed.assistant_confirms || 0));
  return { shifts, visited, confirmed };
}

function infrastWarnings(data) {
  const warnings = infrastShiftSignals(data).shifts
    .filter(r => r.facility === "Dorm" && !r.observed?.confirms && !r.observed?.kept)
    .map(r => `宿舍 ${r.index + 1} 未见换班确认`);
  if (Object.hasOwn(data, "layout_failed_attempts")) {
    const tries = data.layout_failed_attempts;
    warnings.unshift("基建设施布局识别失败" + (tries ? `（尝试 ${tries} 次）` : ""));
  }
  if (data.assistant === "failed") warnings.push("更换助理失败");
  if (data.assistant === "unconfirmed") warnings.push("更换助理未见确认");
  return warnings;
}

function infrastSummary(data, status) {
  const { plan_index, rooms, process, truncated } = data;
  const total = key => rooms.reduce((n, r) => n + r[key], 0);
  const { shifts, visited, confirmed } = infrastShiftSignals(data);
  const review = rooms.filter(r => r.issues.length).length;
  const recovered = process.reduce((n, p) => n + p.recovered, 0);
  const pending = process.reduce((n, p) => n + p.errors, 0) - recovered;
  return [plan_index !== null && `派发班次 #${plan_index + 1}`, `${rooms.length} 间 · 进房 ${total("visits")} 次`,
    shifts.length && `计划换人 ${shifts.length} 间，其中已进房 ${visited.length} 间、见确认信号 ${confirmed.length} 间`,
    `排班 ${total("operators")} 次`, `确认信号 ${total("confirms")} 次`, review && `${review} 间需核对`,
    pending && `流程异常 ${pending} 次待核对`, recovered && `流程异常 ${recovered} 次后续子链完成`,
    ...(["running", "recovered"].includes(status) ? [] : infrastWarnings(data)), truncated && "部分回执未计入"].filter(Boolean).join(" · ");
}

function infrastBrief(value, status) {
  const data = projectInfrast(value);
  return data ? infrastSummary(data, status) : "";
}

function renderInfrastReview(value, status) {
  const data = projectInfrast(value);
  if (!data) return "";
  const name = infrastRoomName;
  const time = ms => ms === null ? "耗时未知" : ms < 1000 ? `约 ${ms} 毫秒` : `约 ${+(ms / 1000).toFixed(1)} 秒`;
  const longest = Math.max(0, ...data.rooms.map(r => r.elapsed_ms || 0));
  const slow = data.rooms.filter(r => r.elapsed_ms === longest);
  const unvisited = plannedInfrastRooms(data).filter(r => !r.observed)
    .map(r => `${name(r)}（${infrastIntents[r.intent]}）`).join("、");
  const plan = r => infrastIntents[data.planned?.[r.facility]?.[r.index]] || "所选设施排班中未列出";
  function actions(room) {
    if (!room.actions) return "";
    const summary = Object.entries(room.actions)
      .map(([key,n]) => `${infrastActions[room.facility][key]} ${n} 次`).join(" · ");
    const note = room.facility === "Dorm" ? "二次确认不计入排班确认信号。" : "操作次数不能证明交流已开启或线索已送达。";
    return `<div>${summary}</div><div>${note}</div>`;
  }
  const cards = data.rooms.map(r => `<li><div><strong>${name(r)}</strong> · ${time(r.elapsed_ms)}</div>
    ${data.planned ? `<div>计划：${plan(r)}</div>` : ""}
    <div>进房 ${r.visits} 次 · 排班 ${r.operators} 次 · 确认信号 ${r.confirms} 次</div>
    ${r.assistant_visits ? `<div>其中更换助理：进房 ${r.assistant_visits} 次 · 确认信号 ${r.assistant_confirms} 次（不计入计划换人）</div>` : ""}
    ${r.swipes ? `<div>干员列表滑动回执 ${r.swipes} 次</div>` : ""}
    ${actions(r)}
    ${r.kept ? `<div>曾保持原样：${infrastKept[r.kept]}</div>` : ""}
    ${r.issues.length ? `<strong>需核对：${r.issues.map(i => infrastReviewIssues[i]).join("、")}</strong>` : ""}</li>`).join("");
  const signals = data.process.map(p => {
    const pending = p.errors - p.recovered;
    return `<div>${infrastReviewNames[p.facility] || "设施未定位"} · 流程异常 ${p.errors} 次` +
      (p.recovered ? `，其中 ${p.recovered} 次后对应子链完成（可能已恢复）` : "") +
      (pending ? `，<strong>${pending} 次未见对应子链完成，需核对</strong>` : "") + "</div>";
  }).join("");
  return `<section class="infrastReview" aria-label="基建房间回执">
    <strong>${infrastSummary(data, status)}</strong>${signals}
    ${Object.hasOwn(data, "layout_failed_attempts") ? "<div>请检查基建总览是否被遮挡、缩放是否正常，以及截图是否完整。</div>" : ""}
    ${unvisited ? `<div>排班中未见进房回执：${unvisited}。可能尚未到达、跳过或未上报。</div>` : ""}
    ${longest ? `<div>已计时房间中累计耗时最长：${slow.map(name).join("、")} · ${time(longest)}</div>` : ""}
    ${cards ? `<ul>${cards}</ul>` : ""}
    <small>耗时按进房到下次进房或任务链结束估算，含切换等待。排班与确认按钮仅为信号，不代表换班成功。</small>
  </section>`;
}
