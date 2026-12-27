import tempfile
import unittest
import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import create_api_router
from app.backup import create_backup, restore_backup
from app.events import EventBus
from app.models import Profile
from app.runner import DryRunMaaAdapter, MaaRunnerService
from app.scheduler import SchedulerService
from app.storage import ProfileStore


class SchedulerServiceTest(unittest.IsolatedAsyncioTestCase):
    async def test_stop_waits_for_background_loop_to_finish(self):
        with tempfile.TemporaryDirectory() as directory:
            scheduler = SchedulerService(EventBus(), Path(directory) / "scheduler.json")
            scheduler.start()

            self.assertIsNotNone(scheduler._task)
            task = scheduler._task
            self.assertFalse(task.done())

            await scheduler.stop()

            self.assertTrue(task.done())
            self.assertIsNone(scheduler._task)


class SchedulerApiConfigTest(unittest.TestCase):
    def test_restore_rejects_stale_or_unversioned_post_action_and_timer_edits(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        data = root / 'data'
        data.mkdir()
        path, archive = data / 'scheduler.json', root / 'copy.zip'
        path.write_bytes(b'{"revision":42,"enabled":false}')
        create_backup(data, archive)
        restore_backup(archive, data)
        original = path.read_bytes()
        events = EventBus()
        service = SchedulerService(events, path)
        runner = MaaRunnerService(DryRunMaaAdapter(), events)
        app = FastAPI()
        app.include_router(create_api_router(ProfileStore(data / 'profiles'), runner, events,
                                             scheduler=service, project_root=root))
        client = self.enterContext(TestClient(app))
        for revision in (None, 42):
            headers = {} if revision is None else {'X-MAA-Scheduler-Revision': str(revision)}
            stale = client.put('/api/post-action', json={'type':'sleep'}, headers=headers)
            self.assertEqual(stale.status_code, 409)
            config = {} if revision is None else {'revision':revision}
            self.assertEqual(client.put('/api/scheduler', json=config).status_code, 409)
            self.assertEqual(runner.post_action.type, 'none')
            self.assertEqual(path.read_bytes(), original)
        revision = client.get('/api/scheduler').json()['revision']
        self.assertTrue(2**51 <= revision < 2**53 - 1)
        ok = client.put('/api/post-action', json={'type':'none'}, headers={'X-MAA-Scheduler-Revision': str(revision)})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.headers['X-MAA-Scheduler-Revision'], str(revision + 1))

    def test_history_route_returns_only_dispatch_entries(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config_path = root / "scheduler.json"
            entry = {
                "scheduled_at": "2026-01-05 08:30", "slot_index": 0,
                "profile_name": "daily", "status": "dispatched", "message": "已派发",
            }
            config_path.write_text(json.dumps({
                "_runtime": {"history": [entry], "fired": {entry["scheduled_at"]: [0]}},
            }), encoding="utf-8")
            events = EventBus()
            app = FastAPI()
            app.include_router(create_api_router(
                ProfileStore(root / "profiles"), MaaRunnerService(DryRunMaaAdapter(), events), events,
                scheduler=SchedulerService(events, config_path), project_root=root,
            ))
            client = TestClient(app)
            self.assertEqual(client.get("/api/scheduler/history").json(), [entry])
            self.assertNotIn("_runtime", client.get("/api/scheduler").json())
            self.assertEqual(client.get("/api/scheduler").json()["revision"], 0)

    def test_post_action_endpoint_persists_in_scheduler_config(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config_path = root / "data" / "scheduler.json"
            events = EventBus()
            scheduler = SchedulerService(events, config_path)
            runner = MaaRunnerService(DryRunMaaAdapter(), events)
            app = FastAPI()
            app.include_router(create_api_router(
                ProfileStore(root / "profiles"),
                runner,
                events,
                scheduler=scheduler,
                project_root=root,
            ))

            response = TestClient(app).put(
                "/api/post-action",
                json={"type": "sleep", "only_if_no_other_maa": True},
            )

            self.assertEqual(response.status_code, 200)
            self.assertEqual(runner.post_action.type, "sleep")
            self.assertEqual(response.headers["X-MAA-Scheduler-Revision"], "1")
            stale = TestClient(app).put("/api/post-action", json={"type": "shutdown"},
                                        headers={"X-MAA-Scheduler-Revision": "0"})
            self.assertEqual(stale.status_code, 409)
            self.assertEqual(runner.post_action.type, "sleep")
            data = json.loads(config_path.read_text(encoding="utf-8"))
            self.assertEqual(data["revision"], 1)
            self.assertEqual(data["post_action"]["type"], "sleep")
            self.assertTrue(data["post_action"]["only_if_no_other_maa"])
            self.assertEqual(SchedulerService(events, config_path).config.post_action.type, "sleep")

    def test_scheduler_update_keeps_runner_post_action_in_sync(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            events = EventBus()
            scheduler = SchedulerService(events, root / "data" / "scheduler.json")
            runner = MaaRunnerService(DryRunMaaAdapter(), events)
            app = FastAPI()
            app.include_router(create_api_router(
                ProfileStore(root / "profiles"),
                runner,
                events,
                scheduler=scheduler,
                project_root=root,
            ))

            client = TestClient(app)
            response = client.put("/api/scheduler", json={
                "enabled": True,
                "slots": [],
                "post_action": {"type": "hibernate", "only_if_no_other_maa": False},
            })

            self.assertEqual(response.status_code, 200)
            self.assertEqual(runner.post_action.type, "hibernate")
            self.assertEqual(scheduler.config.revision, 1)
            stale = client.put("/api/scheduler", json={"revision": 0, "post_action": {"type": "shutdown"}})
            self.assertEqual(stale.status_code, 409)
            self.assertEqual(runner.post_action.type, "hibernate")
            self.assertEqual(scheduler.config.post_action.type, "hibernate")
            self.assertEqual(scheduler.config.revision, 1)

    def test_rearming_a_disabled_once_requires_the_current_revision(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = ProfileStore(root / "profiles")
            store.save(Profile(name="daily"))
            config_path = root / "scheduler.json"
            config_path.write_text(json.dumps({
                "revision": 4, "enabled": True,
                "slots": [{"enabled": False, "once": True, "time": "08:30", "profile_name": "daily",
                           "once_at": "2000-01-01 08:30"}],
            }), encoding="utf-8")
            events = EventBus()
            scheduler = SchedulerService(events, config_path)
            app = FastAPI()
            app.include_router(create_api_router(
                store, MaaRunnerService(DryRunMaaAdapter(), events), events, scheduler=scheduler, project_root=root,
            ))
            client = TestClient(app)
            payload = client.get("/api/scheduler").json()
            revision = payload.pop("revision")
            self.assertEqual(revision, 4)
            payload["slots"][0]["enabled"] = True
            previous = config_path.read_bytes()
            for body in (payload, {**payload, "revision": 3}):
                self.assertEqual(client.put("/api/scheduler", json=body).status_code, 409)
            self.assertEqual(config_path.read_bytes(), previous)
            self.assertFalse(scheduler.config.slots[0].enabled)
            payload["revision"] = revision
            self.assertEqual(client.put("/api/scheduler", json=payload).status_code, 200)
            saved = client.get("/api/scheduler").json()
            self.assertEqual(saved["revision"], 5)
            self.assertTrue(saved["slots"][0]["enabled"])
            self.assertNotEqual(saved["slots"][0]["once_at"], "2000-01-01 08:30")
            self.assertIsNotNone(saved["slots"][0]["once_at"])

    def test_router_initializes_runner_post_action_from_scheduler_config(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config_path = root / "data" / "scheduler.json"
            config_path.parent.mkdir(parents=True)
            config_path.write_text(json.dumps({
                "enabled": False,
                "slots": [],
                "post_action": {"type": "shutdown", "only_if_no_other_maa": False},
            }), encoding="utf-8")
            events = EventBus()
            scheduler = SchedulerService(events, config_path)
            runner = MaaRunnerService(DryRunMaaAdapter(), events)

            app = FastAPI()
            app.include_router(create_api_router(
                ProfileStore(root / "profiles"),
                runner,
                events,
                scheduler=scheduler,
                project_root=root,
            ))

            self.assertEqual(runner.post_action.type, "shutdown")


if __name__ == "__main__":
    unittest.main()
