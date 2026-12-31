import tempfile
import unittest
from pathlib import Path
from subprocess import CompletedProcess, TimeoutExpired
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import _detect_adb_devices, create_api_router
from app.events import EventBus
from app.logs import MaaLogService
from app.models import AdbConfig, Profile
from app.runner import DryRunMaaAdapter, MaaRunnerService
from app.storage import ProfileStore


class RedroidApiTest(unittest.TestCase):
    def test_redroid_status_reports_running_container(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProfileStore(Path(directory))
            events = EventBus()
            logs = MaaLogService(events)
            runner = MaaRunnerService(DryRunMaaAdapter(), events, logs)
            app = FastAPI()
            app.include_router(create_api_router(store, runner, events, logs))

            with patch("app.api.subprocess.run") as run:
                run.return_value.stdout = "running|true\n"
                run.return_value.stderr = ""
                run.return_value.returncode = 0
                response = TestClient(app).get("/api/redroid/status")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["available"])
        self.assertEqual(payload["container"], "redroid")
        self.assertIn("running", payload["message"])

    def test_redroid_status_handles_missing_container(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProfileStore(Path(directory))
            events = EventBus()
            logs = MaaLogService(events)
            runner = MaaRunnerService(DryRunMaaAdapter(), events, logs)
            app = FastAPI()
            app.include_router(create_api_router(store, runner, events, logs))

            with patch("app.api.subprocess.run") as run:
                run.return_value.stdout = ""
                run.return_value.stderr = "Error: No such object: redroid\n"
                run.return_value.returncode = 1
                response = TestClient(app).get("/api/redroid/status")

        payload = response.json()
        self.assertFalse(payload["available"])
        self.assertIn("不存在", payload["message"])

    def test_redroid_status_handles_missing_docker_command(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProfileStore(Path(directory))
            events = EventBus()
            logs = MaaLogService(events)
            runner = MaaRunnerService(DryRunMaaAdapter(), events, logs)
            app = FastAPI()
            app.include_router(create_api_router(store, runner, events, logs))

            with patch("app.api.subprocess.run", side_effect=FileNotFoundError()):
                response = TestClient(app).get("/api/redroid/status")

        payload = response.json()
        self.assertFalse(payload["available"])
        self.assertIn("docker", payload["message"])


class AdbApiTest(unittest.TestCase):
    def test_detect_filters_placeholder_and_duplicate_serials_without_guessing_a_target(self):
        profile = Profile(name="daily", adb=AdbConfig(address="second"))
        listing = ("List of devices attached\n1234567890ABCDEF\tdevice\nfirst\tdevice\n"
                   "second\tdevice\nfirst\tdevice\nother\toffline\nprivate\tunauthorized\n")
        with patch("app.api.ADB_PROBE_PORTS", []), patch("app.api.subprocess.run") as run:
            run.return_value = CompletedProcess([], 0, listing)
            result = _detect_adb_devices(profile)
            self.assertEqual(result["devices"], ["first", "second"])
            self.assertTrue(result["requires_selection"])
            self.assertEqual(result["address"], "")
            self.assertEqual(profile.adb.address, "second")
            run.return_value = CompletedProcess([], 0, "1234567890ABCDEF\tdevice\n")
            self.assertFalse(_detect_adb_devices(profile)["ok"])

    def test_probe_rechecks_online_state_even_on_ambiguous_output_or_timeout(self):
        with patch("app.api.ADB_PROBE_PORTS", [5555]), patch("app.api.subprocess.run") as run:
            for probe in [CompletedProcess([], 0, "connected to 127.0.0.1:5555"),
                          CompletedProcess([], 1, "not connected to 127.0.0.1:5555"), TimeoutExpired("adb", 3)]:
                run.side_effect = [CompletedProcess([], 0, "gone\tdevice\n"), probe,
                                   CompletedProcess([], 0, "127.0.0.1:5555\toffline\nonly\tdevice\n")]
                result = _detect_adb_devices(None)
                self.assertEqual(result["devices"], ["only"])
                self.assertEqual(result["address"], "only")
                self.assertFalse(result["requires_selection"])
            run.side_effect = [CompletedProcess([], 1, "ignored\tdevice\n")]
            self.assertFalse(_detect_adb_devices(None)["ok"])

    def test_detect_and_screenshot_use_selected_saved_transport(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        wrapper, fast = directory / "bridge", directory / "fast"
        for executable in (wrapper, fast):
            executable.touch()
            executable.chmod(0o700)
        self.enterContext(patch.dict("os.environ", MAA_WEB_ADB_PATH=str(wrapper),
                                     MAA_WEB_FAST_ADB_PATH=str(fast), MAA_WEB_ADB_CAPTURE_DIR=str(directory)))
        store = ProfileStore(directory / "profiles")
        events = EventBus()
        logs = MaaLogService(events)
        runner = MaaRunnerService(DryRunMaaAdapter(), events, logs)
        runner._profile = Profile(name="previous")
        store.save(runner._profile)
        store.save(Profile(name="daily"))
        app = FastAPI()
        app.include_router(create_api_router(store, runner, events, logs))
        client = self.enterContext(TestClient(app))
        original = client.get("/api/profiles/daily")
        self.assertEqual(original.headers["X-MAA-ADB-Bridge"], "ready")
        self.assertNotIn(str(wrapper), original.text)
        profile = original.json()
        profile["adb"]["connect_config"] = {"preset": "ModifiedADB"}
        old = {"If-Match": original.headers["ETag"]}
        saved = client.put("/api/profiles/daily", headers=old, json=profile)
        self.assertEqual(saved.status_code, 200)
        headers = {"If-Match": saved.headers["ETag"]}
        self.assertEqual(client.get("/api/profiles/daily").json()["adb"], profile["adb"])
        url = "/api/adb/detect?profile_name=daily"
        with patch("app.api.subprocess.run") as run, patch("app.api.ADB_PROBE_PORTS", []):
            self.assertEqual(client.post(url, headers=old).status_code, 412)
            run.assert_not_called()
            run.return_value.stdout = "List of devices attached\ndevice\tdevice\n"
            run.return_value.returncode = 0
            self.assertTrue(client.post(url, headers=headers).json()["ok"])
            self.assertEqual(run.call_args.args[0], [str(wrapper), "devices"])
        class Connected:
            is_connected = True
            get_image = AsyncMock(return_value=b"png")
            connection_target = ("adb", "127.0.0.1:5555", "Official")
        runner.set_adapter(Connected())
        url = "/api/adb/test-screenshot?profile_name=daily"
        self.assertFalse(client.post(url, headers=headers).json()["ok"])
        runner.adapter.get_image.assert_not_called()
        runner.adapter.connection_target = (str(wrapper), "127.0.0.1:5555", "Official")
        self.assertTrue(client.post(url, headers=headers).json()["ok"])

        async def reconnect():
            runner.adapter.connection_target = ("adb", "127.0.0.1:5555", "Official")
            return b"png"
        runner.adapter.get_image = reconnect
        self.assertFalse(client.post(url, headers=headers).json()["ok"])

    def test_detection_keeps_general_adb_without_retired_probes(self):
        from app.api import ADB_PROBE_PORTS

        self.assertIn(5555, ADB_PROBE_PORTS)
        self.assertTrue({5557, 7555, 16384}.isdisjoint(ADB_PROBE_PORTS))

    def test_adb_devices_reports_configured_profile_device(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProfileStore(Path(directory))
            events = EventBus()
            logs = MaaLogService(events)
            runner = MaaRunnerService(DryRunMaaAdapter(), events, logs)
            profile = Profile(name="daily", adb=AdbConfig(address="127.0.0.1:5555", adb_path="adb"))
            store.save(profile)
            runner._profile = profile
            app = FastAPI()
            app.include_router(create_api_router(store, runner, events, logs))
            output = "List of devices attached\n127.0.0.1:5555\tdevice\n"

            with patch("app.api.subprocess.run") as run:
                run.return_value.stdout = output
                run.return_value.stderr = ""
                run.return_value.returncode = 0
                response = TestClient(app).get("/api/adb/devices")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["available"])
        self.assertEqual(payload["message"], "ADB 已连接：127.0.0.1:5555")
        self.assertEqual(payload["devices"], ["127.0.0.1:5555 (device)"])

    def test_adb_test_screenshot_includes_connection_benchmark(self):
        class ScreenshotAdapter:
            connection_metrics = {"fps": 48, "cost": {"min": 2, "avg": 7, "max": 13, "fault_times": 1}}
            screenshot_benchmark = {
                "kind": "screenshot",
                "method": "RawBySocket",
                "cost": 41,
                "alternatives": [{"method": "RawByNc", "cost": "931"}],
            }

            async def get_image(self):
                return b"png"

        with tempfile.TemporaryDirectory() as directory:
            store = ProfileStore(Path(directory))
            events = EventBus()
            logs = MaaLogService(events)
            runner = MaaRunnerService(ScreenshotAdapter(), events, logs)
            app = FastAPI()
            app.include_router(create_api_router(store, runner, events, logs))
            response = TestClient(app).post("/api/adb/test-screenshot")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["size"], 3)
        self.assertEqual(payload["benchmark"]["method"], "RawBySocket")
        self.assertEqual(payload["benchmark"]["alternatives"][0]["cost"], "931")
        self.assertEqual(payload["metrics"], ScreenshotAdapter.connection_metrics)
        runner.adapter.is_connected = False
        failed = TestClient(app).post("/api/adb/test-screenshot").json()
        self.assertFalse(failed["ok"])
        self.assertNotIn("metrics", failed)


if __name__ == "__main__":
    unittest.main()
