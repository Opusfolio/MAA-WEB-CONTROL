"""Award controls and editor events in a Node VM, without a browser or a service."""

import shutil
import subprocess
import unittest
from pathlib import Path


RUNNER = r"""
const fs = require('node:fs'), vm = require('node:vm');
const ctx = vm.createContext({assert: require('node:assert/strict')});
for (const file of ['web/tasks/index.js', 'web/tasks/award.js', 'web/views/basement/taskEditor.js']) {
  vm.runInContext(fs.readFileSync(file, 'utf8'), ctx, {filename: file});
}
vm.runInContext(fs.readFileSync(0, 'utf8'), ctx, {filename: 'award-form.vm.js'});
"""


FIXTURE = r"""
const web = ['daily', 'mail', 'free_gacha', 'orundum', 'limited_orundum', 'monthly_card', 'signinevent'];
const core = ['award', 'mail', 'recruit', 'orundum', 'mining', 'specialaccess', 'signinevent'];
const state = {currentView: 'basement', settingMode: 'general', selectedTask: 0};
const escapeHtml = escapeHtmlFallback;
const document = {querySelectorAll: () => []};
let fields = {}, html, locked = false, saves = 0, errors = [], prompts = [], answer = () => null;
const window = {prompt(message, initial) { prompts.push([message, initial]); return answer(); }};
const scheduleSave = () => saves++, isProfileEditingLocked = () => locked;
const renderTasks = () => {}, renderStageTips = () => {}, syncProfileEditingControls = () => {};
const showError = error => errors.push(error.message);
const editor = {
  querySelectorAll() { return Object.values(fields).filter(f => ['input', 'select', 'textarea'].includes(f.tag)); },
  set innerHTML(markup) {
    html = markup;
    for (const old of Object.values(fields)) old.isConnected = false;
    fields = {};
    for (const [line, tag, id, text] of html.matchAll(/<(input|select|textarea|strong|p|button)\b[^>]*\bid="([^"]+)"[^>]*>([^<]*)/g)) {
      assert.ok(!fields[id], 'duplicate ' + id);
      fields[id] = {id, tag, textContent:text, isConnected:true,
        value: line.match(/value="([^"]*)"/)?.[1] ?? '', checked: /\schecked\b/.test(line),
        hidden: /\shidden\b/.test(line), disabled: /\sdisabled\b/.test(line), focus() {},
        dataset: {awardAction: line.match(/data-award-action="([^"]+)"/)?.[1]},
        closest(selector) { return selector === '[data-award-action]' && this.dataset.awardAction ? this : null; }};
    }
    fields.taskTypeInput.value = selectedTask().type;
    fields.taskStrategyInput.value = '{}';
  }
};
const $ = id => id === 'taskEditor' ? editor : fields[id];
function mount(params = {}) {
  locked = false;
  state.currentView = 'basement';
  state.selectedTask = 0;
  state.profile = {tasks: [{id: 'first', type: 'Award', params}, {id: 'second', type:'Award', params:{mail:true}}]};
  renderEditor();
}
function change(id, checked) {
  const target = $(id);
  target.checked = checked;
  onTaskEditorChange({target, preventDefault() {}});
}
function click(id) { onTaskEditorClick({target: $(id), preventDefault() {}}); }
function selections(keys, bits) { return Object.fromEntries(keys.map((key, i) => [key, !!(bits & (1 << i))])); }
"""


@unittest.skipUnless(shutil.which("node"), "node is not available")
class AwardFormTest(unittest.TestCase):
    def check_js(self, code):
        result = subprocess.run(
            ["node", "-e", RUNNER], input=FIXTURE + code, cwd=Path(__file__).resolve().parents[1],
            capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_defaults_and_all_128_combinations_with_opposite_aliases(self):
        self.check_js(r"""
          assert.deepEqual(defaultParams('Award'), selections(web, 1));
          mount();
          assert.deepEqual(collectAwardParams(), selections(web, 1));
          assert.deepEqual(Object.keys(fields).filter(id => web.includes(id)), web);
          assert.match(html, /日常领取[\s\S]*限定寻访[\s\S]*限时活动/);
          assert.match(html, /不是公开招募/);
          assert.doesNotMatch(html, /不会抽取|绝不消耗|保证免费/);
          for (let bits = 0; bits < 128; bits++) {
            const ui = selections(web, bits), canonical = selections(core, bits);
            const expected = Object.values(ui);
            for (const p of [ui, canonical, {...selections(web, 127 - bits), ...canonical}]) {
              const before = JSON.stringify(p);
              mount(p);
              assert.deepEqual(web.map(id => $(id).checked), expected);
              assert.equal($('awardSummary').textContent, `已选 ${expected.filter(Boolean).length} / 7 项`);
              assert.equal($('awardEmptyWarning').hidden, bits !== 0);
              assert.equal($('awardGachaWarning').hidden, !ui.free_gacha);
              assert.deepEqual(collectAwardParams(), ui);
              assert.deepEqual(collectAwardParams(p), {});
              assert.equal(JSON.stringify(p), before);
            }
          }
          assert.equal(prompts.length + saves + errors.length, 0);
        """)

    def test_cancel_and_context_changes_never_save_or_leak_a_pending_edit(self):
        self.check_js(r"""
          for (const decide of [() => null, () => '', () => '确认', () => true, () => { throw Error('blocked'); },
              () => {state.selectedTask = 1; return '开启单抽';},
              () => {state.profile = {...state.profile}; return '开启单抽';},
              () => {state.profile.tasks[0] = {...selectedTask()}; return '开启单抽';},
              () => {selectedTask().params = {...selectedTask().params}; return '开启单抽';},
              () => {renderEditor(); return '开启单抽';},
              () => {state.currentView = 'settings'; return '开启单抽';},
              () => {locked = true; return '开启单抽';}]) {
            mount({recruit:false, free_gacha:false});
            const original = state.profile, before = JSON.stringify(original);
            answer = decide;
            change('free_gacha', true);
            assert.equal($('free_gacha').checked, false);
            collectTaskForm();
            assert.equal(JSON.stringify(original), before);
            assert.equal(JSON.stringify(state.profile), before);
            assert.equal(saves, 0);
          }
          assert.equal(prompts.length, 12);
          for (const [text, initial] of prompts) {
            assert.equal(initial, '');
            assert.match(text, /可能消耗寻访资源[\s\S]*不授权执行[\s\S]*开启单抽/);
          }
          assert.deepEqual(errors, []);
        """)

    def test_each_new_setting_requires_one_confirmation_and_does_not_grant_execution(self):
        self.check_js(r"""
          answer = () => '开启单抽';
          for (let bits = 0; bits < 128; bits++) {
            if (bits & 4) continue;
            mount({...selections(core, bits), free_gacha:true, untouched:9});
            const before = saves;
            change('free_gacha', true);
            assert.equal(saves, before + 1);
            assert.deepEqual(selectedTask().params, {...selections(core, bits+4), free_gacha:true, untouched:9});
            assert.ok(!$('awardGachaWarning').hidden && !$('awardCancelGacha').disabled);
            assert.match($('awardGachaWarning').textContent, /保存不等于授权.*手动确认.*定时.*远控/);
            change('free_gacha', false);
            assert.ok($('awardGachaWarning').hidden && $('awardCancelGacha').disabled);
            assert.equal($('awardEmptyWarning').hidden, bits !== 0);
            assert.equal(saves, before + 2);
            $('free_gacha').checked = true;
            assert.throws(() => collectTaskForm(), /先确认/);
            assert.equal(selectedTask().params.recruit, false);
          }
          assert.equal(prompts.length, 64);
          assert.deepEqual(errors, []);
          mount();
          $('free_gacha').checked = true;
          assert.equal(confirmAwardChange($('free_gacha')), true);
          assert.equal(collectAwardParams(selectedTask().params).free_gacha, true);
          assert.throws(() => collectAwardParams(selectedTask().params), /先确认/);
        """)

    def test_renaming_or_changing_one_option_preserves_unrelated_conflicts_and_invalid_switches(self):
        self.check_js(r"""
          const original = {recruit:false, free_gacha:true, award:true, daily:false, mining:'false',
            limited_orundum:true, specialaccess:false, monthly_card:true, mail:null, unknown:{keep:1}};
          mount(original);
          $('taskNameInput').value = '只改名称';
          onTaskEditorChange({target:$('taskNameInput')});
          assert.equal(selectedTask().name, '只改名称');
          assert.deepEqual(selectedTask().params, original);
          change('signinevent', true);
          assert.deepEqual(selectedTask().params, {...original, signinevent:true});
          change('monthly_card', true);
          assert.deepEqual(selectedTask().params, {...original, signinevent:true, specialaccess:true, monthly_card:true});
          assert.ok(!$('awardInvalidWarning').hidden && !$('awardCancelGacha').disabled);
          assert.equal(prompts.length + errors.length, 0);
          assert.equal(saves, 3);
          mount({recruit:true, free_gacha:false, mail:'false'});
          change('daily', false);
          assert.deepEqual(selectedTask().params, {recruit:true, free_gacha:false, mail:'false', daily:false});
          assert.ok(!$('awardGachaWarning').hidden);
          assert.equal(prompts.length + errors.length, 0);
        """)

    def test_monthly_exchange_available_stores_manual_only_and_tampered_edits(self):
        self.check_js(r"""
          UI_OPTIONS = {award:{monthly_stores:['green','red']}};
          mount({daily:false, mail:false});
          assert.ok($('yellow_ticket_headhunting_permit').disabled);
          assert.ok(!$('green_ticket_floor2_headhunting_permit').disabled);
          assert.ok(!$('awardEmptyWarning').hidden);
          change('green_ticket_floor2_headhunting_permit',true);
          assert.equal(selectedTask().params.green_ticket_floor1, undefined);
          assert.equal(selectedTask().params.green_ticket_floor2_headhunting_permit,true);
          assert.ok($('awardEmptyWarning').hidden);
          assert.match($('awardSummary').textContent, /月度兑换 1 项/);
          assert.ok(!$('awardClearExchanges').disabled);
          $('red_ticket_module_data_block').checked=true;
          assert.throws(collectTaskForm, /逐项选择/);
          renderEditor();
          change('red_ticket_module_data_block',true);
          assert.equal(selectedTask().params.red_ticket_module_data_block,true);
          click('awardClearExchanges');
          assert.equal(selectedTask().params.red_ticket_module_data_block,false);
          assert.equal(selectedTask().params.green_ticket_floor2_headhunting_permit,false);
          assert.ok(!$('awardEmptyWarning').hidden && $('awardClearExchanges').disabled);
          assert.equal(prompts.length + errors.length, 0);
        """)

    def test_monthly_exchange_warning_and_scoped_clear(self):
        self.check_js(r"""
          const exchange = {green_ticket_floor1:true, green_ticket_floor2_headhunting_permit:true,
            green_ticket_floor2_recruitment_permit:true, yellow_ticket_headhunting_permit:true,
            yellow_ticket_module_data_block:true, red_ticket_module_data_block:'<img src=SECRET>'};
          const rest = {daily:false, mail:true, free_gacha:true, other:123};
          mount({...exchange, ...rest});
          assert.doesNotMatch(html, /SECRET|<img/);
          assert.equal(saves, 0);
          assert.match($('awardInvalidWarning').textContent, /绿票.*黄票.*红票/);
          click('awardCancelGacha');
          assert.equal(selectedTask().params.green_ticket_floor1, true);
          mount({...exchange, ...rest});
          const stale = $('awardClearExchanges');
          locked = true;
          click('awardClearExchanges');
          assert.equal(selectedTask().params.green_ticket_floor1, true);
          locked = false;
          click('awardClearExchanges');
          assert.ok(!$('awardClearExchanges') && $('awardInvalidWarning').hidden);
          assert.deepEqual(selectedTask().params, {...rest, ...Object.fromEntries(Object.keys(exchange).map(k=>[k,false]))});
          mount({green_ticket_floor1:true});
          editAward(stale);
          assert.equal(selectedTask().params.green_ticket_floor1, true);
          click('awardDailyOnly');
          assert.equal(selectedTask().params.green_ticket_floor1, false);
          assert.equal(selectedTask().params.daily, true);
          assert.equal(prompts.length + errors.length, 0);
        """)

    def test_shortcuts_clear_shadow_keys_without_enabling_other_actions(self):
        self.check_js(r"""
          mount({recruit:false, free_gacha:true, award:false, mail:true, enable:false, unknown:17});
          assert.equal($('free_gacha').checked, false);
          assert.ok(!$('awardInvalidWarning').hidden && !$('awardCancelGacha').disabled);
          assert.match($('awardInvalidWarning').textContent, /定时.*取消免费单抽/);
          assert.match($('awardSummary').textContent, /已停用/);
          click('awardCancelGacha');
          assert.equal(saves, 1);
          assert.deepEqual(selectedTask().params, {recruit:false, free_gacha:false, award:false, mail:true, enable:false, unknown:17});
          assert.ok($('awardInvalidWarning').hidden && $('awardCancelGacha').disabled);
          mount({...selections(core, 127), free_gacha:false, enable:false, other:'kept'});
          const stale = $('awardDailyOnly');
          click('awardDailyOnly');
          assert.deepEqual(selectedTask().params, {...selections(core, 1), ...selections(web, 1), enable:false, other:'kept'});
          assert.ok($('awardCancelGacha').disabled);
          assert.equal(saves, 2);
          mount({mail:true, recruit:true});
          editAward(stale);
          locked = true;
          editAward($('awardDailyOnly'));
          locked = false;
          $('awardDailyOnly').dataset.awardAction = 'unknown';
          click('awardDailyOnly');
          $('awardCancelGacha').disabled = true;
          click('awardCancelGacha');
          assert.equal(saves, 2);
          assert.deepEqual(selectedTask().params, {mail:true, recruit:true});
          assert.equal(prompts.length + errors.length, 0);
        """)

    def test_malformed_values_are_not_truthy_not_interpolated_and_never_copied_to_patch(self):
        self.check_js(r"""
          const secret = '<img src=x onerror=SECRET()>';
          for (const raw of [null, [secret], secret, true]) {
            const markup = renderAwardGeneral(raw);
            assert.doesNotMatch(markup, /SECRET|<img|\schecked\b/);
            assert.match(markup, /格式有误/);
          }
          for (const value of [0, 1, null, 'false', 'true', [secret], {toString:secret}, secret]) {
            const p = {recruit:value, free_gacha:true, award:value, daily:true, mail:value, enable:value, other:secret};
            mount(p);
            assert.ok(!$('free_gacha').checked && !$('daily').checked && !$('mail').checked);
            assert.ok(!$('awardEmptyWarning').hidden && !$('awardInvalidWarning').hidden);
            assert.doesNotMatch(html, /SECRET|<img/);
            assert.deepEqual(collectAwardParams(p), {});
            assert.deepEqual(collectAwardParams(), selections(web, 0));
            change('free_gacha', true);
            assert.doesNotMatch(JSON.stringify(prompts), /SECRET|<img/);
            assert.equal(saves, 0);
          }
          mount(Object.create({recruit:true, free_gacha:true, mail:true, award:false}));
          assert.deepEqual(collectAwardParams(), selections(web, 1));
          assert.deepEqual(collectAwardParams(selectedTask().params), {});
          fields = {mail: {checked:true}};
          assert.deepEqual(collectAwardParams({recruit:true}), {mail:true});
          fields.mail.checked = secret;
          assert.throws(() => collectAwardParams(), /开关无效/);
          fields = {};
          assert.deepEqual(collectAwardParams({free_gacha:true}), {});
        """)
