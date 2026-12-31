"""Native callback fixtures for assignment diagnostics. No game or capture session."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from app.events import EventBus
from app.logs import MaaLogService
from app.maa_adapter import OfficialMaaAdapter


class AssignmentLogTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        bus = EventBus()
        self.logs = MaaLogService(bus)
        self.adapter = OfficialMaaAdapter(Path(temp.name), Path(temp.name), python_dir=None,
                                          events=bus, log_service=self.logs)

    def emit(self, what, **detail):
        events = self.adapter._semantic_callback_events(20003, {"taskchain": "Infrast", "what": what, "details": detail})
        self.assertEqual([e.message for e in events], [what])
        return self.logs.cards()[-1]["items"][-1]

    def recycle(self, data, chain="Infrast"):
        self.adapter._handle_callback(20003, dict(taskid=5, taskchain=chain, what="InfrastRecycleProduct",
                                      subtask="InfrastRewardRecycleProductTask", details=data, path="private"))
        return self.logs.cards()[-1]["items"][-1] if self.logs.card_count else None

    def test_recycle_preserves_popup_order_and_repeats_but_only_public_fields(self):
        row = {"itemId": "30011", "itemName": "源岩", "quantity": 2, "ocr": "private"}
        payload = {"drops": [row, {"itemId": "30012", "quantity": 1}, row], "message": "private"}
        self.assertIsNone(self.recycle(payload, "Fight"))
        self.assertFalse(self.adapter.callback_events)
        item = self.recycle(payload)
        self.assertEqual(item["content"].splitlines(), ["回收站收获（核心识别）", "源岩 × 2", "30012 × 1", "源岩 × 2"])
        self.assertEqual(item["color_key"], "InfoLogBrush")
        self.assertEqual(item["tooltip"]["kind"], "infrast_recycle")
        self.assertIn("按 1 件", item["tooltip"]["hint"])
        self.assertNotIn("private", repr((item, self.adapter.callback_events)))
        self.assertEqual(self.adapter.callback_events[-1].detail["details"]["taskid"], 5)
        self.assertIn("固源岩 × 3", self.recycle({"itemName": "固源岩", "quantity": 3})["content"])

    def test_recycle_never_guesses_bad_counts_or_echoes_malformed_items(self):
        for qty in (False, True, -5, 0, 2.5, "7", None, 2**40):
            item = self.recycle({"drops": [None, {"itemName": "private\n换行"},
                {"itemId": "30012", "itemName": "<private>", "quantity": qty}]})
            self.assertEqual(item["color_key"], "WarningLogBrush")
            self.assertIn("30012 数量待核对", item["content"])
            self.assertIn("部分材料未显示", item["content"])
            self.assertNotIn("private", repr(item))
        for data in (None, {}, {"drops": []}, {"drops": "private"}):
            item = self.recycle(data)
            self.assertIn("没有可核对", item["content"])
            self.assertNotIn("private", repr(item))
        many = self.recycle({"drops": [{"itemId": "30011", "quantity": 1}] * 40})
        self.assertEqual(many["content"].count("30011"), 32)
        self.assertIn("部分材料未显示", many["content"])

    def test_clue_and_dorm_actions_only_after_bound_process_completion(self):
        def send(msg, name, chain="Infrast"):
            self.adapter._handle_callback(msg, dict(taskchain=chain, subtask="ProcessTask", details=dict(task=name)))
        send(20001, "UnlockClues")
        send(20002, "UnlockClues", "Custom")
        self.assertFalse(self.logs.cards())
        send(20002, "UnlockClues")
        send(20002, "UnlockCluesIsFake")
        self.assertEqual(self.logs.cards()[-1]["items"][-1]["color_key"], "WarningLogBrush")
        self.assertIn("点击开启线索交流", repr(self.logs.cards()))
        send(20002, "InfrastDormDoubleConfirmButton")
        self.assertIn("二次确认", self.logs.cards()[-1]["items"][-1]["content"])

    def test_layout_failure_does_not_log_untrusted_detail_or_guess_attempt_count(self):
        base = dict(taskchain="Infrast", subtask="InfrastInfoTask", what="FacilityLayoutRecognitionFailed")
        for value in (3, -1, True, 100, ["private"], None):
            self.adapter._handle_callback(20000, {**base, "details": {"attempts": value, "path": "private"}})
            item = self.logs.cards()[-1]["items"][-1]
            self.assertEqual(item["color_key"], "ErrorLogBrush")
            self.assertIn("基建设施布局识别失败", item["content"])
            self.assertEqual("尝试" in item["content"], value == 3)
            self.assertNotIn("private", repr((item, self.adapter.callback_events)))
        self.adapter._handle_callback(20000, {**base, "taskchain": "Award"})
        self.assertNotIn("布局", self.logs.cards()[-1]["items"][-1]["content"])

    def test_existing_room_and_missing_enter_do_not_confuse_facilities(self):
        room = dict(facility="Mfg", index=0)
        self.emit("EnterFacility", **room)
        self.emit("ProductOfFacility", product="Gold", **room)
        log = self.emit("CustomInfrastRoomKeptUnchanged", reason="candidates_working", **room)
        self.assertEqual(self.logs.card_count, 1)
        self.assertIn("其他设施工作", log["content"])
        self.assertEqual(log["color_key"], "WarningLogBrush")
        self.assertEqual(log["tooltip"]["kind"], "infrast_assignment")
        self.assertIn("重复安排", log["tooltip"]["hint"])
        self.emit("CustomInfrastRoomsNotConfigured", facility="Mfg", index=1)
        self.assertEqual(self.logs.card_count, 2)
        heading, reason = self.logs.cards()[1]["items"]
        self.assertEqual(heading["content"], "当前设施: 制造站 02")
        self.assertEqual(heading["raw"]["what"], "CustomInfrastRoomsNotConfigured")
        self.assertIn("从第 02 间起", reason["content"])
        self.assertEqual(reason["color_key"], "MessageLogBrush")
        self.assertFalse(self.logs.cards()[1]["thumbnail_id"])
        self.emit("CustomInfrastRoomKeptUnchanged", facility="Dorm", index=0, reason="facility_empty")
        empty = self.logs.cards()[-1]["items"]
        self.assertEqual(empty[0]["content"], "当前设施: 宿舍")
        self.assertNotIn("index", empty[0]["tooltip"])
        self.assertIn("所有房间", empty[-1]["content"])

    def test_kept_reasons_and_failed_product_change(self):
        for reason, hint in [("room_no_intent", "未指定换人"), ("candidates_low_mood", "心情"),
                             ("candidates_unavailable", "没有选到"), (["unexpected"], "未识别")]:
            notice = self.emit("CustomInfrastRoomKeptUnchanged", facility="Trade", index=2, reason=reason)
            self.assertIn(hint, notice["content"])
        failure = self.emit("ProductChangeFail", facility="Trade", index=2)
        self.assertEqual(self.logs.card_count, 1)
        self.assertEqual(failure["color_key"], "ErrorLogBrush")
        self.assertIn("订单失败", failure["content"])
        self.logs.clear()
        self.emit("CustomInfrastRoomsNotConfigured", facility="Recycle", index=True)
        self.assertEqual(self.logs.cards()[0]["items"][0]["content"], "当前设施: 回收站")

    def test_training_lists_include_both_reasons_and_ignore_malformed_names(self):
        trainee = self.emit("CustomInfrastTraineeNotFound", facility="Training", index=0,
                            candidates=["甲", "甲", "乙", 14, {"name": "hidden"}, "control\ninjected"])
        self.assertIn("甲、乙", trainee["content"])
        self.assertNotIn("甲、甲", trainee["content"])
        self.assertNotIn("hidden", trainee["content"])
        self.assertNotIn("injected", trainee["content"])
        assistant = self.emit("CustomInfrastAssistantNotFound", facility="Training", index=0,
                              candidates=["未匹配"], working_excluded=["在岗甲"], low_mood_excluded=["疲劳乙"])
        self.assertEqual(assistant["color_key"], "WarningLogBrush")
        self.assertIn("正在工作：在岗甲", assistant["content"])
        self.assertIn("心情不足：疲劳乙", assistant["content"])
        self.assertNotIn("未匹配", assistant["content"])
        fallback = self.emit("CustomInfrastAssistantNotFound", facility="Training", index=0,
                             candidates=["助手"], working_excluded=[], low_mood_excluded=None)
        self.assertIn("助手", fallback["content"])
        self.assertEqual(self.logs.card_count, 1)
        self.assertIn("上班干员", self.emit("CustomInfrastRoomOperators", names=["旧名单"])["content"])

    @unittest.skipUnless(shutil.which("node"), "Node missing")
    def test_tooltip_labels_and_escaping(self):
        script = r"""
        const fs=require("fs"),vm=require("vm"),assert=require("assert/strict");
        const c=vm.createContext({window:{},console});
        for(const name of ["core/storage","core/state","shared/logEvents"])
          vm.runInContext(fs.readFileSync("web/"+name+".js","utf8"),c);
        const tooltip=c.renderTooltipContent({kind:"infrast_assignment",hint:"查看 <img> 心情"});
        assert.match(tooltip,/排班核对/);
        assert.match(tooltip,/建议/);
        assert.match(tooltip,/&lt;img&gt;/);
        assert.ok(!tooltip.includes("<img>"));
        const header=c.renderTooltipContent({kind:"facility",facility:"训练室",index:1});
        assert.match(header,/设施名称/);
        assert.match(header,/房间序号/);
        const recycle=c.renderTooltipContent({kind:"infrast_recycle",hint:"数量 <img>"});
        assert.match(recycle,/回收站收获/);
        assert.match(recycle,/数量说明/);
        assert.match(recycle,/&lt;img&gt;/);
        """
        proc = subprocess.run(["node", "-"], input=script, capture_output=True, encoding="utf-8",
                              cwd=Path(__file__).resolve().parents[1], timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stderr)
