"""Fixture replay for Roguelike display only. No game or screenshot calls."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from app.events import EventBus
from app.logs import MaaLogService
from app.maa_adapter import OfficialMaaAdapter
from app.models import AppendCall


class RogueLogTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.logs = MaaLogService(EventBus())
        self.adapter = OfficialMaaAdapter(Path(temp.name), Path(temp.name), python_dir=None, log_service=self.logs)

    @property
    def items(self):
        return [item for card in self.logs.cards() for item in card["items"]]

    def process(self, task, msg=20001, chain="Roguelike", **extra):
        self.adapter._handle_callback(msg, dict(taskchain=chain, subtask="ProcessTask", details=dict(task=task, **extra)))

    def data(self, what, task_id=1, **values):
        self.adapter._handle_callback(20003, dict(taskid=task_id, taskchain="Roguelike", what=what, details=values))

    def test_nodes_completion_and_abort_are_distinct_and_chain_scoped(self):
        self.process("StartExplore")
        self.process("MissionCompletedFlag", 20002)
        self.process("MissionFailedFlag", chain="Copilot")
        self.process("StartExplore", 20002, chain="Reclamation")
        self.assertEqual(self.items, [])
        self.process("Sami@StartExplore", 20002, exec_times=3)
        for name in ("StageTraderHD","StageSafeHouseCR","StageDreadfulFoe-5","StageFilterTruth"):
            self.process(name)
        self.process("MissionCompletedFlag")
        self.process("AbandonConfirm", 20002)
        self.assertEqual(len(self.items), 7)
        self.assertIn("第 3 次探索", self.items[0]["content"])
        self.assertIn("本场战斗完成", self.items[-2]["content"])
        self.assertIn("已放弃", self.items[-1]["content"])
        self.assertNotIn("通关", repr(self.items))
        self.process("StartExplore", 20002, exec_times=4)
        self.assertEqual(self.logs.card_count, 2)

    async def test_settlement_uses_bound_theme_and_preserves_suspected_ocr_errors(self):
        self.adapter._asst = Mock()
        self.adapter._asst.append_task.side_effect = [1, 2]
        for theme in ("BlackFlow", "Sarkaz"):
            await self.adapter.append_task(AppendCall(task_id="r",type="Roguelike",params={"theme":theme}))
        self.data("RoguelikeSettlement", game_pass=True, difficulty=160, floor=5, step=30, combat=9,
                  emergency=2, boss=1, recruit=10, collection=11, score=0, exp="+13", skill="4/7")
        text = self.items[-1]["content"]
        for part in ("黑流树海结算 · 通关", "疑似 N16（识别值 160）", "层数 5", "步数 30", "作战 9", "紧急 2",
                     "首领 1", "招募 10", "收藏品 11", "得分 0", "经验 +13", "技能点 4/7"):
            self.assertIn(part,text)
        self.data("RoguelikeSettlement", 2, game_pass=False, difficulty=18, score=-1)
        self.assertEqual(self.items[-1]["content"], "萨卡兹结算 · 未通关 · 难度 N18")
        self.data("RoguelikeSettlement", game_pass="false", difficulty=18, score=False, exp="PRIVATE")
        self.assertEqual(self.items[-1]["content"], "黑流树海结算 · 结果待核对 · 难度待核对")
        self.assertEqual(self.logs.card_count, 3)

    def test_investments_distinguish_deposit_total_and_user_limit(self):
        self.data("RoguelikeInvestment", count=0, total=13, deposit=-1)
        self.assertEqual(self.items[-1]["content"], "源石锭投资 · 本次 0 · 累计 13")
        self.data("RoguelikeInvestment", count=3, total=16, deposit=999)
        self.assertIn("存款 999", self.items[-1]["content"])
        self.assertNotIn("停止", self.items[-1]["content"])
        self.data("RoguelikeInvestmentReachFull")
        self.assertIn("存款已满", self.items[-1]["content"])
        self.data("RoguelikeInvestmentReachLimit", limit=16)
        self.assertIn("设定上限（16 次）", self.items[-1]["content"])

    def test_encounter_shows_rule_only_when_applicable(self):
        self.data("RoguelikeEvent", name="旅途")
        self.data("RoguelikeEncounterOptions", options=[None, {"enabled":False,"text":"休息"},
                  {"enabled":True,"text":"出发"},{"enabled":"false"}])
        self.assertIn("2. 不可选 · 休息\n3. 可选 · 出发\n4. 状态未知", self.items[-1]["content"])
        self.data("RoguelikeEventSelected", option_text="出发", used_fallback=False, rule_description="优先前进")
        self.assertIn("选择依据：优先前进", self.items[-1]["content"])
        self.data("RoguelikeEventSelected", option_text="休息", used_fallback=True, rule_description="错误依据")
        self.assertEqual(self.items[-1]["content"],"兜底选择 · 休息")
        self.assertEqual(self.items[-1]["color_key"],"WarningLogBrush")
