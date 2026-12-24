"""Daily Recruit editor only: real JS in a VM, no browser, HTTP or MaaCore."""

import shutil
import subprocess
import unittest
from pathlib import Path


RUNNER = r"""
const fs = require('node:fs'), vm = require('node:vm');
const ctx = vm.createContext({assert: require('node:assert/strict'), Event});
for (const file of ['web/tasks/index.js', 'web/tasks/recruit.js', 'web/views/basement/taskEditor.js']) {
  vm.runInContext(fs.readFileSync(file, 'utf8'), ctx, {filename: file});
}
vm.runInContext(fs.readFileSync(0, 'utf8'), ctx, {filename: 'recruit-form.vm.js'});
"""


FIXTURE = r"""
const state = {profile: {adb: {client_type: 'Official'}, tasks: []}, selectedTask: 0};
let p, fields, buttons, locked = false;
const $ = id => fields[id] ?? null;
const isProfileEditingLocked = () => locked;
const document = {querySelectorAll: selector => buttons.filter(b =>
  selector === `[data-recruit-action="${b.dataset.recruitAction}"]`)};

// Derive control values and disabled state from the actual rendered markup.
function mount(saved, mode = 'advanced') {
  p = saved;
  state.profile.tasks = [{id: 'recruit', type: 'Recruit', params: p}];
  const task = selectedTask();
  const html = mode === 'advanced' ? renderAdvanced(task, escapeHtmlFallback) : renderGeneral(task, escapeHtmlFallback);
  fields = {};
  buttons = [];
  for (const [tag, id] of html.matchAll(/<(?:input|p)\b[^>]*\bid="([^"]+)"[^>]*>/g)) {
    fields[id] = {value: tag.match(/value="([^"]*)"/)?.[1] ?? '', checked: /\schecked\b/.test(tag),
      disabled: /\sdisabled\b/.test(tag), readOnly: /\sreadonly\b/.test(tag), hidden: /\shidden\b/.test(tag),
      dispatchEvent(event) {
        assert.equal(event.type, 'change');
        assert.equal(event.bubbles, true);
        save();
      }};
  }
  for (const [, id, options] of html.matchAll(/<select id="([^"]+)">([\s\S]*?)<\/select>/g)) {
    fields[id] = {value: options.match(/value="([^"]*)" selected/)[1]};
  }
  for (const [tag, action] of html.matchAll(/<button [^>]*data-recruit-action="([^"]+)"[^>]*>/g)) {
    buttons.push({dataset: {recruitAction: action, tag: tag.match(/data-tag="([^"]+)"/)?.[1]},
      pressed: tag.includes('aria-pressed="true"'),
      setAttribute(name, value) { assert.equal(name, 'aria-pressed'); this.pressed = value === 'true'; }});
  }
  return html;
}
function save() {
  p = {...p, ...collectParams('Recruit', p)};
  selectedTask().params = p;
  syncRecruitForm(p);
}
function change(id, value) {
  if (typeof value === 'boolean') $(id).checked = value;
  else $(id).value = String(value);
  save();
}
function button(action, tag) {
  return buttons.find(b => b.dataset.recruitAction === action && b.dataset.tag === tag);
}
"""


@unittest.skipUnless(shutil.which("node"), "node is not available")
class RecruitFormTest(unittest.TestCase):
    def check_js(self, code):
        result = subprocess.run(
            ["node", "-e", RUNNER], input=FIXTURE + code, cwd=Path(__file__).resolve().parents[1],
            capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_general_defaults_warnings_and_legacy_aliases(self):
        self.check_js(r"""
          mount(defaultParams('Recruit'), 'general');
          assert.equal($('paramRecruitTimes').value, '4');
          assert.ok($('recruitZeroWarning').hidden && $('recruitExpediteWarning').hidden);
          const html = mount({}, 'general');
          assert.equal($('paramRecruitTimes').value, '0');
          assert.ok(!$('recruitZeroWarning').hidden);
          assert.match(html, /可能领取已完成/);
          assert.match(html, /expedite_times.*手动确认.*定时.*远程.*手动队列/);
          assert.ok(!$('paramExpediteTimes'));
          mount({times: 5, expedite: true, auto_expedited: false}, 'general');
          assert.equal($('paramRecruitTimes').value, '5');
          assert.ok($('auto_expedited').checked && !$('recruitExpediteWarning').hidden);
          change('auto_expedited', false);
          assert.equal(p.expedite, false);
          assert.equal(p.auto_expedited, false);
          assert.ok($('recruitExpediteWarning').hidden);
          mount({max_times: 0, times: 9, expedite: false, auto_expedited: true, confirm: [1,4], expedite_times: 2}, 'general');
          assert.equal($('paramRecruitTimes').value, '0');
          assert.ok(!$('auto_expedited').checked);
          change('auto_expedited', true);
          change('paramRecruitTimes', 9999);
          assert.deepEqual(p, {max_times:9999, times:9999, expedite:true, auto_expedited:true, confirm:[1,4], expedite_times:2});
          assert.ok($('recruitZeroWarning').hidden && !$('recruitExpediteWarning').hidden);
          for (const v of ['', -1, 10000, 1.5, '1e2']) assert.throws(() => change('paramRecruitTimes', v), /招募次数/);
          assert.equal(p.max_times, 9999);
          mount({expedite:'false'}, 'general');
          assert.equal($('auto_expedited').checked, false);
        """)

    def test_explicit_levels_are_independent_and_six_cannot_be_enabled(self):
        self.check_js(r"""
          mount({confirm:[6, '1', 4], confirm_3:true, confirm_6:false, select:[2,3,5,6]});
          assert.ok($('confirm_6').checked && !$('confirm_6').disabled);
          assert.ok(!$('confirm_3').checked && !$('select_4').checked);
          change('confirm_6', false);
          assert.ok($('confirm_6').disabled && !p.confirm_6);
          assert.deepEqual(p.confirm, [1,4]);
          assert.deepEqual(p.select, [2,3,5,6]);
          change('select_4', true);
          change('confirm_4', false);
          assert.deepEqual(p.confirm, [1]);
          assert.deepEqual(p.select, [2,3,5,6,4]);
          assert.throws(() => change('confirm_6', true), /不能开启/);
          assert.deepEqual(p.confirm, [1]);
          mount({confirm:[], select:[], confirm_6:true, confirm_4:true});
          assert.ok(!$('confirm_6').checked && $('confirm_6').disabled);
          change('confirm_4', true);
          assert.deepEqual(p.confirm, [4]);
          assert.deepEqual(p.select, []);
          assert.match($('recruitLevelWarning').textContent, /不点标签/);
          assert.equal(p.confirm_6, false);
          mount({confirm_6:'false'});
          assert.ok($('confirm_6').disabled && !$('confirm_6').checked);
          mount({confirm_6:true});
          change('confirm_6', false);
          assert.ok(!$('select_6').checked && $('confirm_6').disabled);
        """)

    def test_implicit_select_and_disabled_dependencies_survive_edits(self):
        self.check_js(r"""
          mount({});
          assert.ok(!$('refresh').checked && $('force_refresh').checked && $('force_refresh').disabled);
          assert.ok(!$('confirm_3').checked && !$('confirm_4').checked);
          mount({confirm_3:true, confirm_4:true, refresh:true, force_refresh:true, time3:'07:30',
                 level3_recruitment_permit_reserve:13});
          assert.ok($('select_4').checked && !$('select_3').checked);
          change('refresh', false);
          change('confirm_3', false);
          assert.ok($('force_refresh').disabled && $('force_refresh').checked && p.force_refresh);
          assert.ok($('paramPermitReserve').disabled && $('time3').disabled);
          assert.equal(p.level3_recruitment_permit_reserve, 13);
          mount(p);
          change('confirm_4', false);
          assert.ok(!$('select_4').checked && $('time4').disabled);
          change('confirm_4', true);
          assert.ok($('select_4').checked && !$('time4').disabled);
          change('select_4', false);
          change('select_5', true);
          assert.deepEqual(p.confirm, [4]);
          assert.deepEqual(p.select, [5]);
          change('confirm_3', true);
          change('refresh', true);
          assert.ok(!$('paramPermitReserve').disabled && !$('force_refresh').disabled);
          assert.equal($('paramPermitReserve').value, '13');
          assert.equal($('time3').value, '450');
          assert.throws(() => change('paramPermitReserve', 100000), /保留数量/);
        """)

    def test_minutes_bounds_legacy_time_precedence_and_readonly_levels(self):
        self.check_js(r"""
          const original = {confirm:[3,4], time3:'08:10', time5:'07:30', recruitment_time:{3:120, 4:420, 5:240, 6:500}};
          const html = mount(original);
          assert.match(html, /id="time3"[^>]+min="60" max="540" step="10"/);
          assert.deepEqual([3,4,5,6].map(n => $('time'+n).value), ['490','420','450','500']);
          assert.ok($('time5').readOnly && $('time6').readOnly);
          $('time5').value = '60'; $('time6').value = '60';
          change('time3', 60);
          change('time4', 540);
          assert.equal(p.time3, '01:00');
          assert.equal(p.time4, '09:00');
          assert.equal(p.time5, '07:30');
          assert.equal(p.time6, undefined);
          assert.deepEqual(p.recruitment_time, {3:60, 4:540, 5:240, 6:500});
          assert.equal(original.recruitment_time[3], 120);
          change('time4', 470);
          change('set_time', false);
          assert.ok($('time3').disabled && $('time4').disabled);
          mount(p);
          change('set_time', true);
          assert.ok(!$('time3').disabled && !$('time4').disabled);
          for (const v of ['', 50, 65, 541, 550, 70.5]) assert.throws(() => change('time4', v), /10 分钟/);
          assert.equal(p.time4, '07:50');
        """)

    def test_editor_snapshot_can_undo_implicit_selection_immediately(self):
        self.check_js(r"""
          mount({confirm_4:true});
          let saves = 0;
          const scheduleSave = () => saves++;
          const renderTasks = () => {}, renderStageTips = () => {};
          Object.assign(fields, {
            taskIdInput: {value: 'recruit'}, taskNameInput: {value: '公招'},
            taskTypeInput: {value: 'Recruit'}, taskStrategyInput: {value: '{}'},
            taskEditor: {querySelectorAll: () => Object.values(fields)}
          });
          lastTaskForm = taskFormValues();
          $('confirm_4').checked = false;
          onTaskEditorChange({target: $('confirm_4')});
          assert.equal($('select_4').checked, false);
          $('select_4').checked = true;
          onTaskEditorChange({target: $('select_4')});
          assert.equal(saves, 2);
          assert.deepEqual(selectedTask().params.confirm, []);
          assert.deepEqual(selectedTask().params.select, [4]);
        """)

    def test_localized_picker_substrings_and_preserve_ids(self):
        self.check_js(r"""
          state.profile.adb.client_type = 'YoStarEN';
          setTaskFormOptions({by_client:{
            Official:{recruit:{tags:[{value:'治疗',label:'治疗'}]}},
            YoStarEN:{recruit:{tags:[{value:'支援机械',label:'Robot'}, {value:'高级资深干员',label:'Top Operator'}]}}
          }});
          const html = mount({first_tags:['Operator'], preserve_tags:[], skip_robot:true, server:'CN'});
          assert.doesNotMatch(html, /合成玉|data-tag="治疗"/);
          assert.match(html, /尽量选 3 个.*冲突.*尽量多选高星.*冲突/);
          assert.equal($('paramExtraTags').value, 'Operator');
          assert.equal($('paramPreserveTags').value, '');
          assert.ok(!button('first','高级资深干员') && !button('preserve','Robot'));
          locked = true;
          editRecruit(button('first','Top Operator'));
          assert.equal($('paramExtraTags').value, 'Operator');
          locked = false;
          editRecruit(button('first','Top Operator'));
          assert.ok(button('first','Top Operator').pressed);
          assert.match($('paramExtraTagsWarning').textContent, /重复点击/);
          assert.deepEqual(p.first_tags, ['Operator','Top Operator']);
          assert.equal(p.extra_tags, 'Operator;Top Operator');
          editRecruit(button('first','Top Operator'));
          assert.ok(!button('first','Top Operator').pressed);
          assert.equal($('paramExtraTagsWarning').textContent, '');
          editRecruit(button('preserve','支援机械'));
          assert.deepEqual(p.preserve_tags, ['支援机械']);
          change('paramRecruitStrategy', 2);
          assert.equal(p.extra_tags_mode, 2);
          change('paramExtraTags', ' Top Operator,Robot； Robot ，operator; ');
          assert.equal(p.extra_tags, 'Top Operator;Robot;operator');
          assert.equal($('paramExtraTags').value, p.extra_tags);
          assert.match($('paramExtraTagsWarning').textContent, /大小写/);
          change('paramPreserveTags', '支援机械;支援机械, 自定义');
          assert.deepEqual(p.preserve_tags, ['支援机械','自定义']);
          assert.equal($('paramPreserveTags').value, '支援机械,自定义');
          assert.match($('paramPreserveTagsWarning').textContent, /标准中文/);
          editRecruit(button('clear-first'));
          editRecruit(button('clear-preserve'));
          assert.deepEqual(p.first_tags, []);
          assert.equal(p.extra_tags, '');
          assert.deepEqual(p.preserve_tags, []);
          mount(p);
          assert.equal($('paramPreserveTags').value, '');
          assert.equal($('paramExtraTags').value, '');
        """)

    def test_no_other_server_fallback_manual_entry_and_escaping(self):
        self.check_js(r"""
          state.profile.adb.client_type = 'YoStarJP';
          setTaskFormOptions({by_client:{Official:{recruit:{tags:[{value:'治疗',label:'治疗'}]}}}});
          const html = mount({skip_robot:false, reserve_level_1:true, extra_tags:'', first_tags:['hidden']});
          assert.match(html, /手动填写/);
          assert.ok(!button('first','治疗'));
          assert.equal($('paramPreserveTags').value, '');
          assert.equal($('paramExtraTags').value, '');
          change('paramExtraTags', '治療; 治療,近距離');
          assert.deepEqual(p.first_tags, ['治療','近距離']);
          for (const text of ['a'.repeat(65), 'a\x07b', Array.from({length:65}, (_,i)=>`tag${i}`).join(',')]) {
            assert.throws(() => change('paramExtraTags', text), /64/);
          }
          const bad = '\"><img src=x onerror=bad()>';
          setTaskFormOptions({resource:{default_client:'YoStarJP'},recruit:{tags:[{value:bad,label:bad}]}});
          const escaped = mount({extra_tags:bad, preserve_tags:[bad], penguin_id:bad, yituliu_id:bad});
          assert.match(escaped, /data-tag="&quot;&gt;&lt;img/);
          assert.doesNotMatch(escaped, /<img/);
        """)
