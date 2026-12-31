from __future__ import annotations

import asyncio
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import BadZipFile

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import create_api_router
from app.events import EventBus
from app.models import Profile
from app.runner import DryRunMaaAdapter, MaaRunnerService
from app.storage import ProfileStore
from app.update_service import UpdateService
from app.version import WEB_VERSION


class CoreUpdateBackgroundTest(unittest.TestCase):
    def test_resource_update_reports_only_after_native_reload_and_sanitizes_failure(self):
        async def run(root, outcome):
            service = make_service(root)
            adapter = service._runner.adapter
            adapter._core_dir = root
            adapter._asst_cls = object()
            service._last_result = {"resource": {"has_update": True}}
            seen = []

            def reload(core, profile):
                seen.append((core, profile.adb.client_type, service.state["resource_action"]["progress"]["stage"],
                             [e.type for e in service._events.recent()]))
                if isinstance(outcome, Exception):
                    raise outcome
                return outcome

            adapter._load_resources = reload
            service._update_resource_sync = lambda client, _: service._resource_updated(client)
            result = await service.update_resource("YoStarJP")
            self.assertEqual(seen, [(adapter._asst_cls, "YoStarJP", "reload", [])])
            success = outcome is True
            self.assertEqual(result["ok"], success)
            self.assertEqual(result["state"], "completed" if success else "failed")
            self.assertNotIn("resource", service.state)
            event = "update.resource.updated" if success else "update.resource.failed"
            self.assertEqual([e.type for e in service._events.recent()], [event])
            entry = service.history.snapshot()["entries"][0]
            self.assertEqual(entry["status"], "ok" if success else "failed")
            if not success:
                for item in (result, service.state["resource_action"], entry):
                    self.assertEqual(item["stage"], "reload")
                    self.assertEqual(item["reason"], "reload_failed")
                self.assertIn("文件已安装", result["message"])
                self.assertIn("重载失败", result["message"])
                self.assertNotIn("private-path", repr((result, service._events.recent(), entry, service.state)))
            else:
                self.assertIn("重载成功", result["message"])

        for outcome in (False, None, RuntimeError("private-path"), True):
            with self.subTest(outcome=outcome), tempfile.TemporaryDirectory() as directory:
                asyncio.run(run(Path(directory), outcome))

    def test_automatic_resource_reload_failure_does_not_restore_the_old_candidate(self):
        async def run(root):
            (root / "resource").mkdir()
            service = make_service(root)
            adapter = service._runner.adapter
            adapter._core_dir = root
            adapter._asst_cls = object()
            adapter._load_resources = Mock(return_value=False)
            service._config.update_source = "MirrorChyan"
            service._config.auto_install_update_package = True
            service._check_updates_sync = lambda *_: {
                "core":{"ok": True, "has_update": False},
                "resource":{"ok": True, "has_update": True, "url":"private-url", "source":"MirrorChyan"}}
            service._install_mirror_resource = lambda _, url, client: service._resource_updated(client)
            result = await service.check_and_auto_update("Official", reason="startup")
            self.assertEqual(result["resource_action"]["reason"], "reload_failed")
            self.assertNotIn("resource", result)
            self.assertNotIn("private-url", repr(result))
            self.assertEqual(service.history.snapshot()["entries"][0]["trigger"], "automatic")
            self.assertNotIn("update.resource.updated", [e.type for e in service._events.recent()])

        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(Path(directory)))

    def test_cold_update_defers_resource_loading_and_preserves_metadata_warnings(self):
        async def run(root):
            service = make_service(root)
            adapter = service._runner.adapter
            adapter._core_dir = root
            adapter._asst_cls = None
            adapter._load_resources = Mock(side_effect=AssertionError("do not load a cold core"))
            adapter._resolve_asst_cls = Mock(side_effect=AssertionError("do not resolve a cold core"))
            service._update_resource_sync = lambda client, _: service._resource_updated(
                client, stage_activity={"ok": False})
            result = await service.update_resource()
            self.assertTrue(result["ok"])
            self.assertIn("待下次连接时加载", result["message"])
            self.assertIn("关卡列表元数据同步失败", result["message"])
            adapter._resolve_asst_cls.assert_not_called()
            adapter._load_resources.assert_not_called()
            self.assertEqual([e.type for e in service._events.recent()],
                             ["update.resource.stage_activity_failed", "update.resource.updated"])

        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(Path(directory)))

    def test_reload_resets_previous_adapter_success_on_incremental_failure(self):
        from app.maa_adapter import OfficialMaaAdapter
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            adapter = OfficialMaaAdapter(root, root, python_dir=None)
            adapter.resources_loaded = True
            core = Mock()
            core.load.side_effect = [True, False]
            with patch.object(adapter, "prepare_inference"), patch(
                    "app.maa_adapter.resource_incremental_roots", return_value=[root / "cache"]):
                self.assertFalse(adapter._load_resources(core, Profile(name="test")))
            self.assertFalse(adapter.resources_loaded)
            self.assertEqual(core.load.call_count, 2)

    def test_web_version_is_available_without_loading_the_core_during_maintenance(self):
        with tempfile.TemporaryDirectory() as directory, patch('app.update_service.get_maa_version_info') as load:
            service = make_service(Path(directory))
            with service._version_lock:
                self.assertEqual(service.version_info(), {'web_version':WEB_VERSION, 'update':{}})
            service._core_action = {'restart_required':True}
            self.assertEqual(service.version_info('YoStarEN')['web_version'], WEB_VERSION)
            self.assertNotIn('core_version', service.version_info('YoStarEN'))
            load.assert_not_called()

    def test_pending_windows_updater_keeps_web_and_core_maintenance_exclusive(self):
        async def run(root):
            service = make_service(root)
            service._restart_callback = Mock()
            service._update_core_sync = Mock(return_value={"ok": True, "updater_started": True})
            result = await service.update_core()
            self.assertTrue(result["restart_required"])
            self.assertFalse(result["restart_scheduled"])
            self.assertTrue(service._core_update_task.done())
            self.assertTrue(service.blocks_web_restart())
            self.assertTrue(service._runner.is_running())
            self.assertFalse(service.start_resource_update()["accepted"])
            self.assertFalse(service.start_core_update()["accepted"])
            service._restart_callback.assert_not_called()

        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(Path(directory)))

    def test_rollback_requires_confirmation_and_is_exclusive_until_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            service = make_service(root)
            service._runner.adapter._core_dir = root / "core"
            service._restart_callback = Mock()
            service._check_updates_sync = Mock(side_effect=AssertionError("offline recovery only"))
            app = FastAPI()
            app.include_router(create_api_router(
                ProfileStore(root / "profiles"), service._runner, EventBus(), update_service=service,
            ))
            url = "/api/update/core/rollback"
            entered, release = threading.Event(), threading.Event()

            def restore(target):
                self.assertEqual(target, root / "core")
                entered.set()
                self.assertTrue(release.wait(4))
                return {"ok": True, "message": "restored"}

            with patch("app.update_service.rollback_core", side_effect=restore) as recovery, TestClient(app) as client:
                for payload in [{}, {"confirm": 1}, {"confirm": True, "path": ".."}]:
                    self.assertEqual(client.post(url, json=payload).status_code, 400)
                try:
                    self.assertTrue(client.post(url, json={"confirm": True}).json()["accepted"])
                    self.assertTrue(entered.wait(2))
                    self.assertTrue(client.post(url, json={"confirm": True}).json()["existing"])
                    self.assertFalse(client.post("/api/update/core", json={}).json()["accepted"])
                    self.assertFalse(client.post("/api/update/resource", json={}).json()["accepted"])
                    with self.assertRaises(RuntimeError):
                        client.portal.call(lambda: service._runner.run(Profile(name="test"), force_start=True))
                finally:
                    release.set()
                client.portal.call(service.stop)
                self.assertEqual(service.state["core_action"]["state"], "restarting")
                service._restart_callback.assert_called_once()
                recovery.assert_called_once()
                service._check_updates_sync.assert_not_called()

    def test_invalid_backup_does_not_restart_and_releases_ownership(self):
        async def run(root):
            service = make_service(root)
            service._restart_callback = Mock()
            with patch("app.update_service.rollback_core", side_effect=RuntimeError("invalid snapshot")):
                self.assertTrue(service.start_core_update(rollback=True)["accepted"])
                await service.stop()
            self.assertEqual(service.state["core_action"]["state"], "failed")
            self.assertFalse(service._runner.is_running())
            service._restart_callback.assert_not_called()

        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(Path(directory)))

    def test_resource_api_does_not_wait_or_start_a_second_writer(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            service = make_service(root)
            started, release = threading.Event(), threading.Event()

            def download(*_):
                started.set()
                if not release.wait(4):
                    raise TimeoutError("request did not return before download")
                return {"ok": True, "message": "done", "version": "new"}

            service._update_resource_sync = Mock(side_effect=download)
            app = FastAPI()
            app.include_router(create_api_router(
                ProfileStore(root / "profiles"), service._runner, EventBus(), update_service=service,
            ))
            with TestClient(app) as client:
                try:
                    response = client.post("/api/update/resource", json={})
                    self.assertEqual(response.status_code, 202)
                    self.assertTrue(started.wait(2))
                    job = response.json()
                    self.assertEqual(job["state"], "running")
                    duplicate = client.post("/api/update/resource", json={}).json()
                    self.assertTrue(duplicate["existing"])
                    self.assertEqual(duplicate["job_id"], job["job_id"])
                    self.assertFalse(client.post("/api/update/core", json={}).json()["accepted"])
                    self.assertEqual(client.get("/api/update/state").json()["resource_action"]["state"], "running")
                finally:
                    release.set()
                client.portal.call(service.stop)
                finished = client.get("/api/update/state").json()["resource_action"]
                self.assertEqual((finished["job_id"], finished["state"]), (job["job_id"], "completed"))
                self.assertFalse(client.post("/api/update/resource", json={}).json()["accepted"])
                service._update_resource_sync.assert_called_once()

    def test_failed_resource_job_is_visible_and_can_be_retried(self):
        async def run(root):
            service = make_service(root)
            service._update_resource_sync = Mock(side_effect=[
                BadZipFile("secret-url"), {"ok": False, "message": "未返回下载链接"}, {"ok": True, "message": "done"},
            ])
            first = await service.update_resource()
            self.assertEqual(first["state"], "failed")
            self.assertIn("BadZipFile", first["message"])
            self.assertNotIn("secret-url", first["message"])
            second = await service.update_resource()
            self.assertEqual(second["state"], "failed")
            self.assertEqual(second["message"], "未返回下载链接")
            self.assertNotEqual(first["job_id"], second["job_id"])
            self.assertEqual((await service.update_resource())["state"], "completed")
            self.assertEqual(service.state["resource_action"]["message"], "done")

        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(Path(directory)))

    def test_stop_drains_resource_download_after_startup_is_cancelled(self):
        async def run(root):
            service = make_service(root)
            started, release = threading.Event(), threading.Event()

            def download(*_):
                started.set()
                return {"ok": release.wait(3), "message": "download"}

            service._update_resource_sync = download
            service._startup_task = asyncio.create_task(service.update_resource())
            self.assertTrue(await asyncio.to_thread(started.wait, 2))
            stopping = asyncio.create_task(service.stop())
            try:
                await asyncio.gather(service._startup_task, return_exceptions=True)
                self.assertFalse(stopping.done())
                self.assertFalse(service.start_resource_update()["accepted"])
            finally:
                release.set()
            await stopping
            self.assertEqual(service.state["resource_action"]["state"], "completed")

        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(Path(directory)))

    def test_linux_startup_download_does_not_install_or_restart_without_auto_install(self):
        with tempfile.TemporaryDirectory() as directory, patch("app.update_service.platform.system", return_value="Linux"):
            root = Path(directory)
            service = make_service(root)
            service._runner.adapter._core_dir = root
            (root / "resource").mkdir()
            service._config.auto_install_update_package = False
            service._download_file = Mock(side_effect=lambda *_: setattr(service._config, "auto_install_update_package", True))
            service._install_core_package = Mock()
            checked = {"core": {"has_update": True, "asset": {"name": "../core.tar.gz", "browser_download_url": "https://example.test/core"}}}
            with patch("app.update_service.start_updater") as updater:
                result = asyncio.run(service.update_core(checked=checked, manual=False))
                updater.assert_not_called()
            self.assertTrue(result["ok"])
            service._download_file.assert_called_once_with("https://example.test/core", root / "cache" / "core.tar.gz")
            service._install_core_package.assert_not_called()

    def test_pending_restart_rejects_new_update_jobs(self):
        async def run(root):
            service = make_service(root)
            service._update_core_sync = Mock(return_value={"ok": True, "restart_scheduled": True})
            self.assertEqual((await service.update_core())["state"], "restarting")
            self.assertFalse(service.start_resource_update()["accepted"])
            self.assertFalse(service.start_core_update()["accepted"])
            self.assertIsNone(service._resource_update_task)

        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(Path(directory)))

    def test_core_update_starts_in_background_and_joins_duplicate_work(self):
        async def run() -> tuple[dict, dict, dict, int]:
            with tempfile.TemporaryDirectory() as directory:
                service = make_service(Path(directory))
                release = asyncio.Event()
                started = 0

                async def run_core_update(_client_type: str, _checked: dict | None, _manual: bool) -> None:
                    nonlocal started
                    started += 1
                    await release.wait()

                service._run_core_update = run_core_update

                accepted = service.start_core_update("Official")
                await asyncio.sleep(0)
                running = service.state["core_action"]
                duplicate = service.start_core_update("Official")

                release.set()
                await service._core_update_task
                return accepted, running, duplicate, started

        accepted, running, duplicate, started = asyncio.run(run())

        self.assertTrue(accepted["accepted"])
        self.assertEqual(running["state"], "running")
        self.assertTrue(duplicate["accepted"])
        self.assertTrue(duplicate["existing"])
        self.assertEqual(started, 1)

    def test_core_update_failure_is_exposed_in_state(self):
        async def run() -> dict:
            with tempfile.TemporaryDirectory() as directory:
                service = make_service(Path(directory))

                def update_core(_client_type: str, _checked: dict | None, _manual: bool) -> dict:
                    raise KeyError("https://example.invalid/file?cdk=secret")

                service._update_core_sync = update_core
                service.start_core_update("Official")
                await asyncio.gather(service._core_update_task, return_exceptions=True)
                return service.state["core_action"]

        action = asyncio.run(run())

        self.assertFalse(action["ok"])
        self.assertEqual(action["state"], "failed")
        self.assertIn("KeyError", action["message"])
        self.assertNotIn("secret", str(action))

    def test_version_polls_do_not_reload_during_resource_or_core_writes(self):
        async def run(root):
            service = make_service(root)
            version = {"core_version": "v1"}
            with patch("app.update_service.get_maa_version_info", return_value=version.copy()) as read:
                self.assertEqual(service.version_info()["core_version"], "v1")
                for operation in ["core", "resource"]:
                    entered, release = threading.Event(), threading.Event()

                    def write(*args):
                        entered.set()
                        return {"ok": release.wait(2), "message": "done"}

                    setattr(service, f"_update_{operation}_sync", write)
                    start = getattr(service, f"start_{operation}_update")
                    self.assertTrue(start()["accepted"])
                    try:
                        self.assertTrue(await asyncio.to_thread(entered.wait, 1))
                        self.assertEqual(service.version_info()["core_version"], "v1")
                        self.assertTrue((await service.check_updates())["checking"])
                        self.assertEqual(read.call_count, 1)
                    finally:
                        release.set()
                    await getattr(service, f"_{operation}_update_task")

        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(Path(directory)))

    def test_automatic_update_joins_existing_manual_update(self):
        async def run() -> tuple[int, dict]:
            with tempfile.TemporaryDirectory() as directory:
                service = make_service(Path(directory))
                release = asyncio.Event()
                started = 0

                async def run_core_update(_client_type: str, _checked: dict | None, _manual: bool) -> None:
                    nonlocal started
                    started += 1
                    await release.wait()
                    service._set_core_action({"ok": True, "state": "completed", "message": "done"})

                service._run_core_update = run_core_update
                service.start_core_update("Official")
                automatic = asyncio.create_task(service.update_core("Official", checked={"core": {}}, manual=False))
                await asyncio.sleep(0)
                release.set()
                result = await automatic
                return started, result

        started, result = asyncio.run(run())

        self.assertEqual(started, 1)
        self.assertEqual(result["state"], "completed")

    def test_stop_waits_for_active_core_update(self):
        async def run() -> tuple[bool, bool]:
            with tempfile.TemporaryDirectory() as directory:
                service = make_service(Path(directory))
                release = asyncio.Event()

                async def run_core_update(_client_type: str, _checked: dict | None, _manual: bool) -> None:
                    await release.wait()

                service._run_core_update = run_core_update
                service.start_core_update("Official")
                stopping = asyncio.create_task(service.stop())
                await asyncio.sleep(0)
                waited = not stopping.done()
                release.set()
                await stopping
                return waited, service._core_update_task.done()

        waited, completed = asyncio.run(run())

        self.assertTrue(waited)
        self.assertTrue(completed)

    def test_stop_cancels_startup_update_before_it_can_create_core_work(self):
        async def run() -> tuple[bool, dict]:
            with tempfile.TemporaryDirectory() as directory:
                service = make_service(Path(directory))
                service._config.startup_update_check = True
                started = asyncio.Event()
                attempted: dict = {}

                async def startup_update(_client_type: str, *, reason: str) -> dict:
                    started.set()
                    try:
                        await asyncio.Event().wait()
                    except asyncio.CancelledError:
                        attempted.update(service.start_core_update("Official"))
                        raise

                service.check_and_auto_update = startup_update
                service.start()
                await started.wait()
                await service.stop()
                return service._startup_task is None, attempted

        producer_stopped, attempted = asyncio.run(run())

        self.assertTrue(producer_stopped)
        self.assertFalse(attempted["accepted"])
        self.assertIn("服务正在停止", attempted["message"])

    def test_core_update_api_returns_accepted_without_waiting_for_completion(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            service = make_service(root)
            service.start_core_update = Mock(return_value={
                "ok": True,
                "accepted": True,
                "state": "running",
                "message": "核心更新已开始",
            })
            app = FastAPI()
            app.include_router(create_api_router(
                ProfileStore(root / "profiles"),
                service._runner,
                EventBus(),
                project_root=root,
                update_service=service,
            ))

            response = TestClient(app).post("/api/update/core", json={"client_type": "Official"})

        self.assertEqual(response.status_code, 202)
        self.assertTrue(response.json()["accepted"])


def make_service(root: Path) -> UpdateService:
    events = EventBus()
    runner = MaaRunnerService(DryRunMaaAdapter(), events)
    return UpdateService(root / "data" / "update_config.json", root / "cache", runner, events)


if __name__ == "__main__":
    unittest.main()
