"""Fixture replay for Roguelike display only. No game or screenshot calls."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from app.events import EventBus
from app.callback_safety import CallbackBarrier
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

    def test_blackflow_rewards_and_strategy_are_not_a_second_settlement(self):
        self.adapter._has_started = True
        self.adapter._roguelike_themes[1] = "BlackFlow"
        self.adapter._receipts = CallbackBarrier([1])
        self.adapter._handle_callback(10001, dict(taskid=1, taskchain="Roguelike"))
        before = len(self.items)
        self.data("BlackFlowStrategyStarted", profile="start_run_animals")
        self.data("BlackFlowStartRun", status="reward_missed", rewards=["甲", None, "乙"])
        self.data("BlackFlowStartRun", status="reward_unrecognized", rewards=[])
        self.data("BlackFlowStrategyResult", outcome="start_run_prepared",
                  termination_reason="start_run_prepared", succeeded=True)
        items = self.items[before:]
        self.assertEqual(len(items),4)
        self.assertIn("准备局", items[0]["content"])
        self.assertIn("未命中", items[1]["content"])
        self.assertIn("支援页识别：甲、乙", items[1]["content"])
        self.assertEqual(items[2]["color_key"],"ErrorLogBrush")
        self.assertIn("下一局将使用目标难度和分队", items[3]["content"])
        self.assertNotIn("通关", repr(self.items))
        self.data("BlackFlowStrategyResult", outcome="scrap_trade_aborted",
                  termination_reason="scrap_trade_purchase_failed", succeeded=False)
        self.assertEqual(self.items[-1]["color_key"],"WarningLogBrush")
        self.assertIn("购买失败",self.items[-1]["content"])
        self.adapter._handle_callback(20003,dict(what="BlackFlowStartRun", details={"status":"completed"}))
        self.assertEqual(self.items[-1]["color_key"],"SuccessLogBrush")

    def test_cultivation_target_result_and_count_are_distinct(self):
        self.adapter._roguelike_themes[1] = "BlackFlow"
        self.data("BlackFlowStrategyResult", profile="baby_animal_floor3", succeeded=False,
                  outcome="baby_cultivation_target_missed", termination_reason="cultivation_target_not_obtained",
                  next_action="restart_current_run", cultivation_target="swaddled_feathered_serpent",
                  cultivated_animals=3, cultivated_animal_types=["swaddled_cat", "swaddled_dog"])
        item = self.items[-1]
        self.assertIn("培育目标 襁褓羽蛇 · 已培育 3 只 · 种类 襁褓猫、襁褓犬", item["content"])
        self.assertIn("未取得目标动物", item["content"])
        self.assertIn("策略要求重开", item["content"])
        self.assertEqual(item["color_key"], "WarningLogBrush")
        self.data("BlackFlowStrategyResult", profile="baby_animal_floor3", succeeded=True,
                  outcome="baby_cultivation_completed", termination_reason="cultivation_target_obtained",
                  next_action="stop_run", cultivation_target="swaddled_cerberus",
                  cultivated_animal_types=["swaddled_cerberus"])
        self.assertIn("培育目标 襁褓三头犬 · 种类 襁褓三头犬", self.items[-1]["content"])
        self.assertNotIn("已培育", self.items[-1]["content"])
        self.assertNotIn("重开", self.items[-1]["content"])

    def test_unknown_animal_data_cannot_leak_or_change_strategy(self):
        from app.blackflow_logs import public_strategy_result
        for types in (["swaddled_cat", "PRIVATE"], [{}], "PRIVATE", ["swaddled_cat"] * 5):
            values = dict(profile="baby_animal", cultivation_target={"unknown":"PRIVATE"},
                          cultivated_animals=True, cultivated_animal_types=types, succeeded=False)
            self.assertEqual(public_strategy_result({"details":values})["details"],
                             {"profile":"baby_animal", "succeeded":False})
            self.data("BlackFlowStrategyResult", **values)
            self.assertNotIn("培育目标", self.items[-1]["content"])
        self.assertNotIn("PRIVATE", repr((self.items, self.adapter.callback_events)))
        self.data("BlackFlowStrategyResult", profile="ending1", cultivated_animals=0,
                  cultivation_target="swaddled_cat", cultivated_animal_types=["swaddled_cat"])
        self.assertNotIn("培育", self.items[-1]["content"])

    def test_routing_restart_uses_active_chain_without_inferring_a_battle_count(self):
        callback = self.adapter._handle_callback
        batch = self.adapter._receipts = CallbackBarrier([8, 9])
        route = dict(what="RoutingRestart", why="TooManyBattlesAhead", node_cost=31)
        callback(10003, route)
        callback(10001, dict(taskchain="Fight", taskid=8))
        callback(10003, route)
        callback(10002, dict(taskchain="Fight", taskid=8))
        task = dict(taskchain="Roguelike", taskid=9)
        callback(10001, task)
        callback(10003, dict(route, why="unrelated"))
        callback(10003, dict(route, taskchain="Fight"))
        callback(10003, dict(route, taskid=2))
        callback(10003, dict(route, taskid=8))
        self.assertNotIn("重开路线", repr(self.items))
        for value in (31, 2, -1, True, None, 2147483647, ["bad"]):
            callback(10003, dict(route, node_cost=value))
            row = self.items[-1]
            self.assertEqual(row["color_key"], "WarningLogBrush")
            self.assertIn("计划重开路线", row["content"])
            self.assertEqual("路线代价" in row["content"], value in (31, 2))
            self.assertNotIn("场", row["content"])
        self.assertTrue(batch.task_open(9))
        callback(10002, task)
        size = len(self.items)
        callback(10003, route)
        self.assertEqual(len(self.items), size)

    async def test_exhibition_only_notifies_for_bound_entry_once_and_never_ends_game(self):
        self.adapter._asst = Mock()
        self.adapter._asst.append_task.side_effect = [1, 2]
        self.adapter._asst.start.return_value = True
        self.adapter._events = EventBus()
        self.adapter._tools_identity = "profile"
        for name in ("Other", "MiniGame@InteractiveExhibition@Begin"):
            await self.adapter.append_task(AppendCall(task_id=name, type="Custom", params=dict(task_names=[name])))
        await self.adapter.start(wait=False)
        callback = self.adapter._handle_callback
        step = dict(taskchain="Custom", subtask="ProcessTask", details=dict(task="CheckEncounter-Uncollected"))
        for key in (1, 2):
            callback(10001, dict(taskchain="Custom", taskid=key))
            callback(20001, dict(step, taskid=key, details=dict(task="CheckEncounter-Collected")))
            callback(20002, dict(step, taskid=key))
            self.assertNotIn("请返回游戏", repr(self.items))
            callback(20001, dict(step, taskid=key))
            callback(20001, dict(step, taskid=key))
            self.assertTrue(self.adapter._receipts.task_open(key))
            callback(10002, dict(taskchain="Custom", taskid=key))
        events = [e for e in self.adapter._events.recent() if e.type == "maa.tools.exhibition"]
        self.assertEqual([e.detail for e in events], [{"identity":"profile"}])
        self.assertEqual(sum("手动完成战斗" in row["content"] for row in self.items), 1)

    def test_blackflow_plan_keeps_predictions_separate_from_real_moves(self):
        self.data("BlackFlowRoutingDecision", floor=2, movement="walk", node_type="scrap_shop",
                  action_points_before=7, action_points_after=8, safety_margin=-1, exact_cost=2,
                  safe_requirement=8, eligible_candidates=0, total_candidates=4, planned_route_steps=["PRIVATE"])
        item = self.items[-1]
        self.assertIn("第 2 层 · 徒步前往秘境行商 · 行动力 7 → 预计 8 · 安全余量 -1",item["content"])
        self.assertEqual(item["tooltip"],{"kind":"blackflow_route","移动消耗":2,"安全所需行动力":8,"可选数":0,"候选数":4})
        self.assertNotIn("PRIVATE",repr(item))
        self.data("BlackFlowRoutingDecision", movement="rogue_6_scrap_M_01", node_name="节点甲",
                  safety_margin=-536870911, safe_requirement=536870911, exact_cost=True)
        self.assertIn("使用加工品前往节点甲 · 未找到安全路径", self.items[-1]["content"])
        self.assertIsNone(self.items[-1]["tooltip"])
        self.data("BlackFlowRoutingWarning", code="preview_cost_changed")
        self.assertIn("预览消耗发生变化",self.items[-1]["content"])
        self.data("BlackFlowRoutingWarning", code=["private"])
        self.assertEqual(self.items[-1]["color_key"],"WarningLogBrush")

    def test_blackflow_node_aliases_keep_names_and_unknowns_safe(self):
        for code, label in {
            "battle_normal":"作战", "battle_elite":"紧急作战", "battle_boss":"险路恶敌",
            "shop":"普通商店", "incident":"不期而遇", "hide_invisible":"未知的诡秘",
            "hide_battle":"未知的凶戾", "expedition":"先行一步", "duel":"狭路相逢",
            "employ":"应急助力", "light":"羽瞰点", "door":"曲折密道", "portal":"误入奇境",
            "unclassified":"未知节点", "PRIVATE":"未知节点",
        }.items():
            self.data("BlackFlowRoutingDecision", node_type=code, movement="walk")
            self.assertTrue(self.items[-1]["content"].endswith("徒步前往"+label), code)
        self.data("BlackFlowRoutingDecision", node_type="battle_normal",node_name="指定节点")
        self.assertTrue(self.items[-1]["content"].endswith("前往指定节点"))
        self.assertNotIn("PRIVATE",repr(self.items))

    def test_blackflow_termination_details_are_not_completion_receipts(self):
        for reason, detail in {
            "cultivation_result_reported":"收到培育结果", "strategy_terminal_reached":"策略终点",
            "ending2_terminal_completed":"结局二战斗", "ending3_terminal_completed":"结局三战斗",
            "fifth_floor_reached_without_valid_sandtable_payment":"沙盘条件",
            "fifth_floor_reached_without_special_device":"所需藏品",
            "map recovery port is unavailable":"地图恢复接口",
            "BlackFlow perception and task port is not attached":"地图识别与任务接口",
            "preview replanning exceeded the finite candidate limit":"重新规划路线",
        }.items():
            self.data("BlackFlowStrategyResult",termination_reason=reason,succeeded=False,outcome="planning_failed")
            item=self.items[-1]
            self.assertIn(detail,item["content"])
            self.assertIn("未成功",item["content"])
            self.assertEqual(item["color_key"],"WarningLogBrush")
        self.data("BlackFlowStrategyResult",termination_reason="PRIVATE",succeeded=1,outcome="ending3_completed")
        self.assertIn("状态待核对",self.items[-1]["content"])
        self.assertNotIn("PRIVATE",repr(self.items))

    def test_blackflow_milestones_and_inventory_status_are_phase_specific(self):
        self.data("BlackFlowMilestoneChanged",status="inactive",milestone_id="investment_shop")
        self.data("BlackFlowInventoryCleanup",status="unknown")
        self.assertEqual(self.items,[])
        for state, color in (("available","Info"),("missed","Warning"),("impossible","Warning"),("satisfied","Success")):
            self.data("BlackFlowMilestoneChanged",status=state,milestone_id="investment_shop")
            self.assertEqual(self.items[-1]["color_key"],color+"LogBrush")
            self.assertIn("第一层商店投资", self.items[-1]["content"])
        self.data("BlackFlowInventoryCleanup",status="discarded",name="零件甲")
        self.assertIn("已丢弃零件 · 零件甲",self.items[-1]["content"])
        self.data("BlackFlowInventoryCleanup",status="failed")
        self.assertEqual(self.items[-1]["color_key"],"ErrorLogBrush")

    @unittest.skipUnless(shutil.which("node"), "node is not available")
    def test_blackflow_route_tooltip(self):
        script = """
        const fs=require("fs"),vm=require("vm"),assert=require("assert/strict");
        const c=vm.createContext({window:{},console});
        for(const name of ["core/storage","core/state","shared/logEvents"])
          vm.runInContext(fs.readFileSync("web/"+name+".js","utf8"),c);
        const tooltip=c.renderTooltipContent({kind:"blackflow_route","移动消耗":0,"可选数":"<img>"});
        assert.match(tooltip,/黑流路线预估/);
        assert.match(tooltip,/移动消耗.*>0</);
        assert.match(tooltip,/&lt;img&gt;/);
        """
        subprocess.run(["node","-"],input=script,encoding="utf-8",check=True,timeout=15,
                       cwd=Path(__file__).resolve().parents[1])

    def test_sami_reports_previous_to_current_even_when_deepening(self):
        for direction, old, new, message in (
            (1, "", "甲", "获得坍缩范式 · 甲"), ("1", "甲", "乙", "坍缩范式加深 · 甲 → 乙"),
            (-1, "乙", "甲", "坍缩范式减弱 · 乙 → 甲"), ("-1", "甲", "", "坍缩范式消退 · 甲"),
        ):
            self.data("RoguelikeCollapsalParadigms", deepen_or_weaken=direction, prev=old, cur=new)
            self.assertEqual(self.items[-1]["content"],message)
        for direction in (True, 0, "-2", 1.0, None, []):
            self.data("RoguelikeCollapsalParadigms", deepen_or_weaken=direction, prev="甲", cur="乙")
        self.data("RoguelikeCollapsalParadigms", deepen_or_weaken=-1, prev="乙")
        self.assertEqual(len(self.items),4)
        self.data("FoldartalGainOcrNextLevel",foldartal="远见")
        self.assertIn("预见 · 远见",self.items[-1]["content"])

    def test_jie_garden_node_is_distinct_from_target_and_trade_is_an_intent(self):
        self.data("BoskyPassageNode",node_type="Playtime")
        self.assertEqual(self.items[-1]["content"],"界园节点 · 常乐")
        for key, target in (("Ling","令"),("Shu","黍"),("Nian","年")):
            self.data("RoguelikeJieGardenTargetFound",target_subtype=key)
            self.assertEqual(self.items[-1]["content"],"发现目标常乐节点 · "+target)
        self.data("RoguelikeJieGardenTargetFound",target_subtype="other")
        self.assertEqual(self.items[-1]["color_key"],"WarningLogBrush")
        self.data("RoguelikeCoppersExchangeInfo",to_discard="甲 (2,3)",to_pickup="乙")
        self.assertEqual(self.items[-1]["content"],"准备交换通宝 · 甲 (2,3) → 乙")
        self.data("RoguelikeCoppersRecognitionError",recognized_name="丙")
        self.assertEqual(self.items[-1]["color_key"],"ErrorLogBrush")

    def test_collection_completion_is_not_process_start(self):
        self.process("MonthlySquadCompleted")
        self.process("DeepExplorationCompleted")
        self.assertEqual(self.items,[])
        self.data("MonthlySquadCompleted")
        self.data("DeepExplorationCompleted")
        self.assertEqual([i["content"] for i in self.items],["月度小队已全部完成","深入调查已全部完成"])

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
