"""Exercise the real form and delegated editor events in a Node VM, without a browser."""

import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RUNNER = r"""
const fs = require('node:fs'), vm = require('node:vm');
const context = vm.createContext({assert: require('node:assert/strict')});
for (const file of ['web/tasks/index.js', 'web/tasks/infrast.js', 'web/views/basement/taskEditor.js']) {
  vm.runInContext(fs.readFileSync(file, 'utf8'), context, {filename: file});
}
vm.runInContext(fs.readFileSync(0, 'utf8'), context, {filename: 'infrast-form.vm.js'});
"""

FIXTURE = r"""
const task = {id:'base', name:'基建', type:'Infrast', params:{}};
const state = {profile:{tasks:[task]}, selectedTask:0, currentView:'basement', settingMode:'general'};
let fields, buttons, html, saves = 0, locked = false, errors = [];
const $ = id => fields[id] || null;
const isProfileEditingLocked = () => locked;
const renderTasks = () => {}, renderStageTips = () => {};
const scheduleSave = () => saves++, showError = error => errors.push(error.message);
function scan(markup) {
  for (const [tag, id] of markup.matchAll(/<(?:input|p)\b[^>]*\bid="([^"]+)"[^>]*>/g)) {
    fields[id] = {id, dataset:{}, checked:/\schecked\b/.test(tag), disabled:/\sdisabled\b/.test(tag),
                  value:tag.match(/value="([^"]*)"/)?.[1] ?? '', focus(){}};
  }
  for (const [, id, attrs, options] of markup.matchAll(/<select id="([^"]+)"([^>]*)>([\s\S]*?)<\/select>/g)) {
    fields[id] = {id, dataset:{}, disabled:/\sdisabled\b/.test(attrs), value:options.match(/value="([^"]*)" selected/)[1]};
  }
  buttons = Array.from(markup.matchAll(/<button [^>]*data-facility-action="([^"]+)"[^>]*>/g), ([tag, action]) => ({
    dataset:{facilityAction:action, facilityName:tag.match(/data-facility-name="([^"]+)"/)?.[1]},
    disabled:/\sdisabled\b/.test(tag), closest(s){ return s === '[data-facility-action]' ? this : null; }
  }));
}
// Stub only the surrounding page. Read inputs, disabled attributes and actions from generated markup.
renderEditor = () => {
  fields = {taskIdInput:{value:task.id}, taskTypeInput:{value:task.type}, taskNameInput:{value:task.name},
            taskStrategyInput:{value:'{}'}};
  html = state.settingMode === 'advanced' ? renderAdvanced(task, escapeHtmlFallback) : renderGeneral(task, escapeHtmlFallback);
  scan(html);
  const order = html.match(/id="infrastFacilities" data-order="([^"]+)"/);
  if (order) fields.infrastFacilities = {dataset:{order:order[1]}, querySelector(){return null;}, set innerHTML(v){scan(v);}};
};
function mount(params, panel='general') {
  task.params = params;
  state.settingMode = panel;
  renderEditor();
  return html;
}
function change(id, value) {
  const target = $(id);
  if (typeof value === 'boolean') target.checked = value;
  else target.value = String(value);
  onTaskEditorChange({target, preventDefault(){}});
}
function click(action, name) {
  const target = buttons.find(b => b.dataset.facilityAction === action && b.dataset.facilityName === name);
  assert.ok(target, `missing ${action} ${name}`);
  onTaskEditorClick({target, preventDefault(){}});
}
"""


@unittest.skipUnless(shutil.which("node"), "node is not available")
class InfrastFormTest(unittest.TestCase):
    def check_js(self, code):
        result = subprocess.run(["node", "-e", RUNNER], input=FIXTURE + code, cwd=ROOT, timeout=20,
                                capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_sparse_settings_and_protocol_aliases_do_not_inherit_new_task_spending(self):
        self.check_js(r"""
          assert.match(mount({}), /至少选择一项设施/);
          assert.equal($('paramDrone').value, '不使用无人机');
          assert.equal($('paramMood').value, '30');
          assert.ok(allFacilities().every(name => !$(`facility-${name}`).checked));
          mount({}, 'advanced');
          for (const id of ['dorm_trust','skip_entered','stone_fragment','continue_training']) assert.equal($(id).checked, false);
          for (const id of ['collect_credit','clue_exchange','send_clue']) assert.equal($(id).checked, true);
          change('send_clue', false);
          assert.deepEqual(task.params, {send_clue:false});
          const aliases = {dorm_trust:'dorm_trust_enabled', skip_entered:'dorm_notstationed_enabled',
             stone_fragment:'replenish', collect_credit:'reception_message_board',
             clue_exchange:'reception_clue_exchange', send_clue:'reception_send_clue'};
          for (const [id, old] of Object.entries(aliases)) {
            mount({[id]:true,[old]:false,other:'keep'}, 'advanced');
            assert.equal($(id).checked, false);
            change(id, true);
            assert.deepEqual(task.params, {[id]:true,[old]:true,other:'keep'});
            change(id, false);
            assert.deepEqual(task.params, {[id]:false,[old]:false,other:'keep'});
          }
          mount({replenish:'false',continue_training:'true'}, 'advanced');
          assert.ok(!$('stone_fragment').checked && !$('continue_training').checked);
          change('dorm_trust', true);
          assert.deepEqual(task.params, {replenish:'false',continue_training:'true',dorm_trust:true});
          assert.deepEqual(errors, []);
        """)

    def test_percent_ratio_and_legacy_drone_edit_with_precedence(self):
        self.check_js(r"""
          for (const [p, value] of [[{threshold:1},100],[{threshold:0.29},29],[{threshold:45},45],
                                     [{mood:1,threshold:1},1],[{mood:0},0]]) {
            mount(p);
            assert.equal($('paramMood').value, String(value));
            assert.deepEqual(collectParams('Infrast', p), {});
          }
          mount({threshold:1,drones:'SyntheticJade',facility:['Dorm','Trade']});
          assert.equal($('paramDrone').value, '贸易站-合成玉');
          change('paramMood', 1);
          change('paramDrone', '不使用无人机');
          assert.deepEqual(task.params, {threshold:0.01,mood:1,drones:'_NotUse',drone:'不使用无人机',facility:['Dorm','Trade']});
          const count = saves;
          for (const v of ['',-1,101,'NaN']) change('paramMood', v);
          assert.equal(saves, count);
          assert.equal(errors.length, 4);
          assert.equal(task.params.threshold, 0.01);
          mount({drone:'制造站-赤金',drones:'Money',facilities:[],facility:['Dorm']});
          assert.equal($('paramDrone').value, '制造站-赤金');
          assert.equal($('facility-宿舍').checked, false);
        """)

    def test_modes_preserve_manual_order_custom_draft_and_inactive_drone(self):
        self.check_js(r"""
          const input = {mode:10000,facility:['Dorm','Trade','Power'],drones:'Money',plan_index:1,
                         inline_plan:{plans:[{rooms:{}}]},weekly_schedule:true,weekdays:[1,3]};
          assert.match(mount(input), /排班文件仍可能使用无人机/);
          assert.ok($('paramDrone').disabled);
          assert.ok(html.indexOf('facility-宿舍') < html.indexOf('facility-发电站'));
          click('up', '贸易站');
          const edited = {...input,facilities:['贸易站','宿舍','发电站'],facility:['Trade','Dorm','Power']};
          assert.deepEqual(task.params, edited);
          change('paramInfrastMode', '常规模式');
          assert.ok(!$('paramDrone').disabled);
          assert.ok(html.indexOf('facility-发电站') < html.indexOf('facility-贸易站'));
          assert.ok(html.indexOf('facility-贸易站') < html.indexOf('facility-宿舍'));
          assert.doesNotMatch(html, /data-facility-action="up"/);
          assert.deepEqual(task.params, {...edited,mode:'常规模式'});
          change('paramInfrastMode', '队列轮换');
          assert.match(html, /游戏内设置队列/);
          assert.deepEqual(task.params, {...edited,mode:'队列轮换'});
          assert.ok(html.indexOf('facility-宿舍') < html.indexOf('facility-发电站'));
          change('facility-制造站', true);
          assert.deepEqual(task.params.facility, ['Trade','Dorm','Power','Mfg']);
          click('up','制造站');
          assert.deepEqual(task.params.facility, ['Trade','Dorm','Mfg','Power']);
          change('facility-宿舍', false);
          assert.deepEqual(task.params.facilities, ['贸易站','制造站','发电站']);
          assert.deepEqual(task.params.weekdays, [1,3]);
          assert.deepEqual(task.params.inline_plan, input.inline_plan);
          assert.equal(task.params.drones, 'Money');
          assert.deepEqual(errors, []);
        """)

    def test_only_committed_facility_edits_schedule_save(self):
        self.check_js(r"""
          const input = {mode:'20000',facility:['Dorm','Power'],weekdays:[],other:{v:1}};
          mount(input);
          click('up','宿舍'); click('down','发电站');
          locked = true; click('none'); locked = false;
          state.currentView = 'settings'; click('none'); state.currentView = 'basement';
          for (const data of [{isConnected:false},{dataset:{facilityAction:'bad'}},{dataset:{facilityAction:'down',facilityName:'未知'}}]) {
            editInfrastFacilities({dataset:{facilityAction:'none'},...data});
          }
          assert.equal(saves, 0);
          assert.deepEqual(task.params, input);
          click('down','宿舍');
          assert.equal(saves, 1);
          assert.deepEqual(task.params.facility, ['Power','Dorm']);
          click('all'); click('all');
          assert.equal(task.params.facilities.length, 11);
          assert.deepEqual(task.params.facility.slice(0,2), ['Power','Dorm']);
          click('none'); click('none');
          assert.equal(saves, 3);
          assert.deepEqual(task.params, {...input, facilities:[], facility:[]});
          mount({mode:0,facilities:['贸易站','办公室']});
          editInfrastFacilities({dataset:{facilityAction:'up',facilityName:'办公室'}});
          assert.equal(saves, 3);
          assert.deepEqual(task.params.facilities, ['贸易站','办公室']);
        """)

    def test_recovery_candidates_conflicts_weekly_gating_and_escaping(self):
        self.check_js(r"""
          mount({facilities:['制造站'],fiammetta_targets:['清流','巫恋']}, 'advanced');
          assert.equal($('paramFiammettaTarget2').value, '巫恋');
          assert.match(html, /承曦格雷伊/);
          change('fiammetta_recovery_enabled', true);
          assert.match($('infrastAdvice').textContent, /未选择宿舍/);
          change('paramFiammettaTarget3', '旅骨');
          assert.deepEqual(task.params.fiammetta_targets, ['清流','巫恋','旅骨']);
          const before = saves;
          change('paramFiammettaTarget2', '清流');
          assert.match(errors[0], /不重复/);
          assert.equal(saves, before);
          assert.equal($('paramFiammettaTarget2').value, '巫恋');
          for (const key of Object.keys(INFRAST_COMBOS)) change(key, true);
          assert.match($('infrastAdvice').textContent, /红松骑士团与深海猎人不会同时/);
          assert.match($('infrastAdvice').textContent, /感知信息优先于人间烟火/);
          change('infrastWeeklySchedule', true);
          assert.deepEqual(task.params.weekdays, [0,1,2,3,4,5,6]);
          for (let i=0; i<7; i++) change(`infrastWeek${i}`, false);
          assert.deepEqual(task.params.weekdays, []);
          assert.match($('infrastAdvice').textContent, /整周跳过/);
          change('infrastWeek6', true);
          assert.deepEqual(task.params.weekdays, [6]);
          assert.doesNotMatch($('infrastAdvice').textContent, /整周跳过/);
          assert.doesNotMatch(mount({...task.params,mode:20000}, 'advanced'), /paramFiammettaTarget|use_abyssal_hunter/);
          const bad = '<img src=x onerror=alert(1)>';
          assert.doesNotMatch(renderInfrastAdvanced({fiammetta_targets:[bad]}), /<img/);
          assert.doesNotMatch(renderInfrastGeneral({mode:bad,facilities:[bad],drone:bad}), /<img/);
        """)
