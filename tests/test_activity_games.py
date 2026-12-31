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
from app.models import Profile, ToolRequest
from app.options import build_ui_options, check_tool_game_versions, reviewed_activity_game
from app.tool_tasks import tool_append_call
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

    def test_desktop_localization_keys_in_menu_stage_tips_and_reviewed_request(self):
        game = {**GAME, "Value":"MiniGame@InteractiveExhibition@Begin",
                "DisplayKey":"Toolbox.MiniGame.InteractiveExhibition",
                "TipKey":"Toolbox.MiniGame.InteractiveExhibition.Tip"}
        self.write(game)
        options = self.options()["Official"]
        row, = options["tools"]["mini_games"]
        self.assertIn("奇象巡展", row["label"])
        self.assertIn("高级区草地", row["tip"])
        self.assertIn("小工具 → 小游戏 → " + row["label"], options["stage_tips"]["text"])
        params = dict(client_type="Official", game=row)
        self.assertEqual(reviewed_activity_game(self.source, params, object(), now_utc=NOW), game["Value"])
        self.write({**game, "TipKey":"unknown"})
        with self.assertRaises(ValueError):
            reviewed_activity_game(self.source, params, object(), now_utc=NOW)
        self.assertEqual(self.options()["Official"]["tools"]["mini_games"][0]["tip"], GAME["Tip"])

    def test_text_and_node_fallbacks_and_incompatible_versions(self):
        self.write([{"Value":"A", "DisplayKey":"Toolbox.MiniGame.PF"},
                    {"Value":"B", "DisplayKey":"Toolbox.MiniGame.All.IvyVine", "TipKey":"Unknown"},
                    {"Value":"C", "DisplayKey":"New", "Display":"新活动", "Tip":"保留说明"},
                    {"Value":"D", "DisplayKey":"Unknown", "TipKey":"Unknown"},
                    {"Value":"E", "DisplayKey":"Toolbox.MiniGame.RM1", "MinimumRequired":"9.1.0"},
                    {"DisplayKey":"Toolbox.MiniGame.RM1"}])
        a, b, c, d, e = self.options()["Official"]["tools"]["mini_games"]
        self.assertEqual(a["label"], "阵地足球锦标赛")
        self.assertIn("克洛丝", a["tip"])
        self.assertIn("加入赛事", b["tip"])
        self.assertEqual((c["label"], c["tip"]), ("新活动", "保留说明"))
        self.assertEqual((d["label"], d["tip"]), ("D", ""))
        self.assertFalse(e["enabled"])
        self.assertIn("9.1.0", e["tip"])
        self.assertNotIn("维什戴尔", e["tip"])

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

    def test_calendar_cannot_bypass_parameterized_tools(self):
        for name in ("Reclamation", "StrongholdProtocol@Farm@Begin", "MiniGame@PixelPaint@Begin",
                     "YellowTicket@Store@Begin", "YellowTicketModuleDataBlock@Store@Begin",
                     "Monthly@RedTicket@Store@Begin",
                     "MiniGame@AutoRaisePotential@Begin", "SS@Store@Begin", "MiniGame@PixelPaint",
                     "MiniGame@SecretFront", "MiniGame@MaterialSynthesis@Begin", "MiniGame@CursedRelic@Begin"):
            self.write(name)
            game = self.options()["Official"]["tools"]["mini_games"][0]
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "对应工具"):
                reviewed_activity_game(self.source, {"client_type":"Official", "game":game}, object(), now_utc=NOW)

    def test_only_active_requirements_for_the_selected_tools_and_region_apply(self):
        auto = tool_append_call(ToolRequest(tool="auto_potential"))
        node = auto.params["task_names"][0]
        self.write([{**TIME, "Value":node, "MinimumRequired":"v6.24.0"},
                    {"Value":"MiniGame@CursedRelic@Begin", "MinimumRequired":"bad"}])
        with patch("app.maa_versions.read_core_version", return_value="v6.24.0-rc.10") as version:
            for client, when in [("Official",START), ("Official",NOW+timedelta(days=1)), ("YoStarEN",NOW)]:
                check_tool_game_versions(self.source, client, auto, object(), now_utc=when)
            version.assert_not_called()
            with self.assertRaisesRegex(ValueError,"v6.24.0"):
                check_tool_game_versions(self.source, "Bilibili", auto, object(), now_utc=NOW)
            version.return_value = "v6.24.0"
            check_tool_game_versions(self.source, "Official", auto, object(), now_utc=NOW)
            with self.assertRaisesRegex(ValueError,"格式无效"):
                check_tool_game_versions(self.source, "Official", tool_append_call(ToolRequest(tool="cursed_relic")),
                                         object(), now_utc=NOW)
            version.reset_mock()
            self.write(node)
            check_tool_game_versions(self.source, "Official", auto, object(), now_utc=NOW)
            version.assert_not_called()

    def test_tool_version_rechecked_from_server_calendar_before_dispatch(self):
        store, events = ProfileStore(self.source/"profiles"), EventBus()
        profile = Profile(name="demo")
        store.save(profile)
        runner = MaaRunnerService(DryRunMaaAdapter(), events)
        runner.run_external = AsyncMock(return_value={"ok":True})
        app = FastAPI()
        app.include_router(create_api_router(store, runner, events, scheduler=SchedulerService(events, self.source/"timer.json")))
        yellow = "YellowTicketModuleDataBlock@Store@Begin"
        table = [
            ("MiniGame@MaterialSynthesis@Begin","material_synthesis",{"task_names":["unrelated"]}),
            ("MiniGame@AutoRaisePotential@Begin","auto_potential",{"use_normal_token":True}),
            ("MiniGame@CursedRelic@Begin","cursed_relic",{}),
            ("MiniGame@PixelPaint","pixel_paint",{"groups":[{"color":1,"points":[[0,0]]}]}),
            ("MiniGame@PixelPaint@Begin","pixel_paint",{"groups":[{"color":1,"points":[[0,0]]}]}),
            ("StrongholdProtocol@Farm@Begin","stronghold_protocol",{"mode":"score"}),
            ("MiniGame@SecretFront","custom",{"task_names":["MiniGame@SecretFront@Begin@EndingC"]}),
            (yellow,"custom",{"task_names":["YellowTicket@Store@Begin",yellow],"sequential":True}),
            ("SS@Store@Begin","event_shop",{"client_type":"Official","presets":[],"custom":[],"reviewed":[]}),
        ]
        with patch("app.api.resolve_maa_root", return_value=self.source), TestClient(app) as client, \
                patch("app.maa_versions.read_core_version",return_value="v6.23.5") as version:
            for name, tool, params in table:
                with self.subTest(name=name):
                    self.write({"Value":name,"MinimumRequired":"v6.24.0"})
                    body = {"profile_name":"demo","tool":tool,"params":params}
                    headers = {"X-MAA-Tools-Identity":profile_identity(profile)}
                    result = client.post("/api/tools/run",json=body,headers=headers)
                    self.assertEqual(result.status_code,400)
                    self.assertIn("v6.24.0",result.json()["detail"])
                    runner.run_external.assert_not_awaited()
            version.return_value = "v6.24.0"
            self.assertEqual(client.post("/api/tools/run",json=body,headers=headers).status_code,200)
            runner.run_external.assert_awaited_once()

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
    def test_typed_menu_links_and_identity_bound_confirmation(self):
        script = r"""
        const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
        const context=vm.createContext({assert,window:{},document:{getElementById:()=>null},
          activeClientType:()=>'Official',activeClientOptions:()=>({tools:{mini_games:[
            {value:'MiniGame@AutoRaisePotential@Begin',enabled:true},
            {value:'MiniGame@PixelPaint@Begin',enabled:true}]}})});
        for (const name of ['core/storage','core/state','views/tools/index','views/tools/modern'])
          vm.runInContext(fs.readFileSync('web/'+name+'.js','utf8'),context);
        vm.runInContext(`
          const requests=[],opened=[],errors=[],confirmed=[];
          function api(path,opts){requests.push({path,opts});return Promise.resolve({ok:true});}
          function navigateToView(key){opened.push(key);return true;}
          function selectTaskIndex(i){opened.push(i);}
          function openManualQueue(opts){opened.push(opts);}
          function showNotice(){}
          function showError(err){errors.push(err.message);}
          function scheduleRefreshStatus(){}
          window.confirm=text=>{confirmed.push(text);return true;};
          state.profile={name:'demo',tasks:[{type:'Fight'},{id:'ra',type:'Reclamation',name:'示例<img>',params:{theme:'沙洲遗闻'}}]};
          toolsScope=currentToolsScope();toolsIdentity='first';
          const games=availableMiniGames();
          assert.equal(games.filter(item=>item.destination==='auto_potential').length,1);
          for (const item of games.filter(g=>g.destination)) {
            TOOLS_STATE.miniGame=item.value;TOOLS_STATE.miniRunning=true;
            manageMiniGameTask();
            assert.equal(TOOLS_STATE.miniRunning,false);
            assert.match(errors.shift(),/核对参数/);
          }
          assert.equal(requests.length,0);
          TOOLS_STATE.miniGame='Reclamation';
          assert.ok(!miniLinkPanel(games.find(g=>g.value==='Reclamation')).includes('<img>'));
          const raChoice={value:'1',dataset:{raStamp:reclamationLinks()[0].stamp}};
          const button={dataset:{miniOpen:'preview'},closest:()=>({dataset:{destination:'reclamation'},
            querySelector:()=>({selectedOptions:[raChoice]})})};
          openMiniDestination(button);
          assert.deepEqual(opened,['basement',1,{scope:'single',index:1,preview:true}]);
          state.profile.tasks[1].type='Fight';
          assert.throws(()=>openMiniDestination(button),/已变化/);
          assert.equal(requests.length,0);
          (async()=>{
            document.getElementById=()=>({checked:true});
            await runModernTool('auto_potential');
            assert.match(confirmed.pop(),/将消耗普通信物/);
            const request=requests.pop();
            assert.equal(request.opts.headers['X-MAA-Tools-Identity'],'first');
            assert.deepEqual(JSON.parse(request.opts.body).params,{use_normal_token:true});
            const initial=activeClientOptions;
            activeClientOptions=()=>({tools:{mini_games:[{value:'MiniGame@AutoRaisePotential@Begin',enabled:false,tip:'需要 MaaCore v7'}]}});
            assert.throws(()=>request.opts.beforeStart(),/需要 MaaCore/);
            await assert.rejects(runModernTool('auto_potential'),/需要 MaaCore/);
            assert.equal(confirmed.length,0);
            assert.equal(requests.length,0);
            activeClientOptions=initial;
            toolsIdentity='next';
            assert.throws(()=>request.opts.beforeStart(),/已变化/);
            state.profile.name='other';
            await assert.rejects(runModernTool('cursed_relic'),/已变化/);
            assert.match(confirmed.pop(),/放弃/);
            assert.equal(requests.length,0);
          })()
        `,context).catch(e=>{console.error(e);process.exitCode=1;});
        """
        result = subprocess.run(["node","-"], input=script, capture_output=True, cwd=Path(__file__).resolve().parents[1],
                                encoding="utf8", timeout=25)
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("node"), "Node missing")
    def test_yellow_store_request_binds_targets_order_and_profile(self):
        code = r"""
        const fs=require('node:fs'), vm=require('node:vm'), assert=require('node:assert/strict');
        const requests=[], errors=[], permit={checked:false}, moduleChoice={checked:false};
        const form={dataset:{yellowStore:'first'},querySelector:key=>key.includes('permit')?permit:moduleChoice};
        globalThis.window={};
        globalThis.document={getElementById:()=>null,querySelector:()=>form};
        const UI_OPTIONS={custom:{yellow_ticket_modules:true}};
        function activeClientOptions(){return {tools:{mini_games:[]}};}
        function api(path,opts){requests.push(opts);return Promise.resolve({ok:true});}
        for(const name of ['core/storage','core/state','views/tools/index','views/tools/modern'])
          vm.runInThisContext(fs.readFileSync('web/'+name+'.js','utf8'));
        showNotice=()=>{};showError=e=>errors.push(e.message);
        state.profile={name:'daily'};toolsIdentity='first';toolsScope=currentToolsScope();
        TOOLS_STATE.miniGame=YELLOW_PERMITS;
        const submit=()=>{TOOLS_STATE.miniRunning=true;manageMiniGameTask();};
        submit();
        assert.match(errors.pop(),/至少选择/);
        permit.checked=moduleChoice.checked=true;
        submit();
        const request=requests.pop();
        assert.equal(request.headers['X-MAA-Tools-Identity'],'first');
        assert.deepEqual(JSON.parse(request.body),{profile_name:'daily',tool:'custom',
          params:{task_names:[YELLOW_PERMITS,YELLOW_MODULES],sequential:true}});
        request.beforeStart();
        TOOLS_STATE.miniRunning=false;
        assert.throws(()=>request.beforeStart(),/取消/);
        UI_OPTIONS.custom.yellow_ticket_modules=false;
        submit();
        assert.match(errors.pop(),/模组数据块/);
        moduleChoice.checked=false;
        toolsIdentity='other';
        submit();
        assert.match(errors.pop(),/配置已变化/);
        assert.equal(requests.length,0);
        TOOLS_STATE.miniGame=RED_MODULES;
        toolsIdentity=form.dataset.redStore='first';
        submit();
        assert.match(errors.pop(),/红票/);
        UI_OPTIONS.custom.red_ticket_modules=true;
        submit();
        const red=requests.pop();
        assert.equal(red.headers['X-MAA-Tools-Identity'],'first');
        assert.deepEqual(JSON.parse(red.body),{profile_name:'daily',tool:'custom',
          params:{task_names:['Monthly@RedTicket@Store@Begin']}});
        red.beforeStart();
        TOOLS_STATE.miniGame=YELLOW_PERMITS;
        assert.throws(()=>red.beforeStart(),/取消/);
        """
        result = subprocess.run(["node","-"], input=code, capture_output=True, cwd=Path(__file__).resolve().parents[1],
                                encoding="utf8", timeout=25)
        self.assertEqual(result.returncode, 0, result.stderr)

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
