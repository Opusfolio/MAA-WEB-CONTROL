// Local downloads only. Export public columns, never the raw tool state or run records.
function snapshotExportBar(kind) {
  const roster = kind === "oper";
  const disabled = (roster ? TOOLS_STATE.operDone : TOOLS_STATE.depotDone && TOOLS_STATE.depotItems.length) ? "" : " disabled";
  const title = roster ? "完整干员表（含未拥有，不受筛选影响）" : "当前库存表（不含历史记录）";
  return `<div class="snapshotExport"><span>${title}</span>
    <select aria-label="${roster ? "干员" : "库存"}导出格式"${disabled}>
      ${roster ? '<option value="json">JSON 文件</option><option value="copy">复制 JSON</option>' : ""}
      <option value="csv">CSV 文件</option><option value="md">Markdown 文件</option>
    </select>
    <button type="button" data-snapshot-export="${kind}"${disabled}>导出</button>
    ${roster ? '<button type="button" data-oper-local aria-haspopup="dialog">查看本地 JSON</button><button type="button" data-yituliu-open aria-haspopup="dialog">一图流练度</button>' : ""}
  </div>`;
}

function snapshotText(value) {
  return typeof value === "string" && value && value.length <= 256 && value === value.trim() &&
    !/[\p{Cc}\p{Cf}\p{Cs}]/u.test(value);
}

function operExportList() {
  const s = TOOLS_STATE;
  if (!s.operDone || !s.operOwnList.length || s.operOwnList.length + s.operNotOwnList.length > 4096) {
    throw Error("请先完成一次干员识别。");
  }
  const seen = new Set(), ownedNames = new Set(), rows = [];
  const catalogue = operCatalogue();
  for (const [list, own] of [[s.operOwnList,true], [s.operNotOwnList,false]]) {
    for (const op of list) {
      if (!snapshotText(op?.id) || !snapshotText(op.name) || op.own !== own || seen.has(op.id)) {
        throw Error("干员编号、姓名或拥有状态异常，请重新识别。");
      }
      seen.add(op.id);
      if (own) ownedNames.add(op.name);
      else if (ownedNames.has(op.name)) continue;
      const display = operLabel(op,catalogue);
      const row = {id:op.id, name:snapshotText(display) ? display : op.name, own};
      for (const [key, low, high] of [["rarity",1,6],["elite",0,2],["level",1,90],["potential",1,6]]) {
        const value = op[key];
        if ((own || key === "rarity") && Number.isInteger(value) && value >= low && value <= high) row[key] = value;
      }
      rows.push(row);
    }
  }
  return rows;
}

function snapshotTable(columns, rows, format) {
  if (format === "csv") {
    const cell = value => {
      const text = String(value ?? "");
      const guard = /^[\s\p{Cc}\p{Cf}]*[=+@\-＝＋＠－]/u.test(text) ? "'" : "";
      return '"' + guard + text.replaceAll('"','""') + '"';
    };
    return "\ufeff" + [columns,...rows].map(row => row.map(cell).join(",")).join("\r\n");
  }
  if (format !== "md") throw Error("请重新选择导出格式。");
  // Keep punctuation in user-supplied labels literal inside Markdown tables.
  const cell = value => String(value ?? "").replace(/[&<>|\\`*_\[\]~!]/g, ch => "&#" + ch.charCodeAt(0) + ";");
  return [columns,columns.map(()=>"---"),...rows].map(row => "| " + row.map(cell).join(" | ") + " |").join("\n");
}

function snapshotFile(kind, format) {
  if (kind === "oper") {
    const items = operExportList();
    const text = ["json","copy"].includes(format) ? JSON.stringify(items,null,2) :
      snapshotTable(["干员名","ID","星级","精英阶段","等级","拥有","潜能"],
        items.map(op=>[op.name,op.id,op.rarity,op.elite,op.level,op.own ? "是" : "否",op.potential]), format);
    return {text, file:"Arknights_OperBox_Export." + (format === "copy" ? "json" : format), count:items.length};
  }
  if (kind !== "depot" || !["md","csv"].includes(format)) throw Error("请重新选择导出格式。");
  const items = TOOLS_STATE.depotDone && depotItemMap(TOOLS_STATE.depotItems);
  if (!items) throw Error("库存为空或记录异常，请重新识别。");
  const rows = Array.from(items.values(), item => {
    if (!snapshotText(item.itemId)) throw Error("库存记录含无效材料编号，请重新识别。");
    return [item.itemId, snapshotText(item.itemName) ? item.itemName : item.itemId, item.count];
  });
  return {text:snapshotTable(["ID","Name","Count"],rows,format), file:"Arknights_Depot_Export." + format, count:rows.length};
}

async function exportToolSnapshot(button) {
  const kind = button.dataset.snapshotExport;
  if (!button.isConnected || button.disabled || state.currentView !== "tools" ||
      TOOLS_STATE.tab !== (kind === "oper" ? 1 : 2)) return;
  const session = profileSession;
  if (!toolsReady() || !session || session.pending || session.deferred || session.savedVersion !== profileEditVersion) {
    return showNotice("配置正在变化，请等待保存并重新载入识别结果。", "warning");
  }
  const format = button.closest(".snapshotExport").querySelector("select").value;
  try {
    const {text, file, count} = snapshotFile(kind, format);
    if (format === "copy") {
      const copied = await copyTextToClipboard(text);
      if (!button.isConnected || session !== profileSession || !toolsReady()) return;
      if (copied) return showNotice(`已复制完整干员表，共 ${count} 条。`, "success");
      return showNotice("无法写入剪贴板，请选择 JSON 文件导出。", "warning");
    }
    downloadTextFile(text, file);
    showNotice(`已请求下载 ${count} 条记录，请查看浏览器下载列表。`, "success");
  } catch (error) {
    showNotice(error.message || "导出失败，请检查识别记录。", "warning");
  }
}
