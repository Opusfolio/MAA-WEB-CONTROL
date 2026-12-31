const TOOL_TABS = ["公招识别", "干员识别", "仓库识别", "牛牛抽卡", "牛牛监控", "小游戏", "作战与公招记录", "合成与升潜", "像素画", "公招计算", "交互教程"];

const TOOL_TEXT = {
  recruitTip: "小提示: 和主界面的自动公招是两个独立的功能，请手动打开游戏公招 Tags 界面后使用~",
  showPotential: "显示干员潜能与持有状态",
  showPotentialTip: "请使用 ｢干员识别｣ 获取干员信息。",
  operTip: "特别关注会影响干员识别准确率，如有特别关注干员识别错误请自行判断。",
  depotTip: "该功能尚处于测试阶段，请检查结果是否准确再行使用。若有误，欢迎打包 debug/depot 文件夹后向我们提交 issue ~",
  gachaInfo: "在罗德岛竟然有这么多志同道合的志士。是的，诗歌！战争！自由！能在历史的洪流中汇集众人的力量，为这片大地的改变而奋斗。真是令人振奋！这些悲壮又非凡的故事，是应当被传颂下去的。",
  peepTip: "看看牛牛眼中的世界？",
  miniEmptyTip: "在上方选择小游戏以开始运行。"
};

const GACHA_TIPS = [
  "保佑胜利的英雄，我将领受你们的祝福。",
  "伟大的战士们啊，我会在你们身边，与你们一同奋勇搏杀。",
  "再转身回头的时候，我们将带着胜利归来。",
  "不需畏惧，我们会战胜那些鲁莽的家伙！",
  "欢呼吧！",
  "来吧——",
  "现在可没有后悔的余地了。",
  "无需退路。",
  "英雄们啊，为这最强大的信念，请站在我们这边。",
  "颤抖吧，在真正的勇敢面前。",
  "哭嚎吧，为你们不堪一击的信念。",
  "你将在此跪拜。",
  "是吗，我们做到了吗……我现在，正体会至高的荣誉和幸福。",
  "转身吧，勇士们。我们已经获得了完美的胜利，现在是该回去享受庆祝的盛典了。",
  "听啊，悲鸣停止了。这是幸福的和平到来前的宁静。",
  "纵使人类的战争没尽头……在这一刻，我们守护住了自己生的尊严。离开吧。但要昂首挺胸。",
  "这对角可能会不小心撞倒些家具，我会尽量小心。"
];

const STRONGHOLD_GAME = "StrongholdProtocol@Farm@Begin";
const YELLOW_PERMITS = "YellowTicket@Store@Begin";
const YELLOW_MODULES = "YellowTicketModuleDataBlock@Store@Begin";
const RED_MODULES = "Monthly@RedTicket@Store@Begin";
const LEGACY_STRONGHOLD_GAMES = ["MiniGame@SPA", "MiniGame@SPA@Begin"];
const MINI_GAMES = [
  { label: "争锋频道：绿藤城", value: "MiniGame@ALL@IvyVine", tip: "手动跳过教程对话，然后可以直接退出。\n在活动主界面（右下角有 ｢加入赛事｣ 处）开始任务。\n\n跟着鸭总喝口汤。" },
  { label: "PV-烟花筹委会", value: "MiniGame@PV", tip: "从所选关卡开始并自动通关。若选择第一关，则从活动页最左侧开始；若选择其他关卡，请先进入上一关再返回以校准位置。" },
  { label: "卫戍协议：规程（第 3 期）", value: STRONGHOLD_GAME },
  { label: "OS-喀兰贸易技术研发部", value: "MiniGame@OS", tip: "在活动主界面（右下角有 ｢开始重建｣ 处）开始任务。" },
  { label: "次生预案 RM-TR-1", value: "MiniGame@RM-TR-1", tip: "过完新手教程后进入前哨支点，滑动到界面最左侧。" },
  { label: "次生预案 RM-1", value: "MiniGame@RM-1", tip: "刷 RM-TR-1 大约 3 小时，营建策略中，石材开采线点到底。\n手动进入关卡并退出，让 RM-1 位于屏幕中央后运行。" },
  { label: "AT-相谈室", value: "MiniGame@AT@ConversationRoom", tip: "在活动主界面（右下角有 ｢开始营业｣ 处）开始任务。" },
  { label: "争锋频道：青草城", value: "MiniGame@ALL@GreenGrass", tip: "手动跳过教程对话，然后可以直接退出。\n在活动主界面（右下角有 ｢加入赛事｣ 处）开始任务。\n\n跟着鸭总喝口汤。" },
  { label: "争锋频道：蜜果城", value: "MiniGame@ALL@HoneyFruit", tip: "手动跳过教程对话，然后可以直接退出。\n在活动主界面（右下角有 ｢加入赛事｣ 处）开始任务。\n\n跟着鸭总喝口汤。" },
  { label: "活动商店", value: "SS@Store@Begin", tip: "请在活动商店页面开始。\n不买无限池。" },
  { label: "绿票商店", value: "GreenTicket@Store@Begin", tip: "1层全买。\n2层买寻访凭证和招聘许可。" },
  { label: "黄票商店", value: YELLOW_PERMITS, tip: "选择要兑换的寻访凭证或模组数据块。" },
  { label: "红票商店", value: RED_MODULES, tip: "使用采购凭证尽量兑换模组数据块，每月最多 4 个。请核对账号及余额。本次不写入领取奖励的月度记录。" },
  { label: "生息演算商店", value: "RA@Store@Begin", tip: "请在活动商店页面开始。" },
  { label: "隐秘战线", value: "MiniGame@SecretFront", tip: "在选小队界面开始，如有存档须手动删除。\n第一次打自己看完把教程关了。\n推荐勾选游戏内 ｢继承上一支队伍发回的数据｣" }
];

const PEEP_MAX_FPS = 30;
const TOOLS_STORAGE_KEY = "maa-web.toolsState";
const TOOLS_PERSISTED_FIELDS = [
  "tab",
  "autoTime",
  "showPotential",
  "levels",
  "times",
  "operListTab",
  "operAvatarMode",
  "gachaDisclaimer",
  "fps",
  "miniGame",
  "eventShopByClient",
  "secretEnding",
  "secretEvent"
];

// SecretFrontTaskPlugin v6.23.5 reads materiel, intelligence, medicine in this order.
const SECRET_ROUTES = {
  A: ["物资", "2A", "3A", [510,350,350]],
  B: ["物资", "2A", "3A", [440,440,350]],
  C: ["情报", "2A", "3B", [350,550,350]],
  D: ["医疗", "2B", "3C", [365,475,495]],
  E: ["医疗", "2B", "3C", [370,385,620]]
};
const SECRET_STAGES = {"1A":[20,20,20],"2A":[60,55,45],"2B":[45,55,65],
  "3A":[200,155,155],"3B":[150,220,250],"3C":[155,255,240]};
const SECRET_EVENTS = ["", "支援作战平台", "游侠", "诡影迷踪"];
const SECRET_STATS = ["物资", "情报", "医疗"];

const TOOLS_STATE = {
  tab: 0,
  autoTime: true,
  showPotential: true,
  levels: { 3: true, 4: true, 5: true, 6: true },
  times: { 3: ["09", "00"], 4: ["09", "00"], 5: ["09", "00"] },
  recruitInfo: TOOL_TEXT.recruitTip,
  operInfo: TOOL_TEXT.operTip,
  depotInfo: TOOL_TEXT.depotTip,
  operSyncTime: "",
  depotSyncTime: "",
  operListTab: "have",
  operAvatarMode: false,
  gachaDisclaimer: true,
  gachaInfo: TOOL_TEXT.gachaInfo,
  peeping: false,
  fps: 20,
  miniGame: "SS@Store@Begin",
  eventShopByClient: {},
  secretEnding: "A",
  secretEvent: "",
  secretStats: ["","",""],
  miniRunning: false,
  miniDropdownOpen: false,
  depotItems: [],
  depotGains: null,
  depotDone: false,
  operOwnList: [],
  operNotOwnList: [],
  operBrowse: null,
  operDone: false,
  recruitTags: [],
  recruitCombinations: [],
  recruitSpecialTag: "",
  recruitSyncTime: "",
  ...restoreToolsState()
};

TOOLS_STATE.peeping = false;
TOOLS_STATE.miniRunning = false;
TOOLS_STATE.miniDropdownOpen = false;

let toolsWired = false;
let peepMeasuredFps = null;
let peepWindowStart = null;
let peepFrameCount = 0;
let miniGameStartedAt = 0;
const EXHIBITION_GAME = "MiniGame@InteractiveExhibition@Begin";
let exhibitionHandoff = "";
let peepSocket = null;

function restoreToolsState() {
  const parsed = readToolsStorage();
  if (!parsed) return {};
  const restored = {};
  if (Number.isInteger(parsed.tab) && parsed.tab >= 0 && parsed.tab < TOOL_TABS.length) restored.tab = parsed.tab;
  ["autoTime", "showPotential", "gachaDisclaimer", "operAvatarMode"].forEach((field) => MaaStorage.copyBoolean(parsed, restored, field));
  ["operListTab", "miniGame"].forEach((field) => MaaStorage.copyString(parsed, restored, field));
  if (Object.hasOwn(parsed, "secretEnding")) restored.secretEnding =
    typeof parsed.secretEnding === "string" && Object.hasOwn(SECRET_ROUTES, parsed.secretEnding) ? parsed.secretEnding : "";
  if (Object.hasOwn(parsed, "secretEvent")) restored.secretEvent =
    SECRET_EVENTS.includes(parsed.secretEvent) ? parsed.secretEvent : "invalid";
  if (LEGACY_STRONGHOLD_GAMES.includes(restored.miniGame)) restored.miniGame = STRONGHOLD_GAME;
  if (MaaStorage.isObject(parsed.eventShopByClient)) {
    restored.eventShopByClient = {};
    for (const client of ["Official","Bilibili","YoStarEN","YoStarJP","YoStarKR","txwy"]) {
      const saved = parsed.eventShopByClient[client];
      if (MaaStorage.isObject(saved) && Array.isArray(saved.presets) &&
          saved.presets.every(value => typeof value === "string") && typeof saved.text === "string" &&
          typeof saved.other === "boolean") {
        restored.eventShopByClient[client] = {presets:saved.presets, text:saved.text, other:saved.other};
      }
    }
  }
  if (Number.isFinite(Number(parsed.fps))) restored.fps = clampInt(parsed.fps, 1, PEEP_MAX_FPS);
  if (MaaStorage.isObject(parsed.levels)) {
    restored.levels = { 3: true, 4: true, 5: true, 6: true };
    [3, 4, 5, 6].forEach((level) => {
      if (typeof parsed.levels[level] === "boolean") restored.levels[level] = parsed.levels[level];
    });
  }
  if (MaaStorage.isObject(parsed.times)) {
    restored.times = { 3: ["09", "00"], 4: ["09", "00"], 5: ["09", "00"] };
    [3, 4, 5].forEach((level) => {
      if (Array.isArray(parsed.times[level]) && parsed.times[level].length >= 2) {
        restored.times[level] = normalizeRecruitTime(...parsed.times[level].slice(0, 2));
      }
    });
  }
  return restored;
}

function readToolsStorage() {
  return MaaStorage.readObject(TOOLS_STORAGE_KEY, null);
}

function persistToolsState() {
  MaaStorage.writeObject(TOOLS_STORAGE_KEY, MaaStorage.pick(TOOLS_STATE, TOOLS_PERSISTED_FIELDS));
}

function renderToolsView() {
  const root = $("toolsViewRoot");
  if (!root) return;
  const previous = TOOLS_STATE.tab===8 ? root.querySelector("[data-pixel-import]")?.closest(".toolsScroll") : null;
  const frameOpen = previous?.querySelector("[data-pixel-frame]")?.open || false;
  const scrollTop = previous?.scrollTop || 0;
  const unavailable = toolsUnavailable();
  root.innerHTML = `
    <section class="toolsPanel">
      ${unavailable ? `<p class="featureUnavailable">${escapeHtml(unavailable)}</p>` : ""}
      <div class="toolsTabs">${TOOL_TABS.map(toolTabButton).join("")}</div>
      <div class="toolsContent">${renderToolTab()}</div>
    </section>
  `;
  if (typeof loadOperAvatars === "function") loadOperAvatars(TOOLS_STATE.operAvatarMode ? root.querySelector(".operList") : null);
  if (TOOLS_STATE.tab===8) {
    const panel=root.querySelector("[data-pixel-frame]");
    if (panel) wirePixelFrame(panel,frameOpen);
    const scroll=root.querySelector(".toolsScroll");
    if (scroll) scroll.scrollTop=scrollTop;
  }
}

function wireToolsView() {
  const root = $("toolsViewRoot");
  if (!root || toolsWired) return;
  $("toolsClearLogsButton")?.addEventListener("click", () => clearLogs().catch(showError));
  root.addEventListener("click", onToolsClick);
  root.addEventListener("change", onToolsChange);
  root.addEventListener("input", onToolsInput);
  wirePixelSource(root);
  wireRecruitCalc(root);
  toolsWired = true;
}

function toolTabButton(label, index) {
  const active = TOOLS_STATE.tab === index ? " active" : "";
  return `<button class="toolsTab${active}" type="button" data-tools-tab="${index}">${escapeHtml(label)}</button>`;
}

function renderToolTab() {
  if ([0, 1, 2, 6].includes(TOOLS_STATE.tab) && toolsScope && toolsScope !== currentToolsScope()) {
    return emptyResult("配置来源已变化。请确认已经保存并重新载入配置。");
  }
  if (TOOLS_STATE.tab === 6) return renderExecutionRecords();
  if (TOOLS_STATE.tab === 7) return renderModernTools();
  if (TOOLS_STATE.tab === 8) return renderPixelPaint();
  if (TOOLS_STATE.tab === 9) return renderRecruitCalc();
  if (TOOLS_STATE.tab === 10) return MaaTutorial.render();
  if (TOOLS_STATE.tab === 0) return renderRecruitTool();
  if (TOOLS_STATE.tab === 1) return renderOperBoxTool();
  if (TOOLS_STATE.tab === 2) return renderDepotTool();
  if (TOOLS_STATE.tab === 3) return renderGachaTool();
  if (TOOLS_STATE.tab === 4) return renderPeepTool();
  return renderMiniGameTool();
}

function renderRecruitTool() {
  const hasTags = TOOLS_STATE.recruitTags.length > 0;
  const tagsSection = hasTags ? `
    <div class="recruitTagResult">
      <div class="recruitTagRow">${TOOLS_STATE.recruitTags.map((t) => `<span class="recruitTag">${escapeHtml(t)}</span>`).join("")}</div>
      ${TOOLS_STATE.recruitSpecialTag ? `<div class="recruitSpecialTag">⭐ 高稀有度 Tag: ${escapeHtml(TOOLS_STATE.recruitSpecialTag)}</div>` : ""}
      ${TOOLS_STATE.recruitSyncTime ? `<p class="syncLine">识别时间: ${escapeHtml(TOOLS_STATE.recruitSyncTime)}</p>` : ""}
    </div>` : "";
  return `
    <div class="toolsGrid recruitTool">
      <div class="toolsScroll">
        <p class="toolsInfo recruitInfo">${escapeHtml(TOOLS_STATE.recruitInfo)}</p>
        <div class="comboHead">
          <button type="button" data-tools-tab="9">离线公招计算</button>
          <button type="button" data-tools-tab="6">自动公招回执</button>
          ${hasTags ? recruitReplayButton(TOOLS_STATE.recruitTags) : ""}
        </div>
        <p class="toolsInfo">开始识别会操作游戏，可按勾选项点标签、设时限，不自动确认招募。只看组合请选择离线计算。</p>
        ${tagsSection}
        ${renderRecruitCombinations()}
        ${!hasTags && !TOOLS_STATE.recruitCombinations.length ? emptyResult("还没有识别结果，打开游戏公招界面后点「开始识别」。") : ""}
      </div>
      <div class="recruitBottom">
        <div class="recruitLeft">
          ${toolCheck("autoTime", "自动设置时间", TOOLS_STATE.autoTime)}
          <label class="toolCheck wrapCheck">
            <input type="checkbox" data-tools-field="showPotential" ${checked(TOOLS_STATE.showPotential)} />
            <span>${escapeHtml(TOOL_TEXT.showPotential)}</span>${tipIcon(TOOL_TEXT.showPotentialTip)}
          </label>
        </div>
        <div class="recruitLevels">${[3, 4, 5, 6].map(renderRecruitLevel).join("")}</div>
        <button class="toolBigButton" type="button" data-tools-action="startRecruit"${unavailableAttr("tools")}>开始识别</button>
      </div>
    </div>
  `;
}

// MaaCore RecruitResult 回调里的组合结果才是公招识别真正要看的东西。
function renderRecruitCombinations() {
  const combos = TOOLS_STATE.recruitCombinations;
  if (!combos.length) return "";
  return `<p class="toolsInfo">核心按 9 小时估算星级，原始候选含其他时长的 1、2 星。标签可能脱落，不保证获得。</p>
    <div data-rec-results>${recruitResults(combos, recruitProfileClient())}</div>`;
}

function renderRecruitLevel(level) {
  const disabledTime = level === 6 ? " disabled" : "";
  const time = level === 6 ? ["09", "00"] : TOOLS_STATE.times[level];
  return `
    <div class="recruitLevel">
      ${toolCheck(`level${level}`, `自动选择 ${level} 星 Tags`, TOOLS_STATE.levels[level])}
      ${TOOLS_STATE.autoTime ? `<div class="timePair">
        <input type="number" min="1" max="9" value="${time[0]}" data-tools-time="${level}-h"${disabledTime} />
        <span>:</span>
        <input type="number" min="0" max="50" step="10" value="${time[1]}" data-tools-time="${level}-m"${disabledTime} />
      </div>` : ""}
    </div>
  `;
}

function renderOperBoxTool() {
  return `
    <div class="toolsGrid resultTool">
      <div>${syncLine("上次同步时间", TOOLS_STATE.operSyncTime)}
        <p class="toolsInfo centered">${escapeHtml(TOOLS_STATE.operInfo)}</p></div>
      ${snapshotExportBar("oper")}
      ${renderOperTabs()}
      <div class="toolButtonRow">
        <button class="toolBigButton" type="button" data-tools-action="copyOper"${unavailableAttr("tools")}>复制筛选名单</button>
        <button class="toolBigButton" type="button" data-tools-action="startOper"${unavailableAttr("tools")}>开始识别</button>
      </div>
    </div>
  `;
}

function renderDepotTool() {
  const items = TOOLS_STATE.depotItems;
  const depotGrid = items.length
    ? renderDepotBrowse()
    : `<div class="cardGrid depotGrid emptyResultPanel" aria-label="仓库识别结果">${emptyResult("还没有识别结果，点右下角「开始识别」。")}</div>`;
  return `
    <div class="toolsGrid resultTool">
      <div>${syncLine("上次同步时间", TOOLS_STATE.depotSyncTime)}
        <p class="toolsInfo centered">${escapeHtml(TOOLS_STATE.depotInfo)}</p></div>
      ${snapshotExportBar("depot")}
      <div class="toolsScroll">
        <button type="button" data-material-open aria-haspopup="dialog" aria-controls="materialDialog">材料规划</button>
        <button type="button" data-depot-refresh>刷新仓库记录</button>
        ${renderDepotDiff(TOOLS_STATE.depotSnapshot)}${depotGrid}</div>
      <div class="toolButtonRow wide">
        <button class="toolBigButton" type="button" data-tools-action="exportArkplanner"${unavailableAttr("tools")}>导出至企鹅物流刷图规划</button>
        <button class="toolBigButton" type="button" data-tools-action="exportLolicon"${unavailableAttr("tools")}>导出至明日方舟工具箱</button>
        <button class="toolBigButton" type="button" data-tools-action="startDepot"${unavailableAttr("tools")}>开始识别</button>
      </div>
    </div>
  `;
}

function renderDepotItem(item) {
  const name = escapeHtml(item.itemName || item.itemId || "未知");
  const id = item.itemId===item.itemName ? "" : `<small>${escapeHtml(item.itemId)}</small>`;
  return `<div class="depotItem"><span class="depotItemName" title="${name}">${name}</span>${id}
    <span class="depotItemCount">${escapeHtml(item.count)}</span>
    ${item.gain ? `<small>扫描 ${item.count-item.gain} · 已确认掉落 +${item.gain}</small>` : ""}</div>`;
}

function renderGachaTool() {
  if (TOOLS_STATE.gachaDisclaimer) {
    return `
      <div class="gachaDisclaimer">
        <div class="disclaimerLine"><span>请注意，这是</span><strong class="rainbowText">真正的抽卡</strong></div>
        <button class="gachaAgreeButton" type="button" data-tools-action="agreeGacha">知道了</button>
        <p class="disclaimerHint">点击「知道了」后本浏览器不再提示。</p>
      </div>
    `;
  }
  return `
    <div class="gachaTool">
      <p class="toolsInfo centered">${escapeHtml(TOOLS_STATE.gachaInfo)}</p>
      <div class="peepScreen">${fpsBadge()}</div>
      <div class="toolButtonRow">
        <button class="toolBigButton" type="button" data-tools-action="gachaOnce"${unavailableAttr("tools")}>寻访一次</button>
        <button class="toolBigButton" type="button" data-tools-action="gachaTen"${unavailableAttr("tools")}>寻访十次</button>
        <button class="toolBigButton" type="button" data-tools-action="togglePeep"${unavailableAttr("tools")}>${TOOLS_STATE.peeping ? "Stop!" : "Peep!"}</button>
      </div>
    </div>
  `;
}

function renderPeepTool() {
  return `
    <div class="peepTool">
      <div class="peepStage">${TOOLS_STATE.peeping ? `<div class="peepScreen active"><div class="deviceFrame">${fpsBadge()}</div></div>` : `<p>${escapeHtml(TOOL_TEXT.peepTip)}</p>`}</div>
      <div class="peepControls">
        <button class="toolBigButton" type="button" data-tools-action="togglePeep"${unavailableAttr("tools")}>${TOOLS_STATE.peeping ? "Stop!" : "Peep!"}</button>
        <label class="fpsControl"><span>目标帧率</span><input type="number" min="1" max="${PEEP_MAX_FPS}" value="${TOOLS_STATE.fps}" data-tools-field="fps" /></label>
      </div>
    </div>
  `;
}

function renderMiniGameTool() {
  const selected = availableMiniGames().find((item) => item.value === TOOLS_STATE.miniGame);
  const snapshot = selected?.calendar ? JSON.stringify([activeClientType(),selected.calendar]) : "";
  const destination=selected?.destination || "";
  const handoff = selected?.value === EXHIBITION_GAME && selected.enabled === true &&
    exhibitionHandoff && exhibitionHandoff === toolsIdentity && toolsReady();
  const secret = TOOLS_STATE.miniGame === "MiniGame@SecretFront";
  const yellow = selected?.value === YELLOW_PERMITS && selected.enabled !== false;
  const red = selected?.value === RED_MODULES;
  const blocked = !selected || selected.enabled === false || yellow || (secret && !validSecretFront()) ||
    (red && (!canExchangeRedModules() || !toolsReady() || toolsReloadAfterSave));
  const link=destination && !TOOLS_STATE.miniRunning;
  const label=destination==="reclamation" ? "打开任务" : destination==="pixel_paint" ? "打开像素画" : "打开工具";
  return `
    <div class="miniGameTool${TOOLS_STATE.miniGame === "SS@Store@Begin" || destination || secret || yellow ? " eventShopTool" : ""}" data-destination="${escapeHtml(destination)}">
      <div class="miniCombo">
        <span class="miniComboTitle">小游戏名称</span>
        <button class="miniComboButton${TOOLS_STATE.miniDropdownOpen ? " open" : ""}" type="button" data-tools-action="toggleMiniDropdown" aria-expanded="${TOOLS_STATE.miniDropdownOpen}" data-mini-snapshot="${escapeHtml(snapshot)}">
          <span>${escapeHtml(selected?.label || "请选择小游戏")}</span><span class="miniComboArrow">${TOOLS_STATE.miniDropdownOpen ? "⌃" : "⌄"}</span>
        </button>
        ${TOOLS_STATE.miniDropdownOpen ? renderMiniDropdown() : ""}
      </div>
      ${handoff ? '<p class="miniTip" role="alert"><strong>发现暂未收录的奇象</strong><br>请返回游戏手动完成战斗。</p>' :
        red ? renderRedTicketTip(selected) : yellow ? renderYellowTicketOptions() : secret ? renderSecretFrontOptions(miniGameTip(selected)) : destination ? miniLinkPanel(selected) : TOOLS_STATE.miniGame === "SS@Store@Begin" ? renderEventShopOptions(selected?.tip) :
        TOOLS_STATE.miniGame === STRONGHOLD_GAME ? renderStrongholdOptions() : `<p class="miniTip">${escapeHtml(miniGameTip(selected))}</p>`}
      ${link ? `<button class="miniStart" type="button" data-mini-open="editor" ${selected.enabled===false ? "disabled" : ""}>${label}</button>` :
      `<button class="miniStart" type="button" data-tools-action="startMini"${!TOOLS_STATE.miniRunning && blocked ? " disabled" : unavailableAttr("tools")}>${TOOLS_STATE.miniRunning ? "Stop!" : "Link Start!"}</button>`}
    </div>
  `;
}

function renderMiniDropdown() {
  const groups = new Map();
  for (const item of availableMiniGames()) {
    const category = item.category || "限时活动";
    if (!groups.has(category)) groups.set(category, []);
    groups.get(category).push(item);
  }
  return `<div class="miniComboMenu">${Array.from(groups, ([category,items]) => `
    <div class="miniCategory">${escapeHtml(category)}</div>${items.map(item =>
      `<button class="miniComboOption${item.value === TOOLS_STATE.miniGame ? " selected" : ""}" type="button" data-mini-value="${escapeHtml(item.value)}" ${item.enabled === false ? "disabled" : ""}>
        ${escapeHtml(item.label)}${item.enabled === false ? ` · ${escapeHtml(item.tip || "不可用")}` : ""}
      </button>`).join("")}`).join("")}</div>`;
}

function validSecretFront() {
  return typeof TOOLS_STATE.secretEnding === "string" && Object.hasOwn(SECRET_ROUTES, TOOLS_STATE.secretEnding)
    && SECRET_EVENTS.includes(TOOLS_STATE.secretEvent);
}

function secretFrontProgress() {
  if (!validSecretFront()) return "旧的结局或事件已失效，请重新选择。";
  const {secretEnding:ending, secretStats:stats} = TOOLS_STATE;
  const [,second,third,final] = SECRET_ROUTES[ending];
  if (stats.every(value => !value)) return "可选填当前三项数值，查看下一阶段还差多少。仅在本页计算。";
  if (!stats.every(value => /^\d{1,5}$/.test(value))) return "请填全三项数值，每项为 0 到 99999 的整数。";
  for (const stage of ["1A",second,third,"4"+ending]) {
    const target = SECRET_STAGES[stage] || final;
    const gaps = target.map((value,i) => value > Number(stats[i]) ? SECRET_STATS[i]+" "+(value-Number(stats[i])) : "");
    if (gaps.some(Boolean)) return `阶段 ${stage} 还差 ${gaps.filter(Boolean).join("、")}`;
  }
  return `已达到结局 ${ending} 的数值目标，实际结局以游戏为准。`;
}

function renderSecretFrontOptions(tip) {
  const {secretEnding:ending, secretEvent:event} = TOOLS_STATE;
  const [team,second,third,final] = validSecretFront() ? SECRET_ROUTES[ending] : [];
  return `
    <div class="toolsScroll secretFront">
      <label class="titleSelect"><span>结局</span><select data-tools-field="secretEnding">
        ${Object.hasOwn(SECRET_ROUTES,ending) ? "" : "<option selected disabled>请重新选择</option>"}
        ${Object.keys(SECRET_ROUTES).map(item => option(item,item,ending)).join("")}</select></label>
      <label class="titleSelect"><span>优先系列事件</span><select data-tools-field="secretEvent">
        ${SECRET_EVENTS.includes(event) ? "" : "<option selected disabled>请重新选择</option>"}
        ${SECRET_EVENTS.map(value => option(value,value || "不选择",event)).join("")}</select></label>
      ${team ? `<div class="secretRoute"><strong>${team}分队 · 1A → ${second} → ${third} → 4${ending}</strong>
        <div>${event ? `优先识别「${event}」，未命中时继续识别其他系列事件。` : "由核心识别系列事件。"}</div>
        <div class="secretStats">${SECRET_STATS.map((name,i) => `<label>${name}目标 ${final[i]}
          <input type="text" inputmode="numeric" aria-label="当前${name}" placeholder="当前${name}" data-secret-stat="${i}" value="${escapeHtml(TOOLS_STATE.secretStats[i])}"></label>`).join("")}</div>
        </div>` : ""}
      <div data-secret-progress role="status">${secretFrontProgress()}</div>
      <p class="miniTip">${escapeHtml(tip || "")}</p>
    </div>
  `;
}

function onToolsClick(event) {
  if (event.target.closest("[data-tutorial]")) return MaaTutorial.click(event);
  const yituliu = event.target.closest("[data-yituliu-open]");
  if (yituliu) return openYituliu(yituliu);
  const miniLink=event.target.closest("[data-mini-open]");
  if (miniLink) {
    try { openMiniDestination(miniLink); } catch (error) { showError(error); }
    return;
  }
  const preference=event.target.closest("[data-mini-pref-action]");
  if (preference) {
    const kind=preference.closest("[data-mini-pref]").dataset.miniPref;
    syncMiniPreference(kind,preference.dataset.miniPrefAction).catch(showError);
    return;
  }
  const fileView = event.target.closest("[data-oper-local]");
  const clearDepot = event.target.closest("[data-depot-clear]");
  if (event.target.closest("[data-depot-refresh]") && TOOLS_STATE.tab===2 && toolsReady()) return loadToolsStateFromServer();
  if (clearDepot) return updateDepotBrowse(clearDepot);
  if (fileView) return openOperFile(fileView);
  const download = event.target.closest("[data-snapshot-export]");
  if (download) return exportToolSnapshot(download);
  const page = event.target.closest("[data-oper-page]");
  if (page) return updateOperPage(page);
  if (typeof handleRecordControl === "function" && handleRecordControl(event, "click")) return;
  const review = event.target.closest("[data-rec-pick], [data-rec-clear], [data-rec-replay]");
  if (review) return editRecruitReview(review);
  const modern = event.target.closest("[data-modern-tool]");
  if (modern) {
    runModernTool(modern.dataset.modernTool).catch(showError);
    return;
  }
  if (event.target.closest("[data-pixel-text]")) return loadPixelText($("pixelText")?.value);
  if (event.target.closest("[data-pixel-clear]")) return clearPixelSource();
  if (event.target.closest("[data-pixel-reset]")) {
    Object.assign(PIXEL_STATE,PIXEL_DEFAULTS);
    resetPixelFrame();
    invalidatePixelPreview();
    return;
  }
  if (event.target.closest("[data-pixel-convert]")) {
    convertPixelPaint().catch(showError);
    return;
  }
  if (event.target.closest("[data-record-refresh]")) {
    loadExecutionRecords().catch(showError);
    return;
  }
  const tab = event.target.closest("[data-tools-tab]");
  if (tab) {
    setToolsTab(Number(tab.dataset.toolsTab));
    return;
  }
  const miniValue = event.target.closest("[data-mini-value]")?.dataset.miniValue;
  if (miniValue) {
    if (miniValue !== TOOLS_STATE.miniGame) exhibitionHandoff = "";
    TOOLS_STATE.miniGame = miniValue;
    TOOLS_STATE.miniDropdownOpen = false;
    persistToolsState();
    renderToolsView();
    return;
  }
  const operTab = event.target.closest("[data-tools-oper-tab]");
  if (operTab) {
    if (!["have","notHave"].includes(operTab.dataset.toolsOperTab)) return;
    operBrowse().page = 0;
    TOOLS_STATE.operListTab = operTab.dataset.toolsOperTab;
    persistToolsState();
  }
  const action = event.target.closest("[data-tools-action]")?.dataset.toolsAction;
  if (action) runToolsAction(action, { render: false });
  if (operTab || action) renderToolsView();
}

function onToolsChange(event) {
  if (event.target.closest?.("[data-tutorial]")) return MaaTutorial.edit(event);
  if (["depotKind","depotOrder","depotGains"].some(k=>event.target.dataset[k]!==undefined)) return updateDepotBrowse(event.target);
  if (event.target.dataset.eventShop !== undefined) return updateEventShop(event.target);
  if (event.target.dataset.yellowTicket !== undefined) return updateYellowTicket(event.target);
  if (["operRarity","operRole","operProgress","operSort"].some(k=>event.target.dataset[k]!==undefined)) return updateOperPage(event.target);
  if (typeof handleRecordControl === "function" && handleRecordControl(event, "change")) return;
  if (event.target.dataset.recView !== undefined) return changeRecruitFilter(event.target);
  if (event.target.dataset.recTraining !== undefined) return changeRecruitTraining(event.target);
  if (event.target.dataset.toolsTime) {
    updateRecruitTime(event.target.dataset.toolsTime, event.target.value);
    persistToolsState();
    const level = event.target.dataset.toolsTime.split("-")[0];
    for (const [index, part] of ["h", "m"].entries()) {
      document.querySelector(`[data-tools-time="${level}-${part}"]`).value = TOOLS_STATE.times[level][index];
    }
    return;
  }
  if (event.target.dataset.strongholdField) {
    updateStrongholdField(event.target);
    return;
  }
  if (event.target.id === "pixelSource") {
    loadPixelSource(event.target.files?.[0]).catch(showError);
    return;
  }
  if (event.target.dataset.pixelField) {
    const key = event.target.dataset.pixelField;
    if (!Object.hasOwn(PIXEL_DEFAULTS,key) && !["swipe","grid_delay"].includes(key)) return;
    PIXEL_STATE[key] = event.target.type === "checkbox" ? event.target.checked : event.target.type === "number" ? Number(event.target.value) : event.target.value;
    if (key==="trim_border") resetPixelFrame();
    if (Object.hasOwn(PIXEL_DEFAULTS,key)) invalidatePixelPreview();
    return;
  }
  if (event.target.id === "paramInfrastFileSelect") return;
  const field = event.target.dataset.toolsField;
  if (!field) return;
  updateToolsField(field, event.target);
  persistToolsState();
  if (field === "fps") {
    event.target.value = String(TOOLS_STATE.fps);
    if (TOOLS_STATE.peeping) sendPeepRequest();
    return;
  }
  renderToolsView();
}

function onToolsInput(event) {
  if (event.target.closest?.("[data-tutorial]")) return MaaTutorial.edit(event);
  if (event.target.dataset.depotQuery!==undefined) return updateDepotBrowse(event.target);
  if (event.target.dataset.secretStat !== undefined) {
    const index = Number(event.target.dataset.secretStat);
    if (!Number.isInteger(index) || !SECRET_STATS[index]) return;
    TOOLS_STATE.secretStats[index] = event.target.value;
    const progress = event.target.closest(".secretFront")?.querySelector("[data-secret-progress]");
    if (progress) progress.textContent = secretFrontProgress();
    return;
  }
  if (event.target.dataset.strongholdField && event.target.type==="number") return updateStrongholdField(event.target);
  if (event.target.id === "pixelText") return editPixelText(event.target);
  if (event.target.dataset.eventShop === "text") return updateEventShop(event.target);
  if (event.target.dataset.operFind !== undefined) return updateOperPage(event.target);
  const time = event.target.dataset.toolsTime;
  if (time) {
    updateRecruitTime(time, event.target.value);
    persistToolsState();
  }
}

function updateToolsField(field, target) {
  if (field === "autoTime") TOOLS_STATE.autoTime = target.checked;
  if (field === "showPotential") {
    TOOLS_STATE.showPotential = target.checked;
    if (!target.checked && typeof RECRUIT_REVIEW !== "undefined") RECRUIT_REVIEW.training = "";
  }
  if (field.startsWith("level")) TOOLS_STATE.levels[field.replace("level", "")] = target.checked;
  if (field === "miniGame") TOOLS_STATE.miniGame = target.value;
  if (field === "secretEnding") TOOLS_STATE.secretEnding = target.value;
  if (field === "secretEvent") TOOLS_STATE.secretEvent = target.value;
  if (field === "fps") TOOLS_STATE.fps = clampInt(target.value, 1, PEEP_MAX_FPS);
}

function setToolsTab(tab) {
  if (!Number.isInteger(tab) || tab < 0 || tab >= TOOL_TABS.length) return;
  if (tab !== TOOLS_STATE.tab) stopPeepStream();
  if (tab !== 6 && typeof resetRecognitionReview === "function") resetRecognitionReview();
  TOOLS_STATE.tab = tab;
  TOOLS_STATE.miniDropdownOpen = false;
  persistToolsState();
  renderToolsView();
  if (tab === 6) loadExecutionRecords().catch(showError);
}

function runToolsAction(action, payload = {}) {
  const options = payload && typeof payload === "object" ? payload : {};
  runToolAction(action);
  if (options.render !== false) renderToolsView();
  return action;
}

function runToolAction(action) {
  if (toolActionRequiresBackend(action) && toolsUnavailable()) return;
  if (["startRecruit", "startOper", "startDepot"].includes(action) && !toolsReady()) {
    showNotice("识别配置尚未就绪，请先保存并核对配置。", "warning");
    return;
  }
  if (action === "startRecruit") {
    TOOLS_STATE.recruitInfo = "正在识别……";
    TOOLS_STATE.recruitTags = [];
    TOOLS_STATE.recruitCombinations = [];
    TOOLS_STATE.recruitSpecialTag = "";
    TOOLS_STATE.recruitSyncTime = "";
  }
  if (action === "startOper") TOOLS_STATE.operInfo = "正在识别……";
  if (action === "startDepot") TOOLS_STATE.depotInfo = "正在识别……";
  if (action === "copyOper") {
    if (!toolsReady()) return showNotice("请先载入当前配置的干员快照。", "warning");
    const catalogue = operCatalogue();
    const list = visibleOperators(catalogue);
    if (!list.length) return showNotice("没有可复制的匹配项。", "warning");
    const text = list.map(op=>operLabel(op,catalogue)).filter(Boolean).join(chr10());
    exportToolText(text, "干员列表", "operbox.txt", (message) => { TOOLS_STATE.operInfo = message; });
  }
  if (action === "exportArkplanner") {
    exportToolText(buildDepotExportText("arkplanner"), "企鹅物流格式", "depot-penguin.json", (message) => { TOOLS_STATE.depotInfo = message; });
  }
  if (action === "exportLolicon") {
    exportToolText(buildDepotExportText("lolicon"), "明日方舟工具箱格式", "depot-toolbox.json", (message) => { TOOLS_STATE.depotInfo = message; });
  }
  if (action === "agreeGacha") TOOLS_STATE.gachaDisclaimer = false;
  if (action === "gachaOnce" || action === "gachaTen") TOOLS_STATE.gachaInfo = GACHA_TIPS[Math.floor(Math.random() * GACHA_TIPS.length)];
  if (action === "togglePeep") { TOOLS_STATE.peeping = !TOOLS_STATE.peeping; managePeepConnection(); }
  if (action === "startMini") {
    TOOLS_STATE.miniRunning = !TOOLS_STATE.miniRunning;
    if (TOOLS_STATE.miniRunning) {
      miniGameStartedAt = Date.now();
      exhibitionHandoff = "";
    }
    manageMiniGameTask();
  }
  if (action === "toggleMiniDropdown") TOOLS_STATE.miniDropdownOpen = !TOOLS_STATE.miniDropdownOpen;
  if (action === "agreeGacha") persistToolsState();
  fireToolBackend(action);
}

function toolActionRequiresBackend(action) {
  return [
    "startRecruit",
    "copyOper",
    "startOper",
    "exportArkplanner",
    "exportLolicon",
    "startDepot",
    "gachaOnce",
    "gachaTen",
    "togglePeep",
    "startMini"
  ].includes(action);
}

function unavailableAttr(id) {
  const reason = toolsUnavailable(id);
  return reason ? ` disabled title="${escapeHtml(reason)}"` : "";
}

function toolsUnavailable(id = "tools") {
  const feature = typeof state !== "undefined" ? state.capabilities?.features?.[id] : null;
  if (!feature || feature.available !== false) return "";
  return feature.reason || "后端能力尚未接入。";
}

function normalizeRecruitTime(hours, minutes) {
  const h = clampInt(hours, 1, 9);
  const m = h === 9 ? 0 : Math.floor(clampInt(minutes, 0, 50) / 10) * 10;
  return [h, m].map(n => String(n).padStart(2, "0"));
}

function updateRecruitTime(token, value) {
  const [level, part] = token.split("-");
  const [h, m] = TOOLS_STATE.times[level];
  TOOLS_STATE.times[level] = normalizeRecruitTime(part === "h" ? value : h, part === "m" ? value : m);
}

function toolCheck(field, label, value) {
  return `<label class="toolCheck"><input type="checkbox" data-tools-field="${field}" ${checked(value)} /><span>${escapeHtml(label)}</span></label>`;
}

function checked(value) {
  return value ? "checked" : "";
}

function option(value, label, selected) {
  return `<option value="${escapeHtml(value)}"${String(value) === String(selected) ? " selected" : ""}>${escapeHtml(label)}</option>`;
}

function tipIcon(text) {
  return `<span class="copilotTipIcon" data-tip="${escapeHtml(text)}" tabindex="0">?</span>`;
}

function emptyResult(text) {
  return `<div class="toolEmpty">${escapeHtml(text)}</div>`;
}

function syncLine(label, text) {
  if (!text) return "";
  return `<p class="syncLine">${escapeHtml(label)}: ${escapeHtml(text)}</p>`;
}

function fpsBadge() {
  return `<span class="fpsBadge">目标 ${Number(TOOLS_STATE.fps)} FPS</span>`;
}

function chr10() {
  return String.fromCharCode(10);
}

// 复制失败时降级为下载文件：局域网 http 访问下 navigator.clipboard 不可用。
function exportToolText(text, label, filename, setMessage) {
  if (!text) {
    setMessage('暂无数据，请先识别');
    showNotice('暂无数据，请先识别', 'warning');
    return;
  }
  copyTextToClipboard(text).then((ok) => {
    if (ok) {
      setMessage('已复制（' + label + '）');
      showNotice('已复制到剪贴板（' + label + '）', 'success');
    } else {
      downloadTextFile(text, filename);
      setMessage('浏览器禁止访问剪贴板，已改为下载文件');
      showNotice('当前非安全上下文，无法写剪贴板，已改为下载 ' + filename, 'warning');
    }
    renderToolsView();
  });
}

function clampInt(value, min, max) {
  const parsed = Number.parseInt(value, 10);
  if (Number.isNaN(parsed)) return min;
  return Math.min(max, Math.max(min, parsed));
}

const TOOL_ACTION_LABELS = {
  startRecruit: "公招识别",
  startOper: "干员识别",
  startDepot: "仓库识别",
  gachaOnce: "寻访一次",
  gachaTen: "寻访十次"
};

const TOOL_BACKEND_MAP = {
  startRecruit: "recruit_calc",
  startOper: "operbox",
  startDepot: "depot",
  gachaOnce: "gacha_once",
  gachaTen: "gacha_ten",
};

function buildRecruitCalcParams() {
  const select = [3, 4, 5, 6].filter((l) => TOOLS_STATE.levels[l]);
  const recruitmentTime = {};
  [3, 4, 5].forEach((l) => {
    const [h, m] = TOOLS_STATE.times[l] || ["09", "00"];
    recruitmentTime[String(l)] = parseInt(h, 10) * 60 + parseInt(m, 10);
  });
  recruitmentTime["6"] = 540;
  return { select, confirm: [-1], times: 0, set_time: TOOLS_STATE.autoTime, recruitment_time: recruitmentTime };
}

function fireToolBackend(action) {
  const toolName = TOOL_BACKEND_MAP[action];
  if (!toolName || typeof api !== "function") return;
  const scope = currentToolsScope();
  const request = ++toolsActionId;
  const scoped = ["startRecruit", "startOper", "startDepot"].includes(action);
  const params = action === "startRecruit" ? buildRecruitCalcParams() : {};
  api("/api/tools/run", {
    method: "POST",
    headers: scoped ? {"X-MAA-Tools-Identity": toolsIdentity} : {},
    body: JSON.stringify({ tool: toolName, params, profile_name: state.profile?.name || "" })
  }).then((result) => {
    if (currentToolsScope() !== scope || request !== toolsActionId) return;
    if (result.ok) {
      if (action === "startRecruit" && TOOLS_STATE.recruitInfo === "正在识别……") TOOLS_STATE.recruitInfo = "识别请求已发送，等待结果……";
      if (action === "startOper" && TOOLS_STATE.operInfo === "正在识别……") TOOLS_STATE.operInfo = "识别请求已发送，等待结果……";
      if (action === "startDepot") TOOLS_STATE.depotInfo = "识别请求已发送，等待结果……";
    } else {
      const msg = result.message || "请求失败";
      if (action === "startRecruit") TOOLS_STATE.recruitInfo = msg;
      if (action === "startOper") TOOLS_STATE.operInfo = msg;
      if (action === "startDepot") TOOLS_STATE.depotInfo = msg;
      showNotice(`${TOOL_ACTION_LABELS[action] || "请求"}失败：${msg}`, "error");
    }
    renderToolsView();
  }).catch((error) => {
    if (currentToolsScope() !== scope || request !== toolsActionId) return;
    const msg = error.message || "请求失败";
    if (action === "startRecruit") TOOLS_STATE.recruitInfo = msg;
    if (action === "startOper") TOOLS_STATE.operInfo = msg;
    if (action === "startDepot") TOOLS_STATE.depotInfo = msg;
    showNotice(`${TOOL_ACTION_LABELS[action] || "请求"}失败：${msg}`, "error");
    renderToolsView();
  });
}

// 由 shared/logEvents.js 在收到 maa.task_chain.* 时调用。
function onToolsChainEvent(type, stamp) {
  if (!TOOLS_STATE.miniRunning || stamp < miniGameStartedAt) return;
  TOOLS_STATE.miniRunning = false;
  if (typeof state !== "undefined" && state.currentView === "tools") renderToolsView();
}

let toolsReadId = 0;
let toolsActionId = 0;
let toolsScope = "";
let toolsIdentity = "";
let toolsReloadAfterSave = false;

function currentToolsScope() {
  const p = state.profile;
  const startup = p?.tasks?.find(task => task.type === "StartUp")?.params;
  return JSON.stringify([p?.name, p?.adb?.address, p?.adb?.client_type, startup?.account_name ?? startup?.account, startup?.client_type]);
}

function toolsReady() {
  return Boolean(toolsIdentity && currentToolsScope() === toolsScope &&
    (typeof profileSession === "undefined" || !profileSession?.conflict));
}

function refreshToolsIdentity() {
  if (!toolsReady() || toolsReloadAfterSave) return loadToolsStateFromServer();
}

async function loadToolsStateFromServer() {
  if (typeof api !== "function") return;
  const request = ++toolsReadId;
  const scope = currentToolsScope();
  if (scope !== toolsScope) {
    exhibitionHandoff = "";
    if (typeof resetMiniPreferences==="function") resetMiniPreferences();
    TOOLS_STATE.operBrowse = null;
    ++toolsActionId;
    if (typeof closeMaterialPlanner === "function") closeMaterialPlanner();
    if (typeof resetRecruitReview === "function") resetRecruitReview();
    if (typeof resetExecutionRecords === "function") resetExecutionRecords();
    toolsScope = scope;
    toolsIdentity = "";
    TOOLS_STATE.yituliuQueueAvailable = false;
    if (typeof refreshUserDataBinding === "function") refreshUserDataBinding();
    TOOLS_STATE.yituliu = null;
    TOOLS_STATE.yituliuReview = "";
    TOOLS_STATE.yituliuAssist = "";
    if (typeof refreshCopilotTraining === "function") refreshCopilotTraining();
    Object.assign(TOOLS_STATE, {
      secretStats: ["","",""],
      depotItems: [], depotSnapshot: null, depotGains: null, depotDone: false, depotSyncTime: "", depotInfo: TOOL_TEXT.depotTip,
      operOwnList: [], operNotOwnList: [], operDone: false, operSyncTime: "", operInfo: TOOL_TEXT.operTip,
      recruitTags: [], recruitCombinations: [], recruitSpecialTag: "", recruitSyncTime: "", recruitInfo: TOOL_TEXT.recruitTip
    });
  }
  if (!state.profile?.name) return;
  const session = typeof profileSession === "undefined" ? null : profileSession;
  toolsReloadAfterSave = Boolean(session && session.savedVersion !== profileEditVersion);
  if (toolsReloadAfterSave || session?.conflict) return;
  try {
    const headers = session?.tag ? {"If-Match":session.tag} : {};
    const data = await api(`/api/tools/state?profile_name=${encodeURIComponent(state.profile.name)}`, {headers});
    if (request !== toolsReadId || scope !== currentToolsScope() || !data?.identity) return;
    if (toolsIdentity && toolsIdentity !== data.identity && typeof closeMaterialPlanner === "function") closeMaterialPlanner();
    if (toolsIdentity !== data.identity || TOOLS_STATE.operSyncTime !== toolSnapshotDate(data.operbox?.synced_at)) {
      TOOLS_STATE.operBrowse = null;
    }
    if (toolsIdentity !== data.identity || TOOLS_STATE.yituliuReview !== data.yituliu?.version) {
      TOOLS_STATE.yituliuReview = "";
    }
    if (toolsIdentity !== data.identity || TOOLS_STATE.yituliuAssist !== data.yituliu?.version) {
      TOOLS_STATE.yituliuAssist = "";
    }
    toolsIdentity = data.identity;
    TOOLS_STATE.yituliuQueueAvailable = data.yituliu_queue_available === true;
    if (typeof refreshUserDataBinding === "function") refreshUserDataBinding();
    TOOLS_STATE.yituliu = data.yituliu || null;
    if (typeof refreshCopilotTraining === "function") refreshCopilotTraining();
    if (typeof initMiniPreferences==="function") initMiniPreferences(data);
    TOOLS_STATE.depotSnapshot = data.depot || null;
    TOOLS_STATE.depotGains = data.depot_gains ?? null;
    TOOLS_STATE.depotItems = [];
    TOOLS_STATE.depotSyncTime = "";
    TOOLS_STATE.depotDone = Boolean(data.depot);
    if (data.depot && Array.isArray(data.depot.items)) {
      TOOLS_STATE.depotItems = data.depot.items;
      TOOLS_STATE.depotSyncTime = data.depot.synced_at || "";
      if (TOOLS_STATE.depotItems.length) TOOLS_STATE.depotInfo = `已加载上次识别结果，共 ${TOOLS_STATE.depotItems.length} 种物品`;
    }
    Object.assign(TOOLS_STATE, {operOwnList:[], operNotOwnList:[], operDone:false, operSyncTime:"", operInfo:TOOL_TEXT.operTip,
      recruitTags:[], recruitCombinations:[], recruitSyncTime:"", recruitSpecialTag:"", recruitInfo:TOOL_TEXT.recruitTip});
    if (Array.isArray(data.operbox?.own) && data.operbox.own.every(op => op && typeof op === "object")) {
      TOOLS_STATE.operOwnList = data.operbox.own;
      const full = Array.isArray(data.operbox.not_own) && data.operbox.not_own.every(op => op && typeof op === "object");
      TOOLS_STATE.operNotOwnList = full ? data.operbox.not_own : [];
      const stamp = data.operbox.synced_at;
      TOOLS_STATE.operSyncTime = toolSnapshotDate(stamp);
      TOOLS_STATE.operDone = Boolean(full && TOOLS_STATE.operSyncTime && data.operbox.own.length);
      if (TOOLS_STATE.operOwnList.length) TOOLS_STATE.operInfo = `已加载上次识别结果，已拥有 ${TOOLS_STATE.operOwnList.length} 人`;
    }
    if (data.recruit && Array.isArray(data.recruit.tags)) {
      TOOLS_STATE.recruitTags = data.recruit.tags;
      TOOLS_STATE.recruitCombinations = Array.isArray(data.recruit.result) ? data.recruit.result : [];
      TOOLS_STATE.recruitSyncTime = toolSnapshotDate(data.recruit.synced_at);
      TOOLS_STATE.recruitSpecialTag = data.recruit.special || "";
      TOOLS_STATE.recruitInfo = "上次识别结果，仅供参考，请核对游戏当前标签。";
    }
    if (typeof state !== "undefined" && state.currentView === "tools") renderToolsView();
  } catch (error) {
    if (request === toolsReadId) addLocalLog("warning", "tools.read", error.message || "无法读取历史识别结果");
  }
}

function toolSnapshotDate(value) {
  if (typeof value !== "string" || !Number.isFinite(Date.parse(value))) return "";
  return new Date(value).toLocaleString();
}

function handleToolEvent(event) {
  if (!event || !event.type) return;
  if (event.detail?.identity && (event.detail.identity !== toolsIdentity || currentToolsScope() !== toolsScope)) return;
  if (event.type === "maa.tools.exhibition") {
    const at = Date.parse(event.ts);
    if (!event.detail?.identity || !toolsReady() || exhibitionHandoff || TOOLS_STATE.miniGame !== EXHIBITION_GAME ||
        !TOOLS_STATE.miniRunning || !miniGameStartedAt || !Number.isFinite(at) || at < miniGameStartedAt ||
        !availableMiniGames().some(item => item.value === EXHIBITION_GAME && item.enabled === true)) return;
    exhibitionHandoff = toolsIdentity;
    showNotice("奇象巡展发现暂未收录的奇象，请返回游戏手动完成战斗。", "warning");
    if (state.currentView === "tools") renderToolsView();
    return;
  }
  if (event.type === "maa.tools.depot_saved" || (event.type === "maa.tools.yituliu" && event.detail?.identity)) {
    loadToolsStateFromServer();
    return;
  }
  if (event.type === "maa.tools.depot_skipped") {
    TOOLS_STATE.depotInfo = event.message || "未保存，保留上次完整识别结果。";
    if (state.currentView === "tools" && TOOLS_STATE.tab === 2) renderToolsView();
    return;
  }
  if (event.type === "maa.tools.recognition") {
    const detail = event.detail || {};
    if (!detail.identity || !["recruit", "operbox"].includes(detail.tool)) return;
    if (detail.saved === true) return loadToolsStateFromServer();
    const key = detail.tool === "recruit" ? "recruitInfo" : "operInfo";
    TOOLS_STATE[key] = event.message || "未收到完整识别结果，未覆盖历史。";
    if (state.currentView === "tools") renderToolsView();
    return;
  }
  if (event.type === "maa.tools.depot") {
    // DepotInfo.done is not TaskChainCompleted. Only the server can publish a snapshot.
    TOOLS_STATE.depotInfo = event.detail?.done ? "已收到识别结果，等待任务成功及账号校验。" : "识别中…";
    if (typeof state !== "undefined" && state.currentView === "tools" && TOOLS_STATE.tab === 2) {
      renderToolsView();
    }
    return;
  }
}

function buildDepotExportText(format) {
  // 原版 ToolboxViewModel：企鹅物流要 {"@type":"@penguin-statistics/depot","items":[{id,have,name}]}，
  // 明日方舟工具箱要扁平的 {itemId: count}。
  const items = TOOLS_STATE.depotItems.filter((item) => item.itemId && Number(item.count) >= 0);
  if (!items.length) return "";
  if (format === "arkplanner") {
    return JSON.stringify({
      "@type": "@penguin-statistics/depot",
      items: items.map((item) => ({
        id: String(item.itemId),
        have: Number(item.count) || 0,
        name: item.itemName || String(item.itemId)
      }))
    });
  }
  if (format === "lolicon") {
    const obj = {};
    items.forEach((item) => { obj[String(item.itemId)] = Number(item.count) || 0; });
    return JSON.stringify(obj);
  }
  return "";
}

function managePeepConnection() {
  if (TOOLS_STATE.peeping) {
    startPeepSocket();
  } else {
    closePeepSocket();
  }
}

function startPeepSocket() {
  if (peepSocket) return;
  resetPeepFps();
  const protocol = location.protocol === "https:" ? "wss:" : "ws:";
  const socket = new WebSocket(`${protocol}//${location.host}${appUrl("/api/peep")}`);
  peepSocket = socket;
  socket.onopen = () => { if (peepSocket === socket && TOOLS_STATE.peeping) sendPeepRequest(); };
  socket.onmessage = (event) => {
    if (peepSocket !== socket || !TOOLS_STATE.peeping) return;
    let data = null;
    try {
      data = JSON.parse(event.data);
    } catch {
      data = null;
    }
    if (data && data.ok && data.data) {
      updatePeepFrame(data.data, data.media_type);
      trackPeepFps(data);
    } else if (data && data.message) {
      // 后端会在截图失败时推送原因，之前被完全丢弃，用户只看到一块黑屏。
      showNotice(`牛牛监控：${data.message}`, "warning");
      TOOLS_STATE.peeping = false;
      closePeepSocket();
      renderToolsView();
      return;
    }
  };
  socket.onclose = () => {
    if (peepSocket !== socket) return;
    peepSocket = null;
    if (TOOLS_STATE.peeping) {
      TOOLS_STATE.peeping = false;
      showNotice("牛牛监控连接已断开", "warning");
      renderToolsView();
    }
  };
  socket.onerror = () => {
    if (peepSocket !== socket) return;
    closePeepSocket();
    TOOLS_STATE.peeping = false;
    showNotice("牛牛监控连接失败", "error");
    renderToolsView();
  };
}

function resetPeepFps() {
  peepMeasuredFps = peepWindowStart = null;
  peepFrameCount = 0;
}

function trackPeepFps(data) {
  const now = performance.now();
  if (peepWindowStart === null) peepWindowStart = now;
  else peepFrameCount++;
  if (now - peepWindowStart >= 1000) {
    peepMeasuredFps = 1000 * peepFrameCount / (now - peepWindowStart);
    peepFrameCount = 0;
    peepWindowStart = now;
  }
  const measured = peepMeasuredFps === null ? "测量中" : peepMeasuredFps.toFixed(1);
  const target = TOOLS_STATE.fps;
  const adaptive = data.target_fps === target && Number.isInteger(data.limit_fps)
    && data.limit_fps > 0 && data.limit_fps < target;
  const badge = document.querySelector(".fpsBadge");
  if (badge) badge.textContent = `${measured} / ${target} FPS` +
    (adaptive ? ` · 自动限至 ${data.limit_fps} FPS` : "");
}

function sendPeepRequest() {
  if (peepSocket?.readyState === WebSocket.OPEN) {
    resetPeepFps();
    peepSocket.send(JSON.stringify({ fps: TOOLS_STATE.fps }));
  }
}

function stopPeepStream() {
  if (!TOOLS_STATE.peeping) return;
  TOOLS_STATE.peeping = false;
  closePeepSocket();
}

function closePeepSocket() {
  if (peepSocket) {
    const socket = peepSocket;
    peepSocket = null;
    socket.close();
  }
}

function updatePeepFrame(base64Data, mediaType) {
  const screen = document.querySelector(".peepScreen");
  if (!screen) return;
  let img = screen.querySelector("img");
  if (!img) {
    img = document.createElement("img");
    img.className = "peepFrame";
    screen.appendChild(img);
  }
  img.src = `data:${mediaType || "image/jpeg"};base64,${base64Data}`;
}

function manageMiniGameTask() {
  if (typeof api !== "function") return;
  if (!TOOLS_STATE.miniRunning) {
    api("/api/tools/stop", { method: "POST" }).catch(showError);
    return;
  }
  let request;
  try {
    const selected = availableMiniGames().find(item => item.value === TOOLS_STATE.miniGame);
    if (!selected || selected.enabled === false) throw Error("小游戏已不可用，请核对区服和版本后重新选择。");
    if (selected.destination) throw Error("请打开对应工具，核对参数后再启动。");
    const kind=selected.value===STRONGHOLD_GAME ? "stronghold" : selected.value==="SS@Store@Begin" ? "event_shop" : "";
    if (kind && (MINI_PREFS.records[kind]?.invalid || MINI_PREFS.pending)) throw Error("请先核对小游戏设置，等待读写结束后再启动。");
    if (selected.calendar) {
      const client = activeClientType();
      const previous = document.querySelector("[data-mini-snapshot]")?.dataset.miniSnapshot;
      if (!toolsReady() || previous !== JSON.stringify([client,selected.calendar])) {
        throw Error("小游戏或当前配置已变化，请重新核对。");
      }
      request = {tool:"activity_game", params:{client_type:client, game:selected.calendar}};
    } else if (selected.value === YELLOW_PERMITS) {
      request = {tool:"custom", params:yellowTicketRequest()};
    } else if (selected.value === RED_MODULES) {
      request = {tool:"custom", params:redTicketRequest()};
    } else if (TOOLS_STATE.miniGame === "SS@Store@Begin") {
      if (!toolsReady()) throw Error("请等待当前配置载入后再核对活动商店黑名单。");
      request = {tool:"event_shop", params:eventShopRequest()};
      const form = document.querySelector("[data-shop-client]");
      if (form?.dataset.shopClient !== request.params.client_type ||
          form.querySelector("[data-shop-preview]")?.textContent !== eventShopSummary()) {
        throw Error("活动商店配置已变化，请重新核对黑名单。");
      }
    } else {
      if (TOOLS_STATE.miniGame===STRONGHOLD_GAME && !toolsReady()) throw Error("请等待当前配置载入后核对卫戍协议设置。");
      request = TOOLS_STATE.miniGame === STRONGHOLD_GAME
        ? {tool:"stronghold_protocol", params:buildStrongholdParams()}
        : {tool:"custom", params:{task_names:[miniGameTaskName()]}};
    }
  } catch (error) {
    TOOLS_STATE.miniRunning = false;
    showError(error);
    return;
  }
  const ticket = [YELLOW_PERMITS, RED_MODULES].includes(TOOLS_STATE.miniGame) ? TOOLS_STATE.miniGame : "";
  const scoped = ticket || ["event_shop","activity_game","stronghold_protocol"].includes(request.tool);
  const identity = toolsIdentity;
  api("/api/tools/run", {
    method: "POST",
    headers: scoped ? {"X-MAA-Tools-Identity":identity} : {},
    beforeStart: ()=>{
      if (scoped && (!toolsReady() || identity!==toolsIdentity)) throw Error("小游戏配置已变化，请重新核对。");
      if (ticket && (!TOOLS_STATE.miniRunning || TOOLS_STATE.miniGame !== ticket || toolsReloadAfterSave)) {
        throw Error("票据兑换已取消，请重新核对商品。");
      }
      if (ticket === RED_MODULES) redTicketRequest();
    },
    body: JSON.stringify({ ...request, profile_name: state.profile?.name || "" })
  }).then((result) => {
    if (result && result.ok) {
      showNotice("小游戏任务已发送", "success");
      return;
    }
    TOOLS_STATE.miniRunning = false;
    showNotice(`小游戏启动失败：${result?.message || "未知错误"}`, "error");
    renderToolsView();
  }).catch((error) => {
    TOOLS_STATE.miniRunning = false;
    showError(error);
    renderToolsView();
  });
}

// 原版把结局与优先事件拼进任务名本身（ToolboxViewModel.cs:1872），
// 而不是作为 Custom 任务参数下发——后者 MaaCore 根本不读。
function miniGameTaskName() {
  const base = TOOLS_STATE.miniGame;
  if (base !== "MiniGame@SecretFront") return base;
  if (!validSecretFront()) throw Error("请重新选择隐秘战线结局和优先系列事件。");
  const ending = TOOLS_STATE.secretEnding;
  const event = TOOLS_STATE.secretEvent ? `@${TOOLS_STATE.secretEvent}` : "";
  return `${base}@Begin@Ending${ending}${event}`;
}

const TOOL_ACTION_NAMES = [
  "startRecruit",
  "copyOper",
  "startOper",
  "exportArkplanner",
  "exportLolicon",
  "startDepot",
  "agreeGacha",
  "gachaOnce",
  "gachaTen",
  "togglePeep",
  "toggleMiniDropdown",
  "startMini"
];

const TOOLS_ACTIONS = Object.fromEntries(
  TOOL_ACTION_NAMES.map((action) => [action, (payload) => runToolsAction(action, payload)])
);

TOOLS_ACTIONS.setTab = (payload) => {
  const value = payload && typeof payload === "object" ? payload.tab : payload;
  setToolsTab(Number(value));
};

if (window.MaaFeatures) {
  window.MaaFeatures.register("tools", {
    id: "tools",
    order: 2,
    title: "小工具",
    render: renderToolsView,
    wire: (context) => {
      wireToolsView(context);
      loadToolsStateFromServer();
    },
    actions: TOOLS_ACTIONS,
    getState: () => TOOLS_STATE,
    persist: persistToolsState
  });
}
