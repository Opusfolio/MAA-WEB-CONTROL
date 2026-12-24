import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from app.events import EventBus
from app.maa_adapter import OfficialMaaAdapter
from app.models import AppendCall, Profile


class NativeIdle:
    def start(self):
        return True

    def running(self):
        return False

    def stop(self):
        return True


class CallbackBarrierTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.events = EventBus()
        self.adapter = OfficialMaaAdapter(Path(self.temp.name), Path(self.temp.name), python_dir=None, events=self.events, poll_interval=0)
        self.adapter._asst = NativeIdle()
        self.adapter._queued_ids = {17}

    async def test_mixed_switch_batch_never_starts_and_stop_resets_both_sets(self):
        self.adapter._asst.append_task = Mock(side_effect=[18, 19])
        self.adapter._asst.start = Mock(return_value=True)
        wake = AppendCall(task_id="wake", type="StartUp", params={"account_name": "demo"})
        await self.adapter.append_task(wake)
        with self.assertRaisesRegex(RuntimeError, "单独"):
            await self.adapter.start(wait=False)
        self.adapter._asst.start.assert_not_called()
        await self.adapter.stop()
        self.assertFalse(self.adapter._queued_ids or self.adapter._queued_switches)
        await self.adapter.append_task(wake)
        await self.adapter.start(wait=False)
        self.adapter._handle_callback(10002, '{"taskid":19,"taskchain":"StartUp"}')
        self.assertEqual(self.adapter.uncertain_reason, "missing_receipt")
        self.assertFalse(self.adapter.task_completed(19))
        await self.adapter.stop()

    async def test_native_idle_does_not_finish_before_matching_callbacks_are_consumed(self):
        job = asyncio.create_task(self.adapter.start())
        await asyncio.sleep(.02)
        self.assertFalse(job.done())
        self.adapter._handle_callback(3, json.dumps({"finished_tasks": [16]}))
        await asyncio.sleep(.02)
        self.assertFalse(job.done())
        self.adapter._handle_callback(10000, json.dumps({"taskid": 17}))
        self.adapter._handle_callback(3, json.dumps({"finished_tasks": [17]}))
        self.assertTrue(await asyncio.wait_for(job, 1))
        self.assertEqual(self.adapter.task_chain_status, "Failed")
        self.assertEqual(self.events.recent()[-2].detail["details"]["finished_tasks"], [17])
        self.assertEqual(self.events.recent()[-1].type, "maa.task_chain.error")
        self.assertIsNone(self.adapter.uncertain_reason)

    async def test_missing_terminal_is_failure_not_success(self):
        with patch("app.maa_adapter.CALLBACK_DRAIN_TIMEOUT_SECONDS", .03):
            with self.assertRaises(RuntimeError):
                await self.adapter.start()
        self.assertEqual(self.adapter.uncertain_reason, "missing_receipt")

    async def test_drain_without_all_individual_receipts_blocks_restart_even_after_stop(self):
        self.adapter._queued_ids.add(18)
        await self.adapter.start(wait=False)
        self.adapter._handle_callback(10002, '{"taskid":17}')
        self.adapter._handle_callback(3, '{"taskid":18,"finished_tasks":[17,18]}')
        with self.assertRaises(RuntimeError):
            await self.adapter.wait_until_idle()
        await self.adapter.stop()
        self.assertEqual(self.adapter.uncertain_reason, "missing_receipt")
        self.assertFalse(self.adapter.completed_with_errors)
        self.assertFalse(self.adapter.restart_required)
        self.adapter._queued_ids.add(19)
        with self.assertRaises(RuntimeError):
            await self.adapter.start(wait=False)

    async def test_partial_success_requires_complete_queue_and_correct_task_ids(self):
        self.adapter._queued_ids.add(18)
        await self.adapter.start(wait=False)
        for message, task_id in ((10000, 17), (10002, 42), (10002, 18)):
            self.adapter._handle_callback(message, json.dumps({"taskid": task_id}))
        self.assertFalse(self.adapter.completed_with_errors)
        self.assertFalse(self.adapter.task_completed(42))
        self.assertFalse(self.adapter.task_completed(17))
        self.assertTrue(self.adapter.task_completed(18))
        self.adapter._handle_callback(3, json.dumps({"finished_tasks": [17, 18]}))
        await asyncio.wait_for(self.adapter.wait_until_idle(), 1)
        self.assertTrue(self.adapter.completed_with_errors)
        self.adapter._queued_ids.add(19)
        await self.adapter.start(wait=False)
        self.assertFalse(self.adapter.completed_with_errors)
        self.assertFalse(self.adapter.task_completed(18))
        await self.adapter.stop()

    async def test_native_fatal_error_followed_by_stopped_keeps_failure(self):
        await self.adapter.start(wait=False)
        self.adapter._handle_callback(10000, json.dumps({"taskid": 17, "details": {"error": "OutOfMemory"}}))
        self.adapter._handle_callback(10004, json.dumps({"taskid": 17}))
        with self.assertRaises(RuntimeError):
            await asyncio.wait_for(self.adapter.wait_until_idle(), 1)
        self.assertEqual(self.adapter.task_chain_status, "Failed")
        self.assertEqual(self.adapter.uncertain_reason, "missing_receipt")

    async def test_stop_clears_unstarted_ids_before_next_native_queue(self):
        await self.adapter.stop()
        self.assertEqual(self.adapter._queued_ids, set())
        self.adapter._queued_ids = {18}
        await self.adapter.start(wait=False)
        self.adapter._handle_callback(10002, json.dumps({"taskid": 18}))
        self.adapter._handle_callback(3, json.dumps({"taskid": 18, "finished_tasks": [18]}))
        await asyncio.wait_for(self.adapter.wait_until_idle(), 1)
        self.assertTrue(self.adapter.task_completed(18))
        self.assertFalse(self.adapter.task_completed(17))
        self.assertEqual(self.adapter.task_chain_status, "Completed")

    async def test_explicit_stop_before_native_task_start_does_not_require_nonexistent_callback(self):
        await self.adapter.start(wait=False)
        await self.adapter.stop()
        await asyncio.wait_for(self.adapter.wait_until_idle(), 1)
        self.assertEqual(self.adapter.task_chain_status, "Stopped")
        self.assertFalse(self.adapter._faulted)

    async def test_actual_disconnect_from_native_thread_and_reconnect_ignore_old_handle(self):
        old = self.adapter._build_callback(NativeIdle)
        self.adapter._connected = True
        self.adapter._asst.running = lambda: True
        self.adapter._poll_interval = 60
        await self.adapter.start(wait=False)
        job = asyncio.create_task(self.adapter.wait_until_idle())
        await asyncio.to_thread(old, 2, b'{"what":"Reconnecting"}')
        await asyncio.to_thread(old, 2, b'{"what":"Reconnected"}')
        self.assertFalse(job.done())
        await asyncio.to_thread(old, 2, b'{"what":"Disconnect"}')
        with self.assertRaises(RuntimeError):
            await asyncio.wait_for(job, 1)
        self.assertFalse(self.adapter.is_connected)
        self.adapter._asst.running = lambda: False
        await self.adapter.stop()
        self.assertEqual(self.adapter.uncertain_reason, "disconnected")
        with patch.object(self.adapter, "_connect_with_retry", return_value=True):
            self.assertTrue(await self.adapter.connect(Profile(name="daily")))
        self.adapter._queued_ids = {17}  # new handle reuses an ID
        await self.adapter.start(wait=False)
        for message, detail in ((5, b'{}'), (2, b'{"what":"Disconnect"}'), (10000, b'{"taskid":17}')):
            await asyncio.to_thread(old, message, detail)
        self.assertIsNone(self.adapter.uncertain_reason)
        self.assertIsNone(self.adapter.task_chain_status)
        received = []
        self.events.add_listener(lambda event: received.append(event.type))
        callback = self.adapter._build_callback(NativeIdle)
        await asyncio.to_thread(callback, 10002, b'{"taskid":17}')
        await asyncio.to_thread(callback, 3, b'{"finished_tasks":[17]}')
        await asyncio.wait_for(self.adapter.wait_until_idle(), 1)
        self.assertEqual(received, ["maa.callback", "maa.task_chain.completed"] * 2)
        self.assertEqual(self.adapter.task_chain_status, "Completed")

    async def test_unconfirmed_stop_requires_service_restart(self):
        await self.adapter.start(wait=False)
        self.adapter._asst.stop = lambda: False
        with self.assertRaises(RuntimeError):
            await self.adapter.stop()
        self.assertTrue(self.adapter.restart_required)
        self.assertEqual(self.adapter.uncertain_reason, "stop_failed")
        with patch.object(self.adapter, "_connect_with_retry") as connect:
            with self.assertRaisesRegex(RuntimeError, "重启"):
                await self.adapter.connect(Profile(name="daily"))
            connect.assert_not_called()

    async def test_capture_requires_success_callback_and_never_reads_a_new_instance(self):
        class CaptureNative(NativeIdle):
            _Asst__lib = Mock()
            _Asst__ptr = 123
        native = CaptureNative()
        self.adapter._asst = native
        self.adapter._loop = asyncio.get_running_loop()
        self.adapter.connection_target = ("adb", "one", "Official")
        native._Asst__lib.AsstAsyncScreencap.return_value = 99
        with patch.object(self.adapter, "_read_image", new_callable=AsyncMock) as read:
            job = asyncio.create_task(self.adapter.capture_image())
            await asyncio.sleep(.02)
            self.adapter._handle_callback(4, json.dumps({"what": "Screencap", "async_call_id": 99, "details": {"ret": False}}))
            with self.assertRaisesRegex(RuntimeError, "未发送缓存"):
                await job
            read.assert_not_awaited()
            job = asyncio.create_task(self.adapter.capture_image())
            await asyncio.sleep(.02)
            self.adapter._asst = NativeIdle()
            self.adapter._handle_callback(4, json.dumps({"what": "Screencap", "async_call_id": 99, "details": {"ret": True}}))
            with self.assertRaisesRegex(RuntimeError, "连接已改变"):
                await job
            read.assert_not_awaited()
        self.assertEqual(native._Asst__lib.AsstAsyncScreencap.call_args.args, (123, False))
