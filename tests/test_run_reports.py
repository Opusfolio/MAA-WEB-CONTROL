"""Evidence projection only: no core, server, device, credentials or external services."""
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as Row
from unittest.mock import patch

from app.events import EventBus
from app.run_reports import RunReports, read_run_history


class Events(EventBus):
    def emit(self, kind, text, **kwargs):
        self.publish(Row(type=kind, message=text, detail=kwargs.get('detail')))


def call(kind='Fight', key='private-task', **params):
    return Row(type=kind, task_id=key, params=params)


class RunReportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'history.json'
        self.events = Events()
        self.history = RunReports(self.path, self.events, now=lambda: datetime(2026, 12, 25, tzinfo=timezone.utc))
        self.identity = 'a' * 64
        self.task = call(stage='private-stage', name='private-name', account='private-account')
        self.index = 0

    def begin(self, *calls, identity=None, **kwargs):
        self.index += 1
        self.history.begin(f'{self.index:032x}', identity or self.identity, '2026-12-25', list(calls or (self.task,)),
                           source=kwargs.pop('source', 'queue'), simulated=kwargs.pop('simulated', False), **kwargs)

    def append(self, key=1, task=None):
        self.history.appending(task or self.task)
        self.history.bound(key, task or self.task)

    def emit(self, msg, key=1, chain='Fight', **data):
        self.events.emit('maa.callback', 'private text', detail={'message':msg, 'details':dict(
            taskid=key, taskchain=chain, raw='private callback payload', **data)})

    def latest(self):
        return self.history.snapshot(self.identity)['runs'][0]

    def test_native_drain_leaves_a_parallel_host_sync_for_its_own_terminal_or_finalization(self):
        depot, roster = call('Depot', 'depot'), call('Yituliu', 'roster')
        self.begin(depot, roster)
        self.history.roster_sync('roster', 'running')
        self.append(1, depot)
        self.history.dispatch()
        self.emit(10001, chain='Depot')
        self.history.drained()
        self.assertEqual([s['status'] for s in self.latest()['steps']], ['unconfirmed', 'running'])
        self.history.finish('Completed', None)
        self.history.roster_sync('roster', 'completed')
        self.assertEqual([s['status'] for s in self.latest()['steps']], ['unconfirmed'] * 2)

    def test_annihilation_skip_is_local_to_selected_stage_and_survives_reload(self):
        for stage, mixed in (('Annihilation', False), ('LungmenDowntown@Annihilation', True)):
            fight = call(stage=stage, stage_plan=['CE-6', stage])
            other = call('Recruit', 'other')
            self.begin(*([fight, other] if mixed else [fight]))
            self.append(task=fight)
            if mixed:
                self.append(2, other)
            self.history.dispatch()
            self.emit(10001)
            self.emit(20003, subtask='StageNavigationTask', what='AnnihilationEntryNotFound')
            self.emit(10002)
            if mixed:
                self.emit(10001, 2, chain='Recruit')
                self.emit(10002, 2, chain='Recruit')
            self.history.drained()
            self.history.finish('Completed', None)
            row = read_run_history(self.path.read_bytes())[0]
            self.assertEqual(row['status'], 'completed' if mixed else 'skipped')
            self.assertEqual([(s['status'], s['reason']) for s in row['steps']],
                             [('skipped', 'annihilation_missing')] + ([('completed', '')] if mixed else []))
            self.assertNotIn('private', str(row))

    def test_annihilation_notice_cannot_mask_failure_stop_or_expired_login(self):
        for msg, expired, status, reason in ((10000, False, 'failed', 'out_of_memory'),
                                             (10004, False, 'stopped', 'stopped'),
                                             (10002, True, 'unconfirmed', 'login_expired')):
            task = call(stage='Annihilation')
            self.begin(task)
            self.append(task=task)
            self.history.dispatch(monitored=True)
            self.emit(10001)
            self.emit(20003, subtask='StageNavigationTask', what='AnnihilationEntryNotFound')
            self.emit(msg, details={'error':'OutOfMemory'} if msg == 10000 else {})
            self.history.drained(login_expired=expired)
            self.history.finish({10000:'Failed', 10004:'Stopped', 10002:'Completed'}[msg], None)
            step = self.latest()['steps'][0]
            self.assertEqual((step['status'], step['reason']), (status, reason))

    def test_annihilation_notice_requires_current_chain_and_no_action_or_charge(self):
        for case in ('stale', 'other_stage', 'remaining', 'drops', 'started', 'charged'):
            task = call(stage='1-7' if case == 'other_stage' else 'Annihilation',
                        use_remaining_sanity_stage=case == 'remaining')
            self.begin(task)
            self.append(task=task)
            self.history.dispatch()
            notice = dict(what='AnnihilationEntryNotFound', subtask='StageNavigationTask')
            self.emit(20003, **notice)
            self.emit(10001)
            if case == 'drops':
                self.emit(20003, what='StageDrops', details={'cur_times':1})
            if case == 'stale':
                self.emit(20003, 2, **notice)
                self.emit(20003, chain='Recruit', **notice)
                self.emit(20003, what=notice['what'], subtask='ProcessTask')
            else:
                self.emit(20003, **notice)
            if case in ('started', 'charged'):
                self.emit(20001, subtask='ProcessTask', details={
                    'task':'Fight@AnnihilationConfirm' if case == 'started' else 'StoneConfirm'})
            self.emit(10002)
            self.history.drained()
            self.history.finish('Completed', None)
            self.assertEqual(self.latest()['steps'][0]['status'], 'completed', case)

    def test_client_error_needs_matching_failed_chain_and_survives_reload(self):
        from app.daily_schedule import run_cause
        from app.report_text import anomaly_text
        for chain, plugin, reason, label in (('StartUp','StartGameTask','start_game','启动游戏客户端失败'),
                                             ('CloseDown','StopGameTask','stop_game','退出游戏失败')):
            task = call(chain)
            self.begin(task, source='scheduled',
                       schedule={'slot':3,'mode':'snapshot','time':'23:59','once':True,'force':False})
            self.append(task=task)
            self.history.dispatch(monitored=True)
            self.emit(10001, chain=chain)
            self.emit(20000, chain=chain, subtask=plugin, details={'command':'private-adb'})
            self.emit(10000, chain=chain)
            self.history.drained()
            self.history.finish('Failed', None)
            row = read_run_history(self.path.read_bytes())[0]
            self.assertEqual(row['steps'][0]['reason'], reason)
            self.assertEqual(run_cause(row), reason)
            self.assertIn(label, anomaly_text(row,None))
            self.assertNotIn('private', str(row))

    def test_client_diagnostic_does_not_override_success_stop_fatal_or_other_task(self):
        for terminal, valid, error, expected in ((10002,True,'',''), (10004,True,'','stopped'),
                                                 (10000,True,'OutOfMemory','out_of_memory'),
                                                 (10000,False,'','task_error')):
            task = call('StartUp')
            self.begin(task)
            self.append(task=task)
            self.history.dispatch()
            self.emit(20000, chain='StartUp', subtask='StartGameTask')
            self.emit(10001, chain='StartUp')
            self.emit(20000, key=0, chain='StartUp', subtask='StartGameTask')
            self.emit(20000, chain='CloseDown', subtask='StopGameTask')
            self.emit(20000, chain='StartUp', subtask='StopGameTask')
            if valid:
                self.emit(20000, chain='StartUp', subtask='StartGameTask')
            self.emit(terminal, chain='StartUp', details={'error':error})
            self.history.drained()
            self.history.finish({10002:'Completed',10004:'Stopped',10000:'Failed'}[terminal], None)
            self.assertEqual(self.latest()['steps'][0]['reason'], expected)

    def test_native_failure_is_preserved_in_closed_history_and_anomaly_text(self):
        from app.report_text import anomaly_text
        for code, reason, label in (('GpuDeviceRemoved','gpu_device_removed','GPU'), ('OutOfMemory','out_of_memory','内存不足')):
            self.begin()
            self.append()
            self.history.dispatch()
            self.emit(10001)
            self.emit(10000, details={'error':code,'diagnostic':'private'})
            self.history.finish('Failed', {'reason':reason})
            row = read_run_history(self.path.read_bytes())[0]
            self.assertEqual((row['status'],row['reason']), ('review',reason))
            self.assertEqual(row['steps'][0]['reason'],reason)
            self.assertIn(label, anomaly_text(row,None))
            self.assertNotIn('private', str(row))

    def test_resource_error_reason_survives_cleanup_without_names(self):
        from app.report_text import anomaly_text
        self.begin()
        self.append()
        self.history.dispatch()
        self.emit(10001)
        self.emit(20000, subtask='ProcessTask', what='UnknownTask', details={'tasks':['private-task']})
        self.history.drained()
        self.history.finish('Failed', {'reason':'resource_mismatch'})
        row = read_run_history(self.path.read_bytes())[0]
        self.assertEqual((row['status'], row['reason']), ('review','resource_mismatch'))
        self.assertEqual((row['steps'][0]['status'],row['steps'][0]['reason']), ('unconfirmed','resource_mismatch'))
        self.assertIn('资源缺失',anomaly_text(row,None))
        self.assertNotIn('private',str(row))

    def test_verified_post_action_is_distinct_from_an_unconfirmed_request(self):
        self.begin(post_action=True)
        self.append()
        self.history.dispatch()
        self.emit(10001)
        self.emit(10002)
        self.history.drained()
        self.events.emit('runner.post_action', 'request')
        self.assertEqual(self.latest()['post_action'], 'requested')
        self.events.emit('runner.post_action.completed', 'confirmed')
        self.history.finish('Completed', None)
        self.assertEqual(read_run_history(self.path.read_bytes())[0]['post_action'], 'completed')

    def test_fight_summary_is_read_only_bounded_and_strictly_scoped(self):
        from test_fight_attempts import REPLAY, reading
        self.begin()
        self.append(task=call(series=0))
        self.history.dispatch()
        self.emit(20003, **reading(999)[1])
        self.emit(10001)
        self.emit(20003, key=2, **reading(999)[1])
        self.emit(20003, chain='Mall', **reading(999)[1])
        self.emit(20003, **reading(True)[1])
        with patch.object(self.history, '_save') as save:
            for msg, fields in REPLAY:
                self.emit(msg, **fields)
            save.assert_not_called()
        active = self.latest()['steps'][0]['fight']
        self.assertEqual((active['first'], active['last'], active['short'], active['exhausted']), (15, 3, 2, False))
        self.emit(10002)
        self.emit(20003, **reading(777)[1])
        self.history.finish('Completed', None)
        raw = self.path.read_bytes()
        self.assertNotIn(b'private', raw)
        self.assertNotIn(b'30012', raw)
        data = read_run_history(raw)[0]['steps'][0]['fight']
        self.assertEqual(data, {'first':15, 'last':3, 'from':10, 'to':2, 'short':3, 'exhausted':True})
        for change in [{'short':False}, {'short':0}, {'last':-1}, {'first':10000}, {'to':10}, {'from':0},
                       {'to':None}, {'raw':'sensitive'}, {'exhausted':1}]:
            doc = json.loads(raw)
            doc['runs'][0]['steps'][0]['fight'].update(change)
            with self.assertRaises(ValueError):
                read_run_history(json.dumps(doc).encode())

    def test_terminal_scans_wait_for_evidence_but_daily_recruit_does_not(self):
        for kind, source in [('Depot', 'queue'), ('OperBox', 'queue'), ('OperProgress', 'manual'),
                             ('Recruit', 'tool'), ('Recruit', 'remote'), ('Recruit', 'queue')]:
            with self.subTest(kind=kind, source=source):
                item = call(kind)
                self.begin(item, source=source)
                self.append(task=item)
                self.history.dispatch()
                self.emit(10001, chain=kind)
                self.emit(10002, chain=kind)
                expected = 'completed' if kind == 'Recruit' and source == 'queue' else 'unconfirmed'
                self.assertEqual(read_run_history(self.path.read_bytes())[0]['steps'][0]['status'], expected)
                self.history.drained()
                self.history.evidence(item.task_id, '')
                self.assertEqual(read_run_history(self.path.read_bytes())[0]['steps'][0]['status'], 'completed')
                self.history.finish('Completed', None)

    def test_positive_evidence_cannot_replace_missing_terminal_or_storage_error(self):
        for last, expected in [(None, 'unconfirmed'), (10004, 'stopped'), (10000, 'failed'), (10002, 'failed')]:
            with self.subTest(last=last):
                item = call('OperBox')
                self.begin(item)
                self.append(task=item)
                self.history.dispatch()
                self.emit(10001, chain=item.type)
                if last:
                    self.emit(last, chain=item.type)
                self.history.drained()
                if last == 10002:
                    self.history.evidence(item.task_id, 'storage_error')
                self.history.evidence(item.task_id, '')
                self.history.finish('Completed', None)
                self.assertEqual(self.latest()['steps'][0]['status'], expected)

    def test_read_only_no_files_until_claim_and_no_raw_parameters_in_active_or_closed_history(self):
        self.assertEqual(self.history.snapshot(self.identity), {'runs':[], 'history_available':True})
        self.assertFalse(self.path.exists())
        self.begin(source='scheduled', schedule={'slot':3,'mode':'snapshot','time':'23:59','once':True,'force':False})
        self.append()
        self.history.dispatch()
        self.assertEqual(read_run_history(self.path.read_bytes())[0]['steps'][0]['status'], 'queued')
        self.emit(10001)
        self.assertEqual(self.latest()['steps'][0]['status'], 'running')
        self.emit(10002)
        self.emit(10000)
        self.history.drained()
        self.history.finish('Completed', None)
        self.emit(10000)
        stored = self.path.read_text(encoding='utf-8')
        self.assertNotIn('private', stored)
        run = self.latest()
        self.assertEqual((run['status'],run['schedule']['mode']),('completed','snapshot'))
        self.assertNotIn('identity', run)
        self.assertIsNotNone(run['steps'][0]['started_at'])
        run['steps'].clear()
        self.assertEqual(len(self.latest()['steps']), 1)
        self.assertEqual(RunReports(self.path, Events()).snapshot(self.identity),self.history.snapshot(self.identity))
        self.assertEqual(self.history.snapshot('b'*64)['runs'], [])

    def test_no_receipt_no_invented_success_when_adapter_claims_completed(self):
        for case in ('undispatched', 'wrong_id', 'wrong_chain', 'terminal_only', 'drained', 'duplicate', 'disconnect', 'stop', 'simulated'):
            with self.subTest(case=case):
                self.begin(simulated=case=='simulated')
                self.append()
                if case == 'duplicate':
                    self.append()
                if case == 'undispatched':
                    self.emit(10001); self.emit(10002)
                self.history.dispatch()
                if case not in ('terminal_only','undispatched'):
                    self.emit(10001, True if case=='wrong_id' else 1, 'Depot' if case=='wrong_chain' else 'Fight')
                if case == 'drained':
                    self.emit(3)
                elif case == 'disconnect':
                    self.emit(2, what='Disconnect')
                elif case == 'stop':
                    self.events.emit('runner.stopping','private')
                self.emit(10002)
                self.history.drained()
                self.emit(10001); self.emit(10002)
                self.history.finish('Completed', None)
                self.assertEqual(self.latest()['status'], 'unconfirmed')
                self.assertEqual(self.latest()['steps'][0]['status'], 'unconfirmed')

    def test_restart_closes_only_inflight_without_fabricating_end_or_rewriting_closed_rows(self):
        self.begin(); self.history.finish('Failed', None)
        prior = self.latest()
        self.begin(self.task, call('Award', 'b')); self.append(); self.append(2,call('Award','b'))
        self.history.dispatch(); self.emit(10001); self.emit(10002)
        reopened = RunReports(self.path, Events())
        row, old = reopened.snapshot(self.identity)['runs']
        self.assertEqual(row['status'], 'interrupted')
        self.assertIsNone(row['ended_at'])
        self.assertEqual([s['status'] for s in row['steps']], ['completed','unconfirmed'])
        self.assertEqual(row['steps'][1]['reason'],'interrupted')
        self.assertEqual(old,prior)
        with patch('app.run_reports._replace_bytes', side_effect=AssertionError):
            self.assertEqual(RunReports(self.path,Events()).snapshot(self.identity)['runs'], [row, old])

    def test_order_and_duplicate_binding_apply_to_the_whole_batch_across_steps(self):
        other = call('Award', 'other')
        for second in (1,2):
            self.begin(self.task, other)
            self.append(1); self.append(second, other); self.history.dispatch()
            self.emit(10001,second,'Award'); self.emit(10002,second,'Award')
            self.emit(10001); self.emit(10002)
            self.history.drained(); self.history.finish('Completed', None)
            self.assertEqual([s['status'] for s in self.latest()['steps']],
                             ['unconfirmed' if second==1 else 'completed', 'unconfirmed'])
            self.assertEqual(self.latest()['status'],'unconfirmed')

    def test_retries_stops_and_late_guard_override_final_state_without_changing_chain_evidence(self):
        login = call('StartUp', 'private-login')
        self.begin(login, post_action=True)
        for n, terminal in enumerate((10000,10002), 1):
            self.append(n,login); self.history.dispatch()
            self.emit(10001,n,'StartUp'); self.emit(terminal,n,'StartUp'); self.history.drained()
        self.events.emit('runner.post_action','private')
        self.events.emit('runner.post_action.error','private')
        self.history.finish('Completed', {'reason':'stop_failed','id':'private'})
        row = self.latest()
        self.assertEqual([(s['order'],s['attempt'],s['status']) for s in row['steps']],[(1,1,'failed'),(1,2,'completed')])
        self.assertEqual((row['post_action'],row['status'],row['reason']), ('error','review','stop_failed'))
        self.assertNotIn('private',str(row))
        self.begin(); self.append(); self.history.dispatch(); self.emit(10001); self.emit(10004)
        self.history.drained(); self.history.finish('Stopped',None)
        self.assertEqual(self.latest()['steps'][0]['status'],'stopped')

    def test_monitor_positions_require_an_exact_current_task_and_are_not_archived(self):
        a = Row(id='private-task', name='private-name', type='Fight', enabled=True, params={})
        b = Row(id='other', name='private-name', type='Fight', enabled=True, params={})
        self.begin(tasks=[a], source='single')
        run_id = self.latest()['id']
        locate = lambda tasks: self.history.task_positions(self.identity, run_id, tasks)
        self.assertEqual(locate([b, a]), [2])
        self.assertEqual(locate([a, b]), [1])
        self.assertEqual(locate([a, a]), [])
        self.assertEqual(locate([b]), [])
        self.assertEqual(self.history.task_positions('f'*64, run_id, [a]), [])
        self.assertEqual(self.history.task_positions(self.identity, 'e'*32, [a]), [])
        self.history.appending(self.task)
        self.history.finish('Failed', None)
        self.assertEqual(locate([b, a]), [2])
        a.name = 'renamed'
        self.assertEqual(locate([a]), [])
        a.name, a.type = 'private-name', 'Award'
        self.assertEqual(locate([a]), [])
        a.type = 'Fight'
        self.assertNotIn(b'private', self.path.read_bytes())
        self.assertNotIn('private', str(self.latest()))
        self.assertEqual(RunReports(self.path, Events()).task_positions(self.identity, run_id, [a]), [])
        self.begin(tasks=[b])
        self.assertEqual(locate([a]), [])

    def test_skip_disabled_filtered_expanded_targets_and_record_partial_result(self):
        params = dict(update_depot=True,targets=[{},{}])
        tasks = [Row(id='x',enabled=False,type='Private',params={}),Row(id='y',enabled=True,type='Fight',params={}),
                 Row(id='z',enabled=True,type='DepotMaintain',params=params)]
        self.begin(call('DepotMaintain','z',**params),tasks=tasks)
        self.append(1,call('Depot','z:depot')); self.history.dispatch()
        self.emit(10001,1,'Depot'); self.emit(10002,1,'Depot'); self.history.drained()
        self.history.skip('z:fight-0','stock_met'); self.history.skip_inventory('z','paused')
        self.history.evidence('z:depot','missing_receipt')
        self.history.finish('Completed',None)
        self.assertEqual([s['reason'] for s in self.latest()['steps']],['disabled','conditions','missing_receipt','stock_met','paused'])
        self.assertEqual([s.get('target') for s in self.latest()['steps']],[None,None,None,1,2])
        self.assertEqual(self.latest()['status'], 'unconfirmed')
        self.assertEqual(self.latest()['steps'][0]['kind'],'unknown')
        self.begin(); self.history.appending(self.task); self.history.finish('Failed',None)
        self.assertEqual(self.latest()['steps'][0]['reason'],'append')

    def test_file_limits_cap_each_identity_rows_and_steps_and_persist_oldest_eviction(self):
        with patch('app.run_reports.MAX_PER_IDENTITY',2), patch('app.run_reports.MAX_RUNS',3), patch('app.run_reports.MAX_STEPS',2):
            for identity in ('b'*64,self.identity,self.identity,self.identity):
                self.begin(*(call('Fight',str(i)) for i in range(3)), identity=identity)
                self.history.finish('Stopped',None)
            self.assertEqual(self.latest()['omitted'],1)
            self.assertEqual([r['id'] for r in read_run_history(self.path.read_bytes())],[f'{i:032x}' for i in (4,3,1)])
        with patch('app.run_reports.MAX_BYTES',1000):
            self.begin(); self.history.finish('Failed',None)
            self.assertEqual(len(read_run_history(self.path.read_bytes())), 1)

    def test_corrupt_duplicate_unknown_or_unsafe_records_are_preserved_and_writes_never_leak(self):
        self.begin(); self.history.finish('Failed',None)
        doc = json.loads(self.path.read_bytes())
        row = doc['runs'][0]
        raw = self.path.read_bytes()
        faults = [b'{bad', raw.replace(b'"version":1',b'"version":1,"version":1'), b'null']
        for fields in ({'secret':'private'}, {'status':'completed'}, {'id':'private'}, {'day':'2026-11-31'},
                       {'steps':[dict(row['steps'][0],id='private')]}, {'schedule':{'foo':1}}, {'reason':[]}, {'simulated':1}):
            faults.append(json.dumps({'version':1,'runs':[dict(row,**fields)]}).encode())
        for bad in faults:
            self.path.write_bytes(bad)
            broken = RunReports(self.path, self.events)
            self.assertFalse(broken.available)
            broken.begin('a'*32,self.identity,'2026-12-25',[],source='queue',simulated=False)
            self.assertEqual(self.path.read_bytes(),bad)
        self.path.write_bytes(raw)
        with patch('app.run_reports._replace_bytes',side_effect=PermissionError('private')):
            self.begin()
        self.assertEqual(self.path.read_bytes(),raw)
        self.assertFalse(self.history.available)
        self.assertNotIn('private',str(self.events.recent()))
