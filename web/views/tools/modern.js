const PIXEL_DEFAULTS = Object.freeze({fit:"cover",dither:"illustration",paint_white:false,trim_border:true,brightness:1,contrast:1,saturation:1});
const PIXEL_STATE = {...PIXEL_DEFAULTS,image:"",text:"",sourceVersion:0,preview:"",groups:null,swipe:true,grid_delay:0,generation:0,
  view:[0,0,1],frameBounds:null};
const STRONGHOLD_STATE = {mode: "badge", target: 3, runs: 60, attempts: 0};

// Keep one editor and one execution path for each parameterized tool. In particular,
// calendar entries for pixel painting cannot be run as a bare Custom task.
const MINI_LINKS = [
  {value:"Reclamation",label:"生息演算",destination:"reclamation",category:"常驻玩法",
    tip:"选择当前配置里的生息演算任务，可单独预览运行范围，也可打开任务编辑主题、策略和组装参数。"},
  {value:"MiniGame@AutoRaisePotential@Begin",label:"自动升潜",destination:"auto_potential",category:"常驻功能",
    tip:"请先进入干员列表。前往「合成与升潜」检查普通信物选项，确认后再开始。"},
  {value:"MiniGame@MaterialSynthesis@Begin",label:"材料合成",destination:"material_synthesis",category:"常驻功能",
    tip:"请从培养缺料弹窗进入加工站合成页。前往「合成与升潜」核对操作。"},
  {value:"MiniGame@CursedRelic@Begin",label:"诅咒藏品",destination:"cursed_relic",category:"常驻功能",
    tip:"从傀影肉鸽主菜单可见「探索」时开始。未找到目标时会放弃本次探索并重试。"}
];

const PIXEL_GAMES = ["MiniGame@PixelPaint","MiniGame@PixelPaint@Begin"];

function modernToolWarning(tool, calendar=activeClientOptions()?.tools?.mini_games) {
  if (!Array.isArray(calendar)) return "";
  const names = tool==="pixel_paint" ? PIXEL_GAMES : MINI_LINKS.filter(item=>item.destination===tool).map(item=>item.value);
  const blocked = calendar.find(item=>item?.enabled===false && names.includes(item.value));
  return blocked ? blocked.tip || "当前核心版本不支持此工具。" : "";
}

function modernStartButton(tool, label, ready=true) {
  const warning=modernToolWarning(tool);
  return `<button type="button" data-modern-tool="${tool}"${warning || !ready ? " disabled" : ""}>${label}</button>
    ${warning ? `<p class="miniTip" data-tool-version="${tool}">${escapeHtml(warning)}</p>` : ""}`;
}

function availableMiniGames() {
  const permanent = new Set(["SS@Store@Begin","GreenTicket@Store@Begin",YELLOW_PERMITS,RED_MODULES,"RA@Store@Begin","MiniGame@SecretFront",STRONGHOLD_GAME]);
  const base = MINI_GAMES.filter(item => permanent.has(item.value)).map(item => ({
    ...item, category: item.value.includes("@Store@") ? "常驻功能" : "常驻玩法"
  })).concat(MINI_LINKS.map(item=>({...item})));
  const calendar = activeClientOptions()?.tools?.mini_games;
  const games = new Map();
  for (const item of Array.isArray(calendar) ? calendar : []) {
    if (!item?.value || item.value === YELLOW_MODULES || LEGACY_STRONGHOLD_GAMES.includes(item.value) || games.has(item.value)) continue;
    const fixed = base.find(row => row.value === item.value);
    if (fixed) {
      if (item.enabled === false) Object.assign(fixed, {enabled:false,tip:item.tip});
      continue;
    }
    const pixel = PIXEL_GAMES.includes(item.value);
    const warning = pixel && modernToolWarning("pixel_paint",calendar);
    games.set(item.value, {...item, calendar:item,destination:pixel ? "pixel_paint" : "",
      ...(warning ? {enabled:false,tip:warning} : {})});
  }
  return [...games.values(), ...base];
}

function reclamationLinks() {
  return (state.profile?.tasks || []).flatMap((task,index)=>{
    if (task.type!=="Reclamation") return [];
    const label=`${index+1}. ${task.name || "生息演算"} · ${task.params?.theme || "沙洲遗闻"}`;
    return [{index,label,stamp:JSON.stringify([task.id,label,task.params?.mode,task.params?.strategy])}];
  });
}

function miniLinkPanel(item) {
  const ra=item.destination==="reclamation";
  const rows=ra ? reclamationLinks() : [];
  const options=rows.map(row=>`<option value="${row.index}" data-ra-stamp="${escapeHtml(row.stamp)}">${escapeHtml(row.label)}</option>`);
  return `<div class="toolsScroll miniLinkPanel">
    <p class="miniTip">${escapeHtml(miniGameTip(item))}</p>
    ${ra ? rows.length ? `<label>配置中的任务<select data-ra-choice>${options.join("")}</select></label>
      <button type="button" data-mini-open="preview" ${item.enabled===false ? "disabled" : ""}>预览单次运行</button>` :
      "<p>当前配置还没有生息演算任务，请在一键长草中添加。</p>" : ""}
  </div>`;
}

function openMiniDestination(button) {
  const item=availableMiniGames().find(row=>row.value===TOOLS_STATE.miniGame);
  const panel=button.closest(".miniGameTool");
  if (!item?.destination || !panel || panel.dataset.destination!==item.destination || item.enabled===false ||
      TOOLS_STATE.miniRunning || (item.calendar && panel.querySelector("[data-mini-snapshot]")?.dataset.miniSnapshot!==
      JSON.stringify([activeClientType(),item.calendar]))) throw Error("所选小游戏已变化，请重新选择。");
  if (item.destination==="reclamation") {
    const selected=panel.querySelector("[data-ra-choice]")?.selectedOptions?.[0];
    const rows=reclamationLinks();
    const target=rows.find(row=>row.index===Number(selected?.value) && row.stamp===selected.dataset.raStamp);
    const preview=button.dataset.miniOpen==="preview";
    if (!target && (rows.length || selected || preview)) throw Error("生息演算任务已变化，请重新选择。");
    if (!navigateToView("basement")) throw Error("无法打开一键长草，请先处理当前编辑。");
    if (!target) return;
    selectTaskIndex(target.index);
    if (preview) openManualQueue({scope:"single",index:target.index,preview:true});
    return;
  }
  const pixel=item.destination==="pixel_paint";
  setToolsTab(pixel ? 8 : 7);
  const control=pixel ? $("pixelSource") : document.querySelector(`[data-modern-tool="${item.destination}"]`);
  control?.scrollIntoView({block:"center"});
  control?.focus({preventScroll:true});
}

function miniGameTip(selected) {
  if (!selected) return "所选小游戏不在当前区服列表中，请重新选择。";
  const lines = [];
  if (selected.activity) lines.push(`所属活动：${selected.activity}`);
  if (selected.expires_at) {
    const end = new Date(selected.expires_at);
    if (Number.isFinite(end.valueOf())) lines.push(`结束时间（本机）：${end.toLocaleString()}`);
  }
  if (selected.tip) lines.push(selected.tip);
  return lines.join("\n") || TOOL_TEXT.miniEmptyTip;
}

function eventShopSettings() {
  const client = activeClientType();
  const options = activeClientOptions()?.tools?.event_shop;
  if (!options || options.client_type !== client || !Array.isArray(options.presets) || !options.presets.length) {
    throw Error("当前区服缺少活动商店预设，请重新载入配置。");
  }
  if (MINI_PREFS.shop && (!toolsReady() || MINI_PREFS.identity!==toolsIdentity)) {
    throw Error("配置已变化，等待当前配置的活动商店设置。");
  }
  const saved = MINI_PREFS.shop || TOOLS_STATE.eventShopByClient[client] || {presets:[], other:true, text:""};
  return {client, options, saved};
}

function canExchangeRedModules() {
  return UI_OPTIONS?.custom?.red_ticket_modules === true &&
    !activeClientOptions()?.tools?.mini_games?.some(item => item?.value === RED_MODULES && item.enabled === false);
}

function renderRedTicketTip(selected) {
  const tip = !canExchangeRedModules() ? "红票商店需要 MaaCore v6.24.0 及对应资源，请核对区服并更新。" :
    !toolsReady() || toolsReloadAfterSave ? "请先保存并载入当前配置。" : selected.tip;
  return `<p class="miniTip" data-red-store="${escapeHtml(toolsIdentity)}">${escapeHtml(tip)}</p>`;
}

function redTicketRequest() {
  if (!toolsReady() || toolsReloadAfterSave || !canExchangeRedModules() || TOOLS_STATE.miniGame !== RED_MODULES ||
      document.querySelector("[data-red-store]")?.dataset.redStore !== toolsIdentity) {
    throw Error("红票商店配置已变化，请重新核对。");
  }
  return {task_names:[RED_MODULES]};
}

function canExchangeYellowModules() {
  return UI_OPTIONS?.custom?.yellow_ticket_modules === true &&
    !activeClientOptions()?.tools?.mini_games?.some(item => item?.value === YELLOW_MODULES && item.enabled === false);
}

// A purchase selection lives only in this form. Changing profiles, reopening
// the store or finishing a request must never reselect a spending option.
function renderYellowTicketOptions() {
  const modules = canExchangeYellowModules();
  const ready = toolsReady() && !toolsReloadAfterSave;
  const prompt = TOOLS_STATE.miniRunning ? "正在处理本次兑换。" :
    ready ? "请至少选择一项商品。" : "请先保存并载入当前配置。";
  return `<div class="toolsScroll eventShop" data-yellow-store="${escapeHtml(toolsIdentity)}">
    <fieldset${ready && !TOOLS_STATE.miniRunning ? "" : " disabled"}><legend>本次兑换</legend>
      <label><input type="checkbox" data-yellow-ticket="permit"/>寻访凭证</label>
      <label><input type="checkbox" data-yellow-ticket="module"${modules ? "" : " disabled"}/>模组数据块</label>
      <p data-yellow-preview role="status">${prompt}</p>
    </fieldset>
    <small>兑换寻访凭证前请确认至少有 258 张黄票。模组数据块每个 20 张黄票，每月最多 4 个，会尽量兑换。\n${modules ? "同时选择时，先兑换寻访凭证，再兑换模组数据块。" : "模组数据块需要 MaaCore v6.24.0 或以上和对应的商店资源，请更新并核对区服。"}</small>
  </div>`;
}

function yellowTicketRequest() {
  const form = document.querySelector("[data-yellow-store]");
  if (!toolsReady() || toolsReloadAfterSave || form?.dataset.yellowStore !== toolsIdentity ||
      TOOLS_STATE.miniGame !== YELLOW_PERMITS) throw Error("黄票商店配置已变化，请重新核对。");
  const names = [];
  if (form.querySelector('[data-yellow-ticket="permit"]').checked) names.push(YELLOW_PERMITS);
  if (form.querySelector('[data-yellow-ticket="module"]').checked) {
    if (!canExchangeYellowModules()) throw Error("暂时无法兑换模组数据块，请更新核心和资源后重试。");
    names.push(YELLOW_MODULES);
  }
  if (!names.length) throw Error("请至少选择一项商品。");
  return names.length === 2 ? {task_names:names, sequential:true} : {task_names:names};
}

function updateYellowTicket(target) {
  const panel = target.closest(".miniGameTool");
  if (!panel || TOOLS_STATE.miniRunning) return;
  const preview = panel.querySelector("[data-yellow-preview]");
  const start = panel.querySelector(".miniStart");
  try {
    const {task_names} = yellowTicketRequest();
    preview.textContent = "兑换顺序 · " + task_names.map(name => name === YELLOW_PERMITS ? "寻访凭证" : "模组数据块").join(" → ");
    start.disabled = Boolean(toolsUnavailable());
  } catch (error) {
    preview.textContent = error.message;
    start.disabled = true;
  }
}

function eventShopRequest() {
  const {client, options, saved} = eventShopSettings();
  if (saved.presets.some(key => !options.presets.some(row => row.value === key))) {
    throw Error("旧黑名单有无法识别的预设，请重新勾选。");
  }
  const selected = options.presets.filter(row => saved.presets.includes(row.value));
  const custom = saved.other ? saved.text.split(/[;；\r\n]/).map(s => s.trim()).filter(Boolean) : [];
  const reviewed = [...new Set([...custom, ...selected.map(row => row.keyword)])];
  return {client_type:client, presets:selected.map(row => row.value), custom, reviewed};
}

function eventShopSummary() {
  try {
    const {reviewed} = eventShopRequest();
    return reviewed.length ? `跳过 ${reviewed.length} 个关键词：${reviewed.join("、")}` : "未设置黑名单，可能购买所有可兑换的限量商品。";
  } catch (error) { return error.message; }
}

function renderEventShopOptions(tip) {
  let settings;
  try { settings = eventShopSettings(); }
  catch (error) { return `<p class="formNote">${escapeHtml(error.message)}</p>`; }
  const {client, options, saved} = settings;
  return `<div class="toolsScroll eventShop" data-shop-client="${escapeHtml(client)}">
    <fieldset><legend>活动商店黑名单</legend>
      <div class="shopPresets">${options.presets.map(row =>
        `<label><input type="checkbox" data-event-shop="preset" value="${escapeHtml(row.value)}" ${saved.presets.includes(row.value) ? "checked" : ""}/>${escapeHtml(row.label)}</label>`).join("")}</div>
      <label><input type="checkbox" data-event-shop="other" ${saved.other ? "checked" : ""}/>其他关键词</label>
      <textarea data-event-shop="text" rows="2" aria-label="其他黑名单关键词" placeholder="填写游戏内关键词，用分号或换行分隔" ${saved.other ? "" : "disabled"}>${escapeHtml(saved.text)}</textarea>
      <p role="status" data-shop-preview>${escapeHtml(eventShopSummary())}</p>
    </fieldset>
    <small>预设随区服切换语言，自填词保持原文。${MINI_PREFS.shop ? "当前使用此配置的黑名单。" : "尚未同步的设置按区服保存在本浏览器。"}${escapeHtml(tip || "")}</small>
    ${renderMiniPreferences("event_shop")}
  </div>`;
}

function updateEventShop(target) {
  const form = target.closest("[data-shop-client]");
  if (!form || form.dataset.shopClient !== activeClientType() || TOOLS_STATE.miniGame !== "SS@Store@Begin") return;
  const text = form.querySelector('[data-event-shop="text"]');
  const other = form.querySelector('[data-event-shop="other"]').checked;
  const presets = Array.from(form.querySelectorAll('[data-event-shop="preset"]:checked'), el => el.value);
  MINI_PREFS.changes++;
  const draft={presets,text:text.value,other};
  if (MINI_PREFS.shop) MINI_PREFS.shop=draft;
  else TOOLS_STATE.eventShopByClient[form.dataset.shopClient]=draft;
  text.disabled = !other;
  form.querySelector("[data-shop-preview]").textContent = eventShopSummary();
  persistToolsState();
}

function renderStrongholdGuide() {
  const data = activeClientOptions()?.tools?.stronghold;
  if (data?.status !== "ok") {
    const note = data?.status === "invalid" ? "优先级或干员资源格式异常，请核对本地资源。" : "未找到规程购买优先级资源。";
    return `<p class="formNote">${note} 无法预览编队和商店顺序。</p>`;
  }
  const line = (key, label, ordered=false) => {
    const names = data[key];
    const value = Array.isArray(names) && names.length ? names.join(ordered ? " → " : "、") : "未指定";
    return `<div><dt>${label}</dt><dd>${escapeHtml(value)}</dd></div>`;
  };
  return `<section class="strongholdGuide" aria-label="规程优先级">
    <strong>${data.custom ? "已应用自定义资源" : "本地资源"} · 规程优先级</strong>
    <dl>${line("squad","优先编队",true)}${line("shop","商店购买",true)}
      ${line("substitutes","同档替补")}${line("excluded","编队排除")}${line("forms","赛季形态")}</dl>
    <small>编队会跳过替补和排除项。只预览资源规则，实际选择取决于局内可用干员。</small>
  </section>`;
}

function strongholdLimitSummary() {
  try {
    const {mode,target,runs,attempts}=buildStrongholdParams();
    if (mode==="score") return "刷分模式不使用角标目标、胜场和尝试上限。";
    const cap=attempts ? `最多尝试 ${attempts} 局` : "尝试次数不限";
    const early=attempts && attempts<runs ? ` 即使全胜也只能完成 ${attempts} 个胜场。` : "";
    return `每个策略累计通关 ${target} 次，本次目标 ${runs} 胜，${cap}。${early}`;
  } catch (error) { return error.message; }
}

function renderStrongholdOptions() {
  const {mode, target, runs, attempts} = STRONGHOLD_STATE;
  return `<label class="titleSelect"><span>模式</span><select data-stronghold-field="mode">
      ${option("badge", "刷角标（完整通关）", mode)}${option("score", "刷分（放生速通）", mode)}
    </select></label>
    <div class="toolsScroll">
      ${mode === "badge" ? `<div class="secretFront">
        <label class="titleSelect"><span>角标目标</span><select data-stronghold-field="target">
          ${option(3, "金色（每个策略通关 3 次）", target)}${option(6, "彩色（每个策略通关 6 次）", target)}
        </select></label>
        <label class="titleSelect"><span>目标胜场</span><input type="number" min="1" max="2147483647" step="1" required data-stronghold-field="runs" value="${runs}"/></label>
        <label class="titleSelect"><span>尝试上限</span><input type="number" min="0" max="2147483647" step="1" required data-stronghold-field="attempts" value="${attempts}"/>0 不限</label>
      </div>` : ""}
      <p data-stronghold-summary role="status">${escapeHtml(strongholdLimitSummary())}</p>
      ${renderMiniPreferences("stronghold")}
      ${mode === "badge" ? renderStrongholdGuide() : ""}
      <p class="miniTip">请使用卫戍默认主题，在有「极速模拟」的活动主界面开始。已有存档请先手动放弃。\n${mode === "badge"
        ? "胜负均计入尝试次数。达到目标胜场、用完尝试次数或所有策略达标后停止。"
        : "刷分快速跳过回合，不干预对局。"}</p>
    </div>`;
}

function updateStrongholdField(input) {
  MINI_PREFS.changes++;
  const key = input.dataset.strongholdField;
  if (key === "mode") {
    STRONGHOLD_STATE.mode = input.value;
    renderToolsView();
  } else if (["target", "runs", "attempts"].includes(key)) {
    STRONGHOLD_STATE[key] = input.value === "" ? "" : Number(input.value);
    const summary=input.closest?.(".toolsScroll")?.querySelector("[data-stronghold-summary]");
    if (summary) summary.textContent=strongholdLimitSummary();
  }
}

function buildStrongholdParams(settings=STRONGHOLD_STATE) {
  const {mode, target, runs, attempts} = settings;
  if (mode === "score") return {mode};
  if (mode !== "badge" || ![3, 6].includes(target)) throw new Error("请选择有效的卫戍协议模式和角标目标");
  if (!Number.isInteger(runs) || runs < 1 || runs > 2147483647) throw new Error("目标胜场须为 1–2147483647 的整数");
  if (!Number.isInteger(attempts) || attempts < 0 || attempts > 2147483647) throw new Error("尝试上限须为 0–2147483647 的整数（0 不限）");
  return {mode, theme: "Regulation", target, runs, attempts};
}

function renderModernTools() {
  return `<div class="toolsScroll">
    <h3>材料合成</h3><p>先从培养缺料弹窗进入加工站合成页面。会递归合成所需材料，原料不足即停止；会消耗游戏内材料。</p>
    ${modernStartButton("material_synthesis","开始合成")}
    <h3>自动升潜</h3><p>手动进入干员列表后运行。默认不使用普通信物补足中坚信物。日志会逐位报告是否发现可提升的潜能，实际消耗请在游戏中核实。</p>
    <label><input id="potentialNormalToken" type="checkbox"/>允许消耗普通信物</label>
    ${modernStartButton("auto_potential","开始升潜")}
    <h3>诅咒藏品</h3><p>请在傀影肉鸽主菜单可见「探索」时开始。将尝试获取「维多利亚王冠」，未命中时会放弃本次探索并重试。请先核对存档。</p>
    ${modernStartButton("cursed_relic","开始任务")}
    <button type="button" data-modern-tool="stop">停止当前任务</button>
  </div>`;
}

function renderPixelPaint() {
  const count = PIXEL_STATE.groups?.reduce((total,group)=>total+group.points.length,0) || 0;
  const modes = [
    {value:"illustration",label:"插画优先"},
    {value:"none",label:"不抖动"},
    {value:"floyd_steinberg",label:"Floyd–Steinberg（蛇形）"},
    {value:"atkinson",label:"Atkinson"}
  ];
  return `<div class="toolsScroll">
    <p>上传图片后转换为游戏 24×24 / 40 色像素画。先检查预览，再手动进入游戏像素编辑器开始绘制；不会自动打开或保存其他作品。</p>
    <div class="pixelImport" data-pixel-import tabindex="0" role="group" aria-label="导入图片或文字">
      <label>选择图片<input id="pixelSource" type="file" accept="image/png,image/jpeg,image/webp"/></label>
      <p>可拖入图片，或点此区域粘贴图片或文字。文字只取前 4 个字符。</p>
      <div class="buttonRow">
        <input id="pixelText" type="text" maxlength="128" autocomplete="off" placeholder="输入文字" aria-label="像素画文字" value="${escapeHtml(PIXEL_STATE.text)}"/>
        <button type="button" data-pixel-text>生成字图</button>
        <button type="button" data-pixel-clear>清除素材</button>
      </div>
      <div data-pixel-source-status role="status">${PIXEL_STATE.image ? (PIXEL_STATE.text ?
        `已生成字图 <img width="48" height="48" alt="文字原图" src="${escapeHtml(PIXEL_STATE.image)}"/>` : "已载入图片") :
        PIXEL_STATE.text ? "请点击生成字图。" : "尚未载入素材"}</div>
    </div>
    <label><input data-pixel-field="trim_border" type="checkbox" ${checked(PIXEL_STATE.trim_border)}/>裁去透明和近白边缘（24×24 原图保留边缘）</label>
    <label>构图<select data-pixel-field="fit">${selectOptions([{value:"cover",label:"裁剪填满"},{value:"contain",label:"完整保留留白"},{value:"stretch",label:"拉伸"}],PIXEL_STATE.fit,escapeHtml)}</select></label>
    <label>色彩转换<select data-pixel-field="dither">${selectOptions(modes,PIXEL_STATE.dither,escapeHtml)}</select></label>
    ${[["brightness","亮度"],["contrast","对比度"],["saturation","饱和度"]].map(([key,label])=>`<label>${label}<input data-pixel-field="${key}" type="number" min="0" max="3" step="0.1" value="${PIXEL_STATE[key]}"/></label>`).join("")}
    <label><input data-pixel-field="paint_white" type="checkbox" ${checked(PIXEL_STATE.paint_white)}/>绘制白色格（覆盖原底色）</label>
    ${PIXEL_STATE.frameBounds ? renderPixelFrame() : ""}
    <div class="buttonRow">
      <button type="button" data-pixel-reset>恢复图像参数</button>
      <button type="button" data-pixel-convert ${PIXEL_STATE.image ? "" : "disabled"}>转换并预览</button>
    </div>
    ${PIXEL_STATE.preview ? `<div data-pixel-preview><p data-pixel-summary>绘制 ${count} 格 · ${PIXEL_STATE.groups.length} 色 · 跳过白色 ${576-count} 格</p>
      ${count<576 ? "<p>预览中的白色格会保留游戏画布上的原色。</p>" : ""}
      ${count===0 ? "<p>没有可绘制的格子，请更换图片或勾选绘制白色格。</p>" : ""}
      <img class="pixelPreview" src="${escapeHtml(PIXEL_STATE.preview)}" width="288" height="288" alt="24×24 游戏色板预览"/></div>` : ""}
    <label><input data-pixel-field="swipe" type="checkbox" ${checked(PIXEL_STATE.swipe)}/>连续滑动绘制</label>
    <label>每格额外等待（毫秒）<input data-pixel-field="grid_delay" type="number" min="0" max="5000" value="${PIXEL_STATE.grid_delay}"/></label>
    ${modernStartButton("pixel_paint","按预览绘制",count>0)}
    <button type="button" data-modern-tool="stop">停止当前任务</button>
  </div>`;
}

async function readImageFile(file) {
  if (!file || !["image/png","image/jpeg","image/webp"].includes(file.type) || file.size > 8*1024*1024) throw new Error("请选择不超过 8 MiB 的 PNG/JPEG/WebP 图片");
  return new Promise((resolve,reject)=>{
    const reader = new FileReader();
    reader.onload = ()=>resolve(String(reader.result));
    reader.onerror = ()=>reject(new Error("图片读取失败"));
    reader.readAsDataURL(file);
  });
}

function discardPixelResult(container) {
  PIXEL_STATE.generation++;
  PIXEL_STATE.groups = null;
  PIXEL_STATE.preview = "";
  if (container) {
    container.querySelector("[data-pixel-preview]")?.remove();
    container.querySelector('[data-modern-tool="pixel_paint"]').disabled = true;
  }
}

function resetPixelFrame() {
  PIXEL_STATE.view = [0,0,1];
  PIXEL_STATE.frameBounds = null;
}

function invalidatePixelPreview() {
  discardPixelResult();
  renderToolsView();
  return PIXEL_STATE.generation;
}

async function loadPixelSource(file) {
  if (!file) return;
  clearPixelSource();
  const version = PIXEL_STATE.sourceVersion;
  let image;
  try {
    image = await readImageFile(file);
  } catch (error) {
    if (version === PIXEL_STATE.sourceVersion) throw error;
    return;
  }
  if (version !== PIXEL_STATE.sourceVersion) return;
  PIXEL_STATE.image = image;
  renderToolsView();
}

async function convertPixelPaint() {
  const {image,fit,dither,brightness,contrast,saturation,paint_white,trim_border,view} = PIXEL_STATE;
  if (!image) return;
  const generation = invalidatePixelPreview();
  const result = await api("/api/tools/pixel/preview",{method:"POST",body:JSON.stringify({
    image_base64:image,fit,dither,brightness,contrast,saturation,paint_white,trim_border,view
  })});
  if (generation !== PIXEL_STATE.generation) return;
  if (!validPixelPreview(result,paint_white)) throw new Error("像素画预览和绘制数据不一致，请重新转换。");
  const bounds = result.frame_bounds;
  if (bounds!=null && (!Array.isArray(bounds) || bounds.length!==4 ||
      !bounds.every(v=>Number.isSafeInteger(v) && v>=0) || bounds[0]>=bounds[2] || bounds[1]>=bounds[3])) {
    throw new Error("图片边界无效，请重新载入。");
  }
  if (view[2]!==1 && (!bounds || !Array.isArray(result.view) || result.view.length!==3 ||
      !view.every((v,i)=>v===result.view[i]))) throw new Error("当前服务未按所选取景转换，请重置取景。");
  PIXEL_STATE.frameBounds = bounds ?? null;
  PIXEL_STATE.groups = result.groups;
  PIXEL_STATE.preview = result.preview;
  renderToolsView();
}

function validPixelPreview(result,paintWhite) {
  if (!Array.isArray(result?.groups) || result.groups.length>40 ||
      typeof result.preview!=="string" || !/^data:image\/png;base64,[A-Za-z0-9+/]+=*$/.test(result.preview)) return false;
  const colors = new Set(), cells = new Set();
  for (const group of result.groups) {
    if (!Number.isInteger(group?.color) || group.color<0 || group.color>=40 || colors.has(group.color) ||
        (!paintWhite && group.color===3) || !Array.isArray(group.points) || !group.points.length) return false;
    colors.add(group.color);
    for (const point of group.points) {
      if (!Array.isArray(point) || point.length!==2 || !point.every(v=>Number.isInteger(v) && v>=0 && v<24)) return false;
      const index = point[1]*24+point[0];
      if (cells.has(index)) return false;
      cells.add(index);
    }
  }
  return cells.size===result.painted_cells && 576-cells.size===result.skipped_white && (!paintWhite || cells.size===576);
}

async function runModernTool(tool) {
  if (tool === "stop") {
    await api("/api/tools/stop",{method:"POST"});
    return;
  }
  if (tool === "pixel_paint" && (!PIXEL_STATE.preview || !PIXEL_STATE.groups?.length)) throw new Error("请先转换图片并确认有可绘制的格子。");
  const params = tool === "auto_potential" ? {use_normal_token:Boolean($("potentialNormalToken")?.checked)} :
    tool === "pixel_paint" ? {groups:PIXEL_STATE.groups,swipe:PIXEL_STATE.swipe,grid_delay:PIXEL_STATE.grid_delay} : {};
  const prompts={
    pixel_paint:PIXEL_STATE.paint_white ? "确认已进入游戏像素编辑器，并按预览覆盖整张画布？" : "确认已进入游戏像素编辑器，并按预览绘制？白色格将保留原色。",
    material_synthesis:"确认已从培养缺料弹窗进入加工站，并允许递归合成所需材料？这会消耗原料。",
    auto_potential:params.use_normal_token ? "确认自动升潜？中坚信物不足时将消耗普通信物。" : "确认在干员列表自动升潜？不会用普通信物补足中坚信物。",
    cursed_relic:"确认从傀影肉鸽主菜单尝试获取维多利亚王冠？未命中时会放弃当次探索并重试。"
  };
  if (!Object.hasOwn(prompts,tool)) throw new Error("无法识别的小工具。");
  const checkVersion=()=>{
    const warning=modernToolWarning(tool);
    if (warning) throw Error(warning);
  };
  checkVersion();
  if (!window.confirm(prompts[tool])) return;
  const identity=toolsIdentity, generation=PIXEL_STATE.generation;
  const beforeStart=()=>{
    if (!toolsReady() || toolsIdentity!==identity || !state.profile?.name) throw Error("当前配置已变化，请重新载入后核对。");
    if (tool==="pixel_paint" && generation!==PIXEL_STATE.generation) throw Error("像素画预览已变化，请重新核对。");
    checkVersion();
  };
  beforeStart();
  const result = await api("/api/tools/run",{method:"POST",headers:{"X-MAA-Tools-Identity":identity},beforeStart,
    body:JSON.stringify({tool,params,profile_name:state.profile.name})});
  if (!result.ok) throw new Error(result.message || "任务启动失败");
  showNotice("任务已启动，进度见右侧日志。","success");
  scheduleRefreshStatus();
}
