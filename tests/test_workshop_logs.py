"""Local callback replay. No game connection, device or manufacturing task."""
import tempfile
import unittest
from pathlib import Path

from app.events import EventBus
from app.logs import MaaLogService
from app.maa_adapter import OfficialMaaAdapter
from app.workshop_logs import append_workshop_log


class WorkshopLogTest(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        bus = EventBus()
        self.logs = MaaLogService(bus)
        self.adapter = OfficialMaaAdapter(
            core_dir=Path(root.name), user_dir=Path(root.name), python_dir=None, events=bus, log_service=self.logs,
        )

    def send(self, what, **details):
        event, = self.adapter._semantic_callback_events(20003, {
            "taskchain": "Custom", "what": what, "details": details,
        })
        self.assertEqual(event.message, what)
        return self.logs.cards()[-1]["items"][-1]

    def test_recursive_synthesis_and_completion(self):
        self.logs.append("之前的操作")
        self.send("MaterialSynthesisStart")
        self.assertEqual(len(self.logs.cards()), 2)
        material = "聚合凝胶"
        step = self.send("MaterialSynthesisMaterial", material=material, depth=0, count=30, rarity=4)
        self.assertIn("第 1 层配方", step["content"])
        self.assertIn("还需合成 30 个", step["content"])
        ingredient = self.send("MaterialSynthesisIngredient", material=material, ingredient=2)
        self.assertIn("第 2 种原料", ingredient["content"])
        self.assertIn("第 8 层", self.send("MaterialSynthesisMaterial", material="原料", depth=7, count=1)["content"])
        operator = self.send("MaterialSynthesisOperator", material="原料", reason="low_mood")
        self.assertIn("心情不足", operator["content"])
        craft = self.send("MaterialSynthesisCraft", material="原料", count=24)
        self.assertEqual(craft["color_key"], "InfoLogBrush")
        self.assertIn("原料 × 24", craft["content"])
        self.assertIn("返回上级配方", self.send("MaterialSynthesisReturn", material="原料")["content"])
        self.assertEqual(self.send("MaterialSynthesisCompleted")["color_key"], "SuccessLogBrush")
        self.assertEqual(len(self.logs.cards()[1]["items"]), 8)

    def test_stops_do_not_echo_unknown_result_or_claim_completion(self):
        error = self.send("MaterialSynthesisIngredientUnavailable", material="聚合凝胶", ingredient=3)
        self.assertEqual(error["color_key"], "WarningLogBrush")
        self.assertIn("第 3 种", error["content"])
        for result, hint in [
            ("insufficient_resources", "处理上限"), ("operator_unavailable", "心情"),
            ("unsupported", "配方"), ("navigation_failed", "页面"), ("cancelled", "取消"),
            ("private-unknown", "未知"), (["private-unknown"], "未知"),
        ]:
            item = self.send("MaterialSynthesisFailed", result=result)
            self.assertIn(hint, item["content"])
            self.assertNotIn("private", item["content"])
            self.assertEqual(item["color_key"], "ErrorLogBrush")
            self.assertFalse(self.logs.cards()[-1]["thumbnail_id"])

    def test_potential_signal_is_a_detection_not_a_purchase_or_raise_receipt(self):
        self.assertIn("512 位", self.send("AutoRaisePotentialTotal", total=512)["content"])
        for available, hint, color in [(True, "发现", "SuccessLogBrush"), (False, "暂无", "TraceLogBrush")]:
            item = self.send("AutoRaisePotentialProgress", current=4, total=9, has_potential=available)
            self.assertIn("4/9", item["content"])
            self.assertIn(hint, item["content"])
            self.assertNotIn("已提升", item["content"])
            self.assertEqual(item["color_key"], color)

    def test_bad_counts_flags_and_injected_line_breaks(self):
        for what, data in [
            ("AutoRaisePotentialTotal", {"total": 513}), ("AutoRaisePotentialTotal", {"total": True}),
            ("AutoRaisePotentialProgress", {"current": 1, "total": 1, "has_potential": "false"}),
            ("AutoRaisePotentialProgress", {"current": 2, "total": 1, "has_potential": True}),
            ("MaterialSynthesisIngredient", {"ingredient": 0}),
            ("MaterialSynthesisMaterial", {"depth": 8, "count": 1}),
            ("MaterialSynthesisCraft", {"count": 25}),
        ]:
            self.assertEqual(self.send(what, **data)["color_key"], "WarningLogBrush")
        item = self.send("MaterialSynthesisOperator", material="abc\n完成")
        self.assertNotIn("abc", item["content"])

    def test_legacy_and_unrelated_callbacks(self):
        self.assertFalse(append_workshop_log(self.logs, "Other", {}, {}))
        self.assertFalse(append_workshop_log(self.logs, "MaterialSynthesisFuture", {}, {}))
        self.assertFalse(self.logs.cards())
        self.assertIn("材料合成进度", self.send("MaterialSynthesis", count=3)["content"])
