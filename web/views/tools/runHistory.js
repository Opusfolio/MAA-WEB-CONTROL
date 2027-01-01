// Keep only navigation state. Never retain snapshots across profile changes.
const runSources = { queue: "任务队列", single: "单项任务", manual: "手动队列", scheduled: "定时", remote: "远程", tool: "工具", copilot: "自动战斗" };
const runStatuses = {
  running: "执行中", completed: "已完成", partial: "部分完成", failed: "失败", stopped: "已停止",
  interrupted: "已中断", review: "待复核", unconfirmed: "未确认", skipped: "已跳过"
};
const runStepStatuses = {
  not_run: "未执行", queued: "已排队", running: "执行中", completed: "已完成",
  failed: "失败", skipped: "已跳过", stopped: "已停止", unconfirmed: "未确认", recovered: "重试已成功"
};
const runReasons = {
  annihilation_missing: "未找到剿灭入口，请核对本周进度或入口识别",
  interrupted: "执行中断", disconnected: "连接断开", missing_receipt: "缺少核心回执", stop_failed: "停止失败",
  gpu_device_removed: "GPU 推理设备失效", out_of_memory: "核心内存不足",
  resource_mismatch: "资源缺失或与核心不匹配",
  battle_offline: "战斗后掉线，结算待核",
  game_offline: "游戏掉线，任务进度待核",
  start_game: "启动游戏客户端失败", stop_game: "退出游戏失败",
  save_exists: "无存档策略遇到现有存档", save_missing: "有存档策略未找到可继续的演算",
  theme_locked: "目标主题尚未解锁，未更换", theme_missing: "未找到目标主题，请核对游戏内名称",
  blackflow_stopped: "黑流树海策略失败并停止，请核对当前游戏画面",
  blackflow_reward: "黑流树海开局奖励识别失败，已停止探索",
  timeout: "执行超时", storage_error: "存储异常", cancelled: "已取消", unknown: "原因未知",
  connect: "连接失败", append: "添加任务失败", dispatch: "下发失败", post_action: "结束动作异常",
  task_error: "任务错误", disabled: "未启用", conditions: "条件不满足", not_due: "未到执行时间",
  stock_unknown: "库存未知", stock_met: "库存已达标", closed: "未开放", paused: "已暂停", deferred: "已推迟",
  stopped: "已停止", simulated: "模拟执行", insufficient: "库存目标未达标", not_reached: "未执行到此步",
  login_expired: "登录认证失效"
};
const runPostActions = { none: "无", requested: "已请求（未确认完成）", completed: "已确认完成", skipped: "已跳过", error: "出错" };
const runKinds = {
  ...TASK_NAMES, Copilot: "自动战斗", SSSCopilot: "保全派驻", ParadoxCopilot: "悖论模拟",
  // The queue expands game scans to Depot / OperBox. Only the host read
  // retains the UserDataUpdate kind in the persisted report.
  Depot: "仓库识别", OperBox: "干员箱识别", UserDataUpdate: "一图流练度同步",
  StrongholdProtocol: "卫戍协议", unknown: "未知任务"
};
const runFilters = { source: runSources, status: { ...runStatuses, simulated: "模拟" }, kind: runKinds,
  login: { any: "有登录失效", ...loginStates } };
const runPageSize = 10;
let runFilter, runPage;
function resetRunHistory() {
  runFilter = { from: "", to: "", source: "", status: "", kind: "", login: "" };
  runPage = 1;
}
resetRunHistory();

// Project onto a closed schema before rendering, aggregating or exporting anything.
function runEnum(value, labels, fallback = "unknown") {
  return typeof value === "string" && Object.hasOwn(labels, value) ? value : fallback;
}
function runTime(value) {
  return typeof value === "string" && /^\d{4}-\d\d-\d\dT(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d{1,9})?(?:Z|\+00:00)$/.test(value)
    && validFightDay(value.slice(0, 10)) ? value : null;
}
function runSeconds(row, asOf = null) {
  const start = runTime(row.started_at), finish = runTime(row.status === "running" ? asOf : row.ended_at);
  if (!start || !finish) return null;
  // Preserve fractional order even for receipts within one millisecond.
  const fraction = time => Number(time.match(/\.\d+/)?.[0] || 0);
  const seconds = time => Date.parse(time.slice(0, 19) + "Z") / 1000;
  const value = seconds(finish) - seconds(start) + (fraction(finish) - fraction(start));
  return value >= 0 ? value : null;
}
function runDuration(row, asOf) {
  const seconds = runSeconds(row, asOf);
  if (seconds === null) return "";
  const whole = Math.round(seconds);
  return (row.status === "running" ? "已用 " : "耗时 ") + (seconds >= 59.95 ? `${Math.floor(whole / 60)} 分 ${whole % 60} 秒`
    : seconds > 0 && seconds < 0.1 ? "不足 0.1 秒" : `${Number(seconds.toFixed(1))} 秒`);
}
function projectFightReadings(data) {
  if (!data || typeof data !== "object" || Object.keys(data).length !== 6 ||
      ![data.first, data.last].every(n => fightCount(n) && n <= 9999) ||
      ![data.from, data.to].every(n => fightCount(n) && n <= 10) ||
      !(data.from === 0 && data.to === 0 || data.to > 0 && data.to < data.from) ||
      !fightCount(data.short) || data.short > 2147483647 || typeof data.exhausted !== "boolean" ||
      (data.exhausted && !data.short)) return null;
  const { first, last, from, to, short, exhausted } = data;
  return { first, last, from, to, short, exhausted };
}
function fightReadingsText(data) {
  if (!data) return "";
  return [`战前理智读数 ${data.first} → ${data.last}（首次 → 最近）`,
    data.from && `自动倍率回退 ${data.from} → ${data.to} 倍`,
    data.short && `理智不足，${data.short} 次单倍尝试未开战`,
    data.exhausted && "补充页达到重试上限后结束"].filter(Boolean).join(" · ");
}
function projectCopilotClears(data) {
  if (!data || !Number.isInteger(data.total) || data.total < 1 || data.total > 64 ||
      !Array.isArray(data.cleared) || data.cleared.length > data.total ||
      data.cleared.some((n,i) => !Number.isInteger(n) || n <= (data.cleared[i-1] || 0) || n > data.total)) return null;
  return {total:data.total, cleared:data.cleared.slice()};
}

function renderCopilotClears({total, cleared}) {
  const pending = Array.from({length:total}, (_,i) => i + 1).filter(n => !cleared.includes(n));
  return `<p>多作业通关 ${cleared.length} / ${total}（按本次提交顺序）</p>
    ${cleared.length ? `<p>已确认通关 · ${cleared.join("、")}</p>` : ""}
    ${pending.length ? `<p>未确认通关 · ${pending.join("、")}</p>` : ""}`;
}

function runSchedule(slot) {
  if (!slot || !Number.isSafeInteger(slot.slot) || slot.slot < 1 || typeof slot.time !== "string" ||
      !/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(slot.time) || !["snapshot", "follow"].includes(slot.mode) ||
      typeof slot.once !== "boolean" || typeof slot.force !== "boolean") return null;
  return { slot: slot.slot, time: slot.time, mode: slot.mode, once: slot.once, force: slot.force };
}
function runReason(value) {
  return value == null || value === "" ? "" : runEnum(value, runReasons);
}
function runReasonSuffix(row) {
  if (!row.reason) return "";
  const scan = row.kind === "Depot" || row.kind === "OperBox";
  const host = row.kind === "UserDataUpdate";
  if ((scan || host) && row.reason === "not_due") return " · 本周期已更新";
  if (host && row.reason === "task_error") return " · 同步失败，请查看运行日志";
  if (host && row.reason === "missing_receipt") return " · 未确认一图流同步结果";
  if (scan && row.reason === "storage_error") return " · 识别结果或周期写入失败";
  if (scan && row.reason === "missing_receipt" && row.started_at && row.ended_at)
    return " · 未确认完整识别数据";
  if (row.reason === "missing_receipt" && row.steps?.some(s => s.kind === "UserDataUpdate"))
    return " · 缺少完整回执";
  return ` · ${runReasons[row.reason]}`;
}
function runOutcome(status, reason, simulated) {
  if (status === "completed" && (simulated !== false || reason)) return "unconfirmed";
  return status;
}
function projectRun(row) {
  const reason = runReason(row.reason);
  const simulated = typeof row.simulated === "boolean" ? row.simulated : null;
  const steps = [];
  let omitted = row.omitted === undefined ? 0 : fightCount(row.omitted) ? row.omitted : null;
  for (const step of Array.isArray(row.steps) ? row.steps : []) {
    if (!fightCount(step?.order) || !step.order || !fightCount(step.attempt) || !step.attempt ||
        Object.hasOwn(step, "target") && (step.kind !== "Fight" || !fightCount(step.target) || !step.target)) {
      if (omitted !== null) omitted++;
      continue;
    }
    const why = runReason(step.reason), started = runTime(step.started_at), ended = runTime(step.ended_at);
    const target = step.target ? {target:step.target} : {};
    const observed = simulated === false && started && ["running", "completed", "failed", "stopped", "unconfirmed", "recovered"].includes(step.status);
    const infrast = observed && step.kind === "Infrast" && typeof projectInfrast === "function" && projectInfrast(step.infrast);
    // Old archives only recorded the native terminal. Retain timing samples without claiming success.
    const listed = observed && row.source === "copilot" && step.kind === "Copilot" && Object.hasOwn(step, "copilot");
    const copilot = listed && projectCopilotClears(step.copilot);
    const incomplete = step.status === "completed" && !why && ended &&
      ((infrast && infrastWarnings(infrast).length > 0) || (listed && (!copilot || copilot.cleared.length < copilot.total)));
    const fight = observed && step.kind === "Fight" && projectFightReadings(step.fight);
    steps.push({ order: step.order, kind: runEnum(step.kind, runKinds), ...target, attempt: step.attempt,
      ...(infrast ? {infrast} : {}), ...(fight && (!fight.exhausted || ended) ? {fight} : {}),
      ...(copilot ? {copilot} : {}),
      ...(incomplete ? {chainEnded:true} : {}),
      status: incomplete ? "unconfirmed" : runOutcome(runEnum(step.status, runStepStatuses, "unconfirmed"), why || !started || !ended, simulated),
      reason: why, started_at: started, ended_at: ended });
  }
  const status = runOutcome(runEnum(row.status, runStatuses, "unconfirmed"), reason, simulated);
  const run = { id: row.id, day: row.day, started_at: runTime(row.started_at), ended_at: runTime(row.ended_at),
    source: runEnum(row.source, runSources), schedule: runSchedule(row.schedule), status, simulated, reason,
    post_action: runEnum(row.post_action, runPostActions), steps, omitted, linked: null };
  if (run.status === "completed" && steps.some(s => s.chainEnded)) {
    run.status = "partial";
  }
  if (steps.some(s => s.status === "recovered")) {
    const login = runLoginEvidence(run);
    for (const s of steps) {
      if (s.status === "recovered" && !(login?.confirmed && login.first === s)) s.status = "unconfirmed";
    }
  }
  if (run.status === "completed" && (omitted !== 0 || !run.ended_at || !run.started_at || !steps.some(s => s.status === "completed")
      || steps.some(s => !["completed", "skipped", "recovered"].includes(s.status)))) run.status = "unconfirmed";
  return run;
}
function runResult(run) {
  return run.simulated ? "simulated" : run.status;
}
function filteredRuns(data) {
  if (data?.history_available !== true || !Array.isArray(data.runs)) return [];
  const { from, to, source, status, kind, login } = runFilter;
  const runs = new Map();
  for (const row of data.runs) {
    if (typeof row?.id !== "string" || !/^[a-f0-9]{32}$/.test(row.id) || runs.has(row.id) || !validFightDay(row.day)) continue;
    if ((from && row.day < from) || (to && row.day > to) || (source && source !== row.source)) continue;
    const run = projectRun(row);
    if ((status && status !== runResult(run)) || (kind && !run.steps.some(s => s.kind === kind))) continue;
    if (login) {
      const evidence = runLoginEvidence(run);
      if (!evidence || login !== "any" && login !== evidence.state) continue;
    }
    runs.set(run.id, run);
  }
  const reports = new Map();
  for (const row of Array.isArray(data.reports) ? data.reports : []) {
    if (runs.has(row?.run_id)) reports.set(typeof row.id === "string" && row.id ? row.id : row, row);
  }
  for (const row of reports.values()) {
    const run = runs.get(row.run_id);
    if (run.simulated !== false) continue;
    if (!run.linked) {
      const { label, ...totals } = fightTotals("");
      run.linked = totals;
    }
    addFightMetrics(run.linked, row);
  }
  return [...runs.values()];
}

function runHistoryCsv(runs) {
  // One row per run: nested cells preserve retries without duplicating linked costs.
  const columns = Object.keys(runs[0]);
  const cell = value => {
    const text = value == null ? "" : typeof value === "object" ? JSON.stringify(value) : String(value);
    const guard = /^[\s\p{Cc}\p{Cf}]*[=+@\-＝＋＠－]/u.test(text) ? "'" : "";
    return `"${guard}${text.replaceAll('"', '""')}"`;
  };
  return "\ufeff" + [columns, ...runs.map(run => columns.map(key => run[key]))].map(row => row.map(cell).join(",")).join("\r\n");
}
function runInterval(row) {
  const time = value => value ? value.slice(0, 19).replace("T", " ") : "未记录";
  const duration = runDuration(row);
  return `开始 ${time(row.started_at)} · 结束 ${time(row.ended_at)}（UTC）${duration ? ` · ${duration}` : ""}`;
}
function renderRunRow(run) {
  const slot = run.schedule;
  const schedule = slot ? `定时 #${slot.slot} · ${slot.time} · ${slot.mode === "snapshot" ? "快照" : "跟随配置"} · ${slot.once ? "单次" : "重复"} · ${slot.force ? "强制" : "非强制"}` : "";
  const costs = run.linked ? Object.entries(fightMetrics).map(([key, label]) => `${label} ${fightValue(run.linked, key)}`).join(" · ") : "无关联记录，场次和消耗未知";
  const why = runReasonSuffix;
  const steps = run.steps.map(step => `<details class="runStep"><summary>第 ${step.order} 步${step.target ? ` · 库存目标 #${step.target}` : ""} · ${escapeHtml(runKinds[step.kind])} · 第 ${step.attempt} 次 · ${runStepStatuses[step.status]}${why(step)}</summary>
    <p>${runInterval(step)}</p>${step.fight ? `<p>${fightReadingsText(step.fight)}</p>` : ""}
    ${step.copilot ? renderCopilotClears(step.copilot) : ""}
    ${step.infrast ? renderInfrastReview(step.infrast, step.status) : ""}</details>`).join("");
  const warning = run.linked?.uncertain_rounds ? " · 结算待核" : "";
  const login = runLoginEvidence(run);
  const badge = login ? ` · 登录失效：${loginStates[login.state]}` : "";
  return `<details data-run-id="${run.id}"><summary>游戏日 ${run.day} · ${run.started_at ? run.started_at.slice(11, 19) + " UTC" : "时间未知"} · ${runSources[run.source] || "未知来源"} · <strong>${run.simulated ? "模拟 · " : ""}${runStatuses[run.status]}</strong>${why(run)}${warning}${badge}</summary>
    ${renderRunLogin(login)}
    <p>${runInterval(run)} · 轮次 ${run.id}</p>${schedule ? `<p>${schedule}</p>` : ""}
    <p>结束动作：${runPostActions[run.post_action] || "未知"}</p><p>关联作战${warning ? "（仅为回执小计）" : ""}：${costs}</p>
    ${steps || "<p>未记录步骤明细。</p>"}${run.omitted ? `<p>另有 ${run.omitted} 条步骤未列出。</p>` : ""}
    ${run.simulated === false ? '<div class="runActions"><button type="button" data-run-action="receipts" aria-expanded="false">查看本轮回执</button></div><div data-run-receipts hidden></div>' : ""}</details>`;
}
function runResults(runs, sampleIndex = 0) {
  const pages = Math.ceil(runs.length / runPageSize);
  runPage = Math.max(1, Math.min(runPage, pages));
  const counts = Object.entries(runFilters.status).map(([key, label]) => {
    const count = runs.filter(run => runResult(run) === key).length;
    return count ? `${label} ${count}` : "";
  }).filter(Boolean);
  const message = runFilter.to && runFilter.from > runFilter.to ? "开始日不能晚于结束日。" : "筛选范围内没有有效执行记录。";
  const summary = runs.length ? `共 ${runs.length} 轮 · ${counts.join(" · ")}` : message;
  const disabled = runs.length ? "" : " disabled";
  const start = (runPage - 1) * runPageSize;
  return `<p role="status">${summary}</p>
    ${typeof renderRunTrends === "function" ? renderRunTrends(runs) : ""}
    ${typeof renderInfrastInsights === "function" ? renderInfrastInsights(runs, sampleIndex) : ""}
    <div class="runActions"><button type="button" data-run-action="json"${disabled}>导出 JSON</button>
    <button type="button" data-run-action="csv"${disabled}>导出 CSV</button></div>
    ${pages > 1 ? `<div class="runActions"><button type="button" data-run-action="prev"${runPage === 1 ? " disabled" : ""}>上一页</button>
      <span aria-live="polite">第 ${runPage} / ${pages} 页</span><button type="button" data-run-action="next"${runPage === pages ? " disabled" : ""}>下一页</button></div>` : ""}
    ${runs.slice(start, start + runPageSize).map(renderRunRow).join("")}`;
}
function renderRunHistory(data) {
  const empty = !data ? "尚未读取逐轮历史。" : data.history_available === false ? "逐轮战报未启用或读写异常，请核对存储和日志。" :
    data.history_available !== true || !Array.isArray(data.runs) ? "未记录逐轮历史，旧记录不会补算。" : !data.runs.length ? "暂无执行轮次。" : "";
  const select = (key, title) => `<label>${title}<select data-run-filter="${key}">${option("", "全部", runFilter[key])}${Object.entries(runFilters[key]).map(([value, label]) => option(value, label, runFilter[key])).join("")}</select></label>`;
  return `<section class="runHistory" aria-label="逐轮执行历史"><h3>逐轮执行历史</h3>${empty ? `<p>${empty}</p>` : `
    <p class="formNote">按开始游戏日筛选，含起止两日。任务筛选仅匹配已列步骤，导出包含符合条件的所有轮次及已记录的房间、战前读数摘要。步骤完成不等于所有游戏内目标达成。读数之差不是消耗；关联作战仅统计已关联的回执。</p>
    <div class="runFilters"><label>开始日<input type="date" data-run-filter="from" value="${runFilter.from}"></label>
      <label>结束日<input type="date" data-run-filter="to" value="${runFilter.to}"></label>
      ${select("source", "来源")}${select("status", "结果")}${select("kind", "任务种类")}${select("login", "定时登录恢复")}
      <button type="button" data-run-action="reset">重置筛选</button></div>
    <div data-run-results>${runResults(filteredRuns(data))}</div>`}</section>`;
}
function onRunHistoryChange(event, data) {
  const { dataset, value } = event.target;
  if (dataset.infrastSample !== undefined) {
    const samples = infrastSamples(filteredRuns(data));
    const panel = event.target.closest(".infrastInsights").querySelector("[data-infrast-analysis]");
    panel.innerHTML = renderInfrastAnalysis(samples, event.target.selectedIndex);
    return true;
  }
  const key = dataset.runFilter;
  if (!Object.hasOwn(runFilter, key) || typeof value !== "string") return false;
  if (value && !(key === "from" || key === "to" ? validFightDay(value) : Object.hasOwn(runFilters[key], value))) return false;
  runFilter[key] = value;
  runPage = 1;
  event.target.closest(".runHistory").querySelector("[data-run-results]").innerHTML = runResults(filteredRuns(data));
  return true;
}
function onRunHistoryClick(event, data) {
  const button = event.target.closest("[data-run-action]");
  if (!button) return false;
  const action = button.dataset.runAction;
  const root = button.closest(".runHistory");
  if (action === "receipts") {
    const row = button.closest("[data-run-id]"), id = row.dataset.runId;
    const panel = row.querySelector("[data-run-receipts]");
    const show = panel.hidden && filteredRuns(data).some(run => run.id === id && run.simulated === false);
    panel.innerHTML = show ? renderLinkedReceipts(data, id) : "";
    panel.hidden = !show;
    button.textContent = show ? "收起本轮回执" : "查看本轮回执";
    button.setAttribute("aria-expanded", String(show));
  } else if (action === "locate-infrast") {
    const runs = filteredRuns(data);
    const index = root.querySelector("[data-infrast-sample]").selectedIndex;
    const target = infrastSamples(runs).items[index];
    if (!target) return true;
    const page = Math.floor(runs.indexOf(target.run) / runPageSize) + 1;
    if (page !== runPage) {
      runPage = page;
      root.querySelector("[data-run-results]").innerHTML = runResults(runs, index);
    }
    const row = root.querySelector(`[data-run-id="${target.run.id}"]`);
    const step = row.querySelectorAll(".runStep")[target.run.steps.indexOf(target.step)];
    row.open = step.open = true;
    step.querySelector("summary").focus();
    step.scrollIntoView({block:"start"});
  } else if (action === "reset") {
    resetRunHistory();
    for (const control of root.querySelectorAll("[data-run-filter]")) control.value = "";
    root.querySelector("[data-run-results]").innerHTML = runResults(filteredRuns(data));
  } else if (action === "prev" || action === "next") {
    runPage += action === "next" ? 1 : -1;
    root.querySelector("[data-run-results]").innerHTML = runResults(filteredRuns(data));
    const next = root.querySelector(`[data-run-action="${action}"]:enabled`) || root.querySelector('[data-run-action="prev"]:enabled, [data-run-action="next"]:enabled');
    next?.focus();
  } else if (action === "csv" || action === "json") {
    const runs = filteredRuns(data);
    if (runs.length) downloadTextFile(action === "csv" ? runHistoryCsv(runs) : JSON.stringify({ runs }, null, 2), `run-history.${action}`);
  } else return false;
  return true;
}
