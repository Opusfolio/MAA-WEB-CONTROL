"""Offline callback-thread replay: real adapter barrier, guard, ledger and history, no Core."""
import asyncio
import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from app.events import EventBus
from app.execution_ledger import ExecutionLedger
from app.login_recovery import ChainReceipt
from app.logs import MaaLogService
from app.maa_adapter import OfficialMaaAdapter
from app.models import AppendCall, EventRecord, Profile, SchedulerConfig, TaskDefinition, TimerSlot
from app.queue_preview import require_unattended_queue
from app.run_guard import RunGuard
from app.run_reports import read_run_history
from app.runner import MaaRunnerService
from app.scheduler import SchedulerService
from app.storage import ProfileStore


SLOT = dict(slot=1, time='02:05', mode='follow', once=False, force=False)
OK = [(10001, {}), (10002, {})]
ERROR = [(10001, {}), (10000, {})]


def process(task, *, action='ClickSelf', first='RecruitBegin', previous=''):
    return dict(subtask='ProcessTask', first=[first], pre_task=previous,
                details=dict(task=task, action=action, exec_times=1, result={'score': .997}))


def interruption(entry='RecruitBegin', name='OfflineConfirm', count=1):
    begin = process(entry, action='DoNothing', first=entry)
    hit = process(name, action='Stop', first=entry, previous=entry)
    return [(10001, {}), *([(20001, begin), (20002, begin), (20001, hit)] * count), (10000, {})]


def recruit():
    # Real callback shape: no SubTaskCompleted for a Stop. The wrapper checks
    # the home flag, retries the entrance, then ends in one TaskChainError.
    rows = [(10001, {}), (20001, dict(subtask='AutoRecruitTask', details={}))]
    for name in ['Recruit@OfflineConfirm', 'OfflineConfirm'] * 2:
        rows.extend(interruption(name=name)[1:-1])
        rows.append((20000, dict(subtask='ProcessTask', first=['RecruitFlag'], pre_task='', details={})))
    return rows + [(20000, dict(subtask='AutoRecruitTask', details={})), (10000, {})]


class FakeNative:
    def __init__(self, adapter):
        self.adapter = adapter
        self.calls, self.queue, self.batches = [], [], []
        self.scripts = {2: recruit()}
        self.no_drain = set()
        self.busy = False

    def append_task(self, kind, params):
        self.calls.append((kind, params))
        self.queue.append(len(self.calls))
        return len(self.calls)

    def start(self):
        ids, self.queue = self.queue, []
        self.batches.append([self.calls[i-1][0] for i in ids])
        for i in ids:
            chain = dict(taskchain=self.calls[i-1][0], taskid=i)
            for msg, fields in self.scripts.get(i, OK):
                self.adapter._handle_callback(msg, json.dumps({**chain, **fields}).encode())
        if i not in self.no_drain:
            self.adapter._handle_callback(3, {**chain, 'finished_tasks': ids})
        return True

    def stop(self):
        self.busy = False
        return True

    def running(self):
        return self.busy


class ScheduledLoginTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch('app.runner.resolve_maa_root', return_value=root))
        self.enterContext(patch('app.runner.recruit_tags', return_value=[]))
        self.events = EventBus()
        self.logs = MaaLogService(self.events)
        self.captures = []
        self.logs.set_thumbnail_callback(self.captures.append)
        self.adapter = OfficialMaaAdapter(root, root, python_dir=None, events=self.events,
                                          log_service=self.logs, poll_interval=.001)
        self.native = self.adapter._asst = FakeNative(self.adapter)
        self.connect = self.adapter._connect_with_retry = AsyncMock(return_value=True)
        self.ledger = ExecutionLedger(root/'ledger.json', self.events)
        self.notifications = AsyncMock()
        self.commands = Mock()
        self.runner = MaaRunnerService(self.adapter, self.events, self.logs, ledger=self.ledger,
                                       run_event_callback=self.notifications, command_runner=self.commands,
                                       guard=RunGuard(root/'guard.json'))
        self.post = self.runner._execute_post_action = AsyncMock()
        self.wake = TaskDefinition(id='private-wake', type='StartUp', params={
            'start_game_enabled': True, 'startup_retry_command_a': 'docker start redroid'})
        self.recruit = TaskDefinition(id='private-recruit', type='Recruit')
        self.award = TaskDefinition(id='private-award', type='Award')
        self.profile = Profile(name='private-profile', tasks=[self.wake, self.recruit, self.award])

    async def execute(self, schedule=SLOT, **kwargs):
        listeners = list(self.events._listeners)
        started = await self.runner.run(self.profile, schedule=schedule, **kwargs)
        status = await asyncio.wait_for(self.runner.wait_for_completion(), 5)
        self.assertEqual(self.events._listeners, listeners)
        self.assertEqual(status.run_id, started.run_id)
        self.assertFalse(self.runner.is_running())
        self.commands.assert_not_called()
        return status

    def history(self):
        data = self.runner.reports.path.read_bytes()
        self.assertNotIn(b'private', data)
        return read_run_history(data)[0]

    def kinds(self):
        return [kind for kind, _ in self.native.calls]

    async def test_0205_dispatch_does_not_rearm_or_reclaim_the_minute(self):
        root = self.ledger.path.parent
        profiles = ProfileStore(root/'profiles')
        profiles.save(self.profile)
        timer = TimerSlot(enabled=True, time='02:05', profile_name=self.profile.name, once=True, start_emulator=False)
        scheduler = SchedulerService(self.events, root/'schedule.json', self.runner.run,
            preflight=lambda p: require_unattended_queue(p, self.runner.preview(p)), guard=self.runner.guard,
            profile_store=profiles, include_run_origin=True)
        self.addAsyncCleanup(scheduler.stop)
        at = datetime(2026, 12, 28, 2, 5)
        with patch('app.scheduler.datetime') as clock, patch('app.scheduler.spawn_command') as spawn:
            clock.now.return_value = at
            scheduler.update_config(SchedulerConfig(enabled=True, slots=[timer]))
            scheduler._tick(at)
            await asyncio.gather(*scheduler._dispatches)
            status = await self.runner.wait_for_completion()
            scheduler._tick(at)
            self.assertFalse(scheduler._dispatches)
            spawn.assert_not_called()
        entry, = scheduler.history
        self.assertEqual(entry['status'], 'dispatched')
        self.assertFalse(scheduler.config.slots[0].enabled)
        self.assertEqual((status.state, status.run_id), ('Completed', entry['run_id']))
        self.assertEqual(self.history()['schedule'], {**SLOT, 'once':True})
        self.assertEqual(self.kinds(), ['StartUp','Recruit','StartUp','Recruit','Award'])
        self.commands.assert_not_called()

    async def test_four_stops_relogin_retry_then_each_unsubmitted_task_once(self):
        shift = TaskDefinition(id='private-base', type='Infrast', params={'mode': 10000, 'facility': ['Trade'],
            'inline_plan': {'plans': [{'rooms': {'trading': [{'skip': True}]}}, {'rooms': {'trading': [{}]}}]},
            'plan_mode': 'rotate'})
        self.profile.tasks[2:2] = [shift, TaskDefinition(id='f', type='Fight', params={'stage':'1-7','times':1}),
                                   TaskDefinition(id='m', type='Mall')]
        self.native.scripts[3] = [(10001, {}), (20001, process('OfflineConfirmImpl')), (10002, {})]
        self.native.scripts[4] = [(10001, {}), (20001, process('RecruitConfirm')), (10002, {})]
        original = self.profile.model_dump()
        status = await self.execute()
        self.assertEqual((status.state, status.last_error, status.review), ('Completed', None, None))
        self.assertEqual(self.profile.model_dump(), original)
        self.connect.assert_awaited_once()
        self.post.assert_awaited_once()
        self.assertEqual(self.captures, [])  # no delayed error thumbnail during login
        self.assertEqual([c.args[0] for c in self.notifications.await_args_list], ['start', 'complete'])
        kinds = ['StartUp', 'Recruit', 'StartUp', 'Recruit', 'Infrast', 'Fight', 'Mall', 'Award']
        self.assertEqual(self.native.batches, [[kind] for kind in kinds])
        self.assertEqual(self.native.calls[2][1], {'client_type':'Official', 'start_game_enabled':False})
        self.assertEqual(self.native.calls[1], self.native.calls[3])
        self.assertEqual(self.native.calls[4][1]['plan_index'], 0)
        ledger = self.ledger.snapshot(self.profile)
        self.assertEqual(list(ledger['infrast']['private-base'].values()), [1])
        self.assertEqual([(r['status'], r['events']) for r in ledger['recruit_receipts']],
                         [('completed', [{'kind':'confirm'}]), ('failed', [])])
        self.assertTrue(all(r['run_id'] == status.run_id for r in ledger['recruit_receipts']))
        row = self.history()
        self.assertEqual((row['id'], row['schedule'], row['status']), (status.run_id, SLOT, 'completed'))
        self.assertEqual([s['kind'] for s in row['steps']], kinds)
        self.assertEqual([s['attempt'] for s in row['steps']], [1, 1, 2, 2, 1, 1, 1, 1])
        self.assertEqual((row['steps'][1]['status'], row['steps'][1]['reason']), ('recovered', 'login_expired'))
        for change in ({'kind':'Mall'}, {'order':8}, {'attempt':3}, {'status':'failed'}):
            with patch.dict(row['steps'][3], change), self.assertRaises(ValueError):
                read_run_history(json.dumps({'version':1,'runs':[row]}).encode())
        with patch.dict(row['steps'][0], order=9), self.assertRaises(ValueError):
            read_run_history(json.dumps({'version':1,'runs':[row]}).encode())

    async def test_later_shift_retries_same_plan_not_completed_prefix(self):
        self.profile.tasks.insert(2, TaskDefinition(id='base', type='Infrast', params={
            'mode':10000, 'facility':['Trade'], 'plan_mode':'rotate',
            'inline_plan':{'plans':[{'rooms':{'trading':[{'skip':True}]}}, {'rooms':{'trading':[{}]}}]}}))
        self.native.scripts = {3: interruption('InfrastBegin')}
        self.assertEqual((await self.execute(schedule={**SLOT, 'mode':'snapshot', 'once':True})).state, 'Completed')
        self.assertEqual(self.kinds(), ['StartUp','Recruit','Infrast','StartUp','Infrast','Award'])
        self.assertEqual([p['plan_index'] for kind, p in self.native.calls if kind == 'Infrast'], [0, 0])
        self.assertEqual(list(self.ledger.snapshot(self.profile)['infrast']['base'].values()), [1])
        self.assertEqual(self.history()['status'], 'completed')

    async def test_initial_startup_retry_stays_before_later_recovery_in_history(self):
        self.profile.tasks[0].params = dict(startup_retry_times=2, startup_retry_wait_a_seconds=0,
                                            startup_retry_wait_b_seconds=0)
        self.native.scripts = {1: ERROR, 3: recruit()}
        self.assertEqual((await self.execute()).state, 'Completed')
        self.assertEqual(self.kinds(), ['StartUp', 'StartUp', 'Recruit', 'StartUp', 'Recruit', 'Award'])
        row = self.history()
        self.assertEqual([(s['kind'], s['attempt'], s['status']) for s in row['steps']], [
            ('StartUp', 1, 'failed'), ('StartUp', 2, 'completed'), ('Recruit', 1, 'recovered'),
            ('StartUp', 3, 'completed'), ('Recruit', 2, 'completed'), ('Award', 1, 'completed')])
        self.assertEqual(row['status'], 'partial')  # The unrelated original startup failure is not erased.

    async def test_reset_during_retry_does_not_dispatch_yesterdays_suffix(self):
        def when(_client, now):
            return date(2026, 12, 28 if len(self.native.batches) < 4 else 29)
        with patch('app.runner.game_day', side_effect=when), patch('app.login_recovery.game_day', side_effect=when):
            self.assertEqual((await self.execute()).state, 'Failed')
        self.assertEqual(self.kinds(), ['StartUp', 'Recruit'] * 2)
        self.assertEqual(self.history()['steps'][1]['status'], 'recovered')
        self.assertEqual(self.history()['steps'][-1]['status'], 'not_run')
        self.post.assert_not_awaited()

    async def test_stop_and_native_success_is_not_a_retry_or_a_successful_rotation(self):
        self.profile.tasks[1] = TaskDefinition(id='base', type='Infrast', params={
            'mode':10000, 'facility':['Trade'], 'plan_mode':'rotate',
            'inline_plan':{'plans':[{'rooms':{'trading':[{'skip':True}]}}, {'rooms':{'trading':[{}]}}]}})
        self.native.scripts[2] = interruption('InfrastBegin')[:-1] + [(10002, {})]
        self.assertEqual((await self.execute()).state, 'Failed')
        self.assertEqual(self.kinds(), ['StartUp', 'Infrast'])
        self.assertNotIn('infrast', self.ledger.snapshot(self.profile))
        self.assertEqual(self.history()['steps'][1]['status'], 'unconfirmed')
        self.post.assert_not_awaited()

    async def test_once_per_run_not_once_per_chain(self):
        self.native.scripts[5] = interruption('AwardBegin')
        self.profile.tasks.append(TaskDefinition(id='last', type='Mall'))
        status = await self.execute()
        self.assertEqual(status.state, 'Failed')
        self.assertEqual(self.kinds(), ['StartUp', 'Recruit', 'StartUp', 'Recruit', 'Award'])
        self.assertIn('再次', status.last_error)
        self.assertEqual(self.history()['steps'][-1]['status'], 'not_run')
        self.post.assert_not_awaited()

    async def test_wake_failure_does_not_start_retry_or_use_host_command(self):
        self.native.scripts[3] = ERROR
        self.assertEqual((await self.execute()).state, 'Failed')
        self.assertEqual(self.kinds(), ['StartUp', 'Recruit', 'StartUp'])
        self.post.assert_not_awaited()
        self.assertEqual(self.history()['steps'][1]['status'], 'failed')

    async def test_first_task_fails_again_no_second_repair(self):
        self.native.scripts[4] = recruit()
        self.assertEqual((await self.execute()).state, 'Failed')
        self.assertEqual(self.kinds(), ['StartUp', 'Recruit'] * 2)
        self.assertEqual(self.history()['status'], 'failed')
        self.assertEqual(self.history()['steps'][3]['reason'], 'login_expired')
        self.post.assert_not_awaited()

    async def test_retry_failure_without_offline_no_suffix_or_post_action(self):
        self.native.scripts[4] = ERROR
        self.assertEqual((await self.execute()).state, 'Failed')
        self.assertEqual(self.kinds(), ['StartUp', 'Recruit'] * 2)
        self.assertEqual(self.history()['steps'][3]['reason'], 'task_error')
        self.assertEqual(len(self.captures), 1)  # normal error thumbnails work again
        self.post.assert_not_awaited()

    async def test_recruit_confirm_before_later_retries_never_replayed(self):
        self.native.scripts[2].insert(2, (20001, process('RecruitConfirm')))
        self.assertEqual((await self.execute()).state, 'Failed')
        self.assertEqual(self.kinds(), ['StartUp', 'Recruit'])
        self.post.assert_not_awaited()

    async def test_fight_with_start_signal_is_not_replayed_or_treated_as_settled(self):
        self.profile.tasks[1] = TaskDefinition(id='fight', type='Fight', params={'stage':'1-7', 'times':1})
        self.native.scripts[2] = interruption('StageBegin')
        self.native.scripts[2].insert(1, (20001, process('StartButton2', first='FightBegin')))
        self.assertEqual((await self.execute()).state, 'Failed')
        self.assertEqual(self.kinds(), ['StartUp', 'Fight'])
        self.assertFalse(self.ledger.earlier_fights_confirmed)

    async def test_other_daily_entrances_use_the_bound_call_and_one_new_wake_per_run(self):
        for kind, entry, params in [('Fight', 'StageBegin', {'stage':'1-7','times':1}),
                                    ('Mall', 'MallBegin', {'visit_friends':False, 'credit_fight':False}),
                                    ('Award', 'AwardBegin', {'daily':True})]:
            with self.subTest(kind=kind):
                prior = len(self.native.calls)
                self.profile.tasks = [self.wake, TaskDefinition(id='item', type=kind, params=params), self.recruit]
                self.native.scripts[prior + 2] = interruption(entry, name=kind + '@OfflineConfirm')
                self.assertEqual((await self.execute()).state, 'Completed')
                self.assertEqual(self.kinds()[prior:], ['StartUp', kind, 'StartUp', kind, 'Recruit'])
                self.assertEqual(self.native.calls[prior+1], self.native.calls[prior+3])
                self.assertEqual(self.history()['steps'][1]['status'], 'recovered')
                if kind == 'Fight':
                    self.assertFalse(self.ledger.earlier_fights_confirmed)
                    self.assertFalse(self.ledger.snapshot(self.profile).get('reports'))

    async def test_no_wake_for_manual_or_remote_entry(self):
        for kwargs in ({}, {'remote':True}):
            self.native.scripts[len(self.native.calls)+2] = recruit()
            await self.execute(schedule=None, **kwargs)
            self.assertEqual(self.native.batches[-1], ['StartUp', 'Recruit', 'Award'])
        self.assertEqual(self.kinds().count('StartUp'), 2)

    async def test_does_not_insert_unrequested_wake_or_repeat_switch(self):
        self.wake.params['account_name'] = 'private-account'
        await self.execute()
        self.assertEqual(self.kinds().count('StartUp'), 1)
        self.profile.tasks.pop(0)
        self.native.scripts[len(self.native.calls)+1] = recruit()
        await self.execute()
        self.assertEqual(self.kinds().count('StartUp'), 1)

    async def test_no_retry_on_ordinary_failure_and_preserve_final_mixed_batch(self):
        self.native.scripts[2] = ERROR
        status = await self.execute()
        self.assertEqual(status.state, 'Completed')
        self.assertEqual(self.kinds(), ['StartUp', 'Recruit', 'Award'])
        self.assertEqual(self.history()['status'], 'partial')
        self.assertEqual(self.notifications.await_args.args[0], 'completed_with_errors')

    async def test_day_change_blocks_recovery(self):
        with patch('app.login_recovery.game_day', return_value=date(2000, 1, 1)):
            status = await self.execute()
        self.assertIn('换日', status.last_error)
        self.assertEqual(self.kinds(), ['StartUp', 'Recruit'])

    async def test_failed_or_cross_chain_initial_login_does_not_authorize_relogin(self):
        for wake in [ERROR, [(10001, {}), (10002, {'taskchain':'Award'})], [(10002, {})]]:
            i = len(self.native.calls) + 1
            self.native.scripts.update({i:wake, i+1:recruit()})
            self.assertEqual((await self.execute()).state, 'Failed')
            self.assertEqual(self.kinds()[i-1:], ['StartUp','Recruit'])
        self.post.assert_not_awaited()

    async def test_relogin_timeout_protects_next_run(self):
        self.native.no_drain.add(3)
        self.native.scripts[3] = [(10001, {})]
        with patch('app.runner.LOGIN_RECOVERY_TIMEOUT_SECONDS', .1):
            status = await self.execute()
        self.assertEqual(status.review['reason'], 'timeout')
        self.assertEqual(self.kinds(), ['StartUp', 'Recruit', 'StartUp'])
        self.post.assert_not_awaited()

    async def test_stale_target_after_login_stops_before_retry(self):
        def changed_target(event):
            if (event.type == 'maa.callback' and event.detail['message'] == 3
                    and event.detail['details']['finished_tasks'] == [3]):
                self.adapter.connection_target = None
        self.events.add_listener(changed_target)
        self.assertEqual((await self.execute()).state, 'Failed')
        self.assertEqual(self.kinds(), ['StartUp', 'Recruit', 'StartUp'])
        self.post.assert_not_awaited()

    async def test_ledger_write_failure_blocks_relogin(self):
        with patch.object(self.ledger, '_save', side_effect=OSError('private')):
            status = await self.execute()
        self.assertEqual(status.review['reason'], 'unknown')
        self.assertEqual(self.kinds(), ['StartUp','Recruit'])
        self.post.assert_not_awaited()

    async def test_missing_login_start_never_accepts_a_lone_completed(self):
        self.native.scripts[3] = [(10002, {})]
        status = await self.execute()
        self.assertEqual(status.review['reason'], 'missing_receipt')
        self.assertEqual(self.kinds(), ['StartUp', 'Recruit', 'StartUp'])
        self.post.assert_not_awaited()

    async def test_no_drain_or_idle_no_login(self):
        self.native.no_drain.add(2)
        with patch('app.maa_adapter.CALLBACK_DRAIN_TIMEOUT_SECONDS', .05):
            status = await self.execute()
        self.assertEqual(status.review['reason'], 'missing_receipt')
        self.assertEqual(self.kinds(), ['StartUp', 'Recruit'])

    async def test_user_stop_during_relogin_keeps_one_owner_and_cancels_suffix(self):
        entered = asyncio.Event()
        self.native.no_drain.add(3)
        self.native.scripts[3] = [(10001, {})]
        def observe(event):
            if (event.type == 'maa.callback' and event.detail['message'] == 10001
                    and event.detail['details'].get('taskid') == 3):
                entered.set()
        self.events.add_listener(observe)
        task = asyncio.create_task(self.execute())
        await asyncio.wait_for(entered.wait(), 2)
        with self.assertRaises(RuntimeError):
            await self.runner.run(self.profile, schedule=SLOT)
        await self.runner.stop()
        self.assertEqual((await task).state, 'Stopped')
        self.assertEqual(self.kinds(), ['StartUp', 'Recruit', 'StartUp'])
        self.post.assert_not_awaited()

    async def test_disconnect_cannot_become_a_login_retry(self):
        self.native.scripts[2].insert(-1, (2, {'what': 'Disconnect'}))
        self.assertEqual((await self.execute()).review['reason'], 'disconnected')
        self.assertEqual(self.kinds(), ['StartUp', 'Recruit'])


class EntryEvidenceTest(unittest.TestCase):
    def proof(self, rows, kind='Recruit', params=None, *, done=True):
        receipt = ChainReceipt()
        receipt.bind(7, AppendCall(task_id='k', type=kind, params=params or {}))
        for msg, fields in [*rows, *([(3, {'finished_tasks':[7]})] if done else [])]:
            outer = dict({'taskchain':kind,'taskid':7}, **fields)
            receipt.observe(EventRecord.now('maa.callback', '', detail={'message':msg, 'details':outer}))
        return receipt.replayable

    def test_allow_only_first_navigation_with_no_other_progress(self):
        for kind, entry, params in [('Recruit', 'RecruitBegin', {}), ('Infrast','InfrastBegin',{}),
                                    ('Fight','StageBegin',{'stage':'1-7'}), ('Mall','VisitBegin',{}),
                                    ('Mall','MallBegin',{'visit_friends':False}), ('Award','AwardBegin',{}),
                                    ('Award','MailBegin',{'award':False,'mail':True})]:
            rows = interruption(entry)
            self.assertTrue(self.proof(rows, kind, params))
            for n in (1, len(rows)-1):
                for msg, info in [(20001, process('RecruitRefresh')), (20002, process('VisitLimited')),
                                  (20003, {'what':'EnterFacility'}), (20003, {'what':'StageDrops'}),
                                  (20003, {'what':'RecruitResult'}), (20001, process('Unknown'))]:
                    self.assertFalse(self.proof([*rows[:n], (msg, info), *rows[n:]], kind, params))
        self.assertFalse(self.proof(interruption('StageBegin'), 'Fight'))
        self.assertFalse(self.proof(interruption('MallBegin'), 'Mall'))
        self.assertFalse(self.proof(interruption('MailBegin'), 'Award'))
        self.assertFalse(self.proof(interruption('InfrastBegin', count=2), 'Infrast'))

    def test_reject_incomplete_cross_chain_conflicting_and_non_stop_receipts(self):
        rows = interruption()
        self.assertTrue(self.proof(recruit()))
        wrapped = recruit()
        self.assertFalse(self.proof(wrapped[:-2] + wrapped[-1:]))
        self.assertFalse(self.proof(wrapped[:-2] + wrapped[-3:]))
        self.assertFalse(self.proof(rows, done=False))
        for i in range(len(rows)):
            self.assertFalse(self.proof(rows[:i] + rows[i+1:]))
            self.assertFalse(self.proof(rows[:i] + [rows[i]] + rows[i:]))
        for key, bad in [('taskid', True), ('taskid', 8), ('taskchain', 'StartUp'), ('what','OfflineConfirm'),
                         ('subtask','Other'), ('first',['RecruitConfirm']), ('pre_task','RecruitRefresh')]:
            with patch.dict(rows[-2][1], {key:bad}):
                self.assertFalse(self.proof(rows))
        for name in ('OfflineConfirmImpl','OfflineConfirmAfterBattle','Other@OfflineConfirm','xOfflineConfirm'):
            self.assertFalse(self.proof(interruption(name=name)))
        with patch.dict(rows[-2][1]['details'], action='ClickSelf'):
            self.assertFalse(self.proof(rows))
        with patch.dict(rows[-2][1]['details'], error='unknown'):
            self.assertFalse(self.proof(rows))
        for bad in (True, 0, 2, '1'):
            with patch.dict(rows[-2][1]['details'], exec_times=bad):
                self.assertFalse(self.proof(rows))
        for bad in ([7, 8], [True], [8], None):
            self.assertFalse(self.proof(rows + [(3, {'finished_tasks': bad})], done=False))
        self.assertFalse(self.proof(rows + [(3, {'finished_tasks':[7], 'taskid':1})], done=False))
        self.assertFalse(self.proof(rows[:-1] + [(20002, rows[-2][1]), rows[-1]]))
        for terminal in [(10002, {}), (10004, {}), (10000, {'details':{'error':'OpenCV'}})]:
            self.assertFalse(self.proof(rows[:-1] + [terminal]))

    def test_fight_navigation_after_stop_must_be_read_only_and_fail_before_combat(self):
        def miss(name):
            return 20000, dict(subtask='ProcessTask', first=[name], pre_task='', details={})

        def route(name):
            info = process(name, action='DoNothing', first=name)
            info['details']['algorithm'] = 'JustReturn'
            return 20001, info

        def proved(tail):
            return self.proof([*interruption('StageBegin')[:-1], *tail, (10000, {})], 'Fight', {'stage':'1-7'})

        nav = dict(subtask='StageNavigationTask', details={})
        tail = [(20001, nav), miss('LastBattleStageName'), route('1-7'), route('Episode1'),
                miss('ToChapterNew@StageTheme'), miss('Episode1'), miss('1-7'), (20000, nav)]
        self.assertTrue(proved(tail))
        self.assertFalse(proved(tail[:-1]))
        self.assertFalse(proved(tail[:-1] + [(20002, nav)]))
        for bad in (miss('FightBegin'), route('1-8'), (20001, process('StartButton2')),
                    (20003, {'what':'FightTimes'}), (20003, {'what':'UseMedicine'})):
            self.assertFalse(proved(tail[:-1] + [bad, tail[-1]]))
