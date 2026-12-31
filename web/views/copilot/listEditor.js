// Only the two multi-job modes share this editor. No IDs or undo data enter storage.
let copilotListRevision = 0;
let copilotListView = null;
let copilotListUndo = null;
let copilotSelection = null;

// Keep the original checked positions, including duplicates. A later status
// refresh may report several clears at once, after checkboxes have changed.
function captureCopilotSelection(panel, job) {
  const s = COPILOT_STATE;
  if (s.tab !== 0 || !s.useCopilotList || job.task_type !== "Copilot" || !job.copilot_list?.length) return null;
  const rows = s.tasks.filter(t => t.checked !== false);
  if (rows.length !== job.copilot_list.length || rows.some((t,i) => {
    const item = job.copilot_list[i];
    return item.filename !== t.path || item.is_raid !== Boolean(t.raid) || (item.nav_name_override || "") !== (t.nav || "");
  })) return null;
  const stored = MaaStorage.get(COPILOT_STORAGE_KEY);
  const saved = restoreCopilotState();
  if (stored && (saved.tab !== 0 || JSON.stringify(saved.tasks) !== JSON.stringify(s.tasks.map(normalizeCopilotTask)))) return null;
  return {session:panel.session, tag:panel.tag, tasks:s.tasks, refs:s.tasks.slice(), rows, stored, snapshot:JSON.stringify(s.tasks)};
}

function currentCopilotSelection() {
  const b = copilotSelection, s = COPILOT_STATE;
  if (b && (b.session !== profileSession || b.session.tag !== b.tag || b.session.conflict ||
      b.session.name !== state.profile?.name || s.tab !== 0 || !s.useCopilotList ||
      b.tasks !== s.tasks || b.refs.some((t,i) => t !== s.tasks[i]) || b.snapshot !== JSON.stringify(s.tasks) ||
      b.stored !== MaaStorage.get(COPILOT_STORAGE_KEY))) copilotSelection = null;
  return copilotSelection;
}

function applyCopilotProgress(status) {
  const b = currentCopilotSelection();
  if (!b) return false;
  if (status.copilot !== true || status.run_id !== b.run || status.current_profile !== b.session.name) {
    copilotSelection = null;
    return Boolean(b.progress);
  }
  const p = status.copilot_progress, old = b.progress;
  if (!p || p.total !== b.rows.length || !Number.isInteger(p.current) || p.current < (old?.current || 0) ||
      p.current > p.total || !["waiting","loaded","battle","settled","unverified"].includes(p.phase) ||
      !Array.isArray(p.cleared) || p.cleared.length > p.current ||
      p.cleared.some((n,i) => !Number.isInteger(n) || n <= (p.cleared[i-1] || 0) || n > p.current) ||
      old?.cleared.some((n,i) => p.cleared[i] !== n) ||
      (p.phase !== "unverified" && ((p.phase === "waiting") !== (p.current === 0) ||
       (p.phase === "settled") !== p.cleared.includes(p.current)))) return false;
  if (old && old.current === p.current && old.phase === p.phase && old.cleared.length === p.cleared.length) return false;
  const delta = p.cleared.slice(old?.cleared.length || 0);
  if (delta.length) {
    for (const n of delta) b.rows[n-1].checked = false;
    persistCopilotState();
    b.stored = MaaStorage.get(COPILOT_STORAGE_KEY);
    b.snapshot = JSON.stringify(b.tasks);
  }
  b.progress = p;
  return true;
}

function copilotListEditable() {
  const s = COPILOT_STATE;
  return s.useCopilotList && (s.tab === 0 || s.tab === 2) && s.idle && !s.launching &&
    !(typeof copilotEditingLocked === "function" && copilotEditingLocked());
}

function copilotListCanUndo(tasks) {
  // Never replace the current list with a backup. Imports may have appended jobs
  // since the deletion; insert the removed rows back into the same live array.
  return copilotListUndo?.tasks === tasks && copilotListUndo.remaining.every((task, i) => tasks[i] === task);
}

function renderCopilotListEditor() {
  const { tasks, tab, taskName } = COPILOT_STATE;
  if (!COPILOT_STATE.useCopilotList || (tab !== 0 && tab !== 2)) return "";
  const locked = !copilotListEditable();
  const disabled = (condition = false) => locked || condition ? " disabled" : "";
  const paradox = tab === 2;
  const binding = currentCopilotSelection(), progress = binding?.progress;
  function receipt(task) {
    if (!progress) return "";
    const n = binding.rows.indexOf(task) + 1;
    if (!n || n > progress.current) return "";
    if (progress.cleared.includes(n)) return "<strong>已确认通关</strong>";
    if (n === progress.current && !COPILOT_STATE.idle && progress.phase !== "unverified") {
      return progress.phase === "battle" ? "<strong>战斗中</strong>" : "<span>已加载</span>";
    }
    return '<span class="clWarning">待核对结算</span>';
  }
  const paths = new Map();
  let selected = 0;
  let missing = 0;
  const rows = tasks.map((task, i) => {
    const path = typeof task.path === "string" ? task.path : "";
    const present = Boolean(path.trim());
    if (present) paths.set(path, (paths.get(path) || 0) + 1);
    const checked = task.checked !== false;
    if (checked && !present) missing++;
    const order = checked ? ++selected : 0;
    return { task, i, path, present, checked, order };
  });
  copilotListView = { tab, tasks, rows, revision: String(++copilotListRevision) };
  if (!copilotListCanUndo(tasks)) copilotListUndo = null;

  function button(action, label, off = false, title = label) {
    return `<button type="button" data-list-action="${action}" title="${escapeHtml(title)}"${disabled(off)}>${escapeHtml(label)}</button>`;
  }
  function row({ task, i, path, present, checked, order }) {
    const name = escapeHtml(task.name || "未命名");
    const type = paradox ? "悖论模拟" : (task.raid ? "突袭" : "普通");
    return `<li data-list-row="${i}">
      <label><input type="checkbox" data-list-check="${i}"${checked ? " checked" : ""}${disabled()}>
        <span>#${i + 1} · <bdi>${name}</bdi></span></label>
      <div class="clMeta"><strong>${checked ? `顺序 ${order}` : "未选"}</strong><span>${type}</span>
        ${receipt(task)}
        ${!paradox && task.nav ? `<span>导航：${escapeHtml(task.nav)}</span>` : ""}
        ${paths.get(path) > 1 ? `<span class="clWarning">相同路径 ×${paths.get(path)}</span>` : ""}
        ${present ? "" : '<span class="clDanger">缺少路径</span>'}</div>
      ${present ? `<bdi class="clPath">${escapeHtml(path)}</bdi>` : ""}
      <div class="clActions" role="group" aria-label="第 ${i + 1} 项 · ${name}">
        ${button("first", "置顶", i === 0)}${button("up", "前移", i === 0)}
        ${button("down", "后移", i === tasks.length - 1)}${button("last", "置底", i === tasks.length - 1)}
        <button type="button" data-copilot-action="selectTask" data-task-index="${i}" title="将此作业路径填入输入框"${disabled(!present)}>填入</button>
        ${button("delete", "删除")}
      </div>
    </li>`;
  }
  return `<section class="copilotListEditor" data-list-revision="${copilotListView.revision}" aria-label="作业列表">
    <div class="clMeta" role="status" tabindex="-1"><b>作业列表</b><strong>已选 ${selected} / ${tasks.length}</strong>
      ${progress ? `<span>本轮通关 ${progress.cleared.length} / ${progress.total}</span>` : ""}
      ${missing ? `<span class="clDanger">已选项中有 ${missing} 项缺少路径</span>` : ""}</div>
    <small>${paradox ? "悖论模拟只使用路径，忽略难度。" : "主线 / 故事集 / SideStory。"}按勾选项从上到下执行，顺序不代表校验通过。</small>
    <div class="clActions">
      ${button("all", "全选", selected === tasks.length)}${button("none", "全不选", !selected)}
      ${button("clean", "清理未选", selected === tasks.length)}
      ${button("clear", "清空", !tasks.length, "左键清除所有任务，右键清除未激活任务")}
    </div>
    ${copilotListUndo ? `<div class="clUndo">最近移除 ${copilotListUndo.removed.length} 项，仅本页可撤销${button("undo", "撤销")}</div>` : ""}
    ${tasks.length ? `<ol class="clRows">${rows.map(row).join("")}</ol>` : '<small>列表为空，请添加作业或批量导入。</small>'}
    <input id="copilotTaskNameInput" value="${escapeHtml(taskName)}" placeholder="${paradox ? "备注（可选）" : "导航关卡名，留空由核心推导"}" aria-label="${paradox ? "备注" : "覆盖导航关卡名"}" autocomplete="off"${disabled()}>
    ${paradox ? "" : `<label><input type="checkbox" data-list-difficulty${COPILOT_STATE.importDeclaredDifficulty ? " checked" : ""}${disabled()}>
      <span>下次导入按作业声明选难度，支持两种时各加一条，未声明按普通。</span></label>`}
    <div class="clActions">
      <button type="button" data-copilot-action="importFiles" title="批量导入本地 JSON（会上传到服务器供 MAA 读取）"${disabled()}>批量导入</button>
      <button type="button" data-copilot-action="addTask" title="${paradox ? "添加作业" : "左键添加普通难度，右键添加突袭难度"}"${disabled()}>${paradox ? "添加作业" : "添加普通"}</button>
      ${paradox ? "" : button("raid", "添加突袭")}
    </div>
  </section>`;
}

function copilotListCurrent(panel) {
  const view = copilotListView;
  const { tasks, tab } = COPILOT_STATE;
  return copilotListEditable() && panel.isConnected !== false && view && panel.dataset.listRevision === view.revision &&
    view.tab === tab && tasks === view.tasks && tasks.length === view.rows.length &&
    view.rows.every(({ task, i, checked, path }) => tasks[i] === task && checked === (task.checked !== false) && path === (task.path ?? ""));
}

function commitCopilotList(panel, action, index) {
  const scroll = panel.querySelector(".clRows")?.scrollTop || 0;
  persistCopilotState();
  renderCopilotView();
  const next = $("copilotViewRoot")?.querySelector?.(".copilotListEditor");
  if (!next) return;
  const list = next.querySelector(".clRows");
  if (list) list.scrollTop = scroll;
  const row = index === undefined ? null : next.querySelector(`[data-list-row="${index}"]`);
  const control = (row || next).querySelector(`[data-list-action="${action}"]:not(:disabled)`);
  const target = control || row?.querySelector("input") || next.querySelector('[role="status"]');
  target.focus({ preventScroll: true });
  target.scrollIntoView({ block: "nearest", inline: "nearest" });
}

function onCopilotListChange(event) {
  const input = event.target;
  if (input.dataset.listDifficulty !== undefined) {
    const panel = input.closest("[data-list-revision]");
    if (panel && !input.disabled && COPILOT_STATE.tab === 0 && copilotListCurrent(panel)) {
      COPILOT_STATE.importDeclaredDifficulty = input.checked === true;
    }
    return true;
  }
  if (input.dataset.listCheck === undefined) return false;
  const panel = input.closest("[data-list-revision]");
  const i = Number(input.dataset.listCheck);
  if (!panel || !copilotListCurrent(panel) || input.disabled || String(i) !== input.dataset.listCheck) return true;
  const row = copilotListView.rows[i];
  if (row && row.checked !== input.checked) {
    row.task.checked = input.checked;
    commitCopilotList(panel, "check", i);
  }
  return true;
}

function onCopilotListContextMenu(event) {
  const button = event.target.closest("[data-list-action], [data-copilot-action]");
  const panel = button?.closest("[data-list-revision]");
  if (!panel) return false;
  if (button.dataset.listAction === "clear") {
    event.preventDefault();
    if (!button.disabled && copilotListCurrent(panel)) removeCopilotListRows(panel, "clean");
    return true;
  }
  if (button.dataset.copilotAction !== "addTask") return false;
  if (COPILOT_STATE.tab === 0 && !button.disabled && copilotListCurrent(panel)) return false;
  event.preventDefault();
  return true;
}

function removeCopilotListRows(panel, action, index) {
  const { tasks, rows } = copilotListView;
  const removed = [];
  const remaining = [];
  for (const row of rows) {
    if (action === "clear" || (action === "clean" ? !row.checked : row.i === index)) removed.push(row);
    else remaining.push(row.task);
  }
  if (!removed.length) return;
  tasks.length = 0;
  for (const task of remaining) tasks.push(task);
  copilotListUndo = { tasks, removed, remaining };
  commitCopilotList(panel, "undo");
}

function onCopilotListClick(event) {
  const button = event.target.closest("[data-list-action], [data-copilot-action]");
  const panel = button?.closest("[data-list-revision]");
  if (!panel) return false;
  if (button.disabled || !copilotListCurrent(panel)) return true;
  const action = button.dataset.listAction;
  // Explicit import, add and fill remain owned by the existing action handlers.
  if (!action) return false;
  const { tasks, rows } = copilotListView;
  const raw = button.closest("[data-list-row]")?.dataset.listRow;
  const i = Number(raw);
  if (action === "raid") {
    if (COPILOT_STATE.tab === 0) runCopilotAction("addTask", { event, alternate: true });
  } else if (action === "all" || action === "none") {
    const checked = action === "all";
    for (const row of rows) if (row.checked !== checked) row.task.checked = checked;
    commitCopilotList(panel, checked ? "none" : "all");
  } else if (action === "undo" && copilotListCanUndo(tasks)) {
    const { removed } = copilotListUndo;
    for (const row of removed) tasks.splice(row.i, 0, row.task);
    copilotListUndo = null;
    commitCopilotList(panel, "check", removed[0].i);
  } else if (action === "clean" || action === "clear") {
    removeCopilotListRows(panel, action);
  } else if (String(i) === raw && rows[i]) {
    if (action === "delete") {
      removeCopilotListRows(panel, action, i);
    } else {
      const to = { first: 0, up: i - 1, down: i + 1, last: tasks.length - 1 }[action];
      if (Number.isInteger(to) && to >= 0 && to < tasks.length && to !== i) {
        tasks.splice(to, 0, tasks.splice(i, 1)[0]);
        if (copilotListUndo) copilotListUndo.remaining = tasks.slice();
        commitCopilotList(panel, action, to);
      }
    }
  }
  return true;
}
