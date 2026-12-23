const RECRUIT_CALC_CLIENTS = [
  ["Official", "官服 / B 服"], ["YoStarEN", "国际服"], ["YoStarJP", "日服"],
  ["YoStarKR", "韩服"], ["txwy", "繁中服"]
];
const RECRUIT_CALC = {
  root: null, profile: null, client: "Official", tags: [], selected: [], rows: [], poolSize: 0,
  nineHours: true, minimum: 0, search: "", loading: false, error: "", generation: 0
};

function renderRecruitCalc() {
  const c = RECRUIT_CALC;
  const configured = activeClientType();
  const profile = JSON.stringify([state.profile?.name, configured]);
  if (profile !== c.profile) {
    c.profile = profile;
    c.minimum = 0;
    c.search = "";
    changeRecruitCalcClient(configured === "Bilibili" ? "Official" : configured);
  }
  return `<section class="toolsScroll" style="height:100%" aria-label="离线公招计算">
    <div class="comboHead">
      <label>公招服务器 <select data-rc-field="client">${RECRUIT_CALC_CLIENTS.map(([key, name]) => option(key, name, c.client)).join("")}</select></label>
      <button type="button" data-rc-action="reload">重读资源</button>
      <label class="toolCheck"><input type="checkbox" data-rc-field="nine" ${checked(c.nineHours)}/>按 9 小时排除 1、2 星</label>
    </div>
    <p class="toolsInfo">只读取本地公招池，不操作游戏。最多选 5 个标签，每组使用 1–3 个。仅含「高级资深干员」的组合可出 6 星。</p>
    <div data-rc-picker>${renderRecruitCalcPicker()}</div>
    <p class="toolsInfo">取消 9 小时筛选可查看支援机械和新手，不对应特定时长。星级按标签未脱落计算，实际结果以游戏为准。</p>
    <div class="comboHead">
      <label>最低星级 <select data-rc-field="minimum">${[0, 2, 3, 4, 5, 6].map(n => option(n, n ? `${n}★ 及以上` : "全部", c.minimum)).join("")}</select></label>
      <input type="search" aria-label="筛选公招组合" data-rc-field="search" placeholder="标签、干员名或 ID" value="${escapeHtml(c.search)}"/>
    </div>
    <div data-rc-results aria-live="polite">${renderRecruitCalcResults()}</div>
  </section>`;
}

function renderRecruitCalcPicker() {
  const c = RECRUIT_CALC;
  const groups = {资历: [], 位置: [], 职业: [], 特点: []};
  for (const {value, label} of c.tags) {
    const group = ["高级资深干员", "资深干员", "新手", "支援机械"].includes(value) ? "资历"
      : ["近战位", "远程位"].includes(value) ? "位置" : value.endsWith("干员") ? "职业" : "特点";
    const selected = c.selected.includes(value);
    groups[group].push(`<label class="toolCheck recruitTag" title="${escapeHtml(value)}">
      <input type="checkbox" data-rc-tag="${escapeHtml(value)}" ${checked(selected)} ${!selected && c.selected.length >= 5 ? "disabled" : ""}/>${escapeHtml(label)}</label>`);
  }
  return `<div class="recruitTagResult">
    <div class="comboHead"><strong>已选 ${c.selected.length} / 5</strong>
      <button type="button" data-rc-action="clear" ${c.selected.length ? "" : "disabled"}>清空标签</button>
      ${c.poolSize ? `<span class="toolsInfo">本服 ${c.poolSize} 名干员</span>` : ""}
    </div>
    ${Object.entries(groups).filter(([, tags]) => tags.length).map(([group, tags]) =>
      `<div class="recruitTagRow"><strong>${group}</strong>${tags.join("")}</div>`).join("")}
  </div>`;
}

function renderRecruitCalcResults() {
  const c = RECRUIT_CALC;
  if (c.error) return `<p role="alert">${escapeHtml(c.error)}</p>`;
  if (c.loading) return `<p class="toolsInfo">正在读取公招池…</p>`;
  if (!c.selected.length) return `<p class="toolsInfo">请选择游戏中出现的标签。</p>`;
  const labels = new Map(c.tags.map(t => [t.value, t.label]));
  const query = c.search.trim().toLowerCase();
  const matches = text => text.toLowerCase().includes(query);
  // Filter whole combinations: hiding individual operators would inflate the apparent floor.
  const rows = c.rows.filter(row => row.level >= c.minimum && (!query ||
    row.tags.some(t => matches(t) || matches(labels.get(t))) ||
    row.opers.some(op => matches(op.name) || matches(op.id))));
  if (!rows.length) return `<p class="toolsInfo">没有符合条件的组合，请检查标签、时长和筛选条件。</p>`;
  return `<div class="recruitCombos"><strong>可选组合：${rows.length} 组</strong>${rows.map(row => `
    <div class="recruitCombo"><div class="comboHead">
      <strong class="comboLevel lv${Number(row.level)}">最低 ${Number(row.level)}★</strong>
      ${row.tags.map(t => `<span class="recruitTag">${escapeHtml(labels.get(t))}</span>`).join("")}
    </div><div class="comboOpers">${row.opers.map(op =>
      `<span class="comboOper lv${Number(op.level)}" title="${escapeHtml(op.id)}">${Number(op.level)}★ ${escapeHtml(op.name)}</span>`).join("")}
    </div></div>`).join("")}</div>`;
}

function updateRecruitCalc(resultsOnly = false) {
  const root = RECRUIT_CALC.root;
  const picker = root?.querySelector("[data-rc-picker]");
  const results = root?.querySelector("[data-rc-results]");
  if (picker && !resultsOnly) picker.innerHTML = renderRecruitCalcPicker();
  if (results) results.innerHTML = renderRecruitCalcResults();
}

function changeRecruitCalcClient(client) {
  const c = RECRUIT_CALC;
  c.client = client;
  c.tags = [];
  c.selected = [];
  c.poolSize = 0;
  return loadRecruitCalc();
}

async function loadRecruitCalc() {
  const c = RECRUIT_CALC;
  const generation = ++c.generation;
  c.loading = true;
  c.rows = [];
  c.error = "";
  updateRecruitCalc();
  try {
    const data = await api("/api/tools/recruit/calculate", {
      method: "POST", body: JSON.stringify({client_type: c.client, tags: c.selected, nine_hours: c.nineHours})
    });
    if (generation !== c.generation) return;
    c.tags = data.tags;
    c.poolSize = Number(data.pool_size);
    c.rows = data.combinations;
  } catch (error) {
    if (generation !== c.generation) return;
    c.error = error.message || "读取公招数据失败";
    try { c.error = JSON.parse(c.error).detail || c.error; } catch { /* plain-text error */ }
  }
  c.loading = false;
  updateRecruitCalc();
}

function wireRecruitCalc(root) {
  const c = RECRUIT_CALC;
  if (c.root === root) return;
  c.root = root;
  root.addEventListener("click", event => {
    const action = event.target.dataset.rcAction;
    if (action === "clear") c.selected = [];
    if (action === "clear" || action === "reload") loadRecruitCalc();
  });
  root.addEventListener("input", event => {
    if (event.target.dataset.rcField !== "search") return;
    c.search = event.target.value;
    updateRecruitCalc(true);
  });
  root.addEventListener("change", event => {
    const {dataset, checked, value} = event.target;
    if (dataset.rcField === "client") return changeRecruitCalcClient(value);
    if (dataset.rcField === "minimum") {
      c.minimum = Number(value);
      return updateRecruitCalc(true);
    }
    if (dataset.rcField === "nine") c.nineHours = checked;
    else if (dataset.rcTag) {
      if (checked && c.selected.length < 5 && !c.selected.includes(dataset.rcTag)) c.selected.push(dataset.rcTag);
      else if (!checked) c.selected = c.selected.filter(t => t !== dataset.rcTag);
      else return;
    } else return;
    return loadRecruitCalc();
  });
}
