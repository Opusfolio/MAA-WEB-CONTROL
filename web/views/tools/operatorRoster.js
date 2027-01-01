// Paging and search are ephemeral. The snapshot and configured tasks stay intact.
const OPER_PAGE_SIZE = 40;

function operBrowse() {
  return TOOLS_STATE.operBrowse ??= {text:"", rarity:0, role:"", sort:"scan", progress:"", page:0};
}

// Build the table from explicit public fields only. Never invent missing
// operators, skill IDs or module IDs from a partial sync.
function trainingTableRows(operators, index=operCatalogue()) {
  return operators.map(op => {
    const meta = operMetadata(op,index);
    const rarity = meta?.rarity;
    const name = operLabel(op,index);
    return {
      id:op.id, name:snapshotText(name) ? name : op.name, own:true,
      aliases:[op.name,...Object.values(meta?.names || {}).filter(snapshotText)],
      rarity:Number.isInteger(rarity) && rarity>=1 && rarity<=6 ? rarity : undefined,
      elite:op.elite, level:op.level, potential:op.potential, mainSkillLevel:op.skill,
      skills:op.mastery.map((level,i)=>({id:op.skill_ids?.[i],level})),
      equips:Object.entries(op.modules || {}).filter(([key])=>["X","Y","A","D","B"].includes(key))
        .map(([type,level])=>({id:op.module_ids?.[type],type,level}))
    };
  });
}

function openYituliu(trigger) {
  const identity = toolsIdentity, tag = profileSession?.tag, profile = state.profile;
  const current = () => toolsReady() && tag && tag === profileSession?.tag && toolsIdentity === identity &&
    !toolsReloadAfterSave && !profileSession.pending && profileSession.savedVersion === profileEditVersion;
  if (!current()) return showError(Error("请先保存并载入当前配置。"));
  const dialog = document.createElement("dialog");
  dialog.className = "operFile";
  dialog.setAttribute("aria-label", "一图流练度");
  dialog.innerHTML = `<div class="operFileHead"><h3>一图流练度</h3><button type="button" data-close>关闭</button></div>
    <p>当前配置 · <bdi>${escapeHtml(profile.name)}</bdi> · ${escapeHtml(profile.adb?.client_type || "")}</p>
    <p>请确认令牌对应当前游戏账号。手动输入的令牌仅本次使用。练度单独保存在当前配置下，不覆盖游戏识别。</p>
    ${TOOLS_STATE.yituliuQueueAvailable === true ? `<div class="operFileControls">
      <button type="button" data-host-sync>使用主机凭据同步</button><span>使用当前配置的凭据，立即读取练度。</span></div>` : ""}
    <div class="operFileControls"><input type="password" autocomplete="off" maxlength="1024" aria-label="一图流 OpenAPI 令牌" placeholder="有读取权限的 OpenAPI 令牌">
      <button type="button" data-sync>验证并同步</button></div>
    <p role="status"></p><div data-record></div>`;
  document.body.append(dialog);
  const field = dialog.querySelector("input"), sync = dialog.querySelector("[data-sync]");
  const host = dialog.querySelector("[data-host-sync]");
  const status = dialog.querySelector('[role="status"]'), block = dialog.querySelector("[data-record]");
  let snapshot = TOOLS_STATE.yituliu;
  const draw = () => {
    if (!snapshot?.operators?.length) {
      block.textContent = "还没有一图流记录。";
      return;
    }
    const stamp = toolSnapshotDate(snapshot.synced_at);
    block.innerHTML = `<div class="operFileControls"><strong>${snapshot.operators.length} 人 · ${escapeHtml(stamp)}</strong>
      <button type="button" data-clear>清除此记录</button></div>
      <label><input type="checkbox" data-assist ${TOOLS_STATE.yituliuReview === snapshot.version ? "checked" : ""}> 本次在自动战斗预览中按这份练度试排</label>
      <p>试排只影响预览。要让核心使用练度，请在自动编队下单独勾选辅助编队。切换配置或刷新后需重新选择。同步跳过 ${Number(snapshot.skipped) || 0} 名本地未收录的干员。</p>
      <section data-training-table></section>`;
    const version = snapshot.version;
    wireOperFileRows(block.querySelector("[data-training-table]"), trainingTableRows(snapshot.operators), () => {
      if (!current() || TOOLS_STATE.yituliu?.version !== version) {
        dialog.close();
        return false;
      }
      return !block.inert && (state.currentView === "copilot" || (state.currentView === "tools" && TOOLS_STATE.tab === 1));
    });
    block.querySelector("[data-assist]").onchange = e => {
      if (!current() || snapshot.version !== TOOLS_STATE.yituliu?.version) return dialog.close();
      TOOLS_STATE.yituliuReview = e.target.checked ? snapshot.version : "";
    };
    block.querySelector("[data-clear]").onclick = () => {
      if (window.confirm("清除当前配置的一图流练度记录？游戏识别结果会保留。")) submit("clear");
    };
  };
  function setBusy(busy) {
    block.inert = busy;
    field.disabled = sync.disabled = busy || !window.isSecureContext;
    if (host) host.disabled = sync.disabled;
  }
  async function submit(mode) {
    const clear = mode === "clear", useHost = mode === "host";
    if (block.inert || (!clear && !window.isSecureContext)) return;
    if (!current() || snapshot?.version !== TOOLS_STATE.yituliu?.version) return dialog.close();
    if (useHost && TOOLS_STATE.yituliuQueueAvailable !== true) return dialog.close();
    if (mode === "token" && !field.value.trim()) {
      status.textContent = "请填写一图流 OpenAPI 令牌。";
      return;
    }
    const action = clear ? {clear:true} : useHost ? {use_host:true} : {token:field.value.trim()};
    const body = JSON.stringify({version:snapshot?.version || "", ...action});
    field.value = "";
    setBusy(true);
    status.textContent = clear ? "正在清除…" : "正在核对令牌并拉取练度…";
    try {
      const result = await api(`/api/tools/yituliu?profile_name=${encodeURIComponent(profile.name)}`, {
        method:"POST", headers:{"X-MAA-Tools-Identity":identity,"If-Match":tag}, body, cache:"no-store", redirect:"error"
      });
      if (!current() || result.identity !== identity || TOOLS_STATE.yituliu?.version !== snapshot?.version) {
        dialog.close();
        return;
      }
      ++toolsReadId;
      TOOLS_STATE.yituliuReview = "";
      TOOLS_STATE.yituliuAssist = "";
      TOOLS_STATE.yituliu = snapshot = result.yituliu;
      if (typeof refreshCopilotTraining === "function") refreshCopilotTraining();
      draw();
      status.textContent = clear ? "已清除一图流记录。" : "同步成功。请核对干员和练度后选择是否用于试排。";
    } catch (error) {
      // Never render raw responses or proxy diagnostics from a credential-bearing request.
      status.textContent = "同步未确认，请核对网络并刷新记录。";
      if ([400,409,412].includes(error.status)) {
        try {
          const detail = JSON.parse(error.message).detail;
          if (typeof detail === "string") status.textContent = detail;
        } catch {}
      }
    } finally {
      setBusy(false);
    }
  }
  setBusy(false);
  if (sync.disabled) {
    status.textContent = "请通过 HTTPS 或本机地址打开控制台后同步。";
  }
  sync.onclick = () => submit("token");
  if (host) host.onclick = () => submit("host");
  dialog.querySelector("[data-close]").onclick = () => dialog.close();
  dialog.onclose = () => {
    field.value = "";
    dialog.remove();
    if (trigger.isConnected) trigger.focus();
    else if (state.currentView === "copilot") document.querySelector("[data-cp-training]")?.focus();
  };
  draw();
  dialog.showModal();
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

let operAvatarTimer, operAvatarRequest;

function loadOperAvatars(list) {
  if (operAvatarTimer) clearTimeout(operAvatarTimer);
  operAvatarRequest?.abort();
  operAvatarTimer = operAvatarRequest = null;
  if (!list || !TOOLS_STATE.operAvatarMode) return;
  const slots = Array.from(list.querySelectorAll("[data-oper-avatar]"));
  const ids = Array.from(new Set(slots.map(slot => slot.dataset.operAvatar)));
  if (!ids.length) return;
  // Coalesce typing. Never attach a late response to another filter, page or profile.
  operAvatarTimer = setTimeout(async () => {
    if (!list.isConnected || TOOLS_STATE.tab !== 1 || !TOOLS_STATE.operAvatarMode) return;
    const request = operAvatarRequest = new AbortController();
    try {
      const images = await api("/api/tools/oper-avatars", {
        method:"POST", redirect:"error", body:JSON.stringify({ids}), signal:request.signal
      });
      if (request.signal.aborted || !list.isConnected || !TOOLS_STATE.operAvatarMode) return;
      for (const slot of slots) {
        const png = images?.[slot.dataset.operAvatar];
        if (!slot.isConnected || typeof png !== "string" || png.length > 87400 ||
            !/^iVBORw0KGgo[A-Za-z0-9+/]*={0,2}$/.test(png)) continue;
        const img = document.createElement("img");
        img.alt = "";
        img.decoding = "async";
        img.onload = () => {
          if (slot.isConnected && !request.signal.aborted) slot.replaceChildren(img);
        };
        img.src = "data:image/png;base64," + png;
      }
    } catch {
      // Text and the local placeholder remain usable offline and on older servers.
    }
  }, 150);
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
    if (TOOLS_STATE.operAvatarMode) {
      const template = id.length <= 64 && /^char_[0-9]+_[A-Za-z0-9_]+$/.test(id) && operMetadata(op,index);
      return `<div class="operRow operCard${own ? "" : " unowned"}">
        <span aria-hidden="true" class="operPortrait"${template ? ` data-oper-avatar="${escapeHtml(id)}"` : ""}>${escapeHtml(Array.from(name)[0] || "?")}</span>
        <span class="operName"><bdi>${escapeHtml(name)}</bdi>${id ? `<small>${escapeHtml(id)}</small>` : ""}</span>
        <span class="operMeta">${[profession,rarity,elite,level,potential].filter(Boolean).join(" ")}</span></div>`;
    }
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
       aria-pressed="${s.operListTab === key}" data-tools-oper-tab="${key}">${label} (${count})</button>`).join("")}
      <button type="button" data-oper-page="avatars" aria-pressed="${s.operAvatarMode === true}"
       title="仅使用本地资源中的头像，缺图时显示首字">头像模式</button></div>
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
    <div class="operList${s.operAvatarMode ? " operCards" : ""}" tabindex="0" aria-label="干员列表">${result.rows}</div>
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
  if (nav === "avatars") {
    TOOLS_STATE.operAvatarMode = !TOOLS_STATE.operAvatarMode;
    control.setAttribute("aria-pressed", String(TOOLS_STATE.operAvatarMode));
    persistToolsState();
  }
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
  if (nav !== "avatars") filter.page = nav === "next" ? filter.page + 1 : nav === "prev" ? filter.page - 1 : 0;
  const result = operPage();
  filter.page = result.page;
  const list = panel.querySelector(".operList");
  list.classList.toggle("operCards", !!TOOLS_STATE.operAvatarMode);
  list.innerHTML = result.rows;
  loadOperAvatars(list);
  list.scrollTop = 0;
  panel.querySelector('[role="status"]').textContent = result.status;
  panel.querySelector('[data-oper-page="prev"]').disabled = result.page === 0;
  panel.querySelector('[data-oper-page="next"]').disabled = result.page + 1 >= result.pages;
  if (control.disabled) list.focus({preventScroll:true});
}
