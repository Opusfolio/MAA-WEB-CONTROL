import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import create_api_router
from app.events import EventBus
from app.execution_ledger import profile_identity
from app.mapper import TaskMappingError, task_to_append_call
from app.models import AppendCall, Profile, TaskDefinition
from app.runner import MaaRunnerService
from app.storage import ProfileStore
from app.tools_state import save_yituliu


class RecordingAdapter:
    def __init__(self, connected=True):
        self.append_calls = []
        self.start_calls = 0
        self.stop_calls = 0
        self.connect_calls = 0
        self._connected = connected

    @property
    def task_chain_status(self):
        return "Completed"

    @property
    def is_connected(self):
        return self._connected

    async def connect(self, profile):
        self.connect_calls += 1
        self._connected = True
        return True

    async def append_task(self, call: AppendCall):
        self.append_calls.append(call)
        return len(self.append_calls)

    async def start(self, wait: bool = True):
        self.start_calls += 1
        self.last_start_wait = wait
        return True

    async def stop(self):
        self.stop_calls += 1
        return True


class CopilotApiTest(unittest.TestCase):
    def test_start_copilot_single_file_sends_full_params(self):
        adapter, client = self._client()

        response = client.post("/api/copilot/start", json={
            "name": "cv-ex-1",
            "task_type": "Copilot",
            "filename": "CV-EX-1.json",
            "loop_times": 3,
            "formation": True,
            "formation_index": 2,
            "add_trust": True,
            "ignore_requirements": True,
            "support_unit_usage": 3,
            "support_unit_name": "棘刺",
            "user_additional": [{"name": "史尔特尔", "skill": 3}],
        })

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["task_type"], "Copilot")
        self.assertEqual(adapter.start_calls, 1)
        call = adapter.append_calls[0]
        self.assertEqual(call.type, "Copilot")
        self.assertEqual(call.params, {
            "filename": "CV-EX-1.json",
            "loop_times": 3,
            "formation": True,
            "formation_index": 2,
            "add_trust": True,
            "ignore_requirements": True,
            "support_unit_usage": 3,
            "support_unit_name": "棘刺",
            "user_additional": [{"name": "史尔特尔", "skill": 3}],
        })

    def test_start_copilot_list_sends_copilot_list(self):
        adapter, client = self._client()

        response = client.post("/api/copilot/start", json={
            "name": "multi",
            "task_type": "Copilot",
            "use_sanity_potion": True,
            "copilot_list": [
                {"filename": "a.json", "stage_name": "CV-EX-1", "is_raid": False},
                {"filename": "b.json", "stage_name": "CV-EX-2", "is_raid": True},
            ],
        })

        self.assertEqual(response.status_code, 200)
        call = adapter.append_calls[0]
        self.assertEqual(call.type, "Copilot")
        self.assertEqual(call.params, {
            "copilot_list": [
                {"filename": "a.json", "stage_name": "CV-EX-1", "is_raid": False},
                {"filename": "b.json", "stage_name": "CV-EX-2", "is_raid": True},
            ],
            "use_sanity_potion": True,
        })

    def test_start_sss_copilot_filters_unsupported_fields(self):
        adapter, client = self._client()

        response = client.post("/api/copilot/start", json={
            "name": "sss",
            "task_type": "SSSCopilot",
            "filename": "sss.json",
            "loop_times": 2,
            "formation": True,
            "ignore_requirements": True,
        })

        self.assertEqual(response.status_code, 200)
        call = adapter.append_calls[0]
        self.assertEqual(call.type, "SSSCopilot")
        self.assertEqual(call.params, {"filename": "sss.json", "loop_times": 2})

    def test_start_paradox_copilot_supports_single_file_and_list(self):
        adapter, client = self._client()

        single = client.post("/api/copilot/start", json={
            "name": "paradox-one",
            "task_type": "ParadoxCopilot",
            "filename": "amiya.json",
        })
        batch = client.post("/api/copilot/start", json={
            "name": "paradox-list",
            "task_type": "ParadoxCopilot",
            "list": ["chen.json", "texas.json"],
        })

        self.assertEqual(single.status_code, 200)
        self.assertEqual(batch.status_code, 200)
        self.assertEqual(adapter.append_calls[0].type, "ParadoxCopilot")
        self.assertEqual(adapter.append_calls[0].params, {"filename": "amiya.json"})
        self.assertEqual(adapter.append_calls[1].type, "ParadoxCopilot")
        self.assertEqual(adapter.append_calls[1].params, {"list": ["chen.json", "texas.json"]})

    def test_legacy_run_endpoint_uses_new_start_logic(self):
        adapter, client = self._client()

        response = client.post("/api/copilot/run", json={
            "name": "legacy",
            "path": "legacy.json",
            "formation": 2,
            "loop_times": 4,
        })

        self.assertEqual(response.status_code, 200)
        call = adapter.append_calls[0]
        self.assertEqual(call.type, "Copilot")
        self.assertEqual(call.params, {
            "filename": "legacy.json",
            "loop_times": 4,
            "formation": True,
            "formation_index": 2,
        })

    def test_index_does_not_start_or_download_members(self):
        adapter, client = self._client()
        index = {'set_id': 8, 'name': 'set', 'copilot_ids': [7, 8]}
        with patch('app.api.resolve_set', return_value=index) as reader, patch('app.api.resolve_copilot') as member:
            result = client.post('/api/copilot/set', json={'code':'prts://s8'})
            reader.assert_called_once_with('prts://s8')
            member.assert_not_called()
            self.assertEqual(result.json(), dict(index, ok=True))
        self.assertFalse(client.post('/api/copilot/set', json={'code':'/tmp/one.json'}).json()['ok'])
        self.assertEqual((adapter.connect_calls, adapter.start_calls, adapter.append_calls), (0,0,[]))

    def test_resolve_local_file_returns_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            project_root = Path(directory)
            store = ProfileStore(project_root / "profiles")
            adapter = RecordingAdapter()
            app = FastAPI()
            app.include_router(create_api_router(
                store,
                MaaRunnerService(adapter, EventBus()),
                EventBus(),
                project_root=project_root,
            ))
            local = project_root / "x.json"
            local.write_text(json.dumps({
                "stage_name": "1-7",
                "doc": {"title": "demo"},
                "opers": [{"name": "山", "skill": 2}],
                "actions": [{}, {}],
            }, ensure_ascii=False), encoding="utf-8")

            client = TestClient(app)
            response = client.post("/api/copilot/resolve", json={"code": str(local)})

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["info"]["stage_name"], "1-7")
        self.assertEqual(payload["info"]["title"], "demo")
        self.assertEqual(payload["info"]["source"], "local")
        self.assertEqual(len(payload["info"]["opers"]), 1)

    def test_resolve_mystery_code_downloads_and_returns_path(self):
        with tempfile.TemporaryDirectory() as directory:
            project_root = Path(directory)
            store = ProfileStore(project_root / "profiles")
            adapter = RecordingAdapter()
            app = FastAPI()
            app.include_router(create_api_router(
                store,
                MaaRunnerService(adapter, EventBus()),
                EventBus(),
                project_root=project_root,
            ))
            wrapper = {
                "data": {
                    "id": 24680,
                    "uploader": "boss",
                    "rating_level": 5,
                    "stage_name": "CV-EX-1",
                    "content": json.dumps({
                        "stage_name": "CV-EX-1",
                        "doc": {"title": "CV-EX-1 三星"},
                        "opers": [{"name": "山", "skill": 2}, {"name": "讯使", "skill": 1}],
                        "groups": [{"name": "盾"}],
                        "actions": [{}, {}, {}],
                    }),
                }
            }

            class _Response:
                def read(self, limit):
                    return json.dumps(wrapper).encode("utf-8")[:limit]

                def __enter__(self):
                    return self

                def __exit__(self, exc_type, exc, tb):
                    return False

            with patch("app.copilot_resolver.urlrequest.OpenerDirector.open", return_value=_Response()):
                client = TestClient(app)
                response = client.post("/api/copilot/resolve", json={"code": "maa://24680"})

            self.assertEqual(response.status_code, 200)
            payload = response.json()
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["info"]["upstream_id"], 24680)
            self.assertEqual(payload["info"]["source"], "prts.plus")
            self.assertEqual(payload["info"]["rating_level"], 5)
            self.assertTrue(payload["path"].endswith("maa-prts-24680.json"))
            self.assertTrue(Path(payload["path"]).exists())

    def test_resolve_returns_error_for_invalid_code(self):
        with tempfile.TemporaryDirectory() as directory:
            project_root = Path(directory)
            store = ProfileStore(project_root / "profiles")
            adapter = RecordingAdapter()
            app = FastAPI()
            app.include_router(create_api_router(
                store,
                MaaRunnerService(adapter, EventBus()),
                EventBus(),
                project_root=project_root,
            ))

            client = TestClient(app)
            response = client.post("/api/copilot/resolve", json={"code": "/no/such/file.json"})

        payload = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertFalse(payload["ok"])
        self.assertIn("不存在", payload["message"])

    def _client(self):
        adapter = RecordingAdapter()
        events = EventBus()
        with tempfile.TemporaryDirectory() as directory:
            store = ProfileStore(Path(directory))
            app = FastAPI()
            app.include_router(create_api_router(store, MaaRunnerService(adapter, events), events))
            return adapter, TestClient(app)



class ReviewedCopilotTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = ProfileStore(self.root / 'profiles')
        self.store.save(Profile(name='daily'))
        self.store.save(Profile(name='other'))
        self.adapter = RecordingAdapter(connected=False)
        events = EventBus()
        self.runner = MaaRunnerService(self.adapter, events)
        app = FastAPI()
        app.include_router(create_api_router(self.store, self.runner, events, project_root=self.root))
        self.client = self.enterContext(TestClient(app))
        self.tag = self.store.load_versioned('daily')[1]
        self.headers = {'If-Match': self.tag}
        self.start = {**self.headers, 'X-MAA-Start-Token': self.runner.guard.start_token}
        self.doc = {'stage_name': '1-7', 'opers': [{'name': '甲', 'skill': 1}],
                    'actions': [{'type': 'Deploy', 'name': '甲', 'location': [2, 3]}]}
        self.path = self.root / 'sensitive-path.json'
        self.path.write_text(json.dumps(self.doc), encoding='utf-8')
        self.job = {'profile_name': 'daily', 'filename': str(self.path)}

    def test_explicit_refresh_preserves_existing_plan_and_cached_versions(self):
        old = self.root / 'data' / 'copilot_cache' / 'maa-prts-55.json'
        old.parent.mkdir(parents=True, exist_ok=True)
        old.write_text(json.dumps(dict(self.doc, stage_name='1-8')), encoding='utf-8')
        old_job = dict(self.job, filename=str(old))
        old_plan = self.preview(old_job)
        code = {'code': 'prts://55', 'refresh': True}
        endpoint = '/api/copilot/resolve'
        with patch('app.copilot_resolver.urlrequest.build_opener') as opener:
            self.assertEqual(self.client.post(endpoint, json={**code, 'refresh': 'false'}).status_code, 400)
            opener.assert_not_called()
            response = opener.return_value.open.return_value.__enter__.return_value
            response.read.return_value = json.dumps({'status_code': 200, 'data': {'id': 55, 'content': self.doc}}).encode()
            result = self.client.post(endpoint, json=code).json()
            self.assertEqual(result['info']['retrieval'], 'refreshed')
            path = Path(result['path'])
            self.assertTrue(path.is_file())
            response.read.return_value = b'{"status_code":404}'
            rejected = self.client.post(endpoint, json=code).json()
            self.assertFalse(rejected['ok'])
            self.assertEqual(rejected['retry_id'], 55)
            self.assertFalse(rejected['path'])
            self.assertIsNone(rejected['rating_action'])
            cached = self.client.post(endpoint, json={'code': '55'}).json()
            self.assertEqual(cached['info']['retrieval'], 'cached')
            self.assertEqual(cached['path'], str(path))
            self.assertEqual(opener.return_value.open.call_count, 2)
        self.assertEqual(self.preview(old_job)['plan_id'], old_plan['plan_id'])
        self.assertNotEqual(self.preview(dict(self.job, filename=str(path)))['plan_id'], old_plan['plan_id'])
        self.assertEqual(self.adapter.connect_calls + self.adapter.start_calls, 0)

    def test_online_rating_needs_resolved_id_and_separate_consent(self):
        cache = self.root / 'data' / 'copilot_cache' / 'maa-prts-123.json'
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(self.path.read_bytes())
        def resolve(code):
            result = self.client.post('/api/copilot/resolve', json={'code': code})
            self.assertEqual(result.headers['cache-control'], 'no-store')
            return result.json()['rating_action']

        with patch('app.copilot_rating._send', return_value='sent') as send:
            self.assertIsNone(resolve(str(cache)))
            offer = resolve('prts://123')
            self.assertEqual(offer['status'], 'available')
            job = dict(id=123, token=offer['token'], rating='Like', confirmed=True)
            for invalid in (dict(id=True), dict(id='123'), dict(rating='None'), dict(confirmed=1),
                            dict(filename=str(cache)), dict(token='invalid')):
                result = self.client.post('/api/copilot/rating', json={**job, **invalid})
                self.assertEqual(result.status_code, 400)
                self.assertNotIn(job['token'], result.text)
            for invalid in (dict(id=124), dict(confirmed=False), dict(token='f'*32)):
                result = self.client.post('/api/copilot/rating', json={**job, **invalid})
                self.assertFalse(result.json()['ok'])
            send.assert_not_called()
            result = self.client.post('/api/copilot/rating', json=job)
            self.assertEqual(result.headers['cache-control'], 'no-store')
            self.assertEqual(result.json(), {'id': 123, 'ok': True, 'status': 'sent'})
            self.assertEqual(resolve('123'), {'status': 'sent'})
            self.assertFalse(self.client.post('/api/copilot/rating', json=job).json()['ok'])
            send.assert_called_once_with(123, 'Like')
        self.assertEqual(self.adapter.connect_calls + self.adapter.start_calls, 0)

    def preview(self, job):
        with patch('app.api.resolve_copilot', side_effect=AssertionError('no network')):
            response = self.client.post('/api/copilot/preview', json=job, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers['cache-control'], 'no-store')
        self.assertEqual(self.adapter.connect_calls + self.adapter.start_calls, 0)
        self.assertNotIn('sensitive-path', response.text)
        self.assertFalse((self.root/'data'/'copilot_runs').exists())
        return response.json()

    def run_plan(self, job):
        plan = self.preview(job)
        response = self.client.post('/api/copilot/start', json=dict(job, plan_id=plan['plan_id']), headers=self.start)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertRegex(response.json()['run_id'], r'^[0-9a-f]{32}$')
        self.assertEqual(response.json()['current_profile'], 'daily')
        self.assertTrue(self.runner.status().copilot)
        self.assertEqual(self.adapter.start_calls, 1)
        return self.adapter.append_calls[0].params

    def assisted(self, version="v6.24.0"):
        self.adapter._asst_cls = type("Core", (), {"get_version": staticmethod(lambda: version)})
        self.adapter._core_dir = self.root
        resource = self.root / "resource"
        resource.mkdir()
        battle = {"char_001_test":{"name":"甲", "profession":"CASTER", "rarity":6}}
        (resource/"battle_data.json").write_text(json.dumps({"chars":battle}), encoding="utf8")
        self.identity = profile_identity(self.store.load("daily"))
        self.record = dict(operators=[dict(id="char_001_test",name="ignore upstream name",elite=2,level=60,
                          potential=4,skill=7,mastery=[None,1,3],modules={"X":2,"Y":None,"unknown":3})])
        snapshot = save_yituliu(self.root, self.identity, self.record, "")
        return dict(self.job, formation=True, operbox_version=snapshot["version"])

    def test_native_training_is_scoped_and_disappears_after_append(self):
        job = self.assisted()
        plan = self.preview(job)
        self.assertEqual(plan["settings"], dict(formation=True, operbox_version=job["operbox_version"]))
        self.assertNotIn("char_001_test", json.dumps(plan))
        original = self.adapter.append_task
        contents = []

        async def inspect(call):
            path = Path(call.params["operbox_data_path"])
            self.assertFalse(path.is_symlink())
            contents.append(json.loads(path.read_bytes()))
            return await original(call)

        self.adapter.append_task = inspect
        params = self.run_plan(job)
        self.assertEqual(set(params), {"filename", "formation", "operbox_data_path"})
        self.assertFalse(Path(params["operbox_data_path"]).exists())
        self.assertTrue(Path(params["filename"]).is_file())
        self.assertEqual(contents, [dict(done=True, source="yituliu", own_opers=[
            dict(id="char_001_test",name="甲",own=True,elite=2,level=60,rarity=6,potential=4,mainSkillLevel=7,
                 skills=[dict(level=0),dict(level=1),dict(level=3)],equips=[dict(type="X",level=2)])])])

    def test_assist_requires_some_skill_data_but_not_positive_mastery(self):
        job = self.assisted()
        self.record["operators"][0]["mastery"] = []
        saved = save_yituliu(self.root, self.identity, self.record, job["operbox_version"])
        job.update(operbox_version=saved["version"], ignore_requirements=True)
        response = self.client.post("/api/copilot/preview", headers=self.headers, json=job)
        self.assertEqual(response.status_code, 400, response.text)
        self.assertIn("缺少技能数据", response.json()["detail"])
        self.assertEqual(self.adapter.connect_calls + self.adapter.start_calls, 0)
        self.record["operators"][0]["mastery"] = [0]
        saved = save_yituliu(self.root, self.identity, self.record, job["operbox_version"])
        job["operbox_version"] = saved["version"]
        self.assertEqual(self.preview(job)["settings"]["operbox_version"], saved["version"])

    def test_list_and_support_settings_reach_precheck_unchanged(self):
        job = self.assisted()
        job.update(copilot_list=[dict(filename=job.pop("filename"), is_raid=True)], support_unit_usage=1,
                   ignore_requirements=True, use_sanity_potion=True)
        params = self.run_plan(job)
        self.assertTrue(params["copilot_list"][0]["is_raid"])
        self.assertTrue(params["ignore_requirements"])
        self.assertTrue(params["use_sanity_potion"])
        self.assertEqual(params["support_unit_usage"],1)
        self.assertFalse(Path(params["operbox_data_path"]).exists())

    def test_scoped_training_rejects_changed_snapshot_profile_and_unreviewed_input(self):
        job = self.assisted()
        plan = self.preview(job)
        for change in (dict(formation=False),dict(task_type="SSSCopilot"),dict(task_type="ParadoxCopilot")):
            response = self.client.post("/api/copilot/preview", headers=self.headers, json={**job, **change})
            self.assertEqual(response.status_code,400)
        response = self.client.post("/api/copilot/start",json=job)
        self.assertEqual(response.status_code,412)
        other = {"If-Match": self.store.load_versioned("other")[1]}
        response = self.client.post("/api/copilot/preview",headers=other,json=dict(job,profile_name="other"))
        self.assertEqual(response.status_code,409)
        save_yituliu(self.root,self.identity,self.record,job["operbox_version"])
        response = self.client.post("/api/copilot/start",headers=self.start,json=dict(job,plan_id=plan["plan_id"]))
        self.assertEqual(response.status_code,409)
        self.assertEqual(self.adapter.connect_calls,0)
        with self.assertRaises(TaskMappingError):
            task_to_append_call(TaskDefinition(id="a",type="Copilot",params=dict(operbox_data_path="/unsafe.json")))

    def test_clear_during_connect_never_dispatches(self):
        job = self.assisted()
        plan = self.preview(job)
        async def connect(profile):
            save_yituliu(self.root, self.identity, None, job["operbox_version"])
            return True
        self.adapter.connect = connect
        response = self.client.post("/api/copilot/start",headers=self.start,json=dict(job,plan_id=plan["plan_id"]))
        self.assertEqual(response.status_code,409,response.text)
        self.assertEqual(self.adapter.append_calls,[])
        self.assertEqual(self.adapter.start_calls,0)

    def test_no_silent_fallback_on_unsupported_or_unknown_core(self):
        job = self.assisted("v6.23.5")
        response = self.client.post("/api/copilot/preview",headers=self.headers,json=job)
        self.assertEqual(response.status_code,400)
        self.assertIn("v6.24.0",response.text)
        self.adapter._asst_cls = None
        plan = self.preview(job)
        response = self.client.post("/api/copilot/start",headers=self.start,json=dict(job,plan_id=plan["plan_id"]))
        self.assertEqual(response.status_code,400,response.text)
        self.assertEqual(self.adapter.append_calls,[])
        self.assertEqual(self.adapter.start_calls,0)

    def test_precheck_failure_cleans_private_file_and_never_starts(self):
        job = self.assisted()
        plan = self.preview(job)
        paths = []
        async def fail(call):
            paths.append(Path(call.params["operbox_data_path"]))
            return 0
        self.adapter.append_task = fail
        response = self.client.post("/api/copilot/start",headers=self.start,json=dict(job,plan_id=plan["plan_id"]))
        self.assertEqual(response.status_code,409)
        self.assertEqual(len(paths),1)
        self.assertFalse(paths[0].exists())
        self.assertNotIn(str(paths[0]),response.text)
        self.assertEqual(self.adapter.start_calls,0)

    def test_review_roles_are_case_insensitive_and_do_not_change_job_data(self):
        self.doc["opers"][0]["role"] = "CaStEr"
        self.doc["groups"] = [{"name":"替补","opers":[{"name":"甲","role":"WARRIOR"},
                                                      {"name":"乙","role":"<private>"},{"name":"丙"}]}]
        self.path.write_text(json.dumps(self.doc), encoding="utf-8")
        row = self.preview(self.job)["rows"][0]
        self.assertEqual(row["operators"][0]["role"], "Caster")
        self.assertEqual([op.get("role") for op in row["choices"][0]["operators"]], ["Warrior", "Unknown", None])
        self.assertNotIn("<private>", str(row))
        dispatched = self.run_plan(self.job)
        self.assertEqual(json.loads(Path(dispatched["filename"]).read_text(encoding="utf-8")),self.doc)

    def test_action_review_does_not_rewrite_or_dispatch_summary_fields(self):
        self.doc['actions'] += [{'type':'Skill','timeout':0,'skip_if_not_ready':False},
                                {'type':'ResetStopwatch'}, {'type':'Output','elapsed_time':6}]
        self.path.write_text(json.dumps(self.doc),encoding='utf-8')
        audit = self.preview(self.job)['rows'][0]['action_review']
        self.assertEqual(audit, {'resets':1,'waits':1,'notes':[
            {'code':'timeout_conflict','stage':1,'step':2,'count':1}]})
        params = self.run_plan(self.job)
        self.assertNotIn('action_review',params)
        self.assertEqual(Path(params['filename']).read_bytes(),self.path.read_bytes())

    def test_reviewed_list_navigation_raid_formation_and_potion(self):
        job = dict(profile_name='daily', copilot_list=[{'filename': str(self.path), 'nav_name_override': '导向一'},
                   {'filename': str(self.path), 'is_raid': True}], use_sanity_potion=True, formation=True, formation_index=4,
                   user_additional=[{'name': '乙', 'skill': 0}], support_unit_usage=2, support_unit_name='丙', add_trust=True)
        params = self.run_plan(job)
        path = Path(params['copilot_list'][0]['filename'])
        self.assertEqual(path.parent, self.root / 'data' / 'copilot_runs')
        self.assertEqual(path.read_bytes(), self.path.read_bytes())
        self.assertEqual(params.pop('copilot_list'), [dict(filename=str(path), id=0, nav_name_override='导向一', is_raid=False),
                                                      dict(filename=str(path), id=1, is_raid=True)])
        self.assertEqual(params, {k: v for k, v in job.items() if k not in {'copilot_list', 'profile_name'}})

    def test_sss_only_uses_filename_and_loops(self):
        stage = dict(stage_name='SSS-1', draw_as_possible=True, actions=[], strategies=[])
        self.path.write_text(json.dumps({'stage_name': 'SSS', 'tool_men': {}, 'stages': [stage]}), encoding='utf-8')
        params = self.run_plan(dict(self.job, task_type='SSSCopilot', loop_times=3))
        self.assertEqual(set(params), {'loop_times', 'filename'})
        self.assertEqual(params['loop_times'], 3)

    def test_paradox_previews_handbook_before_codename_and_invalidates_changed_target(self):
        self.adapter._core_dir = self.root
        resource = self.root / 'resource'
        resource.mkdir()
        path = resource / 'battle_data.json'
        stage = 'mem_demo_1'
        battle = {
            'char_001_other': dict(name='乙', name_en='Example', profession='MEDIC', rarity=5, handbookStageId=stage),
            'char_002_demo': dict(name='甲', profession='CASTER', rarity=6),
            'token_100_demo': dict(name='装置', profession='MEDIC', rarity=3),
            'char_003_xdemo': dict(name='后缀相同', profession='MEDIC', rarity=5)
        }
        path.write_text(json.dumps({'chars':battle}), encoding='utf8')
        self.doc.update(stage_name=stage, groups=[dict(name='A',opers=[dict(name='Example',skill=2)])])
        self.path.write_text(json.dumps(self.doc), encoding='utf8')
        job = dict(self.job, task_type='ParadoxCopilot')
        plan = self.preview(job)
        self.assertEqual(plan['rows'][0]['paradox'],
                         dict(method='handbook', id='char_001_other', name='乙', role='Medic', skill=2))
        del battle['char_001_other']['handbookStageId']
        path.write_text(json.dumps({'chars':battle}), encoding='utf8')
        changed = self.preview(job)
        self.assertEqual(changed['rows'][0]['paradox'],
                         dict(method='codename', id='char_002_demo', name='甲', role='Caster', skill=1))
        response = self.client.post('/api/copilot/start', json=dict(job,plan_id=plan['plan_id']), headers=self.start)
        self.assertEqual(response.status_code,409,response.text)
        self.assertEqual(self.adapter.connect_calls + self.adapter.start_calls,0)
        self.assertFalse((self.root/'data'/'copilot_runs').exists())
        params = self.run_plan(job)
        self.assertEqual(set(params), {'filename'})
        self.assertEqual(Path(params['filename']).read_bytes(), self.path.read_bytes())

    def test_paradox_ambiguous_and_unavailable_targets_do_not_fall_through(self):
        from app.copilot_paradox import ParadoxCatalogue
        resource = self.root / 'resource'
        resource.mkdir()
        row = dict(stage='mem_a_1', operators=[], choices=[])
        def lookup(chars, client='Official'):
            (resource/'battle_data.json').write_text(json.dumps({'chars':chars}), encoding='utf8')
            return ParadoxCatalogue(self.root, client).target(row)
        op = dict(name='甲', profession='WARRIOR', rarity=6)
        exact = dict(op, handbookStageId=row['stage'], name_kr_unavailable=True)
        self.assertEqual(lookup({'char_01_aa':op,'token_03_a':op}), {'method':'unknown'})
        self.assertEqual(lookup({'char_01_a':op,'char_02_a':op}), {'method':'ambiguous'})
        self.assertEqual(lookup({'char_01_a':op,'char_02_b':exact}, 'YoStarKR'), {'method':'unavailable'})
        self.assertEqual(lookup({'char_01_a':exact,'char_02_b':exact}), {'method':'ambiguous'})
        self.assertEqual(lookup({'char_01_a':dict(op,rarity=2)})['skill'],0)
        row['operators'] = [dict(name='甲',skill=2)]
        row['choices'] = [dict(operators=[dict(name='甲',skill=3)])]
        self.assertIsNone(lookup({'char_01_a':op})['skill'])
        row['stage'] = 'mem_a_b_1'
        self.assertEqual(lookup({'char_01_a_b':op})['id'],'char_01_a_b')

    def test_paradox_keeps_path_list(self):
        params = self.run_plan({'profile_name': 'daily', 'task_type': 'ParadoxCopilot', 'list': [str(self.path)]})
        self.assertEqual(set(params), {'list'})
        self.assertEqual(Path(params['list'][0]).read_bytes(), self.path.read_bytes())

    def test_start_never_downgrades_a_partial_review_or_replays_a_stale_plan(self):
        body = dict(self.job, plan_id=self.preview(self.job)['plan_id'])
        def refuse(job, headers, code=409):
            reply = self.client.post('/api/copilot/start', json=job, headers=headers)
            self.assertEqual(reply.status_code, code, reply.text)
            self.assertEqual(self.adapter.connect_calls + self.adapter.start_calls, 0)
        refuse(self.job, self.start)
        refuse(body, self.headers)
        refuse(body, {}, 412)
        refuse(body, {**self.headers, 'X-MAA-Start-Token': 'a'*32})
        refuse(dict(body, profile_name='other'), self.start, 412)
        refuse(dict(body, loop_times=2), self.start)
        self.path.write_bytes(self.path.read_bytes()+b' ')
        refuse(body, self.start)
        self.store.save(Profile(name='daily', display_name='changed'))
        refuse(body, self.start, 412)
        self.assertFalse((self.root/'data'/'copilot_runs').exists())

    def test_configuration_changed_during_file_copy_does_not_launch(self):
        from app.copilot_review import CopilotPlan
        body = dict(self.job, plan_id=self.preview(self.job)['plan_id'])
        freeze = CopilotPlan.freeze
        def edit_profile(plan, directory):
            result = freeze(plan, directory)
            self.store.save(Profile(name='daily', display_name='v2'))
            return result
        with patch.object(CopilotPlan, 'freeze', edit_profile):
            response = self.client.post('/api/copilot/start', json=body, headers=self.start)
        self.assertEqual(response.status_code, 412)
        self.assertEqual(self.adapter.connect_calls + self.adapter.start_calls, 0)

    def test_review_privacy_and_bounds(self):
        for changed in ({'filename': 'maa://123'}, {'filename': ''}, {'loop_times': True}, {'loop_times': 0},
                        {'user_additional': [{'name': '秘密', 'skill': 9}]}, {'support_unit_usage': 4},
                        {'formation_index': 5}, {'use_sanity_potion': 'false'}, {'task_type': 'SSSCopilot'}):
            with self.subTest(changed=changed):
                response = self.client.post('/api/copilot/preview', json=dict(self.job, **changed), headers=self.headers)
                self.assertEqual(response.status_code, 400)
                self.assertNotIn('sensitive-path', response.text)
                self.assertNotIn('秘密', response.text)
        self.assertEqual(self.adapter.connect_calls + self.adapter.start_calls, 0)

    def test_stop_requires_real_copilot_ownership_and_current_run(self):
        current = self.runner._status
        current.run_id = 'b'*32
        with patch.object(self.runner, 'stop') as stop:
            for task in (None, 'copilot-disguised-daily-task'):
                current.current_task = task
                self.assertEqual(self.client.post('/api/copilot/stop').status_code, 409)
            current.copilot = True
            self.assertEqual(self.client.post('/api/copilot/stop?run_id=old').status_code, 409)
            stop.assert_not_awaited()
            self.assertEqual(self.client.post('/api/copilot/stop?run_id=' + current.run_id).status_code, 200)
            stop.assert_awaited_once()


class CopilotRuntimeContractTest(unittest.TestCase):
    """这些断言是为了让「非阻塞启动」「自动连接」两条修复一旦回退就变红。"""

    def _client(self, connected=True):
        adapter = RecordingAdapter(connected=connected)
        events = EventBus()
        runner = MaaRunnerService(adapter, events)
        directory = self.enterContext(tempfile.TemporaryDirectory())
        store = ProfileStore(Path(directory) / "profiles")
        store.save(Profile(name="daily"))
        app = FastAPI()
        app.include_router(create_api_router(store, runner, events, project_root=Path(directory)))
        return adapter, TestClient(app)

    def test_start_does_not_block_on_task_chain(self):
        adapter, client = self._client()

        client.post("/api/copilot/start", json={"name": "x", "filename": "a.json"})

        self.assertIs(adapter.last_start_wait, False)

    def test_start_connects_when_adapter_not_connected(self):
        adapter, client = self._client(connected=False)

        payload = client.post(
            "/api/copilot/start",
            json={"name": "x", "filename": "a.json", "profile_name": "daily"},
        ).json()

        self.assertTrue(payload["ok"])
        self.assertEqual(adapter.connect_calls, 1)

    def test_named_profiles_never_fall_back_to_a_different_account(self):
        adapter, client = self._client()
        for name, status in [("missing", 404), ("../invalid", 400), ("   ", 400), (" daily ", 400)]:
            for url, request in [("/api/tools/run", {"tool": "depot"}),
                                 ("/api/copilot/start", {"name": "test", "filename": "a.json"})]:
                with self.subTest(name=name, url=url):
                    response = client.post(url, json={**request, "profile_name": name})
                    self.assertEqual(response.status_code, status)
        self.assertEqual(adapter.connect_calls, 0)
        self.assertFalse(adapter.append_calls)

    def test_recruit_tool_cannot_be_converted_to_daily_recruitment(self):
        adapter, client = self._client()
        body = {"tool": "recruit_calc", "profile_name": "daily"}
        for params in ({"confirm": [3]}, {"times": 5}, {"expedite": True}, {"force_refresh": True}):
            response = client.post("/api/tools/run", json={**body, "params": params})
            self.assertEqual(response.status_code, 400)
        stale = client.post("/api/tools/run", json=body, headers={"X-MAA-Tools-Identity": "stale"})
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(adapter.append_calls, [])
        self.assertEqual(adapter.connect_calls, 0)
        identity = client.get("/api/tools/state?profile_name=daily").json()["identity"]
        result = client.post("/api/tools/run", json={**body, "params": {"confirm": [], "select": [4]}},
                             headers={"X-MAA-Tools-Identity": identity})
        self.assertTrue(result.json()["ok"])
        call, = adapter.append_calls
        self.assertEqual(call.task_id, "tool-recruit_calc")
        self.assertEqual(call.params["confirm"], [-1])
        self.assertEqual(call.params["select"], [4])
        self.assertEqual(call.params["times"], 0)

    def test_tools_run_uses_core_task_types_only(self):
        adapter, client = self._client()
        core_types = {
            "Fight", "StartUp", "CloseDown", "Award", "Mall", "Infrast", "Recruit", "Roguelike",
            "Copilot", "SSSCopilot", "ParadoxCopilot", "SingleStep", "VideoRecognition",
            "Depot", "OperBox", "Reclamation", "Custom", "StrongholdProtocol",
        }

        for tool in ("recruit_calc", "depot", "operbox", "stronghold_protocol", "gacha_once"):
            body = {"tool": tool, "profile_name": "daily"}
            response = client.post("/api/tools/run", json=body)
            if tool == "gacha_once":
                self.assertEqual(response.status_code, 428)
                self.assertEqual(len(adapter.append_calls), 4)
                response = client.post("/api/tools/run", json=body, headers={
                    "X-MAA-Confirmation": response.json()["detail"]["confirmation"],
                })
            self.assertTrue(response.json()["ok"])

        self.assertEqual(len(adapter.append_calls), 5)
        for call in adapter.append_calls:
            self.assertIn(call.type, core_types, f"{call.type} 不是 MaaCore 支持的任务类型")
        self.assertIs(adapter.last_start_wait, False)


if __name__ == "__main__":
    unittest.main()
