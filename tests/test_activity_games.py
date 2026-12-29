"""Activity-game metadata and stale selection checks; no device or live calendar."""
import json
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import create_api_router
from app.events import EventBus
from app.execution_ledger import profile_identity
from app.models import Profile
from app.options import build_ui_options, reviewed_activity_game
from app.runner import DryRunMaaAdapter, MaaRunnerService
from app.scheduler import SchedulerService
from app.storage import ProfileStore


START = datetime(2026, 11, 9, 0, tzinfo=timezone.utc)
NOW = START + timedelta(seconds=1)
TIME = {"UtcStartTime": "2026/11/09 08:00:00", "UtcExpireTime": "2026/11/10 08:00:00", "TimeZone": 8}
GAME = {**TIME, "Value":"MiniGame@Example", "Display":"演练", "Activity":"活动甲", "Tip":"先回主页"}


class ActivityGamesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source = Path(folder.name)
        self.path = self.source / "cache/gui/StageActivityV2.json"
        self.path.parent.mkdir(parents=True)

    def write(self, games):
        group = {"Activity": {**TIME, "StageName":"活动甲"}, "Stages":[]}
        data = {"Official":{"miniGame":games, "sideStoryStage":{"one":group, "two":group}},
                "YoStarEN":{"miniGame":{"Value":"MiniGame@English","Category":"Test"}}}
        self.path.write_text(json.dumps(data), encoding="utf8")

    def options(self, version="v6.23.5", now=NOW):
        with patch("app.maa_versions.read_core_version", return_value=version):
            return build_ui_options(self.source, adapter=object(), now_utc=now)["by_client"]

    def test_region_categories_and_affiliation_are_time_scoped(self):
        self.write([GAME, GAME, "Standalone", {**GAME, "Value":"Third","Activity":"另一活动",
                    "CategoryKey":"Toolbox.MiniGame.Category.PermanentFeature","Category":"ignored"},
                    {**GAME,"Value":"Broken","UtcExpireTime":"n/a"}, {"Value":"MiniGame@SPA"}, 15, {"Value":12}])
        clients = self.options()
        official = clients["Official"]
        rows = official["tools"]["mini_games"]
        self.assertEqual([g["category"] for g in rows], ["限时活动","常驻玩法","常驻功能"])
        self.assertEqual(rows[0]["starts_at"], START.isoformat())
        self.assertEqual(official["stage_tips"]["text"].count("小工具 → 小游戏 → 演练"), 1)
        self.assertEqual(official["stage_tips"]["text"], clients["Bilibili"]["stage_tips"]["text"])
        self.assertEqual(clients["YoStarEN"]["tools"]["mini_games"][0]["category"], "Test")
        self.assertEqual(clients["txwy"]["tools"]["mini_games"], [])
        for point in (START - timedelta(seconds=1), START, START + timedelta(days=1)):
            options = self.options(now=point)["Official"]
            self.assertEqual([g["value"] for g in options["tools"]["mini_games"]], ["Standalone"])
            self.assertNotIn("小游戏", options["stage_tips"]["text"])

    def test_malformed_unknown_and_prerelease_versions(self):
        for required, current, allowed in [
            ("6.23.5","6.23.5-beta.1",False), ("v6.23.5-rc.2","v6.23.5-rc.10",True),
            ("6.23.5","v6.23.5+build.1",True), ("v6.23.5","v6.23.4",False),
            ("6.23.5","—",False), ("bad","v7.0.0",False), (True,"v7.0.0",False)
        ]:
            with self.subTest(minimum=required, version=current):
                self.write({**GAME, "MinimumRequired":required})
                game = self.options(current)["Official"]["tools"]["mini_games"][0]
                self.assertIs(game["enabled"], allowed)
                self.assertEqual(game["tip"] == GAME["Tip"], allowed)

    def test_approval_is_bound_to_window_version_and_exact_resource_entry(self):
        self.write({**GAME, "MinimumRequired":"6.23.5"})
        game = self.options()["Official"]["tools"]["mini_games"][0]
        params = {"client_type":"Official", "game":game}
        with patch("app.maa_versions.read_core_version", return_value="6.23.5") as version:
            self.assertEqual(reviewed_activity_game(self.source, params, object(), now_utc=NOW), GAME["Value"])
            for change in ({"game":{**game,"enabled":False}}, {"client_type":"YoStarJP"}, {"params":{}},
                           {"game":{**game,"value":"Other"}}):
                with self.assertRaises(ValueError):
                    reviewed_activity_game(self.source, {**params,**change}, object(), now_utc=NOW)
            with self.assertRaises(ValueError):
                reviewed_activity_game(self.source, params, object(), now_utc=NOW+timedelta(days=1))
            version.return_value = "6.23.4"
            with self.assertRaises(ValueError):
                reviewed_activity_game(self.source, params, object(), now_utc=NOW)
            version.return_value = "6.23.5"
            self.write({**GAME, "Tip":"新说明", "MinimumRequired":"6.23.5"})
            with self.assertRaises(ValueError):
                reviewed_activity_game(self.source, params, object(), now_utc=NOW)

    def test_tool_route_revalidates_before_submitting_a_single_custom_node(self):
        self.write("MiniGame@Example")
        game = self.options()["Official"]["tools"]["mini_games"][0]
        store, events = ProfileStore(self.source/"profiles"), EventBus()
        profile = Profile(name="demo")
        store.save(profile)
        runner = MaaRunnerService(DryRunMaaAdapter(), events)
        runner.run_external = AsyncMock(return_value={"ok":True})
        app = FastAPI()
        app.include_router(create_api_router(store, runner, events, scheduler=SchedulerService(events, self.source/"timer.json")))
        with patch("app.api.resolve_maa_root", return_value=self.source), TestClient(app) as client:
            body = {"profile_name":"demo","tool":"activity_game","params":{"client_type":"Official","game":game}}
            url = "/api/tools/run"
            self.assertEqual(client.post(url, json=body).status_code, 409)
            headers = {"X-MAA-Tools-Identity": profile_identity(profile)}
            self.assertEqual(client.post(url, json=body, headers=headers).status_code, 200)
            call = runner.run_external.await_args.args[1]
            self.assertEqual((call.type, call.params), ("Custom", {"task_names":["MiniGame@Example"]}))
            self.write([])
            self.assertEqual(client.post(url, json=body, headers=headers).status_code, 400)
            runner.run_external.assert_awaited_once()

    @unittest.skipUnless(shutil.which("node"), "Node missing")
    def test_web_dispatches_only_the_previewed_game_and_does_not_fall_back(self):
        code = r"""
        const fs=require('node:fs'), vm=require('node:vm'), assert=require('node:assert/strict');
        const game={value:'MiniGame@Demo',label:'演练',category:'限时活动',enabled:true};
        const list=[game], requests=[],errors=[];
        const snapshot=JSON.stringify(['Official',game]);
        globalThis.window={};
        globalThis.document={getElementById:()=>null,querySelector:()=>({dataset:{miniSnapshot:snapshot}})};
        function activeClientType(){return 'Official';}
        function activeClientOptions(){return {tools:{mini_games:list}};}
        function api(path,opts){requests.push([opts.headers,JSON.parse(opts.body)]);return Promise.resolve({ok:true});}
        for(const name of ['core/storage','core/state','views/tools/index','views/tools/modern'])
          vm.runInThisContext(fs.readFileSync('web/'+name+'.js','utf8'));
        showNotice=()=>{};showError=e=>errors.push(e.message);
        state.profile={name:'daily'};toolsIdentity='test';toolsScope=currentToolsScope();
        TOOLS_STATE.miniGame=game.value;
        const submit=()=>{TOOLS_STATE.miniRunning=true;manageMiniGameTask();};
        submit();
        assert.deepEqual(requests.shift(),[{'X-MAA-Tools-Identity':'test'},
          {profile_name:'daily',tool:'activity_game',params:{client_type:'Official',game}}]);
        game.tip='changed';submit();
        game.enabled=false;submit();
        list.pop();submit();
        assert.equal(requests.length,0);assert.equal(errors.length,3);
        assert.equal(TOOLS_STATE.miniGame,game.value);
        """
        result = subprocess.run(["node","-"], input=code, capture_output=True, cwd=Path(__file__).resolve().parents[1],
                                encoding="utf8", timeout=25)
        self.assertEqual(result.returncode, 0, result.stderr)
