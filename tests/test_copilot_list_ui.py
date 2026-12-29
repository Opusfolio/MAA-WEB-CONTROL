"""Offline checks for the native multi-job editor, without a browser or backend."""
import shutil
import subprocess
import unittest
from pathlib import Path


HARNESS = r"""
const fs = require('node:fs'), vm = require('node:vm');
const context = vm.createContext({window:{}, document:{}, assert:require('node:assert/strict'), MaaStorage:{get:()=>null}});
for (const file of ['web/core/state.js','web/views/copilot/listEditor.js']) {
  vm.runInContext(fs.readFileSync(file,'utf8'), context, {filename:file});
}
vm.runInContext(fs.readFileSync(0, 'utf8'), context);
"""

SETUP = r"""
const a = {name:'A',path:'same',extra:{keep:true}}, b = {name:'B',path:'same',raid:true,checked:false},
      c = {name:'C',path:'third',checked:true};
const COPILOT_STATE = {tab:0,idle:true,useCopilotList:true,tasks:[a,b,c],taskName:'1-7'};
const s = COPILOT_STATE, calls = [], focusLog = [];
let panel, html, writes=0, locked=false;
function copilotEditingLocked(){ return locked; }
function persistCopilotState(){ writes++; }
function runCopilotAction(action, opts){ calls.push([action,opts.alternate]); }
function renderCopilotView(){
  html = renderCopilotListEditor();
  const list = {scrollTop:0};
  const control = {focus(opts){focusLog.push(opts.preventScroll)},scrollIntoView(opts){focusLog.push(opts.block)}};
  panel = {dataset:{listRevision:html.match(/data-list-revision="(\d+)"/)?.[1]},
    querySelector(sel){
      if (sel === '.clRows') return list;
      if (sel.startsWith('[data-list-row=')) return null;
      return control;
    }};
}
document.getElementById = id => ({querySelector:()=>panel});
function event(action, i, old=panel, legacy=false){
  const target = {dataset:legacy?{copilotAction:action}:{listAction:action},closest(selector){
    if (selector==='[data-list-revision]') return old;
    if (selector==='[data-list-row]') return i===undefined ? null : {dataset:{listRow:String(i)}};
    return this;
  }};
  return {target,preventDefault(){this.prevented=true}};
}
function click(action,i,old){ return onCopilotListClick(event(action,i,old)); }
function check(i,value,old){
  const e=event('',i,old); e.target.dataset.listCheck=String(i); e.target.checked=value;
  return onCopilotListChange(e);
}
const names=()=>s.tasks.map(t=>t.name).join('');
renderCopilotView();
"""


@unittest.skipUnless(shutil.which('node'), 'Node.js required')
class CopilotListTest(unittest.TestCase):
    def run_js(self, body):
        result = subprocess.run(['node', '-e', HARNESS], input=SETUP + body, encoding='utf-8',
                                capture_output=True, cwd=Path(__file__).resolve().parents[1], timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)

    def test_legacy_order_types_duplicates_and_escaped_text(self):
        self.run_js(r"""
          assert.match(html,/已选 2 \/ 3/); assert.equal(html.match(/相同路径 ×2/g).length,2);
          assert.match(html,/顺序 1[\s\S]+未选[\s\S]+突袭[\s\S]+顺序 2/);
          const attack='"><img src=x onerror=bad()>&';
          s.tasks.push({name:attack,path:'  '},{name:'other',path:attack});s.taskName=attack;
          const before=JSON.stringify(s);renderCopilotView();
          assert.equal(JSON.stringify(s),before); assert.equal(writes,0);
          assert.match(html,/缺少路径/); assert.ok(!html.includes('<img'));
          assert.ok(html.includes('&quot;&gt;&lt;img src=x onerror=bad()&gt;&amp;'));
          s.tab=2;renderCopilotView();assert.match(html,/悖论模拟/);assert.ok(!html.includes('突袭'));
          assert.equal(b.raid,true);assert.equal(calls.length,0);
          for(const tab of [1,3]){s.tab=tab;assert.equal(renderCopilotListEditor(),'')}
          s.tab=0;s.useCopilotList=false;assert.equal(renderCopilotListEditor(),'');
        """)

    def test_import_choice_is_transient_and_rejects_locked_stale_or_paradox_panels(self):
        self.run_js(r"""
          const choose = p=>onCopilotListChange({target:{
              dataset:{listDifficulty:''},checked:true,closest:()=>p}});
          const old=panel;
          renderCopilotView();choose(old);
          assert.ok(!s.importDeclaredDifficulty);
          locked=true;choose(panel);locked=false;
          assert.ok(!s.importDeclaredDifficulty);
          choose(panel);assert.equal(s.importDeclaredDifficulty,true);
          renderCopilotView();assert.match(html,/data-list-difficulty checked/);
          s.tab=2;s.importDeclaredDifficulty=false;renderCopilotView();choose(panel);
          assert.doesNotMatch(html,/data-list-difficulty/);
          assert.equal(s.importDeclaredDifficulty,false);
          assert.equal(writes,0);assert.equal(calls.length,0);
        """)

    def test_move_check_and_focus_without_rewriting_task_metadata(self):
        self.run_js(r"""
          const before=JSON.stringify(s.tasks); panel.querySelector('.clRows').scrollTop=67;
          click('up',0);click('last',2);click('delete','01');click('down',9);assert.equal(writes,0);
          click('down',0);assert.equal(names(),'BAC');click('first',2);assert.equal(names(),'CBA');
          click('last',0);assert.equal(names(),'BAC');click('up',1);assert.equal(names(),'ABC');
          assert.equal(JSON.stringify(s.tasks),before);assert.equal(s.tasks[0],a);
          assert.equal(panel.querySelector('.clRows').scrollTop,67);assert.deepEqual(focusLog.slice(-2),[true,'nearest']);
          check(1,true);assert.match(html,/已选 3 \/ 3/);check(1,true);assert.equal(writes,5);
          click('none');assert.ok(s.tasks.every(t=>!t.checked));click('all');assert.ok(s.tasks.every(t=>t.checked));
          assert.equal(a.extra.keep,true);assert.equal(b.raid,true);assert.equal(calls.length,0);
        """)

    def test_undo_reinserts_removed_jobs_without_overwriting_later_changes(self):
        self.run_js(r"""
          click('clean'); assert.equal(names(),'AC');check(0,false);
          s.tasks.push({name:'D',path:'later'});renderCopilotView();click('undo');
          assert.equal(names(),'ABCD');assert.equal(s.tasks[1],b);assert.equal(a.checked,false);
          click('undo');assert.equal(writes,3);click('delete',2);assert.equal(names(),'ABD');
          click('undo');assert.equal(names(),'ABCD');click('clear');assert.equal(names(),'');
          assert.match(html,/撤销/);click('undo');assert.equal(names(),'ABCD');
          s.tasks=[a];renderCopilotView();click('delete',0);click('undo');assert.equal(s.tasks[0],a);
          click('clear');const stale=panel;s.tasks=[c];click('undo',undefined,stale);
          renderCopilotView();click('undo');assert.equal(names(),'C');assert.ok(!html.includes('撤销'));
        """)

    def test_stale_events_and_runtime_locks(self):
        self.run_js(r"""
          const old=panel;renderCopilotView();check(1,true,old);click('delete',1,old);
          s.tasks.reverse();click('clean');check(0,false);assert.equal(writes,0);
          renderCopilotView();panel.isConnected=false;click('clear');assert.equal(writes,0);
          for (const lock of ['idle','launching','editing','tab','useCopilotList']) {
            renderCopilotView();
            if (lock==='editing') locked=true;else s[lock]=lock==='tab'?1:lock==='launching';
            click('delete',0);click('all');check(0,false);click('raid');
            assert.ok(onCopilotListClick(event('selectTask',1,panel,true)));
            assert.ok(onCopilotListContextMenu(event('addTask',0,panel,true)));
            assert.equal(writes,0);assert.equal(calls.length,0);
            renderCopilotView();assert.ok(!/<(?:button|input)\b(?![^>]* disabled)[^>]*>/.test(html));
            Object.assign(s,{idle:true,launching:false,tab:0,useCopilotList:true});locked=false;
          }
        """)

    def test_native_actions_and_context_menu_delegation(self):
        self.run_js(r"""
          for (const op of ['addTask','selectTask','importFiles']) {
            assert.ok(html.includes(`data-copilot-action="${op}"`));
            assert.equal(onCopilotListClick(event(op,0,panel,true)),false);
          }
          assert.equal(onCopilotListChange({target:{dataset:{}}}),false);
          assert.equal(onCopilotListContextMenu(event('addTask',0,panel,true)),false);
          click('raid');assert.deepEqual(calls,[['addTask',true]]);
          const e=event('clear');assert.equal(onCopilotListContextMenu(e),true);assert.ok(e.prevented);
          assert.equal(names(),'AC');click('undo');assert.equal(names(),'ABC');
          s.tab=2;renderCopilotView();click('raid');assert.equal(calls.length,1);
          assert.equal(onCopilotListContextMenu(event('addTask',0,panel,true)),true);
        """)
