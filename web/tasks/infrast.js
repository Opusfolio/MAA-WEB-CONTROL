function renderInfrastGeneral(p, escapeHtml = escapeHtmlFallback) {
  const facilities = p.facilities || allFacilities();
  const mode = Number(p.mode) === 10000 ? "自定义基建配置" : Number(p.mode) === 20000 ? "队列轮换" : p.mode;
  return `
    <div class="maaParams wideForm infrastForm">
      <span>基建模式</span><select id="paramInfrastMode">${selectOptions(INFRAST_MODES, mode || "常规模式", escapeHtml)}</select>
      <span>无人机用途</span><select id="paramDrone">${selectOptions(DRONE_OPTIONS, p.drone || "贸易站-龙门币", escapeHtml)}</select>
      <span class="centerText">基建工作心情阈值: ${numberValue(p.mood, 30)}% ${hint("若启用自定义换班，该字段仅针对 autofill 和使用干员编组的房间有效", escapeHtml)}</span>
      <input id="paramMood" type="range" min="0" max="100" value="${numberValue(p.mood, 30)}" />
      <div class="facilityBox">${allFacilities().map((name) => checkRow(`facility-${name}`, name, facilities.includes(name))).join("")}</div>
      <div class="twoButtons"><button type="button" data-facility-action="all">全选</button><button type="button" data-facility-action="none">清空</button></div>
    </div>
  `;
}

function renderInfrastAdvanced(p) {
  const customVisible = p.mode === "自定义基建配置" || Number(p.mode) === 10000;
  const rotationVisible = p.mode === "队列轮换" || Number(p.mode) === 20000;
  const weekdays = Array.isArray(p.weekdays) ? p.weekdays : [0, 1, 2, 3, 4, 5, 6];
  return `
    <div class="maaParams wideForm">
      ${checkRow("infrastWeeklySchedule", "启用基建周计划（按区服 04:00 换日）", p.weekly_schedule)}
      <div class="facilityBox">${[..."一二三四五六日"].map((day, i) => checkRow(`infrastWeek${i}`, `周${day}`, weekdays.includes(i))).join("")}</div>
      <p class="formNote">仅影响这项基建任务。启用后只在勾选的游戏日执行，全不选则跳过。</p>
      ${customVisible ? renderInfrastFilePicker(p) : ""}
      ${rotationVisible ? '<p class="formNote">此模式使用核心的队列轮换。要按文件轮换排班，请改选「自定义基建配置」。</p>' : ""}
      ${checkRow("dorm_trust", "宿舍空余位置蹭信赖", p.dorm_trust)}
      ${checkRow("skip_entered", "不将已进驻的干员放入宿舍", p.skip_entered ?? true)}
      ${checkRow("stone_fragment", "源石碎片自动补货", p.stone_fragment ?? true)}
      ${checkRow("collect_credit", "会客室信息板收取信用", p.collect_credit ?? true)}
      ${checkRow("clue_exchange", "进行线索交流", p.clue_exchange ?? true)}
      ${checkRow("send_clue", "赠送线索", p.send_clue ?? true)}
      ${checkRow("continue_training", "训练完成后继续尝试专精当前技能", p.continue_training)}
      ${!customVisible && !rotationVisible ? `
      <strong class="sectionTitle">常规模式组合</strong>
      ${checkRow("fiammetta_recovery_enabled", "使用菲亚梅塔恢复心情", p.fiammetta_recovery_enabled)}
      <label>恢复候选（最多三名，逗号分隔）<input id="paramFiammettaTargets" value="${escapeHtmlFallback((p.fiammetta_targets || ["清流", "可露希尔", "但书"]).join(","))}" /></label>
      <p class="formNote">支持：清流、可露希尔、但书、巫恋、龙舌兰、歌蕾蒂娅、琴柳、承曦格雷伊、温蒂、槐琥、至简、旅骨。按心情和可用性选择。</p>
      ${checkRow("use_pinus_sylvestris", "红松骑士团", p.use_pinus_sylvestris)}
      ${checkRow("use_perception_information", "感知信息（优先于人间烟火）", p.use_perception_information)}
      ${checkRow("use_worldly_plight", "人间烟火", p.use_worldly_plight)}
      ${checkRow("use_abyssal_hunter", "深海猎人（不与红松同时参与）", p.use_abyssal_hunter)}` : ""}
    </div>
  `;
}

function onInfrastFileSelect(select) {
  const input = $("paramInfrastFilename");
  if (input && select.value) input.value = select.value;
}

function collectInfrastParams() {
  const params = {};
  addValue(params, "mode", "paramInfrastMode", "常规模式");
  addValue(params, "drone", "paramDrone", "贸易站-龙门币");
  addNumber(params, "mood", "paramMood", 30);
  if ($("facility-制造站")) {
    params.facilities = allFacilities().filter((name) => boolOf(`facility-${name}`));
  }
  addBool(params, "dorm_trust", "dorm_trust");
  addBool(params, "skip_entered", "skip_entered");
  addBool(params, "stone_fragment", "stone_fragment");
  addBool(params, "collect_credit", "collect_credit");
  addBool(params, "clue_exchange", "clue_exchange");
  addBool(params, "send_clue", "send_clue");
  addBool(params, "continue_training", "continue_training");
  for (const key of ["fiammetta_recovery_enabled", "use_pinus_sylvestris", "use_perception_information", "use_worldly_plight", "use_abyssal_hunter"]) addBool(params, key, key);
  addList(params, "fiammetta_targets", "paramFiammettaTargets");
  addValue(params, "filename", "paramInfrastFilename", "");
  addValue(params, "plan_mode", "paramInfrastPlanMode", "fixed");
  addNumber(params, "plan_index", "paramInfrastPlanIndex", 0);
  addBool(params, "weekly_schedule", "infrastWeeklySchedule");
  if ($("infrastWeek0")) {
    params.weekdays = [0, 1, 2, 3, 4, 5, 6].filter((day) => boolOf(`infrastWeek${day}`));
  }
  return params;
}


// /api/options 已经返回 resource/custom_infrast 下的全部方案文件，不该让用户手敲路径。
function renderInfrastFilePicker(p) {
  const current = String(p.filename || p.custom_infrast_file || "");
  const files = activeClientOptions()?.infrast?.custom_files || UI_OPTIONS?.infrast?.custom_files || [];
  const options = [{ label: "（手动填写路径）", value: "" }, ...files.map(normalizeOption)];
  const known = !current || options.some((option) => String(option.value) === current);
  const modes = [
    { label: "固定计划", value: "fixed" },
    { label: "成功后轮换", value: "rotate" },
    { label: "按文件时段", value: "period" }
  ];
  return `<span>自定义基建文件</span>
    <select id="paramInfrastFileSelect">${selectOptions(options, known ? current : "", escapeHtmlFallback)}</select>
    <input class="wideInput" id="paramInfrastFilename" value="${escapeHtmlFallback(current)}" placeholder="resource/custom_infrast 下的相对路径" />
    <span>排班方式</span><select id="paramInfrastPlanMode">${selectOptions(modes, p.plan_mode || "fixed", escapeHtmlFallback)}</select>
    <span>固定索引 / 初始索引</span><input id="paramInfrastPlanIndex" type="number" min="0" value="${numberValue(p.plan_index, 0)}" />
    <p class="formNote">索引从 0 开始。轮换只在基建成功后推进，同一配置、任务和文件会接续上次进度。</p>
    <p class="formNote">按时段时忽略索引，按服务器本地时间匹配计划中的 period（含开始、不含结束，支持跨午夜）。无匹配或多个计划重叠会报错。</p>`;
}
