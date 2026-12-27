"""In-process scheduler projections, no app entry point, socket, commands or device."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import create_api_router
from app.events import EventBus
from app.execution_ledger import ExecutionLedger, profile_identity
from app.models import Profile, TaskDefinition
from app.runner import DryRunMaaAdapter, MaaRunnerService
from app.schedule_snapshots import make_snapshot
from app.scheduler import SchedulerService
from app.storage import ProfileStore


NOW = datetime(2026, 1, 5, 8, 30, 15)
URL = "/api/scheduler/forecast"


def slot(**kwargs):
    return {"enabled": True, "time": "08:30", "weekdays": [0], "profile_name": "daily", **kwargs}


class ForecastAPI(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "scheduler.json"
        self.store = ProfileStore(self.root / "profiles")
        self.profile = Profile(name="daily", tasks=[TaskDefinition(id="hidden-id", type="Fight", name="hidden-name",
                                                                  params={"stage": "1-7", "times": 2})])
        self.store.save(self.profile)
        self.clock = self.enterContext(patch("app.scheduler.datetime"))
        self.clock.now.return_value = NOW
        self.spawn = self.enterContext(patch("app.scheduler.spawn_command", side_effect=AssertionError))

    def open(self, *slots, **extra):
        doc = dict(enabled=True, slots=slots, revision=12,
                   emulator_launch=dict(enabled=True, command="docker start private-container", wait_seconds=60),
                   post_action=dict(type="run_command", command="docker stop private-container"))
        doc.update(extra)
        self.path.write_text(json.dumps(doc), encoding="utf-8")
        events = EventBus()
        adapter = DryRunMaaAdapter()
        adapter._core_dir = self.root
        adapter.connect = adapter.stop = adapter.start = adapter.append_task = AsyncMock(side_effect=AssertionError)
        self.runner = MaaRunnerService(adapter, events, ledger=ExecutionLedger(self.root / "ledger.json", events))
        self.runner._approvals.check = Mock(side_effect=AssertionError)
        self.runner.run = AsyncMock(side_effect=AssertionError)
        self.scheduler = SchedulerService(events, self.path, self.runner.run, profile_store=self.store,
                                          guard=self.runner.guard, preflight=Mock(side_effect=AssertionError))
        events.publish = Mock(side_effect=AssertionError)
        app = FastAPI()
        app.include_router(create_api_router(self.store, self.runner, events, scheduler=self.scheduler, project_root=self.root))
        self.client = self.enterContext(TestClient(app))
        self.before = self.snapshot()

    def snapshot(self):
        return ({p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}, self.scheduler.config,
                self.scheduler.history, self.runner.guard.start_token, self.runner.ledger.snapshot(self.profile))

    def assert_read_only(self):
        self.assertEqual(self.before, self.snapshot())
        self.spawn.assert_not_called()
        self.runner.run.assert_not_called()
        self.runner._approvals.check.assert_not_called()
        self.assertFalse(self.scheduler._dispatches)

    def test_no_profiles_or_side_effects_and_no_hidden_slot_command_or_run_data(self):
        self.open(slot(profile_name=""), slot(once=True, once_at="2026-01-05 08:30", force_start=True),
                  slot(time="11", start_emulator=False), slot(once=True), slot(enabled=False, profile_name="private"),
                  _runtime=dict(history=[dict(scheduled_at="2026-01-05 11:00", slot_index=9,
                                               profile_name="private", status="busy", run_id="a" * 32)]))
        with patch.object(self.store, "load_versioned", side_effect=AssertionError):
            response = self.client.get(URL, params=dict(revision=12))
            self.assertEqual(self.client.get(URL, params=dict(revision=12)).json(), response.json())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        data = response.json()
        self.assertEqual((data["start"], data["until"]), ("2026-01-05 08:30", "2026-01-12 08:30"))
        self.assertEqual([r["status"] for r in data["rows"]], ["candidate", "conflict", "occupied"])
        self.assertEqual(data["rows"][1]["winner"], 0)
        self.assertEqual(data["notices"], [dict(slot_index=3, status="review")])
        self.assertEqual([s["launch"] for s in data["slots"]], [True, True, False, True])
        self.assertRegex(data["offset"], r"^[+-]\d\d:\d\d$")
        self.assertEqual(data["rows"][0]["offset"], data["offset"])
        for private in ("private", "command", "run_id", "hidden-", "_runtime"):
            self.assertNotIn(private, response.text)
        self.assert_read_only()

    def test_required_revision_and_disabled_master_cannot_project_enabled_slots(self):
        self.open(slot(), enabled=False)
        self.assertEqual(self.client.get(URL).status_code, 422)
        self.assertEqual(self.client.get(URL, params=dict(revision=11)).status_code, 409)
        response = self.client.get(URL, params=dict(revision=12))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["rows"], [])
        self.assertFalse(response.json()["enabled"])
        self.assert_read_only()

    def test_unreadable_runtime_is_not_an_empty_week(self):
        self.open(slot(), _runtime=dict(fired={"private-not-a-minute": []}))
        response = self.client.get(URL, params=dict(revision=0))
        self.assertEqual(response.status_code, 409)
        self.assertNotIn("private", response.text)
        self.assert_read_only()

    def detail(self, index=0, *, at=None, revision=12, expect=200):
        if at is None:
            plan = self.client.get(URL, params=dict(revision=12)).json()
            row = next(r for r in plan["rows"] if r["slot_index"] == index)
            at = row["scheduled_at"] + row["offset"]
        response = self.client.get(f"{URL}/{index}", params=dict(revision=revision, at=at))
        self.assertEqual(response.status_code, expect, response.text)
        for secret in ("private-", "hidden-", "command", "source_etag", "snapshot_id", "start_token"):
            self.assertNotIn(secret, response.text)
        if expect == 200:
            self.assertEqual(response.headers["cache-control"], "no-store")
            self.assertEqual(response.json()["at"], at)
        return response.json()

    def before_reset(self, *, client="Official", monday="2-8"):
        self.profile.adb.client_type = client
        self.profile.tasks[0].params.update(weekly_schedule=True, weekly_plan={"6": ["1-7"], "0": [monday]}, medicine=3)
        self.store.save(self.profile)
        when = datetime(2026, 1, 4, 19, 59, tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
        self.clock.now.return_value = when - timedelta(hours=1)
        self.open(slot(time=when.strftime("%H:%M"), weekdays=[when.weekday()]))

    def test_launch_wait_crossing_game_monday_rechecks_stage_and_interval_without_marking_success(self):
        self.profile.tasks.append(TaskDefinition(id="hidden-scan", type="UserDataUpdate",
                                                 params=dict(trigger_interval="Weekly")))
        self.before_reset()
        self.runner.ledger._data["profiles"][profile_identity(self.profile)] = {"userdata": {"hidden-scan": "2026-01-04"}}
        self.before = self.snapshot()
        result = self.detail()
        after = result["after_wait"]
        self.assertEqual((result["status"], after["status"], after["seconds"]), ("eligible", "eligible", 60))
        self.assertEqual(result["summary"]["budget"]["medicine"], 3)
        for item, day, stage in ((result, "2026-01-04", "1-7"), (after, "2026-01-05", "2-8")):
            self.assertEqual(item["summary"]["game_day"], day)
            self.assertIn(stage, item["summary"]["rows"][0]["detail"])
        self.assertEqual(result["summary"]["rows"][1]["status"], "skipped")
        self.assertEqual([r["type"] for r in after["summary"]["rows"]], ["Fight", "Depot", "OperBox"])
        self.assertEqual(datetime.fromisoformat(after["at"]) - datetime.fromisoformat(result["at"]), timedelta(minutes=1))
        self.assert_read_only()

    def test_same_instant_does_not_advance_other_server_day(self):
        self.before_reset(client="YoStarEN")
        result = self.detail()
        self.assertEqual(result["summary"], result["after_wait"]["summary"])
        self.assertEqual(result["summary"]["game_day"], "2026-01-04")
        self.assert_read_only()

    def test_daily_limit_uses_the_projected_day_without_consuming_tomorrows_visit(self):
        self.profile.tasks.append(TaskDefinition(id="hidden-shop", type="Mall", params={
            "visit_friends": True, "visit_once": True, "shopping": False}))
        self.before_reset()
        self.runner.ledger._data["profiles"][profile_identity(self.profile)] = {
            "daily": {"2026-01-04": {"visit_friends": True}}}
        self.before = self.snapshot()
        result = self.detail()
        self.assertIn("访问好友今日已完成", result["summary"]["rows"][1]["detail"])
        self.assertIn("访问好友 · 每日一次", result["after_wait"]["summary"]["rows"][1]["detail"])
        self.assertEqual(result, self.detail())
        self.assert_read_only()

    def test_host_shift_period_is_not_the_browser_or_game_clock(self):
        plans = [{"rooms": {}, "period": [["19:00", "09:00"]]}, {"rooms": {}, "period": [["09:00", "19:00"]]}]
        self.profile.tasks = [TaskDefinition(id="hidden-base", type="Infrast", params={
            "mode": 10000, "facilities": ["制造站"], "plan_mode": "period", "inline_plan": {"plans": plans}})]
        self.store.save(self.profile)
        self.open(slot(time="8:59"))
        result = self.detail()
        self.assertIn("第 1 班", result["summary"]["rows"][0]["detail"])
        self.assertIn("第 2 班", result["after_wait"]["summary"]["rows"][0]["detail"])
        self.assert_read_only()

    def test_only_after_wait_plan_needs_approval(self):
        self.before_reset(monday="SSReopen-LM")
        result = self.detail()
        self.assertEqual(result["status"], "eligible")
        self.assertEqual(result["after_wait"]["status"], "risk")
        self.assertTrue(result["after_wait"]["summary"]["risks"])
        self.assert_read_only()

    def test_actual_binding_not_newest_source_for_fixed_slot_and_no_fallback_after_identity_change(self):
        self.profile.tasks[0].params.update(medicine=1)
        identifier, record = make_snapshot(0, self.profile.model_dump(mode="json"))
        self.profile.tasks[0].params.update(medicine=4)
        self.store.save(self.profile)
        self.open(slot(snapshot_id=identifier, start_emulator=False), slot(time="9"), _snapshots={identifier: record})
        fixed, latest = self.detail(), self.detail(1)
        self.assertEqual((fixed["mode"], latest["mode"]), ("snapshot", "follow"))
        self.assertEqual((fixed["summary"]["budget"]["medicine"], latest["summary"]["budget"]["medicine"]), (1, 4))
        self.assertNotIn("after_wait", fixed)
        self.assert_read_only()
        self.profile.adb.address = "private-address"
        self.store.save(self.profile)
        self.before = self.snapshot()
        stale = self.detail()
        self.assertEqual(stale["status"], "binding")
        self.assertIsNone(stale["summary"])
        self.assert_read_only()

    def test_rejected_empty_missing_invalid_or_expensive_does_not_simulate_host_launch(self):
        cases = [({"times": 0}, "empty"), ({"stone": 2}, "risk"), ({"times": "private-bad-value"}, "invalid")]
        for i, (params, _) in enumerate(cases):
            self.store.save(Profile(name=f"case{i}", tasks=[TaskDefinition(id="hidden", type="Fight", params=params)]))
        self.open(*(slot(time=str(10 + i), profile_name=f"case{i}") for i in range(len(cases) + 1)))
        for i, status in enumerate(["empty", "risk", "invalid", "missing"]):
            result = self.detail(i)
            self.assertEqual(result["status"], status)
            self.assertNotIn("after_wait", result)
            if status in ("missing", "invalid"):
                self.assertIsNone(result["summary"])
        self.assert_read_only()

    def test_invalid_launch_command_and_review_notice_do_not_issue_approval_or_start_token(self):
        self.open(slot(), emulator_launch=dict(enabled=True, command="private-rejected"))
        self.runner.guard.protect("timeout")
        self.before = self.snapshot()
        with patch("app.host_commands.arbitrary_shell_allowed", return_value=False):
            result = self.detail()
        self.assertTrue(result["blocked"])
        self.assertEqual(result["status"], "launch")
        self.assertNotIn("after_wait", result)
        self.assert_read_only()

    def test_tampering_same_minute_loser_and_stale_schedules_rejected_before_profile_read(self):
        self.open(slot(), slot(force_start=True))
        at = NOW.astimezone().isoformat(sep=" ", timespec="minutes")
        with patch.object(self.store, "load_versioned", side_effect=AssertionError):
            for index, key in ((0, "private-input"), (0, at[:16]), (0, at[:16] + "+24:00"),
                               (0, at.replace("01-05", "01-12")), (1, at), (-1, at), (9, at)):
                self.detail(index, at=key, expect=409)
            self.detail(at=at, revision=11, expect=409)
            self.clock.now.return_value = NOW + timedelta(minutes=1)
            self.detail(at=at, expect=409)
            self.clock.now.return_value = NOW
            self.scheduler._runtime.fired[at[:16]] = set()
            self.detail(at=at, expect=409)
        self.assert_read_only()

    def test_changed_follow_source_discards_entire_result(self):
        self.open(slot(start_emulator=False))
        original = self.runner.preview

        def replace_source(*args, **kwargs):
            result = original(*args, **kwargs)
            self.profile.tasks[0].params["medicine"] = 8
            self.store.save(self.profile)
            return result

        with patch.object(self.runner, "preview", side_effect=replace_source):
            self.assertNotIn("summary", self.detail(expect=409))
        self.assertEqual(self.detail()["summary"]["budget"]["medicine"], 8)
        self.runner.run.assert_not_called()

    def test_preview_crossing_a_minute_or_repeated_clock_fails_closed(self):
        self.open(slot())
        at = NOW.astimezone().isoformat(sep=" ", timespec="minutes")
        self.clock.now.side_effect = [NOW, NOW + timedelta(minutes=1)]
        self.assertNotIn("summary", self.detail(at=at, expect=409))
        self.clock.now.side_effect = None
        with patch("app.schedule_forecast._host_offset", return_value=None):
            self.detail(at=at, expect=409)
        self.assert_read_only()

    def test_minute_claimed_during_read_does_not_need_a_revision_bump(self):
        self.open(slot(start_emulator=False))
        original = self.runner.preview

        def claim(*args, **kwargs):
            self.scheduler._runtime.fired["2026-01-05 08:30"] = {0}
            return original(*args, **kwargs)

        with patch.object(self.runner, "preview", side_effect=claim):
            self.assertNotIn("summary", self.detail(expect=409))
        self.assertEqual(self.scheduler.config.revision, 12)
        self.assert_read_only()

    def test_preview_clock_cannot_be_injected_into_manual_or_draft_review(self):
        self.open(slot())
        with self.assertRaises(ValueError):
            self.runner.preview(self.profile, at=NOW)
        for options in ({"manual": Mock()}, {"context_profile": self.profile}):
            with self.assertRaises(ValueError):
                self.runner.preview(self.profile, at=NOW.astimezone(), **options)
        self.assert_read_only()
