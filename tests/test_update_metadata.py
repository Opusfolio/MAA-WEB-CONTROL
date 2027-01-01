import http.client
import json
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from app.update_helpers import GUI_STAGE_ACTIVITY_URLS, INCREMENTAL_TASKS_URLS
from app.update_metadata import sync_metadata
from app.update_progress import UpdateProgress
from test_versions_update import make_service, resource_json, stage_activity_json, write_json


class OnlineMetadataTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.core = self.root / 'core'
        self.calendar = self.core / 'cache/gui/StageActivityV2.json'
        self.tasks = self.core / 'cache/resource/tasks/tasks.json'
        for path in self.calendar, self.tasks:
            write_json(path, {'previous': {}})
        self.progress = UpdateProgress()

    def test_official_fallback_after_interrupted_transfer_and_error_document(self):
        for calendar, urls, path, payload in [
            (True, GUI_STAGE_ACTIVITY_URLS, self.calendar, stage_activity_json()),
            (False, INCREMENTAL_TASKS_URLS, self.tasks, {'Test@Start': {'algorithm': 'JustReturn'}}),
        ]:
            seen = []

            def fetch(url, target):
                seen.append(url)
                self.assertEqual(target.parent, path.parent)
                self.assertNotEqual(target.suffix, '.json')
                self.assertEqual(json.loads(path.read_text()), {'previous': {}})
                if len(seen) == 1:
                    target.write_bytes(b'{')
                    raise http.client.IncompleteRead(b'')
                write_json(target, {'message': 'private'} if len(seen) == 2 else payload)

            result = sync_metadata(self.core, fetch, self.progress, calendar=calendar)
            self.assertEqual(result, {'ok': True, 'source': 'GithubManifest'})
            self.assertEqual(seen, list(urls))
            self.assertIn('/MaaRelease/contents/MaaAssistantArknights/api/', seen[-1])
            self.assertTrue(seen[-1].endswith(('gui/StageActivityV2.json' if calendar else 'resource/tasks.json') + '?ref=main'))
            self.assertEqual(json.loads(path.read_text()), payload)
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_broken_supplement_never_replaces_previous_cache(self):
        for calendar, path, invalid in [
            (True, self.calendar, ['{"Official":{"sideStoryStage":[]}}', '{"Official":{"resourceCollection":0}}',
                                   '{"Official":{"sideStoryStage":{"A":{"Stages":[1]}}}}', '{"A":{}}']),
            (False, self.tasks, ['{"A":null}', '{"A":{"next":NaN}}', '{"A":{},"A":{}}',
                                 '{"error":{}}', '{"Official":{"sideStoryStage":{}}}']),
        ]:
            for raw in [*invalid, '{}', '[]', '<html>', '{"message":"token"}']:
                with self.subTest(calendar=calendar, raw=raw):
                    before = path.read_bytes()
                    result = sync_metadata(self.core, lambda _, tmp: tmp.write_text(raw, encoding='utf8'),
                                           self.progress, calendar=calendar)
                    self.assertEqual(result, {'ok': False})
                    self.assertEqual(path.read_bytes(), before)
                    self.assertEqual(list(path.parent.iterdir()), [path])

    def test_local_replace_failure_does_not_redownload_or_truncate(self):
        before = self.calendar.read_bytes()
        with patch.object(Path, 'replace', side_effect=PermissionError) as replace:
            result = sync_metadata(self.core, lambda _, tmp: write_json(tmp, stage_activity_json()),
                                   self.progress, calendar=True)
        self.assertFalse(result['ok'])
        replace.assert_called_once()
        self.assertEqual(self.calendar.read_bytes(), before)
        self.assertEqual(list(self.calendar.parent.iterdir()), [self.calendar])

    def test_package_source_and_independent_supplement_outcomes_survive_public_projection(self):
        write_json(self.core / 'resource/version.json', resource_json('Old', 'Old', '2026-12-09 11:41:06.000'))
        service = make_service(self.root, self.core)
        service._progress.stage('install', source='CNB')
        seen = []

        def fetch(url, path):
            seen.append(url)
            if url == GUI_STAGE_ACTIVITY_URLS[1]:
                write_json(path, stage_activity_json())
            else:
                raise TimeoutError('private')

        service._download_file = fetch
        service._resource_action = service._finish_resource_install(self.core, 'Official', 1)
        action = service.state['resource_action']
        self.assertEqual(action['source'], 'CNB')
        self.assertEqual(service._progress.snapshot()['source'], 'CNB')
        self.assertEqual(action['stage_activity'], {'ok': True, 'source': 'MaaApi2'})
        self.assertEqual(action['incremental_tasks'], {'ok': False})
        self.assertEqual(seen, [*GUI_STAGE_ACTIVITY_URLS[:2], *INCREMENTAL_TASKS_URLS])
        self.assertEqual(json.loads(self.tasks.read_text()), {'previous': {}})
        self.assertIn('任务增量同步失败', action['message'])
        for secret in ['private', 'https://', str(self.root)]:
            self.assertNotIn(secret, str(action))
