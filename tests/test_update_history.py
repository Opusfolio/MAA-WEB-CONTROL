import json
import stat
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import chdir
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import patch

from app.update_history import MAX_BYTES, MAX_ENTRIES, UpdateHistory, validate_history


class UpdateHistoryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.path = self.root / 'data' / 'runtime' / 'update_history.json'
        self.history = UpdateHistory(self.path)

    def test_reads_do_not_create_files_and_relative_path_is_pinned(self):
        # Keep both working directories disposable, including on a path-pinning regression.
        self.enterContext(chdir(self.enterContext(TemporaryDirectory())))
        with chdir(self.root):
            history = UpdateHistory(Path('data/runtime/update_history.json'))
        history.reconcile_web('idle', '0.4.1')
        history.finish('', 'failed')
        self.assertEqual(history.snapshot(), {'available': True, 'entries': []})
        self.assertEqual(list(self.root.iterdir()), [])
        key = history.begin('core', 'check', trigger='scheduled', current='v6.23.0')
        self.assertTrue(key)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        running = history.snapshot()['entries'][0]
        self.assertEqual((running['status'], running['finished_at']), ('running', ''))
        self.assertEqual(datetime.fromisoformat(running['started_at']).tzinfo, timezone.utc)
        history.finish(key, 'failed', stage='check', reason='http', http_status=503, attempts=3,
                       target='v6.24.0-beta.2+build.7')
        finished = history.snapshot()['entries'][0]
        self.assertEqual(finished, dict(running, status='failed', stage='check', reason='http', http_status=503,
                                        attempts=3, target='v6.24.0-beta.2+build.7', finished_at=finished['finished_at']))
        self.assertEqual(datetime.fromisoformat(finished['finished_at']).tzinfo, timezone.utc)
        history.finish(key, 'ok')  # Duplicate completion cannot change the evidence.
        self.assertNotIn(key, self.path.read_text())
        self.assertNotIn(key, json.dumps(history.snapshot()))
        finished['status'] = 'forged'
        self.assertEqual(UpdateHistory(self.path).snapshot(), history.snapshot())
        self.assertEqual(history.snapshot()['entries'][0]['status'], 'failed')

    def test_only_closed_values_reach_disk_or_export(self):
        secret = 'private-credential'
        for component, action, trigger in ((secret, 'install', 'manual'), ('core', [], 'manual'), ('web', 'check', {})):
            self.assertFalse(self.history.begin(component, action, trigger=trigger))
        self.assertFalse(self.path.exists())
        for component, current, target in (
            ('resource', '新活动' + secret, 'v6.23.0'), ('resource', '2025-02-29 23:00:00', '2026-01-01 00:00:00\n'),
            ('core', '127.0.0.1', 'v1.2.3-' + secret), ('core', 'v6.23.0+' + secret, '６.２３.０'),
            ('web', '0.4.1-dev2+gabcdef123', 'v0.4.2?token=' + secret), ('web', {}, ['0.4.2']),
        ):
            with self.subTest(component=component, current=current):
                key = self.history.begin(component, 'download', current=current, target=target)
                self.history.finish(key, 'failed', stage='https://private.invalid/' + secret, reason={'raw': secret},
                                    http_status=True, attempts=100, target='C:\\' + secret)
                row = self.history.snapshot()['entries'][0]
                self.assertEqual((row['stage'], row['reason'], row['current'], row['target']), ('', 'unknown', '', ''))
                self.assertEqual((row['http_status'], row['attempts']), (None, None))
        key = self.history.begin('resource', 'install', current='2026-12-24 11:00:00', trigger='automatic')
        self.history.finish(key, secret, attempts=False, http_status=600, target='2026-12-25 11:10:01.123')
        row = self.history.snapshot()['entries'][0]
        self.assertEqual((row['status'], row['reason']), ('interrupted', 'unknown'))
        self.assertEqual((row['attempts'], row['http_status']), (None, None))
        self.assertEqual((row['current'], row['target']), ('2026-12-24 11:00:00', '2026-12-25 11:10:01.123'))
        self.assertNotIn('private', self.path.read_text())
        self.assertNotIn('private', json.dumps(self.history.snapshot()))
        self.assertEqual(UpdateHistory(self.path).snapshot(), self.history.snapshot())

    def test_restart_marks_all_inflight_unknown_without_fabricated_end_or_replay(self):
        done = self.history.begin('core', 'rollback')
        self.history.finish(done, 'pending_restart', stage='restart')
        key = self.history.begin('core', 'check', trigger='startup')
        self.history.begin('resource', 'install')
        before = self.path.read_bytes()
        reopened = UpdateHistory(self.path)
        reopened.finish(key, 'ok')
        rows = reopened.snapshot()['entries']
        self.assertEqual([row['status'] for row in rows], ['interrupted', 'interrupted', 'pending_restart'])
        for row in rows[:2]:
            self.assertEqual((row['reason'], row['finished_at']), ('interrupted', ''))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(UpdateHistory(self.path).snapshot(), reopened.snapshot())
        reopened.finish(reopened.begin('core', 'check'), 'ok')
        self.assertEqual(validate_history(self.path.read_bytes())[1:], rows)

    def _handoff(self, history, target='v0.4.2'):
        key = history.begin('web', 'install', current='0.4.1', target=target)
        history.finish(key, 'pending_restart', stage='handoff', attempts=2)

    def test_supervisor_closes_only_the_last_web_install_once_after_confirmation(self):
        for phase, current, status in (('updated', '0.4.2', 'ok'), ('rolled_back', '0.4.1', 'rolled_back'),
                                       ('failed', 'v0.4.1', 'failed'), ('updated', '0.4.1', 'interrupted'),
                                       ('rolled_back', '0.4.2', 'interrupted'), ('updated', 'private', 'interrupted')):
            with self.subTest(phase=phase, current=current):
                history = UpdateHistory(self.path)
                self._handoff(history)
                history.finish(history.begin('web', 'check'), 'blocked', reason='busy')
                before = self.path.read_bytes()
                for unknown in ('idle', 'unknown', None, {}):
                    UpdateHistory(self.path).reconcile_web(unknown, current)
                self.assertEqual(self.path.read_bytes(), before)
                restarted = UpdateHistory(self.path)
                restarted.reconcile_web(phase, current)
                check, row = restarted.snapshot()['entries'][:2]
                self.assertEqual(check['status'], 'blocked')
                self.assertEqual((row['status'], row['attempts']), (status, 2))
                self.assertEqual((row['current'], row['target']), ('0.4.1', 'v0.4.2'))
                self.assertNotIn('private', self.path.read_text())
                after = self.path.read_bytes()
                UpdateHistory(self.path).reconcile_web('updated', '0.4.2')
                self.assertEqual(self.path.read_bytes(), after)

    def test_reconciliation_never_skips_over_a_newer_install(self):
        self._handoff(self.history, 'v0.4.2-rc.1')
        self._handoff(self.history, 'v0.4.2')
        UpdateHistory(self.path).reconcile_web('updated', '0.4.2')
        raw = self.path.read_bytes()
        UpdateHistory(self.path).reconcile_web('updated', '0.4.2-rc.1')
        self.assertEqual(self.path.read_bytes(), raw)
        self.assertNotEqual(validate_history(raw)[1]['status'], 'ok')

    def test_corrupt_overlarge_or_injected_records_are_preserved_and_never_exported(self):
        self._handoff(self.history)
        raw = self.path.read_bytes()
        row = validate_history(raw)[0]
        faults = [b'{bad', b'{"private":1}', b'\xff', b' ' * (MAX_BYTES + 1),
                  raw.replace(b'"version":1', b'"version":1,"version":1'),
                  json.dumps({'version': 1, 'entries': [row] * (MAX_ENTRIES + 1)}).encode()]
        for fields in ({'id': 'private'}, {'stage': 'private'}, {'status': []}, {'trigger': 'private'},
                       {'reason': 'private'}, {'current': '127.0.0.1'}, {'target': 'v0.4.2-rc.01'},
                       {'started_at': '2026-12-24X12:00:00+00:00'}, {'finished_at': 'private'},
                       {'http_status': True}, {'attempts': -1}, {'attempts': 1.0}):
            faults.append(json.dumps({'version': 1, 'entries': [dict(row, **fields)]}).encode())
        for bad in faults:
            with self.subTest(raw=bad[:120]):
                self.path.write_bytes(bad)
                with self.assertRaisesRegex(ValueError, '^维护历史格式不正确。$'):
                    validate_history(bad)
                damaged = UpdateHistory(self.path)
                self._handoff(damaged)
                damaged.reconcile_web('updated', '0.4.2')
                self.assertEqual(damaged.snapshot(), {'available': False, 'entries': []})
                self.assertEqual(self.path.read_bytes(), bad)

    def test_link_or_external_replacement_after_load_is_not_overwritten(self):
        self.path.parent.mkdir(parents=True)
        other = self.root / 'untouched'
        other.write_bytes(b'private')
        self.path.hardlink_to(other)
        self.assertFalse(UpdateHistory(self.path).snapshot()['available'])
        self.assertFalse(self.history.begin('core', 'check'))
        self.assertTrue(self.path.samefile(other))
        self.assertEqual(other.read_bytes(), b'private')
        stale = UpdateHistory(self.root / 'external.json')
        key = stale.begin('core', 'install')
        (self.root / 'external.json').write_bytes(b'private')
        stale.finish(key, 'ok')
        self.assertFalse(stale.snapshot()['available'])
        self.assertEqual((self.root / 'external.json').read_bytes(), b'private')

    def test_unsafe_parent_and_nonlocal_names_block_directory_creation(self):
        self.path.parent.parent.mkdir()
        original = Path.lstat

        def reparse(path):
            if path == self.path.parent.parent:
                return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
            return original(path)

        with patch.object(Path, 'lstat', reparse):
            self.assertFalse(UpdateHistory(self.path).snapshot()['available'])
            self.assertFalse(self.history.begin('core', 'install'))
        self.assertFalse(self.path.parent.exists())
        for path in (self.root / '..' / 'history.json', self.root / 'config.json:history', self.root / 'NUL'):
            self.assertFalse(UpdateHistory(path).snapshot()['available'])

    def test_recording_errors_do_not_escape_or_expose_unsaved_success(self):
        with patch('app.update_history.uuid4', side_effect=OSError('private')):
            self.assertEqual(self.history.begin('core', 'check'), '')
        self.assertEqual(self.history.snapshot(), {'available': False, 'entries': []})
        self.assertFalse(self.path.exists())
        history = UpdateHistory(self.path)
        key = history.begin('core', 'install')
        with patch('app.update_history._replace_bytes', side_effect=OSError('private')):
            history.finish(key, 'ok')
        self.assertEqual(history.snapshot(), {'available': False, 'entries': []})
        self.assertEqual(UpdateHistory(self.path).snapshot()['entries'][0]['status'], 'interrupted')

    def test_atomic_failure_preserves_previous_document_and_disables_only_history(self):
        self._handoff(self.history)
        before = self.path.read_bytes()
        with patch('app.storage._replace_with_retry', side_effect=PermissionError('private')) as replace:
            self.history.reconcile_web('updated', '0.4.2')
        replace.assert_called_once()
        self.assertEqual(self.history.snapshot(), {'available': False, 'entries': []})
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        retry = UpdateHistory(self.path)
        retry.reconcile_web('updated', '0.4.2')
        self.assertEqual(retry.snapshot()['entries'][0]['status'], 'ok')

    def test_simultaneous_starts_and_finishes_do_not_cross_or_lose_rows(self):
        ready = Barrier(8, timeout=10)

        def run(index):
            key = self.history.begin('core', 'check', current=f'v6.23.{index}')
            ready.wait()
            self.history.snapshot()
            self.history.finish(key, 'failed', reason='http', http_status=500 + index)

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(run, range(8)))
        rows = UpdateHistory(self.path).snapshot()['entries']
        self.assertEqual(len(rows), 8)
        self.assertEqual({r['current']: r['http_status'] for r in rows}, {f'v6.23.{i}': 500 + i for i in range(8)})

    def test_retention_is_newest_first_and_late_finish_cannot_restore_evicted_entry(self):
        self.assertEqual(MAX_ENTRIES, 60)
        with patch('app.update_history.MAX_ENTRIES', 3):
            evicted = self.history.begin('core', 'check')
            for index in range(4):
                self.history.finish(self.history.begin('web', 'check', target=f'v0.4.{index}'), 'ok')
            self.history.finish(evicted, 'failed')
        rows = UpdateHistory(self.path).snapshot()['entries']
        self.assertEqual([row['target'] for row in rows], ['v0.4.3', 'v0.4.2', 'v0.4.1'])
