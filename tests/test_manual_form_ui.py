"""Exercise the manual-only form in a Node VM, with no browser or server."""

import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
HARNESS = r"""
const fs = require('node:fs'), vm = require('node:vm');
const context = vm.createContext({
  assert: require('node:assert/strict'), window: {}, MaaStorage: {get: () => null}, AbortController,
});
for (const file of ['web/core/state.js', 'web/views/basement/manualForm.js', ...process.argv.slice(1)])
  vm.runInContext(fs.readFileSync(file, 'utf8'), context, {filename: file});
let done = false;
process.on('beforeExit', () => context.assert.ok(done, 'unresolved UI operation'));
Promise.resolve(vm.runInContext(fs.readFileSync(0, 'utf8'), context, {filename: 'check.js'}))
  .then(() => done = true, error => { done = true; console.error(error); process.exitCode = 1; });
"""

FORM = r"""
const profile = {tasks: [
  {id:'start', name:'开始唤醒', type:'StartUp', enabled:true},
  {id:'fight', name:'理智作战', type:'Fight', enabled:true},
  {id:'remaining-sanity', name:'剩余理智', type:'Fight', enabled:false},
  {id:'depot', type:'DepotMaintain', enabled:false},
  {id:'recruit', type:'Recruit', enabled:true}
]};
const original = JSON.stringify(profile);
const initial = {scope:'all', anchor:null, post_action:null, overrides:[]};

// Materialize only the controls used by the form, from its actual markup.
function attr(source, key) {
  return source.match(new RegExp(`\\b${key}="([^"]*)"`))?.[1]
    ?.replaceAll('&quot;', '"').replaceAll('&lt;', '<').replaceAll('&gt;', '>').replaceAll('&amp;', '&');
}
function controls(source) {
  const nodes = new Map();
  for (const [,select,options,input] of source.matchAll(/<select\b([^>]*)>([\s\S]*?)<\/select>|<input\b([^>]*)>/g)) {
    const attrs = select ?? input, id = attr(attrs, 'id');
    const choices = Array.from((options || '').matchAll(/<option\b([^>]*)>/g), m => m[1]);
    const option = choices.find(item => /\sselected\b/.test(item)) ?? choices[0];
    const selector = id ? '#' + id : `[data-manual-field="${attr(attrs,'data-manual-field')}"]`;
    nodes.set(selector, {value:attr(option ?? attrs,'value') ?? '', checked:/\schecked\b/.test(attrs),
                        disabled:/\sdisabled\b/.test(attrs)});
  }
  return nodes;
}
function build(draft=initial, source=profile) {
  const markup = manualFormMarkup(source,draft);
  const globals = controls(markup.split('<section')[0]);
  for (const id of ['manualCount','manualScopeHint']) {
    assert.ok(markup.includes(`id="${id}"`)); globals.set('#'+id,{});
  }
  const rows = Array.from(markup.matchAll(/<section\b([^>]*)>([\s\S]*?)<\/section>/g), ([,attrs,text], index) => {
    assert.equal(attr(attrs,'data-manual-row'),String(index));
    const fields = controls(text);
    for (const key of ['data-manual-status','data-manual-summary','data-manual-series-advice','data-budget-apply','data-budget-hint'])
      if (text.includes(key)) fields.set(`[${key}]`,{});
    return { dataset:{manualRow:String(index),manualId:attr(attrs,'data-manual-id'),manualType:attr(attrs,'data-manual-type'),
                       manualSaved:attr(attrs,'data-manual-saved')},
             querySelector:selector=>fields.get(selector) ?? null };
  });
  const root = {markup,rows,querySelector:selector=>globals.get(selector),
    querySelectorAll:selector=>{assert.equal(selector,'[data-manual-row]'); return rows;},
    field:(n,key)=>rows[n].querySelector(`[data-manual-field="${key}"]`),
    count:()=>globals.get('#manualCount').textContent};
  syncManualForm(root,source);
  return root;
}
"""


@unittest.skipUnless(shutil.which("node"), "Node is required for the isolated form tests")
class ManualFormUiTest(unittest.TestCase):
    def check_js(self, source, *scripts):
        result = subprocess.run(["node", "-e", HARNESS, *scripts], cwd=ROOT, input=FORM + source,
                                encoding="utf-8", capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_duration_is_consumed_independently_and_cannot_restore_suppressed_actions(self):
        self.check_js(r"""
            const root=build(), field=id=>root.querySelector('#manual'+id);
            assert.ok(!field('Timed').checked && field('Minutes').disabled && field('TimedPost').disabled);
            field('Timed').checked=true;syncManualForm(root, profile);
            assert.deepEqual(readManualForm(root).duration_limit,{minutes:240,execute_post_actions:false});
            for (const v of ['','0','1e2','001','1.2','11452']) {
              field('Minutes').value=v;assert.throws(()=>readManualForm(root),/11451/);
            }
            field('Minutes').value='11451';field('TimedPost').checked=true;
            const draft=readManualForm(root);
            assert.deepEqual(draft.duration_limit,{minutes:11451,execute_post_actions:true});
            assert.deepEqual(readManualForm(build(draft)),draft);
            assert.deepEqual(remainingManualDraft(profile,draft),initial);
            field('PostAction').value='none';syncManualForm(root,profile);
            assert.ok(field('TimedPost').disabled && !field('TimedPost').checked);
            field('TimedPost').checked=true;
            assert.equal(readManualForm(root).duration_limit.execute_post_actions,false);
            field('Timed').checked=false;field('PostAction').value='follow';
            assert.deepEqual(readManualForm(root),initial);
            assert.equal(JSON.stringify(profile),original);
        """, "web/views/basement/manualQueue.js")

    def test_profile_duration_is_visible_but_override_never_copies_post_permission(self):
        self.check_js(r"""
            profile.duration_limit={minutes:92,execute_post_actions:true};
            const markup=manualFormMarkup(profile);
            assert.match(markup,/未覆盖时沿用配置的 92 分钟/);
            const root=build(), field=id=>root.querySelector('#manual'+id);
            assert.equal(field('Minutes').value,'92');
            assert.deepEqual(readManualForm(root),initial);
            field('Timed').checked=true;syncManualForm(root,profile);
            assert.deepEqual(readManualForm(root).duration_limit,{minutes:92,execute_post_actions:false});
            assert.equal(profile.duration_limit.execute_post_actions,true);
        """)

    def test_manual_budget_is_local_explicit_and_never_increases_an_existing_cap(self):
        self.check_js(r"""
            const source = {tasks:[{id:'a',type:'Fight',params:{stage:'1-7',series:0,medicine:4}}]};
            const originalSource = JSON.stringify(source), form = build(initial, source);
            const row = manualSelection(form).rows[0];
            const field = row.field, button = row.row.querySelector('[data-budget-apply]');
            field('available').value='15'; field('cost').value='6';
            syncManualForm(form,source);
            assert.match(button.textContent,/仅用自然理智，设为 2 次/);
            assert.deepEqual(readManualForm(form),initial);
            field('stone').value='2';
            assert.ok(applyManualBudget(row,source));
            assert.equal(JSON.stringify(source),originalSource);
            assert.deepEqual(readManualForm(form).overrides,[{id:'a',natural:true,times:2}]);
            field('available').value='90';
            assert.equal(manualBudget(row,source).count,2);
            field('times').value=''; Object.assign(source.tasks[0].params,{times:7,series:3});
            assert.equal(manualBudget(row,source).count,6);
            field('available').value='15'; assert.match(manualBudget(row,source).hint,/AUTO/);
            assert.ok(!applyManualBudget(row,source));
            field('available').value='3'; assert.match(manualBudget(row,source).hint,/跳过/);
            assert.equal(field('times').value,'');
        """)

    def test_manual_budget_rejects_uncertain_stages_bad_numbers_and_unselected_tasks(self):
        self.check_js(r"""
            const params={stage:'1-7'}, source={tasks:[{id:'a',type:'Fight',params}]};
            const form=build(initial,source), row=manualSelection(form).rows[0];
            row.field('available').value='60'; row.field('cost').value='6';
            for(const change of [{weekly_schedule:true},{stage:''},{stage:'SSReopen-XX'},{series:-1},
              {stage_plan:['1-7','2-1']},{custom_annihilation:true},{times:0},{times:true}]) {
              source.tasks[0].params={...params,...change}; assert.ok(!applyManualBudget(row,source));
            }
            source.tasks[0].params=params;
            for(const bad of ['-1','1e3','4.3','0',' 1','10000']) {
              row.field('cost').value=bad; assert.ok(!applyManualBudget(row,source));
            }
            row.field('cost').value='6'; row.field('enabled').value='skip'; syncManualForm(form,source);
            assert.ok(!applyManualBudget(manualSelection(form).rows[0],source));
            assert.deepEqual(readManualForm(form).overrides,[{id:'a',enabled:false}]);
        """)

    def test_default_form_in_profile_order_and_independent_roots(self):
        self.check_js(r"""
            const form = build(), second = build();
            assert.deepEqual(readManualForm(form),initial);
            assert.equal(form.count(),'已选 3 / 5 项');
            assert.ok(form.querySelector('#manualAnchor').disabled);
            assert.deepEqual(form.rows.map(row=>row.dataset.manualId),profile.tasks.map(task=>task.id));
            assert.equal(form.field(0,'times'),null);
            assert.equal(form.field(3,'medicine'),null);
            assert.equal(form.field(4,'natural'),null);
            assert.ok(form.field(2,'times').disabled);
            assert.match(form.markup,/核心不限制加急许可用量/);
            assert.match(form.markup,/<select data-manual-field="expedite_times">/);
            const old=build({...initial,overrides:[{id:'recruit',expedite_times:'0'}]});
            assert.match(old.markup, /value="0" selected>仅本次关闭<\/option><option value="1">仅本次开启/);
            for (const value of [0,1,42]) {
              const draft={...initial,overrides:[{id:'recruit',expedite_times:value}]};
              const restored=build(draft);
              assert.deepEqual(readManualForm(restored),draft);
              assert.equal(restored.rows[4].querySelector('[data-manual-summary]').textContent,
                           value ? '自动加急 开启':'自动加急 关闭');
            }
            assert.match(form.markup,/源石会消耗付费资源/);
            assert.equal((form.markup.match(/<details>/g)||[]).length,4);
            form.field(2,'enabled').value = 'run';
            syncManualForm(form);
            assert.equal(form.count(),'已选 4 / 5 项');
            assert.ok(!form.field(2,'times').disabled);
            assert.equal(second.count(),'已选 3 / 5 项');
            assert.deepEqual(readManualForm(second),initial);
            assert.equal(JSON.stringify(profile),original);
            assert.deepEqual(readManualForm(build(initial,{tasks:[]})),initial);
        """)

    def test_round_trip_all_controls_zeroes_and_only_natural_depot(self):
        self.check_js(r"""
            const draft = {scope:'from',anchor:'fight',post_action:'none',overrides:[
              {id:'start',enabled:false}, {id:'fight',times:9999,series:10,medicine:0,expire_days:999,stone:0},
              {id:'remaining-sanity',enabled:true,times:1,series:1,natural:true},
              {id:'depot',enabled:true,natural:true}, {id:'recruit',expedite_times:0}
            ]};
            const before = JSON.stringify(draft), form = build(draft);
            assert.deepEqual(readManualForm(form),draft);
            assert.equal(form.count(),'已选 4 / 5 项');
            assert.equal((form.markup.match(/<details open>/g)||[]).length,4);
            assert.equal(form.field(0,'enabled').value,'skip');
            assert.equal(form.field(1,'enabled').value,'follow');
            assert.equal(form.field(2,'enabled').value,'run');
            assert.ok(form.field(2,'medicine').disabled);
            assert.ok(!form.field(2,'series').disabled);
            assert.equal(JSON.stringify(draft),before);
            assert.equal(JSON.stringify(profile),original);
        """)

    def test_switching_scope_keeps_skip_and_does_not_promote_from_anchor(self):
        self.check_js(r"""
            const draft = {scope:'single',anchor:'remaining-sanity',post_action:null,overrides:[
              {id:'remaining-sanity',enabled:false,times:7}
            ]};
            const form = build(draft), select = form.querySelector('#manualScope');
            assert.deepEqual(readManualForm(form),draft);
            assert.equal(form.count(),'已选 1 / 5 项');
            assert.ok(form.field(2,'enabled').disabled);
            assert.ok(!form.field(2,'times').disabled);
            assert.match(form.rows[2].querySelector('[data-manual-status]').textContent,/必选/);
            select.value = 'from'; syncManualForm(form);
            assert.ok(form.field(1,'enabled').disabled);
            assert.ok(!form.field(2,'enabled').disabled);
            assert.ok(form.field(2,'times').disabled);
            assert.equal(form.count(),'已选 1 / 5 项');
            assert.match(form.querySelector('#manualScopeHint').textContent,/起点/);
            select.value = 'all'; syncManualForm(form);
            assert.equal(form.count(),'已选 3 / 5 项');
            assert.deepEqual(readManualForm(form),{...initial,overrides:draft.overrides});
            assert.equal(form.field(2,'enabled').value,'skip');
        """)

    def test_natural_excludes_all_resource_fields_without_erasing_text(self):
        self.check_js(r"""
            const form = build();
            const values = {times:20,series:5,medicine:999,expire_days:0,stone:999};
            for(const [key, val] of Object.entries(values)) form.field(1,key).value=String(val);
            const stone = form.field(1,'stone');
            form.field(1,'natural').checked=true; syncManualForm(form);
            for(const key of ['medicine','expire_days','stone']) assert.ok(form.field(1,key).disabled);
            assert.equal(stone,form.field(1,'stone'));
            assert.deepEqual(readManualForm(form).overrides,[{id:'fight',times:20,series:5,natural:true}]);
            assert.match(form.rows[1].querySelector('[data-manual-summary]').textContent,/仅用自然理智/);
            stone.value = '1e2';
            assert.ok(!('stone' in readManualForm(form).overrides[0]));
            form.field(1,'natural').checked=false; syncManualForm(form);
            assert.throws(()=>readManualForm(form),/第 2 项的源石/);
            assert.equal(stone.value,'1e2');
            stone.value='999';
            assert.deepEqual(readManualForm(form).overrides,[{id:'fight',...values}]);
        """)

    def test_numeric_boundaries_and_invalid_text_are_not_coerced(self):
        self.check_js(r"""
            const form=build();
            for(const [key,min,max] of [['times',1,9999],['series',0,10],['medicine',0,999],['expire_days',0,999],
                                       ['stone',0,999],['expedite_times',0,999]]) {
              const input=form.field(key==='expedite_times'?4:1,key);
              for(const value of [min,max]) {
                input.value=String(value);
                assert.equal(readManualForm(form).overrides[0][key],value);
              }
              for(const text of [String(min-1),String(max+1),' ','01',' 1','1 ','-0','+1','0x7','1e2','1.0','８','NaN','9'.repeat(500)]) {
                input.value=text; syncManualForm(form);
                assert.throws(()=>readManualForm(form),/须为 .* 的整数/);
                assert.equal(input.value,text);
              }
              input.value='';
              assert.deepEqual(readManualForm(form),initial);
            }
        """)

    def test_series_inherits_only_effective_limits_and_never_prefills_overrides(self):
        self.check_js(r"""
            const source={tasks:[
              {id:'a',type:'Fight',params:{has_times_limited:false,times:11,series:4}},
              {id:'b',type:'Fight',params:{times:13,series:-1},enabled:false},
              {id:'c',type:'Fight',params:{times:11,series:4,stage:'SSReopen-IC'}},
              {id:'d',type:'Fight',params:{times:99999,series:4}},
              {id:'e',type:'Fight',params:{times:12001,series:10}}
            ]};
            const before=JSON.stringify(source), form=build(initial,source);
            const tip=i=>form.rows[i].querySelector('[data-manual-series-advice]').innerHTML;
            const set=(i,key,value)=>{ form.field(i,key).value=value; syncManualForm(form,source); };
            assert.match(form.markup,/0 为 AUTO/);
            for(const i of [0,1,2,3]) assert.equal(tip(i),'');
            assert.doesNotMatch(tip(4),/data-manual-series="down"/); // outside the override range
            set(0,'series','5'); assert.equal(tip(0),'');
            set(0,'times','11'); assert.match(tip(0),/2 整轮，余 1 次/);
            set(0,'series',''); assert.match(tip(0),/2 整轮，余 3 次/);
            set(0,'times','1e2'); assert.equal(tip(0),'');
            set(0,'times',''); assert.equal(tip(0),'');
            set(1,'enabled','run'); assert.equal(tip(1),'');
            set(1,'series','10'); assert.match(tip(1),/1 整轮，余 3 次/);
            set(1,'series','01'); assert.equal(tip(1),'');
            set(1,'series','0'); assert.equal(tip(1),'');
            assert.match(form.rows[1].querySelector('[data-manual-summary]').textContent,/AUTO/);
            assert.deepEqual(readManualForm(form).overrides,[{id:'b',enabled:true,series:0}]);
            assert.deepEqual(readManualForm(build(readManualForm(form),source)),readManualForm(form));
            set(1,'series',''); set(1,'enabled','follow');
            assert.deepEqual(readManualForm(form),initial);
            assert.equal(JSON.stringify(source),before);
        """, "web/tasks/fightSeries.js")

    def test_error_stays_on_current_manual_row_and_keeps_overrides_without_authorizing(self):
        self.check_js(r"""
          (async()=>{
            const form=build({...initial,overrides:[{id:'remaining-sanity',enabled:true,times:3}]}),
              elements={manualForm:form}, pending=[];
            let marked=false,focused=false;
            const row=form.rows[2], query=form.querySelector;
            form.querySelector=s=>s==='[data-manual-row="2"]'?row:query(s);
            row.classList={add:()=>{marked=true;},remove:()=>{marked=false;}};
            row.scrollIntoView=()=>{};
            form.field(2,'enabled').focus=()=>{focused=true;};
            globalThis.document={getElementById:id=>elements[id]??={open:true,
              classList:{toggle(){}},replaceChildren(){this.innerHTML=''}}};
            Object.assign(globalThis,{profileSession:{name:'test',tag:'old'},profileEditVersion:1,
              runnerStartGeneration:0,runRequestPending:false,isRunnerBusy:()=>false,runnerStartBlocked:()=>false,
              profileRequest:()=>new Promise((resolve,reject)=>pending.push(reject))});
            manualPanel={session:profileSession,profile,fixed:profile,version:1,saving:false};
            const failure={status:400,message:JSON.stringify({task_position:3,detail:'检查参数'})};
            const stale=previewManual(); profileSession.tag='new'; pending.shift()(failure); await stale;
            assert.match($('manualStatus').textContent,/重新校验/);
            assert.ok(!marked && !focused);
            const fresh=previewManual(); pending.shift()(failure); await fresh;
            assert.equal($('manualStatus').textContent,'第 3 项「剩余理智」：检查参数');
            assert.ok(marked && focused && $('manualStart').disabled);
            assert.equal(manualPanel.review,null);
            invalidateManual(manualPanel);
            assert.ok(!marked);
            assert.equal(form.field(2,'times').value,'3');
            assert.equal(JSON.stringify(profile),original);
          })()
        """, "web/views/basement/queuePreview.js", "web/views/basement/manualQueue.js")

    def test_pinned_series_buttons_preserve_resources_and_invalidate_inflight_preview(self):
        self.check_js(r"""
          (async()=>{
            const fixed={tasks:[{id:'fight',type:'Fight',params:{times:11,series:4,medicine:3,stone:2}}]};
            state.profile={tasks:[{id:'fight',type:'Fight',params:{times:21,series:10}}]};
            const before=JSON.stringify([fixed,state.profile]);
            const form=build(initial,fixed), elements={manualForm:form};
            function listen(type,fn){this[type]=fn;}
            form.addEventListener=listen;
            globalThis.document={getElementById:id=>elements[id]??={addEventListener:listen,showModal(){},open:true,
              classList:{toggle(){}},replaceChildren(){this.innerHTML=''},focus(){},scrollIntoView(){}}};
            const pending=[];
            Object.assign(globalThis, {profileSession:{name:'test'},profileEditVersion:1,runnerStartGeneration:0,
              runRequestPending:false,isRunnerBusy:()=>false,runnerStartBlocked:()=>false,
              profileRequest:(session,path,opts)=>new Promise(resolve=>pending.push({resolve,...opts})),
              queuePreviewMarkup:()=>'<p>ready</p>'});
            state.runnerStartToken='token';
            manualPanel={session:profileSession,profile:fixed,fixed,version:1,saving:false};
            wireManualQueue();
            const advice=()=>form.rows[0].querySelector('[data-manual-series-advice]').innerHTML;
            const set=(key,text)=>{form.field(0,key).value=text;form.input();};
            const click=manualSeries=>form.click({target:{closest:()=>({dataset:{manualSeries},closest:()=>form.rows[0]})}});
            const plan={plan_id:'a'.repeat(64),can_run:true,changes:[],preview:{rows:[{status:'ready'}]}};
            assert.match(advice(),/2 整轮，余 3 次/);
            assert.match(advice(),/data-manual-series="down"/);
            assert.doesNotMatch(advice(),/data-fight-series=/);
            set('medicine','2'); set('expire_days','0'); set('stone','1');
            const stale=previewManual();
            click('down');
            assert.ok(pending[0].signal.aborted);
            assert.deepEqual(readManualForm(form).overrides,[{id:'fight',times:8,medicine:2,expire_days:0,stone:1}]);
            assert.match(advice(),/2 整轮/); assert.doesNotMatch(advice(),/<button/);
            const fresh=previewManual(); pending[1].resolve(plan); await fresh;
            assert.ok(!$('manualStart').disabled);
            pending[0].resolve({...plan,can_run:false}); await stale;
            assert.ok(!$('manualStart').disabled && manualPanel.review.ready);
            assert.match(manualPanel.review.body,/"times":8/);
            set('times',''); form.field(0,'natural').checked=true;form.change();
            const review=previewManual();pending[2].resolve(plan);await review;
            manualPanel.saving=true;click('auto');assert.ok(manualPanel.review.ready);manualPanel.saving=false;
            click('auto');
            assert.equal(manualPanel.review,null); assert.ok($('manualStart').disabled);
            assert.equal($('manualResult').innerHTML,'');
            assert.deepEqual(readManualForm(form).overrides,[{id:'fight',series:0,natural:true}]);
            assert.equal(form.field(0,'stone').value,'1'); assert.equal(form.field(0,'times').value,'');
            set('series','');set('times','2');click('down');assert.equal(form.field(0,'times').value,'2');
            set('enabled','skip');click('auto');assert.equal(form.field(0,'series').value,'');
            assert.equal(advice(),''); assert.equal(JSON.stringify([fixed,state.profile]),before);
          })()
        """, "web/tasks/fightSeries.js", "web/views/basement/manualQueue.js")

    def test_refuses_ambiguous_ids_and_invalid_enums_and_escapes_html(self):
        self.check_js(r"""
            const evil='\"><img src=x onerror=bad()>&\'';
            const source={tasks:[{id:evil,type:evil,name:evil}]};
            const draft={...initial,scope:'single',anchor:evil,overrides:[{id:evil,enabled:false}]};
            const form=build(draft,source);
            assert.ok(!form.markup.includes('<img'));
            assert.deepEqual(readManualForm(form),draft);
            for(const id of ['__proto__','prototype','constructor','toString',' ',null])
              assert.throws(()=>manualFormMarkup({tasks:[{id}]}),/任务 ID/);
            assert.throws(()=>manualFormMarkup({tasks:[...profile.tasks,profile.tasks[1]]}),/重复/);
            assert.throws(()=>manualFormMarkup(profile,{overrides:[{id:'fight'},{id:'fight'}]}),/重复/);
            assert.throws(()=>manualFormMarkup(profile,{overrides:[{id:'ghost'}]}),/不存在/);
            assert.throws(()=>manualFormMarkup(profile,{overrides:[{id:'recruit',stone:1}]}),/不支持/);
            const unsafe=JSON.parse('{"id":"fight","__proto__":{"polluted":true}}');
            assert.throws(()=>manualFormMarkup(profile,{overrides:[unsafe]}),/不支持/);
            assert.equal({}.polluted,undefined);
            const changed=build();
            changed.rows[1].dataset.manualId='start';
            assert.throws(()=>readManualForm(changed),/重复/);
            for(const [key,val] of [['manualScope','bad'],['manualPostAction','shutdown'],['manualAnchor','not-found']]) {
              const invalid=build(); invalid.querySelector('#manualScope').value='single';
              invalid.querySelector('#'+key).value=val;
              assert.throws(()=>readManualForm(invalid),/无效|有效/);
            }
            const invalid=build(); invalid.field(1,'enabled').value='true';
            assert.throws(()=>readManualForm(invalid),/无效/);
        """)
