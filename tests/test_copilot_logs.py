"""Isolated battle callback fixtures through v6.24.0, with no native handle."""
import asyncio
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from app.callback_safety import CallbackBarrier
from app.events import EventBus
from app.logs import MaaLogService
from app.maa_adapter import OfficialMaaAdapter
from app.models import AppendCall


class CopilotLogTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.bus = EventBus()
        self.logs = MaaLogService(self.bus)
        self.adapter = OfficialMaaAdapter(Path(temp.name), Path(temp.name), python_dir=None,
                                          events=self.bus, log_service=self.logs)

    @property
    def items(self):
        return [i for c in self.logs.cards() for i in c["items"]]

    def emit(self, what, task_id=1, **values):
        self.adapter._handle_callback(20003, {"what": what, "taskchain": "Copilot", "details": values, "taskid": task_id})

    def test_action_stopwatch_uses_milliseconds_and_no_disabled_time(self):
        self.emit("CopilotAction", action="ResetStopwatch", elapsed_time=-1)
        self.emit("CopilotAction", action="Deploy", elapsed_time=0, target="甲")
        self.emit("CopilotAction", action="UseSkill", elapsed_time="1250", doc="说明", doc_color="orange")
        self.emit("CopilotAction", action="SetUnitLocation", elapsed_time=True)
        self.emit("CopilotAction", action="Swipe", elapsed_time="1.5")
        self.emit("CopilotAction", action="UnknownFutureStep", elapsed_time=[], doc={"invalid": 1})
        items = self.items
        self.assertEqual([row["content"] for row in items], [
            "当前步骤：重置全局计时器", "当前步骤：部署（甲） · 计时器 0 ms", "说明",
            "当前步骤：使用技能 · 计时器 1250 ms", "当前步骤：设置单位坐标",
            "当前步骤：滑动", "当前步骤：UnknownFutureStep"])
        self.assertEqual(items[2]["color_key"], "WarningLogBrush")

    def test_native_precheck_parse_failure_is_a_subtask_error(self):
        self.adapter._handle_callback(20000, {"taskchain": "Copilot", "what": "OperboxDataParseFailed"})
        self.assertEqual(len(self.items), 1)
        self.assertIn("重新同步", self.items[0]["content"])
        self.assertEqual(self.items[0]["color_key"], "ErrorLogBrush")

    async def test_setup_failure_from_native_thread_reaches_log_and_event_once_before_start(self):
        self.adapter._loop = asyncio.get_running_loop()
        for kind, values, expected in [
            ("UserAdditionalOperInvalid", {"name": "阿米娅（近卫）"}, "追加干员「阿米娅（近卫）」"),
            ("CopilotStageNotSupported", {"stage_name": "level_main_01-07"}, "关卡「level_main_01-07」"),
            ("CopilotFileReadError", {}, "读取或解析作业"),
            ("OperboxDataParseFailed", {}, "重新同步"),
        ]:
            event = {"taskchain": "Copilot", "subtask": "CopilotTask", "taskid": 0, "what": kind, "details": values}
            await asyncio.to_thread(self.adapter._handle_callback, 20000, json.dumps(event).encode())
            await asyncio.sleep(0)
            self.assertEqual(self.adapter.callback_events[-1].detail["details"], event)
            self.assertIn(expected, self.items[-1]["content"])
            self.assertEqual(self.items[-1]["color_key"], "ErrorLogBrush")
            self.assertEqual(self.bus.recent()[-1].message, self.items[-1]["content"])
        self.assertEqual(len(self.items), 4)
        self.assertEqual([e.type for e in self.bus.recent() if e.type.startswith("maa.sub_task.")],
                         ["maa.sub_task.error"] * 4)
        self.assertFalse(self.adapter._queued_ids)

    def test_bad_stage_or_name_never_exposes_a_path_or_unrelated_fields(self):
        heard = []
        self.bus.add_listener(heard.append)
        for bad in ["/PRIVATE/filename.json", "https://PRIVATE", "PRIVATE\n1", "PRIVATE\u202e", "<PRIVATE>",
                    {"name": "PRIVATE"}, "PRIVATE"*10, None]:
            for kind in ("CopilotStageNotSupported", "UserAdditionalOperInvalid", "CopilotFileReadError",
                         "OperboxDataParseFailed"):
                self.adapter._handle_callback(20000, {"taskchain": "Copilot", "what": kind, "why": "PRIVATE",
                    "details": {"name": bad, "stage_name": bad, "filename": "PRIVATE", "error": "PRIVATE"}})
                self.assertEqual(self.adapter.callback_events[-1].detail["details"]["details"], {})
                self.assertNotIn("「」", self.items[-1]["content"])
        self.assertNotIn("PRIVATE", repr((heard, self.bus.recent(), self.adapter.callback_events, self.logs.cards())))

    def test_setup_error_respects_chain_subtask_event_type_and_callback_barrier(self):
        data = {"taskchain": "Copilot", "taskid": 42, "subtask": "asst::CopilotTask",
                "what": "UserAdditionalOperInvalid", "details": {"name": "甲"}}
        self.adapter._receipts = CallbackBarrier([42])
        for taskid in (41, False, "42", None):
            self.adapter._handle_callback(20000, {**data, "taskid": taskid})
        self.assertFalse(self.bus.recent())
        for override in ({"taskchain": "Fight"}, {"subtask": "AnotherTask"}, {"what": []}):
            self.adapter._handle_callback(20000, {**data, **override})
        self.adapter._handle_callback(20003, data)
        self.assertNotIn("追加干员", repr(self.items))
        self.adapter._handle_callback(20000, data)
        self.assertIn("追加干员「甲」", self.items[-1]["content"])
        self.assertFalse(self.adapter.task_completed(42))

    def test_precheck_labels_hide_parent_directories_and_distinguish_proposals(self):
        self.emit("CopilotPrecheckFile", nav_name="1-7", filename=r"C:\PRIVATE\第一份.json")
        self.emit("CopilotListLoadTaskFileSuccess", stage_name="1-7", file_name="/PRIVATE/列表.json?PRIVATE")
        self.assertNotIn("PRIVATE", repr((self.bus.recent(), self.adapter.callback_events, self.logs.cards())))
        self.assertIn("预检作业 · 1-7 · 第一份.json", self.items[0]["content"])
        self.assertIn("作业解析成功 · 1-7 · 列表.json", self.items[1]["content"])
        self.emit("BattleFormationOperboxMatched", matched_groups=[
            {"group_name": "输出", "oper_name": "甲"}, None, {"group_name": "空"}])
        self.emit("BattleFormationOperbox1Unmatched", group_name="防守", may_borrow_oper="乙")
        self.assertIn("输出 → 甲", self.items[2]["content"])
        self.assertIn("建议借用 乙", self.items[3]["content"])
        self.assertEqual(self.items[3]["color_key"], "WarningLogBrush")
        self.emit("BattleFormationOperbox1Unmatched", group_name="无建议")
        self.emit("BattleFormationOperboxMatched", matched_groups=None)
        self.assertEqual(len(self.items), 4)

    async def test_ignore_setting_is_per_task_and_never_waives_elite(self):
        self.adapter._asst = Mock()
        self.adapter._asst.append_task.side_effect = [1, 2]
        for flag in (True, False):
            await self.adapter.append_task(AppendCall(task_id="cp", type="Copilot", params={"ignore_requirements": flag}))
        for task, kind in ((1,"level"),(2,"module"),(1,"elite"),(1,"skill_level")):
            self.emit("BattleFormationOperUnavailable", task, oper_name="甲", requirement_type=kind)
        self.assertEqual([i["color_key"] for i in self.items],
                         ["WarningLogBrush", "ErrorLogBrush", "ErrorLogBrush", "WarningLogBrush"])

    def test_operator_missing_separates_candidates_and_does_not_claim_ownership(self):
        event = {"taskchain": "Copilot", "subtask": "class asst::BattleFormationTask", "why": "OperatorMissing",
                 "details": {"opers": {"前排": [{"name": "甲", "reason": "Missing"},
                                              {"name": "乙", "reason": "Unavailable"}],
                                       "后排": [{"name": "丙", "reason": "Unchecked"}]}}}
        self.adapter._handle_callback(20000, event)
        self.assertEqual(len(self.items), 1)
        self.assertEqual(self.items[0]["color_key"], "ErrorLogBrush")
        message = self.items[0]["content"]
        for text in ["前排 → 甲（未匹配） / 乙（条件不满足）", "后排 → 丙（未检查）", "单个助战无法"]:
            self.assertIn(text, message)
        self.assertNotIn("未拥有", message)
        self.adapter._handle_callback(20000, {**event, "details": {"opers": []}})
        self.assertIn("任务出错", self.items[-1]["content"])
        self.adapter._handle_callback(20000, {**event, "subtask": "Other"})
        self.assertNotIn("自动编队缺员", self.items[-1]["content"])

    @unittest.skipUnless(shutil.which("node"), "node is not available")
    def test_doc_color_is_only_applied_to_the_description_and_is_revalidated(self):
        self.emit("CopilotAction", doc="<img>", doc_color="#ab09FF", action="Output")
        self.emit("CopilotAction", doc="注释", doc_color="hidden other", action="Click")
        self.assertEqual(self.items[2]["color_key"], "MessageLogBrush")
        script = "const window={}, assert=require('node:assert/strict');\n"
        script += Path("web/shared/logCards.js").read_text(encoding="utf-8")
        script += "\nconst items=" + json.dumps(self.items) + ";\n"
        script += """
        const doc=renderLogItem(items[0]);
        assert.ok(doc.includes('style="color:#ab09FF"') && doc.includes('&lt;img&gt;') && !doc.includes('<img>'));
        assert.ok(!renderLogItem(items[1]).includes('color:'));
        items[0].raw.doc_color='#abc123;display:none';
        assert.ok(!renderLogItem(items[0]).includes('display:none'));
        """
        subprocess.run(["node", "-e", script], check=True, timeout=20)
