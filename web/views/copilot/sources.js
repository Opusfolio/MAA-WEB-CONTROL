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
  COPILOT_STATE.ratingAction = null;
  COPILOT_STATE.retryId = null;
  Object.assign(COPILOT_STATE, {resolvedFor:"", resolvedInfo:null, resolvedSet:null, resolvedPath:"", resolveError:"", resolveBusy:false});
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
  const root = $("copilotViewRoot");
  if (!root || state.currentView !== "copilot") return;
  const container = root.querySelector(".copilotInfoBlock"), links = root.querySelector(".copilotFooter");
  if (container) container.innerHTML = renderCopilotInfoBlock();
  if (links) links.innerHTML = renderCopilotLinks();
}

function copilotSetId(text) {
  const match = /^(?:prts:\/\/)?s([1-9][0-9]{0,8})$/i.exec(text);
  return match ? Number(match[1]) : null;
}

async function readCopilotSet(text, signal) {
  if (COPILOT_STATE.tab !== 0) throw Error("请切换到主线 / 故事集再解析作业集。");
  const id = copilotSetId(text);
  if (!id) throw Error("请检查作业集代码。");
  const result = await api("/api/copilot/set", {
    method:"POST", body:JSON.stringify({code:text}), signal, redirect:"error", cache:"no-store"
  });
  if (result?.ok !== true) throw Error(result?.message || "读取作业集失败。");
  const ids = result.copilot_ids;
  if (result.set_id !== id || !Array.isArray(ids) || !ids.length || ids.length > 64 ||
      !ids.every(n => Number.isSafeInteger(n) && n > 0 && n <= 999999999)) {
    throw Error("作业集编号、条目或数量异常，未导入。");
  }
  return Object.freeze({id, name:typeof result.name === "string" ? result.name.slice(0,128) : "",
    ids:Object.freeze(ids.slice())});
}

async function resolveCopilotSource(text, signal, refreshId = null) {
  if (copilotSetId(text)) throw Error("请单独解析作业集代码，再选择导入。");
  const body = refreshId ? {code:`prts://${refreshId}`, refresh:true} : {code:text};
  const result = await api("/api/copilot/resolve", {
    method:"POST", body:JSON.stringify(body), signal, redirect:"error"
  });
  if (result?.ok !== true || !result.info || typeof result.path !== "string" || !copilotLocalPath(result.path)) {
    const error = Error(result?.message || "未取得有效的服务端作业路径。");
    error.retryId = result?.retry_id;
    throw error;
  }
  if (refreshId && (result.info.source !== "prts.plus" || result.info.upstream_id !== refreshId ||
      result.info.retrieval !== "refreshed" || result.info.validation)) {
    throw Error("未确认作业站返回的新版，请重新解析。");
  }
  return result;
}

async function triggerCopilotResolve(text, refreshId = null) {
  const s = COPILOT_STATE;
  if (!text || s.filename.trim() !== text || state.currentView !== "copilot" || copilotBatch) return;
  resetCopilotResolve();
  const tab = s.tab, seq = copilotResolveSeq;
  const controller = copilotResolveRequest = new AbortController();
  const current = () => seq === copilotResolveSeq && s.tab === tab && s.filename.trim() === text && state.currentView === "copilot";
  s.resolveBusy = true;
  refreshCopilotInfoBlock();
  try {
    if (copilotSetId(text)) {
      const index = await readCopilotSet(text, controller.signal);
      if (current()) Object.assign(s, {resolvedSet:index, resolvedFor:text});
      return;
    }
    const result = await resolveCopilotSource(text, controller.signal, refreshId);
    if (!current()) return;
    s.resolvedFor = text;
    s.resolvedInfo = result.info;
    s.ratingAction = result.rating_action;
    s.resolvedPath = result.path;
  } catch (error) {
    if (current()) {
      s.resolvedFor = text;
      s.retryId = refreshId || error?.retryId;
      s.resolveError = `${refreshId ? "重新获取失败" : "解析失败"}：${copilotRequestError(error)}`;
    }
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
  if (copilotSetId(text)) throw Error("作业集请先解析并导入列表，不能作为单份作业。");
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

function onCopilotFileDrag(event) {
  const target = event.target.closest(".copilotPathRow");
  if (event.type === "dragleave") {
    if (target && !target.contains(event.relatedTarget)) target.classList.remove("cpDropActive");
    return;
  }
  const transfer = event.dataTransfer;
  if (!transfer || !Array.from(transfer.types).includes("Files")) return;
  event.preventDefault(); // Never navigate away or let the path field accept a local file URL.
  const allowed = target && state.currentView === "copilot" && !copilotEditingLocked() && !COPILOT_STATE.resolveBusy;
  if (event.type === "dragover") {
    transfer.dropEffect = allowed ? "copy" : "none";
    target?.classList.toggle("cpDropActive", Boolean(allowed));
    return;
  }
  target?.classList.remove("cpDropActive");
  if (!allowed) return;
  if (Array.from(transfer.items || []).some(item => item.webkitGetAsEntry?.()?.isDirectory)) {
    return showNotice("请拖入作业 JSON 文件，不支持文件夹。", "warning");
  }
  return confirmCopilotDrop(Array.from(transfer.files));
}

function confirmCopilotDrop(files) {
  const s = COPILOT_STATE, tab = s.tab;
  if (state.currentView !== "copilot" || copilotEditingLocked() || s.resolveBusy) return;
  const warn = text => showNotice(text, "warning");
  if (!files.length || files.length > 64) return warn("每次可拖入 1 至 64 份作业。");
  if (files.some(file => !/\.json$/i.test(file.name) || !file.size || file.size > 2 * 1024 * 1024)) {
    return warn("请只拖入非空 JSON 文件，每份不超过 2 MiB。本次未上传。");
  }
  const bytes = files.reduce((total, file) => total + file.size, 0);
  if (bytes > 16 * 1024 * 1024) return warn("拖入文件合计超过 16 MiB，本次未上传。");
  const multiple = files.length > 1;
  const list = [0,2].includes(tab) && (multiple || s.useCopilotList);
  if (list && s.tasks.filter(task => task.checked !== false).length + files.length > 64) {
    return warn("加入后已选作业将超过 64 条，请先取消部分勾选。");
  }
  const destination = list ? "按顺序加入作业列表并勾选" : multiple ? "加入作业收藏" : "替换当前输入";
  const size = bytes < 1024 ? `${bytes} 字节` : `${(bytes / 1024).toFixed(1)} KiB`;
  if (!window.confirm(`向当前 MAA 服务器上传 ${files.length} 份 JSON（共 ${size}）？\n${destination}。不会自动开始战斗。`)) return;
  if (s.tab === tab && !s.resolveBusy) return importCopilotSources(files, multiple);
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

async function importCopilotSources(files, multiple, collection = null) {
  if (copilotEditingLocked() || state.currentView !== "copilot") return;
  const s = COPILOT_STATE, tab = s.tab, tasks = s.tasks;
  if (!files && multiple && ![0,2].includes(tab)) return;
  if (collection && (files || !multiple || tab !== 0 || s.resolvedSet !== collection ||
      s.resolvedFor !== s.filename.trim() || copilotSetId(s.resolvedFor) !== collection.id)) return;
  // Consume this one-shot choice before the first await. It is never persisted.
  const byDifficulty = tab === 0 && s.useCopilotList && s.importDeclaredDifficulty === true;
  s.importDeclaredDifficulty = false;
  let selected = byDifficulty || collection ? tasks.filter(task => task.checked !== false).length : 0;
  if (collection && selected + collection.ids.length > 64) {
    s.importDeclaredDifficulty = byDifficulty;
    return showNotice("加入后已选作业将超过 64 条，请先取消部分勾选。", "warning");
  }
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
    let items = collection ? collection.ids.map(id => "prts://" + id) : files;
    if (!files && !collection) {
      const text = (await readClipboardText()).trim();
      if (!current()) return;
      if (!text || text.length > 64 * 4096) throw Error("剪贴板为空或条目过长。");
      if (copilotSetId(text)) {
        const index = await readCopilotSet(text, batch.signal);
        if (!current()) return;
        Object.assign(s, {filename:text, taskName:"", resolvedSet:index, resolvedFor:text, batchNotice:"",
          importDeclaredDifficulty:byDifficulty});
        persistCopilotState();
        return;
      }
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
        if (collection && info.upstream_id !== collection.ids[i]) throw Error("作业编号与清单不符。");
        if (!multiple) {
          Object.assign(s, {filename:file?.path || item, resolvedFor:file?.path || item, resolvedPath:path, resolvedInfo:info});
          s.ratingAction = result.rating_action;
          s.taskName = "";
        }
        if (info.validation || (info.operation_type === "SSSCopilot") !== (tab === 1)) {
          throw Error(info.validation || "请切换到匹配的作业模式。");
        }
        if (multiple || s.useCopilotList) {
          if ([0,2].includes(tab)) s.useCopilotList = true;
          const modes = byDifficulty ? copilotImportModes(info.difficulty) : [false];
          if ((byDifficulty || collection) && selected + modes.length > 64) throw Error("已选作业将超过 64 条，本份未添加。");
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
  if (COPILOT_STATE.resolveBusy || COPILOT_STATE.resolvedSet) resetCopilotResolve();
  return true;
}
