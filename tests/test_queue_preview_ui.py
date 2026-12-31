"""Offline UI contracts: real form collectors with an in-memory DOM and transport."""

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
HARNESS = r"""
const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict');
const elements = {}, calls = [], unexpected = [];
const html = fs.readFileSync('web/index.html', 'utf8');
for (const [,id] of html.matchAll(/id="(queuePreview\w+)"/g)) {
  elements[id] = {
    hidden:true, listeners:{}, addEventListener(type, fn) { this.listeners[type] = fn; },
    click() { return this.listeners.click(); }, replaceChildren() { this.innerHTML = ''; },
    showModal() { this.open = true; }, close() { this.open = false; this.listeners.close(); }
  };
}
const context = vm.createContext({
  assert, elements, calls, AbortController,
  window:{confirm:()=>unexpected.push('confirm')}, promptForAccess:()=>unexpected.push('login'),
  setTimeout:()=>unexpected.push('schedule'), clearTimeout:()=>unexpected.push('clear'),
  MaaStorage:{get:()=>null, readObject:()=>null},
  document:{getElementById:id=>elements[id] || null, querySelectorAll:()=>[]},
  fetch:(url, options)=>new Promise((resolve,reject)=>calls.push({url, ...options, reject,
    respond(data, status=200) { resolve({ok:status===200, status, json:async()=>data}); }
  }))
});
for (const file of ['core/state', 'core/api', 'tasks/index', 'tasks/startup', 'tasks/fight',
                    'views/basement/profiles', 'views/basement/taskEditor', 'views/basement/runner',
                    'views/basement/queuePreview', 'views/settings/state']) {
  vm.runInContext(fs.readFileSync('web/'+file+'.js','utf8'), context, {filename:file});
}
vm.runInContext(`
  const button = $('queuePreviewButton'), dialog = $('queuePreviewDialog'), output = $('queuePreviewResult');
  const message = () => $('queuePreviewStatus').textContent;
  const original = state.profile = {name:'fixture',adb:{client_type:'Official'},tasks:[
    {id:'startup',name:'旧名称',type:'StartUp',enabled:true,params:{client_type:'Official'},strategy:{}},
    {id:'fight',name:'作战',type:'Fight',enabled:true,params:{stage:'1-7'},strategy:{}}
  ]};
  const before = JSON.stringify(original);
  state.saveTimer = 42;
  Object.assign(elements, {
    taskIdInput:{value:'startup'}, taskNameInput:{value:'未提交的修改'}, taskTypeInput:{value:'StartUp'},
    paramClientType:{value:'YoStarJP'}, paramTouchMode:{value:'test'}, auto_update_game:{checked:true,disabled:false},
    taskStrategyInput:{value:'{"retry":2}'}
  });
  const response = {
    client_type:'YoStarJP',game_day:'2026-09-03',post_action:'退出游戏',warnings:[],risks:[],rows:[],
    budget:{medicine:3,stone:1,recruit:4,expiring:true,expedited:false,shopping:true,unlimited:false,unknown:false}
  };
  wireQueuePreview();
  assert.equal(button.hidden,false);
`, context);
let done = false;
process.on('beforeExit',()=>assert.ok(done,'unresolved preview'));
vm.runInContext('(async()=>{'+__TEST__+'})()',context).then(()=>{
  done = true;
  assert.deepEqual(unexpected,[]);
  for (const call of calls) {
    assert.equal(call.url,'/api/queue/preview');
    assert.equal(call.method,'POST');
    assert.equal(call.mode,'same-origin');
    assert.equal(call.redirect,'error');
    assert.deepEqual({...call.headers},{'Content-Type':'application/json'});
  }
}).catch(error=>{done=true; console.error(error); process.exitCode=1;});
"""


class QueuePreviewUiTest(unittest.TestCase):
    def check_js(self, script):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not available")
        result = subprocess.run([node, "-e", HARNESS.replace("__TEST__", json.dumps(script))],
                                cwd=ROOT, encoding="utf-8", capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)

    def test_separate_entry_and_scrollable_native_dialog(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        basement = html.split('id="view-basement"')[1].split('id="view-copilot"')[0]
        self.assertIn('id="queuePreviewButton" type="button" aria-haspopup="dialog"', basement)
        self.assertIn('id="runButton"', basement)
        dialog = html.split('<dialog id="queuePreviewDialog"')[1].split("</dialog>")[0]
        self.assertIn('id="queuePreviewClose"', dialog)
        self.assertNotIn("runButton", dialog)
        for text in ("不执行", "不保存", "不预授权", "不代替", "自动保存"):
            self.assertIn(text, dialog)
        self.assertLess(html.index("views/basement/queuePreview.js"), html.index("core/boot.js"))
        self.assertIn("wireQueuePreview()", (WEB / "core/boot.js").read_text(encoding="utf-8"))
        self.assertLess(html.index("styles/queuePreview.css"), html.index("styles/mobile.css"))
        css = (WEB / "styles/queuePreview.css").read_text(encoding="utf-8")
        # These dialogs share styles. The order of comma-separated IDs is immaterial.
        scrolling = {selector.strip() for group, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)
                     if re.search(r"(?:^|;)\s*overflow:\s*auto\s*(?:;|$)", body) for selector in group.split(',')}
        for selector in ('#queuePreviewBody', '#manualBody', '#runMonitorBody'):
            self.assertIn(selector, scrolling)
        self.assertIn("100dvh", css)
        self.assertIn("overflow-wrap: anywhere", css)

    def test_current_form_deep_copy_and_existing_autosave_are_isolated(self):
        self.check_js(r"""
          const pending = button.click();
          assert.ok(dialog.open);
          assert.match(message(),/正在校验/);
          await button.click();
          assert.equal(calls.length,1);
          const body = JSON.parse(calls[0].body);
          assert.deepEqual(Object.keys(body),['profile']);
          assert.equal(body.profile.tasks[0].name,'未提交的修改');
          assert.equal(body.profile.tasks[0].params.auto_update_game,false);
          assert.equal(body.profile.tasks[0].strategy.retry,2);
          assert.equal(body.profile.adb.client_type,'YoStarJP');
          assert.equal(body.profile.adb.touch_mode,'test');
          assert.deepEqual(body.profile.tasks[1],original.tasks[1]);
          assert.equal(state.profile,original);
          assert.equal(SETTINGS_STATE.clientType,'Official');
          assert.notEqual(SETTINGS_STATE.touchMode,'test');
          assert.deepEqual(elements.auto_update_game,{checked:true,disabled:false});
          calls[0].respond(response);
          await pending;
          assert.match(message(),/fixture.*YoStarJP.*2026-09-03.*退出游戏/);
          assert.match(output.innerHTML,/队列为空/);
          assert.equal(JSON.stringify(original),before);
          assert.equal(state.saveTimer,42);
          assert.equal(profileEditVersion,0);
        """)

    def test_invalid_form_restores_state_even_after_client_sync(self):
        self.check_js(r"""
          elements.taskStrategyInput.value = '{';
          await button.click();
          assert.match(message(),/JSON/);
          assert.equal(state.profile,original);
          assert.equal(JSON.stringify(original),before);
          assert.equal(SETTINGS_STATE.clientType,'Official');
          assert.deepEqual(elements.auto_update_game,{checked:true,disabled:false});
          $('queuePreviewClose').click();
          state.selectedTask = 1;
          elements.taskTypeInput.value = 'Fight';
          elements.fightDrops = {querySelectorAll:()=>[]};
          elements.fightDropWarning = {hidden:true};
          elements.paramUseDrops = {checked:true};
          await button.click();
          assert.equal(elements.fightDropWarning.hidden,true);
          assert.equal(JSON.stringify(original),before);
          dialog.close();
          state.profile = null;
          await button.click();
          assert.match(message(),/加载配置/);
          assert.equal(calls.length,0);
        """)

    def test_rows_warnings_budget_and_failing_closed_on_malformed_data(self):
        self.check_js(r"""
          const hostile = '<img src=x onerror="x">';
          response.rows = ['ready','skipped','conditional'].map(status=>({status,name:hostile,id:hostile,type:hostile,detail:hostile}));
          response.warnings = ['提醒'+hostile];
          response.risks = ['风险'+hostile];
          response.budget.unknown = response.budget.unlimited = true;
          const pending = button.click();
          calls[0].respond(response);
          await pending;
          const html = output.innerHTML;
          assert.doesNotMatch(html,/<img/);
          assert.match(html,/提醒&lt;img/);
          assert.match(html,/风险&lt;img/);
          assert.match(html,/预计执行[\s\S]*跳过[\s\S]*条件执行/);
          for (const text of ['3 瓶','1 颗','4 次','临期理智药','加急许可','信用购物','动态消耗','没有常规次数上限','无法预估']) {
            assert.ok(html.includes(text),text);
          }
          for (const invalid of [{budget:{}},{rows:[{...response.rows[0],status:'__proto__'}]},{risks:null}]) {
            assert.throws(()=>queuePreviewMarkup({...response,...invalid}),/不完整/);
          }
        """)

    def test_errors_are_text_only_and_never_trigger_confirmation_or_retry(self):
        self.check_js(r"""
          for (const [status,detail,expected] of [[400,'<b>参数有误</b>',/<b>参数有误<\/b>/],
                [428,{message:'确认',confirmation:'challenge'},/428/],[401,'',/登录/]]) {
            const pending = button.click();
            calls.at(-1).respond({detail},status);
            await pending;
            assert.match(message(),expected);
            assert.equal(output.innerHTML,'');
            dialog.close();
          }
          assert.equal(calls.length,3);
        """)

    def test_mapping_error_locates_original_draft_row_only_on_fresh_explicit_click(self):
        self.check_js(r"""
          let selected, locate, focused, locked=false;
          state.profile.tasks[1].name = '<img src=x>';
          globalThis.isProfileEditingLocked=()=>locked;
          globalThis.selectTaskIndex=index=>{ selected=index; };
          elements.taskList={querySelector:s=>({focus(){focused=s;},scrollIntoView(){}})};
          document.createElement=tag=>({tag,addEventListener(k,fn){this[k]=fn;}});
          output.replaceChildren=child=>{locate=child;};
          async function fail(position) {
            const pending=button.click();
            calls.at(-1).respond({detail:'检查倍率',task_position:position},400);
            await pending;
          }
          for (const bad of [0, 3, 1.5, '2']) {
            await fail(bad); assert.equal(locate,undefined); dialog.close();
          }
          await fail(2);
          assert.equal(message(),'第 2 项「<img src=x>」：检查倍率');
          assert.equal(locate.tag,'button');
          assert.equal(selected,undefined);
          bumpProfileEditVersion(); locate.click();
          assert.match(message(),/重新校验/); assert.equal(selected,undefined);
          dialog.close(); await fail(2);
          locked=true; locate.click(); assert.equal(selected,undefined);
          locked=false; locate.click();
          assert.equal(selected,1); assert.equal(dialog.open,false);
          assert.equal(focused,'[data-task-select="1"]');
          assert.equal(state.saveTimer,42);
        """)

    def test_discard_closed_superseded_and_changed_profile_results(self):
        self.check_js(r"""
          const old = button.click();
          $('queuePreviewClose').click();
          assert.ok(calls[0].signal.aborted);
          const latest = button.click();
          calls[1].respond(response);
          await latest;
          calls[0].reject(new Error('迟到的错误'));
          await old;
          assert.match(message(),/退出游戏/);
          for (const change of [()=>state.profile.tasks[1].enabled=false,()=>bumpProfileEditVersion(),
                                ()=>state.postAction.type='exit_game',()=>state.currentView='tools']) {
            dialog.close();
            const pending = button.click();
            change();
            calls.at(-1).respond(response);
            await pending;
            assert.match(message(),/重新校验/);
            assert.equal(output.innerHTML,'');
          }
        """)
