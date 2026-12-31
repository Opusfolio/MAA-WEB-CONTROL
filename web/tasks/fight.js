const FIGHT_DROP_LIMIT = 100;
const FIGHT_WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"];

function fightDropEntries(p) {
  if (p.drops && typeof p.drops === "object" && !Array.isArray(p.drops)) return Object.entries(p.drops);
  const legacy = Array.isArray(p.drop) ? p.drop : [p.drop];
  return legacy.map(item => {
    const id = normalizeDropValue(item?.item_id ?? item?.name ?? item);
    const count = typeof item === "object" ? item?.count ?? item?.quantity ?? 1 : p.drop_count ?? p.drop_quantity ?? 1;
    return [id, count];
  }).filter(([id]) => id);
}

function fightDropRow(id, count, escapeHtml) {
  const options = dropOptions();
  const field = options.some(item => normalizeOption(item).value)
    ? `<select aria-label="材料" data-drop-id class="stagePlanSelect">${selectOptions(options, id, escapeHtml)}</select>`
    : `<input aria-label="材料 ID" data-drop-id class="stagePlanSelect" placeholder="材料 ID" inputmode="numeric" value="${escapeHtml(id)}" />`;
  return `<div class="stagePlanItem" data-drop-row>
    <div class="toggleRow">${field}
      <input type="number" data-drop-count aria-label="目标掉落数量" class="shortInput" min="1" max="999999" step="1" value="${escapeHtml(count)}" />
    </div>
    <button class="stageRemoveButton" type="button" data-drop-action="remove" aria-label="删除材料目标">×</button>
    ${typeof fightStockMarkup === "function" ? fightStockMarkup() : ""}
  </div>`;
}

function renderFightDrops(p, escapeHtml) {
  const entries = fightDropEntries(p);
  const enabled = p.use_drops ?? (p.drops && entries.length > 0);
  const missing = enabled && !entries.length;
  if (!entries.length) entries.push(["", 1]);
  return `<div class="paramRow">
    <label class="checkLabel"><input id="paramUseDrops" type="checkbox" ${checked(enabled)} />指定材料${hint(FIGHT_TOOLTIPS.drops, escapeHtml)}</label>
    <button type="button" class="addStageButton" data-drop-action="add">添加材料</button>
  </div>
  <div class="stagePlanList" id="fightDrops">${entries.map(([id, n]) => fightDropRow(id, n, escapeHtml)).join("")}</div>
  <div class="subLine">任一材料达到目标即停止；取消勾选保留列表。
    <span class="paramRequiredHint" id="fightDropWarning" role="alert"${missing ? "" : " hidden"}>请先指定至少一种材料。</span>
  </div>`;
}

function collectFightDrops(previous, params) {
  const list = $("fightDrops");
  if (!list) return; // 高级面板没有材料字段，不能清空普通面板的目标。
  const rows = [...list.querySelectorAll("[data-drop-row]")];
  if (rows.length > FIGHT_DROP_LIMIT) throw new Error(`最多指定 ${FIGHT_DROP_LIMIT} 种材料。`);
  const entries = rows.map(row => [
    row.querySelector("[data-drop-id]").value.trim(), Number(row.querySelector("[data-drop-count]").value)
  ]).filter(([id]) => id);
  const warning = $("fightDropWarning");
  if (warning) warning.hidden = !params.use_drops || entries.length > 0;
  // 资源未加载时不能把旧档中无法识别的材料名当成 ID，或悄悄清掉它。
  if (entries.some(([id]) => !/^\d+$/.test(id))) {
    const original = fightDropEntries(previous || {});
    if (entries.length === original.length && entries.every(([id, n], i) => id === original[i][0] && n === Number(original[i][1]))) return;
    throw new Error("材料名未能匹配当前区服的资源，请重新选择材料或填写数字 ID。");
  }
  const drops = {};
  for (const [id, count] of entries) {
    if (Object.hasOwn(drops, id)) throw new Error(`材料 ${id} 已指定，请勿重复添加。`);
    if (!Number.isInteger(count) || count < 1 || count > 999999) throw new Error("材料数量须为 1–999999 的整数。");
    drops[id] = count;
  }
  params.drops = drops;
}

function editFightDrops(button) {
  const list = $("fightDrops");
  if (!list) return;
  if (button.dataset.dropAction === "add") {
    if (list.childElementCount >= FIGHT_DROP_LIMIT) return showError(new Error(`最多指定 ${FIGHT_DROP_LIMIT} 种材料。`));
    list.insertAdjacentHTML("beforeend", fightDropRow("", 1, escapeHtmlFallback));
    list.lastElementChild.querySelector("[data-drop-id]").focus();
  } else if (button.dataset.dropAction === "remove") {
    button.closest("[data-drop-row]").remove();
    collectTaskForm();
    scheduleSave();
  }
}

function fightReopenNote(p) {
  const week = p.weekly_schedule && p.weekly_plan ? Object.values(p.weekly_plan).flat() : [];
  const codes = [...stagePlanOf(p), ...week, p.custom_annihilation ? p.annihilation_stage : ""]
    .filter(code => typeof code === "string").map(code => code.trim()).filter(code => /^SSReopen/i.test(code));
  if (!codes.length && !p.custom_stage_code) return "";
  const invalid = codes.some(code => !/^SSReopen-[A-Za-z]{2}$/.test(code));
  return `<p class="formNote">${invalid ? '<strong class="redText">复刻关卡格式有误。</strong>' : ""}SSReopen-XX 需填写两个字母，例如 SSReopen-IC。连续代理复刻普通关，<strong>无固定关数上限，不受普通指定次数限制</strong>。按 TilePack 查找连续关卡，缺少关卡数据时最多尝试 12 关。可能用尽理智和已允许使用的理智药、源石。</p>`;
}

function fightPlanPreviewControls() {
  return `<div class="fightPlanPreview">
    <button type="button" data-fight-preview>预览七天选关与临期药</button>
    <div id="fightPlanResult" role="status"></div>
  </div>`;
}

function fightPlanBody(p) {
  const input = {client_type: canonicalClientType(state.profile?.adb?.client_type || activeClientType())};
  for (const key of ["stage", "stage_plan", "use_alternate_stage", "weekly_schedule", "weekly_plan",
                     "custom_annihilation", "annihilation_stage", "has_times_limited", "times",
                     "use_expiring_medicine", "medicine_expire_hours", "medicine_expire_days", "use_activity_expire"]) {
    if (Object.hasOwn(p, key)) input[key] = p[key];
  }
  return JSON.stringify(input);
}

let fightPlanGeneration = 0;

function clearFightPlan() {
  fightPlanGeneration++;
  const output = $("fightPlanResult");
  if (output) output.textContent = "";
}

async function previewFightPlan() {
  const task = selectedTask(), output = $("fightPlanResult");
  if (!output || task?.type !== "Fight") return;
  const generation = ++fightPlanGeneration;
  if (taskFormRejected || taskFormValues() !== lastTaskForm) {
    output.textContent = "请先完成表单修改并修正无效输入。";
    return;
  }
  const body = fightPlanBody(task.params);
  const current = () => generation === fightPlanGeneration && output === $("fightPlanResult") &&
    task === selectedTask() && body === fightPlanBody(task.params);
  output.textContent = "正在按区服日历选关…";
  try {
    const plan = await api("/api/fight/stage-preview", {method:"POST", body, cache:"no-store", redirect:"error"});
    if (!current()) return;
    if (plan.client_type !== JSON.parse(body).client_type) throw Error("预览区服不符");
    const showMedicine = task.params.use_activity_expire ||
      (task.params.use_expiring_medicine ?? task.params.medicine_expire_days > 0);
    const lines = plan.rows.map(({day, weekday, stage, detail, medicine_expire_days: days}) => {
      const item = `${day.slice(5)} ${FIGHT_WEEKDAYS[weekday]} · ${stage ?? "跳过"}${detail ? "（" + detail + "）" : ""}`;
      if (!stage || !showMedicine) return item;
      return item + (days > 0 ? ` · 临期药 ${days} 天` : " · 不用临期药");
    });
    if (plan.rows.some(row => row.medicine_expire_days > 0)) {
      lines.push("临期药按期限使用，不受普通药剂数量限制。");
    }
    refreshActivityExpiry($("taskEditor"), plan);
    output.textContent = [`${plan.client_type} · 每个游戏日按区服时间 ${plan.local_time} 试算`,
      ...lines, "仅试算本任务，不检查启用状态或安排执行。"].join("\n");
  } catch {
    if (current()) output.textContent = "无法预览，请检查关卡、次数、周计划和临期药设置，或稍后重试。";
  }
}

function renderFightGeneral(p, escapeHtml) {
  const stagePlan = fightStageCandidates(p);
  const useAlternate = p.use_alternate_stage === true || stagePlan.length > 1;
  const addButton = `<button class="addStageButton" type="button" data-stage-action="add" title="添加候选关卡" aria-label="添加候选关卡">添加候选</button>
    <button class="addStageButton" type="button" data-stage-action="fallback" title="添加当前/上次关卡兜底" aria-label="添加当前/上次关卡兜底">当前/上次兜底</button>`;
  const limited = p.has_times_limited ?? (p.times != null && ![99999, 2147483647].includes(Number(p.times)));
  return `
    <div class="maaParams fightForm">
      ${checkNumberRow("use_medicine", `使用药剂${hint(FIGHT_TOOLTIPS.onceAsNull, escapeHtml)}`, "paramMedicine", p.use_medicine ?? (p.medicine > 0), p.medicine, 0)}
      ${checkNumberRow("use_stone", `使用源石*${hint(FIGHT_TOOLTIPS.once, escapeHtml)}`, "paramStone", p.use_stone ?? (p.stone > 0), p.stone, 0)}
      ${checkNumberRow("has_times_limited", `指定次数${hint(FIGHT_TOOLTIPS.onceAsNull, escapeHtml)}`, "paramTimes", limited, p.times, 6)}
      ${renderFightDrops(p, escapeHtml)}
      ${p.hide_series === true && validFightSeries(p.series ?? 0) ? "" : `
      <div class="paramRow"><span>代理倍率${hint(FIGHT_TOOLTIPS.series, escapeHtml)}</span><select id="paramSeries">${seriesOptions(p.series, escapeHtml)}</select></div>`}
      ${validFightSeries(p.series ?? 0) ? "" : `<p id="fightSeriesWarning" class="formNote" role="alert">原代理倍率不适用于当前资源，请重新选择（最高 ${fightSeriesMax()} 倍）。</p>`}
      <div id="fightSeriesAdvice">${typeof fightSeriesAdvice === "function" ? fightSeriesAdvice(p) : ""}</div>
      <div class="stageBlock fightStageBlock">
        <div class="stageLabel"><span>${useAlternate ? "候选关卡" : "关卡指定"}</span>${addButton}</div>
        <div id="fightStageList" class="stagePlanList ${useAlternate ? "bordered" : ""}">
          ${stagePlan.map((stage, index) => stageSelect(stage, index, p, escapeHtml, stagePlan.length)).join("")}
        </div>
        <div id="fightStageAdvice" aria-live="polite">${fightStageAdvice(p)}</div>
      </div>
      ${p.use_activity_expire === true ? activityExpiryHint(escapeHtml) : ""}
      ${fightPlanPreviewControls()}
      <div id="fightReopenNote">${fightReopenNote(p)}</div>
    </div>
  `;
}

function fightWeekText(stages) {
  return Array.isArray(stages) ? stages.map(stage => stage === "" ? "当前/上次" : savedSupplyDisplay(stage)).join(";") : "";
}

function regularWeekText(p) {
  return fightWeekText(stagePlanOf(p).map(stage => stage === "CurrentStage" ? "" : stage));
}

function syncFightWeek(p) {
  if (!$("fightWeek0")) return;
  const regular = regularWeekText(p);
  FIGHT_WEEKDAYS.forEach((day, i) => {
    const input = $(`fightWeek${i}`), button = $(`fightFollow${i}`);
    if (!input || !button) return;
    const follow = p.weekly_plan?.[i] === FOLLOW_REGULAR;
    input.readOnly = follow;
    if (follow) input.value = regular;
    input.placeholder = follow ? "常规为空，跳过" : "如 CE-6;1-7";
    button.textContent = follow ? "转为固定" : "跟随常规";
    button.setAttribute("aria-label", day + button.textContent);
  });
}

function renderFightWeek(p, escapeHtml) {
  return `${checkRow("weekly_schedule", "启用本任务周计划", p.weekly_schedule)}
    <p class="formNote">区服每日 04:00 换日。未勾选或留空则跳过。用分号分隔固定候选，按顺序取首个开放关卡。填「当前/上次」使用当前关卡。</p>
    <p class="formNote">可指定 CE、LS 的 1–6 关或 AP、CA、SK 的 1–5 关，如 CE-5。新填 CE 与 CE-AUTO 都选最高可代理关。旧简称按原编号显示，如 CE-6。新导航需要 MaaCore v6.24.0 及对应资源。</p>
    <p class="formNote">「跟随常规」会随常规候选和备选开关变化，常规列表为空则跳过。「转为固定」和「全周套用」只复制当前内容。</p>
    <button type="button" data-fight-week="apply">全周套用常规关卡</button>
    ${FIGHT_WEEKDAYS.map((day, i) => {
      const follow = p.weekly_plan?.[i] === FOLLOW_REGULAR;
      const text = follow ? regularWeekText(p) : fightWeekText(p.weekly_plan?.[i]);
      const action = follow ? "转为固定" : "跟随常规";
      return `<div class="toggleRow fightWeekRow">
        <label class="inlineCheck"><input type="checkbox" id="fightDay${i}" data-fight-day="${i}" ${checked(follow || text)} /><span>${day}</span></label>
        <input id="fightWeek${i}" data-fight-stages="${i}" aria-label="${day}候选关卡" value="${escapeHtml(text)}" ${follow ? 'readonly placeholder="常规为空，跳过"' : 'placeholder="如 CE-6;1-7"'} />
        <button type="button" id="fightFollow${i}" data-fight-week="follow" data-weekday="${i}" aria-label="${day}${action}">${action}</button>
      </div>`;
    }).join("")}
    <div id="fightReopenNote">${fightReopenNote(p)}</div>`;
}

function updateFightWeek(target) {
  const p = selectedTask()?.params || {};
  const current = regularWeekText(p);
  if (target.dataset.fightWeek === "follow") {
    const i = target.dataset.weekday;
    const input = $(`fightWeek${i}`), day = $(`fightDay${i}`);
    if (!input || !day) return false;
    if (!input.readOnly && day.checked && input.value.trim() && input.value !== current &&
        !window.confirm(`用常规候选替换${FIGHT_WEEKDAYS[i]}的固定关卡并随常规修改？`)) return false;
    input.readOnly = !input.readOnly;
    input.value = current;
    day.checked = input.readOnly || Boolean(current);
    return true;
  }
  if (target.dataset.fightWeek === "apply") {
    if (!current.length) throw new Error("常规计划为空，未改动周计划。请先添加关卡。");
    if (Object.values(p.weekly_plan || {}).includes(FOLLOW_REGULAR) &&
        !window.confirm("将全周七天都设为固定候选？已跟随常规的日期也会改为固定。")) return false;
    FIGHT_WEEKDAYS.forEach((_, i) => {
      $(`fightDay${i}`).checked = true;
      $(`fightWeek${i}`).readOnly = false;
      $(`fightWeek${i}`).value = current;
    });
  } else if (target.dataset.fightDay !== undefined) {
    const input = $(`fightWeek${target.dataset.fightDay}`);
    if (target.checked && !input.value.trim()) input.value = current;
  } else if (target.dataset.fightStages !== undefined) {
    $(`fightDay${target.dataset.fightStages}`).checked = Boolean(target.value.trim());
  }
}

function collectFightWeek(previous) {
  return Object.fromEntries(FIGHT_WEEKDAYS.map((_, i) => {
    if ($(`fightDay${i}`)?.checked === false) return [i, []];
    if ($(`fightWeek${i}`)?.readOnly) return [i, FOLLOW_REGULAR];
    const text = valueOf(`fightWeek${i}`, "");
    const stages = text.split(/[;；\n]/).map(value => value.trim()).filter(Boolean);
    if (text && !stages.length) throw new Error(`${FIGHT_WEEKDAYS[i]}请用分号分隔关卡，留空跳过。`);
    stages.forEach(fightStageInputValue);
    const saved = previous?.weekly_plan?.[i];
    return [i, stages.map((stage, j) => {
      const old = Array.isArray(saved) ? saved[j] : undefined;
      if (supplyAbbreviation(old) && savedSupplyDisplay(old) === stage) return old;
      return stage === "当前/上次" ? "" : newSupplyCode(stage);
    })];
  }));
}

function renderRemainingSanity(escapeHtml) {
  const tasks = typeof state !== "undefined" ? state.profile?.tasks : null;
  if (!tasks) return "";
  if (isRemainingSanityTask(tasks[state.selectedTask])) {
    return '<p class="formNote">当前是独立的剩余理智任务。请在常规设置选择关卡，按需勾选本任务。</p>';
  }
  const links = tasks.flatMap((task, i) => isRemainingSanityTask(task)
    ? [`<button type="button" data-remaining-id="${escapeHtml(task.id)}">打开第 ${i + 1} 项 · ${escapeHtml(task.name || "剩余理智")}（${task.enabled ? "已启用" : "停用"}）</button>`] : []);
  return `<div class="remainingLinks">
    <p class="formNote">剩余理智是独立的作战任务，按队列顺序执行。关卡、药剂和源石设置相互独立。</p>
    ${links.join("") || '<button type="button" data-remaining-id="">新增剩余理智任务（停用）</button>'}
  </div>`;
}

function renderFightAdvanced(p, escapeHtml) {
  const expireHours = p.medicine_expire_days > 0 ? `${p.medicine_expire_days * 24}h` : (p.medicine_expire_hours || "48h");
  return `
    <div class="maaParams wideForm">
      ${checkRow("custom_annihilation", "自定义剿灭关卡", p.custom_annihilation)}
      <div class="subLine"><span>剿灭子关卡</span><select id="paramAnnihilationStage">${selectOptions([
        { label: "当期剿灭", value: "Annihilation" },
        { label: "切尔诺伯格", value: "Chernobog@Annihilation" },
        { label: "龙门外环", value: "LungmenOutskirts@Annihilation" },
        { label: "龙门市区", value: "LungmenDowntown@Annihilation" }
      ], p.annihilation_stage || "Annihilation", escapeHtml)}</select></div>
      ${checkRow("dr_grandet", `饿朗台模式${hint("仅在已允许使用源石时生效。碎石前等待下一点理智恢复，不会自动启用源石。", escapeHtml)}`, (p.DrGrandet ?? p.dr_grandet) === true)}
      ${checkRow("use_expiring_medicine", "无限吃 N 小时内过期的理智药", p.use_expiring_medicine ?? (p.medicine_expire_days > 0))}
      <div class="subLine">└ <select id="paramMedicineExpireHours">${selectOptions(MEDICINE_EXPIRE_OPTIONS, expireHours, escapeHtml)}</select></div>
      ${checkRow("use_activity_expire", `活动结束前 48 小时使用当周过期的理智药${hint("此开关独立生效。与普通临期药同时开启时，取两者中较长的有效期限。", escapeHtml)}`, p.use_activity_expire)}
      ${activityExpiryHint(escapeHtml)}
      ${checkRow("hide_series", `隐藏代理倍率${hint("沿用已设置的倍率。超出当前资源上限时仍会显示倍率供修正。", escapeHtml)}`, p.hide_series === true)}
      ${checkRow("report_to_penguin", "上报 PenguinStats 掉落数据", p.report_to_penguin === true || p.report_to_penguin === 1)}
      <div class="subLine"><span>企鹅物流 ID（留空自动）</span><input id="paramPenguinId" class="wideInput" value="${escapeHtml(p.penguin_id || "")}" /></div>
      ${checkRow("report_to_yituliu", "上报一图流", p.report_to_yituliu === true || p.report_to_yituliu === 1)}
      <div class="subLine"><span>一图流 ID（留空自动）</span><input id="paramYituliuId" class="wideInput" value="${escapeHtml(p.yituliu_id || "")}" /></div>
      ${checkRow("custom_stage_code", `手动输入关卡名${hint(FIGHT_TOOLTIPS.customStage, escapeHtml)}`, p.custom_stage_code)}
      <p class="formNote">已结束的活动关卡会保留在常规候选中。可在常规设置逐项重置为当前/上次，固定周计划和手动输入关卡需自行修改。</p>
      ${checkRow("use_alternate_stage", "使用备选关卡", p.use_alternate_stage ?? (p.stage_plan?.length > 1))}
      ${checkRow("hide_unavailable_stage", `下拉框中隐藏当日不开关卡${hint("按当前服务器 04:00 换日。可取消勾选来预排轮换关卡，已选项会保留，执行时仍跳过未开放关卡。", escapeHtml)}`, p.hide_unavailable_stage !== false)}
      ${renderFightWeek(p, escapeHtml)}
      ${fightPlanPreviewControls()}
      <strong class="sectionTitle">以下选项为多任务共用</strong>
      ${checkRow("auto_restart", `游戏掉线时自动重连${hint("对应 MaaCore Fight.client_type：开启后掉线会自动重启客户端并继续作战。", escapeHtml)}`, p.auto_restart ?? true)}
      ${renderRemainingSanity(escapeHtml)}
      <span>服务器${hint("用于上报数据时区分服务器，默认 CN（官服/B服）", escapeHtml)}</span><select id="paramFightServer">${selectOptions([
        { label: "官服 (CN)", value: "CN" },
        { label: "国际服 (US)", value: "US" },
        { label: "日服 (JP)", value: "JP" },
        { label: "韩服 (KR)", value: "KR" }
      ], p.server || "CN", escapeHtml)}</select>
    </div>
  `;
}

function collectFightParams(previous) {
  const params = {};
  addNumber(params, "medicine", "paramMedicine", 0);
  addNumber(params, "stone", "paramStone", 0);
  addNumber(params, "times", "paramTimes", 6);
  if ($("paramSeries")) {
    const value = valueOf("paramSeries", "");
    if (validFightSeries(value)) params.series = Number(value);
    else if (value || validFightSeries(previous?.series ?? 0)) throw new Error(`代理倍率须为 -1 至 ${fightSeriesMax()} 的整数。`);
    // 已保存的超限倍率保持原值，等待明确选择；不能在切服时偷偷换成 AUTO。
  }
  addBool(params, "use_medicine", "use_medicine");
  addBool(params, "use_stone", "use_stone");
  addBool(params, "has_times_limited", "has_times_limited");
  if (params.has_times_limited && $("paramTimes") && (!/^\d+$/.test($("paramTimes").value) || !Number.isInteger(params.times) || params.times < 0 || params.times > 2147483647)) {
    throw new Error("指定作战次数须为非负整数，填 0 跳过。需要不限次数请取消勾选。");
  }
  addBool(params, "use_drops", "paramUseDrops");
  collectFightDrops(previous, params);
  // 下拉框用 CurrentStage 表示「当前/上次」；新配置存空串，旧配置保留原有别名。
  const stagePlan = collectFightStageValues(previous, valuesByName("paramStagePlan"));
  if (stagePlan.length) {
    params.stage_plan = stagePlan;
    params.stage = stagePlan[0];
  }

  addBool(params, "custom_annihilation", "custom_annihilation");
  addValue(params, "annihilation_stage", "paramAnnihilationStage", "Annihilation");
  if (previous && Object.hasOwn(previous, "DrGrandet")) {
    addBool(params, "DrGrandet", "dr_grandet");
    if (Object.hasOwn(previous, "dr_grandet")) addBool(params, "dr_grandet", "dr_grandet");
  } else {
    addBool(params, "dr_grandet", "dr_grandet");
  }
  addBool(params, "hide_series", "hide_series");
  addBool(params, "hide_unavailable_stage", "hide_unavailable_stage");
  addBool(params, "use_expiring_medicine", "use_expiring_medicine");
  addBool(params, "use_activity_expire", "use_activity_expire");
  addValue(params, "medicine_expire_hours", "paramMedicineExpireHours", "48h");
  // 导入的 Core 配置可能直接指定天数；后端优先读天数，不能让旧值覆盖用户新选的时限。
  if (previous?.medicine_expire_days != null && params.medicine_expire_hours && params.use_expiring_medicine) {
    params.medicine_expire_days = Number.parseInt(params.medicine_expire_hours, 10) / 24;
  }
  addBool(params, "report_to_penguin", "report_to_penguin");
  addValue(params, "penguin_id", "paramPenguinId", "");
  addBool(params, "report_to_yituliu", "report_to_yituliu");
  addValue(params, "yituliu_id", "paramYituliuId", "");
  addBool(params, "custom_stage_code", "custom_stage_code");
  addBool(params, "use_alternate_stage", "use_alternate_stage");
  addBool(params, "auto_restart", "auto_restart");
  addBool(params, "weekly_schedule", "weekly_schedule");
  if ($("fightWeek0")) params.weekly_plan = collectFightWeek(previous);
  addValue(params, "server", "paramFightServer", "CN");
  // MaaCore 用 Fight.client_type 是否为空来开关「掉线自动重连」（integration.md:176）。
  if ($("auto_restart")) params.client_type = boolOf("auto_restart") ? activeClientType() : "";
  return params;
}
