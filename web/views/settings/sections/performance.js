// Diagnostics are temporary and never written into profiles or localStorage.
const ocrProbe = {busy:false,devices:null,report:null,error:"",trials:new Map()};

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
    const trial = ocrProbe.trials.get(i);
    const known = trial && trial.client === config.client;
    const selected = config.backend === "webgpu" && config.device === i;
    return `<button class="settingsButtonSmall" type="button" data-ocr-index="${i}" aria-pressed="${selected}"
      ${ocrProbe.busy || (known && !trial.ok) ? " disabled" : ""}>WebGPU #${i}${known ? " · "+ocrVerdict(trial) : ""}</button>`;
  }).join("");
  return `<div class="ocrDiagnostics">
    ${list?`<ul>${list}</ul>`:"未检测到 Vulkan 设备或渲染节点。"}
    <p>${options?"核心序号与系统列表顺序可能不同。选择序号后，运行 OCR 自检确认后端。":"未找到可试选的硬件设备，建议先用 CPU 自检。"}可手动输入序号复测。</p>
    <div class="timerFlags"><button class="settingsButtonSmall" type="button" data-ocr-index="cpu" aria-pressed="${config.backend==="cpu"}"${ocrProbe.busy?" disabled":""}>CPU</button>${options}</div>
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
    ${rows}<button type="button" class="settingsButtonSmall" data-settings-action="copyOcr">复制自检报告</button></div>`;
}

async function runInferenceProbe(action) {
  if (ocrProbe.busy) return;
  const config = ocrSelection();
  if (action === "copyOcr") {
    if (!sameOcrSelection(ocrProbe.report?.config)) return;
    const copied = await copyTextToClipboard(JSON.stringify(ocrProbe.report,null,2));
    showToast(copied?"已复制 OCR 自检报告":"复制失败",copied?"success":"error");
    return;
  }
  const ocr = action === "checkOcr";
  if (ocr && (!Number.isInteger(config.device)||config.device<0||config.device>128)) {
    showToast("设备序号应为 0 到 128 的整数","error");
    return;
  }
  ocrProbe.busy = true;
  ocrProbe.error = "";
  ocrProbe.report=null;
  if (!ocr) {
    ocrProbe.devices=null;
    ocrProbe.trials.clear();
  } else if (config.backend === "webgpu") ocrProbe.trials.delete(config.device);
  renderSettingsView();
  try {
    if (ocr) {
      const result = await api("/api/inference/ocr",{method:"POST",body:JSON.stringify(config)});
      if (sameOcrSelection(config) && sameOcrSelection(result.config)) {
        ocrProbe.report=result;
        if (config.backend === "webgpu") {
          const {ok,accurate,fallback} = result;
          ocrProbe.trials.set(config.device,{client:config.client,ok,accurate,fallback});
        }
      } else ocrProbe.error="区服或推理选项已更改，请重新自检。";
    } else ocrProbe.devices=await api("/api/inference/devices",{method:"POST"});
  } catch (error) { ocrProbe.error=error.message||"检测失败"; }
  finally { ocrProbe.busy=false;renderSettingsView(); }
}

function renderPerformanceSection() {
  const inference = SETTINGS_STATE.inference || {backend:"default",device:0};
  return settingsColumn(`
    <p class="settingsGlobalTip">保存后需重启服务。可先用内置样例验证当前选择，不连接游戏。</p>
    ${fieldRow("推理后端", selectBox([{value:"default",label:"保持核心默认"},{value:"cpu",label:"CPU"},{value:"auto",label:"GPU 自动选择"},{value:"webgpu",label:"WebGPU（实验）"}], inference.backend,"inference.backend"))}
    ${fieldRow("设备序号", numberBox(String(inference.device),"settingsControlS","inference.device",' min="0" max="128" step="1"'))}
    <div class="timerFlags">
      <button class="settingsButtonSmall" type="button" data-settings-action="detectDevices"${ocrProbe.busy?" disabled":""}>检测设备</button>
      <button class="settingsButtonSmall" type="button" data-settings-action="checkOcr"${ocrProbe.busy?" disabled":""}>OCR 自检</button>
      <button class="settingsButtonSmall" type="button" data-settings-action="saveInference">保存推理设置</button>
    </div>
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
  try {
    await api("/api/inference",{method:"PUT",body:JSON.stringify(SETTINGS_STATE.inference || {backend:"default",device:0})});
    SETTINGS_STATE.inferenceStatus = "已保存，重启服务后生效";
  } catch (error) { showError(error); }
  renderSettingsView();
}
