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
