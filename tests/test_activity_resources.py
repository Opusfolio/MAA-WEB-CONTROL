import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.options import activity_medicine_days, fight_series_max, stage_availability


class ActivityResourceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def write(self, path, data):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data), encoding="utf-8")

    def test_series_stack_and_missing_or_corrupt_resources(self):
        clients = ("Official", "Bilibili", "YoStarEN", "YoStarJP", "YoStarKR", "txwy")
        for client in clients:
            self.assertEqual(fight_series_max(self.root, client), 6)
        self.write("resource/tasks/tasks.json", {})
        self.assertEqual(fight_series_max(self.root, "Official"), 6)
        self.write("resource/tasks/tasks.json", {"FightSeries-List-Multiply": {}})
        for client in clients:
            self.assertEqual(fight_series_max(self.root, client), 6 if client == "txwy" else 10)
        self.write("cache/resource/global/YoStarKR/resource/tasks.json", {"FightSeries-OldMethodFlag": {}})
        self.assertEqual(fight_series_max(self.root, "YoStarKR"), 6)
        self.assertEqual(fight_series_max(self.root, "YoStarJP"), 10)
        self.write("cache/resource/tasks.json", {"FightSeries-OldMethodFlag": {}})
        for client in clients:
            self.assertEqual(fight_series_max(self.root, client), 6)
        (self.root / "cache/resource/tasks.json").write_bytes(b"\xff")
        self.assertEqual(fight_series_max(self.root, "Official"), 6)

    def test_only_effective_tasks_table_can_unlock_ten_runs(self):
        marker = "FightSeries-List-Multiply"
        self.write("resource/tasks.json", {marker: {}})
        self.assertEqual(fight_series_max(self.root, "Official"), 10)
        for table in [{}, {marker: None}, {marker: []}, {marker: {}, "FightSeries-OldMethodFlag": {}}]:
            self.write("resource/tasks/tasks.json", table)
            self.assertEqual(fight_series_max(self.root, "Official"), 6)

    def test_all_six_clients_reset_on_their_own_monday_at_four(self):
        for client, offset in [("Official", 8), ("Bilibili", 8), ("YoStarJP", 9), ("YoStarKR", 9),
                               ("txwy", 8), ("YoStarEN", -7)]:
            region = "Official" if client == "Bilibili" else client
            local = timezone(timedelta(hours=offset))
            monday = datetime(2026, 11, 9, 4, tzinfo=local)
            activity = {"UtcStartTime": "2026/11/07 04:00:00", "UtcExpireTime": "2026/11/10 04:00:00", "TimeZone": offset}
            data = {"sideStoryStage": {"act": {"Activity": activity}}}
            self.write("cache/gui/StageActivityV2.json", {region: data})
            for delta, days, ce_open in [(-1, 1, True), (0, 7, False)]:
                now = monday + timedelta(seconds=delta)
                with self.subTest(client=client, at=now):
                    self.assertEqual(activity_medicine_days(self.root, client, now), days)
                    self.assertEqual(stage_availability(self.root, client, now.astimezone(timezone.utc))["CE-6"], ce_open)

    def test_strict_48_hour_boundary_and_client_week(self):
        # Sunday 20:00 UTC = Monday 04:00 CN; still Sunday on EN.
        reset = datetime(2026, 11, 8, 20, tzinfo=timezone.utc)
        end = reset + timedelta(hours=24)
        self.assertEqual(activity_medicine_days(self.root, "Official", reset), 0)
        activity = {"UtcStartTime": "2026/11/07 00:00:00", "UtcExpireTime": "2026/11/10 04:00:00", "TimeZone": 8}
        data = {"sideStoryStage": {"event": {"Activity": activity}}}
        self.write("cache/gui/StageActivityV2.json", {"Official": data, "YoStarEN": data})
        for instant, days in [(end - timedelta(hours=48), 0), (reset - timedelta(seconds=1), 1),
                              (reset, 7), (end, 0), (end + timedelta(days=1), 0)]:
            self.assertEqual(activity_medicine_days(self.root, "Bilibili", instant), days)
        self.assertEqual(activity_medicine_days(self.root, "YoStarEN", reset), 1)
        self.assertEqual(activity_medicine_days(self.root, "txwy", reset), 0)
