// A standalone exercise sheet. No runner, API, profile or real timer bindings.
const MaaTutorial = (() => {
  const key = "maa-web.tutorial.v1";
  const esc = value => escapeHtml(String(value ?? ""));
  const stageOptions = ["1-7","AP","AP-5","CE","CE-6","LS","SK"];
  const updateOptions = ["请选择","资源更新","Web 更新","核心更新"];
  const tasks = ["开始唤醒","理智作战","自动肉鸽"];
  const select = (id,label,options) => ({id,label,options});
  const toggle = (id,label) => ({id,label,type:"checkbox"});
  const time = {id:"time",label:"主机时间",type:"time"};
  const quantity = {id:"count",label:"目标数量",type:"number"};
  const material = select("item","材料",["请选择","固源岩","糖","酮凝集"]);
  const goal = select("type","目标类型",["本次掉落","库存保持"]);
  const lessons = [
    {id:"AddFight",name:"添加任务",goal:"保留开始唤醒，并在它之后添加理智作战。",
      fields:[select("task","添加任务",["请选择",...tasks.slice(1)])],action:"添加到队列",initial:{queue:["开始唤醒"]},
      act:d=>{if (tasks.slice(1).includes(d.task) && !d.queue.includes(d.task)) d.queue.push(d.task);},
      valid:d=>d.queue.join() === "开始唤醒,理智作战",
      hint:"先选理智作战，再点击添加。多加了任务可以重置本题。"},
    {id:"StagePriority",name:"备选顺序",goal:"先刷采购凭证，未开放时刷龙门币，最后用 1-7 兜底。",
      fields:[toggle("enabled","使用备选关卡"),...["首选","第二项","兜底"].map((s,i)=>select("s"+i,s,stageOptions))],
      valid:d=>d.enabled && ["AP","AP-5"].includes(d.s0) && ["CE","CE-6"].includes(d.s1) && d.s2==="1-7",
      hint:"开启备选，依次选 AP、CE 和 1-7。新输入的资源关简称会选择最高可代理关。"},
    {id:"TargetDrop",name:"指定掉落",goal:"在 1-7 新刷 10 个固源岩，已有库存不计入目标。",
      fields:[select("stage","关卡",stageOptions),goal,material,quantity],initial:{count:5},
      valid:d=>d.stage==="1-7" && d.type==="本次掉落" && d.item==="固源岩" && Number(d.count)===10,
      hint:"选择本次掉落，材料选固源岩，数量改为 10。实际任务在理智作战中设置。"},
    {id:"InventoryTarget",name:"库存保持",goal:"已有 58 个固源岩。使用 1-7 将库存补足到 100 个。",
      fields:[select("stage","关卡",stageOptions),goal,material,quantity],initial:{count:50},
      valid:d=>d.stage==="1-7" && d.type==="库存保持" && d.item==="固源岩" && Number(d.count)===100,
      hint:"库存保持填写期望总量 100，实际还缺 42。请在真实任务中核对仓库读数。"},
    {id:"ChipStock",name:"芯片预设",goal:"用预设同时添加八个职业的芯片和芯片组，保留默认数量。",
      fields:[toggle("chip","芯片 · 每种 20"),toggle("pack","芯片组 · 每种 32")],action:"确认追加",initial:{queue:[]},
      act:d=>{for(const [field,name] of [["chip","芯片"],["pack","芯片组"]]) if(d[field]&&!d.queue.includes(name)) d.queue.push(name);},
      valid:d=>d.queue.length===2,hint:"两种预设都要勾选，再确认追加。重复追加会跳过已有材料。"},
    {id:"ScheduledStart",name:"定时执行",goal:"让示例配置每天在主机时间 17:00 启动。",
      fields:[toggle("enabled","启用定时执行"),toggle("slot","启用该时段"),time],initial:{time:"12:00"},
      valid:d=>d.enabled && d.slot && d.time==="17:00",hint:"定时总开关和具体时段都需要启用。主机时间可能与游戏区服时间不同。"},
    {id:"DailyReconnect",name:"换日重连",goal:"在 04:00 至 07:59 之间，先唤醒游戏再执行肉鸽。允许本次定时打断旧队列。",
      fields:[select("queueType","任务顺序",["自动肉鸽","开始唤醒 → 自动肉鸽","自动肉鸽 → 开始唤醒"]),
        toggle("slot","启用每天执行"),time,toggle("force","强制启动")],initial:{time:"03:50"},
      valid:d=>d.slot && d.force && /^0[4-7]:[0-5]\d$/.test(d.time) && d.queueType==="开始唤醒 → 自动肉鸽",
      hint:"可试 04:10，避开换日时刻。真实的强制启动可能中断正在运行的队列。"},
    {id:"TimerOnce",name:"单次定时",goal:"保留 06:00、12:00、18:00 和 00:00 的每日定时，另外添加一次 16:00。",
      fields:[...["06:00","12:00","18:00","00:00"].map(t=>toggle(t,t+" 每天")),
        select("repeat","新增时段",["未启用","每天","仅一次"]),time],
      initial:{"06:00":true,"12:00":true,"18:00":true,"00:00":true,time:"00:00"},
      valid:d=>["06:00","12:00","18:00","00:00"].every(t=>d[t]) && d.repeat==="仅一次" && d.time==="16:00",
      hint:"不要取消已有四项。新增时段选择仅一次，时间填 16:00。"},
    {id:"RecruitRobot",name:"公招保留",goal:"自动公招遇到支援机械标签时保留该标签。",
      fields:[toggle("keep","启用标签保留"),toggle("support","支援"),toggle("robot","支援机械"),toggle("guard","近卫干员")],
      valid:d=>d.keep && d.robot,hint:"支援机械与支援是两个标签。勾选支援机械，还需要开启标签保留。"},
    {id:"ExportLogs",name:"导出日志",goal:"找到问题反馈中的日志导出入口，模拟导出一次。不会读取或下载真实日志。",
      fields:[select("section","设置分区",["运行设置","问题反馈","更新设置"])],
      action:"模拟导出日志",act:d=>{d.exported=d.section==="问题反馈";},
      valid:d=>d.section==="问题反馈" && d.exported,hint:"先选问题反馈，再模拟导出。对外分享真实日志前，请检查脱敏结果。"},
    {id:"SettingsSearch",name:"搜索设置",goal:"输入关键词查找并选中“定时任务提前提醒”和“日志时间范围”，其余保持关闭。",
      fields:[{id:"query",label:"搜索设置",type:"search"},toggle("notice","定时任务提前提醒"),toggle("history","日志时间范围"),
        toggle("auto","自动下载更新包"),toggle("daily","昨日游戏日报")],
      valid:d=>d.searched && d.notice && d.history && !d.daily && !d.auto,
      hint:"先搜“提前”，选择提醒。再搜“日志”，选择日志时间范围。清空关键词可核对全部选项。"},
    {id:"DragDropUpdate",name:"识别更新包",goal:"为三种示例内容选择对应的 Web 更新入口。练习不会上传文件或安装更新。",
      fields:[select("web","控制台页面和服务",updateOptions),select("core","Linux libMaaCore.so",updateOptions),
        select("res","MaaResource 关卡数据",updateOptions)],
      valid:d=>d.web==="Web 更新" && d.core==="核心更新" && d.res==="资源更新",
      hint:"控制台对应 Web，动态库对应核心，识别模板与关卡数据对应资源。正式更新前请核对目标版本。"}
  ];
  let index=0, draft=null, result="", passed=false;
  const completed = new Set();
  // Match the upstream difficulty rewards and prices, in hundredths of a coin.
  const rewardsKey="maa-web.tutorial.rewards.v1";
  const weights={StagePriority:2,ChipStock:2,DailyReconnect:2,TimerOnce:2,DragDropUpdate:3};
  const themes=[
    {id:"solar",name:"暮光轨道",cost:325},
    {id:"ridge",name:"青峰叠影",cost:799},
    {id:"tide",name:"珊瑚潮汐",cost:325}
  ];
  const formatCoins=value=>String(value/100);
  const reward=lesson=>weights[lesson.id] || 1;
  const difficulty=["全部难度","低","中","高"];
  const progress=["全部进度","未完成","已完成"];
  let difficultyFilter=0, progressFilter=0;

  function matches(lesson) {
    return (!difficultyFilter || reward(lesson)===difficultyFilter) &&
      (!progressFilter || completed.has(lesson.id)===(progressFilter===2));
  }

  function nextLesson() {
    return lessons.findIndex(l=>matches(l) && !completed.has(l.id));
  }

  function filters() {
    const options=(list,value)=>list.map((label,i)=>
      `<option value="${i}"${i===value?" selected":""}>${label}</option>`).join("");
    return `<div class="practiceFilters">
      <label>难度<select data-practice-filter="difficulty">${options(difficulty,difficultyFilter)}</select></label>
      <label>进度<select data-practice-filter="progress">${options(progress,progressFilter)}</select></label>
      <button type="button" data-practice-action="clearFilters">清除筛选</button>
    </div>`;
  }

  function lessonList() {
    const buttons=lessons.flatMap((lesson,i)=>matches(lesson)?[
      `<button type="button" data-practice-go="${i}" ${completed.has(lesson.id)?"data-passed":""} ${i===index?'aria-current="step"':""}>
        ${i+1}. ${lesson.name} <small>${difficulty[reward(lesson)]}</small></button>`]:[]);
    const count=buttons.length?`共 ${buttons.length} 题`:"没有符合条件的练习";
    return `<small aria-live="polite">${count}${matches(lessons[index])?"":" · 当前题目不在筛选结果中，已保留作答"}</small>
      <nav aria-label="练习列表">${buttons.join("")}</nav>`;
  }

  function refreshList(root) {
    root.querySelector("[data-practice-list]").innerHTML=lessonList();
    root.querySelector('[data-practice-action="next"]').hidden=!passed || nextLesson()<0;
  }
  let shopNote="";

  function rewards() {
    load();
    const saved=MaaStorage.readObject(rewardsKey,{});
    const earned=lessons.reduce((total,lesson)=>total+(completed.has(lesson.id)?100*reward(lesson):0),0);
    const owned=[];
    let balance=earned;
    for (const id of Array.isArray(saved.owned)?saved.owned:[]) {
      const item=themes.find(theme=>theme.id===id);
      if (!item || owned.includes(id) || balance<item.cost) continue;
      owned.push(id);
      balance-=item.cost;
    }
    return {earned,balance,owned,selected:owned.includes(saved.selected)?saved.selected:""};
  }

  function selectTheme(id) {
    const {owned}=rewards();
    if (id!=="" && !owned.includes(id)) return false;
    MaaStorage.writeObject(rewardsKey,{owned,selected:id});
    if (rewards().selected!==id) return false;
    if (typeof applyAppearance==="function") applyAppearance();
    return true;
  }

  function themeChoices() {
    const {owned,selected}=rewards();
    return {selected,options:themes.filter(t=>owned.includes(t.id)).map(t=>({value:t.id,label:t.name}))};
  }

  function shopAction(id) {
    const item=themes.find(t=>t.id===id);
    if (!item) return;
    const {owned,selected,balance}=rewards();
    const failure="保存失败，请检查浏览器是否允许本地存储。";
    if (owned.includes(id)) {
      const next=selected===id?"":id;
      if (!selectTheme(next)) shopNote=failure;
      else if (!next) shopNote="已关闭互动背景。";
      else if (typeof SETTINGS_STATE!=="undefined" && SETTINGS_STATE.backgroundEnabled)
        shopNote="已选择"+item.name+"。关闭「设置 → 背景设置 → 显示自定义背景」后显示。";
      else shopNote="正在使用"+item.name+"。";
      return;
    }
    if (balance<item.cost || !window.confirm(`使用 ${formatCoins(item.cost)} 牛牛币兑换「${item.name}」？\n只使用本浏览器的练习奖励。`)) return;
    const latest=rewards();
    if (latest.owned.includes(id) || latest.balance<item.cost) return;
    MaaStorage.writeObject(rewardsKey,{owned:[...latest.owned,id],selected:latest.selected});
    shopNote=rewards().owned.includes(id)?"已兑换"+item.name+"，点「使用」即可切换。":failure;
  }

  function renderShop() {
    const {owned,selected,balance,earned}=rewards();
    return `<details class="practiceShop">
      <summary>互动背景商城 · ${formatCoins(balance)} 牛牛币</summary>
      <small>首次答对每题可得 1–3 币。累计获得 ${formatCoins(earned)} / 18 币。仅限本浏览器，不涉及游戏货币。</small>
      <div class="practiceThemes">${themes.map(t=>{
        const active=t.id===selected, unlocked=owned.includes(t.id);
        return `<div><span class="practicePreview" data-practice-theme="${t.id}" aria-hidden="true"></span>
          <strong>${t.name}</strong>
          <small>${active?"已选中":unlocked?"已兑换":formatCoins(t.cost)+" 牛牛币"}</small>
          <button type="button" data-practice-shop="${t.id}" ${!unlocked && t.cost>balance?"disabled":""}>${active?"关闭":unlocked?"使用":t.cost>balance?"余额不足":"兑换"}</button></div>`;
      }).join("")}</div>
      <p aria-live="polite">${esc(shopNote)}</p>
    </details>`;
  }

  function reset(i) {
    const lesson=lessons[i];
    if (!Number.isInteger(i) || !lesson) return;
    shopNote="";
    index=i;
    result="";
    passed=false;
    draft=Object.fromEntries(lesson.fields.map(f=>[f.id,f.options?.[0]??(f.type==="checkbox"?false:"")]));
    Object.assign(draft,lesson.initial);
    if (draft.queue) draft.queue=[...draft.queue];
  }

  function load() {
    const saved=MaaStorage.readObject(key,{});
    for(const lesson of lessons) if(saved[lesson.id]===true) completed.add(lesson.id);
  }

  function field(f) {
    const attr=`data-practice-key="${esc(f.id)}"`;
    const val=draft[f.id];
    if (f.options) return `<label>${esc(f.label)}<select ${attr}>${f.options.map(v=>
      `<option${v===val?" selected":""}>${esc(v)}</option>`).join("")}</select></label>`;
    if (f.type==="checkbox") return `<label${draft.query && !f.label.includes(draft.query.trim())?" hidden":""}>
      <input ${attr} type="checkbox"${val?" checked":""} />${esc(f.label)}</label>`;
    return `<label>${esc(f.label)}<input ${attr} type="${f.type}" value="${esc(val)}"${f.type==="search"?' maxlength="40"':' '}/></label>`;
  }

  function render() {
    if (!draft) {
      load();
      const next=lessons.findIndex(l=>!completed.has(l.id));
      reset(Math.max(0,next));
    }
    const lesson=lessons[index];
    const badges=["作战规划","定时安排","工具应用"].filter((_,i)=>
      lessons.slice([0,5,8][i],[5,8,12][i]).every(l=>completed.has(l.id)));
    return `<div class="toolsScroll tutorial" data-tutorial>
      <header><strong>交互教程 · 练习区</strong><span>${completed.size} / ${lessons.length}
        <progress aria-label="练习进度" value="${completed.size}" max="${lessons.length}"></progress></span></header>
      <small>仅使用示例数据。不会启动任务、连接设备或修改任务配置。完成记录保存在当前浏览器。</small>
      ${renderShop()}
      ${filters()}
      <div data-practice-list>${lessonList()}</div>
      <section>
        <h3 tabindex="-1">${index+1}. ${lesson.name} <small>${completed.has(lesson.id)?"已完成":"首次通过 +"+reward(lesson)+" 币"}</small></h3><p>${lesson.goal}</p>
        <div class="practiceFields">${lesson.fields.map(field).join("")}
          ${lesson.action?`<div class="practiceActions"><button type="button" data-practice-action="apply">${lesson.action}</button>
            ${draft.queue?`<span data-practice-order>${draft.queue.join(" → ")||"尚未添加"}</span>`:""}</div>`:""}
        </div>
        <details><summary>查看提示</summary><p>${lesson.hint}</p></details>
        <footer><button type="button" data-practice-action="check">检查答案</button>
          <button type="button" data-practice-action="reset">重置本题</button>
          <button type="button" data-practice-action="next"${passed&&nextLesson()>=0?"":" hidden"}>下一道未完成</button></footer>
        <div role="status">${esc(result)}</div>
      </section>
      <p>${badges.length?"已获得徽章 · "+badges.join("　"):"完成第 1 至 5 题可获得作战规划徽章。"}</p>
    </div>`;
  }

  function edit(event) {
    const input=event.target, id=input.dataset.practiceKey;
    if (draft && input.dataset.practiceFilter) {
      const value=Number(input.value);
      if (!Number.isInteger(value)) return;
      if (input.dataset.practiceFilter==="difficulty" && difficulty[value]) difficultyFilter=value;
      else if (input.dataset.practiceFilter==="progress" && progress[value]) progressFilter=value;
      else return;
      refreshList(input.closest("[data-tutorial]"));
      return;
    }
    if (!draft || !lessons[index].fields.some(f=>f.id===id)) return;
    const root=input.closest("[data-tutorial]");
    draft[id]=input.type==="checkbox"?input.checked:input.value;
    if (id==="query") {
      if (draft.query.trim()) draft.searched=true;
      for(const box of root.querySelectorAll('input[type="checkbox"]')) {
        const label=box.closest("label");
        label.hidden=!label.textContent.includes(draft.query.trim());
      }
    }
    if (id==="section") draft.exported=false;
    result="";
    passed=false;
    root.querySelector('[role="status"]').textContent="";
    root.querySelector('[data-practice-action="next"]').hidden=true;
  }

  function click(event) {
    const btn=event.target.closest("button");
    if (!btn || !draft) return;
    const root=btn.closest("[data-tutorial]"), lesson=lessons[index];
    if (btn.dataset.practiceShop) {
      shopAction(btn.dataset.practiceShop);
      const shop=root.querySelector(".practiceShop");
      shop.outerHTML=renderShop();
      const next=root.querySelector(".practiceShop");
      next.open=true;
      [...next.querySelectorAll("button")].find(el=>el.dataset.practiceShop===btn.dataset.practiceShop)?.focus({preventScroll:true});
      return;
    }
    const action=btn.dataset.practiceAction;
    if (action==="clearFilters") {
      difficultyFilter=progressFilter=0;
      for(const field of root.querySelectorAll("[data-practice-filter]")) field.value="0";
      refreshList(root);
      return;
    }
    if (btn.dataset.practiceGo!==undefined) reset(Number(btn.dataset.practiceGo));
    else if (action==="reset") reset(index);
    else if (action==="next" && passed && nextLesson()>=0) reset(nextLesson());
    else if (action==="apply" && lesson.act) {
      lesson.act(draft);
      passed=false;
      result=lesson.id==="ExportLogs"?(draft.exported?"示例日志已导出，可以检查答案。":"此分区没有日志导出入口。"):"";
    } else if (action==="check") {
      passed=Boolean(lesson.valid(draft));
      if (passed) {
        load();
        completed.add(lesson.id);
        MaaStorage.writeObject(key,Object.fromEntries([...completed].map(id=>[id,true])));
        result=completed.size===lessons.length?"全部练习已完成，三个徽章已获得。":"回答正确。"+lesson.hint;
      } else result="还未达成目标。"+lesson.hint;
    } else return;
    const top=root.scrollTop;
    const host=root.parentElement;
    host.innerHTML=render();
    const panel=host.querySelector("[data-tutorial]");
    panel.scrollTop=top;
    const focus=action==="check"||action==="apply"?panel.querySelector(`[data-practice-action="${action}"]`):panel.querySelector("h3");
    focus.focus({preventScroll:true});
    focus.scrollIntoView({block:"nearest"});
  }
  return {render,click,edit,themeChoices,selectTheme};
})();
