// One snapshot per deliberate read. No start token, task preview, draft or log access.
let dailyPanel = null;
const dailyDispatch = {
  pending:"已触发 · 等待派发", busy:"已有任务运行 · 已跳过", cancelled:"派发已取消", error:"派发异常",
  conflict:"同分钟冲突 · 已跳过", expired:"已错过单次定时", review:"已跳过 · 需复核", launch_failed:"模拟器或容器启动失败",
  missing_profile:"配置缺失", policy_rejected:"策略拒绝派发", interrupted:"派发中断 · 结果未知", unknown:"待核对",
  clock:"主机时刻有歧义 · 待核对", occupied:"分钟已占用 · 归属待核对", overlap:"预计同分钟冲突",
  unclaimed:"未见触发 · 请核对主机时钟和服务", unverified:"按现规则已过时 · 当时计划待核对",
  due:"本分钟到期", upcoming:"等待到期", dispatched:"已派发"
};

function dailyNumber(n) { return Number.isSafeInteger(n) && n >= 0 ? n : "—"; }

function dailyTime(row) {
  const at = row?.at, offset = row?.offset;
  if (typeof at !== "string" || !/^\d{4}-\d\d-\d\d (?:[01]\d|2[0-3]):[0-5]\d$/.test(at) ||
      !validFightDay(at.slice(0,10)) || !Number.isSafeInteger(row.slot) || row.slot < 1) return "";
  const zone = typeof offset === "string" && /^[+-](?:[01]\d|2[0-3]):[0-5]\d$/.test(offset) ? ` UTC${offset}` : "";
  return `#${row.slot} · ${at.slice(5)}${zone}`;
}

function dailySchedule(plan, previous) {
  if (!Array.isArray(plan?.rows)) return '<p class="dailyWarn">定时记录不可用，无法核对派发。</p>';
  const next = previous ? "" : dailyTime(plan.next);
  const rows = plan.rows.slice(0,192).map(row => {
    const time = dailyTime(row);
    if (!time) return '<p class="dailyWarn">时刻待核对</p>';
    const key = runEnum(row.dispatch, dailyDispatch);
    let label = dailyDispatch[key];
    let tone = ["upcoming","pending","due"].includes(key) ? "" : "dailyWarn";
    if (key === "dispatched") {
      const status = runEnum(row.outcome, runStatuses, "unconfirmed");
      const cause = runReason(row.cause);
      if (status === "completed" && !cause) {
        label = row.recovered === true ? "恢复后完成" : "已完成";
        tone = "dailyDone";
      } else if (row.outcome === "simulated") {
        label = "已派发 · 模拟执行";
      } else {
        label += ` · ${status === "completed" || status === "unconfirmed" ? "结果待核对" : runStatuses[status]}`;
        if (cause) label += ` · ${runReasons[cause]}`;
        if (status === "running") tone = "";
      }
    }
    return `<div class="dailySlot"><span>${time}</span><b class="${tone}">${label}</b></div>`;
  });
  return `${!previous && plan.enabled === false ? "<p>定时总开关已关闭。</p>" : ""}
    ${next ? `<p>下一候选 ${next} · ${plan.blocked === false ? "到期仍需检查" : "请先核对执行保护"}</p>` : ""}
    ${plan.truncated === true ? '<p class="dailyWarn">计划较多，未列全。</p>' : ""}
    ${!previous && fightCount(plan.warnings) && plan.warnings ? `<p>另有 ${plan.warnings} 条规则需到定时设置核对。</p>` : ""}
    ${rows.join("") || "<p>未见可列出的班次。</p>"}
    <small>按主机时间。同名配置的派发最多保留最近 50 条；只有对应当前身份、轮次和班次的回执才显示执行结果。${previous ? "昨日不按现规则推算旧计划。" : "当前规则不能证明历史计划，未见触发不等于漏跑。"}</small>`;
}

function dailyContent(data, previous) {
  const {runs:r, fight:f, recruit, infrast} = data;
  const known = n => dailyNumber(n) !== "—";
  const cost = key => !known(f?.[key]) || !Array.isArray(f.unknown) ? "未知" :
    f.unknown.includes(key) ? (f[key] ? `至少 ${f[key]}` : "未知") : f[key];
  const settled = known(f?.sessions) && f.sessions > 0;
  const conflicts = known(r?.clock_conflicts) && r.clock_conflicts > 0 ? r.clock_conflicts : 0;
  const headline = [[conflicts ? "计入统计的轮次" : "真实轮次",dailyNumber(r?.total)],["已完成",dailyNumber(r?.completed)],
    ["已入账场次",settled ? dailyNumber(f.battles) : "—"],["理智消耗",settled ? cost("sanity") : "—"]];
  const outcomes = Object.keys(runStatuses).filter(k => known(r?.[k]) && r[k]).map(k => `${runStatuses[k]} ${r[k]}`);
  const empty = conflicts ? "暂无时间可核实的轮次。" : "暂无真实轮次。";
  const causes = Object.keys(runReasons).filter(k => known(data.causes?.[k]) && data.causes[k]).map(k => `${runReasons[k]} ${data.causes[k]}`);
  const average = r && known(r.duration_samples) && r.duration_samples && Number.isFinite(r.duration_seconds) && r.duration_seconds >= 0 ?
    Math.round(r.duration_seconds / r.duration_samples) : null;
  const drops = (Array.isArray(f?.drops) ? f.drops : []).slice(0,8)
    .filter(d => typeof d?.name === "string" && known(d.quantity) && d.quantity)
    .map(d => `${escapeHtml(d.name.slice(0,40))} × ${d.quantity}`);
  return `<div class="dailyNumbers">${headline.map(([title,value]) => `<div><small>${title}</small><strong>${value}</strong></div>`).join("")}</div>
    <section><h3>当日启动的轮次</h3><p>${outcomes.join(" · ") || (r?.total === 0 ? empty : "逐轮记录不可用。")}</p>
      ${conflicts ? `<p class="dailyWarn">另有 ${conflicts} 轮时间待核，未计入轮次、基建与公招统计。请核对主机时间及逐轮记录。</p>` : ""}
      ${causes.length ? `<p class="dailyWarn">${causes.join(" · ")}</p>` : ""}
      ${average !== null ? `<p>平均 ${Math.floor(average/60)} 分 ${average%60} 秒 · 有效样本 ${r.duration_samples} 轮</p>` : ""}
      ${r ? `<p>定时登录失效 ${dailyNumber(r.login_expired)} 轮 · 其中受阻项恢复 ${dailyNumber(r.login_recovered)} 轮</p>` : ""}
      <p>基建完成 ${dailyNumber(infrast?.completed)} 步 · 公招确认信号 ${dailyNumber(recruit?.confirm)} 次${recruit?.truncated === true ? "（未列全）" : ""}</p>
      <small>完成指任务链完成，不保证换人或获得干员。恢复不等于整轮成功。</small></section>
    <section><h3>当日入账的作战</h3>${settled ? `<p>${dailyNumber(f.rounds)} 批 · ${dailyNumber(f.battles)} 场 · 理智 ${cost("sanity")} · 药剂 ${cost("medicine")} · 临期药 ${cost("expiring_medicine")} · 源石 ${cost("stone")}</p>
      ${f.uncertain_rounds !== false ? '<strong class="dailyWarn">有结算待核对</strong>' : ""}
      <p>${drops.join("；") || "暂无已识别掉落"}${f.drops_truncated === true ? "（只列前 8 项）" : ""}</p>` :
      `<p>${f?.sessions === 0 ? "暂无入账作战，不代表没有消耗。" : "作战账本不可用。"}</p>`}
      <small>按实际结算游戏日计，跨日作战不一定对应上方轮次。</small></section>
    <section><h3>定时班次</h3>${dailySchedule(data.schedule, previous)}</section>`;
}

function pauseDaily(message = "") {
  if (!dailyPanel) return;
  clearTimeout(dailyPanel.expiry);
  dailyPanel.request?.abort();
  dailyPanel.request = null;
  $("dailyContent").replaceChildren();
  $("dailyRefresh").removeAttribute("aria-busy");
  $("dailyStatus").textContent = message;
}

function closeDaily() {
  if (!dailyPanel) return;
  pauseDaily();
  dailyPanel = null;
  if ($("dailyDialog").open) $("dailyDialog").close();
  if (state.currentView === "basement") $("dailyButton").focus({preventScroll:true});
}

async function refreshDaily(previous = dailyPanel?.previous) {
  const panel = dailyPanel;
  if (!panel || document.hidden) return;
  pauseDaily();
  panel.previous = previous;
  $("dailyToday").setAttribute("aria-pressed", String(!previous));
  $("dailyYesterday").setAttribute("aria-pressed", String(previous));
  const scope = monitorScope();
  if (state.eventsDisconnected) return pauseDaily("事件连接已断开，重连后请刷新。");
  if (!scope || panel.session !== profileSession) return pauseDaily("请等待当前配置保存并载入完成，再刷新总览。");
  const request = panel.request = new AbortController();
  const active = () => panel === dailyPanel && request === panel.request;
  panel.expiry = setTimeout(() => { if (active()) pauseDaily("读取超时，请刷新。"); }, 10000);
  const query = new URLSearchParams({profile_name:profileSession.name, identity:toolsIdentity, previous:String(previous)});
  $("dailyRefresh").setAttribute("aria-busy", "true");
  $("dailyStatus").textContent = "正在核对当日记录…";
  try {
    const data = await api(`/api/execution/daily?${query}`, {cache:"no-store",redirect:"error",signal:request.signal,
      headers:{"If-Match":profileSession.tag}});
    if (!active()) return;
    if (scope !== monitorScope() || state.eventsDisconnected || panel.session !== profileSession ||
        data?.identity !== toolsIdentity || !runTime(data.as_of) || !validFightDay(data.day)) throw new Error();
    $("dailyContent").innerHTML = dailyContent(data, previous);
    $("dailyStatus").textContent = `${data.day} · ${profileSession.name} · 快照 ${data.as_of.slice(11,19)} UTC`;
    $("dailyBody").scrollTop = 0;
    // Don't leave the candidate or the day visible indefinitely after a clock boundary.
    clearTimeout(panel.expiry);
    panel.expiry = setTimeout(() => pauseDaily("快照已过期，请刷新核对最新班次。"), 60000);
  } catch (error) {
    if (active()) pauseDaily([409,412].includes(error?.status) ? "配置来源已变化，请重新载入。" : "无法核对游戏日或当日记录，旧结果已清除。");
  } finally {
    if (active()) {
      panel.request = null;
      $("dailyRefresh").removeAttribute("aria-busy");
    }
  }
}

function wireDaily() {
  const dialog = $("dailyDialog"), button = $("dailyButton");
  if (!dialog?.showModal || !button) return;
  button.hidden = false;
  button.addEventListener("click", () => {
    if (dailyPanel) return;
    dailyPanel = {session:profileSession, previous:false};
    dialog.showModal();
    refreshDaily();
  });
  $("dailyToday").addEventListener("click", () => refreshDaily(false));
  $("dailyYesterday").addEventListener("click", () => refreshDaily(true));
  $("dailyRefresh").addEventListener("click", () => refreshDaily());
  $("dailyClose").addEventListener("click", closeDaily);
  dialog.addEventListener("close", () => { if (!dialog.open) closeDaily(); });
  dialog.addEventListener("cancel", event => { event.preventDefault(); closeDaily(); });
  document.addEventListener("visibilitychange", () => document.hidden ? pauseDaily() : refreshDaily());
}
