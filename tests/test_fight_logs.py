"""Replay only. A mission-start display must never create a battle settlement."""
import tempfile
import unittest
from pathlib import Path

from app.callback_safety import CallbackBarrier
from app.events import EventBus
from app.logs import MaaLogService
from app.maa_adapter import OfficialMaaAdapter


class FightLogsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.logs = MaaLogService(EventBus())
        self.adapter = OfficialMaaAdapter(Path(temp.name), Path(temp.name), python_dir=None, log_service=self.logs)
        self.push(10001)

    def push(self, msg, task_id=1, chain="Fight", **extra):
        self.adapter._handle_callback(msg, dict(taskid=task_id, taskchain=chain, **extra))

    def data(self, what, **detail):
        self.push(20003, what=what, details=detail)

    def action(self, name, msg=20001, **fields):
        self.push(msg, subtask="ProcessTask", details=dict(task=name), **fields)

    @property
    def items(self):
        return [i for c in self.logs.cards() for i in c["items"]]

    def test_entrance_skip_does_not_end_with_a_green_battle_success(self):
        self.logs.clear()
        self.adapter._receipts = CallbackBarrier([1])
        self.push(10001)
        notice = dict(what="AnnihilationEntryNotFound", subtask="StageNavigationTask", details={"name":"private"})
        self.push(20003, task_id=2, **notice)
        self.push(20003, chain="Recruit", **notice)
        self.push(20003, **notice)
        self.push(10002, details={"current_sanity":0, "max_sanity":135})
        self.push(20003, **notice)
        entries = [(item["content"], item["color_key"]) for item in self.items]
        self.assertEqual(entries[1:], [
            ("未找到剿灭入口，本次跳过，请核对本周进度或入口识别。", "WarningLogBrush"),
            ("理智作战任务链结束，实际次数请以结算回执为准。\n理智: 0/135", "MessageLogBrush"),
        ])

    def test_start_consumes_current_estimate_once_without_multiplying_series_cost(self):
        self.data("SanityBeforeStage", current_sanity=175, max_sanity=135)
        self.data("FightTimes", times_finished=2, series=6, sanity_cost=37)
        self.action("StartButton1")
        self.assertEqual(len(self.items), 1)
        self.action("Fight@StartButton2")
        self.assertEqual(self.logs.card_count, 2)
        self.assertIn("第 3–8 次 · 本批预计消耗 37 理智", self.items[-1]["content"])
        self.assertIn("175/135", self.items[-1]["content"])
        self.action("StartButton2", 20002)
        self.assertEqual(len(self.items), 2)
        self.action("StartButton2")
        self.assertEqual(self.items[-1]["content"], "正在确认作战")

    def test_revised_intent_and_limit_do_not_leak_old_measurements(self):
        self.data("SanityBeforeStage", current_sanity=0, max_sanity=135)
        self.data("FightTimes", times_finished=0, series=10, sanity_cost=60)
        self.data("FightTimes", times_finished=0, series=1, sanity_cost=6)
        self.action("AnnihilationConfirm")
        self.assertIn("第 1 次 · 本批预计消耗 6 理智", self.items[-1]["content"])
        self.assertIn("0/135", self.items[-1]["content"])
        for invalid in ({"finished":True}, {"times_finished":False}, {"series":11}, {"sanity_cost":"6"}):
            self.data("FightTimes", times_finished=1, series=2, sanity_cost=12)
            self.data("FightTimes", **dict({"times_finished":1,"series":2,"sanity_cost":12}, **invalid))
            self.action("StartButton2")
            self.assertNotIn("计划", self.items[-1]["content"])

    def test_consumables_and_expiration_are_scoped_and_missing_days_are_not_inferred(self):
        self.data("SanityBeforeStage", current_sanity=4, max_sanity=135)
        self.data("UseMedicine", count=2, medicines=[dict(use=2,inventory=4,expire_days=-1)])
        self.assertIn("识别库存 4 瓶", self.items[-1]["content"])
        self.assertNotIn("到期", self.items[-1]["content"])
        self.data("UseMedicine", count=1, is_expiring=True, medicines=[dict(use=1,inventory=5,expire_days=2)])
        self.assertIn("2 天内到期", self.items[-1]["content"])
        self.data("UseMedicine", count=1, medicines=[dict(use=2,inventory=4,expire_days=5)])
        self.assertNotIn("识别库存", self.items[-1]["content"])
        self.data("UseMedicine", count=True)
        self.assertEqual(self.items[-1]["color_key"], "WarningLogBrush")
        self.action("StoneConfirm")
        self.action("StoneConfirm", 20002)
        self.action("StartButton2")
        message = self.items[-1]["content"]
        self.assertIn("4 瓶（临期 1 瓶）", message)
        self.assertIn("源石确认 1 次", message)
        self.assertNotIn("4/135", message)
        self.push(10002)
        self.push(10001, task_id=2)
        self.action("StartButton2", task_id=2)
        self.assertEqual(self.items[-1]["content"], "正在确认作战")

    def test_failures_and_boundaries_do_not_trigger_other_chains(self):
        for task in ("AbandonAction", "FightMissionFailedAndStop"):
            self.action(task)
            self.assertEqual(self.items[-1]["color_key"], "ErrorLogBrush")
        count = len(self.items)
        self.action("StartButton2", task_id=2)
        self.action("StartButton2", chain="Copilot")
        self.action("StartButton2", task_id=True)
        self.push(20001, subtask="Other", details={"task":"StoneConfirm"})
        self.assertEqual(len(self.items), count)
        self.push(10004)
        self.action("StartButton2")
        self.assertEqual(len(self.items), count+1)
