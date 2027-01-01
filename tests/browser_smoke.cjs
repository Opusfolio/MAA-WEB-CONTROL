// Run explicitly with Node 22+ and MAA_TEST_CHROME pointing at a Chrome executable.
// The browser uses a new temporary profile and CDP pipes, never a running browser.
// No HTTP server: Fetch intercepts the entire origin, including scripts and mocks.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const {spawn} = require('node:child_process');
const {once} = require('node:events');

const chrome = process.env.MAA_TEST_CHROME;
assert.ok(chrome && path.isAbsolute(chrome) && fs.statSync(chrome).isFile(), 'Set MAA_TEST_CHROME to an absolute Chrome path');
const root = path.resolve(__dirname, '../web');
const origin = 'http://127.0.0.1:49195';
const prefix = path.join(os.tmpdir(), 'maa-web-browser-');
const profile = fs.mkdtempSync(prefix);
const browser = spawn(chrome, [
  '--headless=new', `--user-data-dir=${profile}`, '--remote-debugging-pipe', '--no-first-run',
  '--disable-background-networking', '--disable-sync', '--no-default-browser-check', '--disable-extensions',
  '--disable-default-apps', '--disable-component-update', '--disable-domain-reliability', '--disable-breakpad',
  '--disable-features=MediaRouter,OptimizationHints,Translate', '--disable-client-side-phishing-detection',
  '--host-resolver-rules=MAP * ~NOTFOUND', '--proxy-server=127.0.0.1:9', '--proxy-bypass-list=<-loopback>',
  '--metrics-recording-only', '--no-pings', '--disable-gpu', 'about:blank'
], {windowsHide: true, stdio: ['ignore', 'ignore', 'ignore', 'pipe', 'pipe']});
const closed = once(browser, 'exit');
const pending = new Map(), errors = [], requests = new Set();
let previewPosts = 0, monitorReads = 0;
let activeReview = null, acknowledged = 0;
let seq = 0, remaining = '', sessionId;
function send(method, params = {}, session = sessionId, timeoutMs = 15000) {
  const id = ++seq;
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => { pending.delete(id); reject(Error('Timeout: ' + method)); }, timeoutMs);
    pending.set(id, response => {
      clearTimeout(timer);
      if (response.error) reject(Error(method + ': ' + response.error.message));
      else resolve(response.result);
    });
    browser.stdio[3].write(JSON.stringify({id, method, params, sessionId:session || undefined}) + '\0');
  });
}
const tasks = ['StartUp', 'Recruit', 'Infrast', 'Fight', 'Mall', 'Award', 'Roguelike', 'Reclamation'].map(type => ({
  id:type.toLowerCase(), type, name:type, enabled:false,
  params:type === 'Fight' ? {stage:'', series:1, weekly_schedule:true, weekly_plan:{'0':['1-7']}, drops:{30011:3}} : {}
}));
const fixture = {name:'offline', adb:{address:'emulator.invalid:5555',client_type:'Official'}, tasks};
const webVersion = '0.4.0-beta.2.dev123+gabc123456789.dirty';
let offlineRevision = 1;
const profileTag = () => `"${offlineRevision.toString(16).padStart(64, '0')}"`;
let snapshotWrites = 0;
let manualPreviews = 0, manualStarts = 0, manualProof;
let copilotPreviews = 0, copilotStarts = 0, copilotStops = 0, copilotProof, copilotActive = false;
const cpPath = '/sample/' + 'x'.repeat(104) + '.json';
const cpRunId = 'b'.repeat(32);
const templateDocument = {format:'maa-web-control-template',version:1,tasks:[{type:'Fight',params:{stage:'1-7',times:2}}]};
const templateReview = {document:templateDocument,rows:[{type:'Fight',fields:2}],warnings:['已过滤 <img src="unexpected">']};
const imported = new Map();
let lastImport, importPreviews = 0, exportsRead = 0;
let taskCopyPreviews = 0, taskCopyWrites = 0;
const copyTag = '"'+'b'.repeat(64)+'"';
let forecastReads = 0, forecastDetails = 0, updateHistoryReads = 0;
const schedule = {revision:4,enabled:true,emulator_launch:{enabled:true,command:'docker start simulated-only',wait_seconds:60},slots:[
  {enabled:true,once:true,profile_name:'offline',time:'07:00',once_at:'2026-12-25 07:00',snapshot_id:null},
  {enabled:false,once:false,profile_name:'offline',time:'18:00',once_at:null,snapshot_id:'a'.repeat(32)},
  {enabled:true,profile_name:'offline',time:'03:59',snapshot_id:'b'.repeat(32)},
  {enabled:true,profile_name:'offline',time:'03:59',weekdays:[4],force_start:true,snapshot_id:null},
  {enabled:true,profile_name:'offline',time:'09:00',weekdays:[],snapshot_id:null},
  {enabled:true,profile_name:'offline',time:'14:00',weekdays:[3],snapshot_id:null}
]};
const timerView = {client_type:'Official',game_day:'2026-12-24',post_action:'无',
  rows:tasks.map((task,i)=>({type:task.type,status:['ready','skipped','conditional'][i%3],detail:'模拟候选 · '+task.type})),
  warnings:['模拟检查，不会启动设备'],risks:[],
  budget:{medicine:2,stone:0,recruit:3,expiring:false,expedited:false,shopping:true,unlimited:true,unknown:true}};
function mockApi(url, request) {
  const query = url.pathname.slice(5);
  if (query==='remote/stage-preview') {
    assert.equal(request.method,'GET');
    assert.equal(url.searchParams.get('profile_name'),'offline');
    return {mode:'weekly',days:['follow','fixed','follow','skip','fixed','skip','skip']};
  }
  if (query==='adb/test-screenshot') {
    const headers=Object.fromEntries(Object.entries(request.headers).map(([k,v])=>[k.toLowerCase(),v]));
    assert.equal(headers['if-match'],profileTag());
    assert.equal(url.searchParams.get('profile_name'),'offline');
    assert.equal(request.method,'POST');
    return {ok:true,benchmark:{method:'RawBySocket',cost:'401'},metrics:{fps:33,cost:{min:0,avg:45,max:81}}};
  }
  if (query==='adb/detect') {
    const headers=Object.fromEntries(Object.entries(request.headers).map(([k,v])=>[k.toLowerCase(),v]));
    assert.equal(headers['if-match'],profileTag());
    assert.equal(url.searchParams.get('profile_name'),'offline');
    assert.equal(request.method,'POST');
    mockApi.scans=(mockApi.scans||0)+1;
    const current=fixture.adb.address;
    if (mockApi.scans%3===0) return {ok:true,devices:[current],address:current};
    // An older server may suggest the first device. The user must still choose.
    return {ok:true,devices:['local.invalid:5678',current,'1234567890ABCDEF'],address:'local.invalid:5678'};
  }
  if (query==='tools/oper-avatars') {
    assert.equal(request.method,'POST');
    assert.equal(url.search,'');
    assert.deepEqual(JSON.parse(request.postData), {ids:['char_206_sample']});
    return {char_206_sample:'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='};
  }
  if (query==='tools/preferences/stronghold') {
    const headers=Object.fromEntries(Object.entries(request.headers).map(([k,v])=>[k.toLowerCase(),v]));
    assert.equal(headers['if-match'],profileTag());
    assert.equal(headers['x-maa-tools-identity'],'simulation');
    assert.ok(!headers['x-maa-start-token'] && !headers['x-maa-confirmation']);
    assert.equal(url.searchParams.get('profile_name'),'offline');
    assert.equal(request.method,'PUT');
    const body=JSON.parse(request.postData);
    assert.deepEqual(body,{version:mockApi.stronghold?.version || '',value:{mode:'score',target:3,runs:60,attempts:0}});
    mockApi.stronghold={version:'a'.repeat(32),value:body.value};
    return {identity:'simulation',kind:'stronghold',...mockApi.stronghold};
  }
  if (query==='options/inventory-activities') {
    assert.equal(request.method,'GET');
    assert.equal(url.search,'?client_type=Official');
    assert.ok(!request.postData);
    return {client_type:'Official',presets:[{key:'act',label:'本期 <img>',targets:[
      {stage:'EA-7',item_id:'30013',quantity:200},{stage:'EA-8',item_id:'3261',quantity:200}]}]};
  }
  if (query==='update/history') {
    assert.equal(request.method,'GET');assert.equal(url.search,'');assert.ok(!request.postData);
    updateHistoryReads++;
    return {available:true,entries:[
      {component:'core',action:'download',trigger:'manual',status:'failed',started_at:'2026-12-24T12:00:00Z',
       stage:'download',reason:'http',http_status:502,attempts:3,message:'private-history',url:'https://private.invalid'},
      {component:'resource',action:'check',trigger:'scheduled',status:'ok',started_at:'2026-12-23T12:00:00Z'}
    ]};
  }
  if (query==='inference/devices') {
    assert.equal(request.method,'POST');assert.ok(!request.postData);
    return {source:'vulkan',devices:[{name:'GPU <img src="unwanted">'},{name:'GPU B'},{name:'llvmpipe',software:true}]};
  }
  if (query==='inference/ocr') {
    assert.equal(request.method,'POST');
    const config=JSON.parse(request.postData);
    assert.equal(config.device,1);assert.equal(config.backend,'webgpu');
    assert.deepEqual(Object.keys(config).sort(),['backend','client','device']);
    return {config,ok:false,accurate:true,passed:1,fallback:true,results:[{id:'word_multiline',passed:true,
      backend:'CPU',fallback:true,minimum:.93,threshold:.8,ms:12,expected:['A'.repeat(76)],actual:['<img src="unwanted">']}]};
  }
  if (query==='notifications/history-preview') {
    const headers=Object.fromEntries(Object.entries(request.headers).map(([k,v])=>[k.toLowerCase(),v]));
    assert.equal(request.method,'GET');
    assert.ok(!request.postData && !url.search);
    assert.equal(headers['x-maa-report-revision'],'demo-revision');
    return {cached:28,recent:9,eligible:7,attached:5,limit:5,minutes:10,active:true,filtered:true,pattern:true,timeout:false};
  }
  if (query==='notifications/preview' || query==='notifications' && request.method==='PUT') {
    const headers=Object.fromEntries(Object.entries(request.headers).map(([k,v])=>[k.toLowerCase(),v]));
    assert.equal(headers['if-match'],profileTag());
    assert.equal(headers['x-maa-tools-identity'],'simulation');
    assert.ok(!headers['x-maa-start-token'] && !headers['x-maa-confirmation']);
    if (query==='notifications/preview') {
      assert.equal(request.method,'GET');assert.ok(!request.postData);
      assert.equal(url.searchParams.get('profile_name'),'offline');
      return {message:'MAA 日报｜2026-12-23\n非模拟轮次：已完成 2/3\n作战结算待核 · <img src="unwanted">'};
    }
    const body=JSON.parse(request.postData);
    assert.equal(headers['x-maa-report-revision'],'demo-revision');
    assert.equal(body.report_profile,'offline');
    assert.ok(body.send_dispatch && body.send_anomalies && body.send_daily && body.send_advance);
    assert.equal(body.advance_minutes,5);
    assert.equal(body.quiet_mode,'fixed');
    assert.equal(body.quiet_after_minutes,12);
    assert.equal(body.quiet_repeat_minutes,7);
    assert.ok(!body.enabled && !body.report_identity);
    return {...body,report_revision:'demo-saved'};
  }
  if (query==='status' && copilotActive) return {state:'Running',copilot:true,run_id:cpRunId,review:null,
    copilot_progress:{total:2,current:2,phase:'battle',cleared:[1]},
    start_token:null,appended_tasks:1,total_tasks:1,current_profile:'offline'};
  if (query.startsWith('copilot/')) {
    assert.equal(request.method,'POST');
    const headers=Object.fromEntries(Object.entries(request.headers).map(([key,v])=>[key.toLowerCase(),v]));
    if (query!=='copilot/start') assert.ok(!headers['x-maa-start-token'] && !headers['x-maa-confirmation']);
    if (query==='copilot/stop') {
      assert.ok(copilotActive);
      assert.equal(url.searchParams.get('run_id'),cpRunId);
      copilotActive=false;
      copilotStops++;
      return {ok:true};
    }
    const {plan_id,...job}=JSON.parse(request.postData);
    if (query==='copilot/upload') {
      assert.equal(job.name,'example.json');assert.equal(job.content,'{"example":true}');
      return {ok:true,name:'example.json',path:cpPath};
    }
    if (query==='copilot/set') {
      assert.equal(job.code,'prts://s31');
      return {ok:true,set_id:31,name:'<img src="unexpected">',copilot_ids:[1010,1010]};
    }
    if (query==='copilot/resolve') {
      assert.ok([cpPath,'maa://1010','prts://1010'].includes(job.code));
      const online=job.code!==cpPath;
      if(job.refresh) {
        assert.deepEqual(job,{code:'prts://1010',refresh:true});
        return {ok:true,path:'/sample/refreshed.json',rating_action:{status:'sent'},
          info:{operation_type:'Copilot',source:'prts.plus',retrieval:'refreshed',upstream_id:1010,stage_name:'1-7',action_count:4}};
      }
      return {ok:true,path:cpPath,rating_action:online?{status:'available',token:'a'.repeat(32)}:null,
        info:{operation_type:'Copilot',source:online?'prts.plus':'local',retrieval:online?'cached':'local',stage_name:'1-7',title:'<img src="unexpected">',
        upstream_id:1010,difficulty:3,minimum_required:'v6.23.5',details:'x'.repeat(120)+' BV1AbCdEfGh9/?p=3&secret=x',
        opers:[{name:'模拟干员',skill:0}],action_count:3}};
    }
    if (query==='copilot/rating') {
      assert.deepEqual(job,{id:1010,rating:'Like',confirmed:true,token:'a'.repeat(32)});
      return {ok:true,id:1010,status:'sent'};
    }
    assert.equal(headers['if-match'],profileTag());
    if(job.task_type==='ParadoxCopilot'){
      assert.equal(query,'copilot/preview');assert.ok(!plan_id);
      assert.deepEqual(job.list,[cpPath]);
      copilotPreviews++;
      return {plan_id:'e'.repeat(64),profile_name:'offline',task_type:job.task_type,settings:{},client_type:'Official',
        rows:[{stage:'mem_demo_1',fingerprint:'b'.repeat(12),actions:1,groups:0,stage_names:[],difficulty:0,minimum:'',
          duplicate:false,direct_inputs:0,set_locations:0,operators:[],choices:[],
          paradox:{method:'handbook',name:'模拟目标',id:'char_001_demo',role:'Caster',skill:2}}]};
    }
    assert.equal(job.profile_name,'offline');assert.equal(job.task_type,'Copilot');
    assert.deepEqual(job.copilot_list,[{filename:cpPath,is_raid:true,nav_name_override:'1-7'}, {filename:cpPath,is_raid:false}]);
    assert.deepEqual(job.user_additional,[{name:'模拟干员',skill:3}]);
    assert.equal(job.support_unit_usage,2);assert.equal(job.support_unit_name,'模拟助战');
    assert.equal(job.formation,true);assert.equal(job.use_sanity_potion,true);
    assert.ok(!job.loop_times && !job.filename && !job.list);
    if (query==='copilot/start') {
      assert.equal(job.operbox_version,'b'.repeat(32));
      assert.ok(!('operbox_data_path' in job));
      assert.equal(headers['x-maa-start-token'],'c'.repeat(32));
      assert.equal(plan_id,'a'.repeat(64));assert.deepEqual(job,copilotProof);assert.ok(!copilotActive);
      copilotActive=true;copilotStarts++;
      return {ok:true,task_id:3,task_type:job.task_type,run_id:cpRunId,current_profile:'offline'};
    }
    assert.equal(query,'copilot/preview');assert.ok(!plan_id);
    copilotPreviews++;copilotProof=job;
    const {copilot_list,profile_name,task_type,...settings}=job;
    return {plan_id:'a'.repeat(64),profile_name,task_type,settings,client_type:'Official',
      rows:copilot_list.map(({filename,...opts},i)=>({...opts,stage:'1-7',fingerprint:'a'.repeat(12),actions:3,groups:1,
        empty_groups:job.operbox_version?['备用','<img src="forbidden">']:undefined,
        stage_names:[],difficulty:3,minimum:'v6.23.5',duplicate:i>0,direct_inputs:1,set_locations:0,
        action_review:{resets:1,waits:1,notes:[{code:'timer_before_reset',stage:1,step:2,count:1}]},
        operators:[{name:'模拟干员',skill:job.operbox_version?1:0,requirements:{elite:2,level:90,skill_level:10,module:1}}],
        choices:[{name:'<img src="unexpected">',operators:[{name:'模拟另一位',skill:2,role:job.operbox_version?'Caster':undefined},
          {name:'y'.repeat(62),skill:1,requirements:job.ignore_requirements?{elite:1,module:1}:
            job.operbox_version?{elite:2}:undefined}]}]}))};
  }
  if (query==='logs/support' && request.method==='GET') {
    const groups={core:0,queue:0,connection:0,runner:0,scheduler:0,ledger:0,notification:0,update:0,remote:0,other:0};
    return {preview_id:'c'.repeat(32),preview:{schema:1,web_version:webVersion,cards:5,events:3,
      levels:{debug:0,info:1,warning:1,error:1,other:0},categories:{...groups,core:1,queue:1,ledger:1},
      errors:{...groups,ledger:1},advice:['check_queue','check_ledger']}};
  }
  if (query==='backup/scope' && request.method==='GET') return {profiles:2,files:6,execution_ledger:true,scheduler:false,run_history:true,notifications:true,tools_state:true};
  if (query.startsWith('scheduler/forecast')) {
    assert.equal(request.method,'GET');
    assert.ok(!request.postData && !Object.keys(request.headers).some(key=>/^x-maa-/i.test(key)));
    const {revision}=schedule, offset='+08:00';
    assert.equal(url.searchParams.get('revision'),String(revision));
    if (query==='scheduler/forecast') {
      forecastReads++;
      const row = (day,time,slot_index,status='candidate',winner=null) => ({scheduled_at:`2026-12-${day} ${time}`,slot_index,status,winner,offset});
      return {revision,offset,enabled:true,blocked:false,start:'2026-12-24 07:30',until:'2026-12-31 07:30',
        slots:[0,2,3,4,5].map(slot_index=>({slot_index,profile_name:'offline',mode:slot_index===2?'snapshot':'follow',
          once:slot_index===0,force_start:slot_index===3,launch:true})),
        rows:[row(24,'14:00',5,'occupied'), row(25,'03:59',2),row(25,'03:59',3,'conflict',2),row(25,'07:00',0),
          ...[26,27,28,29,30,31].map(day=>row(day,'03:59',2))],notices:[{slot_index:4,status:'no_days'}]};
    }
    assert.equal(query,'scheduler/forecast/2');
    const at='2026-12-25 03:59+08:00';
    assert.equal(url.searchParams.get('at'),at);
    forecastDetails++;
    return {revision,slot_index:2,mode:'snapshot',profile_name:'offline',at,blocked:false,status:'eligible',summary:timerView,
      after_wait:{at:'2026-12-25 04:00:00+08:00',seconds:60,status:'risk',summary:{...timerView,game_day:'2026-12-25',
        risks:['模拟复刻连战 <img src="unexpected">','x'.repeat(120)]}}};
  }
  if (query === 'scheduler/slots/1/snapshot') {
    const slot = schedule.slots[1];
    if (request.method === 'GET') {
      assert.equal(url.searchParams.get('revision'), String(schedule.revision));
      return {revision:schedule.revision,slot_index:1,profile_name:'offline',snapshot_id:slot.snapshot_id,
        source_etag:profileTag(),source_state:'available',can_sync:true,blockers:[],
        changes:['作战次数 1 → 2 <img src="unexpected">','模拟差异'+'x'.repeat(90)],
        created_at:'2026-12-24T01:02:03+00:00',current:timerView,source:timerView};
    }
    assert.equal(request.method,'POST');
    assert.deepEqual(JSON.parse(request.postData),{revision:schedule.revision,action:'sync',
      source_etag:profileTag(),snapshot_id:slot.snapshot_id});
    schedule.revision++;
    slot.snapshot_id=(++snapshotWrites).toString(16).padStart(32,'0');
    return schedule;
  }
  if (query === 'profiles/offline/stage-tips') {
    const headers = Object.fromEntries(Object.entries(request.headers).map(([key,v])=>[key.toLowerCase(),v]));
    assert.equal(request.method,'GET');assert.equal(headers['if-match'],profileTag());
    assert.ok(!headers['x-maa-start-token'] && !headers['x-maa-confirmation']);
    return {client_type:'Official',as_of:'2026-12-24T00:16:10Z',scanned_at:'2026-12-23T01:01:01+00:00',
      lines:['EX-1: <img>（库存 0）','CE-6: 龙门币（库存 1,234,567）','LS-6: 经验（已知 2/4 种，折算 2,000）',
        'PR-D-1/2: 近&特芯片','库存 · 芯片 8/未知 · 芯片组 1/7 · 双芯片 0/0']};
  }
  if (request.method !== 'GET') {
    if (query === 'fight/stage-preview') {
      const body = JSON.parse(request.postData);
      assert.equal(request.method, 'POST');
      assert.equal(body.client_type,'Official');
      assert.ok(body.weekly_schedule && body.weekly_plan[0][0]==='1-7' && body.use_activity_expire===true);
      for (const field of ['adb','drops','stone','medicine','penguin_id','name','profile']) assert.ok(!(field in body));
      return {client_type:'Official',local_time:'04:00',
        activity_expiry:{name:'模拟活动<img>',checked_at:'2026-11-16 04:00:00',expires_at:'2026-11-17 03:59:59',
          remaining_days:0,medicine_days:7},rows:Array.from({length:7}, (_,weekday)=>({
        day:'2026-11-'+(16+weekday),weekday,stage:weekday ? null : '1-7',medicine_expire_days:weekday ? 0 : 7,
        detail:weekday ? '周计划未安排' : '第 2 项 <img src="unexpected">'
      }))};
    }
    if (query === 'update/web/check') {
      const headers = Object.fromEntries(Object.entries(request.headers).map(([key,v])=>[key.toLowerCase(),v]));
      assert.equal(url.search,'');assert.equal(request.method,'POST');
      assert.ok(!headers['x-maa-start-token'] && !headers['x-maa-confirmation'] && !headers['if-match']);
      assert.deepEqual(JSON.parse(request.postData),{confirm:'github-releases'});
      return {current:webVersion,build:'dirty',checked_at:'2026-12-24T00:00:00+00:00',stable:null,
        preview:{tag:'v0.4.0-beta.1',comparison:'unknown',published_at:'2026-12-21T15:00:00Z',truncated:true,
          notes:'模拟说明 <img src="unexpected">\n[外部链接](https://private.invalid)\n'+'W'.repeat(2500)}};
    }
    if (query.startsWith('profiles/offline/task-copy/')) {
      const headers = Object.fromEntries(Object.entries(request.headers).map(([key,v])=>[key.toLowerCase(),v]));
      assert.equal(request.method,'POST');
      assert.equal(headers['if-match'],profileTag());
      assert.ok(!headers['x-maa-start-token'] && !headers['x-maa-confirmation']);
      const body = JSON.parse(request.postData), target = [...imported.keys()].at(-1);
      if (query.endsWith('/preview')) {
        assert.deepEqual(body,{task_id:'fight',target});
        taskCopyPreviews++;
        return {type:'Fight',name:'刷材料 <img src="unexpected">',target_etag:copyTag,
          rows:[{name:'唤醒',type:'StartUp'},{name:'日常'+ 'x'.repeat(110),type:'Award'}],
          warnings:['保持停用，核对时不要泄露账号 <img src="unexpected">']};
      }
      assert.ok(query.endsWith('/apply'));
      assert.deepEqual(body,{task_id:'fight',target,position:1,target_etag:copyTag});
      taskCopyWrites++;
      return {target,position:1,enabled:false,target_etag:'"'+'d'.repeat(64)+'"'};
    }
    if (query === 'profiles/offline/template' || query.startsWith('profile-import/')) {
      assert.equal(request.method,'POST');
      const headers = Object.fromEntries(Object.entries(request.headers).map(([key,v])=>[key.toLowerCase(),v]));
      assert.ok(!headers['x-maa-start-token'] && !headers['x-maa-confirmation']);
      if (query === 'profiles/offline/template') {
        assert.equal(headers['if-match'],profileTag());
        assert.ok(!request.postData);
        exportsRead++;
        return templateReview;
      }
      const {plan_id,...payload} = JSON.parse(request.postData);
      assert.deepEqual(JSON.parse(payload.document),templateDocument);
      assert.match(payload.name,/^import-[0-9]+$/);
      assert.ok(!imported.has(payload.name));
      if (query === 'profile-import/preview') {
        assert.ok(!plan_id && !headers['if-none-match']);
        importPreviews++;
        lastImport = payload;
        return {...templateReview,plan_id:'a'.repeat(64),name:payload.name,display_name:payload.display_name};
      }
      assert.equal(query,'profile-import/create');
      assert.deepEqual(payload,lastImport);
      assert.equal(plan_id,'a'.repeat(64));
      assert.equal(headers['if-none-match'],'*');
      assert.equal(payload.display_name,'假日收菜');
      imported.set(payload.name,payload.display_name);
      return {name:payload.name,display_name:payload.display_name};
    }
    if (query === 'queue/manual/preview' || query === 'queue/manual/run') {
      assert.equal(request.method, 'POST');
      const headers = Object.fromEntries(Object.entries(request.headers).map(([key,v])=>[key.toLowerCase(),v]));
      assert.equal(headers['if-match'],profileTag());
      const {plan_id,...body} = JSON.parse(request.postData);
      assert.equal(body.profile.name, 'offline');
      assert.equal(body.scope, 'from');
      assert.equal(body.anchor, 'fight');
      assert.equal(body.post_action, 'none');
      assert.deepEqual(body.duration_limit,{minutes:90,execute_post_actions:false});
      assert.deepEqual(body.overrides,[{id:'fight',enabled:true,natural:true,times:7,series:3,target_stock:{30011:50}},
        {id:'mall',enabled:true,skip_shopping:true,skip_credit_fight:true},{id:'award',enabled:true,skip_free_gacha:true},
        {id:'roguelike',enabled:true,starts_count:3,skip_investment:true}]);
      assert.equal(body.profile.tasks[3].enabled,false);
      assert.notEqual(body.profile.tasks[3].params.times,7);
      if (query.endsWith('/run')) {
        assert.equal(headers['x-maa-start-token'],'c'.repeat(32));
        assert.equal(plan_id,'d'.repeat(64));
        assert.deepEqual(body,manualProof);
        manualStarts++;
        return {state:'Connecting',current_profile:'offline',run_id:'f'.repeat(32),start_token:null};
      }
      assert.ok(!plan_id && !headers['x-maa-start-token'] && !headers['x-maa-confirmation']);
      manualProof=body;
      manualPreviews++;
      return {plan_id:'d'.repeat(64),can_run:true,changes:['自然理智 <img src="unexpected">','仅本次无动作'],
        preview:{...timerView,budget:{...timerView.budget,medicine:0,unlimited:false},rows:[
          {type:'Fight',id:'fight',name:'理智作战',status:'ready',detail:'指定 7 次 · 3 倍代理 · '+ 'x'.repeat(90)}]}};
    }
    if (query === 'runner/review' && request.method === 'POST') {
      assert.ok(activeReview?.can_acknowledge);
      assert.deepEqual(JSON.parse(request.postData), {id:activeReview.id});
      acknowledged++;
      activeReview = null;
      return {state:'Idle',review:null,start_token:'c'.repeat(32),appended_tasks:0,total_tasks:0};
    }
    if (query === 'profiles/offline/material-stock') {
      const headers = Object.fromEntries(Object.entries(request.headers).map(([key,v])=>[key.toLowerCase(),v]));
      assert.equal(request.method,'POST');assert.equal(headers['if-match'],profileTag());
      assert.ok(!headers['x-maa-start-token'] && !headers['x-maa-confirmation']);
      assert.deepEqual(JSON.parse(request.postData),{identity:'simulation',items:['30011','30012','30013']});
      assert.equal(url.search,'?stages=1');
      const verified={code:'1-7',until:null,source:'verified',runs:3,sessions:3,battles:6,unit:6,amount:4,elapsed_ms:360000};
      return {identity:'simulation',as_of:'2026-12-24T00:16:10Z',scanned_at:'2026-12-23T01:01:01+00:00',
        advice:{history:true,day:'2026-12-24',rows:[{item_id:'30011',stages:[
          {...verified,code:'AA-1',unit:18,until:'2026-12-24T00:18:10Z'}, {...verified,code:'R8-11',unit:15,amount:6},verified]},
          {item_id:'30012',stages:[{...verified,code:'ZZ-8'}]},
          {item_id:'30013',stages:[{code:'YY-2',source:'calendar',until:'2026-12-25T02:00:00Z'}]}]},
        rows:[{item_id:'30011',count:31},{item_id:'30012',count:null},{item_id:'30013',count:0}]};
    }
    if (query === 'profiles/offline/inventory-preview') {
      const headers = Object.fromEntries(Object.entries(request.headers).map(([key,v])=>[key.toLowerCase(),v]));
      assert.equal(request.method, 'POST');
      assert.equal(headers['if-match'],profileTag());
      assert.ok(!headers['x-maa-start-token'] && !headers['x-maa-confirmation']);
      assert.deepEqual(JSON.parse(request.postData),{task_id:'stock'});
      return {trusted:true,scanned_at:'2026-12-23T01:01:01+00:00',paused:false,update_depot:true,
        activity_expiry:{name:'另一场活动',checked_at:'2026-12-23 09:01:01',expires_at:'2026-12-24 10:00:00',
          remaining_days:1,medicine_days:5},rows:[
        {index:0,item_id:'30012',stage:'1-7',quantity:30,current:null,raw:null,deficit:null,status:'unknown',priority:null,medicine:0,stone:0,medicine_expire_days:5},
        {index:1,item_id:'30011',stage:'1-7',quantity:40,current:31,raw:31,deficit:9,status:'run',priority:1,medicine:2,stone:0,medicine_expire_days:5}]};
    }
    if (query === 'profiles/offline/infrast-preview') {
      const headers = Object.fromEntries(Object.entries(request.headers).map(([key,v])=>[key.toLowerCase(),v]));
      assert.equal(request.method, 'POST');
      assert.equal(headers['if-match'],profileTag());
      assert.ok(!headers['x-maa-start-token'] && !headers['x-maa-confirmation']);
      const body = JSON.parse(request.postData);
      assert.equal(body.task_id,'infrast');
      const edited = body.document && JSON.parse(body.document);
      if (edited && !Object.hasOwn(edited,'author')) {
        assert.deepEqual(Object.keys(edited),['plans']);
        assert.deepEqual(Object.keys(body).sort(),['document','task_id']);
        const [first,second] = edited.plans;
        if (second) {
          assert.equal(first.name,'副本 <img src="unexpected">');
          assert.equal(first.rooms.dormitory[0].operators.join(),'丁');
          assert.equal(first.rooms.manufacture[1].use_operator_groups,true);
          assert.deepEqual(first.groups[0].operators,['乙','<img src="unexpected">']);
          assert.equal(second.rooms.manufacture[0].product,'Pure Gold');
        } else {
          assert.deepEqual(first,{name:'新班',period:[['00:00','24:00']],rooms:{dormitory:[],manufacture:[{
            use_operator_groups:true,operators:['一组'],candidates:['甲，乙','丙'],product:'Pure Gold'}]},
            groups:[{name:'一组',operators:['甲','乙']}],drones:{enable:true,room:'manufacture',index:1,order:'post'}});
        }
        return {facilities:['Dorm','Mfg'],plans:edited.plans,mode:'rotate',selected:0,following:second?1:0,start:0,
          local:'2026-12-24T13:00+08:00',game_day:'2026-12-24',weekday:3,source:'upload',warnings:[],
          windows:second?[{start:0,end:300,choices:[0]},{start:300,end:480,choices:[]},{start:480,end:1320,choices:[1]},
            {start:1320,end:1380,choices:[0,1]},{start:1380,end:1440,choices:[0]}]:[{start:0,end:1440,choices:[0]}]};
      }
      if (body.document) assert.deepEqual(JSON.parse(body.document),{plans:[{rooms:{}}],author:'hidden'});
      else assert.deepEqual(body,{task_id:'infrast'});
      if (body.at) assert.equal(body.at,'21:15');
      return {facilities:['Dorm','Mfg'], plans:[
        {name:'<img src="unexpected">',period:[['22:00','05:00']],groups:[{name:'后备组',operators:['乙','<img src="unexpected">']}],
          rooms:{dormitory:[{operators:['甲']},{skip:true,operators:['甲']}],manufacture:[{operators:['甲']},
            {use_operator_groups:true,operators:['后备组']},{candidates:['丙','<img src="unexpected">']}] }},
        {name:'白班',period:[['08:00','23:00']],rooms:{manufacture:[{product:'Pure Gold'}]}}],
        mode:'rotate',selected:0,following:1,start:0,local:body.at?'2026-12-24T21:15+08:00':'2026-12-24T13:00+08:00',
        game_day:'2026-12-24',weekday:3,source:body.document?'upload':'inline',warnings:['模拟预览'],
        windows:[{start:0,end:300,choices:[0]},{start:300,end:480,choices:[]},{start:480,end:1320,choices:[1]},
          {start:1320,end:1380,choices:[0,1]},{start:1380,end:1440,choices:[0]}]};
    }
    if (query === 'queue/preview' && request.method === 'POST') {
      const {profile:draft} = JSON.parse(request.postData);
      assert.equal(draft.name, 'offline');
      assert.equal(draft.tasks[0].type, 'StartUp');
      // A missing opt-in must stay missing: just opening the form must not
      // materialize a full set of defaults in an older profile.
      assert.deepEqual(draft.tasks[0].params, {});
      assert.ok(!Object.keys(request.headers).some(k => k.toLowerCase() === 'x-maa-confirmation'));
      previewPosts++;
      return {client_type:'Official',game_day:'2026-12-24',post_action:'无',
        warnings:['信用作战与当前关卡互斥。'],risks:['高风险测试 <img src="unexpected">'],
        budget:{medicine:2,stone:1,recruit:3,expiring:true,expedited:false,shopping:true,unlimited:true,unknown:true},
        rows:tasks.map((task,i)=>({id:task.id,name:task.name + 'x'.repeat(80),type:task.type,
          status:['ready','skipped','conditional'][i%3],detail:'只读候选 · ' + task.type}))};
    }
    if (query === 'tools/recruit/calculate' && request.method === 'POST') {
      const {tags:selected,client_type} = JSON.parse(request.postData);
      assert.equal(client_type,'Official');
      if (selected.length) assert.deepEqual(selected,['治疗']);
      return {tags:[{value:'治疗',label:'治疗'}], pool_size:1, selected,
        combinations:selected.length ? [{tags:selected,level:4,opers:[{id:'tester',name:'模拟干员',level:4}]}] : []};
    }
    if (query === 'profiles/offline' && request.method === 'PUT') {
      const match = Object.entries(request.headers).find(([key])=>key.toLowerCase()==='if-match');
      assert.equal(match?.[1],profileTag());
      const body = JSON.parse(request.postData);
      assert.equal(body.name,'offline');
      fixture.display_name = body.display_name;
      mockApi.address = body.adb?.address;
      offlineRevision++;
      return body;
    }
    throw Error('Unexpected operation: ' + request.method + ' ' + query);
  }
  if (query === 'profiles/offline/fight-stock/30011') {
    const headers = Object.fromEntries(Object.entries(request.headers).map(([k,v])=>[k.toLowerCase(),v]));
    assert.equal(headers['if-match'],profileTag());
    assert.ok(!headers['x-maa-start-token'] && !headers['x-maa-confirmation']);
    return {item_id:'30011',count:31,scanned:'2026-12-23T01:01:01+00:00'};
  }
  if (query==='execution/state' || query==='execution/latest' || query==='execution/daily') {
    assert.equal(request.method,'GET');
    assert.ok(!request.postData && !Object.keys(request.headers).some(key=>/^x-maa-/i.test(key)));
    assert.equal(url.searchParams.get('identity'), 'simulation');
    assert.equal(url.searchParams.get('profile_name'), 'offline');
    assert.equal(Object.entries(request.headers).find(([key])=>key.toLowerCase()==='if-match')?.[1],profileTag());
    const stamp='2026-12-24T00:11:00+00:00', run_id='a'.repeat(32);
    if (query==='execution/daily') {
      const previous = url.searchParams.get('previous')==='true';
      return {identity:'simulation',as_of:stamp,day:previous?'2026-12-23':'2026-12-24',
        runs:{total:2,completed:1,review:1,duration_seconds:970,duration_samples:1,login_expired:1,login_recovered:1},
        infrast:{completed:1},recruit:{confirm:3,truncated:false},causes:{disconnected:1},
        fight:{sessions:1,rounds:1,battles:2,sanity:12,medicine:null,expiring_medicine:1,stone:0,unknown:['medicine'],
          uncertain_rounds:true,drops:[{name:'固源岩',quantity:3}]},schedule:{enabled:true,blocked:true,warnings:0,
          next:{at:'2026-12-24 22:05',slot:6,offset:'+08:00'},rows:previous?[]:[
            {at:'2026-12-24 06:00',slot:1,offset:'+08:00',dispatch:'expired'},
            {at:'2026-12-24 07:00',slot:2,offset:'+08:00',dispatch:'dispatched',outcome:'completed',recovered:true},
            {at:'2026-12-24 07:00',slot:3,offset:'+08:00',dispatch:'conflict'},
            {at:'2026-12-24 08:00',slot:4,offset:'+08:00',dispatch:'dispatched',outcome:'unconfirmed'}]}};
    }
    const base = {order:2,kind:'Infrast',attempt:1,status:'completed',reason:'',started_at:'2026-12-24T00:01:20Z',ended_at:stamp,
      infrast:{plan_index:5,planned:{Reception:['roster'],Dorm:['auto','skip']},
        rooms:[{facility:'Reception',index:0,visits:2,elapsed_ms:34111,operators:1,confirms:2,issues:['staff'],swipes:4,
          actions:{exchange:1,send:2,send_confirm:1,quick_send:1,recheck:1}}],
        process:[{facility:'Reception',errors:5,recovered:5}],truncated:false}};
    const fight = {order:3,kind:'Fight',attempt:1,status:'completed',reason:'',started_at:stamp,ended_at:'2026-12-24T00:15:25Z',
      fight:{first:15,last:3,from:10,to:2,short:3,exhausted:true}};
    const wake = {order:1,kind:'StartUp',attempt:1,status:'completed',reason:'',started_at:'2026-12-24T00:00:00Z',ended_at:'2026-12-24T00:01:10Z'};
    const interrupted = {order:5,kind:'Mall',attempt:1,status:'unconfirmed',reason:'login_expired',started_at:fight.ended_at,ended_at:'2026-12-24T00:15:31Z'};
    const login = {...wake,attempt:2,started_at:interrupted.ended_at,ended_at:'2026-12-24T00:15:50Z'};
    const prefix = [wake,{order:2,kind:'Recruit',attempt:1,status:'completed',started_at:wake.ended_at,ended_at:base.started_at},
      {...base,order:3},{...fight,order:4}];
    const recovered = [...prefix,{...interrupted,status:'recovered'},login,
      {...interrupted,attempt:2,reason:'',status:'completed',started_at:login.ended_at,ended_at:'2026-12-24T00:16:10Z'}];
    if (query==='execution/latest') {
      const live = ++monitorReads%2===1;
      return {identity:'simulation',task_positions:[1,2,3,4,5],as_of:live?'2026-12-24T00:16:00Z':'2026-12-24T00:16:10Z',
        run:{id:run_id,day:'2026-12-24',status:live?'running':'completed',started_at:'2026-12-24T00:00:00Z',simulated:false,
          ended_at:live?null:'2026-12-24T00:16:10Z',source:'scheduled',schedule:{slot:6,time:'22:05',once:false,mode:'follow',force:false},
          steps:live?[...prefix,interrupted,login,{...recovered.at(-1),status:'running',ended_at:null}]:recovered},
        receipts:{run_id,omitted:0,recruit:{detected:1,preserved:1,result:1,special:0,confirm:0,truncated:false,refreshed:0,error:0},
          fights:[{stage:'1-7',stars:3,rounds:1,battles:2,sanity:12,sanity_known:true,medicine:0,expiring_medicine:0,stone:0,
            drops:[{name:'固源岩',quantity:3},{name:'基础作战记录',quantity:2},{name:'龙门币',quantity:144}]}]}};
    }
    const earlier = t => t.replace('2026-12-24','2026-12-23');
    const priorSteps = [...prefix,interrupted,{...login,status:'failed',reason:'task_error'}].map(s => ({
      ...s,started_at:earlier(s.started_at),ended_at:earlier(s.ended_at),
      ...(s.infrast ? {infrast:{...s.infrast,rooms:[{...s.infrast.rooms[0],elapsed_ms:15111,confirms:0}]}} : {})
    }));
    return {identity:'simulation', history_available:true, ledger_available:true, game_day:'2026-12-24',game_utc_offset:8,
      monthly_exchanges:{green:{month:'2026-12',items:['green_ticket_floor2_recruitment_permit']},
        yellow:{month:'2026-11',items:['yellow_ticket_headhunting_permit']},
        red:{month:'2026-12',items:['<img src="unexpected">']}},
      inventory:{trusted:true,updated_at:stamp,items:{30011:4,30012:1},unscanned_items:['30012']},
      operbox:{synced_at:stamp, own:[{name:'模拟干员',id:'tester',own:true,elite:1}],not_own:[]},
      runs:[{id:run_id,day:'2026-12-24',started_at:'2026-12-24T00:00:00Z',ended_at:stamp,simulated:false,source:'scheduled',
        schedule:{slot:2,time:'08:00',once:false,mode:'snapshot',force:false},status:'review',reason:'disconnected',
        steps:[{order:1,kind:'Fight',attempt:1,status:'unconfirmed',reason:'missing_receipt',started_at:stamp,ended_at:null},base],
         post_action:'none',omitted:0,secret:'never export'},
        {id:'e'.repeat(32),day:'2026-12-24',started_at:wake.started_at,ended_at:recovered.at(-1).ended_at,simulated:false,source:'scheduled',
         schedule:{slot:6,time:'22:05',once:false,mode:'follow',force:false},status:'completed',reason:'',steps:recovered,post_action:'none',omitted:0},
        {id:'d'.repeat(32),day:'2026-12-23',started_at:earlier(wake.started_at),ended_at:earlier(login.ended_at),simulated:false,source:'scheduled',
          schedule:{slot:5,time:'18:05',once:false,mode:'follow',force:false},status:'failed',reason:'task_error',post_action:'none',omitted:0,
          steps:priorSteps},
        {id:'f'.repeat(32),day:'2026-12-23',started_at:earlier(wake.started_at),ended_at:earlier(login.ended_at),simulated:false,
          source:'copilot',schedule:null,status:'partial',reason:'task_error',post_action:'none',omitted:0,
          steps:[{order:1,kind:'Copilot',attempt:1,status:'unconfirmed',reason:'missing_receipt',
            started_at:earlier(wake.started_at),ended_at:earlier(login.ended_at),copilot:{total:64,cleared:[1,3,64]}}]}],
      reports:[{id:'s',run_id,day:'2026-12-24',stage:'1-7',battles:2,rounds:2,drop_rounds:2,sanity:6,sanity_known:false,
        chain_started_at:'2026-12-23T20:12:00Z',chain_ended_at:'2026-12-23T20:17:00Z',status:'completed',
        started_at:'2026-12-23T20:15:00Z',medicine:1,expiring_medicine:0,stone:0,drops:{30011:{quantity:2,name:'源岩'}}}],routine_receipts:[
      {kind:'Mall',day:'2026-12-23',steps:['visit_friends','mall'],seen:['visit_friends'],
        confirmed_days:{visit_friends:'2026-12-23'},visit_failed:true,status:'completed'},
      {kind:'Mall',run_id,day:'2026-12-24',steps:['visit_friends','credit_fight','mall','shopping','only_buy_discount'],visit_failed:true,
        seen:['credit_fight','mall'],confirmed_days:{credit_fight:'2026-12-25'},credit_full:true,status:'failed'},
      {kind:'Award',day:'2026-12-24',steps:['mail','mining','<img src="unexpected">'],seen:['mail','signinevent'],status:'completed'}
    ],progression_runs:[{run_id,verified:true,total:5,reached:2,training:1}],
    progress:{sample:{name:'模拟干员',role:'Caster',result:'Success',result_detail:'Completed',
        actions:[{run_id,name:'模拟干员',role:'Caster',result:'Success',result_detail:'Completed',training_mastery:[0,2,0]},
        {run_id:'b'.repeat(32),name:'other-run',role:'Caster',result:'Failed'}]}},
    recruit_receipts:[{run_id,status:'completed',ended_at:'2026-12-24T12:00:00+08:00',events:[
      {kind:'detected',tags:['治疗']},{kind:'result',level:4,combinations:[{level:4,tags:['治疗']}]},
      {kind:'selected',tags:['治疗']},{kind:'confirm'},{kind:'detected',tags:['治疗']},
      {kind:'refreshed',requested:true,count:1,refresh_limit:3},{kind:'detected',tags:['治疗']},
      {kind:'error',reason:'refresh_limit',refresh_limit:3}]}]};
  }
  const data = {
    access:{enabled:false}, profiles:{profiles:['offline',...imported.keys()],
      display_names:{offline:fixture.display_name,...Object.fromEntries(imported)}}, 'profiles/offline':fixture,
    status:{state:'Idle',appended_tasks:0,total_tasks:0,review:activeReview,start_token:activeReview?null:'c'.repeat(32)}, 'adb/devices':{available:false},
    'logs/cards':{cards:[]}, 'scheduler/history':[
      {slot_index:1,status:'conflict',profile_name:'offline',scheduled_at:'2026-12-23 07:00',message:'同一时刻已有计划'},
      {slot_index:2,status:'expired',profile_name:'offline',scheduled_at:'2026-12-22 07:00',message:'未补跑'}
    ], scheduler:schedule,
    'post-action':{type:'none'}, 'runner/config':{task_timeout_minutes:0},
    'tools/state':{identity:'simulation',
      mini_preferences:(!mockApi.address || mockApi.address===fixture.adb.address) ? {stronghold:mockApi.stronghold} : {},
      operbox:{own:[{id:'tester',own:true,potential:4,name:'模拟干员'}],not_own:[{id:'other',own:false,name:'模拟另一位'}],synced_at:'2026-12-23'},
      recruit:{tags:['治疗'],synced_at:'2026-12-23',result:[{tags:['治疗'],level:3,opers:[
        {id:'tester',level:4,name:'模拟干员'},{id:'other',level:3,name:'模拟另一位'}]}]},
      depot_gains:{30011:6},depot:{items:[{itemId:'30011',itemName:'源岩',count:23}],
      synced_at:'2026-01-02',previous:{items:[{itemId:'30011',itemName:'源岩',count:19}],synced_at:'2026-01-01'}}},
    version:{web_version:webVersion,core_version:'v6.23.3',resource_version:'offline',update:{rollback:{rollback_available:false},
      resource:{ok:false,source:'Github',stage:'check',reason:'http',http_status:403,attempts:1,message:'请求被拒绝，请核对更新源。'},
      checked_at:'2026-12-24T12:00:00Z',core:{source:'MaaApi',current:'v6.23.3',latest:'v6.23.5',has_update:true}}},
    options:{resource:{default_client:'Official'},mall:{operators:['讯使','嘉维尔','坚雷']},
      stages:[{value:'CurrentStage',label:'当前/上次'},{value:'1-7',label:'1-7'}],
      closed_stages:[{value:'CE-6',label:'龙门币-6/5'}],
      expired_stages:['XX-8'],
      drops:[{value:'',label:'不选择'},{value:'30011',label:'源岩'},{value:'30012',label:'固源岩'}],
      recruit:{tags:[{value:'治疗',label:'治疗'},{value:'支援机械',label:'支援机械'}]}},
    'update/web/state':{current:webVersion,instance:'standalone',managed:false,allow_preview:true,can_configure:false,can_check:true,
      preflight:{checks:[{label:'独立托管',ok:false,message:'未托管。'},{label:'访问令牌',ok:false,message:'请启用内置鉴权。'},
        {label:'维护窗口',ok:false,message:'临近定时派发。'}],budget_minutes:10,next_dispatch:'2026-12-25 07:00',allowed:false},
      config:{startup:false,scheduled:false,channel:'stable',auto_install:false},revision:'a'.repeat(32),reason:'未托管',
      snapshot:null,checking:false,phase:'idle',message:'',can_install:false,checked_reason:''},
    capabilities:{}, 'update/config':{}, adapter:{}, inference:{},
    remote:{config:{enabled:false,profile_name:'',user:'',poll_url:'',report_url:'',interval_ms:1000,device:'demo'},
      state:{active_task:'',queued:2,last_error:'',pending_reports:3,retrying_reports:1,
        recent:[{command:'理智作战',status:'SUCCESS',report:'retry'},{command:'其他指令',status:'FAILED',report:'sent'}]}},
    notifications:{report_revision:'demo-revision'}
  };
  if (!(query in data)) throw Error('Unmocked API: ' + query);
  return data[query];
}
async function respond({requestId,request}) {
  try {
    const url = new URL(request.url);
    assert.equal(url.origin, origin, 'Only the fixture origin may be requested');
    requests.add(url.pathname);
    let body, type;
    if (url.pathname==='/api/logs/support' && request.method==='POST') {
      assert.deepEqual(JSON.parse(request.postData),{preview_id:'c'.repeat(32)});
      assert.ok(!Object.keys(request.headers).some(key=>/^x-maa-/i.test(key)));
      type='application/zip';body=Buffer.from('fixture only');
    } else if (url.pathname.startsWith('/api/')) {
      type = 'application/json';
      body = Buffer.from(JSON.stringify(mockApi(url,request)));
    } else {
      const file = path.resolve(root, url.pathname === '/' ? 'index.html' : '.' + url.pathname);
      assert.ok(file.startsWith(root + path.sep));
      type = {'.html':'text/html','.css':'text/css','.js':'text/javascript','.ico':'image/x-icon','.png':'image/png'}[path.extname(file)];
      assert.ok(type, 'Unknown asset ' + file);
      body = fs.readFileSync(file);
    }
    await send('Fetch.fulfillRequest', {requestId, responseCode:200, responseHeaders:[
      {name:'Content-Type',value:type + (type.startsWith('image/') ? '' : '; charset=utf-8')},
      ...(url.pathname==='/api/profiles/offline' ? [{name:'ETag',value:profileTag()}] : []),
      {name:'Cache-Control',value:'no-store'}
    ], body:body.toString('base64')});
  } catch(e) {
    errors.push(e.message);
    await send('Fetch.failRequest',{requestId,errorReason:'BlockedByClient'}).catch(()=>{});
  }
}
browser.stdio[4].setEncoding('utf8').on('data', chunk => {
  const parts = (remaining + chunk).split('\0');
  remaining = parts.pop();
  for (const part of parts) {
    const msg = JSON.parse(part), p = msg.params;
    if (msg.id) { pending.get(msg.id)?.(msg); pending.delete(msg.id); }
    if (msg.method === 'Fetch.requestPaused') void respond(p);
    if (msg.method === 'Runtime.exceptionThrown') errors.push(p.exceptionDetails.exception?.description || p.exceptionDetails.text);
    if (msg.method === 'Runtime.consoleAPICalled' && ['warning','error','assert'].includes(p.type)) errors.push(p.args.map(a=>a.value || a.description).join(' '));
    if (msg.method === 'Log.entryAdded' && p.entry.level === 'error') errors.push(p.entry.text);
  }
});
async function evaluate(expression, timeoutMs) {
  const result = await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true},sessionId,timeoutMs);
  if (result.exceptionDetails) throw Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text);
  return result.result.value;
}
async function exercise() {
  let hits=0;
  const click = selector => {
    const button = document.querySelector(selector);
    if (!button || button.disabled) throw Error('Missing control ' + selector);
    button.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'});
    const r = button.getBoundingClientRect();
    const atCenter = document.elementFromPoint(r.left + r.width/2, r.top + r.height/2);
    if (!atCenter || !button.contains(atCenter)) issues.push(`Obscured: ${selector} by ${atCenter?.className}`);
    if (innerWidth<=640 && button.tagName==='BUTTON' && Math.min(r.width,r.height)<43.9)
      issues.push(`Small target: ${selector} (${r.width}x${r.height})`);
    hits++;
    button.click();
  };
  const frame = () => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  let checks = 0;
  const issues = [];
  const until = async test => {
    for (let i=0;i<90;i++) {
      if (test()) return;
      await frame();
    }
    throw Error('Expected offline result was not rendered');
  };
  const inspect = async name => {
    await frame();
    checks++;
    for (const e of document.querySelectorAll('html,body,.windowShell,.content,.view.active,.view.active .toolsPanel,.view.active .settingsContent,.view.active #taskEditor,.view.active #copilotViewRoot,.view.active .clRows,#copilotReviewDialog,.cpReviewBody,#infrastDialog,#shiftBody,#shiftDraft,.draftPage,#sanityDialog,#sanityBody,#sanitySlots,#materialDialog,#materialBody,#materialOutput,.webReleaseReview,.webReleaseReview pre')) {
      if (e.clientWidth && e.scrollWidth > e.clientWidth + 2) {
        const beyond = [...e.querySelectorAll('*')].filter(x=>x.getBoundingClientRect().right>e.getBoundingClientRect().right+2);
        issues.push(`${name}: ${e.id || e.className || e.tagName} ${e.scrollWidth}/${e.clientWidth} ${beyond.slice(0,3).map(x=>x.id || x.className || x.tagName)}`);
      }
    }
    for (const e of document.querySelectorAll('.view.active button,.view.active input,.view.active select,.view.active textarea')) {
      const r = e.getBoundingClientRect();
      if (!r.width || !r.height || (r.left >= -2 && r.right <= innerWidth + 2)) continue;
      let parent = e.parentElement;
      while (parent && !['auto','scroll'].includes(getComputedStyle(parent).overflowX)) parent = parent.parentElement;
      if (!parent) issues.push(`${name}: clipped ${e.id || e.className || e.tagName} ${Math.round(r.left)}..${Math.round(r.right)}`);
    }
  };
  click('[data-view="basement"]');
  click('[data-task-select="0"]');
  click('[data-setting-mode="general"]');
  if (!document.querySelector('#auto_update_game') || document.querySelector('#auto_update_game').checked) throw Error('Game update must be opt-in');
  await inspect('startup');
  {
    const savedAction=state.postAction;
    state.postAction={type:'none',command:'docker stop redroid',command_timeout_seconds:90};
    const selector=document.querySelector('#postActionInput');
    selector.value='run_command';
    selector.dispatchEvent(new Event('change',{bubbles:true}));
    const toggle=document.querySelector('#postActionCommandEnabled');
    if(!toggle || toggle.checked || currentPostActionPayload().type!=='none' ||
       document.querySelector('#postActionTimeoutInput').value!=='90') throw Error('Opening command editor changed post action');
    await inspect('paused post command');
    state.postAction={...state.postAction, type:'run_command',command_stop_policy:'manual'};
    renderPostActionControl();
    if(document.querySelector('#postActionStopPolicy')?.value!=='manual' ||
       document.querySelector('#postActionStopPolicy option[value="legacy"]')) throw Error('Manual stop command policy lost');
    await inspect('explicit command policy on stop');
    state.postAction=savedAction;
    postCommandEditing=false;
    renderPostActionControl();
  }
  await refreshRunnerStatus();
  const guard = document.querySelector('#runReviewPanel');
  const start = document.querySelector('#runButton');
  if (guard.hidden || !start.disabled) throw Error('Missing protection or enabled start during review');
  await inspect('review');
  const monitor = document.querySelector('#runMonitorDialog');
  click('#runMonitorButton');
  await until(()=>monitor.querySelector('.monitorEvidence'));
  if (!Array.from(monitor.querySelectorAll('.monitorStep h3 bdi')).some(el=>el.textContent==='Infrast'))
    throw Error('Missing matched profile task label');
  for(const label of ['定时 #6','已用 16 分 0 秒','派发班次 #6','保留标签 1','未见确认信号','9 分 40 秒','10 → 2 倍',
      '等待确认','第 5 步 · 信用收支 · 登录失效','重登：已完成（耗时 19 秒）','重试：执行中（已用 10 秒）',
      '计划换人 2 间，其中已进房 1 间、见确认信号 1 间','宿舍 01（自动补位）','干员列表滑动回执 4 次',
      '3 次单倍尝试未开战','1 批 · 2 场','理智 12','源石 0','固源岩 × 3','龙门币 × 144']) {
    if(!monitor.textContent.includes(label)) throw Error('Missing run evidence: '+label);
  }
  click('#runMonitorContent details summary');
  await inspect('monitor live');
  click('#runMonitorRefresh');
  await until(()=>monitor.querySelector('#runMonitorStatus').textContent.includes('最近一轮'));
  if(!monitor.querySelector('[data-login-state="recovered"]')?.textContent.includes('重试：已完成（耗时 20 秒）') ||
     monitor.querySelector('[data-login-state="pending"]')) throw Error('Monitor lost confirmed retry');
  if(!monitor.querySelector('details[open] .infrastReview') || !monitor.textContent.includes('16 分 10 秒')) throw Error('Monitor lost expanded room or terminal state');
  click('#runMonitorNext');
  await until(()=>!monitor.querySelector('#runMonitorNext').disabled);
  if(!monitor.textContent.includes('03:59') || !monitor.textContent.includes('执行保护')) throw Error('Unverified forecast: '+monitor.querySelector('#runMonitorForecast').textContent);
  await inspect('monitor terminal with protection');
  const pendingSteps=monitor.querySelectorAll('[data-monitor-jump]');
  if (pendingSteps.length!==1 || pendingSteps[0].dataset.monitorJump!=='2' ||
      !pendingSteps[0].textContent.includes('宿舍 1 未见换班确认'))
    throw Error('Expected only the unconfirmed dorm, not the recovered login');
  const limitSection = monitor.querySelector('#runLimit');
  if (!limitSection.hidden) throw Error('Unexpected limit offer outside a running fight');
  displayRunLimit(runMonitor,{id:runMonitor.id,source:'queue',status:'running',simulated:false,
    steps:[{kind:'Fight',status:'running'}]},{token:'b'.repeat(32),times:2147483647,medicine:999});
  click('#runLimit summary');
  if(monitor.querySelector('#runLimitTimes').placeholder!=='不限') throw Error('Raw sentinel shown as a fight limit');
  if(!limitSection.open || limitSection.hidden) throw Error('Missing live fight controls');
  await inspect('running fight limit reduction');
  displayRunLimit(runMonitor,null,null);
  for(const el of [monitor,monitor.querySelector('#runMonitorBody')]) if(el.scrollWidth>el.clientWidth+1 || el.getBoundingClientRect().bottom>innerHeight+1) issues.push('Monitor overflow '+el.id);
  const monitorBody = monitor.querySelector('#runMonitorBody');
  monitorBody.scrollTop = monitorBody.scrollHeight;
  await frame();
  if(getComputedStyle(monitorBody).overflowY!=='auto' || Math.abs(monitorBody.scrollHeight-monitorBody.clientHeight-monitorBody.scrollTop)>2) issues.push('Monitor end unreachable');
  {
    const stamp='2026-12-24T00:02:00Z';
    const step={order:1,attempt:1,kind:'Infrast',status:'failed',reason:'task_error',started_at:stamp,ended_at:stamp,
      infrast:{rooms:[],planned:{Dorm:['skip','skip','skip','roster']},plan_index:0,assistant:'failed',process:[],truncated:false}};
    const run={id:runMonitor.id,day:'2026-12-24',source:'queue',status:'failed',started_at:stamp,ended_at:stamp,
      simulated:false,steps:[{...step,kind:'Fight',status:'completed',reason:'',infrast:undefined},step]};
    showMonitorRun(runMonitor,projectRun(run),{run,as_of:stamp,task_positions:[1]});
    const jump=monitor.querySelector('[data-monitor-jump="1"]');
    if(!jump?.textContent.includes('宿舍 4 未见换班确认') || !jump.textContent.includes('更换助理失败'))
      throw Error('Incomplete shift evidence not surfaced');
    click('[data-monitor-jump="1"]');
    if(document.activeElement.dataset.monitorStep!=='1' || !document.activeElement.querySelector('details[open]'))
      throw Error('Issue link did not open matching room details');
    await inspect('jump to missing room and assistant receipts');
    step.infrast={plan_index:null,rooms:[],process:[],truncated:false,layout_failed_attempts:3};
    showMonitorRun(runMonitor,projectRun(run),{run,as_of:stamp,task_positions:[1]});
    if(!monitor.querySelector('[data-monitor-jump="1"]')?.textContent.includes('基建设施布局识别失败（尝试 3 次）') ||
       !monitor.querySelector('.infrastReview')?.textContent.includes('缩放是否正常')) throw Error('Layout failure lost before first room');
    await inspect('infrastructure layout failure before room entry');
    const data={...run,status:'partial',steps:[
      {order:1,attempt:1,kind:'Depot',status:'failed',reason:'storage_error',started_at:stamp,ended_at:stamp},
      {order:2,attempt:1,kind:'UserDataUpdate',status:'completed',reason:'',started_at:stamp,ended_at:stamp}]};
    showMonitorRun(runMonitor,projectRun(data),{run:data,as_of:stamp});
    const history=renderRunRow(projectRun(data));
    for(const label of ['仓库识别','识别结果或周期写入失败','一图流练度同步','部分完成']) {
      if (!monitorBody.textContent.includes(label) || !history.includes(label)) throw Error('Missing data outcome '+label);
    }
    if(monitor.querySelector('[data-monitor-jump="1"]')) throw Error('Successful host read marked as failed');
    await inspect('separate depot and host roster receipts');
  }
  click('#runMonitorClose');
  if(monitor.open || runMonitor || !start.disabled || document.activeElement.id!=='runMonitorButton') throw Error('Monitor changed protection or focus');
  const daily = document.querySelector('#dailyDialog'), dailyBody=document.querySelector('#dailyBody');
  click('#dailyButton');
  await until(()=>daily.querySelector('.dailySlot'));
  for (const label of ['恢复后完成','已错过单次定时','同分钟冲突','已派发 · 结果待核对','固源岩 × 3','药剂 未知','源石 0',
      '平均 16 分 10 秒','公招确认信号 3 次','有结算待核对','请先核对执行保护']) {
    if (!daily.textContent.includes(label)) throw Error('Missing daily evidence: '+label);
  }
  await inspect('daily summary');
  for(const el of [daily,dailyBody]) if(el.scrollWidth>el.clientWidth+1 || el.getBoundingClientRect().bottom>innerHeight+1) issues.push('Daily overflow '+el.id);
  const sanityDialogElement=document.querySelector('#sanityDialog');
  const sanityField=(key,row=sanityDialogElement)=>row.querySelector(`[data-sanity-field="${key}"]`);
  const enterSanity=(key,n,row)=>{const input=sanityField(key,row);input.value=n;input.dispatchEvent(new Event('input',{bubbles:true}));};
  const sanityRows=()=>sanityDialogElement.querySelectorAll('fieldset');
  const sanityOutputText=()=>sanityDialogElement.querySelector('#sanityOutput').textContent;
  const beforeSanity=JSON.stringify(state.profile),sanityVersion=profileEditVersion,readingScope=profileSession.tag;
  click('#dailyDialog [data-sanity-open]');
  if(!daily.open || !sanityDialogElement.open || sanityField('balance').value || sanityField('capacity').value ||
     document.activeElement!==sanityField('balance')) throw Error('Sanity used historical reading or lost focus');
  click('#sanityCompute');
  if(!sanityDialogElement.querySelector('#sanityStatus').textContent.includes('当前理智') || sanityOutputText()) throw Error('Missing balance counted as zero');
  enterSanity('balance','14');enterSanity('capacity','15');enterSanity('reserve','2');
  click('#sanityCompute');
  if(!sanityOutputText().includes('1 秒 至 6 分') || !sanityOutputText().includes('手填快照')) throw Error('Missing unknown tick bounds');
  await inspect('sanity recovery');
  for(const [i,minutes] of ['5','11'].entries()) {
    click('#sanityAdd');const row=sanityRows()[i];
    enterSanity('minutes',minutes,row);enterSanity('cost','6',row);enterSanity('goal','3',row);enterSanity('series','2',row);
  }
  if(sanityOutputText()) throw Error('Stale recovery result after adding slots');
  click('#sanityCompute');
  for(const text of ['共可安排 2 场','支出 12','自然恢复 1 至 2','结束余 3 至 4','预计段前 14 至 15','暂停恢复 0 秒 至 4 分 59 秒','额外消耗 1 点','不足一整轮','预算 0 场','还差 11 理智','预计攒够时间']) {
    if(!sanityOutputText().includes(text)) throw Error('Missing sanity result '+text+': '+sanityOutputText());
  }
  await inspect('sanity slots');
  const sanityBodyElement=document.querySelector('#sanityBody');
  sanityBodyElement.scrollTop=sanityBodyElement.scrollHeight;await frame();
  if(Math.abs(sanityBodyElement.scrollHeight-sanityBodyElement.clientHeight-sanityBodyElement.scrollTop)>2) issues.push('Sanity end unreachable');
  enterSanity('minutes','4',sanityRows()[1]);click('#sanityCompute');
  if(sanityOutputText() || !document.querySelector('#sanityStatus').textContent.includes('从小到大')) throw Error('Unordered sanity slots accepted');
  click('[data-sanity-remove]');
  if(sanityRows().length!==1 || sanityRows()[0].querySelector('legend').textContent!=='第 1 段' || sanityField('minutes',sanityRows()[0]).value!=='4') throw Error('Wrong slot removed');
  click('#sanityClose');
  if(sanityDialogElement.open || sanityDialogElement.textContent || !daily.open || !document.activeElement.matches('#dailyDialog [data-sanity-open]')) throw Error('Sanity did not clear or return to opener');
  if(profileEditVersion!==sanityVersion || JSON.stringify(state.profile)!==beforeSanity || profileSession.tag!==readingScope || !start.disabled) throw Error('Sanity changed execution state');
  dailyBody.scrollTop = dailyBody.scrollHeight;
  await frame();
  if(Math.abs(dailyBody.scrollHeight-dailyBody.clientHeight-dailyBody.scrollTop)>2) issues.push('Daily end unreachable');
  click('#dailyYesterday');
  await until(()=>daily.querySelector('#dailyStatus').textContent.includes('2026-12-23'));
  if (daily.querySelector('.dailySlot') || daily.textContent.includes('下一候选')) throw Error('Stale daily rows');
  click('#dailyToday');
  await until(()=>daily.querySelector('.dailySlot'));
  click('#dailyRefresh');
  await until(()=>daily.querySelector('.dailySlot'));
  click('#dailyClose');
  if (daily.open || dailyPanel || !start.disabled || document.activeElement.id!=='dailyButton') throw Error('Daily changed protection or focus');
  const quick = document.querySelector('#quickDialog');
  const shortcut = (el,key,opts={}) => el.dispatchEvent(new KeyboardEvent('keydown',{key,bubbles:true,cancelable:true,...opts}));
  const navStart = document.querySelector('#nav-basement');
  navStart.focus();
  shortcut(navStart,'End');
  if (document.activeElement.id!=='nav-settings' || state.currentView!=='basement') throw Error('Main tab navigation activated a page');
  shortcut(document.activeElement,'ArrowRight');
  if(document.activeElement!==navStart || document.querySelectorAll('.mainNav [tabindex="0"]').length!==1) throw Error('Main tab focus');
  shortcut(navStart,'/',{ctrlKey:true,isComposing:true});
  if(quick.open) throw Error('Shortcut interrupted composition');
  const warn = document.querySelector('#accessWarning'), logout=document.querySelector('#accessLogout');
  const beforeAuth=[warn.hidden,logout.hidden];
  warn.hidden=true;logout.hidden=false;
  await inspect('compact signed-in titlebar');
  const bar = document.querySelector('.titlebar');
  const badge = document.querySelector('#quickBadge');
  if (bar.scrollWidth > innerWidth+1 || badge.textContent !== '需复核' || badge.hidden || badge.getBoundingClientRect().right > innerWidth+1)
    throw Error(`Missing visible protection: ${innerWidth}/${bar.clientWidth}/${bar.scrollWidth}, review=${badge.textContent === '需复核'}, hidden=${badge.hidden}`);
  [warn.hidden,logout.hidden]=beforeAuth;
  shortcut(navStart,'/',{ctrlKey:true});
  if(!quick.open || !quick.querySelector('#quickStatus').textContent.includes('需复核') || !quick.contains(document.activeElement)) throw Error('Quick protection status');
  shortcut(document.activeElement,'End');
  if(!document.activeElement.matches('[data-quick-action="support"]')) throw Error('Quick keyboard end');
  shortcut(document.activeElement,'Home');
  const themeBefore = document.documentElement.dataset.theme;
  for (const theme of ['light','dark']) {
    document.documentElement.dataset.theme=theme;
    await inspect('quick '+theme);
    for (const el of [quick,document.querySelector('#quickBody')]) if(el.scrollWidth>el.clientWidth+1 || el.getBoundingClientRect().bottom>innerHeight+1) issues.push('Quick overflow '+el.id);
  }
  document.documentElement.dataset.theme=themeBefore;
  click('[data-quick-action="status"]');
  if (document.activeElement!==guard || !start.disabled || quick.open) throw Error('Status jump acknowledged the hold or lost focus');
  const originalReview=state.runReview;
  state.runReview={...originalReview,reason:'gpu_device_removed',can_acknowledge:false};
  renderRunReview();
  if (!guard.textContent.includes('GPU 推理设备失效') || !document.querySelector('#runReviewWait').textContent.includes('重启 Web 服务') ||
      !document.querySelector('#runReviewAcknowledge').disabled || !start.disabled) throw Error('GPU hold released');
  await inspect('GPU restart required');
  state.runReview={...originalReview,reason:'resource_mismatch',can_acknowledge:true};
  renderRunReview();
  if (!guard.textContent.includes('仓库模板加载失败') || !guard.textContent.includes('核对核心与资源版本') ||
      !start.disabled) throw Error('Resource review missing or start unlocked');
  await inspect('resource review');
  state.runReview={...originalReview,reason:'battle_offline',can_acknowledge:true};
  renderRunReview();
  if (!guard.textContent.includes('战斗后掉线') || !guard.textContent.includes('药石消耗') ||
      !start.disabled) throw Error('Missing post-battle review or start unlocked');
  await inspect('post-battle disconnect');
  state.runReview={...originalReview,reason:'game_offline',can_acknowledge:true};
  renderRunReview();
  if (!guard.textContent.includes('游戏掉线') || !guard.textContent.includes('检查游戏登录状态') ||
      !start.disabled) throw Error('Missing game disconnect review or start unlocked');
  await inspect('game disconnect review');
  state.runReview=originalReview;
  renderRunReview();
  click('#runReviewRefresh');
  await until(()=>!document.querySelector('#runReviewAcknowledge').disabled);
  const originalConfirm = window.confirm;
  let confirms = 0;
  try {
    window.confirm = () => ++confirms > 1;
    click('#runReviewAcknowledge');
    await frame();
    if (guard.hidden || !start.disabled) throw Error('Cancelled review unlocked the run');
    click('#runReviewAcknowledge');
    await until(()=>guard.hidden && !start.disabled);
    if (confirms !== 2) throw Error('Expected explicit acknowledgement each time');
  } finally { window.confirm = originalConfirm; }
  {
    const wait = document.querySelector('#battleStopButton'), realApi = api;
    const battle = {state:'Running', run_id:'d'.repeat(32), review:null, start_token:null,
      duration_remaining_seconds:61,
      appended_tasks:1, total_tasks:1, battle_stop:{battle_id:'e'.repeat(32), waiting:false}};
    const timer = document.querySelector('#manualQueueBadge');
    let requests = 0;
    if (!wait.hidden) throw Error('Idle battle control');
    try {
      api = async (path, options, onResponse)=>{
        if (path==='/api/status') return battle;
        if (path!=='/api/stop-after-battle') return realApi(path,options,onResponse);
        const body = JSON.parse(options.body);
        if (options.method!=='POST' || Object.keys(body).length!==2 || body.run_id!==battle.run_id ||
            body.battle_id!==battle.battle_stop.battle_id) throw Error('Unbound battle request');
        requests++;
        battle.battle_stop.waiting=true;
        return battle;
      };
      await refreshRunnerStatus();
      if (wait.hidden || wait.disabled || start.disabled || start.textContent!=='立即停止') throw Error('Missing stop choice');
      if (timer.textContent !== '本轮余约 2 分') throw Error('Missing queue countdown');
      await inspect('queue time remaining alongside battle stop');
      click('#battleStopButton');
      await until(()=>wait.textContent.includes('10 分钟'));
      if (!wait.disabled || start.disabled || requests!==1 || wait.offsetHeight===0) throw Error('Waiting blocked immediate stop');
      await inspect('stop after current roguelike battle');
      battle.battle_stop = null;
      battle.duration_remaining_seconds = 0;
      await refreshRunnerStatus();
      if (timer.textContent !== '本轮已到时') throw Error('Missing deadline');
      if (!wait.hidden || start.textContent!=='停止') throw Error('Battle control outlived the battle');
    } finally {
      api = realApi;
      await refreshRunnerStatus();
    }
    if (timer.textContent.includes('本轮')) throw Error('Countdown outlived the run');
  }
  const previous = JSON.stringify(state.profile);
  const previewButton = document.querySelector('#queuePreviewButton');
  previewButton.focus();
  click('#queuePreviewButton');
  const dialog = document.querySelector('#queuePreviewDialog');
  await until(()=>dialog.querySelector('ol li:last-child'));
  await inspect('preview');
  const panel = dialog.querySelector('#queuePreviewBody');
  if (!dialog.open || dialog.querySelector('img') || !dialog.textContent.includes('条件执行') ||
      !dialog.textContent.includes('高风险测试') || !dialog.textContent.includes('1 颗') ||
      dialog.querySelectorAll('ol li').length!==8 || previous!==JSON.stringify(state.profile)) throw Error('Preview failed');
  for (const el of [dialog,panel]) {
    if (el.scrollWidth>el.clientWidth+1 || el.getBoundingClientRect().bottom>innerHeight+1) issues.push('Preview overflow '+el.id);
  }
  panel.scrollTop=panel.scrollHeight;
  await frame();
  if (Math.abs(panel.scrollHeight-panel.clientHeight-panel.scrollTop)>2) issues.push('Preview end unreachable');
  click('#queuePreviewClose');
  if (dialog.open || document.activeElement!==previewButton) issues.push('Preview focus not restored');
  const taskAnchor=document.querySelector('#taskEditor > :first-child');
  click('#quickButton');click('[data-quick-action="preview"]');
  await until(()=>dialog.open && dialog.querySelector('ol li:last-child'));
  shortcut(dialog,'/',{ctrlKey:true});
  if(quick.open || !taskAnchor.isConnected || previous!==JSON.stringify(state.profile)) throw Error('Quick changed current editor');
  click('#queuePreviewClose');
  for (const [action,selector] of [['logs','#view-basement .eventColumn'],['editor','#taskEditor']]) {
    click('#quickButton');click(`[data-quick-action="${action}"]`);
    if(!document.activeElement.matches(selector) || !taskAnchor.isConnected) throw Error('Quick focus '+action);
  }
  click('#manualQueueButton');
  const manual = document.querySelector('#manualQueueDialog');
  const manualField = (selector,value) => {
    const input = manual.querySelector(selector);
    if (!input || input.disabled) throw Error('Missing manual field '+selector);
    input.value = value;
    input.dispatchEvent(new Event('change',{bubbles:true}));
  };
  click('#manualPin');
  manualField('#manualScope','from');
  manualField('#manualAnchor','fight');
  if(!manual.querySelector('#manualMinutes').disabled) throw Error('Duration active by default');
  click('#manualTimed');
  manualField('#manualMinutes','90');
  click('#manualTimedPost');
  await inspect('manual time limit and stop action');
  manualField('#manualPostAction','none');
  if(!manual.querySelector('#manualTimedPost').disabled || manual.querySelector('#manualTimedPost').checked) throw Error('Timed post not suppressed');
  const fight='[data-manual-row="3"] ';
  manualField(fight+'[data-manual-field="enabled"]','run');
  click(fight+'summary');
  click(fight+'.manualBudget summary');
  if (!manual.querySelector(fight+'[data-budget-apply]').disabled || !manual.querySelector(fight+'[data-budget-hint]').textContent.includes('周计划')) throw Error('Estimated a variable stage');
  click(fight+'.manualBudget summary');
  manualField(fight+'[data-manual-field="times"]','7');
  manualField(fight+'[data-manual-field="series"]','3');
  if (!manual.querySelector(fight+'[data-manual-series-advice]').textContent.includes('余 1 次')) throw Error('No series remainder');
  click(fight+'[data-manual-series="down"]');
  if (manual.querySelector(fight+'[data-manual-field="times"]').value!=='6') throw Error('Manual whole runs');
  manualField(fight+'[data-manual-field="times"]','7');
  click(fight+'[data-manual-series="auto"]');
  if (manual.querySelector(fight+'[data-manual-field="series"]').value!=='0') throw Error('Manual auto series');
  manualField(fight+'[data-manual-field="series"]','3');
  manualField(fight+'[data-manual-field="dropMode"]','stock');
  manualField(fight+'[data-manual-field="stockText"]','30011:50');
  manualField(fight+'[data-manual-field="dropMode"]','fixed');
  if (manual.querySelector(fight+'[data-manual-field="dropText"]').value==='30011:50') throw Error('Total became a drop quantity');
  manualField(fight+'[data-manual-field="dropMode"]','stock');
  await inspect('manual stock and series');
  if (manual.querySelector('#manualBody').scrollWidth>manual.querySelector('#manualBody').clientWidth+1) issues.push('Manual stock overflow');
  click(fight+'[data-manual-field="natural"]');
  if (!manual.querySelector(fight+'[data-manual-field="stone"]').disabled) throw Error('Natural sanity must disable stone');
  for (const i of [4,5]) {
    const prefix=`[data-manual-row="${i}"] `;
    manualField(prefix+'[data-manual-field="enabled"]','run');
    click(prefix+'summary');
    for (const key of i===4?['skip_shopping','skip_credit_fight']:['skip_free_gacha']) click(prefix+`[data-manual-field="${key}"]`);
  }
  if (!manual.querySelector('[data-manual-row="4"] summary').textContent.includes('自动购物')) throw Error('Manual mall summary');
  const runRogue = '[data-manual-row="6"] ';
  manualField(runRogue+'[data-manual-field="enabled"]','run');
  click(runRogue+'summary');
  manualField(runRogue+'[data-manual-field="starts_count"]','3');
  click(runRogue+'[data-manual-field="skip_investment"]');
  if (!manual.querySelector(runRogue+'[data-manual-field="investments_count"]').disabled) throw Error('Manual investment not suppressed');
  if (manual.querySelector('#manualBody').scrollWidth>manual.querySelector('#manualBody').clientWidth+1) issues.push('Manual skips overflow');
  await inspect('manual queue form');
  click('#manualClose');
  if (manual.open || !start.textContent.includes('核对') || JSON.stringify(state.profile)!==previous) throw Error('Manual draft was persisted or ignored');
  click('#runButton');
  const manualStartButton = manual.querySelector('#manualStart');
  await until(()=>!manualStartButton.disabled);
  await inspect('manual review');
  if (!manual.open || manual.querySelector('img') || !manual.textContent.includes('指定 7 次') ||
      !manual.textContent.includes('仅本次 90 分钟')) throw Error('Incomplete manual review');
  for (const el of [manual,manual.querySelector('#manualBody')]) {
    if (el.scrollWidth>el.clientWidth+1 || el.getBoundingClientRect().bottom>innerHeight+1) issues.push('Manual overflow '+el.id);
  }
  let accepts = 0;
  try {
    window.confirm=()=>++accepts>1;
    click('#manualStart');
    if (!manual.open || manualStartButton.disabled) throw Error('Cancelled manual queue lost its preview');
    click('#manualStart');
    await until(()=>!manual.open && !start.disabled);
    if (accepts!==2 || previous!==JSON.stringify(state.profile) || !start.textContent.includes('核对')) throw Error('Manual submission changed source or lost fixed mode');
    click('#manualQueueButton');
    if (manual.querySelector('#manualTimed').checked || manual.querySelector('#manualScope').value!=='all' || manual.querySelector(fight+'[data-manual-field="times"]').value!=='' ||
        manual.querySelector(fight+'[data-manual-field="dropMode"]').value!=='follow') throw Error('Consumed overrides survived');
    click('#manualPin');
    click('#manualClose');
    if (!start.textContent.includes('Link Start') || document.activeElement!==document.querySelector('#manualQueueButton')) throw Error('Manual queue did not reset');
  } finally { window.confirm=originalConfirm; }
  const conflict = document.querySelector('#profileConflictDialog');
  showProfileConflict();
  await inspect('configuration conflict');
  if (!conflict.open || conflict.scrollWidth>conflict.clientWidth+1 ||
      document.querySelector('#profileConflictName').value!=='offline-copy') issues.push('Conflict recovery layout');
  click('#profileConflictKeep');
  if (conflict.open || previous!==JSON.stringify(state.profile)) issues.push('Conflict draft lost');
  document.querySelector('#profileConflictButton').hidden=true;
  const shell=document.querySelector('.windowShell');
  if (innerWidth>1120 && (shell.offsetWidth!==1120 || Math.abs(shell.getBoundingClientRect().left-(innerWidth-1120)/2)>1 || shell.offsetHeight!==Math.min(innerHeight,800))) issues.push('Centered window dimensions');
  click('#layoutToggle');
  if (!document.querySelector('.windowShell.pageFit') || shell.offsetWidth!==innerWidth || shell.offsetHeight!==innerHeight ||
      document.querySelector('#layoutToggle').getAttribute('aria-pressed')!=='true') throw Error('Fit toggle failed');
  await inspect('fit');
  click('#layoutToggle');
  for (let i=1; i<state.profile.tasks.length; i++) {
    click(`[data-task-select="${i}"]`);
    click('[data-setting-mode="general"]');
    const task = state.profile.tasks[i].type;
    if (task === 'Fight' && !document.querySelector('[data-drop-count]')) throw Error('Lost saved material target');
    await inspect(task);
    if (!document.querySelector('[data-setting-mode="advanced"]').disabled) {
      click('[data-setting-mode="advanced"]');
      if (task==='Fight' && document.querySelector('#fightWeek0')?.value!=='1-7') throw Error('Lost weekly plan');
      await inspect(task + '-advanced');
    }
  }
  if (profileSession.pending || profileSession.savedVersion!==profileEditVersion) await flushProfileSave();
  click('#quickButton');click('[data-quick-action="copilot"]');
  if(state.currentView!=='copilot' || !document.activeElement.matches('#copilotViewRoot')) throw Error('Copilot navigation');
  await inspect('copilot');
  {
    const cp = COPILOT_STATE;
    const saved = JSON.stringify(cp);
    const field = key => `[data-copilot-field="${key}"]`;
    const fill = (selector,value,type='input') => {
      const node=document.querySelector(selector);node.value=value;node.dispatchEvent(new Event(type,{bubbles:true}));
    };
    {
      const dt=new DataTransfer(), confirm=window.confirm, prompts=[];
      dt.items.add(new File(['{"example":true}'],'example.json',{type:'application/json'}));
      const drag=type=>document.querySelector('#copilotFilenameInput').dispatchEvent(
        new DragEvent(type,{bubbles:true,cancelable:true,dataTransfer:dt}));
      try {
        window.confirm=text=>prompts.push(text)>1;
        if(drag('dragover') || !document.querySelector('.cpDropActive')) throw Error('Missing file drop target');
        await inspect('copilot-drop');
        if(drag('drop') || document.querySelector('.cpDropActive') || copilotBatch || JSON.stringify(cp)!==saved) throw Error('Drop cancel');
        if(!prompts[0]?.includes('1 份 JSON') || !prompts[0].includes('替换当前输入')) throw Error('Missing upload warning');
        drag('drop');
        if(!copilotBatch) throw Error('Drop not accepted');
        await until(()=>!copilotBatch);
        if(!cp.resolvedPath || cp.tasks.length || document.querySelector('[data-cp-rate],[data-copilot-action="refreshSource"]')) throw Error('Local job drop');
        await inspect('copilot-drop-local');
        fill('#copilotFilenameInput','');
      } finally {window.confirm=confirm;}
    }
    click(field('useCopilotList'));
    if(cp.form) throw Error('Multi-job must not silently turn on formation');
    click('[data-list-difficulty]');
    if(!cp.importDeclaredDifficulty) throw Error('Difficulty option did not activate');
    const dt=new DataTransfer();
    dt.items.add(new File(['{"example":true}'],'example.json',{type:'application/json'}));
    dt.items.add(new File([new Uint8Array([0xff])],'damaged.json',{type:'application/json'}));
    const picker=document.querySelector('#copilotFilePicker');
    picker.multiple=true;picker.files=dt.files;picker.dispatchEvent(new Event('change',{bubbles:true}));
    if(!copilotBatch || !document.querySelector('.copilotStartButton').disabled) throw Error('Import did not lock controls');
    await until(()=>!copilotBatch);
    if(cp.tasks.length!==2 || !cp.batchNotice.includes('第 2 份') || cp.tasks[0].raid || !cp.tasks[1].raid ||
       document.querySelector('[data-list-difficulty]').checked) throw Error('Import isolation: '+cp.batchNotice);
    click('[data-list-row="1"] [data-list-action="delete"]');
    fill('#copilotFilenameInput','maa://1010');click('[data-copilot-action="resolve"]');
    await until(()=>cp.resolvedInfo);
    if(document.querySelector('#copilotFilenameInput').value!=='maa://1010' || document.querySelector('.copilotInfoBlock img')) throw Error('Unsafe resolution');
    if(!document.querySelector('.copilotInfoBlock')?.textContent.includes('v6.23.3 低于作业要求')) throw Error('Missing resolved version notice');
    const footerLinks=()=>[...document.querySelectorAll('.copilotFooter a')].map(a=>a.href);
    if(!footerLinks().includes('https://map.ark-nights.com/map/1-7?coord_override=maa') ||
       !footerLinks().includes('https://www.bilibili.com/video/BV1AbCdEfGh9/?p=3')) throw Error('Missing copilot references');
    await inspect('copilot-references');
    {
      const confirm=window.confirm, messages=[];
      try {
        window.confirm=msg=>messages.push(msg)>1;
        await inspect('copilot-rating');
        click('[data-cp-rate="Dislike"]');
        if(!messages[0]?.includes('#1010') || !messages[0].includes('踩') || !messages[0].includes('prts.maa.plus') ||
           cp.ratingAction.status!=='available') throw Error('Rating cancellation');
        persistCopilotState();
        if(JSON.stringify(MaaStorage.readObject(COPILOT_STORAGE_KEY)).includes('a'.repeat(32))) throw Error('Persisted rating ticket');
        const realApi=api, offer=cp.ratingAction;
        try {
          let reply;
          api=()=>new Promise(resolve=>{reply=resolve;});
          const late=rateCopilot('Dislike');
          const newer=cp.ratingAction={status:'available',token:'b'.repeat(32)};
          reply({ok:true,id:1010,status:'sent'});
          await late;
          if(cp.ratingAction!==newer) throw Error('Old response changed newer resolution');
          api=async()=>({ok:true,id:99,status:'sent'});
          await rateCopilot('Like');
          if(cp.ratingAction.status!=='unknown') throw Error('Mismatched operation accepted');
        } finally {
          api=realApi;cp.ratingAction=offer;refreshCopilotInfoBlock();
        }
        click('[data-cp-rate="Like"]');
        if(!messages[3]?.includes('赞') || document.querySelector('[data-cp-rate]')) throw Error('Rating repeated');
        await until(()=>document.querySelector('.cpRating')?.textContent.includes('已接收'));
        await inspect('copilot-rating-sent');
      } finally {window.confirm=confirm;}
    }
    {
      const selector='[data-copilot-action="refreshSource"]';
      const original=JSON.stringify(cp.tasks), realApi=api;
      if(!document.querySelector('.copilotInfoBlock').textContent.includes('已读取缓存')) throw Error('Missing cache status');
      try {
        api=async()=>({ok:true,info:{source:'prts.plus',upstream_id:1010,retrieval:'cached'},path:'/sample/stale.json'});
        click(selector);
        await until(()=>cp.resolveError && !cp.resolveBusy);
        if(cp.resolvedPath || document.querySelector('[data-cp-rate]') || !document.querySelector(selector)) throw Error('Stale refresh');
        if(footerLinks().length!==2 || !footerLinks().includes('https://map.ark-nights.com/areas?coord_override=maa')) throw Error('Stale references');
        await inspect('copilot-refresh-rejected');
      } finally {api=realApi;}
      click(selector);
      await until(()=>cp.resolvedInfo?.retrieval==='refreshed' && !cp.resolveBusy);
      if(footerLinks().length!==2) throw Error('Stale video');
      if(copilotFilePath()!=='/sample/refreshed.json' || JSON.stringify(cp.tasks)!==original ||
         !document.querySelector('.copilotInfoBlock').textContent.includes('已重新获取')) throw Error('Updated original job');
      await inspect('copilot-refreshed');
      click('[data-copilot-action="resolve"]');
      await until(()=>cp.resolvedInfo?.retrieval==='cached' && !cp.resolveBusy);
    }
    fill('#copilotTaskNameInput','1-7');click('[data-list-action="raid"]');
    click('[data-list-row="1"] [data-list-action="first"]');
    click('[data-list-check="1"]');click('[data-list-action="clean"]');click('[data-list-action="undo"]');click('[data-list-action="all"]');
    await inspect('copilot-list');
    click(field('form'));click(field('useSanityPotion'));click(field('useSupportUnit'));
    fill(field('supportUsage'),'2','change');fill(field('supportUnitName'),'模拟助战');
    click(field('addUserAdditional'));fill('[data-cp-pick]','模拟干员');click('[data-cp-add]');
    if(cp.userAdditional!=='模拟干员,0') throw Error('Skill 0 lost');
    fill('[data-cp-pick]','模拟干员');click('[data-cp-add]');
    const skill='[data-cp-edit-skill="0"]';
    if(document.querySelector('[data-cp-extra-error]').hidden || !document.querySelector(skill)) throw Error('Duplicate erased existing row');
    fill(field('userAdditional'),'模拟干员，１；另一位,2');
    if(document.querySelector(skill).value!=='1' || !document.querySelector('[data-cp-extra-error]').hidden) throw Error('Text did not update skill');
    click('[data-cp-remove="1"]');
    document.querySelector(skill).focus();fill(skill,'3','change');
    if(document.activeElement!==document.querySelector(skill) || document.querySelector(field('userAdditional')).value!=='模拟干员,3' ||
       cp.userAdditional!=='模拟干员,3' || restoreCopilotState().userAdditional!==cp.userAdditional) throw Error('Skill edit lost');
    await inspect('copilot-formation');
    const openReview = async () => {
      click('.copilotStartButton');
      await until(()=>document.querySelector('#cpConfirm:enabled'));
      const panel=document.querySelector('#copilotReviewDialog');
      if(!panel.open || !panel.contains(document.activeElement) || !document.querySelector('#cpStart').disabled ||
         !panel.textContent.includes('作业声明支持普通和突袭') || !panel.textContent.includes('第 2 步 · 本关尚未声明重置计时器') ||
         panel.querySelector('img') || !['突袭','内容重复','未拥有','点击或滑动','理智药','指定 模拟助战','v6.23.3 低于作业要求','模拟干员 · 3 技'].every(v=>panel.textContent.includes(v))) {
        throw Error('Invalid job preview: '+panel.textContent);
      }
    };
    await openReview();await inspect('copilot-review');
    click('#copilotReviewDialog .cpCapacity summary');
    const capacity=document.querySelector('#copilotReviewDialog .cpCapacity');
    if (!capacity.open || !capacity.textContent.includes('自有编队 0 / 1') ||
        !capacity.textContent.includes('同名已占位，跳过') || !document.querySelector('#cpStart').disabled)
      throw Error('Incorrect additional operator quota or implicit approval');
    await inspect('copilot additional capacity');
    click('#copilotReviewDialog .cpMatch summary');
    const match=document.querySelector('#copilotReviewDialog .cpMatch');
    if (!match.open || !match.textContent.includes('可匹配 1 / 2') || !match.textContent.includes('存在未确认的干员') ||
        !match.textContent.includes('暂不推测助战人选') || match.querySelector('.cpSupportPreview') ||
        !match.parentElement.textContent.includes('技能等级 10') || match.querySelector('img') || !document.querySelector('#cpStart').disabled)
      throw Error('Invalid candidate matching or implicit approval');
    await inspect('copilot match');
    click('#cpClose');
    if(!document.activeElement.matches('.copilotStartButton')) throw Error('Copilot focus not restored');
    click(field('ignoreRequirements'));
    await openReview();
    const conflicts=document.querySelectorAll('#cpReviewSteps ol > li');
    if(conflicts.length!==2 || [...conflicts].some(item=>!item.textContent.includes('可能拒绝整份作业') ||
       !item.textContent.includes('启用模组至少要求精英阶段 2') || item.querySelector('.cpMatch,.cpCapacity'))) {
      throw Error('Missing conflict in group alternative');
    }
    await inspect('copilot elite conflict');
    click('#cpClose');click(field('ignoreRequirements'));
    const missingCandidate = {name:'y'.repeat(62),own:false};
    TOOLS_STATE.operNotOwnList.push(missingCandidate);
    await openReview();click('#copilotReviewDialog .cpMatch summary');
    const aid=document.querySelector('#copilotReviewDialog .cpSupportPreview');
    if (!aid?.textContent.includes('助战补缺试排 · 2 名人选') || !aid.textContent.includes('已启用补缺') ||
        aid.querySelector('img') || !document.querySelector('#cpStart').disabled) throw Error('Invalid support preview');
    await inspect('copilot support candidates');
    click('#cpClose');
    const previousSnapshot=TOOLS_STATE.yituliu;
    TOOLS_STATE.yituliu={version:'a'.repeat(32),synced_at:'2026-12-14T00:00:00Z',
      operators:[{id:'char_001_mock',name:'模拟干员',elite:2,level:90,skill:7,mastery:[],modules:{}}]};
    refreshCopilotTraining();
    if(document.querySelector(field('operboxAssist')) || !document.querySelector('[data-cp-training]') ||
       !document.querySelector('[data-cp-roster]').textContent.includes('缺少技能数据') ||
       copilotStartPayload().operbox_version) throw Error('Missing skills should allow only preview');
    await inspect('training without skills keeps manual review available');
    TOOLS_STATE.yituliu={version:'b'.repeat(32),synced_at:'2026-12-15T00:00:00Z',skipped:0,
      operators:[{id:'char_001_mock',name:'模拟干员',elite:2,level:90,skill:7,mastery:[3],modules:{X:1}},
        {id:'char_002_mock',name:'y'.repeat(62),elite:1,level:50,skill:7,mastery:[0]}]};
    refreshCopilotTraining();
    click('[data-cp-training]');
    await until(()=>document.querySelector('dialog.operFile[open]'));
    const cpDownload=window.downloadTextFile, cpTables=[];
    try {
      window.downloadTextFile=(text,name)=>cpTables.push({text,name});
      click('dialog.operFile [data-file-export="md"]');
    } finally {window.downloadTextFile=cpDownload;}
    if(cpTables.length!==1 || !cpTables[0].text.includes('X1') || !cpTables[0].name.includes('Yituliu'))
      throw Error('Copilot training export');
    click('dialog.operFile [data-close]');
    await until(()=>!document.querySelector('dialog.operFile'));
    if(document.querySelector(field('operboxAssist')).checked || copilotStartPayload().operbox_version)
      throw Error('Training was enabled without consent');
    click(field('operboxAssist'));
    click('.copilotStartButton');
    await until(()=>document.querySelector('#cpConfirm:enabled'));
    const preview=document.querySelector('#copilotReviewDialog');
    if(!preview.textContent.includes('核心将按一图流练度预检') || !preview.querySelector('.cpMatch') ||
        !preview.textContent.includes('编队跳过 2 个空组') || preview.querySelector('img[src="forbidden"]') ||
        !preview.textContent.includes('1 个有效干员组') ||
        !preview.textContent.includes('模拟另一位（术师）') || !preview.textContent.includes('职业形态待核对') ||
        !document.querySelector('#cpStart').disabled) throw Error('Training review missing');
    click('#copilotReviewDialog .cpMatch summary');
    const trainingAid=preview.querySelector('.cpSupportPreview');
    if(!trainingAid?.textContent.includes('助战替代自有同名干员') || !trainingAid.textContent.includes('y'.repeat(62)) ||
        trainingAid.querySelector('img') || !document.querySelector('#cpStart').disabled) throw Error('Training support preview');
    await inspect('copilot training');
    click('#cpConfirm');click('#cpStart');
    await until(()=>!copilotReview && document.querySelector('[data-copilot-action="stop"]:enabled'));
    TOOLS_STATE.operNotOwnList = TOOLS_STATE.operNotOwnList.filter(op=>op!==missingCandidate);
    await inspect('copilot-running');
    if (!document.querySelector('[data-list-row="0"]').textContent.includes('已确认通关') ||
        !document.querySelector('[data-list-row="1"]').textContent.includes('战斗中') ||
        document.querySelector('[data-list-check="0"]').checked || !document.querySelector('[data-list-check="1"]').checked ||
        !document.querySelector('.copilotListEditor').textContent.includes('本轮通关 1 / 2'))
      throw Error('Copilot row progress did not match the accepted run');
    click('[data-copilot-action="stop"]');
    await until(()=>cp.idle && !cp.stopping);
    if (restoreCopilotState().tasks[0].checked || !restoreCopilotState().tasks[1].checked ||
        copilotStartPayload().copilot_list.length!==1) throw Error('Copilot stop lost verified clears');
    await inspect('copilot remaining selection');
    click('[data-list-action="all"]');
    click(field('form'));
    if(TOOLS_STATE.yituliuAssist || copilotStartPayload().operbox_version) throw Error('Stale training');
    TOOLS_STATE.yituliu=previousSnapshot;
    fill('#copilotFilenameInput','prts://s31');click('[data-copilot-action="resolve"]');
    await until(()=>cp.resolvedSet);
    if(cp.tasks.length!==2 || document.querySelector('.cpSet img') || !document.querySelector('.cpSet').textContent.includes('重复编号'))
      throw Error('Unexpected collection preview');
    if(document.querySelector('[data-cp-rate],[data-copilot-action="refreshSource"]')) throw Error('Single controls on collection');
    click('.cpSet summary');await inspect('copilot-set');
    click('[data-copilot-action="importSet"]');await until(()=>!copilotBatch);
    if(cp.tasks.length!==4 || cp.resolvedSet || !cp.batchNotice.includes('成功 2 / 2')) throw Error('Unexpected collection import');
    const paradoxPath=cp.tasks[0].path;
    click('[data-copilot-tab="2"]');
    if(cp.tasks.length || document.querySelector('[data-list-action="raid"], [data-list-difficulty]')) throw Error('Paradox inherited regular jobs');
    await inspect('copilot-paradox');
    cp.tasks=[{path:paradoxPath,checked:true}];cp.useCopilotList=true;renderCopilotView();
    click('.copilotStartButton');
    await until(()=>document.querySelector('#cpConfirm:enabled'));
    if(!document.querySelector('#copilotReviewDialog').textContent.includes('预计 2 技 · 关卡映射') ||
        !document.querySelector('#cpStart').disabled) throw Error('Paradox preflight');
    await inspect('copilot-paradox-target');
    click('#cpClose');
    click('[data-copilot-tab="1"]');await inspect('copilot-sss');
    click('[data-copilot-tab="3"]');await inspect('copilot-other');
    resetCopilotResolve();Object.assign(cp,JSON.parse(saved));persistCopilotState();renderCopilotView();
  }
  click('[data-view="tools"]');
  {
    const saved=JSON.stringify(state.profile),tag=profileSession.tag;
    const practiceKey='maa-web.tutorial.v1';
    click('[data-tools-tab="10"]');
    const alreadyCompleted=document.querySelectorAll('[data-practice-go][data-passed]').length;
    if(alreadyCompleted!==0 && alreadyCompleted!==12) throw Error('Partial tutorial state');
    if(alreadyCompleted) click('[data-practice-go="0"]');
    const answer=(key,value)=>{
      const node=document.querySelector(`[data-practice-key="${key}"]`);
      if(!node||node.closest('label').hidden) throw Error('Missing practice field '+key);
      if(node.type==='checkbox') node.checked=value;
      else node.value=value;
      node.dispatchEvent(new Event('input',{bubbles:true}));
      node.dispatchEvent(new Event('change',{bubbles:true}));
    };
    const action=key=>click(`[data-practice-action="${key}"]`);
    const filterLessons=(key,value)=>{
      const field=document.querySelector(`[data-practice-filter="${key}"]`);
      field.value=String(value);
      field.dispatchEvent(new Event("change",{bubbles:true}));
    };
    answer("task","自动肉鸽");
    filterLessons("difficulty",2);
    if(document.querySelectorAll("[data-practice-go]").length!==4) throw Error("Tutorial difficulty filter");
    filterLessons("progress",alreadyCompleted?1:2);
    if(document.querySelector("[data-practice-go]") ||
       !document.querySelector("[data-practice-list]").textContent.includes("没有符合条件")) throw Error("Tutorial empty filter");
    await inspect("tutorial-filter-empty");
    action("clearFilters");
    if(document.querySelectorAll("[data-practice-go]").length!==12 ||
       document.querySelector('[data-practice-key="task"]').value!=="自动肉鸽") throw Error("Tutorial draft lost");
    action("reset");
    const rows=[
      {task:'理智作战'}, {enabled:true,s0:'AP',s1:'CE-6',s2:'1-7'},
      {item:'固源岩',count:10}, {type:'库存保持',item:'固源岩',count:100},
      {chip:true,pack:true}, {enabled:true,slot:true,time:'17:00'},
      {queueType:'开始唤醒 → 自动肉鸽',slot:true,force:true,time:'04:10'},
      {repeat:'仅一次',time:'16:00'}, {keep:true,robot:true}, {section:'问题反馈'},
      {query:'提前',notice:true}, {web:'Web 更新',core:'核心更新',res:'资源更新'}
    ];
    const status=()=>document.querySelector('[data-tutorial] [role=status]').textContent;
    for(let i=0;i<rows.length;i++) {
      if(!document.querySelector(`[data-practice-go="${i}"][aria-current="step"]`)) throw Error('Wrong lesson '+i);
      action('check');
      if(!status().includes('还未达成')) throw Error('Passed empty exercise '+i);
      if(i===0) {
        answer('task','自动肉鸽');action('apply');action('reset');
        if(document.querySelector('[data-practice-order]').textContent.includes('肉鸽')) throw Error('Stale queue');
      }
      for(const [key,v] of Object.entries(rows[i])) answer(key,v);
      if(i===10) {
        answer('query','<img src="unwanted">');
        if(document.querySelector('[data-tutorial] img')) throw Error('Unsafe search');
        answer('query','日志');answer('history',true);
      }
      if([0,4,9].includes(i)) action('apply');
      action('check');
      const persisted=JSON.parse(localStorage.getItem(practiceKey));
      if(!/回答正确|全部练习已完成/.test(status()) || Object.keys(persisted).length!==(alreadyCompleted||i+1) ||
          !Object.values(persisted).every(v=>v===true)) throw Error('Missing completion '+i+' '+status());
      await inspect('tutorial-'+i);
      if(i<rows.length-1) {
        if(alreadyCompleted) click(`[data-practice-go="${i+1}"]`);
        else action('next');
      }
    }
    if(!document.querySelector('[data-tutorial]').textContent.includes('作战规划　定时安排　工具应用') ||
       JSON.stringify(state.profile)!==saved || profileSession.tag!==tag) throw Error('Unexpected tutorial state');
    filterLessons("difficulty",3);filterLessons("progress",2);
    if(document.querySelectorAll('[data-practice-go]').length!==1 ||
       !document.querySelector('[data-practice-go="11"][data-passed]') ||
       !document.querySelector('[data-practice-action="next"]').hidden) throw Error('Tutorial completed filter');
    await inspect("tutorial-filter-completed");
    action("clearFilters");
    const shop='.practiceShop', item=id=>`[data-practice-shop="${id}"]`;
    const balance=value=>document.querySelector(shop+' summary').textContent.includes('· '+value+' 牛牛币');
    const shell=document.querySelector('.windowShell');
    const custom=SETTINGS_STATE.backgroundEnabled, savedConfirm=window.confirm;
    try {
      click(shop+' summary');
      if (!MaaTutorial.themeChoices().options.length) {
        if(!balance(18)) throw Error('Wrong tutorial rewards');
        window.confirm=()=>false;
        click(item('solar'));
        if(!balance(18) || MaaTutorial.themeChoices().options.length) throw Error('Charged on cancel');
        window.confirm=()=>true;
        for (const id of ['solar','ridge','tide']) click(item(id));
      }
      if(!balance(3.51) || MaaTutorial.themeChoices().options.length!==3) throw Error('Wrong shop balance');
      SETTINGS_STATE.backgroundEnabled=false;
      click(item('ridge'));
      if(shell.dataset.practiceTheme!=='ridge' || !balance(3.51) ||
         !getComputedStyle(shell,'::before').backgroundImage.includes('gradient') ||
         !renderBackgroundSection().includes('value="ridge" selected')) throw Error('Interactive theme missing');
      await inspect('practice reward themes');
      SETTINGS_STATE.monetMode="auto";
      applyAppearance();
      if(document.documentElement.dataset.monet!=="on" || !MaaMonet.status().includes("#3A9285"))
        throw Error("Practice color missing");
      await inspect("practice background palette");
      SETTINGS_STATE.monetMode="off";
      SETTINGS_STATE.backgroundEnabled=true;
      applyAppearance();
      if(shell.dataset.practiceTheme || !shell.classList.contains('customBackground')) throw Error('Custom background lost');
      SETTINGS_STATE.backgroundEnabled=false;
      applyAppearance();
      if(shell.dataset.practiceTheme!=='ridge') throw Error('Theme not restored');
      click(item('ridge'));
      if(shell.dataset.practiceTheme || !balance(3.51) || JSON.stringify(state.profile)!==saved ||
         profileSession.tag!==tag) throw Error('Theme disabled incorrectly');
    } finally {
      window.confirm=savedConfirm;
      SETTINGS_STATE.backgroundEnabled=custom;
      applyAppearance();
    }
  }
  for (let i=0;i<10;i++) {
    click(`[data-tools-tab="${i}"]`);
    await inspect('tools-' + i);
    if (i===4) {
      const realWebSocket=window.WebSocket, requests=[], saved=TOOLS_STATE.fps;
      const toggle='[data-tools-action="togglePeep"]';
      const badge=()=>document.querySelector('.fpsBadge');
      const change=value=>{
        const input=document.querySelector('[data-tools-field="fps"]');
        input.value=String(value);
        input.dispatchEvent(new Event('change',{bubbles:true}));
      };
      let stream;
      try {
        window.WebSocket=class {
          static OPEN=1;
          readyState=1;
          constructor(url) {
            if(!url.endsWith('/api/peep')) throw Error('Unexpected stream');
            stream=this;
          }
          send(value) {requests.push(JSON.parse(value).fps);}
          close() {this.closed=true;}
        };
        change(25);
        click(toggle);
        stream.onopen();
        const canvas=document.createElement('canvas');
        canvas.width=1280; canvas.height=720;
        const frame={ok:true,media_type:'image/png',data:canvas.toDataURL().split(',')[1]};
        const emit=()=>stream.onmessage({data:JSON.stringify(frame)});
        emit();
        if(!badge().textContent.includes('25 FPS') || badge().textContent.includes('自动')) throw Error('Legacy FPS');
        Object.assign(frame,{target_fps:25,limit_fps:10});
        emit();emit();
        const img=document.querySelector('.peepFrame');
        await img.decode();
        if (requests.join()!=='25' || !badge().textContent.includes('自动限至 10 FPS') || TOOLS_STATE.fps!==25)
          throw Error('Repeated FPS or lost target');
        const screen=document.querySelector('.peepScreen').getBoundingClientRect();
        const picture=img.getBoundingClientRect();
        if(picture.width<1 || picture.top<screen.top || picture.bottom>screen.bottom+1) throw Error('Frame outside display');
        await inspect('peep throttling with large frame');
        change(12);
        emit();
        if(requests.join()!=='25,12' || badge().textContent.includes('自动') || img!==document.querySelector('.peepFrame'))
          throw Error('Stale cap or reset frame');
        Object.assign(frame,{target_fps:12,limit_fps:12});
        emit();
        await inspect('monitor after live FPS change');
        click(toggle);
        emit();
        if(!stream.closed || document.querySelector('.peepFrame') || requests.length!==2) throw Error('Monitor leaked');
      } finally {
        stopPeepStream();
        window.WebSocket=realWebSocket;
        change(saved);
      }
    }
    if (i===8) {
      const pixelField = key=>document.querySelector(`[data-pixel-field="${key}"]`);
      if (pixelField('dither').value!=='illustration' || pixelField('paint_white').checked ||
          !pixelField('trim_border').checked) throw Error('Pixel paint defaults');
      pixelField('dither').value='atkinson';
      pixelField('dither').dispatchEvent(new Event('change',{bubbles:true}));
      click('[data-pixel-field="paint_white"]');
      click('[data-pixel-field="trim_border"]');
      if (PIXEL_STATE.dither!=='atkinson' || !PIXEL_STATE.paint_white || PIXEL_STATE.trim_border) throw Error('Pixel paint settings lost');
      click('[data-pixel-reset]');
      const png=document.createElement('canvas');
      png.width=png.height=24;
      Object.assign(PIXEL_STATE,{preview:png.toDataURL(),groups:[]});
      renderToolsView();
      if (pixelField('dither').value!=='illustration' || pixelField('paint_white').checked ||
          !pixelField('trim_border').checked || !document.querySelector('[data-modern-tool="pixel_paint"]').disabled ||
          !document.querySelector('[data-pixel-summary]').textContent.includes('跳过白色 576 格')) throw Error('Empty pixel paint review');
      await inspect('pixel paint white preview');
      click('[data-pixel-reset]');
      if (document.querySelector('[data-pixel-summary]') || !document.querySelector('[data-pixel-convert]').disabled) throw Error('Stale pixel preview');
      const importArea=()=>document.querySelector('[data-pixel-import]');
      const pasteText = new DataTransfer();
      pasteText.setData('text/plain','A\u0301BCD5');
      importArea().dispatchEvent(new ClipboardEvent('paste',{clipboardData:pasteText,bubbles:true,cancelable:true}));
      if (PIXEL_STATE.text!=='A\u0301BCD' || !PIXEL_STATE.image.startsWith('data:image/png;base64,')) throw Error('Pixel grapheme paste');
      const sourceText=document.querySelector('#pixelText');
      sourceText.value='明日方舟图';
      sourceText.dispatchEvent(new Event('input',{bubbles:true}));
      if (PIXEL_STATE.image || !document.querySelector('[data-pixel-convert]').disabled) throw Error('Draft can run stale pixel job');
      click('[data-pixel-text]');
      const textImage=document.querySelector('[data-pixel-source-status] img');
      await textImage.decode();
      if (textImage.naturalWidth!==24 || textImage.naturalHeight!==24 || PIXEL_STATE.text!=='明日方舟') throw Error('Wide pixel text layout');
      await inspect('pixel paint local text import');
      const transfer = new DataTransfer();
      const blob=await new Promise(resolve=>png.toBlob(resolve));
      transfer.items.add(new File([blob],'local.png',{type:'image/png'}));
      transfer.setData('text/plain','must not win');
      importArea().dispatchEvent(new ClipboardEvent('paste',{clipboardData:transfer,bubbles:true,cancelable:true}));
      await until(()=>PIXEL_STATE.image && !PIXEL_STATE.text);
      if (PIXEL_STATE.image!==png.toDataURL()) throw Error('File did not win over clipboard text');
      click('[data-pixel-clear]');
      importArea().dispatchEvent(new DragEvent('drop',{dataTransfer:transfer,bubbles:true,cancelable:true}));
      await until(()=>PIXEL_STATE.image);
      click('[data-pixel-clear]');
      if (PIXEL_STATE.image || PIXEL_STATE.preview || PIXEL_STATE.groups || PIXEL_STATE.text) throw Error('Pixel source was retained');
      const raw=document.createElement('canvas');
      raw.width=raw.height=64;
      raw.getContext('2d').fillRect(0,0,32,64);
      Object.assign(PIXEL_STATE,{image:raw.toDataURL(),frameBounds:[0,0,64,64],
        preview:png.toDataURL(),groups:[{color:0,points:[[0,0]]}]});
      renderToolsView();
      click('[data-pixel-frame] summary');
      const framing=document.querySelector('[data-pixel-frame] canvas');
      await until(()=>framing.getContext('2d').getImageData(245,50,1,1).data[0]===255);
      click('[data-frame-step="in"]');
      if (PIXEL_STATE.view[2]!==.9 || PIXEL_STATE.groups || PIXEL_STATE.preview ||
          !document.querySelector('[data-modern-tool="pixel_paint"]').disabled || document.querySelector('[data-pixel-preview]')) {
        throw Error('Framing did not revoke old drawing');
      }
      framing.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true,cancelable:true}));
      if (Math.abs(PIXEL_STATE.view[0]-.1)>1e-6) throw Error('Keyboard framing bounds');
      framing.dispatchEvent(new WheelEvent('wheel',{deltaY:-5,cancelable:true}));
      if (Math.abs(PIXEL_STATE.view[2]-.81)>1e-6) throw Error('Wheel zoom');
      await inspect('pixel local framing');
      click('[data-frame-step="reset"]');
      if (PIXEL_STATE.view.join()!=='0,0,1' || !PIXEL_STATE.image) throw Error('Lost source on frame reset');
      click('[data-frame-step="in"]');
      click('[data-pixel-clear]');
      if (PIXEL_STATE.frameBounds || PIXEL_STATE.view.join()!=='0,0,1') throw Error('Source leaked framing');
      const logItem={content:'像素画 2/20',raw:{what:'PixelPaintProgress',pixel_color:'#d32f36'}};
      if (!renderLogItem(logItem).includes('pixelLogSwatch')) throw Error('Missing pixel color swatch');
      logItem.raw.pixel_color='#abc" onclick="bad';
      if (renderLogItem(logItem).includes('pixelLogSwatch')) throw Error('Untrusted pixel color accepted');
      const card = document.createElement('div');
      card.innerHTML = renderLogItem(normalizeMaaLogItem({
        content:'任务出错: 理智作战', queue_label:'第 3 项 · <img src=x> & 深夜理智'
      }));
      if (card.querySelector('img') || card.querySelector('.maaQueueLabel')?.textContent !== '第 3 项 · <img src=x> & 深夜理智' ||
          !card.textContent.includes('任务出错: 理智作战') || renderLogItem(logItem).includes('maaQueueLabel'))
        throw Error('Unsafe or stale queue task label');
    }
    if (i===5) {
      const original = UI_OPTIONS.by_client, client = activeClientType();
      const shopPrefs = TOOLS_STATE.eventShopByClient;
      TOOLS_STATE.eventShopByClient = {};
      UI_OPTIONS.by_client = {[client]:{tools:{event_shop:{client_type:client, presets:[
        {value:'instrument',label:'数据增补仪',keyword:'数据增补仪'},
        {value:'stick',label:'数据增补条',keyword:'数据增补条'},
        {value:'lmd',label:'龙门币',keyword:'龙门币'},
        {value:'furniture',label:'家具',keyword:'家具'}]}}}};
      renderToolsView();
      const summary = () => document.querySelector('[data-shop-preview]').textContent;
      click('[data-event-shop="preset"][value="lmd"]');
      const words = document.querySelector('[data-event-shop="text"]');
      words.value='测试；龙门币;测试\n<img>';
      words.dispatchEvent(new Event('input',{bubbles:true}));
      if (!summary().includes('3 个关键词') || document.querySelector('[data-shop-preview] img') ||
          eventShopRequest().reviewed.join('|')!=='测试|龙门币|<img>') throw Error('Invalid event shop preview');
      click('[data-event-shop="other"]');
      if (!words.disabled || eventShopRequest().reviewed.join('|')!=='龙门币') throw Error('Custom exclusion opt-out lost presets');
      click('[data-event-shop="other"]');
      renderToolsView();
      if (!summary().includes('3 个关键词') || !restoreToolsState().eventShopByClient[client].other) throw Error('Lost event shop controls');
      await inspect('event shop exclusions');
      const miniCatalog = UI_OPTIONS.by_client[client].tools.mini_games = [
        {value:'MiniGame@Test',label:'活动 <img>',tip:'请进入活动页面',activity:'第一期',
         category:'本期活动 <b>分组</b>',expires_at:'2030-02-01T00:00:00+00:00',enabled:true},
        {value:'MiniGame@Later',label:'高版本',tip:'需要 MaaCore v7.0.0',category:'限时活动',enabled:false}];
      click('[data-tools-action="toggleMiniDropdown"]');
      const menu = document.querySelector('.miniComboMenu');
      if (menu.querySelector('b,img') || !menu.querySelector('[data-mini-value="MiniGame@Later"]').disabled ||
          !menu.textContent.includes('需要 MaaCore') || menu.querySelector('.miniCategory').textContent!=='本期活动 <b>分组</b>') {
        throw Error('Unsafe mini game category or disabled entry');
      }
      await inspect('mini game categories');
      click('[data-mini-value="MiniGame@Test"]');
      const miniTips = document.querySelector('.miniTip').textContent;
      if (!miniTips.includes('所属活动：第一期') || !miniTips.includes('结束时间') || !miniTips.includes('请进入活动页面') ||
          document.querySelector('[data-mini-snapshot]').dataset.miniSnapshot!==JSON.stringify([client,miniCatalog[0]])) {
        throw Error('Activity metadata or review snapshot lost');
      }
      miniCatalog.shift();renderToolsView();
      if (!document.querySelector('.miniStart').disabled || TOOLS_STATE.miniGame!=='MiniGame@Test') throw Error('Stale game fell back to a permanent task');
      miniCatalog.push({value:EXHIBITION_GAME,label:'奇象巡展',enabled:true,category:'限时活动',tip:'请选择区域'});
      click('[data-tools-action="toggleMiniDropdown"]');
      click('[data-mini-value="MiniGame@InteractiveExhibition@Begin"]');
      TOOLS_STATE.miniRunning=true;miniGameStartedAt=Date.now();
      const handoff={type:'maa.tools.exhibition',ts:new Date(miniGameStartedAt).toISOString(),detail:{identity:toolsIdentity}};
      handleToolEvent({...handoff,ts:new Date(miniGameStartedAt-5).toISOString()});
      handleToolEvent({...handoff,detail:{identity:'wrong'}});
      if (exhibitionHandoff) throw Error('Replayed exhibition from a prior run or another identity');
      handleToolEvent(handoff);handleToolEvent(handoff);
      if (!TOOLS_STATE.miniRunning) throw Error('Observation ended a running task');
      onToolsChainEvent('maa.task_chain.completed',miniGameStartedAt+10);
      if (!document.querySelector('.miniTip[role=alert]')?.textContent.includes('手动完成战斗')) throw Error('Lost handoff');
      await inspect('exhibition combat handoff');
      miniCatalog.pop();
      click('[data-tools-action="toggleMiniDropdown"]');
      click('[data-mini-value="MiniGame@SecretFront"]');
      if (exhibitionHandoff) throw Error('Exhibition carried into another game');
      const secretChoice = document.querySelector('[data-tools-field="secretEnding"]');
      secretChoice.value='D';secretChoice.dispatchEvent(new Event('change',{bubbles:true}));
      const priorityEvent = document.querySelector('[data-tools-field="secretEvent"]');
      priorityEvent.value='游侠';priorityEvent.dispatchEvent(new Event('change',{bubbles:true}));
      document.querySelectorAll('[data-secret-stat]').forEach((input,i)=>{
        input.value=String([155,254,240][i]);input.dispatchEvent(new Event('input',{bubbles:true}));
      });
      if (!document.querySelector('.secretFront').textContent.includes('医疗分队 · 1A → 2B → 3C → 4D') ||
          !document.querySelector('[data-secret-progress]').textContent.includes('阶段 3C 还差 情报 1') ||
          miniGameTaskName() !== 'MiniGame@SecretFront@Begin@EndingD@游侠') throw Error('Secret Front route or task mismatch');
      await inspect('secret front route and stat review');
      const ticketOptions = UI_OPTIONS.custom;
      UI_OPTIONS.custom = {sequential:true,yellow_ticket_modules:false};
      miniCatalog.push({value:'YellowTicketModuleDataBlock@Store@Begin',label:'旧入口',enabled:true});
      click('[data-tools-action="toggleMiniDropdown"]');
      if (document.querySelector('[data-mini-value="YellowTicketModuleDataBlock@Store@Begin"]')) throw Error('Duplicate yellow shop');
      click('[data-mini-value="YellowTicket@Store@Begin"]');
      const storeItem = key => document.querySelector('[data-yellow-ticket="'+key+'"]');
      const ticketStart = () => document.querySelector('[data-tools-action="startMini"]');
      if (!ticketStart().disabled || !storeItem('module').disabled || storeItem('permit').checked) throw Error('Unsafe yellow shop defaults');
      storeItem('permit').click();
      if (ticketStart().disabled || JSON.stringify(yellowTicketRequest())!=='{"task_names":["YellowTicket@Store@Begin"]}') {
        throw Error('Legacy yellow permits unavailable');
      }
      UI_OPTIONS.custom.yellow_ticket_modules=true;
      renderToolsView();
      if (storeItem('permit').checked || !ticketStart().disabled) throw Error('Yellow ticket selection survived remount');
      storeItem('module').click();
      if (JSON.stringify(yellowTicketRequest())!=='{"task_names":["YellowTicketModuleDataBlock@Store@Begin"]}') {
        throw Error('Modules alone must not purchase permits');
      }
      storeItem('permit').click();
      const yellowBoth=yellowTicketRequest();
      if (yellowBoth.sequential!==true || yellowBoth.task_names.join('|')!=='YellowTicket@Store@Begin|YellowTicketModuleDataBlock@Store@Begin' ||
          !document.querySelector('[data-yellow-preview]').textContent.includes('寻访凭证 → 模组数据块')) throw Error('Incorrect ticket sequence');
      await inspect('yellow ticket exchange review');
      storeItem('permit').click();
      storeItem('module').click();
      if (!ticketStart().disabled) throw Error('Empty ticket exchange enabled');
      miniCatalog.pop();
      miniCatalog.push({value:'Monthly@RedTicket@Store@Begin',label:'duplicate',enabled:true});
      click('[data-tools-action="toggleMiniDropdown"]');
      const redButton='[data-mini-value="Monthly@RedTicket@Store@Begin"]';
      if (document.querySelectorAll(redButton).length!==1) throw Error('Duplicate red shop');
      click(redButton);
      if (!ticketStart().disabled || !document.querySelector('[data-red-store]').textContent.includes('v6.24.0')) throw Error('Legacy red shop enabled');
      UI_OPTIONS.custom.red_ticket_modules=true;
      renderToolsView();
      if (ticketStart().disabled || redTicketRequest().task_names.join()!=='Monthly@RedTicket@Store@Begin' ||
          !document.querySelector('[data-red-store]').textContent.includes('采购凭证')) throw Error('Invalid red shop target');
      await inspect('red ticket module exchange');
      miniCatalog.pop();
      if (ticketOptions === undefined) delete UI_OPTIONS.custom;
      else UI_OPTIONS.custom=ticketOptions;
      UI_OPTIONS.by_client[client].tools.stronghold = {status:'ok',custom:true,squad:['甲'],
        shop:['乙','甲','<img>'],substitutes:['丙'],excluded:['丁'],forms:[]};
      click('[data-tools-action="toggleMiniDropdown"]');
      click('[data-mini-value="StrongholdProtocol@Farm@Begin"]');
      const initialMode = document.querySelector('[data-stronghold-field="mode"]');
      if (initialMode.value==='score') {
        if (!MINI_PREFS.records.stronghold?.version) throw Error('Missing restored stronghold version');
        initialMode.value='badge'; initialMode.dispatchEvent(new Event('change',{bubbles:true}));
      }
      const guide = document.querySelector('.strongholdGuide');
      if (guide.querySelector('img') || !guide.textContent.includes('已应用自定义资源') ||
          !guide.textContent.includes('乙 → 甲 → <img>')) throw Error('Stronghold order or markup changed');
      await inspect('stronghold squad and shop priority');
      const attempts=document.querySelector('[data-stronghold-field="attempts"]');
      attempts.value='4';attempts.dispatchEvent(new Event('input',{bubbles:true}));
      if (!document.querySelector('[data-stronghold-summary]').textContent.includes('只能完成 4 个胜场')) throw Error('Attempt limit not explained');
      attempts.value='0';attempts.dispatchEvent(new Event('change',{bubbles:true}));
      if (!document.querySelector('[data-stronghold-summary]').textContent.includes('尝试次数不限')) throw Error('Zero limit misinterpreted');
      const mode = document.querySelector('[data-stronghold-field="mode"]');
      mode.value='score';mode.dispatchEvent(new Event('change',{bubbles:true}));
      if (document.querySelector('.strongholdGuide')) throw Error('Score mode exposed squad data');
      const beforePrefs=JSON.stringify(state.profile);
      click('[data-mini-pref="stronghold"] [data-mini-pref-action="save"]');
      await until(()=>!MINI_PREFS.pending && MINI_PREFS.records.stronghold?.version==='a'.repeat(32));
      if (JSON.stringify(state.profile)!==beforePrefs || !document.querySelector('.miniPreferences').textContent.includes('已有设置')) throw Error('Mini game settings affected task profile');
      await inspect('stronghold saved preferences');
      click('[data-tools-action="toggleMiniDropdown"]');
      click('[data-mini-value="Reclamation"]');
      if (!document.querySelector('[data-ra-choice] option') || document.querySelector('[data-tools-action="startMini"]')) throw Error('Reclamation editor missing');
      await inspect('reclamation task selection');
      click('[data-tools-action="toggleMiniDropdown"]');
      click('[data-mini-value="MiniGame@AutoRaisePotential@Begin"]');
      click('[data-mini-open="editor"]');
      if (TOOLS_STATE.tab!==7 || document.activeElement?.dataset.modernTool!=='auto_potential') throw Error('Wrong potential tool destination');
      const versionGate = value=>({value,enabled:false,tip:'需要 MaaCore v7.0.0 或以上 <img>'});
      miniCatalog.push(...['AutoRaisePotential','MaterialSynthesis','CursedRelic'].map(name=>versionGate('MiniGame@'+name+'@Begin')));
      renderToolsView();
      for (const tool of ['auto_potential','material_synthesis','cursed_relic']) {
        const tip=document.querySelector('[data-tool-version="'+tool+'"]');
        if (!document.querySelector('[data-modern-tool="'+tool+'"]').disabled ||
            !tip?.textContent.includes('v7.0.0') || tip.querySelector('img') ||
            document.querySelector('[data-modern-tool="stop"]').disabled) throw Error('Direct tool version check '+tool);
      }
      await inspect('direct tool minimum versions');
      miniCatalog.splice(-3);
      click('[data-tools-tab="5"]');
      miniCatalog.unshift({value:'MiniGame@PixelPaint',label:'测试像素画',enabled:true});
      click('[data-tools-action="toggleMiniDropdown"]');
      click('[data-mini-value="MiniGame@PixelPaint"]');
      click('[data-mini-open="editor"]');
      if (TOOLS_STATE.tab!==8 || document.activeElement?.id!=='pixelSource') throw Error('Pixel shortcut bypassed import');
      miniCatalog.push(versionGate('MiniGame@PixelPaint@Begin'));
      Object.assign(PIXEL_STATE,{preview:document.createElement('canvas').toDataURL(),groups:[{color:1,points:[[0,0]]}]});
      renderToolsView();
      if (!document.querySelector('[data-modern-tool="pixel_paint"]').disabled ||
          !document.querySelector('[data-tool-version="pixel_paint"]') || !document.querySelector('[data-pixel-preview]') ||
          availableMiniGames().some(item=>item.destination==='pixel_paint' && item.enabled!==false)) {
        throw Error('Pixel aliases disagree on minimum version');
      }
      await inspect('pixel preview with gated paint button');
      miniCatalog.pop();
      renderToolsView();
      if (document.querySelector('[data-modern-tool="pixel_paint"]').disabled) throw Error('Pixel gate outlived calendar entry');
      click('[data-pixel-reset]');
      click('[data-tools-tab="5"]');
      TOOLS_STATE.miniGame='SS@Store@Begin';
      UI_OPTIONS.by_client = original;
      TOOLS_STATE.eventShopByClient = shopPrefs;
      persistToolsState();
    }
    if (i===0) {
      const results = () => document.querySelector('[data-rec-results]').textContent;
      if (!results().includes('潜能 4') || !results().includes('未拥有')) throw Error('Recognition did not match roster');
      const originalTraining=TOOLS_STATE.yituliu;
      TOOLS_STATE.yituliu={version:'a'.repeat(32),synced_at:'2026-12-24T00:00:00Z',operators:[{id:'tester',potential:6}]};
      refreshRecruitResults();
      click('[data-rec-training]');
      if(!results().includes('潜能 6') || !results().includes('模拟另一位 · 未知') || results().includes('未拥有'))
        throw Error('Recognition mixed potential sources');
      await inspect('recruit synced potential');
      click('[data-tools-field="showPotential"]');
      click('[data-tools-field="showPotential"]');
      if(!results().includes('潜能 4') || document.querySelector('[data-rec-training]').checked)
        throw Error('Recruit source should reset when potential is disabled');
      TOOLS_STATE.yituliu=originalTraining;
      refreshRecruitResults();
      const potentialView=document.querySelector('[data-rec-view]');
      potentialView.value='full';potentialView.dispatchEvent(new Event('change',{bubbles:true}));
      if(!results().includes('没有匹配组合')) throw Error('Unknown potential considered max');
      const upgradeView=document.querySelector('[data-rec-view]');
      upgradeView.value='improve';upgradeView.dispatchEvent(new Event('change',{bubbles:true}));
      if(!document.querySelector('[data-rec-state="missing"]') || !results().includes('潜能 4')) throw Error('Whole-group opportunities');
      click('[data-rec-pick="tester"]');
      const filter = document.querySelector('[data-rec-view]');
      filter.value='picked';filter.dispatchEvent(new Event('change',{bubbles:true}));
      if (!results().includes('模拟另一位') || !results().includes('最低 3★')) throw Error('Recruit floor changed with shortlist');
      click('[data-tools-field="showPotential"]');
      if (results().includes('潜能 4') || !results().includes('模拟另一位')) throw Error('Potential toggle filtered candidates');
      click('[data-tools-field="showPotential"]');
      await inspect('recruit roster');
    }
    if (i===1) {
      const s=TOOLS_STATE, saved={operOwnList:s.operOwnList,operListTab:s.operListTab,operBrowse:s.operBrowse,
        operAvatarMode:s.operAvatarMode};
      s.operBrowse=null;s.operListTab='have';
      s.operOwnList=Array.from({length:207},(_,i)=>({name:'干员'+i,id:'char_'+i,own:true,rarity:i%6+1,elite:2,level:80,potential:3}));
      renderToolsView();
      const panel=()=>document.querySelector('.operBrowser');
      const result=()=>panel().querySelector('.operList').textContent;
      if(panel().querySelectorAll('.operRow').length!==40 || !panel().textContent.includes('1–40 / 207')) throw Error('Roster page size');
      click('[data-oper-page="next"]');
      if (!result().includes('char_40')) throw Error('Roster paging');
      click('[data-oper-page="avatars"]');
      if (!result().includes('char_40') || panel().querySelectorAll('.operCard').length!==40 ||
          !restoreToolsState().operAvatarMode || panel().querySelector('.operPortrait img')) throw Error('Avatar page lost');
      await inspect('avatar fallback grid');
      click('[data-oper-page="avatars"]');
      const search=panel().querySelector('[data-oper-find]');
      search.focus();search.value='CHAR_206';search.dispatchEvent(new Event('input',{bubbles:true}));
      if (document.activeElement!==search || !result().includes('干员206') || !panel().textContent.includes('1–1 / 1')) throw Error('Roster search');
      const stars=panel().querySelector('[data-oper-rarity]');
      stars.value='6';stars.dispatchEvent(new Event('change',{bubbles:true}));
      if(!panel().textContent.includes('没有匹配')) throw Error('Roster rarity');
      click('[data-oper-page="clear"]');
      const catalogue=UI_OPTIONS.by_client;
      s.operOwnList[206].id='char_206_sample';
      UI_OPTIONS.by_client={[activeClientType()]:{operators:[{id:'char_206_sample',name:'干员206',role:'Medic',names:{en:'Healer'}}]}};
      const role=panel().querySelector('[data-oper-role]');
      role.value='Medic';role.dispatchEvent(new Event('change',{bubbles:true}));
      if(!result().includes('医疗') || !result().includes('干员206') || !panel().textContent.includes('1–1 / 1')) throw Error('Roster role by ID');
      click('[data-oper-page="avatars"]');
      await until(()=>panel().querySelector('.operPortrait img')?.naturalWidth===1);
      if(role.value!=='Medic' || !result().includes('潜能 3')) throw Error('Card training or filter lost');
      await inspect('local roster avatar');
      click('[data-oper-page="avatars"]');
      s.operOwnList[206].id='char_206';
      click('[data-oper-page="clear"]');
      if(role.value!=='' || !panel().textContent.includes('1–40 / 207')) throw Error('Roster role reset');
      UI_OPTIONS.by_client=catalogue;
      const sort=panel().querySelector('[data-oper-sort]'),progress=panel().querySelector('[data-oper-progress]');
      sort.value='desktop';sort.dispatchEvent(new Event('change',{bubbles:true}));
      if(!panel().querySelector('.operRow').textContent.includes('干员5')) throw Error('Roster sorting across pages');
      progress.value='full';progress.dispatchEvent(new Event('change',{bubbles:true}));
      if(!panel().textContent.includes('没有匹配')) throw Error('Roster potential status');
      await inspect('oper-browser');
      click('[data-tools-oper-tab="notHave"]');
      if(!panel().querySelector('[data-oper-progress]').disabled) throw Error('Training in unowned roster');
      if(!result().includes('模拟另一位')) throw Error('Missing operators');
      Object.assign(s,saved);persistToolsState();renderToolsView();
      const prior=JSON.stringify(s.operOwnList);
      const oldTraining=s.yituliu;
      s.yituliu={version:'sample',synced_at:'2026-12-15T00:00:00Z',skipped:1,
        operators:[{id:'char_mock',name:'试排干员',level:70,elite:2,potential:6,skill:7,mastery:[3,1,0]},
          ...Array.from({length:41},(_,i)=>({id:'char_yl'+i,name:'已开模组'+i,level:50,elite:2,skill:7,mastery:[0,3],modules:{X:3}}))]};
      click('[data-yituliu-open]');
      const training=document.querySelector('dialog[aria-label="一图流练度"]');
      if (!training?.open || training.querySelector('[data-assist]').checked || !training.textContent.includes('试排干员')) throw Error('Training record');
      if (training.querySelector('[data-host-sync]')) throw Error('Unexpected host sync without a binding');
      training.querySelector('[data-assist]').click();
      if (s.yituliuReview!=='sample' || JSON.stringify(s.operOwnList)!==prior) throw Error('Training scope');
      await inspect('one-time training and lineup preview');
      const syncFilter=training.querySelector('[data-file-view]'), syncSearch=training.querySelector('[data-file-query]');
      const syncDownload=window.downloadTextFile,syncTables=[], priorCopy=copyTextToClipboard;
      try {
        window.downloadTextFile=(text,name)=>syncTables.push({text,name});
        if(syncFilter.querySelector('[value="missing"]')) throw Error('Inferred missing from incomplete snapshot');
        syncSearch.value='no results';syncSearch.dispatchEvent(new Event('input'));
        if(!training.querySelector('[data-file-export="csv"]').disabled) throw Error('Enabled empty export');
        click('dialog [data-file-clear]');
        syncFilter.value='mod3';syncFilter.dispatchEvent(new Event('change'));
        click('dialog [data-file-next]');
        if(training.querySelectorAll('.operFileRows li').length!==1) throw Error('Synced training pagination');
        click('dialog [data-file-export="csv"]');
        if(syncTables.length!==1 || !syncTables[0].text.includes('已开模组40') || !syncTables[0].text.includes('已开模组0') ||
          syncTables[0].text.includes('试排干员') || syncTables[0].text.split('\n').length!==42) throw Error('Wrong training export scope');
        const resultNote=training.querySelector('[data-file-result]');
        click('dialog [data-file-export="json"]');
        const roster=parseOperFile(syncTables[1].text);
        if(syncTables[1].name!=='Arknights_OperBox_Yituliu.json' || roster.length!==41 ||
           roster.some(r=>r.id==='char_mock' || r.skills || r.equips || !r.own) ||
           !resultNote.textContent.includes('已省略')) throw Error('Invalid legacy export or filter scope');
        let copies=[];
        copyTextToClipboard=async value=>{copies.push(value);return true;};
        click('dialog [data-file-export="copy"]');
        await until(()=>resultNote.textContent.includes('已复制'));
        if(copies[0]!==syncTables[1].text) throw Error('Training copy differs from file');
        copyTextToClipboard=async ()=>{throw Error('denied');};
        click('dialog [data-file-export="copy"]');
        await until(()=>resultNote.textContent.includes('复制失败'));
        await inspect('filtered training JSON with unavailable clipboard');
        s.yituliu={...s.yituliu,version:'changed'};
        click('dialog [data-file-export="json"]');
        if(syncTables.length!==2 || training.open) throw Error('Stale training exported');
      } finally {window.downloadTextFile=syncDownload;copyTextToClipboard=priorCopy;}
      await until(()=>!training.isConnected);
      {
        const originalApi=api, binding=s.yituliuQueueAvailable;
        let request, resolveRead;
        try {
          s.yituliuQueueAvailable=true;
          click('[data-yituliu-open]');
          const hostDialog=document.querySelector('dialog[aria-label="一图流练度"]');
          const host=hostDialog.querySelector('[data-host-sync]'), manual=hostDialog.querySelector('[data-sync]');
          const password=hostDialog.querySelector('input[type=password]');
          if(!host || host.disabled || manual.disabled) throw Error('Missing bound credential choice');
          await inspect('bound roster read and one-time token alternative');
          password.value='must-not-send';
          api=(path,options)=>new Promise(resolve=>{request={path,...options};resolveRead=resolve;});
          host.click();
          if(!request?.path.startsWith('/api/tools/yituliu?') || request.method!=='POST' ||
             request.headers['X-MAA-Tools-Identity']!==toolsIdentity || request.headers['If-Match']!==profileSession.tag ||
             request.body!==JSON.stringify({version:'changed',use_host:true}) || JSON.stringify(request).includes('must-not-send') ||
             password.value || !password.disabled || !host.disabled || !manual.disabled) throw Error('Invalid host read request');
          resolveRead({identity:toolsIdentity,yituliu:{...s.yituliu,skipped:0,version:'refreshed'}});
          await until(()=>!host.disabled);
          if(s.yituliu.version!=='refreshed' || s.yituliuReview || s.yituliuAssist || manual.disabled ||
             JSON.stringify(s.operOwnList)!==prior) throw Error('Stale roster choice or game data changed');
          hostDialog.close();
          await until(()=>!hostDialog.isConnected);
        } finally {api=originalApi;s.yituliuQueueAvailable=binding;}
      }
      s.yituliu=oldTraining;s.yituliuReview='';
      click('[data-oper-local]');
      const opDialog=document.querySelector('dialog.operFile[open]');
      const fileBox=opDialog.querySelector('[data-oper-file]');
      const choose=items=>{
        const transfer=new DataTransfer();
        transfer.items.add(new File([JSON.stringify(items)],'operators.json',{type:'application/json'}));
        fileBox.files=transfer.files;fileBox.dispatchEvent(new Event('change',{bubbles:true}));
      };
      const one={id:'char_002_amiya',name:'本地甲',own:true,potential:3,mainSkillLevel:7,
        skills:[{id:'sk1',level:3},{id:'sk2',level:0}],equips:[{id:'mod1',type:'X',level:2}]};
      choose([one,{id:'char_8',name:'本地乙',own:false}]);
      await until(()=>opDialog.querySelectorAll('.operFileRows li').length===2);
      if(!opDialog.textContent.includes('专精 3/0') || !opDialog.textContent.includes('χ (X) 2 级') ||
         opDialog.scrollWidth>opDialog.clientWidth+1) throw Error('Local training preview failed');
      await inspect('desktop roster preview');
      const fileView=opDialog.querySelector('[data-file-view]');
      fileView.value='mastery';fileView.dispatchEvent(new Event('change',{bubbles:true}));
      if(!opDialog.textContent.includes('匹配 1 人') || opDialog.textContent.includes('本地乙')) throw Error('Local mastery filter');
      const fileFind=opDialog.querySelector('[data-file-query]');
      fileFind.value='missing';fileFind.dispatchEvent(new Event('input',{bubbles:true}));
      if(!opDialog.textContent.includes('无匹配记录')) throw Error('Local file combined filtering');
      if(!opDialog.querySelector('[data-file-export="csv"]').disabled) throw Error('Empty file download enabled');
      click('[data-file-clear]');
      if(opDialog.querySelectorAll('.operFileRows li').length!==2 || document.activeElement!==fileFind) throw Error('Local file filter clear');
      choose(Array.from({length:41},(_,i)=>({...one,name:'本地甲'+i,id:'char_'+i})));
      await until(()=>opDialog.querySelectorAll('.operFileRows li').length===40);
      click('[data-file-next]');
      if(!opDialog.querySelector('.operFileRows').textContent.includes('本地甲40') || !opDialog.querySelector('[data-file-next]').disabled)
        throw Error('File paging omitted last row');
      await inspect('local training filter pages');
      const localDownloads=[],oldFileDownload=window.downloadTextFile;
      try {
        window.downloadTextFile=(text,name)=>localDownloads.push({text,name});
        click('[data-file-export="csv"]');click('[data-file-export="md"]');
      } finally {window.downloadTextFile=oldFileDownload;}
      if(localDownloads.length!==2 || localDownloads.some(file=>!file.text.includes('本地甲0') ||
         !file.text.includes('本地甲40') || !file.text.includes('3/0') || !file.text.includes('X2') ||
         file.text.includes('模拟另一位') || !file.name.includes('Filtered'))) throw Error('Incomplete local roster conversion');
      choose([one,one]);
      await until(()=>opDialog.textContent.includes('第 2 行'));
      if(opDialog.textContent.includes('本地甲')) throw Error('Stale operator preview');
      click('[data-oper-close]');
      await until(()=>!opDialog.isConnected);
      if(JSON.stringify(s.operOwnList)!==prior || document.activeElement!==document.querySelector('[data-oper-local]')) throw Error('Local roster contamination');
    }
    if (i===2 && !document.querySelector('.toolsContent').textContent.includes('+4')) throw Error('Missing saved depot diff');
    if (i===2) {
      const search=document.querySelector('[data-depot-query]');
      search.focus();search.value='３００１１';search.dispatchEvent(new Event('input',{bubbles:true}));
      if(!document.querySelector('.depotGrid').textContent.includes('源岩') || document.activeElement!==search) throw Error('Depot search');
      const kind=document.querySelector('[data-depot-kind]');
      kind.value='zero';kind.dispatchEvent(new Event('change',{bubbles:true}));
      if(document.querySelector('.depotItem') || !document.querySelector('.depotDiff').textContent.includes('+4')) throw Error('Depot view altered diff');
      click('[data-depot-clear]');
      if(!document.querySelector('.depotItem') || document.activeElement!==search) throw Error('Depot clear');
      click('[data-depot-gains]');
      if(!document.querySelector('.depotItem').textContent.includes('已确认掉落 +6') ||
          document.querySelector('.depotItemCount').textContent!=='29' ||
          !document.querySelector('.depotDiff').textContent.includes('+4')) throw Error('Wrong scan and gain separation');
      await inspect('depot search and order');
    }
    if (i===1 || i===2) {
      const downloads=[], saved=window.downloadTextFile;
      try {
        window.downloadTextFile=(text,file)=>downloads.push({text,file});
        const format=document.querySelector('.snapshotExport select');
        for(const type of (i===1 ? ['csv','md','json'] : ['csv','md'])) {
          format.value=type;
          click('[data-snapshot-export]');
          const item=downloads.at(-1);
          if (!item?.file.endsWith('.'+type) || !item.text.includes(i===1?'模拟另一位':'源岩') ||
              item.text.includes('simulation') || (i===2 && (!item.text.includes('23') || item.text.includes('19') || item.text.includes('29')))) {
            throw Error('Unexpected exported tool snapshot');
          }
          if(type==='json' && JSON.parse(item.text).length!==2) throw Error('Incomplete operator list');
        }
      } finally { window.downloadTextFile=saved; }
    }
    if (i===2 || i===6) {
      const before=JSON.stringify(state.profile), version=profileEditVersion, token=state.runnerStartToken;
      const confirm=window.confirm, download=window.downloadTextFile, exports=[];
      click('#toolsViewRoot [data-material-open]');
      const elt=id=>document.querySelector('#material'+id), fill=(id,text)=>{
        const input=elt(id);input.value=text;input.dispatchEvent(new Event('input',{bubbles:true}));
      };
      if(!elt('Dialog').open || elt('List').value || elt('Output').textContent || document.activeElement!==elt('Key')) throw Error('Material list reused another source');
      try {
        window.confirm=()=>false;window.downloadTextFile=(text,file)=>exports.push({text,file});
        fill('Key','源岩');fill('Amount','20');fill('Purpose','甲 <img src="unexpected">');
        click('#materialCheck');
        if(!elt('Status').textContent.includes('未加入')) throw Error('Uncommitted demand ignored');
        click('#materialAdd');
        if(!elt('List').value.startsWith('30011:20')) throw Error('Material label not resolved: '+elt('Status').textContent);
        const list=elt('List').value+'\n30011:15 乙\n30012:2\n30013:3';
        fill('List',list);click('#materialCheck');
        await until(()=>!elt('Check').disabled);
        for(const text of ['账面够用 0 种 · 不足 2 种 · 未知 1 种','需要 35 · 账面 31','缺 4','需要 15 · 可分 11','需要 3 · 账面 0','缺口未知','甲 <img','2026-12-23T01:01:01']) {
          if(!elt('Output').textContent.includes(text)) throw Error('Material projection missing '+text+': '+elt('Status').textContent);
        }
        if(elt('Output').querySelector('img') || elt('Output').textContent.includes('账面 23')) throw Error('Material result used an untrusted source');
        await inspect('multi-material-'+i);
        click('.stageMaterial details summary');click('.stageAdvice > details summary');
        const advice=elt('Output').querySelector('.stageAdvice').innerText;
        for(const part of ['优先参考 · 1-7','预计 6 场，需 36 理智','预计完成 2026-12-24T00:22:10Z',
          '预计 4 场，需 60 理智','预计触及或跨过','日历标注掉落','未掉目标材料的有效样本']){
          if(!advice.includes(part)) throw Error('Stage projection missing '+part);
        }
        if(advice.includes('ZZ-8') || elt('Output').querySelector('.stageAdvice button')) throw Error('No action or recommendation for unknown gaps');
        await inspect('material-stage-advice-'+i);
        click('#materialDownload');click('#materialClose');
        if(!elt('Dialog').open || exports.length) throw Error('Material confirmation cancelled ineffectively');
        window.confirm=()=>true;click('#materialDownload');
        if(exports.length!==1 || exports[0].text!==list || exports[0].file!=='materials-private.txt') throw Error('Material download leaked inventory');
        click('[data-material-first="2"]');
        if(!elt('List').value.startsWith('30011:15 乙\n30011:20') || elt('Output').textContent || document.activeElement!==elt('Check')) throw Error('Priority change not isolated');
        click('#materialCheck');await until(()=>!elt('Check').disabled);
        if(!elt('Output').textContent.includes('需要 15 · 可分 15') || !elt('Output').textContent.includes('需要 20 · 可分 16')) throw Error('Priority did not reallocate stock');
        await inspect('material-priority-'+i);
        fill('List',list+'\n30011:0');
        if(elt('Output').textContent) throw Error('Material list edit left stale stock');
        click('#materialCheck');if(!elt('Status').textContent.includes('第 5 行')) throw Error('Invalid material accepted');
        click('#materialClose');
        if(elt('Dialog').open || elt('Dialog').textContent || !document.activeElement.matches('[data-material-open]') ||
           JSON.stringify(state.profile)!==before || profileEditVersion!==version || state.runnerStartToken!==token) throw Error('Material dialog changed execution state or kept inputs');
      } finally {window.confirm=confirm;window.downloadTextFile=download;}
    }
    if (i===6) {
      await until(()=>document.querySelector('.recruitHistory summary'));
      click('#toolsViewRoot [data-sanity-open]');
      if(sanityField('balance').value || sanityRows().length || sanityOutputText()) throw Error('Reused unrelated sanity input');
      enterSanity('balance','153');enterSanity('capacity','150');click('#sanityCompute');
      if (!sanityOutputText().includes('至少消耗 4 点')) throw Error('Overfill clipped');
      await inspect('sanity overfill');
      for(let item=0;item<12;item++) {
        click('#sanityAdd');const row=sanityRows()[item];
        enterSanity('minutes',String(item*720),row);enterSanity('cost','9999',row);enterSanity('goal','9999',row);enterSanity('series','10',row);
      }
      click('#sanityCompute');
      if(!document.querySelector('#sanityAdd').disabled || !sanityOutputText().includes('第 12 段') || !sanityOutputText().includes('只等待恢复不够')) throw Error('Missing bounded sanity result');
      await inspect('sanity twelve slots');
      sanityDialogElement.dispatchEvent(new Event('cancel',{cancelable:true}));
      if(sanityDialogElement.open || sanityDialogElement.textContent) throw Error('Sanity scratch survived cancel');
      const filter = (selector, value) => {
        const input=document.querySelector(selector); input.value=value;
        input.dispatchEvent(new Event('change',{bubbles:true}));
      };
      const panel=()=>document.querySelector('.runHistory');
      if(panel().querySelectorAll('.runTrends tbody tr').length!==7 || !panel().querySelector('.runTrends tfoot')) throw Error('Missing seven game days');
      click('.runTrends summary');
      click('.infrastInsights > summary');
      const analysis=()=>panel().querySelector('[data-infrast-analysis]');
      if(panel().querySelector('[data-infrast-sample]').length!==2) throw Error('Review was included in ranking');
      for(const text of ['此前 1 轮中位 15.11 秒 · 多 19 秒','此前 1 轮合计 0/2 间次','未见进房：宿舍 01','需核对：可用干员不足']) {
        if(!analysis().textContent.includes(text)) throw Error('Missing room analysis: '+text);
      }
      await inspect('infrastructure comparison');
      for(const el of panel().querySelectorAll('.infrastInsights,.infrastInsights li,.shiftCoverage')) {
        if(el.scrollWidth>el.clientWidth+1) issues.push('Overflow in room analysis: '+el.className);
      }
      filter('[data-infrast-sample]','1');
      if(!analysis().textContent.includes('已进房、未见确认：会客室 01') || analysis().textContent.includes('轮中位')) throw Error('Compared an earlier step to a future one');
      click('[data-run-action="locate-infrast"]');
      if(!document.activeElement.matches('[data-run-id^="dddd"][open] .runStep[open] > summary') ||
         !document.activeElement.textContent.includes('基建换班')) throw Error('Wrong infrastructure step focused');
      await inspect('locate infrastructure step');
      click('[data-run-id] > summary');click('.runStep > summary');
      click('.runStep:nth-of-type(2) > summary');
      if(!panel().querySelector('.infrastReview')?.textContent.includes('会客室 01')) throw Error('Missing archived room');
      if(!panel().querySelector('.infrastReview')?.textContent.includes('赠送确认操作 1 次')) throw Error('Missing clue activity');
      await inspect('trends and room evidence');
      for(const label of ['定时 #2','快照','连接断开','缺少核心回执','部分未知']) {
        if(!panel().textContent.includes(label)) throw Error('Missing history detail: '+label);
      }
      click('[data-run-action="receipts"]');
      const linked = panel().querySelector('[data-run-receipts]');
      if(!linked.textContent.includes('培养目标 · 已达到 2 / 5 · 已开训 1 · 其余待核对 2')) throw Error('Missing growth totals');
      for(const text of ['源岩 × 2','尝试点选','信用收支','模拟干员（术师）','技能 2 专精 · 已启动训练 2']) if(!linked.textContent.includes(text)) throw Error('Missing linked receipt: '+text);
      if(linked.textContent.includes('other-run') || linked.querySelector('[data-routine="Award"]')) throw Error('Unrelated receipt rendered');
      await inspect('scheduled run receipts');
      click('[data-run-action="receipts"]');
      if(!panel().querySelector('.runTrends').textContent.includes('定时登录失效 2 轮 · 受阻项已恢复 1 · 等待确认 0 · 需核对 1')) throw Error('Wrong login totals');
      for (const [mode,label] of [['check','重登：失败'],['recovered','重试：已完成']]) {
        filter('[data-run-filter="login"]',mode);
        if(panel().querySelector('[data-infrast-sample]').length!==1 || analysis().textContent.includes('轮中位')) throw Error('Prior room comparison survived a filter');
        if(panel().querySelectorAll('[data-run-id]').length!==1) throw Error('Wrong login filter: '+mode);
        click('[data-run-id] > summary');
        if(!panel().querySelector(`[data-login-state="${mode}"]`)?.textContent.includes(label)) throw Error('Missing login receipt: '+mode);
        await inspect('login history '+mode);
      }
      filter('[data-run-filter="source"]','tool');
      if(panel().querySelector('[data-run-id]') || !panel().querySelector('[data-run-action="csv"]').disabled) throw Error('History scope');
      click('[data-run-action="reset"]');
      if(panel().querySelector('[data-run-filter="login"]').value || panel().querySelectorAll('[data-run-id]').length!==4) throw Error('Stale login filter');
      filter('[data-run-filter="source"]','copilot');
      click('[data-run-id] > summary');click('.runStep > summary');
      if(!panel().textContent.includes('多作业通关 3 / 64') || !panel().textContent.includes('未确认通关 · 2、4、5'))
        throw Error('Copilot history did not preserve the submitted positions');
      await inspect('copilot clear history');
      click('[data-run-action="reset"]');
      filter('[data-run-filter="status"]','review');
      if(analysis() || !panel().querySelector('.infrastInsights').textContent.includes('暂无可分析步骤')) throw Error('Review records must not yield room rankings');
      click('[data-fight-action="current"]');
      if(document.querySelectorAll('.fightChart .fightBar').length!==24 || !document.querySelector('.fightChart svg .medicine') ||
         !document.querySelector('.fightChart title').textContent.includes('04:00 · 理智 6')) throw Error('Wrong fight hour or medicine overlay');
      click('.fightChart summary');
      click('.fightBreakdown summary');
      if(!document.querySelector('.fightBreakdown summary').textContent.includes('04:15')) throw Error('Wrong settlement time');
      if(!document.querySelector('.fightBreakdown summary').textContent.includes('每轮 2:30') ||
         !document.querySelector('.fightBreakdown details').textContent.includes('2026-12-24 04:17:00')) throw Error('Bad chain duration');
      await inspect('hourly fight trend');
      click('[data-fight-action="toggleCharts"]');
      if(document.querySelector('.fightChart') || document.activeElement?.getAttribute('aria-expanded')!=='false') throw Error('Collapse failed');
      click('.fightBreakdown summary');
      click('[data-report-item="30011"]');
      if(!document.querySelector('.fightChart') || MaaStorage.get(FIGHT_COLLAPSE_KEY)!=='true') throw Error('Temporary chart expansion lost preference');
      if(document.querySelector('[data-fight-filter="item"]').value!=='30011' ||
         document.querySelector('[data-report-item="30011"]').getAttribute('aria-pressed')!=='true') throw Error('Settlement material not selected');
      filter('[data-fight-filter="item"]','');
      if(document.querySelector('.fightChart')) throw Error('Chart did not collapse after clearing material');
      click('[data-fight-action="toggleCharts"]');
      if(!document.querySelector('.fightChart') || MaaStorage.get(FIGHT_COLLAPSE_KEY)!=='false') throw Error('Charts not restored');
      filter('[data-fight-filter="period"]','year');
      click('[data-fight-action="previous"]');
      if(document.querySelector('[data-fight-filter="from"]').value!=='2025-01-01' ||
         !document.querySelector('[data-fight-action="json"]').disabled) throw Error('Wrong previous year');
      click('[data-fight-action="next"]');
      if(document.querySelector('[data-fight-filter="to"]').value!=='2026-12-24' ||
         !document.querySelector('[data-fight-action="next"]').disabled) throw Error('Wrong server game day');
      await inspect('fight year navigation');
      filter('[data-fight-filter="heat"]','2026');
      const heatDate='[data-report-date="2026-12-24"]';
      if(document.querySelector(heatDate)?.dataset.level!=='unknown' || document.querySelector('.fightChart')) throw Error('Bad annual heat map');
      click(heatDate);
      if(document.querySelector('[data-fight-filter="period"]').value!=='day' ||
         document.querySelectorAll('.fightChart .fightBar').length!==24) throw Error('Bad heat drilldown');
      click('[data-fight-action="heatBack"]');
      if(document.activeElement!==document.querySelector(heatDate) ||
         document.querySelector('[data-fight-filter="from"]').value!=='2026-01-01') throw Error('Heat selection lost');
      await inspect('annual fight heat map');
      filter('[data-fight-filter="heat"]','');
      click('[data-fight-action="clearDates"]');
      for(const [period,label] of [['all','筛选期间'],['week','2026-12-21'],['month','2026-12']]) {
        filter('[data-fight-filter="period"]',period);
        if(!document.querySelector('[data-fight-summary="periods"]').textContent.includes(label)) throw Error('Wrong stats '+period);
      }
      const previousCatalog=UI_OPTIONS.by_client;
      UI_OPTIONS.by_client={[activeClientType()]:{report_material_ids:['30011']}};
      filter('[data-fight-filter="item"]','30011');
      const sources=document.querySelector('[data-fight-summary="sources"]');
      if(!sources?.textContent.includes('100.00') || !sources.textContent.includes('未核实')) throw Error('Invalid source ratios');
      if(document.querySelector('.fightChart .fightLine') || !document.querySelector('.fightChart h4').textContent.includes('源岩')) throw Error('Material chart overlay');
      click('.fightBreakdown summary');
      if(!document.querySelector('.fightDropRow').textContent.includes('每场件数 1.00')) throw Error('Missing per-battle quantity');
      click('[data-fight-action="showRank"]');
      if(document.activeElement!==document.querySelector('.fightRank summary')) throw Error('Ranking keyboard focus');
      if(!document.querySelector('.fightRank[open]')?.textContent.includes('未纳入排名：1-7')) throw Error('Ranking must omit partial sanity');
      UI_OPTIONS.by_client=previousCatalog;
      await inspect('monthly stats and drops');
      click('[data-fight-action="groupItems"]');
      const materialCard='.fightMaterialList [data-report-item="30011"]';
      if(document.querySelector(materialCard)?.getAttribute('aria-pressed')!=='true' ||
         !document.querySelector(materialCard).title.includes('1-7 × 2')) throw Error('Material grid missing scoped source');
      await inspect('fight material list');
      click('[data-fight-action="groupStages"]');
      if(document.querySelector('[data-fight-filter="item"]').value || !document.querySelector('.fightBreakdown summary')) throw Error('Stage view did not clear material');
      click('[data-fight-action="groupItems"]');
      click(materialCard);
      const exported=[], oldDownload=window.downloadTextFile;
      try {
        window.downloadTextFile=(text,name)=>exported.push({text,name});
        click('[data-run-action="json"]');click('[data-fight-action="csv"]');
      } finally {window.downloadTextFile=oldDownload;}
      if(JSON.parse(exported[0].text).runs[0].linked.battles!==2 || exported[0].text.includes('never export') ||
         !exported[1].text.includes('源岩') || !exported[1].text.includes('材料来源') || !exported[1].name.includes('month')) throw Error('Bad scoped export');
      click('[data-fight-action="reset"]');click('[data-run-action="reset"]');
      if(document.querySelector('[data-fight-summary="sources"]')) throw Error('Material filter not reset');
      const reviewFile=document.querySelector('[data-review-file]');
      if(!reviewFile || document.querySelector('[data-review-action="export"]').disabled) throw Error('Missing review: '+JSON.stringify({
        ready:toolsReady(),pending:!!profileSession.pending,version:profileEditVersion,saved:profileSession.savedVersion,
        same:executionRecords?.identity===toolsIdentity,note:document.querySelector('.recognitionReview')?.textContent.slice(0,100)}));
      const local=new DataTransfer();
      local.items.add(new File([JSON.stringify({format:'maa-recognition-v1',items:[{id:'30011',count:1}],operators:[]})],'review.json',{type:'application/json'}));
      reviewFile.files=local.files; reviewFile.dispatchEvent(new Event('change',{bubbles:true}));
      await until(()=>document.querySelector('[data-review-diff]'));
      const diff=document.querySelector('[data-review-diff]').textContent;
      if(!diff.includes('1 → 4') || diff.includes('30012')) throw Error('Review included unbased stock');
      await inspect('temporary recognition diff');
      click('[data-review-action="clear"]');
      if(document.querySelector('[data-review-diff]')) throw Error('Stale recognition diff');
      const oldOptions = UI_OPTIONS.by_client, oldCopy = copyTextToClipboard;
      const goal = {name:'模拟干员',role:'Caster',elite:1,skill_mastery:[0,2,0]};
      const beforeRemaining = profileEditVersion;
      let remainingText = "";
      state.profile.tasks.push({type:'OperProgress',enabled:false,params:{plans:[goal]}});
      try {
        UI_OPTIONS.by_client = {[activeClientType()]:{operators:[{name:'模拟干员',role:'Caster'}]}};
        copyTextToClipboard=async value=>{remainingText=value;return true};
        renderToolsView();
        click('.reviewRemaining > summary');
        click('[data-review-action="remaining"]');
        await until(()=>document.querySelector('[data-remaining-status]')?.textContent.includes('已复制'));
        const remainingGoals=JSON.parse(remainingText);
        if(remainingGoals.length!==1 || remainingGoals[0].elite || remainingGoals[0].skill_mastery.join(',')!=='0,2,0' ||
           goal.elite!==1 || beforeRemaining!==profileEditVersion) throw Error('Remaining plans copied incorrect goals');
        await inspect('remaining progression goals');
      } finally {
        state.profile.tasks.pop();UI_OPTIONS.by_client=oldOptions;copyTextToClipboard=oldCopy;renderToolsView();
      }
      click('.toolsContent [data-support-open]');
      await until(()=>!document.querySelector('#supportDownload').disabled);
      click('#supportClose');
      await until(()=>!supportPanel);
      if(document.querySelector('#supportJson pre').textContent || !document.activeElement.matches('[data-support-open]')) throw Error('Support retained data or lost focus');
      click('[data-routine="Award"] summary');
      click('[data-routine="Mall"] summary');
      const receipts = document.querySelector('.routineHistory');
      const stores = document.querySelector('.monthlyReceipts');
      if (!stores?.textContent.includes('绿票二层招聘许可') || /黄票|unexpected/.test(stores.textContent) ||
          stores.querySelector('img')) throw Error('Monthly receipt scope');
      for (const label of ['邮件：已进入流程','限时开采：未确认进入','已收到三星结算 · 2026-12-25','信用仍溢出',
                           '链失败 · 访友异常','访问好友失败，未收到完成节点','链已完成 · 访友异常',
                           '已收到访问完成节点 · 2026-12-23，同时收到访友错误，请核对']) {
        if (!receipts.textContent.includes(label)) throw Error('Missing receipt '+label);
      }
      if (receipts.querySelector('img') || receipts.textContent.includes('限时签到')) throw Error('Unexpected receipt');
      await inspect('routine receipts');
      click('.recruitHistory summary');
      if (!document.querySelector('.recruitHistory').textContent.includes('尝试点选')) throw Error('Missing selection receipt');
      if (!document.querySelector('.recruitHistory').textContent.includes('已发起标签刷新确认，核心报告尝试刷新 1 次'))
        throw Error('Recruit refresh attempt mistaken for a success');
      if (!document.querySelector('.recruitHistory').textContent.includes('刷新已达到上限（核心上限 3）')) throw Error('Missing recruit reason');
      await inspect('recruit receipts');
      click('.recruitHistory [data-rec-replay]');
      await until(()=>document.querySelector('[data-rc-results]')?.textContent.includes('潜能 4'));
      const savedTraining=TOOLS_STATE.yituliu;
      TOOLS_STATE.yituliu={version:'e'.repeat(32),synced_at:'2026-12-24T00:00:00Z',operators:[{id:'tester',potential:2}]};
      refreshRecruitResults();
      click('[data-rec-training]');
      if(!document.querySelector('[data-rc-results]').textContent.includes('潜能 2')) throw Error('Calc missed synced potential');
      click('[data-rec-training]');
      TOOLS_STATE.yituliu=savedTraining;
      refreshRecruitResults();
      if (!document.querySelector('[data-rc-tag]').checked || !document.querySelector('[data-rec-clear]')) throw Error('Recruit replay lost tag or shortlist');
      click('[data-rec-clear]');
      await inspect('recalculate by tags');
      click('[data-rc-action="clear"]');
      await until(()=>!RECRUIT_CALC.loading);
    }
    if (i===9) {
      await until(()=>document.querySelector('[data-rc-tag]'));
      click('[data-rc-tag]');
      await until(()=>document.querySelector('[data-rc-results]').textContent.includes('模拟干员'));
      click('[data-rc-action="clear"]');
      await until(()=>!RECRUIT_CALC.loading);
    }
  }
  click('#quickButton');click('[data-quick-action="records"]');
  await until(()=>TOOLS_STATE.tab===6 && document.querySelector('[data-run-action="json"]'));
  await inspect('quick history');
  click('#quickButton');click('[data-quick-action="search"]');
  const searchInput=document.querySelector('#settingsSearchDialog input');
  if (!searchInput || document.activeElement!==searchInput || state.currentView!=='settings') throw Error('Quick settings search');
  await inspect('search open');
  searchInput.value='ＡＤＢ 路径';searchInput.dispatchEvent(new Event('input',{bubbles:true}));
  if(document.querySelectorAll('#settingsSearchList [role="option"]').length!==1) throw Error('Search alias');
  shortcut(searchInput,'Enter');
  const adbPath=document.querySelector('[data-settings-field="adbPath"]');
  if(document.activeElement!==adbPath || adbPath.closest('.settingsFoldBody').hidden) throw Error('Search missed path');
  shortcut(adbPath,'/',{ctrlKey:true});
  if(quick.open) throw Error('Input shortcut stole focus');
  const adbBefore=adbPath.value;
  adbPath.value='unsent-private-draft';
  click('[data-settings-toggle="connection"]');
  if(adbPath.closest('.settingsFoldBody').hidden!==true || !adbPath.isConnected) throw Error('Fold redrew settings');
  click('[data-settings-search]');
  const search = document.querySelector('#settingsSearchDialog input');
  search.value='unsent-private-draft';search.dispatchEvent(new Event('input',{bubbles:true}));
  if(document.querySelector('#settingsSearchList').children.length) throw Error('Search indexed live values');
  search.value='adbPath';search.dispatchEvent(new Event('input',{bubbles:true}));
  click('#settingsSearchOption0');
  if(document.activeElement!==adbPath || adbPath.value!=='unsent-private-draft') throw Error('Search lost edit');
  adbPath.value=adbBefore;
  for (const key of ['timer','connection']) {
    click('#quickButton');click(`[data-quick-action="${key}"]`);
    if(!document.activeElement.matches(`[data-settings-toggle="${key}"][aria-expanded="true"]`)) throw Error('Quick section '+key);
  }
  click('#quickButton');click('[data-quick-action="support"]');
  if(!document.querySelector('#supportDialog').open) throw Error('Quick support');
  click('#supportClose');await until(()=>!supportPanel);
  const advancedToggle='[data-advanced-settings-toggle]';
  const advancedGroup=()=>[...document.querySelectorAll('[data-advanced-settings]')];
  if(SETTINGS_STATE.showAdvancedSettings) click(advancedToggle);
  if(advancedGroup().length!==6 || advancedGroup().some(el=>el.getClientRects().length)) throw Error('Hidden settings still visible');
  await inspect('settings basic navigation');
  click(advancedToggle);
  const draftLabel=document.querySelector('[data-profile-label]');
  const savedLabel=draftLabel.value;
  draftLabel.value='unsent local draft';
  click('[data-settings-nav="3"]');
  if (!document.activeElement.matches('[data-settings-toggle="performance"]')) throw Error('Advanced section lost its original index');
  await inspect('settings advanced navigation');
  click(advancedToggle);
  if (SETTINGS_SECTIONS[SETTINGS_STATE.selected].advanced || document.querySelector('[aria-current="location"][hidden]')) throw Error('Selected hidden section');
  click('[data-settings-search]');
  const advancedQuery=document.querySelector('#settingsSearchDialog input');
  advancedQuery.value='高级设置 OCR';
  advancedQuery.dispatchEvent(new Event('input',{bubbles:true}));
  click('#settingsSearchOption0');
  if(!document.activeElement.matches('[data-settings-toggle="performance"]') ||
     advancedGroup().some(el=>el.hidden) || document.querySelector(advancedToggle).getAttribute('aria-expanded')!=='true' ||
     !draftLabel.isConnected || draftLabel.value!=='unsent local draft') throw Error('Advanced search lost focus or draft');
  draftLabel.value=savedLabel;
  await inspect('settings advanced search reveal');
  for (const section of SETTINGS_SECTIONS) {
    const selector = `[data-settings-toggle="${section.key}"]`;
    if (SETTINGS_STATE.expanded[section.key]) click(selector);
    if (!SETTINGS_STATE.expanded[section.key]) click(selector);
    if (document.querySelector(selector)?.nextElementSibling?.hidden) throw Error('Fold is still hidden: ' + section.key);
    await inspect('settings-' + section.key);
    if (section.key==='background') {
      const root=document.documentElement, saved=JSON.stringify(state.profile);
      const field=key=>document.querySelector(`[data-settings-field="${key}"]`);
      function edit(key,value) {
        const el=field(key);
        el.value=value;
        for (const type of ["input","change"]) el.dispatchEvent(new Event(type,{bubbles:true}));
      }
      const before=SETTINGS_STATE.backgroundOpacity, color=SETTINGS_STATE.monetColor, theme=SETTINGS_STATE.uiTheme;
      const original=getComputedStyle(root).getPropertyValue("--blue");
      edit("monetMode","custom");
      edit("monetColor","#fff233");
      edit("backgroundOpacity","100");
      const opacityBox=document.querySelector('input[type="number"][data-settings-field="backgroundOpacity"]');
      if (root.dataset.monet!=="on" || $("monetManual").hidden || opacityBox.value!=="100" ||
          restoreSettingsState().monetColor!=="#fff233" || !$("monetStatus").textContent.includes("#FFF233"))
        throw Error("Custom background settings did not persist");
      for (const mode of ["light","dark"]) {
        edit("uiTheme",mode);
        const style=getComputedStyle(root), blue=style.getPropertyValue("--blue");
        if(!blue.includes("rgb(")||blue===original||root.dataset.theme!==mode) throw Error("Missing custom palette");
        await inspect("monet palette "+mode);
      }
      click('[data-settings-field="monetNeutral"]');
      if (root.style.getPropertyValue("--monet-tint")!=="0%") throw Error("Neutral surfaces did not apply");
      click('[data-settings-field="monetNeutral"]');
      opacityBox.value=String(before);
      opacityBox.dispatchEvent(new Event("change",{bubbles:true}));
      if (field("backgroundOpacity").value!==String(before)) throw Error("Slider did not follow number");
      edit("uiTheme",theme);
      edit("monetColor",color);
      edit("monetMode","auto");
      if (root.dataset.monet || !$("monetStatus").textContent.includes("请先启用")) throw Error("Missing source was retained");
      const canvas=document.createElement("canvas"), context=canvas.getContext("2d");
      context.fillStyle="#3366cc";context.fillRect(0,0,canvas.width,canvas.height);
      MaaMonet.apply({...SETTINGS_STATE, backgroundEnabled:true},true,"",canvas.toDataURL());
      await until(()=>MaaMonet.status().includes("#3366CC"));
      edit("monetMode","off");
      if (root.dataset.monet || root.style.getPropertyValue("--monet-ink") ||
          getComputedStyle(root).getPropertyValue("--blue")!==original || !$("monetOptions").hidden ||
          JSON.stringify(state.profile)!==saved) throw Error("Palette altered the existing profile or theme");
    }
  }
  const initialInference=SETTINGS_STATE.inference;
  click('[data-settings-action="detectDevices"]');
  await until(()=>document.querySelector('[data-ocr-index="1"]:enabled'));
  if(document.querySelector('[data-ocr-index="2"]')) throw Error('Software adapter presented as hardware');
  click('[data-ocr-index="1"]');
  click('[data-settings-action="checkOcr"]');
  await until(()=>document.querySelector('[data-ocr-report]'));
  const report=document.querySelector('[data-ocr-report]');
  if(!report.textContent.includes('已回退 CPU') || report.textContent.includes('自检通过') ||
     document.querySelector('.ocrDiagnostics img')) throw Error('Unsafe or false positive OCR report');
  report.querySelector('details').open=true;
  await inspect('OCR check with CPU fallback');
  {
    const previousCopy=copyTextToClipboard;
    const manual=report.querySelector('[data-ocr-manual]'), area=manual.querySelector('textarea');
    try {
      copyTextToClipboard=async()=>{throw Error('denied')};
      click('[data-settings-action="copyOcr"]');
      await until(()=>!manual.hidden);
      if(!area.readOnly || JSON.parse(area.value).config.device!==1 ||
         !area.value.includes('<img') || report.querySelector('img')) throw Error('OCR manual fallback');
      await inspect('OCR manual copy');
      const expected=area.value;
      copyTextToClipboard=async text=>text===expected;
      click('[data-settings-action="copyOcr"]');
      await until(()=>manual.hidden);
      if(area.value) throw Error('OCR copy retained old report');
    } finally { copyTextToClipboard=previousCopy; }
  }
  const rejected=document.querySelector('[data-ocr-index="1"]');
  if(!rejected.disabled || !rejected.textContent.includes('已回退 CPU')) throw Error('Failed candidate not identified');
  const gpuWarning=()=>document.querySelector('[data-ocr-warning]');
  const ocrCheck=()=>document.querySelector('[data-settings-action="checkOcr"]');
  const selectProbeValue=(name,value)=>{
    const field=document.querySelector('[data-settings-field="inference.'+name+'"]');
    field.value=value;field.dispatchEvent(new Event('change',{bubbles:true}));
  };
  selectProbeValue('device','0');
  if(!gpuWarning().hidden || ocrCheck().textContent.includes('复测') ||
     document.querySelector('[data-ocr-index="0"]').getAttribute('aria-pressed')!=='true') throw Error('Stale trial for a new index');
  selectProbeValue('device','1');
  if(gpuWarning().hidden || !gpuWarning().textContent.includes('已回退 CPU') ||
     !ocrCheck().textContent.includes('复测')) throw Error('Manual index bypassed known GPU result');
  let warnedGpu='';
  try {
    window.confirm=message=>{warnedGpu=message;return false;};
    click('[data-settings-action="saveInference"]');
  } finally { window.confirm=originalConfirm; }
  if(!warnedGpu.includes('WebGPU #1') || !warnedGpu.includes('已回退 CPU')) throw Error('Saved rejected device without review');
  await inspect('confirm failed GPU selection when entered manually');
  selectProbeValue('backend','auto');
  if(!gpuWarning().hidden) throw Error('Explicit WebGPU verdict incorrectly applied to automatic selection');
  click('[data-ocr-index="cpu"]');
  if(SETTINGS_STATE.inference.backend!=='cpu' || document.querySelector('[data-ocr-report]') ||
     !document.querySelector('[data-ocr-index="1"]').disabled) throw Error('Fallback not scoped');
  const indexField=document.querySelector('[data-settings-field="inference.device"]');
  indexField.value='2';indexField.dispatchEvent(new Event('change',{bubbles:true}));
  if(document.querySelector('[data-ocr-report]')) throw Error('Stale OCR result');
  SETTINGS_STATE.inference=initialInference;
  renderSettingsView();
  const changeReporting = (selector, value) => {
    const field=document.querySelector('#reportingDialog '+selector);
    field.value=value;field.dispatchEvent(new Event('change',{bubbles:true}));
  };
  const reportingBefore=JSON.stringify(state.profile), reportingTag=profileSession.tag;
  click('[data-reporting-open]');
  if (!document.querySelector('#reportingSave')?.disabled) throw Error('Reporting writes on open');
  changeReporting('#reportingScope','Recruit');
  changeReporting('[data-service="penguin"] [data-mode]','on');
  changeReporting('[data-service="penguin"] [data-id-mode]','replace');
  changeReporting('[data-service="penguin"] [data-id]','918273645');
  await inspect('reporting draft');
  try {
    window.confirm=message=>{if(message.includes('918273645')) throw Error('ID in confirmation');return false;};
    click('#reportingSave');
    if (JSON.stringify(state.profile)!==reportingBefore || profileSession.tag!==reportingTag) throw Error('Reporting cancel mutated profile');
    window.confirm=()=>true;
    click('#reportingSave');
    await until(()=>!document.querySelector('#reportingDialog').open && !document.querySelector('#reportingSave'));
    const recruit=state.profile.tasks.find(t=>t.type==='Recruit').params;
    if (recruit.report_to_penguin!==true || recruit.penguin_id!=='918273645' || profileSession.tag===reportingTag ||
        state.profile.tasks.some(t=>t.type==='Fight' && t.params.report_to_penguin)) throw Error('Reporting scope failed');
    click('[data-reporting-open]');
    if (document.querySelector('#reportingDialog').innerHTML.includes('918273645') ||
        JSON.stringify(localStorage).includes('918273645')) throw Error('Reporting ID disclosed');
    changeReporting('#reportingScope','Recruit');
    changeReporting('[data-service="penguin"] [data-mode]','off');
    changeReporting('[data-service="penguin"] [data-id-mode]','auto');
    click('#reportingSave');
    await until(()=>!document.querySelector('#reportingDialog').open);
    if (state.profile.tasks.find(t=>t.type==='Recruit').params.penguin_id!=='') throw Error('Reporting ID retained');
  } finally {window.confirm=originalConfirm;}
  for (const key of ['send_anomalies','send_dispatch','send_daily','send_advance','filter_history']) {
    const el=document.querySelector(`[data-settings-field="notification.${key}"]`);
    if(!el || el.checked) throw Error('Report delivery must be opt in');
  }
  click('[data-settings-action="previewHistory"]');
  await until(()=>document.querySelector('#notificationHistoryPreview').textContent.includes('预计附带 5 条'));
  await inspect('saved notification log filter preview');
  click('[data-settings-action="previewReport"]');
  if(document.querySelector('#notificationHistoryPreview').textContent) throw Error('Stale history preview');
  await until(()=>document.querySelector('#reportPreviewText').textContent.includes('2026-12-23'));
  if(document.querySelector('#reportPreviewText img') || !document.querySelector('#reportPreviewText').textContent.includes('不发送')) throw Error('Unsafe report preview');
  await inspect('read-only daily preview');
  click('[data-settings-toggle="notification"]');
  if(document.querySelector('#reportPreviewText').textContent) throw Error('Old report was retained');
  click('[data-settings-toggle="notification"]');
  window.confirm=()=>true;
  click('[data-settings-action="bindReports"]');
  window.confirm=originalConfirm;
  for (const key of ['send_anomalies','send_dispatch','send_daily','send_advance']) click(`[data-settings-field="notification.${key}"]`);
  {
    const setting = key => document.querySelector(`[data-settings-field="notification.quiet_${key}"]`);
    const edit = (key,value) => {
      const input = setting(key);
      if (input.disabled) throw Error('Quiet control unexpectedly disabled');
      input.value = value;
      input.dispatchEvent(new Event('input',{bubbles:true}));
      input.dispatchEvent(new Event('change',{bubbles:true}));
    };
    if (setting('mode').value !== 'adaptive' || !setting('after_minutes').disabled ||
        !setting('repeat_minutes').disabled || setting('repeat_minutes').value !== '0') throw Error('Old quiet defaults');
    edit('mode','fixed');
    edit('after_minutes','12');
    edit('repeat_minutes','7');
    edit('mode','off');
    if (!setting('after_minutes').disabled || !setting('repeat_minutes').disabled ||
        !SETTINGS_STATE.notification.send_anomalies) throw Error('Off must preserve anomalies');
    edit('mode','fixed');
    if (setting('after_minutes').value !== '12' || setting('repeat_minutes').value !== '7') throw Error('Quiet draft lost');
    await inspect('custom inactivity and repeat interval');
  }
  click('[data-settings-action="saveNotification"]');
  await until(()=>SETTINGS_STATE.notificationStatus==='已保存');
  if(reportBinding || !SETTINGS_STATE.notification.send_daily || SETTINGS_STATE.notification.enabled) throw Error('Report binding not saved');
  if(SETTINGS_STATE.notification.quiet_repeat_minutes !== 7 || SETTINGS_STATE.notification.quiet_mode !== 'fixed') throw Error('Quiet policy not saved');
  await inspect('bound reports with master disabled');
  await loadNotificationConfig(); // Restore the disabled fixture for the next viewport.
  if (!document.querySelector('[data-settings-action="coreRollback"]')?.disabled) throw Error('Missing or active rollback without backup');
  if (!document.querySelector('.settingsVersionColumn')?.textContent.includes(SETTINGS_STATE.webVersion)) throw Error('Web version missing');
  for(const [field, expected] of [['loaded','v6.23.3'],['reference','版本号不同'],['candidate','候选 v6.23.5'],['resource','HTTP 403'],['rollback','无有效']]) {
    if(!document.querySelector(`[data-version-review="${field}"]`)?.textContent.includes(expected)) throw Error('Missing version boundary '+field);
  }
  {
    const channel=document.querySelector('[data-web-channel]'),output=document.querySelector('[data-web-result]');
    const source=document.querySelector('[data-web-source]');
    const previous=JSON.stringify(SETTINGS_STATE.updateState), token=state.runnerStartToken;
    const choose=value=>{channel.value=value;channel.dispatchEvent(new Event('change',{bubbles:true}));};
    await until(()=>!!document.querySelector('.webPreflight summary'));
    if(source || document.querySelectorAll('.settingsUpdateGrid').length!==1 ||
       document.querySelectorAll('.settingsUpdates .settingsBadgeRow').length!==5 ||
       document.querySelectorAll('[data-update-progress]').length!==3) throw Error('Invalid automatic source or update layout');
    {
      const local=webUpdate.local, saved=SETTINGS_STATE.updateState, busy=SETTINGS_STATE.updateBusy;
      for(const kind of ['web','core','resource']){
        const progress={stage:'download',source:'Github',downloaded:1048576,total:kind==='resource'?null:4194304,speed:21504,elapsed:70};
        const fallbacks=kind==='resource' ? [{source:'GithubTree',reason:'http',http_status:403}] :
          [{source:'CNB',reason:'invalid_package'}, {source:'GHProxy',reason:'timeout'}];
        if(kind==='web') webUpdate.local={...local,phase:'downloading',progress,fallbacks};
        else {
          SETTINGS_STATE.updateBusy=kind;
          SETTINGS_STATE.updateState={[kind+'_action']:{state:'running',progress,fallbacks}};
        }
        refreshUpdateProgress(kind);
        const meter=document.querySelector('[data-update-progress="'+kind+'"] progress');
        const note=meter?.closest('[data-update-progress]')?.textContent;
        if (!note?.includes('换源原因') || !note.includes(kind==='resource'?'HTTP 403':'GH-Proxy（请求超时）')) throw Error('Missing fallback '+kind);
        if(!meter?.clientWidth || (kind==='resource' ? meter.hasAttribute('value') : meter.value!==25) ||
           !meter.parentElement.textContent.includes('21.0 KiB/s')) throw Error('Invalid live progress '+kind);
        await inspect('live progress '+kind);
        webUpdate.local=local;
        Object.assign(SETTINGS_STATE,{updateState:saved,updateBusy:busy});
        refreshUpdateProgress(kind);
        if(meter.isConnected) throw Error('Stale progress '+kind);
      }
    }
    const buttons=[...document.querySelectorAll('.updateActions button')];
    if(buttons.map(b=>b.textContent).join(',')!=='Web 更新,核心更新,资源更新' ||
       buttons.some(b=>!b.clientWidth) || !buttons[0].disabled ||
       document.querySelectorAll('[data-web-action="install"]').length!==1) throw Error('Missing update actions');
    if(!document.querySelector('.webVersionReview').open) click('.webVersionReview > summary');
    click('.webPreflight summary');
    if(!document.querySelector('[data-web-status]').textContent.includes('可手动检查版本') ||
       !document.querySelector('[data-web-status]').textContent.includes('主机时间') ||
       !document.querySelector('[data-web-action="save"]').disabled) throw Error('Missing Web preflight');
    await inspect('standalone update preflight');
    click('[data-update-history="read"]');
    await until(()=>!!document.querySelector('.updateHistory summary'));
    click('.updateHistory summary');
    const history=document.querySelector('.updateHistory');
    if(!history.textContent.includes('HTTP 502') || !history.textContent.includes('最近成功') ||
       history.textContent.includes('private')) throw Error('Bad update history projection');
    await inspect('sanitized update history');
    click('[data-update-history="close"]');
    if(!output.textContent.includes('尚未检查') || channel.value!=='stable') throw Error('Web release check ran without consent');
    try {
      window.confirm=()=>false;click('[data-web-check]');
      if(webReleases.request || webReleases.snapshot) throw Error('Cancelled Web release check accepted');
      window.confirm=msg=>msg.includes('api.github.com');click('[data-web-check]');
      await until(()=>!webReleases.request);
      if(!output.textContent.includes('未找到公开稳定版')) throw Error('Missing stable release state: '+output.textContent);
      await inspect('web release stable');
      choose('preview');click('[data-web-result] summary');
      if(!output.textContent.includes('有未提交改动') || !output.textContent.includes('不判断是否更新') ||
          !output.textContent.includes('已截断') || output.querySelector('img') || !output.querySelector('pre').textContent.includes('<img') ||
          output.querySelectorAll('a').length!==1 || output.querySelector('a').href!=='https://github.com/Opusfolio/MAA-WEB-CONTROL/releases/tag/v0.4.0-beta.1' ||
          output.querySelector('a').referrerPolicy!=='no-referrer') throw Error('Unsafe release details');
      await inspect('web release beta notes');
      choose('stable');
      if(output.querySelector('a,pre') || !channel.isConnected || JSON.stringify(SETTINGS_STATE.updateState)!==previous || token!==state.runnerStartToken)
        throw Error('Web check changed core or execution state');
      clearWebReleases();
    } finally {window.confirm=originalConfirm;}
  }
  {
    const saved = SETTINGS_STATE.updateState, source = SETTINGS_STATE.updateSource;
    try {
      SETTINGS_STATE.updateSource = 'Github';
      SETTINGS_STATE.updateState = {...saved, github_access:'rejected',
        resource_action:{stage_activity:{ok:true,source:'GithubManifest'},incremental_tasks:{ok:false}},
        core:{...saved.core,source:'GithubManifest',package_available:false}};
      renderSettingsView();
      const hint = document.querySelector('[data-core-github-access]');
      const candidate = document.querySelector('[data-version-review="candidate"]');
      if(!hint?.textContent.includes('更换令牌') || !candidate?.textContent.includes('GitHub 官方清单') ||
         !candidate.textContent.includes('Linux 安装包')) throw Error('Missing GitHub host status or Linux build warning');
      await inspect('host update credential and missing Linux package');
      if(!document.querySelector('[data-version-review="stage_activity"]')?.textContent.includes('GitHub 官方清单') ||
         !document.querySelector('[data-version-review="incremental_tasks"].err')?.textContent.includes('同步失败'))
        throw Error('Resource metadata did not distinguish success and partial failure');
      await inspect('resource metadata sources and partial failures');
    } finally {
      Object.assign(SETTINGS_STATE, {updateState:saved,updateSource:source});
      renderSettingsView();
    }
    if(document.querySelector('[data-core-github-access]')) throw Error('Stale host credential warning');
  }
  const support = document.querySelector('#supportDialog');
  click('#settingsViewRoot [data-support-open]');
  await until(()=>support.open && !support.querySelector('#supportDownload').disabled);
  click('#supportRefresh');
  await until(()=>!support.querySelector('#supportDownload').disabled);
  if(!support.querySelector('#supportSummary').textContent.includes(SETTINGS_STATE.webVersion) ||
     !support.querySelector('#supportSummary').textContent.includes('检查存储空间') ||
     JSON.parse(support.querySelector('#supportJson pre').textContent).events!==3) throw Error('Support preview mismatch');
  click('#supportJson summary');
  await inspect('support JSON');
  const downloads=[], originalSave=window.saveSupportBlob;
  try {
    window.saveSupportBlob=(blob,name)=>downloads.push({size:blob.size,name});
    click('#supportDownload');
    await until(()=>!support.querySelector('#supportRefresh').disabled);
    if(downloads.length!==1 || downloads[0].name!=='maa-support.zip' || !downloads[0].size) throw Error('Preview not downloaded');
    click('#supportJson summary');click('#supportBackup summary');click('#supportScopeRead');
    await until(()=>document.querySelector('#supportScope').textContent.includes('默认候选 5'));
    click('#supportDetailed summary');
    if(!support.querySelector('#supportLogs').disabled) throw Error('Detailed logs enabled by default');
    click('#supportConsent');
    window.confirm=()=>false;
    click('#supportLogs');
    if(downloads.length!==1 || !support.querySelector('#supportLogs').disabled || support.querySelector('#supportConsent').checked) throw Error('Consent carried over');
    await inspect('support scope and consent');
    for(const el of [support,support.querySelector('#supportBody')]) if(el.scrollWidth>el.clientWidth+2 || el.getBoundingClientRect().bottom>innerHeight+1) issues.push('Support overflow '+el.id);
  } finally { window.saveSupportBlob=originalSave;window.confirm=originalConfirm; }
  click('#supportClose');
  await until(()=>!supportPanel);
  const field = (selector,text) => {
    const el = document.querySelector(selector);
    el.value = text;
    el.dispatchEvent(new Event('input',{bubbles:true}));
  };
  const name = `import-${innerWidth}`;
  const label = `收菜 <img src="unexpected"> ${innerWidth}`;
  const oldTasks = JSON.stringify(state.profile.tasks);
  const oldTag = profileSession.tag;
  field('[data-profile-label]',label);
  click('[data-save-profile-label]');
  await until(()=>!profileSession.savingLabel && profileSession.tag!==oldTag);
  await inspect('profile label');
  if (JSON.stringify(state.profile.tasks)!==oldTasks || state.profile.name!=='offline' ||
      !document.querySelector('#windowTitleText').textContent.includes(label) ||
      document.querySelector('[data-settings-current-config]').value!=='offline' ||
      !document.querySelector('[data-settings-current-config] option:checked').textContent.includes(label)) throw Error('Display label changed identity or tasks');
  const source = JSON.stringify(state.profile), savedTag = profileSession.tag;
  const transfer = document.querySelector('#profileTransferDialog');
  const checkTransfer = () => {
    if (transfer.querySelector('img') || !transfer.textContent.includes('已过滤')) throw Error('Unsafe or missing template preview');
    for (const el of [transfer,transfer.querySelector('#profileTransferBody')]) {
      if (el.scrollWidth>el.clientWidth+1 || el.getBoundingClientRect().bottom>innerHeight+1) issues.push('Transfer overflow '+el.id);
    }
  };
  click('[data-profile-transfer="export"]');
  await until(()=>transfer.open && !transfer.querySelector('#profileTransferDownload')?.disabled);
  await inspect('template export');
  checkTransfer();
  let download;
  const downloadFn = window.downloadTextFile;
  try {
    window.downloadTextFile = (text,filename)=>{download={text,filename}};
    click('#profileTransferDownload');
  } finally { window.downloadTextFile=downloadFn; }
  if (download?.filename!=='maa-web-control-template.json' || download.text!==transfer.querySelector('pre').textContent ||
      download.text.includes('offline')) throw Error('Export mismatch');
  click('#profileTransferClose');
  if (transfer.childElementCount || !document.activeElement.matches('[data-profile-transfer="export"]')) throw Error('Export dialog not cleared');
  click('[data-profile-transfer="import"]');
  const dt = new DataTransfer();
  dt.items.add(new File([download.text],'test.json',{type:'application/json'}));
  const picker = transfer.querySelector('#profileTransferFile');
  picker.files = dt.files;
  picker.dispatchEvent(new Event('change',{bubbles:true}));
  field('#profileTransferName',name);
  const create = transfer.querySelector('#profileTransferCreate');
  if (!create.hidden || !create.disabled) throw Error('Creation enabled before preview');
  click('#profileTransferPreview');
  await until(()=>!create.disabled);
  field('#profileTransferDisplayName','假日收菜');
  if (!create.disabled || !create.hidden || transfer.querySelector('pre')) throw Error('Stale import accepted');
  click('#profileTransferPreview');
  await until(()=>!create.disabled);
  const detail=transfer.querySelector('details');
  if (detail.open || detail.querySelector('pre').textContent!==download.text) throw Error('Import template verification missing');
  click('#profileTransferResult summary');
  await inspect('template preview');
  checkTransfer();
  let importConfirm = 0;
  try {
    window.confirm=()=>++importConfirm>1;
    click('#profileTransferCreate');
    if (create.disabled || !transfer.open) throw Error('Cancelled import lost its preview');
    click('#profileTransferCreate');
    await until(()=>!transfer.open);
  } finally { window.confirm = originalConfirm; }
  await inspect('template created');
  if (importConfirm!==2 || transfer.childElementCount || !document.activeElement.matches('[data-profile-transfer="import"]') ||
      JSON.stringify(state.profile)!==source || savedTag!==profileSession.tag ||
      !document.querySelector(`[data-settings-current-config] option[value="${name}"]`)?.textContent.includes('假日收菜') ||
      document.querySelector('.configReplica img')) throw Error('Import changed current profile or retained file');
  if (!document.querySelector('.timerReplica')?.textContent.includes('2026-12-25 07:00') ||
      !document.querySelector('[data-dispatch-status="conflict"]') ||
      !document.querySelector('[data-dispatch-status="expired"]')) throw Error('Missing fixed date or dispatch statuses');
  const forecast = document.querySelector('#timerForecastDialog'), weekBody=document.querySelector('#timerForecastBody');
  const checkWeek = async name => {
    await inspect(name);
    if (forecast.querySelector('img') || forecast.textContent.includes('simulated-only')) throw Error('Unsafe scheduler forecast');
    for (const el of [forecast,weekBody]) {
      const box=el.getBoundingClientRect();
      if (el.scrollWidth>el.clientWidth+1 || box.bottom>innerHeight+1 || box.top<0) issues.push(name+' overflow '+el.id);
    }
  };
  const candidates=()=>forecast.querySelectorAll('[data-forecast-check]').length;
  click('[data-timer-forecast]');
  await until(()=>forecast.open && candidates()===8);
  if (!['主机时间','同分钟冲突 · 定时 3 优先','已有记录','未选择执行日','固定快照','强启'].every(s=>forecast.textContent.includes(s))) throw Error('Missing forecast decisions');
  await checkWeek('timer week');
  click('#timerForecastFilter');
  if (candidates()!==1 || forecast.querySelectorAll('.forecastDay').length!==2) throw Error('Lost same-minute group');
  const firstCheck='[data-forecast-check="1"]';
  click(firstCheck);
  await until(()=>forecast.querySelectorAll('.snapshotComparison section').length===2);
  if (!['游戏日 2026-12-24','游戏日 2026-12-25','跨区服换日','等待 60 秒','需要手动确认','模拟复刻连战'].every(s=>forecast.textContent.includes(s))) throw Error('Missing reset comparison');
  await checkWeek('timer game day');
  weekBody.scrollTop=weekBody.scrollHeight;
  click('#timerForecastBack');
  if (candidates()!==1 || !document.activeElement.matches(firstCheck)) throw Error('Lost forecast filter or focus');
  addLogItem({type:'scheduler.fire',message:'模拟定时到期'});
  if (candidates() || !forecast.textContent.includes('状态已变化') || document.activeElement.id!=='timerForecastRefresh') throw Error('Forecast ignored a scheduler event');
  click('#timerForecastRefresh');
  await until(()=>candidates()===8);
  renderSettingsView();
  await checkWeek('timer reloaded');
  click('#timerForecastClose');
  if (forecast.open || !document.activeElement.matches('[data-timer-forecast]') || candidates() || forecast.textContent.includes('offline')) throw Error('Stale timer forecast');
  const openTimer = '[data-timer-snapshot="1"]';
  click(openTimer);
  const sheet = document.querySelector('#timerSnapshotDialog');
  const canSync = () => sheet.open && !document.querySelector('#timerSnapshotSync')?.hidden &&
    !document.querySelector('#timerSnapshotSync')?.disabled && sheet.textContent.includes('模拟差异');
  await until(canSync);
  await inspect('timer snapshot');
  if (sheet.querySelector('img') || !sheet.textContent.includes('模拟候选')) throw Error('Unsafe or empty snapshot');
  for (const el of [sheet,document.querySelector('#timerSnapshotBody')]) {
    if (el.scrollWidth>el.clientWidth+1 || el.getBoundingClientRect().bottom>innerHeight+1) issues.push('Snapshot overflow '+el.id);
  }
  let timerConfirm = 0;
  try {
    window.confirm = () => ++timerConfirm > 1;
    click('#timerSnapshotSync');
    await frame();
    if (!canSync()) throw Error('Snapshot cancellation modified the draft');
    click('#timerSnapshotSync');
    await until(()=>!sheet.open);
    await inspect('updated snapshot');
    if (timerConfirm!==2 || document.activeElement!==document.querySelector(openTimer) ||
        document.querySelector('[data-timer-enabled="1"]').checked || !document.querySelector('[data-timer-config="1"]').disabled ||
        !document.querySelector('.timerReplica')?.textContent.includes('2026-12-25 07:00')) throw Error('Snapshot not safely applied');
  } finally { window.confirm=originalConfirm; }
  click('[data-view="basement"]');
  click('[data-task-select="3"]');
  const taskAction = action => {
    click('#taskMoreButton');
    const menu = document.querySelector('#taskContextMenu');
    if (!menu || menu.scrollWidth>menu.clientWidth+1 || menu.getBoundingClientRect().bottom>innerHeight+1)
      issues.push('Task menu overflow');
    click(`[data-task-context-action="${action}"]`);
    if (document.querySelector('#taskContextMenu')) throw Error('Task menu left open');
  };
  taskAction('copyTo');
  const copyDialog = document.querySelector('#taskCopyDialog');
  const selectCopyTarget = value => {
    const el = document.querySelector('#taskCopyTarget');
    el.value=value;
    el.dispatchEvent(new Event('change',{bubbles:true}));
  };
  const copyButton = document.querySelector('#taskCopyApply');
  if (!copyDialog.open || !copyButton.disabled) throw Error('Premature target approval');
  selectCopyTarget(name);
  click('#taskCopyPreview');
  await until(()=>!copyButton.disabled);
  await inspect('copy preview');
  if (copyDialog.querySelector('img') || !copyDialog.textContent.includes('保持停用')) throw Error('Unsafe target preview');
  for (const el of [copyDialog,document.querySelector('#taskCopyBody')]) {
    if (el.scrollWidth>el.clientWidth+1 || el.getBoundingClientRect().bottom>innerHeight+1) issues.push('Copy overflow '+el.id);
  }
  selectCopyTarget('');
  if (!copyButton.disabled || copyDialog.querySelector('#taskCopyPosition option')) throw Error('Missing copy invalidation');
  selectCopyTarget(name);
  click('#taskCopyPreview');
  await until(()=>!copyButton.disabled);
  const pos = document.querySelector('#taskCopyPosition');
  if (pos.value!=='2' || pos.options.length!==2 || pos.options[0].value!=='1') throw Error('Wakeup not protected');
  pos.value='1';
  let copyConfirm=0;
  try {
    window.confirm=()=>++copyConfirm>1;
    click('#taskCopyApply');
    if (!copyDialog.open || copyButton.disabled) throw Error('Cancelled copy lost review');
    click('#taskCopyApply');
    await until(()=>!copyDialog.open);
  } finally { window.confirm=originalConfirm; }
  if (copyConfirm!==2 || document.activeElement!==document.querySelector('#taskMoreButton') ||
      profileSession.tag!==savedTag || JSON.stringify(state.profile)!==source) throw Error('Copy changed source or switched profile');
  await inspect('copy completed');
  taskAction('invert');
  if (state.profile.tasks.some(t=>t.enabled!==(t.type!=='Roguelike'))) throw Error('Inverse changed Roguelike');
  taskAction('undoSelection');
  if (state.profile.tasks.some(t=>t.enabled)) throw Error('Failed selection undo');
  taskAction('copy');
  const local = state.profile.tasks[4];
  if (local.enabled || local.name!=='Fight (2)' || local.params===state.profile.tasks[3].params ||
      JSON.stringify(local.params)!==JSON.stringify(state.profile.tasks[3].params)) throw Error('Local copy changed parameters');
  taskAction('up');
  if (state.profile.tasks[3].id!==local.id) throw Error('Wrong task moved');
  taskAction('down');
  await inspect('local copy');
  try {
    window.confirm=()=>true;
    taskAction('delete');
    taskAction('undoDelete');
    if (state.profile.tasks[4].id!==local.id || state.selectedTask!==4) throw Error('Copy not restored');
    taskAction('delete');
    click('[data-task-select="3"]');
    taskAction('delete');
    if (!state.profile.hidden_builtins.includes('fight')) throw Error('Deleted built-in not hidden');
    taskAction('undoDelete');
  } finally { window.confirm=originalConfirm; }
  await flushProfileSave();
  if (state.profile.hidden_builtins.length || JSON.stringify(state.profile.tasks)!==oldTasks) throw Error('Task list not restored');
  await inspect('undo built-in');
  const tipPanel = document.querySelector('#stageTipsBlock');
  const stockVersionBefore = profileEditVersion;
  click('[data-stage-stock]');
  await until(()=>tipPanel.textContent.includes('隐藏库存'));
  if (tipPanel.querySelector('img') || !tipPanel.textContent.includes('库存 0') ||
      !tipPanel.textContent.includes('库存 1,234,567') || !tipPanel.textContent.includes('已知 2/4 种，折算 2,000') ||
      !tipPanel.textContent.includes('8/未知') || profileEditVersion!==stockVersionBefore) throw Error('Invalid stage stock preview');
  await inspect('today inventory tips');
  click('[data-stage-stock]');
  if (/8\/未知|折算|1,234,567/.test(tipPanel.textContent) || profileEditVersion!==stockVersionBefore) throw Error('Stage stock not dismissed');
  click('[data-task-select="0"]');
  click('[data-setting-mode="general"]');
  const beforeSwitch = JSON.stringify(state.profile);
  const account = () => document.querySelector('#paramAccount');
  const reveal = '[data-startup-account="reveal"]', clear = '[data-startup-account="clear"]';
  const setValue = (element, value) => {
    element.value=value;
    if (element.value!==value) throw Error('Missing option '+value);
    element.dispatchEvent(new Event('change',{bubbles:true}));
  };
  const fake = 'private-login-<img src="unexpected">';
  const wakeTouch=()=>document.querySelector('#paramTouchMode');
  {
    const input = document.querySelector('#paramAdbAddress'), original = input.value;
    const history = '[data-startup-history] ', rows = JSON.stringify(state.profile.tasks);
    const ready = () => !profileSession.pending && profileSession.savedVersion===profileEditVersion && toolsReady();
    setValue(input, 'lab.invalid：5556');
    await until(ready);
    if(input.value!=='lab.invalid:5556' || original===input.value || SETTINGS_STATE.adbAddress!==input.value ||
       state.profile.adb.address!==input.value || collectTaskForm()) throw Error('Startup address is not shared');
    click(history+'summary');
    await inspect('startup connection address history');
    if(!state.profile.adb_address_history.includes(original)) {
      // Explicitly deleted suggestions should stay deleted in the other editor.
      setValue(input, original);
      await until(ready);
      click(history+'[data-adb-choice="lab.invalid:5556"]:not([data-adb-remove])');
      await until(ready);
    }
    click(history+'[data-adb-choice="'+original+'"]:not([data-adb-remove])');
    await until(ready);
    click(history+'[data-adb-choice="lab.invalid:5556"][data-adb-remove]');
    await until(ready);
    if(input.value!==original || state.profile.adb.address!==original || state.profile.adb_address_history.includes('lab.invalid:5556') ||
       JSON.stringify(state.profile.tasks)!==rows || collectTaskForm()) throw Error('Startup history changed account or task defaults');
  }
  try {
    const savedProfile=JSON.stringify(state.profile), version=profileEditVersion;
    let warnings=0;
    window.confirm=msg=>{if(!msg.includes('ADB Input') || !msg.includes('滑动') || !msg.includes('暂停部署')) throw Error('Missing touch warning');warnings++;return false;};
    if (wakeTouch().options.length!==3 || wakeTouch().value!==TOUCH_MODES[0]) throw Error('Unexpected wakeup touch choices');
    setValue(wakeTouch(),TOUCH_MODES[2]);
    if(warnings!==1 || version!==profileEditVersion || wakeTouch().value!==TOUCH_MODES[0] ||
        JSON.stringify(state.profile)!==savedProfile) throw Error('Cancelled wakeup touch saved');
  } finally { window.confirm=originalConfirm; }
  if (account().type!=='password' || account().readOnly) throw Error('Login fragment not masked');
  if (document.querySelector('#start_game_enabled').checked) throw Error('Absent startup flag must reflect native default');
  setValue(account(),fake);
  const v = profileEditVersion;
  click(reveal);
  if (account().type!=='text' || account().value!==fake || document.querySelector(reveal).getAttribute('aria-pressed')!=='true' ||
      v!==profileEditVersion || Object.keys(state.profile.tasks[0].params).join(',')!=='account') throw Error('Reveal wrote unrelated settings');
  click('details.startupSwitchHelp summary');
  await inspect('switch help');
  click('[data-setting-mode="advanced"]');
  if (account() || document.querySelector('#taskEditor').textContent.includes('private-login-')) throw Error('Advanced mode leaked login');
  click('[data-setting-mode="general"]');
  if (account().type!=='password' || account().value!==fake || document.querySelector('#taskEditor img')) throw Error('Switch field lost masking or escaping');
  const server=document.querySelector('#paramClientType');
  setValue(server,'txwy');
  if (!document.querySelector('#auto_update_game').disabled || account().readOnly || state.profile.adb.client_type!=='txwy') throw Error('Traditional client gate');
  setValue(server,'YoStarKR');
  const krToggle = document.querySelector('#krSwitchEnabled');
  if (krToggle.checked || krToggle.disabled || account().readOnly || document.querySelector('#krSwitchRow').hidden ||
      !document.querySelector('#auto_update_game').disabled) throw Error('Korean switch must be opt-in');
  click('#krSwitchEnabled');
  if (!state.profile.tasks[0].params.kr_switch_enabled || account().type!=='password') throw Error('KR switch not enabled');
  await inspect('Korean switch opt-in');
  setValue(server,'YoStarJP');
  if (state.profile.tasks[0].params.kr_switch_enabled || !document.querySelector('#krSwitchRow').hidden) throw Error('Stale KR opt-in');
  if (!account().readOnly || account().value!==fake || state.profile.tasks[0].params.account!==fake) throw Error('Unsupported server lost login');
  await inspect('switch unsupported');
  let approvals=0;
  try {
    window.confirm=message=>{
      if (message.includes('private-login-')) throw Error('Secret in login confirmation');
      return ++approvals===2;
    };
    click(clear);
    if (state.profile.tasks[0].params.account!==fake) throw Error('Cancelled clear lost login');
    click(clear);
  } finally { window.confirm=originalConfirm; }
  if (approvals!==2 || account().value || account().type!=='password' || document.activeElement!==account() ||
      state.profile.tasks[0].params.account!=='' || JSON.stringify(state.logs).includes('private-login-')) throw Error('Clear failed or fragment exposed');
  await inspect('switch cleared');
  cancelProfileTimers();
  if (profileSession.pending) await profileSession.pending;
  state.profile=JSON.parse(beforeSwitch);
  syncSettingsFromProfile();renderEditor();
  await flushProfileSave();
  click('[data-task-select="3"]');
  const selectedFight = () => state.profile.tasks[3].params;
  if (document.querySelector('[name="paramStagePlan"] option[value="CE-6"]')) throw Error('Legacy stage filter');
  const primaryStage = () => document.querySelector('[name="paramStagePlan"]');
  const originalStage = primaryStage().value;
  const nonStageFields = () => JSON.stringify(Object.entries(selectedFight()).filter(([k]) => !['stage','stage_plan'].includes(k)));
  const beforeStage = nonStageFields();
  const calendar = activeClientOptions() || UI_OPTIONS;
  calendar.stages.push({value:'LS-AUTO',label:'经验 · 最高可代理关'});
  renderEditor();
  setValue(primaryStage(), 'LS-AUTO');
  if (nonStageFields() !== beforeStage || selectedFight().stage_plan[0] !== 'LS-AUTO' ||
      !document.querySelector('.fightStageAdvice')?.textContent.includes('从高到低')) throw Error('Auto stage selection');
  await inspect('automatic supply navigation');
  setValue(primaryStage(), originalStage);
  calendar.stages.pop();
  renderEditor();
  if (selectedFight().stage_plan[0] !== (originalStage === 'CurrentStage' ? '' : originalStage) ||
      primaryStage().value !== originalStage || nonStageFields() !== beforeStage) throw Error('Auto stage did not revert');
  click('[data-setting-mode="advanced"]');
  click('#hide_series');
  click('#hide_unavailable_stage');
  click('[data-setting-mode="general"]');
  if (document.querySelector('#paramSeries') || selectedFight().series!==1) throw Error('Hidden series changed');
  click('[data-stage-action="add"]');
  if (!document.querySelector('#fightStageDraft option[value="CE-6"]')?.textContent.includes('今日未开放')) throw Error('Closed stage missing');
  click('[data-stage-action="cancel"]');
  click('[data-setting-mode="advanced"]');
  click('#use_activity_expire');
  click('[data-fight-preview]');
  await until(()=>document.querySelector('#fightPlanResult')?.textContent.includes('临期药 7 天'));
  const expiryHint = () => document.querySelector('#taskEditor [data-activity-expiry]');
  if (expiryHint().hidden || expiryHint().querySelector('img') || !expiryHint().textContent.includes('模拟活动<img>') ||
      !expiryHint().textContent.includes('剩余不足 1 天')) throw Error('Missing or unsafe activity preview');
  await inspect('advanced fight expiry');
  click('#fightFollow1');
  const following = () => document.querySelector('#fightWeek1');
  if (selectedFight().weekly_plan[1]!=='@regular' || !following().readOnly ||
      !document.querySelector('#fightDay1').checked || selectedFight().weekly_plan[0][0]!=='1-7')
    throw Error('Weekday did not follow the regular plan');
  await inspect('weekly stage link');
  const copied = following().value;
  click('#fightFollow1');
  if (following().readOnly || !Array.isArray(selectedFight().weekly_plan[1]) || !selectedFight().weekly_plan[1].length ||
      following().value!==copied) throw Error('Identical text prevented switching to fixed stages');
  click('#fightFollow1');
  if (!following().readOnly || selectedFight().weekly_plan[1]!=='@regular') throw Error('Failed to relink fixed stages');
  click('#fightDay1');
  if (following().readOnly || selectedFight().weekly_plan[1].length || !Array.isArray(selectedFight().weekly_plan[1]))
    throw Error('Unchecking a linked day did not skip it');
  click('#hide_series');
  click('#hide_unavailable_stage');
  click('[data-setting-mode="general"]');
  if (document.querySelector('#paramSeries')?.value!=='1' || selectedFight().stage!=='') throw Error('Fight display preferences changed the plan');
  await flushProfileSave();
  const originalFight = JSON.stringify(selectedFight());
  click('[data-fight-preview]');
  const projection = () => document.querySelector('#fightPlanResult');
  await until(()=>projection().textContent.includes('周日 · 跳过'));
  if (!projection().textContent.includes('临期药 7 天') || !projection().textContent.includes('不受普通药剂数量限制')) throw Error('Missing effective medicine limit');
  if (projection().querySelector('img') || !projection().textContent.includes('周一 · 1-7') ||
      JSON.stringify(selectedFight())!==originalFight) throw Error('Unsafe stage projection');
  await inspect('fight stage projection');
  const readGap='[data-fight-stock="read"]', fillGap='[data-fight-stock="apply"]';
  click('.fightStock summary');
  setValue(document.querySelector('[data-stock-total]'),'50');
  click(readGap);
  await until(()=>!document.querySelector(fillGap).hidden);
  if (JSON.stringify(selectedFight())!==originalFight || !document.querySelector(fillGap).textContent.includes('19')) throw Error('Gap preview mutated profile');
  await inspect('stock read only');
  click(fillGap);
  await until(()=>selectedFight().drops['30011']===19);
  if (Object.hasOwn(selectedFight(),'times') || !selectedFight().use_drops) throw Error('Stock conversion rewrote legacy settings');
  setValue(document.querySelector('#paramTimes'),'7');
  if (projection().textContent) throw Error('Stale stage projection');
  click('#has_times_limited');
  setValue(document.querySelector('#paramSeries'),'3');
  await inspect('fight remainder');
  click('[data-fight-series="down"]');
  if (selectedFight().times!==6 || selectedFight().series!==3) throw Error('Fight series floor');
  setValue(document.querySelector('#paramTimes'),'2');
  if (document.querySelector('[data-fight-series="down"]')) throw Error('Offered a zero count');
  click('[data-fight-series="auto"]');
  if (selectedFight().series!==0 || selectedFight().times!==2) throw Error('Fight series auto');
  const stageAction = (action, index) => `[data-stage-action="${action}"]`+(index===undefined?'':`[data-stage-index="${index}"]`);
  click(stageAction('add'));
  const draft=document.querySelector('#fightStageDraft');
  setValue(draft,'1-7');
  await inspect('stage draft');
  click(stageAction('confirm'));
  click(stageAction('first',1));
  if (selectedFight().stage!=='1-7' || selectedFight().weekly_plan[0][0]!=='1-7') throw Error('Reorder lost primary stage or week');
  click(stageAction('down',0));
  click(stageAction('up',1));
  click(stageAction('remove',1));
  click('[data-setting-mode="advanced"]');
  click('#use_activity_expire');
  click('#weekly_schedule');
  click('[data-setting-mode="general"]');
  const beforeBudget=JSON.stringify(selectedFight());
  click('#manualQueueButton');
  manualField(fight+'[data-manual-field="enabled"]','run');
  click(fight+'summary');click(fight+'.manualBudget summary');
  manualField(fight+'[data-manual-field="available"]','15');manualField(fight+'[data-manual-field="cost"]','6');
  if(!manual.querySelector(fight+'[data-budget-hint]').textContent.includes('需 12 理智，余 3')) throw Error('Unexpected manual budget: '+manual.querySelector(fight+'[data-budget-hint]').textContent);
  click(fight+'[data-budget-apply]');
  if(manual.querySelector(fight+'[data-manual-field="times"]').value!=='2'||!manual.querySelector(fight+'[data-manual-field="natural"]').checked ||
     !manual.querySelector(fight+'[data-manual-field="stone"]').disabled || JSON.stringify(selectedFight())!==beforeBudget) throw Error('Manual budget changed saved profile');
  await inspect('manual natural budget');
  if(manual.querySelector('#manualBody').scrollWidth>manual.querySelector('#manualBody').clientWidth+1) issues.push('Budget overflow');
  try { window.confirm=()=>true;click('#manualReset'); } finally { window.confirm=originalConfirm; }
  click('#manualClose');
  click('[data-setting-mode="advanced"]');click('#weekly_schedule');click('[data-setting-mode="general"]');
  click(stageAction('fallback'));
  click(stageAction('fallback'));
  if (JSON.stringify(selectedFight().stage_plan)!=='["1-7",""]') throw Error('Stage fallback was duplicated');
  await inspect('stage candidates');
  selectedFight().stage_plan[1]='XX-8';
  renderEditor();
  await inspect('expired activity');
  try {
    window.confirm=()=>false;
    click('[data-expired-stage="1"]');
    if (selectedFight().stage_plan[1]!=='XX-8') throw Error('Expired stage changed without consent');
    window.confirm=()=>true;
    click('[data-expired-stage="1"]');
    if (JSON.stringify(selectedFight().stage_plan)!=='["1-7",""]' || !selectedFight().weekly_schedule) throw Error('Reset changed plan');
  } finally { window.confirm=originalConfirm; }
  const leftover={id:'remaining-sanity',type:'Fight',name:'剩余理智',enabled:false,params:{stage:'1-7'}};
  state.profile.tasks.push(leftover);
  renderTasks();
  click('[data-setting-mode="advanced"]');
  const beforeRemaining=JSON.stringify(state.profile);
  click('[data-remaining-id="remaining-sanity"]');
  if (selectedTask()!==leftover || state.settingMode!=='general' || JSON.stringify(state.profile)!==beforeRemaining)
    throw Error('Navigation changed the remaining-sanity task');
  await inspect('remaining sanity navigation');
  state.profile.tasks.pop();
  renderTasks();
  click('[data-task-select="1"]');
  click('[data-setting-mode="general"]');
  if (document.querySelector('#recruitZeroWarning').hidden) throw Error('Old zero count hidden');
  click('#auto_expedited');
  if (document.querySelector('#recruitExpediteWarning').hidden) throw Error('No expedite warning');
  click('#auto_expedited');
  click('[data-setting-mode="advanced"]');
  if (!document.querySelector('#confirm_6').disabled || !document.querySelector('#paramPermitReserve').disabled) throw Error('Recruit advanced initial state');
  click('#confirm_3');
  click('#confirm_4');
  if (!document.querySelector('#select_4').checked || document.querySelector('#select_3').checked) throw Error('Implicit star selection lost');
  setValue(document.querySelector('#paramPermitReserve'),'9');
  setValue(document.querySelector('#time4'),'530');
  click('#recruitFirstPicker summary');
  click('[data-recruit-action="first"][data-tag="治疗"]');
  click('#recruitPreservePicker summary');
  click('[data-recruit-action="preserve"][data-tag="治疗"]');
  const hr = state.profile.tasks[1].params;
  if (hr.time4!=='08:50' || hr.extra_tags!=='治疗' || hr.preserve_tags.join(',')!=='支援机械,治疗' || hr.level3_recruitment_permit_reserve!==9) throw Error('Recruit tag, reserve or timer mismatch');
  await inspect('recruit quick picks');
  click('[data-recruit-action="clear-first"]');
  click('#confirm_3');
  if (state.profile.tasks[1].params.extra_tags || !document.querySelector('#paramPermitReserve').disabled || document.querySelector('#paramPermitReserve').value!=='9') throw Error('Disabled permit count lost');
  await inspect('recruit disabled values');
  click('[data-task-select="2"]');
  click('[data-setting-mode="general"]');
  const base = () => state.profile.tasks[2].params;
  setValue(document.querySelector('#paramMood'),'1');
  setValue(document.querySelector('#paramInfrastMode'),'自定义基建配置');
  if (!document.querySelector('#paramDrone').disabled || base().mood!==1) throw Error('Wrong custom options');
  click('[data-facility-action="all"]');
  click('[data-facility-action="none"]');
  click('[id="facility-制造站"]');
  click('[id="facility-宿舍"]');
  click('[data-facility-name="宿舍"][data-facility-action="up"]');
  if (base().facilities.join()!=='宿舍,制造站') throw Error('Manual order lost');
  await inspect('shift order');
  click('[data-setting-mode="advanced"]');
  setValue(document.querySelector('#paramInfrastFilename'),'shift.json');
  setValue(document.querySelector('#paramInfrastPlanMode'),'period');
  if (!document.querySelector('#paramInfrastPlanIndex').disabled) throw Error('Enabled period index');
  setValue(document.querySelector('#paramInfrastPlanMode'),'rotate');
  await flushProfileSave();
  await inspect('shift settings');
  const beforeImport = JSON.stringify(base()), beforeVersion = profileEditVersion;
  const upload = '[data-shift-action="import"]', shifts = document.querySelector('#infrastDialog');
  const supply = () => {
    const file = document.querySelector('#shiftFile'), dt = new DataTransfer();
    dt.items.add(new File([JSON.stringify({plans:[{rooms:{}}],author:'hidden'})], 'shifts.json'));
    file.files = dt.files;
    file.dispatchEvent(new Event('change',{bubbles:true}));
  };
  for (const file of [new File(['text'],'bad.txt'), new File([], 'empty.json'),
                      new File([new Uint8Array([255])],'bad.json'),new File(['x'.repeat(131073)],'huge.json')]) {
    const rejected = await readInfrastFile(file).then(()=>false,()=>true);
    if (!rejected) throw Error('Invalid shift file accepted');
  }
  // Finish a slow file read after closing and reopening. The stale dialog must
  // neither send its document nor enable the new Apply button.
  click(upload);
  supply();
  let resume;
  const slowFile = document.querySelector('#shiftFile').files[0];
  slowFile.arrayBuffer = () => new Promise(resolve=>{resume=resolve;});
  click('#shiftCheck');
  if (!resume) throw Error('Expected a pending read');
  click('#shiftClose');
  click(upload);
  resume(new TextEncoder().encode('stale').buffer);
  await frame();
  if (shifts.querySelector('.shiftPlan') || !document.querySelector('#shiftApply').disabled) throw Error('Reused stale import');
  supply();
  click('#shiftCheck');
  await until(()=>shifts.querySelector('.shiftPlan'));
  click('.shiftPlan[open] .infrastRoomFacility summary');
  if (shifts.querySelector('img') || !shifts.textContent.includes('重叠：') || !shifts.textContent.includes('05:00–08:00') || !shifts.textContent.includes('第 2 班')) throw Error('Unsafe or incomplete duty preview');
  for (const text of ['单班覆盖 1200 分钟','空档 180 分钟','重叠 60 分钟','1 班请核对人员','至少还差 1 名','主名单跨房重复：甲','候选或编组可能共用：<img']) {
    if (!shifts.textContent.includes(text)) throw Error('Incomplete shift check: '+text);
  }
  if (shifts.querySelectorAll('.shiftCoverage svg rect').length!==5 || shifts.querySelectorAll('[data-shift-issue]').length!==3 ||
      shifts.querySelector('[data-shift-go="dormitory:1"]')) throw Error('Skipped room, gap or candidate counted incorrectly');
  for (const el of [shifts,shifts.querySelector('#shiftBody')]) {
    if (el.scrollWidth>el.clientWidth+1 || el.getBoundingClientRect().bottom>innerHeight+1) issues.push('Shift overflow '+el.id);
  }
  await inspect('shift import draft');
  click('[data-shift-issue="shortage"] [data-shift-go="manufacture:0"]');
  if(!document.activeElement.matches('.shiftPlan[open] .infrastRoomFacility[open] [data-shift-room="manufacture:0"]') ||
     !document.activeElement.textContent.includes('甲') || JSON.stringify(base())!==beforeImport || profileEditVersion!==beforeVersion) throw Error('Shift room navigation changed the profile or lost focus');
  await inspect('shift conflict room');
  setValue(document.querySelector('#shiftTime'),'21:15');
  if (!document.querySelector('#shiftApply').disabled || shifts.querySelector('.shiftPlan')) throw Error('Stale plan after time change');
  click('#shiftCheck');
  await until(()=>shifts.textContent.includes('21:15'));
  click('#shiftClose');
  if (JSON.stringify(base())!==beforeImport || profileEditVersion!==beforeVersion || shifts.textContent) throw Error('Preview mutated draft');
  const draftTab = tab=>click(`[data-draft-tab="${tab}"]`);
  const draftAction = name=>click(`[data-draft-action="${name}"]`);
  const draftField = name=>shifts.querySelector(`[data-draft-field="${name}"]`);
  const draftPick = (key,id)=>setValue(shifts.querySelector(`[data-draft-nav="${key}"]`),id);
  const draftSet = (name,value)=>setValue(draftField(name),value);
  try {
    window.confirm=()=>true;
    click('[data-shift-action="new"]');
    if (!shifts.open || !document.querySelector('#shiftApply').disabled || !draftField('name')) throw Error('Missing empty shift draft');
    draftSet('name','新班');draftAction('addPeriod');draftSet('start','00:00');draftSet('end','24:00');
    await inspect('new shift period');
    draftAction('copy');draftAction('earlier');draftAction('later');draftAction('remove');
    draftTab('groups');draftAction('addGroup');draftSet('groupName','一组');draftSet('members','甲\n乙');
    await inspect('new shift group');
    draftTab('rooms');draftPick('key','manufacture');draftAction('addRoom');
    click('[data-draft-field="use_operator_groups"]');draftSet('operators','一组');draftSet('candidates','甲，乙\n丙');
    draftSet('product','Pure Gold');
    await inspect('new shift room');
    draftTab('actions');
    if(draftField('drones').checked || draftField('Fiammetta').checked) throw Error('New draft enabled spending');
    click('[data-draft-field="drones"]');draftSet('droneRoom','manufacture');draftSet('droneIndex','1');draftSet('droneOrder','post');
    await inspect('new shift extra actions');
    draftTab('rooms');draftAction('popRoom');
    if(!shifts.querySelector('#shiftDraftError').textContent.includes('无人机目标')) throw Error('Deleted drone target');
    click('#shiftCheck');await until(()=>shifts.querySelector('.shiftPlan'));
    if(document.querySelector('#shiftApply').disabled || !shifts.textContent.includes('单班覆盖 1440 分钟')) throw Error('Missing draft review');
    const shiftDownloads=[],downloadShift=window.downloadTextFile;
    try {
      window.downloadTextFile=(text,name)=>shiftDownloads.push([JSON.parse(text),name]);
      window.confirm=()=>false;click('#shiftDownload');
      window.confirm=()=>true;click('#shiftDownload');
    } finally { window.downloadTextFile=downloadShift; }
    if(shiftDownloads.length!==1 || shiftDownloads[0][1]!=='infrast-private.json' || Object.keys(shiftDownloads[0][0]).join()!=='plans' ||
       shiftDownloads[0][0].plans[0].name!=='新班') throw Error('Wrong draft download');
    draftTab('period');draftField('name').value='已变更';draftField('name').dispatchEvent(new Event('input',{bubbles:true}));
    if(!document.querySelector('#shiftApply').disabled || !document.querySelector('#shiftDownload').hidden || shifts.querySelector('.shiftPlan')) throw Error('Old draft preview survived input');
    window.confirm=()=>false;click('#shiftClose');
    if(!shifts.open || draftField('name').value!=='已变更') throw Error('Draft discarded on cancel');
    window.confirm=()=>true;click('#shiftClose');
    if(shifts.open || shifts.textContent || JSON.stringify(base())!==beforeImport || profileEditVersion!==beforeVersion) throw Error('Scratch editing wrote to task');
  } finally { window.confirm=originalConfirm; }
  click(upload);
  supply();
  click('#shiftCheck');
  await until(()=>shifts.querySelector('.shiftPlan'));
  try {
    window.confirm=()=>false;
    click('#shiftApply');
    if (!shifts.open || JSON.stringify(base())!==beforeImport) throw Error('Cancelled shift import applied');
    window.confirm=()=>true;
    click('#shiftApply');
    if (base().inline_plan?.plans.length!==2 || base().filename || base().plan_mode!=='rotate' || document.querySelector('#paramInfrastFilename') || JSON.stringify(base()).includes('hidden')) throw Error('Wrong imported fields');
    await flushProfileSave();
    click('[data-shift-action="preview"]');
    await until(()=>shifts.querySelector('.shiftPlan'));
    if(!shifts.querySelector('[data-shift-issue="shortage"]') || document.querySelector('#shiftApply') || JSON.stringify(base()).includes('shift-issue')) throw Error('Saved preview changed the imported format');
    await inspect('saved duty preview');
    const beforeEdit=JSON.stringify(base()), editVersion=profileEditVersion;
    click('#shiftEdit');
    if(!document.querySelector('#shiftApply').disabled || shifts.querySelector('.shiftPlan') || shifts.querySelector('img')) throw Error('Edit reused saved preview');
    draftSet('name','副本 <img src="unexpected">');draftTab('rooms');draftSet('operators','丁');
    draftPick('key','manufacture');draftPick('room','1');
    if (!draftField('use_operator_groups').checked || draftField('operators').value!=='后备组') throw Error('Saved room lost');
    draftTab('groups');
    if(shifts.querySelector('img') || !draftField('members').value.includes('<img')) throw Error('Unsafe group editing');
    click('#shiftCheck');await until(()=>shifts.querySelector('.shiftPlan'));
    if(shifts.querySelector('[data-shift-issue="shortage"]') || !shifts.querySelector('[data-shift-issue="possible"]')) throw Error('Conflict not recomputed');
    await inspect('edited shift projection');
    click('[data-shift-issue="possible"] [data-shift-go="manufacture:2"]');
    click('.shiftPlan[open] [data-edit-room="manufacture:2"]');
    if(!document.activeElement.matches('[data-draft-nav="room"]') || document.activeElement.value!=='2' ||
       draftField('candidates').value!=='丙\n<img src="unexpected">' || document.querySelector('#shiftApply').disabled) throw Error('Edit room jump changed reviewed draft');
    await inspect('edit conflicted room');
    window.confirm=()=>false;click('#shiftApply');
    if(!shifts.open || JSON.stringify(base())!==beforeEdit || profileEditVersion!==editVersion) throw Error('Cancelled draft applied');
    window.confirm=()=>true;click('#shiftApply');
    if(base().inline_plan.plans[0].rooms.dormitory[0].operators.join()!=='丁' || base().plan_mode!=='rotate' || profileEditVersion!==editVersion+1) throw Error('Edited plan not applied exactly once');
    await flushProfileSave();
    if(shifts.open || shifts.textContent || dismissInfrastSchedule) throw Error('Private roster still present after invalidation');
    click('[data-shift-action="remove"]');
    if (Object.hasOwn(base(),'inline_plan') || !document.querySelector('#paramInfrastFilename')) throw Error('Missing resource picker');
  } finally { window.confirm=originalConfirm; }
  click('[data-task-select="4"]');
  click('[data-setting-mode="general"]');
  const mall = () => state.profile.tasks[4].params;
  if (!document.querySelector('#credit_fight_once').disabled || !document.querySelector('#shopping').checked) throw Error('Legacy Mall default');
  click('#credit_fight');
  click('#credit_fight_once');
  click('#paramVisitOnce');
  if (!mall().credit_fight_once || !mall().visit_friends_once) throw Error('Daily flag not saved');
  click('#shopping');
  await inspect('mall collect only');
  click('[data-setting-mode="advanced"]');
  if (!document.querySelector('#paramBuyFirst').disabled) throw Error('Disabled shopping must preserve fields');
  setValue(document.querySelector('#paramMallFormation'),'4');
  click('[data-setting-mode="general"]');
  click('#shopping');
  click('[data-setting-mode="advanced"]');
  setValue(document.querySelector('#paramBlacklist'),'家具;家具');
  setValue(document.querySelector('#paramBuyFirst'),'家具零件；讯使;招聘许可，招聘许可;<img src="unexpected">');
  click('#exclude_operators');
  click('#overflow_blacklist');
  click('#stop_if_low');
  click('#discount_only');
  await inspect('mall three phases');
  if (document.querySelector('#taskEditor img') || mall().formation_index!==4 || mall().blacklist.length!==2) throw Error('Mall display altered settings');
  click('[data-mall-action="dedupe-blacklist"]');
  click('[data-mall-action="dedupe-first"]');
  click('[data-mall-action="remove-conflicts"]');
  if (mall().blacklist.join()!=='家具' || mall().buy_first.join(';')!=='招聘许可;<img src="unexpected">') throw Error('Wrong mall trim');
  await inspect('mall list edits');
  click('[data-task-select="5"]');
  const award = () => state.profile.tasks[5].params;
  award().red_ticket_module_data_block=true;
  renderEditor();
  if (!document.querySelector('#awardInvalidWarning').textContent.includes('红票')) throw Error('Missing exchange warning');
  await inspect('monthly exchange warning');
  click('#awardClearExchanges');
  if (award().red_ticket_module_data_block!==false || document.querySelector('#awardClearExchanges')) throw Error('Exchange not cleared');
  const previousAwardOptions = UI_OPTIONS.award;
  UI_OPTIONS.award = {monthly_stores:['green','yellow','red']};
  renderEditor();
  click('.awardMonthly summary');
  for (const key of Object.keys(AWARD_EXCHANGES)) {
    click('#'+key);
    if (award()[key]!==true) throw Error('Monthly selection not saved '+key);
  }
  if (!document.querySelector('#awardSummary').textContent.includes('月度兑换 6 项')) throw Error('Monthly count');
  await inspect('monthly store choices');
  click('#awardClearExchanges');
  if (Object.keys(AWARD_EXCHANGES).some(key=>award()[key])) throw Error('Monthly selections not cleared');
  const receiptHtml=renderRoutineHistory([{kind:'Award',day:'2026-12-31',status:'completed',
    steps:['yellow_ticket_headhunting_permit','red_ticket_module_data_block'],seen:['red_ticket_module_data_block'],
    incomplete:{yellow:'underfunded'}}]);
  for (const note of ['月度兑换待核实','红票模组数据块','已收到商店完成回执','凭证不足']) {
    if (!receiptHtml.includes(note)) throw Error('Missing monthly evidence '+note);
  }
  UI_OPTIONS.award=previousAwardOptions;
  renderEditor();
  const originalPrompt = window.prompt, oldVersion=profileEditVersion;
  try {
    window.prompt=()=>null;
    click('#free_gacha');
    if (profileEditVersion!==oldVersion || award().free_gacha || document.querySelector('#free_gacha').checked) throw Error('Cancelled award edit wrote data');
    window.prompt=()=> '开启单抽';
    click('#free_gacha');
    if (!award().free_gacha || document.querySelector('#awardGachaWarning').hidden) throw Error('No award risk notice');
    for (const id of ['mail','orundum','limited_orundum','monthly_card','signinevent']) click('#'+id);
    if (!document.querySelector('#awardSummary').textContent.includes('7 / 7')) throw Error('Reward options incomplete');
    await inspect('award all');
    click('#awardCancelGacha');
    if (award().free_gacha || !award().mail) throw Error('Cancel gacha changed unrelated options');
    click('#awardDailyOnly');
    click('#daily');
    if (document.querySelector('#awardEmptyWarning').hidden) throw Error('Missing all-off warning');
    await inspect('award empty');
    click('#awardDailyOnly');
  } finally { window.prompt=originalPrompt; }
  click('[data-task-select="6"]');
  click('[data-setting-mode="general"]');
  const rg = () => state.profile.tasks[6].params;
  if (document.querySelector('#investment_enabled').checked || document.querySelector('#paramRoguelikeStarts').value!=='1') throw Error('Legacy roguelike defaults');
  click('[data-rogue-action="starts-5"]');
  click('#investment_enabled');
  setValue(document.querySelector('#paramRoguelikeInvestCount'),'6');
  const rogueStartup = state.profile.tasks.find(t=>t.type==='StartUp').params;
  const priorRogueClient = rogueStartup.client_type;
  rogueStartup.client_type = 'YoStarKR';
  setValue(document.querySelector('#paramRoguelikeTheme'),'黑流树海');
  if (document.querySelector('#kr_blackflow_enabled').checked || rg().kr_blackflow_enabled) throw Error('KR opt-in default');
  click('#kr_blackflow_enabled');
  if (!rg().kr_blackflow_enabled || !document.querySelector('#rogueWarning').textContent.includes('v6.24.0')) throw Error('KR confirmation');
  await inspect('KR blackflow');
  click('#kr_blackflow_enabled');
  if (priorRogueClient===undefined) delete rogueStartup.client_type;
  else rogueStartup.client_type = priorRogueClient;
  setValue(document.querySelector('#paramRoguelikeStrategy'),'黑流树海刷开局，准备奖励后停在目标局');
  if (document.querySelector('#kr_blackflow_enabled') || rg().kr_blackflow_enabled) throw Error('KR opt-in leaked');
  setValue(document.querySelector('#paramRoguelikeDifficulty'),'6');
  await inspect('rogue general');
  click('[data-setting-mode="advanced"]');
  if (rg().mode!==30003 || rg().starts_count!==5 || !rg().investment_enabled || rg().investments_count!==6) throw Error('Roguelike settings lost');
  if (!document.querySelector('#blackflowReward6').disabled) throw Error('Serpent requirement missing');
  setValue(document.querySelector('#blackflowAnimal0'),'swaddled_feathered_serpent');
  click('#blackflowReward6');
  click('#blackflow_start_utopia');
  if (!rg().blackflow_start_utopia || rg().blackflow_start_rewards!==64 || rg().blackflow_start_reward_priority.length!==12) throw Error('Utopia setup');
  const orderRows = () => [...document.querySelectorAll('#blackflowOrder li')];
  const rewardKeys = () => orderRows().map(row=>row.dataset.rewardKey).join('|');
  const initialOrder = rewardKeys();
  if (orderRows().length!==12 || !orderRows()[0].querySelector('button').disabled ||
      !orderRows().at(-1).querySelector('[data-rogue-action="priority-down"]').disabled ||
      !document.querySelector('#rogue-preparation').textContent.includes('随机蓝色')) throw Error('BlackFlow order defaults');
  orderRows()[0].querySelector('[data-rogue-action="priority-down"]').click();
  if (rg().blackflow_start_reward_priority[1]!=='pegasus' || orderRows()[1].dataset.rewardKey!=='pegasus' ||
      document.activeElement.closest('[data-reward-key]')!==orderRows()[1]) throw Error('BlackFlow down or focus');
  orderRows()[1].querySelector('[data-rogue-action="priority-up"]').click();
  if (rewardKeys()!==initialOrder) throw Error('BlackFlow up');
  const dragReward = (from,to) => {
    const source=orderRows()[from], target=orderRows()[to], dataTransfer=new DataTransfer();
    const drag = (node,type) => node.dispatchEvent(new DragEvent(type,{bubbles:true,cancelable:true,dataTransfer}));
    drag(source,'dragstart'); drag(target,'dragover'); drag(target,'drop'); drag(source,'dragend');
  };
  dragReward(0,4);
  if (rg().blackflow_start_reward_priority[4]!=='pegasus' || rewardKeys()!==rg().blackflow_start_reward_priority.join('|') ||
      rg().blackflow_start_rewards!==64) throw Error('BlackFlow drag modified filter or order');
  document.querySelector('#rogue-priority-text').open=true;
  setValue(document.querySelector('#blackflowPriority'),'调查预付款\n襁褓天马');
  if (rewardKeys()!=='survey_advance|pegasus') throw Error('BlackFlow batch mismatch');
  dragReward(1,0);
  if (document.querySelector('#blackflowPriority').value!=='襁褓天马\n调查预付款' || rg().blackflow_start_rewards!==64) throw Error('BlackFlow partial drag');
  document.querySelector('#rogue-reward-effects').open=true;
  await inspect('rogue blackflow utopia');
  click('#blackflow_fast_pass');
  click('[data-rogue-action="priority"]');
  if (rewardKeys()!==initialOrder || rg().blackflow_start_reward_priority.join('|')!==initialOrder) throw Error('BlackFlow reset failed');
  click('[data-setting-mode="general"]');
  setValue(document.querySelector('#paramRoguelikeTheme'),'萨米');
  if (rg().mode!==0 || !rg().blackflow_fast_pass || rg().blackflow_start_rewards!==64) throw Error('Lost dormant blackflow settings');
  await inspect('rogue reset strategy');
  click('[data-task-select="7"]');
  click('[data-setting-mode="general"]');
  const ra = () => state.profile.tasks[7].params;
  if (document.querySelector('#paramReclamationStrategy').value !== '0') throw Error('Wrong core no-save fallback');
  setValue(document.querySelector('#paramReclamationTheme'),'重启锚点');
  if (ra().mode !== 16) throw Error('Invalid initial anchor stage');
  setValue(document.querySelector('#paramReclamationMode'),'48');
  if (ra().mode !== 48) throw Error('Lost anchor stage');
  setValue(document.querySelector('#paramReclamationTheme'),'沙洲遗闻');
  if (ra().mode !== 1 || ra().clear_store) throw Error('Unsafe return from anchor');
  click('[data-setting-mode="advanced"]');
  setValue(document.querySelector('#paramReclamationTool'),'荧光棒；采集实习站');
  setValue(document.querySelector('#paramReclamationIncrement'),'1');
  setValue(document.querySelector('#paramReclamationCraftCount'),'3');
  if (ra().tools_to_craft.join(';') !== '荧光棒;采集实习站' || ra().increment_mode !== 1 ||
      ra().num_craft_batches !== 3 || 'tool_to_craft' in ra()) throw Error('Craft options lost');
  await inspect('reclamation craft');
  click('[data-setting-mode="general"]');
  setValue(document.querySelector('#paramReclamationStrategy'),'0');
  click('[data-setting-mode="advanced"]');
  if (document.querySelector('#clear_store').checked || document.querySelector('#paramReclamationTool')) throw Error('Wrong no-save options');
  click('#clear_store');
  if (!ra().clear_store) throw Error('Shop preference lost');
  await inspect('reclamation no save');
  click('[data-setting-mode="general"]');
  setValue(document.querySelector('#paramReclamationStrategy'),'1');
  if (ra().clear_store || ra().tools_to_craft.length !== 2 || ra().num_craft_batches !== 3) throw Error('Invalid retained craft options');
  const themeTask = {id:'restore-theme',name:'更换主题',type:'SwitchTheme',enabled:false,params:{themes:[' 夜间 ','银凇','夜间']}};
  state.profile.tasks.push(themeTask);
  renderTasks();
  click('[data-task-select="8"]');
  const themeNames = () => themeTask.params.themes.join('|');
  const themeRows = () => Array.from(document.querySelectorAll('#themeRows input'));
  if (themeRows().length !== 3 || !document.querySelector('#themeSummary').textContent.includes('重复')) throw Error('Missing weighted candidates');
  click('[data-theme-edit="toggle"]');
  click('[data-theme-edit="toggle"]');
  click('[data-theme-edit="add"]');
  if (themeNames() !== ' 夜间 |银凇|夜间' || themeRows()[3] !== document.activeElement) throw Error('Opening theme form modified profile');
  setValue(themeRows()[3], '日间');
  click('#themeRows .themeChoice:nth-child(2) button');
  if (themeNames() !== '夜间|夜间|日间' || themeRows().length !== 3) throw Error('Wrong candidate removed');
  await inspect('theme rows');
  click('[data-theme-edit="toggle"]');
  const themeField = document.querySelector('#paramSwitchThemeNames');
  if (themeField.value !== '夜间\n夜间\n日间') throw Error('Stale bulk theme form');
  setValue(themeField, ' \n 测试<img> \n日间\n  ');
  if (themeNames() !== '测试<img>|日间') throw Error('Bulk edit lost theme order');
  await inspect('theme bulk');
  click('[data-theme-edit="toggle"]');
  if (themeRows()[0].value !== '测试<img>' || document.querySelector('#themeRows img')) throw Error('Unsafe theme markup');
  click('[data-theme-edit="remove"]');
  click('[data-theme-edit="remove"]');
  if (themeTask.params.themes.length || !document.querySelector('#themeSummary').textContent.includes('跳过')) throw Error('Empty theme list not skipped');
  click('[data-task-select="7"]');
  state.profile.tasks.pop();
  const scanTask = {id:'data',name:'更新数据',type:'UserDataUpdate',enabled:false,params:{}};
  state.profile.tasks.push(scanTask);
  renderTasks();
  click('[data-task-select="8"]');
  const syncSkipOption = () => document.querySelector('#skip_if_yituliu_synced');
  if (!syncSkipOption().disabled || syncSkipOption().checked) throw Error('EveryTime should still scan in game');
  setValue(document.querySelector('#paramUserDataInterval'),'Weekly');
  click('#update_depot');
  const scanSummary = () => document.querySelector('#userDataSummary').textContent;
  if (!scanSummary().includes('每周一 04:00') || scanSummary().includes('仓库') || !scanSummary().includes('干员箱')) throw Error('Weekly scan summary');
  click('#skip_if_yituliu_synced');
  if (!scanTask.params.skip_if_yituliu_synced || !scanSummary().includes('免扫干员箱')) throw Error('Weekly import preference');
  renderEditor();
  if (!syncSkipOption().checked || syncSkipOption().disabled) throw Error('Lost weekly import preference');
  await inspect('opt in to recent Yituliu sync for periodic operator scans');
  const rosterSource = () => document.querySelector('#paramOperBoxSource');
  if (rosterSource().value !== 'game') throw Error('Legacy roster source');
  setValue(rosterSource(), 'yituliu');
  renderEditor();
  if (!syncSkipOption().disabled || syncSkipOption().checked || scanTask.params.oper_box_source !== 'yituliu' ||
      rosterSource().value !== 'yituliu' || !scanSummary().includes('一图流练度') ||
      document.querySelector('#userDataBinding').hidden) throw Error('Automatic roster source');
  await inspect('host-bound Yituliu update without a browser token');
  setValue(rosterSource(), 'game');
  if (syncSkipOption().disabled || !document.querySelector('#userDataBinding').hidden) throw Error('Restore game scans');
  click('#update_oper_box');
  if (!rosterSource().disabled) throw Error('Operator update is not selected');
  if (syncSkipOption().checked || !syncSkipOption().disabled || scanTask.params.skip_if_yituliu_synced) throw Error('Disabled operator sync');
  if (!scanSummary().includes('跳过') || scanTask.params.update_oper_box || scanTask.params.update_depot) throw Error('Empty scan task');
  click('#update_depot');
  setValue(document.querySelector('#paramUserDataInterval'),'Daily');
  if (!scanSummary().includes('每天 04:00') || scanTask.params.trigger_interval !== 'Daily') throw Error('Daily scan summary');
  await inspect('independent recognition cycles');
  click('[data-task-select="7"]');
  state.profile.tasks.pop();
  const originalClients = UI_OPTIONS.by_client;
  UI_OPTIONS.by_client = {Official:{operators:[{name:'阿米娅',role:'Caster',names:{en:'Amiya'}},
    {name:'阿米娅',role:'Warrior',names:{en:'Amiya'}},{name:'闪灵',role:'Medic',skill_count:3,names:{en:'Shining'}},
    {name:'模拟双技能',role:'Caster',skill_count:2,rarity:4},
    {name:'能天使',role:'Sniper',id:'char_103_angel',rarity:6,names:{en:'Exusiai'}},
    {name:'阿米娅',role:'Medic',id:'char_1037_amiya3',rarity:5,names:{en:'Amiya'}}]}};
  state.profile.tasks.push({id:'grow',name:'干员培养',type:'OperProgress',enabled:false,params:{plans:[]}},
    {id:'stock',name:'库存保持',type:'DepotMaintain',enabled:false,params:{targets:[]}});
  renderTasks();
  click('[data-task-select="8"]');
  const grow = () => state.profile.tasks[8].params.plans;
  if (document.querySelector('#progressRemoveFinished').checked) throw Error('Unexpected cleanup by default');
  click('#progressRemoveFinished');
  if (!state.profile.tasks[8].params.remove_finished || !document.querySelector('#progressRemoveFinished').checked)
    throw Error('Missing opt-in for completed progression goals');
  await inspect('growth cleanup opt-in');
  click('#progressRemoveFinished');
  if (state.profile.tasks[8].params.remove_finished !== false) throw Error('Growth cleanup stayed enabled');
  const editPlan = (key,value) => setValue(document.querySelector(`[data-progress-draft] [data-plan-field="${key}"]`),value);
  const progressButton = action => click(`[data-progress-action="${action}"]`);
  progressButton('add');
  const beforeGrow = profileEditVersion;
  editPlan('name','模拟双技能');
  progressButton('pick');
  const growthSlot = i => document.querySelector(`[data-progress-draft] [data-plan-mastery="${i}"]`);
  if (!growthSlot(2).disabled || growthSlot(1).disabled || !growthSlot(2).closest('label').textContent.includes('无此技能'))
    throw Error('Unavailable mastery not disabled');
  await inspect('growth slot limits');
  editPlan('name','CHAR_103_angel');
  const suggestions = () => document.querySelector('[data-progress-matches]').textContent;
  if (!suggestions().includes('6★') || !suggestions().includes('能天使')) throw Error('Missing operator ID match');
  editPlan('name','amiya');
  if (suggestions().includes('医疗')) throw Error('Unverified form offered in picker');
  progressButton('pick');
  if (growthSlot(2).disabled) throw Error('Stale mastery slot limit');
  editPlan('elite','2');
  editPlan('skill_level','6');
  setValue(growthSlot(1),'3');
  const skillFix = () => document.querySelector('[data-progress-prerequisite]');
  if (skillFix().hidden || grow().length || beforeGrow!==profileEditVersion) throw Error('Missing prerequisite options');
  await inspect('growth skill prerequisite choices');
  progressButton('clearMastery');
  if (growthSlot(1).value!=='0' || !skillFix().hidden) throw Error('Mastery draft not cleared');
  setValue(document.querySelector('[data-progress-draft] [data-plan-mastery="1"]'),'3');
  progressButton('raiseSkill');
  if (!skillFix().hidden || document.querySelector('[data-progress-draft] [data-plan-field="skill_level"]').value!=='7' ||
      growthSlot(1).value!=='3') throw Error('Skill prerequisite adjustment changed mastery');
  if (grow().length || profileEditVersion!==beforeGrow || !document.querySelector('[data-progress-status]').textContent.includes('制造站')) throw Error('Unsafe growth draft');
  await inspect('growth draft');
  progressButton('commit');
  if (grow()[0]?.role!=='Caster' || grow()[0].skill_mastery[1]!==3) throw Error('Missing mastery or class');
  progressButton('copy');
  if (!document.querySelector('[data-progress-action="commit"]').disabled) throw Error('Duplicate progression allowed');
  editPlan('role','Warrior');
  progressButton('commit');
  progressButton('down');
  progressButton('edit');
  editPlan('elite','1');
  progressButton('cancel');
  if (grow().length!==2 || grow()[0].role!=='Warrior' || grow()[0].elite!==2) throw Error('Reorder/cancel changed target');
  await inspect('growth ordered');
  const beforeBatch = profileEditVersion;
  const cards = () => [...document.querySelectorAll('details[data-oper-plan]')];
  const growSnapshot = JSON.stringify(grow());
  progressButton('collapse');
  if (cards().length!==2 || cards().some(el=>el.open) || !cards()[0].querySelector('summary').textContent.includes('近卫') ||
      JSON.stringify(collectOperProgressParams().plans)!==growSnapshot) throw Error('Collapsed plan lost fields');
  await inspect('growth collapsed');
  click('[data-oper-plan="0"] > summary');
  if (!cards()[0].open || cards()[1].open) throw Error('Individual plan expansion');
  progressButton('import');
  const batch = document.querySelector('[data-progress-draft="batch"] textarea');
  const appendBatch = document.querySelector('[data-progress-action="append"]');
  setValue(batch,'[{"name":"Shining","elite":2},{"name":"阿米娅","elite":1}]');
  if (!appendBatch.disabled || !document.querySelector('[data-progress-status]').textContent.includes('同名')) throw Error('Ambiguous batch allowed');
  setValue(batch,'[{"name":"Shining","elite":2},{"name":"Exusiai","skill_mastery":[1]}]');
  progressButton('expand');
  if (cards().some(el=>!el.open) || !batch.isConnected || !batch.value.includes('Exusiai') ||
      JSON.stringify(grow())!==growSnapshot) throw Error('Expansion changed growth draft');
  if (appendBatch.disabled || grow().length!==2 || profileEditVersion!==beforeBatch ||
      !document.querySelector('[data-progress-status]').textContent.includes('制造站')) throw Error('Unexpected growth batch side effects');
  await inspect('growth batch');
  progressButton('cancel');
  if (grow().length!==2 || profileEditVersion!==beforeBatch) throw Error('Cancelled batch persisted');
  progressButton('import');
  setValue(document.querySelector('[data-progress-draft="batch"] textarea'), batch.value);
  progressButton('append');
  if (grow().length!==4 || grow()[2].name!=='闪灵' || grow()[3].skill_mastery.join(',')!=='1,0,0' ||
      state.profile.tasks[8].enabled) throw Error('Bad batch append or unexpected activation');
  const copyBefore = copyTextToClipboard, versionBeforeCopy = profileEditVersion;
  let copiedPlans = '';
  try {
    copyTextToClipboard = async value => {copiedPlans=value; return true;};
    progressButton('export');
  } finally { copyTextToClipboard = copyBefore; }
  if (JSON.stringify(JSON.parse(copiedPlans))!==JSON.stringify(grow()) || profileEditVersion!==versionBeforeCopy)
    throw Error('Wrong plans exported');
  const originalPresets = UI_OPTIONS.inventory_presets;
  Object.assign(UI_OPTIONS.by_client.Official, {
    stages:[...UI_OPTIONS.stages,{value:'Annihilation',label:'当期剿灭'}],
    closed_stages:UI_OPTIONS.closed_stages, expired_stages:UI_OPTIONS.expired_stages
  });
  UI_OPTIONS.inventory_presets = [{label:'龙门币',targets:[{item_id:'4001',stage:'CE-6',quantity:5000000}]},
    {label:'芯片',targets:[{item_id:'3261',stage:'PR-A-1',quantity:20},{item_id:'3231',stage:'PR-A-1',quantity:20}]}];
  click('[data-task-select="9"]');
  const stockRows = () => state.profile.tasks[9].params.targets;
  const editStock = (key,value) => setValue(document.querySelector(`[data-inventory-draft] [data-stock-field="${key}"]`),value);
  const inventoryButton = action => click(`[data-inventory-action="${action}"]`);
  click('#stockMedicine');
  click('#stockActivityExpire');
  setValue(document.querySelector('#stockMaxTimes'),'8');
  for (const [id,amount] of [['30011','40'],['30012','30']]) {
    const beforeAdd = profileEditVersion;
    inventoryButton('add');
    editStock('item_id',id); editStock('quantity',amount); editStock('stage','1-7');
    if (id==='30011') {
      const note = () => document.querySelector('[data-inventory-draft] [data-inventory-stage-note]').textContent;
      if (!document.querySelector('#inventoryStages option[value="CE-6"]')?.label.includes('今日未开放') ||
          document.querySelector('#inventoryStages option[value="Annihilation"]')) throw Error('Incorrect inventory stage choices');
      editStock('stage','XX-8');
      if (!note().includes('活动已结束')) throw Error('Expired inventory stage missing');
      editStock('stage','CE-6');
      if (!note().includes('今日未开放')) throw Error('Closed inventory stage missing');
      await inspect('inventory closed stage');
      editStock('stage','1-7');
      if (note()) throw Error('Stale inventory stage hint');
      click('[data-inventory-draft] [data-stock-field="use_medicine"]');
      editStock('medicine','2');
      await inspect('inventory draft');
    }
    if (profileEditVersion!==beforeAdd) throw Error('Inventory draft wrote to profile');
    inventoryButton('confirm');
  }
  inventoryButton('down');
  if (stockRows()[0]?.item_id!=='30012' || stockRows()[1]?.medicine!==2) throw Error('Inventory target order');
  inventoryButton('add'); editStock('item_id','30013'); inventoryButton('cancel');
  await flushProfileSave();
  const stockVersion = profileEditVersion;
  inventoryButton('preview');
  const inventoryResult = () => document.querySelector('[data-inventory-result]').textContent;
  await until(()=>inventoryResult().includes('缺 9'));
  if (expiryHint().hidden || !expiryHint().textContent.includes('另一场活动') ||
      !expiryHint().textContent.includes('期限为 5 天')) throw Error('Missing refreshed inventory activity');
  if (!state.profile.tasks[9].params.use_activity_expire || state.profile.tasks[9].params.use_expiring_medicine ||
      !inventoryResult().includes('临期药 5 天')) throw Error('Inventory activity medicine window');
  if (!inventoryResult().includes('不按 0') || !inventoryResult().includes('预计顺序：#2') || profileEditVersion!==stockVersion) throw Error('Invalid inventory projection');
  await inspect('inventory saved preview');
  const stockDetails = () => Array.from(document.querySelectorAll('details[data-inventory-row]'));
  inventoryButton('collapse');
  const reading = i => stockDetails()[i].querySelector('[data-inventory-reading]');
  if (reading(1).hidden || !reading(1).textContent.includes('77.5%') || !reading(1).textContent.includes('优先级 1') ||
      reading(1).querySelector('progress').value!==31 || reading(1).querySelector('progress').max!==40 ||
      !reading(0).textContent.includes('库存未知') || !reading(0).querySelector('progress').hidden)
    throw Error('Stock reading did not survive folding or inferred unscanned count');
  if (stockDetails().length!==2 || stockDetails().some(row=>row.open) || !inventoryResult().includes('缺 9') ||
      profileEditVersion!==stockVersion || !stockDetails()[1].querySelector('summary').textContent.includes('目标 40') ||
      !stockDetails()[1].querySelector('summary').textContent.includes('药剂 2')) throw Error('Inventory fold changed a plan');
  await inspect('inventory folded targets');
  inventoryButton('expand');
  if (stockDetails().some(row=>!row.open) || profileEditVersion!==stockVersion) throw Error('Inventory expand changed a plan');
  click('#stockSort');
  if (inventoryResult() || !reading(0).hidden || !reading(1).hidden) throw Error('Old priorities remained after inventory edit');
  click('#stockSort');
  inventoryButton('remove');
  if (stockRows().length!==1 || inventoryResult()) throw Error('Stale inventory result after deletion');
  const beforePreset = profileEditVersion;
  inventoryButton('collapse');
  inventoryButton('preset');
  const presetReview = () => document.querySelector('[data-inventory-preset-review]').textContent;
  if (!presetReview().includes('CE-6（今日未开放）')) throw Error('Preset did not show the stage calendar');
  if (!presetReview().includes('5000000') || !presetReview().includes('8 次') || stockRows().length!==1) throw Error('Preset preview missing');
  await inspect('inventory preset preview');
  inventoryButton('cancelPreset');
  if (profileEditVersion!==beforePreset || presetReview()) throw Error('Preset cancellation changed task');
  inventoryButton('preset');
  inventoryButton('applyPreset');
  if (stockRows().length!==2 || stockRows()[1].quantity!==5000000 || stockRows()[1].use_medicine ||
      stockRows()[1].use_stone || stockRows()[0].medicine!==2) throw Error('Preset changed an existing budget');
  if (stockDetails()[0].open || !stockDetails()[1].open) throw Error('Inventory preset lost folded state');
  if (!stockDetails()[1].querySelector('summary').textContent.includes('今日未开放') ||
      stockRows()[1].stage!=='CE-6') throw Error('Inventory stage code replaced or note lost');
  inventoryButton('preset');
  if (!document.querySelector('[data-inventory-action="applyPreset"]').disabled || !presetReview().includes('重复')) throw Error('Duplicated inventory preset');
  inventoryButton('cancelPreset');
  click('[data-inventory-action="preset"][data-preset-index="1"]');
  inventoryButton('applyPreset');
  if (stockRows().length!==4 || stockRows()[3].item_id!=='3231' || stockRows()[1].quantity!==5000000) throw Error('Lost chip or LMD target');
  click('#stockActivity');
  const beforeActivity = profileEditVersion;
  inventoryButton('activities');
  await until(()=>document.querySelector('[data-inventory-activities] button'));
  click('[data-inventory-activities] button');
  if (!presetReview().includes('活动期间跳过') || !presetReview().includes('重复') ||
      document.querySelector('[data-inventory-activities] img,[data-inventory-preset-review] img') ||
      beforeActivity!==profileEditVersion) throw Error('Incorrect activity inventory preview');
  await inspect('activity inventory preset');
  inventoryButton('applyPreset');
  await until(()=>stockRows().length===5);
  if (stockRows()[4].quantity!==200 || stockRows()[4].stage!=='EA-7' || stockRows()[2].quantity!==20 ||
      !document.querySelector('#stockActivity').checked) throw Error('Activity preset overwrote existing settings');
  inventoryButton('expand');
  const qty = stockDetails()[4].querySelector('[data-stock-field="quantity"]');
  setValue(qty,'234');
  if (!stockDetails()[4].querySelector('summary').textContent.includes('目标 234')) throw Error('Stale inventory row label');
  const beforeClear = profileEditVersion, stockConfirm = window.confirm;
  try {
    window.confirm=message=>{if(!message.includes('5 项'))throw Error('Wrong inventory clear count');return false;};
    inventoryButton('clear');
    if (stockRows().length!==5 || profileEditVersion!==beforeClear) throw Error('Cancelled inventory clear');
    window.confirm=()=>true;
    inventoryButton('clear');
    if (stockRows().length || stockDetails().length || !document.querySelector('#stockActivity').checked ||
        document.activeElement?.dataset.inventoryAction!=='add') throw Error('Inventory clear changed task settings');
  } finally {window.confirm=stockConfirm;}
  UI_OPTIONS.inventory_presets = originalPresets;
  const customTask = {id:'candidates',name:'自定义任务',type:'Custom',enabled:false,
    params:{custom_tasks:'First，Second',params:{preserved:true}}};
  state.profile.tasks.push(customTask);
  renderTasks();
  click('[data-task-select="10"]');
  const customField = () => document.querySelector('#paramCustomTaskNames');
  const customInfo = () => document.querySelector('#customCandidateSummary').textContent;
  if (!customInfo().includes('2 个候选') || customField().value!=='First, Second') throw Error('Custom legacy list');
  const beforeCandidates = profileEditVersion;
  customField().value='A，B；A;<b>candidate</b>';
  customField().dispatchEvent(new Event('input',{bubbles:true}));
  if (!customInfo().includes('4 个候选') || !customInfo().includes('1 项重复') || profileEditVersion!==beforeCandidates ||
      document.querySelector('#customCandidateSummary b')) throw Error('Unsafe or stale candidate preview');
  setValue(customField(),customField().value);
  if (customTask.params.task_names.join('|')!=='A|B|A|<b>candidate</b>' || 'custom_tasks' in customTask.params ||
      !customTask.params.params.preserved || customTask.enabled) throw Error('Custom task parameter loss');
  await inspect('custom candidates');
  click('[data-setting-mode="advanced"]');
  setValue(document.querySelector('#taskParamsInput'),JSON.stringify({task_names:['A,B','C;D'],params:{test:42}}));
  click('[data-setting-mode="general"]');
  if (customField().value!=='["A,B","C;D"]' || customTask.params.params.test!==42 || customTask.params.params.preserved ||
      !customInfo().includes('2 个候选')) throw Error('Custom advanced editor did not replace parameters');
  setValue(customField(),'["A,B","C;D","EF"]');
  if (customTask.params.task_names.length!==3 || customTask.params.task_names[0]!=='A,B') throw Error('Custom JSON array split');
  const customMode = () => document.querySelector('#paramCustomMode');
  const savedCustomOptions = UI_OPTIONS.custom;
  UI_OPTIONS.custom = {sequential:true};
  renderEditor();
  setValue(customMode(),'sequence');
  setValue(customField(),'["A,B","<b>task</b>","A,B"]');
  if (!customTask.params.sequential || !customInfo().includes('按顺序执行 3 项任务') ||
      !customInfo().includes('3. A,B') || document.querySelector('#customCandidateSummary b') ||
      customTask.params.params.test!==42 || customTask.enabled) throw Error('Custom sequence data loss');
  await inspect('custom sequence');
  click('[data-setting-mode="advanced"]');
  if (JSON.parse(document.querySelector('#taskParamsInput').value).sequential!==true) throw Error('Missing native sequence');
  UI_OPTIONS.custom = {sequential:false};
  click('[data-setting-mode="general"]');
  if (customMode().value!=='sequence' || !customMode().options[1].disabled || !customInfo().includes('v6.24.0'))
    throw Error('Legacy core silently changed sequence');
  setValue(customField(),'A;B');
  if (!customTask.params.sequential) throw Error('Name edit changed unsupported mode');
  setValue(customMode(),'match');
  if (customTask.params.sequential!==false || !customInfo().includes('2 个候选')) throw Error('Cannot restore candidate mode');
  if (savedCustomOptions === undefined) delete UI_OPTIONS.custom;
  else UI_OPTIONS.custom = savedCustomOptions;
  click('[data-task-select="6"]');
  UI_OPTIONS.by_client = originalClients;
  cancelProfileTimers();
  if (profileSession.pending) await profileSession.pending;
  state.profile=JSON.parse(beforeSwitch);
  renderTasks();
  renderEditor();
  await flushProfileSave();
  click('[data-view="settings"]');
  {
    const wasOpen = SETTINGS_STATE.expanded.remote;
    if (!wasOpen) click('[data-settings-toggle="remote"]');
    const scope = () => document.querySelector('[data-remote-stage-preview]').textContent;
    const selected = () => document.querySelector('[data-settings-field="remote.profile_name"]');
    const original = selected().value;
    setValue(selected(), 'offline');
    click('[data-settings-action="previewRemoteStage"]');
    await until(() => scope().includes('跟随常规 · 周一、周三'));
    if (!scope().includes('固定不变 · 周二、周五') || !scope().includes('跳过 · 周四、周六、周日')) throw Error('Remote plan scope');
    await inspect('remote fight scope');
    const remoteStatus = () => document.querySelector('[data-remote-state]');
    const remoteUser = document.querySelector('[data-settings-field="remote.user"]');
    setValue(remoteUser,'unsaved-remote-user');
    remoteStatus().textContent = '';
    click('[data-settings-action="refreshRemoteStatus"]');
    await until(() => remoteStatus().textContent.includes('待汇报 3 条，其中重试 1 条'));
    if (selected().value!=='offline' || SETTINGS_STATE.remote.user!=='unsaved-remote-user' || !scope()) throw Error('Remote draft changed');
    click('[data-remote-state] summary');
    if (!remoteStatus().textContent.includes('理智作战 · 成功 · 汇报重试中') ||
        !remoteStatus().textContent.includes('其他指令 · 失败 · 已汇报')) throw Error('Remote result mismatch');
    await inspect('remote reports and queue');
    setValue(remoteUser,'');
    setValue(selected(), '');
    if (scope()) throw Error('Stale remote preview');
    setValue(selected(), original);
    if (!wasOpen) click('[data-settings-toggle="remote"]');
  }
  if (!SETTINGS_STATE.expanded.connection) click('[data-settings-toggle="connection"]');
  const adbPreset = () => document.querySelector('[data-settings-field="connectConfig"]');
  const settingsTouch=()=>document.querySelector('[data-settings-field="touchMode"]');
  if (!SETTINGS_STATE.expanded.game) click('[data-settings-toggle="game"]');
  {
    const saved = JSON.stringify(state.profile), session = profileSession;
    const enable = '[data-duration-enabled]', after = '[data-duration-post]', save = '[data-duration-save]';
    const minutes = () => document.querySelector('[data-duration-minutes]');
    const edit = value => {
      minutes().value = value;
      minutes().dispatchEvent(new Event('input', {bubbles:true}));
    };
    const settled = () => !session.savingDuration && !session.pending && session.savedVersion===profileEditVersion;
    if(document.querySelector(enable).checked || minutes().value!=='240') throw Error('Duration default');
    click(enable);
    click(after);
    edit('11452');
    const form = document.querySelector('[data-duration-form]');
    if (!await saveProfileDuration(form).then(()=>false, e=>e.message.includes('11451'))) throw Error('Invalid limit');
    edit('52');
    renderSettingsView();
    if (minutes().value!=='52' || !document.querySelector(after).checked || JSON.stringify(state.profile)!==saved)
      throw Error('Lost draft or applied before save');
    await inspect('review per-profile time limit');
    const actualProfile = state.profile;
    try {
      profileSession={name:'second'};
      state.profile={name:'second',tasks:[]};
      if (renderProfileDuration().includes(' checked') || renderProfileDuration().includes('value="52"'))
        throw Error('Duration followed configuration switch');
    } finally {
      profileSession=session; state.profile=actualProfile;
    }
    click(save);
    await until(settled);
    const expected={...JSON.parse(saved),duration_limit:{minutes:52,execute_post_actions:true}};
    if(JSON.stringify(expected)!==JSON.stringify(state.profile)) throw Error('Duration saved unrelated settings');
    renderSettingsView();
    if(minutes().value!=='52' || !document.querySelector(after).checked ||
        !document.querySelector('[data-duration-status]').textContent.includes('52 分钟')) throw Error('Lost saved limit');
    await inspect('saved time limit and post-action');
    click(enable);
    if(document.querySelector(after).checked || !document.querySelector('[data-duration-options]').hidden)
      throw Error('Stale post-action');
    click(save);
    await until(settled);
    if(state.profile.duration_limit!==null) throw Error('Duration not cleared');
  }
  {
    const original = state.profile.adb.address;
    const input = () => document.querySelector('[data-settings-field="adbAddress"]');
    const settled = () => !profileSession.pending && profileSession.savedVersion===profileEditVersion;
    const detect='[data-settings-action="detectAdb"]', options='[data-adb-device]';
    const version=profileEditVersion;
    click('[data-settings-action="screenshotTest"]');
    const result=document.querySelector('#screenshotTestResult');
    await until(()=>!result.hasAttribute('aria-busy'));
    if(!result.classList.contains('slow') || !result.textContent.includes('RawBySocket 401 ms（截图偏慢）') ||
       !result.textContent.includes('平均 45 ms') || !result.textContent.includes('请求往返')) throw Error('Mixed screenshot clocks');
    await inspect('slow capture distinguished from round trip');
    click(detect);
    await until(()=>document.querySelector(options));
    if(document.querySelectorAll(options).length!==3 || input().value!==original ||
       !document.querySelector('[data-adb-device="'+original+'"]').textContent.includes('当前')) throw Error('Ambiguous scan');
    await inspect('choose online device without changing target');
    click('[data-adb-device=""]');
    if(document.querySelector(options) || profileEditVersion!==version || input().value!==original) throw Error('Scan cancel changed target');
    click(detect);
    await until(()=>document.querySelector(options));
    click('[data-adb-device="local.invalid:5678"]');
    await until(settled);
    if(input().value!=='local.invalid:5678' || state.profile.adb_address_history[0]!==input().value) throw Error('Scan selection lost');
    click(detect);
    await until(()=>settled() && input().value===original && document.querySelector('[data-adb-detection]'));
    if(state.profile.adb.address!==original || state.profile.adb_address_history[0]!==original) throw Error('Single scan address not shared');
    input().value=' local.invalid ： 5678 ';
    input().dispatchEvent(new Event('input',{bubbles:true}));
    if(state.profile.adb.address!==original) throw Error('Address draft applied');
    input().dispatchEvent(new Event('change',{bubbles:true}));
    await until(settled);
    if(input().value!=='local.invalid:5678') throw Error('Address normalization');
    click('[data-adb-history] summary');
    await inspect('recent addresses for this profile');
    click('[data-adb-history] [data-adb-choice="'+original+'"]:not([data-adb-remove])');
    await until(settled);
    if(input().value!==original || state.profile.adb_address_history[0]!==original) throw Error('Address reuse');
    click('[data-adb-history] [data-adb-choice="'+original+'"][data-adb-remove]');
    await until(settled);
    click('[data-adb-history] [data-adb-choice="local.invalid:5678"][data-adb-remove]');
    await until(settled);
    renderSettingsView();
    if(input().value!==original || document.querySelector('[data-adb-history] [data-adb-choice]') ||
       state.profile.adb_address_history.length) throw Error('Removed current device or restored deleted history');
  }
  const pauseSelector='[data-settings-field="deploymentWithPause"]';
  const pauseControl=()=>document.querySelector(pauseSelector);
  const originalTouchProfile=JSON.parse(JSON.stringify(state.profile));
  if(pauseControl().checked || pauseControl().disabled) throw Error('Unexpected pause setting');
  click(pauseSelector);
  await until(()=>profileSession.savedVersion===profileEditVersion && !profileSession.pending);
  originalTouchProfile.adb.deployment_with_pause=true;
  if(!pauseControl().checked || JSON.stringify(state.profile)!==JSON.stringify(originalTouchProfile) ||
     !document.querySelector('[data-pause-note]')?.textContent.includes('pressEsc')) throw Error('Pause edited unrelated fields');
  await inspect('minitouch pause deployment');
  try {
    const version=profileEditVersion, before=JSON.stringify(state.profile), scopeBeforeTouch=currentToolsScope();
    let warnings=0;
    window.confirm=msg=>{if(!msg.includes('ADB Input')) throw Error('Incorrect touch confirmation');return ++warnings===2;};
    if (settingsTouch().options.length!==3 || settingsTouch().value!==TOUCH_MODES[0]) throw Error('Unexpected touch choices');
    settingsTouch().value=TOUCH_MODES[2];
    settingsTouch().dispatchEvent(new Event('input',{bubbles:true}));
    if (warnings || SETTINGS_STATE.touchMode!==TOUCH_MODES[0]) throw Error('Premature ADB save');
    setValue(settingsTouch(),TOUCH_MODES[2]);
    if(warnings!==1 || settingsTouch().value!==TOUCH_MODES[0] || JSON.stringify(state.profile)!==before ||
        profileEditVersion!==version) throw Error('Cancelled touch selection saved');
    setValue(settingsTouch(),TOUCH_MODES[2]);
    await until(()=>profileSession.savedVersion===profileEditVersion && !profileSession.pending);
    if(warnings!==2 || settingsTouch().value!==TOUCH_MODES[2] || state.profile.adb.touch_mode!==TOUCH_MODES[2] ||
        state.profile.tasks[0].params.touch_mode!==TOUCH_MODES[2]) throw Error('ADB confirmation did not sync');
    if (currentToolsScope()!==scopeBeforeTouch) throw Error('Touch setting changed tools identity');
    if(!pauseControl().checked || pauseControl().disabled ||
      !document.querySelector('[data-pause-note]')?.textContent.includes('不支持暂停部署')) throw Error('Lost saved pause selection');
    await inspect('touch warning and consent');
    click(pauseSelector);
    await until(()=>profileSession.savedVersion===profileEditVersion && !profileSession.pending);
    if(!pauseControl().disabled || pauseControl().checked || state.profile.adb.deployment_with_pause!==false ||
        settingsTouch().value!==TOUCH_MODES[2]) throw Error('Incompatible pause not cleared');
    await inspect('adb input pause disabled');
    setValue(settingsTouch(),TOUCH_MODES[0]);
    await until(()=>profileSession.savedVersion===profileEditVersion && !profileSession.pending);
    if(pauseControl().disabled || pauseControl().checked) throw Error('Pause unexpectedly restored');
  } finally {window.confirm=originalConfirm;}
  if (Array.from(adbPreset().options,o=>o.text).join('|')!=='通用ADB|快速ADB') throw Error('ADB presets');
  for (const mode of ['ModifiedADB', 'General']) {
    setValue(adbPreset(),mode);
    await until(()=>profileSession.savedVersion===profileEditVersion && !profileSession.pending);
    if (state.profile.adb.connect_config.preset!==mode || adbPreset().value!==mode ||
        document.querySelector('[data-settings-field="adbLiteEnabled"]').disabled!==(mode==='ModifiedADB') ||
        document.querySelector('[data-settings-field="adbPath"]').readOnly!==(mode==='ModifiedADB')) throw Error('ADB switch failed');
    await inspect('connection ' + mode);
  }
  state.profile=JSON.parse(beforeSwitch);
  await flushProfileSave();
  click('[data-view="basement"]');
  for (const log of state.logs) if (log.level === 'error') issues.push(log.message);
  return {viewport:[innerWidth,innerHeight],checks,hits,issues:[...new Set(issues)].slice(0,18)};
}
async function run() {
  const {targetId} = await send('Target.createTarget',{url:'about:blank'});
  ({sessionId} = await send('Target.attachToTarget',{targetId,flatten:true}));
  for (const method of ['Page.enable','Runtime.enable','Log.enable','Fetch.enable']) await send(method);
  await send('Page.addScriptToEvaluateOnNewDocument',{source:`
    window.WebSocket = class { send() { throw Error('Unexpected socket write') } close() {} };
    window.addEventListener('unhandledrejection', e=>console.error(String(e.reason)));
    window.open = ()=>{throw Error('Unexpected pop-up')};
  `});
  const screens=[[1280,800],[1440,960],[960,540],[800,600],[844,390],[640,800],[390,844],[320,640]];
  for (const [width,height] of screens) {
    await send('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:width<=640});
    if (width===1280) {
      await send('Page.navigate',{url:origin + '/'});
      await evaluate(`new Promise((resolve,reject)=>{
        const end = performance.now()+7000;
        function ready(){
          if (document.querySelector('[data-task-select]') && !document.querySelector('#quickButton')?.disabled && typeof toolsIdentity !== 'undefined' && toolsIdentity && SETTINGS_STATE.webVersion === ${JSON.stringify(webVersion)}) resolve(true);
          else if (performance.now()>end) reject(Error('Console did not boot'));
          else requestAnimationFrame(ready);
        } ready();
      })`);
    }
    activeReview = {id:width.toString(16).padStart(32,'0'),reason:'interrupted',since:'2026-12-23T16:22:00+00:00',can_acknowledge:true};
    // One CDP call covers the entire viewport, including 245+ double-frame
    // layout checks. Keep each individual action's wait and assertions intact.
    const result = await evaluate(`(${exercise.toString()})()`,30000);
    assert.deepEqual(result.viewport,[width,height]);
    console.log(JSON.stringify(result));
    if (result.issues.length) process.exitCode=1;
  }
  assert.equal(previewPosts,2*screens.length);
  assert.equal(mockApi.scans,3*screens.length);
  assert.equal(acknowledged,screens.length);
  assert.equal(monitorReads,2*screens.length);
  assert.equal(forecastReads,3*screens.length);
  assert.equal(forecastDetails,screens.length);
  assert.equal(updateHistoryReads,screens.length);
  assert.equal(snapshotWrites,screens.length);
  assert.equal(manualPreviews,screens.length);
  assert.equal(manualStarts,screens.length);
  assert.equal(copilotPreviews,5*screens.length);
  assert.equal(copilotStarts,screens.length);
  assert.equal(copilotStops,screens.length);
  assert.equal(exportsRead,screens.length);
  assert.equal(importPreviews,2*screens.length);
  assert.equal(imported.size,screens.length);
  assert.equal(taskCopyPreviews,2*screens.length);
  assert.equal(taskCopyWrites,screens.length);
  console.log(`${requests.size} local fixture paths; ${errors.length} console/resource errors`);
  if (errors.length) process.exitCode=1;
}
run().catch(e=>{console.error(e);process.exitCode=1;}).finally(async()=>{
  if (errors.length) console.error([...new Set(errors)].slice(0,10));
  if (browser.exitCode === null) {
    const timeout = setTimeout(()=>browser.kill(),4000);
    browser.stdio[3].write(JSON.stringify({id:++seq,method:'Browser.close'}) + '\0');
    await closed;
    clearTimeout(timeout);
  }
  if (path.dirname(profile)===path.resolve(os.tmpdir()) && profile.startsWith(prefix) && profile.length===prefix.length+6)
    fs.rmSync(profile,{recursive:true,force:true,maxRetries:4});
});
