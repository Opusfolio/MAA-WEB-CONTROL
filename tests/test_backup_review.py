import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from app import backup
from app.events import EventBus
from app.run_reports import RunReports
from app.tools_state import record_depot, record_recognition, write_tools_state


class BackupReviewTest(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.base / 'data'
        self.root.mkdir()
        self.archive = self.base / 'backup.zip'
        self.target = self.base / 'copy'
        self.tools = self.root / 'tools_state.json'

    def test_scope_checks_only_metadata_never_opens_files_or_creates_locks(self):
        self.assertEqual(backup.backup_scope(self.target)['files'], 0)
        self.assertFalse(self.target.exists())
        self.tools.write_bytes(b'private')
        (self.root / 'run_guard.json').write_bytes(b'not a candidate')
        (self.root / 'profiles').mkdir()
        (self.root / 'profiles/private.json').write_bytes(b'invalid')
        with patch.object(Path, 'open', side_effect=AssertionError):
            self.assertEqual(backup.backup_scope(self.root), {
                'files': 2, 'profiles': 1, 'scheduler': False, 'notifications': False,
                'execution_ledger': False, 'tools_state': True, 'run_history': False,
            })
        self.assertFalse(self.tools.with_suffix('.lock').exists())

    def test_review_compares_bytes_without_writing_or_echoing_data(self):
        (self.root / 'profiles').mkdir()
        (self.root / 'profiles/private.json').write_bytes(b'{"name":"private"}')
        (self.root / 'notifications.json').write_bytes(b'{}')
        (self.root / 'scheduler.json').write_bytes(b'{"enabled":true}')
        self.tools.write_bytes(b'private')
        backup.create_backup(self.root, self.archive)
        (self.root / 'notifications.json').unlink()
        (self.root / 'profiles/private.json').write_bytes(b'not JSON, same size')
        before = {p: p.read_bytes() for p in self.base.rglob('*') if p.is_file()}
        args = ['review', str(self.archive), '--data-dir', str(self.root)]
        out, err = io.StringIO(), io.StringIO()
        with redirect_stderr(err), redirect_stdout(out):
            with self.assertRaises(SystemExit):
                backup.main(args)
            self.assertEqual(backup.main([*args, '--offline']), 0)
        result = json.loads(out.getvalue())
        self.assertNotIn('private', out.getvalue() + err.getvalue())
        self.assertNotIn(str(self.base), out.getvalue() + err.getvalue())
        self.assertEqual(result['changes'], dict(added=1, changed=1, unchanged=1, local_only=1))
        self.assertFalse(result['archive']['tools_state'])
        self.assertTrue(result['local']['tools_state'])
        self.assertEqual({p: p.read_bytes() for p in self.base.rglob('*') if p.is_file()}, before)
        self.assertEqual(backup.review_backup(self.archive, self.target)['changes']['added'], 3)
        self.assertFalse(self.target.exists())
        self.archive.write_bytes(b'not a zip')
        with self.assertRaises(backup.BackupError):
            backup.review_backup(self.archive, self.target)

    def test_tools_require_opt_in_and_round_trip_legacy_and_authoritative_records_verbatim(self):
        write_tools_state(self.base, {'depot': {'old': 'keep'}, 'operbox': ['legacy']})
        for key in ('a', 'b'):
            record_depot(self.base, 'private', key, {'material': 3}, '2026-01-01T08:30:00Z')
        record_recognition(self.base, 'private', 'recruit', {'tags': ['private']}, '2026-01-01T08:30:00Z')
        original = b'\xef\xbb\xbf' + self.tools.read_bytes()
        self.tools.write_bytes(original)
        (self.root / 'notifications.json').write_bytes(b'{}')
        legacy = self.base / 'legacy.zip'
        self.assertEqual(backup.create_backup(self.root, legacy), 1)
        self.target.mkdir()
        old = self.target / 'tools_state.json'
        old.write_bytes(b'preserve')
        backup.restore_backup(legacy, self.target)
        self.assertEqual(old.read_bytes(), b'preserve')
        with self.assertRaises(backup.BackupError):
            backup.restore_backup(legacy, self.target, include_tools=True)
        self.assertEqual(backup.create_backup(self.root, self.archive, include_tools=True), 2)
        with ZipFile(self.archive) as bundle:
            self.assertEqual(json.loads(bundle.read('manifest.json'))['version'], 2)
            self.assertNotIn('tools_state.lock', bundle.namelist())
        self.assertEqual(backup.verify_backup(self.archive), 2)
        with self.assertRaises(backup.BackupError):
            backup.restore_backup(self.archive, self.target)
        self.assertEqual(old.read_bytes(), b'preserve')
        self.assertTrue(backup.review_backup(self.archive, self.target)['archive']['tools_state'])
        self.assertEqual(backup.restore_backup(self.archive, self.target, include_tools=True), 2)
        self.assertEqual(old.read_bytes(), original)
        self.assertFalse(old.with_suffix('.lock').exists())

    def test_reject_downgraded_manifest_and_missing_or_corrupt_tools(self):
        (self.root / 'notifications.json').write_bytes(b'{}')
        for raw in (None, b'[]', b'{"_profiles":[]}', b'{"_profiles":{"id":{"depot":{}}}}',
                    b'{"_profiles":{"id":{"_completed_recruit":true}}}'):
            if raw:
                self.tools.write_bytes(raw)
            with self.assertRaises(backup.BackupError):
                backup.create_backup(self.root, self.archive, include_tools=True)
            self.assertFalse(self.archive.exists())
        self.tools.write_bytes(b'{}')
        backup.create_backup(self.root, self.archive, include_tools=True)
        with ZipFile(self.archive) as bundle:
            files = {name: bundle.read(name) for name in bundle.namelist()}
        files['manifest.json'] = json.dumps(dict(json.loads(files['manifest.json']), version=1))
        with ZipFile(self.archive, 'w') as bundle:
            for name, data in files.items():
                bundle.writestr(name, data)
        with self.assertRaises(backup.BackupError):
            backup.restore_backup(self.archive, self.target, include_tools=True)
        self.assertFalse(self.target.exists())

    def test_cli_tools_flag_is_explicit_and_still_disables_timers(self):
        self.tools.write_bytes(b'{"recruit": "private"}')
        (self.root / 'scheduler.json').write_bytes(b'{"enabled":true}')
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            flags = [str(self.archive), '--offline', '--data-dir']
            self.assertEqual(backup.main(['create', *flags, str(self.root), '--include-tools']), 0)
            self.assertEqual(backup.main(['verify', str(self.archive)]), 0)
            self.assertEqual(backup.main(['restore', *flags, str(self.target)]), 1)
            self.assertFalse(self.target.exists())
            self.assertEqual(backup.main(['restore', *flags, str(self.target), '--include-tools']), 0)
        self.assertNotIn('private', out.getvalue())
        self.assertFalse(json.loads((self.target / 'scheduler.json').read_bytes())['enabled'])
        self.assertEqual((self.target / 'tools_state.json').read_bytes(), self.tools.read_bytes())

    def test_history_uses_v3_without_mutating_active_row_and_requires_explicit_tools_confirmation(self):
        path = self.root / 'run_history.json'
        history = RunReports(path, EventBus())
        history.begin('a'*32,'b'*64,'2026-01-02',[],source='queue',simulated=False)
        raw = path.read_bytes()
        self.tools.write_bytes(b'{}')
        self.assertTrue(backup.backup_scope(self.root)['run_history'])
        for include in (False, True):
            dest = self.base / f'copy-{include}'
            file = self.base / f'v3-{include}.zip'
            self.assertEqual(backup.create_backup(self.root,file,include_tools=include), 1+include)
            with ZipFile(file) as z:
                self.assertEqual(json.loads(z.read('manifest.json'))['version'], 3)
                self.assertEqual('tools_state.json' in z.namelist(), include)
                self.assertEqual(z.read('run_history.json'), raw)
            self.assertEqual(backup.verify_backup(file), 1+include)
            self.assertEqual(backup.review_backup(file,self.root)['changes']['unchanged'],1+include)
            with self.assertRaises(backup.BackupError):
                backup.restore_backup(file,dest,include_tools=not include)
            self.assertFalse(dest.exists())
            backup.restore_backup(file,dest,include_tools=include)
            self.assertEqual((dest / path.name).read_bytes(),raw)
            self.assertEqual(path.read_bytes(),raw)
            self.assertEqual(RunReports(dest / path.name,EventBus()).snapshot('b'*64)['runs'][0]['status'],'interrupted')

    def test_corrupt_history_or_bad_schedule_link_is_not_backup_material(self):
        for name, raw in [('run_history.json', b'{"version":1,"runs":[],"private":true}'),
                          ('scheduler.json',b'{"_runtime":{"history":[{"scheduled_at":"2026-01-02 01:00", "slot_index":0,"profile_name":"test","run_id":"secret"}]}}')]:
            path = self.root / name
            path.write_bytes(raw)
            with self.assertRaises(backup.BackupError) as error:
                backup.create_backup(self.root,self.archive)
            self.assertNotIn('secret', str(error.exception))
            self.assertEqual(path.read_bytes(),raw)
            self.assertFalse(self.archive.exists())
            path.unlink()

    def test_review_does_not_follow_a_second_source_change(self):
        path = self.root / 'notifications.json'
        path.write_bytes(b'{}')
        backup.create_backup(self.root,self.archive)
        original = backup._read_file
        def change(path):
            data = original(path)
            self.tools.write_bytes(b'{}')
            return data
        with patch('app.backup._read_file',side_effect=change),self.assertRaises(backup.BackupError):
            backup.review_backup(self.archive,self.root)

    def test_refuses_link_and_detects_same_size_source_replacement(self):
        source = self.root / 'notifications.json'
        source.write_bytes(b'{}')
        os.link(source, self.tools)
        with self.assertRaises(backup.BackupError):
            backup.backup_scope(self.root)
        self.tools.unlink()
        read = backup._read_file

        def replace(path):
            data = read(path)
            other = self.base / 'new'
            other.write_bytes(data)
            os.replace(other, path)
            return data

        with patch('app.backup._read_file', side_effect=replace), self.assertRaises(backup.BackupError):
            backup.create_backup(self.root, self.archive)
        self.assertFalse(self.archive.exists())
