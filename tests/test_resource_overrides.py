import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app.resource_paths import resource_incremental_roots


TASKS = 'resource/tasks/tasks.json'
LEGACY = 'resource/tasks.json'
OCR = 'resource/tasks/hotfix/ocr_replace.json'
NUMBER = 'NumberOcrReplaceHotfix'


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8-sig')


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


class ResourceOverridesTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.core = self.root / 'core'
        self.cache = self.core / 'cache'
        self.overlay = self.root / 'data/resource_overrides'
        self.patch = self.overlay / 'patches.json'

    def roots(self, client='Official'):
        return resource_incremental_roots(self.core, client, project_root=self.root)

    def test_absent_never_creates_or_reuses_files(self):
        self.assertEqual(self.roots(), [])
        self.assertFalse((self.root / 'data').exists())
        write(self.overlay / TASKS, {'stale': {}})
        self.assertEqual(self.roots(), [])
        self.assertTrue((self.overlay / TASKS).exists())

    def test_shallow_merge_after_cache_and_region_without_source_changes(self):
        region = self.core / 'resource/global/YoStarJP'
        hotfix = self.cache / 'resource/global/YoStarJP'
        write(self.core / TASKS, {'A': {'base': 1, 'next': ['C']}, 'C': {}})
        write(self.cache / TASKS, {'A': {'base': 2, 'nested': {'old': 1}}})
        write(region / TASKS, {'A': {'region': 'JP'}})
        write(hotfix / TASKS, {'A': {'base': 3}})
        write(self.patch, {'tasks': {'A': {'nested': {'new': 1}}, 'B': {'action': 'Stop'}}})
        original = (self.cache / TASKS).read_bytes()
        self.assertEqual(self.roots('YoStarJP'), [self.cache, region, hotfix, self.overlay])
        self.assertEqual(read(self.overlay / TASKS), {
            'A': {'base': 3, 'next': ['C'], 'nested': {'new': 1}, 'region': 'JP'}, 'B': {'action': 'Stop'},
        })
        self.assertEqual((self.cache / TASKS).read_bytes(), original)
        self.assertEqual(self.roots('Bilibili'), [self.cache, self.overlay])
        self.assertNotIn('region', read(self.overlay / TASKS)['A'])
        write(self.cache / TASKS, {'A': {'base': 4}})
        self.roots()
        self.assertEqual(read(self.overlay / TASKS)['A']['base'], 4)

    def test_ocr_order_metadata_refresh_and_retired_outputs(self):
        write(self.core / LEGACY, {'A': {'text': ['a']}})
        write(self.core / OCR, {NUMBER: {'algorithm': 'OcrDetect', 'ocrReplace': [['O', '0']]}})
        write(self.cache / OCR, {NUMBER: {'ocrReplace': [['B', '8']]}})
        tasks = {'A': {'maxTimes': 1}}
        changes = {NUMBER: [['B', '8'], ['^一', ''], ['^一', ''], ['B', '6']]}
        write(self.patch, {'tasks': tasks, 'ocr_replace_append': changes})
        self.assertEqual(self.roots(), [self.cache, self.overlay])
        self.assertEqual(read(self.overlay / OCR), {NUMBER: {
            'algorithm': 'OcrDetect', 'ocrReplace': [['B', '8'], ['^一', ''], ['B', '6']],
        }})
        self.assertEqual(read(self.overlay / LEGACY), read(self.overlay / TASKS))
        with patch.object(Path, 'replace', side_effect=AssertionError('unchanged content rewritten')):
            self.assertEqual(self.roots(), [self.cache, self.overlay])
        write(self.patch, {'tasks': tasks})
        self.assertEqual(self.roots(), [self.cache, self.overlay])
        self.assertEqual(read(self.overlay / LEGACY), {'A': {'text': ['a'], 'maxTimes': 1}})
        self.assertFalse((self.overlay / 'resource/tasks').exists())
        write(self.patch, {'ocr_replace_append': changes})
        self.assertEqual(self.roots(), [self.cache, self.overlay])
        self.assertFalse((self.overlay / LEGACY).exists())
        self.assertFalse((self.overlay / TASKS).exists())

    def test_malformed_input_and_io_failure_never_load_previous_output(self):
        write(self.core / TASKS, {'A': {}})
        write(self.patch, {'tasks': {'A': {'maxTimes': 2}}})
        self.assertEqual(self.roots(), [self.overlay])
        for path in (self.core / TASKS, self.patch):
            old = path.read_bytes()
            path.write_bytes(b'{')
            with self.assertLogs('app.resource_paths', 'WARNING'):
                self.assertEqual(self.roots(), [])
            path.write_bytes(old)
        write(self.patch, {'tasks': {'A': {'maxTimes': 3}}})
        with patch.object(Path, 'replace', side_effect=OSError), self.assertLogs('app.resource_paths', 'WARNING'):
            self.assertEqual(self.roots(), [])
        self.assertEqual(read(self.overlay / TASKS)['A']['maxTimes'], 2)
        self.assertEqual({p.name for p in self.overlay.iterdir()}, {'patches.json', 'resource'})
        write(self.patch, {})
        self.assertEqual(self.roots(), [])

    def test_invalid_shapes_and_paths_are_rejected(self):
        write(self.core / OCR, {NUMBER: {'ocrReplace': []}})
        write(self.core / TASKS, {'A': {}})
        for value in [[], {'tasks': []}, {'tasks': {'A': 1}}, {'tasks': {'../outside': {}}},
                      {'tasks': {'A': {'template': '..\\outside.png'}}},
                      {'ocr_replace_append': {NUMBER: [['a', 1]]}}, {'ocr_replace_append': {'missing': []}}]:
            write(self.patch, value)
            with self.subTest(value=value), self.assertLogs('app.resource_paths', 'WARNING'):
                self.assertEqual(self.roots(), [])
        self.assertFalse((self.overlay / 'resource').exists())
        write(self.patch, {})
        write(self.core / 'resource/global/escaped/resource/tasks.json', {})
        self.assertEqual(self.roots('escaped/../escaped'), [])

    def test_non_finite_values_in_unselected_nodes_also_abort_loading(self):
        write(self.patch, {'tasks': {'A': {'maxTimes': 1}}})
        write(self.core / TASKS, {})
        for token in ('NaN', 'Infinity', '-Infinity', '1e400'):
            (self.core / TASKS).write_text('{"C":{"x":' + token + '}}', encoding='utf-8')
            with self.subTest(token=token), self.assertLogs('app.resource_paths', 'WARNING'):
                self.assertEqual(self.roots(), [])
        self.assertFalse((self.overlay / 'resource').exists())

    def test_hard_links_are_not_read_or_overwritten(self):
        outside = self.root / 'outside.json'
        write(outside, {'tasks': {'A': {'maxTimes': 1}}})
        original = outside.read_bytes()
        self.overlay.mkdir(parents=True)
        os.link(outside, self.patch)
        with self.assertLogs('app.resource_paths', 'WARNING'):
            self.assertEqual(self.roots(), [])
        self.patch.unlink()
        self.patch.write_bytes(original)
        (self.overlay / TASKS).parent.mkdir(parents=True)
        os.link(outside, self.overlay / TASKS)
        with self.assertLogs('app.resource_paths', 'WARNING'):
            self.assertEqual(self.roots(), [])
        self.assertEqual(outside.read_bytes(), original)
        self.assertTrue(outside.samefile(self.overlay / TASKS))

    def test_non_regular_file_and_unmanaged_resource_are_rejected(self):
        self.patch.mkdir(parents=True)
        with self.assertLogs('app.resource_paths', 'WARNING'):
            self.assertEqual(self.roots(), [])
        self.patch.rmdir()
        write(self.patch, {'tasks': {'A': {'maxTimes': 1}}})
        write(self.overlay / 'resource/tasks/unmanaged.json', {})
        with self.assertLogs('app.resource_paths', 'WARNING'):
            self.assertEqual(self.roots(), [])
        self.assertFalse((self.overlay / TASKS).exists())

    def test_linked_directories_cannot_redirect_input_or_output(self):
        outside = self.root / 'outside'
        write(outside / 'tasks.json', {'A': {'text': ['hidden']}})
        write(self.patch, {'tasks': {'A': {'maxTimes': 1}}})
        for link in [self.core / 'resource/tasks', self.overlay / 'resource/tasks']:
            link.parent.mkdir(parents=True, exist_ok=True)
            if os.name == 'nt':
                import _winapi
                _winapi.CreateJunction(str(outside), str(link))
            else:
                link.symlink_to(outside, target_is_directory=True)
            try:
                with self.assertLogs('app.resource_paths', 'WARNING'):
                    self.assertEqual(self.roots(), [])
                self.assertEqual(json.loads((outside / 'tasks.json').read_bytes()), {'A': {'text': ['hidden']}})
            finally:
                link.rmdir() if os.name == 'nt' else link.unlink()
