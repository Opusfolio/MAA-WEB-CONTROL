import json
import shutil
import subprocess
import unittest
from pathlib import Path


HARNESS = r"""
const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
const elements = {};
const context = vm.createContext({
  assert, elements, console, window: {}, MaaStorage: { get: () => null },
  document: { getElementById: id => elements[id] || null, querySelectorAll: () => [] },
  isProfileEditingLocked: () => false, scheduleSave: () => {}, renderTasks: () => {}, renderStageTips: () => {}
});
for (const file of ['web/core/state.js', 'web/tasks/index.js', 'web/tasks/fight.js', 'web/views/basement/taskEditor.js']) {
  vm.runInContext(fs.readFileSync(file, 'utf8'), context, { filename: file });
}
vm.runInContext(`
  const task = {id:'fight', type:'Fight', params:{}};
  state.profile = { adb:{client_type:'Official'}, tasks:[task] };
  Object.assign(elements, {
    taskIdInput:{value:'fight'}, taskNameInput:{value:'理智作战'}, taskTypeInput:{value:'Fight'}, taskStrategyInput:{value:'{}'}
  });
  const target = (id, count) => ({querySelector: key => ({value:String(key==='[data-drop-id]' ? id : count), focus(){}})});
  const materials = [{value:'', label:'不选择'}, {value:'30011',label:'源岩'}, {value:'30062',label:'固源岩'}];
  setTaskFormOptions({drops:materials});
`, context);
vm.runInContext(__TEST__, context);
"""


@unittest.skipUnless(shutil.which("node"), "node is not available")
class FrontendFightTest(unittest.TestCase):
    def check_js(self, script):
        result = subprocess.run(
            ["node", "-e", HARNESS.replace("__TEST__", json.dumps(script))],
            cwd=Path(__file__).resolve().parents[1], encoding="utf-8", capture_output=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)

    def test_legacy_materials_and_multi_target_editing(self):
        self.check_js(r"""
          assert.deepEqual(fightDropEntries({drop:'源岩',drop_quantity:5}), [['30011',5]]);
          assert.deepEqual(fightDropEntries({drop:[{name:'源岩',count:7},{name:'30062',quantity:2}]}), [['30011',7],['30062',2]]);
          assert.deepEqual(fightDropEntries({drops:{},drop:'源岩',drop_count:1}), []);
          const html = renderFightGeneral({drops:{30011:4,30062:3}}, escapeHtml);
          assert.match(html, /id="paramUseDrops" type="checkbox" checked/);
          assert.match(html, /任一材料达到目标即停止/);
          assert.match(html, /data-drop-action="add"/);
          assert.equal((html.match(/data-drop-action="remove"/g) || []).length, 2);
          assert.match(html, /value="30011" selected>源岩/);
          assert.match(html, /value="30062" selected>固源岩/);

          task.params = {use_drops:true, drop:'源岩', drop_count:4, drop_quantity:4, weekly_plan:{0:['1-7']}};
          const rows = [target('30011',4)];
          elements.paramUseDrops = {checked:true};
          elements.fightDrops = {
            querySelectorAll: () => rows,
            get childElementCount(){return rows.length}, get lastElementChild(){return rows.at(-1)},
            insertAdjacentHTML(position, html){assert.equal(position,'beforeend'); assert.match(html,/data-drop-row/); rows.push(target('',1))}
          };
          const click = action => onTaskEditorClick({target:{closest: selector => selector==='[data-drop-action]' ? {
            dataset:{dropAction:action}, closest: () => ({remove: () => rows.shift()})
          } : null}});
          click('add');
          assert.equal(rows.length, 2);
          rows[1] = target('30062',3);
          collectTaskForm();
          assert.deepEqual(task.params, {use_drops:true, drops:{30011:4,30062:3}, weekly_plan:{0:['1-7']}});
          elements.paramUseDrops.checked = false;
          collectTaskForm();
          assert.equal(task.params.use_drops,false);
          assert.deepEqual(task.params.drops,{30011:4,30062:3});
          click('remove');
          assert.deepEqual(task.params.drops,{30062:3});
          click('remove');
          assert.deepEqual(task.params.drops,{});
          delete elements.fightDrops;
          delete elements.paramUseDrops;
          task.params.drops = {30011:17};
          collectTaskForm();
          assert.deepEqual(task.params.drops,{30011:17});
        """)

    def test_material_validation_and_legacy_offline_fallback(self):
        self.check_js(r"""
          let rows = [];
          elements.fightDrops = {querySelectorAll: () => rows};
          for (const count of [0,-1,'',1.1,'bad',1000000]) {
            rows = [target('30011',count)];
            assert.throws(()=>collectFightParams(), /材料数量/);
          }
          rows = [target('30011',999999),target('30011',1)];
          assert.throws(()=>collectFightParams(), /重复/);
          rows = Array.from({length:101}, (_,n)=>target(30000+n,1));
          assert.throws(()=>collectFightParams(), /最多指定 100/);
          rows.pop();
          assert.equal(Object.keys(collectFightParams().drops).length,100);

          setTaskFormOptions(null);
          task.params = {drop:'源岩', drop_count:5};
          rows = [target('源岩',5)];
          collectTaskForm();
          assert.deepEqual(task.params,{drop:'源岩',drop_count:5});
          rows = [target('bad',7)];
          assert.throws(()=>collectFightParams(), /数字 ID/);
          rows = [target('30011',999999)];
          assert.deepEqual(collectFightParams().drops,{30011:999999});
          const hostile = renderFightGeneral({drop:'"><script>',drop_count:'"><script>'},escapeHtml);
          assert.ok(!hostile.includes('<script>'));
        """)

    def test_series_obeys_only_current_client_capability(self):
        self.check_js(r"""
          const options = () => [...seriesOptions(0, escapeHtml).matchAll(/value="(-?\d+)"/g)].map(m=>Number(m[1]));
          const old = [0,6,5,4,3,2,1,-1];
          assert.deepEqual(options(), old);
          for (const value of [1000, -1, 6.1, '10', null, true]) {
            setTaskFormOptions({fight:{series_max:value}});
            assert.deepEqual(options(),old);
          }
          setTaskFormOptions({fight:{series_max:10}});
          assert.deepEqual(options(), [0,10,9,8,7,6,5,4,3,2,1,-1]);
          elements.paramSeries = {value:'10'};
          assert.equal(collectFightParams().series,10);
          setTaskFormOptions({by_client:{Official:{fight:{series_max:10}}, txwy:{fight:{series_max:10}}}});
          for (const client of ['txwy', 'YoStarEN']) {
            state.profile.adb.client_type = client;
            assert.deepEqual(options(),old);
            assert.match(seriesOptions(10,escapeHtml), /disabled selected>请重新选择/);
            for (const value of ['10', '7', '-2', '1.5','1e0','','abc']) {
              elements.paramSeries.value = value;
              assert.throws(()=>collectFightParams(),/代理倍率/);
            }
            task.params = {series:10};
            elements.paramSeries.value = '';
            collectTaskForm();
            assert.equal(task.params.series,10);
            for (const n of [-1,0,1,6]) {
              elements.paramSeries.value = String(n);
              assert.equal(collectFightParams().series,n);
            }
          }
        """)

    def test_hidden_series_preserved_and_incompatible_series_repairable(self):
        self.check_js(r"""
          task.params = {series:4, hide_series:true};
          assert.doesNotMatch(renderFightGeneral(task.params, escapeHtml), /id="paramSeries"/);
          elements.paramTimes = {value:'9'};
          collectTaskForm();
          assert.equal(task.params.series, 4);
          assert.equal(task.params.hide_series, true);
          task.params.series = 10;
          const form = renderFightGeneral(task.params, escapeHtml);
          assert.match(form, /id="paramSeries"/);
          assert.match(form, /id="fightSeriesWarning"/);
          setTaskFormOptions({fight:{series_max:10}});
          assert.doesNotMatch(renderFightGeneral(task.params, escapeHtml), /id="paramSeries"/);
        """)

    def test_remaining_links_only_use_stable_remaining_roles_and_escape_names(self):
        self.check_js(r"""
          const links = () => renderRemainingSanity(escapeHtml);
          task.name = '剩余理智';
          assert.match(links(), /新增剩余理智任务/);
          const first = {id:'remaining-sanity',type:'Fight',name:'<img>自定义',enabled:true};
          state.profile.tasks.push(first, {...first,id:'copy-remaining-'+'b'.repeat(32),enabled:false});
          assert.match(links(), /打开第 2 项 · &lt;img&gt;自定义（已启用）/);
          assert.match(links(), /打开第 3 项.*停用/);
          assert.doesNotMatch(links(), /<img|新增/);
          state.selectedTask = 1;
          assert.doesNotMatch(links(), /data-remaining-id/);
        """)

    def test_grandet_reads_and_updates_core_and_web_fields(self):
        self.check_js(r"""
          for (const params of [{DrGrandet:true}, {dr_grandet:true}, {DrGrandet:true, dr_grandet:false}]) {
            task.params = params;
            assert.match(renderFightAdvanced(params,escapeHtml), /id="dr_grandet"[^>]* checked/);
            elements.dr_grandet = {checked:false};
            collectTaskForm();
            for (const key of ['dr_grandet','DrGrandet']) {
              assert.equal(Object.hasOwn(task.params,key), Object.hasOwn(params,key));
              if (Object.hasOwn(params,key)) assert.equal(task.params[key],false);
            }
            assert.equal(task.params.use_stone, undefined);
          }
          assert.doesNotMatch(renderFightAdvanced({DrGrandet:false,dr_grandet:true}, escapeHtml),
                              /id="dr_grandet"[^>]* checked/);
        """)

    def test_weekly_candidates_are_per_task_and_use_game_days(self):
        self.check_js(r"""
          const other = {type:'Fight',params:{weekly_schedule:true,weekly_plan:{1:['1-7']}}};
          state.profile.tasks.push(other);
          task.params = {stage_plan:['CE-6','1-7'],use_alternate_stage:true};
          elements.weekly_schedule = {checked:true};
          FIGHT_WEEKDAYS.forEach((_,i)=>{
            elements['fightWeek'+i] = {value:'',dataset:{fightStages:String(i)}};
            elements['fightDay'+i] = {checked:false,dataset:{fightDay:String(i)}};
          });
          elements.fightDay0.checked = true;
          onTaskEditorChange({target:elements.fightDay0});
          assert.deepEqual(task.params.weekly_plan[0],['CE-6','1-7']);
          assert.deepEqual(task.params.weekly_plan[2],[]);
          elements.fightWeek6.value = ' 当前/上次；AP-5; 1-7 ';
          onTaskEditorChange({target:elements.fightWeek6});
          assert.deepEqual(task.params.weekly_plan[6],['','AP-5','1-7']);
          assert.equal(elements.fightDay6.checked,true);
          assert.match(renderFightAdvanced(task.params,escapeHtml),/当前\/上次;AP-5;1-7/);
          elements.fightDay0.checked = false;
          elements.weekly_schedule.checked = false;
          collectTaskForm();
          assert.deepEqual(task.params.weekly_plan[0],[]);
          assert.deepEqual(task.params.weekly_plan[6],['','AP-5','1-7']);
          assert.equal(task.params.weekly_schedule,false);
          updateFightWeek({dataset:{fightWeek:'apply'}});
          assert.ok(Object.values(collectFightWeek()).every(row=>row.join(';')==='CE-6;1-7'));
          assert.deepEqual(other.params.weekly_plan,{1:['1-7']});
          assert.deepEqual(task.params.stage_plan,['CE-6','1-7']);
        """)

    def test_linked_weekday_and_freeze_never_implicitly_enable_week_or_replace_other_days(self):
        self.check_js(r"""
          task.params = {stage_plan:['CE-6','1-7'],weekly_plan:{0:['R8-11'],2:['1-7']},weekly_schedule:false};
          FIGHT_WEEKDAYS.forEach((_,i)=>{
            elements['fightWeek'+i] = {value:fightWeekText(task.params.weekly_plan[i]),readOnly:false};
            elements['fightDay'+i] = {checked:i===0||i===2};
            elements['fightFollow'+i] = {setAttribute(){}};
          });
          const follow = {dataset:{fightWeek:'follow',weekday:'0'}};
          window.confirm=()=>false;
          assert.equal(updateFightWeek(follow),false);
          assert.deepEqual(collectFightWeek()[0],['R8-11']);
          window.confirm=()=>true;
          updateFightWeek(follow);
          task.params.weekly_plan = collectFightWeek();
          assert.equal(task.params.weekly_plan[0],'@regular');
          assert.equal(task.params.weekly_schedule,false);
          assert.match(fightStageAdvice({...task.params,weekly_schedule:true}),/周一跟随常规/);
          task.params.use_alternate_stage=false;
          syncFightWeek(task.params);
          assert.equal(elements.fightWeek0.value,'CE-6');
          assert.equal(elements.fightWeek0.readOnly,true);
          window.confirm=()=>false;
          assert.equal(updateFightWeek({dataset:{fightWeek:'apply'}}),false);
          assert.equal(collectFightWeek()[0],'@regular');
          updateFightWeek(follow);
          assert.deepEqual(collectFightWeek()[0],['CE-6']);
          assert.deepEqual(collectFightWeek()[2],['1-7']);
          task.params.stage_plan=[];
          window.confirm=()=>true;
          updateFightWeek(follow);
          assert.equal(collectFightWeek()[0],'@regular');
          assert.match(renderFightWeek({...task.params,weekly_plan:collectFightWeek()},escapeHtml),/常规为空，跳过/);
          assert.throws(()=>fightStageInputValue('@regular'));
        """)

    def test_activity_hint_uses_selected_server_and_validates_read_only_calendar(self):
        self.check_js(r"""
          const windowInfo = {name:'活动<img>',checked_at:'2026-11-09 04:00:00',expires_at:'2026-11-10 04:00:00',
            remaining_days:1,medicine_days:7};
          setTaskFormOptions({by_client:{Official:{activity_expiry:windowInfo},YoStarEN:{activity_expiry:null}}});
          const html = renderFightAdvanced({},escapeHtml);
          assert.match(html,/活动&lt;img&gt;/);
          assert.match(html,/开启活动临期药后期限为 7 天/);
          assert.doesNotMatch(html,/<img>|id="use_activity_expire"[^>]* checked/);
          assert.match(activityExpiryText({...windowInfo,medicine_days:0,remaining_days:2}),/至少 48 小时/);
          for(const bad of [{medicine_days:8},{remaining_days:-1},{remaining_days:2},{checked_at:'invalid'}])
            assert.equal(activityExpiryText({...windowInfo,...bad}),"");
          state.profile.adb.client_type='YoStarEN';
          assert.match(activityExpiryHint(escapeHtml),/未列出/);
          state.profile.adb.client_type='YoStarJP';
          assert.doesNotMatch(activityExpiryHint(escapeHtml),/活动&lt;img&gt;|未列出/);
          const node={};
          refreshActivityExpiry({querySelector:()=>node},{activity_expiry:windowInfo});
          assert.equal(node.hidden,false);
          assert.match(node.textContent,/活动<img>/);
          assert.deepEqual(task.params,{});
        """)

    def test_expiring_activity_and_reopen_warning(self):
        self.check_js(r"""
          elements.use_activity_expire = {checked:true};
          elements.use_expiring_medicine = {checked:false};
          assert.deepEqual(collectFightParams(),{use_activity_expire:true,use_expiring_medicine:false});
          const imported = {medicine_expire_days:3};
          assert.match(renderFightAdvanced(imported,escapeHtml), /value="72h" selected/);
          elements.use_expiring_medicine.checked = true;
          elements.paramMedicineExpireHours = {value:'24h'};
          assert.equal(collectFightParams(imported).medicine_expire_days,1);
          const advanced = renderFightAdvanced({use_activity_expire:true, weekly_schedule:true, weekly_plan:{0:['SSReopen-IC']}},escapeHtml);
          assert.match(advanced, /id="use_activity_expire" type="checkbox" checked/);
          assert.match(advanced, /活动结束前 48 小时/);
          assert.match(advanced, /无固定关数上限/);
          assert.match(advanced, /04:00/);
          assert.match(fightReopenNote({stage:'SSReopen-AB1'}), /格式有误/);
          assert.equal(fightReopenNote({stage:'1-7'}),'');
          const note = renderFightGeneral({stage:'SSReopen-ic'},escapeHtml);
          for (const text of ['无固定关数上限','不受普通指定次数限制','TilePack','12 关','用尽理智','理智药、源石']) assert.ok(note.includes(text));
        """)
