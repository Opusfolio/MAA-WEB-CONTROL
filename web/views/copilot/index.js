const COPILOT_TABS = ["主线/故事集/SideStory", "保全派驻", "悖论模拟", "其他活动"];
const USE_COPILOT_LIST_TIP = [
  "主线仅支持同一章节。故事集与 SideStory 限当前页面，普通、EX、S 不互跳。",
  "悖论模拟请从干员列表开始。只执行已勾选的作业。",
  "选择本地文件会上传并加入列表，手输路径或代码需另点添加。"
].join("\n");

const COPILOT_STORAGE_KEY = "maa-web.copilotState";
const COPILOT_DEFAULTS = {
  tab:0, filename:"", form:false, useFormation:false, formationIndex:"1", ignoreRequirements:false,
  useSupportUnit:false, supportUsage:"1", supportUnitName:"", addTrust:false, addUserAdditional:false,
  userAdditional:"", useCopilotList:false, useSanityPotion:false, useSinglePotion:false, loop:false, loopTimes:1,
  taskName:"", tasks:[], sourcesByTab:{}
};
const COPILOT_STATE = {
  ...COPILOT_DEFAULTS, tasks:[], sourcesByTab:{}, ...restoreCopilotState(),
  filePopupOpen:false, idle:true, launching:false, stopping:false, runnerState:state.runnerState || "Idle",
  resolvedFor:"", resolveError:"", resolvedPath:"", resolvedInfo:null, resolveBusy:false, batchNotice:""
};
normalizeCopilotState();
let COPILOT_OPTIONS = null;
let copilotWired = false;
const copilotExpandedFolders = new Set();

function restoreCopilotState() {
  const parsed = MaaStorage.readObject(COPILOT_STORAGE_KEY, null);
  if (!parsed) return {};
  const restored = {};
  for (const [key,fallback] of Object.entries(COPILOT_DEFAULTS)) {
    if (typeof fallback === "string") MaaStorage.copyString(parsed, restored, key);
    if (typeof fallback === "boolean") MaaStorage.copyBoolean(parsed, restored, key);
    if (Array.isArray(fallback) && Array.isArray(parsed[key])) restored[key] = parsed[key].map(normalizeCopilotTask).filter(Boolean);
  }
  if (Number.isInteger(parsed.tab) && COPILOT_TABS[parsed.tab]) restored.tab = parsed.tab;
  if (["number","string"].includes(typeof parsed.loopTimes)) restored.loopTimes = parsed.loopTimes;
  restored.sourcesByTab = {};
  for (const tab of COPILOT_TABS.keys()) {
    const slot = parsed.sourcesByTab?.[tab];
    if (tab !== (restored.tab ?? 0) && Array.isArray(slot?.tasks)) {
      restored.sourcesByTab[tab] = {
        filename:typeof slot.filename === "string" ? slot.filename : "",
        taskName:typeof slot.taskName === "string" ? slot.taskName : "",
        tasks:slot.tasks.map(normalizeCopilotTask).filter(Boolean)
      };
    }
  }
  return restored;
}

function persistCopilotState() {
  normalizeCopilotState();
  MaaStorage.writeObject(COPILOT_STORAGE_KEY, MaaStorage.pick(COPILOT_STATE, Object.keys(COPILOT_DEFAULTS)));
}

function normalizeCopilotTask(task) {
  if (!task || typeof task !== "object" || Array.isArray(task)) return null;
  return {
    name:typeof task.name === "string" ? task.name : "未命名",
    path:typeof task.path === "string" ? task.path : "",
    // Old display names are often filenames, not stage navigation codes.
    nav:typeof task.nav === "string" ? task.nav : "",
    raid:task.raid === true, checked:task.checked !== false
  };
}

function normalizeCopilotState() {
  if (![0,2].includes(COPILOT_STATE.tab)) COPILOT_STATE.useCopilotList = false;
  if (COPILOT_STATE.tab !== 0 || !COPILOT_STATE.useCopilotList) COPILOT_STATE.importDeclaredDifficulty = false;
}

function setCopilotViewOptions(options) {
  COPILOT_OPTIONS = options || null;
  renderCopilotView();
}

function copilotEditingLocked() {
  return !COPILOT_STATE.idle || COPILOT_STATE.launching || COPILOT_STATE.stopping || Boolean(copilotBatch || copilotReview);
}

function idleDisabledAttr() {
  return copilotEditingLocked() ? " disabled" : "";
}

function copilotUnavailable() {
  const feature = state.capabilities?.features?.copilot;
  return feature?.available === false ? (feature.reason || "后端能力尚未接入。") : "";
}

function renderCopilotView() {
  syncCopilotRunState(state.runnerState, false);
  const s = COPILOT_STATE;
  const withList = s.useCopilotList || [1,3].includes(s.tab);
  $("copilotLayout")?.classList.toggle("withList", withList);
  const root = $("copilotViewRoot");
  if (!root) return;
  const unavailable = copilotUnavailable();
  root.innerHTML = `
    <section class="copilotMain">
      ${unavailable ? `<p class="featureUnavailable">${escapeHtml(unavailable)}</p>` : ""}
      <div class="copilotTop">
        <div class="copilotTabs" role="group" aria-label="作业类型">${COPILOT_TABS.map(copilotTabButton).join("")}</div>
        ${renderCopilotPathRow()}
        <div class="cpSourceActions">
          <button type="button" data-copilot-action="resolve"${idleDisabledAttr()}>解析</button>
          <small>可填服务端 JSON 路径。单份代码如 prts://123，解析时优先使用缓存。作业集用 s123。</small>
          ${copilotBatch ? '<button type="button" data-copilot-action="cancelImport">停止导入</button>' : ""}
        </div>
        <div class="copilotInfoBlock" role="status">${renderCopilotInfoBlock()}</div>
      </div>
      <div class="copilotBody">
        <div class="copilotRunColumn">
          ${renderCopilotRunButton()}
          ${renderCopilotOptions()}
        </div>
        ${withList ? renderCopilotList() : ""}
      </div>
      <div class="copilotFooter">${renderCopilotLinks()}</div>
    </section>`;
}

function renderCopilotLinks() {
  const s = COPILOT_STATE, info = s.resolvedInfo;
  const current = info && !info.validation && !s.resolveBusy && !s.resolveError && !s.resolvedSet &&
    s.resolvedFor && s.resolvedFor === s.filename.trim() && (info.operation_type === "SSSCopilot") === (s.tab === 1);
  const stage = current && typeof info.stage_name === "string" ? info.stage_name.trim() : "";
  const validStage = /^[a-z0-9_\u3400-\u9fff-]{1,128}$/i.test(stage);
  const map = validStage ? "map/" + encodeURIComponent(stage) : "areas";
  const links = [
    ["https://prts.plus", "自动战斗作业分享"],
    [`https://map.ark-nights.com/${map}?coord_override=maa`, validStage ? `${stage} 地图坐标` : "自动战斗地图坐标"]
  ];
  // Treat documentation as untrusted text. Extract only the video ID and optional part.
  const details = current && typeof info.details === "string" ? info.details : "";
  const video = /(?:^|[^a-z0-9_])(bv[a-z0-9]{10}|av[1-9][0-9]{0,19})(?![a-z0-9_])(?:\/?\?p=([1-9][0-9]{0,5})(?![a-z0-9_]))?/i.exec(details);
  if (video) {
    const id = (/^bv/i.test(video[1]) ? "BV" : "av") + video[1].slice(2);
    const part = video[2];
    links.push([`https://www.bilibili.com/video/${id}${part ? "/?p=" + part : ""}`, part ? `参考视频 · P${part}` : "参考视频"]);
  }
  return links.map(([url, label]) =>
    `<a class="copilotLink" href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(label)}</a>`).join("");
}

function wireCopilotView() {
  const root = $("copilotViewRoot");
  if (!root || copilotWired) return;
  root.addEventListener("click", onCopilotClick);
  root.addEventListener("contextmenu", onCopilotContextMenu);
  root.addEventListener("change", onCopilotChange);
  root.addEventListener("input", onCopilotInput);
  for (const type of ["dragover", "dragleave", "drop"]) root.addEventListener(type, onCopilotFileDrag);
  root.addEventListener("keydown", event => {
    if (event.key === "Enter" && !event.isComposing && event.target.id === "copilotFilenameInput") {
      event.preventDefault();
      runCopilotAction("resolve");
    }
  });
  $("copilotClearLogsButton")?.addEventListener("click", () => clearLogs().catch(showError));
  $("copilotRawLogToggle")?.addEventListener("click", toggleRawLog);
  copilotWired = true;
}

function copilotTabButton(label, index) {
  const active = COPILOT_STATE.tab === index;
  return `<button class="copilotTab${active ? " active" : ""}" type="button" aria-pressed="${active}" data-copilot-tab="${index}"${idleDisabledAttr()}>${escapeHtml(label)}</button>`;
}

function renderCopilotPathRow() {
  const s = COPILOT_STATE;
  return `<div class="copilotPathRow">
      <div class="copilotPathBox">
        <input id="copilotFilenameInput" value="${escapeHtml(s.filename)}" aria-label="作业路径或神秘代码，也可拖入 JSON 文件" placeholder="路径、代码或拖入 JSON" autocomplete="off"${idleDisabledAttr()} />
        <button class="pathDropButton" type="button" data-copilot-action="toggleFiles" aria-label="选择服务端作业" aria-expanded="${s.filePopupOpen}"${idleDisabledAttr()}>${s.filePopupOpen ? "⌃" : "⌄"}</button>
        ${s.filePopupOpen ? renderFilePopup() : ""}
      </div>
      ${iconButton("selectFile", "上传", "选择本地作业 JSON（会上传到服务器供 MAA 读取）")}
      ${iconButton("pasteTask", "粘贴", "读取剪贴板并解析一个作业，代码可能请求作业站")}
      ${[0,2].includes(s.tab) ? iconButton("pasteSet", "作业集", "从剪贴板读取作业集代码或多行作业，解析代码会访问作业站") : ""}
      <input id="copilotFilePicker" class="hiddenFileInput" type="file" accept=".json" />
    </div>`;
}

function renderFilePopup() {
  const files = COPILOT_OPTIONS?.copilot?.files || [];
  const content = files.length ? files.map(item => renderFileItem(item, 0)).join("") :
    '<div class="fileTreeEmpty">resource/copilot 下没有可选作业</div>';
  return `<div class="copilotFilePopup">${content}</div>`;
}

function renderFileItem(item, depth) {
  const folder = item.is_folder;
  const children = Array.isArray(item.children) ? item.children : [];
  const path = (folder ? (item.relative_path || item.path) : (item.path || item.relative_path)) || "";
  const expanded = folder && copilotExpandedFolders.has(path);
  return `<button type="button" class="fileTreeItem ${folder ? "folder" : "file"}" style="--depth:${depth}"
    data-copilot-${folder ? "folder" : "file"}="${escapeHtml(path)}"${folder ? ` aria-expanded="${expanded}"` : ""}${idleDisabledAttr()}>
      ${folder ? (expanded ? "▾" : "▸") : "·"} ${escapeHtml(item.name || "")}</button>
    ${expanded ? children.map(child => renderFileItem(child, depth+1)).join("") : ""}`;
}

function renderCopilotRunButton() {
  const s = COPILOT_STATE;
  const busy = isRunnerBusy(s.runnerState);
  const mine = busy && state.runnerCopilotRunId;
  const stopping = s.stopping || s.runnerState === "Stopping";
  const label = stopping ? "停止中" : mine ? "停止作业" : busy ? "其他任务运行中" : s.launching ? "正在提交" : "核对作业";
  const disabled = busy ? (!mine || stopping || state.runnerStatusUnavailable) : (copilotEditingLocked() || copilotUnavailable());
  return `<button class="copilotStartButton" type="button" data-copilot-action="${mine ? "stop" : "start"}"${disabled ? " disabled" : ""}>${label}</button>`;
}

function copilotRefreshId() {
  const s = COPILOT_STATE;
  if (s.resolveBusy || s.resolvedSet || !s.resolvedFor || s.resolvedFor !== s.filename.trim()) return null;
  const id = s.resolveError ? s.retryId : s.resolvedInfo?.source === "prts.plus" && s.resolvedInfo.upstream_id;
  return Number.isSafeInteger(id) && id > 0 && id <= 999999999 ? id : null;
}

function copilotRefreshLine() {
  const id = copilotRefreshId();
  if (!id) return "";
  const mode = COPILOT_STATE.resolvedInfo?.retrieval;
  const hint = mode === "cached" ? "已读取缓存" : mode === "downloaded" ? "已从作业站下载" :
    mode === "refreshed" ? "已重新获取。列表和收藏仍保留原文件" : "";
  return `<div class="cpSourceActions"><button type="button" data-copilot-action="refreshSource"${idleDisabledAttr()}>重新获取 #${id}</button>
    <small>${hint || "从作业站读取最新内容"}</small></div>`;
}

function currentCopilotRating() {
  const s = COPILOT_STATE, info = s.resolvedInfo;
  if (info?.source !== "prts.plus" || info.validation || s.resolveBusy || s.resolveError || s.resolvedSet ||
      !s.resolvedFor || s.resolvedFor !== s.filename.trim() || !Number.isSafeInteger(info.upstream_id) ||
      info.upstream_id <= 0 || (info.operation_type === "SSSCopilot") !== (s.tab === 1)) return null;
  return s.ratingAction;
}

function copilotRatingLine() {
  const action = currentCopilotRating();
  if (!action) return "";
  const id = COPILOT_STATE.resolvedInfo.upstream_id;
  let controls;
  if (action.status === "available" && /^[a-f0-9]{32}$/.test(action.token)) {
    controls = `<button type="button" data-cp-rate="Like"${idleDisabledAttr()}>赞</button>
      <button type="button" data-cp-rate="Dislike"${idleDisabledAttr()}>踩</button>`;
  } else if (action.status === "pending") controls = "正在提交，请勿重复操作";
  else if (action.status === "sent") controls = "作业站已接收评价";
  else if (action.status === "unavailable") controls = "本次未提交，请重新解析并核对状态";
  else if (action.status === "unknown") controls = "结果未确认，未自动重试";
  else return "";
  return `<div class="cpRating" role="status"><span>评价作业 #${id}</span>${controls}</div>`;
}

async function rateCopilot(rating) {
  const s = COPILOT_STATE, action = currentCopilotRating();
  if (state.currentView !== "copilot" || copilotEditingLocked() || action?.status !== "available" ||
      !/^[a-f0-9]{32}$/.test(action.token) || !["Like","Dislike"].includes(rating)) return;
  const id = s.resolvedInfo.upstream_id, label = rating === "Like" ? "赞" : "踩";
  if (!window.confirm(`确认给作业 #${id} 点“${label}”？\n服务器将向 prts.maa.plus 发送作业编号和本次评价。\n不会发送作业文件或游戏账号信息。`)) return;
  if (action !== currentCopilotRating() || copilotEditingLocked()) return;
  const pending = s.ratingAction = {status:"pending"};
  refreshCopilotInfoBlock();
  let status = "unknown";
  try {
    const result = await api("/api/copilot/rating", {
      method:"POST", redirect:"error", cache:"no-store",
      body:JSON.stringify({id, rating, token:action.token, confirmed:true})
    });
    if (result?.id === id && result.ok === true && result.status === "sent") status = "sent";
    if (result?.id === id && result.ok === false && result.status === "unavailable") status = "unavailable";
  } catch { /* A lost response does not mean a vote was rejected. */ }
  if (pending !== s.ratingAction) return;
  s.ratingAction = {status};
  refreshCopilotInfoBlock();
}

function renderCopilotInfoBlock() {
  const s = COPILOT_STATE;
  const notice = s.batchNotice ? `<div class="cpBatch">${escapeHtml(s.batchNotice)}</div>` : "";
  if (s.resolveBusy) return '<div class="copilotInfoLine loading">正在解析作业…</div>';
  if (s.resolveError) return `<div class="copilotInfoLine error">${escapeHtml(s.resolveError)}</div>${copilotRefreshLine()}`;
  if (s.resolvedSet && s.resolvedFor === s.filename.trim() && s.tab === 0) {
    const {id, name, ids} = s.resolvedSet;
    const repeats = ids.length - new Set(ids).size;
    return `<section class="cpSet">
      <strong>作业集 #${id} · <bdi>${escapeHtml(name || "未命名")}</bdi> · ${ids.length} 份</strong>
      ${repeats ? `<span class="cpWarn">含 ${repeats} 个重复编号，按原顺序保留。</span>` : ""}
      <details><summary>查看导入顺序</summary>${ids.map(n => "#" + n).join(" → ")}</details>
      <small>仅获取了清单。导入将依次解析并追加到已有列表，新增条目默认勾选，不会启动。列表已勾选 ${s.tasks.filter(t => t.checked !== false).length} 条。</small>
      <div class="cpSourceActions"><button type="button" data-copilot-action="importSet"${idleDisabledAttr()}>导入这 ${ids.length} 份作业</button>
        <button type="button" data-copilot-action="dismissSet"${idleDisabledAttr()}>取消预览</button></div>
    </section>`;
  }
  const info = s.resolvedInfo;
  if (!info) return notice;
  const opers = Array.isArray(info.opers) ? info.opers : [];
  const source = info.source === "prts.plus" ? `prts.plus #${info.upstream_id ?? "?"}` : "本地";
  const segments = [info.stage_name, info.title, `干员 ${opers.length} · 组 ${info.group_count || 0} · 动作 ${info.action_count || 0}`,
    Number.isInteger(info.rating_level) && `评级 ${info.rating_level}`,
    info.uploader && `by ${info.uploader}`].filter(Boolean);
  const error = info.validation || ((info.operation_type === "SSSCopilot") !== (s.tab === 1) ? "请切换到匹配的作业模式。" : "");
  return `${notice}<div class="copilotInfoLine"><span class="copilotInfoMain">${segments.map(v => escapeHtml(String(v))).join(" · ")}</span><span class="copilotInfoSource">${escapeHtml(source)}</span></div>
    ${copilotRefreshLine()}${copilotRatingLine()}
    ${info.minimum_required ? `<p>${copilotVersionNotice(info.minimum_required)}</p>` : ""}
    ${s.tab === 0 ? copilotDifficultyNotice(info.difficulty) : ""}
    ${error ? `<p class="cpDanger">${escapeHtml(error)}</p>` : ""}
    ${info.details ? `<details><summary>作业说明</summary><div class="copilotInfoDetail">${escapeHtml(info.details)}</div></details>` : ""}
    <div class="cpTags">${copilotOperators(opers.slice(0,12), null)}${opers.length > 12 ? `+${opers.length-12}` : ""}</div>`;
}

function syncCopilotRunState(runnerState = state.runnerState, shouldRender = true, listChanged = false) {
  const s = COPILOT_STATE;
  const next = runnerState || "Idle";
  const idle = !isRunnerBusy(next) && !s.launching;
  const owner = state.runnerStatusUnavailable ? "" : state.runnerCopilotRunId;
  const changed = idle !== s.idle || next !== s.runnerState || owner !== s.owner;
  Object.assign(s, {runnerState:next, idle, owner});
  if (!shouldRender) return;
  syncCopilotReview();
  if (!idle && copilotBatch) stopCopilotImport();
  else if ((changed || listChanged) && state.currentView === "copilot") renderCopilotView();
}

function renderCopilotOptions() {
  const s = COPILOT_STATE;
  const regular = [0,3].includes(s.tab);
  const potion = s.useCopilotList ? "useSanityPotion" : "useSinglePotion";
  return `<div class="copilotOptions">
    ${[0,2].includes(s.tab) ? check("useCopilotList", "多作业模式", s.useCopilotList, USE_COPILOT_LIST_TIP) : "<small>单份执行；下方收藏仅用于填入路径。</small>"}
    ${!s.useCopilotList && s.tab !== 2 ? renderLoopOptions() : ""}
    ${regular ? check(potion, "允许使用理智药", s[potion], "核心会尝试使用理智药，网页不设瓶数上限。") : ""}
    ${regular ? check("form", "自动编队", s.form, "可能无法识别带有「特别关注」标记的干员。") : ""}
    ${regular && s.form ? copilotFormationMarkup() : ""}
  </div>`;
}

function renderLoopOptions() {
  const s = COPILOT_STATE;
  return `<div class="cpLoop">${check("loop", "循环次数", s.loop)}
    ${s.loop ? `<input class="loopTimesInput" aria-label="循环次数" type="number" min="1" max="9999" value="${escapeHtml(s.loopTimes)}" data-copilot-field="loopTimes"${idleDisabledAttr()}>` : ""}</div>`;
}

function renderCopilotList() {
  const s = COPILOT_STATE;
  if (s.useCopilotList) return renderCopilotListEditor();
  return `<section class="cpShelf" aria-label="作业收藏"><strong>作业收藏 · 不批量执行</strong>
    <div class="cpSourceActions"><button type="button" data-copilot-action="importFiles"${idleDisabledAttr()}>导入收藏</button>
      <button type="button" data-copilot-action="addTask"${idleDisabledAttr()}>收藏当前</button></div>
    ${s.tasks.map((task,i) => `<div class="cpShelfItem"><span>${escapeHtml(task.name)}</span>
      <button type="button" data-copilot-action="selectTask" data-task-index="${i}"${idleDisabledAttr()}>填入</button>
      <button type="button" data-copilot-action="deleteTask" data-task-index="${i}"${idleDisabledAttr()}>删除</button></div>`).join("")}
  </section>`;
}

function check(field, label, value, tooltip = "") {
  const input = `<label class="copilotCheck"><input type="checkbox" data-copilot-field="${field}" ${value ? "checked" : ""}${idleDisabledAttr()}><span>${escapeHtml(label)}</span></label>`;
  return tooltip ? `<div class="cpChoice">${input}${tip(tooltip)}</div>` : input;
}

function select(field, options, value) {
  const html = options.map(option => {
    const item = typeof option === "object" ? option : {label:option,value:option};
    return `<option value="${escapeHtml(item.value)}"${String(item.value) === String(value) ? " selected" : ""}>${escapeHtml(item.label)}</option>`;
  }).join("");
  return `<select class="copilotSmallSelect" aria-label="${field === "formationIndex" ? "编队栏位" : "助战模式"}" data-copilot-field="${field}"${idleDisabledAttr()}>${html}</select>`;
}

function iconButton(action, text, tooltip) {
  return `<button class="copilotIconButton" type="button" data-copilot-action="${action}" title="${escapeHtml(tooltip)}" aria-label="${escapeHtml(tooltip)}"${idleDisabledAttr()}>${escapeHtml(text)}</button>`;
}

function tip(text) {
  return `<span class="copilotTipIcon" data-tip="${escapeHtml(text)}" tabindex="0" aria-label="${escapeHtml(text)}">?</span>`;
}

function onCopilotClick(event) {
  if (onCopilotListClick(event) || onCopilotFormationClick(event)) return;
  const target = event.target.closest("button");
  if (!target || !target.isConnected || target.disabled) return;
  if (target.dataset.cpRate) return rateCopilot(target.dataset.cpRate);
  const {copilotAction:action, copilotTab:tab, copilotFolder:folder, copilotFile:file} = target.dataset;
  if (action) return runCopilotAction(action, {event});
  if (copilotEditingLocked()) return;
  if (target.hasAttribute("data-cp-training")) return openYituliu(target);
  if (tab !== undefined) return setCopilotTab(Number(tab));
  if (folder !== undefined) {
    if (copilotExpandedFolders.has(folder)) copilotExpandedFolders.delete(folder);
    else copilotExpandedFolders.add(folder);
    renderCopilotView();
  } else if (file) {
    fillCopilotSource(file);
    persistCopilotState();
    renderCopilotView();
  }
}

function onCopilotContextMenu(event) {
  if (onCopilotListContextMenu(event)) return;
  const action = event.target.closest("[data-copilot-action]")?.dataset.copilotAction;
  if (action !== "addTask" || COPILOT_STATE.tab !== 0) return;
  event.preventDefault();
  runCopilotAction(action, {event, alternate:true});
}

function onCopilotChange(event) {
  if (onCopilotListChange(event) || copilotEditingLocked()) return;
  const target = event.target;
  if (target.dataset.cpEditSkill !== undefined) return onCopilotExtraSkill(target);
  const field = target.dataset.copilotField;
  if (target.id === "copilotFilePicker" && target.files?.length) {
    const files = [...target.files];
    target.value = "";
    return importCopilotSources(files, target.multiple);
  }
  if (field === "operboxAssist") {
    const snapshot = copilotTrainingSnapshot();
    TOOLS_STATE.yituliuAssist = target.checked && snapshot ? snapshot.version : "";
    if (!snapshot) refreshCopilotTraining();
    return;
  }
  if (!Object.hasOwn(COPILOT_DEFAULTS, field)) return;
  // Text fields already updated on input. Replacing the tags on blur would
  // remove a just-pressed delete button before its click event can arrive.
  if (target.type !== "checkbox" && target.tagName !== "SELECT") return;
  COPILOT_STATE[field] = target.type === "checkbox" ? target.checked : target.value;
  if (field === "form" && !target.checked && typeof TOOLS_STATE !== "undefined") TOOLS_STATE.yituliuAssist = "";
  persistCopilotState();
  renderCopilotView();
  $("copilotViewRoot").querySelector(`[data-copilot-field="${field}"]`)?.focus({preventScroll:true});
}

function onCopilotInput(event) {
  if (copilotEditingLocked()) return;
  const target = event.target;
  const field = target.dataset.copilotField;
  if (target.id === "copilotFilenameInput") {
    COPILOT_STATE.filename = target.value;
    scheduleCopilotResolve();
  } else if (target.id === "copilotTaskNameInput") {
    COPILOT_STATE.taskName = target.value;
  } else if (["userAdditional", "supportUnitName", "loopTimes"].includes(field)) {
    COPILOT_STATE[field] = target.value;
    const formation = target.closest(".cpFormation");
    if (formation) {
      formation.querySelector("[data-cp-extra-error]").hidden = true;
      formation.querySelector("[data-cp-ops]").innerHTML = copilotExtraMarkup();
    }
  } else return;
  persistCopilotState();
}

async function runCopilotAction(action, payload = {}) {
  if (action === "stop") return fireCopilotStop();
  if (action === "cancelImport") return stopCopilotImport();
  if (copilotEditingLocked()) return;
  if (action === "start") return copilotUnavailable() ? undefined : openCopilotReview();
  if (action === "resolve") return scheduleCopilotResolve(true);
  if (action === "refreshSource") {
    const id = copilotRefreshId();
    if (id) return triggerCopilotResolve(COPILOT_STATE.resolvedFor, id);
    return;
  }
  if (action === "importSet" && COPILOT_STATE.resolvedSet) return importCopilotSources(null, true, COPILOT_STATE.resolvedSet);
  if (action === "dismissSet" && COPILOT_STATE.resolvedSet) {
    resetCopilotResolve();
    refreshCopilotInfoBlock();
    return $("copilotFilenameInput")?.focus();
  }
  if (action === "selectFile" || action === "importFiles") return pickCopilotFiles(action === "importFiles");
  if (action === "pasteTask" || action === "pasteSet") return importCopilotSources(null, action === "pasteSet");
  const s = COPILOT_STATE;
  const options = payload && typeof payload === "object" ? payload : {taskIndex:payload, alternate:Boolean(payload)};
  const index = Number(options.taskIndex ?? options.event?.target.closest("[data-task-index]")?.dataset.taskIndex);
  if (action === "toggleFiles") s.filePopupOpen = !s.filePopupOpen;
  else if (action === "addTask") {
    try { addCopilotTask(Boolean(options.alternate)); }
    catch (error) { showNotice(error.message, "warning"); return; }
  } else if (action === "clearTasks") s.tasks = options.alternate ? s.tasks.filter(task => task.checked) : [];
  else if (action === "deleteTask" && s.tasks[index]) s.tasks.splice(index, 1);
  else if (action === "selectTask" && s.tasks[index]) {
    const task = s.tasks[index];
    fillCopilotSource(task.path, task.nav);
    if (options.alternate) s.useCopilotList = false;
  } else return;
  if (action !== "toggleFiles") persistCopilotState();
  renderCopilotView();
}

function setCopilotTab(tab) {
  const s = COPILOT_STATE;
  if (copilotEditingLocked() || !Number.isInteger(tab) || !COPILOT_TABS[tab] || s.tab === tab) return;
  if (typeof TOOLS_STATE !== "undefined") TOOLS_STATE.yituliuAssist = "";
  resetCopilotResolve();
  // Keep the legacy list in its current mode. Never execute an SSS bookmark
  // or a regular queue as a paradox job just because a tab was selected.
  s.sourcesByTab[s.tab] = {filename:s.filename, taskName:s.taskName, tasks:s.tasks};
  const next = s.sourcesByTab[tab] || {filename:"", taskName:"", tasks:[]};
  delete s.sourcesByTab[tab];
  Object.assign(s, next, {tab, batchNotice:"", filePopupOpen:false});
  persistCopilotState();
  renderCopilotView();
  $("copilotViewRoot")?.querySelector(".copilotTab.active")?.focus({preventScroll:true});
}

function fillCopilotSource(path, nav = "") {
  Object.assign(COPILOT_STATE, {filename:path, taskName:nav, filePopupOpen:false});
  scheduleCopilotResolve();
}

function addCopilotTask(raid) {
  const s = COPILOT_STATE;
  const path = copilotFilePath();
  const label = s.taskName.trim();
  const name = label || s.resolvedInfo?.stage_name || basenameWithoutExt(path) || "未命名";
  s.tasks.push({name, path, nav:s.tab === 0 ? label : "", raid:s.tab === 0 && raid, checked:true});
  s.taskName = "";
}

function basenameWithoutExt(path) {
  return (String(path || "").split(/[\\/]/).pop() || "").replace(/\.json$/i, "");
}

function copilotStartPayload() {
  const s = COPILOT_STATE;
  if (s.resolvedSet) throw Error("作业集尚未加入列表，请先导入或取消预览。");
  const kind = ["Copilot", "SSSCopilot", "ParadoxCopilot", "Copilot"][s.tab];
  const job = {profile_name:state.profile?.name, task_type:kind};
  if (!kind || !job.profile_name) throw Error("请选择作业模式和当前配置。");
  if (s.useCopilotList && [0,2].includes(s.tab)) {
    const tasks = s.tasks.filter(task => task.checked !== false);
    if (!tasks.length || tasks.length > 64) throw Error("请勾选 1 至 64 份作业。");
    if (tasks.some(task => !task.path?.trim() || !copilotLocalPath(task.path))) throw Error("已选作业缺少有效路径，请重新解析后添加。");
    if (s.tab === 2) job.list = tasks.map(task => task.path);
    else job.copilot_list = tasks.map(task => ({filename:task.path, is_raid:Boolean(task.raid),
      ...(task.nav ? {nav_name_override:task.nav} : {})}));
  } else {
    job.filename = copilotFilePath();
    if (kind !== "ParadoxCopilot" && s.loop) job.loop_times = copilotNumber(s.loopTimes, 1, 9999, "循环次数");
  }
  if (kind !== "Copilot") return job;
  if (s.useCopilotList ? s.useSanityPotion : s.useSinglePotion) job.use_sanity_potion = true;
  if (!s.form) return job;
  job.formation = true;
  if (typeof TOOLS_STATE !== "undefined" && TOOLS_STATE.yituliuAssist) {
    const snapshot = copilotTrainingSnapshot();
    if (snapshot?.version !== TOOLS_STATE.yituliuAssist) throw Error("练度记录已变化，请保存配置并重新核对。");
    job.operbox_version = snapshot.version;
  }
  if (s.useFormation) job.formation_index = copilotNumber(s.formationIndex, 1, 4, "编队栏位");
  if (s.ignoreRequirements) job.ignore_requirements = true;
  if (s.addTrust) job.add_trust = true;
  if (s.useSupportUnit) {
    job.support_unit_usage = copilotNumber(s.supportUsage, 1, 3, "助战模式");
    if (job.support_unit_usage === 2) job.support_unit_name = copilotName(s.supportUnitName);
  }
  if (s.addUserAdditional) {
    job.user_additional = parseUserAdditional(s.userAdditional);
    if (!job.user_additional.length) throw Error("请填写追加干员或取消勾选。");
  }
  return job;
}

const COPILOT_ACTIONS = Object.fromEntries([
  "toggleFiles", "selectFile", "pasteTask", "pasteSet", "start", "stop", "resolve", "importFiles",
  "cancelImport", "addTask", "clearTasks", "deleteTask", "selectTask"
].map(action => [action, payload => runCopilotAction(action, payload)]));
COPILOT_ACTIONS.setTab = payload => setCopilotTab(Number(payload?.tab ?? payload));

if (window.MaaFeatures) {
  window.MaaFeatures.register("copilot", {
    id:"copilot", order:1, title:"自动战斗", render:renderCopilotView, wire:wireCopilotView, actions:COPILOT_ACTIONS,
    setOptions:setCopilotViewOptions, getState:() => COPILOT_STATE, persist:persistCopilotState
  });
}
