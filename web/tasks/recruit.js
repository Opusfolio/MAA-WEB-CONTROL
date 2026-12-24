const RECRUIT_STARS = [3, 4, 5, 6];

function recruitEnabled(flag) {
  // 不把损坏的字符串（例如 "false"）在收集时变成加急或高星确认。
  return flag === true || flag === 1;
}

// 与 mapper 一致：只有字段缺失时才推导；显式空列表不是默认值。
function recruitLevels(p) {
  const levels = (value, fallback) => {
    if (value === undefined) return fallback;
    if (!Array.isArray(value)) return [];
    const valid = value.filter(n => (typeof n === "string" || typeof n === "number") && /^0{0,9}[1-6]$/.test(String(n).trim()));
    return [...new Set(valid.map(Number))];
  };
  const confirm = levels(p.confirm, [6, 5, 4, 3].filter(n => recruitEnabled(p[`confirm_${n}`])));
  const select = levels(p.select, confirm.filter(n => n >= 4 && n <= 6));
  return { confirm, select };
}

function recruitLevelWarning({ confirm, select }) {
  const warnings = [];
  if (!RECRUIT_STARS.some(n => confirm.includes(n))) warnings.push("未开启 3–6 星自动确认。仅计算请用「公招计算」。");
  if (confirm.includes(6)) warnings.push("旧配置已开启 6 星自动确认，取消后无法重新开启。");
  if (confirm.includes(5)) warnings.push("已开启 5 星自动确认，请核对标签设置。");
  const empty = [4, 5, 6].filter(n => confirm.includes(n) && !select.includes(n));
  if (empty.length) warnings.push(`${empty.join("、")} 星会自动确认但不点标签，可能失去高星机会。`);
  return warnings.join(" ");
}

function renderRecruitGeneral(p) {
  const times = numberValue(p.max_times ?? p.times, 0);
  const expedite = recruitEnabled(p.expedite ?? p.auto_expedited);
  const levels = recruitLevels(p);
  const summary = list => list.length ? `${[...list].sort().join("、")} 星` : "无";
  return `
    <div class="maaParams wideForm recruitForm">
      <label class="recruitCount">每次执行最多招募
        <input id="paramRecruitTimes" type="number" min="0" max="9999" step="1" value="${times}" aria-describedby="recruitZeroWarning" /> 次
      </label>
      <p class="recruitWarning" id="recruitZeroWarning" role="status"${times === 0 ? "" : " hidden"}>0 次也可能领取已完成的招募，并非仅计算。只查组合请用「公招计算」。</p>
      ${checkRow("auto_expedited", "自动使用加急许可（保存到配置）", expedite)}
      <p class="recruitWarning" id="recruitExpediteWarning" role="alert"${expedite ? "" : " hidden"}><strong>加急许可消耗可能超过招募次数。</strong> 当前核心不按 expedite_times 限制用量。开启后须手动确认，不能由定时或远程直接运行。可在手动队列中临时关闭。</p>
      <div class="recruitSummary">自动确认：${summary(levels.confirm)}<br>点选标签：${summary(levels.select)}<br><span>在高级设置中调整星级、时限和标签。</span></div>
      <p class="recruitWarning">${recruitLevelWarning(levels)}</p>
    </div>`;
}

function recruitMinutes(p, star) {
  const value = p[`time${star}`] ?? p.recruitment_time?.[star] ?? 540;
  const clock = /^(\d{1,2}):([0-5]\d)$/.exec(String(value).trim());
  return clock ? Number(clock[1]) * 60 + Number(clock[2]) : numberValue(value, 540);
}

function recruitLevelRow(p, { confirm, select }, star) {
  const enabled = confirm.includes(star);
  const timeAttr = star > 4 ? "readonly" : `min="60" max="540" step="10"${enabled && recruitEnabled(p.set_time ?? true) ? "" : " disabled"}`;
  return `<tr>
    <th scope="row">${star} 星</th>
    <td><label><input id="confirm_${star}" type="checkbox" ${checked(enabled)}${star === 6 && !enabled ? " disabled" : ""} aria-label="自动确认 ${star} 星" /></label></td>
    <td><label><input id="select_${star}" type="checkbox" ${checked(select.includes(star))} aria-label="点选 ${star} 星标签" /></label></td>
    <td><input id="time${star}" type="number" value="${recruitMinutes(p, star)}" ${timeAttr} aria-label="${star} 星招募时限（分钟）" /></td>
  </tr>`;
}

function recruitTags(value) {
  const text = Array.isArray(value) ? value.join(";") : String(value ?? "");
  return [...new Set(text.split(/[;,；，\r\n]/).map(s => s.trim()).filter(Boolean))];
}

function collectRecruitTags(id) {
  const tags = recruitTags($(id).value);
  if (tags.length > 64 || tags.some(t => [...t].length > 64 || /[\p{C}\p{Z}]/u.test(t.replaceAll(" ", "")))) {
    throw new Error("公招每组至多 64 个词，各限 64 个可显示字符。");
  }
  return tags;
}

function recruitTagLists(p) {
  return {
    first: recruitTags(p.extra_tags ?? p.first_tags),
    preserve: recruitTags(p.preserve_tags ?? (recruitEnabled(p.skip_robot ?? p.reserve_level_1 ?? true) ? ["支援机械"] : []))
  };
}

function recruitTagOptions() {
  return dynamicOptions("recruit_tags", []).filter(t => typeof t?.value === "string" && t.value && typeof t.label === "string" && t.label);
}

function recruitTagWarning(kind, tags, options) {
  if (!options.length || !tags.length) return "";
  if (kind === "preserve") {
    return tags.some(tag => !options.some(o => o.value === tag)) ? "有保留词不在本服词库中，请核对标准中文全名。" : "";
  }
  if (options.some(o => tags.filter(tag => o.label.includes(tag)).length > 1)) return "多个首选片段命中同一标签，核心可能重复点击。";
  return tags.some(tag => !options.some(o => o.label.includes(tag))) ? "有首选片段未匹配本服标签，请核对语言和大小写。" : "";
}

function renderRecruitTags(kind, tags, options, escapeHtml) {
  const first = kind === "first";
  const title = first ? "3 星首选标签" : "保留槽位的标签";
  const id = first ? "paramExtraTags" : "paramPreserveTags";
  const picker = first ? "recruitFirstPicker" : "recruitPreservePicker";
  const note = first ? "按本服显示名匹配片段，区分大小写。3 星命中时即使未勾选点标签也会尝试点选，但不阻止刷新。"
    : "外服也用标准中文全名。命中任一项就保留槽位，不刷新也不招募。";
  const buttons = options.map(({ label, value }) => {
    const tag = first ? label : value;
    const name = first || label === value ? label : `${label} · ${value}`;
    return `<button type="button" data-recruit-action="${kind}" data-tag="${escapeHtml(tag)}" aria-pressed="${tags.includes(tag)}">${escapeHtml(name)}</button>`;
  }).join("");
  return `<div class="recruitTags">
    <div class="recruitTagTitle"><label for="${id}">${title}</label><button type="button" data-recruit-action="clear-${kind}" aria-label="清空${title}">清空</button></div>
    <input id="${id}" value="${escapeHtml(tags.join(first ? ";" : ","))}" placeholder="逗号或分号分隔，留空关闭" aria-describedby="${id}Note" />
    <p class="recruitNote" id="${id}Note">${note}</p>
    <p class="recruitWarning" id="${id}Warning" role="status">${recruitTagWarning(kind, tags, options)}</p>
    ${buttons ? `<details id="${picker}"><summary>从本服标签中选择</summary><div class="recruitChoices">${buttons}</div></details>`
      : '<p class="recruitNote">本服标签未加载，可手动填写。</p>'}
  </div>`;
}

function renderRecruitAdvanced(p, escapeHtml) {
  const levels = recruitLevels(p);
  const tags = recruitTagLists(p);
  const options = recruitTagOptions();
  return `
    <div class="maaParams wideForm recruitForm">
      <strong class="sectionTitle">星级与时限</strong>
      ${checkRow("set_time", "自动设置招募时限", recruitEnabled(p.set_time ?? true))}
      <table class="recruitStars" aria-label="按星级设置公招">
        <thead><tr><th>星级</th><th>自动确认</th><th>点标签</th><th>时限（分钟）</th></tr></thead>
        <tbody>${RECRUIT_STARS.map(n => recruitLevelRow(p, levels, n)).join("")}</tbody>
      </table>
      <p class="recruitWarning" id="recruitLevelWarning" role="status">${recruitLevelWarning(levels)}</p>
      <p class="recruitNote">自动确认会开始招募。4 星及以上默认随确认点标签，单独改过点标签后不再联动。6 星确认仅可取消。3、4 星时限为 60–540 分钟，每次 10 分钟；5、6 星只读。</p>
      <label class="recruitCount">3 星保留招聘许可
        <input id="paramPermitReserve" type="number" min="0" max="99999" step="1" value="${numberValue(p.level3_recruitment_permit_reserve, 0)}"${levels.confirm.includes(3) ? "" : " disabled"} /> 张
      </label>
      <p class="recruitNote">0 表示不保留。启用后，余量不高于此值或识别失败时跳过 3 星，不影响 4 星及以上。</p>
      <strong class="sectionTitle">刷新与选词</strong>
      ${checkRow("refresh", "自动刷新 3 星标签", recruitEnabled(p.refresh))}
      ${checkRow("force_refresh", "无招聘许可时继续尝试刷新", recruitEnabled(p.force_refresh ?? true), "", !recruitEnabled(p.refresh))}
      <label>额外标签策略<select id="paramRecruitStrategy">${selectOptions([
        { label: "默认（不选额外标签）", value: "0" },
        { label: "尽量选 3 个，即使可能冲突", value: "1" },
        { label: "尽量多选高星组合，即使可能冲突", value: "2" }
      ], p.extra_tags_mode ?? 0, escapeHtml)}</select></label>
      ${renderRecruitTags("first", tags.first, options, escapeHtml)}
      ${renderRecruitTags("preserve", tags.preserve, options, escapeHtml)}
      <strong class="sectionTitle">公招上报</strong>
      ${checkRow("report_to_penguin", "上报 PenguinStats", recruitEnabled(p.report_to_penguin))}
      <label>企鹅物流 ID（留空自动）<input id="paramRecruitPenguinId" value="${escapeHtml(p.penguin_id || "")}" /></label>
      ${checkRow("report_to_yituliu", "上报一图流", recruitEnabled(p.report_to_yituliu))}
      <label>一图流 ID（留空自动）<input id="paramRecruitYituliuId" value="${escapeHtml(p.yituliu_id || "")}" /></label>
      <label>上报服务器（不改变标签语言）<select id="paramRecruitServer">${selectOptions([
        { label: "官服 / B 服 (CN)", value: "CN" },
        { label: "国际服 (US)", value: "US" },
        { label: "日服 (JP)", value: "JP" },
        { label: "韩服 (KR)", value: "KR" }
      ], p.server || "CN", escapeHtml)}</select></label>
    </div>`;
}

function recruitInteger(id, name, min, max, step = 1) {
  const raw = valueOf(id, "");
  const value = Number(raw);
  if (!/^\d+$/.test(raw) || value < min || value > max || value % step) {
    throw new Error(`${name}请填写 ${min}–${max} 的整数${step === 1 ? "" : `，以 ${step} 分钟为单位`}。`);
  }
  return value;
}

function collectRecruitLevels(params, previous) {
  // 只改当前复选框对应的星级，保留旧文件中的其他项和顺序。
  for (const [kind, levels] of Object.entries(recruitLevels(previous))) {
    const visible = RECRUIT_STARS.filter(star => $(`${kind}_${star}`));
    if (!visible.length) continue;
    // 未单独编辑过“点标签”时，继续让 mapper 从确认项推导，不把默认值固化。
    if (kind === "select" && !Array.isArray(previous.select) &&
        visible.every(star => boolOf(`select_${star}`) === levels.includes(star))) continue;
    const next = new Set(levels);
    for (const star of visible) {
      const key = `${kind}_${star}`;
      const enabled = boolOf(key);
      if (key === "confirm_6" && enabled && !next.has(6)) throw new Error("不能开启 6 星自动确认。");
      if (enabled) next.add(star);
      else next.delete(star);
      if (kind === "confirm") params[key] = enabled;
    }
    params[kind] = [...next];
  }
}

function collectRecruitParams(previous = {}) {
  const params = {};
  if ($("paramRecruitTimes")) {
    params.max_times = recruitInteger("paramRecruitTimes", "招募次数", 0, 9999);
    if (Object.hasOwn(previous, "times")) params.times = params.max_times;
  }
  if ($("auto_expedited")) {
    params.auto_expedited = boolOf("auto_expedited");
    if (Object.hasOwn(previous, "expedite")) params.expedite = params.auto_expedited;
  }
  collectRecruitLevels(params, previous);
  for (const star of [3, 4]) {
    const key = `time${star}`;
    if (!$(key) || $(key).disabled) continue;
    const minutes = recruitInteger(key, `${star} 星招募时限`, 60, 540, 10);
    params[key] = `${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;
    if (previous.recruitment_time) {
      params.recruitment_time ??= { ...previous.recruitment_time };
      params.recruitment_time[star] = minutes;
    }
  }
  if ($("paramRecruitStrategy")) params.extra_tags_mode = recruitInteger("paramRecruitStrategy", "额外标签策略", 0, 2);
  if ($("paramExtraTags")) {
    const tags = collectRecruitTags("paramExtraTags");
    params.extra_tags = tags.join(";");
    if (Object.hasOwn(previous, "first_tags")) params.first_tags = tags;
  }
  if ($("paramPreserveTags")) params.preserve_tags = collectRecruitTags("paramPreserveTags");
  addBool(params, "set_time", "set_time");
  addBool(params, "refresh", "refresh");
  addBool(params, "force_refresh", "force_refresh");
  if ($("paramPermitReserve") && !$("paramPermitReserve").disabled) {
    params.level3_recruitment_permit_reserve = recruitInteger("paramPermitReserve", "3 星招聘许可保留数量", 0, 99999);
  }
  addBool(params, "report_to_penguin", "report_to_penguin");
  addValue(params, "penguin_id", "paramRecruitPenguinId", "");
  addBool(params, "report_to_yituliu", "report_to_yituliu");
  addValue(params, "yituliu_id", "paramRecruitYituliuId", "");
  addValue(params, "server", "paramRecruitServer", "CN");
  return params;
}

function syncRecruitForm(p) {
  if ($("recruitZeroWarning")) $("recruitZeroWarning").hidden = Number(p.max_times ?? p.times ?? 0) !== 0;
  if ($("recruitExpediteWarning")) $("recruitExpediteWarning").hidden = !recruitEnabled(p.expedite ?? p.auto_expedited);
  const levels = recruitLevels(p);
  if ($("recruitLevelWarning")) $("recruitLevelWarning").textContent = recruitLevelWarning(levels);
  if ($("confirm_6")) $("confirm_6").disabled = !levels.confirm.includes(6);
  if ($("force_refresh")) $("force_refresh").disabled = !recruitEnabled(p.refresh);
  if ($("paramPermitReserve")) $("paramPermitReserve").disabled = !levels.confirm.includes(3);
  for (const star of RECRUIT_STARS) {
    const field = $(`select_${star}`);
    if (field) field.checked = levels.select.includes(star);
  }
  for (const star of [3, 4]) {
    const time = $(`time${star}`);
    if (time) time.disabled = !recruitEnabled(p.set_time ?? true) || !levels.confirm.includes(star);
  }
  if (!$("paramExtraTags")) return;
  const tags = recruitTagLists(p);
  const options = recruitTagOptions();
  for (const [kind, id] of [["first", "paramExtraTags"], ["preserve", "paramPreserveTags"]]) {
    const input = $(id);
    if (input) input.value = tags[kind].join(kind === "first" ? ";" : ",");
    const warning = $(`${id}Warning`);
    if (warning) warning.textContent = recruitTagWarning(kind, tags[kind], options);
    document.querySelectorAll(`[data-recruit-action="${kind}"]`).forEach(button => {
      button.setAttribute("aria-pressed", String(tags[kind].includes(button.dataset.tag)));
    });
  }
}

function editRecruit(button) {
  if (button.disabled || button.isConnected === false || isProfileEditingLocked() || selectedTask()?.type !== "Recruit") return;
  const { recruitAction: action, tag } = button.dataset;
  if (!["first", "preserve", "clear-first", "clear-preserve"].includes(action)) return;
  const first = action.endsWith("first");
  const input = $(first ? "paramExtraTags" : "paramPreserveTags");
  if (!input || input.disabled) return;
  const tags = new Set(recruitTags(input.value));
  if (action.startsWith("clear-")) tags.clear();
  else if (!tags.delete(tag)) tags.add(tag);
  input.value = [...tags].join(first ? ";" : ",");
  input.dispatchEvent(new Event("change", { bubbles: true }));
}
