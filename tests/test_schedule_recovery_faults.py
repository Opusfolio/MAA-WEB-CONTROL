import asyncio
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

from app.backup import BackupError, create_backup, restore_backup
from app.events import EventBus
from app.models import SchedulerConfig
from app.scheduler import SchedulerConflict, SchedulerService


NOW = datetime(2026, 1, 5, 8, 30)
MINUTE = '2026-01-05 08:30'
PLAN = {'enabled': True, 'slots': [{'enabled': True, 'time': '08:30', 'profile_name': 'synthetic'}]}


class RecoveryFaults(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.target = root / 'target'
        self.target.mkdir()
        self.path = self.target / 'scheduler.json'
        self.source = root / 'source'
        self.source.mkdir()
        self.archive = root / 'backup.zip'

    async def test_restart_with_incomplete_claims_never_replays_history(self):
        for status in ('dispatched', 'unknown', 'pending', 'interrupted', 'conflict', 'busy', 'review'):
            with self.subTest(status=status):
                entry = dict(scheduled_at=MINUTE, slot_index=3, profile_name='before_edit', status=status)
                runtime = {'history': [entry], 'fired': {}}
                self.path.write_text(json.dumps(dict(PLAN, _runtime=runtime)), encoding='utf-8')
                run = AsyncMock()
                service = SchedulerService(EventBus(), self.path, run)
                service._tick(NOW)
                await asyncio.gather(*service._dispatches)
                run.assert_not_awaited()
                self.assertEqual(service._runtime.fired[MINUTE], {0, 3})
                service._tick(NOW + timedelta(days=8))
                await asyncio.gather(*service._dispatches)
                run.assert_awaited_once()
                self.assertNotIn(MINUTE, service._runtime.fired)

    async def test_empty_claim_still_reserves_minute_for_tick_and_once_edit(self):
        self.path.write_text(json.dumps(dict(PLAN, _runtime={'fired': {MINUTE: []}})), encoding='utf-8')
        run = AsyncMock()
        service = SchedulerService(EventBus(), self.path, run)
        edited = service.config
        edited.slots[0].once = True
        with patch('app.scheduler.datetime') as clock:
            clock.now.return_value = NOW
            self.assertEqual(service.update_config(edited).slots[0].once_at, '2026-01-06 08:30')
        edited = service.config
        edited.slots[0].once = False
        service.update_config(edited)
        service._tick(NOW)
        await asyncio.gather(*service._dispatches)
        run.assert_not_awaited()

    async def test_recover_before_truncating_old_history_and_persist_after_next_edit(self):
        base = dict(slot_index=0, profile_name='synthetic', status='dispatched')
        rows = [dict(base, scheduled_at=(NOW + timedelta(minutes=i)).strftime('%Y-%m-%d %H:%M'))
                for i in range(50, -1, -1)]
        self.path.write_text(json.dumps(dict(PLAN, _runtime={'history': rows})), encoding='utf-8')
        run = AsyncMock()
        service = SchedulerService(EventBus(), self.path, run)
        self.assertEqual(len(service.history), 50)
        self.assertNotIn(MINUTE, {row['scheduled_at'] for row in service.history})
        service.update_config(service.config)
        restarted = SchedulerService(EventBus(), self.path, run)
        restarted._tick(NOW)
        await asyncio.gather(*restarted._dispatches)
        run.assert_not_awaited()
        self.assertEqual(restarted._runtime.fired[MINUTE], {0})

    async def test_unarmed_and_expired_diagnostics_do_not_become_claims_on_restart(self):
        for date, tick, expected in [(None, NOW, 'review'), (MINUTE, NOW + timedelta(minutes=1), 'expired')]:
            with self.subTest(reason=expected):
                slot = dict(PLAN['slots'][0], once=True, once_at=date)
                self.path.write_text(json.dumps(dict(PLAN, slots=[slot])), encoding='utf-8')
                run = AsyncMock()
                service = SchedulerService(EventBus(), self.path, run)
                service._tick(tick)
                self.assertEqual(service.history[0]['status'], expected)
                self.assertFalse(service._dispatches)
                restarted = SchedulerService(EventBus(), self.path, run)
                self.assertNotIn(MINUTE, restarted._runtime.fired)
                restarted.update_config(SchedulerConfig(**PLAN, revision=restarted.config.revision))
                restarted._tick(NOW)
                await asyncio.gather(*restarted._dispatches)
                run.assert_awaited_once()

    async def test_bad_minute_or_index_pauses_without_overwriting(self):
        for fired in ({'2026-01-05T08:30': [0]}, {MINUTE: [-1]}, {MINUTE: [False]}, {MINUTE: None}):
            with self.subTest(fired=fired):
                raw = json.dumps(dict(PLAN, _runtime={'fired': fired})).encode()
                self.path.write_bytes(raw)
                service = SchedulerService(EventBus(), self.path, AsyncMock())
                service._tick(NOW)
                self.assertFalse(service._dispatches)
                with self.assertRaises(SchedulerConflict):
                    service.update_config(SchedulerConfig(**PLAN))
                self.assertEqual(self.path.read_bytes(), raw)
                with patch('app.backup.find_spec', return_value=None), self.assertRaises(BackupError):
                    create_backup(self.target, self.archive)

    async def test_full_restore_cannot_replay_a_minute_claimed_after_the_backup(self):
        (self.source / self.path.name).write_text(json.dumps(PLAN), encoding='utf-8')
        create_backup(self.source, self.archive)
        run = AsyncMock()
        before = SchedulerService(EventBus(), self.path, run)
        before.update_config(SchedulerConfig(**PLAN))
        before._tick(NOW)
        await asyncio.gather(*before._dispatches)
        run.assert_awaited_once()
        restore_backup(self.archive, self.target)
        after = SchedulerService(EventBus(), self.path, run)
        after.update_config(SchedulerConfig(**PLAN, revision=after.config.revision))
        after._tick(NOW)
        await asyncio.gather(*after._dispatches)
        run.assert_awaited_once()
        after._tick(NOW + timedelta(days=1))
        await asyncio.gather(*after._dispatches)
        self.assertEqual(run.await_count, 2)

    def test_restored_revision_required_after_save_restart_and_new_backup(self):
        (self.source / self.path.name).write_text(json.dumps(PLAN), encoding='utf-8')
        create_backup(self.source, self.archive)
        restore_backup(self.archive, self.target)
        service = SchedulerService(EventBus(), self.path)
        current = service.config
        self.assertNotIn('_require_revision', current.model_dump())
        service.update_config(SchedulerConfig(**current.model_dump(), _require_revision=False))
        restarted = SchedulerService(EventBus(), self.path)
        with self.assertRaises(SchedulerConflict):
            restarted.update_config(SchedulerConfig(**PLAN))
        again = self.archive.with_name('again.zip')
        create_backup(self.target, again)
        restore_backup(again, self.source)
        restored = SchedulerService(EventBus(), self.source / self.path.name)
        for version in (None, restarted.config.revision):
            with self.assertRaises(SchedulerConflict):
                restored.update_config(SchedulerConfig(**PLAN, revision=version))

    def test_revision_collision_avoids_both_versions(self):
        base = 1 << 51
        (self.source / self.path.name).write_text(json.dumps(dict(PLAN, revision=base)), encoding='utf-8')
        create_backup(self.source, self.archive)
        self.path.write_text(json.dumps(dict(PLAN, revision=str(base + 1))), encoding='utf-8')
        with patch('app.backup.secrets.randbits', return_value=0):
            restore_backup(self.archive, self.target)
        self.assertNotIn(json.loads(self.path.read_bytes())['revision'], [base, base + 1])

    def test_restore_invalidates_archive_local_and_previous_restore_edits(self):
        (self.source / self.path.name).write_text(json.dumps(dict(PLAN, revision=7)), encoding='utf-8')
        create_backup(self.source, self.archive)
        self.path.write_text(json.dumps(dict(PLAN, revision=8)), encoding='utf-8')
        stale = [7, 8]
        for _ in range(3):
            restore_backup(self.archive, self.target)
            service = SchedulerService(EventBus(), self.path)
            self.assertFalse(service.config.enabled)
            for revision in stale:
                with self.assertRaises(SchedulerConflict):
                    service.update_config(SchedulerConfig(**PLAN, revision=revision))
            stale.append(service.config.revision)
            self.assertTrue(0 < stale[-1] < 2**53 - 1)
        service.update_config(SchedulerConfig(**PLAN, revision=stale[-1]))
        self.assertTrue(service.config.enabled)

    def test_partial_archive_disables_unversioned_local_and_rejects_damaged_local(self):
        (self.source / 'notifications.json').write_bytes(b'{}')
        create_backup(self.source, self.archive)
        self.path.write_text(json.dumps(PLAN), encoding='utf-8')
        restore_backup(self.archive, self.target)
        service = SchedulerService(EventBus(), self.path)
        self.assertFalse(service.config.enabled)
        with self.assertRaises(SchedulerConflict):
            service.update_config(SchedulerConfig(**PLAN, revision=0))
        self.path.write_bytes(b'broken')
        with self.assertRaises(BackupError):
            restore_backup(self.archive, self.target)
        self.assertEqual(self.path.read_bytes(), b'broken')

    def test_full_archive_replaces_broken_local_with_safe_revision_without_pydantic(self):
        (self.source / self.path.name).write_text(json.dumps(dict(PLAN, revision=2**53 - 1)), encoding='utf-8')
        self.path.write_bytes(b'broken')
        with patch('app.backup.find_spec', return_value=None):
            create_backup(self.source, self.archive)
            restore_backup(self.archive, self.target)
        revision = json.loads(self.path.read_bytes())['revision']
        self.assertTrue(0 < revision < 2**53 - 1)
