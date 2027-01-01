// A desktop export is a viewer input, never evidence for a task, stock or
// account. Keep only public columns in a short-lived dialog closure.
const OPER_FILE_LIMIT = 1024 * 1024;

function parseOperFile(text) {
  if (typeof text!=="string" || text.length>OPER_FILE_LIMIT) throw Error("请选择不超过 1 MiB 的干员 JSON。");
  let source;
  try { source=JSON.parse(text.replace(/^\uFEFF/,"")); }
  catch { throw Error("文件不是有效的 JSON。"); }
  return normalizeOperFileRows(source);
}

function normalizeOperFileRows(source) {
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
  if (op.skills?.length) parts.push("专精 "+op.skills.map(s=>s.level??"?").join("/"));
  const mods = op.equips?.filter(e=>e.level>0).map(e=>
    (Object.hasOwn(badges,e.type) ? badges[e.type]+" ("+e.type+")" : e.type)+" "+e.level+" 级");
  if (mods?.length) parts.push("模组 "+mods.join("、"));
  if (op.equips?.some(e=>e.level==null)) parts.push("部分模组等级未知");
  return parts.join(" · ");
}

function operFileRows(rows) {
  return rows.map(op=>`<li><bdi>${escapeHtml(op.name)}</bdi> ${op.rarity ? "★".repeat(op.rarity) : ""}
    <small>${escapeHtml(op.id)}</small><div>${escapeHtml(operFileDetails(op))}</div></li>`).join("");
}

const OPER_FILE_VIEWS = [
  ["all","全部干员"],["own","已拥有"],["missing","未拥有"],["low","未满潜"],
  ["rank7","技能 7 级"],["mastery","有专精"],["max","有专三"],["module","已开模组"],["mod3","有三级模组"]
];

function operFilePage(rows,filter) {
  const norm=value=>String(value).normalize("NFKC").trim().toLowerCase();
  const query=norm(filter.text);
  const matches=rows.filter(op=>{
    if (query && ![op.name,op.id,...(op.aliases || [])].some(n=>typeof n==="string" && norm(n).includes(query))) return false;
    if (filter.view==="all") return true;
    if (filter.view==="missing") return !op.own;
    if (!op.own) return false;
    switch (filter.view) {
      case "own": return true;
      case "low": return operProgressMatch(op,"low");
      case "rank7": return op.mainSkillLevel===7;
      case "mastery": return op.skills?.some(s=>s.level>0);
      case "max": return op.skills?.some(s=>s.level===3);
      case "module": return op.equips?.some(e=>e.level>0);
      case "mod3": return op.equips?.some(e=>e.level===3);
      default: return false;
    }
  });
  const pages=Math.max(1,Math.ceil(matches.length/OPER_PAGE_SIZE));
  const page=Math.max(0,Math.min(filter.page,pages-1));
  const start=page*OPER_PAGE_SIZE;
  return {page,pages,matches,items:matches.slice(start,start+OPER_PAGE_SIZE)};
}

function operFileTable(rows,format,includeTraining=false) {
  if (!rows.length || !["md","csv"].includes(format)) throw Error("请选择有记录的干员表和导出格式。");
  const training=includeTraining || rows.some(op=>op.own && (op.mainSkillLevel!=null || op.skills?.length || op.equips?.length));
  const headers=["干员名","ID","星级","精英阶段","等级","拥有","潜能"];
  if (training) headers.push("技能等级","技能专精","模组");
  const data=rows.map(op=>{
    const line=[op.name,op.id,op.rarity,op.elite,op.level,op.own ? "是":"否",op.potential];
    if (training) line.push(op.mainSkillLevel,op.skills?.map(s=>s.level??"?").join("/"),
      op.equips?.filter(e=>e.level>0).map(e=>e.type+e.level).join(" "));
    return line;
  });
  return snapshotTable(headers,data,format);
}

function trainingExport(rows) {
  let partial=0;
  const data=rows.map(op=>{
    const {id,name,own,rarity,elite,level,potential,mainSkillLevel}=op;
    const item={id,name,own,rarity,elite,level,potential,mainSkillLevel};
    let incomplete=false;
    for (const key of ["skills","equips"]) {
      const values=op[key];
      if (!values?.length) continue;
      // Never compress a sparse list into different skill slots. Older
      // snapshots only have levels and remain usable for the text exports.
      if (values.some(v=>!snapshotText(v.id) || !Number.isInteger(v.level))) {
        incomplete=true;
        continue;
      }
      item[key]=values.map(({id,type,level})=>key==="skills" ? {id,level} : {id,type,level});
    }
    if (incomplete) partial++;
    return item;
  });
  const text=JSON.stringify(normalizeOperFileRows(data),null,2);
  if (new TextEncoder().encode(text).length>OPER_FILE_LIMIT) throw Error("请缩小筛选范围。");
  return {text,partial};
}

function wireOperFileRows(preview,rows,canExportTraining) {
  const training=typeof canExportTraining==="function";
  const label=training ? "一图流练度" : "文件中的干员";
  const views=training ? OPER_FILE_VIEWS.filter(([key])=>!["own","missing"].includes(key)) : OPER_FILE_VIEWS;
  preview.innerHTML=`<div class="operFileControls">
    <input type="search" data-file-query maxlength="128" placeholder="干员名或 ID" aria-label="搜索${label}">
    <select aria-label="筛选${label}" data-file-view>${views.map(([k,v])=>option(k,v,"all")).join("")}</select>
    <button type="button" data-file-clear>清除</button></div>
    <div class="operFileControls"><span>${training ? "导出一图流全部匹配项" : "导出文件内全部匹配项"}</span>
      ${training ? '<button type="button" data-file-export="json">JSON</button><button type="button" data-file-export="copy">复制 JSON</button>' : ""}
      <button type="button" data-file-export="csv">CSV</button>
      <button type="button" data-file-export="md">Markdown</button></div>
    ${training ? '<div data-file-result aria-live="polite"></div>' : ""}
    <div class="operNav"><button type="button" data-file-prev>上一页</button><span role="status"></span>
      <button type="button" data-file-next>下一页</button></div>
    <ul class="operFileRows" tabindex="0" aria-label="${label}"></ul>`;
  const find=k=>preview.querySelector(`[data-file-${k}]`);
  const input=find("query"), select=find("view"), prev=find("prev"), next=find("next");
  const list=preview.querySelector(".operFileRows");
  const buttons=preview.querySelectorAll("[data-file-export]");
  const notice=find("result");
  let feedback=0;
  const selection=requested=>operFilePage(rows,{text:input.value,view:select.value,page:requested});
  let page=0;
  const render=(requested=0,trigger)=>{
    if (notice) { feedback++; notice.textContent=""; }
    const result=selection(requested);
    page=result.page;
    buttons.forEach(btn=>{btn.disabled=!result.matches.length;});
    prev.disabled=page===0;
    next.disabled=page+1>=result.pages;
    preview.querySelector('[role="status"]').textContent=result.matches.length ?
      `匹配 ${result.matches.length} 人 · 第 ${page+1} / ${result.pages} 页` : "无匹配记录";
    list.innerHTML=operFileRows(result.items);
    list.scrollTop=0;
    if (trigger?.disabled) list.focus({preventScroll:true});
  };
  input.oninput=select.onchange=()=>render();
  buttons.forEach(btn=>{
    btn.onclick=async ()=>{
      if (!btn.isConnected || btn.disabled || !btn.closest("dialog[open]")) return;
      if (training ? !canExportTraining() : (TOOLS_STATE.tab!==1 || state.currentView!=="tools")) return;
      const format=btn.dataset.fileExport, {matches}=selection(page);
      if (training && matches.length && ["json","copy"].includes(format)) {
        const request=++feedback;
        let output;
        try {
          output=trainingExport(matches);
        } catch {
          notice.textContent="无法导出，请刷新记录或缩小筛选范围。";
          return;
        }
        const hint=output.partial ? `其中 ${output.partial} 人缺少编号或等级，已省略不完整的技能或模组明细。可用 CSV 或 Markdown 查看已知等级。` : "";
        if (format==="copy") {
          let copied=false;
          try { copied=await copyTextToClipboard(output.text); } catch {}
          if (request!==feedback || !btn.isConnected || !btn.closest("dialog[open]") || !canExportTraining()) return;
          notice.textContent=copied ? `已复制 ${matches.length} 人的 JSON。${hint}` : "复制失败，请改用 JSON 文件下载。";
        } else {
          try {
            downloadTextFile(output.text,"Arknights_OperBox_Yituliu.json");
            notice.textContent=`已请求下载 ${matches.length} 人的 JSON。${hint}`;
          } catch {
            notice.textContent="下载失败，请检查浏览器设置或复制 JSON。";
          }
        }
        return;
      }
      if (!matches.length || !["csv","md"].includes(format)) return;
      const prefix=training ? "Arknights_OperBox_Yituliu." : "Arknights_OperBox_Filtered.";
      downloadTextFile(operFileTable(matches,format,training),prefix+format);
    };
  });
  prev.onclick=()=>render(page-1,prev);
  next.onclick=()=>render(page+1,next);
  find("clear").onclick=()=>{
    input.value=""; select.value="all"; render(); input.focus();
  };
  render();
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
    wireOperFileRows(preview,rows);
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
