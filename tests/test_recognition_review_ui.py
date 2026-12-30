"""Exercise the records helper with synthetic, isolated Node fixtures only."""
import shutil
import subprocess
import unittest
from pathlib import Path


HARNESS = r'''
const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict');
for (const file of ['tasks/index', 'tasks/inventory', 'tasks/progression', 'views/tools/operatorRoster', 'views/tools/recognitionReview']) {
  vm.runInThisContext(fs.readFileSync(`web/${file}.js`, 'utf8'), {filename:file});
}
const escapeHtml = escapeHtmlFallback;
const plans = [{name:'<甲>',elite:2,skill_level:7,skill_mastery:[1,2,0]}, {name:'乙',elite:1}, {name:'丙',elite:1}];
const targets = ['30011','30012','30013','3212'].map(item_id=>({item_id,quantity:5}));
const state = {currentView:'tools',profile:{name:'test',tasks:[{type:'OperProgress',params:{plans}},
  {type:'DepotMaintain',params:{targets,count_dual_chips:true}}]}};
UI_OPTIONS = {by_client:{Official:{drops:[{value:'30011',label:'<chip>'}],
  operators:plans.map(p=>({name:p.name,role:'Caster'}))}}};
const TOOLS_STATE = {tab:6,operDone:true,operOwnList:[{name:'丙',own:true,elite:2}]};
let profileSession = {name:'test',tag:'etag',savedVersion:3}, profileEditVersion = 3;
let toolsIdentity='secret', ready=true;
function toolsReady(){return ready;}
function currentToolsScope(){return state.profile.name;}
const time = '2026-01-01T00:00:00.123456+00:00';
const data = {identity:'secret',inventory:{trusted:true,updated_at:time,
    items:{30011:0,30012:9,30013:6,3212:1,'path/file':33},unscanned_items:['30013']},
  operbox:{synced_at:time,own:[{id:'char_a',name:'<甲>',own:true,elite:2,level:90,free:'private'}],
    not_own:[{id:'char_b',name:'乙',own:false}]},
  progress:{'Caster:<甲>':{name:'<甲>',role:'Caster',result:'Success',skill_level:7,skill_mastery:[0,2,0],updated_at:time,
    actions:[{name:'<甲>',role:'Caster',result:'Success',result_detail:'AlreadySatisfied',skill_mastery:[0,2,0]}]}}};
const original=JSON.stringify([state,TOOLS_STATE,data]);
let html='', downloads=0, blob;
const document={querySelector(){return null},createElement(kind){assert.equal(kind,'a');return {click(){downloads++}}}};
URL.createObjectURL=b=>{blob=b;return 'blob:test'}; URL.revokeObjectURL=()=>{};
function setTimeout(fn){fn()}
function renderToolsView(){html=renderRecognitionReview(data)}
function click(reviewAction){return onRecognitionReviewClick({target:{closest:()=>({isConnected:true,dataset:{reviewAction}})}},data)}
function pick(text,size=100,name='test.json') {
  const input={dataset:{reviewFile:''},files:[{name,size,text}],isConnected:true,value:'private'};
  assert.equal(onRecognitionReviewChange({target:input},data),true);assert.equal(input.value,'');
}
const tick=()=>new Promise(resolve=>setImmediate(resolve));
renderToolsView();
'''


@unittest.skipUnless(shutil.which('node'), 'node is unavailable')
class RecognitionReviewTest(unittest.TestCase):
    def js(self, body):
        script = HARNESS + '(async()=>{\n' + body + '\n})().catch(e=>{console.error(e);process.exitCode=1});'
        run = subprocess.run(['node', '-'], input=script, encoding='utf-8', capture_output=True,
                             cwd=Path(__file__).resolve().parents[1], timeout=15)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_goals_and_evidence(self):
        self.js(r'''
        assert.match(html,/&lt;甲&gt;/); assert.doesNotMatch(html,/<甲>|<chip>|secret|private/);
        assert.match(html,/精英化：识别 2，已达到/);assert.match(html,/技能等级：回执 7，已达到/);
        assert.match(html,/技能 1 专精：未知，仍需复核/);assert.match(html,/技能 2 专精：回执 2，已达到/);
        assert.match(html,/乙[^\n]*未拥有/);assert.match(html,/丙[^\n]*归属未知/);
        assert.match(html,/库存 0，还缺 5/);assert.match(html,/库存 9，已达到/);
        assert.match(html,/30013 .*库存未知/);assert.match(html,/原库存 1，双芯片折算待核/);
        assert.equal(original,JSON.stringify([state,TOOLS_STATE,data]));
        data.operbox=null;data.progress['Caster:<甲>'].result='Failed';renderToolsView();
        assert.match(html,/干员未识别/);assert.doesNotMatch(html,/回执 7|识别 2/);
        data.progress['Caster:<甲>'].result='Success';data.progress['Caster:<甲>'].role='Medic';
        renderToolsView();assert.doesNotMatch(html,/回执 7/);
        ''')

    def test_training_starts_do_not_become_completed_after_unrelated_actions(self):
        self.js(r'''
        const row=data.progress['Caster:<甲>'];
        const base={name:row.name,role:row.role,result:'Success'};
        const actual=row.actions[0];
        const check=()=>{renderToolsView();assert.doesNotMatch(html,/技能 2 专精：[^；\n]*已达到/)};
        row.result_detail='PrerequisiteTraining';
        row.actions=[{...base,result_detail:row.result_detail,training_mastery:[0,1,0]}];
        check();assert.match(html,/已启动前置专精 1，仍需复核/);
        row.result_detail='Completed';
        row.actions.push({...base,result_detail:'Completed',training_mastery:[0,2,0]});
        check();assert.match(html,/已启动训练 2，仍需复核/);
        row.actions=[{...base,result_detail:'Completed',skill_mastery:[0,2,0]},
          {...base,result_detail:'AlreadySatisfied',elite:2},{...actual,role:'Warrior'}];
        row.result_detail='AlreadySatisfied';
        check();assert.match(html,/已启动训练 2，仍需复核/);
        row.actions=[];check();assert.match(html,/仅有历史汇总/);
        row.actions=[{...actual,result_detail:null}];check();
        row.actions.push(actual);renderToolsView();assert.match(html,/技能 2 专精：回执 2，已达到/);
        ''')

    def test_stock_review_uses_signed_off_raw_counts_and_material_caps(self):
        self.js(r'''
        targets.push({item_id:4001,quantity:5000000});
        data.inventory.items['4001']=4999999;
        data.chip_totals={'3212':{raw:1,current:7}};
        renderToolsView();assert.match(html,/目标 5000000 · 库存 4999999，还缺 1/);
        assert.match(html,/库存 7（原有 1 \+ 折算 6），已达到/);
        click('export');const snap=JSON.parse(await blob.text());
        assert.equal(snap.items.find(row=>row.id==='3212').count,1);
        assert.ok(!('chip_totals' in snap));
        for(const item of [{item_id:'4001',quantity:5000001},{item_id:'30011',quantity:1000000}]){
          assert.match(reviewStockTarget(item,false,new Map(),new Map()),/格式异常/);
        }
        for(const wrong of [null,{raw:2,current:8},{raw:1,current:0},{raw:1,current:1.2},{raw:1,current:true}]){
          data.chip_totals['3212']=wrong;renderToolsView();assert.match(html,/原库存 1，双芯片折算待核/);
        }
        data.chip_totals['3212']={raw:1,current:3};renderToolsView();
        assert.match(html,/原有 1 \+ 折算 2），还缺 2/);
        state.profile.tasks[1].params.count_dual_chips=false;renderToolsView();
        assert.match(html,/3212 .*库存 1，还缺 4/);assert.doesNotMatch(html,/折算/);
        state.profile.tasks[1].params.count_dual_chips=true;
        data.inventory.unscanned_items.push('3212');renderToolsView();assert.match(html,/3212 .*库存未知/);
        ''')

    def test_plan_matches_confirmed_form_only(self):
        self.js(r'''
        const roles = ['Caster','Warrior','Medic'];
        plans.splice(0,plans.length,...roles.map(role=>({name:'阿米娅',role,elite:2})));
        const catalog = UI_OPTIONS.by_client.Official.operators = roles.map((role,i)=>({
          name:'阿米娅',role,id:['char_002_amiya','char_1001_amiya2','char_1037_amiya3'][i]}));
        data.operbox.own = [1,0].map(i=>({id:catalog[i].id,name:'阿米娅',own:true,elite:2-i}));
        data.operbox.not_own = [];
        renderToolsView();
        assert.match(html,/术师[^\n]*已拥有\n精英化：识别 2，已达到/);
        assert.match(html,/近卫[^\n]*已拥有\n精英化：识别 1，仍需复核/);
        assert.match(html,/医疗[^\n]*归属未知\n精英化：未知/);
        click('export');assert.doesNotMatch(await blob.text(),/阿米娅|Caster|Warrior/);
        plans.length=1;
        delete plans[0].role;renderToolsView();assert.match(html,/同名干员，请指定职业/);
        plans[0].role='Caster';
        state.profile.adb={client_type:'YoStarEN'};renderToolsView();assert.match(html,/术师[^\n]*归属未知/);
        delete state.profile.adb;
        for(const extra of [{...catalog[0],role:'Medic'}, {...catalog[0],id:'char_other'}]){
          catalog.push(extra);renderToolsView();assert.match(html,/术师[^\n]*归属未知/);catalog.pop();
        }
        catalog.length=1;data.operbox.own.shift();
        data.operbox.own[0].name='其他';renderToolsView();assert.match(html,/术师[^\n]*归属未知/);
        data.operbox.own[0].name='阿米娅';data.operbox.own[0].id='char_other';
        renderToolsView();assert.match(html,/术师[^\n]*归属未知/);
        data.operbox.own=null;renderToolsView();assert.match(html,/术师[^\n]*未识别/);
        ''')

    def test_fail_closed(self):
        self.js(r'''
        for(const bad of [{trusted:false},{pending_batch:true},{uncertain_drops:true},{updated_at:'2026-01-01T10:00:00'},
            {unscanned_items:null},{unscanned_items:[1]},{items:{30011:false,30012:2147483648}}]){
          assert.equal(reviewInventory({...data.inventory,...bad}).items.size,0);
        }
        const box=structuredClone(data.operbox);box.not_own[0].id='char_a';
        assert.equal(reviewRoster(box).operators.size,0);
        box.not_own[0].id='char_b';box.not_own[0].name='<甲>';
        assert.equal(reviewRoster(box).names.get('<甲>'),null);
        for(const invalid of [null,{}, {...data,identity:'elsewhere'}])assert.doesNotMatch(renderRecognitionReview(invalid),/data-review-file/);
        for(const patch of [{pending:true},{conflict:true},{name:'other'},{savedVersion:0},{tag:null}]){
          const save=profileSession;profileSession={...save,...patch};renderToolsView();
          assert.doesNotMatch(html,/data-review-file/);profileSession=save;
        }
        renderToolsView();toolsIdentity='wrong';click('export');assert.equal(downloads,0);
        toolsIdentity='secret';ready=false;renderToolsView();assert.doesNotMatch(html,/data-review-file/);
        ''')

    def test_roundtrip_and_rejections(self):
        self.js(r'''
        assert.equal(click('export'),true);assert.equal(downloads,1);
        const text=await blob.text();assert.doesNotMatch(text,/甲|乙|secret|private|path|30013|2026|Caster|etag/);
        const f=JSON.parse(text);assert.equal(f.items.length,3);assert.equal(f.operators.length,2);
        assert.equal(reviewParse(text).items.get('30011'),0);
        for(const bad of [{identity:'x'},{format:'other'},{items:[],operators:[]},{items:[...f.items,...f.items]},
            {items:[{id:'1',count:-1}]},{items:[{id:'<img>',count:1}]},{operators:[...f.operators,...f.operators]},
            ...[{name:'free'},{id:'=formula'},{own:1},{elite:3},{own:false,level:2},{rarity:'5'}].map(p=>({operators:[{...f.operators[0],...p}]}))]){
          assert.throws(()=>reviewParse(JSON.stringify({...f,...bad})));
        }
        assert.throws(()=>reviewParse(text.replace('{','{"__proto__":{},')));
        assert.throws(()=>reviewParse(text.replace('"count":','"count":15,"co\\u0075nt":')));
        assert.throws(()=>reviewParse(text.replace('{','{"items":[], ')));
        f.items.find(i=>i.id==='30011').count=45;pick(async()=>JSON.stringify(f));await tick();
        assert.match(html,/45 → 0/);assert.match(html,/库存 0，还缺 5/);
        click('export');assert.equal(await blob.text(),text);assert.equal(original,JSON.stringify([state,TOOLS_STATE,data]));
        click('clear');assert.doesNotMatch(html,/data-review-diff/);
        let reads=0;
        for(const [size,name] of [[1048577,'ok.json'],[1,'no.txt']]){
          pick(()=>{reads++},size,name);await tick();assert.match(html,/读取失败/);
        }
        assert.equal(reads,0);pick(async()=>'{');await tick();assert.match(html,/读取失败/);
        ''')

    def test_copy_remaining_goals_by_task_without_changing_saved_plans(self):
        self.js(r'''
        const copied=[], status={};
        globalThis.copyTextToClipboard=async text=>{copied.push(JSON.parse(text));return true};
        const button={isConnected:true,dataset:{reviewAction:'remaining',reviewIndex:'0'},
          closest:()=>({querySelector:()=>status})};
        const copy=()=>onRecognitionReviewClick({target:{closest:()=>button}},data);
        assert.match(html,/剩余培养计划 · 3 \/ 3 行/);
        assert.ok(copy());await tick();
        const expected=[{name:'<甲>',role:'Caster',skill_mastery:[1,0,0]},
          {name:'乙',role:'Caster',elite:1},{name:'丙',role:'Caster',elite:1}];
        assert.deepEqual(copied[0],expected);
        assert.match(status.textContent,/已复制/);
        assert.equal(original,JSON.stringify([state,TOOLS_STATE,data]));
        plans[0].skill_mastery=[0,2,0];
        copy();await tick();assert.equal(copied.length,1);assert.match(status.textContent,/刷新/);
        renderToolsView();assert.match(html,/剩余培养计划 · 2 \/ 3 行/);
        copy();await tick();assert.deepEqual(copied[1],expected.slice(1));
        state.profile.tasks.push({type:'OperProgress',enabled:false,params:{plans:[{name:'丙',skill_level:6}]}});
        renderToolsView();button.dataset.reviewIndex='2';copy();await tick();
        assert.deepEqual(copied[2],[{name:'丙',role:'Caster',skill_level:6}]);
        assert.equal(state.profile.tasks[2].enabled,false);
        button.dataset.reviewIndex='0';plans.length=1;renderToolsView();
        assert.match(html,/所有培养目标均已达到/);copy();await tick();assert.equal(copied.length,3);
        ''')

    def test_copy_retains_training_and_refuses_invalid_scope_or_rows(self):
        self.js(r'''
        const row=data.progress['Caster:<甲>'];
        row.actions[0].result_detail='Completed';
        renderToolsView();
        assert.deepEqual(JSON.parse(recognitionReview.copies.get(0))[0].skill_mastery,[1,2,0]);
        const status={};let called=0;
        globalThis.copyTextToClipboard=async()=>{called++;return false};
        const button={isConnected:true,dataset:{reviewAction:'remaining',reviewIndex:'0'},
          closest:()=>({querySelector:()=>status})};
        const copy=()=>onRecognitionReviewClick({target:{closest:()=>button}},data);
        copy();await tick();assert.match(status.textContent,/复制失败/);assert.equal(button.disabled,false);
        profileSession.pending=true;copy();profileSession.pending=false;
        data.ledger_available=false;renderToolsView();copy();
        assert.doesNotMatch(html,/复制剩余计划/);delete data.ledger_available;
        state.profile.adb={client_type:'YoStarEN'};renderToolsView();copy();
        assert.doesNotMatch(html,/复制剩余计划/);delete state.profile.adb;
        plans.push({name:'丙',private:'raw',elite:1});renderToolsView();copy();
        assert.doesNotMatch(html,/复制剩余计划|private/);plans.pop();
        UI_OPTIONS.by_client.Official.operators[1].names={en:'丙'};
        renderToolsView();copy();assert.doesNotMatch(html,/复制剩余计划/);
        assert.equal(called,1);
        ''')

    def test_stale_and_clear(self):
        self.js(r'''
        click('export');const text=await blob.text();let resolve;
        const start=()=>pick(()=>new Promise(done=>{resolve=done}));
        start();click('clear');resolve(text);await tick();assert.doesNotMatch(html,/data-review-diff/);
        start();pick(async()=>'bad');await tick();resolve(text);await tick();assert.match(html,/读取失败/);
        start();toolsIdentity='new';resolve(text);await tick();assert.doesNotMatch(html,/data-review-diff/);
        toolsIdentity='secret';renderToolsView();start();resetRecognitionReview();renderToolsView();
        resolve(text);await tick();assert.doesNotMatch(html,/data-review-diff/);
        start();renderRecognitionReview({...data});resolve(text);await tick();assert.doesNotMatch(html,/data-review-diff/);
        renderToolsView();start();profileEditVersion++;resolve(text);await tick();assert.doesNotMatch(html,/data-review-diff/);
        ''')
