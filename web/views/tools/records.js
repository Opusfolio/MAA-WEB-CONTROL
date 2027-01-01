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

function recordProgressName(item) {
  const name = typeof item.name === "string" && item.name.trim() ? item.name.trim() : "未知干员";
  const role = item.role && progressionRole(item.role);
  return role ? `${name}（${role}）` : name;
}

function recordProgressStatus(item) {
  const statuses = {Success:"操作成功", Failed:"失败", Skipped:"跳过"};
  const reasons = {
    ResourceInsufficient:"材料不足", OperatorNotFound:"未找到干员", PrerequisiteNotMet:"前置条件未满足",
    ChipNotCraftable:"无法制造芯片", FormulaLocked:"配方未解锁", Unsupported:"暂不支持",
    RecognitionFailed:"识别失败", Interrupt:"执行中断", TrainingRoomBusy:"训练室被占用",
  };
  const {result, result_detail:reason} = item;
  if (typeof result !== "string" || !Object.hasOwn(statuses, result)) return "未确认";
  if (result === "Success") {
    if (reason === "AlreadySatisfied") return "已满足";
    if (reason === "PrerequisiteTraining") return "已启动前置专精";
    return reason == null || reason === "Completed" ? statuses.Success : "待核对";
  }
  const hint = typeof reason === "string" && Object.hasOwn(reasons, reason) ? reasons[reason] : "";
  return hint ? `${statuses[result]} · ${hint}` : statuses[result];
}

function recordProgressLevels(item) {
  const fields = [];
  if (reviewNumber(item.elite, 1, 2)) fields.push(`精英化 ${item.elite}`);
  if (reviewNumber(item.skill_level, 2, 7)) fields.push(`技能等级 ${item.skill_level}`);
  for (let i = 0; i < 3; ++i) {
    const {level, note} = reviewMasterySlot(item, i);
    if (level || note) fields.push(`技能 ${i + 1} 专精 · ${level ? `已确认 ${level}` : note}`);
  }
  return fields.join("；");
}

function renderProgressRecords(progress) {
  if (!progress.length) return "<p>暂无培养记录。</p>";
  return `<table class="recordsTable"><thead><tr><th>干员</th><th>最近结果</th><th>历次培养回执</th><th>更新时间</th></tr></thead>
    <tbody>${progress.map(item => `<tr><td>${escapeHtml(recordProgressName(item))}</td>
      <td>${escapeHtml(recordProgressStatus(item))}</td><td>${escapeHtml(recordProgressLevels(item) || "暂无等级明细")}</td>
      <td>${escapeHtml(item.updated_at || "")}</td></tr>`).join("")}</tbody></table>`;
}

function progressionReceiptText(row) {
  const {total,reached,training} = row;
  if (row.verified !== true || ![total,reached,training].every(n => Number.isSafeInteger(n) && n >= 0) ||
      !total || reached + training > total) return "培养目标未核实，请核对本轮回执。";
  return `培养目标 · 已达到 ${reached} / ${total} · 已开训 ${training} · 其余待核对 ${total-reached-training}`;
}

// Join by the server-issued run ID only. Never infer a link by time, plan or game day.
function renderLinkedReceipts(data, id) {
  const links = rows => Array.isArray(rows) ? rows.filter(row => row?.run_id === id) : [];
  const fights = links(data.reports), recruit = links(data.recruit_receipts), routine = links(data.routine_receipts);
  const actions = Object.values(data.progress || {}).flatMap(row => links(row?.actions));
  const growth = links(data.progression_runs);
  if (!fights.length && !recruit.length && !routine.length && !actions.length && !growth.length) return "<p>没有仍可关联的明细，不代表本轮没有执行或消耗。</p>";
  return `<p>仅显示仍在各类保留范围内的明细，不随逐轮摘要导出。</p>
    ${fights.map(s => `<p>${recordFightSummary(s)} · ${recordDrops(s)}</p>`).join("")}
    ${recruit.length ? renderRecruitHistory(recruit) : ""}${routine.length ? renderRoutineHistory(routine) : ""}
    ${growth.map(row => `<p>${progressionReceiptText(row)}</p>`).join("")}
    ${actions.map(action => {
      // Never borrow levels from another run or the cumulative table.
      const levels = action.result === "Success" ? recordProgressLevels({...action, actions:[action]}) : "";
      return `<p>${escapeHtml(["培养", recordProgressName(action), recordProgressStatus(action), levels].filter(Boolean).join(" · "))}</p>`;
    }).join("")}`;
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
    ${data ? renderMonthlyReceipts(data) : ""}
    ${data ? renderRoutineHistory(data.routine_receipts) : ""}
    <h3>干员培养进度</h3>
    ${renderProgressRecords(progress)}
  </section>`;
}
