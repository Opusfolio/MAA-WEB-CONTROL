"""Protocol tests without a framework install, native library, device or subprocess."""

import asyncio
import itertools
import unittest
from unittest.mock import Mock

from app.callback_safety import CallbackBarrier


class CallbackSafetyTest(unittest.TestCase):
    def test_blackflow_explicit_failure_stop_needs_active_chain_and_exact_result(self):
        chain = dict(taskid=1, taskchain="Roguelike")
        info = dict(chain, what="BlackFlowStrategyResult", details={"succeeded":False, "next_action":"stop_run"})
        batch = CallbackBarrier([1, 2])
        self.assertFalse(batch.accept(20003, info))
        batch.accept(10001, chain)
        for data in (None, [], {}, {"succeeded":False}, {"succeeded":0,"next_action":"stop_run"},
                     {"succeeded":False,"next_action":"restart_current_run"},
                     {"succeeded":True,"next_action":"stop_run"}):
            batch.accept(20003, dict(info, details=data))
        batch.accept(20002, info)
        batch.accept(20003, dict(info, taskid=2))
        batch.accept(20003, dict(info, taskchain="Fight"))
        self.assertFalse(batch.task_issues)
        self.assertTrue(batch.accept(20003, info))
        self.assertEqual(batch.task_issues, {1:"blackflow_stopped"})
        self.assertFalse(batch.accept(20003, info))
        self.assertIsNone(batch.status)
        batch.accept(10004, chain)
        self.assertEqual(batch.status, "Stopped")

    def test_blackflow_reward_miss_is_not_a_failed_recognition(self):
        chain = dict(taskid=1, taskchain="Roguelike")
        for status in ("reward_page_missing", "reward_recognition_failed", "reward_unrecognized"):
            batch = CallbackBarrier([1])
            batch.accept(10001, chain)
            for value in ("reward_missed", "reward_picked", "completed", None, []):
                batch.accept(20003, dict(chain, what="BlackFlowStartRun", details={"status":value}))
            self.assertFalse(batch.task_issues)
            batch.accept(20003, dict(chain, what="BlackFlowStartRun", details={"status":status}))
            self.assertEqual(batch.task_issues, {1:"blackflow_reward"})

    def test_theme_lock_requires_completed_native_node_and_live_owner(self):
        batch = CallbackBarrier([1, 2])
        chain = dict(taskid=1, taskchain='SwitchTheme')
        node = dict(task='SwitchThemeByNameLockedTheme', action='DoNothing')
        data = dict(chain, subtask='ProcessTask', details=node)
        self.assertFalse(batch.accept(20002, data))
        batch.accept(10001, chain)
        batch.accept(20001, data)
        batch.accept(20002, dict(data, taskid=2))
        batch.accept(20002, dict(data, taskchain='Fight'))
        batch.accept(20002, dict(data, subtask='OtherTask'))
        batch.accept(20002, dict(data, details=dict(node, action='ClickSelf')))
        batch.accept(20002, dict(data, details=dict(node, task='SwitchThemeByNameAlreadySet')))
        self.assertFalse(batch.task_issues)
        self.assertTrue(batch.accept(20002, data))
        self.assertFalse(batch.accept(20002, data))
        self.assertEqual(batch.task_issues, {1:'theme_locked'})
        self.assertIsNone(batch.status)
        self.assertTrue(batch.accept(10004, chain))
        self.assertEqual(batch.status, 'Stopped')

    def test_save_mismatch_requires_active_exact_node_and_does_not_replace_native_receipts(self):
        batch = CallbackBarrier([1,2])
        chain = {'taskid':1,'taskchain':'Reclamation'}
        data = {**chain,'subtask':'ProcessTask','details':{'action':'DoNothing','task':'PIS-Commence'}}
        self.assertFalse(batch.accept(20001,data))
        batch.accept(10001,chain)
        self.assertFalse(batch.accept(20001,{**data,'taskid':2}))
        for extra in ({'taskchain':'Fight'}, {'subtask':'OtherTask'},
                      {'details':{'action':'ClickSelf','task':'PIS-Commence'}},
                      {'details':{'action':'DoNothing','task':'Other@PNS-Resume'}},
                      {'details':{'action':'DoNothing','task':'PIS-Resume'}}):
            batch.accept(20001,{**data,**extra})
        batch.accept(20002,data)
        self.assertEqual(batch.task_issues,{})
        self.assertTrue(batch.accept(20001,data))
        self.assertFalse(batch.accept(20001,data))
        self.assertIsNone(batch.status)
        self.assertTrue(batch.accept(10002,chain))
        self.assertFalse(batch.accept(20001,data))
        self.assertEqual(batch.status,'Failed')
        self.assertFalse(batch.task_completed(1))
        self.assertFalse(batch.accept(10000,chain))
        self.assertEqual(batch.reason,'missing_receipt')

    def test_post_battle_disconnect_must_be_a_live_stop_and_never_a_login_or_a_candidate(self):
        chain = {"taskid":1, "taskchain":"Fight"}
        stop = {"task":"OfflineConfirmAfterBattle", "action":"Stop"}
        event = {**chain, "subtask":"ProcessTask", "details":stop}
        for kind in ("Fight", "Mall", "Copilot", "Custom"):
            batch = CallbackBarrier([1, 2])
            data = {**event, "taskchain":kind}
            self.assertFalse(batch.accept(20001, data))
            batch.accept(10001, {**chain, "taskchain":kind})
            for patch in ({"taskid":2}, {"taskid":True}, {"taskid":None}, {"taskchain":"wrong"},
                          {"subtask":"other"}, {"details":None}, {"details":{**stop, "action":"ClickSelf"}},
                          {"details":{**stop, "task":"XOfflineConfirmAfterBattle"}},
                          {"first":[stop["task"]], "details":{"task":"Other","action":"Stop"}}):
                batch.accept(20001, {**data, **patch})
            for msg in (20000, 20002, 20003):
                batch.accept(msg, data)
            self.assertIsNone(batch.reason)
            self.assertTrue(batch.accept(20001, data))
            self.assertEqual(batch.reason, "battle_offline")
            self.assertFalse(batch.accept(10002, data))
            self.assertFalse(batch.accept(10001, {"taskid":2,"taskchain":"Award"}))
            self.assertFalse(batch.task_completed(1))
        batch = CallbackBarrier([1])
        batch.accept(10001, {**chain, "taskchain":"StartUp"})
        batch.accept(20001, {**event, "taskchain":"StartUp"})
        self.assertIsNone(batch.reason)
        batch = CallbackBarrier([1])
        batch.accept(10001, chain)
        batch.accept(10002, chain)
        self.assertFalse(batch.accept(20001, event))
        self.assertIsNone(batch.reason)

    def test_only_a_bound_scheduled_singleton_can_defer_an_ordinary_dialog(self):
        chain = {"taskid":1, "taskchain":"Recruit"}
        dialog = {**chain,"subtask":"ProcessTask","details":{"task":"Recruit@OfflineConfirm","action":"Stop"}}
        for ids, owner, handled in [([1],1,True), ([1],None,False), ([1],2,False),
                                    ([1],True,False), ([1,2],1,False)]:
            batch = CallbackBarrier(ids, login_monitor=owner)
            # The scheduled observer must also see out-of-order stops so it
            # can veto an apparent success (and can never authorize replay).
            self.assertEqual(batch.accept(20001,dialog),handled)
            self.assertIsNone(batch.reason)
            batch.accept(10001,chain)
            self.assertTrue(batch.accept(20001,dialog))
            self.assertEqual(batch.reason, None if handled else "game_offline")
            self.assertEqual(batch.accept(10002,chain),handled)
        batch = CallbackBarrier([1],login_monitor=1)
        batch.accept(10001,chain)
        batch.accept(20001,{**dialog,"details":{"task":"OfflineConfirmAfterBattle","action":"Stop"}})
        self.assertEqual(batch.reason,"battle_offline")
        batch = CallbackBarrier([1])
        batch.accept(10001,{"taskid":1,"taskchain":"StartUp"})
        batch.accept(20001,{**dialog,"taskchain":"StartUp"})
        self.assertIsNone(batch.reason)

    def test_structured_resource_error_requires_live_matching_chain_and_task(self):
        for chain, subtask, code in (("Depot","DepotRecognitionTask","DepotTemplateLoadError"),
                                     ("Mall","ProcessTask","UnknownTask")):
            batch = CallbackBarrier([1,2])
            event = {"taskid":1, "taskchain":chain, "subtask":subtask, "what":code}
            self.assertFalse(batch.accept(20000,event))
            batch.accept(10001, {"taskid":1, "taskchain":chain})
            for patch in ({"taskid":True}, {"taskid":2}, {"taskid":None}, {"taskchain":"Wrong"},
                          {"subtask":"Wrong"}, {"what":[]}, {"what":None}):
                batch.accept(20000, {**event, **patch})
            batch.accept(20003,event)
            self.assertIsNone(batch.reason)
            self.assertTrue(batch.accept(20000,event))
            self.assertEqual(batch.reason,"resource_mismatch")
            for msg in (10002,10004,3):
                self.assertFalse(batch.accept(msg, {"taskid":1,"finished_tasks":[1,2]}))
            self.assertFalse(batch.task_completed(1))
            self.assertEqual(batch.status,"Failed")
            batch = CallbackBarrier([1,2])
            batch.accept(10001, event)
            batch.accept(10002, event)
            self.assertFalse(batch.accept(20000,event))
            self.assertIsNone(batch.reason)

    def test_every_chain_must_report_an_outcome_before_exact_drain(self):
        ids = (4, 7, 8)
        for outcomes in itertools.product((None, 10000, 10002), repeat=3):
            with self.subTest(outcomes=outcomes):
                batch = CallbackBarrier(ids)
                for task_id, msg in zip(ids, outcomes):
                    if msg:
                        self.assertTrue(batch.accept(msg, {"taskid": task_id}))
                self.assertNotEqual(batch.status, "Completed")
                self.assertFalse(batch.completed_with_errors)
                ok = batch.accept(3, {"finished_tasks": list(ids), "taskid": ids[-1]})
                self.assertEqual(ok, None not in outcomes)
                self.assertEqual(batch.reason, "missing_receipt" if None in outcomes else None)
                self.assertEqual(batch.status, "Completed" if outcomes == (10002,) * 3 else "Failed")
                self.assertEqual(batch.completed_with_errors, set(outcomes) == {10000, 10002})

    def test_stale_partial_duplicate_malformed_and_boolean_ids_never_drain(self):
        batch = CallbackBarrier([1, 2])
        for task_id in (True, 1.0, "1", {}, [], 3, None):
            for msg in (10000, 10002, 10004):
                self.assertFalse(batch.accept(msg, {"taskid": task_id}))
        self.assertIsNone(batch.status)
        batch.accept(10002, {"taskid": 1})
        batch.accept(10002, {"taskid": 2})
        self.assertFalse(batch.task_completed(True))
        for done in ([1], [1, 1, 2], [1, 2, 3], [1, 3], [1, 1], [1.0, 2], [True, 2], [[], 2], {}, "12", None):
            self.assertFalse(batch.accept(3, {"finished_tasks": done}))
        for task_id in (99, 1, False, None):
            self.assertFalse(batch.accept(3, {"taskid": task_id, "finished_tasks": [1, 2]}))
        self.assertIsNone(batch.status)
        self.assertTrue(batch.accept(3, {"finished_tasks": [1, 2]}))
        self.assertEqual(batch.status, "Completed")

    def test_conflicting_results_block_but_duplicate_delivery_is_idempotent(self):
        for first, second in ((10000, 10002), (10002, 10000)):
            batch = CallbackBarrier([4])
            self.assertTrue(batch.accept(first, {"taskid": 4}))
            self.assertFalse(batch.accept(first, {"taskid": 4}))
            self.assertIsNone(batch.reason)
            self.assertFalse(batch.accept(second, {"taskid": 4}))
            self.assertFalse(batch.accept(3, {"finished_tasks": [4]}))
            self.assertEqual(batch.reason, "missing_receipt")
            self.assertFalse(batch.task_completed(4))
            self.assertFalse(batch.completed_with_errors)

    def test_no_unbound_success_even_in_absence_of_a_batch(self):
        batch = CallbackBarrier()
        self.assertFalse(batch.accept(10002, {"taskid": 5}))
        self.assertFalse(batch.accept(3, {"finished_tasks": [5]}))
        self.assertIsNone(batch.status)
        batch = CallbackBarrier([5])
        self.assertFalse(batch.accept(10002, {}))
        self.assertFalse(batch.accept(3, {"finished_tasks": [5]}))
        self.assertEqual(batch.reason, "missing_receipt")

    def test_normal_chain_failure_is_not_a_native_fatal(self):
        for error in (None, "OpenCVException", "UnknownException", "UnhandledException"):
            batch = CallbackBarrier([4])
            batch.accept(10000, {"taskid": 4, "details": {"error": error}})
            self.assertTrue(batch.accept(3, {"finished_tasks": [4]}))
            self.assertEqual(batch.status, "Failed")
            self.assertIsNone(batch.reason)

    def test_only_matching_native_fatal_aborts_and_cannot_be_cleared_by_a_stop(self):
        for error in ("OutOfMemory", "GpuDeviceRemoved"):
            batch = CallbackBarrier([4, 7])
            self.assertFalse(batch.accept(10000, {"taskid": 2, "details": {"error": error}}))
            self.assertIsNone(batch.reason)
            self.assertTrue(batch.accept(10000, {"taskid": 4, "details": {"error": error}}))
            self.assertFalse(batch.accept(10004, {"taskid": 4}))
            self.assertEqual(batch.reason, "gpu_device_removed" if error == "GpuDeviceRemoved" else "out_of_memory")
            self.assertEqual(batch.status, "Failed")
            with self.assertRaisesRegex(RuntimeError, "GPU" if error == "GpuDeviceRemoved" else "内存不足"):
                batch.check()

    def test_global_native_failures_and_anonymous_exception_stop_are_not_a_hand_stop(self):
        for message in (0, 1, 5, 10004):
            batch = CallbackBarrier([4])
            batch.accept(message, {})
            self.assertEqual(batch.reason, "missing_receipt")
            self.assertFalse(batch.accept(10002, {"taskid": 4}))
            self.assertEqual(batch.status, "Failed")

    def test_valid_stopped_chain_is_not_success_and_cannot_be_overwritten_by_drain(self):
        batch = CallbackBarrier([4, 7])
        batch.accept(10002, {"taskid": 4})
        self.assertTrue(batch.accept(10004, {"taskid": 7}))
        self.assertFalse(batch.accept(3, {"finished_tasks": [4, 7]}))
        self.assertEqual(batch.status, "Stopped")
        self.assertIsNone(batch.reason)

    def test_transient_connection_and_non_connection_messages_do_not_abort(self):
        batch = CallbackBarrier([4])
        for what in ("Reconnecting", "Reconnected", "ScreencapFailed", "FastestWayToScreencap", "Connected"):
            batch.accept(2, {"what": what})
        batch.accept(20003, {"what": "Disconnect"})
        batch.accept(2, {"event": "Disconnect"})
        batch.accept(10002, {"taskid": 4})
        batch.accept(3, {"finished_tasks": [4]})
        self.assertIsNone(batch.reason)
        self.assertEqual(batch.status, "Completed")


class CallbackWaitTest(unittest.IsolatedAsyncioTestCase):
    async def test_interrupt_wakes_long_poll_but_does_not_forge_a_native_stop(self):
        batch = CallbackBarrier([12])
        polled, requested = asyncio.Event(), asyncio.Event()
        loop = asyncio.get_running_loop()

        def running():
            loop.call_soon_threadsafe(polled.set)
            return not requested.is_set()

        async def interrupt():
            await batch.stop(lambda: True, lambda: False, started=True, poll=0, timeout=1, interrupt=True)
            requested.set()

        job = asyncio.create_task(batch.wait(running, poll=60, timeout=2, interrupt=interrupt))
        await asyncio.wait_for(polled.wait(), 1)
        batch.request_interrupt(12)
        await asyncio.wait_for(requested.wait(), 1)
        self.assertFalse(job.done())
        self.assertFalse(batch.interrupted(12))
        self.assertFalse(batch.accept(10004, {'taskid':13}))
        self.assertTrue(batch.accept(10004, {'taskid':12}))
        await asyncio.wait_for(job, 1)
        self.assertTrue(batch.interrupted(12))
        self.assertFalse(batch.interrupted(13))

    async def test_interrupt_is_single_id_only_and_yields_to_existing_outcome(self):
        for batch, key in [(CallbackBarrier([12,13]),12), (CallbackBarrier([12]),13),
                           (CallbackBarrier([1]), True), (CallbackBarrier([12], switch_ids=[12]),12)]:
            batch.request_interrupt(key)
            self.assertFalse(batch.needs_interrupt)
        for terminal in (10000, 10002, 10004):
            batch = CallbackBarrier([12])
            batch.request_interrupt(12)
            self.assertTrue(batch.needs_interrupt)
            batch.accept(terminal, {'taskid':12})
            stop = Mock(return_value=True)
            await batch.stop(stop, lambda: False, started=True, poll=0, timeout=1, interrupt=True)
            stop.assert_not_called()
            self.assertFalse(batch.interrupted(12))

    async def test_real_stop_without_idle_is_not_reusable(self):
        batch = CallbackBarrier([12])
        batch.request_interrupt(12)
        loop = asyncio.get_running_loop()

        def stop():
            loop.call_soon_threadsafe(batch.accept, 10004, {'taskid':12})
            return True

        with self.assertRaises(RuntimeError):
            await batch.stop(stop, lambda: True, started=True, poll=0, timeout=.05, interrupt=True)
        self.assertEqual(batch.reason, 'stop_failed')
        self.assertFalse(batch.interrupted(12))

    async def test_disconnect_from_native_thread_interrupts_long_poll_without_idle(self):
        loop = asyncio.get_running_loop()
        for what in ("Disconnect", "ResolutionChanged"):
            batch = CallbackBarrier([12])
            polled = asyncio.Event()

            def running():
                loop.call_soon_threadsafe(polled.set)
                return True

            job = asyncio.create_task(batch.wait(running, poll=60, timeout=10))
            await asyncio.wait_for(polled.wait(), 1)
            await asyncio.to_thread(loop.call_soon_threadsafe, batch.accept, 2, {"what": what})
            with self.assertRaises(RuntimeError):
                await asyncio.wait_for(job, 1)
            batch.accept(2, {"what": "Reconnected"})
            await batch.stop(lambda: True, lambda: False, started=True, poll=0, timeout=1)
            self.assertEqual(batch.reason, "disconnected")
            self.assertEqual(batch.status, "Failed")

    async def test_idle_before_complete_callback_is_not_an_early_success(self):
        batch = CallbackBarrier([12])
        batch.accept(10002, {"taskid": 12})
        job = asyncio.create_task(batch.wait(lambda: False, poll=0, timeout=1))
        await asyncio.sleep(.025)
        self.assertFalse(job.done())
        batch.accept(3, {"finished_tasks": [12]})
        await asyncio.wait_for(job, 1)
        self.assertEqual(batch.status, "Completed")

    async def test_complete_callback_before_idle_still_waits_for_native_idle(self):
        batch = CallbackBarrier([12])
        batch.accept(10002, {"taskid": 12})
        batch.accept(3, {"finished_tasks": [12]})
        running = Mock(side_effect=[True, False])
        await asyncio.wait_for(batch.wait(running, poll=0, timeout=.1), 1)
        self.assertEqual(running.call_count, 2)

    async def test_missing_terminal_and_lost_running_probe_raise(self):
        for running in (lambda: False, Mock(side_effect=OSError("probe failed"))):
            batch = CallbackBarrier([12])
            batch.accept(10002, {"taskid": 12})
            batch.accept(3, {"finished_tasks": [2, 12]})
            with self.assertRaises(RuntimeError):
                await asyncio.wait_for(batch.wait(running, poll=20, timeout=.02), 1)
            self.assertEqual(batch.reason, "missing_receipt")

    async def test_explicit_stop_before_chain_start_needs_no_callback(self):
        batch = CallbackBarrier([12])
        await batch.stop(lambda: True, lambda: False, started=True, poll=0, timeout=1)
        await asyncio.wait_for(batch.wait(lambda: False, poll=0, timeout=1), 1)
        self.assertEqual(batch.status, "Stopped")
        self.assertIsNone(batch.reason)

    async def test_missing_or_malformed_idle_signal_does_not_confirm_success_or_stop(self):
        for value in (None, -1, "false", 0.0):
            batch = CallbackBarrier([12])
            batch.accept(10002, {"taskid": 12})
            batch.accept(3, {"finished_tasks": [12]})
            with self.assertRaises(RuntimeError):
                await batch.wait(lambda: value, poll=0, timeout=.1)
            self.assertEqual(batch.reason, "missing_receipt")
            with self.assertRaises(RuntimeError):
                await batch.stop(lambda: True, lambda: value, started=True, poll=0, timeout=.1)
            self.assertEqual(batch.reason, "stop_failed")

    async def test_stop_rejected_failed_or_still_busy_replaces_earlier_uncertainty(self):
        for stop, running in ((lambda: False, lambda: False), (Mock(side_effect=OSError()), lambda: False),
                              (lambda: True, lambda: True), (lambda: True, Mock(side_effect=ValueError()))):
            batch = CallbackBarrier([12])
            batch.accept(2, {"what": "Disconnect"})
            with self.assertRaisesRegex(RuntimeError, "重启"):
                await batch.stop(stop, running, started=True, poll=0, timeout=.04)
            batch.accept(2, {"what": "Disconnect"})
            self.assertEqual(batch.reason, "stop_failed")
            self.assertEqual(batch.status, "Failed")

    async def test_stop_cancelled_keeps_restart_latch(self):
        batch = CallbackBarrier([12])
        loop = asyncio.get_running_loop()
        called = asyncio.Event()

        def running():
            loop.call_soon_threadsafe(called.set)
            return True

        job = asyncio.create_task(batch.stop(lambda: True, running, started=True, poll=10, timeout=20))
        await asyncio.wait_for(called.wait(), 1)
        job.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await job
        self.assertEqual(batch.reason, "stop_failed")
