"""In-process scheduler projections, no app entry point, socket, commands or device."""
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import create_api_router
from app.events import EventBus
from app.execution_ledger import ExecutionLedger
from app.models import Profile, TaskDefinition
from app.runner import DryRunMaaAdapter, MaaRunnerService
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
