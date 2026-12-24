"""Only isolated temporary JSON profiles; no application entry point."""
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from app.profile_metadata import remote_selectable, remaining_sanity
from app.storage import CopyTargetChanged, ProfileConflict, ProfileStore, _etag
from app.task_copy import CopyError


class CopyStorageTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = ProfileStore(root)
        self.origin = root / "one.json"
        self.target = root / "two.json"
        self.origin.write_bytes(b'{"name":"one","tasks":[{"type":"Fight","id":"a","params":{"stage":"private"}}]}')
        self.target.write_bytes(b'{"name":"two","legacy":[null,3],"adb":{"legacy":"private"},'
                                b'"tasks":[{"id":"b","type":"Award"}],"hidden_builtins":["startup"]}')
        self.old = self.origin.read_bytes(), self.target.read_bytes()
        self.source_tag = _etag(self.old[0])
        self.target_tag = _etag(self.old[1])

    def submit(self, **changes):
        options = dict(source_etag=self.source_tag, position=0, target_etag=self.target_tag)
        return self.store.copy_task("one", "two", "a", **{**options, **changes})

    def test_preview_does_not_write_and_apply_changes_only_selected_target_row(self):
        preview = self.store.copy_task("one", "two", "a", source_etag=self.source_tag)
        self.assertNotIn("private", str(preview))
        self.assertEqual(preview["target_etag"], self.target_tag)
        self.assertEqual(self.old, (self.origin.read_bytes(), self.target.read_bytes()))
        result = self.submit()
        self.assertEqual(result, dict(target="two", position=0, enabled=False, target_etag=_etag(self.target.read_bytes())))
        saved = json.loads(self.target.read_bytes())
        inserted = saved["tasks"].pop(0)
        self.assertEqual(saved, json.loads(self.old[1]))
        self.assertIs(inserted["enabled"], False)
        self.assertFalse(remote_selectable(inserted["id"], False))
        self.assertEqual(inserted["params"], {"stage": "private"})
        self.assertEqual(self.origin.read_bytes(), self.old[0])
        with self.assertRaises(CopyTargetChanged):
            self.submit()

    def test_both_files_must_exist_and_match_exact_bytes_under_one_lock(self):
        for bad in ("*", "", None, self.target_tag):
            with self.assertRaises(ProfileConflict):
                self.submit(source_etag=bad)
        for bad in ("*", "", None, self.source_tag):
            with self.assertRaises(CopyTargetChanged):
                self.submit(target_etag=bad)
        self.target.write_bytes(self.old[1] + b"\n")
        with self.assertRaises(CopyTargetChanged):
            self.submit()
        self.target.unlink()
        with self.assertRaises(CopyTargetChanged):
            self.submit()
        self.origin.unlink()
        with self.assertRaises(ProfileConflict):
            self.submit()
        self.assertEqual(list(self.store.root.iterdir()), [])

    def test_malformed_legacy_targets_and_file_size_are_fail_closed(self):
        for raw in (b'{"name":"two","v":1,"v":2}', b'{"name":"wrong"}', b'{"name":"two","v":1e500}',
                    b'{"name":"two","tasks":[{"id":"a"}]}', b'{"name":"two"}' + b' ' * (1024 * 1024)):
            self.target.write_bytes(raw)
            with self.assertRaises(CopyError):
                self.submit(target_etag=_etag(raw))
            self.assertEqual(self.target.read_bytes(), raw)
        with self.assertRaises(ValueError):
            self.store.copy_task("one", "../two", "a", source_etag=self.source_tag)

    def test_failed_replace_cleans_up_without_destroying_legacy_file(self):
        with patch("app.storage._replace_with_retry", side_effect=OSError("disk full")), self.assertRaises(OSError):
            self.submit()
        self.assertEqual(self.old, (self.origin.read_bytes(), self.target.read_bytes()))
        self.assertCountEqual(self.store.root.iterdir(), [self.origin, self.target])

    def test_concurrent_confirmation_only_inserts_once(self):
        start = Barrier(6)

        def insert(_):
            start.wait(timeout=5)
            try:
                return self.submit()["target_etag"]
            except CopyTargetChanged:
                return None

        with ThreadPoolExecutor(max_workers=6) as pool:
            self.assertEqual([v for v in pool.map(insert, range(6)) if v], [_etag(self.target.read_bytes())])
        self.assertEqual(len(json.loads(self.target.read_bytes())["tasks"]), 2)

    def test_remote_legacy_and_remaining_roles_survive_copies(self):
        for key in ("fight", "fight-00123", "copy-123", "portable-android"):
            self.assertTrue(remote_selectable(key, False))
        for key in ("new-" + "a" * 32, "copy-" + "b" * 32, "portable-" + "c" * 16 + "-10"):
            self.assertFalse(remote_selectable(key, False))
            self.assertTrue(remote_selectable(key, True))
        for key in ("remaining-sanity", "copy-remaining-" + "d" * 32, "portable-remaining-" + "0" * 16 + "-2"):
            self.assertTrue(remaining_sanity(key))
            self.assertFalse(remote_selectable(key, True))
            self.assertFalse(remote_selectable(key, False))
