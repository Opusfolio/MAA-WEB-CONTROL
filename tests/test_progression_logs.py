"""Exercise local callback formatting without connecting to a device."""
import tempfile
import unittest
from pathlib import Path

from app.events import EventBus
from app.logs import MaaLogService
from app.maa_adapter import OfficialMaaAdapter


class ProgressionLogTest(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        bus = EventBus()
        self.logs = MaaLogService(bus)
        self.adapter = OfficialMaaAdapter(
            core_dir=Path(root.name), user_dir=Path(root.name), python_dir=None, events=bus, log_service=self.logs,
        )

    def send(self, what="OperProgressDetail", **data):
        event, = self.adapter._semantic_callback_events(20003, {
            "taskchain": "OperProgress", "what": what, "details": data,
        })
        self.assertEqual(event.message, what)
        self.assertEqual(event.detail["details"]["details"], data)
        item = self.logs.cards()[-1]["items"][-1]
        self.assertNotIn("private", str(item))
        return item

    def test_summary_is_per_action_and_does_not_copy_finished_plans(self):
        item = self.send("OperProgressSummary", success=4, failed=1, skipped=2, finished=[{"name": "private"}])
        self.assertIn("成功 4 · 失败 1 · 跳过 2", item["content"])
        self.assertEqual(item["color_key"], "WarningLogBrush")
        zero = self.send("OperProgressSummary", success=0, failed=0, skipped=0)
        self.assertEqual(zero["color_key"], "InfoLogBrush")
        self.assertIn("成功 0", zero["content"])
        for bad in (None, True, -1, 2**31, "private", [], 1.2):
            invalid = self.send("OperProgressSummary", success=1, failed=0, skipped=bad)
            self.assertEqual(invalid["color_key"], "WarningLogBrush")
            self.assertNotIn("成功", invalid["content"])
        self.assertIn("不完整", self.send("OperProgressSummary", finished=[{"name": "private"}])["content"])

    def test_detail_translates_targets_and_distinguishes_training(self):
        base = dict(name="甲", role="Warrior", result="Success")
        for reason, fields, expected in [
            ("Completed", {"elite": 2}, "精英化 2"),
            ("AlreadySatisfied", {"skill_level": 7}, "技能等级 7 · 已满足"),
            ("PrerequisiteTraining", {"skill_mastery": [1, 0, 0]}, "技能 1 专精 1 · 已启动前置专精"),
            ("Completed", {"skill_mastery": [0, 2, 0]}, "技能 2 专精 2 · 已启动训练"),
            ("AlreadySatisfied", {"skill_mastery": [1, 0, 3]}, "技能 1 专精 1、技能 3 专精 3 · 已满足"),
        ]:
            result = self.send(**base, result_detail=reason, **fields)
            self.assertIn("甲（近卫）", result["content"])
            self.assertIn(expected, result["content"])
            self.assertEqual(result["color_key"], "InfoLogBrush")
        skipped = self.send(name="甲", result="Skipped", result_detail="TrainingRoomBusy")
        self.assertIn("训练室被占用", skipped["content"])
        failed = self.send(name="甲", result="Failed", result_detail="ChipNotCraftable", elite=2)
        self.assertIn("无法制造芯片", failed["content"])
        self.assertNotIn("精英化", failed["content"])
        self.assertEqual(failed["color_key"], "ErrorLogBrush")

    def test_bad_callbacks_and_other_chains_do_not_claim_success(self):
        self.adapter._semantic_callback_events(20003, {"taskchain": "Fight", "what": "OperProgressSummary"})
        self.assertEqual(self.logs.card_count, 0)
        for invalid in [{"elite": True}, {"skill_level": 8}, {"skill_mastery": [0, 0, 0]},
                        {"skill_mastery": [True, 2, 3]}, {"skill_mastery": [1]}, {"elite": 2, "skill_level": 7},
                        {"elite": 2, "result_detail": "PrerequisiteTraining"}, {"result_detail": ["private"]}]:
            item = self.send(result="Success", name="private\nfake", role=["private"], **invalid)
            self.assertEqual(item["color_key"], "WarningLogBrush")
            self.assertNotIn("成功", item["content"])
        self.adapter._semantic_callback_events(20003, {"what": "OperProgressDetail", "details": {
            "name": "甲", "result": "Success", "elite": 1}})
        self.assertIn("精英化 1", self.logs.cards()[-1]["items"][-1]["content"])
