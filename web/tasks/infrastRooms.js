// Preview and roster checks use the selected facilities, not the JSON key order.
const shiftFacilities = new Map([
  ["manufacture", ["Mfg", "制造站"]], ["trading", ["Trade", "贸易站"]],
  ["control", ["Control", "控制中枢"]], ["power", ["Power", "发电站"]],
  ["meeting", ["Reception", "会客室"]], ["hire", ["Office", "办公室"]],
  ["dormitory", ["Dorm", "宿舍"]], ["processing", ["Processing", "加工站"]],
  ["training", ["Training", "训练室"]], ["recycle", ["Recycle", "回收站"]]
]);
const shiftProducts = new Map([
  ["Battle Record", "作战记录"], ["Pure Gold", "赤金"], ["Dualchip", "双芯片"],
  ["Originium Shard", "源石碎片"], ["LMD", "龙门币"], ["Orundum", "合成玉"]
]);

function activeShiftFacilities(facilities) {
  const keys = [...shiftFacilities.keys()];
  return [...new Set(facilities)].map(id => keys.find(k => shiftFacilities.get(k)[0] === id)).filter(Boolean);
}

// Keep legacy resource previews proportional to their input, even when many
// rooms (including skipped and disabled ones) reference the same large groups.
function separateShiftGroups(rooms, groups) {
  const sizes = new Map();
  for (const group of groups) sizes.set(group.name, (sizes.get(group.name) || 0) + 1 + group.operators.length);
  let remaining = 8192;
  for (const list of Object.values(rooms)) {
    for (const room of list) {
      if (!room.use_operator_groups) continue;
      for (const ref of new Set(room.operators || [])) {
        remaining -= sizes.get(ref) || 0;
        if (remaining < 0) return true;
      }
    }
  }
  return false;
}

function renderInfrastRooms(plan, facilities, editable = false) {
  const labels = shiftFacilities, products = shiftProducts;
  const escape = value => escapeHtmlFallback(value).replaceAll("'", "&#39;");
  const warning = text => `<strong class="infrastRoomWarning">${escape(text)}</strong>`;
  const names = list => list.map(escape).join("、");
  const rooms = plan.rooms;
  const groups = plan.groups || [];
  const groupNames = new Set(groups.map(group => group.name));
  const separate = separateShiftGroups(rooms, groups);
  const describeGroup = group => `${escape(group.name)}（${names(group.operators)}）`;
  const usedGroups = new Set();
  const keys = [...labels.keys()];
  const active = activeShiftFacilities(facilities);
  const disabled = keys.filter(key => rooms[key] && !active.includes(key));
  const missing = active.filter(key => !rooms[key]).map(key => labels.get(key)[1]);
  const lines = [];

  const drone = plan.drones, fia = plan.Fiammetta;
  const when = action => {
    const order = action.order === "post" ? "换班后" : "换班前";
    return `${action.enable === undefined ? "默认开启，" : ""}${action.order === undefined ? "默认" : ""}${order}`;
  };
  const enabled = action => action && action.enable !== false;
  const useDrone = enabled(drone) && drone.room;
  const useFia = enabled(fia) && fia.target;
  const bothPre = useDrone && useFia && drone.order !== "post" && fia.order !== "post";
  const off = action => !action ? "未配置" : action.enable === false ? "已关闭" : "未指定目标，不执行";
  if (useDrone) {
    const index = drone.index ?? 1;
    const target = labels.get(drone.room)?.[1] || drone.room;
    const notes = [];
    if (!active.includes(drone.room)) notes.push(warning("目标设施未启用"));
    if (rooms[drone.room]?.[index - 1]?.skip) notes.push(warning("跳过换班仍可能消耗无人机"));
    lines.push(`<p><strong>无人机：</strong>${escape(target)} ${escape(index)} 号，${when(drone)} ${notes.join(" ")}</p>`);
  } else {
    lines.push(`<p><strong>无人机：</strong>${off(drone)}</p>`);
  }
  const fiaText = useFia ? `${escape(fia.target)}，${when(fia)}` : off(fia);
  lines.push(`<p><strong>菲亚梅塔：</strong>${fiaText}</p>`);
  if (bothPre) lines.push(`<p>${warning("两项均在换班前：先使用无人机，再安排菲亚梅塔。")}</p>`);
  if (useFia && !active.includes("dormitory")) lines.push(`<p>${warning("宿舍未启用，菲亚梅塔仍可单独执行。")}</p>`);
  if (bothPre && !active.includes(drone.room)) lines.push(`<p>${warning("无人机会单独执行，即使设施未启用也可能消耗。")}</p>`);
  if (missing.length) lines.push(`<p>${warning(`已启用但本班未配置：${missing.join("、")}。核心仍可能自动换人。`)}</p>`);
  if (separate) lines.push(`<details><summary>编组名单较长，集中列出 · 按定义顺序</summary><p>${groups.map(describeGroup).join(" → ")}</p></details>`);

  function describeRoom(room, i, key) {
    const parts = [];
    const operators = room.operators || [];
    if (room.skip) parts.push("跳过换班（优先于名单和自动填充）");
    else if (!room.autofill && !operators.length && !room.candidates?.length && !room.operatorsA?.length && !room.operatorsB?.length) {
      parts.push("不换人"); // A product-only room may still change production.
    }
    if (room.product) {
      parts.push(products.has(room.product) ? `产品：${products.get(room.product)}` : warning(`未知产品：${room.product}，不切换`));
    }
    if (room.use_operator_groups) {
      // Core treats references as a set, then tries definitions in their original order.
      const refs = new Set(operators);
      if (!separate) for (const ref of refs) usedGroups.add(ref);
      if (separate) parts.push(`引用编组（选择顺序见上方定义）：${names([...refs]) || "无"}`);
      else {
        const choices = groups.filter(group => refs.has(group.name)).map(describeGroup);
        parts.push(`编组（按定义顺序）：${choices.join(" → ") || "无可用定义"}`);
      }
      const unresolved = [...refs].filter(name => !groupNames.has(name));
      if (unresolved.length) parts.push(warning(`未定义编组：${unresolved.join("、")}`));
    } else if (operators.length) {
      parts.push(`干员：${names(operators)}`);
    }
    if (room.candidates?.length) parts.push(`备选：${names(room.candidates)}`);
    if (room.operatorsA?.length) parts.push(`协助位：${names(room.operatorsA)}`);
    if (room.operatorsB?.length) parts.push(`训练位：${names(room.operatorsB)}`);
    if (room.autofill) parts.push("自动填充");
    if (room.sort) parts.push("按名单顺序排列");
    const jump = editable ? `<button type="button" data-edit-room="${key}:${i}">编辑此房间</button>` : "";
    return `<li data-shift-room="${key}:${i}" tabindex="-1"><strong>${i + 1} 号</strong> ${parts.join(" · ")} ${jump}</li>`;
  }

  for (const key of new Set([...active, ...disabled])) {
    if (!rooms[key]) continue;
    const label = labels.get(key)[1];
    const status = disabled.includes(key) ? warning("设施未启用") : "";
    const body = rooms[key].length ? `<ul>${rooms[key].map((r, i) => describeRoom(r, i, key)).join("")}</ul>` : "<p>房间列表为空，不换人。</p>";
    const training = key === "training" && rooms[key].length
      ? "<p>训练室只按协助位和训练位候选选人。训练位按游戏列表顺序选择，不会开启新训练。</p>" : "";
    lines.push(`<details class="infrastRoomFacility"><summary>${label} · ${rooms[key].length} 间 ${status}</summary>${body}${training}</details>`);
  }
  const unused = separate ? [] : groups.filter(g => !usedGroups.has(g.name));
  if (unused.length) lines.push(`<details><summary>未被房间引用的编组 · ${unused.length} 组（仍随排班保留）</summary><p>${unused.map(describeGroup).join(" → ")}</p></details>`);
  if (!Object.keys(rooms).length) lines.push("<p>本班没有配置房间。</p>");
  return lines.join("");
}
