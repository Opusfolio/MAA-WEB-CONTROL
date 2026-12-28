"""No app entry point, real scheduler dispatches, sockets, profiles or adapters."""
import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import create_api_router
from app.daily_schedule import game_window
from app.events import EventBus
from app.execution_ledger import ExecutionLedger, profile_identity
from app.models import Profile
from app.progress_service import ProgressService
from app.report_text import daily_text
from app.runner import DryRunMaaAdapter, MaaRunnerService
from app.scheduler import SchedulerService
from app.storage import ProfileStore


DAY = date(2026, 12, 28)
NOW = datetime(2026, 12, 28, 8, 0, tzinfo=timezone.utc)
URL = '/api/execution/daily'


def host(instant):
    return instant.astimezone().replace(tzinfo=None).isoformat(sep=' ', timespec='minutes')


def slot(at, name='daily', **changes):
    return dict(enabled=True, profile_name=name, time=host(at)[11:], **changes)


def entry(at, status, index=0, name='daily', **changes):
    return dict(scheduled_at=host(at), status=status, slot_index=index, profile_name=name, message='secret', **changes)


def run(at, token, **changes):
    stamp = at.isoformat()
    step = dict(kind='StartUp', order=1, attempt=1, status='completed', reason='', started_at=stamp, ended_at=stamp)
    row = dict(id=token, day=DAY.isoformat(), source='scheduled', simulated=False, reason='', status='completed',
               started_at=stamp, ended_at=stamp, steps=[step], omitted=0, post_action='none',
               schedule=dict(slot=1, time=host(at)[11:], mode='follow', force=False, once=False))
    return {**row, **changes}


class DailyAPI(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = ProfileStore(self.root / 'profiles')
        self.profile = Profile(name='daily')
        self.store.save(self.profile)
        self.identity = profile_identity(self.profile)
        _, self.tag = self.store.load_versioned('daily')
        self.now = self.enterContext(patch('app.api.datetime')).now
        self.now.return_value = NOW

    def open(self, *, slots=(), history=(), rows=(), enabled=True, fired=None):
        path = self.root / 'scheduler.json'
        path.write_text(json.dumps(dict(enabled=enabled, slots=slots, revision=9,
                                        _runtime=dict(history=history, fired=fired or {}))), encoding='utf-8')
        reports = [{'identity': self.identity, **r} for r in rows]
        (self.root / 'run_history.json').write_text(json.dumps(dict(version=1, runs=reports)), encoding='utf-8')
        events = EventBus()
        self.runner = MaaRunnerService(DryRunMaaAdapter(), events, ledger=ExecutionLedger(self.root / 'ledger.json', events))
        self.runner.preview = Mock(side_effect=AssertionError)
        self.runner.run = AsyncMock(side_effect=AssertionError)
        self.scheduler = SchedulerService(events, path, self.runner.run, profile_store=self.store, guard=self.runner.guard)
        self.progress = ProgressService(self.runner.reports, self.runner.ledger)
        app = FastAPI()
        app.include_router(create_api_router(self.store, self.runner, events, scheduler=self.scheduler, progress=self.progress))
        self.client = self.enterContext(TestClient(app))

    def get(self, **changes):
        return self.client.get(URL, params={'profile_name':'daily', 'identity':self.identity, **changes},
                               headers={'If-Match':self.tag})

    def test_identity_preconditions_no_commands_or_full_ledger(self):
        then = NOW - timedelta(hours=2)
        self.open(history=[entry(then,'dispatched',run_id='e'*32),entry(then,'error',1,'secret')],
                  rows=[run(then,'e'*32,identity='f'*64),run(then,'a'*32)])
        self.runner.ledger._data['profiles'][self.identity] = dict(inventory={'secret':3}, reports=[
            dict(day=DAY.isoformat(),battles=3,rounds=1,sanity=18,sanity_known=True,extra='secret')])
        def before():
            return ({p:p.read_bytes() for p in self.root.rglob('*') if p.is_file()}, self.scheduler.history,
                    self.scheduler.config,self.runner.guard.start_token)
        frozen = before()
        with patch.object(self.runner.ledger,'snapshot',side_effect=AssertionError), \
                patch('app.api.read_completed_roster',side_effect=AssertionError):
            response = self.get()
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.headers['cache-control'],'no-store')
            self.assertEqual(self.get(identity='').status_code,409)
            self.assertEqual(self.get(identity='f'*64).status_code,409)
            self.assertEqual(self.client.get(URL,params={'profile_name':'daily'}).status_code,412)
            self.tag = 'old'
            self.assertEqual(self.get().status_code,412)
        self.assertEqual(frozen,before())
        self.runner.run.assert_not_called()
        self.runner.preview.assert_not_called()
        self.assertNotRegex(response.text,'secret|inventory|run_id|e{32}|f{64}|message|started_at|command')
        result = response.json()
        self.assertEqual(result['runs']['total'],1)
        self.assertEqual(result['fight']['sanity'],18)
        only, = result['schedule']['rows']
        self.assertEqual(only['outcome'],'unconfirmed')

    def test_only_exact_run_and_origin_can_confirm_or_recover(self):
        entries, runs = [], []
        for i in range(8):
            at, token = NOW - timedelta(minutes=80-10*i), f'{i:032x}'
            row = run(at, token)
            entries.append(entry(at, 'dispatched', run_id=token))
            first = row['steps'][0]
            if i == 0:
                lost = dict(first,kind='Infrast',order=2,status='recovered',reason='login_expired')
                row['steps'].extend([lost,dict(first,attempt=2),dict(first,attempt=2,kind='Infrast',order=2)])
            if i == 1:
                row.update(status='failed',reason='task_error',steps=[dict(first,status='failed',reason='login_expired')])
            if i == 2:
                row.update(simulated=True,status='unconfirmed',reason='simulated',steps=[])
            if i == 3:
                row.update(source='manual',schedule=None)
            if i == 4:
                row['schedule']['slot'] = 2
            if i == 5:
                row['schedule']['time'] = host(at + timedelta(minutes=1))[11:]
            if i == 6:
                row['started_at'] = (at + timedelta(days=1)).isoformat()
            if i == 7:
                entries.append(entry(at,'dispatched',1,run_id=token))
            runs.append(row)
        self.open(rows=runs,history=entries)
        result = self.get().json()
        rows = result['schedule']['rows']
        self.assertEqual([r['outcome'] for r in rows],['completed','failed','simulated']+['unconfirmed']*6)
        self.assertTrue(rows[0]['recovered'])
        self.assertEqual(rows[1]['cause'],'login_expired')
        self.assertEqual(result['causes'],{'login_expired':1})
        self.assertEqual(result['runs']['login_recovered'],1)

    def test_no_minute_claim_after_observed_gap_is_not_an_expired_single(self):
        due = NOW - timedelta(minutes=10)
        self.open(slots=[slot(due),slot(due + timedelta(hours=1)),slot(due + timedelta(hours=1))])
        def statuses():
            return [r['dispatch'] for r in self.get().json()['schedule']['rows']]
        self.assertEqual(statuses(),['unverified','upcoming','overlap'])
        tick = lambda n: self.scheduler._tick(datetime.fromisoformat(host(due + timedelta(minutes=n))))
        tick(-1); tick(1)
        self.assertEqual(statuses(),['unclaimed','upcoming','overlap'])
        self.assertEqual(self.get().json()['schedule']['next']['slot'],2)
        self.assertEqual(self.scheduler.history,[])
        self.assertEqual(self.scheduler._runtime.fired,{})
        tick(-2)
        self.assertEqual(statuses()[0],'unverified')
        tick(2); self.scheduler.update_config(self.scheduler.config)
        self.assertEqual(statuses()[0],'unverified')
        tick(-1); tick(2); self.scheduler.load_config()
        self.assertEqual(statuses()[0],'unverified')
        self.runner.run.assert_not_called()

    def test_clock_conflicts_do_not_count_as_success_in_overview_or_digest(self):
        at = NOW - timedelta(minutes=5)
        rows = [run(at, f'{i:032x}') for i in range(7)]
        rows[1]['ended_at'] = (NOW + timedelta(seconds=1)).isoformat()
        rows[2]['ended_at'] = (at - timedelta(seconds=1)).isoformat()
        rows[3]['steps'][0].update(kind='Infrast', ended_at=NOW.isoformat())  # after the recorded end
        rows[4]['steps'][0].update(kind='Infrast', started_at=(at - timedelta(seconds=1)).isoformat())
        rows[5] = run(at - timedelta(days=1), rows[5]['id'])  # wrong server game day
        rows[6] = run(NOW + timedelta(minutes=1), rows[6]['id'], status='unconfirmed', simulated=True, steps=[])
        self.open(rows=rows, history=[entry(at, 'dispatched', run_id=rows[3]['id'])])
        original = self.runner.reports.snapshot(self.identity)
        data = self.get().json()
        self.assertEqual(data['runs']['completed'], 1)
        self.assertEqual(data['runs']['total'], 1)
        self.assertEqual(data['runs']['clock_conflicts'], 5)
        self.assertEqual(data['infrast']['completed'], 0)
        self.assertEqual(data['schedule']['rows'][0]['outcome'], 'unconfirmed')
        self.assertIn('已完成 1/1', daily_text(data))
        self.assertIn('时间待核 5 轮', daily_text(data))
        self.assertEqual(original, self.runner.reports.snapshot(self.identity))
        self.runner.run.assert_not_called()

    def test_future_or_current_minute_expiry_never_confirms_a_miss(self):
        self.now.return_value = NOW + timedelta(seconds=59)
        self.open(history=[entry(NOW + timedelta(minutes=i), 'expired', i+1) for i in (-1, 0, 1)])
        self.assertEqual([r['dispatch'] for r in self.get().json()['schedule']['rows']], ['expired','clock','clock'])
        self.runner.run.assert_not_called()

    def test_cross_day_start_and_finish_still_confirm_the_previous_dispatch(self):
        start, _ = game_window('Official', DAY)
        due, begin = start - timedelta(minutes=1), start + timedelta(minutes=1)
        row = run(begin, 'e'*32, ended_at=(start + timedelta(minutes=3)).isoformat())
        row['schedule']['time'] = host(due)[11:]
        self.open(history=[entry(due, 'dispatched', run_id=row['id'])], rows=[row])
        then = self.get(previous=True).json()
        self.assertEqual(then['schedule']['rows'][0]['outcome'], 'completed')
        self.assertEqual(then['runs']['total'], 0)
        self.assertEqual(self.get().json()['runs']['completed'], 1)
        self.runner.run.assert_not_called()

    def test_claim_for_another_profile_never_promotes_or_becomes_a_miss(self):
        due = NOW - timedelta(minutes=12)
        self.open(slots=[slot(due)],history=[entry(due,'dispatched',name='secret',run_id='a'*32)],
                  rows=[run(due,'a'*32)])
        only, = self.get().json()['schedule']['rows']
        self.assertEqual(only['dispatch'],'occupied')
        self.assertIsNone(only['outcome'])

    def test_expired_once_only_after_durable_disable_and_never_auto_run(self):
        due = NOW - timedelta(minutes=10)
        self.open(slots=[slot(due,once=True,once_at=host(due))])
        def status():
            only, = self.get().json()['schedule']['rows']
            return only['dispatch']
        self.assertEqual(status(),'unverified')
        with patch.object(self.scheduler,'_save_config',side_effect=OSError('secret')):
            with self.assertRaises(OSError):
                self.scheduler._tick(datetime.fromisoformat(host(NOW)))
        self.assertEqual(status(),'unverified')
        self.assertTrue(self.scheduler.config.slots[0].enabled)
        self.scheduler._tick(datetime.fromisoformat(host(NOW)))
        self.assertEqual(status(),'expired')
        self.scheduler.load_config()
        self.assertFalse(self.scheduler.config.slots[0].enabled)
        self.assertEqual(status(),'expired')
        self.assertEqual(self.scheduler._runtime.fired,{})
        self.runner.run.assert_not_called()

    def test_history_eviction_and_oversize_do_not_synthesize_a_result(self):
        then = NOW - timedelta(minutes=80)
        earlier = [entry(NOW - timedelta(minutes=i),'busy',i,name='other') for i in range(50)]
        self.open(slots=[slot(then)],history=[*earlier,entry(then,'dispatched',run_id='e'*32)],rows=[run(then,'e'*32)])
        only, = self.get().json()['schedule']['rows']
        self.assertEqual(only['dispatch'],'occupied')
        self.assertIsNone(only['outcome'])
        config = self.scheduler.config
        config.slots *= 129
        self.scheduler.update_config(config)
        plan = self.get().json()['schedule']
        self.assertTrue(plan['truncated'])
        self.assertIsNone(plan['next'])

    def test_server_reset_excludes_end_minute_and_yesterday_never_invents_plans(self):
        first, end = game_window('Official',DAY)
        self.assertEqual(first,datetime(2026,12,27,20,tzinfo=timezone.utc))
        self.assertEqual(game_window('YoStarEN',DAY)[0],datetime(2026,12,28,11,tzinfo=timezone.utc))
        self.assertEqual(game_window('YoStarJP',DAY)[0],first-timedelta(hours=1))
        self.open(slots=[slot(NOW)],history=[entry(first-timedelta(minutes=1),'expired'),
                  entry(first,'conflict'),entry(end,'launch_failed'),entry(NOW-timedelta(minutes=10),'pending')])
        data = self.get().json()
        self.assertEqual([r['dispatch'] for r in data['schedule']['rows']],['conflict','interrupted','due'])
        previous = self.get(previous=True).json()
        self.assertEqual(previous['day'],'2026-12-27')
        self.assertEqual([r['dispatch'] for r in previous['schedule']['rows']],['expired'])
        self.assertIsNone(previous['schedule']['next'])
        self.now.return_value = first-timedelta(microseconds=1)
        self.assertEqual(self.get().json()['day'],previous['day'])

    def test_damage_and_clock_ambiguity_do_not_turn_into_success(self):
        due = NOW - timedelta(minutes=10)
        self.open(history=[entry(due,'dispatched',run_id='e'*32)],rows=[run(due,'e'*32)])
        with patch('app.daily_schedule._host_offset',return_value=None):
            only, = self.get().json()['schedule']['rows']
            self.assertEqual(only['dispatch'],'clock')
            self.assertIsNone(only['outcome'])
        self.runner.reports.available = False
        self.runner.ledger._error = 'secret'
        self.scheduler._read_failed = True
        result = self.get().json()
        for key in ('schedule','runs','fight','recruit','infrast','causes'):
            self.assertIsNone(result[key])

    def test_watch_on_server_without_browser_stale_on_progress_and_foreign_reads(self):
        self.open()
        reports = self.runner.reports
        then = NOW-timedelta(minutes=5)
        reports._now = lambda: then
        reports.begin('a'*32,self.identity,DAY.isoformat(),[],source='manual',simulated=False)
        reports._active['steps'] = [dict(kind='CloseDown',order=1,attempt=1,reason='',status='running',
                                         started_at=then.isoformat(),ended_at=None)]
        for i in range(6):
            hint = self.progress.poll(then+timedelta(minutes=i))
        self.assertEqual(hint['quiet_seconds'],300)
        def read():
            return self.client.get('/api/execution/latest',params=dict(profile_name='daily',identity=self.identity),
                                   headers={'If-Match':self.tag}).json()['watch']
        self.assertEqual(read(),{k:v for k,v in hint.items() if k!='run_id'})
        self.assertIsNone(self.progress.hint('f'*64,NOW,reports.latest(self.identity),None))
        self.now.return_value = NOW+timedelta(minutes=3)
        self.assertIsNone(read())
        self.now.return_value = NOW
        reports._active['steps'][0]['attempt'] = 2
        self.assertIsNone(read())
        self.assertIsNone(self.progress.poll(NOW))
        reports.finish('Stopped',None)
        self.assertIsNone(self.progress.poll(NOW))
        self.runner.run.assert_not_called()
