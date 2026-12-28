"""Private shift diagnostics, using only synthetic schedules and a local JS VM."""
import json
import shutil
import subprocess
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as Row

from app.infrast_preview import preview_shifts


BOOT = r"""
const fs=require('node:fs'),vm=require('node:vm');
const ctx=vm.createContext({assert:require('node:assert/strict'),clearTimeout});
for(const file of ['tasks/index','tasks/infrastRooms','tasks/infrastChecks','tasks/infrastCoverage',
  'tasks/infrastSchedule','views/basement/profiles','core/access']) {
  vm.runInContext(fs.readFileSync(`web/${file}.js`,'utf8'),ctx,{filename:file});
}
vm.runInContext(fs.readFileSync(0,'utf8'),ctx,{filename:'checks.vm.js'});
"""

FIXTURES = r"""
const keys=check=>check.issues.map(i=>i.kind);
function check(rooms,facilities=['Mfg','Trade','Dorm','Training'],groups=[]) {
  const plan={rooms,groups}, before=JSON.stringify(plan);
  const data=checkShiftRoster(plan,facilities);
  assert.equal(JSON.stringify(plan),before);
  return data;
}
const shift={name:'样例',rooms:{manufacture:[{operators:['甲']},{operators:['甲']}]},period:[['00:00','24:00']]};
const response={mode:'fixed',facilities:['Mfg'],selected:0,following:null,start:0,plans:[shift],warnings:[],
  source:'upload',local:'2026-12-20T01:00+08:00',game_day:'2026-12-19',weekday:5,windows:[{start:0,end:1440,choices:[0]}]};
"""


@unittest.skipUnless(shutil.which('node'), 'node is not available')
class ShiftChecksTest(unittest.TestCase):
    def js(self, script):
        result = subprocess.run(['node', '-e', BOOT], input=FIXTURES + script,
                                cwd=Path(__file__).resolve().parents[1], capture_output=True, encoding='utf-8', timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_matching_witness_agrees_with_exhaustive_small_schedules(self):
        self.js(r"""
// Enumerate all 7^4 nonempty three-name lists. Independent search permits leaving a place vacant.
function minimum(masks,i=0,occupied=0) {
  if(i===masks.length) return 0;
  let best=1+minimum(masks,i+1,occupied);
  for(const bit of [1,2,4]) if((masks[i]&bit) && !(occupied&bit)) best=Math.min(best,minimum(masks,i+1,occupied|bit));
  return best;
}
for(let n=0;n<2401;n++) {
  const masks=[0,1,2,3].map(k=>1+Math.floor(n/7**k)%7);
  const places=masks.map(v=>({names:new Set([1,2,4].filter(bit=>v&bit))}));
  const short=shiftShortage(places);
  assert.equal(short.deficit,minimum(masks));
  assert.equal(new Set(short.places.flatMap(p=>[...p.names])).size,short.available);
  assert.equal(short.places.length-short.available,short.deficit);
}
assert.equal(shiftShortage([{names:['甲','乙']},{names:['甲']},{names:['乙','丙']}]),null);
assert.equal(shiftShortage([]),null);
""")

    def test_affected_subset_not_global_headcount_or_false_positive_from_greedy(self):
        self.js(r"""
const a={candidates:['甲','乙']};
const subset=check({manufacture:[a,a],trading:[a,{operators:['丙','丁','戊']}]});
assert.equal(subset.checked,4);assert.deepEqual(keys(subset),['shortage','possible','possible']);
assert.match(subset.issues[0].label,/3 处只有 2 个不同名字.*差 1 名/);
assert.deepEqual(subset.issues[0].places.map(p=>[p.key,p.index]),[['manufacture',0],['manufacture',1],['trading',0]]);
assert.deepEqual(keys(check({manufacture:[a,{operators:['甲']}]})),['possible']);
assert.deepEqual(keys(check({manufacture:[{operators:['甲'],candidates:['乙']},{operators:['甲']}]})),['primary']);
const repeated=check({manufacture:[{operators:['甲','甲'],candidates:['甲','乙','乙']}]});
assert.deepEqual(keys(repeated),['repeat','repeat','repeat']);
assert.match(renderShiftChecks(repeated),/主名单内重复：甲[\s\S]*备选内重复：乙[\s\S]*主备同名：甲/);
""")

    def test_skipped_disabled_auto_unassigned_and_separate_shifts(self):
        self.js(r"""
const op={operators:['甲']};
const rooms={manufacture:[op,{...op,skip:true},{},{product:'Pure Gold'},{autofill:true}],dormitory:[op]};
const partial=check(rooms,['Mfg','Mfg','AssistantChange']);
assert.equal(partial.checked,1);assert.deepEqual(keys(partial),[]);assert.deepEqual(keys(check(rooms,[])),[]);
assert.deepEqual(keys(check({manufacture:[op,{...op,autofill:true}]})),['primary']);
const plans=[{rooms},{rooms}];
const html=shiftSummary({...response,plans,windows:[{start:0,end:1440,choices:[]}]});
assert.doesNotMatch(html,/人员提示|名单缺口|跨房重复/);assert.match(html,/未设置时段/);
const empty=check({manufacture:[{}]});assert.equal(empty.checked,0);assert.deepEqual(keys(empty),[]);
assert.match(renderShiftChecks(empty),/没有可用于缺口核对的明确名单/);
assert.match(renderShiftChecks(partial),/不代表人手充足/);
""")

    def test_groups_are_alternatives_not_operator_names(self):
        self.js(r"""
const groups=[{name:'甲',operators:['乙']},{name:'小队',operators:['乙','丙']}];
const group={operators:['甲','小队','甲'],use_operator_groups:true};
const run=(ops,defs=groups)=>check({manufacture:[group,{operators:ops}]},['Mfg'],defs);
assert.deepEqual(keys(run(['甲'])),[]);assert.deepEqual(keys(run(['乙'])),['possible']);
assert.deepEqual(keys(run(['乙'],[...groups,groups[0]])),['group','possible']);
const missing=run(['乙'],[groups[0]]);assert.deepEqual(keys(missing),['group','possible']);assert.equal(missing.checked,1);
assert.deepEqual(keys(run(['乙'],[{name:'甲',operators:[]}])),['group','group']);
const repeated=run(['丁'],[groups[0],{name:'小队',operators:['乙','乙']}]);
assert.deepEqual(keys(repeated),['repeat']);assert.match(repeated.issues[0].label,/小队.*重复/);
""")

    def test_training_roles_and_exact_names_without_normalization(self):
        self.js(r"""
const training={operators:['通用'],candidates:['普通'],operatorsA:['甲'],operatorsB:['甲']};
const data=check({training:[training],manufacture:[{operators:['通用','普通']}]});
assert.deepEqual(keys(data),['shortage','ignored','possible']);
assert.deepEqual(data.issues[0].places.map(p=>p.role),['协助位','训练位']);
assert.match(renderShiftChecks(data),/训练室 1 号协助位[\s\S]*训练室 1 号训练位/);
assert.deepEqual(keys(check({training:[{...training,skip:true}]})),[]);
assert.deepEqual(keys(check({training:[{operatorsA:['甲','乙'],operatorsB:['甲']}]})),['possible']);
assert.deepEqual(keys(check({manufacture:['Ａ','A',' A','__proto__','constructor'].map(n=>({operators:[n]}))})),[]);
""")

    def test_no_markup_or_private_names_in_navigation_and_bounded_check(self):
        self.js(r"""
const name=`<img src=x onerror="'&">`, a={operators:[name]};
const flagged=check({manufacture:[a,a]});
const html=renderShiftChecks(flagged);assert.doesNotMatch(html,/<img|<[^>]*onerror/);
assert.match(html,/&lt;img src=x onerror=&quot;'&amp;&quot;&gt;/);
assert.match(html,/data-shift-go="manufacture:1"/);
const many=Array.from({length:30},(_,i)=>'干员'+i);
const long=renderShiftChecks(check({manufacture:Array(8).fill({operators:many})}));
assert.equal((long.match(/data-shift-issue/g)||[]).length,24);assert.match(long,/另 6 条/);assert.match(long,/另 2 处/);
const large=check({manufacture:Array(9).fill({operators:['A'],use_operator_groups:true})},['Mfg'],[{name:'A',operators:Array(1000).fill('甲')}]);
assert.ok(large.limited);assert.match(renderShiftChecks(large),/未做同名和缺口核对/);
assert.doesNotMatch(renderShiftChecks(large),/未发现|缺口核对：/);
""")

    def test_large_referenced_group_rendered_once_even_for_skipped_or_disabled_rooms(self):
        self.js(r"""
const group={name:'<组>',operators:Array.from({length:4096},(_,i)=>'干员'+i)};
const room={operators:[group.name,'未定义'],use_operator_groups:true};
const plan={rooms:{trading:Array(9).fill({...room,skip:true}),manufacture:Array(9).fill(room)},groups:[group]};
const html=renderInfrastRooms(plan,['Mfg']);
assert.match(html,/集中列出.*&lt;组&gt;.*干员4095/);assert.doesNotMatch(html,/<组>/);
assert.equal((html.match(/干员4095/g)||[]).length,1);
assert.equal((html.match(/引用编组/g)||[]).length,18);
assert.equal((html.match(/未定义编组：未定义/g)||[]).length,18);
assert.equal((html.match(/跳过换班/g)||[]).length,9);
""")

    def test_incomplete_or_invalid_partition_never_reports_coverage(self):
        self.js(r"""
const w=response.windows[0];
for(const windows of [[],[null],[{...w,end:1439}],[{...w,end:1441}],[{...w,start:1}],[w,w],
  [{...w,end:3.5}],[{...w,end:1},{...w,start:2}],[{...w,choices:[1]}],[{...w,choices:[0,0]}],
  [{...w,choices:[false]}],[{...w,choices:['<svg>']}],[{...w,choices:[]} ,{...w,start:1440}]]) {
  assert.equal(shiftCoverage(windows,1),null);assert.throws(()=>shiftSummary({...response,windows}),/时段表/);
}
const legacy=shiftSummary({...response,windows:[],source:'resource'});
assert.match(legacy,/无法统计空档和重叠/);assert.doesNotMatch(legacy,/完整覆盖|空档 1440/);
const missing=shiftSummary({...response,selected:null,plans:[{rooms:{}}],windows:[{...w,choices:[]}],mode:'period'});
assert.match(missing,/空档 1440 分钟/);assert.doesNotMatch(missing,/试算命中|完整覆盖/);
assert.match(shiftSummary(response),/单班覆盖 1440 分钟[\s\S]*完整覆盖/);
""")

    def test_private_host_preview_roundtrip_and_cross_midnight_coverage(self):
        original = [{'rooms': {'manufacture': [{'operators': ['甲']}, {'operators': ['甲']}]},
                     'period': [['21:00', '06:00'], ['23:00', '04:00']]},
                    {'rooms': {'manufacture': [{'operators': ['甲']}]}, 'period': [['08:00', '22:00']]}]
        task = Row(id='private-task', type='Infrast', enabled=True,
                   params={'mode': 10000, 'facilities': ['Mfg'], 'plan_mode': 'period'})
        profile = Row(name='private-profile', adb=Row(client_type='Official'), tasks=[task])
        before = deepcopy(profile)
        with tempfile.TemporaryDirectory() as tmp:
            request = dict(task_id=task.id, at='21:15', document=json.dumps(dict(plans=original, author='private')))
            data = preview_shifts(profile, request, Path(tmp), {}, datetime(2026, 12, 18, tzinfo=timezone.utc), available=False)
            self.assertEqual(list(Path(tmp).iterdir()), [])
        self.assertIsNone(data['selected'])
        self.assertEqual(profile, before)
        self.assertEqual(data['plans'], original)
        self.js('const data=' + json.dumps(data) + r""";
const before=JSON.stringify(data), html=shiftSummary(data);
assert.deepEqual(shiftCoverage(data.windows,2),{single:1260,gap:120,overlap:60});
for(const text of ['单班覆盖 1260 分钟','空档 120 分钟','重叠 60 分钟','06:00–08:00','21:00–22:00','重叠：第 1 班、第 2 班',
  '1 班请核对人员','主名单跨房重复：甲','至少还差 1 名']) assert.ok(html.includes(text),text);
assert.equal((html.match(/<rect /g)||[]).length,5);
assert.doesNotMatch(html,/试算命中|private|完整覆盖|当前策略不使用/);assert.equal(JSON.stringify(data),before);
""")

    def test_invalidated_inflight_response_and_auth_prompt_clear_roster(self):
        self.js(r"""
const task={type:'Infrast',id:'base',params:{filename:'x.json'}},state={currentView:'basement',settingMode:'advanced',selectedTask:0,
  profile:{name:'sample'}}, nodes={};
const $=id=>nodes[id]??={value:'',open:false,isConnected:true,focus(){},showModal(){this.open=true},close(){this.open=false}};
const isRunnerBusy=()=>false,selectedTask=()=>task,button={isConnected:true,dataset:{shiftAction:'preview'},focus(){}};
const inspectButton=$('shiftCheck'), target=$('shiftResult'), dialog=$('infrastDialog');let resume;
profileSession={name:'sample',tag:'saved',savedVersion:0};
function api(path,options){assert.equal(options.headers['If-Match'],'saved');assert.deepEqual(JSON.parse(options.body),{task_id:'base'});
  return new Promise(resolve=>{resume=resolve});}
let pending;inspectButton.click=()=>{pending=inspectButton.onclick()};
(async()=>{
  editInfrastSchedule(button);const old=resume,first=pending;
  profileSession.savedVersion=bumpProfileEditVersion();assert.ok(!dialog.open && !target.innerHTML);
  editInfrastSchedule(button);old({...response,source:'resource'});await first;assert.equal(target.innerHTML,'');
  resume({...response,source:'inline'});await pending;assert.equal(target.innerHTML,'');
  assert.match($('shiftStatus').textContent,/来源不一致/);
  inspectButton.click();resume({...response,source:'resource'});await pending;assert.match(target.innerHTML,/主名单跨房重复：甲/);
  promptForAccess();assert.ok(!dialog.open && !target.innerHTML && !dialog.innerHTML && !dismissInfrastSchedule);
  assert.deepEqual(task.params,{filename:'x.json'});
})().catch(e=>{throw e});
""")
