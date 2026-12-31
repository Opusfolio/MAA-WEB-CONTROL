"""Offline callback-thread replay: real adapter barrier, guard, ledger and history, no Core."""
import asyncio
import json
import tempfile
import unittest
from datetime import date, datetime
from io import BytesIO
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from PIL import Image

from app.events import EventBus
from app.execution_ledger import ExecutionLedger
from app.login_recovery import ChainReceipt
from app.logs import MaaLogService
from app.maa_adapter import OfficialMaaAdapter
from app.models import AppendCall, EventRecord, PostAction, Profile, SchedulerConfig, TaskDefinition, TimerSlot
from app.queue_preview import require_unattended_queue
from app.run_guard import ReviewRequired, RunGuard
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


def delayed(entry, route, *, loading=0, terminal=10002):
    # AbstractTask shortens details.task, but pre_task still contains the full
    # previous node. The 18:05 trace had 11 waits before the *first* dialog.
    rows = interruption(entry)[:3]
    previous = entry
    for node, action, count in [
            (route + '@Open', 'ClickSelf', 1), (route + '@Entry', 'ClickSelf', 1),
            *([('Infrast@MainThemes', 'DoNothing', 1)] if loading else []),
            *(('InfrastBegin@InfrastLoading', 'DoNothing', n+1) for n in range(loading))]:
        info = process(node.split('@')[-1], first=entry, previous=previous, action=action)
        info['details']['exec_times'] = count
        rows.extend([(20001, info), (20002, info)])
        previous = node
    rows.append((20001, process('OfflineConfirm', action='Stop', first=entry, previous=previous)))
    return rows if terminal is None else [*rows, (terminal, {})]


BASE_ROUTE = 'Infrast@MainThemes@QuickSwitch@ToInfrast'
RECRUIT_ROUTE = 'RecruitBegin@QuickSwitch@ToRecruit'


def recruit():
    # Real callback shape: no SubTaskCompleted for a Stop. The wrapper checks
    # the home flag, retries the entrance, then ends in one TaskChainError.
    rows = [(10001, {}), (20001, dict(subtask='AutoRecruitTask', details={}))]
    for name in ['Recruit@OfflineConfirm', 'OfflineConfirm'] * 2:
        rows.extend(interruption(name=name)[1:-1])
        rows.append((20000, dict(subtask='ProcessTask', first=['RecruitFlag'], pre_task='', details={})))
    return rows + [(20000, dict(subtask='AutoRecruitTask', details={})), (10000, {})]


def title_miss(entry='RecruitBegin', parent='Recruit', tile='Recruit', clicks=2):
    """19:32: two homepage tile clicks, then four misses. No OfflineConfirm."""
    rows = [(10001, {})]
    wrapper = dict(subtask='AutoRecruitTask', details={})
    def pair(first, prev, task, action='DoNothing', count=1, algorithm='JustReturn'):
        body = process(task, first=first, previous=prev, action=action)
        body['details'].update(exec_times=count, algorithm=algorithm)
        return [(20001, body), (20002, body)]
    def miss(prev):
        return (20000, dict(subtask='ProcessTask', first=[entry], pre_task=prev, details={}))
    if entry == 'RecruitBegin':
        rows.append((20001, wrapper))
    rows += pair(entry, '', entry)
    outer, end = pair(entry, entry, parent, algorithm='MatchTemplate')
    rows.append(outer)
    child, target = tile + '-Entry', tile + 'Default'
    rows += pair(child, '', child)
    for n in range(clicks):
        rows += pair(child, target if n else child, target, 'ClickSelf', n + 1, 'MatchTemplate')
    rows += [pair(child, target, 'Stop', 'Stop')[0], end]
    if entry == 'RecruitBegin':
        rows += pair(entry, parent, entry, count=2) + [miss(parent)]
        for _ in range(3):
            rows += pair(entry, '', entry) + [miss('')]
        rows.append((20000, wrapper))
    else:
        rows.append(miss(entry))
    return [*rows, (10000, {})]


class FakeNative:
    def __init__(self, adapter):
        self.adapter = adapter
        self.calls, self.queue, self.batches = [], [], []
        self.scripts = {2: recruit()}
        self.no_drain = set()
        self.busy = False
        self.held = set()
        self.stops = []
        self.on_stop = [(10004, {})]

    def append_task(self, kind, params):
        self.calls.append((kind, params))
        self.queue.append(len(self.calls))
        return len(self.calls)

    def start(self):
        ids, self.queue = self.queue, []
        self.batches.append([self.calls[i-1][0] for i in ids])
        for i in ids:
            chain = dict(taskchain=self.calls[i-1][0], taskid=i)
            self.busy = i in self.held
            for msg, fields in self.scripts.get(i, OK):
                self.adapter._handle_callback(msg, json.dumps({**chain, **fields}).encode())
        if i not in self.no_drain and not self.busy:
            self.adapter._handle_callback(3, {**chain, 'finished_tasks': ids})
        return True

    def stop(self):
        if self.busy:
            key = len(self.calls)
            self.stops.append(key)
            for msg, fields in self.on_stop:
                self.adapter._handle_callback(msg, dict({'taskid':key, 'taskchain':self.calls[-1][0]}, **fields))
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

    async def _copilot_list(self, actions):
        items = [dict(id=i, filename='/private/job.json', is_raid=bool(i)) for i in range(2)]
        call = AppendCall(task_id='copilot-Copilot', type='Copilot', params={'copilot_list':items})
        self.native.scripts = {1: [(10001, {})] + actions + [(10002, {})]}
        listeners = self.events._listeners.copy()
        accepted = await self.runner.run_external(self.profile, call)
        result = await asyncio.wait_for(self.runner.wait_for_completion(), 5)
        self.assertEqual(self.events._listeners, listeners)
        self.assertEqual(result.run_id, accepted['run_id'])
        self.assertEqual(self.native.batches, [['Copilot']])
        self.assertNotIn('/private/', result.copilot_progress.model_dump_json())
        return result

    async def test_copilot_confirms_duplicate_files_by_position_and_battle(self):
        actions = []
        for i, star in enumerate(('StageDrops-Stars-3', 'StageDrops-Stars-Adverse')):
            actions.extend([(20003, dict(what='CopilotListLoadTaskFileSuccess', subtask='MultiCopilotTask',
                                         details=dict(id=i, file_name='/private/job.json'))),
                            (20001, process('BattleStartAll', action='DoNothing')),
                            (20001, process(star)), (20001, process(star))])
        result = await self._copilot_list(actions)
        self.assertEqual(result.state, 'Completed')
        self.assertEqual(result.copilot_progress.cleared, [1, 2])
        step = self.history()['steps'][0]
        self.assertEqual(step['status'], 'completed')
        self.assertEqual(step['copilot'], dict(total=2, cleared=[1, 2]))

    async def test_copilot_chain_end_without_second_clear_is_partial(self):
        def load(i):
            return 20003, dict(what='CopilotListLoadTaskFileSuccess', subtask='MultiCopilotTask', details={'id':i})
        begin = (20001, process('BattleStartAll', action='DoNothing'))
        star = (20001, process('StageDrops-Stars-3'))
        result = await self._copilot_list([load(0), begin, star, load(1), star, begin,
                                           (20001, process('StageDrops-Stars-2')), (20002, star[1])])
        self.assertEqual(result.state, 'Partial')
        self.assertEqual(result.copilot_progress.cleared, [1])
        self.assertIn('1/2', result.last_error)
        row = self.history()
        self.assertEqual(row['steps'][0]['reason'], 'missing_receipt')
        self.assertEqual(row['status'], 'partial')
        self.assertEqual(row['steps'][0]['copilot'], dict(total=2, cleared=[1]))

    async def test_copilot_history_rejects_paths_duplicates_invalid_counts_and_false_completions(self):
        await self._copilot_list([])
        row = self.history()
        step = row['steps'][0]
        self.assertEqual(step['copilot'], dict(total=2, cleared=[]))
        def reload():
            return read_run_history(json.dumps({'version':1,'runs':[row]}).encode())
        for change in ({'status':'completed','reason':''},{'kind':'Fight'},
                       *({'copilot':dict(total=2, cleared=items)} for items in ([1,1], [2,1], [0], [3], [True], ['1'])),
                       {'copilot':dict(total=65, cleared=[])},{'copilot':dict(total=True, cleared=[])},
                       {'copilot':dict(total=2, cleared=[], filename='private')}):
            with patch.dict(step, change), self.assertRaises(ValueError):
                reload()
        for change in ({'source':'tool'}, {'simulated':True}):
            with patch.dict(row, change), self.assertRaises(ValueError):
                reload()
        del step['copilot']
        self.assertNotIn('copilot', reload()[0]['steps'][0])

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

    async def test_1805_first_dialog_interrupts_one_chain_and_retries_the_same_shift(self):
        self.profile.tasks[2:] = [TaskDefinition(id='base', type='Infrast', params={
            'mode':10000, 'facility':['Trade'], 'plan_mode':'rotate',
            'inline_plan':{'plans':[{'rooms':{'trading':[{'skip':True}]}}, {'rooms':{'trading':[{}]}}]}}),
            TaskDefinition(id='f', type='Fight', params={'stage':'1-7','times':1})]
        self.native.scripts = {3: delayed('InfrastBegin', BASE_ROUTE, loading=11, terminal=None)}
        self.native.held.add(3)
        status = await self.execute(schedule={**SLOT, 'slot':5, 'time':'18:05'})
        self.assertEqual((status.state, status.review), ('Completed', None))
        self.assertEqual(self.native.stops, [3])
        self.assertEqual(self.kinds(), ['StartUp','Recruit','Infrast','StartUp','Infrast','Fight'])
        self.assertEqual([p['plan_index'] for k,p in self.native.calls if k == 'Infrast'], [0,0])
        self.assertEqual(list(self.ledger.snapshot(self.profile)['infrast']['base'].values()), [1])
        row = self.history()
        self.assertEqual(row['status'], 'completed')
        self.assertEqual((row['steps'][2]['status'], row['steps'][2]['reason']), ('recovered','login_expired'))
        self.post.assert_awaited_once()

    async def test_delayed_dialog_beats_native_success_in_each_daily_chain(self):
        for kind, entry, route, params in [
            ('Recruit', 'RecruitBegin', RECRUIT_ROUTE, {}),
            ('Infrast', 'InfrastBegin', BASE_ROUTE, {'facility':['Trade']}),
            ('Fight', 'StageBegin', 'Fight@GoLastBattle@QuickSwitch@ToTerminal', {'stage':'1-7', 'times':1}),
            ('Mall', 'VisitBegin', 'VisitBegin@QuickSwitch@ToHome', {'visit_friends':True}),
            ('Mall', 'MallBegin', 'MallBegin@QuickSwitch@ToMall', {'visit_friends':False,'credit_fight':False}),
            ('Award', 'AwardBegin', 'AwardBegin@QuickSwitch@ToHome', {'daily':True}),
            ('Award', 'MailBegin', 'MailReturnToHome@QuickSwitch@ToHome', {'daily':False, 'mail':True})]:
            with self.subTest(entry=entry):
                prior = len(self.native.calls)
                self.profile.tasks = [self.wake, TaskDefinition(id='current', type=kind, params=params), self.recruit]
                self.native.scripts[prior + 2] = delayed(entry, route, loading=11 if kind == 'Infrast' else 0)
                state = await self.execute()
                self.assertEqual((state.state, state.review), ('Completed', None), state.last_error)
                self.assertEqual(self.kinds()[prior:], ['StartUp',kind,'StartUp',kind,'Recruit'])
                self.assertEqual(self.history()['steps'][1]['status'], 'recovered')
                self.assertEqual(self.native.stops, [])  # A natural drain must not stop the next batch.

    async def test_interruption_needs_real_matching_stop_or_exact_natural_drain(self):
        self.native.held.add(2)
        self.native.scripts[2] = delayed('RecruitBegin', RECRUIT_ROUTE, terminal=None)
        self.native.on_stop = [(10004, {'taskid':9})]
        with patch('app.maa_adapter.CALLBACK_DRAIN_TIMEOUT_SECONDS', .05):
            status = await self.execute()
        self.assertEqual(status.review['reason'], 'missing_receipt')
        self.assertEqual(self.kinds(), ['StartUp', 'Recruit'])
        self.post.assert_not_awaited()

    async def test_native_stop_not_requested_by_recovery_never_relogs(self):
        self.native.scripts[2] = delayed('RecruitBegin', RECRUIT_ROUTE, terminal=10004)
        self.assertEqual((await self.execute()).state, 'Stopped')
        self.assertEqual(self.kinds(), ['StartUp', 'Recruit'])
        self.post.assert_not_awaited()

    async def test_user_stop_while_internal_stop_is_draining_wins(self):
        self.native.held.add(2)
        self.native.scripts[2] = delayed('RecruitBegin', RECRUIT_ROUTE, terminal=None)
        self.native.on_stop = []  # Internal stop accepted, native terminal not yet delivered.
        loop, accepted = asyncio.get_running_loop(), asyncio.Event()
        original_stop = self.native.stop

        def stop():
            result = original_stop()
            loop.call_soon_threadsafe(accepted.set)
            return result

        self.native.stop = stop
        task = asyncio.create_task(self.execute())
        await asyncio.wait_for(accepted.wait(), 2)
        await self.runner.stop()
        self.assertEqual((await task).state, 'Stopped')
        self.assertEqual(self.kinds(), ['StartUp','Recruit'])
        self.post.assert_not_awaited()

    async def test_disconnect_during_internal_stop_protects_run(self):
        self.native.held.add(2)
        self.native.scripts[2] = delayed('RecruitBegin', RECRUIT_ROUTE, terminal=None)
        self.native.on_stop = [(2, {'what':'Disconnect'}), (10004, {})]
        self.assertEqual((await self.execute()).review['reason'], 'disconnected')
        self.assertEqual(self.kinds(), ['StartUp','Recruit'])
        self.post.assert_not_awaited()

    async def test_mismatched_chain_stop_is_not_a_receipt(self):
        self.native.held.add(2)
        self.native.scripts[2] = delayed('RecruitBegin', RECRUIT_ROUTE, terminal=None)
        self.native.on_stop = [(10004, {'taskchain':'Fight'})]
        self.assertEqual((await self.execute()).review['reason'], 'missing_receipt')
        self.assertEqual(self.kinds(), ['StartUp', 'Recruit'])
        self.post.assert_not_awaited()

    async def test_dialog_without_start_blocks_even_when_native_reports_success(self):
        self.native.scripts[2] = [interruption()[-2], (10002,{})]
        self.assertEqual((await self.execute()).review['reason'], 'missing_receipt')
        self.assertEqual(self.kinds(), ['StartUp','Recruit'])
        self.assertFalse(self.ledger.task_succeeded(self.recruit.id))
        self.assertEqual(self.history()['steps'][1]['status'], 'unconfirmed')
        self.post.assert_not_awaited()

    async def test_dialog_after_success_before_drain_never_commits_completed(self):
        self.native.scripts[2] = [*OK, interruption()[-2]]
        self.assertEqual((await self.execute()).review['reason'], 'missing_receipt')
        self.assertEqual(self.kinds(), ['StartUp','Recruit'])
        self.assertFalse(self.ledger.task_succeeded(self.recruit.id))
        self.assertEqual(self.ledger.snapshot(self.profile)['recruit_receipts'][0]['status'], 'failed')
        self.assertEqual(self.history()['steps'][1]['reason'], 'login_expired')
        self.post.assert_not_awaited()

    async def test_dialog_before_start_then_reordered_receipts_cannot_commit_success(self):
        self.native.scripts[2] = [interruption()[-2], *OK]
        self.assertEqual((await self.execute()).review['reason'], 'missing_receipt')
        self.assertFalse(self.ledger.task_succeeded(self.recruit.id))
        self.assertNotEqual(self.history()['steps'][1]['status'], 'completed')
        self.post.assert_not_awaited()

    async def test_natural_terminal_during_stop_must_still_drain(self):
        self.native.held.add(2)
        self.native.scripts[2] = delayed('RecruitBegin', RECRUIT_ROUTE, terminal=None)
        self.native.on_stop = [(10002, {}), (3, {'finished_tasks':[2]})]
        self.assertEqual((await self.execute()).state, 'Completed')
        self.assertEqual(self.native.stops, [2])
        self.assertEqual(self.kinds(), ['StartUp','Recruit','StartUp','Recruit','Award'])
        self.native.held.add(7)
        self.native.scripts[7] = self.native.scripts[2]
        self.native.on_stop = [(10002, {})]
        with patch('app.maa_adapter.CALLBACK_DRAIN_TIMEOUT_SECONDS', .05):
            self.assertEqual((await self.execute()).review['reason'], 'missing_receipt')
        self.assertEqual(self.kinds()[5:], ['StartUp','Recruit'])

    async def test_side_effect_arriving_while_stopping_is_retained_and_blocks_replay(self):
        self.native.held.add(2)
        self.native.scripts[2] = delayed('RecruitBegin', RECRUIT_ROUTE, terminal=None)
        self.native.on_stop = [(20001, process('RecruitConfirm')), (10004, {})]
        self.assertEqual((await self.execute()).state, 'Failed')
        self.assertEqual(self.native.stops, [2])
        self.assertEqual(self.kinds(), ['StartUp','Recruit'])
        row, = self.ledger.snapshot(self.profile)['recruit_receipts']
        self.assertEqual((row['status'], row['events']), ('stopped', [{'kind':'confirm'}]))
        self.post.assert_not_awaited()

    async def test_auto_recruit_interrupted_before_wrapper_closes_and_retry_also_drops(self):
        self.native.held.update([2, 4])
        self.native.scripts[2] = recruit()[:5]
        self.native.scripts[4] = delayed('RecruitBegin', RECRUIT_ROUTE, terminal=None)
        self.assertEqual((await self.execute()).state, 'Failed')
        self.assertEqual(self.native.stops, [2,4])
        self.assertEqual(self.kinds(), ['StartUp', 'Recruit']*2)
        self.assertEqual([s['reason'] for s in self.history()['steps'][1:4:2]], ['login_expired']*2)
        self.post.assert_not_awaited()

    async def test_monitor_non_daily_chain_without_authorizing_replay_or_publishing_a_scan(self):
        self.profile.tasks[1] = TaskDefinition(id='scan', type='UserDataUpdate', params={'trigger_interval':'Daily'})
        self.native.scripts[2] = [(10001, {}), (20003, {'what':'DepotInfo','details':{'done':True,'data':{'30011':3}}}),
                                  (20001, process('Depot@OfflineConfirm', first='DepotBegin', action='Stop')), (10002, {})]
        self.assertEqual((await self.execute()).state, 'Failed')
        self.assertEqual(self.kinds(), ['StartUp','Depot'])
        state = self.ledger.snapshot(self.profile)
        self.assertFalse(state['inventory']['trusted'])
        self.assertNotIn('userdata', state)
        self.assertEqual(self.history()['steps'][1]['reason'], 'login_expired')
        self.post.assert_not_awaited()

    async def test_inventory_inner_fight_is_watched_but_never_replays_an_old_deficit(self):
        self.profile.tasks[1] = TaskDefinition(id='stock', type='DepotMaintain', params={
            'update_depot':True, 'targets':[{'item_id':'30011', 'quantity':10, 'stage':'1-7'}]})
        self.native.scripts = {
            2: [(10001, {}), (20003, {'what':'DepotInfo','details':{'done':True,'data':{'30011':2}}}), (10002, {})],
            3: delayed('StageBegin','Fight@GoLastBattle@QuickSwitch@ToTerminal', terminal=None)}
        self.native.held.add(3)
        context = dict(items={}, known_stages={'1-7'}, open_stages={'1-7'}, activity_open=False, resource_open=False)
        with patch('app.runner.inventory_context', return_value=context):
            self.assertEqual((await self.execute()).state, 'Failed')
        self.assertEqual(self.native.stops, [3])
        self.assertEqual(self.kinds(), ['StartUp','Depot','Fight'])
        self.assertEqual(self.history()['steps'][2]['reason'], 'login_expired')
        self.post.assert_not_awaited()

    async def test_interrupted_before_battle_neither_adds_a_drop_nor_poisons_confirmed_retry(self):
        self.profile.tasks[1:2] = [TaskDefinition(id='scan', type='UserDataUpdate', params={'update_oper_box':False}),
                                   TaskDefinition(id='fight', type='Fight', params={'stage':'1-7','times':1})]
        self.native.scripts = {
            2: [(10001, {}), (20003, {'what':'DepotInfo','details':{'done':True,'data':{'30011':2}}}), (10002, {})],
            3: delayed('StageBegin','Fight@GoLastBattle@QuickSwitch@ToTerminal', terminal=None),
            5: [(10001, {}), (20003, {'what':'StageDrops', 'details':{'stage':{'stageCode':'1-7'},
                'drops':[{'itemId':'30011','quantity':1}], 'stats':[{'itemId':'30011','addQuantity':1}]}}), (10002, {})]}
        self.native.held.add(3)
        self.assertEqual((await self.execute()).state, 'Completed')
        self.assertEqual(self.kinds(), ['StartUp','Depot','Fight','StartUp','Fight','Award'])
        self.assertTrue(self.ledger.earlier_fights_confirmed)
        self.assertEqual(self.ledger.stock_reading(self.profile, '30011').count, 3)
        self.assertEqual(len(self.ledger.snapshot(self.profile)['reports']), 1)

    async def test_relogin_cannot_erase_an_earlier_unsettled_fight(self):
        self.profile.tasks[1:2] = [TaskDefinition(id=key, type='Fight', params={'stage':'1-7','times':1})
                                   for key in ('first', 'second')]
        settlement = {'stage':{'stageCode':'1-7'}, 'drops':[{'itemId':'30011','quantity':1}],
                      'stats':[{'itemId':'30011','addQuantity':1}]}
        self.native.scripts = {2:OK, 3:interruption('StageBegin'),
                               5:[(10001, {}), (20003, {'what':'StageDrops','details':settlement}), (10002, {})]}
        self.assertEqual((await self.execute()).state, 'Completed')
        self.assertFalse(self.ledger.earlier_fights_confirmed)

    async def test_stop_rejection_protects_handle_and_next_run(self):
        self.native.held.add(2)
        self.native.scripts[2] = delayed('RecruitBegin', RECRUIT_ROUTE, terminal=None)
        self.native.stop = Mock(return_value=False)
        status = await self.execute()
        self.assertEqual(status.review['reason'], 'stop_failed')
        self.assertTrue(self.adapter.restart_required)
        self.assertEqual(self.kinds(), ['StartUp', 'Recruit'])
        self.post.assert_not_awaited()

    async def test_submitted_action_vetoes_replay_even_if_core_later_says_completed(self):
        for kind, entry, action, params in [
            ('Recruit','RecruitBegin','RecruitConfirm',{}), ('Infrast','InfrastBegin','InfrastNotification',{'facility':['Trade']}),
            ('Fight','StageBegin','StartButton2',{'stage':'1-7','times':1}),
            ('Mall','VisitBegin','VisitLimited',{'visit_friends':True}), ('Award','AwardBegin','ReceiveAward',{})]:
            with self.subTest(kind=kind):
                prior = len(self.native.calls)
                self.profile.tasks = [self.wake, TaskDefinition(id='current', type=kind, params=params), self.award]
                action_info = process(action, first=entry, previous=entry)
                self.native.scripts[prior + 2] = [*interruption(entry)[:3], (20001, action_info), (20002, action_info),
                    (20001, process('OfflineConfirm', action='Stop', first=entry, previous=action)), (10002, {})]
                self.assertEqual((await self.execute()).state, 'Failed')
                self.assertEqual(self.kinds()[prior:], ['StartUp',kind])
                self.assertFalse(self.ledger.task_succeeded('current'))
                self.assertEqual(self.history()['steps'][1]['reason'], 'login_expired')
                self.assertEqual(self.history()['steps'][2]['status'], 'not_run')
                state = self.ledger.snapshot(self.profile)
                if kind == 'Recruit':
                    self.assertEqual(state['recruit_receipts'][0]['status'], 'failed')
                    self.assertEqual(state['recruit_receipts'][0]['events'], [{'kind':'confirm'}])
                if kind in ('Mall','Award'):
                    self.assertEqual(state['routine_receipts'][-1]['status'], 'failed')
                if kind == 'Mall':
                    self.assertTrue(any(flags.get('visit_friends') for flags in state['daily'].values()))
                messages = [e for e in self.adapter.callback_events if e.detail.get('details',{}).get('taskid') == prior+2]
                self.assertTrue(any(e.type == 'maa.callback' and e.detail['message'] == 10002 for e in messages))
                self.assertFalse(any(e.type == 'maa.task_chain.completed' for e in messages))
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

    async def test_post_battle_disconnect_ignores_false_success_preserves_costs_and_never_replays(self):
        self.profile.tasks[1] = TaskDefinition(id='fight', type='Fight', params={'stage':'1-7','times':1})
        hit = process('Fight@OfflineConfirmAfterBattle', action='Stop', first='FightBegin', previous='PRIVATE')
        hit["details"]["result"] = {"text":"PRIVATE"}
        self.native.scripts[2] = [(10001, {}), (20003, {'what':'UseMedicine','details':{'count':2}}),
            (20001, process('StoneConfirm', first='FightBegin')),
            (20003, {'what':'FightTimes','details':{'series':1,'sanity_cost':6}}),
            (20001, hit), (10002, {})]
        result = await self.execute()
        self.assertEqual(result.state, 'Failed')
        self.assertEqual(result.review['reason'], 'battle_offline')
        self.assertEqual(self.kinds(), ['StartUp','Fight'])
        self.post.assert_not_awaited()
        self.assertFalse(self.ledger.earlier_fights_confirmed)
        fight, = self.ledger.snapshot(self.profile)['reports']
        self.assertEqual((fight['medicine'], fight['stone'], fight['status']), (2,1,'failed'))
        self.assertTrue(fight['uncertain_rounds'])
        self.assertFalse(fight['sanity_known'])
        self.assertEqual((fight['battles'],fight['sanity'],fight['drops']), (0,0,{}))
        row = self.history()
        self.assertEqual((row['status'],row['reason']), ('review','battle_offline'))
        self.assertEqual((row['steps'][1]['status'], row['steps'][1]['reason']), ('unconfirmed','battle_offline'))
        self.assertNotIn('PRIVATE',repr((self.logs.cards(),self.events.recent(),self.adapter.callback_events)))
        self.assertIn('战斗后检测到掉线',str(self.logs.cards()))
        self.assertIsNone(self.adapter._thumbnail_epoch)
        self.assertEqual(RunGuard(self.ledger.path.parent/'guard.json').review(idle=True)['reason'],'battle_offline')

    def theme_flow(self, name, outcome):
        selected = process('SwitchThemeByNameSelectTheme', first='SwitchThemeByNameSelectTheme')
        selected['details']['result'] = {'text':name, 'extra':'private-ocr'}
        action = 'ClickSelf' if outcome == 'ConfirmTheme' else 'DoNothing'
        result = process('SwitchThemeByName'+outcome, action=action, first='SwitchThemeByNameLockedTheme')
        return [(10001,{}),(20001,selected),(20002,selected),(20001,result),(20002,result),(10002,{})]

    async def test_blackflow_failure_stop_cannot_finish_or_exit_game(self):
        from app.daily_schedule import run_cause
        from app.report_text import anomaly_text
        self.profile.tasks = [TaskDefinition(id='rogue',type='Roguelike',params={'theme':'BlackFlow'})]
        self.runner.set_post_action(PostAction(type='exit_game'))
        failed = dict(what='BlackFlowStrategyResult', details=dict(succeeded=False, next_action='stop_run',
                      outcome='planning_failed', termination_reason='/private/path', extra='private-data'))
        self.native.scripts = {1:[(10001,{}),(20003,failed),(10002,{})]}
        result = await self.execute(schedule=None)
        self.assertEqual(result.state, 'Failed', result.last_error)
        self.assertIn('策略失败并停止', result.last_error)
        self.assertFalse(self.adapter.task_completed(1))
        self.assertFalse(self.ledger.task_succeeded('rogue'))
        self.post.assert_not_awaited()
        row = self.history()
        self.assertEqual(run_cause(row),'blackflow_stopped')
        self.assertIn('策略失败并停止',anomaly_text(row,None))
        self.assertIn('策略失败并停止',str(self.logs.cards()))
        for text in ('/private/path', 'private-data'):
            self.assertNotIn(text,repr((self.logs.cards(), self.events.recent(), self.adapter.callback_events)))

    async def test_blackflow_restarts_and_stops_are_per_attempt_and_theme(self):
        self.profile.tasks = [TaskDefinition(id='r'+str(i), type='Roguelike', params={'theme':theme})
                              for i,theme in enumerate(('BlackFlow','Mizuki','BlackFlow'))]
        self.runner.set_post_action(PostAction(type='stop_redroid'))
        restart = dict(what='BlackFlowStrategyResult',details=dict(succeeded=False,next_action='restart_current_run'))
        success = dict(what='BlackFlowStrategyResult',details=dict(succeeded=True,next_action='stop_run'))
        failed = dict(what='BlackFlowStartRun',details=dict(status='reward_unrecognized'))
        self.native.scripts = {1:[(10001,{}),(20003,restart),(20003,success),(10002,{})],
                               2:[(10001,{}),(20003,failed),(10002,{})],
                               3:[(10001,{}),(20003,failed),(10002,{})]}
        result = await self.execute(schedule=None)
        self.assertEqual(result.state, 'Partial', result.last_error)
        self.assertEqual([(s['status'],s['reason']) for s in self.history()['steps']],
                         [('completed',''),('completed',''),('failed','blackflow_reward')])
        self.assertTrue(self.ledger.task_succeeded('r0'))
        self.assertTrue(self.ledger.task_succeeded('r1'))
        self.assertFalse(self.ledger.task_succeeded('r2'))
        self.assertIn('策略要求重开本局',str(self.logs.cards()))
        self.post.assert_not_awaited()

    async def test_locked_theme_with_successful_cleanup_cannot_finish_or_exit_game(self):
        from app.daily_schedule import run_cause
        from app.report_text import anomaly_text
        self.profile.tasks = [TaskDefinition(id='theme',type='SwitchTheme',params={'themes':['夜间','银凇']})]
        self.runner.set_post_action(PostAction(type='exit_game'))
        self.native.scripts = {1:self.theme_flow('银凇','LockedTheme')}
        result = await self.execute(schedule=None)
        self.assertEqual(result.state, 'Failed', result.last_error)
        self.assertIn('尚未解锁', result.last_error)
        self.assertFalse(self.adapter.task_completed(1))
        self.assertFalse(self.ledger.task_succeeded('theme'))
        self.post.assert_not_awaited()
        row = self.history()
        self.assertEqual(run_cause(row),'theme_locked')
        self.assertIn('未解锁',anomaly_text(row,None))
        self.assertNotIn('银凇',str(row))
        self.assertIn('尚未解锁，未更换 · 银凇',str(self.logs.cards()))
        self.assertNotIn('完成任务: 更换主题',str(self.logs.cards()))
        self.assertFalse(any(e.type in ('runner.completed','maa.task_chain.completed') for e in self.events.recent()))

    async def test_queued_themes_keep_labels_scoped_and_retain_confirmed_results(self):
        self.profile.tasks = [TaskDefinition(id='t'+str(i),type='SwitchTheme',params={'themes':[name]})
                              for i,name in enumerate(['夜间','银凇','日间'])]
        self.runner.set_post_action(PostAction(type='stop_redroid'))
        self.native.scripts = {1:self.theme_flow('夜间','ConfirmTheme'),
                               2:self.theme_flow('private-address','AlreadySet'),
                               3:self.theme_flow('银凇','LockedTheme')}
        result = await self.execute(schedule=None)
        self.assertEqual(result.state,'Partial',result.last_error)
        self.assertEqual([(s['status'],s['reason']) for s in self.history()['steps']],
                         [('completed',''),('completed',''),('failed','theme_locked')])
        self.assertTrue(self.ledger.task_succeeded('t1'))
        self.assertFalse(self.ledger.task_succeeded('t2'))
        self.post.assert_not_awaited()
        logs = str(self.logs.cards())
        self.assertIn('已更换主题 · 夜间',logs)
        self.assertIn('已是目标主题，无需更换',logs)
        self.assertNotIn('无需更换 ·',logs)
        self.assertNotIn('未更换 ·',logs)
        for token in ('private-ocr','private-address'):
            self.assertNotIn(token,str((logs,self.events.recent(),self.adapter.callback_events)))

    async def test_missing_theme_survives_scheduled_failure_and_redacts_details(self):
        self.profile.tasks = [self.wake, TaskDefinition(id='theme',type='SwitchTheme',params={'themes':['夜间']}), self.award]
        self.native.scripts = {2:[(10001,{}),(20003,dict(subtask='SwitchThemeTask',what='SwitchThemeNotFound',
                                      details={'theme':'夜间','extra':'private-ocr'})),(10000,{})]}
        result = await self.execute()
        self.assertEqual(result.state,'Partial',result.last_error)
        self.assertEqual([s['reason'] for s in self.history()['steps']],['','theme_missing',''])
        self.assertNotIn('private-ocr',str(self.events.recent()))
        self.assertIn('未找到主题 · 夜间',str(self.logs.cards()))
        self.assertEqual(self.kinds(),['StartUp','SwitchTheme','Award'])

    async def test_reclamation_wrong_save_never_completes_or_exits_game(self):
        from app.daily_schedule import run_cause
        from app.report_text import anomaly_text
        self.profile.tasks = [TaskDefinition(id='ra',type='Reclamation',params={'theme':'Tales','mode':0})]
        self.runner.set_post_action(PostAction(type='exit_game'))
        entry = process('Tales@RA@PNS-Resume',action='DoNothing',first='Tales@RA@ProsperityNoSave')
        entry['details']['result'] = {'text':'private-ocr'}
        self.native.scripts[1] = [(10001,{}),(20001,entry),(20002,entry),(10002,{})]
        result = await self.execute(schedule=None)
        self.assertEqual(result.state,'Failed')
        self.assertIn('现有存档',result.last_error)
        self.assertIsNone(self.adapter.uncertain_reason)
        self.assertFalse(self.adapter.task_completed(1))
        self.assertFalse(self.ledger.task_succeeded('ra'))
        self.post.assert_not_awaited()
        row = self.history()
        self.assertEqual((row['status'],row['steps'][0]['status'],run_cause(row)),('failed','failed','save_exists'))
        self.assertIn('现有存档',anomaly_text(row,None))
        self.assertNotIn('private-ocr',str(self.events.recent()))
        self.assertNotIn('完成任务: 生息演算',str(self.logs.cards()))
        self.assertFalse(any(event.type in ('runner.completed','maa.task_chain.completed') for event in self.events.recent()))

    async def test_reclamation_without_save_retains_other_success_and_skips_container_stop(self):
        self.profile.tasks = [TaskDefinition(id='ra',type='Reclamation',params={'theme':'Tales','mode':1}),self.award]
        self.runner.set_post_action(PostAction(type='stop_redroid'))
        entry = process('PIS-Commence',action='DoNothing',first='Tales@RA@ProsperityInSave')
        self.native.scripts = {1:[(10001,{}),(20001,entry),(20002,entry),(10002,{})], 2:OK}
        result = await self.execute(schedule=None)
        self.assertEqual(result.state,'Partial',result.last_error)
        self.assertIn('未找到可继续',result.last_error)
        self.assertFalse(self.adapter.task_completed(1))
        self.assertTrue(self.adapter.task_completed(2))
        self.assertTrue(self.ledger.task_succeeded(self.award.id))
        self.post.assert_not_awaited()
        row = self.history()
        self.assertEqual(row['status'],'partial')
        self.assertEqual([(s['status'],s['reason']) for s in row['steps']],[('failed','save_missing'),('completed','')])
        self.assertFalse(any(event.type=='runner.completed' for event in self.events.recent()))

    async def test_scheduled_save_conflict_survives_deferred_terminal_without_login_retry(self):
        self.profile.tasks = [self.wake,TaskDefinition(id='ra',type='Reclamation',params={'theme':'Tales','mode':1}),self.award]
        self.runner.set_post_action(PostAction(type='exit_game'))
        entry = process('Tales@RA@PIS-Commence',action='DoNothing',first='Tales@RA@ProsperityInSave')
        self.native.scripts = {2:[(10001,{}),(20001,entry),(20002,entry),(10002,{})]}
        result = await self.execute()
        self.assertEqual(result.state,'Partial',result.last_error)
        self.assertEqual(self.kinds(),['StartUp','Reclamation','Award'])
        self.assertEqual([step['reason'] for step in self.history()['steps']],['','save_missing',''])
        self.assertFalse(self.ledger.task_succeeded('ra'))
        self.assertTrue(self.ledger.task_succeeded(self.award.id))
        self.post.assert_not_awaited()

    async def test_unscheduled_battle_offline_stops_live_core_and_blocks_post_actions(self):
        self.profile.tasks = [TaskDefinition(id='fight', type='Fight', params={'stage':'1-7','times':1})]
        self.native.held.add(1)
        self.native.scripts[1] = [(10001, {}),
            (20003, {'what':'FightTimes','details':{'series':1,'sanity_cost':6}}),
            (20003, {'what':'StageDrops','details':{'stage':{'stageCode':'1-7'},'stars':3,'cur_times':1,
                'drops':[{'itemId':'30011','quantity':2}], 'stats':[{'itemId':'30011','addQuantity':2}]}}),
            (20001, process('OfflineConfirmAfterBattle', action='Stop'))]
        result = await self.execute(schedule=None)
        self.assertEqual(result.review['reason'], 'battle_offline')
        self.assertEqual(self.native.stops, [1])
        self.post.assert_not_awaited()
        self.assertFalse(self.adapter.task_completed(1))
        row, = self.ledger.snapshot(self.profile)['reports']
        self.assertEqual((row['status'],row['battles'],row['sanity'],row['drops']['30011']['quantity']),
                         ('failed',1,6,2))
        self.assertTrue(row['uncertain_rounds'])
        self.assertNotIn('yield_unit',row)

    async def test_false_success_keeps_costs_even_if_queue_drain_is_missing(self):
        self.profile.tasks[1] = TaskDefinition(id='fight', type='Fight', params={'stage':'1-7', 'times':1})
        for key in (2, 4):
            self.native.scripts[key] = [(10001, {}), (20003, {'what':'UseMedicine','details':{'count':2}}),
                (20001, process('StoneConfirm', first='FightBegin')),
                (20001, process('OfflineConfirm', action='Stop', first='FightBegin')), (10002, {})]
        self.native.no_drain.add(4)
        self.assertEqual((await self.execute()).state, 'Failed')
        with patch('app.maa_adapter.CALLBACK_DRAIN_TIMEOUT_SECONDS', .05):
            self.assertEqual((await self.execute()).review['reason'], 'missing_receipt')
        self.assertEqual(self.kinds(), ['StartUp', 'Fight']*2)
        self.assertFalse(self.ledger.earlier_fights_confirmed)
        rows = self.ledger.snapshot(self.profile)['reports']
        self.assertEqual([(r['medicine'], r['stone'], r['status']) for r in rows], [(2, 1, 'failed')]*2)
        self.post.assert_not_awaited()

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
            result = await self.execute(schedule=None, **kwargs)
            self.assertEqual(result.review['reason'],'game_offline')
            self.assertEqual(result.state,'Failed')
            self.assertEqual(self.history()['steps'][1]['reason'],'game_offline')
            self.assertFalse(self.adapter.task_completed(len(self.native.calls)))
            self.assertIsNone(self.runner.guard.start_token)
            self.post.assert_not_awaited()
            self.assertEqual(self.native.batches[-1], ['StartUp', 'Recruit', 'Award'])
            self.runner.guard.acknowledge(result.review['id'],idle=True)
        self.assertEqual(self.kinds().count('StartUp'), 2)

    async def test_ordinary_stop_cannot_reuse_a_scheduled_monitor_in_a_manual_run(self):
        self.assertEqual((await self.execute()).state,'Completed')
        self.profile.tasks = [TaskDefinition(id='fight',type='Fight',params={'stage':'1-7','times':1})]
        self.post.reset_mock()
        hit = process('OfflineConfirm', first='FightBegin', action='Stop', previous='PRIVATE')
        self.native.scripts[len(self.native.calls)+1] = [(10001, {}),
            (20003,{'what':'UseMedicine','details':{'count':1}}),(20001, hit),(10002, {})]
        result = await self.execute(schedule=None)
        self.assertEqual(result.review['reason'],'game_offline')
        self.assertEqual(self.history()['steps'][0]['reason'],'game_offline')
        row, = self.ledger.snapshot(self.profile)['reports']
        self.assertEqual((row['status'],row['medicine']),('failed',1))
        self.assertNotIn('PRIVATE',repr((self.logs.cards(),self.events.recent(),self.adapter.callback_events)))
        self.post.assert_not_awaited()

    async def test_tool_disconnect_cannot_commit_a_depot_scan_or_automatic_relogin(self):
        self.native.scripts[1] = [(10001, {}),
            (20001, process('Depot@OfflineConfirm', first='DepotBegin', action='Stop')), (10002,{})]
        try:
            await self.runner.run_external(self.profile, AppendCall(task_id='tool-depot',type='Depot',params={}))
        except ReviewRequired:
            pass  # Stop can arrive before the nonblocking start handshake.
        status = await self.runner.wait_for_completion()
        self.assertEqual((status.state,status.review['reason']), ('Failed','game_offline'))
        self.assertEqual(self.kinds(), ['Depot'])
        self.assertFalse(self.ledger.task_succeeded('tool-depot'))
        self.assertEqual(self.history()['steps'][0]['reason'], 'game_offline')
        self.post.assert_not_awaited()

    async def test_login_monitor_scope_does_not_survive_cancellation_before_start(self):
        self.adapter._queued_ids = {42}
        with self.assertRaises(asyncio.CancelledError):
            with self.adapter.monitor_login(42):
                raise asyncio.CancelledError()
        self.assertIsNone(self.adapter._login_monitor)
        self.adapter._queued_ids.add(43)
        with self.assertRaises(RuntimeError):
            with self.adapter.monitor_login(42):
                self.fail("A group must not qualify for scheduled login handling")
        self.assertIsNone(self.adapter._login_monitor)

    async def test_does_not_insert_unrequested_wake_or_repeat_switch(self):
        self.wake.params['account_name'] = 'private-account'
        self.assertEqual((await self.execute()).state, 'Failed')
        self.assertEqual(self.kinds(), ['StartUp','Recruit'])
        self.profile.tasks.pop(0)
        self.native.scripts[len(self.native.calls)+1] = recruit()
        self.assertEqual((await self.execute()).state, 'Failed')
        self.assertEqual(self.kinds(), ['StartUp','Recruit','Recruit'])
        self.post.assert_not_awaited()

    async def test_no_retry_on_ordinary_failure_and_preserve_final_mixed_batch(self):
        self.native.scripts[2] = ERROR
        status = await self.execute()
        self.assertEqual(status.state, 'Completed')
        self.assertEqual(self.kinds(), ['StartUp', 'Recruit', 'Award'])
        self.assertEqual(self.history()['status'], 'partial')
        self.assertEqual(self.notifications.await_args.args[0], 'completed_with_errors')

    async def test_1805_home_recruit_title_repairs_current_item_then_same_shift_and_fight(self):
        self.profile.tasks[2:] = [TaskDefinition(id='base', type='Infrast', params={'facility':['Trade']}),
                                  TaskDefinition(id='fight', type='Fight', params={'stage':'1-7','times':1})]
        self.native.scripts = {2:title_miss()}
        # Only fake the native device. Keep the real async capture barrier,
        # matcher, authorization, accounting and runner in the same test.
        folder = self.adapter._core_dir / 'resource/template/WakeUp'
        folder.mkdir(parents=True)
        tile = Image.new('L', (202,65), 230)
        for x in (8, 74, 125, 155):
            tile.paste(30, (x, 14, x+18, 52))
        tile.save(folder / 'StartToWakeUp.png')
        frame = Image.new('L', (1280,720), 230)
        frame.paste(tile, (540,480))
        buf = BytesIO()
        frame.save(buf, 'PNG')
        self.native.get_image = Mock(return_value=buf.getvalue())
        requests = []
        def capture(handle):
            self.assertIs(handle, self.native)
            self.assertFalse(self.adapter._has_started)
            self.assertEqual(self.adapter._receipts.ids, {2})
            self.assertEqual(self.adapter.task_chain_status, 'Failed')
            requests.append(51 + len(requests))
            self.adapter._handle_callback(4, {'what':'Screencap', 'async_call_id':requests[-1], 'details':{'ret':True}})
            return requests[-1]
        self.adapter._request_capture = capture
        events = []
        self.events.add_listener(lambda e: events.append(e.type) if e.type.startswith('runner.login_') else None)
        status = await self.execute(schedule={**SLOT, 'slot':5, 'time':'18:05'})
        self.assertEqual((status.state, status.review), ('Completed', None))
        self.assertEqual(self.kinds(), ['StartUp','Recruit','StartUp','Recruit','Infrast','Fight'])
        self.assertEqual(events, ['runner.login_title','runner.login_recovery','runner.login_recovered'])
        self.assertEqual(requests, [51,52])
        self.assertEqual(self.native.get_image.call_count, 2)
        self.assertFalse(self.adapter._capture_results)
        self.assertEqual(self.native.calls[1], self.native.calls[3])
        self.assertEqual(self.native.calls[2][1], {'client_type':'Official','start_game_enabled':False})
        self.assertEqual(self.native.stops, [])
        self.assertEqual([s['status'] for s in self.history()['steps']], ['completed','recovered'] + ['completed']*4)
        self.assertEqual(self.history()['steps'][1]['reason'], 'login_expired')
        self.connect.assert_awaited_once()

    async def test_title_on_later_chain_cannot_resubmit_prefix_or_rotate_twice(self):
        self.profile.tasks.insert(2, TaskDefinition(id='base', type='Infrast', params={
            'mode':10000, 'facility':['Trade'], 'plan_mode':'rotate',
            'inline_plan':{'plans':[{'rooms':{'trading':[{'skip':True}]}}, {'rooms':{'trading':[{}]}}]}}))
        self.native.scripts = {3: title_miss('InfrastBegin','Infrast','Infrast',1)}
        self.adapter.confirm_login_screen = AsyncMock(return_value=True)
        self.assertEqual((await self.execute()).state, 'Completed')
        self.assertEqual(self.kinds(), ['StartUp','Recruit','Infrast','StartUp','Infrast','Award'])
        self.assertEqual([p['plan_index'] for k,p in self.native.calls if k=='Infrast'], [0,0])
        self.assertEqual(list(self.ledger.snapshot(self.profile)['infrast']['base'].values()), [1])

    async def test_title_after_business_event_blocks_suffix_without_replaying_or_erasing_cost(self):
        rows = title_miss()
        rows.insert(2, (20001, process('RecruitConfirm')))
        self.native.scripts[2] = rows
        self.adapter.confirm_login_screen = AsyncMock(return_value=True)
        self.assertEqual((await self.execute()).state, 'Failed')
        self.assertEqual(self.kinds(), ['StartUp','Recruit'])
        self.assertEqual(self.history()['steps'][1]['reason'], 'login_expired')
        self.assertEqual(self.ledger.snapshot(self.profile)['recruit_receipts'][0]['events'], [{'kind':'confirm'}])
        self.post.assert_not_awaited()

    async def test_repeated_title_or_contradictory_success_never_restarts_again(self):
        self.adapter.confirm_login_screen = AsyncMock(return_value=True)
        self.native.scripts = {2:title_miss(),4:title_miss()}
        self.assertEqual((await self.execute()).state, 'Failed')
        self.assertEqual(self.kinds(), ['StartUp','Recruit']*2)
        self.native.scripts[6] = [*title_miss()[:-1], (10002,{})]
        self.assertEqual((await self.execute()).state, 'Failed')
        self.assertEqual(self.kinds(), ['StartUp','Recruit']*3)
        self.assertEqual(self.history()['steps'][1]['status'], 'unconfirmed')
        self.assertEqual(self.history()['steps'][1]['reason'], 'login_expired')
        self.post.assert_not_awaited()

    async def test_title_check_is_not_a_license_to_replay_ordinary_errors_or_other_jobs(self):
        self.adapter.confirm_login_screen = AsyncMock(return_value=True)
        self.native.scripts[2] = ERROR
        self.assertEqual((await self.execute()).state, 'Failed')
        self.assertEqual(self.kinds(), ['StartUp','Recruit'])
        self.adapter.confirm_login_screen.reset_mock()
        self.native.scripts[4] = title_miss()
        await self.execute(schedule=None)
        self.adapter.confirm_login_screen.assert_not_awaited()
        self.assertEqual(self.native.batches[-1], ['StartUp','Recruit','Award'])

    async def test_same_failure_without_title_keeps_ordinary_failure_policy(self):
        for result in (False, None, 1):
            i = len(self.native.calls)
            self.native.scripts[i+2] = title_miss()
            self.adapter.confirm_login_screen = AsyncMock(return_value=result)
            await self.execute()
            self.assertEqual(self.kinds()[i:], ['StartUp','Recruit','Award'])
            self.assertEqual(self.history()['status'], 'partial')
            self.assertEqual(self.history()['steps'][1]['reason'], 'task_error')

    async def test_stop_wins_during_title_confirmation(self):
        checking, release = asyncio.Event(), asyncio.Event()
        async def check(_):
            checking.set()
            await release.wait()
            return True
        self.adapter.confirm_login_screen = check
        self.native.scripts[2] = title_miss()
        await self.runner.run(self.profile, schedule=SLOT)
        await asyncio.wait_for(checking.wait(), 2)
        await self.runner.stop()
        release.set()
        self.assertEqual((await self.runner.wait_for_completion()).state, 'Stopped')
        self.assertEqual(self.kinds(), ['StartUp','Recruit'])
        self.post.assert_not_awaited()

    async def test_disconnect_during_title_check_is_not_a_game_logout(self):
        async def check(_):
            self.adapter._handle_callback(2, {'what':'Disconnect'})
            return True
        self.adapter.confirm_login_screen = check
        self.native.scripts[2] = title_miss()
        self.assertEqual((await self.execute()).state, 'Failed')
        self.assertEqual(self.kinds(), ['StartUp','Recruit'])
        self.assertTrue(self.runner.guard.blocked)
        self.post.assert_not_awaited()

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
    def title_proof(self, rows, kind='Recruit', params=None, *, done=True):
        receipt = ChainReceipt()
        receipt.bind(7, AppendCall(task_id='k', type=kind, params=params or {}))
        for msg, fields in [*rows, *([(3, {'finished_tasks':[7]})] if done else [])]:
            body = dict({'taskchain':kind,'taskid':7}, **fields)
            receipt.observe(EventRecord.now('maa.callback', '', detail={'message':msg, 'details':body}))
        self.assertFalse(receipt.offline)
        self.assertFalse(receipt.replayable)
        receipt.confirm_title('Failed')
        return receipt.can_resume('Failed')

    def test_home_menu_routes_are_bound_to_daily_type_and_parent(self):
        for entry, task, parent, tile, params in [
            ('RecruitBegin','Recruit','Recruit','Recruit',{}), ('InfrastBegin','Infrast','Infrast','Infrast',{}),
            ('StageBegin','Fight','Fight','Terminal',{'stage':'1-7'}), ('MallBegin','Mall','Mall','Mall',{'visit_friends':False}),
            ('VisitBegin','Mall','Visit','Friends',{}), ('AwardBegin','Award','Award','Task',{})]:
            for n in (1,2):
                rows = title_miss(entry,parent,tile,n)
                self.assertTrue(self.title_proof(rows,task,params), (entry,n))
                self.assertFalse(self.title_proof(rows,task,params,done=False))
                self.assertFalse(self.title_proof(title_miss(entry,parent,'Unknown',n),task,params))
                self.assertFalse(self.title_proof(title_miss(entry,parent,tile,3),task,params))
        self.assertFalse(self.title_proof(title_miss('StageBegin','Fight','Terminal'),'Fight',{}))
        self.assertFalse(self.title_proof(title_miss('MailBegin','Mail','Mail'),'Award',{'award':False,'mail':True}))

    def test_nested_home_menu_needs_exact_order_clicks_and_no_side_effects(self):
        rows = title_miss()
        self.assertEqual(len(rows), 27)
        for i in range(len(rows)):
            self.assertFalse(self.title_proof(rows[:i] + rows[i+1:]), i)
            self.assertFalse(self.title_proof(rows[:i] + [rows[i]] + rows[i:]), i)
        for i, key, value in [(7,'task','RecruitConfirm'), (7,'action','ClickRect'), (7,'exec_times',True),
                              (9,'exec_times',1), (11,'task','OtherStop'), (11,'algorithm','MatchTemplate'),
                              (12,'task','Other'), (13,'exec_times',1)]:
            with patch.dict(rows[i][1]['details'], {key:value}):
                self.assertFalse(self.title_proof(rows), (i,key))
        for i, changes in [(4,{'first':['Other']}), (7,{'taskid':8}), (8,{'taskchain':'Infrast'}),
                           (9,{'pre_task':'RecruitConfirm'}), (15,{'pre_task':''}), (18,{'first':['RecruitFlag']})]:
            with patch.dict(rows[i][1], changes):
                self.assertFalse(self.title_proof(rows), (i,changes))
        for action in ('RecruitResult','EnterFacility','StageDrops','UseMedicine','BuyIt','Award'):
            self.assertFalse(self.title_proof([*rows[:-2], (20003, {'what':action}), *rows[-2:]]))

    def test_plain_navigation_failure_without_home_also_needs_a_proved_miss(self):
        rows = [*interruption()[:3], (20000, dict(subtask='ProcessTask', first=['RecruitBegin'], pre_task='', details={})), (10000,{})]
        self.assertTrue(self.title_proof(rows))
        self.assertFalse(self.title_proof(rows[:3]+rows[-1:]))
        self.assertFalse(self.title_proof(ERROR))
        self.assertFalse(self.title_proof(rows[:-1]+[(10002,{})]))

    def proof(self, rows, kind='Recruit', params=None, *, done=True):
        receipt = ChainReceipt()
        receipt.bind(7, AppendCall(task_id='k', type=kind, params=params or {}))
        for msg, fields in [*rows, *([(3, {'finished_tasks':[7]})] if done else [])]:
            outer = dict({'taskchain':kind,'taskid':7}, **fields)
            receipt.observe(EventRecord.now('maa.callback', '', detail={'message':msg, 'details':outer}))
        return receipt.replayable

    def test_delayed_navigation_requires_full_provenance_pairs_and_counts(self):
        rows = delayed('InfrastBegin', BASE_ROUTE, loading=11)
        self.assertTrue(self.proof(rows, 'Infrast'))
        self.assertTrue(self.proof(rows[:-1] + [(10000, {})], 'Infrast'))
        self.assertFalse(self.proof(rows, 'Infrast', done=False))
        self.assertFalse(self.proof(delayed('RecruitBegin', BASE_ROUTE)))
        for i in range(1,len(rows)-1):
            self.assertFalse(self.proof(rows[:i]+rows[i+1:], 'Infrast'), i)
            self.assertFalse(self.proof(rows[:i]+[rows[i]]+rows[i:], 'Infrast'), i)
        for i, wrong in [(5, 'Open'), (7, 'Other@QuickSwitch@ToInfrast@Entry'), (9, 'MainThemes'),
                         (-2, 'InfrastReward@InfrastLoading')]:
            with patch.dict(rows[i][1], pre_task=wrong):
                self.assertFalse(self.proof(rows, 'Infrast'))
        for i, changes in [(3, {'task':'unknown'}), (5, {'task':'Buy@Entry'}), (7, {'action':'ClickSelf'}),
                           (9, {'exec_times':True}), (-3, {'exec_times':10}), (-2, {'exec_times':2})]:
            with patch.dict(rows[i][1]['details'], changes):
                self.assertFalse(self.proof(rows, 'Infrast'))
        for i in (1, 8, len(rows)-1):
            self.assertFalse(self.proof(rows[:i]+[(20003, {'what':'EnterFacility'})]+rows[i:], 'Infrast'))

    def test_back_navigation_and_loading_bound_to_the_call_not_the_action_name(self):
        for entry, kind, params, scope in [('RecruitBegin','Recruit',{},'Recruit'), ('InfrastBegin','Infrast',{},'Infrast'),
                ('StageBegin','Fight',{'stage':'1-7'},'Fight'), ('VisitBegin','Mall',{},'Visit'),
                ('AwardBegin','Award',{},'Award'), ('MailBegin','Award',{'award':False,'mail':True},'MailReturnToHome')]:
            rows = interruption(entry)[:3]
            back = scope + '@ReturnButton'
            previous = entry
            for node, action in [(back,'ClickSelf'), (back+'@LoadingText','DoNothing'), (back+'@LoadingTextPostDelay','DoNothing')]:
                info = process(node.split('@')[-1], first=entry, action=action, previous=previous)
                rows.extend([(20001,info),(20002,info)])
                previous = node
            rows.extend([(20001, process('OfflineConfirm', first=entry, action='Stop', previous=previous)), (10002,{})])
            self.assertTrue(self.proof(rows, kind, params), entry)
            with patch.dict(rows[5][1], pre_task='RecruitConfirm@ReturnButton'):
                self.assertFalse(self.proof(rows, kind, params))
            with patch.dict(rows[3][1]['details'], task='ReturnConfirm'):
                self.assertFalse(self.proof(rows, kind, params))

    def test_wrapper_failure_cannot_excuse_conflicting_success_or_restart_a_bare_entrance(self):
        self.assertFalse(self.proof(interruption(count=2)))
        self.assertFalse(self.proof(recruit()[:-1]+[(10002,{})]))
        wrapped = recruit()
        self.assertFalse(self.proof(wrapped[:5]+wrapped[6:]))  # no RecruitFlag failure before re-entry
        fight = delayed('StageBegin', 'Fight@GoLastBattle@QuickSwitch@ToTerminal', terminal=None)
        nav = dict(subtask='StageNavigationTask',details={})
        self.assertFalse(self.proof(fight+[(20001,nav),(20000,nav),(10002,{})], 'Fight', {'stage':'1-7'}))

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
