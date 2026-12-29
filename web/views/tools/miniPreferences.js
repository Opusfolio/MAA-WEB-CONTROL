// Drafts belong to the currently loaded identity. A background snapshot refresh
// must never replace a draft or advance its optimistic write version.
const MINI_PREFS = {identity:"",records:{},shop:null,pending:null,changes:0};

function resetMiniPreferences() {
  Object.assign(MINI_PREFS,{identity:"",records:{},shop:null,pending:null});
  MINI_PREFS.changes++;
  Object.assign(STRONGHOLD_STATE,{mode:"badge",target:3,runs:60,attempts:0});
}

function applyMiniPreference(kind,record) {
  MINI_PREFS.records[kind]=record || null;
  if (!record || record.invalid) return;
  const value=record.value;
  if (kind==="stronghold") {
    Object.assign(STRONGHOLD_STATE,{mode:value.mode,target:value.target,runs:value.runs,attempts:value.attempts});
  } else MINI_PREFS.shop={presets:[...value.presets],text:value.text,other:value.other};
}

function initMiniPreferences(data) {
  if (data.identity===MINI_PREFS.identity) return;
  resetMiniPreferences();
  MINI_PREFS.identity=data.identity;
  for (const kind of ["stronghold","event_shop"]) applyMiniPreference(kind,data.mini_preferences?.[kind]);
}

function miniSyncReady() {
  return toolsReady() && MINI_PREFS.identity===toolsIdentity && typeof profileSession!=="undefined" &&
    profileSession?.tag && !profileSession.pending && profileSession.savedVersion===profileEditVersion;
}

function renderMiniPreferences(kind) {
  const record=MINI_PREFS.records[kind];
  const blocked=record?.invalid || !miniSyncReady();
  const note=record?.invalid ? "已存设置格式异常，请检查工具状态文件。" :
    blocked ? "请先保存并载入当前配置。" : record ? "本配置已有设置。编辑后请再次保存。" :
      "尚未保存到当前配置。";
  const disabled=blocked ? " disabled" : "";
  return `<div class="miniPreferences" data-mini-pref="${kind}">
    <div class="buttonRow">
      <button type="button" data-mini-pref-action="save"${disabled}>保存到当前配置</button>
      <button type="button" data-mini-pref-action="read"${disabled}>重新读取</button>
    </div>
    <small>${note} 保存后可在其他浏览器读取，不会启动任务。</small>
  </div>`;
}

function miniPreferenceValue(kind) {
  if (kind==="event_shop") {
    eventShopRequest();
    const {saved}=eventShopSettings();
    return {presets:saved.presets,other:saved.other,text:saved.text};
  }
  const {mode,target,runs,attempts}=STRONGHOLD_STATE;
  buildStrongholdParams({...STRONGHOLD_STATE,mode:"badge"});
  return {mode,target,runs,attempts};
}

async function syncMiniPreference(kind,action) {
  if (!["stronghold","event_shop"].includes(kind) || !["save","read"].includes(action) ||
      MINI_PREFS.pending || !miniSyncReady() || MINI_PREFS.records[kind]?.invalid) {
    throw Error("小游戏设置尚未就绪，请重新载入当前配置。");
  }
  const scope=currentToolsScope(), identity=toolsIdentity, tag=profileSession.tag;
  const request={kind,changes:MINI_PREFS.changes};
  const record=MINI_PREFS.records[kind];
  const save=action==="save";
  if (!save && !window.confirm("将用配置中保存的设置替换这一组编辑，继续吗？")) return;
  const payload=save ? {version:record?.version || "",value:miniPreferenceValue(kind)} : null;
  const query=`?profile_name=${encodeURIComponent(state.profile.name)}`;
  const headers={"If-Match":tag,"X-MAA-Tools-Identity":identity};
  MINI_PREFS.pending=request;
  const current=()=>MINI_PREFS.pending===request && scope===currentToolsScope() &&
    identity===toolsIdentity && miniSyncReady() && tag===profileSession.tag;
  try {
    const data=save ? await api(`/api/tools/preferences/${kind}${query}`,{method:"PUT",headers,body:JSON.stringify(payload)}) :
      await api(`/api/tools/state${query}`,{headers,cache:"no-store"});
    if (!current()) {
      if (MINI_PREFS.pending===request) showNotice("配置已变化，请重新读取并确认设置。","warning");
      return;
    }
    if (data.identity!==identity || (save && data.kind!==kind)) throw Error("配置身份已变化，请重新读取。");
    if (request.changes!==MINI_PREFS.changes) {
      throw Error(save ? "提交后又有编辑，当前草稿已保留，请重新读取并核对。" : "读取期间又有编辑，已保留当前草稿。");
    }
    const item=save ? {version:data.version,value:data.value} : data.mini_preferences?.[kind];
    if (!item) return showNotice("当前配置还没有保存这组设置，已保留当前编辑。","info");
    if (item.invalid || !item.value || !item.version) throw Error("配置中的小游戏设置不可用，请核对工具状态文件。");
    applyMiniPreference(kind,item);
    MINI_PREFS.pending=null;
    renderToolsView();
    showNotice(save ? "已保存到当前配置。" : "已从当前配置读取，请核对后再启动。","success");
  } catch (error) {
    if (current()) {
      if (error.status===409 || error.status===412) throw Error("配置或设置已被修改。请先重新读取，核对差异后再保存。");
      throw error;
    }
  } finally {
    if (MINI_PREFS.pending===request) MINI_PREFS.pending=null;
  }
}
