import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import create_api_router
from app.events import EventBus
from app.inference import inference_devices
from app.ocr_check import OcrRequest, OcrUnavailable, _cases, _evaluate, _request, _run, check_ocr
from app.runner import DryRunMaaAdapter, MaaRunnerService
from app.scheduler import SchedulerService
from app.storage import ProfileStore


class OcrCheck(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.res = self.root / 'resource'
        folder = self.res / 'ocr_compat'
        folder.mkdir(parents=True)
        (folder/'sample.png').write_bytes(b'test')
        self.path = folder/'cases.json'
        self.case = dict(id='word', image='ocr_compat/sample.png', clients=['all'],
                         expected_texts=['AA BB', 'CC'], min_score=.8, roi=[1,2,3,4])
        self.example = dict(id='word', index=0, total=1, ok=True, elapsed_ms=6,
                            active_backend='webgpu', fell_back_to_cpu=False,
                            results=[dict(text='AA\tBB', score=.88), dict(text='CC', score=.8)])
        self.write([self.case])

    def write(self, cases):
        self.path.write_text(json.dumps(dict(version=2, cases=cases)), encoding='utf-8')

    def test_manifest_filters_clients_and_only_passes_core_inputs(self):
        self.write([self.case, dict(self.case,id='cn',clients=['Official','Bilibili']),
                    dict(self.case,id='en',clients=['YoStarEN'])])
        for c, key in [('Official','cn'), ('Bilibili','cn'), ('YoStarEN','en')]:
            req = json.loads(_request(self.res, _cases(self.res, c), c))
            self.assertEqual([x['id'] for x in req['cases']], ['word', key])
            self.assertEqual(req.get('global_client'), c if key == 'en' else None)
            self.assertEqual(set(req['cases'][0]), {'id','image','roi'})

    def test_manifest_rejects_invalid_or_escaping_input(self):
        for change in [dict(image='../sample.png'), dict(image=str(self.path)), dict(roi=[1,2,3]),
                       dict(min_score=-1), dict(expected_texts=['ok',None]), dict(use_char_model='true')]:
            self.write([dict(self.case, **change)])
            with self.assertRaises(OcrUnavailable):
                _cases(self.res, 'Official')
        self.write([self.case, self.case])
        with self.assertRaises(OcrUnavailable):
            _cases(self.res, 'Official')

    def test_text_comparison_is_ordered_case_sensitive_and_ignores_whitespace(self):
        self.assertTrue(_evaluate(self.case,self.example)['passed'])
        row = self.example['results'][0]
        for results in [[], [row], list(reversed(self.example['results'])),
                        [row,dict(text='cc',score=1)], [row,dict(text='CC',score=.799)],
                        [row,dict(text='CC',score=float('nan'))]]:
            self.assertFalse(_evaluate(self.case,dict(self.example,results=results))['passed'])
        self.assertTrue(_evaluate(dict(self.case,expected_texts=[]),dict(self.example,results=[]))['passed'])

    def test_worker_splits_gpu_fallback_from_text_accuracy(self):
        cfg = OcrRequest(backend='webgpu',device=3)
        contents = [self.example, dict(total=1, all_ok=True)]

        def evaluate(data, callback, context):
            self.assertIsNone(context)
            self.assertEqual(json.loads(data)['cases'][0]['id'], 'word')
            for what, details in zip(['OcrEvalItem','OcrEvalSummary'],contents):
                callback(0, json.dumps(dict(what=what,details=details)).encode(), None)
            return True

        lib = Mock()
        lib.AsstEvalOcr.side_effect = evaluate
        with patch('app.ocr_check.prepare_inference', return_value=lib):
            def run():
                return _run(self.root, self.root/'tmp', cfg)

            self.assertTrue(run()['ok'])
            contents[1]['word_ocr'] = dict(active_backend='cpu',fell_back_to_cpu=True,
                                           fallback_reason='private path')
            report = run()
            self.assertTrue(report['fallback'] and report['accurate'])
            self.assertFalse(report['ok'])
            self.assertNotIn('private path', str(report))
            contents[0] = dict(self.example,id='unexpected')
            with self.assertRaises(OcrUnavailable):
                run()
            contents.clear()
            with self.assertRaises(OcrUnavailable):
                run()

    @patch('app.ocr_check.platform.system',return_value='Linux')
    def test_timeout_and_crash_are_reported_without_raw_paths(self, _):
        (self.root/'libMaaCore.so').touch()
        for result in [subprocess.TimeoutExpired('secret',90), SimpleNamespace(returncode=-11)]:
            with patch('app.ocr_check.subprocess.run',side_effect=[result]) as launch:
                with self.assertRaises(OcrUnavailable) as error:
                    check_ocr(self.root,OcrRequest())
                self.assertNotIn('secret',str(error.exception))
                self.assertNotIn(str(self.root),str(error.exception))
                self.assertEqual(launch.call_args.kwargs['timeout'],90)
                self.assertFalse(Path(launch.call_args.args[0][4]).exists())

    @patch('app.inference.platform.system',return_value='Linux')
    def test_vulkan_devices_software_and_missing_driver(self, _):
        output = b'GPU0:\n deviceName = Hardware A\nGPU1:\n deviceType = PHYSICAL_DEVICE_TYPE_CPU\n deviceName = llvmpipe\n'
        with patch('app.inference.subprocess.run',return_value=SimpleNamespace(returncode=0,stdout=output)):
            info = inference_devices()
            self.assertEqual(info['source'],'vulkan')
            self.assertEqual(info['devices'],[{'name':'Hardware A','software':False},
                                             {'name':'llvmpipe','software':True}])
        with patch('app.inference.subprocess.run',side_effect=FileNotFoundError), patch.object(Path,'glob',return_value=[]):
            self.assertEqual(inference_devices(),{'devices':[],'source':'unknown'})

    def test_api_blocks_busy_or_scheduled_and_releases_maintenance_without_saving(self):
        events = EventBus()
        scheduler = SchedulerService(events,self.root/'schedule.json')
        runner = MaaRunnerService(DryRunMaaAdapter(),events)
        app = FastAPI()
        app.include_router(create_api_router(ProfileStore(self.root/'profiles'),runner,events,
                                             scheduler=scheduler,project_root=self.root))
        client = self.enterContext(TestClient(app))
        with patch('app.api.inference_devices', return_value={'source':'unknown','devices':[]}) as scan:
            self.assertEqual(client.post('/api/inference/devices').json()['devices'], [])
            scan.assert_called_once_with()
        url = '/api/inference/ocr'
        with patch('app.api.check_ocr') as probe:
            self.assertEqual(client.post(url,json={}).status_code,409)
            runner.adapter._core_dir = self.root
            for bad in [{'client':'../x'},{'device':-1},{'device':True},{'image':'evil'},{'backend':'typo'}]:
                self.assertEqual(client.post(url,json=bad).status_code,422)
            with patch.object(scheduler,'maintenance_window',return_value={'blocked':True}):
                self.assertEqual(client.post(url,json={}).status_code,409)
            self.assertTrue(runner.begin_maintenance())
            self.assertEqual(client.post(url,json={}).status_code,409)
            runner.end_maintenance()
            probe.assert_not_called()
            probe.side_effect = [OcrUnavailable('缺少样例'), {'ok':True}]
            self.assertEqual(client.post(url,json={}).status_code,409)
            self.assertEqual(client.post(url,json={'backend':'cpu'}).json(),{'ok':True})
            self.assertFalse(runner.is_running())
            self.assertFalse((self.root/'data/inference.json').exists())
