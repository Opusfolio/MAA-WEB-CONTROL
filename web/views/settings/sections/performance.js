// Diagnostics are temporary and never written into profiles or localStorage.
const ocrProbe = {busy:false,saving:false,devices:null,report:null,copying:null,error:"",trials:new Map()};

function ocrSelection() {
  const {backend="default",device=0} = SETTINGS_STATE.inference || {};
  return {backend,device,client:SETTINGS_STATE.clientType || "Official"};
}

function sameOcrSelection(config) {
  const current = ocrSelection();
  return config && ["backend","device","client"].every(k=>config[k]===current[k]);
}

function ocrVerdict(r) {
  return r.ok ? "自检通过" : r.fallback ? "已回退 CPU" : r.accurate ? "所选后端未确认" : "自检未通过";
}

function ocrTrialKey({client,backend,device}) {
  return JSON.stringify([client,backend,device]);
}

function gpuTrialWarning(config = ocrSelection()) {
  const trial = ocrProbe.trials.get(ocrTrialKey(config));
  if (!trial || trial.ok) return "";
  const label = config.backend === "auto" ? "GPU 自动选择" : "WebGPU";
  return `当前区服的 ${label} #${config.device} 上次${ocrVerdict(trial)}。建议复测或切换到 CPU。`;
}

// Editing a number must keep keyboard focus and the user's intermediate input.
function syncInferenceHints() {
  const config = ocrSelection();
  const warning = gpuTrialWarning(config);
  const note = document.querySelector("[data-ocr-warning]");
  if (!note) return;
  note.hidden = !warning;
  note.textContent = warning;
  const check = document.querySelector('[data-settings-action="checkOcr"]');
  if (check) check.textContent = warning ? "复测 OCR" : "OCR 自检";
  for (const button of document.querySelectorAll("[data-ocr-index]")) {
    const index = button.dataset.ocrIndex;
    const selected = index === "cpu" ? config.backend === "cpu"
      : config.backend === "webgpu" && config.device === Number(index);
    button.setAttribute("aria-pressed",String(selected));
  }
}

function renderInferenceDevices() {
  const info = ocrProbe.devices;
  if (!info) return "";
  const list = info.devices.map(device=>{
    const label = info.source==="drm" ? (device.accessible ? "节点可读写" : "节点无读写权限")
      : device.software ? "软件渲染" : "Vulkan 设备";
    return `<li>${escapeHtml(device.name)} · ${label}</li>`;
  }).join("");
  // Dawn orders adapters by power preference. A render node is not a WebGPU index.
  const candidates = info.devices.filter(d=>d.accessible!==false && !d.software);
  const config = ocrSelection();
  const options = candidates.map((_,i)=>{
    const trial = ocrProbe.trials.get(ocrTrialKey({...config,backend:"webgpu",device:i}));
    const selected = config.backend === "webgpu" && config.device === i;
    return `<button class="settingsButtonSmall" type="button" data-ocr-index="${i}" aria-pressed="${selected}"
      ${ocrProbe.busy || ocrProbe.saving || (trial && !trial.ok) ? " disabled" : ""}>WebGPU #${i}${trial ? " · "+ocrVerdict(trial) : ""}</button>`;
  }).join("");
  return `<div class="ocrDiagnostics">
    ${list?`<ul>${list}</ul>`:"未检测到 Vulkan 设备或渲染节点。"}
    <p>${options?"核心序号与系统列表顺序可能不同。选择序号后，运行 OCR 自检确认后端。":"未找到可试选的硬件设备，建议先用 CPU 自检。"}可手动输入序号复测。</p>
    <div class="timerFlags"><button class="settingsButtonSmall" type="button" data-ocr-index="cpu" aria-pressed="${config.backend==="cpu"}"${ocrProbe.busy||ocrProbe.saving?" disabled":""}>CPU</button>${options}</div>
  </div>`;
}

function renderOcrReport() {
  const r = ocrProbe.report;
  if (!sameOcrSelection(r?.config)) return "";
  const verdict = ocrVerdict(r);
  const rows = r.results.map(item=>{
    const score = item.minimum==null ? "无文字" : `最低置信度 ${Number(item.minimum).toFixed(3)}`;
    return `<details><summary>${item.passed?"通过":"失败"} · ${escapeHtml(item.id)} · ${escapeHtml(item.backend)}${item.fallback?"（回退）":""} · ${item.ms??"—"} ms</summary>
      <p>${escapeHtml(item.reason||"文字和置信度符合要求")} · ${score} · 阈值 ${escapeHtml(item.threshold)}</p>
      <p>预期　${escapeHtml(item.expected.join(" | ")||"空")}</p><p>识别　${escapeHtml(item.actual.join(" | ")||"空")}</p></details>`;
  }).join("");
  return `<div class="ocrDiagnostics" data-ocr-report>
    <p class="settingsLineText ${r.ok?"ok":"err"}" role="status">${verdict} · ${escapeHtml(r.config.client)} · 识别通过 ${r.passed}/${r.results.length}</p>
    ${rows}<button type="button" class="settingsButtonSmall" data-settings-action="copyOcr">复制自检报告</button>
    <div data-ocr-manual hidden>
      <p role="status">浏览器未能自动复制。请手动复制下方报告。</p>
      <textarea readonly rows="6" aria-label="OCR 自检报告" spellcheck="false"></textarea>
    </div></div>`;
}

async function copyOcrReport() {
  const report = ocrProbe.report;
  if (!sameOcrSelection(report?.config) || ocrProbe.copying === report) return;
  const text = JSON.stringify(report, null, 2);
  ocrProbe.copying = report;
  let copied = false;
  try {
    copied = await copyTextToClipboard(text);
  } catch {
    // An embedded browser may refuse both clipboard methods.
  } finally {
    if (ocrProbe.copying === report) ocrProbe.copying = null;
  }
  if (ocrProbe.report !== report || !sameOcrSelection(report.config)) return;
  const manual = document.querySelector("[data-ocr-manual]");
  if (!manual) return;
  const area = manual.querySelector("textarea");
  area.value = copied ? "" : text;
  manual.hidden = copied;
  if (!copied && document.activeElement?.dataset?.settingsAction === "copyOcr") area.select();
  showToast(copied ? "已复制 OCR 自检报告" : "自动复制失败，请手动复制自检报告", copied ? "success" : "warning");
}

async function runInferenceProbe(action) {
  if (ocrProbe.busy || ocrProbe.saving) return;
  const config = ocrSelection();
  if (action === "copyOcr") return copyOcrReport();
  const ocr = action === "checkOcr";
  if (ocr && isSettingsEditingLocked()) return;
  if (ocr && (!Number.isInteger(config.device)||config.device<0||config.device>128)) {
    showToast("设备序号应为 0 到 128 的整数","error");
    return;
  }
  ocrProbe.busy = true;
  ocrProbe.error = "";
  ocrProbe.report=null;
  // Hide stale hardware while detecting, but retain trial warnings if detection fails.
  if (!ocr) ocrProbe.devices=null;
  renderSettingsView();
  try {
    if (ocr) {
      const result = await api("/api/inference/ocr",{method:"POST",body:JSON.stringify(config)});
      if (sameOcrSelection(config) && sameOcrSelection(result.config)) {
        ocrProbe.report=result;
        if (["webgpu","auto"].includes(config.backend)) {
          const {ok,accurate,fallback} = result;
          ocrProbe.trials.set(ocrTrialKey(config),{ok,accurate,fallback});
        }
      } else ocrProbe.error="区服或推理选项已更改，请重新自检。";
    } else {
      ocrProbe.devices=await api("/api/inference/devices",{method:"POST"});
      ocrProbe.trials.clear();
    }
  } catch (error) { ocrProbe.error=error.message||"检测失败"; }
  finally { ocrProbe.busy=false;renderSettingsView(); }
}

function renderPerformanceSection() {
  const inference = SETTINGS_STATE.inference || {backend:"default",device:0};
  const warning = gpuTrialWarning();
  const disabled = ocrProbe.busy || ocrProbe.saving ? " disabled" : "";
  return settingsColumn(`
    <p class="settingsGlobalTip">保存后需重启服务。可先用内置样例验证当前选择，不连接游戏。</p>
    ${fieldRow("推理后端", selectBox([{value:"default",label:"保持核心默认"},{value:"cpu",label:"CPU"},{value:"auto",label:"GPU 自动选择"},{value:"webgpu",label:"WebGPU（实验）"}], inference.backend,"inference.backend"))}
    ${fieldRow("设备序号", numberBox(String(inference.device),"settingsControlS","inference.device",' min="0" max="128" step="1"'))}
    <div class="timerFlags">
      <button class="settingsButtonSmall" type="button" data-settings-action="detectDevices"${disabled}>检测设备</button>
      <button class="settingsButtonSmall" type="button" data-settings-action="checkOcr"${disabled}>${warning?"复测 OCR":"OCR 自检"}</button>
      <button class="settingsButtonSmall" type="button" data-settings-action="saveInference"${disabled}>${ocrProbe.saving?"正在保存…":"保存推理设置"}</button>
    </div>
    <p class="settingsLineText err" data-ocr-warning role="status"${warning?"":" hidden"}>${escapeHtml(warning)}</p>
    <p class="settingsLineText">${escapeHtml(SETTINGS_STATE.inferenceStatus || "")}</p>
    ${renderInferenceDevices()}
    <p class="settingsLineText" role="status">${ocrProbe.busy?"正在检测，请稍候…":escapeHtml(ocrProbe.error||"自检最多占用核心 90 秒，只反映本次样例的后端。")}</p>
    ${renderOcrReport()}
  `);
}

async function loadInferenceConfig() {
  try {
    const result = await api("/api/inference");
    SETTINGS_STATE.inference = result.config;
    SETTINGS_STATE.inferenceStatus = result.error || (result.restart_required ? "已保存，等待重启服务" : result.static_options_accepted ? `核心已接受静态选项：${result.active.backend}；实际执行后端未知` : result.resources_loaded ? "资源已加载，保持核心默认选项" : "尚未加载核心，未验证静态选项");
  } catch (error) { SETTINGS_STATE.inferenceStatus = "读取失败"; }
}

async function saveInferenceConfig() {
  if (ocrProbe.busy || ocrProbe.saving || isSettingsEditingLocked()) return;
  const config = ocrSelection();
  const {backend,device} = config;
  if (!Number.isInteger(device) || device < 0 || device > 128) {
    showToast("设备序号应为 0 到 128 的整数","error");
    return;
  }
  const warning = gpuTrialWarning(config);
  if (warning && !window.confirm(warning+"\n仍要保存此选择并在服务重启后应用吗？")) return;
  if (!sameOcrSelection(config) || isSettingsEditingLocked()) return;
  ocrProbe.saving = true;
  renderSettingsView();
  try {
    await api("/api/inference",{method:"PUT",body:JSON.stringify({backend,device})});
    SETTINGS_STATE.inferenceStatus = sameOcrSelection(config) ? "已保存，重启服务后生效" : "已保存先前选择，当前选择尚未保存";
  } catch (error) { showError(error); }
  finally { ocrProbe.saving = false;renderSettingsView(); }
}
