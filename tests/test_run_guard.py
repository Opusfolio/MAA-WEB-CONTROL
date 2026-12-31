import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from app.run_guard import ReviewRequired, RunGuard


class RunGuardStorageTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.marker = Path(folder.name) / "guard.json"
        self.guard = RunGuard(self.marker)

    def test_only_an_accepted_run_creates_a_marker_and_restart_never_auto_resumes(self):
        self.guard.check()
        self.assertFalse(self.marker.exists())
        run_id = self.guard.begin()
        self.assertRegex(run_id, r"^[a-f0-9]{32}$")
        raw = self.marker.read_bytes()
        self.assertEqual(set(json.loads(raw)), {"version", "phase", "id", "since"})
        self.assertEqual(json.loads(raw)["id"], run_id)
        with self.assertRaises(RuntimeError):
            self.guard.begin()
        boot = RunGuard(self.marker)
        self.assertTrue(boot.blocked)
        review = boot.review(idle=True)
        self.assertEqual(review["reason"], "interrupted")
        self.assertNotEqual(review["id"], run_id)
        with self.assertRaises(ReviewRequired):
            boot.begin()
        with self.assertRaises(ReviewRequired):
            boot.acknowledge(run_id, idle=True)
        self.assertEqual(self.marker.read_bytes(), raw)
        boot.acknowledge(review["id"], idle=True)
        self.assertIsNone(RunGuard(self.marker).review(idle=True))
        self.assertEqual(json.loads(self.marker.read_bytes()), {"version": 1, "phase": "idle"})
        with self.assertRaises(ReviewRequired):
            boot.acknowledge(review["id"], idle=True)

    def test_acknowledgement_requires_same_record_same_process_and_idle(self):
        self.guard.begin()
        self.guard.protect("disconnected")
        self.guard.protect("stop_failed")
        record = self.guard.review(idle=False)
        self.assertFalse(record["can_acknowledge"])
        self.assertEqual(record["reason"], "disconnected")
        for idle in (False, True):
            with self.assertRaises(ReviewRequired):
                self.guard.acknowledge(record["id"], idle=idle)
        self.guard.finish()
        boot = RunGuard(self.marker)
        latest = boot.review(idle=True)
        self.assertEqual(latest["reason"], "disconnected")
        self.assertNotEqual(latest["id"], record["id"])
        with self.assertRaises(ReviewRequired):
            boot.acknowledge(record["id"], idle=True)
        with self.assertRaises(ReviewRequired):
            boot.acknowledge(latest["id"], idle=False)
        boot.acknowledge(latest["id"], idle=True)
        self.assertFalse(boot.blocked)

    def test_queued_requests_are_invalid_after_fast_ack_even_before_the_next_run(self):
        old = self.guard.epoch
        self.guard.begin()
        self.guard.protect("timeout")
        during = self.guard.epoch
        self.guard.finish()
        self.guard.acknowledge(self.guard.review(idle=True)["id"], idle=True)
        for stale in (old, during):
            with self.assertRaises(ReviewRequired):
                self.guard.check(stale)
        self.guard.check(self.guard.epoch)
        self.guard.begin()
        self.guard.finish()
        self.assertIsNone(RunGuard(self.marker).review(idle=True))

    def test_observed_idle_token_is_single_use_and_not_reissued_after_ack_or_restart(self):
        first = self.guard.start_token
        self.guard.check_start(first)
        self.guard.check_start(first)  # Preflight or 428 did not dispatch.
        self.guard.begin()
        self.assertIsNone(self.guard.start_token)
        with self.assertRaises(ReviewRequired):
            self.guard.check_start(first)
        self.guard.finish()
        second = self.guard.start_token
        self.guard.check_start(second)
        with self.assertRaises(ReviewRequired):
            self.guard.check_start(first)
        self.guard.protect("timeout")
        self.guard.acknowledge(self.guard.review(idle=True)["id"], idle=True)
        with self.assertRaises(ReviewRequired):
            self.guard.check_start(second)
        with self.assertRaises(ReviewRequired):
            RunGuard(self.marker).check_start(self.guard.start_token)
        self.guard.check_start(None)  # Legacy clients, not a bypass for an active pause.

    def test_corruption_is_blocked_without_leaking_or_replacing_contents(self):
        for raw in (b"", b"{", b"\xff", b"null", b"[]", b'{"version":true,"phase":"idle"}',
                    b'{"version":1,"phase":"running","phase":"idle"}', b"[" * 1200,
                    b'{"version":1,"phase":"idle","secret":"credential"}', b"z" * 3000,
                    b'{"version":1,"phase":"review","reason":[]}',
                    b'{"version":1,"phase":"running","id":null,"since":1}'):
            with self.subTest(prefix=raw[:30]):
                self.marker.write_bytes(raw)
                boot = RunGuard(self.marker)
                with self.assertRaises(ReviewRequired):
                    boot.begin()
                review = boot.review(idle=True)
                self.assertEqual(review["reason"], "storage_error")
                self.assertNotIn("credential", repr(review))
                self.assertIsNone(review["since"])
                self.assertEqual(self.marker.read_bytes(), raw)

    def test_cannot_begin_if_replace_fails_and_temporary_file_is_removed(self):
        with patch("app.run_guard._replace_with_retry", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(ReviewRequired, "任务未启动"):
                self.guard.begin()
        self.assertEqual(list(self.marker.parent.iterdir()), [])
        self.assertEqual(self.guard.review(idle=True)["reason"], "storage_error")

    def test_uncertain_marker_write_failure_leaves_running_marker_and_failed_ack_stays_blocked(self):
        self.guard.begin()
        raw = self.marker.read_bytes()
        with patch("app.run_guard.os.fsync", side_effect=OSError("disk error")):
            self.guard.protect("missing_receipt")
            self.guard.finish()
            with self.assertRaises(ReviewRequired):
                self.guard.acknowledge(self.guard.review(idle=True)["id"], idle=True)
        self.assertTrue(self.guard.blocked)
        self.assertEqual(self.marker.read_bytes(), raw)
        self.assertTrue(RunGuard(self.marker).blocked)
        self.assertEqual(list(self.marker.parent.iterdir()), [self.marker])

    def test_failure_to_save_clean_end_is_not_ignored(self):
        self.guard.begin()
        with patch("app.run_guard._replace_with_retry", side_effect=OSError()):
            self.guard.finish()
        self.assertEqual(self.guard.review(idle=True)["reason"], "storage_error")
        self.assertTrue(RunGuard(self.marker).blocked)

    def test_review_copy_and_reason_whitelist(self):
        self.guard.begin()
        self.guard.protect("arbitrary exception with credentials")
        self.guard.finish()
        self.guard.review(idle=True)["id"] = "modified"
        self.assertNotIn(b"credentials", self.marker.read_bytes())
        self.assertEqual(self.guard.review(idle=True)["reason"], "unknown")
        self.assertNotEqual(self.guard.review(idle=True)["id"], "modified")


class NativeStartSafetyTest(unittest.IsolatedAsyncioTestCase):
    def adapter(self, status="Completed"):
        return SimpleNamespace(task_chain_status=status, start=AsyncMock(return_value=True), uncertain_reason=None)

    async def execute(self, guard, adapter, **kwargs):
        return await guard.execute(adapter, stopped=lambda: False, **kwargs)

    async def test_only_explicit_terminal_states_are_normal(self):
        for status in ("Completed", "Failed", "Stopped"):
            guard = RunGuard()
            adapter = self.adapter(status)
            self.assertEqual(await self.execute(guard, adapter), status)
            self.assertFalse(guard.blocked)
            adapter.start.assert_awaited_once_with()

    async def test_missing_or_unexpected_status_never_succeeds_or_retries(self):
        for status in (None, "Running", "Idle", "", "AllTasksCompleted"):
            guard = RunGuard()
            adapter = self.adapter(status)
            for _ in range(2):
                with self.assertRaises(ReviewRequired):
                    await self.execute(guard, adapter)
            self.assertEqual(guard.review(idle=True)["reason"], "missing_receipt")
            adapter.start.assert_awaited_once()

    async def test_no_ambiguous_start_even_with_completed_status_and_second_request(self):
        for receipt in (None, 'false', 2, 0.0, 1.0, [], object()):
            for started in (None, Mock()):
                with self.subTest(receipt=receipt, external=started is not None):
                    adapter = self.adapter('Completed')
                    adapter.start.return_value = receipt
                    guard = RunGuard()
                    for _ in range(2):
                        with self.assertRaises(ReviewRequired):
                            await self.execute(guard, adapter, started=started)
                    self.assertEqual(guard.review(idle=True)['reason'], 'missing_receipt')
                    adapter.start.assert_awaited_once()
                    if started is not None:
                        started.assert_not_called()

    async def test_missing_startup_receipt_is_not_an_ordinary_login_failure(self):
        for receipt in (None, 8, 9):
            guard = RunGuard()
            adapter = self.adapter()
            if receipt is not None:
                adapter.task_completed = lambda task_id: task_id == receipt
            if receipt != 9:
                with self.assertRaises(ReviewRequired):
                    await self.execute(guard, adapter, require_task=9)
                self.assertTrue(guard.blocked)
            else:
                self.assertEqual(await self.execute(guard, adapter, require_task=9), "Completed")
                self.assertFalse(guard.blocked)

    async def test_no_handshake_if_start_fails_or_if_stopped_before_start(self):
        adapter = self.adapter()
        guard = RunGuard()
        handshake = Mock()
        self.assertEqual(await guard.execute(adapter, started=handshake, stopped=lambda: True), "Stopped")
        adapter.start.assert_not_awaited()
        adapter.start.return_value = False
        with self.assertRaisesRegex(RuntimeError, "start failed"):
            await self.execute(guard, adapter, started=handshake)
        self.assertFalse(guard.blocked)
        handshake.assert_not_called()

    async def test_external_start_handshake_is_not_a_success_receipt(self):
        adapter = self.adapter()
        guard = RunGuard()
        handshake = asyncio.Event()
        finish = asyncio.Event()
        adapter.wait_until_idle = finish.wait
        job = asyncio.create_task(self.execute(guard, adapter, started=handshake.set))
        await asyncio.wait_for(handshake.wait(), 1)
        self.assertFalse(job.done())
        adapter.start.assert_awaited_once_with(wait=False)
        adapter.uncertain_reason = "disconnected"
        finish.set()
        with self.assertRaises(ReviewRequired):
            await job
        self.assertEqual(guard.review(idle=True)["reason"], "disconnected")

    async def test_native_exceptions_block_against_rollover_without_leaking_raw_text(self):
        for reason in (None, "disconnected", "missing_receipt", "stop_failed", "gpu_device_removed", "out_of_memory"):
            guard = RunGuard()
            adapter = self.adapter()
            async def fail():
                adapter.uncertain_reason = reason
                raise OSError("sensitive endpoint")
            adapter.start.side_effect = fail
            with self.assertRaises(ReviewRequired) as caught:
                await self.execute(guard, adapter)
            self.assertNotIn("endpoint", str(caught.exception))
            self.assertEqual(guard.review(idle=True)["reason"], reason or "unknown")

    async def test_disconnect_during_append_prevents_start(self):
        guard = RunGuard()
        adapter = self.adapter()
        adapter.uncertain_reason = "disconnected"
        with self.assertRaises(ReviewRequired):
            await self.execute(guard, adapter)
        adapter.start.assert_not_awaited()
