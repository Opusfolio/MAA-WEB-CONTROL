"""Fault drills without loading the API, application data directory or a native library."""
import asyncio
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from app.callback_safety import CallbackBarrier
from app.run_guard import ReviewRequired, RunGuard


class SimulatedCore:
    """Inject callback bytes' decoded shape into the actual queue barrier."""

    def __init__(self):
        self.starts = 0
        self.batch = CallbackBarrier([17, 18])
        self.running = True

    @property
    def task_chain_status(self):
        return self.batch.status

    @property
    def uncertain_reason(self):
        return self.batch.reason

    async def start(self, *, wait):
        assert not wait
        self.starts += 1
        return True

    async def wait_until_idle(self):
        await self.batch.wait(lambda: self.running, poll=.01, timeout=.06)


class GuardRecoveryDrills(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "hold.json"

    def test_abrupt_child_exit_then_restart_and_explicit_review(self):
        # Exit only the isolated helper, between marker commit and normal cleanup.
        helper = """
import os,sys
from pathlib import Path
from app.run_guard import RunGuard
RunGuard(Path(sys.argv[1])).begin()
os._exit(73)
"""
        result = subprocess.run([sys.executable, "-B", "-c", helper, str(self.path)], timeout=10,
                                cwd=Path(__file__).resolve().parents[1], capture_output=True)
        self.assertEqual(result.returncode, 73, result.stderr)
        recovered = RunGuard(self.path)
        with self.assertRaises(ReviewRequired):
            recovered.begin()
        review = recovered.review(idle=True)
        self.assertEqual(review["reason"], "interrupted")
        previous = self.path.read_bytes()
        with self.assertRaises(ReviewRequired):
            recovered.acknowledge(review["id"], idle=False)
        self.assertEqual(self.path.read_bytes(), previous)
        recovered.acknowledge(review["id"], idle=True)
        self.assertFalse(RunGuard(self.path).blocked)

    async def launch(self, guard, core):
        guard.begin()
        handshake = asyncio.Event()
        job = asyncio.create_task(guard.execute(core, started=handshake.set, stopped=lambda: False))
        await asyncio.wait_for(handshake.wait(), .8)
        return job

    async def test_callback_gaps_and_disconnect_survive_a_second_boot(self):
        expected = {"disconnect": "disconnected", "partial": "missing_receipt", "stale": "missing_receipt",
                    "OutOfMemory": "out_of_memory", "GpuDeviceRemoved": "gpu_device_removed"}
        for fault, reason in expected.items():
            with self.subTest(fault=fault):
                guard = RunGuard(self.path)
                core = SimulatedCore()
                job = await self.launch(guard, core)
                core.batch.accept(10002, {"taskid": 17})
                if fault == "disconnect":
                    # A native disconnect is terminal even if running() still says true.
                    core.batch.accept(2, {"what": "Disconnect"})
                elif fault == "partial":
                    core.running = False
                    core.batch.accept(3, {"taskid": 18, "finished_tasks": [17, 18]})
                elif fault == "stale":
                    core.running = False
                    core.batch.accept(10002, {"taskid": 18})
                    core.batch.accept(3, {"taskid": 7, "finished_tasks": [6, 7]})
                else:
                    core.batch.accept(10000, {"taskid": 18, "details": {"error": fault}})
                    core.batch.accept(10004, {"taskid": 18})
                with self.assertRaises(ReviewRequired):
                    await asyncio.wait_for(job, .8)
                guard.finish()
                restarted = RunGuard(self.path)
                review = restarted.review(idle=True)
                self.assertEqual(review["reason"], reason)
                with self.assertRaises(ReviewRequired):
                    restarted.begin()
                restarted.acknowledge(review["id"], idle=True)
                self.assertEqual(core.starts, 1)

    async def test_transient_reconnect_and_complete_mixed_receipts_need_no_manual_reset(self):
        guard = RunGuard(self.path)
        core = SimulatedCore()
        job = await self.launch(guard, core)
        core.batch.accept(2, {"what": "Reconnecting"})
        core.batch.accept(2, {"what": "Reconnected"})
        core.batch.accept(10000, {"taskid": 17})
        core.batch.accept(10002, {"taskid": 18})
        core.batch.accept(3, {"taskid": 18, "finished_tasks": [17, 18]})
        core.running = False
        self.assertEqual(await asyncio.wait_for(job, .8), "Failed")
        self.assertTrue(core.batch.completed_with_errors)
        guard.finish()
        self.assertFalse(RunGuard(self.path).blocked)
