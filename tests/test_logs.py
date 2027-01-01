from io import BytesIO
import unittest
from zipfile import ZipFile

from app.events import EventBus
from app.logs import MaaLogService, PLACEHOLDER_PNG
from app.diagnostics import build_log_archive
from app.models import TaskDefinition


class MaaLogServiceTest(unittest.TestCase):
    def test_expanded_steps_and_retries_retain_the_original_queue_position(self):
        events = EventBus()
        logs = MaaLogService(events)
        tasks = [TaskDefinition(id="a", type="Award", enabled=False),
                 TaskDefinition(id="b", name="本周芯片", type="DepotMaintain", params={"targets":[{}, {}]}),
                 TaskDefinition(id="c", name="账号数据", type="UserDataUpdate")]
        logs.set_queue(tasks)
        tasks[1].name = "稍后更改"
        for number, key, kind, label in [(1, "b:depot", "Depot", "第 2 项 · 本周芯片"),
                                         (2, "b:fight-1", "Fight", "第 2 项 · 本周芯片"),
                                         (3, "b:fight-1", "Fight", "第 2 项 · 本周芯片"),
                                         (4, "c:operbox", "OperBox", "第 3 项 · 账号数据")]:
            logs.bind_queue_step(number, key, kind)
            item = logs.append("任务出错", chain={"taskid": number, "taskchain": kind})
            self.assertEqual(item.queue_label, label)
            event = events.recent()[-1]
            self.assertEqual(event.detail["item"]["queue_label"], label)
            self.assertEqual(event.detail["item"]["content"], "任务出错")
            self.assertEqual(event.message, "任务出错")
        logs.set_queue()
        self.assertFalse(logs.append("结束", chain={"taskid": 2, "taskchain": "Fight"}).queue_label)
        self.assertIn("本周芯片", str(logs.cards()))
        with ZipFile(BytesIO(build_log_archive(logs.cards(), [], None))) as archive:
            self.assertNotIn("本周芯片", archive.read("web-logs.json").decode())

    def test_no_guessing_from_unknown_malformed_or_ambiguous_ids(self):
        logs = MaaLogService(EventBus())
        logs.set_queue([TaskDefinition(id="dup", type="Fight", name="重复"),
                        TaskDefinition(id="dup", type="Fight", name="另一项"),
                        TaskDefinition(id="safe", type="Fight", name="不可见\u202e")])
        logs.bind_queue_step(1, "safe", "Fight")
        logs.bind_queue_step(2, "dup", "Fight")
        for key, kind in [(True, "Fight"), ("1", "Fight"), (1, "Mall"), (2, "Fight"), (3, "Fight")]:
            self.assertFalse(logs.append("开始", chain={"taskid":key, "taskchain":kind}).queue_label)
        self.assertEqual(logs.append("开始", chain={"taskid":1, "taskchain":"Fight"}).queue_label, "第 3 项")

    def test_split_modes_match_card_state_machine(self):
        events = EventBus()
        logs = MaaLogService(events)

        logs.clear()
        logs.append("first")
        logs.append("second")
        logs.append("third", split_mode="Before")
        logs.append("fourth", split_mode="Both")
        logs.append("fifth")

        cards = logs.cards()
        self.assertEqual([len(card["items"]) for card in cards], [2, 1, 1, 1])
        self.assertEqual(cards[0]["items"][0]["content"], "first")
        self.assertEqual(cards[2]["items"][0]["content"], "fourth")
        self.assertEqual(cards[3]["items"][0]["content"], "fifth")
        self.assertEqual(cards[0]["start_time"], cards[0]["items"][0]["time"])
        self.assertEqual(cards[0]["end_time"], cards[0]["items"][-1]["time"])

    def test_create_new_card_does_not_duplicate_empty_tail(self):
        logs = MaaLogService(EventBus())

        logs.clear()
        logs.append("only", split_mode="Both")
        logs.append("", split_mode="Before")

        cards = logs.cards()
        self.assertEqual(len(cards), 2)
        self.assertEqual([len(card["items"]) for card in cards], [1, 0])
        self.assertTrue(logs.has_last_content_prefix("only"))

    def test_log_item_event_preserves_maa_color_and_raw_detail(self):
        events = EventBus()
        logs = MaaLogService(events)

        logs.clear()
        logs.append(
            "error",
            color_key="ErrorLogBrush",
            weight="Bold",
            split_mode="Both",
            tooltip={"kind": "image"},
            raw={"what": "TaskChainError"},
        )

        item_event = [event for event in events.recent() if event.type == "maa.log.item"][-1]
        self.assertEqual(item_event.level, "error")
        self.assertEqual(item_event.detail["color_key"], "ErrorLogBrush")
        self.assertEqual(item_event.detail["split_mode"], "Both")
        self.assertEqual(item_event.detail["weight"], "Bold")
        self.assertEqual(item_event.detail["tooltip"], {"kind": "image"})
        self.assertEqual(item_event.detail["raw"], {"what": "TaskChainError"})

    def test_placeholder_thumbnail_waits_for_real_capture_before_showing(self):
        logs = MaaLogService(EventBus())
        requested_cards: list[str] = []
        logs.set_thumbnail_callback(requested_cards.append)

        logs.clear()
        logs.append("当前设施: 贸易站 02", thumbnail={"capture": True, "placeholder": True})

        cards = logs.cards()
        self.assertIsNone(cards[0]["thumbnail_id"])
        self.assertEqual(requested_cards, ["current-card-001"])

        logs.attach_real_thumbnail(requested_cards[0], PLACEHOLDER_PNG)

        cards = logs.cards()
        self.assertIsNotNone(cards[0]["thumbnail_id"])
        self.assertIsNotNone(cards[0]["thumbnail_url"])
        self.assertIsNotNone(cards[0]["original_url"])


if __name__ == "__main__":
    unittest.main()
