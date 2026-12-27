import io
import json
import unittest
from copy import deepcopy
from zipfile import ZipFile

from app.diagnostics import SupportPreviews, build_log_archive, build_support_archive, build_support_preview
from app.version import WEB_VERSION


class SupportBundleTest(unittest.TestCase):
    def test_only_fixed_buckets_leave_the_server(self):
        private = {
            'account': 'alice', 'id': 413424323, 'path': r'C:\alice\test', 'url': 'https://example.org',
            'command': 'echo private', 'message': 'eyJabcd.eyJsecret.signature', 'token': 'private',
            'detail': {'payload': b'not JSON', 'screenshot': object()}, 'ts': '2020-01-01',
        }
        events = [dict(private, type=kind, level=level) for kind, level in (
            ('maa.task_chain.error', 'error'), ('runner.connecting', 'info'),
            ('maa.sub_task.error', 'error'), ('runner.startup_retry.exhausted', 'warning'),
            ('maa.task_chain.start.alice', 'private'), ([], {}), ('ledger.error', 'error'),
        )]
        preview = build_support_preview([private], events)
        zeros = dict.fromkeys('core queue connection runner scheduler ledger notification update remote other'.split(), 0)
        self.assertEqual(preview, {
            'schema': 1, 'web_version': WEB_VERSION, 'cards': 1, 'events': 7,
            'levels': dict(debug=0, info=1, warning=1, error=3, other=2),
            'categories': dict(zeros, core=1, queue=1, connection=2, ledger=1, other=2),
            'errors': dict(zeros, core=1, queue=1, ledger=1),
            'advice': ['check_core', 'check_queue', 'check_connection', 'check_ledger'],
        })
        events.clear()
        payload = build_support_archive(preview)
        self.assertEqual(build_support_archive(preview), payload)
        with ZipFile(io.BytesIO(payload)) as archive:
            self.assertEqual(archive.namelist(), ['support.json'])
            self.assertEqual(json.loads(archive.read('support.json')), preview)

    def test_reject_modified_or_extended_preview(self):
        preview = build_support_preview([], [])
        self.assertEqual(preview['advice'], [])
        for change in ({'cards': True}, {'events': 123}, {'schema': 2}, {'web_version': 'private'},
                       {'detail': 'private'}, {'levels': {'private': 3}}, {'advice': ['private']},
                       {'categories': dict(preview['categories'], private=0)}, {'errors': []}, {'advice': ['check_queue']}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                build_support_archive({**deepcopy(preview), **change})
        for level in ('warning','error'):
            bad = build_support_preview(0,[{'level':level,'type':'scheduler.error'}])
            bad['advice'] = []
            with self.assertRaises(ValueError):
                build_support_archive(bad)

    def test_support_preview_is_immutable_bounded_expires_and_has_no_client_generated_content(self):
        current = 0
        snapshots = SupportPreviews(now=lambda: current)
        first = snapshots.issue(8,[dict(type='notification.failed',level='error')])
        first['preview']['advice'].append('private')
        self.assertIsNone(snapshots.download('unknown'))
        with ZipFile(io.BytesIO(snapshots.download(first['preview_id']))) as z:
            self.assertEqual(json.loads(z.read('support.json'))['advice'],['check_notification'])
        for i in range(32):
            last = snapshots.issue(i,[])
        self.assertIsNone(snapshots.download(first['preview_id']))
        current = 299.999
        self.assertTrue(snapshots.download(last['preview_id']))
        current = 300
        self.assertIsNone(snapshots.download(last['preview_id']))

    def test_detailed_archive_stays_separate(self):
        event = {'message': 'hello eyJabc.eyJprivate.secret Bearer private', 'cookie': 'private',
                 'detail': {'device': 'private'}, 'raw': 'private', 'tooltip': 'private', 'account_name':'private',
                 'content':'wss://private/foo\n account_name=private\n token: private\nCookie: a=private; b=private'}
        with ZipFile(io.BytesIO(build_log_archive([], [event], None))) as bundle:
            self.assertEqual(set(bundle.namelist()), {'README.txt', 'web-logs.json'})
            raw = bundle.read('web-logs.json')
            self.assertIn(b'hello', raw)
            self.assertNotIn(b'private', raw)
