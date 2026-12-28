"""Synthetic private drafts; exercise the real form model and host import projection."""
import json
import shutil
import subprocess
import unittest
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Row

from app.infrast_plans import import_schedule
from app.infrast_preview import preview_shifts


RUN = r"""
const fs=require('node:fs'),vm=require('node:vm');
const ctx=vm.createContext({assert:require('node:assert/strict'),TextEncoder,TextDecoder,
  print:value=>process.stdout.write(JSON.stringify(value))});
for(const name of ['index','infrast','infrastRooms','infrastChecks','infrastCoverage','infrastDraft','infrastDraftForm','infrastSchedule']) {
  vm.runInContext(fs.readFileSync(`web/tasks/${name}.js`,'utf8'),ctx,{filename:name});
}
vm.runInContext(fs.readFileSync(0,'utf8'),ctx,{filename:'draft.vm.js'});
"""

MODEL = r"""
const d=makeShiftDraft(['Mfg','Dorm','Training','AssistantChange']);
const item=()=>d.plans[d.index];
const change=(name,value,pos)=>assert.ok(setShiftDraftField(d,name,value,pos));
const act=(name,pos)=>assert.ok(shiftDraftAction(d,name,pos));
"""

MODAL = r"""
const task={type:'Infrast',id:'base',params:{mode:10000,plan_mode:'fixed',plan_index:0,
  custom_infrast_file:'original.json',facility:['Mfg'],other:'keep'}};
const state={currentView:'basement',settingMode:'advanced',selectedTask:0};
let profileEditVersion=7,profileSession={name:'test',tag:'v1',savedVersion:7};
let saves=0,notices=0,locked=false,mounted,edited,question=()=>true;
const nodes={},window={confirm:message=>question(message)};
const $=id=>nodes[id]??={value:'',open:false,isConnected:true,focus(){},showModal(){this.open=true},close(){this.open=false},querySelector(){return null}};
const isProfileEditingLocked=()=>locked,selectedTask=()=>task,profileUrl=()=>'/api/profiles/test';
const renderEditor=()=>{},scheduleSave=()=>saves++,showNotice=()=>notices++;
mountShiftDraft=(host,d,invalidate)=>{mounted=d;edited=invalidate};
const dialog=$('infrastDialog'), before=JSON.stringify(task), pending=[];
function profileRequest(session,url,options) {
  assert.equal(session,profileSession);assert.equal(url,'/api/profiles/test/infrast-preview');
  assert.deepEqual(Object.keys(options).sort(),['body','method']);assert.equal(options.method,'POST');
  const body=JSON.parse(options.body);assert.equal(body.task_id,'base');
  assert.deepEqual(Object.keys(body).sort(),body.document?['document','task_id']:['task_id']);
  const plans=body.document?JSON.parse(body.document).plans:[{rooms:{manufacture:[{operators:['甲']}]}}];
  const result={source:body.document?'upload':'resource',mode:'fixed',selected:0,following:null,facilities:['Mfg'],
    plans,warnings:[],windows:[{start:0,end:1440,choices:[]}],local:'2026-12-22T12:00+08:00',game_day:'2026-12-22',weekday:1};
  return new Promise(resolve=>pending.push(update=>resolve({...result,...update})));
}
const openShift=action=>editInfrastSchedule({isConnected:true,dataset:{shiftAction:action},focus(){}});
const tryApply=()=>$('shiftApply').onclick();
const review=async update=>{const work=$('shiftCheck').onclick();assert.equal(pending.length,1);pending.shift()(update);await work;};
const unchanged=()=>{assert.equal(JSON.stringify(task),before);assert.equal(saves,0)};
"""


@unittest.skipUnless(shutil.which('node'), 'node is not available')
class DraftTest(unittest.TestCase):
    def js(self, script, *, modal=False):
        if modal:
            script = MODAL + '(async()=>{\n' + script + "\nprint('finished')})().catch(e=>{throw e});"
        result = subprocess.run(['node', '-e', RUN], input=MODEL + script, capture_output=True, encoding='utf-8',
                                cwd=Path(__file__).resolve().parents[1], timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        if modal:
            self.assertEqual(result.stdout, '"finished"')
        return json.loads(result.stdout) if result.stdout else None

    def test_blank_explicit_no_change_limits_and_detached_copy(self):
        self.js(r"""
assert.deepEqual(item(),{rooms:{manufacture:[],dormitory:[],training:[]}});
assert.equal(shiftDraftAction(d,'remove'),false);
act('unset');assert.ok(!Object.hasOwn(item().rooms,'manufacture'));act('empty');
act('addRoom');change('operators',' A \n甲，乙\r\n\n丙\n丙');change('sort',true);change('autofill',true);
act('addPeriod');change('start','22:00',0);change('end','06:00',0);
const original=item(), snapshot=JSON.stringify(original);
assert.deepEqual(original.rooms.manufacture[0].operators,[' A ','甲，乙','丙','丙']);
act('copy');change('skip',true);change('end','24:00',0);change('operators','乙');
assert.equal(JSON.stringify(original),snapshot);act('earlier');assert.equal(d.index,0);assert.equal(d.plans[1],original);
act('later');assert.equal(d.index,1);act('remove');assert.equal(item(),original);
while(item().rooms.manufacture.length<9) act('addRoom');assert.equal(shiftDraftAction(d,'addRoom'),false);
while(item().period.length<32) act('addPeriod');assert.equal(shiftDraftAction(d,'addPeriod'),false);act('removePeriod',4);
while(d.plans.length<32) act('add');assert.equal(shiftDraftAction(d,'copy'),false);assert.equal(shiftDraftAction(d,'add'),false);
assert.equal(setShiftDraftField(d,'__proto__',true),false);assert.equal(setShiftDraftField(d,'operatorsA','甲'),false);
assert.deepEqual(Object.keys(JSON.parse(shiftDraftDocument(d))),['plans']);
""")

    def test_group_order_drone_guard_and_sparse_actions(self):
        self.js(r"""
act('addGroup');change('groupName','甲组');change('members','甲\n乙');
act('addGroup');change('groupName','乙组');change('members','丙');act('upGroup');
assert.equal(d.group,0);assert.equal(item().groups[0].name,'乙组');act('downGroup');act('removeGroup');
assert.deepEqual(item().groups,[{name:'甲组',operators:['甲','乙']}]);
act('addRoom');change('use_operator_groups',true);change('operators','甲组');change('product','Pure Gold');
assert.equal(setShiftDraftField(d,'droneRoom','manufacture'),false);assert.ok(!item().drones);
change('drones',true);change('droneRoom','manufacture');
assert.throws(()=>shiftDraftAction(d,'popRoom'),/无人机目标/);
assert.equal(item().rooms.manufacture.length,1);act('addRoom');act('popRoom');
change('drones',false);act('popRoom');assert.deepEqual(item().rooms.manufacture,[]);
assert.deepEqual(item().drones,{enable:false,room:'manufacture'});assert.ok(!item().Fiammetta);
change('Fiammetta',true);change('fiaTarget','甲');change('fiaOrder','post');change('Fiammetta',false);
assert.deepEqual(item().Fiammetta,{enable:false,target:'甲',order:'post'});
""")

    def test_host_projection_roundtrip_without_files_or_profile_changes(self):
        doc = self.js(r"""
change('name','  夜班  ');act('addPeriod');change('start','21:00',0);change('end','6:00',0);
act('addGroup');change('groupName','一组');change('members','甲\n乙');
act('addRoom');change('operators','一组');change('use_operator_groups',true);change('candidates','丙');change('product','Pure Gold');
change('drones',true);change('droneRoom','manufacture');change('droneIndex','1');change('droneOrder','post');
d.key='training';act('addRoom');change('operatorsA','甲');change('operatorsB','乙\n丙');
change('Fiammetta',true);change('fiaTarget','丁');change('fiaOrder','pre');
act('add');change('name','白班');act('addPeriod');change('start','06:00',0);change('end','21:00',0);
print(shiftDraftDocument(d));
""")
        task = Row(type='Infrast', id='test', enabled=True, params=dict(mode=10000, plan_mode='period',
                   facilities=['制造站', '宿舍', '训练室'], filename='absent.json'))
        profile = Row(name='private', tasks=[task], adb=Row(client_type='Official'))
        before = deepcopy(profile)
        with TemporaryDirectory() as tmp:
            for at, selected in [('21:00', 0), ('05:59', 0), ('06:00', 1), ('20:59', 1)]:
                data = preview_shifts(profile, dict(task_id='test', document=doc, at=at), Path(tmp), {},
                                      datetime(2026, 12, 18, tzinfo=timezone.utc), available=False)
                self.assertEqual(data['selected'], selected)
                self.assertEqual(data['source'], 'upload')
                self.assertEqual(data['plans'], json.loads(doc)['plans'])
            self.assertEqual(list(Path(tmp).iterdir()), [])
        self.assertEqual(before, profile)
        self.assertEqual(data['plans'][0]['name'], '夜班')
        self.js('const reviewed=' + json.dumps(data) + ';const documentText=' + json.dumps(doc) + r""";
assert.ok(sameShiftProjection(reviewed.plans,JSON.parse(documentText).plans));
const html=shiftSummary(reviewed);assert.match(html,/完整覆盖/);assert.match(html,/协助位：甲/);
assert.match(html,/可能共用：乙/);assert.match(html,/制造站 1 号，换班后/);
assert.doesNotMatch(html,/名单缺口/);
""")

    def test_strict_import_remains_authoritative_for_bad_drafts(self):
        docs = self.js(r"""
const bad=[];act('addPeriod');change('start','23:00',0);change('end','25:00',0);bad.push(shiftDraftDocument(d));
act('removePeriod',0);act('addRoom');change('use_operator_groups',true);change('operators','找不到');bad.push(shiftDraftDocument(d));
act('addGroup');change('groupName','找不到');change('members','');bad.push(shiftDraftDocument(d));
change('members','测试');change('drones',true);change('droneRoom','manufacture');change('droneIndex','2');bad.push(shiftDraftDocument(d));
change('drones',false);change('Fiammetta',true);bad.push(shiftDraftDocument(d));
change('Fiammetta',false);change('members','http://example.invalid');bad.push(shiftDraftDocument(d));
print(bad);
""")
        for i, doc in enumerate(docs):
            with self.subTest(case=i), self.assertRaises(ValueError):
                import_schedule(doc)

    def test_sparse_legacy_copy_escape_and_utf8_limits(self):
        self.js(r"""
const text='</textarea><img src=x onerror="bad">&',plan={name:text,groups:[{name:text,operators:[text]}],
  rooms:{manufacture:[{operators:[text],product:text}]},Fiammetta:{target:text},drones:{room:'manufacture'}};
const original=JSON.stringify(plan), copy=makeShiftDraft(['Mfg'],[{rooms:{}},plan],1);
for(const tab of ['period','rooms','groups','actions']) {
  copy.tab=tab;const html=shiftDraftForm(copy);assert.doesNotMatch(html,/<img|"bad"/);assert.match(html,/&lt;img/);
}
assert.equal(JSON.stringify(copy.plans[1]),original);assert.ok(sameShiftProjection(copy.plans[1],plan));
const roster=renderInfrastRooms(plan,['Mfg']);assert.match(roster,/未被房间引用的编组/);assert.doesNotMatch(roster,/<img|data-edit-room/);
assert.match(renderInfrastRooms(plan,['Mfg'],true),/data-edit-room="manufacture:0"/);
copy.plans[1].rooms.manufacture[0].operators[0]='甲';assert.equal(JSON.stringify(plan),original);
assert.ok(!sameShiftProjection([{a:1},{b:2}],[{b:2},{a:1}]));assert.ok(!sameShiftProjection([],{}));
assert.ok(!sameShiftProjection({rooms:{}},{rooms:{},extra:1}));assert.ok(sameShiftProjection({a:1,b:2},{b:2,a:1}));
act('addRoom');change('operators',Array(15000).fill('大名单').join('\n'));
assert.throws(()=>shiftDraftDocument(d),/128 KiB/);assert.throws(()=>act('copy'),/128 KiB/);assert.equal(d.plans.length,1);
assert.throws(()=>makeShiftDraft([],d.plans),/128 KiB/);
assert.throws(()=>makeShiftDraft([],[{rooms:{},period:Array(33).fill(['00:00','23:59'])}]),/32 个时段/);
""")

    def test_resource_copy_old_reply_no_match_projection_and_confirm(self):
        self.js(r"""
let job;$('shiftCheck').click=()=>{job=$('shiftCheck').onclick()};
openShift('preview');pending.shift()({selected:null});await job;
assert.ok(!$('shiftEdit').hidden);$('shiftEdit').onclick();assert.equal(mounted.plans[0].rooms.manufacture[0].operators[0],'甲');
assert.equal($('shiftResult').innerHTML,'');unchanged();
const old=$('shiftCheck').onclick(), finish=pending.shift();setShiftDraftField(mounted,'operators','乙');edited();
await review({selected:null});assert.ok($('shiftApply').disabled);tryApply();unchanged();
await review({plans:[{rooms:{}}]});assert.match($('shiftStatus').textContent,/不一致/);assert.ok($('shiftApply').disabled);
await review({source:'resource'});assert.ok($('shiftApply').disabled);assert.match($('shiftStatus').textContent,/来源不一致/);
await review();assert.ok(!$('shiftApply').disabled);finish();await old;
assert.match($('shiftResult').innerHTML,/干员：乙/);assert.doesNotMatch($('shiftResult').innerHTML,/干员：甲/);unchanged();
question=()=>false;tryApply();unchanged();assert.ok(dialog.open);
question=()=>true;tryApply();assert.equal(saves,1);assert.ok(!dialog.open && !dialog.innerHTML && !dismissInfrastSchedule);
assert.deepEqual(task.params,{mode:10000,plan_mode:'fixed',plan_index:0,facility:['Mfg'],other:'keep',filename:'',
  inline_plan:{plans:[{rooms:{manufacture:[{operators:['乙']}]}}]}});
""", modal=True)

    def test_stale_revision_lock_and_disconnect_never_apply(self):
        self.js(r"""
profileSession.pending={};openShift('new');assert.equal(notices,1);assert.ok(!dialog.open);profileSession.pending=null;
state.eventsDisconnected=true;openShift('new');assert.equal(notices,2);assert.ok(!dialog.open);state.eventsDisconnected=false;
for(const bad of [()=>profileSession.tag='v2',()=>profileSession.pending={},()=>profileSession.deferred={},
  ()=>profileSession.conflict=true,()=>state.eventsDisconnected=true,()=>locked=true,()=>profileEditVersion++,
  ()=>state.selectedTask++,()=>state.settingMode='general',()=>$('shiftTime').value='12:00',()=>mounted.plans[0].name='changed']) {
  openShift('new');assert.deepEqual(mounted.plans,[{rooms:{manufacture:[]}}]);assert.equal(pending.length,0);
  await review();assert.equal($('shiftApply').disabled,false);bad();tryApply();unchanged();assert.ok($('shiftApply').disabled);
  dismissInfrastSchedule();profileSession={name:'test',tag:'v1',savedVersion:7};profileEditVersion=7;locked=false;
  state.settingMode='advanced';state.selectedTask=0;state.eventsDisconnected=false;$('shiftTime').value='';
}
openShift('new');await review();question=()=>{profileSession.tag='v3';return true};tryApply();unchanged();
assert.ok($('shiftApply').disabled);dismissInfrastSchedule();
""", modal=True)

    def test_imported_file_to_copy_and_edit_during_request(self):
        self.js(r"""
openShift('import');const file={name:'x.json',size:22,arrayBuffer:async()=>new TextEncoder().encode('{"plans":[{"rooms":{}}]}')};
$('shiftFile').files=[file];const upload=$('shiftCheck').onclick();
await Promise.resolve();await Promise.resolve();pending.shift()();await upload;
$('shiftEdit').onclick();assert.ok($('shiftUpload').hidden && $('shiftApply').disabled);
file.arrayBuffer=()=>{throw Error('file reread')};setShiftDraftField(mounted,'name','乙');edited();
const work=$('shiftCheck').onclick();const stale=pending.shift();setShiftDraftField(mounted,'name','丙');edited();
stale();await work;assert.equal($('shiftResult').innerHTML,'');assert.ok($('shiftApply').disabled);
await review();assert.match($('shiftResult').innerHTML,/第 1 班 · 丙/);unchanged();
dismissInfrastSchedule();assert.ok(!dialog.innerHTML);unchanged();
""", modal=True)

    def test_unmatched_review_may_download_only_approved_projection_not_apply(self):
        self.js(r"""
const files=[];window.downloadTextFile=(text,name)=>files.push([JSON.parse(text),name]);
openShift('new');await review({selected:null,warnings:['not for export']});
assert.ok($('shiftApply').disabled && !$('shiftDownload').hidden);
question=()=>false;$('shiftDownload').onclick();assert.equal(files.length,0);
question=msg=>msg.includes('私有');$('shiftDownload').onclick();
assert.deepEqual(files,[[{plans:[{rooms:{manufacture:[]}}]},'infrast-private.json']]);
tryApply();unchanged();await review();question=()=>{locked=true;return true};$('shiftDownload').onclick();
assert.equal(files.length,1);assert.ok($('shiftDownload').hidden);unchanged();
""", modal=True)
