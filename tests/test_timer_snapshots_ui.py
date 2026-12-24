"""Offline contracts for the timer dialog, its in-memory bindings and the shared write queue."""

import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
HARNESS = r"""
const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict');
const elements = {}, storage = [], focus = [], notices = [];
for (const [,id,text] of fs.readFileSync('web/index.html','utf8').matchAll(/id="(timerSnapshot\w+)"[^>]*>([^<]*)/g)) {
  elements[id] = {hidden:true, textContent:text, listeners:{},
    addEventListener(type, fn) { this.listeners[type]=fn; },
    click() { return this.listeners.click(); }, replaceChildren() { this.innerHTML=''; },
    showModal() { this.open=true; }, close() { this.open=false; this.listeners.close(); }};
}
const context = vm.createContext({assert, window:{}, storage, focus, notices, AbortController, AbortSignal,
  localStorage:{getItem:()=>null, setItem:(key,value)=>storage.push(value)},
  document:{getElementById:id=>elements[id],querySelector:s=>s==='.afterRun'?null:{focus:()=>focus.push(s)}},
  isRunnerBusy:()=>false, showToast:msg=>notices.push(msg), renderSettingsView(){}, addLocalLog(){}
});
for (const name of ['core/storage','core/state','core/api','views/basement/postAction',
  ...['helpers','state','scheduler','timerSnapshot','events','sections/timer'].map(f=>'views/settings/'+f)]) {
  vm.runInContext(fs.readFileSync('web/'+name+'.js','utf8'),context,{filename:name});
}
let finished=false;
process.on('beforeExit',()=>assert.ok(finished,'unresolved scheduler promise'));
const fixture = `
  state.currentView='settings'; SETTINGS_STATE.configs=['daily','other'];
  state.profile={name:'draft',secret:'not for the scheduler'};
  const dialog=$('timerSnapshotDialog'), output=$('timerSnapshotResult'), status=$('timerSnapshotStatus');
  const pin=$('timerSnapshotPin'), sync=$('timerSnapshotSync'), follow=$('timerSnapshotFollow');
  const open=(i=0)=>onSettingsClick({target:{closest:s=>s==='[data-timer-snapshot]'?{dataset:{timerSnapshot:String(i)}}:null}});
  const close=()=>$('timerSnapshotClose').click();
  const pending=()=>{let resolve,reject;const promise=new Promise((yes,no)=>{resolve=yes;reject=no;});return {promise,resolve,reject};};
  const id='a'.repeat(32), secondId='b'.repeat(32), etag='"'+'1'.repeat(64)+'"';
  const host='<img src=x onerror=bad>', summary={client_type:'Official',game_day:'2026-12-24',post_action:'退出游戏',
    rows:['ready','skipped','conditional'].map(status=>({status,type:'Fight'+host,detail:'仅模拟'+host})),
    budget:{medicine:2,stone:3,recruit:4,expiring:true,expedited:false,shopping:true,unlimited:true,unknown:true},
    warnings:['提醒'+host],risks:['风险'+host]};
  const config={revision:5,enabled:true,emulator_launch:{enabled:true,command:'launch',wait_seconds:9},
    post_action:{type:'exit_game',only_if_no_other_maa:true},slots:[
      {profile_name:'daily',snapshot_id:null,enabled:true,time:'09:00',weekdays:[1,3],once:true,once_at:'2026-12-24 09:00'},
      {profile_name:'other',snapshot_id:secondId,enabled:true,time:'15:00',force_start:true,start_emulator:false}
    ]};
  const preview=(index=0,patch={})=>{
    const {profile_name,snapshot_id}=config.slots[index];
    return {revision:config.revision,slot_index:index,profile_name,snapshot_id,source_etag:etag,
      created_at:snapshot_id?'2026-12-22T13:00:00Z':null,source_state:'available',can_sync:true,
      source:summary,current:snapshot_id?summary:null,blockers:[],changes:[],...patch};
  };
  const committed=(snapshot_id=id,index=0)=>({...config,revision:config.revision+1,
    slots:config.slots.map((s,i)=>i===index?{...s,enabled:false,once_at:null,snapshot_id}:s)});
  const response=(body,status=200)=>({ok:status===200,status,json:async()=>body,text:async()=>String(body)});
  const calls=[], prompts=[];
  window.confirm=message=>{prompts.push(message);return true;};
  let transport=()=>response(preview());
  globalThis.fetch=async(url,options)=>{
    if (url==='/api/scheduler/history') return response([]);
    if (url==='/api/scheduler' && !options.method) return response(config);
    calls.push({url,...options,body:options.body && JSON.parse(options.body)});
    return transport(calls.at(-1));
  };
  wireTimerSnapshot();
`;
vm.runInContext('(async()=>{'+fixture+fs.readFileSync(0,'utf8')+'})()',context).then(()=>{
  finished=true;
  assert.doesNotMatch(storage.join(''),/snapshot|source_etag|a{32}|b{32}|1{64}|仅模拟|onerror|not for the scheduler/i);
}).catch(err=>{finished=true; console.error(err); process.exitCode=1;});
"""


class TimerSnapshotsUITest(unittest.TestCase):
    def js(self, source):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not available")
        result = subprocess.run([node, "-e", HARNESS], input=source, cwd=ROOT, capture_output=True,
                                encoding="utf-8", timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)

    def test_native_dialog_and_mobile_layout(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        dialog = html.split('<dialog id="timerSnapshotDialog"')[1].split('</dialog>')[0]
        for text in ('只读校验', '不执行任务', '任务参数和连接', '日期、库存、班次', '全局设置', '暂停派发', '手动重新启用'):
            self.assertIn(text, dialog)
        self.assertLess(html.index('/views/settings/timerSnapshot.js'), html.index('/views/settings/index.js'))
        self.assertLess(html.index('/styles/timerSnapshot.css'), html.index('/styles/mobile.css'))
        css = (WEB / 'styles/timerSnapshot.css').read_text(encoding='utf-8')
        self.assertRegex(css, r'#timerSnapshotBody\s*\{[^}]*overflow:\s*auto')
        for text in ('100dvh', 'overflow-wrap: anywhere', 'minmax(0, 1fr)', 'flex-wrap: wrap'):
            self.assertIn(text, css)

    def test_no_implicit_binding_on_old_or_empty_scheduler(self):
        self.js(r"""
          assert.doesNotMatch(renderTimerSection(),/data-timer-snapshot/);
          config.slots=[{profile_name:'daily',enabled:true,time:'06:00'}];
          await loadSchedulerConfig(); await open();
          assert.doesNotMatch(renderTimerSection(),/data-timer-snapshot/);
          config.slots=[];
          await loadSchedulerConfig(); await open();
          assert.equal(calls.length,0);
          const target={dataset:{timerConfig:'0'},value:'other'};
          updateTimerField(target);
          transport=({body})=>response({...body,revision:6,slots:body.slots.map(s=>({...s,snapshot_id:null}))});
          await syncTimersToScheduler(target);
          assert.equal(calls[0].method,'PUT'); assert.equal(calls[0].body.slots[0].profile_name,'other');
          assert.match(renderTimerSection(),/data-timer-snapshot="0"[^>]*>\s*跟随配置/);
          assert.match(renderTimerSection(),/data-timer-snapshot="1"[^>]*disabled/);
          await open(1); assert.equal(calls.length,1);
        """)

    def test_confirm_pin_disable_then_preserve_binding_and_other_settings_on_put(self):
        self.js(r"""
          await loadSchedulerConfig(); const other=JSON.stringify(SETTINGS_STATE.timers[1]);
          await open(); assert.ok(dialog.open && !pin.hidden && sync.hidden && follow.hidden);
          assert.equal(calls[0].url,'/api/scheduler/slots/0/snapshot?revision=5');
          assert.equal(calls[0].cache,'no-store'); assert.ok(!calls[0].body);
          for (const text of ['最新已保存来源','预计执行','跳过','条件执行','风险&lt;img','提醒&lt;img','2 瓶','3 颗',
                              '4 次','临期理智药','加急许可','信用购物','没有常规次数上限','无法预估','退出游戏']) {
            assert.ok(output.innerHTML.includes(text),text);
          }
          assert.doesNotMatch(output.innerHTML,/<img|not for the scheduler/);
          const confirm=window.confirm; window.confirm=()=>false; await pin.click();
          assert.equal(calls.length,1); assert.ok(dialog.open);
          window.confirm=confirm;
          const reply=pending(); transport=()=>reply.promise;
          const change=pin.click(); pin.click(); await Promise.resolve();
          assert.equal(prompts.length,1); assert.match(prompts[0],/固定快照.*\n.*停用.*手动/);
          assert.equal(calls.length,2); assert.equal(calls[1].method,'POST');
          assert.equal(calls[1].url,'/api/scheduler/slots/0/snapshot'); assert.equal(calls[1].redirect,'error');
          assert.deepEqual(calls[1].body,{revision:5,action:'pin',source_etag:etag,snapshot_id:null});
          assert.ok(pin.disabled); close(); assert.ok(dialog.open);
          const blocked=syncTimersToScheduler();
          reply.resolve(response(committed())); await Promise.all([change,blocked]);
          assert.equal(calls.length,2); assert.equal(schedulerRevision,6);
          assert.ok(!dialog.open); assert.equal(output.innerHTML,''); assert.equal(focus.at(-1),'[data-timer-snapshot="0"]');
          assert.equal(JSON.stringify(SETTINGS_STATE.timers[1]),other);
          const timer=SETTINGS_STATE.timers[0]; assert.equal(timer.enabled,false); assert.equal(timer.onceAt,null);
          assert.match(timerRow(timer,0),/data-timer-config="0"[^>]*disabled/);
          assert.equal(updateTimerField({dataset:{timerConfig:'0'},value:'other'}),false);
          assert.equal(timer.config,'daily');
          const enable={dataset:{timerEnabled:'0'},type:'checkbox',checked:true}; updateTimerField(enable);
          transport=({body})=>response({...body,revision:7}); await syncTimersToScheduler(enable);
          const {method,body}=calls[2]; assert.equal(method,'PUT'); assert.equal(body.revision,6);
          assert.equal(body.slots[0].snapshot_id,id); assert.equal(body.slots[1].snapshot_id,secondId);
          assert.equal(body.slots[0].enabled,true); assert.ok(!('once_at' in body.slots[0]));
          assert.deepEqual(body.slots[0].weekdays,[1,3]); assert.equal(body.slots[1].start_emulator,false);
          assert.deepEqual(body.emulator_launch,config.emulator_launch); assert.equal(body.post_action.type,'exit_game');
          assert.equal(state.profile.name,'draft'); assert.match(notices[0],/手动启用/);
        """)

    def test_hidden_selector_can_reopen_and_validation_errors_are_redacted(self):
        self.js(r"""
          SETTINGS_STATE.customConfig=false; await loadSchedulerConfig();
          const html=renderTimerSection();
          assert.match(html,/data-timer-show-config="1"[^>]*>\s*other/);
          assert.match(html,/data-timer-show-config="2"[^>]*>\s*选择配置/);
          assert.doesNotMatch(html,/data-timer-config=/);
          onSettingsClick({target:{closest:s=>s==='[data-timer-show-config]'?{dataset:{timerShowConfig:'2'}}:null}});
          assert.equal(focus.at(-1),'[data-timer-config="2"]');
          assert.match(renderTimerSection(),/data-timer-config="2"/); assert.equal(calls.length,0);
          for (const [raw,hint] of [['Profile not found:',/来源配置缺失/],['定时配置不能包含每日免费单抽。',/免费单抽/],
                                   ['宿主机命令无效',/启动命令/],['bad input',/定时参数/]]) {
            transport=()=>response(raw+'SENSITIVE'+host,400); await syncTimersToScheduler();
            assert.match(notices.at(-1),hint); assert.doesNotMatch(notices.at(-1)+renderTimerSection(),/SENSITIVE|<img|版本冲突/);
            assert.ok(!schedulerEditingBlocked()); assert.equal(schedulerRevision,5);
          }
          transport=({body})=>response({...body,revision:6}); await syncTimersToScheduler();
          assert.equal(schedulerRevision,6); assert.doesNotMatch(renderTimerSection(),/修改未保存/);
        """)

    def test_sync_allowed_despite_dispatch_blocker_and_follow_even_when_source_missing(self):
        self.js(r"""
          await loadSchedulerConfig();
          transport=()=>response(preview(1,{blockers:['账号变化'+host],changes:['作战不同'+host]}));
          await open(1); assert.ok(!sync.hidden && !follow.hidden && pin.hidden);
          assert.match(output.innerHTML,/账号变化&lt;img[\s\S]*作战不同&lt;img[\s\S]*当前固定快照/);
          assert.doesNotMatch(output.innerHTML,/<img/);
          transport=()=>response(committed(id,1)); await sync.click();
          assert.deepEqual(calls.at(-1).body,{revision:5,action:'sync',source_etag:etag,snapshot_id:secondId});
          Object.assign(config,committed(id,1));
          SETTINGS_STATE.configs=['daily'];
          for (const source_state of ['invalid','missing']) {
            transport=()=>response(preview(1,{source_state,source:null,source_etag:null,can_sync:false}));
            await open(1); assert.ok(!follow.hidden && sync.hidden && pin.hidden);
            assert.match(status.textContent,/无效|缺失/);
            if (source_state==='invalid') dialog.close();
          }
          transport=()=>response(committed(null,1)); await follow.click();
          assert.deepEqual(calls.at(-1).body,{revision:6,action:'follow',source_etag:null,snapshot_id:id});
          assert.match(prompts[0],/更新快照/); assert.match(prompts[1],/改回跟随/);
          assert.doesNotMatch(timerConfigSelect(SETTINGS_STATE.timers[1],1),/disabled/);
          assert.equal(schedulerPayload().slots[1].snapshot_id,null);
        """)

    def test_stale_modal_and_local_edit_before_or_during_confirmation(self):
        self.js(r"""
          await loadSchedulerConfig(); const late=pending(); transport=()=>late.promise;
          const old=open(); await Promise.resolve(); close(); assert.ok(calls[0].signal.aborted);
          transport=()=>response(preview(1)); await open(1); dialog.listeners.close();
          late.resolve(response('gone',409)); await old;
          assert.match(status.textContent,/other/); assert.ok(!schedulerConflict && !sync.hidden);
          globalThis.isRunnerBusy=()=>true; syncTimerSnapshotLock(); await sync.click(); assert.ok(sync.disabled);
          globalThis.isRunnerBusy=()=>false; syncTimerSnapshotLock();
          window.confirm=()=>{SETTINGS_STATE.emulatorLaunchWait=12;return true;};
          await sync.click(); assert.match(status.textContent,/已变化/); close();
          await open(); assert.match(status.textContent,/尚未保存/); close();
          assert.equal(calls.length,2); assert.equal(SETTINGS_STATE.emulatorLaunchWait,12);
          await loadSchedulerConfig(); const next=pending(); transport=()=>next.promise;
          const reading=open(); await Promise.resolve(); SETTINGS_STATE.timers[1].minute=45;
          next.resolve(response(preview())); await reading;
          assert.ok(pin.hidden); assert.match(status.textContent,/刷新/); assert.equal(output.innerHTML,'');
        """)

    def test_new_draft_or_changed_sibling_never_adopts_a_snapshot_revision(self):
        self.js(r"""
          for (const draft of [true,false]) {
            await loadSchedulerConfig(); transport=()=>response(preview()); await open();
            const reply=pending(); transport=()=>reply.promise; const write=pin.click(); await Promise.resolve();
            const result=committed();
            if (draft) SETTINGS_STATE.timers[1].minute=55;
            else result.slots[1]={...config.slots[1],enabled:false};
            reply.resolve(response(result)); await write;
            assert.ok(schedulerConflict); assert.equal(schedulerRevision,5); assert.equal(schedulerBindings[0].id,null);
            assert.equal(SETTINGS_STATE.timers[1].minute,draft?55:0); close();
          }
          await loadSchedulerConfig(); const before=calls.length;
          transport=()=>Promise.reject(Error('lost'));
          await Promise.all([syncTimersToScheduler(),syncTimersToScheduler()]);
          assert.equal(calls.length,before+1); assert.ok(schedulerConflict);
        """)

    def test_wait_for_queued_timer_and_post_action_without_rebasing_a_preview(self):
        self.js(r"""
          await loadSchedulerConfig(); const put=pending(); transport=()=>put.promise;
          const writing=syncTimersToScheduler(); const pendingPanel=open(); await Promise.resolve();
          assert.equal(calls.length,1); const body=calls[0].body; body.revision=6;
          transport=()=>response(preview(0,{revision:6})); put.resolve(response(body));
          await Promise.all([writing,pendingPanel]);
          assert.match(calls.at(-1).url,/revision=6$/); assert.ok(!pin.hidden);
          transport=({body})=>({...response(body),headers:{get:()=>'7'}});
          await savePostAction('sleep'); await pin.click(); assert.match(status.textContent,/已变化/);
          assert.equal(calls.length,3); assert.equal(calls[2].url,'/api/post-action');
          assert.equal(schedulerRevision,7); assert.ok(!prompts.length);
        """)

    def test_bad_proofs_conflicts_and_ambiguous_writes_never_retry(self):
        self.js(r"""
          await loadSchedulerConfig();
          for (const patch of [{revision:9},{slot_index:1},{profile_name:'other'},{snapshot_id:id},
              {source_etag:'unquoted'},{source:{...summary,budget:{}}},{source:{...summary,risks:null}}]) {
            transport=()=>response(preview(0,patch)); await open(); await pin.click();
            assert.ok(pin.hidden && !output.innerHTML); assert.match(status.textContent,/重新载入/); close();
          }
          assert.equal(prompts.length,0);
          for (const fail of [()=>response('conflict',409),()=>response('challenge',428),()=>Promise.reject(Error('lost')),
                            ()=>response({...committed(),revision:12}),()=>response({...committed(),slots:[]}),
                            ()=>response(committed(null)),()=>response({...config,revision:6})]) {
            await loadSchedulerConfig(); transport=()=>response(preview()); await open(); transport=fail;
            const before=calls.length; await pin.click(); await pin.click(); await syncTimersToScheduler();
            assert.equal(calls.length,before+1); assert.equal(schedulerRevision,5); assert.ok(schedulerConflict);
            assert.match(status.textContent,/未自动重试.*重新载入/); assert.ok(pin.hidden); close();
            assert.equal(focus.at(-1),'[data-scheduler-refresh]');
          }
          await loadSchedulerConfig(); transport=()=>response('stale',409); await open();
          assert.ok(schedulerConflict && pin.hidden && !output.innerHTML);
        """)
