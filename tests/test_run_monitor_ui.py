"""Run monitor and confirmed limit reductions with mocked network and timers."""
from pathlib import Path
import shutil
import subprocess
import unittest


BOOT = r"""
const fs = require('node:fs'), vm = require('node:vm');
const elements = {}, document = {hidden:false, getElementById:id=>elements[id]??={
  classList:{toggle(){}}, textContent:'', innerHTML:'', scrollTop:0, focus(){},
  setAttribute(){},removeAttribute(){}, querySelectorAll(){return []},replaceChildren(){this.innerHTML=''}
}};
const timers = new Map(); let tick=0;
const ctx = vm.createContext({assert:require('node:assert/strict'),document,window:{},AbortController,URLSearchParams,
  setTimeout(fn,delay){timers.set(++tick,{fn,delay});return tick},clearTimeout(id){timers.delete(id)},timers});
for(const name of ['core/storage','core/state','tasks/index','views/tools/index',
    'views/tools/fightChart','views/tools/fightHeat','views/tools/fightRanking','views/tools/fightBreakdown','views/tools/fightStats',
    'views/tools/infrastReview','views/tools/runRecovery','views/tools/runHistory','views/tools/records','views/basement/runMonitor']){
  vm.runInContext(fs.readFileSync('web/'+name+'.js','utf8'), ctx, {filename:name});
}
vm.runInContext(fs.readFileSync(0,'utf8'),ctx).then(()=>console.log('done')).catch(e=>{console.error(e); process.exitCode=1});
"""

BODY = r"""
let profileSession={name:'test',tag:'"saved"',savedVersion:1},profileEditVersion=1;
state.profile={name:'test'};toolsScope=currentToolsScope();toolsIdentity='a'.repeat(64);
const at='2026-12-27T15:00:00Z', id='2'.repeat(32), as_of='2026-12-27T15:02:03Z';
const room={facility:'Dorm',index:1,visits:2,elapsed_ms:null,operators:1,confirms:2,issues:[]};
const step={order:1,attempt:1,status:'running',kind:'Infrast',started_at:at,recent_room:0,
  infrast:{rooms:[room],process:[{facility:'Dorm',errors:5,recovered:5}],plan_index:5,truncated:false}};
const run={id,day:'2026-12-27',source:'scheduled',status:'running',simulated:false,started_at:at,steps:[step],
  schedule:{slot:6,time:'22:05',mode:'follow',once:false,force:false}};
const receipts={run_id:id,recruit:{detected:1,result:1,special:0,preserved:1,confirm:0,error:0,refreshed:0,truncated:false},
  fights:[{stage:'1-7',stars:3,rounds:1,battles:2,sanity:12,sanity_known:true,medicine:0,expiring_medicine:0,stone:0,
    drops:[{name:'固源岩',quantity:3}]}]};
const payload={identity:toolsIdentity,run,receipts,as_of};
const content=$('runMonitorContent'),note=$('runMonitorStatus');
const calls=[];function api(url,options){return new Promise((resolve,reject)=>calls.push({url,options,resolve,reject}))}
const open=()=>runMonitor={session:profileSession};open();
(async()=>{
"""


@unittest.skipUnless(shutil.which('node'), 'node is not available')
class RunMonitorTest(unittest.TestCase):
    def js(self, code):
        result = subprocess.run(['node', '-e', BOOT], cwd=Path(__file__).resolve().parents[1],
                                input=BODY + code + '\n})();', capture_output=True, encoding='utf-8', timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'done')

    def test_live_fight_requires_confirmation_and_one_post_per_offer(self):
        self.js(r"""
        const limit={token:'b'.repeat(32),times:8,medicine:2};
        const live={...run,source:'manual',steps:[{...step,kind:'Fight'}]};
        const show=async row=>{
          const reading=refreshRunMonitor();
          calls.at(-1).resolve({...payload,run:row,fight_limit:limit});
          await reading;
        };
        const form=$('runLimit'), times=$('runLimitTimes'), med=$('runLimitMedicine');
        await show({...live,source:'scheduled'});assert.equal(form.hidden,true);
        await show({...live,simulated:true});assert.equal(form.hidden,true);
        await show(live);assert.equal(form.hidden,false);
        assert.equal(times.value,'8');assert.equal(med.max,'2');
        form.open=true;times.value='4';await show(live);
        assert.equal(times.value,'4');assert.equal(form.open,true);
        const before=calls.length;
        window.confirm=()=>false;await lowerRunLimit();assert.equal(calls.length,before);
        window.confirm=()=>true;med.value='3';await lowerRunLimit();assert.equal(calls.length,before);
        med.value='0';const reducing=lowerRunLimit();await lowerRunLimit();
        assert.equal(calls.length,before+1);
        const post=calls.at(-1);
        assert.equal(post.url,'/api/execution/reduce-fight?profile_name=test');
        assert.equal(post.options.method,'POST');
        assert.equal(post.options.headers['If-Match'],profileSession.tag);
        assert.equal(post.options.headers['X-MAA-Tools-Identity'],toolsIdentity);
        assert.deepEqual(JSON.parse(post.options.body),{run_id:id,token:limit.token,times:4,medicine:0});
        post.resolve({accepted:true});await reducing;
        assert.match($('runLimitStatus').textContent,/核心已接受/);
        assert.equal(form.hidden,true);assert.ok(!calls.at(-1).options.method);
        calls.at(-1).resolve(payload);await Promise.resolve();await Promise.resolve();
        await lowerRunLimit();assert.equal(calls.length,before+2);
        disconnectRunMonitor();assert.equal($('runLimitStatus').textContent,'');
        """)

    def test_relogin_retry_and_confirm_are_distinct_monitor_snapshots(self):
        self.js(r"""
        const stamp=seconds=>'2026-12-27T15:0'+Math.floor(seconds/60)+':'+String(seconds%60).padStart(2,'0')+'Z';
        const wake={order:1,attempt:1,kind:'StartUp',status:'completed',started_at:at,ended_at:stamp(5)};
        const base={...step,order:2,status:'unconfirmed',reason:'login_expired',started_at:stamp(5),ended_at:stamp(10)};
        const login={...wake,attempt:2,status:'running',started_at:stamp(12),ended_at:null};
        const retry={...step,order:2,attempt:2,started_at:stamp(45)};
        const show=async(steps,final=false)=>{
          const read=refreshRunMonitor();const call=calls.at(-1);assert.ok(!call.options.method && !call.options.body);
          call.resolve({...payload,run:{...run,status:final?'completed':'running',ended_at:final?as_of:null,steps}});
          await read;return content.innerHTML;
        };
        const first=await show([wake,base,login]);
        assert.match(first,/等待确认/);assert.match(first,/重登：执行中（已用 1 分 51 秒）/);
        assert.doesNotMatch(first,/受阻项已恢复|重试已成功/);
        const completed={...login,status:'completed',ended_at:stamp(44)};
        const next=await show([wake,base,completed,retry]);
        assert.match(next,/重登：已完成（耗时 32 秒）.*重试：执行中（已用 1 分 18 秒）/);
        assert.doesNotMatch(next,/受阻项已恢复/);
        const done={...retry,status:'completed',ended_at:stamp(120)};
        assert.match(await show([wake,base,completed,done]),/尚未确认恢复/);
        const final=await show([wake,{...base,status:'recovered'},completed,done],true);
        assert.match(final,/受阻项已恢复/);assert.match(final,/重试：已完成（耗时 1 分 15 秒）/);
        assert.doesNotMatch(final,/等待确认|再次登录失效/);assert.equal(calls.length,4);assert.equal(timers.size,0);
        disconnectRunMonitor();assert.equal(content.innerHTML,'');
        """)

    def test_running_timer_uses_server_clock_and_only_one_request_then_stops(self):
        self.js(r"""
        const first=refreshRunMonitor(); await refreshRunMonitor();
        assert.equal(calls.length,1);
        const {url,options}=calls[0];
        assert.equal(url,'/api/execution/latest?profile_name=test&identity='+toolsIdentity);
        assert.equal(options.cache,'no-store');assert.equal(options.headers['If-Match'],profileSession.tag);
        assert.ok(!options.method && !options.body && !options.headers['X-MAA-Start-Token']);
        calls[0].resolve(payload); await first;
        for(const s of ['已用 2 分 3 秒','定时 #6','派发班次 #6','最近进房：宿舍 02','流程异常 5 次后续子链完成',
          '保留标签 1','未见确认信号','1 批 · 2 场','最近 3 ★','理智 12','源石 0','固源岩 × 3']) assert.ok(content.innerHTML.includes(s),s);
        assert.equal(timers.size,1); const timer = timers.get(runMonitor.timer);
        assert.equal(timer.delay,4000);const next=timer.fn();
        calls[1].resolve({...payload,run:{...run,status:'completed',ended_at:as_of,
          steps:[{...step,status:'completed',ended_at:as_of}]}});await next;
        assert.match(note.textContent,/最近一轮/);assert.doesNotMatch(content.innerHTML,/最近进房/);
        assert.equal(timers.size,0);
        """)

    def test_monitor_separates_host_sync_and_native_scans_without_exposing_raw_errors(self):
        self.js(r"""
        const base = {...step, status:'unconfirmed', reason:'missing_receipt', ended_at:as_of};
        const steps = [{...base, kind:'Depot'}, {...base, kind:'UserDataUpdate', order:2, message:'private'},
          {...base, kind:'OperBox', order:3, status:'failed', reason:'storage_error'}];
        const html = monitorContent(projectRun({...run, status:'unconfirmed', reason:'missing_receipt',
          ended_at:as_of, steps}), as_of);
        for (const word of ['仓库识别','未确认完整识别数据','干员箱识别','识别结果或周期写入失败',
          '一图流练度同步','未确认一图流同步结果','缺少完整回执']) assert.ok(html.includes(word), word);
        assert.doesNotMatch(html,/缺少核心回执|private/);
        assert.match(runReasonSuffix({...steps[0],ended_at:null}),/缺少核心回执/);
        assert.match(runReasonSuffix({...steps[1],reason:'not_due'}),/本周期已更新/);
        assert.match(runReasonSuffix({...steps[1],reason:'task_error'}),/请查看运行日志/);
        """)

    def test_monitor_projects_saved_labels_without_guessing_the_queue_order(self):
        self.js(r"""
        state.profile.tasks=[{name:'错误条目'},{name:'<a>一班 & 二班'}];
        const first=refreshRunMonitor();
        calls[0].resolve({...payload,task_positions:[2],run:{...run,status:'failed',ended_at:as_of,steps:[
          {...step,status:'failed',reason:'append',ended_at:as_of}]}});
        await first;
        assert.match(content.innerHTML,/<bdi>&lt;a&gt;一班 &amp; 二班<\/bdi>/);
        assert.doesNotMatch(content.innerHTML,/<a>|错误条目/);
        for(const bad of [undefined,[],[0],[-1],[3],['2'],[{}]]) assert.equal(monitorTaskTitle(step,bad),'');
        state.profile.tasks[1].name='bad\u202ename';
        assert.equal(monitorTaskTitle(step,[2]),'');
        state.profile.tasks[1].name='🐮'.repeat(80);
        assert.equal(monitorTaskTitle(step,[2]),' · <bdi>'+'🐮'.repeat(64)+'…</bdi>');
        """)

    def test_issue_links_use_positions_not_shared_order_and_exclude_recovered_or_simulated_steps(self):
        self.js(r"""
        const end={...step,status:'completed',ended_at:as_of};
        const unknown={...end,kind:'Fight',status:'unconfirmed',reason:'missing_receipt'};
        const bad={...end,kind:'Fight',status:'failed',attempt:2,reason:'task_error'};
        const done={...run,source:'queue',status:'partial',steps:[end,unknown,bad,unknown,bad],ended_at:as_of};
        state.profile.tasks=[{name:'<b>日常队列</b>'}];
        const html=monitorContent(projectRun(done),as_of,null,[],null,[1]);
        const nav=html.split('</nav>')[0];
        assert.match(nav,/需核对的步骤 · 4 项/);
        assert.match(nav,/另有 1 项/);
        assert.match(nav,/未确认 · 缺少核心回执/);
        assert.match(nav,/第 2 次[\s\S]*失败 · 任务错误/);
        assert.match(nav,/&lt;b&gt;日常队列&lt;\/b&gt;/);
        assert.deepEqual([...nav.matchAll(/data-monitor-jump="(\d+)"/g)].map(m=>m[1]),['1','2','3','4']);
        for(const other of [{...done,simulated:true},{...done,status:'running'},
              {...done,steps:[end,{...end,status:'skipped'}]}]) {
          assert.doesNotMatch(monitorContent(projectRun(other),as_of,null),/data-monitor-jump/);
        }
        """)

    def test_monitor_points_to_incomplete_legacy_room_and_assistant_evidence(self):
        self.js(r"""
        const legacy={...step,status:'completed',ended_at:as_of,infrast:{...step.infrast,
          planned:{Dorm:['skip','auto','skip','roster']},assistant:'failed'}};
        const old=projectRun({...run,status:'completed',ended_at:as_of,steps:[legacy]});
        const nav=monitorContent(old,as_of,null).split('</nav>')[0];
        assert.match(nav,/需核对的步骤 · 1 项/);
        assert.match(nav,/未确认/);
        assert.match(nav,/宿舍 4 未见换班确认 · 更换助理失败/);
        assert.doesNotMatch(nav,/宿舍 [123] 未见换班确认/);
        """)

    def test_close_hide_disconnect_and_late_same_name_sessions(self):
        self.js(r"""
        const first=refreshRunMonitor();closeRunMonitor();assert.ok(calls[0].options.signal.aborted);
        open();const second=refreshRunMonitor();calls[1].resolve({...payload,run:null});await second;
        calls[0].resolve(payload);await first;
        assert.match(note.textContent,/没有逐轮/);assert.equal(content.innerHTML,'');
        const third=refreshRunMonitor();profileSession={...profileSession};calls[2].resolve(payload);await third;
        assert.equal(content.innerHTML,'');assert.equal(timers.size,0);
        open();const fourth=refreshRunMonitor();document.hidden=true;pauseRunMonitor();await refreshRunMonitor();
        calls[3].resolve(payload);await fourth;assert.equal(calls.length,4);assert.equal(content.innerHTML,'');
        document.hidden=false;const fifth=refreshRunMonitor();calls[4].resolve(payload);await fifth;
        state.eventsDisconnected=true;disconnectRunMonitor();await refreshRunMonitor();
        assert.equal(calls.length,5);assert.equal(timers.size,0);assert.equal(content.innerHTML,'');assert.match(note.textContent,/断开/);
        """)

    def test_stale_scope_identity_version_errors_and_offline_states_drop_old_results(self):
        self.js(r"""
        for(const wrong of [{identity:'other'},{as_of:'unknown'},{run:{...run,id:'<tag>'}}, {run:{...run,day:'2026-02-29'}}]){
          content.innerHTML='old';const read=refreshRunMonitor();calls.at(-1).resolve({...payload,...wrong});await read;
          assert.equal(content.innerHTML,'');assert.match(note.textContent,/已清除/);
        }
        for(const status of [409,412,501,500]){
          const read=refreshRunMonitor();calls.at(-1).reject({status,message:'secret'});await read;
          assert.doesNotMatch(note.textContent,/secret/);assert.equal(timers.size,0);
        }
        const changed=refreshRunMonitor();profileSession.tag='other';calls.at(-1).resolve(payload);await changed;
        assert.equal(content.innerHTML,'');const n=calls.length;profileEditVersion++;
        await refreshRunMonitor();profileEditVersion--;profileSession.conflict=true;await refreshRunMonitor();assert.equal(calls.length,n);
        """)

    def test_no_unknown_fields_or_foreign_real_costs_and_no_untrusted_html(self):
        self.js(r"""
        const html=(data,linked=receipts)=>monitorContent(projectRun(data),as_of,linked,data.steps);
        for(const simulated of [true,null]) assert.doesNotMatch(html({...run,simulated}),/固源岩|宿舍 02|保留标签/);
        assert.doesNotMatch(html(run,{...receipts,run_id:'other'}),/固源岩|保留标签/);
        const malformed=html(run,{...receipts,recruit:{...receipts.recruit,confirm:true},
          fights:[{...receipts.fights[0],stage:'<img>',drops:[{name:'<script>',quantity:3}],uncertain_rounds:true,
          sanity_known:false,medicine:null}]});
        assert.match(malformed,/结算待核/);assert.match(malformed,/部分未知/);assert.match(malformed,/药剂 未知/);
        assert.doesNotMatch(malformed,/<img>|<script>|保留标签/);
        """)

    def test_next_candidate_filters_conflicts_foreign_profiles_and_stale_lookups(self):
        self.js(r"""
        const plan={byIndex:new Map([[0,{profile_name:'other'}],[1,{profile_name:'test',mode:'snapshot'}]]),blocked:true,
          rows:[{status:'candidate',slot_index:0},{status:'conflict',slot_index:1},{status:'occupied',slot_index:1},
            {status:'candidate',slot_index:1,scheduled_at:'2026-12-28 02:05',offset:'+08:00'}]};
        assert.match(monitorCandidate(plan,'test'),/#2.*固定快照.*02:05.*保护/);
        assert.match(monitorCandidate(plan,'missing'),/无定时/);
        Object.assign(globalThis,{schedulerInputs:()=>1, schedulerSavedInputs:1, schedulerRevision:5, schedulerRequest:1,
          schedulerLegacy:false,schedulerEditingBlocked:()=>false,schedulerSnapshotSaving:false,schedulerValidationMessage:'',
          readTimerForecast:()=>plan});
        const read=requestMonitorForecast();assert.equal(calls[0].url,'/api/scheduler/forecast?revision=5');
        invalidateMonitorForecast('stale');calls[0].resolve(plan);await read;
        assert.equal($('runMonitorForecast').textContent,'stale');assert.equal(timers.size,0);
        """)
