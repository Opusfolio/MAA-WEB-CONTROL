"""Integration suite: no app.main, deployment data, socket or real adapter."""
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import create_api_router
from app.events import EventBus
from app.execution_ledger import ExecutionLedger, profile_identity
from app.fight_targets import StockReading
from app.models import PostAction, Profile, TaskDefinition
from app.run_duration import RunDurationLimit
from app.runner import DryRunMaaAdapter, MaaRunnerService
from app.storage import ProfileStore
from app.tools_state import record_depot, record_recognition, write_tools_state


class PreviewEndpointTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = ProfileStore(self.root / "profiles")
        self.profile = Profile(name="daily", tasks=[
            TaskDefinition(id="s", type="StartUp", params={"account_name": "private-name"}),
            TaskDefinition(id="u", type="UserDataUpdate", params={"trigger_interval": "Daily"}),
            TaskDefinition(id="f", type="Fight", params={"stage_plan": ["ZZ-9", "1-7"], "stone": 2}),
        ])
        self.store.save(self.profile)

    def open_app(self, *, tracked=True):
        events = EventBus()
        adapter = DryRunMaaAdapter()
        adapter._core_dir = self.root
        adapter.connect = adapter.stop = adapter.start = adapter.append_task = AsyncMock(side_effect=AssertionError)
        ledger = ExecutionLedger(self.root / "ledger.json", events) if tracked else None
        self.runner = MaaRunnerService(adapter, events, ledger=ledger, userdata_state_path=self.root / "interval.json")
        self.runner._approvals.check = Mock(side_effect=AssertionError)
        events.publish = Mock(side_effect=AssertionError)
        app = FastAPI()
        app.include_router(create_api_router(self.store, self.runner, events, project_root=self.root))
        self.client = self.enterContext(TestClient(app))

    def files(self):
        return {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def test_web_check_is_separate_strictly_confirmed_and_read_only(self):
        self.open_app()
        path = '/api/update/web/check'
        body = {'confirm':'github-releases'}
        before = self.files(),self.runner.guard.start_token
        data = {'current':'0.4.0-beta.1','build':'release','stable':None,'preview':None,
                'checked_at':'2026-12-25T18:00:00+00:00'}
        with patch('app.web_releases.http.client.HTTPSConnection',side_effect=AssertionError), \
                patch('app.api.WebReleaseChecks.check',return_value=data) as check:
            self.assertEqual(self.client.get(path).status_code,405)
            self.assertEqual(self.client.get('/api/update/state').status_code,200)
            for params in ({'json':{}},{'json':{'confirm':True}},{'json':{**body,'url':'private'}},
                           {'json':body,'params':{'source':'private'}},{'data':body},
                           {'content':b'{"confirm":"private","confirm":"github-releases"}',
                            'headers':{'Content-Type':'application/json'}},
                           {'content':b'[]','headers':{'Content-Type':'text/plain'}},
                           {'content':b'\xff','headers':{'Content-Type':'application/json'}},
                           {'content':b' '*129,'headers':{'Content-Type':'application/json'}}):
                response = self.client.post(path,**params)
                self.assertEqual(response.status_code,400,response.text)
                self.assertNotIn('private',response.text)
            check.assert_not_called()
            result = self.client.post(path,json=body,headers={'Authorization':'Bearer private','X-MAA-Start-Token':'private'})
            self.assertEqual(result.status_code,200,result.text)
            self.assertEqual(result.headers['cache-control'],'no-store')
            self.assertEqual(result.json(),data)
            check.assert_called_once_with()
        self.assertEqual(before,(self.files(),self.runner.guard.start_token))
        self.runner.adapter.connect.assert_not_awaited()

    def test_web_check_failures_never_echo_transport_or_report_up_to_date(self):
        from app.web_releases import ReleaseBusy, ReleaseError, ReleaseLimited
        self.open_app()
        for failure, expected in ((ReleaseBusy,429),(ReleaseError,502),(ReleaseLimited,503),(TimeoutError,504)):
            with patch('app.api.WebReleaseChecks.check',side_effect=failure('private')):
                result = self.client.post('/api/update/web/check',json={'confirm':'github-releases'})
                self.assertEqual(result.status_code,expected)
                self.assertNotIn('private',result.text)
                self.assertNotIn('最新',result.text)

    def test_history_is_scoped_read_only_and_legacy_put_never_proves_ownership(self):
        self.open_app()
        identity = profile_identity(self.profile)
        _, revision = self.store.load_versioned('daily')
        url = '/api/execution/state?profile_name=daily&identity=' + identity
        before = self.files()
        with patch('app.api.datetime') as clock:
            clock.now.return_value = datetime(2026, 12, 31, 20, tzinfo=timezone.utc)
            response = self.client.get(url,headers={'If-Match':revision})
        self.assertEqual(response.headers['cache-control'],'no-store')
        self.assertEqual(response.json(),dict(history_available=True, runs=[], identity=identity,
                                              ledger_available=True,operbox=None,game_day='2027-01-01',game_utc_offset=8))
        self.assertEqual(before,self.files())
        self.assertEqual(self.client.get(url + 'z').status_code,409)
        self.assertEqual(self.client.get(url,headers={'If-Match':'stale'}).status_code,412)
        stamp='2026-12-27T00:00:00+00:00'
        roster=dict(own=[dict(id='char_001',name='甲',own=True,level=12,raw='secret')],not_own=[])
        write_tools_state(self.root, {'operbox':dict(**roster,synced_at=stamp),'_completed_operbox':True},identity=identity)
        self.assertIsNone(self.client.get(url).json()['operbox'])
        record_recognition(self.root,identity,'operbox',roster,stamp)
        for i, key in enumerate((identity,'a'*64),1):
            self.runner.reports.begin(str(i)*32,key,'2026-12-27',[],source='tool',simulated=True)
            self.runner.reports.finish('Stopped',None)
        self.runner.ledger._data['profiles'][identity] = {'inventory':{'trusted': True,'items':{'1':2}}}
        self.runner.ledger._error = 'secret'
        before=self.files()
        data=self.client.get(url).json()
        self.assertFalse(data['inventory']['trusted'])
        self.assertEqual([row['id'] for row in data['runs']],['1'*32])
        self.assertEqual(data['operbox']['own'][0]['level'],12)
        self.assertNotIn('secret',str(data))
        self.assertEqual(before,self.files())
        self.runner.ledger=None
        self.assertFalse(self.client.get(url).json()['ledger_available'])
        self.assertEqual(len(self.client.get(url).json()['runs']),1)

    def test_tool_state_presents_only_in_scope_confirmed_depot_deltas(self):
        self.open_app()
        identity = profile_identity(self.profile)
        stamp = '2026-12-20T10:30:00+00:00'
        self.assertTrue(record_depot(self.root, identity, 'scan', {'30011': 2}, stamp))
        inventory = {'trusted': True, 'updated_at': stamp, 'scan_id': 'scan', 'items': {'30011': 5}}
        self.runner.ledger._data["profiles"][identity] = {"inventory": inventory}
        url = '/api/tools/state?profile_name=daily'
        data = self.client.get(url).json()
        self.assertEqual(data['depot_gains'], {'30011': 3})
        self.assertEqual(data['depot']['items'][0]['count'], 2)
        self.assertNotIn('inventory', data)
        self.assertNotIn('depot_gains', self.client.get('/api/tools/state').json())
        for field in ['pending_batch','uncertain_drops']:
            inventory[field] = True
            self.assertNotIn('depot_gains', self.client.get(url).json())
            inventory.pop(field)
        inventory.pop('scan_id')
        self.assertNotIn('depot_gains', self.client.get(url).json())
        self.runner.ledger = None
        self.assertNotIn('depot_gains', self.client.get(url).json())

    def test_execution_game_day_uses_the_saved_server_reset(self):
        self.profile.adb.client_type = 'YoStarJP'
        self.store.save(self.profile)
        self.open_app()
        with patch('app.api.datetime') as clock:
            for hour, minute, day in ((18,59,'2024-02-29'),(19,0,'2024-03-01')):
                clock.now.return_value = datetime(2024,2,29,hour,minute,tzinfo=timezone.utc)
                response = self.client.get('/api/execution/state?profile_name=daily')
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()['game_day'], day)
                self.assertEqual(response.json()['game_utc_offset'], 9)

    def test_latest_returns_matched_positions_only_for_the_saved_profile(self):
        self.profile.tasks[2].name = 'private-label'
        self.store.save(self.profile)
        self.open_app()
        identity = profile_identity(self.profile)
        def get():
            _, tag = self.store.load_versioned('daily')
            return self.client.get('/api/execution/latest', params=dict(profile_name='daily', identity=identity),
                                   headers={'If-Match':tag})
        reports = self.runner.reports
        reports.begin('2'*32, identity, '2026-12-27', [], tasks=[self.profile.tasks[2]], source='single', simulated=False)
        response = get()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['task_positions'], [3])
        self.assertNotIn('private', response.text)
        reports.finish('Stopped', None)
        self.profile.tasks[2].name = 'new-label'
        self.store.save(self.profile)
        self.assertNotIn('task_positions', get().json())

    def test_latest_only_binds_current_revision_and_run_without_copying_or_refreshing_tools(self):
        self.open_app()
        identity = profile_identity(self.profile)
        url = '/api/execution/latest?profile_name=daily&identity=' + identity
        _, tag = self.store.load_versioned('daily')
        def get():
            return self.client.get(url, headers={'If-Match': tag})
        self.assertEqual(self.client.get(url).status_code, 412)
        self.assertEqual(self.client.get(url, headers={'If-Match': 'bad'}).status_code, 412)
        self.assertEqual(self.client.get(url + 'x', headers={'If-Match': tag}).status_code, 409)
        self.assertEqual(self.client.get(url.split('&')[0], headers={'If-Match': tag}).status_code, 409)
        self.assertIsNone(get().json()['run'])
        run_id = '2' * 32
        reports, ledger = self.runner.reports, self.runner.ledger
        for key, token in ((identity, '1' * 32), (identity, run_id), ('a' * 64, '3' * 32)):
            reports.begin(token, key, '2026-12-27', [], source='manual', simulated=False)
            reports.finish('Stopped', None)
        ledger._data['profiles'][identity] = dict(inventory={'items':{'private':10}}, reports=[
            dict(run_id='1' * 32, stage='OTHER', battles=7), dict(stage='LEGACY', battles=8),
            dict(run_id=run_id, stage='1-7', stars=3, battles=2, rounds=1, sanity=12, sanity_known=True,
                 extra='private', drops={'30012':{'name':'固源岩','quantity':3,'raw':'private'}})])
        before = self.files()
        with patch('app.api.read_completed_roster', side_effect=AssertionError), \
                patch.object(ledger, 'snapshot', side_effect=AssertionError), \
                patch.object(reports, 'snapshot', side_effect=AssertionError):
            response = get()
        self.assertEqual(response.headers['cache-control'], 'no-store')
        data = response.json()
        self.assertEqual(data['identity'], identity)
        self.assertEqual(data['run']['id'], run_id)
        self.assertNotIn('identity', data['run'])
        self.assertEqual(data['receipts']['run_id'], run_id)
        fight, = data['receipts']['fights']
        self.assertEqual(fight['drops'], [{'name':'固源岩', 'quantity':3}])
        self.assertEqual((fight['stars'], fight['battles'], fight['sanity']), (3, 2, 12))
        self.assertNotRegex(response.text, 'OTHER|LEGACY|private|inventory|operbox|raw')
        self.assertEqual(before, self.files())
        ledger._error = 'private'
        self.assertIsNone(get().json()['receipts'])
        ledger._error = None
        reports.begin('4' * 32, identity, '2026-12-27', [], source='manual', simulated=True)
        with patch.object(ledger, 'run_summary', side_effect=AssertionError):
            self.assertIsNone(get().json()['receipts'])
        reports.available = False
        self.assertEqual(get().status_code, 501)

    def test_slow_history_read_detects_concurrent_same_identity_target_edit_and_corrupt_tools_are_optional(self):
        self.open_app()
        url='/api/execution/state?profile_name=daily&identity='+profile_identity(self.profile)
        with patch('app.api.read_completed_roster',side_effect=ValueError('private')):
            self.assertIsNone(self.client.get(url).json()['operbox'])
        def edited(*args):
            self.profile.tasks[2].params['stone'] = 3
            self.store.save(self.profile)
            return {'untrusted':'private'}
        with patch('app.api.read_completed_roster',side_effect=edited):
            response=self.client.get(url)
        self.assertEqual(response.status_code,412)
        self.assertNotIn('private',response.text)

    def test_history_chip_conversion_is_scoped_confirmed_read_only_and_optional(self):
        self.profile.tasks.append(TaskDefinition(id="chips", type="DepotMaintain", params={
            "count_dual_chips": True, "targets": [{"item_id": "3212", "quantity": 8, "stage": "PR-A-2"}]}))
        self.store.save(self.profile)
        self.open_app()
        identity = profile_identity(self.profile)
        url = "/api/execution/state?profile_name=daily&identity=" + identity
        _, tag = self.store.load_versioned("daily")
        inventory = dict(trusted=True, updated_at="2026-12-29T08:00:00+08:00", items={
            "3212": 1, "3213": 3, "3222": 0, "3223": 0, "3232": 2, "3233": 1, "3242": 5})
        entry = {"inventory": inventory}
        self.runner.ledger._data["profiles"][identity] = entry
        self.runner.ledger._data["profiles"]["other"] = {"inventory": {**inventory, "items": {"3212": 99, "3213": 99}}}
        index = self.root / "resource" / "item_index.json"
        index.parent.mkdir(parents=True, exist_ok=True)
        index.write_text(json.dumps({
            "3213": {"formula": {"3212": 2, "32001": 1}, "secret": "not-in-history"},
            "3223": {"formula": {"3222": 2, "32001": 1}},
            "3233": {"formula": {"3232": True, "32001": 1}},
        }), encoding="utf-8")
        before = self.files()
        response = self.client.get(url, headers={"If-Match": tag})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["chip_totals"], {
            "3212": {"raw": 1, "current": 7}, "3222": {"raw": 0, "current": 0}})
        self.assertNotIn("not-in-history", response.text)
        self.assertEqual(response.json()["inventory"], inventory)
        self.assertNotIn("chip_totals", entry)
        self.assertEqual(self.files(), before)
        for change in ({"trusted": False}, {"pending_batch": True}, {"uncertain_drops": True},
                       {"unscanned_items": ["3212"]}, {"unscanned_items": ["3213"]}):
            entry["inventory"] = {**inventory, **change}
            self.assertNotIn("3212", self.client.get(url).json().get("chip_totals", {}))
        with patch("app.api.inventory_definitions", side_effect=RecursionError):
            self.assertNotIn("chip_totals", self.client.get(url).json())
        self.profile.tasks[-1].params["count_dual_chips"] = False
        self.store.save(self.profile)
        with patch("app.api.inventory_definitions", side_effect=AssertionError):
            self.assertNotIn("chip_totals", self.client.get(url).json())
        self.assertEqual(self.client.get(url, headers={"If-Match": tag}).status_code, 412)

    def test_inventory_preview_saved_targets_only_public_read_only_and_version_bound(self):
        targets = [dict(item_id=item, quantity=10, stage="1-7") for item in ("30011", "30012", "30013")]
        self.profile.tasks.append(TaskDefinition(id="stock", type="DepotMaintain", enabled=False,
                                                 params=dict(targets=targets, sort_by_progress=True)))
        self.store.save(self.profile)
        self.open_app()
        _, tag = self.store.load_versioned("daily")
        headers, body = {"If-Match": tag}, {"task_id": "stock"}
        url = "/api/profiles/daily/inventory-preview"
        ledger = self.runner.ledger
        ledger._data["profiles"][profile_identity(self.profile)] = {"inventory": dict(
            trusted=True, updated_at="2026-12-26T08:00:00+00:00", unscanned_items=["30012"],
            items={"30011": 7, "30012": 6, "30013": 0, "private-item": 98})}
        before = self.files(), ledger.snapshot(self.profile)
        for wrong in ({}, {"If-Match": "wrong"}):
            self.assertEqual(self.client.post(url, headers=wrong, json=body).status_code, 412)
        for wrong in ({}, {"task_id": "f"}, {"task_id": "no"}, {**body, "targets": []}, {"task_id": []}):
            self.assertEqual(self.client.post(url, headers=headers, json=wrong).status_code, 400)
        with patch.object(self.runner, "is_running", return_value=True):
            self.assertEqual(self.client.post(url, headers=headers, json=body).status_code, 409)
        with patch("app.api.inventory_context", return_value={}):
            result = self.client.post(url, headers=headers, json=body)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertIn("no-store", result.headers["cache-control"])
        self.assertNotIn("private", result.text)
        self.assertEqual([(r["status"], r["deficit"], r["priority"]) for r in result.json()["rows"]],
                         [("run", 3, 2), ("unknown", None, None), ("run", 10, 1)])
        self.assertTrue(result.json()["trusted"] and result.json()["update_depot"])
        self.assertEqual(before, (self.files(), ledger.snapshot(self.profile)))
        self.runner.adapter.connect.assert_not_awaited()
        self.runner.adapter.start.assert_not_awaited()
        def concurrent_edit(*_):
            self.profile.tasks.pop()
            self.store.save(self.profile)
            return {}
        with patch("app.api.inventory_context", side_effect=concurrent_edit):
            self.assertEqual(self.client.post(url, headers=headers, json=body).status_code, 412)

    def test_inventory_preview_keeps_automatic_and_fixed_supply_stages_distinct(self):
        targets = [dict(item_id="2001", quantity=5, stage="LS-AUTO"), dict(item_id="2002", quantity=6, stage="LS")]
        self.profile.tasks = [TaskDefinition(id="stock", type="DepotMaintain", params={"targets": targets})]
        self.store.save(self.profile)
        self.open_app(tracked=False)
        _, tag = self.store.load_versioned("daily")
        result = self.client.post("/api/profiles/daily/inventory-preview", headers={"If-Match": tag},
                                  json={"task_id": "stock"})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual([r["stage"] for r in result.json()["rows"]], ["LS", "LS-6"])
        self.assertEqual(self.store.load("daily").tasks[0].params["targets"], targets)

    def test_inventory_preview_without_ledger_keeps_unknown_and_invalid_is_not_zero(self):
        task = TaskDefinition(id="stock", type="DepotMaintain", params={
            "targets": [dict(item_id="30011", quantity=5, stage="1-7")], "update_depot": False})
        self.profile.tasks = [task]
        self.open_app(tracked=False)
        for qty in (5, True):
            task.params["targets"][0]["quantity"] = qty
            self.store.save(self.profile)
            _, tag = self.store.load_versioned("daily")
            result = self.client.post("/api/profiles/daily/inventory-preview", headers={"If-Match": tag},
                                      json={"task_id": "stock"})
            if qty is True:
                self.assertEqual(result.status_code, 400)
                continue
            self.assertEqual(result.status_code, 200, result.text)
            self.assertFalse(result.json()["trusted"] or result.json()["update_depot"])
            self.assertIsNone(result.json()["scanned_at"])
            self.assertEqual(result.json()["rows"][0]["status"], "unknown")

    def test_single_material_get_requires_current_tag_and_only_returns_public_quantity(self):
        self.open_app()
        profile, tag = self.store.load_versioned('daily')
        before = self.files()
        path = '/api/profiles/daily/fight-stock/'
        scanned = '2026-11-10T13:47:09+00:00'
        with patch.object(self.runner.ledger, 'stock_reading', return_value=StockReading(0, scanned)) as lookup:
            self.assertEqual(self.client.get(path+'30011').status_code, 412)
            self.assertEqual(self.client.get(path+'30011',headers={'If-Match':'wrong'}).status_code, 412)
            self.assertEqual(self.client.get(path+'4002',headers={'If-Match':tag}).status_code, 400)
            lookup.assert_not_called()
            result = self.client.get(path+'30011',headers={'If-Match':tag})
            self.assertEqual(result.status_code,200,result.text)
            self.assertEqual(result.json(),dict(item_id='30011',count=0,scanned=scanned))
            self.assertIn('no-store',result.headers['cache-control'])
            lookup.assert_called_once_with(profile,'30011')
        self.assertEqual(self.client.get(path+'30011',headers={'If-Match':tag}).json(),
                         dict(item_id='30011',count=None,scanned=None))
        self.assertEqual(before,self.files())
        self.runner.adapter.connect.assert_not_awaited()

    def test_today_tips_use_one_confirmed_scan_and_only_relevant_materials(self):
        window = dict(UtcStartTime="2000/01/01 00:00:00", UtcExpireTime="2100/01/01 00:00:00")
        group = {"Activity":window, "Stages":[{"Value":"EA-1","Drop":"30011"}, {"Value":"EA-2","Drop":"30012"},
                                               {"Value":"EA-3","Drop":"30013","OrundumEfficiency":"1.25"}]}
        path = self.root / "resource/gui/StageActivityV2.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"Official":{"sideStoryStage":{"a":group}, "resourceCollection":window}}))
        self.open_app()
        profile, tag = self.store.load_versioned("daily")
        stock = {"30011":0, "30012":89, "30013":34567, "30014":98765,
                 "4001":1234567, "2001":0, "2002":5, "2003":999, "2004":-8,
                 "3301":1,"3302":2,"3303":3, "3261":6,"3231":7,"3262":8,"3232":9,"3263":0}
        ledger = self.runner.ledger
        record = dict(trusted=True,updated_at="2020-01-02T03:04:05+00:00",items=stock,
                      unscanned_items=["30012", "2003"])
        ledger._data["profiles"][profile_identity(profile)] = dict(inventory=record)
        before = self.files(), repr(ledger._data), self.runner.guard.start_token
        def query():
            return self.client.get("/api/profiles/daily/stage-tips", headers={"If-Match":tag})
        with patch.object(ledger,"confirmed_inventory",wraps=ledger.confirmed_inventory) as read, \
                patch("app.maa_versions._load_core",side_effect=AssertionError):
            result = query()
            read.assert_called_once_with(profile)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.headers["cache-control"], "no-store")
        body = result.json()
        self.assertEqual(set(body), {"client_type","as_of","scanned_at","lines"})
        self.assertEqual(body["scanned_at"], record["updated_at"])
        self.assertIn("EA-1: 30011（库存 0）", body["lines"])
        self.assertIn("EA-2: 30012（库存 未知）", body["lines"])
        self.assertIn("EA-3: 1.25 合成玉/理智", body["lines"])
        self.assertIn("CE-6: 龙门币（库存 1,234,567）", body["lines"])
        self.assertIn("LS-6: 经验（已知 2/4 种，折算 2,000）", body["lines"])
        self.assertIn("库存 · 卷 1/2/3：1 / 2 / 3",body["lines"])
        self.assertIn("库存 · 芯片 6/7 · 芯片组 8/9 · 双芯片 0/未知",body["lines"])
        for text in ("34567","98765","private-name","30014"):
            self.assertNotIn(text, str(body["lines"]))
        self.assertEqual(before,(self.files(),repr(ledger._data),self.runner.guard.start_token))
        for stamp in ("2500-01-01T00:00:00Z", "invalid"):
            record["updated_at"] = stamp
            data = query().json()
            self.assertIsNone(data["scanned_at"])
            self.assertNotIn("库存",str(data["lines"]))
            self.assertNotIn("折算",str(data["lines"]))

    def test_today_tips_refuse_stale_profile_and_intervening_run(self):
        self.open_app()
        _,tag=self.store.load_versioned("daily")
        url = "/api/profiles/daily/stage-tips"
        self.assertEqual(self.client.get(url).status_code, 412)
        self.assertEqual(self.client.get(url,headers={"If-Match":"obsolete"}).status_code,412)
        def between(*args,**kwargs):
            self.runner.guard.begin()
            self.runner.guard.finish()
            return {"lines":[]}
        def changed(*args,**kwargs):
            self.profile.tasks.pop()
            self.store.save(self.profile)
            return {"lines":[]}
        for fn, code in ((between,409),(changed,412)):
            with patch("app.api._load_stage_tips",side_effect=fn):
                self.assertEqual(self.client.get(url,headers={"If-Match":tag}).status_code,code)

    def test_material_projection_reads_once_filters_counts_and_does_not_publish(self):
        self.open_app()
        profile, tag = self.store.load_versioned('daily')
        identity = profile_identity(profile)
        ledger = self.runner.ledger
        inventory = dict(trusted=True, updated_at='2020-12-31T00:20:00+08:00', unscanned_items=['30012'],
                         items={'30011':31, '30012':12, '30013':0, '30014':True, '30015':43, '30016':-3})
        ledger._data['profiles'][identity] = dict(inventory=inventory, reports=[{'name':'private'}])
        ledger._data['profiles']['other'] = dict(inventory={**inventory, 'items':{'30011':112}})
        body = dict(identity=identity, items=['30013', '30012', '30011', '30014', '30016', '30017'])
        before = self.files(), repr(ledger._data), self.runner.guard.start_token
        with patch.object(ledger, 'confirmed_inventory', wraps=ledger.confirmed_inventory) as lookup:
            result = self.client.post('/api/profiles/daily/material-stock', json=body, headers={'If-Match':tag})
            lookup.assert_called_once_with(profile)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.headers['cache-control'], 'no-store')
        data = result.json()
        self.assertTrue(data.pop('as_of').endswith('+00:00'))
        expected = [dict(item_id=k, count=n) for k, n in zip(body['items'], [0, None, 31, None, None, None])]
        self.assertEqual(data, dict(identity=identity, scanned_at='2020-12-30T16:20:00+00:00', rows=expected))
        self.assertEqual(before, (self.files(), repr(ledger._data), self.runner.guard.start_token))
        for name in ('append_task', 'start', 'stop', 'connect'):
            getattr(self.runner.adapter, name).assert_not_awaited()

    def test_material_rejects_stale_versions_source_mix_excess_and_unexpected_fields(self):
        self.open_app()
        profile, tag = self.store.load_versioned('daily')
        identity = profile_identity(profile)
        path = '/api/profiles/daily/material-stock'
        body = dict(identity=identity, items=['30011'])
        headers = {'If-Match':tag}
        with patch.object(self.runner.ledger, 'confirmed_inventory', side_effect=AssertionError) as lookup:
            for version in ({}, {'If-Match':'*'}, {'If-Match':'bad'}):
                self.assertEqual(self.client.post(path, json=body, headers=version).status_code, 412)
            self.assertEqual(self.client.post(path, json={**body, 'identity':'other'}, headers=headers).status_code, 409)
            for bad in (['private'], {}, {'items':['30011']}, {**body, 'notes':'private'},
                        *({**body, 'items':items} for items in ([], ['30011']*2, ['4002'], '30011', [30011],
                            [['private']], [True], ['-1'], ['01'], ['1'*17], [str(80000+i) for i in range(51)]))):
                response = self.client.post(path, json=bad, headers=headers)
                self.assertEqual(response.status_code, 400, response.text)
                self.assertNotIn('private', response.text)
            with patch.object(self.runner, 'is_running', return_value=True):
                self.assertEqual(self.client.post(path, json=body, headers=headers).status_code, 409)
            self.runner.guard.protect('interrupted', persist=False)
            self.assertEqual(self.client.post(path, json=body, headers=headers).status_code, 409)
            self.assertTrue(self.runner.guard.blocked)
            lookup.assert_not_called()

    def test_material_unknown_for_future_damaged_unconfirmed_or_missing_stock(self):
        self.open_app()
        profile, tag = self.store.load_versioned('daily')
        identity = profile_identity(profile)
        ledger = self.runner.ledger
        base = dict(trusted=True, updated_at='2020-12-31T00:20:00+00:00', items={'30011':88})

        def unknown():
            response = self.client.post('/api/profiles/daily/material-stock', headers={'If-Match':tag},
                                        json=dict(identity=identity, items=['30011']))
            self.assertEqual(response.status_code, 200, response.text)
            self.assertIsNone(response.json()['scanned_at'])
            self.assertEqual(response.json()['rows'], [dict(item_id='30011',count=None)])

        unknown()
        self.assertNotIn(identity, ledger._data['profiles'])
        for patch_data in ({'trusted':False}, {'pending_batch':True}, {'uncertain_drops':True},
                           {'updated_at':'9999-01-01T00:00:00Z'}, {'updated_at':'2020-01-01'},
                           {'unscanned_items':['30011']}, {'items':{'30011':2147483648}}):
            ledger._data['profiles'][identity] = dict(inventory={**base, **patch_data})
            unknown()
        ledger._data['profiles'][identity] = dict(inventory=base)
        ledger._error = 'private'
        unknown()
        self.runner.ledger = None
        unknown()

    def test_material_stage_projection_uses_only_matching_history_and_no_private_labels(self):
        from test_stage_advice import NOW, ITEM, CALENDAR, fixture
        self.open_app()
        _, tag = self.store.load_versioned('daily')
        identity = profile_identity(self.profile)
        ledger = self.runner.ledger
        runs, rows = zip(fixture(1),fixture(2,amount=0),fixture(3,amount=1),fixture(4,amount=888))
        self.runner.reports._rows = [dict(run,identity=identity if i<3 else 'b'*64) for i,run in enumerate(runs)]
        ledger._data['profiles'][identity] = dict(reports=list(rows),inventory={
            'trusted':True,'updated_at':'2026-01-01T00:00:00+00:00','items':{ITEM:4}})
        before = self.files(), repr(ledger._data), repr(self.runner.reports._rows), self.runner.guard.start_token
        with patch('app.api.datetime') as clock, patch('app.api.stage_data',return_value=CALENDAR) as load:
            clock.now.return_value = NOW
            response = self.client.post('/api/profiles/daily/material-stock?stages=1', headers={'If-Match':tag},
                                        json={'identity':identity,'items':[ITEM]})
            load.assert_called_once_with(self.root,self.profile.adb.client_type)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.headers['cache-control'],'no-store')
        data = response.json()
        self.assertEqual(data['rows'],[{'item_id':ITEM,'count':4}])
        stages = data['advice']['rows'][0]['stages']
        self.assertEqual(stages[0],dict(code='1-7',source='verified',unit=6,runs=3,sessions=3,battles=6,
                                        elapsed_ms=360000,amount=4,until=None))
        self.assertEqual(stages[1]['source'],'calendar')
        for secret in ('private', '30099', '30012', 'XX-100', runs[0]['id'],rows[0]['id']):
            self.assertNotIn(secret,response.text)
        self.assertEqual(before,(self.files(),repr(ledger._data),repr(self.runner.reports._rows),self.runner.guard.start_token))

    def test_material_advice_and_presets_recheck_loaded_core_and_exact_navigation_resource(self):
        from test_stage_advice import NOW, ITEM, CALENDAR, fixture
        self.open_app()
        _, tag = self.store.load_versioned('daily')
        identity = profile_identity(self.profile)
        run, report = fixture(1, "CE-5")
        self.runner.reports._rows = [dict(run, identity=identity)]
        self.runner.ledger._data['profiles'][identity] = dict(reports=[report])
        root = self.root / "resource"
        (root/"tasks/Stages").mkdir(parents=True)
        (root/"gui").mkdir()
        (root/"item_index.json").write_text(json.dumps({ITEM: {"name":"rock"}}))
        data = json.loads(json.dumps(CALENDAR))
        data['sideStoryStage']['a']['MinimumRequired'] = '6.24.0'
        (root/"gui/StageActivityV2.json").write_text(json.dumps({"Official":data}))
        with patch('app.api.datetime') as clock, patch('app.inventory.datetime') as inv_clock, \
                patch('app.api.read_core_version') as read:
            clock.now.return_value = inv_clock.now.return_value = NOW
            for version, prefix, expected in (("—","CE",[]), ("6.23.5","CE",[]),
                                               ("v6.24.0","LS",["XX-10"]), ("6.24.0","CE",["CE-5","XX-10"])):
                read.return_value = version
                (root/"tasks/Stages/Supplies.json").write_text(json.dumps({"Resource-"+prefix:{"baseTask":"ResourceStages"}}))
                trial = self.client.post('/api/profiles/daily/material-stock?stages=1', headers={'If-Match':tag},
                                         json=dict(identity=identity,items=[ITEM]))
                stages = trial.json()["advice"]["rows"][0]["stages"]
                self.assertEqual([row["code"] for row in stages], expected)
                options = self.client.get('/api/options/inventory-activities').json()
                self.assertEqual(bool(options['presets']), "XX-10" in expected)
            self.assertEqual(read.call_count, 8)
            for call in read.call_args_list:
                self.assertEqual(call.kwargs, {"load_if_missing":False})

    def test_material_calendar_read_rechecks_profile_and_execution_before_snapshot(self):
        self.open_app()
        path = '/api/profiles/daily/material-stock?stages=1'
        def query():
            profile, tag = self.store.load_versioned('daily')
            return self.client.post(path,headers={'If-Match':tag},json=dict(identity=profile_identity(profile),items=['30011']))
        with patch('app.api.stage_data',side_effect=OSError('private')):
            result = query()
            self.assertEqual(result.status_code,200)
            self.assertNotIn('advice',result.json())
        def edit(*args):
            self.profile.tasks.pop()
            self.store.save(self.profile)
            return {}
        def protected(*args):
            self.runner.guard.protect('interrupted',persist=False)
            return {}
        def between(*args):
            self.runner.guard.begin()
            self.runner.guard.finish()
            return {}
        with patch.object(self.runner.ledger,'confirmed_inventory',side_effect=AssertionError), \
                patch.object(self.runner.reports,'retained',side_effect=AssertionError):
            for action, code in ((edit,412),(between,409),(protected,409)):
                with patch('app.api.stage_data',side_effect=action) as lookup:
                    self.assertEqual(query().status_code,code)
                    lookup.assert_called_once()
            with patch('app.api.stage_data',side_effect=AssertionError):
                self.assertEqual(query().status_code,409)

    def test_shift_preview_if_match_read_only_and_no_raw_metadata_in_response(self):
        self.profile.tasks = [TaskDefinition(id='base', type='Infrast', params={
            'mode':10000, 'facilities':['制造站'], 'filename':'missing.json', 'plan_mode':'period'})]
        self.store.save(self.profile)
        self.open_app()
        before = self.files()
        _, tag = self.store.load_versioned('daily')
        data = dict(task_id='base', at='08:01', document='{"author":"private","plans":[{"rooms":{},"period":[["08:00","13:00"]]}]}')
        url = '/api/profiles/daily/infrast-preview'
        for headers in ({}, {'If-Match':'stale'}):
            self.assertEqual(self.client.post(url, json=data, headers=headers).status_code, 412)
        headers = {'If-Match':tag}
        response = self.client.post(url, json=data, headers=headers)
        self.assertEqual(response.status_code,200,response.text)
        self.assertIn('no-store',response.headers['cache-control'])
        self.assertEqual(response.json()['selected'],0)
        for word in ('private','missing.json','confirmation','adb_path'):
            self.assertNotIn(word, response.text)
        for body in (dict(data, at='24:00'), dict(data, task_id='x'), dict(data, document='{"private":1}'),
                     dict(data, filename='private'), ['private']):
            bad = self.client.post(url, json=body, headers=headers)
            self.assertEqual(bad.status_code,400,bad.text)
            self.assertNotIn('private',bad.text)
        self.assertEqual(before,self.files())
        self.runner.adapter.connect.assert_not_awaited()

    def test_malformed_shift_fails_before_any_connect_or_run_approval(self):
        self.profile.tasks = [TaskDefinition(id='base', type='Infrast', params={
            'mode':10000, 'facilities':['制造站'], 'inline_plan':{'plans':[{'rooms':{'trading':[{'skip':'false'}]}}]}})]
        self.store.save(self.profile)
        self.open_app()
        before = self.files()
        for url in ('/api/queue/preview','/api/run'):
            result = self.client.post(url,json={'profile_name':'daily'})
            self.assertEqual(result.status_code,400,result.text)
            self.assertIn('skip',result.text)
        self.assertEqual(before,self.files())
        self.runner._approvals.check.assert_not_called()
        self.runner.adapter.connect.assert_not_awaited()

    def test_inline_or_named_no_challenge_no_commit_no_live_ledger_change(self):
        self.open_app()
        ledger = self.runner.ledger
        ledger.begin(Profile(name="another"))
        live = ledger._run, ledger._profile, self.runner.status(), self.runner.log_service.cards()
        before = self.files()
        for body in ({"profile": self.profile.model_dump()}, {"profile_name": "daily"}):
            response = self.client.post("/api/queue/preview", json=body)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertIn("no-store", response.headers["cache-control"])
            data = response.json()
            self.assertEqual(data["budget"]["stone"], 2)
            self.assertEqual([row["id"] for row in data["rows"]], ["s", "u:depot", "u:operbox", "f"])
            self.assertIn("1-7", data["rows"][-1]["detail"])
            self.assertTrue(data["risks"])
            for key in ("confirmation", "private-name", "adb_path", "account_name", "params"):
                self.assertNotIn(key, response.text)
        self.assertEqual(before, self.files())
        self.assertEqual(live, (ledger._run, ledger._profile, self.runner.status(), self.runner.log_service.cards()))
        self.assertFalse(self.runner.is_running())
        self.runner.adapter.connect.assert_not_awaited()

    def test_original_fight_suppresses_isolated_credit_fight_without_disclosing_buy_list(self):
        self.profile.tasks = [TaskDefinition(id='f',type='Fight',params={'stage':'当前/上次'}),
            TaskDefinition(id='m',type='Mall',params=dict(credit_fight=True,visit_once=True,discount_only=True,
                overflow_blacklist=True,blacklist=['private-item'],buy_first=['private-item'])),
            TaskDefinition(id='a',type='Award',params=dict(recruit=True,free_gacha=False,mail=True,monthly_card=True))]
        self.store.save(self.profile)
        self.open_app()
        before = self.files()
        body = self.profile.model_dump(mode='json')
        body['tasks'].pop(0)
        result = self.client.post('/api/queue/preview',json=dict(profile=body))
        self.assertEqual(result.status_code,200,result.text)
        self.assertIn('no-store',result.headers['cache-control'])
        data = result.json()
        self.assertTrue(data['budget']['shopping'] and data['budget']['unknown'])
        self.assertIn('范围外',str(data['warnings']))
        self.assertIn('溢出补购',data['rows'][0]['detail'])
        self.assertNotIn('OF-1',data['rows'][0]['detail'])
        self.assertIn('日周任务 → 邮件 → 免费单抽 → 赠送月卡',data['rows'][1]['detail'])
        self.assertIn('1 项限定池',str(data['risks']))
        for keyword in ('private-item','_mall_review','confirmation','buy_first'):
            self.assertNotIn(keyword,result.text)
        body['tasks'][1]['params'] = {'daily':False}
        result = self.client.post('/api/queue/preview',json=dict(profile=body))
        self.assertEqual(result.status_code,400,result.text)
        self.assertIn('至少选择一项',result.text)
        self.assertEqual(before,self.files())
        self.runner.adapter.connect.assert_not_awaited()
        self.runner._approvals.check.assert_not_called()

    def test_legacy_update_state_writes_are_deferred_then_discarded(self):
        self.open_app(tracked=False)
        before = self.files()
        for _ in range(2):
            response = self.client.post("/api/queue/preview", json={"profile_name": "daily"})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertIn("u:depot", response.text)
        self.assertEqual(before, self.files())

    def test_skipped_or_replaced_named_wake_is_rejected_before_approval_or_connect(self):
        self.open_app()
        before = self.files()
        for params in (None, {}, {"account_name": ""}, {"account": "private-other"}, "change_device"):
            draft = self.profile.model_dump()
            if params is None:
                draft["tasks"].pop(0)
            elif params == "change_device":
                draft["adb"]["address"] = "private-different"
            else:
                draft["tasks"][0]["params"] = params
            for path in ("/api/queue/preview", "/api/run"):
                response = self.client.post(path, json={"profile": draft})
                self.assertEqual(response.status_code, 400, response.text)
                self.assertNotIn("private-", response.text)
        for url, body in (("/api/copilot/start", {"name": "test", "filename": "fake.json"}),
                          ("/api/tools/run", {"tool": "depot"})):
            for selection in ({}, {"profile_name": "daily"}):
                response = self.client.post(url, json={**body, **selection})
                self.assertEqual(response.status_code, 400, response.text)
                self.assertNotIn("private-", response.text)
        self.assertEqual(before, self.files())
        self.runner.adapter.connect.assert_not_awaited()
        self.runner._approvals.check.assert_not_called()

    @patch.dict("os.environ", MAA_WEB_ALLOW_ARBITRARY_SHELL="0")
    def test_invalid_targets_protected_fields_and_host_command(self):
        self.open_app()
        self.profile.tasks[0].params["startup_retry_command_b"] = "echo private-input"
        for body, expected in (({}, 400), ({"profile_name": "missing"}, 404),
                               ({"profile_name": "daily", "profile": {"name": "other"}}, 400),
                               ({"profile": {"name": "p", "tasks": [{"params": {"account": "private-input"}}]}}, 400),
                               ({"profile": self.profile.model_dump()}, 400)):
            response = self.client.post("/api/queue/preview", json=body)
            self.assertEqual(response.status_code, expected, response.text)
            self.assertNotIn("private-", response.text)


class ManualQueueApiTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = ProfileStore(root / "profiles")
        self.profile = Profile(name="manual", tasks=[
            TaskDefinition(id="startup", type="StartUp", enabled=False),
            TaskDefinition(id="fight", type="Fight", params={"stage": "1-7", "medicine": 3, "stone": 2}),
        ])
        tag = self.store.save_versioned(self.profile, expected=None)
        events = EventBus()
        adapter = DryRunMaaAdapter()
        adapter._core_dir = root
        adapter.connect = AsyncMock(return_value=True)
        self.runner = MaaRunnerService(adapter, events)
        self.runner._run_profile = AsyncMock()  # only verify the queue handed to the worker
        self.runner.set_post_action(PostAction(type="exit_game"))
        app = FastAPI()
        app.include_router(create_api_router(self.store, self.runner, events))
        self.client = self.enterContext(TestClient(app))
        self.headers = {"If-Match": tag, "X-MAA-Start-Token": self.runner.guard.start_token}
        self.body = dict(profile=self.profile.model_dump(), scope="from", anchor="fight", post_action="none",
                         overrides=[{"id": "fight", "times": 2, "natural": True}])

    def preview(self):
        result = self.client.post("/api/queue/manual/preview", headers=self.headers, json=self.body)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertNotIn("confirmation", result.text)
        self.assertFalse(self.runner._approvals._pending)
        self.runner.adapter.connect.assert_not_awaited()
        return result.json()

    def start(self, plan_id, **headers):
        return self.client.post("/api/queue/manual/run", headers={**self.headers, **headers},
                                json={**self.body, "plan_id": plan_id})

    def test_invalid_task_points_to_source_row_in_both_previews_without_running(self):
        draft = self.body["profile"]
        draft["tasks"][1]["params"]["dr_grandet"] = "private-value"
        draft["tasks"][1]["name"] = "private-name"
        for path, payload in (("preview", {"profile": draft}), ("manual/preview", self.body)):
            with self.subTest(path=path):
                result = self.client.post("/api/queue/" + path, headers=self.headers, json=payload)
                self.assertEqual(result.status_code, 400, result.text)
                self.assertEqual(result.headers["cache-control"], "no-store")
                self.assertEqual(result.json()["task_position"], 2)
                self.assertIsInstance(result.json()["detail"], str)
                self.assertNotIn("private", result.text)
        self.assertEqual(self.store.load("manual"), self.profile)
        self.assertFalse(self.runner._approvals._pending)
        self.runner.adapter.connect.assert_not_awaited()
        self.runner._run_profile.assert_not_awaited()

    def test_mapping_position_ignores_expansion_and_skips_and_redacts_conversion_errors(self):
        draft = self.body["profile"]
        draft["tasks"][1:1] = [dict(id="data", type="UserDataUpdate"),
                               dict(id="theme", type="SwitchTheme")]
        with patch("app.mapper._map_fight_resources", side_effect=ValueError("private-value")):
            result = self.client.post("/api/queue/preview", json={"profile": draft})
        self.assertEqual(result.status_code, 400, result.text)
        self.assertEqual(result.json()["task_position"], 4)
        self.assertIn("任务参数格式", result.json()["detail"])
        self.assertNotIn("private-value", result.text)
        draft["tasks"].append(draft["tasks"][-1])
        duplicate = self.client.post("/api/queue/preview", json={"profile": draft})
        self.assertEqual(duplicate.status_code, 400)
        self.assertNotIn("task_position", duplicate.json())

    def test_manual_adjustment_errors_locate_only_a_known_row_and_only_in_preview(self):
        for edit, position in (({"id": "fight", "series": 12}, 2),
                               ({"id": "fight", "natural": True, "stone": 1}, 2),
                               ({"id": "removed", "times": 1}, None)):
            with self.subTest(edit=edit):
                self.body["overrides"] = [edit]
                result = self.client.post("/api/queue/manual/preview", headers=self.headers, json=self.body)
                self.assertEqual(result.status_code, 400, result.text)
                self.assertEqual(result.json().get("task_position"), position)
                refused = self.start("e" * 64)
                self.assertEqual(refused.status_code, 400, refused.text)
                self.assertNotIn("task_position", refused.json())
        self.assertFalse(self.runner._approvals._pending)
        self.runner._run_profile.assert_not_awaited()

    def test_unknown_stock_cannot_start_and_fixed_targets_are_one_shot(self):
        change = self.body['overrides'][0]
        change['target_stock'] = {'30011':50}
        result = self.preview()
        self.assertFalse(result['can_run'])
        self.assertEqual(self.start(result['plan_id']).status_code,409)
        self.runner._run_profile.assert_not_called()
        del change['target_stock']
        change['drop_targets'] = {'30011':3,'30012':4}
        result = self.preview()
        self.assertIn('任一达标',result['preview']['rows'][0]['detail'])
        self.assertEqual(self.start(result['plan_id']).status_code,200)
        self.assertEqual(self.runner._run_profile.call_args.args[1].calls[0].params['drops'],change['drop_targets'])
        self.assertEqual(self.store.load('manual'),self.profile)

    def test_natural_sanity_scoped_run_preserves_original_profile_and_global_action(self):
        result = self.preview()
        self.assertEqual(result["preview"]["budget"]["stone"], 0)
        self.assertEqual(result["preview"]["post_action"], "无")
        self.assertEqual(self.start(result["plan_id"]).status_code, 200)
        self.assertEqual(self.start(result["plan_id"]).status_code, 409)
        self.runner._run_profile.assert_awaited_once()
        submitted, plan, action = self.runner._run_profile.await_args.args
        calls = plan.calls
        self.assertFalse(submitted.tasks[0].enabled)
        self.assertEqual([c.task_id for c in calls], ["fight"])
        self.assertEqual((calls[0].params["times"], calls[0].params["medicine"], calls[0].params["stone"]), (2, 0, 0))
        self.assertEqual((action.type, self.runner.post_action.type), ("none", "exit_game"))
        self.assertEqual(self.store.load("manual", expected=self.headers["If-Match"]), self.profile)

    def test_duration_limit_bound_to_plan_does_not_bypass_approval_or_persist(self):
        self.body["duration_limit"] = {"minutes": 240}
        data = self.preview()
        self.assertIn("240 分钟", "".join(data["preview"]["warnings"]))
        self.assertIn("不执行后置动作", "".join(data["preview"]["warnings"]))
        for limit in (None, {"minutes": 1}, {"minutes": 240, "execute_post_actions": True}):
            self.body["duration_limit"] = limit
            self.assertEqual(self.start(data["plan_id"]).status_code, 409)
        self.body["duration_limit"] = {"minutes": 1}
        self.body["overrides"] = []
        self.assertEqual(self.start(self.preview()["plan_id"]).status_code, 428)
        self.runner._run_profile.assert_not_called()
        self.assertEqual(self.store.load("manual"), self.profile)

    def test_duration_limit_strict_and_reaches_worker_for_one_run(self):
        for bad in ({}, 5, {"minutes": 1, "command":"anything"}, {"minutes":1, "execute_post_actions":1},
                    *({"minutes":v} for v in [True, 0, 11452, "2", 2.5])):
            self.body["duration_limit"] = bad
            r = self.client.post("/api/queue/manual/preview", headers=self.headers, json=self.body)
            self.assertEqual(r.status_code, 400)
            self.assertEqual(r.json()["detail"], "队列校验请求无效，请检查配置字段。")
        self.body.update(post_action=None, duration_limit={"minutes":11451, "execute_post_actions":True})
        result = self.preview()
        self.assertEqual(self.start(result["plan_id"]).status_code, 200)
        self.assertEqual(self.runner._run_profile.await_args.kwargs["limit"].model_dump(), self.body["duration_limit"])
        self.assertEqual(self.store.load("manual"), self.profile)

    def test_queue_changes_or_changed_global_action_block_before_approval(self):
        self.body["post_action"] = None
        plan = self.preview()["plan_id"]
        self.body["overrides"][0]["times"] = 3
        self.assertEqual(self.start(plan).status_code, 409)
        self.body["overrides"][0]["times"] = 2
        self.runner.set_post_action(PostAction())
        self.assertEqual(self.start(plan).status_code, 409)
        self.profile.description = "changed"
        self.store.save(self.profile)
        self.assertEqual(self.start(plan).status_code, 412)
        self.runner._run_profile.assert_not_called()

    def test_profile_limit_follows_saved_settings_unless_explicitly_replaced(self):
        self.profile.duration_limit = RunDurationLimit(minutes=30, execute_post_actions=True)
        self.headers["If-Match"] = self.store.save_versioned(self.profile, expected=self.headers["If-Match"])
        stale = self.client.post("/api/queue/manual/preview", headers=self.headers, json=self.body)
        self.assertEqual(stale.status_code, 409)
        self.assertIn("运行时限", stale.text)
        self.body["profile"] = self.profile.model_dump()
        self.body["post_action"] = None
        normal = self.preview()
        self.assertIn("配置运行时长上限 30 分钟", str(normal["preview"]["warnings"]))
        self.body["duration_limit"] = {"minutes": 10}
        self.assertEqual(self.start(normal["plan_id"]).status_code, 409)
        once = self.preview()
        self.assertIn("到点不执行后置动作", str(once["preview"]["warnings"]))
        self.assertEqual(self.start(once["plan_id"]).status_code, 200)
        self.assertEqual(self.runner._run_profile.await_args.kwargs["limit"], RunDurationLimit(minutes=10))
        self.assertEqual(self.store.load("manual"), self.profile)

    def test_spending_challenge_does_not_follow_duration_override(self):
        self.body["overrides"] = []
        self.body["duration_limit"] = {"minutes": 5}
        first = self.preview()["plan_id"]
        self.body["duration_limit"] = {"minutes": 90}
        later = self.preview()["plan_id"]
        self.body["duration_limit"] = {"minutes": 5}
        challenge = self.start(first)
        self.assertEqual(challenge.status_code, 428)
        self.body["duration_limit"] = {"minutes": 90}
        confirm = {"X-MAA-Confirmation": challenge.json()["detail"]["confirmation"]}
        self.assertEqual(self.start(later, **confirm).status_code, 428)
        self.runner._run_profile.assert_not_called()

    def test_explicit_approval_still_needed_and_rebound_to_source(self):
        self.body["overrides"] = []
        plan = self.preview()["plan_id"]
        challenge = self.start(plan)
        self.assertEqual(challenge.status_code, 428)
        confirm = {"X-MAA-Confirmation": challenge.json()["detail"]["confirmation"]}
        self.profile.description = "changed"
        self.store.save(self.profile)
        self.assertEqual(self.start(plan, **confirm).status_code, 412)
        self.runner._run_profile.assert_not_called()

    def test_old_clients_missing_proofs_wrong_device_and_invalid_overrides_fail_closed(self):
        endpoint = "/api/queue/manual/preview"
        self.assertEqual(self.client.post(endpoint, json=self.body).status_code, 412)
        plan = self.preview()["plan_id"]
        del self.headers["X-MAA-Start-Token"]
        self.assertEqual(self.start(plan).status_code, 409)
        self.body["profile"]["adb"]["address"] = "private-target"
        self.assertEqual(self.client.post(endpoint, headers=self.headers, json=self.body).status_code, 409)
        for value in ("exit_emulator", "private-action", {"type": "private-type"}):
            result = self.client.post(endpoint, headers=self.headers, json={**self.body, "post_action": value})
            self.assertEqual(result.status_code, 400)
            self.assertNotIn("private-", result.text)
        self.runner._run_profile.assert_not_called()
