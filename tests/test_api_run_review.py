import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import create_api_router
from app.events import EventBus
from app.models import Profile, TaskDefinition
from app.run_guard import RunGuard
from app.runner import DryRunMaaAdapter, MaaRunnerService
from app.storage import ProfileStore


class ReviewApiTest(unittest.TestCase):
    def test_restart_blocks_dispatch_and_challenges_without_affecting_preview_or_editing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            marker = root / "guard.json"
            active_id = RunGuard(marker).begin()  # Simulate a previous worker exiting mid-run.
            previous = marker.read_bytes()
            events = EventBus()
            store = ProfileStore(root / "profiles")
            store.save(Profile(name="daily", tasks=[TaskDefinition(type="Award", id="award")]))
            adapter = DryRunMaaAdapter()
            adapter.connect = AsyncMock(return_value=True)
            runner = MaaRunnerService(adapter, events, guard=RunGuard(marker))
            app = FastAPI()
            app.include_router(create_api_router(store, runner, events, project_root=root))
            with TestClient(app) as client:
                response = client.get("/api/status")
                self.assertEqual(response.headers["cache-control"], "no-store")
                review = response.json()["review"]
                self.assertIsNone(response.json()["start_token"])
                self.assertEqual(review["reason"], "interrupted")
                self.assertTrue(review["can_acknowledge"])
                self.assertEqual(client.post("/api/profiles/daily/run").status_code, 409)
                self.assertEqual(client.post("/api/run", json={"profile_name": "daily"}).status_code, 409)
                self.assertEqual(client.post("/api/queue/preview", json={"profile_name": "daily"}).status_code, 200)
                self.assertEqual(client.post("/api/stop").status_code, 200)
                self.assertEqual(client.post("/api/runner/review", json={"id": active_id}).status_code, 409)
                self.assertEqual(client.post("/api/runner/review", json={"confirm": True}).status_code, 422)
                self.assertEqual(marker.read_bytes(), previous)
                ack = {"id": review["id"]}
                self.assertIsNone(client.post("/api/runner/review", json=ack).json()["review"])
                self.assertEqual(client.post("/api/runner/review", json=ack).status_code, 409)
                self.assertFalse(RunGuard(marker).blocked)
                idle_token = client.get("/api/status").json()["start_token"]
                self.assertRegex(idle_token, r"^[0-9a-f]{32}$")
                stale = {"X-MAA-Start-Token": active_id}
                self.assertEqual(client.post("/api/profiles/daily/run", headers=stale).status_code, 409)
                adapter.connect.assert_not_awaited()
