import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import create_api_router
from app.events import EventBus
from app.logs import MaaLogService
from app.runner import DryRunMaaAdapter, MaaRunnerService
from app.storage import ProfileStore


class LogApiTest(unittest.TestCase):
    def open_fixture(self, *, with_root=True):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        data = base / 'data'
        store = ProfileStore(data / 'profiles')
        events = EventBus()
        logs = MaaLogService(events)
        runner = MaaRunnerService(DryRunMaaAdapter(), events, logs)
        app = FastAPI()
        app.include_router(create_api_router(store, runner, events, logs, project_root=base if with_root else None))
        return self.enterContext(TestClient(app)), data, events, logs

    def test_summary_zip_contains_only_previewed_content_not_new_events_or_client_input(self):
        client, data, events, logs = self.open_fixture()
        logs.append('private account',raw={'device':'private'})
        events.emit('ledger.error','private',level='error',detail={'url':'https://invalid/private'})
        before = list(data.rglob('*'))
        with patch.object(logs,'cards',side_effect=AssertionError):
            url = '/api/logs/support'
            response = client.get(url)
            self.assertEqual(response.headers['cache-control'], 'no-store')
            self.assertNotIn('private',response.text)
            token, preview = response.json()['preview_id'], response.json()['preview']
            self.assertEqual(preview['cards'],1)
            self.assertEqual(preview['advice'],['check_ledger'])
            events.emit('runner.review','changed',level='warning')
            self.assertNotEqual(preview, client.get(url).json()['preview'])
            for body in ({'preview_id':'private'}, {'preview_id':token,'data':'private'}, ['private']):
                error = client.post(url,json=body)
                self.assertEqual(error.status_code,400)
                self.assertNotIn('private',error.text)
            self.assertEqual(client.post(url,json={'preview_id':'x'*32}).status_code,409)
            response = client.post(url,json={'preview_id':token})
            self.assertEqual(response.headers['cache-control'],'no-store')
            self.assertEqual(response.headers['content-type'],'application/zip')
            with ZipFile(io.BytesIO(response.content)) as z:
                self.assertEqual(z.namelist(),['support.json'])
                self.assertEqual(json.loads(z.read('support.json')),preview)
        detailed = client.get('/api/logs/archive')
        self.assertEqual(detailed.headers['cache-control'],'no-store')
        with ZipFile(io.BytesIO(detailed.content)) as z:
            self.assertIn(b'private account',z.read('web-logs.json'))
            self.assertNotIn(b'https://invalid',z.read('web-logs.json'))
        self.assertEqual(list(data.rglob('*')),before)

    def test_scope_never_opens_contents_or_accepts_paths_or_restore_requests(self):
        client, data, _, _ = self.open_fixture()
        (data / 'profiles').mkdir(parents=True,exist_ok=True)
        (data / 'profiles' / 'private.json').write_bytes(b'not valid json')
        (data / 'remote_control.json').write_bytes(b'not backed up')
        (data / 'run_history.json').write_bytes(b'only metadata')
        url = '/api/backup/scope'
        with patch('app.backup._read_file',side_effect=AssertionError):
            result = client.get(url,params={'data_dir':'irrelevant'})
        self.assertEqual(result.headers['cache-control'],'no-store')
        self.assertEqual(result.json()['files'],2)
        self.assertEqual(result.json()['profiles'],1)
        self.assertTrue(result.json()['run_history'])
        self.assertNotIn('private',result.text)
        self.assertEqual(client.post(url).status_code,405)
        self.assertEqual(client.post('/api/backup/restore').status_code,404)
        with patch('app.api.backup_scope',side_effect=PermissionError('private')):
            failure = client.get(url)
        self.assertEqual(failure.status_code,409)
        self.assertNotIn('private',failure.text)
        self.assertEqual(self.open_fixture(with_root=False)[0].get(url).status_code,501)

    def test_log_card_routes_expose_current_run_shape(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProfileStore(Path(directory))
            events = EventBus()
            logs = MaaLogService(events)
            runner = MaaRunnerService(DryRunMaaAdapter(), events, logs)
            app = FastAPI()
            app.include_router(create_api_router(store, runner, events, logs))
            logs.clear()
            logs.append("hello", color_key="InfoLogBrush")

            with TestClient(app) as client:
                cards = client.get("/api/logs/cards?run_id=current")
                cleared = client.post("/api/logs/clear")
                missing_thumbnail = client.get("/api/logs/thumbnails/missing")

        self.assertEqual(cards.status_code, 200)
        self.assertEqual(cards.json()["cards"][0]["items"][0]["content"], "hello")
        self.assertEqual(cleared.status_code, 200)
        self.assertEqual(missing_thumbnail.status_code, 404)


if __name__ == "__main__":
    unittest.main()
