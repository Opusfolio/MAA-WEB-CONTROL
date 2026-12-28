// The modal is a scratch view. Only an explicit Apply changes the selected task.
function shiftClock(minute) {
  return [Math.floor(minute / 60), minute % 60].map(n => String(n).padStart(2, "0")).join(":");
}

function shiftTitle(plans, index) {
  if (!Number.isInteger(index) || index < 0 || index >= plans.length) return "未匹配";
  const label = plans[index]?.name;
  return `第 ${index + 1} 班${label ? " · " + label : ""}`;
}

function shiftSummary(data) {
  const {plans, facilities, windows, warnings, selected, following, mode} = data;
  if (!Array.isArray(plans) || !plans.length || plans.length > 32 || !Array.isArray(facilities) ||
      !Array.isArray(windows) || !Array.isArray(warnings) || !["fixed", "rotate", "period"].includes(mode) ||
      ![selected, following].every(i => i === null || (Number.isInteger(i) && i >= 0 && i < plans.length))) {
    throw new Error("收到的排班预览格式不正确，未应用。");
  }
  const title = i => escapeHtmlFallback(shiftTitle(plans, i));
  const method = {fixed:"固定", rotate:"成功后轮换", period:"按文件时段"}[mode];
  const coverage = renderShiftCoverage(data, title);
  const checks = plans.map(plan => checkShiftRoster(plan, facilities));
  const alerts = checks.filter(check => shiftCheckLabel(check)).length;
  return `<section class="shiftSelected"><strong>${method} · ${title(selected)}</strong>
    ${following !== null ? `<p>成功后下次：${title(following)}</p>` : ""}
    <p>主机 ${escapeHtmlFallback(data.local)}<br>区服游戏日 ${escapeHtmlFallback(data.game_day)} · 周${"一二三四五六日"[data.weekday] || "?"}</p>
    ${warnings.map(text => `<p class="shiftWarn">${escapeHtmlFallback(text)}</p>`).join("")}</section>
    ${coverage}
    <h3>各班安排 · 共 ${plans.length} 班${alerts ? ` · <span class="shiftWarn">${alerts} 班请核对人员</span>` : ""}</h3>
    <p>按班核对已勾选且未跳过的房间，按原名精确匹配。备选、编组和训练位只是候选，共用不一定冲突。</p>
    <p>缺口只检查每间或每个训练角色能否各取 1 个不同名字，不计自动填充、无名单或编组不明的房间。未核实房间容量、持有、心情和在岗情况。未配置不等于跳过，提示不会修改排班。</p>
    ${plans.map((plan, i) => `<details class="shiftPlan" ${i === selected ? "open" : ""}>
      <summary>${title(i)}${i === selected ? "（试算命中）" : ""}${shiftCheckLabel(checks[i]) ? ` · <span class="shiftWarn">${shiftCheckLabel(checks[i])}</span>` : ""}</summary>
      ${plan.period?.length ? `<p>时段：${escapeHtmlFallback(plan.period.map(pair => pair.join("–")).join("、"))}</p>` : ""}
      ${renderShiftChecks(checks[i])}
      ${renderInfrastRooms(plan, facilities)}
    </details>`).join("")}`;
}

async function readInfrastFile(file) {
  if (!file || !/\.json$/i.test(file.name)) throw new Error("请选择本地 JSON 文件。");
  if (!file.size || file.size > 128 * 1024) throw new Error("排班文件不能为空或超过 128 KiB。");
  const bytes = await file.arrayBuffer();
  try { return new TextDecoder("utf-8", {fatal:true}).decode(bytes); }
  catch { throw new Error("请选择 UTF-8 编码的 JSON 文件。"); }
}

let dismissInfrastSchedule = null;

function editInfrastSchedule(button) {
  if (button.disabled || !button.isConnected || isProfileEditingLocked() || state.settingMode !== "advanced") return;
  const session = profileSession, task = selectedTask();
  if (task?.type !== "Infrast" || !session || session.conflict) return;
  const action = button.dataset.shiftAction;
  if (action === "remove") {
    if (!window.confirm("从此任务移除导入的排班并自动保存？原资源文件、轮换记录和固定定时快照不会更改。")) return;
    delete task.params.inline_plan;
    delete task.params.custom_infrast_file;
    task.params.filename = "";
    renderEditor();
    scheduleSave();
    return;
  }
  const dialog = $("infrastDialog");
  if (dialog.open) return;
  const upload = action === "import";
  const index = state.selectedTask, id = task.id, version = profileEditVersion;
  let generation = 0, accepted = null;
  dialog.innerHTML = `<header><h2 id="infrastTitle">${upload ? "导入并核对排班" : "排班预览"}</h2>
    <button id="shiftClose" type="button" autofocus>关闭</button></header>
    <div id="shiftBody" tabindex="0">
      ${upload ? `<label>本地排班 · UTF-8 JSON，最多 128 KiB、32 班<input id="shiftFile" type="file" accept=".json,application/json"></label>
        <p>点击预览将文件内容发送至当前控制台。仅保留支持的排班字段，不保留作者、外链和注释。应用后随配置保存，替代此任务的文件引用或旧导入内容。</p>` : ""}
      <p>试算使用主机今天的时间，不启动游戏、不推进轮换。周计划按区服 04:00 换日。留空取当前时刻。</p>
      <div class="shiftControls"><label>主机时刻<input type="time" id="shiftTime" step="60"></label>
        <button type="button" id="shiftCheck">${upload ? "预览导入内容" : "重新试算"}</button></div>
      <p id="shiftStatus" role="status"></p><div id="shiftResult"></div>
      ${upload ? '<button type="button" id="shiftApply" disabled>应用到当前任务</button>' : ""}
    </div>`;
  const status = $("shiftStatus"), target = $("shiftResult"), check = $("shiftCheck"), apply = $("shiftApply");
  const time = $("shiftTime"), file = $("shiftFile");
  const current = () => dialog.open && status.isConnected && button.isConnected && state.currentView === "basement" &&
    !isProfileEditingLocked() && session === profileSession && !session.conflict && version === profileEditVersion &&
    index === state.selectedTask && selectedTask()?.id === id && selectedTask()?.type === "Infrast";
  function reset() {
    generation++;
    accepted = null;
    target.innerHTML = "";
    status.textContent = "";
    if (apply) apply.disabled = true;
    check.disabled = false;
  }
  function close() {
    if (dismissInfrastSchedule !== close) return;
    dismissInfrastSchedule = null;
    reset();
    if (file) file.value = "";
    dialog.oncancel = dialog.onclose = null;
    if (dialog.open) dialog.close();
    dialog.innerHTML = "";
    if (button.isConnected) button.focus({preventScroll:true});
  }
  dismissInfrastSchedule = close;
  $("shiftClose").onclick = close;
  target.onclick = event => {
    const link = event.target.closest("[data-shift-go]");
    if (!link || !link.isConnected || !current()) return;
    const plan = link.closest(".shiftPlan");
    const room = [...plan.querySelectorAll("[data-shift-room]")].find(el => el.dataset.shiftRoom === link.dataset.shiftGo);
    if (!room) return;
    room.closest("details").open = true;
    room.focus();
    room.scrollIntoView({block:"center"});
  };
  dialog.oncancel = event => { event.preventDefault(); close(); };
  dialog.onclose = () => { if (!dialog.open) close(); };
  time.oninput = time.onchange = reset;
  if (file) file.onchange = reset;
  check.onclick = async () => {
    reset();
    const request = generation;
    if (!current()) { status.textContent = "配置已变化或正在运行，请关闭后重新核对。"; return; }
    if (session.savedVersion !== version || session.pending) {
      status.textContent = "当前编辑尚未保存。请等待自动保存完成后重新试算。";
      return;
    }
    const tag = session.tag;
    const body = {task_id:id};
    if (time.value) body.at = time.value;
    check.disabled = true;
    status.textContent = "正在核对…";
    try {
      if (upload) body.document = await readInfrastFile(file.files[0]);
      if (request !== generation || !current() || tag !== session.tag) return;
      const result = await profileRequest(session, `${profileUrl(session.name)}/infrast-preview`, {method:"POST", body:JSON.stringify(body)});
      if (request !== generation || !current() || tag !== session.tag) return;
      const source = upload ? "upload" : Object.hasOwn(task.params, "inline_plan") ? "inline" : "resource";
      if (result.source !== source) throw new Error("排班来源不一致，请重新核对。");
      target.innerHTML = shiftSummary(result);
      status.textContent = upload ? "仅预览，尚未应用。请检查全部班次和警告。" : "只读预览 · 派发前重新核对。";
      if (upload && result.selected !== null) {
        accepted = {tag, plans:result.plans};
        apply.disabled = false;
      } else if (upload) status.textContent += " 当前策略未命中，请改试算时间或先调整策略和索引。";
    } catch (error) {
      if (request !== generation || !dialog.open) return;
      let message = error.message;
      try { message = JSON.parse(message).detail || message; } catch { /* local validation */ }
      status.textContent = message;
    } finally {
      if (request === generation) {
        check.disabled = false;
        if (!current() || tag !== session.tag) status.textContent = "配置或运行状态已变化，请关闭后重新核对。";
      }
    }
  };
  if (upload) apply.onclick = () => {
    if (!accepted || !current() || accepted.tag !== session.tag || session.pending || session.savedVersion !== version) {
      reset(); status.textContent = "配置已变化，未应用。请重新核对。"; return;
    }
    if (!window.confirm("用上述排班替换此任务的方案并自动保存？保留选班策略和起点。跟随配置的定时也会使用新排班，固定快照不变。")) return;
    const params = selectedTask().params;
    params.inline_plan = {plans:accepted.plans};
    delete params.custom_infrast_file;
    params.filename = "";
    close();
    renderEditor();
    scheduleSave();
    $("taskEditor").querySelector('[data-shift-action="preview"]')?.focus();
  };
  dialog.showModal();
  if (!upload) check.click();
}
