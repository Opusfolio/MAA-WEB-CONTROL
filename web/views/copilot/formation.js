// Extra operators are stored as the original editable string for compatibility.
// A missing skill is game default (0); an invalid one must not become skill 1.
function copilotName(name) {
  const value = String(name ?? "").trim();
  if (!value || [...value].length > 64 || /[,;，；\p{Cc}\p{Cf}\p{Cs}]/u.test(value)) throw Error("请检查干员名（1–64 字，不能含分隔符或隐藏字符）。");
  return value;
}

function copilotNumber(value, min, max, label) {
  const number = Number(value);
  if (!/^(0|[1-9][0-9]*)$/.test(String(value)) || !Number.isInteger(number) || number < min || number > max) {
    throw Error(`${label}须是 ${min} 至 ${max} 的整数。`);
  }
  return number;
}

function parseUserAdditional(text) {
  const seen = new Set(), result = [];
  for (const part of String(text || "").split(/[;；\r\n]/)) {
    if (!part.trim()) continue;
    const fields = part.split(/[,，]/).map(v => v.trim());
    if (fields.length > 2) throw Error("每项请填 干员名,技能，多人用分号分隔。");
    const name = copilotName(fields[0]);
    const skill = fields.length === 1 ? 0 : copilotNumber(fields[1].normalize("NFKC"), 0, 3, "技能");
    const key = name.normalize("NFKC").toLowerCase();
    if (seen.has(key)) throw Error(`追加干员重复：${name}`);
    seen.add(key);
    if (seen.size > 12) throw Error("最多追加 12 名干员，请核实编队剩余位置。");
    result.push({name, skill});
  }
  return result;
}

function copilotRosterReady() {
  return typeof toolsReady === "function" && toolsReady() &&
    typeof profileSession !== "undefined" && profileSession && !profileSession.conflict &&
    profileSession.savedVersion === profileEditVersion && !profileSession.pending &&
    (typeof toolsReloadAfterSave === "undefined" || !toolsReloadAfterSave);
}

function copilotTrainingSnapshot({requireSkills = true} = {}) {
  const data = copilotRosterReady() && TOOLS_STATE.yituliu;
  if (!/^[a-f0-9]{32}$/.test(data?.version) || !Array.isArray(data.operators) || !data.operators.length) return null;
  if (requireSkills && !data.operators.some(op => Array.isArray(op?.mastery) && op.mastery.length)) return null;
  return data;
}

function copilotRoster(version = "") {
  // A missing row or duplicate name is not evidence that an operator is absent.
  if (!copilotRosterReady()) return null;
  const roster = new Map();
  // A single owned form does not imply ownership or mastery of another.
  // Keep name matching for old snapshots only when no form is requested.
  roster.forms = new Map();
  roster.records = new Map();
  roster.skillCounts = new Map();
  const catalogue = typeof operCatalogue === "function" ? operCatalogue() : new Map();
  for (const [id, item] of catalogue) {
    if (!item?.name || !item.role || item.is_virtual) continue;
    const roles = roster.forms.get(item.name) || new Map();
    roles.set(item.role, roles.has(item.role) ? null : id);
    roster.forms.set(item.name,roles);
    if (Number.isInteger(item.skill_count) && item.skill_count >= 0 && item.skill_count <= 3) {
      roster.skillCounts.set(id,item.skill_count);
    }
  }
  function remember(op, value) {
    if (!op.id || catalogue.get(op.id)?.name !== op.name) return;
    roster.records.set(op.id,roster.records.has(op.id) ? null : value);
  }
  const snapshot = TOOLS_STATE.yituliu;
  if (snapshot?.version && snapshot.version === (version || TOOLS_STATE.yituliuReview)) {
    roster.training = new Map();
    roster.trainingCount = snapshot.operators.length;
    roster.synced = toolSnapshotDate(snapshot.synced_at);
    for (const op of snapshot.operators) {
      const unique = !roster.has(op.name);
      roster.set(op.name, unique ? true : null);
      roster.training.set(op.name, unique ? op : null);
      remember(op, op);
    }
    return roster;
  }
  if (!TOOLS_STATE.operDone || !TOOLS_STATE.operSyncTime) return null;
  for (const [rows, owned] of [[TOOLS_STATE.operOwnList, true], [TOOLS_STATE.operNotOwnList, false]]) {
    for (const op of rows || []) {
      if (typeof op?.name !== "string" || !op.name) continue;
      roster.set(op.name, roster.has(op.name) || op.own !== owned ? null : owned);
      remember(op, op.own === owned ? owned : null);
    }
  }
  return roster;
}

function copilotCatalogueId(roster, op) {
  const forms = roster?.forms?.get(op.name);
  return op.role ? forms?.get(op.role) : forms?.size === 1 ? forms.values().next().value : null;
}

function copilotSkillWarning(roster, op) {
  if (!op.skill || !roster?.skillCounts) return "";
  const count = roster.skillCounts.get(copilotCatalogueId(roster,op));
  return count !== undefined && op.skill > count ? "指定技能超出本地目录范围，请核对形态和技能" : "";
}

function copilotRecord(roster, op) {
  if (!roster) return null;
  const forms = roster.forms?.get(op.name);
  if (op.role) {
    const id = forms?.get(op.role);
    return id ? roster.records.get(id) ?? null : null;
  }
  if (forms && (forms.size > 1 || forms.values().next().value === null)) return null;
  return (roster.training || roster).get(op.name);
}

function copilotOperLabel(op) {
  const role = op.role && typeof progressionRole === "function" && progressionRole(op.role);
  return escapeHtml(op.name) + (op.role ? `（${escapeHtml(role || (op.role === "Unknown" ? "职业待核对" : op.role))}）` : "");
}

// One operator can fill at most one position. Prefer the input order, but
// allow earlier groups to move to another candidate to cover a later group.
function copilotMatch(slots, allowed, prior = null) {
  const owner = new Map(), selected = prior ? prior.slice() : Array(slots.length).fill(null);
  selected.forEach((op,i) => { if (op) owner.set(op.name,i); });
  function fill(index, seen) {
    for (const op of slots[index].operators) {
      if (seen.has(op.name) || !allowed(op.name, op)) continue;
      seen.add(op.name);
      const other = owner.get(op.name);
      if (other !== undefined && !fill(other, seen)) continue;
      owner.set(op.name, index);
      selected[index] = op;
      return true;
    }
    return false;
  }
  slots.forEach((_, index) => { if (!selected[index]) fill(index, new Set()); });
  return selected;
}

// Follow alternating paths from the one open slot. A support can cover a
// different group if its current operator can be moved to fill the gap.
function copilotSupportChoices(slots, roster, known) {
  const missing = known.findIndex(op => !op);
  if (missing < 0 || known.filter(op => !op).length !== 1) return [];
  const assigned = new Map();
  known.forEach((op,i) => { if (op) assigned.set(op.name,i); });
  const plans = new Map(), queue = [missing], parent = new Map([[missing,null]]);
  for (const slot of queue) {
    for (const op of slots[slot].operators) {
      const occupied = assigned.get(op.name);
      const owned = copilotRecord(roster, op);
      if (owned === true && occupied !== undefined && !parent.has(occupied)) {
        parent.set(occupied,{slot,op});
        queue.push(occupied);
      }
      if (owned !== false || occupied !== undefined || plans.has(op.name)) continue;
      const path = [{slot,op}];
      for (let step = parent.get(slot); step; step = parent.get(step.slot)) path.push(step);
      plans.set(op.name,path);
    }
  }
  return [...plans.values()];
}

// A stronger support replaces the owned copy. Reuse the original matching
// and look for one augmenting path per name, starting with the open slot.
function copilotTrainingChoices(slots, known, assessment) {
  const missing = known.findIndex(op => !op);
  if (missing < 0 || known.filter(op => !op).length !== 1) return [];
  const candidates = new Set();
  for (const slot of [slots[missing], ...slots]) {
    for (const op of slot.operators) if (assessment.get(op).borrow) candidates.add(op.name);
  }
  const plans = [];
  for (const name of candidates) {
    const selected = copilotMatch(slots, (_,op) => {
      const {text,borrow} = assessment.get(op);
      return !text || (borrow && op.name === name);
    }, known);
    if (!selected[missing]) continue;
    const path = [];
    selected.forEach((op,slot) => {
      if (op === known[slot]) return;
      if (op.name === name) path.unshift({slot,op});
      else path.push({slot,op});
    });
    plans.push(path);
  }
  return plans;
}

function copilotSupportPreview(slots, roster, known, short, uncertain, job, assessment = null) {
  if (short > 1) return '<p class="cpWarn">一名助战仍无法补齐全部位置。</p>';
  if (known.every(Boolean)) return "";
  if (uncertain) return "<p>有未确认的候选，暂不推测助战人选。</p>";
  const choices = assessment ? copilotTrainingChoices(slots,known,assessment) : copilotSupportChoices(slots,roster,known);
  if (!choices.length) return assessment ? "<p>按当前练度记录，暂未找到可确认的单人补缺方案。</p>" :
    "<p>同名位置冲突，借一人也无法按名称补齐。</p>";
  const enabled = job.formation && [1,2,3].includes(job.support_unit_usage);
  const options = choices.slice(0,3).map(path => {
    const steps = path.map(({slot,op},index) =>
      `${index ? "改用" : "借"} <bdi>${copilotOperLabel(op)}</bdi>（${op.skill ? escapeHtml(op.skill)+" 技" : "默认技能"}）→ <bdi>${escapeHtml(slots[slot].name)}</bdi>`);
    return `<li>${steps.join("，")}</li>`;
  }).join("");
  return `<div class="cpSupportPreview"><strong>助战补缺试排 · ${choices.length} 名人选</strong>
    ${choices.length > 3 ? "（仅列前三名）" : ""}
    <ul>${options}</ul>
    ${assessment ? "假设能借到满足该位置要求的干员。助战替代自有同名干员，未核实游戏内助战列表。" : ""}
    ${enabled ? "已启用补缺，实际借到的干员以游戏为准。" : "本次未启用自动借助战。"}
    </div>`;
}

function copilotEliteMinimum(op) {
  const req = op.requirements || {};
  const skill = Number.isInteger(op.skill) && op.skill >= 1 && op.skill <= 3 ? op.skill : 0;
  const level = Number.isInteger(req.skill_level) ? req.skill_level : 0;
  const moduleRequired = Number.isInteger(req.module) && req.module > 0;
  return Math.max(skill - 1, level > 7 || moduleRequired ? 2 : level > 4 ? 1 : -1);
}

// The upstream parser checks the requirement before selecting a candidate,
// even if the operator is fully trained or ignore_requirements is on.
function copilotEliteConflict(op) {
  const req = op.requirements;
  if (!Number.isInteger(req?.elite) || req.elite < -1 || req.elite > 2) return "";
  const minimum = copilotEliteMinimum(op);
  if (req.elite >= minimum) return "";
  const reasons = [];
  if (Number.isInteger(op.skill) && op.skill > 0 && op.skill - 1 === minimum) reasons.push(`第 ${op.skill} 技能`);
  if (Number.isInteger(req.skill_level) && req.skill_level > 4 && (req.skill_level > 7 ? 2 : 1) === minimum) {
    reasons.push(`技能等级 ${req.skill_level}`);
  }
  if (Number.isInteger(req.module) && req.module > 0 && minimum === 2) reasons.push("启用模组");
  return `作业声明精英阶段 ${req.elite}，${reasons.join("、")}至少要求精英阶段 ${minimum}`;
}

function copilotFormationWarning(roster, op) {
  return [copilotSkillWarning(roster,op), copilotEliteConflict(op)].filter(Boolean).join(" · ");
}

function copilotTrainingStatus(op, roster) {
  const warning = copilotFormationWarning(roster,op);
  if (warning) return {text:warning,borrow:false};
  const level = copilotRecord(roster, op);
  const req = op.requirements || {};
  if (!level) {
    const forms = roster.forms?.get(op.name);
    const id = copilotCatalogueId(roster,op);
    // A known catalogue id missing from the import is only a hypothetical
    // loan, never proof of non-ownership. Exclude ambiguous/duplicate ids.
    return {text:op.role || forms?.size > 1 ? "职业形态待核对" : "未收录",
      borrow:Boolean(id && !roster.records.has(id) && !req.invalid)};
  }
  const low = [], unknown = [];
  const check = (label, actual, target) => {
    if (!(target > 0)) return;
    if (!Number.isInteger(actual)) unknown.push(label);
    else if (actual < target) low.push(label);
  };
  const minimum = Math.max(0, req.elite || 0, copilotEliteMinimum(op));
  check("精英阶段", level.elite, minimum);
  // Promotion resets the displayed level. A higher phase meets a lower phase's level.
  if (req.elite == null || req.elite < 0 || level.elite <= req.elite) check("等级", level.level, req.level);
  check("潜能", level.potential, req.potential);
  const mastery = level.mastery?.[op.skill - 1];
  const skill = level.skill !== 7 || req.skill_level <= 7 ? level.skill :
    Number.isInteger(mastery) ? 7 + mastery : null;
  if (op.skill > 0 && (!Array.isArray(level.mastery) || level.mastery.length < op.skill)) unknown.push("技能");
  else check("技能", skill, req.skill_level);
  if (req.module > 0) {
    const kind = ["","X","Y","A","D","B"][req.module];
    check("模组",level.modules?.[kind],Math.max(1,req.module_level || 0));
  } else if (req.module_level > 0) unknown.push("模组");
  if (req.invalid) unknown.push("作业要求");
  const text = [low.length ? low.join("、") + "不足" : "", unknown.length ? unknown.join("、") + "待核对" : ""]
    .filter(Boolean).join("，");
  return {text,borrow:low.length > 0 && !unknown.length};
}

function checkTraining(op, roster) {
  return copilotTrainingStatus(op,roster).text;
}

function copilotPositions(row) {
  return [...row.operators.map(op => ({name:op.name, operators:[op]})), ...row.choices];
}

// BattleFormationTask skips names already assigned by the job, then spends
// the remaining slots in input order. Group choices can change which names
// are skipped. Bound each prefix without enumerating all possible lineups.
function copilotExtraBounds(slots, extra) {
  const rank = allowed => copilotMatch(slots, allowed).filter(Boolean).length;
  if (rank(() => true) < slots.length) return null;
  const names = new Set(slots.flatMap(slot => slot.operators.map(op => op.name)));
  const prior = new Set();
  const rows = extra.map(op => {
    const duplicate = names.has(op.name);
    const required = duplicate && rank(name => name !== op.name) < slots.length;
    // Condition on a lineup without this name. Any matching of prior
    // names can be extended to a full one, preserving the matched names.
    // Do the same for their complement to get the opposite bound.
    const first = prior.size - rank(name => prior.has(name));
    const last = prior.size - (slots.length - rank(name => name !== op.name && !prior.has(name)));
    prior.add(op.name);
    return {op, duplicate, required, first, last};
  });
  const least = prior.size - rank(name => prior.has(name));
  const most = prior.size - (slots.length - rank(name => !prior.has(name)));
  return {rows, least, most};
}

function copilotExtraResult(entry, room) {
  if (entry.required) return "同名已占位，跳过";
  if (entry.first >= room) return entry.duplicate ? "同名或名额不足" : "名额不足";
  if (entry.last >= room) return "视候选组选择而定";
  return entry.duplicate ? "未选中同名时尝试" : "可尝试追加";
}

function copilotCapacity(row, job) {
  if (!job.formation || job.task_type !== "Copilot") return "";
  const slots = copilotPositions(row);
  const extra = job.user_additional || [];
  const support = slots.length > 0 && [1,2,3].includes(job.support_unit_usage);
  const free = 12 - slots.length;
  if (free < (support ? -1 : 0)) {
    return `<p class="cpWarn">编队需要 ${slots.length} 个位置，超出 12 个自有位${support ? "和 1 个助战位" : "（未启用助战）"}。请先核对作业。</p>`;
  }
  const bounds = copilotExtraBounds(slots,extra);
  if (!bounds) return '<p class="cpWarn">按名称无法同时填满固定与候选位置，暂不估算追加名额。</p>';
  const capacity = free < 0 ? "需要助战补缺，补齐后没有自有空位" :
    `自有余位 ${free}${support ? `，若助战补缺则余 ${free+1}` : ""}`;
  if (!extra.length) return free <= 0 || job.add_trust ? `<p class="${free < 0 ? "cpWarn" : ""}">${capacity}。</p>` : "";
  const cases = [];
  if (free >= 0) cases.push(["自有编队", free]);
  if (support) cases.push(["助战补缺", free + 1]);
  const counts = cases.map(([title,room]) => {
    const low = Math.min(bounds.least,room), high = Math.min(bounds.most,room);
    return `${title} ${low === high ? low : low+"–"+high} / ${extra.length}`;
  });
  const warn = bounds.least < extra.length || free < extra.length;
  return `<details class="cpCapacity"><summary${warn ? ' class="cpWarn"' : ""}>追加名额 · ${counts.join(" · ")}</summary>
    <p>固定 ${row.operators.length} 人，候选组 ${row.choices.length} 个。${capacity}。</p>
    <ol>${bounds.rows.map(entry => `<li><bdi>${copilotOperLabel(entry.op)}</bdi> · ${cases.map(([title,room]) =>
      `${cases.length > 1 ? title+" " : ""}${copilotExtraResult(entry,room)}`).join("，")}</li>`).join("")}</ol>
    <p>按作业声明和追加顺序估算，未考虑持有情况、练度和关卡限制。${support ? "仅助战补缺能腾出自有位，额外借人不增加追加名额。" : ""}${job.add_trust ? "低信赖干员最后补位。" : ""}名单保持原样。</p>
  </details>`;
}

function copilotLineup(row, roster, job = {}) {
  if (!roster?.size || (!row.choices.length && !row.operators.length)) return "";
  const slots = copilotPositions(row);
  if (job.formation && slots.length > 12 + Number([1,2,3].includes(job.support_unit_usage))) return "";
  if (roster.training) {
    const assessment = new Map();
    for (const slot of slots) {
      for (const op of slot.operators) assessment.set(op,copilotTrainingStatus(op,roster));
    }
    const selected = copilotMatch(slots, (_,op) => !assessment.get(op).text);
    const unconfirmed = selected.filter(op => !op).length;
    return `<details class="cpMatch"><summary>一图流练度试排 · 可确认 ${selected.filter(Boolean).length} / ${slots.length} 个位置</summary>
      ${slots.map((slot,i) => `<div${selected[i] ? "" : ' class="cpWarn"'}><bdi>${escapeHtml(slot.name)}</bdi> →
        ${selected[i] ? copilotOperLabel(selected[i]) : "有属性待核对、练度不足或人选冲突"}</div>`).join("")}
      ${unconfirmed > 1 ? "<p>多个位置尚未确认，暂不推荐单人助战。</p>" :
        copilotSupportPreview(slots,roster,selected,unconfirmed,false,job,assessment)}
      <p>按作业声明试排，同名干员只占一个位置。未收录不代表未拥有，确认数不含助战和追加干员。${job.ignore_requirements ? "已选择忽略属性要求，试排仍按原要求核对。" : ""}${job.operbox_version ? "实际选人由核心决定，可能与试排不同。" : "试排不会改写编队。"}</p></details>`;
  }
  // Apply the same constraints to direct matches and all steps of a loan plan.
  // Keep the original choices intact for the review and the actual job.
  const usable = slots.map(slot=>({...slot,operators:slot.operators.filter(op=>!copilotFormationWarning(roster,op))}));
  const known = copilotMatch(usable, (_,op) => copilotRecord(roster,op) === true);
  if (!row.choices.length && known.every(Boolean)) return "";
  const possible = copilotMatch(usable, (_,op) => copilotRecord(roster,op) !== false);
  const covered = known.filter(Boolean).length;
  const short = possible.filter(op => !op).length;
  const uncertain = usable.some(slot => slot.operators.some(op => copilotRecord(roster,op) == null));
  const groupRows = usable.map((slot, i) => {
    const op = known[i];
    if (i < row.operators.length && op) return "";
    let status;
    if (op) status = `${copilotOperLabel(op)} · ${op.skill ? escapeHtml(op.skill) + " 技" : "默认技能"}`;
    else if (!slot.operators.length) status = "没有可核对的候选，请检查指定技能";
    else if (slot.operators.some(item => copilotRecord(roster,item) == null)) status = "存在未确认的干员";
    else if (slot.operators.some(item => copilotRecord(roster,item))) status = "已有候选与其他位置冲突";
    else status = "快照中未拥有";
    return `<div${op ? "" : ' class="cpWarn"'}>${i < row.operators.length ? "固定" : "组"} · <bdi>${escapeHtml(slot.name)}</bdi> → ${status}</div>`;
  }).join("");
  return `<details class="cpMatch">
    <summary>按名称试排 · 可匹配 ${covered} / ${slots.length} 个位置</summary>
    ${short ? `<p class="cpWarn">${uncertain ? "即使未知干员都可用，仍有" : "有"} ${short} 个位置无法同时匹配。</p>` : ""}
    ${groupRows}
    ${usable.every(slot=>slot.operators.length) ? copilotSupportPreview(usable,roster,known,short,uncertain,job) : ""}
    <p>同名干员只占一个位置。按识别快照试排，排除超出本地目录范围的技能。匹配数不含助战，未计入追加干员和练度要求，不会修改编队。</p>
  </details>`;
}

function copilotRequirements(op) {
  const req = op.requirements;
  if (!req) return "";
  const labels = [["elite","精英阶段",2], ["level","等级",90], ["skill_level","技能等级",10],
    ["module","模组编号",5], ["module_level","模组等级",3], ["potential","潜能",6]];
  const details = [];
  let invalid = req.invalid;
  for (const [key, title, max] of labels) {
    const value = req[key];
    if (value === undefined || value === -1) continue;
    if (!Number.isInteger(value) || value < 0 || value > max) {
      invalid = true;
      continue;
    }
    let note = "";
    if (key === "module") note = "（" + ["不使用","χ","γ","α","Δ","β"][value] + "）";
    if (key === "module_level" || key === "potential") note = "（仅展示）";
    details.push(title + " " + value + note);
  }
  if (invalid) details.push("练度要求待核对");
  return details.length ? " · " + details.join(" / ") : "";
}

function copilotOperators(ops, roster) {
  return ops.map(op => {
    const {skill} = op;
    const own = copilotRecord(roster,op);
    const warning = copilotFormationWarning(roster,op);
    const tag = warning ? " · " + warning : roster?.training ? " · " + (checkTraining(op,roster) || "满足已列要求") :
      !roster ? "" : own === true ? " · 已有" : own === false ? " · 未拥有" : " · 未知";
    return `<span class="cpOper${own === false || warning ? " cpWarn" : ""}">${copilotOperLabel(op)} · ${skill ? `${escapeHtml(skill)} 技` : "默认技能"}${tag}${copilotRequirements(op)}</span>`;
  }).join("");
}

function copilotSkillOptions(skill) {
  return [0,1,2,3].map(i => `<option value="${i}"${i === skill ? " selected" : ""}>${i ? i + " 技" : "默认"}</option>`).join("");
}

function copilotTrainingMarkup() {
  const snapshot = copilotTrainingSnapshot({requireSkills:false});
  const usable = copilotTrainingSnapshot();
  return `${usable ? check("operboxAssist", "按一图流练度辅助编队", usable.version === TOOLS_STATE.yituliuAssist,
    "需要 MaaCore v6.24.0 或以上。启动时核心会按这份练度预检作业，练度过期可能导致编队失败。") : ""}
    ${snapshot && !usable ? '<small class="cpWarn">缺少技能数据，仅可试排。请在一图流导入完整练度后重新同步。</small>' : ""}
    <div class="cpChoice"><button type="button" data-cp-training aria-haspopup="dialog"${idleDisabledAttr()}>${snapshot ? "核对练度" : "同步一图流练度"}</button>
      ${snapshot ? `<small>${snapshot.operators.length} 人 · ${escapeHtml(toolSnapshotDate(snapshot.synced_at))}</small>` : ""}</div>`;
}

function refreshCopilotTraining() {
  const block = document.querySelector("[data-cp-roster]");
  if (block) block.innerHTML = copilotTrainingMarkup();
}

function copilotFormationMarkup() {
  const s = COPILOT_STATE;
  const off = idleDisabledAttr();
  const named = s.useSupportUnit && String(s.supportUsage) === "2";
  const choices = (typeof activeClientOptions === "function" ? activeClientOptions()?.operators : []) || [];
  const names = Array.isArray(choices) ? choices.filter(o => typeof o?.name === "string" && o.name) : [];
  return `
    <div class="copilotIndented">${check("useFormation", "指定编队栏位", s.useFormation)}${s.useFormation ? select("formationIndex", ["1","2","3","4"], s.formationIndex) : "<small>当前编队</small>"}</div>
    <div data-cp-roster>${copilotTrainingMarkup()}</div>
    ${check("ignoreRequirements", "忽略干员属性要求", s.ignoreRequirements, "跳过技能等级、模组等检查，可能导致作业失败")}
    <div class="copilotSupportBlock">
      ${check("useSupportUnit", "借助战", s.useSupportUnit, "仅缺一人时尝试补缺；不缺人时按选项借人。")}
      ${s.useSupportUnit ? select("supportUsage", [{label:"仅补缺",value:"1"},{label:"指定",value:"2"},{label:"随机",value:"3"}], s.supportUsage) : ""}
      ${named ? `<input class="copilotTextInput" data-copilot-field="supportUnitName" aria-label="指定助战干员" list="copilotOperatorNames" value="${escapeHtml(s.supportUnitName)}" placeholder="指定助战干员（必填）"${off}>` : ""}
    </div>
    ${check("addTrust", "补充低信赖干员", s.addTrust)}
    ${check("addUserAdditional", "追加自定干员", s.addUserAdditional)}
    ${named || s.addUserAdditional ? `<datalist id="copilotOperatorNames">${names.map(o => `<option value="${escapeHtml(o.name)}">${escapeHtml(Object.values(o.names || {}).join(" / "))}</option>`).join("")}</datalist>` : ""}
    ${s.addUserAdditional ? `<section class="cpFormation" aria-label="追加干员">
      <div class="cpPick"><input data-cp-pick list="copilotOperatorNames" placeholder="干员名" aria-label="待追加干员"${off}>
        <select data-cp-skill aria-label="追加干员技能"${off}>${copilotSkillOptions(0)}</select>
        <button type="button" data-cp-add${off}>追加</button></div>
      <small>可直接编辑，分号或换行分隔；技能 0 或省略表示沿用游戏默认。</small>
      <textarea rows="2" data-copilot-field="userAdditional" aria-label="追加干员与技能" placeholder="史尔特尔,3;艾雅法拉,1"${off}>${escapeHtml(s.userAdditional)}</textarea>
      <div data-cp-ops>${copilotExtraMarkup()}</div>
      <span data-cp-extra-error class="cpDanger" role="alert" hidden></span>
    </section>` : ""}`;
}

function copilotExtraMarkup() {
  try {
    const ops = parseUserAdditional(COPILOT_STATE.userAdditional);
    const off = idleDisabledAttr();
    return ops.map((op, i) => {
      const name = escapeHtml(op.name);
      return `<div class="cpExtraRow"><bdi>${name}</bdi>
        <select data-cp-edit-skill="${i}" aria-label="${name}的技能"${off}>${copilotSkillOptions(op.skill)}</select>
        <button type="button" data-cp-remove="${i}" aria-label="移除${name}"${off}>移除</button></div>`;
    }).join("") || "<small>尚未追加干员</small>";
  } catch (error) { return `<span class="cpDanger" role="alert">${escapeHtml(error.message)}</span>`; }
}

function writeCopilotExtras(root, list) {
  const text = list.map(op => `${op.name},${op.skill}`).join(";");
  parseUserAdditional(text);
  COPILOT_STATE.userAdditional = text;
  root.querySelector("textarea").value = text;
  root.querySelector("[data-cp-extra-error]").hidden = true;
  persistCopilotState();
}

function onCopilotExtraSkill(target) {
  const root = target.closest(".cpFormation");
  if (!root || !target.isConnected || target.disabled || copilotEditingLocked()) return;
  try {
    const list = parseUserAdditional(COPILOT_STATE.userAdditional);
    const index = copilotNumber(target.dataset.cpEditSkill, 0, list.length-1, "序号");
    list[index].skill = copilotNumber(target.value, 0, 3, "技能");
    // Leave the select in place so the user can keep navigating with the keyboard.
    writeCopilotExtras(root, list);
  } catch (error) {
    root.querySelector("[data-cp-ops]").innerHTML = copilotExtraMarkup();
    showNotice(error.message, "warning");
  }
}

function onCopilotFormationClick(event) {
  const button = event.target.closest("[data-cp-add], [data-cp-remove]");
  if (!button) return false;
  const root = button.closest(".cpFormation");
  if (!root || !button.isConnected || button.disabled || copilotEditingLocked()) return true;
  try {
    const list = parseUserAdditional(COPILOT_STATE.userAdditional);
    const field = root.querySelector("[data-cp-pick]");
    if (button.dataset.cpRemove !== undefined) {
      list.splice(copilotNumber(button.dataset.cpRemove, 0, list.length-1, "序号"), 1);
    } else {
      list.push({name:copilotName(field.value), skill:copilotNumber(root.querySelector("[data-cp-skill]").value, 0, 3, "技能")});
    }
    writeCopilotExtras(root, list);
    root.querySelector("[data-cp-ops]").innerHTML = copilotExtraMarkup();
    if (button.dataset.cpRemove === undefined) field.value = "";
    field.focus();
  } catch (error) {
    const warning = root.querySelector("[data-cp-extra-error]");
    warning.textContent = error.message;
    warning.hidden = false;
  }
  return true;
}
