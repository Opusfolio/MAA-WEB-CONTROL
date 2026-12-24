"""Framework integration tests, never import the application entry point."""
import asyncio
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import create_api_router
from app.events import EventBus
from app.models import EmulatorLaunchConfig, Profile, SchedulerConfig, SnapshotChange, TaskDefinition, TimerSlot
from app.runner import DryRunMaaAdapter, MaaRunnerService
from app.scheduler import SchedulerConflict, SchedulerService, profile_source
from app.storage import ProfileStore


def source(times=3, address="private-address:5555"):
    profile = Profile(name="daily", tasks=[TaskDefinition(id="private-id", type="Fight", name="private-label",
                                                        params={"stage": "1-7", "times": times})])
    profile.adb.address = address
    return profile


class SnapshotApiTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = ProfileStore(self.root / "profiles")
        self.store.save(source())
        self.events = EventBus()
        self.adapter = DryRunMaaAdapter()
        self.adapter._core_dir = self.root
        self.adapter.connect = AsyncMock(side_effect=AssertionError("Snapshot API must not connect"))
        self.runner = MaaRunnerService(self.adapter, self.events)
        self.path = self.root / "scheduler.json"
        self.scheduler = SchedulerService(self.events, self.path, profile_store=self.store)
        self.scheduler.update_config(SchedulerConfig(enabled=True, slots=[
            TimerSlot(enabled=True, profile_name="daily", time="08:30", once=True),
            TimerSlot(enabled=True, profile_name="daily", time="19:30")]))
        app = FastAPI()
        app.include_router(create_api_router(self.store, self.runner, self.events, scheduler=self.scheduler, project_root=self.root))
        self.client = self.enterContext(TestClient(app))
        self.url = "/api/scheduler/slots/0/snapshot"
        self.addCleanup(self.adapter.connect.assert_not_awaited)

    def get(self, revision):
        response = self.client.get(self.url, params={"revision": revision})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertNotIn("private-", response.text)
        return response.json()

    @staticmethod
    def edit(view, action="pin"):
        return {"action": action, **{key: view[key] for key in ("revision", "snapshot_id", "source_etag")}}

    def test_pin_sync_follow_round_trip_requires_exact_observed_revision_and_source(self):
        before = self.path.read_bytes()
        comparison = self.get(1)
        self.assertIsNone(comparison["current"])
        self.assertTrue(comparison["can_sync"])
        self.assertEqual(self.path.read_bytes(), before)
        body = self.edit(comparison)
        self.assertEqual(self.client.post(self.url, json={**body, "profile": {}}).status_code, 422)
        self.store.save(source(4))
        self.assertEqual(self.client.post(self.url, json=body).status_code, 409)
        self.assertEqual(self.path.read_bytes(), before)
        pin = self.client.post(self.url, json=self.edit(self.get(1)))
        self.assertEqual(pin.status_code, 200, pin.text)
        self.assertNotIn("private-", pin.text)
        self.assertNotIn("_snapshots", pin.text)
        cfg = pin.json()
        self.assertTrue(cfg["enabled"] and cfg["slots"][1]["enabled"])
        fixed = cfg["slots"][0]
        self.assertIsNone(fixed["once_at"])
        self.assertFalse(fixed["enabled"])
        self.assertRegex(fixed["snapshot_id"], "^[0-9a-f]{32}$")
        self.assertEqual(self.client.get(self.url, params={"revision": 1}).status_code, 409)
        self.assertEqual(self.client.post(self.url, json=body).status_code, 409)
        self.assertEqual(self.client.get("/api/scheduler").json(), cfg)
        # Neither omitting a reference nor changing its source is an authorized unpin.
        for slot in ({**fixed, "snapshot_id": None}, {**fixed, "profile_name": "other"}):
            self.assertEqual(self.client.put("/api/scheduler", json={**cfg, "slots": [slot]}).status_code, 409)
        self.assertEqual(self.client.put("/api/scheduler", json=cfg).status_code, 200)
        self.store.save(source(7))
        view = self.get(3)
        self.assertTrue(view["can_sync"] and view["changes"])
        updated = self.client.post(self.url, json=self.edit(view, "sync")).json()
        self.assertNotEqual(updated["slots"][0]["snapshot_id"], fixed["snapshot_id"])
        self.assertNotIn(fixed["snapshot_id"], json.loads(self.path.read_bytes())["_snapshots"])
        self.store.delete_versioned("daily", expected=view["source_etag"])
        missing = self.get(4)
        self.assertEqual(missing["source_state"], "missing")
        self.assertFalse(missing["can_sync"])
        live = self.client.post(self.url, json=self.edit(missing, "follow")).json()
        self.assertFalse(live["slots"][0]["enabled"])
        self.assertIsNone(live["slots"][0]["snapshot_id"])
        self.assertNotIn("_snapshots", json.loads(self.path.read_bytes()))

    def test_failed_write_or_unattended_risk_never_changes_current_binding(self):
        before = self.path.read_bytes()
        body = self.edit(self.get(1))
        with patch("app.scheduler._replace_with_retry", side_effect=OSError("private-file")):
            self.assertEqual(self.client.post(self.url, json=body).status_code, 503)
        self.assertIsNone(self.get(1)["current"])
        risky = Profile(name="daily", tasks=[TaskDefinition(id="private-id", type="Award", params={"free_gacha": True})])
        self.store.save(risky)
        review = self.get(1)
        self.assertFalse(review["can_sync"])
        self.assertTrue(review["blockers"])
        self.assertEqual(self.client.post(self.url, json=self.edit(review)).status_code, 400)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.scheduler.config.revision, 1)


class ScheduledBindingsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "scheduler.json"
        self.store = ProfileStore(self.root / "profiles")
        self.store.save(source())
        self.events = EventBus()
        self.now = datetime(2026, 12, 24, 7, 0)
        self.run_queue = AsyncMock()
        self.preflight = Mock()
        self.service = self.start_service()
        self.service.update_config(SchedulerConfig(enabled=True,
            emulator_launch=EmulatorLaunchConfig(enabled=True, command="docker start fixture"),
            slots=[TimerSlot(enabled=True, time="07:00", profile_name="daily", force_start=True),
                   TimerSlot(enabled=True, time="07:01", profile_name="daily")]))
        self.load = profile_source(self.store)
        runner = MaaRunnerService(DryRunMaaAdapter(), self.events)
        runner.adapter._core_dir = self.root
        self.inspect = lambda doc: (runner.preview(Profile.model_validate(doc)), True)
        self.service.update_binding(0, SnapshotChange(revision=1, action="pin", snapshot_id=None,
                                    source_etag=self.load("daily")[1]), self.load, self.inspect)
        cfg = self.service.config
        cfg.slots[0].enabled = True
        self.service.update_config(cfg)

    def start_service(self):
        service = SchedulerService(self.events, self.path, self.run_queue, preflight=self.preflight,
                                   profile_store=self.store)
        service._launch_emulator = AsyncMock()  # never issue host commands
        self.addAsyncCleanup(service.stop)
        return service

    async def tick(self, minute=0):
        self.service._tick(self.now + timedelta(minutes=minute))
        await asyncio.gather(*self.service._dispatches)

    async def test_fixed_and_follow_slots_with_same_name_dispatch_independent_values_after_restart(self):
        self.store.save(source(8))
        self.service = self.start_service()
        await self.tick()
        await self.tick(1)
        self.assertEqual([call.args[0].tasks[0].params["times"] for call in self.run_queue.await_args_list], [3, 8])
        self.assertEqual([call.args[0].tasks[0].params["times"] for call in self.preflight.call_args_list], [3, 3, 8, 8])
        self.assertEqual(self.service._launch_emulator.await_count, 2)
        self.assertNotIn("private-", json.dumps(self.service.history))

    async def test_connection_drift_stops_before_launch_and_follow_change_during_wait_stops_before_run(self):
        self.store.save(source(address="private-other:5555"))
        await self.tick()
        self.service._launch_emulator.assert_not_awaited()
        self.assertEqual(self.service.history[0]["status"], "review")
        self.service._launch_emulator.side_effect = lambda _: self.store.save(source(10))
        await self.tick(1)
        self.assertEqual(self.service.history[0]["status"], "review")
        self.service._launch_emulator.assert_awaited_once()
        self.run_queue.assert_not_awaited()

    async def test_sync_during_container_wait_does_not_run_either_copy(self):
        def replace(_):
            self.store.save(source(10))
            cfg = self.service.config
            self.service.update_binding(0, SnapshotChange(revision=cfg.revision, action="sync",
                snapshot_id=cfg.slots[0].snapshot_id, source_etag=self.load("daily")[1]), self.load, self.inspect)
        self.service._launch_emulator.side_effect = replace
        await self.tick()
        self.assertEqual(self.service.history[0]["status"], "review")
        self.assertFalse(self.service.config.slots[0].enabled)
        self.run_queue.assert_not_awaited()

    async def test_device_change_while_stopping_previous_run_invalidates_forced_dispatch(self):
        async def switch(target, *, force_start, before_claim):
            self.assertTrue(force_start)
            self.store.save(source(address="private-changed:5555"))
            before_claim()
            self.fail("A different device must not receive the frozen queue")

        self.run_queue.side_effect = switch
        await self.tick()
        self.assertEqual(self.service.history[0]["status"], "review")
        self.run_queue.assert_awaited_once()

    async def test_corrupt_snapshot_is_not_replaced_by_the_default_schedule(self):
        doc = json.loads(self.path.read_bytes())
        doc["_snapshots"].clear()
        broken = json.dumps(doc).encode()
        self.path.write_bytes(broken)
        self.service = self.start_service()
        with self.assertRaises(SchedulerConflict):
            self.service.update_config(SchedulerConfig())
        await self.tick()
        self.run_queue.assert_not_awaited()
        self.assertEqual(self.path.read_bytes(), broken)
