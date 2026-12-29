"""Parent-worker protocol; synthetic processes and locally generated identities only."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

from app import web_supervisor as control
from app.web_managed import HANDOFF, Managed, save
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
        undo.assert_called_once_with(self.root,self.area)

    def test_pending_transaction_must_recover_before_reading_app_and_never_start_on_recovery_failure(self):
        (self.area/'switch').mkdir()
        with patch.object(control,'read_source',side_effect=AssertionError),self.assertRaises(ValueError):
            control._run(self.root,'test',5555)
        with patch.dict(os.environ, MAA_WEB_ACCESS_TOKEN=''), self.assertRaises(ValueError):
            control.supervise(self.root,'test',5555)
        with patch.dict(os.environ, MAA_WEB_ACCESS_TOKEN='fake'), patch.object(control,'_TRUSTED',self.root), self.assertRaises(ValueError):
            control.supervise(self.root,'test',5555)
        self.launch.assert_not_called()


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
