let copilotReview = null;

// Compare only known MaaCore release labels. Do not use the Web version, a
// pending update, or an unrecognised nightly build as evidence of support.
function copilotVersionKey(label) {
  if (typeof label !== "string" || label.length > 96) return null;
  const match = /^v?(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})(?:-(alpha|beta|rc)\.(0|[1-9]\d{0,5}))?(?:\+[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*)?$/.exec(label);
  if (!match) return null;
  return [+match[1], +match[2], +match[3], match[4] ? ["alpha","beta","rc"].indexOf(match[4]) : 3, Number(match[5] || 0)];
}

function copilotVersionNotice(minimum) {
  if (!minimum) return "";
  const settings = typeof SETTINGS_STATE === "undefined" ? null : SETTINGS_STATE;
  const action = settings?.updateState?.core_action;
  const label = settings?.coreVersion;
  const current = copilotVersionKey(label);
  const required = copilotVersionKey(minimum);
  const prefix = "最低版本 " + escapeHtml(String(minimum));
  if (!current || !required || action?.restart_required || ["running","restarting"].includes(action?.state)) {
    return `<span class="cpWarn">${prefix} · 无法比较，请核对核心版本</span>`;
  }
  const diff = current.findIndex((part, i) => part !== required[i]);
  const older = diff >= 0 && current[diff] < required[diff];
  const read = "页面已读取的核心 " + escapeHtml(label);
  return older ? `<strong class="cpDanger">${read} 低于作业要求的${prefix}</strong>`
    : `<span>${prefix} · ${read} 已达到版本要求</span>`;
}

function copilotDifficultyNotice(flags, raid) {
  if (flags === 0 || flags === undefined) return "";
  if (![1,2,3].includes(flags)) return '<span class="cpWarn">文件难度声明无效，请手动核对。</span>';
  const text = "作业声明支持" + ["", "普通", "突袭", "普通和突袭"][flags];
  if (typeof raid === "boolean" && !(flags & (raid ? 2 : 1))) {
    return `<strong class="cpDanger">${text}，列表选择了${raid ? "突袭" : "普通"}，请核对难度。</strong>`;
  }
  return `<span>${text}</span>`;
}

function copilotRequestError(error) {
  if ([400,409,412].includes(error.status)) {
    try {
      const detail = JSON.parse(error.message).detail;
      if (typeof detail === "string") return detail;
    } catch { /* do not expose a raw server response */ }
  }
  if (error.status === 404) return "服务端不支持作业核对，请更新后重试。";
  if (error.status) return `作业请求失败（HTTP ${error.status}），请检查运行状态。`;
  return error.message || "未能确认作业状态。";
}

const COPILOT_ACTION_NOTICES = {
  unknown: "v6.23.5 无法识别动作类型，解析时会跳过。请检查大小写和作业版本。",
  timeout_conflict: "同时设置 timeout 和已弃用的 skip_if_not_ready，v6.23.5 会跳过该动作。",
  prefer_rect: "点击同时指定区域和坐标，优先使用像素区域 rect。",
  prefer_location: "同时指定干员和坐标，优先按坐标操作。",
  invalid_timer: "elapsed_time 应为整数毫秒，请核对计时条件。",
  timer_before_reset: "本关尚未声明重置计时器就设置了等待条件，未启动计时器时核心会略过等待。"
};

function validCopilotActionReview(row) {
  const audit = row.action_review;
  if (audit === undefined) return true;
  const count = value => Number.isSafeInteger(value) && value >= 0 && value <= row.actions;
  const stageCount = row.stage_names.length || 1;
  const seen = new Set();
  if (!audit || !count(audit.resets) || !count(audit.waits) || !Array.isArray(audit.notes)) return false;
  for (const entry of audit.notes) {
    if (typeof entry?.code !== "string" || !Object.hasOwn(COPILOT_ACTION_NOTICES,entry.code) || seen.has(entry.code)
        || !count(entry.count) || !entry.count || !count(entry.step) || !entry.step || entry.step > 10000
        || !Number.isInteger(entry.stage) || entry.stage < 1 || entry.stage > stageCount) return false;
    seen.add(entry.code);
  }
  return true;
}

function copilotActionReview(row) {
  const audit = row.action_review;
  if (!audit) return "";
  const clock = audit.resets || audit.waits
    ? `<p>全局计时器 · 重置 ${audit.resets} 次 · 等待条件 ${audit.waits} 处</p>` : "";
  return clock + audit.notes.map(note => {
    const stage = row.stage_names.length ? `<bdi>${escapeHtml(row.stage_names[note.stage-1])}</bdi> · ` : "";
    const frequency = note.count > 1 ? `（同类共 ${note.count} 处）` : "";
    return `<p class="cpWarn">${stage}第 ${note.step} 步${frequency} · ${COPILOT_ACTION_NOTICES[note.code]}</p>`;
  }).join("");
}

function copilotParadoxNotice(target) {
  if (target === undefined) return '<p class="cpWarn">未提供悖论目标，请手动核对干员。</p>';
  const warnings = {
    unknown:"本地资源未找到悖论目标，请检查作业关卡编号和资源版本。",
    unavailable:"当前区服目录无法确认目标干员，请核对区服和资源。",
    ambiguous:"同一关卡匹配到多个干员，请手动核对。"
  };
  if (typeof target?.method === "string" && Object.hasOwn(warnings,target.method)) {
    return `<p class="cpWarn">${warnings[target.method]}</p>`;
  }
  if (!["handbook","codename"].includes(target?.method) ||
      typeof target.name !== "string" || !target.name.trim() || [...target.name].length > 64 ||
      typeof target.id !== "string" || !/^char_[0-9]+_[A-Za-z0-9_]{1,96}$/.test(target.id) ||
      !["Pioneer","Warrior","Tank","Sniper","Caster","Medic","Support","Special"].includes(target.role) ||
      ![null,0,1,2,3].includes(target.skill)) {
    throw Error("悖论目标信息不完整，请重新核对。");
  }
  const method = target.method === "handbook" ? "关卡映射" : "按完整代号推测，请核对";
  const skill = target.skill === null ? "技能待核对" : target.skill ? `预计 ${target.skill} 技` : "无需选技能";
  return `<p>悖论目标 · <bdi>${copilotOperLabel(target)}</bdi> · ${skill} · ${method}</p>`;
}

function validCopilotRow(row, sss) {
  const named = item => typeof item?.name === "string" && Boolean(item.name.trim());
  const operators = list => Array.isArray(list) && list.length <= 128 &&
    list.every(op => named(op) && Number.isInteger(op.skill) && op.skill >= 0 && op.skill <= 3 &&
      (op.role === undefined || ["Pioneer","Warrior","Tank","Sniper","Caster","Medic","Support","Special","Unknown"].includes(op.role)));
  return typeof row?.stage === "string" && row.stage.trim() && typeof row.fingerprint === "string" &&
    /^[a-f0-9]{12}$/.test(row.fingerprint) && typeof row.duplicate === "boolean" &&
    [row.actions,row.direct_inputs,row.set_locations].every(n => Number.isSafeInteger(n) && n >= 0) &&
    (sss || row.actions > 0) && row.direct_inputs + row.set_locations <= row.actions &&
    Array.isArray(row.stage_names) && sss === Boolean(row.stage_names.length) && row.stage_names.every(name => typeof name === "string" && name.trim()) &&
    validCopilotActionReview(row) &&
    operators(row.operators) && Array.isArray(row.choices) && row.choices.length <= 128 && row.choices.length === row.groups &&
    (row.empty_groups === undefined || (Array.isArray(row.empty_groups) && row.groups + row.empty_groups.length <= 128 &&
      row.empty_groups.every(name => typeof name === "string" && name.trim() && name.length <= 256))) &&
    row.choices.every(group => named(group) && operators(group.operators) && group.operators.length) &&
    row.choices.reduce((count, group) => count + group.operators.length, 0) <= 256;
}

function copilotReviewMarkup(plan, job) {
  const files = job.copilot_list || job.list || [job.filename];
  const settings = plan?.settings;
  if (typeof plan?.plan_id !== "string" || !/^[a-f0-9]{64}$/.test(plan.plan_id) || plan.profile_name !== job.profile_name ||
      plan.task_type !== job.task_type || !plan.client_type || plan.client_type !== state.profile?.adb?.client_type || !MaaStorage.isObject(settings) ||
      !Array.isArray(plan.rows) || plan.rows.length !== files.length || plan.rows.length === 0 ||
      !plan.rows.every(row => validCopilotRow(row, job.task_type === "SSSCopilot"))) {
    throw Error("作业核对结果不完整，请重新核对。");
  }
  // Render from the exact options we will send, after checking the normalized server view.
  for (const key of ["use_sanity_potion", "formation", "add_trust", "ignore_requirements"]) {
    if ((settings[key] ?? false) !== Boolean(job[key])) throw Error("核对选项不一致，请更新后重试。");
  }
  for (const [key, fallback] of [["formation_index",0],["loop_times",1],["support_unit_usage",0],["support_unit_name",""]]) {
    if ((settings[key] ?? fallback) !== (job[key] ?? fallback)) throw Error("核对参数不一致，请更新后重试。");
  }
  const extra = job.user_additional || [];
  if (!Array.isArray(settings.user_additional || []) || (settings.user_additional || []).length !== extra.length ||
      extra.some((op,i) => op.name !== settings.user_additional[i]?.name || op.skill !== settings.user_additional[i]?.skill)) {
    throw Error("核对干员不一致，请重新核对。");
  }
  if ((settings.operbox_version ?? "") !== (job.operbox_version ?? "") ||
      (job.operbox_version && copilotTrainingSnapshot()?.version !== job.operbox_version)) {
    throw Error("辅助编队练度不一致，请重新核对。");
  }
  const roster = copilotRoster(job.operbox_version);
  const rows = plan.rows.map((row,i) => {
    const file = files[i];
    if (row.is_raid !== file.is_raid || (row.nav_name_override ?? "") !== (file.nav_name_override ?? "")) {
      throw Error("导航或难度与核对内容不一致。");
    }
    const conflicts = copilotPositions(row).reduce((count,slot) =>
      count + slot.operators.filter(op => copilotEliteConflict(op)).length, 0);
    return `<li><bdi>${escapeHtml(row.stage)}</bdi>${row.is_raid ? ' · <strong class="cpWarn">突袭</strong>' : row.is_raid === false ? ' · 普通' : ""}
      ${row.nav_name_override ? ` · 导航 ${escapeHtml(row.nav_name_override)}` : ""}
      ${row.duplicate ? '<strong class="cpWarn"> · 内容重复，仍会执行</strong>' : ""}
      <p>声明 ${row.actions} 个动作 · ${row.groups} 个${row.empty_groups?.length ? "有效" : ""}干员组 · 文件标记 ${row.fingerprint}</p>
      ${row.empty_groups?.length ? `<p class="cpWarn">编队跳过 ${row.empty_groups.length} 个空组，不占名额。请核对动作是否引用了这些组。<br>${row.empty_groups.map(name=>`<bdi>${escapeHtml(name)}</bdi>`).join("、")}</p>` : ""}
      ${row.minimum ? `<p>${copilotVersionNotice(row.minimum)}</p>` : ""}
      ${job.task_type === "Copilot" ? copilotDifficultyNotice(row.difficulty, row.is_raid) : ""}
      ${job.task_type === "ParadoxCopilot" ? copilotParadoxNotice(row.paradox) : ""}
      ${row.stage_names.length ? `<p>保全关卡：${row.stage_names.map(escapeHtml).join(" → ")}</p>` : ""}
      ${row.direct_inputs ? `<strong class="cpDanger">包含 ${row.direct_inputs} 个点击或滑动动作，请检查来源</strong>` : ""}
      ${row.set_locations ? `<p>设置单位坐标 ${row.set_locations} 次</p>` : ""}
      ${copilotActionReview(row)}
      ${conflicts ? `<p class="cpWarn">有 ${conflicts} 处精英阶段与技能或模组要求冲突。即使只涉及备选干员，核心也可能拒绝整份作业。请核对标出的要求。勾选「忽略干员属性要求」仍会解析作业。</p>` : ""}
      <div class="cpTags">${copilotOperators(row.operators, roster)}</div>
      ${conflicts ? "" : copilotCapacity(row, job)}
      ${!conflicts && job.task_type === "Copilot" ? copilotLineup(row, roster, job) : ""}
      ${row.choices.map(group => `<div class="cpTags">候选组 ${escapeHtml(group.name)}：${copilotOperators(group.operators, roster)}</div>`).join("")}</li>`;
  }).join("");
  const assistance = ["不借助战", "仅补缺", `补缺或指定 ${escapeHtml(job.support_unit_name || "")}`, "补缺或随机"][job.support_unit_usage || 0];
  return `<h3>${escapeHtml(job.profile_name)} · ${escapeHtml(plan.client_type)} · ${escapeHtml(job.task_type)}</h3>
    <p>共 ${files.length} 份 · ${job.loop_times || 1} 轮 · ${job.use_sanity_potion ? '<strong class="cpDanger">允许使用理智药（不设瓶数上限）</strong>' : "不使用理智药"}</p>
    <p>${job.formation ? `自动编队：${job.formation_index ? `第 ${job.formation_index} 队` : "当前队伍"} · ${assistance}${job.add_trust ? " · 补充低信赖" : ""}${job.ignore_requirements ? ' · <strong class="cpWarn">忽略属性要求</strong>' : ""}` : "不启用自动编队"}</p>
    ${roster?.training ? `<p><strong>${job.operbox_version ? "核心将按一图流练度预检并辅助编队" : "一图流练度仅用于试排"}</strong> · ${roster.trainingCount} 条记录 · ${escapeHtml(roster.synced)}</p>` : ""}
    ${extra.length ? `<div class="cpTags">追加 ${copilotOperators(extra, roster)}</div>` : ""}
    ${job.copilot_list ? "<p>本页会取消已确认通关项的勾选。刷新页面或更改列表后，请手动核对剩余项。</p>" : ""}
    <ol>${rows}</ol>
    <p>${roster?.training ? `使用一图流练度（${escapeHtml(roster.synced)}），请确认同步账号和模组。` :
      roster?.size ? `按同配置识别快照（${escapeHtml(TOOLS_STATE.operSyncTime)}）核对名称和指定职业。` : "没有可匹配的完整干员快照，不推测是否拥有。"}练度要求来自作业声明。请另行核对技能、练度、最低版本和实际界面。</p>
    <p class="cpWarn">请核实来源、游戏账号和关卡位置。${job.copilot_list ? "列表不支持跨章节导航。" : job.list ? "悖论列表请从干员列表启动。" : ""}核心可能跳过未知动作；执行可能消耗理智。</p>`;
}

function checkCopilotPanel(panel, start = false) {
  const {session} = panel;
  if (copilotReview !== panel || panel.invalidated || state.eventsDisconnected || state.currentView !== "copilot" || !panel.dialog.open ||
      session !== profileSession || session.conflict || session.name !== state.profile?.name ||
      session.deferred || session.pending || session.savedVersion !== profileEditVersion ||
      session.tag !== panel.tag || profileEditVersion !== panel.version || runnerStartGeneration !== panel.generation ||
      JSON.stringify(copilotStartPayload()) !== panel.body || copilotUnavailable() || isRunnerBusy()) {
    throw Error("作业、运行状态或配置已变化，请关闭并重新核对。");
  }
  if (start) {
    checkRunnerStart(panel.generation);
    if (!state.runnerStartToken || state.eventsDisconnected || !panel.plan || !panel.consent.checked) {
      throw Error("请确认配置、消耗和运行状态后再启动。");
    }
  }
}

function syncCopilotReview() {
  const panel = copilotReview;
  if (!panel) return;
  // This applies even before the preview comes back and between a 428 and
  // its retry. A reconnect with the same idle token cannot revive this panel.
  if (state.eventsDisconnected) {
    panel.invalidated = true;
    if (!panel.sending) {
      panel.plan = null;
      panel.start.disabled = panel.consent.disabled = true;
      panel.status.textContent = "事件连接已中断，恢复后请关闭并重新核对。";
      panel.request?.abort();
    }
  }
  if (panel.invalidated || panel.sending || !panel.plan) return;
  try {
    checkCopilotPanel(panel);
    const blocked = !state.runnerStartToken || runnerStartBlocked() || Boolean(state.eventsDisconnected);
    panel.start.disabled = blocked || !panel.consent.checked;
    panel.status.textContent = blocked ? "仅可核对。请先检查运行状态、断线与执行保护。" : "核对完成。尚未启动。";
  } catch (error) {
    panel.plan = null;
    panel.start.disabled = panel.consent.disabled = true;
    panel.status.textContent = copilotRequestError(error);
  }
}

function closeCopilotReview(panel) {
  if (copilotReview !== panel || panel.sending) return;
  copilotReview = null;
  panel.request.abort();
  panel.dialog.close();
  panel.dialog.remove();
  if (state.currentView === "copilot" && !document.querySelector('dialog[open]')) {
    renderCopilotView();
    $("copilotViewRoot")?.querySelector(".copilotStartButton:not(:disabled)")?.focus({preventScroll:true});
  }
}

async function openCopilotReview() {
  if (copilotReview || copilotEditingLocked() || state.currentView !== "copilot" || document.querySelector('dialog[open]')) return;
  if (state.eventsDisconnected) return showNotice("请等待事件连接恢复再核对作业。", "warning");
  const session = profileSession;
  if (!session?.tag || session.conflict || session.name !== state.profile?.name || session.pending || session.deferred || session.savedVersion !== profileEditVersion) {
    return showNotice("请先选择当前配置，等待自动保存完成并处理冲突。", "warning");
  }
  let job;
  try { job = copilotStartPayload(); }
  catch (error) { showNotice(error.message, "warning"); return; }
  const dialog = document.createElement("dialog");
  dialog.id = "copilotReviewDialog";
  dialog.setAttribute("aria-labelledby", "cpTitle");
  dialog.innerHTML = `<header><h2 id="cpTitle">核对自动战斗</h2><button id="cpClose" type="button">关闭</button></header>
    <div class="cpReviewBody" tabindex="0"><div id="cpReviewSteps"></div>
      <label class="cpConsent"><input id="cpConfirm" type="checkbox" disabled>已核对账号、界面、编队和消耗</label></div>
    <footer><span id="cpReviewStatus" role="status">正在检查本地作业…</span><button id="cpStart" type="button" disabled>确认启动</button></footer>`;
  document.body.append(dialog);
  const panel = copilotReview = {dialog, session, tag:session.tag, version:profileEditVersion, generation:runnerStartGeneration,
    body:JSON.stringify(job), request:new AbortController(), start:$("cpStart"), consent:$("cpConfirm"), status:$("cpReviewStatus")};
  $("cpClose").onclick = () => closeCopilotReview(panel);
  dialog.oncancel = event => { event.preventDefault(); closeCopilotReview(panel); };
  panel.consent.onchange = syncCopilotReview;
  panel.start.onclick = () => startReviewedCopilot(panel);
  dialog.showModal();
  try {
    const plan = await profileRequest(session, "/api/copilot/preview", {method:"POST", body:panel.body,
      redirect:"error", cache:"no-store", signal:panel.request.signal});
    if (copilotReview !== panel || panel.invalidated) return;
    checkCopilotPanel(panel);
    $("cpReviewSteps").innerHTML = copilotReviewMarkup(plan, job);
    panel.plan = plan;
    panel.consent.disabled = false;
    syncCopilotReview();
  } catch (error) {
    if (copilotReview === panel && !panel.invalidated) panel.status.textContent = copilotRequestError(error);
  }
}

async function startReviewedCopilot(panel) {
  if (copilotReview !== panel || panel.sending || panel.start.disabled || !panel.plan) return;
  const verify = () => checkCopilotPanel(panel, true);
  try {
    verify();
    panel.sending = COPILOT_STATE.launching = true;
    panel.start.disabled = panel.consent.disabled = $("cpClose").disabled = true;
    panel.status.textContent = "正在提交，断线后请核实状态，不要重复启动。";
    const job = JSON.parse(panel.body);
    const selection = captureCopilotSelection(panel, job);
    const response = await profileRequest(panel.session, "/api/copilot/start", {method:"POST", beforeStart:verify,
      body:JSON.stringify({...job, plan_id:panel.plan.plan_id}), signal:globalThis.AbortSignal?.timeout?.(60000)});
    if (response?.ok !== true || !Number.isSafeInteger(response.task_id) || response.task_id <= 0 ||
        typeof response.run_id !== "string" || !/^[a-f0-9]{32}$/.test(response.run_id) ||
        response.current_profile !== panel.session.name || response.task_type !== job.task_type) {
      reconcileRunnerStart();
      throw Error("未确认启动回执，请核实运行状态，不要重发。");
    }
    copilotSelection = selection && {...selection, run:response.run_id};
    // Retire the old idle token now. A stalled status GET must not trap the
    // user inside the modal after a confirmed POST.
    reconcileRunnerStart();
    COPILOT_STATE.launching = panel.sending = false;
    closeCopilotReview(panel);
    showNotice("已受理自动战斗，请查看运行状态与战报。", "success");
  } catch (error) {
    panel.plan = null;
    panel.start.disabled = panel.consent.disabled = true;
    panel.status.textContent = copilotRequestError(error);
  } finally {
    COPILOT_STATE.launching = panel.sending = false;
    if (copilotReview === panel) $("cpClose").disabled = false;
    syncCopilotRunState(state.runnerState);
  }
}

async function fireCopilotStop() {
  const id = state.runnerCopilotRunId;
  if (!isRunnerBusy() || state.runnerState === "Stopping" || typeof id !== "string" || !/^[a-f0-9]{32}$/.test(id) ||
      state.runnerStatusUnavailable || COPILOT_STATE.stopping) return;
  COPILOT_STATE.stopping = true;
  renderCopilotView();
  try {
    await api(`/api/copilot/stop?run_id=${encodeURIComponent(id)}`, {method:"POST", redirect:"error", signal:globalThis.AbortSignal?.timeout?.(60000)});
  } catch (error) { showNotice(copilotRequestError(error), "warning"); }
  finally {
    await refreshRunnerStatus().catch(showError);
    COPILOT_STATE.stopping = false;
    if (state.currentView === "copilot") renderCopilotView();
  }
}
