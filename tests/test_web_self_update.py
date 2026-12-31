"""Policy, timers, handoff and authenticated HTTP in temporary installations. No external requests."""
import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.access import AccessMiddleware
from app.api import create_api_router
from app.events import EventBus
from app.runner import DryRunMaaAdapter, MaaRunnerService
from app.scheduler import SchedulerService
from app.storage import ProfileStore
from app.update_history import UpdateHistory
from app.web_managed import DEFAULTS, Managed, compatible, document, save
from app.web_mirror import MirrorMismatch, MirrorUnavailable
from app.web_recovery import _protect
from app.web_releases import ReleaseBusy, ReleaseError, ReleaseLimited, ReleaseProxyError
from app.web_self_update import WebConflict, WebSelfUpdate, scheduled_slot
from app.web_snapshot import digest


TAG = 'v0.4.2'
RAW = b'fixture: package validation is covered separately'
SHA = digest(RAW)
ASSET = dict(id=10, size=len(RAW), sha256=SHA)
CANDIDATE = dict(tag=TAG, comparison='newer', asset=ASSET)
RESULT = dict(current='0.4.1', stable=CANDIDATE, preview=CANDIDATE)
SLOT = datetime(2026, 12, 28, 20, 0, 15, tzinfo=timezone.utc)


class Setup:
    def service_options(self):
        return {}

    def setUp(self):
        self.enterContext(patch.dict(os.environ, MAA_WEB_ACCESS_TOKEN='local-fixture'))
        self.enterContext(patch('app.web_self_update.WEB_VERSION', '0.4.1'))
        self.enterContext(patch('app.web_releases.http.client.HTTPSConnection', side_effect=AssertionError))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / 'prod'
        self.data = self.root / 'data'
        self.data.mkdir(parents=True)
        self.events = EventBus()
        self.runner = MaaRunnerService(DryRunMaaAdapter(), self.events)
        self.busy = Mock(return_value=False)
        self.service = WebSelfUpdate(self.root, self.runner, busy=self.busy, **self.service_options())
        self.check = self.enterContext(patch.object(self.service._checks, 'check', return_value=RESULT))
        self.mirror = self.enterContext(patch('app.web_mirror.download_mirror', side_effect=MirrorUnavailable))
        self.proxy = self.enterContext(patch('app.web_assets.download_proxy', side_effect=ReleaseError))
        self.download = self.enterContext(patch('app.web_assets.download_release', return_value=RAW))
        self.restart = Mock()
        self.manager = Managed(self.root, 'production', 'a' * 32)
        self.area = self.manager.workspace

    def attach(self):
        self.manager.verify(initialize=True)
        self.service.attach(self.manager, self.restart)

    def approve(self):
        save(self.area / 'approval.json', dict(instance='production', tag=TAG, sha256=SHA))

    def configure(self, **kwargs):
        return self.service.configure(self.service.state()['revision'], {**DEFAULTS, **kwargs})


class WebTimers(Setup, unittest.IsolatedAsyncioTestCase):
    async def test_fallback_replaces_installable_snapshot_and_blocks_automatic_install(self):
        self.attach()
        self.configure(startup=True, auto_install=True)
        self.approve()
        await self.service.check()
        self.assertTrue(self.service.state()['can_install'])
        self.check.return_value = dict(RESULT, fallback='CNB')
        with patch.object(self.service, 'install') as install:
            await self.service.tick(SLOT, startup=True)
            install.assert_not_called()
        view = self.service.state()
        self.assertFalse(view['can_install'])
        with self.assertRaises(WebConflict):
            self.service.install(view['revision'], TAG, SHA)
        self.mirror.assert_not_called()
        self.download.assert_not_called()
        self.check.return_value = RESULT
        await self.service.check()
        self.assertTrue(self.service.state()['can_install'])

    async def test_legacy_source_is_retired_and_no_manual_source_is_saved(self):
        self.attach()
        self.assertTrue(self.service.state()['automatic_source'])
        for prior in ('github', 'cnb'):
            save(self.area / 'download-source.json', {'source': prior})
            other = WebSelfUpdate(self.root, self.runner)
            other.attach(self.manager, self.restart)
            self.assertTrue(other.state()['automatic_source'])
            self.assertNotIn('source', other.state()['config'])
            self.configure(startup=True)
            self.assertEqual(document(self.data / 'web_update.json'), dict(DEFAULTS, startup=True))
            self.assertEqual(document(self.area / 'download-source.json'), {'source': prior})
        for bad in ('github', 'cnb', 'https://example.invalid', None, {}, True):
            with self.assertRaises(ValueError):
                self.configure(source=bad)
        self.check.assert_not_called()
        self.download.assert_not_called()
        self.mirror.assert_not_called()

    async def test_update_progress_is_transient_and_failure_clears_it(self):
        self.attach()
        await self.service.check()
        self.mirror.side_effect = MirrorMismatch
        self.proxy.side_effect = TimeoutError("private signed url")
        self.download.side_effect = ReleaseError
        start = self.service.install(self.service.state()['revision'], TAG, SHA)
        self.assertEqual(start['progress']['source'], 'CNB')
        self.assertEqual(start['progress']['stage'], 'fetch')
        self.assertIsNone(start['progress']['total'])
        await self.service._download
        self.assertIsNone(self.service.state()['progress'])
        self.assertEqual(self.service.state()['fallbacks'], [
            {'source': 'CNB', 'reason': 'invalid_package'}, {'source': 'GHProxy', 'reason': 'timeout'}])
        self.assertNotIn('private signed url', repr(self.service.state()))
        self.proxy.assert_called_once()
        self.download.assert_called_once()
        self.restart.assert_not_called()

    async def test_mirror_still_requires_approval_and_exact_package_for_automatic_install(self):
        self.attach()
        self.configure(startup=True, auto_install=True)
        with patch('app.web_mirror.download_mirror', return_value=RAW) as mirror:
            await self.service.tick(SLOT, startup=True)
            mirror.assert_not_called()
            self.approve()
            await self.service.tick(SLOT, startup=True)
            await self.service._download
            mirror.assert_called_once_with(TAG, ASSET, progress=self.service._progress)
            self.download.assert_not_called()
        self.assertEqual(self.manager.consume('0.4.1'), (RAW, TAG, SHA))

    async def test_corrupt_cnb_result_is_discarded_before_proxy_fallback(self):
        self.attach()
        await self.service.check()
        self.mirror.side_effect = MirrorMismatch('private')
        self.proxy.side_effect = None
        self.proxy.return_value = RAW
        self.service.install(self.service.state()['revision'], TAG, SHA)
        await self.service._download
        self.proxy.assert_called_once()
        self.download.assert_not_called()
        self.assertNotIn('private', self.service.state()['message'])
        self.assertEqual(self.manager.consume('0.4.1'), (RAW, TAG, SHA))

    async def test_unavailable_cnb_and_proxy_use_same_github_asset(self):
        self.attach()
        await self.service.check()
        self.service.install(self.service.state()['revision'], TAG, SHA)
        await self.service._download
        self.assertEqual(self.proxy.call_args.args, (TAG, ASSET))
        self.assertEqual(self.download.call_args.args, (TAG, ASSET))
        self.assertEqual(self.download.call_args.kwargs['previous'], 2)
        self.assertIn('deadline', self.download.call_args.kwargs)
        self.assertEqual(self.manager.consume('0.4.1'), (RAW, TAG, SHA))

    async def test_default_off_automatic_slots_are_beijing_once_no_catchup(self):
        await self.service.tick(SLOT, startup=True)
        self.check.assert_not_called()
        self.assertEqual(scheduled_slot(SLOT), '2026122904')
        self.assertEqual(scheduled_slot(SLOT.replace(hour=14)), '2026122822')
        self.assertFalse(scheduled_slot(SLOT.replace(hour=4)))
        self.assertFalse(scheduled_slot(SLOT.replace(minute=1)))
        self.configure(startup=True, scheduled=True)
        await self.service.tick(SLOT, startup=True)
        self.assertEqual(self.service.state()['checked_reason'], 'startup')
        await self.service.tick(SLOT.replace(second=45))
        await self.service.tick(SLOT.replace(minute=1))
        await self.service.tick(SLOT.replace(day=29, hour=14))
        await self.service.tick(SLOT)
        self.assertEqual(self.service.state()['checked_reason'], 'scheduled')
        self.assertEqual(self.check.call_count, 2)
        self.download.assert_not_called()
        self.assertFalse(self.service.state()['can_install'])
        self.assertEqual(WebSelfUpdate(self.root, self.runner).config, self.service.config)

    async def test_automatic_approval_is_exact_consumed_before_install_and_manual_check_never_installs(self):
        self.attach()
        self.configure(startup=True, auto_install=True)
        save(self.area / 'approval.json', dict(instance='test', tag=TAG, sha256=SHA))
        await self.service.tick(SLOT, startup=True)
        self.assertIn('预授权', self.service.state()['message'])
        self.approve()
        await self.service.check()
        self.download.assert_not_called()
        await self.service.tick(SLOT, startup=True)
        await self.service._download
        self.download.assert_called_once()
        self.assertEqual(self.download.call_args.args, (TAG, ASSET))
        self.assertIn('progress', self.download.call_args.kwargs)
        self.assertEqual(self.service.state()['phase'], 'restarting')
        self.assertTrue(self.runner.is_running())
        self.restart.assert_called_once_with()
        with self.assertRaises(ValueError):
            Managed(self.root, 'production', 'b' * 32).consume('0.4.1')
        self.assertEqual(self.manager.consume('0.4.1'), (RAW, TAG, SHA))
        self.assertFalse(self.manager.approved(TAG, SHA))
        with self.assertRaises(ValueError):
            self.manager.consume('0.4.1')

    async def test_failed_handoff_does_not_auto_retry_even_with_a_matching_approval(self):
        self.attach()
        self.approve()
        self.configure(startup=True, scheduled=True, auto_install=True)
        for phase in ('failed', 'rolled_back'):
            self.service.outcome(phase)
            await self.service.tick(SLOT, startup=True)
            await self.service.tick(SLOT.replace(second=55))
            self.assertEqual(self.service.state()['phase'], phase)
        self.check.assert_not_called()
        self.download.assert_not_called()
        self.assertTrue(self.manager.approved(TAG, SHA))

    async def test_configuration_origin_and_release_constraints(self):
        self.configure(channel='preview')
        with self.assertRaises(WebConflict):
            self.configure(startup=True, auto_install=True)
        self.attach()
        with self.assertRaises(WebConflict):
            self.configure(channel='preview')
        with self.assertRaises(ValueError):
            self.configure(auto_install=True)
        self.configure(scheduled=True)
        self.assertTrue(compatible('0.4.1', TAG, 'production'))
        self.assertTrue(compatible('0.4.1', 'v0.4.2-rc.1', 'test'))
        for tag in ('v0.4.2-rc.1', 'v0.5.0', 'v0.4.1', 'v0.4.0', 'v0.4.2-dev', 'anything'):
            self.assertFalse(compatible('0.4.1', tag, 'production'))
        with self.assertRaises(ValueError):
            Managed(self.root, 'test', 'b' * 32).verify(initialize=True)
        with self.assertRaises(ValueError):
            self.service.attach(Managed(self.root, 'production', 'invalid'), self.restart)
        save(self.data / 'web_update.json', DEFAULTS)
        with self.assertRaises(WebConflict):
            self.configure(startup=True)

    async def test_overlapping_core_discovery_never_carries_stale_automatic_consent(self):
        self.attach()
        self.approve()
        self.configure(startup=True, auto_install=True)
        self.service._core_checking = Mock(side_effect=[True, True, False])
        async def disable(_):
            self.configure(startup=True)
        with patch('app.web_self_update.asyncio.sleep', side_effect=disable):
            await self.service.tick(SLOT, startup=True)
        self.download.assert_not_called()
        self.assertTrue(self.manager.approved(TAG, SHA))
        self.configure(startup=True, auto_install=True)
        with patch('app.web_self_update.asyncio.sleep') as pause:
            await self.service.tick(SLOT, startup=True)
        pause.assert_awaited_once_with(1)
        await self.service._download
        self.restart.assert_called_once_with()

    async def test_download_rechecks_busy_does_not_interrupt_or_retry(self):
        self.attach()
        await self.service.check()
        first = self.service.state()['revision']
        self.busy.return_value = True
        with self.assertRaises(WebConflict):
            self.service.install(first, TAG, SHA)
        self.busy.return_value = False
        self.service.install(first, TAG, SHA)
        self.assertFalse(self.runner.is_running())
        self.assertTrue(self.runner.begin_maintenance())
        with self.assertRaises(WebConflict):
            self.service.install(first, TAG, SHA)
        with self.assertRaises(WebConflict):
            self.configure(startup=True)
        await self.service._download
        self.assertTrue(self.runner.is_running())  # another owner's lock is intact
        self.runner.end_maintenance()
        self.assertEqual(self.service.state()['phase'], 'failed')
        self.restart.assert_not_called()
        self.assertEqual(self.download.call_count, 1)

    async def test_rejects_stale_and_malformed_results_and_redacts_errors(self):
        self.attach()
        await self.service.check()
        state = self.service.state()
        self.assertTrue(state['can_install'])
        for rev, tag, sha in [('x', TAG, SHA), (state['revision'], TAG, 'x'), (state['revision'], 'v0.4.3', SHA)]:
            with self.assertRaises(WebConflict):
                self.service.install(rev, tag, sha)
        with patch('app.web_self_update.monotonic', return_value=10**14):
            self.assertFalse(self.service.state()['can_install'])
        self.check.side_effect = ReleaseError('private')
        self.configure(scheduled=True, auto_install=True)
        await self.service.tick(SLOT)
        self.assertIsNone(self.service.state()['snapshot'])
        self.assertNotIn('private', str(self.service.state()))
        self.download.assert_not_called()
        self.check.side_effect = None
        self.check.return_value = {**RESULT, 'stable': {'tag': TAG, 'comparison': 'newer'}}
        await self.service.check()
        self.assertFalse(self.service.state()['can_install'])
        self.check.return_value = RESULT
        await self.service.check()
        self.download.side_effect = ValueError('private-path')
        self.service.install(self.service.state()['revision'], TAG, SHA)
        await self.service._download
        self.assertNotIn('private', str(self.service.state()))
        self.assertFalse(self.runner.is_running())
        self.assertFalse((self.area / 'request.json').exists())

    async def test_corrupt_or_unauthenticated_config_never_enables_network(self):
        path = self.data / 'web_update.json'
        path.write_bytes(b'{"startup":true,"startup":false}')
        damaged = WebSelfUpdate(self.root, self.runner)
        self.assertFalse(damaged.state()['can_configure'])
        with self.assertRaises(WebConflict):
            damaged.configure(damaged.state()['revision'], DEFAULTS)
        await damaged.tick(SLOT, startup=True)
        save(path, {**DEFAULTS, 'scheduled':True})
        with patch.dict(os.environ, MAA_WEB_ACCESS_TOKEN=''):
            disabled = WebSelfUpdate(self.root, self.runner)
            await disabled.tick(SLOT)
            self.assertFalse(disabled.state()['can_configure'])
        protected = _protect({'data/web_update.json':path.read_bytes(), 'data/profiles/a.json':b'{"name":"a","tasks":[]}'})
        self.assertEqual(json.loads(protected['data/web_update.json']), DEFAULTS)

    async def test_shutdown_cancels_timer_and_scheduler_window_respects_host_midnight(self):
        self.service.start()
        timer = self.service._timer
        self.service.start()
        self.assertIs(timer, self.service._timer)
        await asyncio.sleep(0)
        await self.service.stop()
        self.assertTrue(timer.done())
        save(self.data / 'scheduler.json', {'enabled':True, 'slots':[{'enabled':True,'profile_name':'x','time':'00:02'}]})
        scheduler = SchedulerService(self.events, self.data / 'scheduler.json')
        self.assertTrue(scheduler.blocks_web_restart(datetime(2026, 1, 1, 23, 59)))
        self.assertFalse(scheduler.blocks_web_restart(datetime(2026, 1, 1, 23, 58)))

    async def test_restart_window_uses_actual_dispatch_rules_including_legacy_clock_and_claims(self):
        path = self.data / 'scheduler.json'
        now = datetime(2026, 12, 29, 4, 0, 55)  # Tuesday
        for fields, blocked in [({'time':'4:1'}, True), ({'time':'4'}, True),
                                ({'time':'04:01','weekdays':[0]}, False),
                                ({'time':'4:1','once':True,'once_at':'2027-01-05 04:01'}, False)]:
            slot = {'enabled':True, 'profile_name':'x', 'weekdays':[1], **fields}
            save(path, {'enabled':True, 'slots':[slot]})
            scheduler = SchedulerService(self.events, path)
            self.assertEqual(scheduler.blocks_web_restart(now), blocked, fields)
            self.assertFalse(scheduler._runtime.fired)
            scheduler._runtime.fired = {'2026-12-29 04:00':{0}, '2026-12-29 04:01':{0}}
            self.assertFalse(scheduler.blocks_web_restart(now))


class WebMaintenance(Setup, unittest.IsolatedAsyncioTestCase):
    def service_options(self):
        self.path = self.data / 'runtime' / 'update_history.json'
        self.history = UpdateHistory(self.path)
        self.window = Mock(return_value=dict(blocked=False, next_dispatch=None))
        return dict(history=self.history, window=self.window)

    @property
    def entries(self):
        return self.history.snapshot()['entries']

    async def test_manual_discovery_stays_available_but_does_not_authorize_writes_or_timers(self):
        self.configure(startup=True, scheduled=True)
        with patch.dict(os.environ, MAA_WEB_ACCESS_TOKEN=''):
            service = WebSelfUpdate(self.root, self.runner, history=self.history)
        self.assertTrue(service.state()['can_check'])
        with patch.object(service._checks, 'check', return_value=RESULT) as check:
            await service.tick(SLOT, startup=True)
            check.assert_not_called()
            self.assertEqual(await service.check(), RESULT)
        state = service.state()
        self.assertFalse(state['can_configure'] or state['can_install'] or state['preflight']['allowed'])
        with self.assertRaises(WebConflict):
            service.configure(state['revision'], DEFAULTS)
        with self.assertRaises(WebConflict):
            service.install(state['revision'], TAG, SHA)
        self.assertEqual([(row['action'], row['trigger']) for row in self.entries], [('check', 'manual')])

    async def test_preflight_is_read_only_and_checks_live_permissions_binding_and_git(self):
        self.attach()
        self.assertFalse(self.path.exists())
        self.assertFalse(self.service.state()['can_install'])
        self.assertFalse(self.path.exists())
        await self.service.check()
        saved = self.path.read_bytes()
        with patch('app.web_managed.save', side_effect=AssertionError):
            state = self.service.state()
        self.assertTrue(state['preflight']['allowed'] and state['can_install'])
        self.assertEqual(state['preflight']['budget_minutes'], 10)
        self.assertIsNone(state['preflight']['next_dispatch'])
        for check in state['preflight']['checks']:
            self.assertEqual(set(check), {'ok', 'label', 'message'})
            self.assertIs(check['ok'], True)
        self.assertEqual(self.path.read_bytes(), saved)
        with patch('app.web_preflight.os.access', return_value=False):
            self.assertFalse(self.service.state()['preflight']['allowed'])
            with self.assertRaises(WebConflict):
                self.service.install(state['revision'], TAG, SHA)
        owner = document(self.area / 'owner.json')
        save(self.area / 'owner.json', {**owner, 'instance': 'private-path'})
        self.assertFalse(self.service.state()['can_install'])
        save(self.area / 'owner.json', owner)
        (self.root / '.git').write_bytes(b'gitdir: private-path')
        state = self.service.state()
        self.assertFalse(state['can_install'])
        self.assertIn('Git', state['reason'])
        with self.assertRaises(WebConflict):
            self.service.install(state['revision'], TAG, SHA)
        self.download.assert_not_called()
        for value in ('private-path', 'local-fixture', str(self.root), self.manager.boot):
            self.assertNotIn(value, str((state, self.entries)))

    async def test_window_blocks_before_download_and_is_rechecked_before_preparing_handoff(self):
        self.attach()
        await self.service.check()
        revision = self.service.state()['revision']
        blocked = dict(blocked=True, next_dispatch='2026-12-30 00:09')
        self.window.return_value = blocked
        state = self.service.state()
        self.assertEqual(state['preflight']['next_dispatch'], blocked['next_dispatch'])
        self.assertFalse(state['preflight']['allowed'] or state['can_install'])
        with self.assertRaises(WebConflict):
            self.service.install(revision, TAG, SHA)
        self.download.assert_not_called()
        self.window.return_value = dict(blocked=False, next_dispatch=None)
        self.service.install(revision, TAG, SHA)
        self.window.return_value = blocked
        await self.service._download
        self.download.assert_called_once()
        self.assertEqual(self.download.call_args.args, (TAG, ASSET))
        self.assertIn('progress', self.download.call_args.kwargs)
        self.assertEqual(self.service.state()['phase'], 'failed')
        self.assertEqual(self.entries[0]['status'], 'blocked')
        self.assertEqual(self.entries[0]['reason'], 'busy')
        self.assertFalse((self.area / 'request.json').exists())
        self.assertFalse(self.runner.is_running())
        self.restart.assert_not_called()

    async def test_uncertain_window_and_a_change_during_preparation_never_restart(self):
        self.attach()
        await self.service.check()
        for result in (ValueError('private-path'), {'blocked': True, 'next_dispatch': 'private-path'},
                       {'blocked': 'no', 'next_dispatch': None}):
            self.window.side_effect = result if isinstance(result, Exception) else None
            self.window.return_value = result
            state = self.service.state()
            self.assertFalse(state['preflight']['allowed'])
            self.assertNotIn('private-path', str(state))
        self.window.return_value = dict(blocked=False, next_dispatch=None)

        def prepare(*_):
            self.window.return_value = dict(blocked=True, next_dispatch=None)

        with patch.object(Managed, 'prepare', side_effect=prepare) as stage:
            self.service.install(state['revision'], TAG, SHA)
            await self.service._download
        stage.assert_called_once()
        self.assertFalse(self.runner.is_running())
        self.restart.assert_not_called()

    async def test_history_records_one_handoff_and_waits_for_the_supervisor_commit(self):
        self.attach()
        await self.service.check()
        revision = self.service.state()['revision']
        self.service.install(revision, TAG, SHA)
        with self.assertRaises(WebConflict):
            self.service.install(revision, TAG, SHA)
        with self.assertRaises(ReleaseBusy):
            await self.service.check()
        await self.service._download
        self.assertEqual([(r['action'], r['status'], r['stage'], r['target']) for r in self.entries], [
            ('install', 'pending_restart', 'handoff', TAG), ('check', 'ok', 'check', TAG)])
        self.assertEqual(self.entries[0]['current'], '0.4.1')
        for phase, version, expected in [('updated', '0.4.2', 'ok'), ('rolled_back', '0.4.1', 'rolled_back'),
                                         ('failed', '0.4.1', 'failed')]:
            path = self.data / f'{phase}.json'
            path.write_bytes(self.path.read_bytes())
            history = UpdateHistory(path)
            worker = WebSelfUpdate(self.root, self.runner, history=history)
            with patch('app.web_self_update.WEB_VERSION', version):
                worker.outcome(phase)
                self.assertEqual(path.read_bytes(), self.path.read_bytes())
                await asyncio.sleep(0)  # The worker's startup gate has yielded.
            self.assertEqual(UpdateHistory(path).snapshot()['entries'][0]['status'], expected)

    async def test_automatic_approval_and_check_errors_use_restricted_history_codes(self):
        self.attach()
        self.configure(scheduled=True, startup=True, auto_install=True)
        await self.service.tick(SLOT)
        self.assertEqual([(r['action'], r['trigger'], r['reason']) for r in self.entries], [
            ('install', 'automatic', 'approval'), ('check', 'scheduled', '')])
        for error, reason in [(ReleaseLimited, 'rate_limited'), (TimeoutError, 'timeout'),
                              (ReleaseError, 'invalid_response'), (ReleaseBusy, 'busy'), (ReleaseProxyError, 'policy')]:
            self.check.side_effect = error('private-path')
            await self.service.tick(SLOT, startup=True)
            row = self.entries[0]
            self.assertEqual((row['trigger'], row['stage'], row['reason']), ('startup', 'check', reason))
            self.assertNotIn('private-path', str((row, self.service.state())))
        self.assertIn('MAA_WEB_UPDATE_PROXY', self.service.state()['message'])
        self.download.assert_not_called()

    async def test_download_budget_diagnostics_and_history_are_bounded_and_redacted(self):
        self.attach()
        await self.service.check()
        for source, category, reason, hint in [
            ('api', 'limited', 'rate_limited', '限流'), ('redirect', 'invalid', 'invalid_response', '重定向'),
            ('cdn', 'http', 'http', 'HTTP 503'), ('cdn', 'tls', 'network', 'TLS'),
            ('cdn', 'deadline', 'timeout', '总时限'), ('verify', 'verify', 'invalid_package', '摘要'),
            ('input', 'proxy', 'policy', 'MAA_WEB_UPDATE_PROXY'), ('private-path', 'private-path', 'unknown', '失败'),
        ]:
            exc = ReleaseError('private-path')
            exc.stage, exc.category = source, category
            exc.status = 503 if category == 'http' else 'private-path'
            exc.attempts = 2 if category == 'http' else 99999
            self.download.side_effect = exc
            with patch('app.web_assets.DOWNLOAD_TIMEOUT', 601), patch('asyncio.wait_for', wraps=asyncio.wait_for) as wait:
                self.service.install(self.service.state()['revision'], TAG, SHA)
                await self.service._download
            self.assertEqual(wait.await_args.args[1], 611)
            state, row = self.service.state(), self.entries[0]
            self.assertEqual((state['phase'], row['status'], row['reason']), ('failed', 'failed', reason))
            self.assertEqual(row['stage'], 'verify' if source == 'verify' else 'download')
            self.assertEqual((row['http_status'], row['attempts']), (503, 2) if category == 'http' else (None, None))
            self.assertIn(hint, state['message'])
            self.assertNotIn('private-path', str((state, row)))
            self.assertNotIn('99999', state['message'])
        self.restart.assert_not_called()

    async def test_handoff_error_releases_only_our_reservation_and_shutdown_closes_queued_entry(self):
        self.attach()
        await self.service.check()
        self.restart.side_effect = PermissionError('private-path')
        self.service.install(self.service.state()['revision'], TAG, SHA)
        await self.service._download
        self.assertFalse(self.runner.is_running())
        self.assertEqual(self.entries[0]['reason'], 'permission')
        self.assertNotIn('private-path', str(self.service.state()))
        self.service.install(self.service.state()['revision'], TAG, SHA)
        await self.service.stop()
        self.assertEqual(self.entries[0]['status'], 'interrupted')
        self.assertEqual(self.entries[0]['reason'], 'cancelled')
        self.download.assert_called_once()
        self.assertEqual(self.download.call_args.args, (TAG, ASSET))
        self.assertIn('progress', self.download.call_args.kwargs)


class WebEndpoints(Setup, unittest.TestCase):
    def client(self, *, auth=True):
        app = FastAPI()
        if auth:
            app.add_middleware(AccessMiddleware)
        app.include_router(create_api_router(ProfileStore(self.data / 'profiles'), self.runner, self.events,
                                             project_root=self.root, web_update=self.service))
        return self.enterContext(TestClient(app, headers={'Authorization':'Bearer local-fixture'}))

    def test_strict_authenticated_write_confirmation_and_stale_revision(self):
        client = self.client()
        base = '/api/update/web/'
        state = client.get(base+'state')
        self.assertEqual(state.headers['cache-control'], 'no-store')
        self.check.assert_not_called()
        url = base+'config'
        payload = dict(confirm='web-settings', revision=state.json()['revision'], config={**DEFAULTS, 'startup':True})
        self.assertEqual(self.client(auth=False).put(url, json=payload).status_code, 403)
        self.assertEqual(client.put(url, json=payload, headers={'Authorization':'Bearer bad'}).status_code, 401)
        for bad in ({**payload,'url':'private'}, {**payload,'confirm':False}, {**payload,'config':{**DEFAULTS,'startup':1}},
                    {**payload,'config':None}, {**payload,'config':{**DEFAULTS,'channel':'secret'}}):
            response = client.put(url,json=bad)
            self.assertEqual(response.status_code, 400)
            self.assertNotIn('private', response.text)
        for content in (b'{"confirm":false,"confirm":"web-settings"}', b' '*1025, b'\xff'):
            self.assertEqual(client.put(url,content=content,headers={'Content-Type':'application/json'}).status_code, 400)
        self.assertEqual(client.put(url+'?x=1',json=payload).status_code, 400)
        self.assertEqual(client.put(url,json=payload).status_code, 200)
        self.assertEqual(client.put(url,json=payload).status_code, 409)
        self.check.assert_not_called()
        self.assertEqual(document(self.data / 'web_update.json'), payload['config'])

    def test_check_state_install_contract_uses_current_server_snapshot(self):
        self.attach()
        client = self.client()
        path = '/api/update/web/'
        self.assertEqual(client.post(path+'check',json={'confirm':'github-releases'}).json(), RESULT)
        current = client.get(path+'state').json()
        self.assertTrue(current['can_install'])
        body = dict(revision=current['revision'], tag=TAG, sha256=SHA, confirm='install-web')
        for extra, status in [({'url':'private'},400),({'confirm':'yes'},400),({'tag':'v0.4.5'},409),({'sha256':'x'},409)]:
            self.assertEqual(client.post(path+'install',json={**body, **extra}).status_code, status)
        self.download.assert_not_called()
        response = client.post(path+'install',json=body)
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()['phase'], 'downloading')
        self.assertEqual(client.post(path+'install',json=body).status_code, 409)
        client.portal.call(self._finish)
        self.assertEqual(client.get(path+'state').json()['phase'], 'restarting')
        self.restart.assert_called_once_with()

    async def _finish(self):
        await self.service._download
