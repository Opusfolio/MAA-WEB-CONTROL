"""Saved toolbox parameters must not authorize actions or alter recognition evidence."""
import json
import shutil
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import create_api_router
from app.events import EventBus
from app.mini_preferences import PreferenceConflict
from app.models import Profile
from app.runner import DryRunMaaAdapter, MaaRunnerService
from app.storage import ProfileStore
from app.tools_state import record_recognition, save_mini_preference


BADGE = {"mode": "badge", "runs": 12, "attempts": 20, "target": 6}
SHOP = {"other": False, "text": "保留\n旧词；其他", "presets": ["lmd", "stick"]}


class MiniPreferenceTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.store = ProfileStore(self.root / "data" / "profiles")
        self.profile = self.store.save(Profile(name="daily"))
        events = EventBus()
        runner = MaaRunnerService(DryRunMaaAdapter(), events)
        execution = patch.object(runner, "run_external", side_effect=AssertionError("unexpected dispatch"))
        self.run_mock = execution.start()
        self.addCleanup(execution.stop)
        app = FastAPI()
        app.include_router(create_api_router(self.store, runner, events, project_root=self.root))
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.url = "/api/tools/state?profile_name=daily"
        self.identity = self.client.get(self.url).json()["identity"]
        self.headers = {"X-MAA-Tools-Identity": self.identity,
                        "If-Match": self.client.get("/api/profiles/daily").headers["ETag"]}
        self.path = self.root / "data" / "tools_state.json"

    def put(self, kind, settings, version="", headers=None):
        return self.client.put("/api/tools/preferences/" + kind + "?profile_name=daily",
                               json={"version": version, "value": settings},
                               headers=self.headers if headers is None else headers)

    def test_per_group_revisions_and_identity_scope_preserve_recognition(self):
        record_recognition(self.root, self.identity, "recruit", {"tags": ["医疗"]}, "2026-10-11T12:00:00Z")
        before = self.client.get(self.url).json()["recruit"]
        first = self.put("event_shop", SHOP).json()
        self.assertEqual(first["identity"], self.identity)
        self.assertEqual(first["kind"], "event_shop")
        score = {**BADGE, "mode": "score"}
        self.assertEqual(self.put("stronghold", score).json()["value"], score)
        self.assertEqual(self.put("event_shop", SHOP, first["version"]).json()["version"], first["version"])
        latest = self.put("event_shop", {**SHOP, "other": True}, first["version"]).json()
        self.assertNotEqual(latest["version"], first["version"])
        self.assertEqual(self.put("event_shop", SHOP, first["version"]).status_code, 409)
        self.client.put(self.url, json={"mini_preferences": {}, "_mini_preferences": {}, "recruit": {}})
        response = self.client.get(self.url)
        self.assertIn("no-store", response.headers["cache-control"])
        self.assertEqual(response.json()["recruit"], before)
        groups = response.json()["mini_preferences"]
        self.assertEqual(groups["event_shop"]["value"], latest["value"])
        self.assertEqual(groups["stronghold"]["value"], score)
        self.assertEqual(self.client.get("/api/tools/state").json(), {})
        self.profile.adb.address = "127.0.0.1:7777"
        self.store.save(self.profile)
        self.assertNotIn("mini_preferences", self.client.get(self.url).json())
        self.assertEqual(self.put("stronghold", BADGE).status_code, 412)
        self.assertNotIn("127.0.0.1", self.path.read_text(encoding="utf-8"))
        self.run_mock.assert_not_called()

    def test_bad_payloads_and_mismatched_profiles_do_not_write(self):
        for headers in ({}, {"If-Match": self.headers["If-Match"]},
                        {**self.headers, "X-MAA-Tools-Identity": "stale"}):
            self.assertEqual(self.put("stronghold", BADGE, headers=headers).status_code, 409)
        for kind, value in [
            ("depot", {}), ("stronghold", {"mode":"score"}),
            ("stronghold", {**BADGE, "runs": True}), ("stronghold", {**BADGE, "attempts": -1}),
            ("stronghold", {**BADGE, "mode": "score", "target": 2}),
            ("event_shop", {**SHOP, "other": 1}), ("event_shop", {**SHOP, "text": "x"*4097}),
            ("event_shop", {**SHOP, "presets":["lmd","lmd"]}), ("event_shop", {**SHOP, "presets":[{}]}),
            ("event_shop", {**SHOP, "task_names": ["unexpected"]}),
        ]:
            with self.subTest(kind=kind):
                self.assertEqual(self.put(kind, value).status_code, 400)
        self.assertFalse(self.path.exists())

    def test_two_writers_with_same_base_and_invalid_on_disk_record(self):
        def save(runs):
            try:
                save_mini_preference(self.root, self.identity, "stronghold", {**BADGE, "runs":runs}, "")
                return True
            except PreferenceConflict:
                return False

        with ThreadPoolExecutor(2) as workers:
            self.assertEqual(sum(workers.map(save, (2, 3))), 1)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        state = data["_profiles"][self.identity]
        state["recruit"] = {"tags": ["治疗"]}
        state["_mini_preferences"]["stronghold"]["value"]["runs"] = "corrupt"
        self.path.write_text(json.dumps(data), encoding="utf-8")
        original = self.path.read_bytes()
        result = self.client.get(self.url).json()
        self.assertEqual(result["recruit"], state["recruit"])
        self.assertEqual(result["mini_preferences"]["stronghold"], {"invalid": True})
        self.assertEqual(self.put("stronghold", BADGE).status_code, 500)
        self.assertEqual(original, self.path.read_bytes())

    @unittest.skipUnless(shutil.which("node"), "node missing")
    def test_interleaved_edit_read_and_profile_switch(self):
        script = r"""
        const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
        const context=vm.createContext({assert,window:{confirm:()=>true},document:{getElementById:()=>null},
          activeClientType:()=>'Official',activeClientOptions:()=>({tools:{event_shop:{client_type:'Official',
            presets:[{value:'lmd',label:'龙门币',keyword:'龙门币'}]}}})});
        for(const name of ['core/storage','core/state','views/tools/index','views/tools/modern','views/tools/miniPreferences'])
          vm.runInContext(fs.readFileSync('web/'+name+'.js','utf8'),context);
        vm.runInContext(`
          const profileSession={tag:'saved',savedVersion:1},profileEditVersion=1;
          state.profile={name:'first'};toolsScope=currentToolsScope();toolsIdentity='one';
          let finish,request;
          function api(path,options) {
            request={path,options};
            return new Promise(resolve=>finish=resolve);
          }
          function showNotice(){}
          (async()=>{
            TOOLS_STATE.eventShopByClient.Official={other:true,text:'local',presets:[]};
            const incoming={version:'v1',value:{text:'server',presets:['lmd'],other:false}};
            initMiniPreferences({identity:'one',mini_preferences:{event_shop:incoming}});
            assert.deepEqual(eventShopRequest().reviewed,['龙门币']);
            assert.equal(TOOLS_STATE.eventShopByClient.Official.text,'local');
            const save=syncMiniPreference('event_shop','save');
            assert.equal(request.path,'/api/tools/preferences/event_shop?profile_name=first');
            assert.equal(request.options.headers['If-Match'],'saved');
            assert.equal(request.options.headers['X-MAA-Tools-Identity'],'one');
            assert.deepEqual(JSON.parse(request.options.body),incoming);
            finish({identity:'one',kind:'event_shop',version:'v2',value:incoming.value});
            await save;
            assert.equal(MINI_PREFS.records.event_shop.version,'v2');
            const badge={mode:'badge',target:6,runs:11,attempts:2};
            const load=syncMiniPreference('stronghold','read');
            updateStrongholdField({dataset:{strongholdField:'runs'},value:'3'});
            finish({identity:'one',mini_preferences:{stronghold:{version:'x',value:badge}}});
            await assert.rejects(load,/保留当前草稿/);
            assert.equal(STRONGHOLD_STATE.runs,3);
            const retry=syncMiniPreference('stronghold','read');
            finish({identity:'one',mini_preferences:{stronghold:{version:'x',value:badge}}});
            await retry;
            assert.equal(STRONGHOLD_STATE.runs,11);
            const slow=syncMiniPreference('event_shop','read');
            state.profile={name:'second'};toolsScope=currentToolsScope();toolsIdentity='two';
            initMiniPreferences({identity:'two'});
            finish({identity:'one',mini_preferences:{event_shop:incoming}});
            await slow;
            assert.equal(STRONGHOLD_STATE.runs,60);
            assert.equal(eventShopSettings().saved.text,'local');
            profileSession.conflict=true;
            await assert.rejects(syncMiniPreference('stronghold','save'));
          })()
        `,context).catch(e=>{console.error(e);process.exitCode=1;});
        """
        result = subprocess.run(["node", "-"], input=script, cwd=Path(__file__).resolve().parents[1],
                                capture_output=True, text=True, encoding="utf8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
