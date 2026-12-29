// Compare only the two server-confirmed snapshots, never live recognition fragments.
function depotItemMap(items) {
  if (!Array.isArray(items) || !items.length) return null;
  const result = new Map();
  for (const item of items) {
    const id = item?.itemId;
    if (typeof id !== "string" || !id || id.trim() !== id || result.has(id) ||
        !Number.isSafeInteger(item.count) || item.count < 0) return null;
    result.set(id, item);
  }
  return result;
}

// The grid is only a view of the last completed scan. Sort copies so
// planning, history comparison and exports keep the full snapshot.
function validDepotGains(items,gains) {
  if (!gains || typeof gains!=="object" || Array.isArray(gains)) return false;
  const map=depotItemMap(items);
  return !!map && Object.entries(gains).every(([id,n])=>map.has(id) && Number.isSafeInteger(n) && n>0 &&
    Number.isSafeInteger(map.get(id).count+n));
}

function depotBrowseRows(items,options,filter,gains=null) {
  const map=depotItemMap(items);
  if (!map) return null;
  const include=filter.gains && validDepotGains(items,gains);
  const ids=options?.report_item_order;
  const order=new Map((Array.isArray(ids)?ids:[]).map((id,i)=>[id,i]));
  const materials=new Set(Array.isArray(options?.report_material_ids)?options.report_material_ids:[]);
  const names=new Map();
  for (const item of Array.isArray(options?.drops)?options.drops:[]) {
    if (item?.value && typeof item.label==="string") names.set(item.value,item.label);
  }
  const norm=text=>String(text??"").normalize("NFKC").trim().toLowerCase();
  const query=norm(filter.text);
  const rows=[];
  for (const [itemId,item] of map) {
    const label=names.get(itemId);
    const itemName=typeof item.itemName==="string" && item.itemName.trim() ? item.itemName : label || itemId;
    if (query && ![itemName,itemId,label].some(s=>norm(s).includes(query))) continue;
    if (filter.kind==="material" && !materials.has(itemId)) continue;
    const gain=include && Object.hasOwn(gains,itemId) ? gains[itemId] : 0;
    const count=item.count+gain;
    if (filter.kind==="zero" && count!==0) continue;
    if (filter.kind==="positive" && count===0) continue;
    rows.push({itemId,itemName,count,gain});
  }
  const priority=item=>order.get(item.itemId)??Infinity;
  const compare=(a,b)=>{
    const x=a.itemId.toUpperCase(),y=b.itemId.toUpperCase();
    return x<y ? -1 : x>y ? 1 : 0;
  };
  if (filter.sort!=="scan") rows.sort((a,b)=>{
    const diff=filter.sort==="less" ? a.count-b.count : filter.sort==="more" ? b.count-a.count : 0;
    return diff || priority(a)-priority(b) || compare(a,b);
  });
  return rows;
}

function depotBrowseResult(filter) {
  const client=typeof activeClientType==="function" ? activeClientType() : "";
  const options=typeof UI_OPTIONS!=="undefined" ? UI_OPTIONS?.by_client?.[client] : null;
  const rows=depotBrowseRows(TOOLS_STATE.depotItems,options,filter,TOOLS_STATE.depotGains);
  if (!rows) return '<p role="alert">库存记录异常，请重新识别。</p>';
  const status=filter.kind==="material" && !options?.report_material_ids?.length ? "当前区服没有养成材料分类资料" :
    `匹配 ${rows.length} / ${TOOLS_STATE.depotItems.length} 种物品`;
  return `<p role="status">${status}</p>
    <div class="cardGrid depotGrid" aria-label="仓库识别结果">${rows.map(renderDepotItem).join("")}</div>`;
}

function renderDepotBrowse() {
  const gains=TOOLS_STATE.depotGains;
  const valid=validDepotGains(TOOLS_STATE.depotItems,gains);
  const count=valid ? Object.keys(gains).length : 0;
  return `<section class="depotBrowse" aria-label="查找库存">
    ${count ? `<label class="toolCheck"><input type="checkbox" data-depot-gains>计入本次扫描后已确认的作战掉落（${count} 种）</label>` :
      `<p class="formNote">${valid ? "当前扫描后暂无可列出的掉落增量。" : "没有与本次扫描匹配的完整结算，仅显示扫描值。"}</p>`}
    <div class="depotFilters">
      <input type="search" maxlength="128" data-depot-query aria-label="查找库存物品" placeholder="物品名或 ID">
      <select data-depot-kind aria-label="库存范围"><option value="">全部物品</option>
        <option value="material">养成材料</option><option value="positive">数量大于零</option><option value="zero">数量为零</option></select>
      <select data-depot-order aria-label="库存顺序"><option value="game">游戏内顺序</option>
        <option value="less">数量从少到多</option><option value="more">数量从多到少</option><option value="scan">识别顺序</option></select>
      <button type="button" data-depot-clear>清除筛选</button>
    </div>
    <p class="formNote">仅影响下方库存卡片，导出和上次对比仍用扫描值。掉落仅含有扫描基准的物品，按刷新时的账本计算，不含游戏外操作。数量为零仅指明确识别为零的物品。</p>
    <div data-depot-results>${depotBrowseResult({})}</div>
  </section>`;
}

function updateDepotBrowse(control) {
  const root=control.closest(".depotBrowse");
  if (!root || !control.isConnected || TOOLS_STATE.tab!==2 || !toolsReady()) return;
  const query=root.querySelector("[data-depot-query]"), kind=root.querySelector("[data-depot-kind]");
  const order=root.querySelector("[data-depot-order]");
  const toggle=root.querySelector("[data-depot-gains]");
  if (control.dataset.depotClear!==undefined) {
    query.value=""; kind.value=""; order.value="game"; query.focus();
  }
  root.querySelector("[data-depot-results]").innerHTML=depotBrowseResult({text:query.value,kind:kind.value,sort:order.value,gains:toggle?.checked});
}

function depotChanges(current, previous) {
  const before = depotItemMap(previous?.items);
  const after = depotItemMap(current?.items);
  if (!before || !after || (current.scan_id && current.scan_id === previous.scan_id)) return null;
  const rows = [];
  for (const id of new Set([...after.keys(), ...before.keys()])) {
    const oldItem = before.get(id), newItem = after.get(id);
    const oldCount = oldItem?.count ?? 0, newCount = newItem?.count ?? 0;
    const delta = newCount - oldCount;
    if (!delta) continue;
    const name = newItem?.itemName || oldItem?.itemName || id;
    const kind = !oldItem ? "新增" : !newItem ? "消失" : delta > 0 ? "增加" : "减少";
    rows.push({ id, name, oldCount, newCount, delta, kind });
  }
  return rows.sort((a, b) => b.delta - a.delta || a.id.localeCompare(b.id));
}

function renderDepotDiff(depot) {
  if (!depot?.previous) {
    return depotItemMap(depot?.items) ? `<p class="formNote">首次完整识别。下次识别成功后将显示库存变化。</p>` : "";
  }
  const rows = depotChanges(depot, depot.previous);
  if (!rows) return "";
  if (!rows.length) return `<p class="formNote">最近两次完整识别的物品数量相同。</p>`;
  const added = rows.filter(row => row.delta > 0).length;
  const stamp = escapeHtml(String(depot.previous.synced_at || ""));
  const body = rows.map(row => `<tr>
    <td>${escapeHtml(String(row.name))}</td><td>${row.oldCount}</td><td>${row.newCount}</td>
    <td>${row.kind} <strong>${row.delta > 0 ? "+" : ""}${row.delta}</strong></td>
  </tr>`).join("");
  return `<details open class="depotDiff">
    <summary>与上次相比：增加 ${added} 种，减少 ${rows.length - added} 种</summary>
    <p class="formNote">${stamp ? `上次识别：${stamp}。` : ""}未识别到的物品按 0 计算，差异不一定代表实际消耗。</p>
    <table class="recordsTable" aria-label="仓库物品增减明细">
      <thead><tr><th scope="col">物品</th><th scope="col">上次</th><th scope="col">本次</th><th scope="col">变化</th></tr></thead>
      <tbody>${body}</tbody>
    </table>
  </details>`;
}
