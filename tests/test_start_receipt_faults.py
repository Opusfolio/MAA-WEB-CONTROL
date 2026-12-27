"""Offline start faults: an idle core does not prove it never ran."""
import json
import tempfile
import unittest
from pathlib import Path

from app.events import EventBus
from app.maa_adapter import OfficialMaaAdapter
from app.models import AppendCall
from app.run_guard import ReviewRequired, RunGuard
from app.runner import MaaRunnerService


class FakeCore:
    def __init__(self, receipt):
        self.receipt = receipt
        self.calls = []

    def append_task(self, kind, params):
        return 17

    def start(self):
        self.calls.append('start')  # observable side effect before returning the receipt
        return self.receipt

    def stop(self):
        self.calls.append('stop')
        return True

    def running(self):
        self.calls.append('running')
        return False


class StartReceiptFaults(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'marker.json'
        self.call = AppendCall(task_id='tool', type='Depot', params={})

    def runner(self, core):
        adapter = OfficialMaaAdapter(self.path.parent, self.path.parent)
        adapter._asst = core
        adapter._connected = True
        return MaaRunnerService(adapter, EventBus(), guard=RunGuard(self.path))

    async def test_missing_start_survives_cleanup_restart_and_ack_without_replay(self):
        core = FakeCore(None)
        runner = self.runner(core)
        with self.assertRaises(RuntimeError) as failure:
            await runner.run_external(None, self.call)
        self.assertEqual(core.calls, ['start', 'stop', 'running'])
        self.assertEqual(json.loads(self.path.read_bytes())['phase'], 'review')
        self.assertIsInstance(failure.exception, ReviewRequired)
        review = runner.status().review
        self.assertEqual(review['reason'], 'missing_receipt')
        with self.assertRaises(ReviewRequired):
            await runner.run_external(None, self.call)
        restarted = self.runner(core)
        current = restarted.status().review
        self.assertEqual(current['reason'], 'missing_receipt')
        with self.assertRaises(ReviewRequired):
            restarted.acknowledge_review(review['id'])
        with self.assertRaises(ReviewRequired):
            await restarted.run_external(None, self.call)
        restarted.acknowledge_review(current['id'])
        self.assertFalse(RunGuard(self.path).blocked)
        self.assertEqual(core.calls, ['start', 'stop', 'running'])

    async def test_native_start_requires_an_exact_boolean_or_binary_integer(self):
        for receipt in (None, '', 'false', 0.0, 1.0, -1, 2, [], object()):
            with self.subTest(receipt=receipt):
                adapter = self.runner(FakeCore(receipt)).adapter
                await adapter.append_task(self.call)
                with self.assertRaises(RuntimeError):
                    await adapter.start(wait=False)
                self.assertTrue(await adapter.stop())
                self.assertEqual(adapter.uncertain_reason, 'missing_receipt')
        for receipt in (False, True, 0, 1):
            with self.subTest(receipt=receipt):
                adapter = self.runner(FakeCore(receipt)).adapter
                await adapter.append_task(self.call)
                self.assertIs(await adapter.start(wait=False), bool(receipt))
                self.assertTrue(await adapter.stop())
                self.assertIsNone(adapter.uncertain_reason)

    async def test_explicit_rejection_with_confirmed_stop_is_not_uncertain(self):
        for receipt in (False, 0):
            with self.subTest(receipt=receipt):
                core = FakeCore(receipt)
                runner = self.runner(core)
                with self.assertRaisesRegex(RuntimeError, 'MaaCore start failed'):
                    await runner.run_external(None, self.call)
                self.assertEqual(core.calls, ['start', 'stop', 'running'])
                self.assertIsNone(runner.status().review)
                self.assertFalse(RunGuard(self.path).blocked)
