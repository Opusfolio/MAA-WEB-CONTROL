import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from app.inventory import activity_inventory_presets, inventory_context
from app.options import activity_medicine_days, build_ui_options, fight_series_max, orundum_rate, stage_availability


class ActivityResourceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def write(self, path, data):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data), encoding="utf-8")

    def test_stage_overrides_and_orundum_tips_follow_the_same_calendar(self):
        now = datetime(2026, 11, 9, 1, tzinfo=timezone.utc)
        window = {"UtcStartTime":"2026/11/07 04:00:00", "UtcExpireTime":"2026/11/10 04:00:00", "StageName":"活动"}
        closed = {**window, "UtcExpireTime":"2026/11/08 04:00:00"}
        stages = [{"Value":"A-1", "Drop":"30011", "Activity":closed},
                  {"Value":"A-2", "Drop":"30011", "OrundumEfficiency":" 1.2500e-1 "},
                  {"Value":"A-3", "orundumEfficiency":2.5},
                  {"Value":"A-4", "Drop":"30011", "orundumEfficiency":0}]
        group = {"activity":window, "stages":stages}
        extra = {"Activity":closed,"Stages":[{"Value":"B-1", "Drop":"30011","activity":window}]}
        self.write("cache/gui/StageActivityV2.json", {"Official":{"sideStoryStage":{"A":group,"B":extra}}})
        self.write("resource/item_index.json", {"30011":{"name":"源岩","sortId":1}})
        options = build_ui_options(self.root, now_utc=now)
        tips = options["stage_tips"]["text"]
        self.assertNotIn("A-1:", tips)
        self.assertIn("A-2: 0.125 合成玉/理智", tips)
        self.assertIn("A-3: 2.5 合成玉/理智", tips)
        self.assertIn("A-4: 源岩", tips)
        self.assertIn("B-1: 源岩", tips)
        self.assertEqual(tips.count("[活动]"), 1)
        self.assertIn("A-4", [s["value"] for s in options["stages"]])
        presets = activity_inventory_presets(self.root,"Official",now_utc=now)["presets"]
        self.assertEqual([row["stage"] for row in presets[0]["targets"]], ["A-4"])

    def test_full_resource_collection_includes_chip_stages_but_does_not_change_weekday_reminders(self):
        now = datetime(2026, 11, 9, 1, tzinfo=timezone.utc)
        event = {"UtcStartTime":"2026/11/08 02:00:00", "UtcExpireTime":"2026/11/09 02:00:00"}
        self.write("cache/gui/StageActivityV2.json", {"Official":{"resourceCollection":event}})
        during = build_ui_options(self.root, now_utc=now)["stage_tips"]["text"]
        after = build_ui_options(self.root, now_utc=now+timedelta(hours=1))["stage_tips"]["text"]
        for line in ("PR-D-1/2", "CA-5", "CE-6"):
            self.assertIn(line, during)
            self.assertNotIn(line, after)
        self.assertIn("周一", during)
        self.assertNotIn("周日", during)

    def test_stage_minimum_and_rate_bounds_do_not_claim_a_material(self):
        valid = {"UtcStartTime":"2026/11/08 02:00:00", "UtcExpireTime":"2026/11/10 02:00:00"}
        group = {"Activity":valid, "minimumRequired":"6.24.0", "Stages":[
            {"Value":"EX-1", "Drop":"30011"}, {"Value":"EX-2","MinimumRequired":"v6.23.5","Drop":"30011"},
            {"Value":"EX-3","MinimumRequired":"???","Drop":"30011"}]}
        self.write("cache/gui/StageActivityV2.json", {"Official":{"sideStoryStage":{"event":group}}})
        with patch("app.maa_versions.read_core_version",return_value="v6.23.5"):
            tips = build_ui_options(self.root,adapter=object(),now_utc=datetime(2026,11,9,tzinfo=timezone.utc))["stage_tips"]["text"]
        self.assertIn("EX-1: 需要 MaaCore 6.24.0", tips)
        self.assertIn("EX-2: 30011", tips)
        self.assertIn("EX-3: 最低核心版本格式无效", tips)
        self.write("resource/item_index.json", {"30011":{"name":"源岩"}})
        for version, expected in (("", []), ("6.23.5", ["EX-2"]), ("v6.24.0", ["EX-1","EX-2"])):
            result = activity_inventory_presets(self.root, "Official", core_version=version,
                                                now_utc=datetime(2026,11,9,tzinfo=timezone.utc))
            self.assertEqual([t["stage"] for p in result["presets"] for t in p["targets"]], expected)
            self.assertEqual(result["version_skipped"], 3-len(expected))
        for value in (True, "NaN", -1, {}, "1e999999999", "1e-999999999", "1.2.3", "+3"):
            self.assertIsNone(orundum_rate({"OrundumEfficiency":value}))
        self.assertEqual(orundum_rate({"OrundumEfficiency":10.00}),"10")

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

    def test_expiry_hint_shares_first_active_window_and_server_clock_with_both_tasks(self):
        now = datetime(2026, 11, 8, 20, tzinfo=timezone.utc)
        first = {"UtcStartTime":"2026/11/07 04:00:00", "UtcExpireTime":"2026/11/11 04:00:00",
                 "TimeZone":8, "StageName":"首项"}
        other = {**first, "UtcExpireTime":"2026/11/10 04:00:00", "StageName":"更早结束"}
        data = {"sideStoryStage": {"missing": {}, "first": {"activity":first}, "other": {"Activity":other}}}
        self.write("cache/gui/StageActivityV2.json", {"Official":data, "YoStarEN":data})
        clients = build_ui_options(self.root, now_utc=now)["by_client"]
        info = clients["Bilibili"]["activity_expiry"]
        self.assertEqual(info, {"name":"首项", "remaining_days":2, "medicine_days":0,
                                "checked_at":"2026-11-09 04:00:00", "expires_at":"2026-11-11 04:00:00"})
        self.assertEqual(clients["YoStarEN"]["activity_expiry"]["expires_at"], "2026-11-10 13:00:00")
        self.assertIsNone(clients["YoStarJP"]["activity_expiry"])
        instant = now + timedelta(seconds=1)
        for client, days in (("Official",7),("Bilibili",7),("YoStarEN",1)):
            with patch("app.inventory.datetime") as clock:
                clock.now.return_value = instant
                context = inventory_context(self.root, client)
            self.assertEqual(context["activity_expire_days"], days)
            self.assertEqual(context["activity_expiry"]["medicine_days"], days)
            self.assertEqual(context["activity_expiry"]["remaining_days"], 1)
            self.assertEqual(activity_medicine_days(self.root, client, instant), days)
        self.assertIsNone(build_ui_options(self.root, now_utc=now+timedelta(days=2))["activity_expiry"])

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
