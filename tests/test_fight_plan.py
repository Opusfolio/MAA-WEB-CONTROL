import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import create_api_router
from app.events import EventBus
from app.fight_plan import FightPlanRequest, preview_fight_plan
from app.runner import DryRunMaaAdapter, MaaRunnerService
from app.storage import ProfileStore


RESET = datetime(2026, 11, 8, 20, tzinfo=timezone.utc)  # Monday 04:00 CN


class FightPlanTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def preview(self, client="Official", now=RESET, **params):
        request = FightPlanRequest(client_type=client, **params)
        before = request.model_dump(exclude_unset=True)
        result = preview_fight_plan(request, self.root, now=now)
        self.assertEqual(request.model_dump(exclude_unset=True), before)
        self.assertEqual(len(result["rows"]), 7)
        return result["rows"]

    def test_fallback_and_weekly_override_follow_the_game_day(self):
        params = dict(stage_plan=["CE", "1-7"], use_alternate_stage=True)
        week = self.preview(**params)
        self.assertEqual([r["stage"] for r in week], ["1-7", "CE-6", "1-7", "CE-6", "1-7", "CE-6", "CE-6"])
        self.assertEqual(week[0]["detail"], "第 2 项")
        self.assertEqual(week[0]["day"], "2026-11-09")
        self.assertEqual(self.preview(now=RESET - timedelta(seconds=1), **params)[0]["stage"], "CE-6")
        self.assertEqual(self.preview("YoStarEN", **params)[0]["weekday"], 6)
        params["use_alternate_stage"] = False
        self.assertIsNone(self.preview(**params)[0]["stage"])
        params.update(weekly_schedule=True, weekly_plan={"0": ["CE", "AP"], "6": [""]})
        rows = self.preview(**params)
        self.assertEqual(rows[0]["stage"], "AP-5")
        self.assertEqual(rows[6]["stage"], "当前/上次")
        self.assertIsNone(rows[1]["stage"])
        self.assertIn("周计划", rows[1]["detail"])

    def test_linked_and_fixed_days_obey_different_candidate_policies(self):
        params = dict(weekly_schedule=True, stage_plan=["CE", "1-7"],
                      weekly_plan={"0": "@regular", "1": "@regular", "2": ["CE", "1-7"], "4": []})
        week = self.preview(**params)
        self.assertEqual([r["stage"] for r in week], ["1-7", "CE-6", "1-7", None, None, None, None])
        self.assertIn("跟随常规，第 2 项", week[0]["detail"])
        self.assertNotIn("跟随常规", week[2]["detail"])
        params.update(use_alternate_stage=False)
        self.assertEqual([r["stage"] for r in self.preview(**params)[:3]], [None, "CE-6", "1-7"])
        params.update(stage_plan=["R8-11"])
        self.assertEqual([r["stage"] for r in self.preview(**params)[:3]], ["R8-11", "R8-11", "1-7"])
        params.update(stage_plan=[])
        self.assertEqual([r["stage"] for r in self.preview(**params)[:3]], [None, None, "1-7"])
        params.update(stage_plan=[""])
        self.assertEqual(self.preview(**params)[0]["stage"], "当前/上次")
        for row in ("1-7", "@Regular", ["@regular"], None):
            with self.subTest(row=row), self.assertRaises(ValueError):
                self.preview(weekly_schedule=True, weekly_plan={"0": row})

    def test_absent_empty_zero_and_custom_annihilation(self):
        self.assertEqual(self.preview()[0]["stage"], "当前/上次")
        self.assertIsNone(self.preview(stage_plan=[])[0]["stage"])
        self.assertIsNone(self.preview(stage="1-7", times=0)[0]["stage"])
        self.assertEqual(self.preview(stage="1-7", times=0, has_times_limited=False)[0]["stage"], "1-7")
        self.assertEqual(self.preview(stage="AN", custom_annihilation=True, annihilation_stage="切尔诺伯格")[0]["stage"],
                         "Chernobog@Annihilation")

    def test_activity_medicine_uses_strict_window_longer_duration_and_skip_days(self):
        path = self.root / "cache/gui/StageActivityV2.json"
        path.parent.mkdir(parents=True)
        campaign = {"UtcStartTime": "2026/11/01 04:00:00", "UtcExpireTime": "2026/11/12 04:00:00", "TimeZone": 8}
        path.write_text(json.dumps({"Official": {"sideStoryStage": {"event": {"Activity": campaign}}}}),
                        encoding="utf-8")
        params = dict(stage="1-7", use_activity_expire=True)
        def days(**changes):
            return [r["medicine_expire_days"] for r in self.preview(**{**params, **changes})]
        self.assertEqual(days(), [0, 0, 5, 0, 0, 0, 0])
        self.assertEqual(days(use_expiring_medicine=True, medicine_expire_hours="48h"), [2, 2, 5, 2, 2, 2, 2])
        self.assertEqual(days(medicine_expire_days=6), [6] * 7)
        self.assertEqual(days(medicine_expire_days=6, use_expiring_medicine=False), [0, 0, 5, 0, 0, 0, 0])
        self.assertEqual(days(weekly_schedule=True, weekly_plan={"1": ["1-7"]}), [0] * 7)
        self.assertEqual(days(times=0), [0] * 7)
        self.assertEqual(days(use_activity_expire=False), [0] * 7)
        current = preview_fight_plan(FightPlanRequest(client_type="Official", **params), self.root,
                                     now=RESET + timedelta(days=1, seconds=1))
        self.assertEqual(current["activity_expiry"]["name"], "")
        self.assertEqual(current["activity_expiry"]["remaining_days"], 1)
        self.assertEqual(current["activity_expiry"]["medicine_days"], current["rows"][0]["medicine_expire_days"])
        self.assertEqual(current["activity_expiry"]["expires_at"], "2026-11-12 04:00:00")

    def test_resource_event_changes_during_projection(self):
        path = self.root / "cache/gui/StageActivityV2.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"Official": {"resourceCollection": {
            "UtcStartTime": "2026/11/08 19:00:00", "UtcExpireTime": "2026/11/09 21:00:00"}}}), encoding="utf-8")
        rows = self.preview("Bilibili", stage_plan=["CE-6", "1-7"])
        self.assertEqual([r["stage"] for r in rows[:3]], ["CE-6", "CE-6", "1-7"])

    def test_api_is_read_only_and_rejects_unrelated_or_invalid_data(self):
        events = EventBus()
        adapter = DryRunMaaAdapter()
        runner = MaaRunnerService(adapter, events)
        app = FastAPI()
        store = ProfileStore(self.root / "profiles")
        app.include_router(create_api_router(store, runner, events, project_root=self.root))
        route = "/api/fight/stage-preview"
        with TestClient(app) as http:
            response = http.post(route, json={"client_type": "Official", "stage": "1-7"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["cache-control"], "no-store")
            self.assertEqual([r["stage"] for r in response.json()["rows"]], ["1-7"] * 7)
            for fields in [{"address": "private-value"}, {"stage_plan": ["1-7;private-value"]},
                           {"client_type": "private-value"}, {"weekly_plan": {"7": []}},
                           {"times": True}, {"stage_plan": ["1-7"] * 65}, {"stone": 1}, {"medicine": 4},
                           {"use_activity_expire": "false"}, {"medicine_expire_days": -1}]:
                response = http.post(route, json={"client_type": "Official", **fields})
                self.assertEqual(response.status_code, 400)
                self.assertNotIn("private-value", response.text)
        self.assertFalse(runner.is_running())
        self.assertFalse(adapter.is_connected)
        self.assertFalse(list((self.root / "profiles").glob("*.json")))
