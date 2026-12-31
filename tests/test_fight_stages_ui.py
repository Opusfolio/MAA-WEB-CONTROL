import json
import shutil
import subprocess
import unittest
from pathlib import Path


HARNESS = r"""
const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
const context = vm.createContext({assert, window:{}, document:{}, MaaStorage:{get:()=>null}});
for (const file of ['web/core/state.js', 'web/tasks/index.js', 'web/tasks/fight.js', 'web/views/basement/taskEditor.js']) {
  vm.runInContext(fs.readFileSync(file, 'utf8'), context, {filename:file});
}
vm.runInContext(__TEST__, context);
"""

SETUP = r"""
const elements = {taskIdInput:{}, taskTypeInput:{value:'Fight'}, taskNameInput:{value:'Fight'}, taskStrategyInput:{value:'{}'}};
let locked = false, saves = 0, focus, fields, html, draftHTML;
function isProfileEditingLocked() { return locked; }
function scheduleSave() { saves++; }
function syncProfileEditingControls() {}
document.getElementById = id => elements[id] || null;
document.querySelectorAll = key => key === '[name="paramStagePlan"]' ? fields : [];
elements.taskEditor = {
  set innerHTML(text) {
    html = text;
    delete elements.fightStageDraft;
    fields = fightStageCandidates(selectedTask().params).map(value => ({value}));
  },
  querySelectorAll: () => elements.fightStageDraft ? [...fields, elements.fightStageDraft] : fields,
  querySelector: () => ({focus: () => focus = 'add'})
};
elements.fightStageList = {
  querySelector(key) {
    const row = key.match(/data-stage-row="(\d+)"/);
    if (!row) return {click: () => click(key.match(/data-stage-action="(\w+)"/)[1])};
    return {querySelector: () => ({focus: () => focus = Number(row[1])})};
  },
  insertAdjacentHTML(where, text) {
    assert.equal(where, 'beforeend');
    draftHTML = text;
    elements.fightStageDraft = {
      id:'fightStageDraft', value:'', focus: () => focus = 'draft',
      addEventListener(key, fn) { this[key] = fn; },
      closest: () => ({remove: () => delete elements.fightStageDraft})
    };
  }
};
function mount(params, id = 'fight') {
  const task = {id, type:'Fight', params};
  state.profile = {tasks:[task, {id:'other',type:'Fight',params:{stage_plan:['1-7']}}]};
  elements.taskIdInput.value = id;
  saves = 0;
  renderEditor();
  return task;
}
function click(stageAction, index, extra = {}) {
  const button = {dataset:{stageAction, stageIndex:String(index)}, ...extra};
  onTaskEditorClick({preventDefault(){}, target:{closest: key => key === '[data-stage-action]' ? button : null}});
}
"""


@unittest.skipUnless(shutil.which("node"), "node is not available")
class FightStagesUITest(unittest.TestCase):
    def check_js(self, script):
        result = subprocess.run(
            ["node", "-e", HARNESS.replace("__TEST__", json.dumps(SETUP + script))],
            cwd=Path(__file__).resolve().parents[1], encoding="utf-8", capture_output=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)

    def test_stage_only_save_does_not_collect_unrelated_defaults_or_ignore_other_changes(self):
        self.check_js(r"""
          const task = mount({stage:'1-7',medicine:3,drop:'30011'});
          const stage = {name:'paramStagePlan',value:'1-7'};
          const times = {id:'paramTimes',value:'6'};
          elements.taskEditor.querySelectorAll = () => [stage,times];
          lastTaskForm = taskFormValues();
          stage.value = 'LS-AUTO';
          collectTaskForm();
          assert.deepEqual(task.params,{stage:'LS-AUTO',stage_plan:['LS-AUTO'],medicine:3,drop:'30011'});
          stage.value = 'LS-6';
          times.value = '7';
          assert.equal(collectStageChange(task,taskFormValues()),false);
          times.value = '6';
          stage.value = 'CE-AUTO;1-7';
          assert.throws(() => collectTaskForm(),/一个关卡/);
          assert.equal(task.params.stage,'LS-AUTO');
        """)

    def test_auto_supply_is_explicit_and_survives_core_downgrade(self):
        self.check_js(r"""
          const stages = [{value:'LS-AUTO',label:'经验 · 最高可代理关'}, {value:'LS-6',label:'经验 · LS-6'}];
          setTaskFormOptions({by_client:{Official:{stages,closed_stages:[]}}});
          const task = mount({stage_plan:['LS-AUTO','LS']});
          assert.match(html, /value="LS-AUTO" selected>经验 · 最高可代理关/);
          assert.match(html, /value="LS-6" selected>经验 · LS-6/);
          assert.match(html, /从高到低/);
          assert.deepEqual(collectFightStageValues(task.params, ['LS-AUTO','LS-6']), ['LS-AUTO','LS']);
          setTaskFormOptions({by_client:{Official:{stages:stages.slice(1),closed_stages:[]}}});
          renderEditor();
          assert.match(html, /value="LS-AUTO" selected/);
          assert.match(html, /v6\.24\.0/);
          assert.deepEqual(task.params.stage_plan, ['LS-AUTO','LS']);
          assert.equal(saves, 0);
        """)

    def test_closed_stages_respect_task_filter_and_never_change_stored_candidates(self):
        self.check_js(r"""
          const opened = [{value:'1-7',label:'1-7'}];
          const closed = [{value:'CE-6',label:'龙门币'}, {value:'AP-5',label:'红票'}];
          setTaskFormOptions({by_client:{Official:{stages:opened,closed_stages:closed},
                                         YoStarEN:{stages:opened,closed_stages:[]}}});
          const task = mount({stage_plan:['CE-6','1-7'], hide_unavailable_stage:true});
          assert.match(html, /value="CE-6" selected>龙门币（CE-6，今日未开放）/);
          assert.equal(html.match(/今日未开放/g).length, 1);
          click('add');
          assert.doesNotMatch(draftHTML, /今日未开放/);
          click('cancel');
          task.params.hide_unavailable_stage = false;
          renderEditor();
          assert.equal(html.match(/今日未开放/g).length, 4);
          click('add');
          assert.match(draftHTML, /value="AP-5">红票（AP-5，今日未开放）/);
          assert.equal(stageOptionsList().length, 1);
          state.profile.adb = {client_type:'YoStarEN'};
          renderEditor();
          assert.doesNotMatch(html, /今日未开放|红票/);
          assert.deepEqual(task.params.stage_plan, ['CE-6','1-7']);
          assert.equal(saves, 0);
        """)

    def test_expired_candidates_are_only_reset_after_explicit_confirmation_in_same_task(self):
        self.check_js(r"""
          const options = {stages:[{value:'1-7', label:'1-7'}], expired_stages:['AB-2']};
          setTaskFormOptions({by_client:{Official:options}});
          const saved = {stage:'AB-2', stage_plan:['AB-2','1-7'], weekly_plan:{0:['AB-2']},
                         weekly_schedule:true, stage_reset:'CurrentStage'};
          const task = mount(saved);
          assert.match(html, /AB-2（活动已结束）/);
          assert.match(html, /data-expired-stage="0"/);
          assert.equal(task.params.stage,'AB-2');
          const button = {dataset:{expiredStage:'0'}, isConnected:true};
          window.confirm = message => { assert.match(message, /消耗理智/); return false; };
          resetExpiredFightStage(button);
          assert.equal(saves,0);
          window.confirm = () => {state.selectedTask=1; return true;};
          resetExpiredFightStage(button);
          state.selectedTask=0;
          assert.equal(saves,0);
          window.confirm = () => true;
          resetExpiredFightStage(button);
          assert.deepEqual(task.params, {...saved,stage:'',stage_plan:['','1-7']});
          assert.equal(saves,1);
          assert.doesNotMatch(html, /data-expired-stage/);
          mount({...saved,custom_stage_code:true});
          assert.doesNotMatch(html,/data-expired-stage/);
          resetExpiredFightStage(button);
          assert.equal(saves,0);
          mount(saved);
          state.profile.adb = {client_type:'YoStarEN'};
          renderEditor();
          assert.doesNotMatch(html,/data-expired-stage|活动已结束/);
          resetExpiredFightStage(button);
          assert.equal(saves,0);
        """)

    def test_empty_plan_and_disabled_backups_when_applying_week(self):
        self.check_js(r"""
          const task = mount({stage:'1-7', stage_plan:[], weekly_schedule:true});
          assert.deepEqual(stagePlanOf(task.params), []);
          assert.deepEqual(stagePlanOf({stage_plan:[null]}), []);
          assert.deepEqual(stagePlanOf({stage:'上次'}), ['CurrentStage']);
          assert.doesNotMatch(html, /name="paramStagePlan"/);
          assert.match(html, /计划为空/);
          assert.match(html, /周计划已开启/);
          FIGHT_WEEKDAYS.forEach((_, i) => {
            elements['fightDay'+i] = {checked:false};
            elements['fightWeek'+i] = {value:''};
          });
          const apply = () => {updateFightWeek({dataset:{fightWeek:'apply'}}); return collectFightWeek();};
          elements.fightDay2.checked = true;
          elements.fightWeek2.value = 'IC-9';
          const weekly = collectFightWeek();
          assert.throws(apply, /常规计划为空/);
          assert.deepEqual(collectFightWeek(), weekly);
          task.params.stage_plan = ['', 'CE'];
          task.params.use_alternate_stage = false;
          assert.deepEqual(apply()[0], ['']);
          task.params.use_alternate_stage = true;
          assert.deepEqual(apply()[0], ['', 'CE-6']);
        """)

    def test_new_supply_codes_do_not_reinterpret_legacy_slots_or_copied_week(self):
        self.check_js(r"""
          const codes=['CE','LS','CA','AP','SK'];
          const fixed=['CE-6','LS-6','CA-5','AP-5','SK-5'];
          const auto=codes.map(code=>code+'-AUTO');
          const task=mount({custom_stage_code:true,stage_plan:codes,weekly_schedule:true,
            weekly_plan:{0:codes,1:'@regular'}});
          assert.match(html,/CE → CE-6/);
          assert.deepEqual(fightStageCandidates(task.params),fixed);
          assert.deepEqual(collectFightStageValues(task.params,fixed),codes);
          assert.deepEqual(collectFightStageValues(task.params,codes),auto);
          assert.match(renderFightWeek(task.params,escapeHtmlFallback),/CE-6;LS-6;CA-5;AP-5;SK-5/);
          FIGHT_WEEKDAYS.forEach((_,i)=>{
            elements['fightDay'+i]={checked:true};
            elements['fightWeek'+i]={value: i===0 ? fixed.join(';') : codes.join('；'),readOnly:i===1};
          });
          const week=collectFightWeek(task.params);
          assert.deepEqual(week[0],codes);
          assert.equal(week[1],'@regular');
          assert.deepEqual(week[2],auto);
          elements.fightWeek0.value='CE;LS-6;CA-5;AP-5;SK-5';
          assert.deepEqual(collectFightWeek(task.params)[0],['CE-AUTO',...codes.slice(1)]);
          assert.equal(saves,0);
          click('add'); elements.fightStageDraft.value='SK'; click('confirm');
          assert.deepEqual(task.params.stage_plan,[...codes,'SK-AUTO']);
        """)

    def test_both_fights_reorder_without_losing_dormant_or_legacy_fields(self):
        self.check_js(r"""
          for (const id of ['fight','remaining-sanity']) {
            const other = {use_alternate_stage:false, weekly_schedule:true, weekly_plan:{3:['AP-5']},
              custom_stage_code:true, use_stone:false, stone:3, medicine:2, times:7, legacy:{x:1}};
            const task = mount({...other, stage:'stale', stage_plan:['龙门币','CurrentStage','IC-9']}, id);
            assert.equal((html.match(/name="paramStagePlan"/g) || []).length, 3);
            assert.match(html, /备选已停用/);
            fields[2].value = ' CA ';
            click('first', 2);
            assert.deepEqual(task.params.stage_plan, ['CA-AUTO','龙门币','CurrentStage']);
            assert.equal(focus, 0);
            click('down', 0);
            assert.deepEqual(task.params.stage_plan, ['龙门币','CA-AUTO','CurrentStage']);
            assert.equal(focus, 1);
            click('up', 2);
            assert.deepEqual(task.params.stage_plan, ['龙门币','CurrentStage','CA-AUTO']);
            click('remove', 2);
            assert.equal(focus, 1);
            click('remove', 0);
            assert.deepEqual(task.params, {...other, stage:'CurrentStage', stage_plan:['CurrentStage']});
            assert.deepEqual(state.profile.tasks[1].params, {stage_plan:['1-7']});
            click('remove', 0);
            assert.equal(saves, 5);
            assert.doesNotMatch(html, /data-stage-action="remove"/);
          }
        """)

    def test_locked_invalid_boundary_and_duplicate_actions_do_not_save(self):
        self.check_js(r"""
          for (const alias of ['', 'CurrentStage', '当前', '上次', '当前/上次']) {
            const task = mount({stage_plan:['CE-6',alias]});
            click('fallback');
            assert.equal(focus, 1);
            for (const index of [-1, 2, '', '0.5', '0x0', null, undefined]) click('remove', index);
            click('up', 0); click('first', 0); click('down', 1); click('unknown', 0);
            click('remove', 1, {disabled:true}); click('remove', 1, {isConnected:false});
            locked = true;
            updateStagePlan({dataset:{stageAction:'remove', stageIndex:'1'}});
            click('first', 1);
            locked = false;
            assert.deepEqual(task.params, {stage_plan:['CE-6',alias]});
            assert.equal(saves, 0);
          }
        """)

    def test_invalid_edits_do_not_replace_old_candidates_or_enable_current(self):
        self.check_js(r"""
          const original = {stage_plan:['CE','上次','1-7'], custom_stage_code:true, use_alternate_stage:false};
          const task = mount({...original});
          assert.deepEqual(collectFightStageValues(original, ['AP']), ['AP-AUTO','上次','1-7']);
          assert.throws(() => collectFightStageValues(original, ['CE\n']), /控制字符/);
          fields = [];
          elements.use_alternate_stage = {checked:true};
          collectTaskForm();
          assert.deepEqual(task.params, {...original, use_alternate_stage:true});
          delete elements.use_alternate_stage;
          renderEditor();
          click('add');
          const failures = [];
          showError = error => failures.push(error.message);
          for (const text of ['', '   ', 'A,1', 'B；2', 'C，3', 'D;4', 'A\n', '\tB', 'C\x00']) {
            assert.throws(() => collectFightStageValues(original,[text]), /不能为空|控制字符/);
            elements.fightStageDraft.value = text;
            click('confirm');
          }
          assert.equal(failures.length, 7);
          assert.equal(saves, 0);
          assert.deepEqual(task.params, {...original, use_alternate_stage:true});
        """)

    def test_draft_is_never_a_fallback_until_explicitly_chosen(self):
        self.check_js(r"""
          const task = mount({stage:'stale', stage_plan:[], use_alternate_stage:false});
          click('add');
          assert.equal(focus, 'draft');
          assert.match(draftHTML, /<select/);
          assert.doesNotMatch(draftHTML, /name="paramStagePlan"/);
          click('confirm');
          elements.fightStageDraft.value = '1-7';
          collectTaskForm();
          click('cancel');
          assert.equal(focus, 'add');
          assert.equal(saves, 0);
          assert.deepEqual(task.params, {stage:'stale', stage_plan:[], use_alternate_stage:false});
          click('add');
          elements.fightStageDraft.value = 'CE-6';
          elements.fightStageDraft.keydown({key:'Enter',preventDefault(){}});
          assert.deepEqual(task.params, {stage:'CE-6', stage_plan:['CE-6'], use_alternate_stage:false});
          click('fallback'); click('fallback');
          assert.deepEqual(task.params, {stage:'CE-6', stage_plan:['CE-6',''], use_alternate_stage:false});
          assert.equal(saves, 2);
          const manual = mount({custom_stage_code:true, stage_plan:[]});
          click('add');
          assert.match(draftHTML, /<input/);
          elements.fightStageDraft.value = '  IC-9  ';
          click('confirm');
          assert.deepEqual(manual.params, {custom_stage_code:true, stage:'IC-9', stage_plan:['IC-9']});
          const blank = mount({stage:'ignored', stage_plan:[]});
          click('fallback');
          assert.deepEqual(blank.params, {stage:'', stage_plan:['']});
        """)

    def test_controls_and_conservative_advice_are_safe(self):
        self.check_js(r"""
          const bad = '\"><img src=x onerror=fail()>';
          for (const custom_stage_code of [true, false]) {
            mount({stage_plan:['1-7',bad], custom_stage_code});
            assert.doesNotMatch(html, /<img/);
            assert.match(html, /&lt;img/);
            assert.match(html, /常驻关卡 1-7/);
            assert.match(html, /data-stage-action="first" data-stage-index="0"[^>]*disabled/);
            assert.match(html, /data-stage-action="down" data-stage-index="1"[^>]*disabled/);
            const actions = html.match(/<button[^>]+data-stage-action=[^>]+>/g);
            assert.equal(actions.length, 10);
            for (const action of actions) {
              assert.match(action, /aria-label="[^"]+"/);
              assert.match(action, /title="[^"]+"/);
            }
          }
          assert.match(fightStageAdvice({stage_plan:['当前', 'CE']}), /当前\/上次.*后续候选/);
          assert.doesNotMatch(fightStageAdvice({stage_plan:['DS-6','CE','1-7']}), /后续候选/);
          assert.doesNotMatch(fightStageAdvice({stage_plan:['1-7','CE'], use_alternate_stage:false}), /后续候选/);
        """)
