let executionRecords = null;
let executionRecordsScope = "";
let executionRead = 0;

function resetExecutionRecords() {
  ++executionRead;
  executionRecords = null;
  executionRecordsScope = "";
  if (typeof resetRunHistory === "function") resetRunHistory();
  if (typeof resetFightStats === "function") resetFightStats();
  if (typeof resetRecognitionReview === "function") resetRecognitionReview();
}

function currentRecordsScope() {
  return JSON.stringify([currentToolsScope(), toolsIdentity, typeof profileSession === "undefined" ? "" : profileSession?.tag]);
}

function scopedExecutionRecords() {
  return executionRecordsScope === currentRecordsScope() && toolsReady() ? executionRecords : null;
}

function handleRecordControl(event, kind) {
  if (TOOLS_STATE.tab !== 6 || !event.target.isConnected) return false;
  const data = scopedExecutionRecords();
  const reports = data?.reports || [];
  if (kind === "change") return (typeof onRunHistoryChange === "function" && onRunHistoryChange(event, data)) ||
    (typeof onFightStatsChange === "function" && onFightStatsChange(event, reports, data?.game_day, data?.game_utc_offset)) ||
    (typeof onRecognitionReviewChange === "function" && onRecognitionReviewChange(event, data));
  return (typeof onRunHistoryClick === "function" && onRunHistoryClick(event, data)) ||
    (typeof onFightStatsClick === "function" && onFightStatsClick(event, reports, data?.game_day, data?.game_utc_offset)) ||
    (typeof onRecognitionReviewClick === "function" && onRecognitionReviewClick(event, data));
}

async function loadExecutionRecords() {
  const name = state.profile?.name;
  if (!name) return;
  const requestScope = currentToolsScope();
  if (!toolsReady()) await loadToolsStateFromServer();
  if (requestScope !== currentToolsScope()) return;
  if (!toolsReady()) throw new Error("请先重新载入当前配置，再读取执行记录。");
  const read = ++executionRead;
  const scope = currentRecordsScope();
  const query = new URLSearchParams({profile_name:name, identity:toolsIdentity});
  try {
    const tag = typeof profileSession === "undefined" ? null : profileSession?.tag;
    const records = await api(`/api/execution/state?${query}`, {headers:tag ? {"If-Match":tag} : {}});
    if (read !== executionRead || scope !== currentRecordsScope()) return;
    if (records?.identity !== undefined && records.identity !== toolsIdentity) throw new Error("识别来源已变化，请重新载入配置。");
    if (typeof resetRecognitionReview === "function") resetRecognitionReview();
    executionRecords = records;
    executionRecordsScope = scope;
  } catch (error) {
    if (read !== executionRead || scope !== currentRecordsScope()) return;
    executionRecords = null;
    if (typeof resetRecognitionReview === "function") resetRecognitionReview();
    throw error;
  } finally {
    if (read === executionRead && TOOLS_STATE.tab === 6) renderToolsView();
  }
}

function recordDrops(session) {
  return Object.values(session.drops || {}).filter(Boolean).map(drop =>
    `${escapeHtml(drop.name)} × ${escapeHtml(drop.quantity)}`).join("；") || "无已识别掉落";
}

function recordFightSummary(session) {
  const warning = session.uncertain_rounds === true ? " · 结算待核" : "";
  return `${escapeHtml(session.day)} · ${escapeHtml(session.stage)} · ${escapeHtml(session.battles)} 场${warning}`;
}

// Join by the server-issued run ID only. Never infer a link by time, plan or game day.
function renderLinkedReceipts(data, id) {
  const links = rows => Array.isArray(rows) ? rows.filter(row => row?.run_id === id) : [];
  const fights = links(data.reports), recruit = links(data.recruit_receipts), routine = links(data.routine_receipts);
  const actions = Object.values(data.progress || {}).flatMap(row => links(row?.actions));
  const result = {Success:"成功", Failed:"失败", Skipped:"跳过"};
  if (!fights.length && !recruit.length && !routine.length && !actions.length) return "<p>没有仍可关联的明细，不代表本轮没有执行或消耗。</p>";
  return `<p>仅显示仍在各类保留范围内的明细，不随逐轮摘要导出。</p>
    ${fights.map(s => `<p>${recordFightSummary(s)} · ${recordDrops(s)}</p>`).join("")}
    ${recruit.length ? renderRecruitHistory(recruit) : ""}${routine.length ? renderRoutineHistory(routine) : ""}
    ${actions.map(a => `<p>培养 · ${escapeHtml(a.name)}（${escapeHtml(a.role)}）· ${Object.hasOwn(result, a.result) ? result[a.result] : "未确认"} · ${escapeHtml(a.result_detail || "无详情")}</p>`).join("")}`;
}

function renderExecutionRecords() {
  const data = scopedExecutionRecords();
  const reports = Array.isArray(data?.reports) ? data.reports.filter(entry => entry && typeof entry === "object") : [];
  const progress = Object.values(data?.progress || {}).filter(Boolean);
  return `<section class="toolsScroll">
    <div class="buttonRow"><button type="button" data-record-refresh>刷新记录</button>
      <button type="button" data-sanity-open aria-haspopup="dialog" aria-controls="sanityDialog">理智规划</button>
      <button type="button" data-material-open aria-haspopup="dialog" aria-controls="materialDialog">材料规划</button>
      <button type="button" data-support-open aria-haspopup="dialog" aria-controls="supportDialog">诊断预览与离线备份</button></div>
    <p class="formNote">当前配置：${escapeHtml(state.profile?.name || "未选择")}。按游戏区服凌晨 04:00 换日；只统计已识别结算的普通作战和复刻连战，不估算未知理智。升级前没有采集的历史不会补算。</p>
    ${data ? "" : "<p>点击刷新读取后端保存的记录。</p>"}
    ${data?.ledger_available === false ? '<p role="alert">执行账本不可用。可查看逐轮历史，不能据此判断库存或消耗。</p>' : ""}
    ${typeof renderRunHistory === "function" ? renderRunHistory(data) : ""}
    ${typeof renderFightStats === "function" ? renderFightStats(reports, data?.game_day, data?.game_utc_offset) : ""}
    ${typeof renderRecognitionReview === "function" ? renderRecognitionReview(data) : ""}
    <h3>最近关卡与掉落</h3>
    ${reports.slice(-30).reverse().map((session) => `<details><summary>${recordFightSummary(session)}${Number.isInteger(session.stars) ? ` · ${session.stars} ★` : ""}</summary><p>${recordDrops(session)}</p></details>`).join("")}
    <h3>自动公招回执</h3>
    ${data ? renderRecruitHistory(data.recruit_receipts) : ""}
    <h3>信用与奖励回执</h3>
    ${data ? renderRoutineHistory(data.routine_receipts) : ""}
    <h3>干员培养进度</h3>
    ${progress.length ? `<table class="recordsTable"><thead><tr><th>干员</th><th>结果</th><th>详细信息</th><th>更新时间</th></tr></thead><tbody>${progress.map((item) => `<tr><td>${escapeHtml(item.name)}</td><td>${escapeHtml(item.result || "")}</td><td>${escapeHtml(item.result_detail || "")}<br/>${escapeHtml(JSON.stringify({elite:item.elite,skill_level:item.skill_level,skill_mastery:item.skill_mastery}))}</td><td>${escapeHtml(item.updated_at || "")}</td></tr>`).join("")}</tbody></table>` : "<p>暂无培养记录。</p>"}
  </section>`;
}
