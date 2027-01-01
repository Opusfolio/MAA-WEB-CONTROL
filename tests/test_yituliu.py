"""No real tokens, devices or external requests."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import create_api_router
from app.events import EventBus
from app.models import Profile
from app.runner import DryRunMaaAdapter, MaaRunnerService
from app.storage import ProfileStore
from app.tools_state import read_completed_roster, read_tools_state, record_recognition
from app.yituliu import MAX_RESPONSE


SECRET = "test-value-not-for-storage"
KEY = "char_002_amiya"
OP = dict(id=KEY, name=SECRET, level=65, evolvePhase=2, potentialRank=3, mainSkillLevel=7,
          skills=[dict(level=2, id=SECRET), dict(level=3)], equips=[dict(type="X",level=2),dict(type=SECRET,level=1)])
URL = "/api/tools/yituliu?profile_name=daily"


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = ProfileStore(self.root / "data/profiles")
        self.profile = self.store.save(Profile(name="daily"))
        events, adapter = EventBus(), DryRunMaaAdapter()
        adapter._core_dir = self.root
        self.adapter = adapter
        file = self.root / "resource/battle_data.json"
        file.parent.mkdir()
        file.write_text(json.dumps({"chars": {KEY: {"name": "阿米娅", "profession": "CASTER"}}}))
        app = FastAPI()
        app.include_router(create_api_router(self.store, MaaRunnerService(adapter, events), events, project_root=self.root))
        self.client = self.enterContext(TestClient(app))
        self.get = "/api/tools/state?profile_name=daily"
        self.identity = self.client.get(self.get).json()["identity"]
        self.headers = {"X-MAA-Tools-Identity": self.identity,
                        "If-Match": self.client.get("/api/profiles/daily").headers["etag"]}
        self.connection = self.enterContext(patch("app.yituliu.http.client.HTTPSConnection"))
        self.reply = self.connection.return_value.getresponse.return_value
        self.reply.status = 200
        self.respond([OP, {"id":"char_99999_future"}])

    def respond(self, rows, code=200):
        self.reply.read.return_value = json.dumps({"code":code, "msg":SECRET, "data":rows}).encode()

    def send(self, version="", token=SECRET):
        response = self.client.post(URL, headers=self.headers, json={"token":token,"version":version})
        self.assertNotIn(SECRET, response.text)
        self.assertFalse(self.adapter.is_connected)
        return response

    def test_read_only_storage_scope_and_clear(self):
        record_recognition(self.root, self.identity, "operbox", {"own":[]}, "2026-09-11T10:00:00Z")
        before = self.client.get(self.get).json()["operbox"]
        response = self.send()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("no-store", response.headers["cache-control"])
        self.connection.assert_called_once_with("backend.yituliu.cn", timeout=12)
        request = self.connection.return_value.request.call_args
        self.assertEqual(request.args, ("GET", "/open-api/operator/info"))
        self.assertEqual(request.kwargs["headers"]["Authorization"], SECRET)
        saved = response.json()["yituliu"]
        self.assertEqual(saved["skipped"], 1)
        self.assertEqual(saved["operators"], [dict(id=KEY, name="阿米娅", level=65, elite=2,
                                                  potential=3, skill=7, mastery=[2,3],modules={"X":2})])
        self.assertNotIn(SECRET, (self.root / "data/tools_state.json").read_text(encoding="utf8"))
        self.client.put(self.get, json={"yituliu":{}, "_yituliu":{}})
        self.assertEqual(self.client.get(self.get).json()["operbox"], before)
        self.assertEqual(self.client.get(self.get).json()["yituliu"], saved)
        self.assertIsNone(read_completed_roster(self.root, self.identity))
        self.assertNotIn("yituliu", self.client.get("/api/tools/state").json())
        self.assertNotIn("yituliu", read_tools_state(self.root, identity="other"))
        self.assertEqual(self.send().status_code, 409)
        self.assertEqual(self.client.post(URL, headers=self.headers, json={"clear":True,"version":""}).status_code, 409)
        self.connection.reset_mock()
        clear = self.client.post(URL, headers=self.headers, json={"clear":True, "version":saved["version"]})
        self.assertIsNone(clear.json()["yituliu"])
        self.assertNotIn("yituliu", self.client.get(self.get).json())
        self.connection.assert_not_called()

    def test_export_ids_preserve_slot_order_and_reject_free_text_or_echoed_tokens(self):
        good = dict(OP, skills=[{"level": 1, "id": "skcom_quickattack1", "name": SECRET},
                                {"level": 3, "id": "skchr_amiya_2"}],
                    equips=[{"type": "X", "level": 2, "id": "uniequip_002_amiya", "name": SECRET}])
        self.respond([good])
        saved = self.send().json()["yituliu"]
        row = saved["operators"][0]
        self.assertEqual(row["skill_ids"], ["skcom_quickattack1", "skchr_amiya_2"])
        self.assertEqual(row["module_ids"], {"X": "uniequip_002_amiya"})
        for bad in ("skchr_other_1", "skchr_amiya_2", SECRET, "skcom_private", "skchr_amiya_1\n"):
            self.respond([dict(good, skills=[dict(id=bad, level=1), good["skills"][1]],
                               equips=[dict(type="X", level=2, id="uniequip_001_other")])])
            saved = self.send(saved["version"], token="private").json()["yituliu"]
            entry = saved["operators"][0]
            self.assertNotIn("skill_ids", entry)
            self.assertNotIn("module_ids", entry)
            self.assertEqual(entry["mastery"], [1, 3])
            self.assertEqual(entry["modules"], {"X": 2})

    def test_failures_preserve_last_good_record(self):
        record = self.send().json()["yituliu"]
        for rows, code in (([], 20010), ([], 20027), ([], 200), ([OP, OP], 200), ([{"id":"missing"}], 200),
                           ([dict(OP,level=False)], 200), ([dict(OP,evolvePhase=5)], 200), (None, 200)):
            self.respond(rows, code)
            self.assertEqual(self.send(record["version"]).status_code, 400)
        for raw in (b"not JSON", b"0" * (MAX_RESPONSE + 1)):
            self.reply.read.return_value = raw
            self.assertEqual(self.send(record["version"]).status_code, 400)
        self.respond([OP])
        self.reply.status = 302
        self.connection.reset_mock()
        self.assertEqual(self.send(record["version"]).status_code, 400)
        self.assertEqual(self.connection.return_value.request.call_count, 1)
        self.reply.status = 200
        self.reply.read.side_effect = TimeoutError(SECRET)
        self.assertEqual(self.send(record["version"]).status_code, 400)
        self.assertEqual(self.client.get(self.get).json()["yituliu"], record)

    def test_no_auth_leak_and_conflict_while_reading(self):
        self.assertEqual(self.send(token=SECRET+"\r\nOther: x").status_code, 400)
        for headers, raw in (({}, "{}"), (self.headers, SECRET), (self.headers, json.dumps({"token":SECRET}))):
            result = self.client.post(URL, headers=headers, content=raw)
            self.assertIn(result.status_code, [400,409])
            self.assertNotIn(SECRET, result.text)
        self.connection.assert_not_called()

        def switch(*_):
            self.profile.adb.address = "127.0.0.1:7654"
            self.store.save(self.profile)
            return json.dumps({"code":200,"data":[OP]}).encode()
        self.reply.read.side_effect = switch
        self.assertEqual(self.send().status_code, 412)
        self.assertNotIn("yituliu", read_tools_state(self.root, identity=self.identity))
        self.assertNotIn("yituliu", self.client.get(self.get).json())
