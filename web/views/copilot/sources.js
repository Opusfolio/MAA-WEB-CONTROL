// Paths and codes are kept separate. A parsed path is valid only for the exact
// input and tab that produced it. Never request a partially typed remote code.
let copilotResolveTimer = 0;
let copilotResolveSeq = 0;
let copilotResolveRequest = null;
let copilotBatch = null;

function resetCopilotResolve() {
  ++copilotResolveSeq;
  clearTimeout(copilotResolveTimer);
  copilotResolveRequest?.abort();
  copilotResolveRequest = null;
  Object.assign(COPILOT_STATE, {resolvedFor:"", resolvedInfo:null, resolvedPath:"", resolveError:"", resolveBusy:false});
}

function scheduleCopilotResolve(explicit = false) {
  resetCopilotResolve();
  const text = COPILOT_STATE.filename.trim();
  COPILOT_STATE.batchNotice = "";
  if (text && (explicit || copilotLocalPath(text))) {
    const seq = copilotResolveSeq;
    COPILOT_STATE.resolveBusy = true;
    copilotResolveTimer = setTimeout(() => {
      if (seq === copilotResolveSeq) triggerCopilotResolve(text);
    }, explicit ? 0 : 350);
  }
  refreshCopilotInfoBlock();
}

function copilotLocalPath(text) {
  return /\.json$/i.test(text) && !/^(?:[a-z]+:\/\/|(?:prts\.(?:maa\.)?plus\/)|[/\\]{2})/i.test(text);
}

function refreshCopilotInfoBlock() {
  const container = $("copilotViewRoot")?.querySelector(".copilotInfoBlock");
  if (container && state.currentView === "copilot") container.innerHTML = renderCopilotInfoBlock();
}

async function resolveCopilotSource(text, signal) {
  const result = await api("/api/copilot/resolve", {
    method:"POST", body:JSON.stringify({code:text}), signal, redirect:"error"
  });
  if (result?.ok !== true || !result.info || typeof result.path !== "string" || !copilotLocalPath(result.path)) {
    throw Error(result?.message || "未取得有效的服务端作业路径。");
  }
  return result;
}

async function triggerCopilotResolve(text) {
  const s = COPILOT_STATE;
  if (!text || s.filename.trim() !== text || state.currentView !== "copilot" || copilotBatch) return;
  resetCopilotResolve();
  const tab = s.tab, seq = copilotResolveSeq;
  const controller = copilotResolveRequest = new AbortController();
  const current = () => seq === copilotResolveSeq && s.tab === tab && s.filename.trim() === text && state.currentView === "copilot";
  s.resolveBusy = true;
  refreshCopilotInfoBlock();
  try {
    const result = await resolveCopilotSource(text, controller.signal);
    if (!current()) return;
    s.resolvedFor = text;
    s.resolvedInfo = result.info;
    s.resolvedPath = result.path;
  } catch (error) {
    if (current()) s.resolveError = `解析失败：${copilotRequestError(error)}`;
  } finally {
    if (current()) {
      copilotResolveRequest = null;
      s.resolveBusy = false;
      refreshCopilotInfoBlock();
    }
  }
}

function copilotFilePath() {
  const s = COPILOT_STATE, text = s.filename.trim();
  if (!text) throw Error("请选择作业文件，或输入代码后点解析。");
  if (s.resolveBusy) throw Error("请等待本次作业解析完成。");
  if (s.resolveError || s.resolvedInfo?.validation) throw Error("请先修正作业，再重新解析。");
  if (s.resolvedInfo && (s.resolvedInfo.operation_type === "SSSCopilot") !== (s.tab === 1)) throw Error("请切换到匹配的作业模式。");
  if (s.resolvedFor === text && s.resolvedPath) return s.resolvedPath;
  if (!copilotLocalPath(text)) throw Error("请先解析当前作业代码或链接。");
  return text;
}

function pickCopilotFiles(multiple) {
  const picker = $("copilotFilePicker");
  if (!picker) return;
  picker.multiple = Boolean(multiple);
  picker.click();
}

async function uploadCopilotSource(file, signal) {
  if (!/\.json$/i.test(file.name) || file.size > 2 * 1024 * 1024) throw Error("须为不超过 2 MiB 的 JSON。");
  const content = new TextDecoder("utf-8", {fatal:true}).decode(await file.arrayBuffer());
  if (signal.aborted) throw Error("已停止导入。");
  const result = await api("/api/copilot/upload", {method:"POST", redirect:"error", signal,
    body:JSON.stringify({name:file.name, content})});
  if (result?.ok !== true || typeof result.path !== "string" || !copilotLocalPath(result.path)) throw Error("上传未确认。");
  return {path:result.path, name:basenameWithoutExt(result.name || file.name)};
}

async function readClipboardText() {
  if (!navigator.clipboard?.readText) throw Error("浏览器禁止读取剪贴板，请手动粘贴到路径框。");
  try { return (await navigator.clipboard.readText()) || ""; }
  catch { throw Error("剪贴板未授权，请手动粘贴到路径框。"); }
}

function stopCopilotImport() {
  if (!copilotBatch) return;
  copilotBatch.abort();
  copilotBatch = null;
  COPILOT_STATE.batchNotice = "已停止导入；已成功的条目保留，未启动作业。";
  renderCopilotView();
}

function copilotImportModes(flags) {
  if (flags === 0 || flags === 1) return [false];
  if (flags === 2) return [true];
  if (flags === 3) return [false, true];
  throw Error("缺少解析结果或难度声明无效，请手动选择难度。");
}

async function importCopilotSources(files, multiple) {
  if (copilotEditingLocked() || state.currentView !== "copilot") return;
  const s = COPILOT_STATE, tab = s.tab, tasks = s.tasks;
  if (!files && multiple && ![0,2].includes(tab)) return;
  // Consume this one-shot choice before the first await. It is never persisted.
  const byDifficulty = tab === 0 && s.useCopilotList && s.importDeclaredDifficulty === true;
  s.importDeclaredDifficulty = false;
  let selected = byDifficulty ? tasks.filter(task => task.checked !== false).length : 0;
  let added = 0, raids = 0;
  const batch = copilotBatch = new AbortController();
  const current = () => copilotBatch === batch && state.currentView === "copilot" && tab === s.tab && tasks === s.tasks && s.idle;
  resetCopilotResolve();
  if (!multiple) {
    s.filename = "";
    s.taskName = "";
    persistCopilotState(); // A rejected replacement must not resurrect the old job on reload.
  }
  s.batchNotice = "正在读取作业…";
  s.filePopupOpen = false;
  renderCopilotView();
  try {
    let items = files;
    if (!files) {
      const text = (await readClipboardText()).trim();
      if (!current()) return;
      if (!text || text.length > 64 * 4096) throw Error("剪贴板为空或条目过长。");
      items = multiple ? text.split(/[\r\n;；]+/).map(t => t.trim()).filter(Boolean) : [text];
      if (items.some(t => t.length > 4096 || /[\r\n]/.test(t))) throw Error("每行限一份作业，最多 4096 字。");
    }
    if (!items.length || items.length > (multiple ? 64 : 1)) throw Error("每次需提供 1 至 64 份作业。");
    if (files && files.reduce((total,f) => total + f.size, 0) > 16 * 1024 * 1024) throw Error("本次文件合计超过 16 MiB。");
    const errors = [];
    let count = 0;
    for (const [i, item] of items.entries()) {
      if (!current()) return;
      s.batchNotice = `正在处理 ${i+1} / ${items.length}…`;
      refreshCopilotInfoBlock();
      try {
        const file = files ? await uploadCopilotSource(item, batch.signal) : null;
        if (!current()) return;
        const result = await resolveCopilotSource(file?.path || item, batch.signal);
        if (!current()) return;
        const {info,path} = result;
        if (!multiple) {
          Object.assign(s, {filename:file?.path || item, resolvedFor:file?.path || item, resolvedPath:path, resolvedInfo:info});
          s.taskName = "";
        }
        if (info.validation || (info.operation_type === "SSSCopilot") !== (tab === 1)) {
          throw Error(info.validation || "请切换到匹配的作业模式。");
        }
        if (multiple || s.useCopilotList) {
          if ([0,2].includes(tab)) s.useCopilotList = true;
          const modes = byDifficulty ? copilotImportModes(info.difficulty) : [false];
          if (byDifficulty && selected + modes.length > 64) throw Error("已选作业将超过 64 条，本份未添加。");
          const name = info.stage_name || file?.name || basenameWithoutExt(path);
          for (const raid of modes) {
            tasks.push({name, path, raid, checked:true, nav:""});
            if (raid) raids++;
          }
          selected += modes.length;
          added += modes.length;
        }
        count++;
        persistCopilotState();
      } catch (error) {
        if (!current()) return;
        errors.push(`第 ${i+1} 份` + (errors.length === 0 ? `（${copilotRequestError(error)}）` : ""));
      }
    }
    const summary = byDifficulty ? `，添加普通 ${added-raids} 条、突袭 ${raids} 条` : "";
    s.batchNotice = `成功 ${count} / ${items.length} 份${summary}${errors.length ? `；失败：${errors.join("、")}` : ""}。未启动作业。`;
  } catch (error) {
    if (current()) s.batchNotice = copilotRequestError(error);
  } finally {
    if (copilotBatch === batch) {
      if (!current()) s.batchNotice = "状态已变化，已停止导入，请核对已保存的条目。";
      copilotBatch = null;
      if (state.currentView === "copilot") renderCopilotView();
    }
  }
}

function leaveCopilotView() {
  if (copilotReview?.sending) return false;
  COPILOT_STATE.importDeclaredDifficulty = false;
  if (copilotReview) closeCopilotReview(copilotReview);
  if (copilotBatch) stopCopilotImport();
  if (COPILOT_STATE.resolveBusy) resetCopilotResolve();
  return true;
}
