"""Parent-worker protocol; synthetic processes and locally generated identities only."""
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from app import web_recovery as recovery, web_supervisor as control, web_worker as worker
from app.default_profiles import build_default_profiles
from app.events import EventBus
from app.execution_ledger import ExecutionLedger
from app.notice_claims import NoticeClaims
from app.run_guard import RunGuard
from app.run_reports import RunReports
from app.schedule_policy import UNARMED_REVIEW
from app.scheduler import SchedulerService
from app.storage import ProfileStore
from app.web_lock import web_lease
from app.web_managed import HANDOFF, Managed, save
from app.web_snapshot import SnapshotError, read_source
from app.web_worker import StartupGate


class Supervisor(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / 'test'
        (self.root/'data').mkdir(parents=True)
        self.managed = Managed(self.root, 'test', 'b'*32)
        self.managed.verify(initialize=True)
        self.area = self.managed.workspace
        self.process = Mock()
        self.process.poll.return_value = None
        self.process.stdin.write.return_value = 1
        self.launch = self.enterContext(patch.object(control.subprocess, 'Popen', return_value=self.process))
        self.http = self.enterContext(patch.object(control.http.client, 'HTTPConnection'))

    def test_health_requires_exact_boot_version_instance_and_real_index_never_sends_bearer(self):
        def reply(raw, proof='secret'):
            response = Mock(status=200)
            response.getheader.side_effect = {'X-Web-Worker':proof,'Content-Type':'text/html'}.get
            response.read.return_value = raw
            context = Mock()
            context.__enter__ = Mock(return_value=response)
            context.__exit__ = Mock(return_value=False)
            return context
        client = self.http.return_value
        index = b'<script src="core/boot.js"></script>'
        state = dict(current='0.4.2', instance='test', managed=True, can_configure=True)
        for diff in ({'managed':False},{'current':'0.4.1'},{'instance':'production'},{'can_configure':False},{}):
            client.getresponse.side_effect = [reply(index),reply(json.dumps({**state,**diff}).encode())]
            self.assertEqual(control._probe(5555,self.managed,'secret','0.4.2'), not diff)
        for bogus in (reply(index,'elsewhere'),reply(b'blank')):
            client.getresponse.side_effect = [bogus]
            self.assertFalse(control._probe(5555,self.managed,'secret','0.4.2'))
        for call in client.request.call_args_list:
            self.assertEqual(call.kwargs['headers'], {'X-Web-Probe':self.managed.boot})
        self.launch.assert_not_called()

    def test_health_and_readiness_before_commit_and_tasks_after_commit(self):
        order = []
        def probe(port, managed, proof, expected):
            order.append('health')
            self.assertEqual(order, ['health'])
            save(self.area/'ready.json',dict(boot=managed.boot,proof=proof))
            return True
        def commit(root, workspace, *, alive, activate):
            self.assertTrue(alive())
            order.append('commit')
            activate()
        self.process.stdin.write.side_effect = lambda data: order.append(data) or len(data)
        with patch.object(control, '_probe', probe), patch.object(control.web_switch,'commit',side_effect=commit):
            self.assertIs(control._start(self.managed, 5555, '0.4.2', 'updated'), self.process)
        self.assertEqual(order,['health',b'u','commit',b'!'])
        self.assertEqual(self.launch.call_args.kwargs['cwd'], self.root)
        self.assertIn('-I',self.launch.call_args.args[0])
        self.assertFalse(self.process.stdin.close.called)

    def test_bad_ready_or_commit_stops_child_without_opening_gate(self):
        def wait(process, predicate):
            if not predicate():
                raise RuntimeError
        save(self.area/'ready.json',{'boot':self.managed.boot,'proof':'stale'})
        with patch.object(control, '_wait', wait), patch.object(control, '_probe', return_value=True), \
                patch.object(control.web_switch,'commit') as commit, self.assertRaises(RuntimeError):
            control._start(self.managed,5555,'0.4.2','updated')
        self.process.stdin.close.assert_called_once()
        self.process.stdin.write.assert_called_once_with(b'u')
        commit.assert_not_called()
        self.process.reset_mock()
        with patch.object(control, '_wait'), patch.object(control.web_switch,'commit',side_effect=ValueError), \
                self.assertRaises(ValueError):
            control._start(self.managed,5555,'0.4.2','updated')
        self.process.stdin.close.assert_called_once()
        self.process.stdin.write.assert_called_once_with(b'u')

    def test_supervisor_binds_resolved_spelling_before_provisioning(self):
        supplied = Path(str(self.root).swapcase()) if os.name == 'nt' else self.root
        with patch.dict(os.environ, MAA_WEB_ACCESS_TOKEN='fixture'), patch.object(control,'_run',return_value=0) as run:
            self.assertEqual(control.supervise(supplied,'test',5555),0)
        self.assertEqual(str(run.call_args.args[0]), str(self.root))

    def test_candidate_crash_rollback_before_retry_and_core_exit_does_not_reuse_request(self):
        phases, boots = [], []
        codes = iter((HANDOFF,75,0))
        def start(managed, port, expected, phase):
            phases.append(phase)
            boots.append(managed.boot)
            if phase=='updated':
                self.assertEqual(expected,'0.4.2')
                raise RuntimeError('bad candidate')
            self.assertEqual(expected,'0.4.1')
            child=Mock()
            child.wait.return_value=next(codes)
            return child
        with patch.object(control,'_start',start),patch.object(control,'read_source'), \
                patch.object(control,'program_version',side_effect=['0.4.1','0.4.2','0.4.1','0.4.1']), \
                patch.object(Managed,'consume',return_value=(b'zip','v0.4.2','sha')) as consume, \
                patch.object(control.web_switch,'pending',side_effect=[False,True,True]), \
                patch.object(control.web_switch,'install') as install,patch.object(control.web_switch,'rollback') as undo:
            self.assertEqual(control._run(self.root,'test',5555),0)
        self.assertEqual(phases,['idle','updated','rolled_back','idle'])
        self.assertEqual(len(set(boots)),4)
        consume.assert_called_once_with('0.4.1')
        install.assert_called_once_with(self.root,self.area,b'zip','v0.4.2','sha')
        undo.assert_called_once_with(self.root,self.area,restart=True)

    def test_changed_owner_at_final_check_cannot_receive_activation(self):
        def commit(root, workspace, *, alive, activate):
            save(workspace / 'owner.json', {'instance': 'production'})
            if alive():
                activate()
        with patch.object(control, '_wait'), patch.object(control.web_switch, 'commit', side_effect=commit), \
                self.assertRaises(SnapshotError):
            control._start(self.managed, 5555, '0.4.2', 'updated')
        self.process.stdin.write.assert_called_once_with(b'u')
        self.process.stdin.close.assert_called_once()

    def test_real_swap_reverts_program_and_keeps_gate_closed_when_claims_disappear_after_ready(self):
        from app import web_package
        from app.web_snapshot import digest
        from test_web_switch import OLD, TAG, distribution, program

        original = program(distribution(OLD))
        for name, content in original.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        data = self.root / 'data'
        (data / 'profiles').mkdir()
        save(data / 'profiles/sample.json', dict(name='sample', tasks=[]))
        scheduler = data / 'scheduler.json'
        save(scheduler, {'_runtime': {'fired': {'2026-06-01 10:00': [1]}}})
        raw = web_package.encode(distribution(TAG), TAG[1:])
        self.process.wait.return_value = HANDOFF
        candidate = Mock()
        candidate.poll.return_value = None
        candidate.stdin.write.return_value = 1
        self.launch.side_effect = [self.process, candidate]

        def ready(process, predicate):
            if process is candidate and process.stdin.write.called:
                save(scheduler, {'_runtime': {'fired': {}}})

        with patch.object(control, '_wait', ready), patch.object(Managed, 'consume', return_value=(raw, TAG, digest(raw))):
            with self.assertRaises(SnapshotError):
                control._run(self.root, 'test', 5555)
            # Even a fresh service-manager retry cannot start the old scheduler.
            with self.assertRaises(SnapshotError):
                control._run(self.root, 'test', 5555)
        candidate.stdin.write.assert_called_once_with(b'u')
        candidate.stdin.close.assert_called_once()
        self.assertEqual(self.launch.call_count, 2)
        self.assertTrue(control.web_switch.pending(self.area))
        self.assertEqual(read_source(self.root, data=False), original)
        self.assertEqual(json.loads(scheduler.read_bytes()), {'_runtime': {'fired': {}}})

    def test_pending_transaction_must_recover_before_reading_app_and_never_start_on_recovery_failure(self):
        (self.area/'switch').mkdir()
        with patch.object(control,'read_source',side_effect=AssertionError),self.assertRaises(ValueError):
            control._run(self.root,'test',5555)
        with patch.dict(os.environ, MAA_WEB_ACCESS_TOKEN=''), self.assertRaises(ValueError):
            control.supervise(self.root,'test',5555)
        with patch.dict(os.environ, MAA_WEB_ACCESS_TOKEN='fake'), patch.object(control,'_TRUSTED',self.root), self.assertRaises(ValueError):
            control.supervise(self.root,'test',5555)
        self.launch.assert_not_called()


class WorkerPostflight(unittest.TestCase):
    """Real read-only service loaders over synthetic files; no app.main, server or jobs."""
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / 'test'
        self.data = data = root / 'data'
        data.mkdir(parents=True)
        self.managed = Managed(root, 'test', 'b' * 32)
        self.managed.verify(initialize=True)
        self.enterContext(patch.object(worker, 'WEB_VERSION', '0.4.2'))
        self.store = ProfileStore(data / 'profiles')
        save(data / 'profiles/sample.json', dict(name='sample', tasks=[]))
        save(data / 'run_guard.json', dict(version=1, phase='idle'))
        save(data / 'execution_ledger.json', dict(profiles={'local': {}}))
        self.minute = '2026-06-01 10:00'
        entry = dict(scheduled_at=self.minute, slot_index=0, profile_name='sample')
        save(data / 'scheduler.json', dict(
            enabled=True, slots=[dict(profile_name='sample')], _require_revision=True,
            _runtime=dict(fired={'2026-06-01 09:00': [1]}, history=[
                dict(entry, status='interrupted'), dict(entry, slot_index=1, status='expired'),
                dict(entry, slot_index=2, status='review', message=UNARMED_REVIEW),
            ])))
        self.expected = recovery._hashes(read_source(root, program=False))
        events = EventBus()
        self.guard = RunGuard(data / 'run_guard.json')
        self.scheduler = SchedulerService(events, data / 'scheduler.json', guard=self.guard, profile_store=self.store)
        self.ledger = ExecutionLedger(data / 'execution_ledger.json', events)
        runner = SimpleNamespace(guard=self.guard, is_running=lambda: False, ledger=self.ledger,
                                 reports=RunReports(data / 'run_history.json', events))
        self.main = SimpleNamespace(
            PROJECT_ROOT=root, WEB_DIR=root / 'web', WEB_VERSION='0.4.2', app=SimpleNamespace(version='0.4.2'),
            _instance_lease=self.enterContext(web_lease(data)), profile_store=self.store, runner=runner,
            scheduler=self.scheduler, remote_service=SimpleNamespace(path=data / 'remote_control.json',
                                                                     state={'last_error': ''}),
            report_delivery=SimpleNamespace(_claims=NoticeClaims(data / 'report_claims.json')),
            web_update=SimpleNamespace(_file=data / 'web_update.json', outcome=Mock()), start_services=Mock())

    def initialize(self):
        worker._initialize(self.main, self.managed, 'updated', self.expected)

    def test_legacy_protocol_accepts_seeded_defaults_and_history_derived_claims(self):
        self.main.start_services.side_effect = lambda: self.store.ensure_defaults(build_default_profiles())
        self.initialize()
        self.main.start_services.assert_called_once_with()
        self.assertIn('daily-shoucai', self.store.list_names())
        self.assertEqual(self.scheduler._runtime.fired, {'2026-06-01 09:00': {1}, self.minute: {0}})
        self.assertEqual((self.data / 'run_guard.json').read_bytes(), b'{"phase": "idle", "version": 1}\n')

    def test_wrong_version_directory_blocked_guard_or_disabled_ledger_stop_before_seeding(self):
        for obj, key, changed in (
            (self.main.app, 'version', '0.4.1'), (self.main, 'WEB_VERSION', '0.4.1'),
            (self.main, 'PROJECT_ROOT', self.data), (self.store, 'root', self.data / 'other'),
            (self.scheduler, '_config_path', self.data / 'another.json'),
            (self.guard, '_review', {'reason': 'storage_error'}), (self.ledger, 'available', False),
            (self.ledger, 'path', self.data / 'another.json'), (self.main.runner, 'ledger', None),
            (self.main.runner.reports, 'available', False),
        ):
            with self.subTest(field=key), patch.object(obj, key, changed), self.assertRaises(SnapshotError):
                self.initialize()
        self.main.start_services.assert_not_called()

    def test_runtime_cannot_silently_fall_back_or_lose_claims_even_if_disk_is_intact(self):
        for obj, key, changed in (
            (self.scheduler._runtime, 'fired', {self.minute: {0}}),
            (self.scheduler._runtime, 'fired', {'2026-06-01 09:00': {1}}),
            (self.scheduler._runtime, 'history', []), (self.scheduler, '_require_revision', False),
            (self.scheduler._config, 'enabled', False), (self.scheduler, '_snapshots', {'unknown': {}}),
            (self.ledger, '_data', {'profiles': {}}),
        ):
            with self.subTest(field=key), patch.object(obj, key, changed), self.assertRaises(SnapshotError):
                self.initialize()
        with patch.object(self.store, 'load_versioned', side_effect=ValueError), self.assertRaises(ValueError):
            self.initialize()

    def test_no_recreation_of_missing_files_or_rewind_of_late_receipts(self):
        source = self.data / 'profiles/sample.json'
        original = source.read_bytes()
        source.unlink()
        with self.assertRaises(SnapshotError):
            self.initialize()
        self.main.start_services.assert_not_called()
        source.write_bytes(original)
        path = self.data / 'execution_ledger.json'
        self.main.start_services.side_effect = lambda: path.write_bytes(b'{"profiles":{"new":{}}}')
        with self.assertRaises(SnapshotError):
            self.initialize()
        self.assertEqual(path.read_bytes(), b'{"profiles":{"new":{}}}')

    def test_only_update_phase_uses_pending_switch(self):
        with self.assertRaises(SnapshotError):
            worker._initialize(self.main, self.managed, 'updated', None)
        with self.assertRaises(SnapshotError):
            worker._initialize(self.main, self.managed, 'idle', self.expected)
        self.main.start_services.assert_not_called()
        with patch.object(self.guard, '_review', {'reason': 'unknown'}):
            worker._initialize(self.main, self.managed, 'rolled_back', None)
        self.main.start_services.assert_called_once_with()


class WorkerGate(unittest.IsolatedAsyncioTestCase):
    async def test_no_api_calls_sockets_or_writes_before_commit_or_during_handoff(self):
        app = AsyncMock()
        send = AsyncMock()
        gate = StartupGate(app,'boot','proof')
        context = dict(type='http',path='/api/update/web/state',method='GET',headers=[(b'x-web-probe',b'boot')])
        for diff in ({'method':'POST'},{'headers':[]},{'path':'/api/status'},{'type':'websocket'}):
            await gate({**context,**diff},None,send)
        app.assert_not_awaited()
        with patch.dict(os.environ,MAA_WEB_ACCESS_TOKEN='fixture'):
            await gate(context,None,send)
        self.assertEqual(app.await_args.args[0]['headers'],[(b'authorization',b'Bearer fixture')])
        gate.live=True
        await gate({**context,'method':'PUT'},None,send)
        self.assertEqual(app.await_count,2)
        gate.handoff=True
        await gate(context,None,send)
        self.assertEqual(app.await_count,2)
        self.assertEqual(send.await_args_list[-2].args[0]['status'],503)
