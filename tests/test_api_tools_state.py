import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import create_api_router
from app.events import EventBus
from app.models import Profile
from app.runner import DryRunMaaAdapter, MaaRunnerService
from app.storage import ProfileStore


def build_client(root: Path):
    events = EventBus()
    runner = MaaRunnerService(DryRunMaaAdapter(), events)
    store = ProfileStore(root / "data" / "profiles")
    app = FastAPI()
    app.include_router(create_api_router(store, runner, events, project_root=root))
    return TestClient(app)


class ToolsStateApiTest(unittest.TestCase):
    def test_scope_is_derived_from_saved_profile_and_rejects_stale_results(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = ProfileStore(root / "data" / "profiles")
            profile = store.save(Profile(name="test"))
            client = build_client(root)
            url = "/api/tools/state?profile_name=test"
            first = client.get(url).json()["identity"]
            headers = {"If-Match": client.get("/api/profiles/test").headers["ETag"]}
            self.assertEqual(client.get(url, headers=headers).json()["identity"], first)
            result = client.put(url, json={"depot": {"items": []}, "recruit": {"tags": ["治疗"]}})
            self.assertEqual(result.json(), {"recruit": {"tags": ["治疗"]}})
            profile.adb.client_type = "YoStarJP"
            store.save(profile)
            self.assertEqual(client.get(url, headers=headers).status_code, 412)
            self.assertEqual(client.put(url + "&identity=" + first, json={"recruit": {}}).status_code, 409)
            self.assertNotIn("recruit", client.get(url).json())
            self.assertEqual(client.get("/api/tools/state").json(), {})
            self.assertEqual(client.get("/api/tools/state?profile_name=missing").status_code, 404)

    def test_offline_recruit_never_dispatches_an_adapter_run(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(MaaRunnerService, "run_external") as run:
            root = Path(directory)
            client = build_client(root)
            (root / "resource").mkdir()
            (root / "resource" / "recruitment.json").write_text(json.dumps({
                "tags": {"治疗": "治疗"},
                "operators": [{"id": "1", "name": "测试", "rarity": 3, "tags": ["治疗"]}],
            }), encoding="utf-8")
            with patch("app.api.resolve_maa_root", return_value=root):
                url = "/api/tools/recruit/calculate"
                data = client.post(url, json={"client_type": "Bilibili", "tags": ["治疗"]}).json()
                self.assertEqual(data["combinations"][0]["level"], 3)
                self.assertEqual(client.post(url, json={"tags": ["治疗", "治疗"]}).status_code, 400)
            run.assert_not_called()

    def test_state_round_trips_and_merges(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            client = build_client(root)

            self.assertEqual(client.get("/api/tools/state").json(), {})

            client.put("/api/tools/state", json={"depot": {"items": [{"itemId": "30011", "count": 5}]}})
            client.put("/api/tools/state", json={"operbox": {"own": [{"name": "阿米娅"}]}})
            state = client.get("/api/tools/state").json()

            self.assertEqual(state["depot"]["items"][0]["itemId"], "30011")
            self.assertEqual(state["operbox"]["own"][0]["name"], "阿米娅")
            self.assertTrue((root / "data" / "tools_state.json").exists())

    def test_unknown_keys_are_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            client = build_client(Path(directory))

            client.put("/api/tools/state", json={"evil": {"x": 1}, "depot": {"items": []}})

            self.assertEqual(set(client.get("/api/tools/state").json()), {"depot"})


class CopilotUploadTest(unittest.TestCase):
    def test_upload_writes_json_to_server(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            client = build_client(root)

            response = client.post(
                "/api/copilot/upload",
                json={"name": "CV-EX-1.json", "content": json.dumps({"stage_name": "CV-EX-1"})},
            )
            payload = response.json()

            self.assertTrue(payload["ok"])
            written = Path(payload["path"])
            self.assertTrue(written.exists())
            self.assertEqual(json.loads(written.read_text(encoding="utf-8"))["stage_name"], "CV-EX-1")

    def test_upload_rejects_invalid_json(self):
        with tempfile.TemporaryDirectory() as directory:
            client = build_client(Path(directory))

            response = client.post("/api/copilot/upload", json={"name": "x.json", "content": "not json"})

            self.assertEqual(response.status_code, 400)

    def test_upload_strips_directory_traversal(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            client = build_client(root)

            payload = client.post(
                "/api/copilot/upload",
                json={"name": "../../evil.json", "content": "{}"},
            ).json()

            self.assertEqual(Path(payload["path"]).parent, root / "data" / "copilot_upload")
            self.assertEqual(payload["name"], "evil.json")


class AdbDetectTest(unittest.TestCase):
    def test_detect_reports_online_devices(self):
        with tempfile.TemporaryDirectory() as directory:
            client = build_client(Path(directory))

            class Result:
                def __init__(self, stdout="", stderr=""):
                    self.stdout = stdout
                    self.stderr = stderr
                    self.returncode = 0

            def fake_run(args, **kwargs):
                if args[1] == "devices":
                    return Result("List of devices attached\n127.0.0.1:5555\tdevice\n")
                return Result("")

            with patch("app.api.subprocess.run", side_effect=fake_run):
                payload = client.post("/api/adb/detect").json()

            self.assertTrue(payload["ok"])
            self.assertEqual(payload["address"], "127.0.0.1:5555")

    def test_detect_reports_failure_without_devices(self):
        with tempfile.TemporaryDirectory() as directory:
            client = build_client(Path(directory))

            class Empty:
                stdout = "List of devices attached\n"
                stderr = ""
                returncode = 0

            with patch("app.api.subprocess.run", return_value=Empty()):
                payload = client.post("/api/adb/detect").json()

            self.assertFalse(payload["ok"])
            self.assertIn("未检测到", payload["message"])


if __name__ == "__main__":
    unittest.main()
