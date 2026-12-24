"""One-shot controls and delayed reads against the actual UI scripts in a Node VM."""
import shutil
import unittest

import tests.test_manual_form_ui as manual


STOCK = r"""
const task={id:'fight',type:'Fight',params:{drop:'30011',drop_count:7,use_drops:false,stone:2,other:'keep'}};
state.profile={tasks:[task]}; state.currentView='basement';
let profileSession={savedVersion:4,name:'draft',tag:'etag'},profileEditVersion=4;
let saves=0, locked=false, calls=[], lastTaskForm='old', selected=task;
const selectedTask=()=>selected, isProfileEditingLocked=()=>locked, taskFormValues=()=>'new';
const scheduleSave=()=>saves++, renderTasks=()=>{}, profileUrl=name=>'/profiles/'+name;
const checkProfileSession=s=>assert.equal(s,profileSession);
const profileRequest=(session,url,options)=>new Promise(resolve=>{
  assert.equal(url,'/profiles/draft/fight-stock/30011');
  assert.deepEqual(options,{method:'GET',redirect:'error',cache:'no-store'});
  calls.push(resolve);
});
const item={value:'30011'}, amount={value:'7'}, total={value:'50'}, status={}, button=()=>({closest:()=>row});
const apply=button(), read=button(), row={isConnected:true,querySelector:key=>({
  '[data-drop-id]':item, '[data-drop-count]':amount,'[data-stock-total]':total,
  '[data-stock-result]':status,'[data-fight-stock="apply"]':apply
})[key]};
const other={querySelector:key=>({value:key==='[data-drop-id]'?'30012':'5'})};
const document={getElementById:id=>({fightDrops:{querySelectorAll:()=>[row,other]},paramUseDrops:{checked:false}})[id]};
const initialTask=JSON.stringify(task);
function reading(count=31) {return {count,item_id:'30011',scanned:'2026-01-02T00:00:00+00:00'};}
async function click(btn,data=reading()) {
  const waiting=editFightStock(btn);
  assert.equal(calls.length,1);
  calls.shift()(data); await waiting;
}
"""


@unittest.skipUnless(shutil.which('node'), 'Node required for the stock form')
class FightTargetsUITest(unittest.TestCase):
    check_js = manual.ManualFormUiTest.check_js

    def stock(self, test):
        self.check_js(STOCK + '(async()=>{' + test + '})()',
                      'web/tasks/index.js', 'web/tasks/fight.js', 'web/tasks/fightStock.js')

    def test_only_explicit_modes_round_trip_and_do_not_leak_to_other_tasks(self):
        self.check_js(r"""
          const form=build(),mode=form.field(1,'dropMode');
          assert.deepEqual(readManualForm(form),initial);
          assert.equal(mode.value,'follow'); assert.ok(form.field(1,'dropText').disabled && form.field(1,'stockText').disabled);
          assert.ok(!form.field(0,'dropMode') && !form.field(3,'dropMode') && form.field(2,'dropMode').disabled);
          for (const [value,text,edit] of [['stock','30011：50',{target_stock:{30011:50}}],
              ['fixed','30011:12； 30012： 1',{drop_targets:{30011:12,30012:1}}],
              ['clear','bad input',{drop_targets:{}}]]) {
            const input=form.field(1,value==='stock'?'stockText':'dropText');
            mode.value=value; input.value=text; syncManualForm(form);
            assert.equal(input.disabled,value==='clear');
            const request=readManualForm(form);
            assert.deepEqual(request.overrides,[{id:'fight',...edit}]);
            assert.deepEqual(readManualForm(build(request)),request);
            form.field(1,'enabled').value='skip'; syncManualForm(form);
            assert.ok(mode.disabled && input.disabled);
            assert.deepEqual(readManualForm(form).overrides,[{id:'fight',enabled:false,...edit}]);
            form.field(1,'enabled').value='follow';
          }
          mode.value='follow'; syncManualForm(form);
          assert.deepEqual(readManualForm(form),initial);
          assert.equal(original,JSON.stringify(profile));
        """)

    def test_material_input_invalid_never_implies_clearing(self):
        self.check_js(r"""
          const form=build(), mode=form.field(1,'dropMode');
          for (const kind of ['stock','fixed']) {
            const input=form.field(1,kind==='stock'?'stockText':'dropText');
            mode.value=kind; syncManualForm(form);
            for (const text of ['', ';', '   ', '1:0', '00:1', '1:01', '30011:1;', '30011:1;30011:2',
              '30011:1.1', '30011:-1', '30011:1e2', '30011:1000000', '30011', '__proto__:1',
              '30011:1,30012:2', '3'.repeat(17)+':1', Array.from({length:101},(_,i)=>`${i+1}:1`).join(';')]) {
              input.value=text; assert.throws(()=>readManualForm(form),/第 2 项/);
              assert.equal(input.value,text);
            }
          }
          mode.value='stock'; form.field(1,'stockText').value='30011:1;30012:1'; assert.throws(()=>readManualForm(form),/限 1 种/);
        """)

    def test_legacy_targets_and_dynamic_material_names_are_escaped_and_selectable(self):
        self.check_js(r"""
          const legacy={tasks:[{id:'f',type:'Fight',params:{use_drops:true,drop:[{item_id:'30011',quantity:3}]}}]};
          setTaskFormOptions({drops:[{label:'<img src="bad">',value:'30012'}]});
          const form=build(initial,legacy);
          assert.doesNotMatch(form.markup,/<img/);
          const picker=form.field(0,'pickDrop'), text=form.field(0,'dropText');
          assert.equal(text.value,'30011:3');
          assert.deepEqual(readManualForm(form),initial);
          picker.closest=()=>form.rows[0]; text.focus=()=>{}; text.setSelectionRange=()=>{};
          form.field(0,'dropMode').value='fixed'; syncManualForm(form);
          picker.value='30012'; pickManualDrop(picker);
          const stock=form.field(0,'stockText'); stock.focus=text.focus; stock.setSelectionRange=text.setSelectionRange;
          assert.equal(stock.value,''); assert.ok(stock.disabled);
          form.field(0,'dropMode').value='stock'; syncManualForm(form);
          picker.value='30012'; pickManualDrop(picker);
          assert.equal(stock.value,'30012:1'); assert.ok(text.disabled);
          assert.equal(text.value,'30011:3;30012:1');
        """, 'web/tasks/index.js', 'web/tasks/fight.js')

    def test_non_mutating_gap_preview_known_zero_stale_quantity_and_explicit_save(self):
        self.stock(r"""
          for (const data of [null,reading(null),reading(-1),reading(true),reading('31'),
              {...reading(),item_id:'30012'},{...reading(),scanned:'invalid'},reading(50),reading(55)]) {
            await click(read,data); assert.ok(apply.hidden);
          }
          await click(read,reading(0)); assert.match(apply.textContent,/50/);
          await click(read); assert.match(apply.textContent,/19/);
          await click(apply,reading(32)); assert.match(apply.textContent,/18/);
          assert.match(status.textContent,/变化/);
          const refresh={...reading(32),scanned:'2026-01-03T00:00:00+00:00'};
          await click(apply,refresh); assert.equal(saves,0);
          assert.equal(JSON.stringify(task),initialTask); assert.equal(amount.value,'7');
          await click(apply,refresh);
          assert.deepEqual(task.params,{use_drops:false,stone:2,other:'keep',drops:{30011:18,30012:5}});
          assert.equal(amount.value,'18'); assert.equal(lastTaskForm,'new'); assert.equal(saves,1);
          assert.ok(apply.hidden); assert.match(status.textContent,/未启用/);
        """)

    def test_pending_selection_edits_and_conflicts_discard_late_reads(self):
        self.stock(r"""
          for (const invalid of ['','1e2','1000000','0']) {total.value=invalid;await editFightStock(read);}
          total.value='50'; profileSession.pending=true; await editFightStock(read);
          profileSession.pending=false; assert.equal(calls.length,0);
          for (const edit of [()=>locked=true,()=>profileEditVersion++,()=>profileSession.conflict=true,
             ()=>profileSession={...profileSession},()=>selected={...task},()=>row.isConnected=false,
             ()=>item.value='30012',()=>amount.value='9',()=>total.value='51',()=>state.currentView='tools']) {
            await click(read); const waiting=editFightStock(apply); await editFightStock(apply);
            assert.equal(calls.length,1); edit(); calls.shift()(reading()); await waiting;
            assert.ok(apply.hidden); assert.equal(saves,0);
            locked=false;profileEditVersion=4;profileSession.conflict=false;selected=task;row.isConnected=true;
            item.value='30011';amount.value='7';total.value='50';state.currentView='basement';
          }
          assert.equal(JSON.stringify(task),initialTask);
        """)
