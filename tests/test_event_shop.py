"""Client-language exclusions, reviewed input and a simulated tool boundary."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import create_api_router
from app.event_shop import event_shop_options, event_shop_params
from app.events import EventBus
from app.execution_ledger import profile_identity
from app.models import Profile, ToolRequest
from app.options import build_ui_options
from app.runner import DryRunMaaAdapter, MaaRunnerService
from app.scheduler import SchedulerService
from app.storage import ProfileStore
from app.tool_tasks import tool_append_call


def request_data():
    return dict(client_type="Official", presets=["lmd", "instrument"], custom=["自填", "龙门币", "自填"],
                reviewed=["自填", "龙门币", "数据增补仪"])


class EventShopTest(unittest.TestCase):
    def test_all_regions_keywords_and_order(self):
        with tempfile.TemporaryDirectory() as root:
            clients = build_ui_options(Path(root))["by_client"]
        for client, words in {
            "Official": "数据增补仪|数据增补条|龙门币|家具",
            "Bilibili": "数据增补仪|数据增补条|龙门币|家具",
            "YoStarEN": "Data Supplement Instrument|Data Supplement Stick|LMD|Furniture Part",
            "YoStarJP": "データ補完マシン|データ補完チップ|龍門幣|家具",
            "YoStarKR": "데이터 리더기|데이터 메모리|용문폐|가구 부품",
            "txwy": "數據增補儀|數據增補條|龍門幣|傢俱",
        }.items():
            with self.subTest(client=client):
                options = clients[client]["tools"]["event_shop"]
                self.assertEqual(options, event_shop_options(client))
                self.assertEqual(options["client_type"], client)
                data = dict(client_type=client, presets=[p["value"] for p in reversed(options["presets"])],
                            custom=[], reviewed=words.split("|"))
                result = tool_append_call(ToolRequest(tool="event_shop", params=data))
                self.assertEqual(result.type, "Custom")
                self.assertEqual(result.params, {"task_names": ["SS@Store@Begin"],
                                                "params": {"event_shop": {"blacklist": data["reviewed"]}}})

    def test_unchanged_review_required_and_never_fall_back_to_buying_everything(self):
        data = request_data()
        self.assertEqual(event_shop_params(data)["params"]["event_shop"]["blacklist"], data["reviewed"])
        for delta in ({"client_type": "txwy"}, {"client_type": ""}, {"presets": ["bad"]}, {"custom": ["bad;list"]},
                      {"task_names": ["Other"]}, {"custom": [True]}, {"custom": "A"}, {"reviewed": []},
                      {"reviewed": "自填"}, {"custom": ["Bad\x00Item"]}, {"presets": False}):
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                event_shop_params({**data, **delta})
        empty = dict(client_type="Official", presets=[], custom=[], reviewed=[])
        self.assertEqual(event_shop_params(empty)["params"]["event_shop"]["blacklist"], [])

    def test_profile_identity_and_region_checked_before_run(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store, events = ProfileStore(root / "profiles"), EventBus()
            profile = Profile(name="daily")
            store.save(profile)
            runner = MaaRunnerService(DryRunMaaAdapter(), events)
            runner.run_external = AsyncMock(return_value={"ok": True})
            app = FastAPI()
            app.include_router(create_api_router(store, runner, events, scheduler=SchedulerService(events, root / "schedule.json")))
            with TestClient(app) as client:
                def submit(identity, data):
                    return client.post("/api/tools/run", headers={"X-MAA-Tools-Identity": identity},
                                       json={"tool": "event_shop", "profile_name": "daily", "params": data})

                identity = profile_identity(profile)
                self.assertEqual(submit("", request_data()).status_code, 409)
                self.assertEqual(submit("stale", request_data()).status_code, 409)
                self.assertEqual(submit(identity, {**request_data(), "client_type": "Bilibili"}).status_code, 409)
                runner.run_external.assert_not_called()
                self.assertEqual(submit(identity, request_data()).status_code, 200)
                runner.run_external.assert_awaited_once()
                self.assertEqual(runner.run_external.await_args.args[1].params, event_shop_params(request_data()))

    @unittest.skipUnless(shutil.which("node"), "Node missing")
    def test_tool_request_binds_preview_to_client_and_identity(self):
        code = r"""
        const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
        globalThis.window={};
        let client='YoStarEN';
        const form={dataset:{shopClient:client},querySelector:()=>({textContent:eventShopSummary()})};
        globalThis.document={getElementById:()=>null,querySelector:()=>form};
        function activeClientType(){return client;}
        function activeClientOptions(){return {tools:{event_shop:{client_type:client,
          presets:[{value:'lmd',label:'龙门币',keyword:'LMD'}]}}};}
        const requests=[],errors=[];
        function api(path,opts){requests.push([path,opts.headers,JSON.parse(opts.body)]);return Promise.resolve({ok:true});}
        for (const path of ['core/storage','core/state','views/tools/index','views/tools/modern','views/tools/miniPreferences'])
          vm.runInThisContext(fs.readFileSync('web/'+path+'.js','utf8'));
        showNotice=()=>{};showError=e=>errors.push(e.message);
        state.profile={name:'demo'};toolsIdentity='test';toolsScope=currentToolsScope();
        TOOLS_STATE.eventShopByClient.YoStarEN={other:true,text:'A；A;B\nLMD',presets:['lmd']};
        TOOLS_STATE.miniRunning=true;manageMiniGameTask();
        assert.deepEqual(requests.shift(),['/api/tools/run',{'X-MAA-Tools-Identity':'test'},{
          tool:'event_shop',profile_name:'demo',params:{client_type:client,presets:['lmd'],
          custom:['A','A','B','LMD'],reviewed:['A','B','LMD']}}]);
        client='YoStarJP';assert.deepEqual(eventShopRequest().reviewed,[]);
        manageMiniGameTask();assert.equal(requests.length,0);assert.match(errors.shift(),/核对/);
        """
        result = subprocess.run(["node", "-"], input=code, capture_output=True, cwd=Path(__file__).resolve().parents[1],
                                encoding="utf8", timeout=25)
        self.assertEqual(result.returncode, 0, result.stderr)
