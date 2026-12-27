"""Exercise the browser's actual runner, status and reconnect code without a server."""

import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

HARNESS = r"""
const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict');
const requests=[], prompts=[], notices=[], errors=[], sockets=[], timers=[], elements={}, events={};
const frame=()=>new Promise(resolve=>setImmediate(resolve));
const state={runnerState:'Idle', selectedTask:0, profile:{name:'daily',tasks:[{id:'fight',type:'Fight'}]}};
const $=id=>elements[id]??={hidden:true,disabled:false,dataset:{},classList:{toggle(){}},
  querySelectorAll:()=>[],addEventListener(name,fn){this[name]=fn;},remove(){},contains:()=>false,setAttribute(){},
  focus(){},scrollIntoView(){},showModal(){this.open=true},close(){this.open=false},replaceChildren(){this.innerHTML=''}};
const context=vm.createContext({assert,$,state,requests,prompts,notices,errors,sockets,timers,events,frame,AbortController,
  cloneObject:v=>JSON.parse(JSON.stringify(v)),escapeHtml:String,clearTimeout(){},
  appUrl:require('./tests/app_url.cjs')(),
  document:{querySelector:selector=>selector.includes('runOnce')?$('once'):null,querySelectorAll:()=>[],
    addEventListener:(type,fn)=>{events[type]=fn}},
  setText:(id,text)=>$(id).textContent=text, renderSettingModeButtons(){},addLocalLog(){},collectTaskForm(){},
  BUSY_RUNNER_STATES:new Set(['Connecting','AppendingTasks','Running','Stopping']),
  window:{confirm:message=>{prompts.push(message);return context.accept;}},accept:true,
  showError:e=>errors.push(e),showNotice:message=>notices.push(message),wireAccess(){},checkAccess:async()=>false,
  location:{host:'fixture.invalid',protocol:'https:'},WebSocket:class {constructor(url){this.url=url;sockets.push(this);}},
  setTimeout:(fn,delay)=>{timers.push({fn,delay});return timers.length;},
  fetch:(path,options)=>new Promise((resolve,reject)=>requests.push({path,...options,reject,
    reply:(value,status=200,tag='')=>resolve({status,ok:status===200,headers:{get:()=>tag},json:async()=>value,text:async()=>String(status)})}))
});
let done=false;
process.on('beforeExit',()=>assert.ok(done,'unresolved UI operation'));
(async()=>{
  for(const name of ['core/api','views/basement/profiles','views/basement/taskList','views/basement/runReview',
                     'views/basement/runner','views/basement/queuePreview','views/basement/manualQueue','core/boot']) {
    await vm.runInContext(fs.readFileSync(`web/${name}.js`,'utf8'),context,{filename:name});
  }
  const setup=`wireRunReview();
    profileSession={name:'daily',tag:'"'+ '3'.repeat(64) +'"'};
    const hold={id:'b'.repeat(32),reason:'missing_receipt',since:'2026-12-24T01:02:03Z',can_acknowledge:true};
    const status=(review=hold,state='Failed')=>({state,review,appended_tasks:1,total_tasks:3});
    const last=()=>requests.at(-1);
    const cleared=status(null,'Stopped');`;
  await vm.runInContext('(async()=>{'+setup+fs.readFileSync(0,'utf8')+'})()',context);
})().then(()=>done=true,error=>{done=true;console.error(error);process.exitCode=1});
"""


MANUAL = r"""
  // Native form controls have separate rendering and Chrome tests. Here we
  // control resolution timing of every network call and confirmation instead.
  let form;
  globalThis.manualFormMarkup=(profile,draft)=>{form=cloneObject(draft);return 'form'};
  globalThis.syncManualForm=()=>{};
  globalThis.readManualForm=()=>cloneObject(form);
  state.currentView='basement';
  state.profile.tasks.push({id:'mall',type:'Mall'});
  const idle={...cleared,state:'Idle',start_token:'a'.repeat(32)};
  const preview={client_type:'Official',game_day:'2026-12-24',post_action:'无',risks:[],warnings:[],
    rows:[{type:'Fight',id:'fight',name:'作战',status:'ready',detail:'候选'}],
    budget:{medicine:0,stone:0,recruit:0,unknown:false,expedited:false,expiring:false,unlimited:false,shopping:false}};
  const plan={preview,changes:[],can_run:true,plan_id:'f'.repeat(64)};
  const accepted={state:'Connecting',current_profile:'daily',run_id:'d'.repeat(32)};
  const challenge={detail:{message:'风险',confirmation:'approved'}};
  applyRunnerStatus(idle); wireManualQueue(); openManualQueue();
  form.scope='single';form.anchor='fight';form.post_action='none';
  form.overrides=[{id:'fight',natural:true},{id:'mall',enabled:false}];
  const reviewNow=async()=>{
    const op=previewManual();assert.equal(last().path,'/api/queue/manual/preview');
    assert.equal(last().headers['If-Match'],profileSession.tag);
    assert.ok(!last().headers['X-MAA-Start-Token']);last().reply(plan);await op;
    assert.equal($('manualStart').disabled,false);
  };
"""


@unittest.skipUnless(shutil.which("node"), "node is not available")
class RunReviewFrontendTest(unittest.TestCase):
    def run_js(self, script):
        result = subprocess.run(["node", "-e", HARNESS], input=script, cwd=ROOT, capture_output=True,
                                encoding="utf-8", timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)

    def test_manual_preview_stale_response_reopen_and_service_refusal(self):
        self.run_js(MANUAL + r"""
          const pending=previewManual(), old=last();
          closeManual();assert.ok(old.signal.aborted && manualQueueActive());
          const fresh=runProfile();assert.equal(last().path,'/api/queue/manual/preview');
          old.reply(plan);await pending;assert.ok($('manualStart').disabled);
          last().reply({...plan,can_run:false});await fresh;
          await startManual();assert.equal(requests.length,2);
          await reviewNow();form.post_action=null;$('manualForm').change();
          assert.equal($('manualResult').innerHTML,'');assert.ok($('manualStart').disabled);
          await startManual();assert.equal(requests.length,3);
          await reviewNow();const denied=startManual();last().reply({},400);await denied;
          assert.ok($('manualStart').disabled);assert.equal(form.overrides.length,2);
          assert.ok(requests.every(r=>r.method==='POST'));
        """)

    def test_manual_review_waits_for_existing_debounce_without_writing_or_flushing_itself(self):
        self.run_js(MANUAL + r"""
          closeManual();scheduleSave();openManualQueue();
          const op=previewManual();await frame();assert.equal(requests.length,0);
          assert.ok($('manualStart').disabled);assert.match($('manualStatus').textContent,/自动保存/);
          const timer=timers.find(t=>t.delay===500);timer.fn();await frame();assert.equal(requests.length,1);
          assert.equal(last().method,'PUT');const tag='"'+'6'.repeat(64)+'"';
          last().reply(cloneObject(state.profile),200,tag);await frame();
          assert.equal(requests.length,2);assert.equal(last().path,'/api/queue/manual/preview');
          assert.equal(last().headers['If-Match'],tag);last().reply(plan);await op;
          assert.ok(!$('manualStart').disabled);accept=false;await startManual();assert.equal(requests.length,2);
          assert.ok(!$('manualStart').disabled);assert.equal(profileSession.deferred,null);
        """)

    def test_debounce_replacement_or_cancel_invalidates_wait_without_replaying(self):
        self.run_js(MANUAL + r"""
          closeManual();scheduleSave();openManualQueue();
          const op=previewManual();scheduleSave();await op;
          assert.equal(requests.length,0);assert.ok($('manualStart').disabled);
          assert.match($('manualStatus').textContent,/取消/);
          closeManual();openManualQueue();const wait=previewManual();closeManual();cancelProfileTimers();
          await wait;timers.filter(t=>t.delay===500).forEach(t=>t.fn());await frame();
          assert.equal(requests.length,0);assert.equal(manualPanel,null);assert.equal(prompts.length,0);
        """)

    def test_manual_drop_warning_uses_only_reviewed_non_skipped_rows(self):
        self.run_js(MANUAL + r"""
          form.overrides[0].drop_targets={};
          form.overrides.push({id:'other',target_stock:{30011:200}});
          preview.rows.push({id:'other',type:'Fight',name:'已达标',status:'skipped',detail:'跳过'});
          await reviewNow(); accept=false; await startManual();
          assert.match(prompts.at(-1),/1 项将替换或清空原材料停止条件/);
          assert.equal(requests.length,1);
          assert.ok($('manualQueueDialog').open);
        """)

    def test_manual_generation_revision_and_draft_rechecked_across_confirmation(self):
        self.run_js(MANUAL + r"""
          await reviewNow(); applyRunnerStatus({...idle,start_token:'c'.repeat(32)});
          await startManual();assert.equal(requests.length,1);
          await reviewNow();const operation=startManual();await startManual();closeManual();
          assert.ok($('manualQueueDialog').open);assert.equal(requests.length,3);
          assert.equal(last().headers['X-MAA-Start-Token'],'c'.repeat(32));
          profileSession.tag='"'+'b'.repeat(64)+'"';last().reply(challenge,428);await operation;
          assert.equal(requests.length,3);assert.ok($('manualStart').disabled);
          await reviewNow();window.confirm=()=>{form.overrides=[];return true};
          await startManual();assert.equal(requests.length,4);
          assert.match($('manualStatus').textContent,/变化/);
        """)

    def test_manual_428_retry_preserves_body_and_consumes_only_accepted_range(self):
        self.run_js(MANUAL + r"""
          changeManualSource('pin');await reviewNow();accept=false;await startManual();
          assert.equal(requests.length,1);assert.equal(form.overrides.length,2);accept=true;
          const op=startManual(), first=last();assert.equal(first.path,'/api/queue/manual/run');
          first.reply(challenge,428);await frame();assert.equal(requests.length,3);
          assert.equal(last().body,first.body);assert.equal(last().headers['X-MAA-Confirmation'],'approved');
          last().reply(accepted);await frame();assert.equal(last().path,'/api/status');
          last().reply({...idle,start_token:'b'.repeat(32)});await op;
          assert.ok(manualQueueActive() && !$('manualQueueDialog').open);
          state.profile.tasks[0].type='Recruit';openManualQueue();
          assert.equal(manualPanel.profile.tasks[0].type,'Fight');
          assert.equal(form.scope,'all');assert.equal(form.post_action,null);
          assert.equal(form.overrides.length,1);assert.equal(form.overrides[0].id,'mall');
          clearManualSession();assert.ok(!manualQueueActive()&&!$('manualQueueDialog').open);
        """)

    def test_manual_conflict_and_lost_start_do_not_reissue_or_claim_success(self):
        self.run_js(MANUAL + r"""
          await reviewNow();const start=startManual();last().reject(Error('network'));await start;
          assert.equal(last().path,'/api/status');last().reply(idle);await frame();
          assert.match($('manualStatus').textContent,/结果未确认/);assert.equal(form.overrides.length,2);
          await startManual();assert.equal(requests.length,3);
          const previewOp=previewManual();last().reply({},412);await previewOp;
          assert.ok(profileSession.conflict && $('profileConflictDialog').open);
          assert.equal(requests.filter(r=>r.path==='/api/queue/manual/run').length,1);
          assert.ok($('manualStart').disabled);
        """)

    def test_holds_block_only_new_work_not_edit_preview_or_stop(self):
        self.run_js(r"""
          applyRunnerStatus(status());
          assert.ok(!$('runReviewPanel').hidden && $('runButton').disabled && $('once').disabled);
          assert.match($('runReviewReason').textContent,/回执/);
          assert.match($('runReviewSince').textContent,/2026-12-24 01:02:03 UTC/);
          assert.equal(state.runnerState,'Failed');
          assert.ok(!isProfileEditingLocked() && !$('addTaskButton').disabled && !$('queuePreviewButton').disabled);
          await assert.rejects(runProfile(),/复核/);
          await runTaskOnce(0); assert.match(errors.pop().message,/复核/);
          for(const path of ['/api/run','/api/queue/manual/run','/api/profiles/daily/run','/api/tools/run','/api/copilot/run','/api/copilot/start']) {
            await assert.rejects(api(path,{method:'POST'}),/复核/);
          }
          assert.equal(requests.length,0);
          for(const [path,method] of [['/api/queue/preview','POST'],['/api/queue/manual/preview','POST'],['/api/profiles/daily','PUT'],['/api/tools/stop','POST']]) {
            const ok=api(path,{method});assert.equal(last().path,path); last().reply({});await ok;
          }
          applyRunnerStatus(status({...hold,can_acknowledge:false},'Running'));
          assert.ok($('runReviewAcknowledge').disabled && !$('runButton').disabled);
          assert.equal($('runButton').textContent,'停止');
          assert.match($('runReviewWait').textContent,/维护/);
          await acknowledgeRunReview(); assert.equal(prompts.length,0);
          const stopping=stopRun(); assert.equal(last().path,'/api/stop'); last().reply({});await frame();
          assert.equal(requests.at(-2).path,'/api/status');requests.at(-2).reply(status());
          assert.equal(last().path,'/api/adb/devices');last().reject(Error('offline'));await stopping;
          assert.equal(state.runReview.id,hold.id);assert.match($('adbStatus').textContent,/失败/);
          assert.ok(!$('runReviewAcknowledge').disabled && $('runButton').disabled);
        """)

    def test_post_is_explicit_single_use_and_serializes_concurrent_reads(self):
        self.run_js(r"""
          applyRunnerStatus(status());accept=false;
          await $('runReviewAcknowledge').click();
          assert.match(prompts[0],/核查设备.*资源消耗/);assert.match(prompts[0],/不会重试.*续跑.*后置/);
          assert.equal(requests.length,0);
          accept=true;const stale=refreshRunnerStatus();const confirm=$('runReviewAcknowledge').click();
          assert.equal(last().path,'/api/runner/review');assert.equal(last().method,'POST');
          assert.deepEqual(JSON.parse(last().body),{id:hold.id});assert.equal(last().redirect,'error');
          assert.ok($('runReviewAcknowledge').disabled);await acknowledgeRunReview();
          await refreshRunnerStatus();await refreshRunnerStatus();
          assert.equal(requests.length,2);last().reply(cleared);await frame();
          assert.equal(requests.length,3);assert.equal(last().path,'/api/status');last().reply(cleared);await confirm;
          requests[0].reply(status());await stale;
          assert.equal(state.runReview,null);assert.equal(state.runnerState,'Stopped');
          assert.ok($('runReviewPanel').hidden && !$('runButton').disabled && !$('once').disabled);
          assert.equal(requests.filter(r=>r.method==='POST').length,1);
          assert.match(notices[0],/已解除/);
        """)

    def test_conflict_refreshes_the_record_without_resubmitting_or_reauthorizing(self):
        self.run_js(r"""
          applyRunnerStatus(status());const conflict=acknowledgeRunReview();last().reply({},409);await frame();
          assert.equal(last().path,'/api/status');assert.equal(last().cache,'no-store');
          assert.ok($('runReviewAcknowledge').disabled);await acknowledgeRunReview();
          const next={...hold,id:'d'.repeat(32),reason:'disconnected',since:null};
          last().reply(status(next));await conflict;assert.match(notices[0],/未重发/);
          assert.equal(state.runReview.id,next.id);assert.match($('runReviewReason').textContent,/设备/);
          assert.equal($('runReviewSince').textContent,'');
          const wrong=acknowledgeRunReview();last().reply({detail:{message:'unsafe',confirmation:'token'}},428);
          await frame();assert.equal(last().path,'/api/status');last().reply(status(next));
          await assert.rejects(wrong,/428/);assert.equal(prompts.length,2);assert.equal(requests.length,4);
          assert.equal(JSON.parse(requests[2].body).id,next.id);
          assert.ok(requests.every(r=>!r.headers['X-MAA-Confirmation']));
        """)

    def test_unverified_status_cannot_clear_the_hold_and_bad_ids_are_not_sent(self):
        self.run_js(r"""
          applyRunnerStatus(status({...hold,id:'<invalid>',reason:'toString'}));
          await acknowledgeRunReview();assert.equal(requests.length,0);assert.equal(prompts.length,0);
          assert.match($('runReviewReason').textContent,/结果未确认/);
          applyRunnerStatus(status());const lost=acknowledgeRunReview();last().reject(Error('lost'));await frame();
          assert.equal(last().path,'/api/status');last().reply({state:'Idle'});await assert.rejects(lost,/不完整/);
          assert.ok($('runReviewAcknowledge').disabled && !$('eventConnectionWarning').hidden);
          assert.equal(state.runReview.id,hold.id);await acknowledgeRunReview();assert.equal(requests.length,2);
          const read=$('runReviewRefresh').click();last().reply(cleared);await read;
          assert.ok($('runReviewPanel').hidden && $('eventConnectionWarning').hidden);
          assert.equal(requests.filter(r=>r.method==='POST').length,1);
        """)

    def test_newer_status_wins_and_blocks_an_outstanding_approval(self):
        self.run_js(r"""
          applyRunnerStatus(cleared);
          const start=api('/api/run',{method:'POST'}),old=refreshRunnerStatus(),fresh=refreshRunnerStatus();
          requests[2].reply(status());await fresh;requests[1].reply(cleared);await old;
          assert.ok($('runButton').disabled);assert.equal(state.runnerState,'Failed');
          requests[0].reply({detail:{message:'test',confirmation:'token'}},428);
          await assert.rejects(start,/复核/);assert.equal(prompts.length,0);assert.equal(requests.length,3);
        """)

    def test_acknowledgment_does_not_resume_starts_waiting_before_the_hold(self):
        self.run_js(r"""
          applyRunnerStatus(cleared);
          let release;
          profileSession.pending=new Promise(resolve=>{release=resolve;});
          saveProfile=async()=>{await profileSession.pending;return state.profile;};
          const batch=runProfile(),single=runTaskOnce(0),challenge=api('/api/run',{method:'POST'});
          assert.equal(requests.length,1);
          applyRunnerStatus(status());applyRunnerStatus(cleared);
          last().reply({detail:{message:'stale',confirmation:'token'}},428);release();
          await Promise.all([assert.rejects(batch,/保护状态已变化/),single,assert.rejects(challenge,/保护状态已变化/)]);
          assert.match(errors.pop().message,/保护状态已变化/);
          assert.equal(requests.length,1);assert.equal(prompts.length,0);
        """)

    def test_reconnect_is_read_only_and_cannot_invent_a_server_stop(self):
        self.run_js(r"""
          applyRunnerStatus(status(null,'Running'));checkAccess=async()=>true;
          connectEvents();sockets[0].onopen();sockets[0].onclose();
          assert.equal(state.runnerState,'Running');assert.equal(state.runReview,null);
          assert.ok(!$('eventConnectionWarning').hidden && !$('runButton').disabled);
          assert.match($('runnerConnectionHint').textContent,/可能仍在运行/);
          assert.equal(requests.length,0);assert.equal(timers[0].delay,2000);
          await timers[0].fn();sockets[1].onopen();sockets[0].onclose();sockets[0].onopen();
          assert.equal(requests.length,1);assert.equal(last().path,'/api/status');
          assert.equal(last().method??'GET','GET');last().reply(status());await frame();
          assert.ok($('eventConnectionWarning').hidden && !$('runReviewPanel').hidden);
          assert.equal(state.runReview.id,hold.id);assert.equal(timers.length,1);
        """)

    def test_idle_token_covers_approval_but_never_preview_or_stop_and_cannot_be_downgraded(self):
        self.run_js(r"""
          const token='9'.repeat(32);
          applyRunnerStatus({...cleared,start_token:token});
          const job=api('/api/tools/run',{method:'POST'});
          assert.equal(last().headers['X-MAA-Start-Token'],token);
          last().reply({detail:{message:'test',confirmation:'yes'}},428);await frame();
          assert.equal(last().headers['X-MAA-Start-Token'],token);
          last().reply({ok:true});await job;
          for(const url of ['/api/queue/preview','/api/stop']) {
            const safe=api(url,{method:'POST'});
            assert.equal(last().headers['X-MAA-Start-Token'],undefined);
            last().reply({ok:true});await safe;
          }
          assert.throws(()=>applyRunnerStatus(cleared),/不完整/);
          applyRunnerStatus({...cleared,start_token:null});
          assert.ok($('runButton').disabled);
          const refresh=timers.find(t=>t.delay===1500);assert.ok(refresh);
          refresh.fn();assert.equal(last().path,'/api/status');
          last().reply({...cleared,start_token:'8'.repeat(32)});await frame();
          assert.ok(!$('runButton').disabled);
        """)

    def test_lost_initial_or_approved_start_invalidates_idle_and_only_reads_status(self):
        self.run_js(r"""
          applyRunnerStatus(cleared);
          for (const approve of [false,true]) {
            requests.length=0;
            const start=api('/api/profiles/daily/run',{method:'POST'});
            if (approve) {
              last().reply({detail:{message:'risk',confirmation:'one'}},428);await frame();
              assert.equal(last().headers['X-MAA-Confirmation'],'one');
            }
            last().reject(Error('transport lost'));await assert.rejects(start,/未自动重发/);
            assert.equal(requests.length,approve?3:2);assert.equal(last().path,'/api/status');
            assert.equal(last().method??'GET','GET');assert.ok(!last().headers['X-MAA-Confirmation']);
            assert.ok($('runButton').disabled && !$('eventConnectionWarning').hidden);
            await assert.rejects(api('/api/tools/run',{method:'POST'}),/未确认/);
            last().reply(status(null,'Running'));await frame();
            assert.equal($('runButton').textContent,'停止');assert.ok(!$('runButton').disabled);
            assert.equal(requests.filter(r=>r.method==='POST').length,approve?2:1);
            applyRunnerStatus(cleared);
          }
          assert.equal(prompts.length,1);
        """)
