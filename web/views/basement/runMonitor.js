// No raw callbacks or log scraping. The server joins the current identity's
// latest run and its receipts; the history view's active filters never apply.
let runMonitor = null;

function monitorRecruit(data) {
  const keys = ["detected", "result", "special", "preserved", "confirm", "refreshed", "error"];
  if (!data || !keys.every(k => fightCount(data[k])) || typeof data.truncated !== "boolean") return "";
  const signals = [`识别 ${data.detected}`, `组合结果 ${data.result}`, `保留标签 ${data.preserved}`,
    data.special && `稀有标签 ${data.special}`, data.refreshed && `刷新回执 ${data.refreshed}`,
    data.confirm ? `确认信号 ${data.confirm}` : "未见确认信号", data.error && `异常 ${data.error}`];
  return `<section class="monitorEvidence"><h3>公招回执</h3><p>${signals.filter(Boolean).join(" · ")}</p>
    <small>${data.truncated ? "仅保留部分信号。" : ""}识别和保留不是招募，确认信号也不代表已获得干员。</small></section>`;
}

function monitorFights(receipts) {
  if (!Array.isArray(receipts.fights) || !receipts.fights.length) return "";
  const entries = receipts.fights.slice(-12).map(row => {
    if (!row || typeof row !== "object") return "";
    const stage = typeof row.stage === "string" ? escapeHtml(row.stage) : "未知关卡";
    const stars = fightCount(row.stars) && row.stars <= 3 ? ` · 最近 ${row.stars} ★` : "";
    const metrics = fightTotals("");
    addFightMetrics(metrics, row);
    const value = key => fightValue(metrics, key);
    const drops = (Array.isArray(row.drops) ? row.drops : []).slice(0, 20)
      .filter(d => typeof d?.name === "string" && fightCount(d.quantity) && d.quantity)
      .map(d => `${escapeHtml(d.name)} × ${d.quantity}`);
    return `<article><strong>${stage} · ${value("rounds")} 批 · ${value("battles")} 场${stars}</strong>
      ${row.uncertain_rounds === true ? '<strong class="monitorWarn"> · 结算待核</strong>' : ""}
      <p>理智 ${value("sanity")} · 药剂 ${value("medicine")} · 临期药 ${value("expiring_medicine")} · 源石 ${value("stone")}</p>
      <p>${drops.join("；") || "暂无已识别掉落"}${row.partial ? "（未列全）" : ""}</p></article>`;
  }).join("");
  return `<section class="monitorEvidence"><h3>已入账作战</h3>${entries}
    <small>${receipts.omitted ? "仅列最近 12 段。" : ""}仅为留存回执小计，未结算的消耗可能尚未入账。读数差不等于消耗。</small></section>`;
}

function monitorQuiet(run, watch) {
  if (run.simulated !== false || run.status !== "running" || !watch || !fightCount(watch.threshold_seconds) ||
      !fightCount(watch.quiet_seconds) || watch.quiet_seconds < watch.threshold_seconds || watch.threshold_seconds < 300 ||
      !fightCount(watch.samples)) return "";
  const active = run.steps.filter(s => s.status === "running");
  const step = active[0];
  if (active.length !== 1 || step.order !== watch.order || step.attempt !== watch.attempt || step.kind !== watch.kind) return "";
  const baseline = watch.samples >= 5 && fightCount(watch.p90_seconds) ? ` · 同类 ${watch.samples} 步 P90 为 ${watch.p90_seconds} 秒` : "";
  return `<p class="monitorWarn">第 ${step.order} 步已连续 ${Math.floor(watch.quiet_seconds/60)} 分钟未见新进展（提示阈值 ${watch.threshold_seconds} 秒${baseline}）。不代表卡死，请核对画面；不会自动停止或重试。</p>`;
}

// The projection only contains positions matched by the server. A task may
// have moved since the run, or several steps may belong to a single task.
function monitorTaskTitle(step, positions) {
  if (!Array.isArray(positions) || !Number.isSafeInteger(step.order) || step.order < 1) return "";
  const position = positions[step.order - 1];
  if (!Number.isSafeInteger(position) || position < 1) return "";
  const name = state.profile?.tasks?.[position - 1]?.name;
  if (typeof name !== "string" || !name.trim() || name.trim() === runKinds[step.kind] ||
      /[\p{Cc}\p{Cf}\p{Cs}]/u.test(name)) return "";
  const label = [...name.trim().slice(0,130)];
  return ` · <bdi>${escapeHtml(label.slice(0,64).join(""))}${label.length>64 ? "…" : ""}</bdi>`;
}

function monitorContent(run, asOf, linked, rawSteps = [], watch = null, positions = null) {
  const real = run.simulated === false;
  const receipts = real && linked?.run_id === run.id ? linked : null;
  const label = real ? runStatuses[run.status] : run.simulated ? "模拟执行" : "未确认";
  const why = row => row.reason ? ` · ${runReasons[row.reason]}` : "";
  const slot = run.schedule;
  const schedule = slot ? ` #${slot.slot} · ${slot.time} · ${slot.mode === "snapshot" ? "快照" : "跟随配置"}` : "";
  const issues = [];
  const steps = run.steps.map((s, i) => {
    const title = `${s.order}. ${escapeHtml(runKinds[s.kind])}${monitorTaskTitle(s, positions)}${s.target ? ` · 库存目标 #${s.target}` : ""}${s.attempt > 1 ? ` · 第 ${s.attempt} 次` : ""}`;
    // A running queue can still recover from a failed login. Use terminal, projected receipts only.
    if (real && run.status !== "running" && ["failed", "unconfirmed"].includes(s.status)) {
      const warnings = s.infrast ? infrastWarnings(s.infrast) : [];
      issues.push(`<button type="button" data-monitor-jump="${i}"><span>${title}</span>
        <strong>${runStepStatuses[s.status]}${why(s)} ›</strong>
        ${warnings.length ? `<span class="monitorWarn">${escapeHtml(warnings.join(" · "))}</span>` : ""}</button>`);
    }
    const hint = Array.isArray(rawSteps) && rawSteps.length === run.steps.length ? rawSteps[i]?.recent_room : null;
    const recent = run.status === "running" && s.status === "running" && fightCount(hint) && s.infrast?.rooms[hint];
    return `<section class="monitorStep" data-outcome="${s.status}" data-monitor-step="${i}" tabindex="-1">
      <div><h3>${title}</h3><b>${runStepStatuses[s.status]}${why(s)}</b><span>${runDuration(s, asOf)}</span></div>
      ${s.fight ? `<p>${fightReadingsText(s.fight)}</p>` : ""}
      ${recent ? `<p>最近进房：${infrastReviewNames[recent.facility]} ${String(recent.index+1).padStart(2, "0")}</p>` : ""}
      ${s.infrast ? `<p>${infrastBrief(s.infrast, s.status)}</p><details data-monitor-room="${i}"><summary>逐房间耗时与异常</summary>${renderInfrastReview(s.infrast, s.status)}</details>` : ""}</section>`;
  }).join("");
  const evidence = receipts ? monitorRecruit(receipts.recruit) + monitorFights(receipts) : "";
  return `<div class="monitorHeading"><strong>${label}${why(run)}</strong><span>${runDuration(run, asOf)}</span>
    <span>游戏日 ${run.day} · ${runSources[run.source] || "未知来源"}${schedule}</span></div>
    <small>轮次 ${run.id.slice(0, 8)} · ${run.started_at ? `开始 ${run.started_at.slice(11, 19)} UTC` : "未记录开始时间"}</small>
    ${monitorQuiet(run, watch)}
    ${issues.length ? `<nav class="monitorIssues" aria-label="需核对的步骤">
      <h3>需核对的步骤 · ${issues.length} 项</h3>${issues.slice(0,3).join("")}
      ${issues.length > 3 ? `<details data-monitor-room="other-issues"><summary>另有 ${issues.length - 3} 项</summary>${issues.slice(3).join("")}</details>` : ""}
    </nav>` : ""}
    ${renderRunLogin(runLoginEvidence(run), run.status === "running" ? asOf : null)}
    ${steps || "<p>暂无任务步骤。</p>"}${run.omitted ? `<p>另有 ${run.omitted} 步未列出。</p>` : ""}
    ${evidence || `<p>${!real ? "不展示真实消耗或公招回执。" : receipts ? "暂无已关联的作战或公招回执。" : "执行账本不可用，不能据此判断消耗。"}</p>`}
    <small>任务完成仅表示链路返回成功，不代表所有游戏内目标均已达成。</small>`;
}

function monitorScope() {
  if (!profileSession?.tag || profileSession.name !== state.profile?.name || profileSession.savedVersion !== profileEditVersion ||
      !toolsReady()) return "";
  return currentRecordsScope();
}

// Optional, one-shot host-calendar read. Do not run a queue preview or poll the
// scheduler in the four-second loop. The validated calendar already accounts
// for weekdays, snapshots, occupied minutes and same-minute conflicts.
function invalidateMonitorForecast(message = "") {
  if (!runMonitor?.forecast) return;
  clearTimeout(runMonitor.forecast.expiry);
  runMonitor.forecast.controller.abort();
  runMonitor.forecast = null;
  $("runMonitorForecast").textContent = message;
  $("runMonitorNext").disabled = false;
}

function monitorCandidate(plan, name) {
  const next = plan.rows.find(r => r.status === "candidate" && plan.byIndex.get(r.slot_index)?.profile_name === name);
  if (!next) return "当前配置未来七天无定时候选。";
  const mode = plan.byIndex.get(next.slot_index).mode === "snapshot" ? "固定快照" : "跟随配置";
  const warning = plan.blocked || state.runReview ? "当前有执行保护，未解除会跳过。" : "未预检队列，不保证派发。";
  return `当前配置 · 定时 #${next.slot_index+1} · ${mode} · 主机 ${next.scheduled_at}（UTC${next.offset}）。${warning}`;
}

async function requestMonitorForecast() {
  const panel = runMonitor;
  if (!panel || document.hidden || panel.session !== profileSession) return;
  invalidateMonitorForecast();
  const task = panel.forecast = {controller:new AbortController()};
  const label = $("runMonitorForecast"), button = $("runMonitorNext");
  const scope = monitorScope(), revision = schedulerRevision, request = schedulerRequest;
  const ready = () => scope && scope === monitorScope() && !state.eventsDisconnected && !schedulerLegacy &&
    !schedulerEditingBlocked() && !schedulerSnapshotSaving && !schedulerValidationMessage &&
    schedulerInputs() === schedulerSavedInputs && revision === schedulerRevision && request === schedulerRequest;
  if (!ready()) return invalidateMonitorForecast("请先核对连接与已保存的配置和定时。");
  button.disabled = true;
  label.textContent = "正在读取已保存的定时…";
  task.expiry = setTimeout(() => invalidateMonitorForecast("读取超时，请重试。"), 10000);
  try {
    const data = await api(`/api/scheduler/forecast?revision=${revision}`,
      {cache:"no-store", redirect:"error", signal:task.controller.signal});
    if (panel.forecast !== task) return;
    if (!ready()) throw new Error();
    label.textContent = monitorCandidate(readTimerForecast(data, revision), panel.session.name);
    clearTimeout(task.expiry);
    task.expiry = setTimeout(() => invalidateMonitorForecast("候选时刻已过期，请重新查看。"), 60000);
    button.disabled = false;
  } catch {
    if (panel.forecast === task) invalidateMonitorForecast("无法核对定时候选，请到定时设置重新载入。");
  }
}

function monitorMessage(text, error = false) {
  const label = $("runMonitorStatus");
  label.textContent = text;
  label.classList.toggle("err", error);
}

function monitorTimes(value) {
  return [99999,2147483647].includes(value) ? "不限" : value+" 次";
}

function displayRunLimit(panel, run, limit) {
  const section=$("runLimit");
  if (!section) return;
  if (panel.id!==run?.id) $("runLimitStatus").textContent="";
  if (!limit || run?.status!=="running" || run.simulated!==false || !["queue","single","manual"].includes(run.source) ||
      !run.steps?.some(step=>step.kind==="Fight" && step.status==="running") || !/^[a-f0-9]{32}$/.test(limit.token) ||
      !Number.isInteger(limit.times) || limit.times<1 || limit.times>2147483647 ||
      !Number.isInteger(limit.medicine) || limit.medicine<0 || limit.medicine>999) {
    panel.limit=null;
    section.hidden=true;
    section.open=false;
    return;
  }
  if (panel.limit?.token===limit.token && panel.id===run.id) return;
  panel.limit={...limit,scope:monitorScope()};
  for (const [key,id] of [["times","runLimitTimes"],["medicine","runLimitMedicine"]]) {
    const field=$(id);
    const unlimited=key==="times" && monitorTimes(limit[key])==="不限";
    field.max=String(limit[key]);
    field.value=unlimited ? "" : field.max;
    field.placeholder=unlimited ? "不限" : "";
    field.required=!unlimited;
    field.disabled=limit[key]===Number(field.min);
  }
  section.open=false;
  section.hidden=false;
  $("runLimitApply").disabled=!!panel.adjusting;
}

async function lowerRunLimit() {
  const panel=runMonitor, limit=panel?.limit;
  const current=()=>panel===runMonitor && limit===panel.limit && panel.session===profileSession &&
    !state.eventsDisconnected && !document.hidden && limit.scope && limit.scope===monitorScope();
  if (!limit || panel.adjusting || !current()) return;
  const input=$("runLimitTimes"), medicine=Number($("runLimitMedicine").value);
  const times=input.value==="" && !input.required && !input.validity?.badInput ? limit.times : Number(input.value);
  const message=$("runLimitStatus");
  if (!Number.isInteger(times) || times<1 || times>limit.times || !$("runLimitMedicine").value ||
      !Number.isInteger(medicine) || medicine<0 || medicine>limit.medicine ||
      (times===limit.times && medicine===limit.medicine)) {
    message.textContent="请至少下调一项，作战次数不能低于 1，药剂不能低于 0。";
    return;
  }
  if (!window.confirm(`只调整当前作战的总上限？\n作战次数 ${monitorTimes(limit.times)} → ${monitorTimes(times)}\n普通药剂 ${limit.medicine} → ${medicine}\n已开始的战斗仍可能完成。`) || !current()) return;
  panel.adjusting=true;
  $("runLimitApply").disabled=true;
  message.textContent="正在向核心提交本轮调整…";
  const id=panel.id;
  const query=new URLSearchParams({profile_name:profileSession.name});
  let result="未确认调整结果。请刷新核对，页面不会自动重试。";
  try {
    const data=await api(`/api/execution/reduce-fight?${query}`,{method:"POST",cache:"no-store",redirect:"error",
      headers:{"If-Match":profileSession.tag,"X-MAA-Tools-Identity":toolsIdentity},
      body:JSON.stringify({run_id:id,token:limit.token,times,medicine})});
    if (data?.accepted===true) result=`核心已接受本次调整，作战总上限 ${monitorTimes(times)}，普通药剂上限 ${medicine} 个。`;
  } catch (_) {
    // A lost response is never proof that the previous limits still apply.
  } finally {
    panel.adjusting=false;
    if (panel===runMonitor && id===panel.id && limit.scope===monitorScope()) {
      message.textContent=result;
      if (panel.limit===limit) displayRunLimit(panel,{id},null);
      $("runLimitApply").disabled=false;
      refreshRunMonitor();
    }
  }
}

function pauseRunMonitor() {
  if (!runMonitor) return;
  displayRunLimit(runMonitor,null,null);
  invalidateMonitorForecast();
  $("runMonitorForecast").textContent = "";
  clearTimeout(runMonitor.timer);
  runMonitor.request?.abort();
  runMonitor.request = null;
  runMonitor.id = "";
  runMonitor.again = false;
  $("runMonitorContent").replaceChildren();
  $("runMonitorRefresh").removeAttribute("aria-busy");
  monitorMessage("");
}

function disconnectRunMonitor() {
  if (!runMonitor) return;
  pauseRunMonitor();
  monitorMessage("事件连接已断开，旧摘要已清除。重连后请刷新。", true);
}

function closeRunMonitor() {
  if (!runMonitor) return;
  pauseRunMonitor();
  runMonitor = null;
  if ($("runMonitorDialog").open) $("runMonitorDialog").close();
  if (state.currentView === "basement") $("runMonitorButton").focus({preventScroll:true});
}

function showMonitorRun(panel, run, data) {
  displayRunLimit(panel,data.run,data.fight_limit);
  const content = $("runMonitorContent"), body = $("runMonitorBody");
  const same = panel.id === run.id;
  const opened = new Set(Array.from(content.querySelectorAll("details[open]"), el => el.dataset.monitorRoom));
  const focused = document.activeElement?.closest?.("[data-monitor-room]")?.dataset.monitorRoom;
  const scroll = body.scrollTop;
  content.innerHTML = monitorContent(run, data.as_of, data.receipts, data.run.steps, data.watch, data.task_positions);
  if (same) for (const el of content.querySelectorAll("[data-monitor-room]")) {
    el.open = opened.has(el.dataset.monitorRoom);
    if (focused === el.dataset.monitorRoom) el.querySelector("summary").focus({preventScroll:true});
  }
  body.scrollTop = same ? scroll : 0;
  panel.id = run.id;
}

async function refreshRunMonitor() {
  const panel = runMonitor;
  if (!panel || panel.request || document.hidden) return;
  if (state.eventsDisconnected) return disconnectRunMonitor();
  clearTimeout(panel.timer);
  const scope = monitorScope();
  if (!scope || panel.session !== profileSession) {
    pauseRunMonitor();
    monitorMessage("请等待当前配置保存并载入完成，再刷新摘要。", true);
    return;
  }
  const request = panel.request = new AbortController();
  const timeout = setTimeout(() => request.abort(), 10000);
  const active = () => panel === runMonitor && request === panel.request;
  const query = new URLSearchParams({profile_name:profileSession.name, identity:toolsIdentity});
  $("runMonitorRefresh").setAttribute("aria-busy", "true");
  if (!panel.id) monitorMessage("正在读取最近一轮…");
  try {
    const data = await api(`/api/execution/latest?${query}`, {cache:"no-store", redirect:"error", signal:request.signal,
      headers:{"If-Match":profileSession.tag}});
    if (!active()) return;
    if (request.signal.aborted || scope !== monitorScope() || state.eventsDisconnected || panel.session !== profileSession ||
        data?.identity !== toolsIdentity || !runTime(data.as_of)) throw new Error();
    if (data.run === null) {
      displayRunLimit(panel,null,null);
      panel.id = "";
      $("runMonitorContent").replaceChildren();
      monitorMessage("当前配置还没有逐轮记录。");
      return;
    }
    if (typeof data.run?.id !== "string" || !/^[a-f0-9]{32}$/.test(data.run.id) || !validFightDay(data.run.day)) throw new Error();
    const run = projectRun(data.run);
    showMonitorRun(panel, run, data);
    const live = run.status === "running";
    monitorMessage(`${live ? "本轮" : "最近一轮"} · ${profileSession.name} · ${data.as_of.slice(11, 19)} UTC 更新`);
    if (live) panel.timer = setTimeout(refreshRunMonitor, 4000);
  } catch (error) {
    if (!active()) return;
    pauseRunMonitor();
    monitorMessage([409,412].includes(error?.status) ? "配置来源已变化，请重新载入。" :
      error?.status === 501 ? "逐轮战报未启用或不可用。" : "摘要读取失败，旧结果已清除。请核对连接后刷新。", true);
  } finally {
    clearTimeout(timeout);
    if (active()) {
      panel.request = null;
      $("runMonitorRefresh").removeAttribute("aria-busy");
      if (panel.again) {
        panel.again = false;
        clearTimeout(panel.timer);
        panel.timer = setTimeout(refreshRunMonitor, 350);
      }
    }
  }
}

// Already coalesced by the main status reader. Only react to transitions;
// callback storms must not create a second polling loop.
function notifyRunMonitor(status) {
  const panel = runMonitor;
  if (!panel || document.hidden || status.current_profile !== panel.session?.name || !status.run_id) return;
  const key = `${status.run_id}:${status.state}`;
  if (panel.transition === key) return;
  panel.transition = key;
  if (panel.request) { panel.again = true; return; }
  clearTimeout(panel.timer);
  panel.timer = setTimeout(refreshRunMonitor, 350);
}

function wireRunMonitor() {
  const dialog = $("runMonitorDialog"), button = $("runMonitorButton");
  if (!dialog?.showModal || !button) return;
  button.hidden = false;
  button.addEventListener("click", () => {
    if (runMonitor) return;
    runMonitor = {session:profileSession};
    dialog.showModal();
    refreshRunMonitor();
  });
  $("runMonitorRefresh").addEventListener("click", refreshRunMonitor);
  $("runMonitorContent").addEventListener("click", event => {
    const jump = event.target.closest("[data-monitor-jump]");
    if (!jump || !runMonitor || runMonitor.session !== profileSession || !monitorScope()) return;
    const index = jump.dataset.monitorJump;
    if (!/^\d+$/.test(index)) return;
    const step = event.currentTarget.querySelector(`[data-monitor-step="${index}"]`);
    if (!step) return;
    const details = step.querySelector("[data-monitor-room]");
    if (details) details.open = true;
    step.focus({preventScroll:true});
    step.scrollIntoView({block:"start",behavior:"instant"});
  });
  $("runLimitApply").addEventListener("click", lowerRunLimit);
  $("runMonitorNext").addEventListener("click", requestMonitorForecast);
  $("runMonitorClose").addEventListener("click", closeRunMonitor);
  dialog.addEventListener("close", () => { if (!dialog.open) closeRunMonitor(); });
  dialog.addEventListener("cancel", event => { event.preventDefault(); closeRunMonitor(); });
  dialog.addEventListener("click", event => {
    if (event.target !== dialog) return;
    const r = dialog.getBoundingClientRect();
    if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) closeRunMonitor();
  });
  document.addEventListener("visibilitychange", () => document.hidden ? pauseRunMonitor() : refreshRunMonitor());
}
