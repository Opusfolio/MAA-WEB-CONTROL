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
from app.web_managed import DEFAULTS, Managed, compatible, document, save
from app.web_recovery import _protect
from app.web_releases import ReleaseError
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
        self.service = WebSelfUpdate(self.root, self.runner, busy=self.busy)
        self.check = self.enterContext(patch.object(self.service._checks, 'check', return_value=RESULT))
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
        self.download.assert_called_once_with(TAG, ASSET)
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
