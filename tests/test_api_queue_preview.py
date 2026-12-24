"""Integration suite: no app.main, deployment data, socket or real adapter."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import create_api_router
from app.events import EventBus
from app.execution_ledger import ExecutionLedger
from app.models import Profile, TaskDefinition
from app.runner import DryRunMaaAdapter, MaaRunnerService
from app.storage import ProfileStore


class PreviewEndpointTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = ProfileStore(self.root / "profiles")
        self.profile = Profile(name="daily", tasks=[
            TaskDefinition(id="s", type="StartUp", params={"account_name": "private-name"}),
            TaskDefinition(id="u", type="UserDataUpdate", params={"trigger_interval": "Daily"}),
            TaskDefinition(id="f", type="Fight", params={"stage_plan": ["ZZ-9", "1-7"], "stone": 2}),
        ])
        self.store.save(self.profile)

    def open_app(self, *, tracked=True):
        events = EventBus()
        adapter = DryRunMaaAdapter()
        adapter._core_dir = self.root
        adapter.connect = adapter.stop = adapter.start = adapter.append_task = AsyncMock(side_effect=AssertionError)
        ledger = ExecutionLedger(self.root / "ledger.json", events) if tracked else None
        self.runner = MaaRunnerService(adapter, events, ledger=ledger, userdata_state_path=self.root / "interval.json")
        self.runner._approvals.check = Mock(side_effect=AssertionError)
        events.publish = Mock(side_effect=AssertionError)
        app = FastAPI()
        app.include_router(create_api_router(self.store, self.runner, events))
        self.client = self.enterContext(TestClient(app))

    def files(self):
        return {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def test_inline_or_named_no_challenge_no_commit_no_live_ledger_change(self):
        self.open_app()
        ledger = self.runner.ledger
        ledger.begin(Profile(name="another"))
        live = ledger._run, ledger._profile, self.runner.status(), self.runner.log_service.cards()
        before = self.files()
        for body in ({"profile": self.profile.model_dump()}, {"profile_name": "daily"}):
            response = self.client.post("/api/queue/preview", json=body)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertIn("no-store", response.headers["cache-control"])
            data = response.json()
            self.assertEqual(data["budget"]["stone"], 2)
            self.assertEqual([row["id"] for row in data["rows"]], ["s", "u:depot", "u:operbox", "f"])
            self.assertIn("1-7", data["rows"][-1]["detail"])
            self.assertTrue(data["risks"])
            for key in ("confirmation", "private-name", "adb_path", "account_name", "params"):
                self.assertNotIn(key, response.text)
        self.assertEqual(before, self.files())
        self.assertEqual(live, (ledger._run, ledger._profile, self.runner.status(), self.runner.log_service.cards()))
        self.assertFalse(self.runner.is_running())
        self.runner.adapter.connect.assert_not_awaited()

    def test_legacy_update_state_writes_are_deferred_then_discarded(self):
        self.open_app(tracked=False)
        before = self.files()
        for _ in range(2):
            response = self.client.post("/api/queue/preview", json={"profile_name": "daily"})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertIn("u:depot", response.text)
        self.assertEqual(before, self.files())

    @patch.dict("os.environ", MAA_WEB_ALLOW_ARBITRARY_SHELL="0")
    def test_invalid_targets_protected_fields_and_host_command(self):
        self.open_app()
        self.profile.tasks[0].params["startup_retry_command_b"] = "echo private-input"
        for body, expected in (({}, 400), ({"profile_name": "missing"}, 404),
                               ({"profile_name": "daily", "profile": {"name": "other"}}, 400),
                               ({"profile": {"name": "p", "tasks": [{"params": {"account": "private-input"}}]}}, 400),
                               ({"profile": self.profile.model_dump()}, 400)):
            response = self.client.post("/api/queue/preview", json=body)
            self.assertEqual(response.status_code, expected, response.text)
            self.assertNotIn("private-", response.text)
