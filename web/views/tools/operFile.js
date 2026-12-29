// A desktop export is a viewer input, never evidence for a task, stock or
// account. Keep only public columns in a short-lived dialog closure.
const OPER_FILE_LIMIT = 1024 * 1024;

function parseOperFile(text) {
  if (typeof text!=="string" || text.length>OPER_FILE_LIMIT) throw Error("请选择不超过 1 MiB 的干员 JSON。");
  let source;
  try { source=JSON.parse(text.replace(/^\uFEFF/,"")); }
  catch { throw Error("文件不是有效的 JSON。"); }
  if (!Array.isArray(source) || !source.length || source.length>4096) throw Error("需要 1 至 4096 行的干员导出数组。");
  const ids = new Set();
  return source.map((raw,i)=>{
    const invalid = ()=>{ throw Error(`第 ${i+1} 行干员数据不完整、重复或超出范围。`); };
    if (!snapshotText(raw?.id) || !snapshotText(raw.name) || typeof raw.own!=="boolean" || ids.has(raw.id)) invalid();
    ids.add(raw.id);
    const op = {id:raw.id,name:raw.name,own:raw.own};
    const read = (key,min,max)=>{
      const value = raw[key];
      // WPF's integer defaults are zero, including unrecognized readings.
      if (value==null || (value===0 && min>0)) return;
      if (!Number.isInteger(value) || value<min || value>max) invalid();
      op[key]=value;
    };
    read("rarity",1,6);
    if (!op.own) return op;
    read("level",1,90); read("elite",0,2); read("potential",1,6); read("mainSkillLevel",1,7);
    for (const key of ["skills","equips"]) {
      if (raw[key]==null) continue;
      const values=raw[key];
      if (!Array.isArray(values) || values.length>(key==="skills" ? 3 : 8)) invalid();
      const seen = new Set();
      op[key]=values.map(v=>{
        if (!snapshotText(v?.id) || seen.has(v.id) || !Number.isInteger(v.level) || v.level<0 || v.level>3) invalid();
        seen.add(v.id);
        if (key==="skills") return {id:v.id,level:v.level};
        if (typeof v.type!=="string" || !/^[A-Za-z0-9_-]{0,12}$/.test(v.type) || (v.level && !v.type)) invalid();
        return {id:v.id,type:v.type,level:v.level};
      });
    }
    return op;
  });
}

function operFileDetails(op) {
  if (!op.own) return "未拥有";
  const badges = {A:"α",B:"β",X:"χ",Y:"γ",D:"Δ"};
  const parts = ["已拥有"];
  if (op.elite!=null) parts.push("精"+op.elite);
  if (op.level) parts.push("Lv"+op.level);
  if (op.potential) parts.push("潜能 "+op.potential);
  if (op.mainSkillLevel) parts.push("技能等级 "+op.mainSkillLevel);
  if (op.skills?.length) parts.push("专精 "+op.skills.map(s=>s.level).join("/"));
  const mods = op.equips?.filter(e=>e.level>0).map(e=>
    (Object.hasOwn(badges,e.type) ? badges[e.type]+" ("+e.type+")" : e.type)+" "+e.level+" 级");
  if (mods?.length) parts.push("模组 "+mods.join("、"));
  return parts.join(" · ");
}

function operFileRows(rows) {
  return rows.map(op=>`<li><bdi>${escapeHtml(op.name)}</bdi> ${op.rarity ? "★".repeat(op.rarity) : ""}
    <small>${escapeHtml(op.id)}</small><div>${escapeHtml(operFileDetails(op))}</div></li>`).join("");
}

function openOperFile(trigger) {
  if (!trigger.isConnected || TOOLS_STATE.tab!==1 || state.currentView!=="tools") return;
  const dialog=document.createElement("dialog");
  dialog.className="operFile";
  dialog.setAttribute("aria-label","本地干员表");
  dialog.innerHTML=`<div class="operFileHead"><h3>本地干员表</h3><button type="button" data-oper-close>关闭</button></div>
    <p>选择桌面端或 Web 导出的 JSON（最多 1 MiB）。仅在本页查看，关闭后丢弃，不会覆盖识别结果或用于任务。</p>
    <label>干员文件 <input type="file" accept=".json,application/json" data-oper-file></label>
    <p role="status"></p><section data-oper-preview></section>`;
  trigger.closest(".toolsGrid").append(dialog);
  const input=dialog.querySelector("[data-oper-file]");
  const status=dialog.querySelector('[role="status"]');
  const preview=dialog.querySelector("[data-oper-preview]");
  let generation=0, rows=[];
  const active=()=>dialog.isConnected && dialog.open && state.currentView==="tools" && TOOLS_STATE.tab===1;
  const render=()=>{
    const owned=rows.filter(r=>r.own).length;
    status.textContent=`文件共 ${rows.length} 人，已拥有 ${owned} 人，未拥有 ${rows.length-owned} 人。未提供的练度信息留空。`;
    preview.innerHTML=`<ul class="operFileRows" tabindex="0" aria-label="文件中的干员">${operFileRows(rows)}</ul>`;
  };
  dialog.querySelector("[data-oper-close]").onclick=()=>dialog.close();
  dialog.addEventListener("close",()=>{
    ++generation;
    rows=[];
    dialog.remove();
    if (trigger.isConnected) trigger.focus({preventScroll:true});
  },{once:true});
  input.addEventListener("change",async()=>{
    const file=input.files?.[0];
    if (!file || !active()) return;
    const ticket=++generation;
    input.value="";
    preview.replaceChildren();
    rows=[];
    status.textContent="正在读取文件…";
    try {
      if (!file.size || file.size>OPER_FILE_LIMIT) throw Error("请选择不超过 1 MiB 的非空干员 JSON。");
      const text=await file.text().catch(()=>{throw Error("文件读取失败。");});
      if (!active() || generation!==ticket) return;
      rows=parseOperFile(text);
      render();
    } catch(error) {
      if (active() && generation===ticket) status.textContent=error.message;
    }
  });
  dialog.showModal();
}
