"""Native task-list actions and asynchronous copy flows with controlled replies."""
import shutil
import subprocess
import unittest
from pathlib import Path


HARNESS = r"""
const fs=require('node:fs'), vm=require('node:vm'), assert=require('node:assert/strict');
const nodes={}, notices=[], calls=[], timers=new Set(), focus=[];
const node=id=>nodes[id]??={id, value:'', open:false, disabled:false, items:[], dataset:{},
  showModal(){this.open=true},close(){this.open=false},replaceChildren(...rows){this.items=rows;this.value=''},
  add(item){this.items.push(item)},appendChild(item){this.items.push(item)},scrollIntoView(){},
  focus(){focus.push(id)},classList:{toggle(){}}};
const context=vm.createContext({assert,calls,timers,notices,focus,node,AbortController,
  window:{confirm:()=>context.agree},agree:true,document:{getElementById:node,createElement:()=>({})},
  setTimeout:fn=>{timers.add(fn);return fn},clearTimeout:fn=>timers.delete(fn),
  MaaStorage:{get:()=>null}, Option:class{constructor(text,value){this.text=text;this.value=value}},
  fetch:(url,options)=>new Promise((resolve,reject)=>{
    options.signal.addEventListener('abort',()=>reject(Error('aborted')));
    calls.push({url,...options,reject,reply:(value,status=200)=>resolve({status,ok:status===200,json:async()=>value,
      text:async()=>'PRIVATE ERROR'})});
  }),showToast:msg=>notices.push(msg),profileLabel:String,isRunnerBusy:()=>context.busy,busy:false});
for (const file of ['core/state','core/api','tasks/index','views/basement/profiles','views/basement/taskList',
                    'views/basement/taskEditor','views/basement/taskCopy']) {
  vm.runInContext(fs.readFileSync('web/'+file+'.js','utf8'),context,{filename:file});
}
const setup=`
  const tag=JSON.stringify('a'.repeat(64)),targetTag=JSON.stringify('b'.repeat(64));
  const session=profileSession={name:'daily',tag,savedVersion:0};
  const tasks=[{id:'startup',type:'StartUp',params:{account_name:'PRIVATE'},enabled:false},
    {id:'fight',name:'材料',type:'Fight',params:{stage_plan:['1-7'],medicine:9},strategy:{days:[1]},enabled:true},
    {id:'rogue',type:'Roguelike',params:{},enabled:false}];
  state.currentView='basement';state.profiles=['daily','other','third'];state.selectedTask=1;
  state.profile={name:'daily',tasks,hidden_builtins:['award'],adb:{client_type:'YoStarJP'}};
  const initial=JSON.stringify(state.profile);
  let writes=0;
  renderTasks=()=>{taskUndoState(state.profile.tasks)};renderEditor=()=>{};
  persistSelectedTask=()=>{};collectTaskForm=()=>{};scheduleSave=()=>{writes++;bumpProfileEditVersion()};
  showNotice=msg=>notices.push(msg);
  const field=k=>node('taskCopy'+k), last=()=>calls.at(-1), change=name=>{field('Target').value=name;field('Target').onchange()};
  const open=()=>{openTaskCopy(1);change('other')}, close=()=>field('Close').onclick();
  const preview=()=>field('Preview').onclick(), apply=()=>field('Apply').onclick();
  const plan={name:'材料',type:'Fight',rows:[{name:'唤醒',type:'StartUp'}],warnings:['待核实'],target_etag:targetTag};
  const review=async()=>{const op=preview();last().reply(plan);await op;assert.equal(field('Apply').disabled,false)};
  const flags=()=>state.profile.tasks.map(t=>t.enabled).join(',');
`;
let done=false;
process.on('beforeExit',()=>assert.ok(done,'unresolved request'));
vm.runInContext('(async()=>{'+setup+fs.readFileSync(0,'utf8')+'})()',context).then(()=>done=true,
  error=>{done=true;console.error(error);process.exitCode=1});
"""


@unittest.skipUnless(shutil.which("node"), "Node.js required")
class QueueEditsTest(unittest.TestCase):
    def run_js(self, body):
        result = subprocess.run(["node", "-e", HARNESS], input=body, capture_output=True, encoding="utf-8",
                                cwd=Path(__file__).resolve().parents[1], timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)

    def test_remaining_sanity_is_an_independent_disabled_row_and_existing_roles_are_reused(self):
        self.run_js(r"""
          MaaStorage.set = () => {};
          const openRow = remainingId => {
            state.selectedTask = 1;
            state.settingMode = 'advanced';
            openRemainingSanity({isConnected:true, dataset:{remainingId}});
          };
          state.profile.hidden_builtins.push('remaining-sanity');
          busy=true;
          openRow('');
          assert.equal(writes,0);
          busy=false;
          tasks[2].id='remaining-sanity';
          openRow('');
          assert.equal(writes,0);
          tasks[2].id='rogue';
          openRow('');
          assert.equal(writes,1);
          assert.equal(state.selectedTask,2);
          assert.equal(state.settingMode,'general');
          assert.equal(tasks[2].id,'remaining-sanity');
          assert.equal(tasks[2].type,'Fight');
          assert.equal(tasks[2].enabled,false);
          assert.deepEqual(tasks[2].params.stage_plan,[]);
          assert.equal(tasks[2].params.medicine,0);
          assert.equal(tasks[2].params.use_stone,false);
          assert.deepEqual(state.profile.hidden_builtins,['award']);
          assert.equal(tasks[1].params.medicine,9);
          for (const id of ['remaining-sanity','portable-remaining-0123456789abcdef-2','copy-remaining-'+'d'.repeat(32)]) {
            tasks[2].id=id;
            tasks[2].name='renamed';
            const saved=JSON.stringify(state.profile);
            openRow(id);
            assert.equal(state.selectedTask,2);
            assert.equal(state.settingMode,'general');
            openRow('');
            assert.equal(JSON.stringify(state.profile),saved);
            assert.equal(writes,1);
          }
        """)

    def test_inverse_all_clear_and_last_selection_restore_are_persistent_but_one_step(self):
        self.run_js(r"""
          selectAllTasks();assert.equal(flags(),'true,true,false');selectAllTasks();assert.equal(writes,1);
          undoTaskSelection();undoTaskSelection();assert.equal(writes,2);assert.equal(flags(),'false,true,false');
          setTaskEnabled(2,true);invertTasks();assert.equal(flags(),'true,false,true');
          clearTasks();assert.equal(flags(),'false,false,false');undoTaskSelection();assert.equal(flags(),'true,false,true');
          setTaskEnabled(0,false);undoTaskSelection();assert.equal(flags(),'true,false,true');
          assert.equal(writes,8);assert.equal(calls.length,0);
        """)

    def test_delete_and_restore_keep_hidden_fields_selection_and_later_parameter_edits(self):
        self.run_js(r"""
          state.selectedTask=2;agree=false;deleteTask(1);assert.equal(writes,0);
          agree=true;deleteTask(1);assert.equal(state.selectedTask,1);
          assert.equal(state.profile.hidden_builtins.join(','),'award,fight');
          state.profile.tasks[1].name='后来改名';state.profile=cloneObject(state.profile);
          agree=false;undoTaskDeletion();assert.equal(writes,1);
          agree=true;undoTaskDeletion();assert.equal(state.selectedTask,1);
          assert.equal(state.profile.hidden_builtins.join(','),'award');
          assert.equal(state.profile.tasks[2].name,'后来改名');assert.equal(state.profile.tasks[1].enabled,true);
          assert.equal(state.profile.tasks[1].params.medicine,9);undoTaskDeletion();assert.equal(writes,2);
        """)

    def test_empty_list_and_invalidating_history_on_reload_reorder_or_substitution(self):
        self.run_js(r"""
          state.profile.tasks=tasks.slice(1,2);deleteTask(0);assert.equal(state.profile.tasks.length,0);
          undoTaskDeletion();assert.equal(state.profile.tasks[0].id,'fight');
          deleteTask(0);profileSession={...session};undoTaskDeletion();assert.equal(state.profile.tasks.length,0);
          state.profile=JSON.parse(initial);deleteTask(1);reorderTask(0,1,true);undoTaskDeletion();
          assert.equal(state.profile.tasks.length,2);
          selectAllTasks();state.profile.tasks[1].type='Custom';undoTaskSelection();assert.equal(flags(),'false,true');
        """)

    def test_new_and_duplicate_are_detached_and_locked_during_runs(self):
        self.run_js(r"""
          assert.ok(!addTaskTypeOptions().some(r=>r.id==='StartUp'));
          duplicateTask(0);addTask('StartUp');assert.equal(writes,0);
          duplicateTask(1);duplicateTask(2);assert.equal(tasks[3].name,'材料 (3)');
          tasks[3].params.stage_plan[0]='S3';tasks[3].strategy.days[0]=2;
          assert.equal(tasks[1].params.stage_plan[0],'1-7');assert.equal(tasks[2].strategy.days[0],1);
          assert.match(tasks[2].id,/^copy-[a-f0-9]{32}$/);assert.equal(tasks[2].enabled,false);
          tasks[1].id='remaining-sanity';duplicateTask(1);duplicateTask(2);
          assert.match(tasks[3].id,/^copy-remaining-[a-f0-9]{32}$/);
          addTask('Recruit');assert.equal(tasks.at(-1).enabled,false);assert.match(tasks.at(-1).id,/^new-/);
          assert.equal(new Set(tasks.map(t=>t.id)).size,tasks.length);
          busy=true;const before=JSON.stringify(state.profile);
          clearTasks();invertTasks();undoTaskSelection();deleteTask(1);duplicateTask(1);addTask('Fight');openTaskCopy(1);
          assert.equal(JSON.stringify(state.profile),before);assert.equal(taskCopyPanel,null);
        """)

    def test_only_saved_rows_are_copied_without_params_or_implicit_start(self):
        self.run_js(r"""
          open();session.savedVersion=-1;await preview();assert.equal(calls.length,0);assert.match(field('Status').textContent,/保存/);
          session.savedVersion=0;await review();assert.equal(last().headers['If-Match'],tag);
          assert.equal(last().url,'/api/profiles/daily/task-copy/preview');
          assert.equal(field('Position').items.length,1);assert.equal(field('Position').value,'1');
          agree=false;await apply();assert.equal(calls.length,1);agree=true;
          const pending=apply();await apply();close();assert.ok(field('Dialog').open);
          assert.equal(calls.length,2);assert.equal(last().url,'/api/profiles/daily/task-copy/apply');
          assert.deepEqual(Object.keys(last().headers).sort(),['Content-Type','If-Match']);
          assert.equal(last().body,JSON.stringify({target:'other',task_id:'fight',position:1,target_etag:targetTag}));
          last().reply({target:'other',position:1,enabled:false,target_etag:JSON.stringify('c'.repeat(64))});
          await pending;assert.equal(taskCopyPanel,null);assert.equal(session.tag,tag);assert.equal(writes,0);
          assert.equal(JSON.stringify(state.profile),initial);assert.equal(timers.size,0);
        """)

    def test_new_ids_are_stable_but_damaged_duplicates_can_be_repaired(self):
        self.run_js(r"""
          duplicateTask(1);
          for (const row of tasks.slice(0,3)) assert.match(renderCommonFields(row,escapeHtml),/ readonly/);
          tasks[2].id=tasks[1].id;
          assert.doesNotMatch(renderCommonFields(tasks[1],escapeHtml),/ readonly/);
          node('taskIdInput').value='rogue';
          assert.throws(()=>collectTaskEditor(tasks[1]),/重复/);
          node('taskIdInput').value='fixed';node('taskStrategyInput').value='{';
          assert.throws(()=>collectTaskEditor(tasks[1]));assert.equal(tasks[1].id,'fight');
        """)

    def test_changing_type_cannot_add_a_second_startup_and_new_wake_inherits_client(self):
        self.run_js(r"""
          const target={id:'taskTypeInput',value:'StartUp'};
          onTaskEditorChange({target});assert.equal(target.value,'Fight');assert.equal(JSON.stringify(state.profile),initial);
          deleteTask(0);addTask('StartUp');assert.equal(tasks[0].type,'StartUp');
          assert.equal(tasks[0].enabled,false);assert.equal(tasks[0].params.client_type,'YoStarJP');
          assert.ok(!tasks[0].params.account_name);assert.notEqual(tasks[0].id,'startup');
        """)

    def test_target_conflict_requires_review_but_only_source_conflict_freezes(self):
        self.run_js(r"""
          open();await review();const op=apply();last().reply({},409);await op;
          assert.ok(!session.conflict && field('Apply').disabled);await apply();assert.equal(calls.length,2);
          await review();const changed=apply();last().reply({},412);await changed;
          assert.equal(session.conflict,true);assert.ok(node('profileConflictDialog').open);
          assert.equal(taskCopyPanel,null);assert.equal(JSON.stringify(state.profile),initial);
        """)

    def test_source_or_target_changes_cannot_reuse_pending_preview_or_old_tag(self):
        self.run_js(r"""
          open();const old=preview();change('third');const next=preview();last().reply(plan);await next;await old;
          assert.equal(taskCopyPanel.review.target,'third');assert.equal(field('Apply').disabled,false);
          session.tag=targetTag;await apply();assert.equal(calls.length,2);session.tag=tag;
          busy=true;syncTaskCopy();await apply();assert.ok(field('Apply').disabled);assert.equal(calls.length,2);
          busy=false;profileSession={...session};syncTaskCopy();assert.equal(taskCopyPanel,null);
          open();const pending=preview();close();await pending;assert.ok(!field('Dialog').open);
          assert.equal(timers.size,0);assert.equal(writes,0);
        """)

    def test_unknown_write_result_timeout_and_invalid_receipt_never_replay(self):
        self.run_js(r"""
          for(const action of ['timeout','malformed','disconnect','500']) {
            open();await review();const pending=apply();
            if(action==='timeout') [...timers][0]();
            if(action==='disconnect') last().reject(Error('PRIVATE'));
            if(action==='malformed') last().reply({enabled:true});
            if(action==='500') last().reply({},500);
            await pending;assert.match(field('Status').textContent,/未确认/);assert.ok(taskCopyPanel.uncertain);
            const count=calls.length;await apply();await preview();assert.equal(calls.length,count);close();
          }
          assert.equal(timers.size,0);assert.equal(notices.length,0);
        """)
