// The textarea is the canonical editor value in both views. Keep duplicates:
// MaaCore chooses uniformly among entries, not distinct names.
function switchThemeNames(text) {
  return text.split(/\r\n?|\n/).map(name => name.trim()).filter(Boolean);
}

function switchThemeSummary(names) {
  if (!names.length) return "未填写候选主题，本次跳过。";
  const count = new Set(names).size;
  const note = count === 1 ? "固定使用一个主题。" : `共 ${count} 种主题，随机抽取一项。`;
  return names.length === count ? note : `${note}${names.length} 项中有重复名称，每项单独参与抽取。`;
}

function switchThemeRows(names, escapeHtmlFn) {
  return (names.length ? names : [""]).map((name, index) => `
    <div class="themeChoice">
      <input type="text" data-theme-name aria-label="候选主题 ${index + 1}" placeholder="游戏内主题名称" value="${escapeHtmlFn(name)}">
      <button type="button" data-theme-edit="remove" aria-label="删除第 ${index + 1} 项">删除</button>
    </div>`).join("");
}

function renderSwitchThemeGeneral(p, escapeHtmlFn) {
  const source = Object.hasOwn(p, "themes") ? p.themes : [];
  const invalid = !Array.isArray(source) || source.some(name => typeof name !== "string" || /[\r\n\0]/.test(name.trim()));
  const names = invalid ? [] : source.map(name => name.trim()).filter(Boolean);
  const bulk = names.length > 8;
  return `<div class="maaParams wideForm themeChoices">
    <div class="themeToolbar">
      <strong>候选主题</strong>
      <button type="button" data-theme-edit="toggle">${bulk ? "逐项编辑" : "批量编辑"}</button>
    </div>
    <div id="themeIndividual"${bulk ? " hidden" : ""}>
      <div id="themeRows">${bulk ? "" : switchThemeRows(names, escapeHtmlFn)}</div>
      <button type="button" data-theme-edit="add">添加主题</button>
    </div>
    <label id="themeBulk"${bulk ? "" : " hidden"}>每行填写一个游戏内主题名称
      <textarea id="paramSwitchThemeNames" class="wideInput" rows="5" placeholder="夜间"${invalid ? " data-invalid" : ""}>${escapeHtmlFn(names.join("\n"))}</textarea>
    </label>
    <p id="themeSummary" class="formNote" role="status">${invalid ? "原候选列表格式无效，请重新填写。输入后将替换原列表。" : switchThemeSummary(names)}</p>
    <p class="formNote">请使用已解锁的游戏内名称。未找到目标时，核心不会改选其他候选。</p>
  </div>`;
}

function collectSwitchThemeParams() {
  const field = $("paramSwitchThemeNames");
  if (!field || field.hasAttribute?.("data-invalid")) return {};
  const themes = switchThemeNames(field.value);
  if (themes.some(name => name.includes("\0"))) throw Error("主题名不能包含空字符。");
  return { themes };
}

function syncSwitchThemeForm(target) {
  const field = $("paramSwitchThemeNames");
  if (target.hasAttribute?.("data-theme-name")) {
    field.value = Array.from($("themeRows").querySelectorAll("input"), input => input.value).join("\n");
  } else if (target !== field) return;
  if (field.hasAttribute("data-invalid") && !field.value.trim()) return;
  field.removeAttribute("data-invalid");
  $("themeSummary").textContent = switchThemeSummary(switchThemeNames(field.value));
}

function editSwitchTheme(button) {
  const field = $("paramSwitchThemeNames");
  const rows = $("themeRows");
  const action = button.dataset.themeEdit;
  if (action === "toggle") {
    const bulk = $("themeBulk").hidden;
    $("themeBulk").hidden = !bulk;
    $("themeIndividual").hidden = bulk;
    button.textContent = bulk ? "逐项编辑" : "批量编辑";
    rows.innerHTML = bulk ? "" : switchThemeRows(switchThemeNames(field.value), escapeHtml);
    (bulk ? field : rows.querySelector("input")).focus();
    return;
  }
  const names = Array.from(rows.querySelectorAll("input"), input => input.value);
  let index = names.length;
  if (action === "add") {
    names.push("");
  } else if (action === "remove") {
    index = Array.from(rows.querySelectorAll("button")).indexOf(button);
    if (index < 0) return;
    names.splice(index, 1);
  } else return;
  rows.innerHTML = switchThemeRows(names, escapeHtml);
  const inputs = rows.querySelectorAll("input");
  inputs[Math.min(index, inputs.length - 1)].focus();
  if (action === "remove") {
    field.value = names.join("\n");
    field.dispatchEvent(new Event("change", { bubbles:true }));
  }
}
