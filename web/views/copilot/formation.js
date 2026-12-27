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

function copilotRoster() {
  // A missing row or duplicate name is not evidence that an operator is absent.
  if (typeof toolsReady !== "function" || !toolsReady() || !TOOLS_STATE.operDone || !TOOLS_STATE.operSyncTime ||
      !profileSession || profileSession.conflict || profileSession.savedVersion !== profileEditVersion || profileSession.pending) return null;
  const roster = new Map();
  for (const [rows, owned] of [[TOOLS_STATE.operOwnList, true], [TOOLS_STATE.operNotOwnList, false]]) {
    for (const op of rows || []) {
      if (typeof op?.name !== "string" || !op.name) continue;
      roster.set(op.name, roster.has(op.name) || op.own !== owned ? null : owned);
    }
  }
  return roster;
}

function copilotOperators(ops, roster) {
  return ops.map(({name, skill}) => {
    const own = roster?.get(name);
    const tag = !roster ? "" : own === true ? " · 已有" : own === false ? " · 未拥有" : " · 未知";
    return `<span class="cpOper${own === false ? " cpWarn" : ""}">${escapeHtml(name)} · ${skill ? `${escapeHtml(skill)} 技` : "默认技能"}${tag}</span>`;
  }).join("");
}

function copilotFormationMarkup() {
  const s = COPILOT_STATE;
  const off = idleDisabledAttr();
  const named = s.useSupportUnit && String(s.supportUsage) === "2";
  const choices = (typeof activeClientOptions === "function" ? activeClientOptions()?.operators : []) || [];
  const names = Array.isArray(choices) ? choices.filter(o => typeof o?.name === "string" && o.name) : [];
  return `
    <div class="copilotIndented">${check("useFormation", "指定编队栏位", s.useFormation)}${s.useFormation ? select("formationIndex", ["1","2","3","4"], s.formationIndex) : "<small>当前编队</small>"}</div>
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
        <select data-cp-skill aria-label="追加干员技能"${off}><option value="0">默认</option>${[1,2,3].map(i => `<option value="${i}">${i} 技</option>`).join("")}</select>
        <button type="button" data-cp-add${off}>追加</button></div>
      <small>可直接编辑，分号或换行分隔；技能 0 或省略表示沿用游戏默认。</small>
      <textarea rows="2" data-copilot-field="userAdditional" aria-label="追加干员与技能" placeholder="史尔特尔,3;艾雅法拉,1"${off}>${escapeHtml(s.userAdditional)}</textarea>
      <div data-cp-ops role="status">${copilotExtraMarkup()}</div>
    </section>` : ""}`;
}

function copilotExtraMarkup() {
  try {
    const ops = parseUserAdditional(COPILOT_STATE.userAdditional);
    return ops.map((op, i) => `<button type="button" data-cp-remove="${i}" title="移除此人"${idleDisabledAttr()}>${escapeHtml(op.name)} · ${op.skill ? `${op.skill} 技` : "默认"} ×</button>`).join("") || "<small>尚未追加干员</small>";
  } catch (error) { return `<span class="cpDanger">${escapeHtml(error.message)}</span>`; }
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
    const text = list.map(op => `${op.name},${op.skill}`).join(";");
    parseUserAdditional(text);
    COPILOT_STATE.userAdditional = text;
    persistCopilotState();
    root.querySelector("textarea").value = text;
    root.querySelector("[data-cp-ops]").innerHTML = copilotExtraMarkup();
    if (button.dataset.cpRemove === undefined) field.value = "";
    field.focus();
  } catch (error) { root.querySelector("[data-cp-ops]").textContent = error.message; }
  return true;
}
