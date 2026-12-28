"""Private demand rows and one scoped, read-only inventory snapshot."""
import shutil
import subprocess
import unittest
from pathlib import Path

from test_run_monitor_ui import BOOT


INIT = r"""
profileSession={name:'demo',tag:'"saved"',savedVersion:1};profileEditVersion=1;
Object.assign(state,{profile:{name:'demo'},currentView:'tools',runnerStatusReady:true,runnerState:'Idle',
  eventsDisconnected:false,runnerStartToken:'c'.repeat(32)});
toolsScope=currentToolsScope();toolsIdentity='a'.repeat(64);
const calls=[];globalThis.api=(url,options)=>new Promise((resolve,reject)=>calls.push({url,options,resolve,reject}));
const names=materialNames([{value:'30011',label:'源岩'},{value:'30012',label:'固源岩'},
  {value:'30013',label:'<img src="secret">'},{value:'4002',label:'不是材料'}]);
const raw='30011:20 甲\n30011:15 乙\n30012:2 乙\n30013:3 甲\n30011:10 乙';
const sample={identity:toolsIdentity,as_of:'2026-12-24T00:16:10Z',scanned_at:'2026-12-22T02:00:00+00:00',
  rows:[{item_id:'30011',count:31},{item_id:'30012',count:null},{item_id:'30013',count:0}]};
const plan=parseMaterialPlan(raw), list=$('materialList'), root=$('materialOutput'), status=$('materialStatus');
list.value=raw;status.scrollIntoView=()=>{};
document.addEventListener=document.removeEventListener=()=>{};
const dialog=$('materialDialog');Object.assign(dialog,{open:true,close(){this.open=false}});
const panel=materialPanel={session:profileSession,names,hasDraft:()=>false,dialog,opener:{isConnected:false}};
const read=()=>checkMaterialStock(panel,plan);
const empty=()=>{assert.equal(root.innerHTML,'');assert.equal(timers.size,0);assert.equal($('materialCheck').disabled,false)};
(async()=>{
"""


@unittest.skipUnless(shutil.which('node'), 'node is not available')
class MaterialPlanTest(unittest.TestCase):
    def js(self, script):
        modules = ['views/basement/runMonitor', 'core/api', 'core/access', 'views/basement/profiles',
                   'views/basement/runner', 'tasks/inventory', 'views/tools/materialPlan', 'views/tools/stageAdvice',
                   'views/tools/materialPlanner']
        boot = BOOT.replace("'views/basement/runMonitor'", ','.join(map(repr, modules)))
        result = subprocess.run(['node', '-e', boot], cwd=Path(__file__).resolve().parents[1],
                                input=INIT + script + '\n})();', capture_output=True, encoding='utf-8', timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'done')

    def test_purpose_overlap_and_absent_baseline_are_not_spendable_twice(self):
        self.js(r"""
const frozen=JSON.stringify(sample), result=materialAllocation(plan,sample,toolsIdentity);
assert.deepEqual(plan.items,['30011','30012','30013']);assert.equal(plan.totals.get('30011'),45);
assert.deepEqual(result.summary.map(x=>x.gap),[14,null,3]);
assert.deepEqual(result.details.map(x=>x.allocated),[20,11,null,0,0]);
assert.deepEqual(result.details.map(x=>x.gap),[0,4,null,3,10]);
assert.equal(JSON.stringify(sample),frozen);assert.equal(materialText(plan.lines),raw);
const groups=materialPurposes(result.details);assert.equal(groups.get('乙').get('30011'),14);
assert.equal(groups.get('乙').get('30012'),null);assert.equal(groups.get('甲').get('30013'),3);
assert.equal(groups.get('甲').get('30011'),0);assert.equal(result.age,166570);
const reverse=parseMaterialPlan(raw.split('\n').reverse().join('\n'));
const other=materialAllocation(reverse,{...sample,rows:[sample.rows[0],sample.rows[2],sample.rows[1]]},toolsIdentity);
assert.deepEqual(other.details.map(x=>x.allocated),[10,0,null,15,6]);
assert.equal(materialPurposes(other.details).get('甲').get('30011'),14);
const blank=materialAllocation(plan,{...sample,scanned_at:null,rows:sample.rows.map(r=>({...r,count:null}))},toolsIdentity);
assert.ok(blank.details.every(r=>r.allocated===null && r.gap===null));assert.match(materialSummary(blank,names),/未按零计算/);
""")

    def test_priority_changes_only_the_selected_line_and_preserves_blank_lines(self):
        self.js(r"""
const src='30013:3\n\n 30011：20 甲  \n30012:1\n30011:15 乙\n30012:50\n30013:99\n';
const initial=parseMaterialPlan(src);
const payload={...sample,rows:[sample.rows[2],sample.rows[0],sample.rows[1]]};
const result=materialAllocation(initial,payload,toolsIdentity);
assert.deepEqual(result.details.map(r=>r.before||0),[0,0,0,3,0,0]);
for(const index of [0,1,2,3,4,6,7,999])assert.equal(prioritizeMaterial(src,result,index),null);
const updated=prioritizeMaterial(src,result,5);
assert.equal(updated,'30013:3\n\n30011:15 乙\n 30011：20 甲  \n30012:1\n30012:50\n30013:99\n');
const revised=materialAllocation(parseMaterialPlan(updated),payload,toolsIdentity);
assert.deepEqual(result.summary,revised.summary);assert.equal(materialPurposes(revised.details).get('甲').get('30011'),4);
assert.equal(materialPurposes(revised.details).get('乙').get('30011'),0);
""")

    def test_local_list_round_trip_strict_names_ids_bounds_and_text(self):
        self.js(r"""
assert.equal(materialLine(names,' 源岩 ','3','One').key,'30011');assert.ok(!names.has('4002'));
assert.equal(materialLine(names,'9999999999999999','999999','').key,'9999999999999999');
const ambiguous=materialNames([{value:'11',label:'同名'},{value:'12',label:'同名'},
  {value:'13',label:'多个名'},{value:'13',label:'别名'}]);
for(const word of ['同名','多个名','别名','', '4002','01','未列出'])assert.throws(()=>materialLine(ambiguous,word,'1',''));
const list=parseMaterialPlan(' \r\n 30011 ： 20   甲 乙 \r\n30012:1 甲：\"乙\" ');
assert.equal(materialText(list.lines),'30011:20 甲 乙\n30012:1 甲："乙"');assert.equal(list.lines[0].number,2);
for(const bad of ['',' ','30011:0','0:1','-1:2','30011:01','30011:1.1','30011:3e1','4002:10','30011:-1','30011:1000000',
   '30011:1 \u202e','30011:1 \u200b','30011:1 \x00','30011:1 '+'甲'.repeat(49),'30011:1 '.repeat(2000),'1:1\n'.repeat(51)]){
  assert.throws(()=>parseMaterialPlan(bad));
}
const full=parseMaterialPlan('30011:999999\n'.repeat(50));assert.equal(full.totals.get('30011'),49999950);
const attacks=parseMaterialPlan('30013:3 <script>secret</script>\n30013:2 __proto__');
const value=materialAllocation(attacks,{...sample,rows:[{item_id:'30013',count:5}]},toolsIdentity);
const html=materialSummary(value,names);assert.doesNotMatch(html,/<script|<img/);assert.match(html,/&lt;script&gt;/);
assert.match(html,/所列材料账面够用/);assert.match(html,/识别已过去 1 天/);
""")

    def test_wrong_identity_time_future_microseconds_or_wrong_projection_rejected(self):
        self.js(r"""
const rows=sample.rows;
for(const bad of [{identity:'other'},{as_of:'2025-02-29T01:00:00Z'},{scanned_at:'2026-12-24T00:16:10.000001Z'},
    {scanned_at:null},{scanned_at:'2020-01-01'}, {rows:rows.slice(1)},{rows:[...rows,rows[2]]},{rows:[...rows].reverse()},
    ...[-1,true,3.14,'1',undefined,2147483648].map(count=>({rows:[{item_id:'30011',count},...rows.slice(1)]}))]){
  assert.equal(materialAllocation(plan,{...sample,...bad},toolsIdentity),null);
}
const withSecrets={...sample,account:'secret',rows:rows.map(r=>({...r,note:'secret'}))};
assert.ok(!JSON.stringify(materialAllocation(plan,withSecrets,toolsIdentity)).includes('secret'));
""")

    def test_quota_conservation_across_2401_mixed_goals(self):
        self.js(r"""
for(let n=0;n<2401;n++){
  let x=n;const lines=[];
  for(let j=0;j<4;j++){const v=x%7;x=Math.floor(x/7);lines.push(`${v%2?30011:30012}:${v+1} 目标${j%2}`);}
  const input=parseMaterialPlan(lines.join('\n'));
  const rows=input.items.map(key=>({item_id:key,count:key==='30011'?9:6}));
  const result=materialAllocation(input,{...sample,rows},toolsIdentity);
  for(const row of result.summary){
    const entries=result.details.filter(r=>r.key===row.key);let demand=0,allocated=0,gaps=0;
    for(const e of entries){demand+=e.amount;allocated+=e.allocated;gaps+=e.gap;
      assert.equal(e.allocated+e.gap,e.amount);assert.equal(allocated,Math.min(row.stock,demand));}
    assert.equal(gaps,row.gap);assert.equal(row.total,demand);
  }
}
""")

    def test_stage_order_rounds_each_estimate_before_comparing_and_breaks_ties_by_time(self):
        self.js(r"""
const observed={code:'1-7',until:null,source:'verified',runs:3,sessions:3,battles:6,unit:6,amount:5,elapsed_ms:360000};
const options=[{...observed,code:'AA-1',unit:10,amount:9},observed,
  {...observed,code:'PR-B-2',elapsed_ms:350000},{...observed,code:'AA-2',runs:2},
  {...observed,code:'AA-3',battles:4},{...observed,code:'AA-4',amount:50,until:'2026-12-24T00:17:10Z'}];
const ranked=stageChoices(options,4,sample.as_of,true);
// AA-1 has better fractional sanity/item, but 3 x 10 ties 5 x 6 and is faster.
assert.deepEqual(ranked.slice(0,3).map(r=>r.code),['AA-1','PR-B-2','1-7']);
const best=ranked[0];assert.equal(best.cost,30);assert.equal(best.count,3);assert.equal(best.seconds,180);
assert.equal(best.finish,'2026-12-24T00:19:10Z');assert.equal(ranked[2].count,5);
assert.ok(ranked.slice(3).every(r=>r.reason && !r.cost));assert.match(ranked.find(r=>r.code==='AA-4').reason,/跨过/);
assert.equal(stageChoice({...options.at(-1),until:'2026-12-24T00:17:10.000001Z'},4,sample.as_of,true).count,1);
assert.match(stageChoice(observed,49999950,sample.as_of,true).reason,/拆分/);
for(let gap=1;gap<=100;gap++)for(let amount=1;amount<=50;amount++){
  const row=stageChoice({...observed,amount},gap,sample.as_of,true);
  assert.ok(row.count*amount>=gap*6 && (row.count-1)*amount<gap*6);
  assert.equal(row.seconds,row.count*60);assert.equal(row.cost,row.count*6);
}
""")

    def test_advice_does_not_turn_hints_unknown_stock_or_bad_rows_into_recommendations(self):
        self.js(r"""
const base={code:'1-7',until:null,source:'verified',runs:3,sessions:3,battles:6,unit:6,amount:4,elapsed_ms:360000};
const result=materialAllocation(plan,sample,toolsIdentity);
const advice={history:true,day:'2026-12-24',rows:[{item_id:'30011',stages:[base,{code:'CE-6',source:'observed',until:null}]},
  {item_id:'30012',stages:[{...base,code:'ZZ-7'}]},{item_id:'30013',stages:[{code:'YY-2',source:'calendar',until:'2026-12-24T20:00:00Z'}]}]};
const html=materialStageSummary(result,names,advice);
assert.match(html,/优先参考 · 1-7/);assert.match(html,/预计 21 场，需 126 理智/);assert.match(html,/历史每件 9.00 理智/);
assert.match(html,/曾记录掉落/);assert.match(html,/日历标注掉落/);assert.doesNotMatch(html,/ZZ-7|<img/);
assert.equal(materialStageSummary({...result,summary:[{gap:0},{gap:null}]},names,advice),'');
for(const bad of [null,{}, {...advice,history:false},{...advice,day:'<img>'},{...advice,rows:[...advice.rows].reverse()}]){
  assert.match(materialStageSummary(result,names,bad),/不可核对/);
}
for(const bad of [{code:'<script>'},{code:'XY-1000000000'},{source:'proto'},{until:sample.as_of},{runs:4},{runs:true},
    {sessions:1},{battles:2},{amount:0},{unit:1.5},{elapsed_ms:'1'},{elapsed_ms:10},{source:'calendar'}]){
  assert.equal(stageChoices([{...base,...bad}],4,sample.as_of,true),null);
}
assert.equal(stageChoices([base,base],4,sample.as_of,true),null);
const hints=materialStageSummary(result,names,{...advice,history:false,rows:[{item_id:'30011',stages:[]},...advice.rows.slice(1)]});
assert.match(hints,/历史不可用/);assert.doesNotMatch(hints,/优先参考/);assert.match(hints,/YY-2/);
""")

    def test_only_ids_sent_new_request_replaces_previous_and_times_out(self):
        self.js(r"""
const first=read(), next=read();assert.equal(calls.length,2);assert.ok(calls[0].options.signal.aborted);
const {url,options}=calls[1];assert.equal(url,'/api/profiles/demo/material-stock?stages=1');
assert.equal(options.method,'POST');assert.equal(options.cache,'no-store');assert.equal(options.redirect,'error');
assert.deepEqual(options.headers,{'If-Match':'"saved"'});assert.deepEqual(JSON.parse(options.body),{identity:toolsIdentity,items:plan.items});
assert.equal(timers.get(panel.expiry).delay,10000);calls[1].resolve(sample);await next;
assert.match(root.innerHTML,/缺 14/);assert.match(root.innerHTML,/缺口未知/);assert.match(root.innerHTML,/账面 0/);
calls[0].resolve({...sample,identity:'other'});await first;assert.match(root.innerHTML,/缺 14/);
assert.equal(timers.size,1);assert.equal(timers.get(panel.expiry).delay,60000);timers.get(panel.expiry).fn();empty();
const late=read();timers.get(panel.expiry).fn();calls.at(-1).resolve(sample);await late;empty();assert.match(status.textContent,/超时/);
const failure=read();calls.at(-1).reject({status:412,message:'secret'});await failure;empty();assert.match(status.textContent,/重新载入/);
assert.doesNotMatch(status.textContent,/secret/);assert.equal(profileSession.conflict,undefined);
""")

    def test_stale_source_pending_edits_running_hold_disconnect_and_hidden(self):
        self.js(r"""
for(const [obj,key,value] of [[profileSession,'pending',{}],[profileSession,'deferred',{}],[profileSession,'conflict',true],
    [profileSession,'savedVersion',0],[state,'runnerState','Running'],[state,'runReview',{}],[state,'reviewPending',true],
    [state,'runnerStatusReady',false],[state,'runnerStartToken',null],[state,'currentView','settings'],[state,'eventsDisconnected',true],
    [document,'hidden',true],[state.profile,'name','another']]){
  const old=obj[key], inflight=read(), request=calls.at(-1);obj[key]=value;
  request.resolve(sample);await inflight;empty();const size=calls.length;await read();assert.equal(calls.length,size);obj[key]=old;
}
const blind=read();runnerStartGeneration++;calls.at(-1).resolve(sample);await blind;empty();
const changed=read();profileSession.tag='"edited"';calls.at(-1).resolve(sample);await changed;empty();
const edit=read();list.value='30011:1';calls.at(-1).resolve(sample);await edit;empty();list.value=raw;
const good=read();calls.at(-1).resolve(sample);await good;assert.ok(root.innerHTML);document.hidden=true;syncMaterialPlanner();empty();
document.hidden=false;const switched=read();toolsIdentity='other';calls.at(-1).resolve(sample);await switched;empty();
""")

    def test_closing_and_access_revalidation_cancel_and_erase(self):
        self.js(r"""
dialog.innerHTML='private';const response=read();$('accessDialog').open=true;
promptForAccess();assert.equal(dialog.innerHTML,'');assert.equal(materialPanel,null);assert.equal(dialog.open,false);
assert.ok(calls[0].options.signal.aborted);calls[0].resolve(sample);await response;empty();
""")
