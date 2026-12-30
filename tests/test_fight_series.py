"""Fixed multiplier estimates and explicit edits in the regular editor, offline."""

import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
HARNESS = r"""
const fs = require('node:fs'), vm = require('node:vm');
const elements = {}, calls = [];
const context = vm.createContext({
  assert:require('node:assert/strict'), window:{}, MaaStorage:{get:()=>null}, elements, calls,
  document:{getElementById:id=>elements[id]||null, querySelectorAll:()=>[]},
  syncProfileEditingControls:()=>calls.push('editor'), renderTasks:()=>calls.push('tasks'),
  scheduleSave:()=>calls.push('save'), isProfileEditingLocked:()=>context.locked,
});
for(const file of ['core/state', 'tasks/index', 'tasks/fight', 'tasks/fightSeries', 'views/basement/taskEditor'])
  vm.runInContext(fs.readFileSync(`web/${file}.js`,'utf8'),context,{filename:file});
vm.runInContext(`
  const task = {type:'Fight', id:'fight', params:{times:11,series:4}};
  state.profile = {adb:{client_type:'Official'},tasks:[task]};
  setTaskFormOptions({fight:{series_max:10}});
  const button = fightSeries => ({dataset:{fightSeries}});
  const edit = action => editFightSeries(button(action));
`,context);
vm.runInContext(fs.readFileSync(0,'utf8'),context,{filename:'check.js'});
"""


@unittest.skipUnless(shutil.which("node"), "node is not available")
class FightSeriesTest(unittest.TestCase):
    def check_js(self, source):
        result = subprocess.run(["node", "-e", HARNESS], input=source, cwd=ROOT, encoding="utf-8",
                                capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)

    def test_estimate_is_read_only_and_down_is_positive_strictly_smaller_and_whole(self):
        self.check_js(r"""
          for(let series=2;series<=10;series++) for(let times=1;times<=31;times++) {
            const html=fightSeriesAdvice(Object.freeze({times,series}));
            const remainder=times%series, lower=times-remainder;
            assert.ok(html.includes(`${Math.floor(times/series)} 整轮`));
            assert.equal(html.includes('data-fight-series="auto"'),remainder>0);
            assert.equal(html.includes('data-fight-series="down"'),remainder>0 && lower>0);
            if(!remainder) assert.doesNotMatch(html,/余 |<button/);
            else {
              assert.ok(html.includes(`余 ${remainder} 次`));
              if(lower) assert.ok(html.includes(`按整轮下调至 ${lower} 次`));
              else assert.match(html,/不足一轮/);
            }
          }
          assert.equal(calls.length,0);
        """)

    def test_unlimited_inactive_invalid_reopen_and_old_resources_have_no_actions(self):
        self.check_js(r"""
          const omit=patch=>{
            task.params={times:11,series:4,...patch};
            const before=JSON.stringify(task);
            assert.equal(fightSeriesAdvice(task.params),'');
            assert.ok(!edit('down') && !edit('auto'));
            assert.equal(JSON.stringify(task),before);
          };
          for(const times of [undefined,null,0,-1,1.2,99999,2147483647,'11',true,Infinity]) omit({times});
          for(const series of [undefined,null,-1,0,1,11,1.5,'4',false,'<img>']) omit({series});
          for(const has_times_limited of [null,false,1,'false']) omit({has_times_limited});
          omit({stage:' SSReopen-IC '});
          omit({stage_plan:['1-7','ssreopen-ab']});
          omit({stage:'AN',custom_annihilation:true,annihilation_stage:'SSReopen-IC'});
          omit({weekly_schedule:true,weekly_plan:{0:['1-7','SSReopen-XZ']},use_alternate_stage:false});
          omit({weekly_schedule:true,weekly_plan:{0:'@regular'},stage_plan:['1-7','SSReopen-XZ']});
          assert.ok(fightSeriesAdvice({times:7,series:3,weekly_schedule:true,weekly_plan:{0:'@regular'},
            stage_plan:['1-7','SSReopen-XZ'],use_alternate_stage:false}));
          assert.ok(fightSeriesAdvice({times:7,series:3,stage_plan:['1-7','SSReopen-IC'],use_alternate_stage:false}));
          state.profile.adb.client_type='txwy'; omit({series:7});
          assert.equal(calls.length,0);
        """)

    def test_explicit_changes_preserve_absent_flags_and_legacy_resource_fields(self):
        self.check_js(r"""
          Object.assign(elements,{
            taskIdInput:{value:'fight'}, taskNameInput:{value:''}, taskTypeInput:{value:'Fight'},
            taskStrategyInput:{value:'{}'}, paramTimes:{value:'11'}, paramSeries:{value:'4'},
            has_times_limited:{checked:true}, paramMedicine:{value:'0'}, use_stone:{checked:false},
            taskEditor:{querySelectorAll:()=>Object.values(elements)}
          });
          const original={...task,params:{times:11,series:4,stone:3,medicine_expire_hours:'72h',drop:'30011',drop_count:3}};
          for(const action of ['down','auto']) {
            task.params={...original.params}; renderEditor(); calls.length=0;
            assert.ok(edit(action)); collectTaskForm();
            assert.deepEqual(task,{...original,params:{...original.params,...(action==='down'?{times:8}:{series:0})}});
            assert.equal(calls.join(','),'editor,tasks,save');
          }
          task.params={times:2,series:4,has_times_limited:true,use_medicine:true,medicine:1};
          calls.length=0;
          assert.ok(!edit('down') && !edit('unknown'));
          assert.ok(!editFightSeries({...button('auto'),isConnected:false}));
          assert.ok(!editFightSeries({...button('auto'),disabled:true}));
          globalThis.locked=true;assert.ok(!edit('auto'));globalThis.locked=false;
          assert.equal(calls.length,0);
          assert.ok(edit('auto'));
          assert.deepEqual(task.params,{times:2,series:0,has_times_limited:true,use_medicine:true,medicine:1});
        """)
