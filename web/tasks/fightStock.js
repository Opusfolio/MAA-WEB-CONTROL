// A calculator, not a saved inventory claim. Recheck the same version and
// quantity on the second click before turning a gap into a fixed stop rule.
const fightStockDrafts = new WeakMap();

function fightStockMarkup() {
  return `<details class="fightStock">
    <summary>按库存缺口换算</summary>
    <p>只查当前配置的账面库存，不启动识别。离线消耗后请先更新仓库。</p>
    <label>目标库存<input type="text" inputmode="numeric" data-stock-total autocomplete="off" placeholder="1–999999" /></label>
    <p role="status" data-stock-result></p>
    <div class="fightSeriesActions">
      <button type="button" data-fight-stock="read">计算缺口</button>
      <button type="button" data-fight-stock="apply" hidden>填入固定掉落量</button>
    </div>
    <p>只改本行数量，沿用「指定材料」开关。固定数量不会随库存变化；动态补缺请用手动队列。</p>
  </details>`;
}

function resetFightStock(input) {
  if (!input.matches("[data-stock-total],[data-drop-id],[data-drop-count]")) return;
  const row = input.closest("[data-drop-row]");
  if (!row) return;
  fightStockDrafts.delete(row);
  row.querySelector("[data-stock-result]").textContent = "";
  row.querySelector('[data-fight-stock="apply"]').hidden = true;
}

async function editFightStock(button) {
  const row = button.closest("[data-drop-row]");
  if (!row?.isConnected || isProfileEditingLocked()) return;
  const status = row.querySelector("[data-stock-result]");
  const apply = row.querySelector('[data-fight-stock="apply"]');
  const previous = fightStockDrafts.get(row);
  if (previous?.pending) return;
  const ticket = { pending: true };
  fightStockDrafts.set(row, ticket);
  apply.hidden = true;
  const session = profileSession, version = profileEditVersion, task = selectedTask();
  const item = row.querySelector("[data-drop-id]"), total = row.querySelector("[data-stock-total]");
  const amount = row.querySelector("[data-drop-count]");
  const key = item.value.trim(), requested = total.value.trim(), original = amount.value;
  const effective = () => session === profileSession && session.savedVersion === version && !session.conflict
    && profileEditVersion === version && state.currentView === "basement" && !isProfileEditingLocked()
    && task === selectedTask() && task.type === "Fight" && row.isConnected && item.value.trim() === key
    && total.value.trim() === requested && amount.value === original && !session.pending;
  try {
    if (!/^[1-9]\d{0,15}$/.test(key)) throw new Error("请先选择本行材料。");
    if (!/^[1-9]\d{0,5}$/.test(requested)) throw new Error("目标库存须为 1–999999 的整数。");
    checkProfileSession(session);
    if (!effective()) throw new Error("请等配置保存完成后再计算。");
    const tag = session.tag;
    status.textContent = "正在核对库存…";
    const data = await profileRequest(session, `${profileUrl(session.name)}/fight-stock/${key}`,
      { method: "GET", redirect: "error", cache: "no-store" });
    if (fightStockDrafts.get(row) !== ticket) return;
    if (!effective() || tag !== session.tag) throw new Error("配置或输入已变化，请重新计算。");
    if (data?.item_id !== key || !Number.isSafeInteger(data.count) || data.count < 0 ||
        typeof data.scanned !== "string" || !Number.isFinite(Date.parse(data.scanned))) {
      throw new Error("无可信库存记录，未按零换算。请先完成仓库识别。");
    }
    const gap = Number(requested) - data.count;
    const note = `仓库识别：${new Date(data.scanned).toLocaleString()}。账面 ${data.count} / 目标 ${requested}，`;
    const proof = JSON.stringify([tag, version, key, requested, original, data.scanned, data.count]);
    const applying = button === apply;
    if (gap <= 0) throw new Error(note + "已达标，保留原数量。");
    if (!applying || previous?.proof !== proof) {
      status.textContent = (applying ? "记录已变化，请重核。" : "") + note + `还缺 ${gap}。`;
      apply.textContent = `填入固定掉落 ${gap} 个`;
      apply.hidden = false;
      ticket.proof = proof;
      return;
    }
    // Don't round-trip controls unrelated to materials into a legacy profile.
    const changes = {};
    amount.value = String(gap);
    try {
      collectFightDrops(task.params, changes);
      if (changes.drops?.[key] !== gap) throw new Error("材料列表有变化，请重新核对。");
    } catch (error) {
      amount.value = original;
      throw error;
    }
    task.params.drops = changes.drops;
    task.params.use_drops = $("paramUseDrops").checked;
    for (const k of ["drop", "drop_count", "drop_quantity"]) delete task.params[k];
    lastTaskForm = taskFormValues();
    status.textContent = note + `已填入 ${gap} 个。${task.params.use_drops ? "" : "指定材料仍未启用。"}`;
    renderTasks();
    scheduleSave();
  } catch (error) {
    if (fightStockDrafts.get(row) === ticket) {
      status.textContent = error.status ? "未能读取该材料的库存，请核对配置和材料。" : error.message;
    }
  } finally { ticket.pending = false; }
}
