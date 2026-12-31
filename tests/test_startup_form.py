"""Exercise the real StartUp collector and task editor with synthetic profiles only."""
import shutil
import subprocess
import unittest
from pathlib import Path


HARNESS = r"""
const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict');
const fields = {}, notices = [], confirmations = [];
const context = vm.createContext({assert, fields, notices, confirmations, agree:true, busy:false,
  window:{confirm:msg=>{confirmations.push(msg);return context.agree}}, MaaStorage:{get:()=>null,set(){}},
  document:{getElementById:id=>fields[id]||null,querySelectorAll:()=>[]},
  isProfileEditingLocked:()=>context.busy, renderTasks(){},renderStageTips(){},syncProfileEditingControls(){}});
for (const path of ['core/state','tasks/index','tasks/startup','views/basement/taskEditor']) {
  vm.runInContext(fs.readFileSync('web/'+path+'.js','utf8'),context,{filename:path});
}
const setup=`
  let writes=0, focused=false;
  function scheduleSave(){writes++}
  showError=err=>notices.push(err.message);
  const SETTINGS_STATE={clientType:'txwy',touchMode:'adb'};
  const task={type:'StartUp',enabled:true,id:'startup',name:'开始唤醒',strategy:{},params:{}};
  state.profile={tasks:[task],adb:{client_type:'txwy',touch_mode:'adb'}};
  state.currentView='basement';state.settingMode='general';
  const manifest=()=>renderStartUpGeneral(task.params,escapeHtml);
  const editor=fields.taskEditor={querySelectorAll:()=>Object.values(fields).filter(el=>el.id)};
  const add=(id,value)=>fields[id]={id,value,dataset:{},focus(){focused=true}};
  const input=add('paramAccount','');input.type='password';
  fields.startupSwitchNote={};add('taskStrategyInput','{}');add('taskIdInput','startup');
  add('taskNameInput',task.name);add('taskTypeInput','StartUp');
  const reveal={dataset:{startupAccount:'reveal'},setAttribute(k,v){this[k]=v}};
  const clear={dataset:{startupAccount:'clear'}};
  const click=button=>onTaskEditorClick({target:{closest:sel=>sel==='[data-startup-account]'?button:null},preventDefault(){}});
  const change=target=>onTaskEditorChange({target});
`;
vm.runInContext(setup+fs.readFileSync(0,'utf8'),context);
"""


@unittest.skipUnless(shutil.which("node"), "Node.js required")
class StartUpFormTest(unittest.TestCase):
    def check_js(self, body):
        result = subprocess.run(["node", "-e", HARNESS], input=body, capture_output=True, encoding="utf-8",
                                cwd=Path(__file__).resolve().parents[1], timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_connection_choices_hide_removed_presets_without_rewriting_unedited_tasks(self):
        self.check_js(r"""
          assert.equal(defaultParams('StartUp').connection, '通用模式');
          const select = add('paramConnection', '通用模式');
          for (const connection of [undefined, 'General', 'LDPlayer', 'MuMuEmulator12', '雷电模拟器', 'MuMu 模拟器']) {
            task.params = {connection};
            const html = manifest();
            assert.doesNotMatch(html, /雷电|LDPlayer|MuMu/);
            assert.match(html, /<option value="通用模式" selected>/);
            assert.deepEqual(collectStartUpParams(task.params), {});
          }
          task.params = {connection:'custom-preset'};
          assert.doesNotMatch(manifest(), /custom-preset/);
          const choices=manifest().split('id="paramConnection">')[1].split('</select>')[0];
          assert.deepEqual(Array.from(choices.matchAll(/>([^<>]+)<[/]option>/g),m=>m[1]), ['通用ADB','快速ADB']);
          select.value = 'custom-preset';
          assert.deepEqual(collectStartUpParams(task.params), {});
          select.value = '蓝叠模拟器';
          assert.deepEqual(collectStartUpParams(task.params), {});
        """)

    def test_startup_changes_the_active_profile_and_follows_the_connection_settings(self):
        self.check_js(r"""
          const select=add('paramConnection','ModifiedADB');
          state.profile.adb.adb_lite_enabled=true;
          assert.ok(manifest().includes('selected>通用ADB</option>'));
          collectTaskEditor(task);
          assert.equal(state.profile.adb.connect_config.preset,'ModifiedADB');
          assert.equal(state.profile.adb.adb_lite_enabled,false);
          task.params.connection='通用模式';
          assert.ok(manifest().includes('selected>快速ADB</option>'));
          assert.deepEqual(collectStartUpParams(task.params),{});
          select.value='通用模式';
          collectTaskEditor(task);
          assert.equal(state.profile.adb.connect_config.preset,'General');
          assert.equal(task.params.connection,'通用模式');
        """)

    def test_masked_value_is_escaped_once_and_never_part_of_the_notes(self):
        self.check_js(r"""
          task.params={account_name:'"><img src=x>PRIVATE',account:'STALE'};
          const html=manifest();
          assert.match(html,/id="paramAccount" type="password" autocomplete="off"/);
          assert.match(html,/value="&quot;&gt;&lt;img src=x&gt;PRIVATE"/);
          assert.doesNotMatch(html,/<img|STALE/);assert.equal(html.split('PRIVATE').length,2);
          for (const label of ['官服、B服、繁中服','有效任务之首','不能跳过唤醒','独立工具','不代表已核验']) assert.ok(html.includes(label));
          assert.doesNotMatch(renderStartUpAdvanced(task.params,escapeHtml),/PRIVATE|STALE/);
          for (const value of ['', null, 12, {}]) {task.params.account_name=value;assert.doesNotMatch(manifest(),/STALE/)}
        """)

    def test_reveal_is_not_an_edit_and_clear_requires_confirmation_and_remasks(self):
        self.check_js(r"""
          task.params={account_name:'PRIVATE',account:'STALE',switch_account:true,extra:{x:1}};
          input.value='PRIVATE';renderEditor();click(reveal);
          assert.equal(input.type,'text');assert.equal(reveal['aria-pressed'],'true');assert.equal(reveal.textContent,'隐藏');
          click(reveal);assert.equal(input.type,'password');assert.equal(reveal['aria-pressed'],'false');
          busy=true;click(reveal);click(clear);assert.equal(input.type,'password');assert.equal(confirmations.length,0);
          busy=false;agree=false;click(clear);assert.equal(writes,0);assert.equal(task.params.account,'STALE');
          agree=true;click(clear);assert.ok(focused);assert.equal(writes,1);
          assert.deepEqual(task.params,{account_name:'',account:'',switch_account:false,extra:{x:1}});
          assert.match(editor.innerHTML,/id="paramAccount" type="password"/);
          assert.doesNotMatch(editor.innerHTML+confirmations.join(''),/STALE|PRIVATE/);
        """)

    def test_clear_dormant_alias_without_overwriting_invalid_pending_edits(self):
        self.check_js(r"""
          task.params={account_name:'',account:'STALE',switch_account:true};renderEditor();
          fields.taskStrategyInput.value='{';click(clear);assert.equal(writes,0);assert.equal(notices.length,1);
          assert.equal(task.params.account,'STALE');fields.taskStrategyInput.value='{}';click(clear);
          assert.deepEqual(task.params,{account_name:'',account:'',switch_account:false});
          task.params={account:'OLD'};input.value='OLD';renderEditor();input.value='';change(input);
          assert.deepEqual(task.params,{account:''});
          task.params={account_name:'OLD',switch_account:true};input.value='OLD';renderEditor();input.value='';change(input);
          assert.deepEqual(task.params,{account_name:'',switch_account:false});
          const previousWrites=writes;task.params={};click(clear);assert.equal(writes,previousWrites);assert.deepEqual(task.params,{});
        """)

    def test_clients_gate_switching_separately_from_updates_and_keep_old_target(self):
        self.check_js(r"""
          for(const client of ['Official','Bilibili','B服','txwy','繁中服 (txwy)','YoStarKR','韩服 (YostarKR)']) assert.ok(supportsAccountSwitch(client));
          for(const client of ['YoStarJP','YoStarEN','unknown']) assert.ok(!supportsAccountSwitch(client));
          assert.ok(!supportsGameUpdate('txwy'));
          task.params={account:'OLD',client_type:'Official',auto_update_game:true};input.value='OLD';
          assert.match(manifest(),/不一致/);
          const client=add('paramClientType','Official'), update=add('auto_update_game','');update.checked=true;
          renderEditor();client.value='txwy';change(client);assert.ok(!input.readOnly && update.disabled && !update.checked);
          assert.equal(task.params.auto_update_game,false);assert.equal(SETTINGS_STATE.clientType,'txwy');
          client.value='YoStarJP';change(client);assert.equal(state.profile.adb.client_type,'YoStarJP');
          assert.ok(input.readOnly);assert.match(fields.startupSwitchNote.textContent,/暂未开放/);
          assert.equal(task.params.account,'OLD');assert.match(manifest(),/id="paramAccount"[^>]*readonly/);
          const row=add('krSwitchRow',''), allow=add('krSwitchEnabled','');
          client.value='YoStarKR';change(client);
          assert.ok(!input.readOnly && !row.hidden && !allow.checked && update.disabled);
          assert.match(fields.startupSwitchNote.textContent,/启用韩服换号/);
          allow.checked=true;change(allow);
          assert.equal(task.params.kr_switch_enabled,true);
          input.value='NEW';change(input);
          assert.equal(task.params.kr_switch_enabled,false);
          input.value='OLD';change(input);
          allow.checked=true;change(allow);
          client.value='Bilibili';change(client);assert.ok(!input.readOnly && !update.disabled && !update.checked);
          assert.ok(row.hidden && !allow.checked && !task.params.kr_switch_enabled);
          assert.equal(task.params.account,'OLD');assert.equal(state.profile.adb.touch_mode,'adb');
        """)

    def test_account_and_advanced_edits_preserve_sparse_fields_and_legacy_connection(self):
        self.check_js(r"""
          task.params={account_name:'OLD',client_type:'官服',startup_retry_command_a:'  leg\nacy  '};
          input.value='OLD';add('paramClientType','Official');add('paramConnection','通用模式');
          add('paramTouchMode',TOUCH_MODES[0]);add('start_game_enabled','').checked=false;add('auto_update_game','').checked=false;
          renderEditor();input.value='  NEW  ';change(input);
          assert.deepEqual(task.params,{account_name:'NEW',client_type:'官服',startup_retry_command_a:'  leg\nacy  '});
          assert.deepEqual(state.profile.adb,{client_type:'txwy',touch_mode:'adb'});
          setSettingMode('advanced');assert.doesNotMatch(editor.innerHTML,/paramAccount/);
          for(const id of ['paramAccount','paramClientType','paramConnection','paramTouchMode','start_game_enabled','auto_update_game']) delete fields[id];
          add('paramStartupRetryCommandA','  legacy  ');add('paramStartupRetryWaitA','60');add('paramStartupRetryCommandB','');
          const times=add('paramStartupRetryTimes','4');change(times);setSettingMode('general');
          assert.deepEqual(task.params,{account_name:'NEW',client_type:'官服',startup_retry_command_a:'  leg\nacy  ',startup_retry_times:4});
          assert.deepEqual(state.profile.adb,{client_type:'txwy',touch_mode:'adb'});
          assert.match(editor.innerHTML,/id="paramAccount" type="password"[^>]*value="NEW"/);
        """)
