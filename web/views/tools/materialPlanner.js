let materialPanel = null;

function resetMaterialStock(message = "") {
  const panel = materialPanel;
  if (!panel) return;
  clearTimeout(panel.expiry);
  panel.read?.controller.abort();
  panel.read = null;
  $("materialOutput").onclick = null;
  $("materialOutput").replaceChildren();
  $("materialCheck").disabled = false;
  $("materialStatus").textContent = message;
}

function closeMaterialPlanner() {
  const panel = materialPanel;
  if (!panel) return;
  resetMaterialStock();
  materialPanel = null;
  document.removeEventListener("visibilitychange", syncMaterialPlanner);
  const {dialog, opener} = panel;
  dialog.oncancel = dialog.onclose = dialog.oninput = dialog.onchange = null;
  if (dialog.open) dialog.close();
  dialog.replaceChildren();
  if (opener.isConnected) opener.focus({preventScroll:true});
}

function materialReady(panel) {
  return panel === materialPanel && panel.dialog.open && !document.hidden && state.currentView === "tools" &&
    panel.session === profileSession && !state.eventsDisconnected && state.runnerStatusReady === true &&
    !runnerStartBlocked() && !isRunnerBusy() && !profileSession?.pending && !profileSession?.deferred && monitorScope();
}

function syncMaterialPlanner() {
  const read = materialPanel?.read;
  if (read && (read.scope !== materialReady(materialPanel) || read.generation !== runnerStartGeneration)) {
    resetMaterialStock("页面、配置或运行状态已变化，请重新核对库存。");
  }
}

async function checkMaterialStock(panel, plan) {
  const scope = materialReady(panel);
  if (!scope) return resetMaterialStock("请确认配置已载入并保存、连接正常、无运行或待复核任务后再查库存。");
  resetMaterialStock("正在读取同一份账面库存…");
  const identity = toolsIdentity, source = $("materialList").value;
  const read = panel.read = {scope, generation:runnerStartGeneration, controller:new AbortController()};
  const current = () => panel === materialPanel && panel.read === read;
  const expire = message => { if (current()) resetMaterialStock(message); };
  panel.expiry = setTimeout(() => expire("读取超时，请重试。"), 10000);
  $("materialCheck").disabled = true;
  try {
    const data = await api(`${profileUrl(panel.session.name)}/material-stock?stages=1`, {
      method:"POST", headers:{"If-Match":panel.session.tag}, cache:"no-store", redirect:"error",
      signal:read.controller.signal, body:JSON.stringify({identity,items:plan.items})
    });
    if (!current()) return;
    syncMaterialPlanner();
    if (!current()) return;
    if (source !== $("materialList").value || panel.hasDraft()) return expire("清单已变化，请重新核对。");
    const result = materialAllocation(plan, data, identity);
    if (!result) return expire("库存来源、时间或材料不符，未计算缺口。");
    const output = $("materialOutput");
    output.innerHTML = materialSummary(result, panel.names, materialStageSummary(result, panel.names, data.advice));
    output.onclick = event => {
      const button = event.target.closest("[data-material-first]");
      if (!button || !output.contains(button) || !current()) return;
      syncMaterialPlanner();
      if (!current()) return;
      const list = $("materialList");
      if (list.value !== source || panel.hasDraft()) return expire("清单已变化，请重新核对。");
      const moved = prioritizeMaterial(source, result, Number(button.dataset.materialFirst));
      if (moved === null) return;
      list.value = moved;
      expire("已调整同种材料的分配顺序，请重新核对库存缺口。");
      $("materialCheck").focus();
    };
    $("materialStatus").textContent = "本次核对结果保留一分钟。未写入任务或账本。";
    $("materialCheck").disabled = false;
    clearTimeout(panel.expiry);
    panel.expiry = setTimeout(() => expire("库存快照已过期，请重新核对。"), 60000);
    output.focus({preventScroll:true});
    $("materialStatus").scrollIntoView({block:"start"});
  } catch (error) {
    expire([409,412].includes(error?.status) ? "配置来源或运行状态变化，请重新载入后核对。" : "库存读取失败，未计算缺口。");
  }
}

function openMaterialPlanner(opener) {
  const dialog = $("materialDialog");
  if (materialPanel || !dialog?.showModal || !opener.isConnected || opener.disabled || state.currentView !== "tools") return;
  const names = materialNames(dropOptions());
  dialog.innerHTML = `<header><h2 id="materialTitle">材料规划</h2><button id="materialClose" type="button">关闭</button></header>
    <div id="materialBody" tabindex="0" spellcheck="false" autocapitalize="off">
      <p id="materialHint">手填培养或备货需求。核对时只提交材料 ID 和配置来源，不上传数量或用途。不会启动识别、作战或修改配置。</p>
      <div class="materialFields"><label>材料<input id="materialKey" list="materialOptions" autocomplete="off" placeholder="名称或材料 ID"></label>
        <datalist id="materialOptions">${[...names].filter(([,name])=>name).map(([key,name])=>`<option value="${key}" label="${escapeHtml(name)}"></option>`).join("")}</datalist>
        <label>需要数量<input id="materialAmount" type="text" inputmode="numeric" placeholder="1–999999" autocomplete="off"></label>
        <label>用途（选填）<input id="materialPurpose" autocomplete="off" placeholder="例如：干员甲专精"></label>
        <button type="button" id="materialAdd">加入清单</button>
      </div>
      <label>需求清单<textarea id="materialList" spellcheck="false" autocomplete="off" rows="5" placeholder="30011:20 干员甲专精&#10;30011:15 干员乙精二"></textarea></label>
      <p>每行「材料ID:数量 用途」，可直接修改、粘贴或调换顺序，最多 50 行。重复材料的需求相加，先满足靠前的行。</p>
      <div class="materialActions"><button type="button" id="materialCheck">核对缺口与关卡建议</button><button type="button" id="materialDownload">下载私有清单</button></div>
      <p>按当前配置的执行账本、战报和本地关卡日历试算，不使用仓库页的展示数字。清单关窗即清空，下载后可粘贴回来。</p>
      <p id="materialStatus" role="status"></p><div id="materialOutput" tabindex="-1"></div>
    </div>`;
  const key = $("materialKey"), amount = $("materialAmount"), purpose = $("materialPurpose"), list = $("materialList");
  const hasDraft = () => Boolean(key.value || amount.value || purpose.value);
  const panel = materialPanel = {dialog, opener, names, session:profileSession, hasDraft};
  function close() {
    if (!hasDraft() && !list.value || window.confirm("关闭将清空本页需求清单，确定关闭？")) closeMaterialPlanner();
  }
  dialog.oninput = dialog.onchange = () => resetMaterialStock();
  dialog.oncancel = e => { e.preventDefault(); close(); };
  dialog.onclose = () => { if (!dialog.open) closeMaterialPlanner(); };
  $("materialClose").onclick = close;
  $("materialAdd").onclick = () => {
    resetMaterialStock();
    try {
      const line = materialLine(names, key.value, amount.value, purpose.value);
      const text = (list.value && !list.value.endsWith("\n") ? list.value+"\n" : list.value) + materialText([line]);
      parseMaterialPlan(text);
      list.value = text;
      key.value = amount.value = purpose.value = "";
      list.scrollTop = list.scrollHeight;
      key.focus();
    } catch (error) { resetMaterialStock(error.message); }
  };
  function withPlan(action) {
    if (materialPanel !== panel) return;
    if (hasDraft()) return resetMaterialStock("上方还有未加入的需求，请先加入清单或清空输入。");
    let plan;
    try { plan = parseMaterialPlan(list.value); }
    catch (error) { return resetMaterialStock(error.message); }
    action(plan);
  }
  $("materialCheck").onclick = () => withPlan(plan => checkMaterialStock(panel, plan));
  $("materialDownload").onclick = () => withPlan(plan => {
    const source = list.value;
    if (!window.confirm("仅下载需求和用途，不含库存、配置或账号。用途可能包含私有信息，请勿公开。")) return;
    if (materialPanel !== panel || list.value !== source || hasDraft() || !dialog.open) return;
    window.downloadTextFile(materialText(plan.lines), "materials-private.txt");
  });
  document.addEventListener("visibilitychange", syncMaterialPlanner);
  dialog.showModal();
  key.focus();
}
