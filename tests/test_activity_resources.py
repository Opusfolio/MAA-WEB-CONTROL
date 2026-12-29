import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.options import activity_medicine_days, build_ui_options, fight_series_max, stage_availability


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

    def test_closed_stage_choices_follow_game_day_and_exclude_expired_activities(self):
        reset = datetime(2026, 11, 8, 20, tzinfo=timezone.utc)
        expired = {"UtcStartTime": "2026/11/01 00:00:00", "UtcExpireTime": "2026/11/02 00:00:00"}
        event = {"Activity": expired, "Stages": [{"Value": "XX-1"}]}
        data = {"sideStoryStage": {"event": event}}
        self.write("cache/gui/StageActivityV2.json", {"Official": data})
        for instant, expected in [(reset - timedelta(seconds=1), False), (reset, True)]:
            options = build_ui_options(self.root, now_utc=instant)
            for client, values in options["by_client"].items():
                opened = {s["value"] for s in values["stages"]}
                closed = {s["value"] for s in values["closed_stages"]}
                self.assertFalse(closed & opened)
                self.assertNotIn("XX-1", closed | opened)
                calendar = stage_availability(self.root, client, instant)
                self.assertEqual(closed, {v for v, live in calendar.items() if not live} - {"XX-1"})
                if client in ("Official", "Bilibili"):
                    self.assertEqual("CE-6" in closed, expected)
        data["resourceCollection"] = {"UtcStartTime": "2026/11/07 00:00:00", "UtcExpireTime": "2026/11/10 00:00:00"}
        self.write("cache/gui/StageActivityV2.json", {"Official": data})
        self.assertEqual(build_ui_options(self.root, now_utc=reset)["closed_stages"], [])

    def test_expiry_requires_all_windows_to_have_ended_and_no_permanent_alias(self):
        instant = datetime(2026, 11, 8, 20, tzinfo=timezone.utc)
        old = {"UtcStartTime": "2026/11/01 04:00:00", "UtcExpireTime": "2026/11/09 04:00:00", "TimeZone": 8}
        future = {"UtcStartTime": "2026/11/10 04:00:00", "UtcExpireTime": "2026/11/12 04:00:00", "TimeZone": 8}
        groups = {"ended": {"Activity": old, "Stages": [
            {"Value": name} for name in ("AA-1", "BB-2", "CC-3", "DD-4", "CE-6", "1-7")]},
            "rerun": {"Activity": future, "Stages": [{"Value": "BB-2"}, {"Value": "EE-5", "activity": old}]},
            "missing": {"Stages": [{"Value": "CC-3"}]},
            "active": {"Activity": {**old, "UtcExpireTime": "2026/11/12 04:00:00"}, "Stages": [{"Value": "DD-4"}]}}
        self.write("cache/gui/StageActivityV2.json", {"Official": {"sideStoryStage": groups}})
        before = build_ui_options(self.root, now_utc=instant - timedelta(seconds=1))
        self.assertEqual(before["expired_stages"], [])
        by_client = build_ui_options(self.root, now_utc=instant)["by_client"]
        for client in ("Bilibili", "Official"):
            self.assertEqual(by_client[client]["expired_stages"], ["AA-1", "EE-5"])
        self.assertEqual(by_client["YoStarEN"]["expired_stages"], [])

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
