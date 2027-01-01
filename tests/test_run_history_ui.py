"""Native history view, with synthetic snapshots and no browser or service."""

import csv
import io
import json
from pathlib import Path
import shutil
import subprocess
import unittest


BOOT = r"""
const fs = require('node:fs'), vm = require('node:vm');
const ctx = vm.createContext({assert:require('node:assert/strict'), window:{},
  document:{getElementById:()=>null}, emit:text=>process.stdout.write(text)});
for (const file of ['core/storage','core/state','tasks/index','tasks/progression','views/tools/index','views/tools/recognitionReview',
                    'views/tools/fightChart','views/tools/fightHeat','views/tools/fightRanking','views/tools/fightBreakdown','views/tools/fightStats',
                    'views/tools/infrastReview','views/tools/runRecovery','views/tools/runTrends',
                    'views/tools/infrastInsights','views/tools/runHistory','views/tools/records']) {
  vm.runInContext(fs.readFileSync('web/'+file+'.js','utf8'), ctx, {filename:file});
}
vm.runInContext(fs.readFileSync(0,'utf8'), ctx);
"""

FIXTURE = r"""
const start = '2026-01-03T02:01:00.123456+00:00', end = '2026-01-03T02:02:00Z';
const step = {kind:'Fight', order:1, attempt:1, started_at:start, ended_at:end,
  status:'completed',reason:'',params:{stage:'secret'}};
const sample = {day:'2026-01-02', id:'a'.repeat(32), source:'scheduled', started_at:start,
  ended_at:end, simulated:false, status:'completed', reason:'', omitted:0, post_action:'requested',
  schedule:{slot:2,time:'09:00',mode:'snapshot',once:true,force:false,name:'secret'},
  steps:[step], profile_name:'secret'};
const snapshot = {history_available:true, runs:[sample], reports:[]};
const downloads = [], results = {}, controls = [{value:'scheduled'}];
const root = {querySelectorAll:()=>controls, querySelector:sel=>sel==='[data-run-results]' ? results : null};
function downloadTextFile(text, name) { downloads.push({text,name}); }
function change(runFilter,value) {
  return onRunHistoryChange({target:{dataset:{runFilter},value,closest:()=>root}},snapshot);
}
function click(runAction,source=snapshot) {
  const button = {dataset:{runAction},closest:()=>root};
  return onRunHistoryClick({target:{closest:()=>button}},source);
}
function exported() {
  click('json'); const file = downloads.pop(); assert.equal(file.name,'run-history.json');
  return JSON.parse(file.text).runs;
}
"""


@unittest.skipUnless(shutil.which('node'), 'node is not available')
class RunHistoryUiTest(unittest.TestCase):
    def check_js(self, script):
        result = subprocess.run(
            ['node', '-e', BOOT], cwd=Path(__file__).resolve().parents[1],
            input=FIXTURE + script, capture_output=True, encoding='utf-8', timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_annihilation_skip_explains_uncertainty_and_exports_only_the_code(self):
        self.check_js(r"""
sample.status = 'skipped'; sample.reason = 'conditions';
sample.steps = [{...step, status:'skipped', reason:'annihilation_missing'}];
const html = renderRunHistory(snapshot);
assert.ok(html.includes('未找到剿灭入口，请核对本周进度或入口识别'));
assert.ok(html.includes('已跳过'));
const report = exported()[0];
assert.equal(report.steps[0].status, 'skipped');
assert.equal(report.steps[0].reason, 'annihilation_missing');
assert.ok(!JSON.stringify(report).includes('secret'));
""")

    def test_client_save_and_theme_failure_labels_and_export(self):
        self.check_js(r"""
for (const [kind, reason, title] of [['StartUp','start_game','启动游戏客户端失败'],['CloseDown','stop_game','退出游戏失败'],
    ['SwitchTheme','theme_locked','目标主题尚未解锁'],['SwitchTheme','theme_missing','未找到目标主题'],
    ['Roguelike','blackflow_stopped','策略失败并停止'],['Roguelike','blackflow_reward','开局奖励识别失败'],
    ['Reclamation','save_exists','无存档策略遇到现有存档'],['Reclamation','save_missing','有存档策略未找到可继续的演算']]) {
  sample.status = 'failed'; sample.steps = [{...step, kind, status:'failed', reason}];
  assert.ok(renderRunHistory(snapshot).includes(title));
  assert.equal(exported()[0].steps[0].reason,reason);
}
""")

    def test_copilot_exports_only_checked_numbers_and_shows_gaps_in_submission_order(self):
        self.check_js(r"""
Object.assign(sample,{source:'copilot',schedule:null});
sample.steps=[{...step,kind:'Copilot',copilot:{total:4,cleared:[1,3],filename:'secret'}}];
const item=sample.steps[0],html=renderRunHistory(snapshot);
assert.match(html,/多作业通关 2 \/ 4/);assert.match(html,/未确认通关 · 2、4/);
assert.match(html,/已确认通关 · 1、3/);assert.ok(!html.includes('secret'));
const report=exported()[0];assert.equal(report.status,'partial');assert.equal(report.steps[0].status,'unconfirmed');
assert.deepEqual(report.steps[0].copilot,{total:4,cleared:[1,3]});
click('csv');const csv=downloads.pop().text;assert.ok(!csv.includes('secret') && csv.includes('cleared'));
for(const bad of [[0],[5],[1,1],[3,1],[true],['secret'],null]){
  item.copilot.cleared=bad;
  assert.equal(exported()[0].status,'partial');
  assert.ok(!('copilot' in exported()[0].steps[0]));
}
item.copilot.cleared=[1,2,3,4];assert.equal(exported()[0].status,'completed');
assert.doesNotMatch(renderRunHistory(snapshot),/未确认通关/);
delete item.copilot;assert.equal(exported()[0].status,'completed');
assert.doesNotMatch(renderRunHistory(snapshot),/多作业通关/);
""")

    def test_existing_user_data_filter_and_exports_preserve_wire_kinds(self):
        self.check_js(r"""
snapshot.runs = [{...sample, status:'partial', steps:[
  {...step,kind:'Depot',status:'failed',reason:'storage_error'},
  {...step,kind:'UserDataUpdate',order:2,status:'skipped',reason:'not_due'}]},
  {...sample,id:'b'.repeat(32),steps:[{...step,kind:'OperBox'}]}];
assert.ok(change('kind','UserDataUpdate'));
assert.match(results.innerHTML,/一图流练度同步/);
assert.match(results.innerHTML,/本周期已更新/);
assert.match(results.innerHTML,/识别结果或周期写入失败/);
assert.doesNotMatch(results.innerHTML,/干员箱识别/);
assert.deepEqual(exported().map(r=>r.steps.map(s=>s.kind)),[['Depot','UserDataUpdate']]);
click('csv'); const csv=downloads.pop().text;
assert.match(csv,/UserDataUpdate/); assert.doesNotMatch(csv,/secret|OperBox/);
assert.ok(change('kind','OperBox'));
assert.match(results.innerHTML,/干员箱识别/);
assert.doesNotMatch(results.innerHTML,/一图流练度同步/);
""")

    def test_old_snapshot_empty_unavailable_and_unrelated_events(self):
        self.check_js(r"""
assert.match(renderRunHistory(null),/尚未读取/);
assert.match(renderRunHistory({}),/未记录逐轮/);
assert.match(renderRunHistory({...snapshot, runs:[]}),/暂无执行轮次/);
const unavailable = {...snapshot,history_available:false};
assert.doesNotMatch(renderRunHistory(unavailable),/data-run-id/);
for(const data of [null,{},unavailable]) click('json',data);
assert.equal(downloads.length,0);
assert.equal(onRunHistoryClick({target:{closest:()=>null}},snapshot),false);
assert.equal(change('stage','Fight'),false);
assert.equal(change('from','2026-02-31'),false);
assert.equal(change('kind','constructor'),false);
""")

    def test_step_diagnostics_use_only_validated_fields_and_explicit_real_steps(self):
        self.check_js(r"""
const fight = {first:15,last:3,from:10,to:2,short:3,exhausted:true};
const infrast = {plan_index:5,rooms:[{facility:'Dorm',index:0,elapsed_ms:2200,visits:1,operators:1,confirms:1,issues:[]}],
  process:[{facility:'Dorm',errors:5,recovered:5}],truncated:false};
sample.steps = [{...step,fight,infrast},{...step,order:2,kind:'Infrast',infrast,fight}];
const html = runResults(filteredRuns(snapshot));
for(const text of ['近 7 个游戏日','自动倍率回退 10 → 2 倍','理智不足，3 次单倍尝试未开战','派发班次 #6',
                   '宿舍 01','耗时 59.9 秒','5 次后续子链完成']) assert.ok(html.includes(text),text);
const [f,b] = exported()[0].steps;
assert.deepEqual(f.fight,fight); assert.deepEqual(b.infrast,infrast);
assert.ok(!f.infrast && !b.fight);
for(const simulated of [null,true]) {
  const row = projectRun({...sample,simulated});
  assert.ok(!row.steps.some(s=>s.fight||s.infrast));
}
infrast.rooms[0].names = ['secret']; fight.raw='secret';
assert.doesNotMatch(JSON.stringify(exported()),/secret|"fight":|"infrast":/);
for(const patch of [{first:-1},{exhausted:1},{to:10},{short:false},{short:0},{last:1.2}]) {
  const {raw,...valid}=fight; assert.equal(projectFightReadings({...valid,...patch}),null);
}
""")

    def test_only_a_matching_login_and_retry_can_resolve_the_interrupted_step(self):
        self.check_js(r"""
const wake = {...step,kind:'StartUp'}, recruit = {...step,kind:'Recruit',order:2};
const interrupted = {...recruit,status:'recovered',reason:'login_expired'};
const login = {...wake,attempt:2}, retry = {...recruit,attempt:2};
sample.steps = [wake,interrupted,login,retry];
const [run] = exported();
assert.equal(run.status,'completed');
assert.match(renderRunRow(run),/重试已成功 · 登录认证失效/);
assert.doesNotMatch(JSON.stringify(run),/secret/);
for(const steps of [[wake,interrupted,retry], [wake,interrupted,login,{...retry,order:3}], [interrupted,login,retry],
    [wake,interrupted,{...login,order:4},retry], [wake,interrupted,{...login,attempt:5},retry],
    [wake,{...interrupted,attempt:2},login,{...retry,attempt:3}],
    [wake,{...interrupted,kind:'Fight',target:1},login,{...retry,kind:'Fight',target:1}],
    [wake,interrupted,login,{...retry,status:'failed'}], [wake,interrupted,wake,retry],
    [wake,interrupted,login,retry,interrupted,login,retry]]) {
  assert.equal(projectRun({...sample,steps}).status,'unconfirmed');
}
assert.equal(projectRun({...sample,source:'queue'}).status,'unconfirmed');
assert.equal(projectRun({...sample,schedule:null}).status,'unconfirmed');
""")

    def test_same_shift_recovery_is_independent_of_run_outcome_and_costs(self):
        self.check_js(r"""
const wake = {...step,kind:'StartUp'}, recruit = {...step,kind:'Recruit',order:2};
const base = {...step,order:3,kind:'Infrast'}, interrupted = {...base,status:'recovered',reason:'login_expired'};
const login = {...wake,attempt:2,started_at:'2026-01-03T02:01:15Z'}, retry = {...base,attempt:2};
const fight = {...step,order:4};
sample.schedule = {...sample.schedule,slot:5,time:'18:05'};
sample.steps = [wake,recruit,interrupted,login,retry,fight];
const after = {...sample,id:'b'.repeat(32),status:'failed',reason:'dispatch',steps:[
  ...sample.steps.slice(0,-1),{...fight,status:'unconfirmed',reason:'login_expired'}]};
const partial = {...sample,id:'c'.repeat(32),status:'partial',reason:'task_error',steps:[
  {...wake,status:'failed',reason:'task_error'},{...wake,attempt:2},recruit,interrupted,{...login,attempt:3},retry]};
snapshot.runs = [sample,after,partial];
snapshot.reports = [{run_id:sample.id,id:'secret',battles:3,rounds:1,sanity:18,sanity_known:true}];
const before = JSON.stringify(snapshot);
assert.match(renderRunHistory(snapshot),/定时登录恢复<select data-run-filter="login"/);
assert.equal(change('login','constructor'),false);
assert.ok(change('login','recovered'));
const selected = exported();
assert.deepEqual(selected.map(r=>r.status),['completed','partial']);
assert.equal(selected[0].linked.battles,3); assert.equal(selected[0].linked.sanity,18);
assert.equal(selected[0].steps.filter(s=>s.kind==='Recruit').length,1);
for(const text of ['受阻项已恢复','第 3 步 · 基建换班 · 登录失效','重登：已完成（耗时 45 秒）','重试：已完成','18:05'])
  assert.ok(results.innerHTML.includes(text),text);
assert.ok(change('login','check'));
assert.deepEqual(exported().map(r=>r.id),[after.id]);
assert.match(results.innerHTML,/前一项重试成功，但第 4 步 · 理智作战再次登录失效/);
assert.doesNotMatch(results.innerHTML,/data-login-state="recovered"|secret/);
assert.ok(change('status','completed'));assert.match(results.innerHTML,/没有有效执行记录/);
click('reset'); assert.equal(runFilter.login,''); assert.equal(exported().length,3);
assert.equal(JSON.stringify(snapshot),before);
""")

    def test_failed_retry_missing_commit_and_repeated_expiry_are_not_recovery(self):
        self.check_js(r"""
const wake = {...step,kind:'StartUp'}, original = {...step,order:2,kind:'Recruit',status:'failed',reason:'login_expired'};
const login = {...wake,attempt:2}, retry = {...step,order:2,kind:'Recruit',attempt:2};
const screen = (...rest) => renderRunRow(projectRun({...sample,status:'review',steps:[wake,original,...rest]}));
assert.match(screen(),/未见重登回执/);
assert.match(screen({...login,status:'failed',reason:'task_error'}),/重登：失败.*未见重试回执/);
assert.match(screen(login),/重登：已完成.*未见重试回执/);
assert.match(screen(login,{...retry,status:'failed',reason:'task_error'}),/重试：失败/);
assert.match(screen(login,{...retry,status:'failed',reason:'login_expired'}),/自动公招再次登录失效/);
assert.match(screen(login,retry),/有重试完成回执，尚未确认恢复/);
assert.doesNotMatch(screen(login,retry),/受阻项已恢复|重试已成功/);
assert.match(screen({...login,ended_at:'2025-01-01T00:00:00Z'}),/重登：已完成<\/span>/);
assert.doesNotMatch(screen({...login,order:9},retry),/重登：已完成/);
assert.doesNotMatch(screen(login,{...retry,order:9}),/重试：已完成/);
""")

    def test_old_or_ambiguous_records_do_not_invent_login_evidence(self):
        self.check_js(r"""
const wake = {...step,kind:'StartUp'}, original = {...step,order:2,status:'recovered',reason:'login_expired'};
const login = {...wake,attempt:2}, retry = {...step,order:2,attempt:2};
const steps = [wake,original,login,retry];
for(const patch of [{steps:[wake,login]},{steps:[{...step,status:'failed',reason:'disconnected'}]},
    {steps:[{...step,reason:'login_expired <img>'}]},{steps,source:'manual'},{steps,simulated:true},
    {steps,simulated:null},{steps,schedule:{...sample.schedule,time:'99:99'}},{login:{state:'recovered'}}]) {
  const row = projectRun({...sample,...patch}); assert.equal(runLoginEvidence(row),null);
  assert.doesNotMatch(renderRunRow(row),/data-login-state|重试已成功|<img/);
}
for(const patch of [{steps,omitted:1},{steps,omitted:'0'},{steps:[wake,original,null,login,retry]},
    {steps:[...steps,retry]},{steps:[...steps,login]},
    {steps:[wake,original,login,{...retry,target:'=secret'}]},
    {steps:[wake,original,login,{...retry,started_at:null}]},
    {steps:[wake,{...wake,status:'failed',attempt:2},original,login,retry]},
    {steps:[wake,{...original,target:2},login,{...retry,target:2}]}]) {
  const row = projectRun({...sample,...patch}); assert.equal(row.status,'unconfirmed');
  assert.equal(runLoginEvidence(row).state,'check');
  assert.doesNotMatch(renderRunRow(row),/重试已成功|受阻项已恢复|secret/);
  if(row.omitted!==0) assert.match(renderRunRow(row),/步骤记录不完整/);
}
""")

    def test_login_filter_export_spans_pages_and_resets_with_scope(self):
        self.check_js(r"""
const expired = {...step,status:'unconfirmed',reason:'login_expired'};
const rows = Array.from({length:14},(_,i)=>({...sample,id:i.toString(16).padStart(32,'0'),
  status:i<12?'failed':'running',steps:[expired]}));
snapshot.runs = [...rows,rows[0],sample,{...sample,id:'f'.repeat(32),simulated:true,steps:[expired]}];
change('login','any');assert.equal(exported().length,14);click('next');
assert.match(results.innerHTML,/第 2 \/ 2 页/);change('login','check');assert.equal(runPage,1);
click('csv');const csv=downloads.pop().text;assert.equal(csv.split('\r\n').length,13);
assert.doesNotMatch(csv,/secret/);assert.match(csv,/login_expired/);
change('login','pending');assert.equal(exported().length,2);
change('source','manual');assert.match(results.innerHTML,/没有有效执行记录/);
resetRunHistory();assert.equal(exported().length,16);
""")

    def test_filter_inclusive_game_day_paging_and_scope_reset(self):
        self.check_js(r"""
snapshot.runs = Array.from({length:13},(_,i)=>({...sample,id:i.toString(16).padStart(32,'0')}));
snapshot.runs.push({...sample,source:'tool'}, {...sample,id:'b'.repeat(32),day:'2026-01-03'},
  {...sample,id:'c'.repeat(32),steps:[{...step,kind:'Mall'}]}, {...sample,id:'d'.repeat(32),status:'failed'});
const before = JSON.stringify(snapshot);
for(const [key,value] of Object.entries({from:sample.day,to:sample.day,kind:'Fight',source:'scheduled',status:'completed'})) assert.ok(change(key,value));
assert.match(results.innerHTML,/共 13 轮/);
assert.equal(results.innerHTML.match(/data-run-id=/g).length,10);
click('next'); assert.match(results.innerHTML,/第 2 \/ 2 页/);
assert.equal(results.innerHTML.match(/data-run-id=/g).length,3);
assert.deepEqual(exported().map(r=>r.id),snapshot.runs.slice(0,13).map(r=>r.id));
click('csv'); assert.equal(downloads.pop().text.split('\r\n').length,14);
click('prev'); assert.match(results.innerHTML,/第 1 \/ 2 页/);
change('to','2026-01-01'); assert.match(results.innerHTML,/开始日不能晚/);
click('csv'); assert.equal(downloads.length,0);
click('reset'); assert.equal(controls[0].value,''); assert.equal(exported().length,17);
change('source','tool'); assert.equal(exported().length,1);
resetRunHistory(); assert.equal(exported().length,17);
assert.equal(JSON.stringify(snapshot),before);
""")

    def test_growth_receipt_levels_reasons_and_run_boundaries(self):
        self.check_js(r"""
const a = {run_id:sample.id,name:'<甲>',role:'Caster',result:'Success'};
const actions = [{...a,result_detail:'Completed',training_mastery:[0,2,0]},
                 {...a,result:'Failed',result_detail:'ResourceInsufficient',elite:2},
                 {...a,result:'Skipped',result_detail:'TrainingRoomBusy'},
                 {...a,result_detail:'AlreadySatisfied',skill_mastery:[1,0,0]},
                 {...a,run_id:'c'.repeat(32),result_detail:'Completed',skill_level:7}];
const row = {...a,actions,result_detail:'Completed',skill_level:7,elite:2,skill_mastery:[1,2,0]};
snapshot.progress = {one:row};
const before=JSON.stringify(snapshot);
const linked=renderLinkedReceipts(snapshot,sample.id);
for (const word of ['&lt;甲&gt;（术师）','失败 · 材料不足','跳过 · 训练室被占用','技能 1 专精 · 已确认 1',
                    '技能 2 专精 · 已启动训练 2']) assert.ok(linked.includes(word),word);
assert.doesNotMatch(linked,/技能等级 7|精英化 2|<甲>|training_mastery|Completed/);
const table=renderProgressRecords([row]);
for (const word of ['最近结果','历次培养回执','精英化 2','技能等级 7','已启动训练 2']) assert.ok(table.includes(word),word);
assert.doesNotMatch(table,/skill_level|skill_mastery|<甲>|已确认 2/);
assert.equal(JSON.stringify(snapshot),before);
const legacy=renderProgressRecords([{...a,role:'private',result_detail:'private',skill_mastery:[0,1,0]},
  {name:'乙',result:'constructor',result_detail:'__proto__',skill_level:true,elite:7}]);
assert.match(legacy,/仅有历史汇总/);assert.match(legacy,/未确认/);
assert.doesNotMatch(legacy,/private|constructor|__proto__|精英化 7|已确认/);
assert.doesNotMatch(JSON.stringify(exported()),/甲|training_mastery|skill_mastery|Caster/);
""")

    def test_growth_summary_requires_same_run_valid_numbers_and_positive_evidence(self):
        self.check_js(r"""
snapshot.progression_runs = [{run_id:sample.id,verified:true,total:5,reached:2,training:1},
 {run_id:'other',verified:true,total:41,reached:40,training:1}];
const linked=renderLinkedReceipts(snapshot,sample.id);
assert.match(linked,/已达到 2 \/ 5 · 已开训 1 · 其余待核对 2/);
assert.doesNotMatch(linked,/40 \/ 41/);
for(const invalid of [{verified:false},{total:0},{training:-1},{reached:5},{total:'<img>'},{reached:1.5}]){
 const text=progressionReceiptText({...snapshot.progression_runs[0],...invalid});
 assert.match(text,/未核实/);assert.doesNotMatch(text,/已达到|<img>/);
}
""")

    def test_linked_partial_costs_retries_and_omissions(self):
        self.check_js(r"""
assert.match(renderRunHistory(snapshot),/消耗未知/);
sample.steps = [{...step,status:'failed',reason:'task_error'},{...step,attempt:2}];
sample.omitted = 3;
const report = {run_id:sample.id,id:'secret',battles:3,rounds:1,sanity:18,sanity_known:true,
  stone:1,medicine:1,expiring_medicine:0,drops:{a:{name:'secret'}}};
snapshot.reports = [report,report,{...report,id:'b',sanity:0,sanity_known:false,stone:null},
  {...report,id:'c',run_id:null},{...report,id:'d',run_id:'f'.repeat(32)},null];
const html = renderRunHistory(snapshot);
for(const text of ['定时 #2','快照','第 2 次','任务错误','3 条步骤未列出','18（部分未知）','场次 6','已请求','UTC']) assert.ok(html.includes(text),text);
const [run] = exported();
assert.equal(run.linked.battles,6); assert.equal(run.linked.sanity,18);
assert.deepEqual(run.linked.unknown,['sanity','stone']); assert.equal(run.steps.length,2);
assert.doesNotMatch(JSON.stringify(run)+html,/secret|params|drops/);
""")

    def test_ambiguous_receipts_warn_without_changing_native_completion_or_leaking_data(self):
        self.check_js(r"""
snapshot.reports = [{run_id:sample.id, id:'secret', day:sample.day, stage:'1-7', battles:2, rounds:2,
                     medicine:1, uncertain_rounds:true, drops:{a:{name:'secret',quantity:4}}}];
assert.match(renderRunHistory(snapshot),/结算待核/);
assert.match(renderLinkedReceipts(snapshot,sample.id),/结算待核/);
const [run] = exported();
assert.equal(run.status,'completed'); assert.equal(run.linked.uncertain_rounds,true);
assert.equal(run.linked.medicine,1); assert.doesNotMatch(JSON.stringify(run),/secret/);
click('csv'); assert.match(downloads.pop().text,/uncertain_rounds/);
""")

    def test_inconsistent_completed_status_is_downgraded_and_target_is_numeric_only(self):
        self.check_js(r"""
snapshot.runs = [{...sample,steps:[{...step,target:2,ended_at:'bad'}]}, {...sample,omitted:1},
  {...sample,steps:[step,{...step,target:'unsafe',status:'failed'}]}].map((row,i)=>({...row,id:String(i).repeat(32)}));
assert.ok(exported().every(r=>r.status==='unconfirmed'));
assert.match(renderRunHistory(snapshot),/库存目标 #2/);
assert.doesNotMatch(JSON.stringify(exported()),/unsafe/);
""")

    def test_simulated_or_missing_receipts_never_count_as_completed(self):
        self.check_js(r"""
snapshot.runs = [{...sample,simulated:true},{...sample,reason:'missing_receipt'},
  {...sample,steps:[{...step,reason:'missing_receipt'}]}, {...sample,status:'adapter_ended',steps:[]},
  {...sample,status:'review',reason:'interrupted',steps:[]}, {...sample,steps:[]}]
  .map((row,i)=>({...row,id:String(i).repeat(32)}));
assert.ok(exported().every(r=>r.status!=='completed'));
change('status','completed'); click('json'); assert.equal(downloads.length,0);
change('status','simulated'); assert.equal(exported().length,1);
assert.doesNotMatch(results.innerHTML,/已完成/);
change('status','unconfirmed'); assert.equal(exported().length,4);
assert.match(results.innerHTML,/缺少核心回执/);
change('status','review'); assert.match(results.innerHTML,/执行中断/);
""")

    def test_bad_input_and_csv_projection(self):
        text = self.check_js(r"""
const bad = '\u200b =secret,"<img onerror=1>\n';
snapshot.runs = [null, {...sample,id:bad}, {...sample,day:bad}, {...sample,source:bad,status:'constructor',
  started_at:bad,ended_at:{},reason:bad,post_action:bad,simulated:bad,schedule:{...sample.schedule,time:bad},
  steps:[null,{...step,kind:bad,reason:bad,status:'__proto__',started_at:bad,ended_at:[bad]}]}];
const [run] = exported();
assert.equal(run.schedule,null); assert.equal(run.started_at,null); assert.equal(run.steps[0].kind,'unknown');
assert.doesNotMatch(JSON.stringify(run)+renderRunHistory(snapshot),/secret|<img|constructor|__proto__/);
click('csv'); const file = downloads.pop(); assert.equal(file.name,'run-history.csv');
assert.ok(file.text.startsWith('\ufeff')); emit(file.text.slice(1));
""")
        rows = list(csv.DictReader(io.StringIO(text)))
        self.assertEqual(len(rows), 1)
        self.assertEqual(json.loads(rows[0]['steps'])[0]['status'], 'unconfirmed')
        self.assertNotIn('secret', text)
        for value in rows[0].values():
            self.assertNotRegex(value, r'^\s*[=+@\-＝＋＠－]')
