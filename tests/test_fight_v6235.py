import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from app.mapper import TaskMappingError, profile_to_append_calls
from app.models import AdbConfig, Profile, TaskDefinition


class FightContractTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "resource").mkdir()
        (self.root / "resource/tasks.json").write_text('{"FightSeries-List-Multiply":{}}', encoding="utf-8")

    def compile(self, client="Official", **params):
        task = TaskDefinition(id="fight", type="Fight", params=params)
        profile = Profile(name="daily", adb=AdbConfig(client_type=client), tasks=[task])
        return profile_to_append_calls(profile, source_dir=self.root)[0].params

    def test_profile_client_wins_and_invalid_values_rejected(self):
        for client in ("Official", "Bilibili", "YoStarEN", "YoStarJP", "YoStarKR", "txwy"):
            limit = 6 if client == "txwy" else 10
            for series in (-1, 0, 1, limit):
                self.assertEqual(self.compile(client, series=series)["series"], series)
            for bad in (-2, True, 1.5, "3", limit + 1):
                with self.subTest(client=client, bad=bad), self.assertRaises(TaskMappingError):
                    self.compile(client, series=bad, client_type="Official")

    def test_reopen_and_drops(self):
        self.assertEqual(self.compile(stage="SSReopen-xy")["stage"], "SSReopen-XY")
        for code in ("SSReopen-X", "SSReopen-XY-9", "SSReopen-11"):
            with self.assertRaises(TaskMappingError):
                self.compile(stage=code)
        targets = {"30011": 2, "30012": 3}
        self.assertEqual(self.compile(drops=targets)["drops"], targets)
        self.assertNotIn("drops", self.compile(use_drops=False, drops=targets))
        for bad in ({}, {"30011": -1}, {"30011": True}, {"30011": 1000000}, {"name": 2}, []):
            with self.assertRaises(TaskMappingError):
                self.compile(use_drops=True, drops=bad)

    @patch('app.mapper._drop_name_to_id_map', return_value={'源岩':'30011'})
    def test_legacy_drop_rows_must_resolve_uniquely(self, _):
        legacy = [{'item_id':'30012', 'name':'源岩', 'quantity':'2'}, {'name':'源岩', 'count':3}]
        self.assertEqual(self.compile(use_drops=True, drop=legacy)['drops'], {'30012':2, '30011':3})
        for bad in ['30011', '无法识别', {'name':'30013','count':True}, {'name':'30013','quantity':'3.1'}]:
            with self.assertRaises(TaskMappingError):
                self.compile(use_drops=True, drop=legacy+[bad])

    def test_zero_empty_plan_and_invalid_fight_limits_do_not_launch_unbounded(self):
        for params in [{'times':0}, {'stage_plan':[], 'stage':'1-7'}]:
            profile = Profile(name='daily', tasks=[TaskDefinition(id='fight', type='Fight', params=params)])
            self.assertEqual(profile_to_append_calls(profile,source_dir=self.root), [])
        self.assertEqual(self.compile(times='7')['times'], 7)
        for params in [{'times':True}, {'times':-1}, {'has_times_limited':True}, {'stage_plan':['1-7',' ']},
                       {'stage_plan':'CE-6'}, {'stage':'1-7;CE-6'}]:
            with self.assertRaises(TaskMappingError):
                self.compile(**params)

    @patch("app.mapper.activity_medicine_days", return_value=3)
    def test_fixed_and_activity_windows_are_independent(self, days):
        self.assertEqual(self.compile(use_activity_expire=True, use_expiring_medicine=False)["medicine_expire_days"], 3)
        self.assertEqual(self.compile(use_activity_expire=True, medicine_expire_days=4)["medicine_expire_days"], 4)
        self.assertEqual(self.compile(use_activity_expire=False, use_expiring_medicine=True)["medicine_expire_days"], 2)
        self.assertEqual(self.compile()["medicine_expire_days"], 0)
        self.assertEqual(days.call_count, 2)

    def test_weekdays_are_independent_at_game_reset(self):
        tasks = [TaskDefinition(id="base", type="Infrast", params={"weekly_schedule": True, "weekdays": [6]}),
                 TaskDefinition(id="fight", type="Fight", params={"weekly_schedule": True, "weekly_plan": {"0": [""]}})]
        profile = Profile(name="daily", tasks=tasks)
        with patch("app.mapper.datetime") as clock:
            for hour, expected in ((19, "base"), (20, "fight")):
                clock.now.return_value = datetime(2026, 11, 8, hour, 0, tzinfo=timezone.utc)
                calls = profile_to_append_calls(profile, source_dir=self.root)
                self.assertEqual([c.task_id for c in calls], [expected])
            tasks[0].params["weekdays"] = [True]
            with self.assertRaises(TaskMappingError):
                profile_to_append_calls(profile, source_dir=self.root)
