"""Synthetic MaaCore receipts. Never contact the reporting services."""
import json
import tempfile
import unittest
from pathlib import Path

from app.callback_safety import CallbackBarrier
from app.events import EventBus
from app.logs import MaaLogService
from app.maa_adapter import OfficialMaaAdapter


class ReportingTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.bus = EventBus()
        self.logs = MaaLogService(self.bus)
        self.core = OfficialMaaAdapter(Path(temp.name), Path(temp.name), python_dir=None,
                                       events=self.bus, log_service=self.logs)
        self.events = []
        self.bus.add_listener(self.events.append)

    def check_private(self):
        self.assertNotIn("PRIVATE", repr((self.events, self.bus.recent(), self.logs.cards(),
                                          self.core.callback_events)))

    def test_private_messages_never_reach_listeners_or_retained_history(self):
        for service in ("ReportToYituliu", "ReportToPenguinStats", "PRIVATE"):
            data = dict(subtask=service, headers={"authorization": "PRIVATE"}, body="PRIVATE", url="PRIVATE")
            self.core._handle_callback(30000, json.dumps(data).encode())
        self.core._handle_callback(30000, b'{"body":"PRIVATE')
        self.core._handle_callback(20003, {"what": "PenguinId", "details": {"id": "PRIVATE"}})
        self.check_private()
        self.assertFalse(self.core.callback_events)

    def test_skipped_upload_does_not_fail_or_complete_the_fight(self):
        batch = self.core._receipts = CallbackBarrier([3])
        task = dict(taskchain="Fight", taskid=3)
        self.core._handle_callback(10001, task)
        for service, label in (("ReportToYituliu", "一图流"), ("ReportToPenguinStats", "企鹅物流")):
            for why, expected in (("UnknownStage", "关卡"), ("NotThreeStars", "三星"), ("UnknownTimes", "作战次数"),
                                  ("UnknownDropType", "掉落类型"), ("UnknownDrops", "掉落物品"),
                                  ("PRIVATE", "可用原因"), (["PRIVATE"], "可用原因")):
                self.core._handle_callback(20000, dict(task, subtask=service, why=why, extra="PRIVATE",
                                                       details={"stage_code": "PRIVATE"}))
                item = self.logs.cards()[-1]["items"][-1]
                self.assertEqual(item["color_key"], "WarningLogBrush")
                self.assertIn(label + "上报已跳过", item["content"])
                self.assertIn(expected, item["content"])
                self.assertEqual(self.events[-1].level, "warning")
                self.assertEqual(self.events[-1].message, item["content"])
                self.check_private()
        self.assertTrue(batch.task_open(3))
        self.core._handle_callback(10002, task)
        self.core._handle_callback(3, {**task, "finished_tasks": [3]})
        self.assertTrue(batch.task_completed(3))

    def test_drops_and_no_reward_are_distinct_from_skips(self):
        for name, label in (("RecognizeDrops", "掉落识别失败"), ("CheckStageValid", "没有常规奖励")):
            self.core._handle_callback(20000, dict(taskchain="Fight", subtask=name, why="PRIVATE"))
            self.assertEqual(self.events[-1].level, "error")
            self.assertIn(label, self.events[-1].message)
            self.assertEqual(self.logs.cards()[-1]["items"][-1]["color_key"], "ErrorLogBrush")
            self.core._handle_callback(20000, dict(taskchain="Mall", subtask=name, why="PRIVATE"))
            self.assertNotIn(label, self.events[-1].message)
        self.check_private()
