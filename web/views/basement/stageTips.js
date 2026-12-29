// Stage open schedule: JS getDay() values (0=Sun, 1=Mon, ..., 6=Sat)
const CLIENT_TIMEZONE_OFFSETS = {
  Official: 8,
  Bilibili: 8,
  txwy: 8,
  YoStarEN: -7,
  YoStarJP: 9,
  YoStarKR: 9
};
const STAGE_SCHEDULE = [
  { days: new Set([2,4,6,0]), tip: "CE-6: 龙门币" },
  { days: new Set([1,4,6,0]), tip: "AP-5: 红票" },
  { days: new Set([2,3,5,0]), tip: "CA-5: 技能" },
  { days: new Set([1,3,5,6]), tip: "SK-5: 碳" },
  { days: null,               tip: "LS-6: 经验" },
  { days: new Set([1,4,5,0]), tip: "PR-A-1/2: 奶&盾芯片" },
  { days: new Set([1,2,5,6]), tip: "PR-B-1/2: 术&狙芯片" },
  { days: new Set([3,4,6,0]), tip: "PR-C-1/2: 先&辅芯片" },
  { days: new Set([2,3,6,0]), tip: "PR-D-1/2: 近&特芯片" },
];

let stageStockRead = null;

function renderStageTips() {
  stageStockRead = null;
  const block = document.getElementById("stageTipsBlock");
  if (!block) return;
  const button = document.createElement("button");
  button.type = "button";
  button.dataset.stageStock = "";
  button.textContent = "核对今日关卡库存";
  const output = document.createElement("div");
  output.setAttribute("aria-live", "polite");
  output.textContent = activeStageTipText() || fallbackStageTipText();
  button.onclick = () => {
    if (!stageStockRead) return readStageStock(button, output);
    renderStageTips();
    block.querySelector("[data-stage-stock]")?.focus();
  };
  block.replaceChildren(button, output);
}

function resetStageStock() {
  if (stageStockRead) renderStageTips();
}

function syncStageStock() {
  if (stageStockRead && !stageStockRead.current()) resetStageStock();
}

function stageStockText(data, client) {
  const checked = Date.parse(data?.as_of);
  const scanned = Date.parse(data?.scanned_at);
  if (typeof data?.as_of !== "string" || !Number.isFinite(checked) || data.client_type !== client ||
      (data.scanned_at !== null && (typeof data.scanned_at !== "string" || !Number.isFinite(scanned) || scanned > checked)) ||
      !Array.isArray(data.lines) || !data.lines.every(line => typeof line === "string")) {
    throw Error("关卡或库存来源不一致，请重新核对。");
  }
  const note = data.scanned_at === null ? "暂无可信库存，请先完成仓库识别。" :
    `仓库识别于 ${new Date(scanned).toLocaleString()}。芯片数量按标题中的职业顺序排列，未知不作零计算。`;
  return [`今日关卡 · ${new Date(checked).toLocaleString()}`, note, ...data.lines].join("\n");
}

async function readStageStock(button, output) {
  const session = profileSession, tag = session?.tag, version = profileEditVersion;
  const client = activeClientType(), generation = runnerStartGeneration;
  const current = () => button.isConnected && state.currentView === "basement" && session === profileSession &&
    state.profile?.name === session?.name && tag && session.tag === tag && !session.pending && !session.conflict &&
    session.savedVersion === version && version === profileEditVersion && generation === runnerStartGeneration &&
    !isProfileEditingLocked() && !runnerStartBlocked() && client === activeClientType();
  if (!current()) {
    output.textContent = "请等待当前配置保存完成、运行结束并完成复核后再查库存。\n" + (activeStageTipText() || fallbackStageTipText());
    return;
  }
  const ticket = stageStockRead = {current};
  button.disabled = true;
  output.textContent = "正在核对本地区服日历和账面库存…";
  try {
    const data = await profileRequest(session, `${profileUrl(session.name)}/stage-tips`,
      {method:"GET", cache:"no-store", redirect:"error"});
    if (stageStockRead !== ticket || !current()) return;
    output.textContent = stageStockText(data, client);
    button.textContent = "隐藏库存";
  } catch (error) {
    if (stageStockRead !== ticket || !current()) return;
    stageStockRead = null;
    output.textContent = error.message + "\n" + (activeStageTipText() || fallbackStageTipText());
  } finally {
    if (button.isConnected) button.disabled = false;
    if (stageStockRead === ticket && !current()) resetStageStock();
  }
}

function activeStageTipText() {
  const tips = (typeof activeClientOptions === "function" ? activeClientOptions() : null)?.stage_tips
    || state.options?.stage_tips;
  const text = tips && typeof tips.text === "string" ? tips.text.trim() : "";
  return text || "";
}

function fallbackStageTipText() {
  const today = maaStageDay();
  const lines = STAGE_SCHEDULE
    .filter((g) => g.days === null || g.days.has(today))
    .map((g) => g.tip);
  return ["今日关卡小提示:", ...lines].join("\n");
}

function maaStageDay() {
  const client = typeof activeClientType === "function" ? activeClientType() : "Official";
  const offset = CLIENT_TIMEZONE_OFFSETS[client] ?? 8;
  return new Date(Date.now() + (offset - 4) * 60 * 60 * 1000).getUTCDay();
}
