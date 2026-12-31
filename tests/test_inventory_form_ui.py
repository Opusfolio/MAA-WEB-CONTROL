"""Exercise real inventory editor code with synthetic controls and no browser or API."""
import shutil
import subprocess
import unittest
from pathlib import Path


HARNESS = r'''
const assert = require('node:assert/strict');
const fs = require('node:fs'), vm = require('node:vm');
for (const name of ['index', 'inventory']) {
  vm.runInThisContext(fs.readFileSync(`web/tasks/${name}.js`, 'utf8'), {filename:name});
}
UI_OPTIONS = {drops:[{value:'30011',label:'源岩'}, {value:'30012',label:'<b>恶意"'}, {value:'4004',label:'禁止'}]};
const state = {profile:{name:'test'}, currentView:'basement'};
const task = {type:'DepotMaintain', id:'stock', params:{targets:[]}};
let lock = false, saves = 0, err = '', selected = task, draft = null, rows = [], version = 'original';
let profileEditVersion = 1, profileSession = {name:'test',tag:'etag',savedVersion:1}, lastTaskForm = version;
let output = {}, error = {}, calls = [], complete;
function profileUrl(name) {return '/api/profiles/' + name;}
function checkProfileSession(session) {assert.equal(session, profileSession);}
function profileRequest(session,path,options) {
  calls.push([path,options.method,JSON.parse(options.body)]);
  return new Promise(resolve => {complete = resolve;});
}
function taskFormValues() {return version;}
function isProfileEditingLocked(){return lock;}
function selectedTask(){return selected;}
function collectTaskForm(){task.params = collectDepotMaintainParams();}
function scheduleSave(){saves++;}
function renderTasks(){}
function renderEditor(){rows = task.params.targets.map(makeRow); draft = null;}
function showError(e){err = e.message;}
function makeField(value){return {value:String(value),checked:value === true, hasAttribute(){return false;}, focus(){}};}
function makeRow(values={}){
  const fields = Object.fromEntries(Object.entries({item_id:'30011',stage:'1-7',quantity:10,medicine:0,stone:0,
    use_stone:false,use_medicine:false,...values}).map(([key,value])=>[key,makeField(value)]));
  return {fields, querySelector(s){return s === '[data-inventory-error]' ? error : fields[s.split('"')[1]];},remove(){draft=null;}};
}
const form = {querySelector(s){if(s==='[data-inventory-draft]')return draft; if(s==='[data-inventory-result]')return output; return makeField('');}};
const elements = {inventoryForm:form, stockMaxTimes:makeField(6)};
for(const [id,key] of inventoryFlags) elements[id] = makeField(key==='update_depot');
const $ = key => elements[key];
const document = {querySelectorAll(s){assert.equal(s,'[data-inventory-row]');return rows;}};
const button = (action, index) => ({isConnected:true,dataset:{inventoryAction:action,rowIndex:index},
  insertAdjacentHTML(position, markup){assert.match(markup,/data-inventory-draft/);assert.doesNotMatch(markup,/data-inventory-row=/);draft=makeRow({item_id:'',stage:''});}});
const preview = () => editInventoryTargets(button('preview'));
const reply = {trusted:true,scanned_at:'2026-01-01T00:00:00Z',update_depot:true,paused:false,
  rows:[{index:0,item_id:'30011',quantity:10,stage:'1-7',priority:1,status:'run',raw:1,current:1,deficit:9,medicine:0,stone:0,medicine_expire_days:2}]};
'''


@unittest.skipUnless(shutil.which('node'), 'Node not available')
class InventoryFormTests(unittest.TestCase):
    def run_js(self, body):
        script = HARNESS + '\n(async()=>{\n' + body + '\n})().catch(e=>{console.error(e);process.exitCode=1;});'
        result = subprocess.run(['node', '-'], cwd=Path(__file__).resolve().parents[1], input=script,
                                encoding='utf-8', capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_escaped_filter_choices_legacy_aliases_and_budgets(self):
        self.run_js(r'''
        const source={targets:[{item_id:'30011',quantity:1,stage:'"><img>',medicine:1,use_medicine:true,stone:2,use_stone:true}],
                      use_medicine:'false',use_stone:true,use_expiring_medicine:true};
        const html=renderDepotMaintainGeneral(source,escapeHtmlFallback);
        const malformed=renderDepotMaintainGeneral({targets:null,enable:false},escapeHtmlFallback);
        assert.match(malformed,/原有 targets/);assert.match(malformed,/内部开关/);
        assert.match(malformed,/data-inventory-action="add" disabled/);
        assert.match(html,/list="inventoryItems"/);assert.match(html,/list="inventoryStages"/);
        assert.doesNotMatch(html,/<img>|<b>|禁止|value="CurrentStage"/);
        assert.match(html,/data-invalid-stock/);assert.match(html,/药剂 0 · 源石 2 · 临期药剂另计/);
        assert.match(html,/data-inventory-action="preview"/);
        rows=[makeRow({item_id:'源岩', stage:'龙门币',quantity:999999,medicine:999,stone:3,use_stone:true})];
        const p=collectDepotMaintainParams();
        assert.equal(p.targets[0].item_id,'30011');assert.equal(p.targets[0].stage,'CE-6');
        assert.equal(p.targets[0].stone,3); assert.equal(p.use_stone,false);
        assert.equal(p.update_depot,true);assert.equal(p.max_times,6);
        ''')

    def test_stage_calendar_keeps_closed_and_saved_expired_codes_without_cross_server_fallback(self):
        self.run_js(r'''
        const calendar = {
          stages:['1-7','CurrentStage','SSReopen-1','Annihilation','Chernobog@Annihilation',
            {value:'LS-AUTO',label:'经验 · 最高可代理关'}],
          closed_stages:[{value:'CE-6',label:'<龙门币>'}, '1-7'],
          expired_stages:['XX-8','XX-9','1-7']
        };
        UI_OPTIONS.by_client = {Official:calendar, YoStarEN:{stages:['CE-6'], closed_stages:[]}};
        assert.equal(inventoryStage('LS-AUTO'),'LS-AUTO');
        assert.equal(inventoryStage('LS'),'LS-6');
        assert.equal(inventoryStageNote('LS-AUTO',inventoryStageChoices()),'');
        const source = {targets:['XX-8','CE-6','1-7','AN','ZZ-1'].map((stage,i)=>({stage,item_id:String(30011+i),quantity:10}))};
        const saved = JSON.stringify([source,calendar]);
        const choices = inventoryStageChoices(source.targets);
        assert.deepEqual([...choices.keys()],['1-7','LS-AUTO','CE-6','XX-8']);
        assert.equal(inventoryStageNote('龙门币',choices),'今日未开放');
        assert.equal(inventoryStageNote('XX-9',choices),'活动已结束');
        assert.equal(inventoryStageNote('ZZ-1',choices),'');
        assert.equal(inventoryStageNote('1-7',choices),'');
        assert.match(inventoryStageNote('AN',choices),/剿灭/);
        const html = renderDepotMaintainGeneral(source,escapeHtmlFallback);
        assert.match(html,/value="CE-6" label="&lt;龙门币&gt;（今日未开放）"/);
        assert.match(html,/value="XX-8" label="XX-8（活动已结束）"/);
        assert.match(html,/data-inventory-stage-note>活动已结束/);
        assert.match(html,/data-stock-field="stage" value="AN"/);
        assert.doesNotMatch(html,/<龙门币>|value="Annihilation"/);
        state.profile.adb = {client_type:'YoStarEN'};
        assert.equal(inventoryStageNote('CE-6',inventoryStageChoices()),'');
        assert.match(inventoryStageNote('LS-AUTO',inventoryStageChoices()),/v6\.24\.0/);
        state.profile.adb.client_type='YoStarJP';
        assert.doesNotMatch(renderDepotMaintainGeneral(source,escapeHtmlFallback),/今日未开放|活动已结束/);
        assert.equal(JSON.stringify([source,calendar]),saved);
        ''')

    def test_independent_activity_expiry_and_verified_preview_days(self):
        self.run_js(r'''
        rows=[makeRow()];
        elements.stockActivityExpire.checked=true;
        const p=collectDepotMaintainParams();
        assert.equal(p.use_expiring_medicine,false);
        assert.equal(p.use_activity_expire,true);
        assert.match(inventoryBudget(p,p.targets[0]),/按活动期限/);
        elements.stockExpiring.checked=true;
        assert.match(inventoryBudget(collectDepotMaintainParams(),p.targets[0]),/取较长者/);
        reply.rows[0].medicine_expire_days=4;
        assert.match(inventorySummary(reply,p.targets),/临期药 4 天/);
        reply.rows[0].medicine_expire_days=0;
        assert.match(inventorySummary(reply,p.targets),/不用临期药/);
        for(const invalid of [8,-1,true,'4',2.5]) {
          reply.rows[0].medicine_expire_days=invalid;
          assert.throws(()=>inventorySummary(reply,p.targets));
        }
        ''')

    def test_activity_preset_cannot_commit_late_or_changed_responses(self):
        self.run_js(r'''
        const preset={key:'event',label:'<img>',targets:[{stage:'EA-7',item_id:'30011',quantity:200}]};
        const data={client_type:'Official',presets:[preset]};
        const activities={replaceChildren(){this.innerHTML='';},querySelector:()=>({focus(){}})};
        const review={replaceChildren(){this.innerHTML='';},querySelector:()=>({focus(){}})};
        const oldQuery=form.querySelector;
        form.querySelector=s=>s==='[data-inventory-activities]'?activities:
          s==='[data-inventory-preset-review]'?review:oldQuery(s);
        let finish,notice='';
        global.showNotice=msg=>notice=msg;
        global.api=path=>{assert.equal(path,'/api/options/inventory-activities?client_type=Official');
          return new Promise(resolve=>finish=resolve)};
        const go=action=>editInventoryTargets({isConnected:true,dataset:{inventoryAction:action,activity:'true',presetIndex:'0'}});
        let work=go('activities');
        profileEditVersion++;finish(data);await work;
        assert.equal(activities.snapshot,undefined);
        work=go('activities');lock=true;finish(data);await work;lock=false;
        assert.equal(activities.snapshot,undefined);
        work=go('activities');finish({...data,version_skipped:2});await work;
        assert.match(activities.innerHTML,/&lt;img&gt;/);
        assert.match(activities.innerHTML,/2 关未通过核心版本核对/);
        await go('preset');
        assert.match(review.innerHTML,/EA-7/);
        work=go('applyPreset');
        await go('cancelPreset');
        finish(data);await work;
        assert.equal(saves,0);
        await go('preset');
        work=go('applyPreset');
        finish({...data,presets:[]});await work;
        assert.match(notice,/已结束/);
        assert.equal(saves,0);assert.deepEqual(task.params.targets,[]);
        assert.equal(err,'');
        ''')

    def test_inventory_presets_preserve_existing_targets_and_validate_new_ones(self):
        self.run_js(r'''
        const current = [{item_id:"3261",stage:"PR-A-1",quantity:55,medicine:2,use_medicine:true}];
        const source = {label:'<img>',targets:[{item_id:'3261',stage:'PR-A-1',quantity:20},
          {item_id:'3231',stage:'PR-A-1',quantity:20,use_stone:true,stone:2},
          {item_id:'3231',stage:'PR-A-1',quantity:20}]};
        const before=JSON.stringify([current,source]);
        const changes=inventoryPresetTargets(source,current);
        assert.deepEqual(changes.skipped,['3261','3231']);
        assert.deepEqual(changes.additions,[{item_id:'3231',stage:'PR-A-1',quantity:20,
          use_stone:false,stone:0,use_medicine:false,medicine:0}]);
        assert.equal(JSON.stringify([current,source]),before);
        UI_OPTIONS.inventory_presets=[source];
        assert.match(renderDepotMaintainGeneral(task.params,escapeHtmlFallback),/&lt;img&gt;/);
        assert.throws(()=>inventoryPresetTargets(source,Array.from({length:100},(_,i)=>({item_id:String(i+1)}))),/100/);
        for(const delta of [{item_id:'4004'},{quantity:1000000},{stage:'当前/上次'},{stage:'<img>\nX'}]) {
          assert.throws(()=>inventoryPresetTargets({targets:[{...source.targets[0],...delta}]},[]));
        }
        assert.equal(collectInventoryRow(makeRow({item_id:'4001',quantity:5000000,stage:'CE'})).quantity,5000000);
        const old={item_id:'4001',quantity:5000000,stage:'CE'};
        const edited=collectInventoryRow(makeRow(old));
        assert.equal(edited.stage,'CE-AUTO');
        const html=inventoryRow({targets:[old]},old,0,new Map(),escapeHtmlFallback);
        assert.match(html,/旧简称 CE 仍指 CE-6/);
        assert.match(html,/data-stock-field="stage" value="CE-6"/);
        assert.equal(collectInventoryRow(makeRow({...old,stage:'CE-6'}),old).stage,'CE-6');
        assert.equal(old.stage,'CE');
        assert.throws(()=>collectInventoryRow(makeRow({item_id:'4001',quantity:5000001})),/5000000/);
        ''')

    def test_invalid_values_and_duplicate_no_fallback(self):
        self.run_js(r'''
        for (const [key,invalid] of Object.entries({item_id:['','4004','0','-1','１２','3213'],
          stage:['',' ','当前','上次','CurrentStage','currentstage','1-7;CE-6','SSReopen-AS'],
          quantity:['','0','1.5','1e3','-1','1000000'],stone:['-1','1000',''],medicine:['1.2','-1','true']})) {
          for (const v of invalid){rows=[makeRow({[key]:v})];assert.throws(collectDepotMaintainParams);}
        }
        rows=[makeRow(),makeRow({item_id:'源岩'})];assert.throws(collectDepotMaintainParams,/重复/);
        rows=[makeRow()]; for(const v of ['', '-5','0','1.2','2147483648','true','1e5']){
          elements.stockMaxTimes.value=v;assert.throws(collectDepotMaintainParams,/场次/);
        }
        assert.equal(saves,0);assert.deepEqual(task.params.targets,[]);
        ''')

    def test_draft_confirmation_cancel_reorder_lock_and_delete(self):
        self.run_js(r'''
        await editInventoryTargets(button('add'));assert.equal(saves,0);assert.deepEqual(collectDepotMaintainParams().targets,[]);
        await editInventoryTargets(button('confirm'));assert.equal(saves,0);assert.match(error.textContent,/材料/);
        draft.fields.item_id.value='30011';draft.fields.stage.value='1-7';
        await editInventoryTargets(button('confirm'));assert.equal(saves,1);
        await editInventoryTargets(button('add'));draft.fields.item_id.value='30011';draft.fields.stage.value='1-7';
        await editInventoryTargets(button('confirm'));assert.equal(saves,1);assert.match(error.textContent,/重复/);
        await editInventoryTargets(button('cancel'));assert.equal(saves,1);assert.equal(draft,null);
        draft=makeRow({item_id:'30012',stone:5,use_stone:true});await editInventoryTargets(button('confirm'));
        await editInventoryTargets(button('up','1'));assert.equal(task.params.targets[0].stone,5);
        await editInventoryTargets(button('down','0'));assert.equal(task.params.targets[0].stone,0);
        for(const index of ['-1','2','0.1','']) await editInventoryTargets(button('remove',index));
        lock=true;await editInventoryTargets(button('remove','0'));assert.equal(saves,4);
        lock=false;await editInventoryTargets(button('remove','0'));assert.equal(saves,5);
        assert.deepEqual(task.params.targets.map(t=>t.item_id),['30012']);
        ''')

    def test_collapsed_material_survives_reordering_and_name_normalization(self):
        self.run_js(r'''
        rows=[makeRow({item_id:'源岩'}), makeRow({item_id:'30012'})];
        collectTaskForm();
        rows[0].open=false;
        await editInventoryTargets(button('up','1'));
        assert.equal(saves,1);
        assert.equal(rows[1].fields.item_id.value,'30011');
        assert.equal(rows[1].open,false);
        assert.notEqual(rows[0].open,false);
        ''')

    def test_folding_keeps_data_and_clear_requires_current_confirmed_task(self):
        self.run_js(r'''
        rows=[makeRow(),makeRow({item_id:'30012',quantity:87})];
        elements.stockMedicine.checked=true;
        collectTaskForm();
        const original=JSON.stringify(task.params);
        const html=renderDepotMaintainGeneral(task.params,escapeHtmlFallback);
        assert.match(html,/data-inventory-row="1" open/);
        assert.match(html,/源岩 · 1-7 · 目标 10/);
        assert.doesNotMatch(html,/<b>/);
        form.querySelectorAll=document.querySelectorAll;
        await editInventoryTargets(button('collapse'));
        assert.ok(rows.every(r=>r.open===false));
        assert.deepEqual(collectDepotMaintainParams(),task.params);
        await editInventoryTargets(button('expand'));
        assert.ok(rows.every(r=>r.open));
        let accepts=0;
        globalThis.window={confirm(msg){assert.match(msg,/2 项/);accepts++;return false;}};
        await editInventoryTargets(button('clear'));
        assert.equal(accepts,1);assert.equal(saves,0);
        const profile=state.profile;
        for(const change of [()=>profileEditVersion++,()=>selected={},()=>lock=true,()=>version='changed',
          ()=>state.profile={...profile},()=>task.params.targets[0].quantity++,()=>draft=makeRow()]){
          window.confirm=()=>{change();return true;};
          await editInventoryTargets(button('clear'));
          assert.equal(task.params.targets.length,2);assert.equal(saves,0);
          state.profile=profile;version='original';profileEditVersion=1;selected=task;lock=false;
          task.params=JSON.parse(original);draft=null;
        }
        window.confirm=()=>true;
        draft=makeRow();await editInventoryTargets(button('clear'));assert.equal(saves,0);
        draft=null;lock=true;await editInventoryTargets(button('clear'));assert.equal(saves,0);
        lock=false;await editInventoryTargets(button('clear'));assert.equal(saves,1);
        assert.deepEqual(task.params,{...JSON.parse(original),targets:[]});
        await editInventoryTargets(button('clear'));assert.equal(saves,1);
        assert.doesNotMatch(renderDepotMaintainGeneral(task.params,escapeHtmlFallback),/data-inventory-action="clear"/);
        ''')

    def test_inline_readings_are_verified_together_and_discarded_on_input(self):
        self.run_js(r'''
        rows=[makeRow()];collectTaskForm();
        const original=JSON.stringify(task.params);
        const bar={setAttribute(key,value){this[key]=value;}}, label={};
        const reading={hidden:true,querySelector:s=>s==='span'?label:bar};
        const get=rows[0].querySelector;
        rows[0].querySelector=s=>s==='[data-inventory-reading]'?reading:get(s);
        const run=async data=>{const waiting=preview();complete(data);await waiting;};
        await run(reply);
        assert.equal(reading.hidden,false);assert.equal(bar.value,1);assert.equal(bar.max,10);
        assert.match(bar['aria-valuetext'],/优先级 1 .*缺 9 · 10%/);
        const change=patch=>({...reply,rows:[{...reply.rows[0],...patch}]});
        await run(change({raw:3,current:11,deficit:0,status:'met',priority:null}));
        assert.match(label.textContent,/已达标 .*原有 3 \+ 折算 8.*100%/);assert.equal(bar.value,10);
        await run(change({raw:3,current:null,deficit:null,status:'unknown',priority:null}));
        assert.match(label.textContent,/原有 3，折算待核/);assert.ok(bar.hidden);
        await run(change({current:9,deficit:1,status:'met',priority:null}));
        assert.equal(reading.hidden,true);assert.match(output.textContent,/试算结果与当前目标不符/);
        for(const bad of [{status:'met',current:null,raw:null,deficit:null,priority:null},
          {status:'deferred',current:10,deficit:0,priority:null},
          {status:'closed',current:null,raw:false,deficit:null,priority:null}]) {
          assert.throws(()=>inventorySummary(change(bad),task.params.targets));
        }
        const awaiting=preview();clearInventoryReadings(form);complete(reply);await awaiting;
        assert.ok(reading.hidden);assert.equal(output.textContent,'');
        const big={...task.params.targets[0],item_id:'4001',quantity:5000000};
        const result=inventoryProjection(change({...big,current:4999999,raw:4999999,deficit:1}),[big]);
        assert.match(result.readings[0].label,/99\.9%/);
        const automatic = [{...task.params.targets[0],stage:'LS-AUTO'}];
        assert.match(inventorySummary(change({stage:'LS'}), automatic), /LS（最高可代理关）/);
        for (const stage of ['LS-6','CE','LS-AUTO']) {
          assert.throws(() => inventorySummary(change({stage}), automatic), /不符/);
        }
        assert.throws(() => inventorySummary(change({stage:'LS'}), [{...automatic[0],stage:'LS-6'}]), /不符/);
        assert.equal(saves,0);assert.equal(original,JSON.stringify(task.params));
        ''')

    def test_preview_read_only_scoped_and_rejects_stale_response(self):
        self.run_js(r'''
        rows=[makeRow()];collectTaskForm();const original=JSON.stringify(task.params);
        profileSession.pending=true;await preview();assert.equal(calls.length,0);
        profileSession.pending=false;
        const pending=preview();complete(reply);await pending;
        assert.deepEqual(calls,[['/api/profiles/test/inventory-preview','POST',{task_id:'stock'}]]);
        assert.match(output.textContent,/预计顺序：#1/);assert.match(output.textContent,/缺 9/);
        for(const change of [()=>version='edited',()=>profileSession.tag='new',()=>selected={},()=>lock=true,
          ()=>profileEditVersion++,()=>task.params.targets[0].quantity++,()=>profileSession={...profileSession}]) {
          const wait=preview();change();complete(reply);await wait;assert.doesNotMatch(output.textContent,/缺 9/);
          version='original';profileSession.tag='etag';selected=task;lock=false;profileEditVersion=1;task.params=JSON.parse(original);
        }
        assert.equal(calls.length,8);assert.equal(saves,0);
        const unknown={...reply, trusted:false,rows:[{...reply.rows[0],current:null,raw:null,status:'unknown',priority:null,deficit:null}]};
        assert.match(inventorySummary(unknown,task.params.targets),/不按 0 计算/);
        assert.throws(()=>inventorySummary({...reply,trusted:false},task.params.targets));
        assert.throws(()=>inventorySummary(reply,[{...task.params.targets[0],quantity:4}]));
        ''')
