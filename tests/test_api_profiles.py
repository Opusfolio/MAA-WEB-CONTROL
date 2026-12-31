import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import create_api_router
from app.events import EventBus
from app.execution_ledger import profile_identity
from app.mapper import task_to_append_call
from app.models import Profile, RemoteControlConfig, SchedulerConfig, TaskDefinition, TimerSlot
from app.remote_control import RemoteControlService
from app.runner import DryRunMaaAdapter, MaaRunnerService
from app.scheduler import SchedulerService
from app.schedule_snapshots import make_snapshot
from app.storage import ProfileStore


class ProfileApiTest(unittest.TestCase):
    def test_address_suggestions_are_scoped_and_not_execution_data(self):
        with tempfile.TemporaryDirectory() as directory:
            store, client = self._client(Path(directory))
            url = "/api/profiles/daily"
            first = client.put(url, json={"name": "daily"}, headers={"If-None-Match": "*"})
            before = store.load("daily")
            self.assertIsNone(before.adb_address_history)
            rows = ["emulator-5556", "[::1]:5555", "device.local:65535", "abc_123", "127.0.0.1:1"]
            body = {**first.json(), "adb_address_history": rows}
            old = {"If-Match": first.headers["etag"]}
            for bad in [rows + ["device"], ["a", "a"], [""], ["a b"], ["-d"], ["a:0"], ["a:65536"],
                        ["a" * 256], ["host\n"], ["<script>"], [123], "adb"]:
                rejected = client.put(url, json={**body, "adb_address_history": bad}, headers=old)
                self.assertEqual(rejected.status_code, 422, bad)
            saved = client.put(url, json=body, headers=old)
            self.assertEqual(saved.status_code, 200)
            self.assertEqual(client.get(url).json()["adb_address_history"], rows)
            self.assertEqual(profile_identity(store.load("daily")), profile_identity(before))
            self.assertEqual(client.put(url, json=body, headers=old).status_code, 412)
            _, snapshot = make_snapshot(0, store.load("daily").model_dump(exclude_none=True))
            self.assertNotIn("adb_address_history", snapshot["profile"])
            self.assertEqual(snapshot["profile"]["adb"]["address"], before.adb.address)
            body["adb_address_history"] = []
            client.put(url, json=body, headers={"If-Match": saved.headers["etag"]})
            self.assertEqual(store.load("daily").adb_address_history, [])

    def test_etag_prevents_lost_update_stale_start_and_delete(self):
        with tempfile.TemporaryDirectory() as directory:
            store, client = self._client(Path(directory))
            url = "/api/profiles/daily"
            first = client.put(url, json={"name": "daily"}, headers={"If-None-Match": "*"})
            self.assertEqual(first.status_code, 200)
            old = {"If-Match": first.headers["etag"]}
            self.assertEqual(client.get(url).headers["etag"], first.headers["etag"])
            body = {**first.json(), "description": "modified elsewhere"}
            saved = client.put(url, json=body, headers=old)
            self.assertEqual(saved.status_code, 200)
            self.assertNotEqual(saved.headers["etag"], first.headers["etag"])
            for h in [old, {}, {"If-None-Match": "*"}, {"If-Match": "*"}]:
                self.assertEqual(client.put(url, headers=h, json=first.json()).status_code, 412)
                self.assertEqual(client.delete(url, headers=h).status_code, 412)
            self.assertEqual(client.post(url + "/run", headers=old).status_code, 412)
            for data in ({"profile": first.json()}, {"profile_name": "daily"}):
                self.assertEqual(client.post("/api/run", headers=old, json=data).status_code, 412)
            self.assertEqual(store.load("daily").description, "modified elsewhere")
            current = {"If-Match": saved.headers["etag"]}
            self.assertEqual(client.delete(url, headers=current).status_code, 200)
            self.assertEqual(client.put(url, headers=current, json=body).status_code, 412)
            self.assertEqual(store.list_names(), [])

    def test_put_profile_persists_adb_instance_options(self):
        with tempfile.TemporaryDirectory() as directory:
            store, client = self._client(Path(directory))

            response = client.put("/api/profiles/daily", json={
                "name": "daily",
                "adb": {
                    "address": "127.0.0.1:5555",
                    "adb_path": "adb",
                    "client_type": "Official",
                    "touch_mode": "maatouch",
                    "deployment_with_pause": True,
                    "adb_lite_enabled": True,
                    "kill_adb_on_exit": True,
                },
                "tasks": [],
            })
            loaded = store.load("daily")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(loaded.adb.touch_mode, "maatouch")
        self.assertTrue(loaded.adb.deployment_with_pause)
        self.assertTrue(loaded.adb.adb_lite_enabled)
        self.assertTrue(loaded.adb.kill_adb_on_exit)

    def test_get_profile_keeps_builtin_disabled_tasks_visible(self):
        with tempfile.TemporaryDirectory() as directory:
            store, client = self._client(Path(directory))
            store.save(Profile(
                name="daily",
                tasks=[
                    TaskDefinition(id="startup", type="StartUp", enabled=True),
                    TaskDefinition(id="award", type="Award", enabled=True),
                ],
            ))

            response = client.get("/api/profiles/daily")

        self.assertEqual(response.status_code, 200)
        tasks = response.json()["tasks"]
        self.assertEqual([task["id"] for task in tasks[:9]], [
            "startup",
            "award",
            "recruit",
            "infrast",
            "fight",
            "remaining-sanity",
            "mall",
            "roguelike",
            "reclamation",
        ])
        self.assertEqual([task["id"] for task in tasks if task["enabled"]], ["startup", "award"])

    def test_put_profile_preserves_user_task_order(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store, client = self._client(root)
            response = client.put("/api/profiles/daily", json={
                "name": "daily",
                "tasks": [
                    {"id": "award", "type": "Award", "enabled": True},
                    {"id": "startup", "type": "StartUp", "enabled": True},
                    {"id": "custom-1", "type": "Custom", "enabled": True},
                ],
            })

            saved = store.load("daily")

        self.assertEqual(response.status_code, 200)
        self.assertEqual([task.id for task in saved.tasks[:3]], ["award", "startup", "custom-1"])

    def test_put_profile_persists_builtin_disabled_tasks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store, client = self._client(root)
            response = client.put("/api/profiles/daily", json={
                "name": "daily",
                "tasks": [{"id": "award", "type": "Award", "enabled": True}],
            })

            saved = store.load("daily")

        self.assertEqual(response.status_code, 200)
        self.assertIn("roguelike", [task.id for task in saved.tasks])
        self.assertFalse(next(task for task in saved.tasks if task.id == "roguelike").enabled)

    def _client(self, root: Path):
        events = EventBus()
        store = ProfileStore(root / "profiles")
        app = FastAPI()
        app.include_router(create_api_router(
            store,
            MaaRunnerService(DryRunMaaAdapter(), events),
            events,
            project_root=root,
        ))
        return store, TestClient(app)


class TemplateApiTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("app.mapper.resolve_maa_root", return_value=root))
        self.enterContext(patch("app.mapper.stage_availability", return_value={"1-7": True}))
        self.store = ProfileStore(root / "profiles")
        events = EventBus()
        adapter = DryRunMaaAdapter()
        adapter.connect = AsyncMock(side_effect=AssertionError("never connect during profile management"))
        self.addCleanup(adapter.connect.assert_not_awaited)
        self.runner = MaaRunnerService(adapter, events)
        self.scheduler = SchedulerService(events, root / "scheduler.json", profile_store=self.store)
        self.remote = RemoteControlService(root / "remote.json", self.store, self.runner, events)
        app = FastAPI()
        app.include_router(create_api_router(self.store, self.runner, events, scheduler=self.scheduler, remote=self.remote))
        self.client = self.enterContext(TestClient(app))
        self.source = Profile(name="old", display_name="早班", description="sensitive-text", tasks=[
            TaskDefinition(id="foo", type="Fight", params={"times": 5, "stage": "1-7", "use_stone": True, "stone": 4}),
            TaskDefinition(id="bar", type="Award", params={"recruit": True, "daily": True}),
        ])
        self.source.adb.address = "sensitive-device"
        self.store.save(self.source)
        self.payload = {"name": "new", "display_name": "新配置", "document": self.source.model_dump_json()}
        self.url = "/api/profile-import/"
        self.create = {"If-None-Match": "*"}

    def preview(self):
        response = self.client.post(self.url + "preview", json=self.payload)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn("sensitive", response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(self.store.list_names(), ["old"])
        return {**self.payload, "plan_id": response.json()["plan_id"]}

    def test_saved_export_checks_versions_and_labels_do_not_move_the_ledger(self):
        url = "/api/profiles/old"
        old = self.client.get(url)
        self.assertEqual(self.client.get("/api/profiles").json(), {"profiles": ["old"], "display_names": {"old": "早班"}})
        headers = {"If-Match": old.headers["etag"]}
        self.assertEqual(self.client.post(url + "/template").status_code, 412)
        template = self.client.post(url + "/template", headers=headers)
        self.assertEqual(template.status_code, 200)
        self.assertNotIn("sensitive", template.text)
        self.assertNotIn("早班", template.text)
        self.assertEqual(template.json()["document"]["tasks"][0]["params"]["times"], 5)
        saved = self.client.put(url, json={**old.json(), "display_name": " 晚班 "}, headers=headers)
        self.assertEqual(saved.json()["display_name"], "晚班")
        self.assertEqual(profile_identity(self.store.load("old")), profile_identity(self.source))
        self.assertEqual(self.client.post(url + "/template", headers=headers).status_code, 412)
        self.payload["document"] = json.dumps(template.json()["document"])
        self.preview()

    def test_task_copy_checks_source_and_destination_without_switching_or_running(self):
        self.store.save(Profile(name="existing", tasks=[TaskDefinition(id="wake", type="StartUp")]))
        url = "/api/profiles/old/task-copy/"
        headers = {"If-Match": self.client.get("/api/profiles/old").headers["etag"]}
        body = dict(target="existing", task_id="foo")
        self.assertEqual(self.client.post(url + "preview", json=body).status_code, 412)
        preview = self.client.post(url + "preview", headers=headers, json=body)
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(preview.headers["cache-control"], "no-store")
        self.assertNotIn("sensitive", preview.text)
        self.assertNotIn("1-7", preview.text)
        self.assertEqual(len(preview.json()["rows"]), 1)
        request = dict(body, target_etag=preview.json()["target_etag"], position=1)
        for changes in (dict(position=True), dict(position=0), dict(params="sensitive"), dict(target_etag="*")):
            invalid = self.client.post(url + "apply", headers=headers, json={**request, **changes})
            self.assertEqual(invalid.status_code, 400)
            self.assertNotIn("sensitive", invalid.text)
        with patch.object(self.runner, "is_running", return_value=True):
            self.assertEqual(self.client.post(url + "apply", headers=headers, json=request).status_code, 409)
        self.assertEqual(len(self.store.load("existing").tasks), 1)
        response = self.client.post(url + "apply", headers=headers, json=request)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["target_etag"], self.client.get("/api/profiles/existing").headers["etag"])
        copied = self.store.load("existing").tasks[1]
        self.assertFalse(copied.enabled)
        self.assertEqual(copied.params, self.source.tasks[0].params)
        self.assertEqual(self.client.post(url + "apply", headers=headers, json=request).status_code, 409)
        self.assertEqual(self.source, self.store.load("old"))
        self.store.save(self.source.model_copy(update={"description": "changed"}))
        self.assertEqual(self.client.post(url + "apply", headers=headers, json=request).status_code, 412)

    def test_full_projection_round_trip_is_create_only_and_mapper_resource_safe(self):
        body = self.preview()
        for headers in ({}, {"If-None-Match": "old"}, {**self.create, "If-Match": "*"}):
            self.assertEqual(self.client.post(self.url + "create", headers=headers, json=body).status_code, 412)
        response = self.client.post(self.url + "create", headers=self.create, json=body)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"name": "new", "display_name": "新配置"})
        self.assertEqual(self.client.post(self.url + "create", headers=self.create, json=body).status_code, 412)
        loaded = self.client.get("/api/profiles/new")
        self.assertEqual(loaded.headers["etag"], response.headers["etag"])
        profile = Profile.model_validate(loaded.json())
        self.assertEqual([task.type for task in profile.tasks], ["Fight", "Award"])
        self.assertTrue(all(task_to_append_call(task) is None for task in profile.tasks))
        fight, award = [task_to_append_call(task.model_copy(update={"enabled": True})).params for task in profile.tasks]
        self.assertEqual([fight[k] for k in ("times", "stone", "medicine", "medicine_expire_days")], [5, 0, 0, 0])
        self.assertFalse(award["recruit"])
        self.assertNotIn("sensitive", loaded.text)
        self.assertEqual(self.source, self.store.load("old"))

    def test_validation_redacts_input_and_late_bindings_invalidate_previews(self):
        for changes in ({"document": {"secret": "sensitive"}}, {"private": "sensitive"}, {"document": "{sensitive"}):
            invalid = self.client.post(self.url + "preview", json={**self.payload, **changes})
            self.assertEqual(invalid.status_code, 400)
            self.assertNotIn("sensitive", invalid.text)
        body = self.preview()
        for change in ({"display_name": "changed"}, {"document": body["document"] + " "}):
            self.assertEqual(self.client.post(self.url + "create", headers=self.create, json={**body, **change}).status_code, 409)
        self.remote.update_config(RemoteControlConfig(enabled=False, profile_name="NEW"))
        self.assertEqual(self.client.post(self.url + "create", headers=self.create, json=body).status_code, 409)
        self.remote.update_config(RemoteControlConfig(enabled=False, profile_name=""))
        self.scheduler.update_config(SchedulerConfig(slots=[TimerSlot(enabled=False, profile_name="new")]))
        self.assertEqual(self.client.post(self.url + "create", headers=self.create, json=body).status_code, 409)
        self.assertEqual(self.client.put("/api/profiles/new", headers=self.create, json={"name": "new"}).status_code, 409)
        self.remote.update_config(RemoteControlConfig(enabled=False, profile_name="old"))
        url = "/api/profiles/old"
        tag = self.client.get(url).headers["etag"]
        self.assertEqual(self.client.delete(url, headers={"If-Match": tag}).status_code, 409)
        self.assertEqual(self.store.list_names(), ["old"])


if __name__ == "__main__":
    unittest.main()
