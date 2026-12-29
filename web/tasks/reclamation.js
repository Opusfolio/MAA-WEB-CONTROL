function reclamationDefaultTool() {
  return ({YoStarEN:"Glow Stick", YoStarJP:"ケミカルライト", YoStarKR:"형광봉", txwy:"螢光棒"})[activeClientType()] || "荧光棒";
}

function reclamationChoice(value) {
  if (typeof value === "number" && Number.isInteger(value)) return value;
  if (typeof value !== "string") return -1;
  const digits = /^(?:([0-9]{1,10})|.*\(\s*([0-9]{1,10})\s*\))$/.exec(value.trim());
  return digits ? Number(digits[1] || digits[2]) : -1;
}

function reclamationMode(p) {
  if (Object.hasOwn(p, "mode")) return reclamationChoice(p.mode);
  if (["重启锚点", "RelaunchAnchor"].includes(p.theme)) return 16;
  if (!Object.hasOwn(p,"strategy")) return 0;
  if (typeof p.strategy !== "string") return -1;
  if (p.strategy.startsWith("无存档")) return 0;
  return p.strategy.startsWith("有存档") ? 1 : -1;
}

function reclamationTools(value) {
  if (value === undefined) return [];
  const list = typeof value === "string" ? value.split(/[;；\r\n]/) : value;
  if (!Array.isArray(list) || list.some(name=>typeof name !== "string")) throw Error("支援道具必须是字符串列表。");
  const names = list.map(name=>name.trim()).filter(Boolean);
  if (names.some(name=>/[\p{C}\p{Z}]/u.test(name.replaceAll(" ", "")))) throw Error("道具名称含不可显示字符。");
  return names;
}

function renderReclamationGeneral(p, escapeHtml) {
  const mode = reclamationMode(p);
  const anchor = ["重启锚点", "RelaunchAnchor"].includes(p.theme);
  const theme = anchor ? "重启锚点" : p.theme === "Tales" || p.theme == null ? "沙洲遗闻" : String(p.theme);
  const choices = anchor ? [{label:"RA-1",value:16},{label:"RA-4",value:48},{label:"RA-15",value:32}] :
    RECLAMATION_STRATEGIES.map((label,value)=>({label,value}));
  if (!choices.some(c=>c.value === mode)) choices.unshift({label:"原策略无效，请重新选择",value:mode});
  const selectId = anchor ? "paramReclamationMode" : "paramReclamationStrategy";
  return `<div class="maaParams wideForm">
    <label>生息演算主题<select id="paramReclamationTheme">${selectOptions(RECLAMATION_THEMES, theme, escapeHtml)}</select></label>
    <label>${anchor ? "目标关卡" : "策略"}<select id="${selectId}">${selectOptions(choices, mode, escapeHtml)}</select></label>
    ${anchor ? '<p class="formNote">请先完成教程并准备对应关卡。繁中服尚未适配重启锚点。</p>' :
      mode === 0 ? `<p class="formNote" role="alert">无存档策略可能删除现有存档。请先核实存档，清空生息演算编队，从活动内开始。购买商店可在高级设置中选择。</p>` :
      mode === 1 ? '<p class="formNote">请从结算后第一天、可见驻扎地的大地图开始，确认接下来三天没有敌袭。高级设置可按顺序填写多件支援道具。</p>' : ""}
  </div>`;
}

function renderReclamationAdvanced(p, escapeHtml) {
  if (["重启锚点", "RelaunchAnchor"].includes(p.theme)) return '<p class="formNote">重启锚点没有沙洲遗闻的制造、清商店选项。</p>';
  const mode = reclamationMode(p);
  if (mode === 0) {
    const valid = [undefined,true,false,0,1].includes(p.clear_store);
    return `<div class="maaParams wideForm">
      ${checkRow("clear_store", "无存档任务完成后购买商店", p.clear_store === true || p.clear_store === 1)}
      <p class="formNote">${valid ? "购买会消耗活动货币，切换策略后此选项关闭。" : "原商店开关无效，须确认后重新保存。"}</p>
    </div>`;
  }
  if (mode !== 1) return '<p class="formNote">请先在常规设置中选择有效的存档策略。</p>';
  const raw = Object.hasOwn(p,"tools_to_craft") ? p.tools_to_craft : p.tool_to_craft;
  let names, json = false;
  try {
    const items = reclamationTools(raw);
    json = items.some(name=>/[;；]/.test(name));
    names = json ? JSON.stringify(items) : items.join(";");
  } catch {
    json = true;
    names = JSON.stringify(raw);
  }
  const increment = Object.hasOwn(p,"increment_mode") ? p.increment_mode : 0;
  const choice = RECLAMATION_INCREMENT_MODES.includes(increment) ? RECLAMATION_INCREMENT_MODES.indexOf(increment) : reclamationChoice(increment);
  const methods = RECLAMATION_INCREMENT_MODES.map((label,value)=>({label,value}));
  if (![0,1].includes(choice)) methods.unshift({label:"请重新选择增加方式",value:choice});
  const count = Object.hasOwn(p,"num_craft_batches") ? p.num_craft_batches : p.max_craft_count ?? 16;
  const example = reclamationDefaultTool();
  return `<div class="maaParams wideForm">
    <label for="paramReclamationTool">支援道具（按顺序组装）</label>
    <input id="paramReclamationTool" data-ra-json="${json}" value="${escapeHtml(names)}" placeholder="${escapeHtml(example)}">
    <p class="formNote">${json ? "当前为 JSON 字符串数组，名称内的分号保留。" : "使用中英文分号分隔，按本服游戏中的名称填写。"}本服示例为 ${escapeHtml(example)}。留空不会自动填入示例。</p>
    <label for="paramReclamationIncrement">增加方式</label><select id="paramReclamationIncrement">${selectOptions(
      methods,choice,escapeHtml)}</select>
    <label for="paramReclamationCraftCount">每件道具最大组装轮数</label>
    <input id="paramReclamationCraftCount" type="number" min="0" max="2147483647" step="1" value="${escapeHtml(String(count))}">
    <p class="formNote">轮数为 0 时不会组装。可组装数量恰好是 99 的倍数时可能卡住，请先核对材料和存档。</p>
  </div>`;
}

function collectReclamationParams(previous = {}) {
  const p = {...previous};
  const theme = $("paramReclamationTheme")?.value;
  if (theme) {
    if (!["沙洲遗闻","重启锚点"].includes(theme)) throw Error("请重新选择生息演算主题。");
    const anchor = theme === "重启锚点";
    const switched = anchor !== ["重启锚点","RelaunchAnchor"].includes(previous.theme);
    const value = $(anchor ? "paramReclamationMode" : "paramReclamationStrategy")?.value;
    const mode = switched ? (anchor ? 16 : 1) : Number(value);
    if (!(anchor ? [16,32,48] : [0,1]).includes(mode) || (!switched && String(mode) !== value)) {
      throw Error("请重新选择生息演算关卡或策略。");
    }
    if (switched || mode !== reclamationMode(previous)) {
      p.clear_store = false;
      if (!anchor && mode === 1 && !Object.hasOwn(p,"tools_to_craft") && !Object.hasOwn(p,"tool_to_craft")) {
        p.tool_to_craft = reclamationDefaultTool();
      }
    }
    p.theme = theme;
    p.mode = mode;
    if (!anchor) p.strategy = RECLAMATION_STRATEGIES[mode];
    return p;
  }
  if ($("clear_store")) p.clear_store = $("clear_store").checked;
  const field = $("paramReclamationTool");
  if (!field) return p;
  let tools = field.value;
  if (field.dataset?.raJson === "true") {
    try { tools = JSON.parse(tools); } catch { throw Error("请填写有效的道具 JSON 字符串数组。"); }
    if (!Array.isArray(tools)) throw Error("请填写道具 JSON 字符串数组。");
  }
  const count = $("paramReclamationCraftCount").value;
  if (!/^[0-9]{1,10}$/.test(count) || Number(count) > 2147483647) throw Error("组装轮数须为 0 至 2147483647 的整数。");
  const increment = $("paramReclamationIncrement").value;
  if (!["0","1"].includes(increment)) throw Error("请选择连点或长按。");
  p.tools_to_craft = reclamationTools(tools);
  p.num_craft_batches = Number(count);
  p.increment_mode = Number(increment);
  delete p.tool_to_craft;
  delete p.max_craft_count;
  return p;
}
