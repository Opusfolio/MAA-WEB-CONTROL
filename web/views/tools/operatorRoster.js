// Paging and search are ephemeral. The snapshot and configured tasks stay intact.
const OPER_PAGE_SIZE = 40;

function operBrowse() {
  return TOOLS_STATE.operBrowse ??= {text:"", rarity:0, role:"", sort:"scan", progress:"", page:0};
}

// OperBox reports an ID even for forms sharing a name. Do not resolve
// profession using a name, another client's catalogue, or a cached profile.
function operCatalogue() {
  const client = typeof activeClientType==="function" ? activeClientType() : "";
  const entries = typeof UI_OPTIONS!=="undefined" ? UI_OPTIONS?.by_client?.[client]?.operators : null;
  const index = new Map();
  for (const item of Array.isArray(entries) ? entries : []) {
    if (typeof item?.id!=="string" || !item.id.startsWith("char_")) continue;
    index.set(item.id,index.has(item.id) ? null : item);
  }
  return index;
}

function operMetadata(op,index) {
  const match = index.get(op?.id);
  return match && match.name===op.name && typeof op.name==="string" && op.name.trim() ? match : null;
}

function operRole(op,index) {
  const role = operMetadata(op,index)?.role;
  return role && typeof progressionRole==="function" && progressionRole(role) ? role : "unknown";
}

function operLabel(op,index=operCatalogue()) {
  const name = typeof op?.name === "string" ? op.name : "";
  const language = typeof SETTINGS_STATE!=="undefined" ? SETTINGS_STATE.operatorLanguage : null;
  const alias = operMetadata(op,index)?.names?.[language];
  if (typeof alias==="string" && alias.trim()) return alias;
  return typeof operatorDisplayName === "function" ? operatorDisplayName(name) : name;
}

const OPER_PROGRESS_FILTERS = {"":"全部练度", e0:"精英 0", e1:"精英 1", e2:"精英 2", low:"未满潜", full:"满潜", unknown:"潜能未知"};

function operProgressMatch(op,key) {
  if (!key) return true;
  if (op.own!==true) return false;
  if (["e0","e1","e2"].includes(key)) return op.elite===Number(key[1]);
  const n = op.potential;
  const known = Number.isInteger(n) && n>0 && n<=6;
  return key==="unknown" ? !known : known && (key==="low" ? n<6 : key==="full" && n===6);
}

function operDesktopOrder(op,owned) {
  const number = (value,min,max) => Number.isInteger(value) && value>=min && value<=max ? value : -1;
  const id = typeof op.id==="string" && /^char_(\d+)_/.exec(op.id);
  const level = owned ? number(op.level,1,90) : -1;
  return [Number(level>0 && op.id==="char_485_pallas"),number(op.rarity,1,6),
    owned ? number(op.elite,0,2) : -1,level,owned ? number(op.potential,1,6) : -1,
    id ? Math.max(0,number(Number(id[1]),0,2147483647)) : 0];
}

function visibleOperators(index=operCatalogue()) {
  const s = TOOLS_STATE, filter = operBrowse();
  const list = s.operListTab === "notHave" ? s.operNotOwnList : s.operOwnList;
  const normalize = value => String(value ?? "").normalize("NFKC").trim().toLowerCase();
  const query = normalize(filter.text);
  const owned = s.operListTab!=="notHave";
  const matches = list.filter(op => {
    if (!op || (filter.rarity && op.rarity !== filter.rarity)) return false;
    if (owned && !operProgressMatch(op,filter.progress)) return false;
    if (filter.role && operRole(op,index)!==filter.role) return false;
    const aliases = operMetadata(op,index)?.names;
    return !query || [op.name, op.id, operLabel(op,index), ...Object.values(aliases || {})]
      .some(name => typeof name === "string" && normalize(name).includes(query));
  });
  if (filter.sort!=="desktop") return matches;
  const keyed = matches.map(op=>({op,key:operDesktopOrder(op,owned)}));
  keyed.sort((a,b)=>{
    for(let i=0; i<a.key.length; i++) if (a.key[i]!==b.key[i]) return b.key[i]-a.key[i];
    return 0;
  });
  return keyed.map(row=>row.op);
}

function operPage() {
  const index = operCatalogue();
  const items = visibleOperators(index);
  const pages = Math.max(1, Math.ceil(items.length / OPER_PAGE_SIZE));
  const page = Math.max(0, Math.min(operBrowse().page, pages - 1));
  const start = page * OPER_PAGE_SIZE;
  const rows = items.slice(start, start + OPER_PAGE_SIZE).map(op => {
    const valid = (n, lo, hi) => Number.isInteger(n) && n >= lo && n <= hi;
    const rarity = valid(op.rarity,1,6) ? "★".repeat(op.rarity) : "";
    const own = TOOLS_STATE.operListTab !== "notHave";
    const elite = own && valid(op.elite,0,2) ? "精" + op.elite : "";
    const level = own && valid(op.level,1,90) ? "Lv" + op.level : "";
    const potential = own && valid(op.potential,1,6) ? "潜能 " + op.potential : "";
    const name = operLabel(op,index) || "未知干员";
    const role = operRole(op,index);
    const profession = role==="unknown" ? "职业未核实" : progressionRole(role);
    const id = typeof op.id === "string" ? op.id : "";
    return `<div class="operRow"><span class="operName"><bdi>${escapeHtml(name)}</bdi>
      ${id ? `<small>${escapeHtml(id)}</small>` : ""}</span>
      <span class="operMeta">${[profession, rarity, elite, level, potential].filter(Boolean).join(" ")}</span></div>`;
  }).join("");
  const count = items.length;
  const status = count ? `${start + 1}–${Math.min(start + OPER_PAGE_SIZE, count)} / ${count} 人` : "没有匹配的干员";
  return {page, pages, rows, count, status};
}

function renderOperTabs() {
  const s = TOOLS_STATE;
  if (!s.operOwnList.length && !s.operNotOwnList.length) {
    return `<section class="nestedToolPanel emptyResultPanel" aria-label="干员识别结果">${emptyResult("还没有识别结果，点下方「开始识别」。")}</section>`;
  }
  const f = operBrowse(), result = operPage();
  const tabs = [["have","已拥有",s.operOwnList.length],["notHave","未拥有",s.operNotOwnList.length]];
  return `<section class="nestedToolPanel operBrowser" aria-label="干员识别结果">
    <div class="nestedTabs">${tabs.map(([key,label,count]) =>
      `<button class="nestedTab${s.operListTab === key ? " active" : ""}" type="button"
       aria-pressed="${s.operListTab === key}" data-tools-oper-tab="${key}">${label} (${count})</button>`).join("")}</div>
    <div class="operFilters">
      <input data-oper-find type="search" aria-label="搜索干员名或 ID" placeholder="干员名或 ID" maxlength="128" value="${escapeHtml(f.text)}">
      <select data-oper-rarity aria-label="干员星级"><option value="0">全部星级</option>
        ${[6,5,4,3,2,1].map(n=>`<option value="${n}"${f.rarity === n ? " selected" : ""}>${n} 星</option>`).join("")}</select>
      <select data-oper-role aria-label="干员职业">${option("", "全部职业",f.role)}
        ${(typeof OPER_ROLES==="undefined" ? [] : OPER_ROLES).filter(r=>r.value).map(r=>option(r.value,r.label,f.role)).join("")}
        ${option("unknown","职业未核实",f.role)}</select>
      <select data-oper-progress aria-label="已拥有干员练度"${s.operListTab==="notHave"?" disabled":""}>
        ${Object.entries(OPER_PROGRESS_FILTERS).map(([key,label])=>option(key,label,s.operListTab==="notHave"?"":f.progress)).join("")}</select>
      <select data-oper-sort aria-label="干员顺序">${option("scan","原始顺序",f.sort)}${option("desktop","桌面端顺序",f.sort)}</select>
      <button type="button" data-oper-page="clear">清除</button>
    </div>
    <div class="operNav"><button type="button" data-oper-page="prev"${result.page ? "" : " disabled"}>上一页</button>
      <span role="status">${result.status}</span>
      <button type="button" data-oper-page="next"${result.page+1 < result.pages ? "" : " disabled"}>下一页</button></div>
    <div class="operList" tabindex="0" aria-label="干员列表">${result.rows}</div>
  </section>`;
}

function updateOperPage(control) {
  const panel = control.closest(".operBrowser");
  if (!panel || !control.isConnected || control.disabled || TOOLS_STATE.tab !== 1 || !toolsReady()) return;
  const filter = operBrowse();
  const find = panel.querySelector("[data-oper-find]"), rarity = panel.querySelector("[data-oper-rarity]");
  const role = panel.querySelector("[data-oper-role]");
  const progress = panel.querySelector("[data-oper-progress]"), sort = panel.querySelector("[data-oper-sort]");
  const nav = control.dataset.operPage;
  if (nav === "clear") {
    find.value = "";
    rarity.value = "0";
    role.value = "";
    progress.value = "";
    sort.value = "scan";
    find.focus();
  }
  filter.text = find.value;
  filter.rarity = Number(rarity.value);
  filter.role = role.value;
  if (!progress.disabled || nav==="clear") filter.progress = progress.value;
  filter.sort = sort.value;
  filter.page = nav === "next" ? filter.page + 1 : nav === "prev" ? filter.page - 1 : 0;
  const result = operPage();
  filter.page = result.page;
  const list = panel.querySelector(".operList");
  list.innerHTML = result.rows;
  list.scrollTop = 0;
  panel.querySelector('[role="status"]').textContent = result.status;
  panel.querySelector('[data-oper-page="prev"]').disabled = result.page === 0;
  panel.querySelector('[data-oper-page="next"]').disabled = result.page + 1 >= result.pages;
  if (control.disabled) list.focus({preventScroll:true});
}
