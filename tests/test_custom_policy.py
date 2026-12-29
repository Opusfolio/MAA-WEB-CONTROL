"""Isolated coverage of the v6.23.5 candidate-list contract."""
import shutil
import subprocess
import unittest
from copy import deepcopy
from pathlib import Path

from app.mapper import TaskMappingError, task_to_append_call
from app.models import AppendCall, Profile, TaskDefinition, ToolRequest
from app.run_safety import check_scheduled_profile, risk_reasons
from app.tool_tasks import tool_append_call


def custom(**params):
    return TaskDefinition(id="c", type="Custom", params=params)


class CustomTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node is not available")
    def test_secret_front_stale_settings_and_stage_order(self):
        script = """
        const assert=require("node:assert/strict"), fs=require("node:fs"), vm=require("node:vm");
        const storage={miniGame:"MiniGame@SecretFront",secretEnding:["A"],secretEvent:"旧事件"};
        const context = vm.createContext({assert, window:{}, document:{getElementById:()=>null},
          localStorage:{getItem:k=>k==="maa-web.toolsState"?JSON.stringify(storage):null}});
        for (const file of ['core/storage','core/state','views/tools/index']) {
          vm.runInContext(fs.readFileSync('web/'+file+'.js','utf8'),context);
        }
        vm.runInContext(`
          assert.equal(validSecretFront(),false);
          assert.throws(miniGameTaskName,/重新选择/);
          assert.match(secretFrontProgress(),/失效/);
          TOOLS_STATE.secretEnding="C";
          assert.throws(miniGameTaskName,/重新选择/);
          TOOLS_STATE.secretEvent="诡影迷踪";
          assert.equal(miniGameTaskName(),"MiniGame@SecretFront@Begin@EndingC@诡影迷踪");
          assert.ok(!TOOLS_PERSISTED_FIELDS.includes("secretStats"));
          for(const [stats,goal] of [
            [["","",""],"可选填"],[["1","2",""],"请填全"],[["1e2","0","3"],"请填全"],
            [["0","0","0"],"阶段 1A 还差 物资 20、情报 20、医疗 20"],
            [["45","55","65"],"阶段 2A 还差 物资 15"],[["150","219","250"],"阶段 3B 还差 情报 1"],
            [["350","550","345"],"阶段 4C 还差 医疗 5"],[["350","550","350"],"已达到结局 C"]]) {
              TOOLS_STATE.secretStats=stats;
              assert.ok(secretFrontProgress().includes(goal),secretFrontProgress());
          }
          TOOLS_STATE.secretEnding="constructor";
          assert.throws(miniGameTaskName,/重新选择/);
        `,context);
        """
        subprocess.run(["node", "-e", script], cwd=Path(__file__).resolve().parents[1], check=True, timeout=20)

    def test_secret_front_validates_native_tokens_without_guessing_an_ending(self):
        begin = "MiniGame@SecretFront@Begin"
        for name in [begin] + [begin + "@Ending" + ending + event for ending in "ABCDE"
                              for event in ("", "@支援作战平台", "@游侠", "@诡影迷踪")]:
            request = ToolRequest(tool="custom", params={"task_names": [name]})
            self.assertEqual(tool_append_call(request).params["task_names"], [name])
            self.assertEqual(task_to_append_call(custom(custom_tasks=name)).params["task_names"], [name])
        for name in ("MiniGame@SecretFront", begin + "EndingA", begin + "@EndingF", begin + "@EndingA@",
                     begin + "@EndingB@其他", begin + "@EndingC@游侠@游侠", begin + "@游侠"):
            with self.assertRaisesRegex(TaskMappingError, "隐秘战线"):
                task_to_append_call(custom(task_names=["Other", name]))
            with self.assertRaisesRegex(ValueError, "隐秘战线"):
                tool_append_call(ToolRequest(tool="custom", params={"task_names": [name]}))

    def test_desktop_and_legacy_lists_preserve_candidate_order_and_options(self):
        for key in ("task_names", "custom_tasks"):
            task = custom(**{key: " Foo，Bar；; Foo, Baz ; ", "params": {"opaque": 42}, "sequential": False})
            original = deepcopy(task.params)
            call = task_to_append_call(task)
            self.assertEqual(call.params, {"task_names": ["Foo", "Bar", "Foo", "Baz"],
                                           "params": {"opaque": 42}, "enable": True})
            self.assertEqual(original, task.params)
        task = custom(task_names=["First,Only", "Second;Name"], custom_tasks="Ignored")
        self.assertEqual(task_to_append_call(task).params["task_names"], ["First,Only", "Second;Name"])

    def test_invalid_native_names_cannot_be_coerced_or_run_by_tools(self):
        for names in ([False], [123], ["A", None], [["A"]], ["A", ""], ["A\nB"], ["\x00"], [], 1, {}):
            with self.subTest(names=names):
                with self.assertRaises(TaskMappingError):
                    task_to_append_call(custom(task_names=names, custom_tasks=["Fallback"]))
                with self.assertRaises(ValueError):
                    tool_append_call(ToolRequest(tool="custom", params={"task_names": names}))
        with self.assertRaises(ValueError):
            tool_append_call(ToolRequest(tool="custom", params={"task_names": "Foo,Bar"}))

    def test_incompatible_sequence_never_becomes_a_single_match(self):
        for flag in (True, "false", 0, None):
            task = custom(task_names=["A", "B"], sequential=flag)
            with self.subTest(sequential=flag):
                with self.assertRaisesRegex(TaskMappingError, "sequential"):
                    task_to_append_call(task)
                with self.assertRaisesRegex(ValueError, "sequential"):
                    check_scheduled_profile(Profile(name="demo", tasks=[task]))
                with self.assertRaisesRegex(ValueError, "sequential"):
                    tool_append_call(ToolRequest(tool="custom", params=task.params))
                with self.assertRaisesRegex(ValueError, "sequential"):
                    risk_reasons([AppendCall(task_id="t", type="Custom", params=task.params)])

    def test_later_candidate_still_requires_confirmation_and_blocks_schedule(self):
        task = custom(custom_tasks="Safe，Store@RedTicket")
        self.assertIn("红票商店", str(risk_reasons([task_to_append_call(task)])))
        with self.assertRaisesRegex(ValueError, "商店"):
            check_scheduled_profile(Profile(name="demo", tasks=[task]))

    @unittest.skipUnless(shutil.which("node"), "Node not available")
    def test_editor_uses_only_explicit_names_and_rejects_invalid_json_atomically(self):
        code = r"""
        const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict');
        for (const file of ['index', 'custom']) vm.runInThisContext(fs.readFileSync('web/tasks/'+file+'.js','utf8'));
        const fields = {taskIdInput:{value:'c'}, taskNameInput:{value:'demo'}, taskStrategyInput:{value:'{}'},
                        taskTypeInput:{value:'Custom'}, paramCustomTaskNames:{value:'A，B ;A'}};
        const $ = id => fields[id];
        const task = {id:'c', type:'Custom', enabled:false, params:{custom_tasks:['C'], params:{nested:9}}};
        collectTaskEditor(task);
        assert.deepEqual(task.params,{task_names:['A','B','A'],params:{nested:9}});
        assert.ok(!customCandidateSummary(task.params).includes('nested'));
        const html=renderCustomGeneral({task_names:['</textarea><img src=x>']},escapeHtmlFallback);
        assert.ok(!html.includes('<img'));
        const before=JSON.stringify(task);
        fields.paramCustomTaskNames.value='["A", 2]';
        assert.throws(()=>collectTaskEditor(task));
        delete fields.paramCustomTaskNames;
        for(const value of ['','null','[]','{','{"task_names":["X"],"sequential":true}','{"task_names":[{}]}']){
          fields.taskParamsInput={value};
          assert.throws(()=>collectTaskEditor(task));
          assert.equal(JSON.stringify(task),before);
        }
        fields.taskParamsInput.value='{"task_names":["A;B","C"],"sequential":false}';
        collectTaskEditor(task);
        assert.deepEqual(task.params,{task_names:['A;B','C'],sequential:false});
        assert.equal(task.enabled,false);
        """
        result = subprocess.run(["node", "-"], cwd=Path(__file__).resolve().parents[1], input=code,
                                capture_output=True, encoding="utf-8", timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
