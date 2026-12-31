"""Real journal, config, projection, and report writer. No sockets or devices."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import create_api_router
from app.events import EventBus
from app.execution_ledger import ExecutionLedger, profile_identity
from app.models import NotificationConfig, Profile, SchedulerConfig, TimerSlot
from app.notice_claims import NoticeClaims
from app.notifications import NotificationService
from app.progress_service import ProgressService
from app.report_delivery import ReportDelivery, digest_due
from app.run_reports import RunReports
from app.runner import DryRunMaaAdapter, MaaRunnerService
from app.scheduler import SchedulerService, _Dispatch
from app.storage import ProfileStore


NOW = datetime(2026, 12, 28, 20, 5, tzinfo=timezone.utc)
HOOK = {'enabled': True, 'url': 'https://never.test/secret'}
NAME = 'private-source'
URL = '/api/notifications'


class Reports(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.events = EventBus()
        self.store = ProfileStore(self.root / 'profiles')
        self.profile = self.store.save(Profile(name=NAME))
        self.identity = profile_identity(self.profile)
        self.now = NOW - timedelta(minutes=15)
        self.service = NotificationService(self.root/'notices.json', self.events)
        self.post = self.enterContext(patch.object(self.service, '_post_sync'))
        self.channel = self.enterContext(patch('app.notifications.send_channel'))
        self.runner = SimpleNamespace(reports=RunReports(self.root/'reports.json', self.events, now=lambda:self.now),
                                      ledger=ExecutionLedger(self.root/'ledger.json', self.events))
        self.scheduler = SchedulerService(self.events, self.root/'schedule.json')
        self.progress = ProgressService(self.runner.reports, self.runner.ledger)
        self.path = self.root/'claims.json'
        self.start()

    def start(self):
        self.claims = NoticeClaims(self.path)
        self.delivery = ReportDelivery(self.service, self.claims, self.store, self.runner, self.scheduler,
                                       self.progress, self.events, clock=lambda:self.now)

    def configure(self, **changes):
        cfg = dict(report_profile=NAME, report_identity=self.identity, enabled=True, webhook=HOOK,
                   history_lines=20, include_details=True)
        self.service.update_config(NotificationConfig(**{**cfg, **changes}))
        self.service._history.append((0., 'secret-log', True))

    async def advance(self, seconds=30):
        self.now += timedelta(seconds=seconds)
        await self.delivery.poll()

    def finish(self, key='a', *, simulated=False, identity=None, status='Failed'):
        writer = self.runner.reports
        writer.begin(key*32, identity or self.identity, '2026-12-28', [], source='manual', simulated=simulated)
        writer.finish(status, None)
        self.assertTrue(writer.available)

    def body(self, i=-1):
        body = self.post.call_args_list[i].args[3]
        self.assertEqual(set(body), {'message','timestamp','source','event','title'})
        text = json.dumps(body, ensure_ascii=False)
        self.assertNotRegex(text, r'secret|private-source|[a-f0-9]{32}|127\.0\.0\.1|https?://')
        return body

    def scheduled(self, minutes=5, names=(NAME,)):
        at = (self.now + timedelta(minutes=minutes)).astimezone()
        self.scheduler.update_config(SchedulerConfig(enabled=True, slots=[
            TimerSlot(enabled=True, time=at.strftime('%H:%M'), weekdays=[at.weekday()], profile_name=name)
            for name in names]))
        return at.replace(tzinfo=None)

    async def test_advance_only_in_due_minute_and_never_claims_the_task(self):
        self.configure(send_advance=True, advance_minutes=15)
        at = self.scheduled(16)
        await self.delivery.poll()
        self.post.assert_not_called()
        await self.advance(60)
        self.assertIn('15 分钟', self.body()['message'])
        self.assertIn(at.strftime('%H:%M'), self.body()['message'])
        await self.advance()
        self.start()
        await self.delivery.poll()
        self.post.assert_called_once()
        self.assertEqual(self.scheduler.upcoming_slot(at, NAME)[1], 0)
        self.assertFalse(self.scheduler._runtime.fired)

    async def test_advance_skips_conflict_or_missed_window_and_rechecks_before_send(self):
        self.configure(send_advance=True)
        self.scheduled(names=('other', NAME))
        await self.delivery.poll()
        self.post.assert_not_called()
        at = self.scheduled()
        key, _ = self.scheduler.upcoming_slot(at, NAME)
        self.scheduler._runtime.fired[key] = {0}
        await self.delivery.poll()
        self.scheduler._runtime.fired.clear()
        self.post.assert_not_called()
        with patch.object(self.scheduler, 'upcoming_slot', side_effect=[(key, 0), None]):
            await self.delivery.poll()
        self.post.assert_not_called()
        self.scheduled(6)
        await self.advance(120)
        self.post.assert_not_called()

    async def test_pending_logs_never_follow_a_changed_notification_destination(self):
        cfg = NotificationConfig(enabled=True, webhook=HOOK, history_lines=10, log_count=1)
        self.service.update_config(cfg)
        generation = self.service.public_config()['report_revision']
        self.service._consume_log('belongs to the first destination')
        self.assertTrue(self.service._pending)
        self.service.update_config(cfg)
        self.service._consume_log('queued by an older callback thread', generation)
        await self.service.shutdown()
        self.post.assert_not_called()
        self.assertFalse(self.service._history)
        self.service._consume_log('current')
        await self.service.shutdown()
        self.post.assert_called_once()
        self.assertEqual(self.post.call_args.args[3]['history'], ['current'])

    async def test_history_filters_before_tail_preserves_defaults_and_clears_on_edit(self):
        cfg = dict(enabled=True, webhook=HOOK, history_lines=2, blacklist=['omit'])
        self.service.update_config(NotificationConfig(**cfg, history_minutes=2, log_pattern='allow', filter_history=True))
        with patch('app.notifications.monotonic') as clock:
            with patch.object(self.service, 'dispatch_run_event', new_callable=AsyncMock):
                for stamp, text in [(10, 'allow expired'), (20, 'allow boundary'), (50, 'allow 2'),
                                    (51, 'ignored'), (52, 'allow omit')]:
                    clock.return_value = stamp
                    self.service._consume_log(text)
                await self.service.shutdown()
            clock.return_value = 140
            preview = self.service.history_preview(self.service.public_config()['report_revision'])
            self.assertEqual((preview['cached'], preview['recent'], preview['eligible'], preview['attached']),
                             (4, 3, 2, 2))
            await self.service.dispatch_run_event('complete', {})
            self.assertEqual(self.post.call_args.args[3]['history'], ['allow boundary', 'allow 2'])
            clock.return_value = 171
            await self.service.dispatch_run_event('complete', {})
            self.assertEqual(self.post.call_args.args[3]['history'], [])
            self.service.update_config(NotificationConfig(**cfg))
            self.assertFalse(self.service._history)
            for line in ['a', 'b', 'c']:
                self.service._consume_log(line)
            clock.return_value = 1000000
            await self.service.dispatch_run_event('complete', {})
            self.assertEqual(self.post.call_args.args[3]['history'], ['b', 'c'])

    def test_ambiguous_or_damaged_notification_config_never_reenables_reports(self):
        self.configure(send_daily=True)
        path = self.root / 'notices.json'
        original = path.read_bytes()
        self.assertIsNotNone(NotificationService(path).report_policy())
        for bad in (b'\xff', b'"send_daily":false,', b'"other":NaN,', b'"other":"\\ud800",'):
            path.write_bytes(b'{'+bad+original[1:])
            self.assertIsNone(NotificationService(path).report_policy())

    async def test_old_disabled_and_no_destination_never_read_profile_or_claim(self):
        self.now = NOW
        with patch.object(self.store, 'load') as load:
            for options in ({}, {'send_daily':True,'enabled':False}, {'send_anomalies':True,'webhook':{}},
                            {'send_daily':True,'report_identity':''}, {'send_daily':True,'report_profile':''}):
                self.configure(**options)
                await self.delivery.poll()
                self.assertIsNone(self.service.report_policy())
            load.assert_not_called()
        self.assertFalse(self.path.exists())
        self.post.assert_not_called()
        self.channel.assert_not_called()

    async def test_daily_in_game_zone_prior_date_cannot_be_resent_after_restart_or_config_edit(self):
        self.configure(send_daily=True)
        self.finish()
        self.finish('b', simulated=True)
        self.finish('c', identity='c'*64)
        self.now = NOW - timedelta(seconds=1)
        await self.delivery.poll()
        self.assertFalse(self.path.exists())
        await self.advance(1)
        self.assertTrue(self.path.exists())
        self.assertEqual(self.body()['event'],'daily')
        self.assertIn('2026-12-28', self.body()['message'])
        self.assertIn('已完成 0/1', self.body()['message'])
        self.assertIn('失败 1', self.body()['message'])
        await self.advance()
        self.start()
        await self.advance()
        self.configure(send_daily=True)
        await self.advance()
        self.post.assert_called_once()
        await self.advance(86400)
        self.assertEqual(self.post.call_count,2)
        self.assertIn('2026-12-29', self.body()['message'])
        self.assertFalse(digest_due(self.profile,NOW+timedelta(minutes=5)))
        self.profile.adb.client_type = 'YoStarEN'
        self.assertFalse(digest_due(self.profile,NOW))
        self.assertTrue(digest_due(self.profile,NOW+timedelta(hours=15)))

    async def test_no_backfill_on_first_sample_reenable_or_poll_gap(self):
        self.configure(send_anomalies=True)
        self.finish()
        await self.advance()
        self.now += timedelta(seconds=1)
        self.finish('b')
        self.finish('c', simulated=True)
        self.finish('d', identity='c'*64)
        self.finish('e', status='Stopped')
        await self.advance()
        self.assertEqual(self.body()['event'],'anomaly')
        self.assertIn('连接阶段',self.body()['message'])
        await self.advance()
        self.now += timedelta(seconds=1)
        self.finish('f')
        await self.advance(121)
        self.configure(enabled=False,send_anomalies=True)
        self.now += timedelta(seconds=1)
        self.finish('0')
        self.configure(send_anomalies=True)
        await self.advance()
        self.post.assert_called_once()

    async def test_clock_rollback_does_not_turn_historical_future_stamp_into_a_new_failure(self):
        self.configure(send_anomalies=True)
        self.finish()
        self.now -= timedelta(seconds=10)
        await self.delivery.poll()
        await self.advance()
        self.post.assert_not_called()
        self.finish('b')  # Newly recorded on exactly the prior poll timestamp.
        await self.advance()
        self.post.assert_called_once()

    async def test_inconsistent_step_clock_has_no_terminal_alert_but_digest_mentions_exclusion(self):
        self.configure(send_anomalies=True, send_daily=True)
        await self.delivery.poll()
        self.now += timedelta(seconds=1)
        writer = self.runner.reports
        writer.begin('a'*32, self.identity, '2026-12-28', [], source='manual', simulated=False)
        writer._active['steps'] = [dict(order=1, attempt=1, kind='Infrast', reason='task_error', status='failed',
                                        started_at=self.now.isoformat(), ended_at=(self.now + timedelta(seconds=1)).isoformat())]
        writer.finish('Failed', None)
        await self.advance()
        self.post.assert_not_called()
        self.assertFalse(self.path.exists())
        self.now = NOW
        await self.delivery.poll()
        self.post.assert_called_once()
        self.assertEqual(self.body()['event'], 'daily')
        self.assertIn('时间待核 1 轮', self.body()['message'])
        self.assertIn('失败 0', self.body()['message'])

    async def test_new_same_name_dispatch_not_arbitrary_messages_candidates_or_other_names(self):
        self.configure(send_dispatch=True)
        def record(status, i, name=NAME):
            at = (NOW - timedelta(hours=1)).astimezone().strftime('%Y-%m-%d %H:%M')
            self.scheduler._runtime.history.insert(0, _Dispatch(scheduled_at=at, slot_index=i,
                profile_name=name, status=status, message='secret message'))
        record('expired',1)
        await self.advance()
        record('expired',2,'foreign')
        for i, kind in enumerate(('pending','unknown','dispatched','not-a-status','secret'),4):
            record(kind,i)
        await self.advance()
        self.post.assert_not_called()
        record('conflict',3)
        self.scheduler._runtime.history[5].status = 'busy'
        await self.advance()
        self.assertEqual(self.post.call_count,2)
        for i in range(2):
            self.assertEqual(self.body(i)['event'],'dispatch')
            self.assertIn('同名配置',self.body(i)['message'])
        self.scheduler._runtime.history.clear()
        await self.advance()
        record('conflict',3)
        await self.advance()
        self.assertEqual(self.post.call_count,2)

    async def test_dispatch_clock_conflict_no_claim_or_delayed_miss_alert(self):
        self.configure(send_dispatch=True)
        await self.delivery.poll()
        def record(delta, index):
            at = (self.now + timedelta(minutes=delta)).astimezone().strftime('%Y-%m-%d %H:%M')
            self.scheduler._runtime.history.insert(0, _Dispatch(scheduled_at=at, slot_index=index,
                profile_name=NAME, status='expired'))
        record(0, 0); record(1, 1)
        await self.advance()
        record(-15, 2)
        with patch('app.daily_schedule._host_offset', return_value=None):
            await self.advance()
        await self.advance(90)
        self.post.assert_not_called()
        self.assertFalse(self.path.exists())
        record(-10, 3)
        await self.advance()
        self.post.assert_called_once()
        self.assertIn('已错过单次定时', self.body()['message'])

    async def test_quiet_rechecks_current_step_and_does_not_stop_run(self):
        self.configure(send_anomalies=True)
        reports = self.runner.reports
        hint = dict(order=1, attempt=1, kind='Infrast', quiet_seconds=1200, threshold_seconds=1200)
        with patch.object(self.progress, 'hint', side_effect=[hint,None,hint,hint,hint]):
            for key in ('1','2'):
                reports.begin(key*32,self.identity,'2026-12-28',[],source='manual',simulated=False)
                await self.advance()
                self.assertEqual(reports.latest(self.identity)['status'],'running')
                if key == '1':
                    self.post.assert_not_called()
                    reports.finish('Stopped',None)
            await self.advance()
        self.post.assert_called_once()
        self.assertEqual(self.body()['event'],'quiet')
        self.assertIn('不代表卡死',self.body()['message'])

    def running_step(self):
        reports = self.runner.reports
        reports.begin('d'*32,self.identity,'2026-12-28',[],source='manual',simulated=False)
        reports._active['steps'] = [dict(kind='CloseDown',order=1,attempt=1,reason='',status='running',
                                          started_at=self.now.isoformat(),ended_at=None)]
        return reports

    async def quiet_poll(self, seconds=30):
        self.now += timedelta(seconds=seconds)
        adaptive = self.progress.poll(self.now)
        await self.delivery.poll()
        return adaptive

    async def test_fixed_quiet_threshold_independent_of_monitor_and_repeat_never_backfills(self):
        self.configure(send_anomalies=True, quiet_mode='fixed', quiet_after_minutes=1, quiet_repeat_minutes=2)
        reports = self.running_step()
        await self.quiet_poll(0)
        await self.quiet_poll(59)
        self.post.assert_not_called()
        self.assertIsNone(await self.quiet_poll(1))
        self.assertIn('1 分钟', self.body()['message'])
        self.start()  # replace delivery and reload reservations, preserving the live observer
        await self.quiet_poll(119)
        self.post.assert_called_once()
        await self.quiet_poll(1)
        self.assertEqual(self.post.call_count, 2)
        self.assertIn('3 分钟', self.body()['message'])
        await self.quiet_poll(600)
        await self.quiet_poll(59)
        self.assertEqual(self.post.call_count, 2)
        await self.quiet_poll(1)
        self.assertEqual(self.post.call_count, 3)
        self.assertIn('1 分钟', self.body()['message'])
        reports.finish('Failed', {'reason':'timeout'})
        await self.quiet_poll()
        self.assertEqual(self.body()['event'], 'anomaly')

    async def test_quiet_progress_and_replacement_step_invalidate_pending_destination(self):
        self.configure(send_anomalies=True, quiet_mode='fixed', quiet_after_minutes=1, quiet_repeat_minutes=1)
        reports = self.running_step()
        await self.quiet_poll(0)
        self.now += timedelta(minutes=1)
        self.progress.poll(self.now)
        observed = self.now
        policy = self.service.report_policy()
        hint = self.delivery._quiet(policy, observed)
        self.assertEqual(hint['quiet_seconds'], 60)
        step = reports._active['steps'][0]
        step['attempt'] += 1
        self.assertIsNone(self.delivery._quiet(policy, self.now))
        await self.quiet_poll(1)
        await self.quiet_poll(59)
        self.post.assert_not_called()
        self.now += timedelta(seconds=1)
        self.progress.poll(self.now)
        self.assertIsNone(self.delivery._quiet(policy, self.now, observed))
        await self.delivery.poll()
        self.post.assert_called_once()

    async def test_quiet_off_keeps_terminal_anomaly_and_monitor_and_requires_subscription(self):
        self.configure(quiet_mode='fixed', quiet_after_minutes=1, quiet_repeat_minutes=1)
        self.assertIsNone(self.service.report_policy())
        self.configure(send_anomalies=True, quiet_mode='off', quiet_after_minutes=1, quiet_repeat_minutes=1)
        reports = self.running_step()
        await self.quiet_poll(0)
        for _ in range(5):
            hint = await self.quiet_poll(60)
        self.assertEqual(hint['threshold_seconds'], 300)
        self.post.assert_not_called()
        reports.finish('Failed', {'reason':'timeout'})
        await self.quiet_poll()
        self.post.assert_called_once()
        self.assertEqual(self.body()['event'], 'anomaly')

    async def test_fixed_longer_than_adaptive_and_zero_repeat_is_once_even_across_restart(self):
        self.configure(send_anomalies=True, quiet_mode='fixed', quiet_after_minutes=6)
        self.running_step()
        await self.quiet_poll(0)
        for _ in range(5):
            hint = await self.quiet_poll(60)
        self.assertEqual(hint['quiet_seconds'], 300)
        self.post.assert_not_called()
        await self.quiet_poll(60)
        self.start()
        await self.quiet_poll(60)
        self.configure(send_anomalies=True, quiet_mode='adaptive', quiet_repeat_minutes=1)
        await self.quiet_poll(60)
        self.post.assert_called_once()

    async def test_real_watch_then_terminal_report_are_independent_once_per_run(self):
        self.configure(send_anomalies=True)
        reports = self.running_step()
        for _ in range(13):
            self.progress.poll(self.now)
            await self.delivery.poll()
            self.now += timedelta(seconds=30)
        self.post.assert_called_once()
        self.assertEqual(self.body()['event'],'quiet')
        self.assertIn('5 分钟',self.body()['message'])
        reports.finish('Failed',{'reason':'timeout'})
        await self.advance()
        await self.advance()
        self.assertEqual(self.post.call_count,2)
        self.assertEqual(self.body()['event'],'anomaly')
        self.assertIn('超时',self.body()['message'])

    async def test_journal_damage_and_profile_change_fail_closed_without_leaking_exceptions(self):
        self.configure(send_daily=True)
        self.now = NOW
        self.path.write_bytes(b'secret-corrupt')
        await self.delivery.poll()
        await self.advance()
        self.assertEqual(self.path.read_bytes(),b'secret-corrupt')
        warnings = [e for e in self.events.recent() if e.type=='notification.report.paused']
        self.assertEqual(len(warnings),1)
        self.assertNotIn('secret',warnings[0].message)
        self.profile.adb.address='secret-device'
        self.store.save(self.profile)
        with patch.object(self.claims,'claim') as claim:
            await self.advance()
            claim.assert_not_called()
        self.post.assert_not_called()

    async def test_rebind_or_consent_change_while_saving_claim_cancels_delivery(self):
        self.configure(send_daily=True)
        self.now = NOW
        def change(*args):
            self.profile.adb.client_type='YoStarJP'
            self.store.save(self.profile)
            return True
        with patch.object(self.claims,'claim',side_effect=change) as claim:
            await self.delivery.poll()
            claim.assert_called_once()
        self.post.assert_not_called()
        self.profile.adb.client_type='Official'
        self.store.save(self.profile)
        policy = self.service.report_policy()
        self.configure(send_daily=True)
        self.assertFalse(await self.service.dispatch_report(policy,'daily','stale',check=AsyncMock(return_value=True)))
        self.assertFalse(await self.service.dispatch_run_event('daily',{'message':'secret'}))
        self.post.assert_not_called()

    async def test_blacklist_failure_and_partial_send_consume_claims(self):
        self.configure(send_daily=True,blacklist=['日报'])
        self.now = NOW
        await self.delivery.poll()
        self.configure(send_daily=True)
        await self.advance()
        self.post.assert_not_called()
        self.post.side_effect = OSError('secret')
        await self.advance(86400)
        self.start()
        await self.advance()
        self.post.assert_called_once()
        self.assertNotIn('secret',str(self.events.recent()))
        self.configure(send_daily=True, channels=[dict(type='smtp',enabled=True)])
        self.post.side_effect = lambda *_: self.configure()
        await self.advance(86400)
        self.assertEqual(self.post.call_count,2)
        self.channel.assert_not_called()

    async def test_source_rechecked_before_each_channel_after_slow_webhook(self):
        self.configure(send_daily=True, channels=[dict(type='smtp',enabled=True)])
        self.now = NOW
        def change(*_):
            self.profile.adb.address = 'changed-while-sending'
            self.store.save(self.profile)
        self.post.side_effect = change
        await self.delivery.poll()
        self.post.assert_called_once()
        self.channel.assert_not_called()


class ReportAPI(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = ProfileStore(root/'profiles')
        self.profile = self.store.save(Profile(name=NAME))
        self.headers = {'If-Match':self.store.load_versioned(NAME)[1],'X-MAA-Tools-Identity':profile_identity(self.profile)}
        self.config = dict(enabled=True, send_daily=True, report_profile=NAME, webhook=HOOK)
        events = EventBus()
        self.service = NotificationService(root/'notifications.json',events)
        self.send = self.enterContext(patch.object(self.service,'_send'))
        runner = MaaRunnerService(DryRunMaaAdapter(),events,ledger=ExecutionLedger(root/'ledger.json', events))
        runner.run = runner.preview = Mock(side_effect=AssertionError)
        app = FastAPI()
        app.include_router(create_api_router(self.store,runner,events,notifications=self.service))
        self.client = self.enterContext(TestClient(app))
        self.headers['X-MAA-Report-Revision'] = self.client.get(URL).json()['report_revision']
        self.root = root

    def test_global_log_preview_only_counts_saved_revision_without_sending(self):
        endpoint = URL + '/history-preview'
        self.assertEqual(self.client.get(endpoint).status_code, 409)
        self.service.update_config(NotificationConfig(enabled=True, webhook=HOOK, history_lines=1,
                                   blacklist=['omit'], log_pattern='secret'))
        self.assertEqual(self.client.get(endpoint, headers=self.headers).status_code, 409)
        revision = self.service.public_config()['report_revision']
        for line in ('private', 'omit', 'other'):
            self.service._consume_log(line)
        prior = list(self.service._history)
        result = self.client.get(endpoint, headers={'X-MAA-Report-Revision':revision})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.headers['cache-control'], 'no-store')
        self.assertEqual(result.json(), dict(cached=2, recent=2, eligible=2, attached=1, limit=1, minutes=0,
                                             active=True, filtered=False, pattern=True, timeout=False))
        self.assertEqual(list(self.service._history), prior)
        self.send.assert_not_called()

    def test_preview_is_read_only_does_not_send_and_requires_exact_source(self):
        def snapshot():
            return {p:p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        before = snapshot()
        path = URL+'/preview?profile_name='+NAME
        r = self.client.get(path,headers=self.headers)
        self.assertEqual(r.status_code,200)
        self.assertEqual(set(r.json()),{'message'})
        self.assertEqual(r.headers['cache-control'],'no-store')
        self.assertIn('仅统计留存',r.text)
        self.assertNotRegex(r.text,r'secret|private-source|[0-9a-f]{32}')
        self.assertEqual(self.client.get(path).status_code,412)
        for key,status in [('If-Match',412),('X-MAA-Tools-Identity',409)]:
            headers={**self.headers,key:'secret'}
            self.assertEqual(self.client.get(path,headers=headers).status_code,status)
            self.assertEqual(self.client.put(URL,headers=headers,json=self.config).status_code,status)
        self.assertEqual(before,snapshot())
        self.send.assert_not_called()

    def test_explicit_binding_preserved_not_retargeted_or_echoed_and_can_be_removed(self):
        forged = dict(self.config,report_identity='a'*64)
        self.assertEqual(self.client.put(URL,json=forged).status_code,409)
        r = self.client.put(URL,headers=self.headers,json=forged)
        self.assertEqual(r.status_code,200)
        public = r.json()
        self.assertNotIn('report_identity',public)
        self.assertNotIn('secret',r.text)
        self.assertEqual(public,self.client.get(URL).json())
        original = profile_identity(self.profile)
        self.assertEqual(self.service.report_policy().identity,original)
        self.profile.adb.address='other'
        self.store.save(self.profile)
        old = {'X-MAA-Report-Revision':public['report_revision']}
        self.assertEqual(self.client.put(URL,json=public).status_code,409)
        paused = self.client.put(URL,headers=old,json=public)
        self.assertEqual(paused.status_code,200)
        self.assertTrue(paused.json()['report_paused'])
        current = {'X-MAA-Report-Revision':paused.json()['report_revision']}
        self.assertEqual(self.client.put(URL,headers=old,json=public).status_code,409)
        self.assertEqual(self.service.report_policy().identity,original)
        self.assertEqual(self.service.config.webhook.url,HOOK['url'])
        self.assertEqual(self.client.put(URL,headers=current,json=dict(public,report_profile='other')).status_code,409)
        self.assertEqual(self.client.put(URL,headers=current,json=dict(public,send_daily=False)).status_code,200)
        self.assertEqual(self.client.put(URL,headers=current,json=public).status_code,409)
        self.assertEqual(self.service.config.report_identity,'')
        self.assertIsNone(self.service.report_policy())
        self.send.assert_not_called()

    def test_legacy_channel_edit_does_not_undo_quiet_opt_out(self):
        cfg = dict(self.config, send_anomalies=True)
        saved = self.client.put(URL, headers=self.headers, json=dict(cfg, quiet_mode='off')).json()
        headers = {'X-MAA-Report-Revision': saved['report_revision']}
        updated = self.client.put(URL, headers=headers, json=dict(cfg, history_minutes=20))
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()['quiet_mode'], 'off')
        self.assertNotIn('quiet', self.service.report_policy().kinds)
        self.send.assert_not_called()

    def test_fixed_quiet_controls_validate_and_round_trip(self):
        for key, bad in [('quiet_mode', 'fixed!'), ('quiet_after_minutes', False), ('quiet_after_minutes', 0),
                         ('quiet_after_minutes', 11452), ('quiet_repeat_minutes', -1),
                         ('quiet_repeat_minutes', 11452), ('quiet_repeat_minutes', 2.5)]:
            r = self.client.put(URL, headers=self.headers, json={**self.config, key:bad})
            self.assertEqual(r.status_code, 422)
        settings = dict(quiet_mode='fixed', quiet_after_minutes=11451, quiet_repeat_minutes=1)
        r = self.client.put(URL, headers=self.headers, json=dict(self.config, send_anomalies=True, **settings))
        self.assertEqual(r.status_code, 200)
        reloaded = NotificationService(self.root/'notifications.json', None)
        for key, value in settings.items():
            self.assertEqual(r.json()[key], value)
            self.assertEqual(reloaded.public_config()[key], value)
        self.assertEqual(reloaded.report_policy().quiet_repeat_minutes, 1)
        self.send.assert_not_called()

    def test_no_echo_on_strict_flags_or_malformed_identity(self):
        for key in ['send_daily','send_anomalies','send_dispatch','send_advance','advance_minutes',
                    'quiet_mode','quiet_after_minutes','quiet_repeat_minutes','history_minutes','filter_history','report_identity']:
            r = self.client.put(URL,json={**self.config,key:'secret-input'})
            self.assertEqual(r.status_code,422)
            self.assertNotIn('secret',r.text)
        self.assertFalse(self.service.config.enabled)
