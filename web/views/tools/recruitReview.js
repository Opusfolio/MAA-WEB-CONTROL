// Session-only shortlist. Never a Recruit parameter, never inferred from a name.
const RECRUIT_REVIEW = { scope: "", picks: new Map(), view: "all", training: "" };

function resetRecruitReview() {
  RECRUIT_REVIEW.scope = "";
  RECRUIT_REVIEW.training = "";
  RECRUIT_REVIEW.picks.clear();
  RECRUIT_REVIEW.view = "all";
  RECRUIT_CALC.profile = null;
  ++RECRUIT_CALC.generation;
  RECRUIT_CALC.rows = [];
  RECRUIT_CALC.selected = [];
}

function recruitProfileClient() {
  const client = activeClientType();
  return client === "Bilibili" ? "Official" : client;
}

function recruitReviewScope(client) {
  const scope = JSON.stringify([currentToolsScope(), toolsIdentity, client]);
  if (RECRUIT_REVIEW.scope !== scope) {
    RECRUIT_REVIEW.scope = scope;
    RECRUIT_REVIEW.training = "";
    RECRUIT_REVIEW.picks.clear();
    RECRUIT_REVIEW.view = "all";
  }
  return RECRUIT_REVIEW;
}

function recruitSameClient(client) {
  const configured = state.profile?.adb?.client_type;
  return toolsReady() && client === recruitProfileClient() &&
    (configured === "Bilibili" ? "Official" : configured) === client;
}

function recruitTraining(client) {
  const record=TOOLS_STATE.yituliu;
  if (!TOOLS_STATE.showPotential || !record || !recruitSameClient(client) ||
      typeof record.version !== "string" || !/^[a-f0-9]{32}$/.test(record.version) ||
      !Array.isArray(record.operators) || !record.operators.length ||
      toolsReloadAfterSave || !profileSession?.tag || profileSession.pending ||
      profileSession.savedVersion !== profileEditVersion) return null;
  return record;
}

function recruitRoster(client, training=null) {
  if (!recruitSameClient(client)) return null;
  if (training ? training !== recruitTraining(client) : !TOOLS_STATE.operDone || !TOOLS_STATE.operSyncTime) return null;
  const byId = new Map();
  const put = (op, status) => {
    if (typeof op?.id === "string" && op.id) byId.set(op.id, byId.has(op.id) ? null : status);
  };
  for (const op of training ? training.operators : TOOLS_STATE.operOwnList) {
    const potential = op?.potential;
    const valid = Number.isInteger(potential) && potential >= 1 && potential <= 6;
    put(op, !training && op?.own !== true ? null : { label:valid ? `潜能 ${potential}${potential===6 ? "（满潜）" : ""}` : "已拥有 · 潜能未知",
      low:valid && potential < 6, full:valid && potential===6, potential:valid ? potential : undefined });
  }
  // An import contains only known operators. Do not mix sources or mark absences.
  if (!training) {
    for (const op of TOOLS_STATE.operNotOwnList) put(op, op?.own === false ? {label:"未拥有", missing:true} : null);
  }
  return byId;
}

function orderedRecruitCandidates(row,roster) {
  // Match the desktop potential tie-break only on guaranteed 4+ groups
  // and robots. The original array and the group's minimum stay untouched.
  const potential=op=>row.level>=4 || op.level===1 ? roster?.get(op.id)?.potential ?? -1 : -1;
  return [...row.opers].sort((a,b)=>b.level-a.level || potential(a)-potential(b));
}

function recruitResults(rows, client, labels = new Map()) {
  const review = recruitReviewScope(client);
  const picks = review.picks;
  const available = recruitTraining(client);
  if (!available || review.training !== available.version) review.training = "";
  const training = review.training ? available : null;
  const roster = TOOLS_STATE.showPotential ? recruitRoster(client,training) : null;
  if (training && ["missing", "improve"].includes(review.view)) review.view = "all";
  if (!roster && ["low", "missing", "full", "improve"].includes(review.view)) review.view = "all";
  const star = n => Number.isInteger(n) && n >= 1 && n <= 6;
  if (rows.length > 25 || rows.some(row => !star(row?.level) || !Array.isArray(row.tags) || !row.tags.length ||
      !Array.isArray(row.opers) || !row.opers.length || row.opers.length > 512 ||
      row.opers.some(op => !star(op?.level) || typeof op.name !== "string" || typeof op.id !== "string"))) {
    return '<p class="toolsInfo" role="alert">组合数据不完整，请重新识别或重读资源。</p>';
  }
  const focus = op => {
    if (review.view==="picked") return picks.has(op.id);
    const info = roster?.get(op.id);
    if (review.view==="improve") return info?.low || info?.missing;
    return info?.[review.view]===true;
  };
  const visible = rows.filter(row => review.view === "all" || row.opers.some(focus));
  const filters = [["all", "全部组合"], ["picked", "含关注干员"]];
  if (training) filters.push(["low","含未满潜"], ["full","含满潜"]);
  else if (roster) filters.push(["missing", "含未拥有"], ["low", "含未满潜"], ["improve","含未拥有或未满潜"], ["full","含满潜"]);
  const candidate = op => {
    const name = typeof operatorDisplayName === "function" ? operatorDisplayName(op.name) : op.name;
    const mark = picks.has(op.id);
    const info = roster ? ` · ${roster.get(op.id)?.label || "未知"}` : "";
    const badge = roster?.get(op.id);
    return `<button type="button" class="comboOper lv${op.level}" data-rec-pick="${escapeHtml(op.id)}"
      ${badge?.full ? 'data-rec-state="full"' : badge?.missing ? 'data-rec-state="missing"' : ""}
      title="${escapeHtml(op.id)}" aria-pressed="${mark}" ${op.id ? "" : "disabled"}>${mark ? "★ " : ""}${op.level}★ ${escapeHtml(name)}${info}</button>`;
  };
  return `<div class="recruitCombos recruitReview">
    <div class="comboHead"><strong>可选组合：${visible.length} / ${rows.length} 组</strong>
      <select data-rec-view aria-label="筛选整组公招候选">${filters.map(([v,t]) => option(v,t,review.view)).join("")}</select>
      ${picks.size ? `<button type="button" data-rec-clear>清空关注 (${picks.size})</button>` : ""}</div>
    <p class="toolsInfo">点干员加入或移出本页关注，不改变自动公招。筛选保留整组，不提高最低星级。${picks.size ? ` 关注：${escapeHtml([...picks.values()].join("、"))}` : ""}</p>
    ${available ? `<label class="toolsInfo"><input type="checkbox" data-rec-training="${available.version}" ${training ? "checked" : ""}>
      本次用一图流练度对照潜能（${escapeHtml(toolSnapshotDate(available.synced_at))}）</label>` : ""}
    ${TOOLS_STATE.showPotential ? `<p class="toolsInfo">${training ? "仅按一图流记录中的干员 ID 对照，未收录按未知显示。请核对账号和同步时间。" :
      roster ? `参考本配置干员识别（${escapeHtml(TOOLS_STATE.operSyncTime)}），仅按 ID 匹配，结果可能过时。` : "无同服完整干员记录，暂不显示潜能。请核对账号并使用干员识别。"}</p>` : ""}
    ${visible.length ? visible.map(row => `<div class="recruitCombo"><div class="comboHead">
      <strong class="comboLevel lv${row.level}">最低 ${row.level}★</strong>
      ${row.tags.map(tag => `<span class="recruitTag">${escapeHtml(labels.get(tag) ?? tag)}</span>`).join("")}
    </div><div class="comboOpers">${orderedRecruitCandidates(row,roster).map(candidate).join("")}</div></div>`).join("") :
      '<p class="toolsInfo">没有匹配组合。选择「全部组合」查看其他候选。</p>'}
  </div>`;
}

function refreshRecruitResults() {
  if (TOOLS_STATE.tab === 9) return updateRecruitCalc(true);
  const target = document.querySelector("[data-rec-results]");
  if (target) target.innerHTML = recruitResults(TOOLS_STATE.recruitCombinations, recruitProfileClient());
}

function changeRecruitFilter(input) {
  if (!["all", "picked", "missing", "low", "improve", "full"].includes(input.value)) return;
  RECRUIT_REVIEW.view = input.value;
  refreshRecruitResults();
  document.querySelector("[data-rec-view]")?.focus({preventScroll:true});
}

function changeRecruitTraining(input) {
  const client = TOOLS_STATE.tab === 9 ? RECRUIT_CALC.client : recruitProfileClient();
  const review = recruitReviewScope(client), available = recruitTraining(client);
  review.training = input.checked && available && available.version === input.dataset.recTraining ? available.version : "";
  refreshRecruitResults();
  document.querySelector("[data-rec-training]")?.focus({preventScroll:true});
}

function editRecruitReview(button) {
  if (button.dataset.recReplay !== undefined) {
    if (TOOLS_STATE.tab === 6 && currentRecordsScope() !== executionRecordsScope) return;
    if (!toolsIdentity || toolsScope !== currentToolsScope()) return;
    const tags = JSON.parse(button.dataset.recReplay);
    const c = RECRUIT_CALC;
    c.profile = currentToolsScope();
    c.selected = tags;
    c.search = "";
    c.minimum = c.poolSize = 0;
    c.tags = [];
    c.nineHours = true;
    c.client = recruitProfileClient();
    RECRUIT_REVIEW.view = "all";
    loadRecruitCalc();
    setToolsTab(9);
    return;
  }
  const calc = TOOLS_STATE.tab === 9;
  const {picks} = recruitReviewScope(calc ? RECRUIT_CALC.client : recruitProfileClient());
  const id = button.dataset.recPick;
  const position = [...document.querySelectorAll("[data-rec-pick]")].indexOf(button);
  if (button.hasAttribute("data-rec-clear")) {
    picks.clear();
    RECRUIT_REVIEW.view = "all";
  } else if (!picks.delete(id)) {
    const rows = calc ? RECRUIT_CALC.rows : TOOLS_STATE.recruitCombinations;
    const op = rows.flatMap(row => row.opers).find(op => op.id === id);
    if (!id || !op) return;
    picks.set(id, op.name);
  }
  refreshRecruitResults();
  const target = document.querySelectorAll("[data-rec-pick]")[position];
  (target?.dataset.recPick === id && target ? target : document.querySelector("[data-rec-view]"))?.focus({preventScroll:true});
}

function recruitReplayButton(tags) {
  if (!Array.isArray(tags) || !tags.length || tags.length > 5 || !tags.every(t => typeof t === "string" && t.length > 0 && t.length <= 128)) return "";
  return `<button type="button" data-rec-replay="${escapeHtml(JSON.stringify(tags))}">按当前池重算</button>`;
}

function renderRecruitHistory(receipts) {
  if (!Array.isArray(receipts) || !receipts.length) return '<p class="toolsInfo">暂无自动公招回执，仅记录升级后的任务。</p>';
  const status = new Map([["completed", "任务完成"], ["failed", "任务失败"], ["stopped", "任务停止"]]);
  function eventLine(e) {
    const tags = escapeHtml(e.tags?.join("、") || "未记录标签");
    const limit = Number.isInteger(e.refresh_limit) && e.refresh_limit > 0 && e.refresh_limit <= 999
      ? `（核心上限 ${e.refresh_limit}）` : "";
    switch (e.kind) {
      case "detected": return `识别：${tags} ${recruitReplayButton(e.tags)}`;
      case "result": return `首组 ${Number(e.level)}★ · ` + (e.combinations.map(c =>
        `${Number(c.level)}★ ${escapeHtml(c.tags.join(" + "))}`).join("；") || "无可显示组合");
      case "selected": return `尝试点选：${tags}`;
      case "special": return `稀有标签：${escapeHtml(e.tag || "未记录")}`;
      case "preserved": return `保留槽位：${escapeHtml(e.tag || "未记录标签")}`;
      case "refresh_request": return "已发起标签刷新确认，未收到次数回执";
      case "refreshed": return (e.requested === true ? "已发起标签刷新确认，" : "") +
        `核心报告尝试刷新 ${Number(e.count)} 次${limit}，请以重新识别结果为准`;
      case "no_permit": return e.continue ? "无许可，继续尝试刷新" : "招聘许可不足";
      case "reserved": return `保留招聘许可，当前 ${Number(e.current)} 张`;
      case "permit_unknown": return "许可数量识别失败";
      case "confirm": return "发起确认操作";
      case "error":
        if (e.reason === "recognition") return "自动公招识别失败";
        if (e.reason === "refresh_limit") return "公招标签刷新已达到上限" + limit;
        return "公招子任务报错";
      default: return "未知回执";
    }
  }
  return `<div class="recruitHistory"><p class="toolsInfo">最近 ${receipts.length} 项。确认操作不代表招募成功或已获得干员；只列每次识别的前 3 组。重算使用当前资源与 9 小时筛选，不操作游戏。</p>
    ${receipts.map(row => {
      const count = kind => row.events.filter(e => e.kind === kind).length;
      return `<details><summary>${escapeHtml(new Date(row.ended_at).toLocaleString())} · ${status.get(row.status) || "未知"} · 识别 ${count("detected")} / 确认操作 ${count("confirm")}${row.truncated ? "（部分记录）" : ""}</summary>
        <ol>${row.events.map(e => `<li>${eventLine(e)}</li>`).join("") || "<li>无操作回执</li>"}</ol></details>`;
    }).join("")}</div>`;
}
