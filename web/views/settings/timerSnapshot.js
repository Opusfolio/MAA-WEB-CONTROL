// 仅在弹窗存活期间保留核对结果和来源版本；不读取或保存正在编辑的 profile。
let timerSnapshot = null;
const TIMER_SNAPSHOT_ACTIONS = { pin: "timerSnapshotPin", sync: "timerSnapshotSync", follow: "timerSnapshotFollow" };
const TIMER_SNAPSHOT_STALE = "定时设置已变化或尚未保存。请关闭后刷新定时配置，再重新核对。";

function timerSnapshotStrings(items) {
  return Array.isArray(items) && items.every((item) => typeof item === "string");
}

function timerSnapshotList(items, className = "") {
  return items.length ? `<ul class="${className}">${items.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul>` : "";
}

function timerSnapshotSummary(title, summary) {
  if (summary === null) return `<section><h3>${title}</h3><p>无可用校验结果，消耗未知。</p></section>`;
  const { client_type, game_day, post_action, rows, budget, warnings, risks } = summary;
  const labels = { ready: "预计执行", conditional: "条件执行", skipped: "跳过" };
  if (!timerSnapshotStrings([client_type, game_day, post_action]) || !timerSnapshotStrings(warnings)
      || !timerSnapshotStrings(risks) || !Array.isArray(rows) || !rows.every(row => row
        && timerSnapshotStrings([row.type, row.detail, row.status]) && Object.hasOwn(labels, row.status))
      || !budget || ![budget.medicine, budget.stone, budget.recruit].every(n => Number.isSafeInteger(n) && n >= 0)
      || ![budget.expiring, budget.expedited, budget.shopping, budget.unlimited, budget.unknown].every(flag => typeof flag === "boolean")) {
    throw new Error("校验结果不完整");
  }
  const flag = value => value ? "已启用" : "未启用";
  return `<section>
    <h3>${title}</h3>
    <p>区服 ${escapeHtml(client_type)} · 游戏日 ${escapeHtml(game_day)} · 完成后：${escapeHtml(post_action)}</p>
    <h4>已知消耗上限</h4>
    <p>理智药 ${budget.medicine} 瓶 · 源石 ${budget.stone} 颗 · 公招 ${budget.recruit} 次</p>
    <p>临期理智药${flag(budget.expiring)} · 加急许可${flag(budget.expedited)} · 信用购物${flag(budget.shopping)}</p>
    ${budget.unlimited ? '<p class="timerWarning">部分作战没有常规次数上限。</p>' : ""}
    ${budget.unknown ? '<p class="timerWarning">部分消耗无法预估。</p>' : ""}
    ${risks.length ? `<h4>风险</h4>${timerSnapshotList(risks, "snapshotRisk")}` : ""}
    ${warnings.length ? `<h4>提醒</h4>${timerSnapshotList(warnings, "timerWarning")}` : ""}
    <h4>模拟队列 · ${rows.length} 项</h4>
    <ol>${rows.map(row => `<li><strong>${escapeHtml(row.type)}</strong> · ${labels[row.status]}
      <p>${escapeHtml(row.detail)}</p></li>`).join("")}</ol>
  </section>`;
}

function renderTimerSnapshot(panel, data) {
  const { name, id, index, revision } = panel;
  const states = { available: "可用", missing: "缺失", invalid: "无效" };
  if (!data || data.slot_index !== index || data.revision !== revision || data.profile_name !== name
      || data.snapshot_id !== id || typeof data.source_state !== "string" || !Object.hasOwn(states, data.source_state)
      || typeof data.can_sync !== "boolean" || (data.source_state === "available") !== (data.source_etag !== null)
      || !timerSnapshotStrings(data.changes) || !timerSnapshotStrings(data.blockers)
      || (data.source_etag !== null && (typeof data.source_etag !== "string" || !/^"[^"\r\n]+"$/.test(data.source_etag)))
      || (id ? typeof data.created_at !== "string" || !Number.isFinite(Date.parse(data.created_at))
        : data.created_at !== null || data.current !== null)) {
    throw new Error("定时计划不匹配");
  }
  const { current, source, changes, blockers } = data;
  const available = data.source_state === "available" && source && data.source_etag && data.can_sync;
  const created = id ? new Date(data.created_at).toISOString().slice(0, 19).replace("T", " ") : "";
  const html = `${id ? `<p>固定时间：${created} UTC</p>` : ""}
    ${timerSnapshotList(blockers, "timerWarning")}
    ${id ? `<h3>与已保存来源的差异</h3>${timerSnapshotList(changes) || (source ? "未发现差异。" : "来源不可用，无法比较。")}` : ""}
    <p class="snapshotNote">以下仅为当前估算，不代表实际消耗或定时执行时的结果。</p>
    <div class="snapshotComparison">
      ${id ? timerSnapshotSummary("当前固定快照", current) : ""}
      ${timerSnapshotSummary("最新已保存来源", source)}
    </div>`;
  $("timerSnapshotStatus").textContent = `${id ? "已固定快照" : "跟随配置"} · 来源「${name}」${states[data.source_state]}`;
  $("timerSnapshotResult").innerHTML = html;
  panel.etag = data.source_etag;
  // 派发受阻不一定禁止更新标识。来源丢失时仍要允许解除固定，才能重新选择配置。
  panel.actions = [available && (id ? "sync" : "pin"), id && "follow"].filter(Boolean);
  for (const [action, button] of Object.entries(TIMER_SNAPSHOT_ACTIONS)) $(button).hidden = !panel.actions.includes(action);
  $("timerSnapshotActions").hidden = !panel.actions.length;
  syncTimerSnapshotLock();
}

function syncTimerSnapshotLock() {
  if (!timerSnapshot) return;
  const locked = isSettingsEditingLocked();
  $("timerSnapshotLocked").hidden = !locked;
  $("timerSnapshotClose").disabled = schedulerSnapshotSaving;
  for (const button of Object.values(TIMER_SNAPSHOT_ACTIONS)) $(button).disabled = locked || schedulerSnapshotSaving;
}

function clearTimerSnapshot() {
  $("timerSnapshotResult").replaceChildren();
  $("timerSnapshotStatus").textContent = "";
  $("timerSnapshotBody").scrollTop = 0;
  $("timerSnapshotActions").hidden = true;
  for (const button of Object.values(TIMER_SNAPSHOT_ACTIONS)) $(button).hidden = true;
}

function closeTimerSnapshot() {
  if (schedulerSnapshotSaving || !timerSnapshot) return;
  const panel = timerSnapshot;
  timerSnapshot = null;
  panel.controller.abort();
  const dialog = $("timerSnapshotDialog");
  if (dialog.open) dialog.close();
  clearTimerSnapshot();
  const target = schedulerEditingBlocked() ? "[data-scheduler-refresh]" : `[data-timer-snapshot="${panel.index}"]`;
  document.querySelector(target)?.focus();
}

function timerSnapshotError(panel, message) {
  if (timerSnapshot !== panel) return;
  clearTimerSnapshot();
  panel.actions = [];
  $("timerSnapshotStatus").textContent = message;
}

function timerSnapshotCurrent(panel) {
  if (timerSnapshot !== panel || !$("timerSnapshotDialog").open) return false;
  const binding = schedulerBindings[panel.index];
  if (state.currentView === "settings" && !schedulerEditingBlocked() && panel.save === schedulerSave
      && panel.request === schedulerRequest && panel.revision === schedulerRevision
      && panel.id === binding?.id && panel.name === binding.name && schedulerSavedInputs === schedulerInputs()
      && panel.postAction === JSON.stringify(currentPostActionPayload())) return true;
  timerSnapshotError(panel, TIMER_SNAPSHOT_STALE);
  return false;
}

async function openTimerSnapshot(index) {
  const dialog = $("timerSnapshotDialog");
  const binding = schedulerBindings[index];
  if (!dialog?.showModal || dialog.open || schedulerSnapshotSaving || schedulerEditingBlocked() || schedulerLegacy
      || !binding?.name || binding.id === undefined || binding.name !== SETTINGS_STATE.timers[index]?.config) return;
  const panel = timerSnapshot = {
    index, name: binding.name, id: binding.id, request: schedulerRequest, save: schedulerSave, actions: [],
    url: `/api/scheduler/slots/${index}/snapshot`, controller: new AbortController()
  };
  clearTimerSnapshot();
  $("timerSnapshotTitle").textContent = `定时 ${index + 1} · 核对计划`;
  $("timerSnapshotStatus").textContent = "正在核对已保存的计划…";
  dialog.showModal();
  // 只等待已有的保存，不把只读请求或用户确认放进写队列。
  await panel.save;
  panel.revision = schedulerRevision;
  panel.postAction = JSON.stringify(currentPostActionPayload());
  if (!timerSnapshotCurrent(panel)) return;
  try {
    const data = await api(`${panel.url}?revision=${panel.revision}`, {
      cache: "no-store", redirect: "error", signal: panel.controller.signal
    });
    if (timerSnapshotCurrent(panel)) renderTimerSnapshot(panel, data);
  } catch (error) {
    if (!timerSnapshotCurrent(panel)) return;
    if (error?.status === 409) {
      schedulerConflict = true;
      renderSettingsView();
    }
    timerSnapshotError(panel, "无法核对已保存的计划。请关闭后重新载入定时配置并核查。");
  }
}

function acceptTimerSnapshot(panel, action, saved) {
  const { index, revision } = panel;
  const slot = saved?.slots?.[index];
  if (!Array.isArray(saved?.slots) || saved.slots.length !== schedulerBindings.length || !slot
      || !Number.isSafeInteger(saved.revision) || saved.revision !== revision + 1
      || schedulerRevision !== revision || schedulerRequest !== panel.request || schedulerConflict
      || schedulerSavedInputs !== schedulerInputs() || slot.enabled !== false || slot.once_at !== null
      || (action === "follow" ? slot.snapshot_id !== null : !slot.snapshot_id || slot.snapshot_id === panel.id)) {
    throw new Error(SCHEDULER_CONFLICT_MESSAGE);
  }
  const bindings = readSchedulerBindings(saved.slots);
  const changed = bindings.some((item, i) => {
    const old = schedulerBindings[i];
    return item.name !== old.name || item.timing !== old.timing
      || (i !== index && (item.id !== old.id || item.enabled !== old.enabled || item.onceAt !== old.onceAt));
  });
  if (changed) throw new Error(SCHEDULER_CONFLICT_MESSAGE);
  // 只接收这次操作实际改变的字段，不用整份返回值替换其他表单。
  schedulerRevision = saved.revision;
  schedulerBindings = bindings;
  schedulerValidationMessage = "";
  syncTimerStatus(SETTINGS_STATE.timers[index], saved, slot);
  schedulerSavedInputs = schedulerInputs();
  persistSettingsState();
}

function changeTimerSnapshot(action) {
  const panel = timerSnapshot;
  if (schedulerSnapshotSaving || !panel?.actions.includes(action) || !timerSnapshotCurrent(panel) || isSettingsEditingLocked()) return;
  const label = $(TIMER_SNAPSHOT_ACTIONS[action]).textContent;
  if (!window.confirm(`确认对定时 ${panel.index + 1}（来源「${panel.name}」）${label}？\n此定时将停用，单次执行日期将清除，需手动重新启用。`)) return;
  if (!timerSnapshotCurrent(panel) || isSettingsEditingLocked()) return;
  schedulerSnapshotSaving = true;
  panel.request = ++schedulerRequest; // 丢弃早于此次确认发出的定时刷新。
  syncTimerSnapshotLock();
  panel.save = schedulerSave = schedulerSave.then(async () => {
    if (!timerSnapshotCurrent(panel) || isSettingsEditingLocked()) return;
    $("timerSnapshotStatus").textContent = `正在${label}，请稍候…`;
    try {
      const saved = await api(panel.url, {
        method: "POST", redirect: "error", signal: globalThis.AbortSignal?.timeout?.(30000),
        body: JSON.stringify({ revision: panel.revision, action, source_etag: panel.etag, snapshot_id: panel.id })
      });
      acceptTimerSnapshot(panel, action, saved);
    } catch {
      schedulerConflict = true;
      timerSnapshotError(panel, "更改结果未确认，未自动重试。请关闭后重新载入定时配置，核查快照与启用状态。");
    }
    if (state.currentView === "settings") renderSettingsView();
    if (!schedulerConflict) {
      panel.saved = true;
      showToast(`定时 ${panel.index + 1} 已${label}，请核对后手动启用。`, "success");
    }
  }).finally(() => {
    schedulerSnapshotSaving = false;
    syncTimerSnapshotLock();
    if (panel.saved) closeTimerSnapshot();
  });
  return schedulerSave;
}

function wireTimerSnapshot() {
  const dialog = $("timerSnapshotDialog");
  if (!dialog) return;
  $("timerSnapshotClose").addEventListener("click", closeTimerSnapshot);
  dialog.addEventListener("cancel", event => { if (schedulerSnapshotSaving) event.preventDefault(); });
  dialog.addEventListener("close", () => { if (!dialog.open) closeTimerSnapshot(); });
  for (const [action, button] of Object.entries(TIMER_SNAPSHOT_ACTIONS)) {
    $(button).addEventListener("click", () => changeTimerSnapshot(action));
  }
}
