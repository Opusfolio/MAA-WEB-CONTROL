// Render one shift, one facility and one room at a time. Dynamic text is never
// used as a selector, action or field name. Values come from private scratch state.
function shiftDraftForm(d) {
  const plan = d.plans[d.index], groups = plan.groups || [];
  const esc = escapeHtmlFallback;
  const button = (action, label, off = false, i = -1) => `<button type="button" data-draft-action="${action}" data-pos="${i}" ${off ? "disabled" : ""}>${label}</button>`;
  const input = (field, title, value, i = -1) => `<label>${title}<input data-draft-field="${field}" data-pos="${i}" value="${esc(value ?? "")}" autocomplete="off" spellcheck="false"></label>`;
  const list = (field, title, entries) => `<label>${title}<textarea data-draft-field="${field}" rows="3" autocomplete="off" spellcheck="false">${esc((entries || []).join("\n"))}</textarea></label>`;
  const flag = (field, title, enabled) => `<label class="draftFlag"><input type="checkbox" data-draft-field="${field}" ${enabled ? "checked" : ""}>${title}</label>`;
  function pick(field, title, pairs, current, nav = false) {
    return `<label>${title}<select data-draft-${nav ? "nav" : "field"}="${field}">${pairs.map(([id, text]) =>
      `<option value="${esc(id)}" ${id === current ? "selected" : ""}>${esc(text)}</option>`).join("")}</select></label>`;
  }
  const bar = (...items) => `<div class="draftBar">${items.join("")}</div>`;
  const lines = "每行一个名字。空行忽略，不按逗号拆分，不去除名字两端的空格。";
  const tabs = [["period", "班名与时段"], ["rooms", "设施与名单"], ["groups", "编组"], ["actions", "额外操作"]];
  function periods() {
    const pairs = plan.period || [];
    return `${input("name", "班名（可留空）", plan.name)}
      <p>主机时间 HH:MM，可跨午夜，结束可用 24:00。按时段选班才使用；无时段不会命中。</p>
      ${pairs.map(([a, b], i) => `<div class="draftPeriod">${input("start", `时段 ${i + 1} 开始`, a, i)}${input("end", "结束", b, i)}
        ${button("removePeriod", "删除", false, i)}</div>`).join("")}
      ${button("addPeriod", "添加时段", pairs.length >= 32)}`;
  }
  function groupEditor() {
    const group = groups[d.group];
    return `<p>核心按定义顺序尝试各组。改名或删除不会同步房间的组名引用，请一并检查。${lines}</p>
      ${groups.length ? pick("group", "当前编组", groups.map((g, i) => [i, `${i + 1} · ${g.name || "未命名"}`]), d.group, true) : ""}
      ${bar(button("addGroup", "新增编组"), button("upGroup", "上移", !d.group), button("downGroup", "下移", !groups[d.group + 1]), button("removeGroup", "删除编组", !group))}
      ${group ? input("groupName", "组名（本班唯一）", group.name) + list("members", "组内干员", group.operators) : ""}`;
  }
  function roomEditor() {
    const keys = [...d.active, ...[...shiftFacilities.keys()].filter(k => !d.active.includes(k))];
    const rooms = plan.rooms[d.key], room = rooms?.[d.room], count = rooms?.length || 0;
    const options = keys.map(k => [k, `${shiftFacilities.get(k)[1]} · ${plan.rooms[k] ? `${plan.rooms[k].length} 间` : "未配置"}${d.active.includes(k) ? "" : "（未勾选）"}`]);
    const parts = [pick("key", "设施（不改变任务勾选）", options, d.key, true)];
    if (!d.active.includes(d.key)) parts.push('<p class="shiftWarn">当前任务未勾选此设施。房间仍会保存在排班中。</p>');
    if (!rooms) parts.push("<p>未配置，勾选后核心可能自动换人。</p>", bar(button("empty", "设为空列表（不换人）"), button("addRoom", "新增 1 号房")));
    else if (!count) parts.push("<p>空列表：本班不换人。</p>", bar(button("addRoom", "新增 1 号房"), button("unset", "改为未配置")));
    if (!room) return parts.join("");
    parts.push(pick("room", "房间号（按游戏顺序）", rooms.map((r, i) => [i, `${i + 1} 号${r.skip ? " · 跳过" : ""}`]), d.room, true),
      bar(button("addRoom", count >= 9 ? "已达 9 间上限" : `追加 ${count + 1} 号房`, count >= 9), button("popRoom", `删除末间（${count} 号）`, d.room !== count - 1)),
      bar(flag("skip", "跳过换班", room.skip), flag("autofill", "自动填充", room.autofill), flag("sort", "按名单顺序", room.sort)),
      `<p>跳过优先于换人名单，但不一定阻止无人机消耗。${lines}</p>`);
    if (d.key === "training") {
      parts.push(list("operatorsA", "协助位候选", room.operatorsA), list("operatorsB", "训练位候选", room.operatorsB),
        "<p>训练室只用以上两类候选，训练位按游戏列表顺序选人，不开启新训练。</p>");
      if (!room.operators?.length && !room.candidates?.length && !room.use_operator_groups) return parts.join("");
      parts.push('<p class="shiftWarn">下方是已有的通用名单字段，训练室不使用。</p>');
    }
    const grouped = room.use_operator_groups;
    parts.push(flag("use_operator_groups", "用组名而非干员名（切换不会清空名单）", grouped),
      list("operators", grouped ? "引用组名（在编组页定义）" : "主名单", room.operators),
      list("candidates", "备选干员", room.candidates));
    if (["manufacture", "trading"].includes(d.key)) {
      const choices = [...shiftProducts].filter(([key]) => ["LMD", "Orundum"].includes(key) === (d.key === "trading"));
      if (room.product && !choices.some(([key]) => room.product === key)) choices.push([room.product, "旧值，须重新选择：" + room.product]);
      parts.push(pick("product", "产品", [["", "不指定"], ...choices], room.product || ""));
    }
    return parts.join("");
  }
  function actions() {
    const drone = plan.drones, fia = plan.Fiammetta;
    const enabled = item => Boolean(item && item.enable !== false);
    const order = (field, item) => pick(field, "执行顺序", [["pre", "换班前"], ["post", "换班后"]], item.order || "pre");
    return `<p class="shiftWarn">操作可能消耗无人机或使用菲亚梅塔，即使目标设施未勾选也可能执行。请核对目标与顺序。</p>
      ${flag("drones", "使用无人机", enabled(drone))}
      ${enabled(drone) ? pick("droneRoom", "目标设施", [["", "请选择"], ["manufacture", "制造站"], ["trading", "贸易站"]], drone.room || "") +
        pick("droneIndex", "房间号（须已配置）", Array.from({length:9}, (_, i) => [i+1, `${i+1} 号`]), drone.index ?? 1) + order("droneOrder", drone) : ""}
      ${flag("Fiammetta", "使用菲亚梅塔", enabled(fia))}
      ${enabled(fia) ? input("fiaTarget", "目标干员", fia.target) + order("fiaOrder", fia) : ""}
      <p>关闭操作会保留已有目标但不执行。两项均在换班前时先使用无人机。</p>`;
  }
  return `<p>仅编辑预览支持的字段，最多 128 KiB。原资源不变；试算会将草稿发至当前控制台，确认应用后替换为私有内嵌排班。断线、重验权限或进入运行锁定会丢弃草稿。</p>
    ${pick("index", `编辑班次 · 共 ${d.plans.length} 班`, d.plans.map((_, i) => [i, shiftTitle(d.plans, i)]), d.index, true)}
    ${bar(button("add", "新增班次", d.plans.length >= 32), button("copy", "复制本班", d.plans.length >= 32), button("earlier", "前移", !d.index),
      button("later", "后移", !d.plans[d.index + 1]), button("remove", "删除本班", d.plans.length <= 1))}
    <p>新增班次把已勾选设施设为空列表。改顺序不改固定索引或轮换起点；复制会保留时段和额外操作。</p>
    <div class="draftTabs">${tabs.map(([id, text]) => `<button type="button" data-draft-tab="${id}" aria-pressed="${id === d.tab}">${text}</button>`).join("")}</div>
    <section class="draftPage" aria-label="本班设置">${({period:periods, rooms:roomEditor, groups:groupEditor, actions})[d.tab]()}</section>
    <p class="shiftWarn" role="status" id="shiftDraftError"></p>`;
}

function mountShiftDraft(host, d, invalidate) {
  function render(focus) {
    host.innerHTML = shiftDraftForm(d);
    const control = host.querySelector(focus);
    (control && !control.disabled ? control : host.querySelector(`[data-draft-tab="${d.tab}"]`)).focus();
  }
  host.onclick = event => {
    const button = event.target.closest("button");
    if (!button || button.disabled || !host.contains(button)) return;
    const {draftAction:action, draftTab:tab, pos} = button.dataset;
    if (["period", "rooms", "groups", "actions"].includes(tab)) {
      d.tab = tab;
      render(`[data-draft-tab="${tab}"]`);
      return;
    }
    const message = {remove:"删除当前班次？后面的班号会前移，固定索引和起点不变。", popRoom:"删除此设施最后一间的所有安排？",
      removeGroup:"删除此编组？请另行调整各房间对该组的引用。", unset:"撤去空列表后，核心可能自动换人。确定改为未配置？"}[action];
    if (message && !window.confirm(message)) return;
    try {
      if (!shiftDraftAction(d, action, Number(pos))) return;
      d.dirty = true;
      invalidate();
      const focus = {addGroup:'[data-draft-field="groupName"]', addRoom:'[data-draft-nav="room"]',
        addPeriod:`[data-draft-field="start"][data-pos="${d.plans[d.index].period?.length - 1}"]`};
      render(focus[action] || '[data-draft-nav="index"]');
    } catch (error) { host.querySelector("#shiftDraftError").textContent = error.message; }
  };
  host.oninput = host.onchange = event => {
    const el = event.target;
    if (!host.contains(el)) return;
    const {draftField:field, draftNav:nav, pos} = el.dataset;
    const choice = el.tagName === "SELECT" || el.type === "checkbox";
    if (choice && event.type !== "change") return;
    if (nav) {
      const index = Number(el.value), plan = d.plans[d.index];
      if (nav === "key" && shiftFacilities.has(el.value)) { d.key = el.value; d.room = 0; }
      else if (!Number.isInteger(index)) return;
      else if (nav === "index" && d.plans[index]) { d.index = index; d.room = d.group = 0; }
      else if (nav === "room" && plan.rooms[d.key]?.[index]) d.room = index;
      else if (nav === "group" && plan.groups?.[index]) d.group = index;
      else return;
      render(`[data-draft-nav="${nav}"]`);
      return;
    }
    if (!setShiftDraftField(d, field, el.type === "checkbox" ? el.checked : el.value, Number(pos))) return;
    d.dirty = true;
    invalidate();
    host.querySelector("#shiftDraftError").textContent = "";
    if (field === "name") host.querySelector('[data-draft-nav="index"]').options[d.index].textContent = shiftTitle(d.plans, d.index);
    if (field === "groupName") host.querySelector('[data-draft-nav="group"]').options[d.group].textContent = `${d.group + 1} · ${el.value || "未命名"}`;
    if (el.type === "checkbox") render(`[data-draft-field="${field}"]`);
  };
  render('[data-draft-nav="index"]');
}
