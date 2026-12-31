"""Custom candidate-list compatibility and native v6.24 sequences."""
import json
import shutil
import subprocess
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import AsyncMock, Mock

from app.events import EventBus
from app.mapper import TaskMappingError, task_to_append_call
from app.models import AppendCall, Profile, TaskDefinition, ToolRequest
from app.options import build_ui_options
from app.run_safety import ConfirmationRequired, check_scheduled_profile, risk_reasons
from app.runner import DryRunMaaAdapter, MaaRunnerService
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

    def test_sequence_requires_a_literal_boolean_in_all_paths(self):
        for flag in ("true", "false", 0, 1, None, [], {}):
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
        for mode in (False, True):
            task = custom(custom_tasks="Safe，Store@RedTicket", sequential=mode)
            self.assertIn("红票商店", str(risk_reasons([task_to_append_call(task)])))
            with self.assertRaisesRegex(ValueError, "商店"):
                check_scheduled_profile(Profile(name="demo", tasks=[task]))
            with self.assertRaisesRegex(ValueError, "开始唤醒"):
                risk_reasons([task_to_append_call(custom(task_names=["A", "WebGameUpdate"], sequential=mode))])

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
        setTaskFormOptions({custom:{sequential:true}});
        fields.taskParamsInput.value='{"task_names":["A;B","C","A;B"],"sequential":true,"params":{"extra":1}}';
        collectTaskEditor(task);
        assert.equal(task.params.sequential,true);
        assert.match(customCandidateSummary(task.params),/3\. A;B/);
        fields.taskParamsInput.value='{"sequential":1}';
        assert.throws(()=>collectTaskEditor(task),/sequential/);
        delete fields.taskParamsInput;
        setTaskFormOptions({});
        fields.paramCustomTaskNames={value:'["A;B","D"]'};
        fields.paramCustomMode={value:"sequence"};
        collectTaskEditor(task);
        assert.deepEqual(task.params,{task_names:['A;B','D'],sequential:true,params:{extra:1}});
        assert.match(customCandidateSummary(task.params),/v6\.24\.0/);
        fields.paramCustomMode.value="match";
        collectTaskEditor(task);
        assert.equal(task.params.sequential,false);
        fields.paramCustomMode.value="sequence";
        assert.throws(()=>collectTaskEditor(task),/v6\.24\.0/);
        """
        result = subprocess.run(["node", "-"], cwd=Path(__file__).resolve().parents[1], input=code,
                                capture_output=True, encoding="utf-8", timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)


class SequenceDispatchTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.adapter = DryRunMaaAdapter()
        self.adapter._core_dir = Path(tmp.name)
        self.adapter._asst_cls = Mock()
        self.version = self.adapter._asst_cls.get_version
        self.adapter.append_task = AsyncMock(return_value=202)
        self.runner = MaaRunnerService(self.adapter, EventBus())
        self.task = custom(task_names=["A;B", "C", "A;B"], sequential=True, params={"opaque": 42})
        self.profile = Profile(name="demo", tasks=[self.task])
        self.tool = tool_append_call(ToolRequest(tool="custom", params=self.task.params))

    def test_options_and_preview_require_a_compatible_core(self):
        for version, allowed in (("v6.23.5", False), ("v6.24.0-beta.2", False), ("unknown", False),
                                 ("v6.24.0", True), ("6.25.0+local", True)):
            with self.subTest(version=version):
                self.version.return_value = version
                options = build_ui_options(self.adapter._core_dir, adapter=self.adapter)
                self.assertIs(options["custom"]["sequential"], allowed)
                if allowed:
                    detail = self.runner.preview(self.profile)["rows"][0]["detail"]
                    self.assertIn("按顺序执行 3 项任务", detail)
                    self.assertNotIn("A;B", detail)
                else:
                    with self.assertRaisesRegex(TaskMappingError, "顺序执行"):
                        self.runner.preview(self.profile)
        self.assertFalse(self.adapter.is_connected)

    async def test_old_core_rejects_both_entry_points_before_connecting(self):
        self.version.return_value = "v6.23.5"
        with self.assertRaisesRegex(TaskMappingError, "v6.24.0"):
            await self.runner.run(self.profile)
        with self.assertRaisesRegex(TaskMappingError, "v6.24.0"):
            await self.runner.run_external(self.profile, self.tool)
        self.assertFalse(self.adapter.is_connected)
        self.task.enabled = False
        self.profile.tasks.append(TaskDefinition(id="startup", type="StartUp"))
        await self.runner.run(self.profile)
        self.assertEqual((await self.runner.wait_for_completion()).state, "Completed")
        self.adapter.append_task.assert_awaited_once()

    async def test_version_change_stops_whole_queue_before_first_append(self):
        self.profile.tasks.insert(0, TaskDefinition(id="startup", type="StartUp"))
        self.version.side_effect = lambda: "v6.23.5" if self.adapter.is_connected else "v6.24.0"
        await self.runner.run(self.profile)
        result = await self.runner.wait_for_completion()
        self.assertEqual(result.state, "Failed")
        self.assertIn("顺序执行", result.last_error)
        self.adapter.append_task.assert_not_awaited()

    async def test_cold_tool_with_unreadable_version_cannot_fall_back_to_match(self):
        self.version.return_value = ""
        with self.assertRaisesRegex(TaskMappingError, "顺序执行"):
            await self.runner.run_external(self.profile, self.tool)
        self.adapter.append_task.assert_not_awaited()

    async def test_cold_queue_sends_one_native_sequence_and_preserves_duplicates(self):
        self.version.side_effect = lambda: "v6.24.0" if self.adapter.is_connected else ""
        self.assertIn("连接后将再次检查", str(self.runner.preview(self.profile)["warnings"]))
        self.adapter._asst_cls.load.assert_not_called()
        await self.runner.run(self.profile)
        self.assertEqual((await self.runner.wait_for_completion()).state, "Completed")
        self.adapter.append_task.assert_awaited_once()
        call = self.adapter.append_task.await_args.args[0]
        self.assertEqual(call.type, "Custom")
        self.assertEqual(call.params, {**self.task.params, "enable": True})
        self.assertEqual(self.tool.params, self.task.params)

    async def test_red_modules_require_guarded_shop_resources_and_manual_approval(self):
        name = "Monthly@RedTicket@Store@Begin"
        params = {"task_names": [name]}
        call = tool_append_call(ToolRequest(tool="custom", params=params))
        path = self.adapter._core_dir / "resource/tasks/tasks.json"
        path.parent.mkdir(parents=True)
        choose = "Monthly@RedTicket@Store@ChooseTicketType"
        first = "Monthly@RedTicket@Store@EnterTicketStore@FirstGood"
        guard = "MonthlyRedTicketYellowSelected"
        find, click = "MonthlyRedTicketFindModuleDataBlock", "MonthlyRedTicketClickModuleDataBlock"
        done = "MonthlyRedTicketCompleted"
        resources = {choose: {"next": [guard, first, choose]}, guard: {"next": [choose]},
                     first: {"next": [find]}, find: {"next": [click, done]}, done: {"roi": [1]},
                     click: {"template": "items/mod_unlock_token.png"}}
        path.write_text(json.dumps(resources))
        self.version.return_value = "v6.23.5"
        with self.assertRaisesRegex(TaskMappingError, "v6.24.0"):
            await self.runner.run_external(self.profile, call, confirmation="")
        self.version.return_value = "v6.24.0"
        self.assertTrue(build_ui_options(self.adapter._core_dir, adapter=self.adapter)["custom"]["red_ticket_modules"])
        with self.assertRaisesRegex(ValueError, "票据商店"):
            check_scheduled_profile(Profile(name="demo", tasks=[custom(**params)]))
        with self.assertRaisesRegex(ValueError, "仅允许手动"):
            await self.runner.run_external(self.profile, call, remote=True)
        with self.assertRaises(ConfirmationRequired) as challenge:
            await self.runner.run_external(self.profile, call, confirmation="")
        self.assertRegex(str(challenge.exception), "红票商店.*采购凭证.*模组数据块")
        for unsafe in ({}, {**resources, choose: {"next": [first, guard]}},
                       {**resources, click: {"template": "items/32001.png"}}):
            path.write_text(json.dumps(unsafe))
            with self.assertRaisesRegex(TaskMappingError, "防误购"):
                await self.runner.run_external(self.profile, call, confirmation=challenge.exception.token)
        self.adapter.append_task.assert_not_awaited()
        path.write_text(json.dumps(resources))
        await self.runner.run_external(self.profile, call, confirmation=challenge.exception.token)
        await self.runner.wait_for_completion()
        self.adapter.append_task.assert_awaited_once()
        self.assertEqual(self.adapter.append_task.await_args.args[0].params, params)

    async def test_yellow_store_checks_resources_and_approval_even_after_preview(self):
        permits = "YellowTicket@Store@Begin"
        modules = "YellowTicketModuleDataBlock@Store@Begin"
        self.version.return_value = "v6.24.0"
        root = self.adapter._core_dir
        path = root / "resource/tasks/tasks.json"
        path.parent.mkdir(parents=True)
        target = "MonthlyYellowTicketFindModuleDataBlock"
        entry = "YellowTicketModuleDataBlock@Store@ChooseTicketType"
        both = tool_append_call(ToolRequest(tool="custom", params={"task_names":[permits, modules], "sequential":True}))
        for invalid in ({}, {"Store@Begin":{}}, {entry:{"next":[target]}}, {entry:{"next":target}, target:{"next":["A"]}}):
            path.write_text(json.dumps(invalid))
            self.assertFalse(build_ui_options(root, adapter=self.adapter)["custom"]["yellow_ticket_modules"])
            with self.assertRaisesRegex(TaskMappingError, "独立兑换入口"):
                await self.runner.run_external(self.profile, both, confirmation="")
        path.write_text(json.dumps({entry:{"next":[target]}, target:{"next":["A"]}}))
        self.assertTrue(build_ui_options(root, adapter=self.adapter)["custom"]["yellow_ticket_modules"])
        with self.assertRaisesRegex(ValueError, "票据商店"):
            check_scheduled_profile(Profile(name="demo", tasks=[custom(task_names=[modules])]))
        with self.assertRaisesRegex(ValueError, "仅允许手动"):
            await self.runner.run_external(self.profile, both, remote=True)
        single = tool_append_call(ToolRequest(tool="custom", params={"task_names":[modules]}))
        with self.assertRaises(ConfirmationRequired) as first:
            await self.runner.run_external(self.profile, single, confirmation="")
        self.assertIn("模组数据块", str(first.exception))
        self.assertNotIn("寻访凭证", str(first.exception))
        with self.assertRaises(ConfirmationRequired) as changed:
            await self.runner.run_external(self.profile, both, confirmation=first.exception.token)
        self.assertRegex(str(changed.exception), r"寻访凭证.*258\D+模组数据块.*20")
        path.unlink()
        with self.assertRaisesRegex(TaskMappingError, "独立兑换入口"):
            await self.runner.run_external(self.profile, both, confirmation=changed.exception.token)
        self.assertFalse(self.adapter.is_connected)
        self.adapter.append_task.assert_not_awaited()

    async def test_yellow_permits_still_run_alone_on_legacy_after_confirmation(self):
        self.version.return_value = "v6.23.5"
        params = {"task_names":["YellowTicket@Store@Begin"]}
        single = tool_append_call(ToolRequest(tool="custom", params=params))
        with self.assertRaises(ConfirmationRequired) as first:
            await self.runner.run_external(self.profile, single, confirmation="")
        self.assertIn("寻访凭证", str(first.exception))
        self.assertNotIn("模组数据块", str(first.exception))
        result = await self.runner.run_external(self.profile, single, confirmation=first.exception.token)
        self.assertTrue(result["ok"])
        await self.runner.wait_for_completion()
        self.adapter.append_task.assert_awaited_once()
        self.assertEqual(self.adapter.append_task.await_args.args[0].params, params)
