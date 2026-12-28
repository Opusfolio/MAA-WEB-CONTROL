// Of the user's list, only item IDs cross the server boundary. A row describes
// consumption, not another stockpile threshold or an instruction to fight.
function materialNames(options) {
  const names = new Map();
  for (const option of options) {
    const {value, label} = normalizeOption(option);
    if (!inventoryItem(value) || !label || label.length > 128 || /[\p{C}\p{Zl}\p{Zp}]/u.test(label)) continue;
    names.set(value, !names.has(value) || names.get(value) === label ? label : "");
  }
  return names;
}

function materialLine(names, item, amount, purpose) {
  const text = item.trim();
  let key = text;
  if (!/^\d+$/.test(text)) {
    const matches = [...names].filter(([,name]) => name && name === text);
    if (matches.length !== 1) throw new Error("请从列表选择材料，或输入唯一名称或材料 ID。");
    key = matches[0][0];
  }
  if (!inventoryItem(key)) throw new Error("请核对材料 ID，仅支持可作为掉落目标的材料。");
  if (!/^[1-9]\d{0,5}$/.test(amount)) throw new Error("每行所需数量请填 1–999999 的整数。");
  if (/[\p{C}\p{Zl}\p{Zp}]/u.test(purpose) || [...purpose.trim()].length > 48) {
    throw new Error("用途限 48 字，不能包含控制符、换行或隐藏字符。");
  }
  return {key, amount:Number(amount), purpose:purpose.trim()};
}

function parseMaterialPlan(text) {
  if (typeof text !== "string" || text.length > 8192) throw new Error("需求清单太长，请拆分后核对。");
  const lines = [], totals = new Map();
  for (const [i, raw] of text.split(/\r?\n/).entries()) {
    if (/^ *$/.test(raw)) continue;
    if (lines.length >= 50) throw new Error("一次最多 50 行需求，请分批核对。");
    const parts = /^ *([1-9]\d{0,15}) *[:：] *([1-9]\d{0,5})(?: (.*))?$/u.exec(raw);
    if (!parts) throw new Error(`第 ${i+1} 行请填「材料ID:数量 用途」，数量为 1–999999。`);
    let line;
    try { line = materialLine(null, parts[1], parts[2], parts[3] || ""); }
    catch (error) { throw new Error(`第 ${i+1} 行：${error.message}`); }
    totals.set(line.key, (totals.get(line.key) || 0) + line.amount);
    lines.push({...line, number:i+1});
  }
  if (!lines.length) throw new Error("请先添加材料需求。");
  return {lines, totals, items:[...totals.keys()]};
}

function materialText(lines) {
  return lines.map(line => `${line.key}:${line.amount}${line.purpose ? " " + line.purpose : ""}`).join("\n");
}

function materialAllocation(plan, data, identity) {
  const {items, totals, lines} = plan;
  if (!identity || identity !== data?.identity || !runTime(data.as_of) || !Array.isArray(data.rows) ||
      data.rows.length !== items.length) return null;
  const age = runSeconds({started_at:data.scanned_at, ended_at:data.as_of});
  if (data.scanned_at !== null && age === null) return null;
  const remaining = new Map(), summary = [], first = new Map();
  for (const [i, key] of items.entries()) {
    const row = data.rows[i], stock = row?.count;
    if (row?.item_id !== key || (stock !== null && (!data.scanned_at || !Number.isSafeInteger(stock) ||
        stock < 0 || stock > 2147483647))) return null;
    const total = totals.get(key);
    summary.push({key, total, stock, gap:stock === null ? null : Math.max(0, total-stock)});
    remaining.set(key, stock);
  }
  const details = lines.map(line => {
    const available = remaining.get(line.key);
    if (available === null) return {...line, allocated:null, gap:null};
    if (!first.has(line.key) && available > 0) first.set(line.key, line.number);
    const allocated = Math.min(line.amount, available);
    remaining.set(line.key, available-allocated);
    const before = first.get(line.key);
    return {...line, allocated, gap:line.amount-allocated,
      ...(allocated < line.amount && before && before < line.number ? {before} : {})};
  });
  return {summary, details, scanned:data.scanned_at, asOf:data.as_of, age};
}

function prioritizeMaterial(source, result, number) {
  const row = result.details.find(r => r.number === number);
  if (!row?.before) return null;
  const lines = source.split("\n");
  const [moved] = lines.splice(row.number - 1, 1);
  lines.splice(row.before - 1, 0, moved);
  return lines.join("\n");
}

function materialPurposes(details) {
  const groups = new Map();
  for (const {purpose, key, gap} of details) {
    if (!purpose) continue;
    if (!groups.has(purpose)) groups.set(purpose, new Map());
    const needs = groups.get(purpose);
    needs.set(key, gap === null ? null : (needs.get(key) || 0) + gap);
  }
  return groups;
}

function materialSummary(result, names, guidance = "") {
  const {summary, details, scanned, asOf} = result;
  const missing = summary.filter(r => r.gap > 0).length, unknown = summary.filter(r => r.gap === null).length;
  const item = key => names.get(key) ? `${escapeHtml(names.get(key))}（${key}）` : `ID ${key}`;
  const gap = value => value === null ? '<b class="materialWarn">缺口未知</b>' :
    value > 0 ? `<b class="materialWarn">缺 ${value}</b>` : '<b>账面够用</b>';
  const purposes = materialPurposes(details);
  const goals = [...purposes].map(([purpose, needs]) => {
    const gaps = [...needs].filter(([,n]) => n !== 0).map(([key,n]) => `${item(key)} ${gap(n)}`);
    return `<div class="materialRow"><strong>${escapeHtml(purpose)}</strong><span>${gaps.join("；") || "所列材料账面够用"}</span></div>`;
  }).join("");
  return `<section><h3>按材料汇总 · ${summary.length} 种</h3>
    <p>账面够用 ${summary.length-missing-unknown} 种 · 不足 ${missing} 种 · 未知 ${unknown} 种</p>
    <p>${scanned ? `仓库识别 ${scanned}，含此后已确认的账面变动。` : "没有可信仓库基准，未按零计算。"}读取时间 ${asOf}。</p>
    ${result.age >= 86400 ? `<p class="materialWarn">仓库识别已过去 ${Math.floor(result.age/86400)} 天，请核实是否仍适用。</p>` : ""}
    <p>账面不是实时库存。切号、线下消耗或识别过旧时请先单独更新仓库。不会合成或折算其他材料。</p>
    ${summary.map(r=>`<div class="materialRow"><strong>${item(r.key)}</strong><span>需要 ${r.total} · 账面 ${r.stock ?? "未知"}</span>${gap(r.gap)}</div>`).join("")}
    </section>${guidance}${goals ? `<section><h3>各用途还缺什么</h3><p>按行分配后合并同名用途，未填写用途的行仍参与分配。</p>${goals}</section>` : ""}
    <section><h3>按清单顺序分配</h3><p>前面的行优先。同一份库存只分配一次，不实际扣除。点「同料优先」仅将该行移至首个同种材料之前，需重新核对。</p>
    ${details.map(r=>`<div class="materialRow"><strong>第 ${r.number} 行${r.purpose ? ` · ${escapeHtml(r.purpose)}` : ""}</strong>
      <span>${item(r.key)} · 需要 ${r.amount} · 可分 ${r.allocated ?? "未知"}</span>${gap(r.gap)}
      ${r.before ? `<button type="button" data-material-first="${r.number}" aria-label="同料优先：第 ${r.number} 行移至第 ${r.before} 行之前">同料优先</button>` : ""}</div>`).join("")}</section>`;
}
