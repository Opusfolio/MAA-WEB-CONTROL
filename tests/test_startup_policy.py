"""Offline exercise of production routing, native barriers, retries and ledger.

The DTOs below only provide the attributes the policy reads. No HTTP service,
model validation, real adapter, host commands, resources or device are used.
"""
import asyncio
import json
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.callback_privacy import decode_callback_details
from app.callback_safety import CallbackBarrier
from app.events import EventBus
from app.execution_ledger import ExecutionLedger, profile_identity
from app.manual_queue import ManualQueueError, prepare_manual
from app.manual_review import ManualReview
from app.queue_preview import queue_preview, require_unattended_queue
from app.queue_rules import validate_compiled_calls, validate_queue_source
from app.run_guard import ReviewRequired, RunGuard
from app.startup_policy import (RunStopped, StartupRetryConfig, allow_post_action, configured_account,
                                run_startup_attempts, switching, validate_switch_context)


PRIVATE = "fragment-91****8"


class Row(SimpleNamespace):
    def model_copy(self, *, deep):
        assert deep
        return deepcopy(self)


def task(kind="StartUp", key="wake", enabled=True, **params):
    return Row(id=key, type=kind, name=kind, enabled=enabled, params=params)


def call(kind="StartUp", key="wake", **params):
    return Row(task_id=key, type=kind, params=params)


def draft(*rows, client="Official"):
    return Row(name="scheduled", tasks=list(rows), adb=Row(adb_path="adb", client_type=client, address="mock:0"))


class AccountRoutingTest(unittest.TestCase):
    def test_only_first_configured_wake_defines_the_ledger_key_and_must_run_first(self):
        named = task(account=PRIVATE)
        skipped = task(enabled=False, account_name=PRIVATE)
        work = task("Award", "reward")
        later = task(key="later", enabled=False, account="different")
        self.assertEqual(profile_identity(draft(named)), profile_identity(draft(skipped, later)))
        validate_queue_source(draft(named, later, work))
        validate_queue_source(draft(task("Award", "off", False), named, work))
        for rows in ([skipped], [skipped, work], [work, named], [named, task(key="again")],
                     [task(key="other", enabled=False), named], [task(key="other"), named],
                     [task(account=PRIVATE, enable=False)], [task(account=PRIVATE, enable=1)]):
            with self.assertRaisesRegex(ValueError, "唤醒"):
                validate_queue_source(draft(*rows))

    def test_explicit_clear_wins_but_wrong_types_and_empty_switches_never_guess(self):
        profile = draft(task(enabled=False, account_name="", account=PRIVATE), task("Award", "daily"))
        self.assertEqual(configured_account(profile), "")
        validate_queue_source(profile)
        validate_switch_context(None, profile)
        for invalid in (None, 0, False, {}, [], " ", "***", "a\x00b", "x\ny", f" {PRIVATE}", f"{PRIVATE} "):
            for field in ("account_name", "account"):
                with self.assertRaises(ValueError) as caught:
                    validate_queue_source(draft(task(**{field: invalid})))
                self.assertNotIn(PRIVATE, str(caught.exception))
        with self.assertRaisesRegex(ValueError, "缺少目标"):
            validate_queue_source(draft(task(account=PRIVATE, account_name="", switch_account=True)))

    def test_compiled_target_must_be_identical_even_without_an_execution_ledger(self):
        for server, alias in (("Official", "官服"), ("Bilibili", "B服"), ("txwy", "繁中服 (txwy)")):
            profile = draft(task(account=PRIVATE, client_type=alias), client=server)
            validate_queue_source(profile)
            wake = call(account_name=PRIVATE, client_type=server)
            other = call("Award", "a")
            for ledger in (True, False):
                validate_compiled_calls(profile, [wake, other], has_ledger=ledger)
                for bad in ([], [other], [other, wake], [wake, deepcopy(wake)],
                            [call(**{**wake.params, "enable": False})], [call(key="x", **wake.params)],
                            [call(account=PRIVATE, client_type=server)], [call(account_name="x", client_type=server)],
                            [call(account_name=PRIVATE, client_type="YoStarKR")]):
                    with self.assertRaisesRegex(ValueError, "换号"):
                        validate_compiled_calls(profile, bad, has_ledger=ledger)
        with self.assertRaises(ValueError):
            validate_compiled_calls(draft(task()), [call(account_name=PRIVATE)], has_ledger=False)

    def test_server_restrictions_are_shared_by_normal_and_manual_queues(self):
        for client, selected in (("YoStarEN", "YoStarEN"), ("YoStarJP", "YoStarJP"), ("Bilibili", "Official"),
                                 ("Official", None), ("Official", []), ("txwy", "")):
            wake = task(account_name=PRIVATE, client_type=selected)
            with self.assertRaisesRegex(ValueError, "区服"):
                validate_queue_source(draft(wake, client=client))
            source = {"name": "daily", "adb": {"client_type": client}, "tasks": [vars(wake)]}
            with self.assertRaises(ManualQueueError):
                prepare_manual(source, source, "all", None, [])
        tw = draft(task(account=PRIVATE), client="txwy")
        validate_queue_source(tw)
        with self.assertRaisesRegex(ValueError, "资源自动更新"):
            validate_compiled_calls(tw, [call(account_name=PRIVATE, client_type="txwy", auto_update_game=True)], has_ledger=True)

    def test_partial_run_remote_or_tool_cannot_borrow_or_replace_source_target(self):
        full = draft(task(account=PRIVATE), task("Award", "a"))
        validate_switch_context(draft(task(account_name=PRIVATE)), full)
        other = deepcopy(full)
        other.adb.address = "different"
        for bad in (None, other, draft(full.tasks[1]), draft(task(account_name="")),
                    draft(task(key="other", account=PRIVATE)), draft(task(account="other"))):
            with self.assertRaises(ValueError) as caught:
                validate_switch_context(bad, full)
            self.assertNotIn(PRIVATE, str(caught.exception))
        validate_switch_context(None, draft(task()))

    def test_preview_blocker_disables_manual_and_unattended_dispatch(self):
        profile = draft(task(account_name=PRIVATE))
        preview = {"rows": [{"status": "ready"}], "risks": [], "blocker": "回执不可用"}
        with self.assertRaisesRegex(ValueError, "回执不可用"):
            require_unattended_queue(profile, preview)
        manual = ManualReview("etag", {}, [])
        model = Row(model_dump=lambda **kw: {})
        self.assertFalse(manual.describe(preview=preview, calls=[model], action=model)["can_run"])

    def test_preview_does_not_reveal_target_or_promise_post_action_for_switch_only(self):
        for follow in (False, True):
            profile = draft(task(account=PRIVATE))
            calls = [call(account_name=PRIVATE, client_type="Official")]
            if follow:
                profile.tasks.append(task("Award", "daily"))
                calls.append(call("Award", "daily"))
            result = queue_preview(profile, calls, state={}, source_dir=Path("."), now=datetime.now(timezone.utc),
                                   messages=[], post_action=Row(type="stop_redroid"))
            self.assertNotIn(PRIVATE, json.dumps(result, ensure_ascii=False))
            self.assertIn("未验证登录状态", result["rows"][0]["detail"])
            self.assertEqual(result["post_action"], "停止 redroid 容器" if follow else "无")
            self.assertTrue(switching(calls))
            for status in ("Failed", "Stopped", "Completed"):
                for stopped, errors in ((False, False), (True, False), (False, True)):
                    self.assertEqual(allow_post_action(calls, status, stopped=stopped, errors=errors),
                                     follow and status == "Completed" and not stopped and not errors)
        self.assertTrue(allow_post_action([call()], "Stopped", stopped=True, errors=False))


class StartupReceiptTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.guard = RunGuard()
        self.recover = AsyncMock()
        self.stop = False
        self.cfg = StartupRetryConfig.from_params({"account_name": PRIVATE, "startup_retry_times": 2})

    async def run_attempts(self, run, *, timeout=2):
        return await run_startup_attempts(self.cfg, guard=self.guard, timeout=timeout, stopped=lambda: self.stop,
                                          run=run, recover=self.recover)

    async def test_first_attempt_is_already_isolated_and_needs_its_own_success(self):
        self.cfg = StartupRetryConfig.from_params({"account_name": PRIVATE})
        run = AsyncMock(return_value="Completed")
        self.assertEqual(await self.run_attempts(run), "Completed")
        run.assert_awaited_once_with(1, True)
        self.recover.assert_not_awaited()

    async def test_native_barrier_idle_drain_and_explicit_failed_then_successful_login(self):
        for case in ("retry", "no_start", "wrong_id", "wrong_chain", "no_result", "no_drain", "stale_drain"):
            self.guard = RunGuard()
            self.recover.reset_mock()
            attempts = []

            async def run(attempt, strict):
                self.assertTrue(strict)
                attempts.append(attempt)
                key = attempt + 40
                barrier = CallbackBarrier([key], switch_ids=[key])
                chain = {"taskchain": "StartUp", "taskid": key}
                adapter = Row(task_completed=barrier.task_completed, uncertain_reason=None)

                async def start():
                    if case != "no_start":
                        barrier.accept(10001, chain)
                    terminal = dict(chain)
                    if case == "wrong_id":
                        terminal["taskid"] -= 1
                    if case == "wrong_chain":
                        terminal["taskchain"] = "Award"
                    if case != "no_result":
                        code = 10000 if case == "retry" and attempt == 1 else 10002
                        barrier.accept(code, decode_callback_details(terminal))
                    if case != "no_drain":
                        barrier.accept(3, {"finished_tasks": [key - 1 if case == "stale_drain" else key]})
                    try:
                        await barrier.wait(lambda: False, poll=.01, timeout=.02)
                    finally:
                        adapter.uncertain_reason = barrier.reason
                        adapter.task_chain_status = barrier.status
                    return True

                adapter.start = start
                return await self.guard.execute(adapter, stopped=lambda: False, require_task=key)

            with self.subTest(case=case):
                if case == "retry":
                    self.assertEqual(await self.run_attempts(run), "Completed")
                    self.assertEqual(attempts, [1, 2])
                    self.recover.assert_awaited_once_with(1)
                else:
                    with self.assertRaises(ReviewRequired):
                        await self.run_attempts(run)
                    self.assertEqual(attempts, [1])
                    self.recover.assert_not_awaited()
                    self.assertEqual(self.guard.review(idle=True)["reason"], "missing_receipt")

    async def test_explicit_failure_can_retry_but_exhaustion_never_releases_a_named_queue(self):
        for update in (False, True):
            self.cfg = StartupRetryConfig.from_params({"account_name": PRIVATE, "auto_update_game": update,
                                                       "startup_retry_times": 2})
            self.recover.reset_mock()
            failed = AsyncMock(return_value="Failed")
            with self.assertRaisesRegex(RuntimeError, "换号"):
                await self.run_attempts(failed)
            self.assertEqual(failed.await_count, 2)
            self.recover.assert_awaited_once_with(1)
            self.assertFalse(self.guard.blocked)
            retry = AsyncMock(side_effect=["Failed", "Completed"])
            self.assertEqual(await self.run_attempts(retry), "Completed")
            retry.assert_awaited_with(2, True)
        self.cfg = StartupRetryConfig.from_params({"startup_retry_times": 2})
        self.assertEqual(await self.run_attempts(AsyncMock(return_value="Failed")), "Failed")

    async def test_wrong_chain_missing_start_and_duplicate_start_invalidate_even_if_id_matches(self):
        for sequence in ([(10002, "StartUp")], [(10001, "Fight")], [(10001, "StartUp"), (10002, "Fight")],
                         [(10001, "StartUp"), (10000, "Award")], [(10001, "StartUp"), (10001, "StartUp")]):
            batch = CallbackBarrier([7], switch_ids=[7])
            for code, kind in sequence:
                batch.accept(code, {"taskid": 7, "taskchain": kind})
            self.assertEqual(batch.reason, "missing_receipt")
            self.assertFalse(batch.task_completed(7))

    async def test_disconnected_or_missing_receipt_never_runs_recovery_even_with_retries(self):
        for reason in ("disconnected", "missing_receipt"):
            self.guard = RunGuard()
            adapter = Row(task_chain_status="Completed", task_completed=lambda _: False, uncertain_reason=None)

            async def native_start():
                if reason == "disconnected":
                    adapter.uncertain_reason = reason
                return True

            async def run(attempt, strict):
                return await self.guard.execute(adapter, stopped=lambda: False, require_task=9 if strict else None)

            adapter.start = AsyncMock(side_effect=native_start)
            with self.assertRaises(ReviewRequired):
                await self.run_attempts(run)
            self.assertEqual(self.guard.review(idle=True)["reason"], reason)
            adapter.start.assert_awaited_once()
            self.recover.assert_not_awaited()

    async def test_stop_and_timeout_do_not_issue_recovery_commands(self):
        async def stopped(*_):
            self.stop = True
            return "Completed"

        async def hung(*_):
            await asyncio.Event().wait()

        with self.assertRaises(RunStopped):
            await self.run_attempts(stopped)
        self.stop = False
        with self.assertRaises(RunStopped):
            await self.run_attempts(AsyncMock(return_value="Stopped"))
        with self.assertRaisesRegex(RuntimeError, "超时"):
            await self.run_attempts(hung, timeout=.01)
        self.assertEqual(self.guard.review(idle=True)["reason"], "timeout")
        self.recover.assert_not_awaited()


class PerRunLedgerTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "ledger.json"
        self.profile = draft(task(account=PRIVATE))
        self.bus = EventBus()
        self.ledger = ExecutionLedger(self.path, self.bus)
        self.ledger.begin(self.profile)

    def emit(self, message, key, kind, **fields):
        details = decode_callback_details(dict(taskid=key, taskchain=kind, **fields))
        self.bus.publish(Row(type="maa.callback", detail={"message": message, "details": details}))

    def wake(self, key, account=PRIVATE, *, switch=False, result=10002):
        self.ledger.bind(key, call(account_name=account, client_type="Official"))
        self.emit(10001, key, "StartUp")
        if switch:
            self.emit(20003, key, "StartUp", what="AccountSwitch", details={"account_name": PRIVATE})
        self.emit(result, key, "StartUp")

    def stock(self, key, amount):
        self.ledger.bind(key, call("Depot", "data:depot"))
        self.ledger.dispatch_batch()
        self.emit(10001, key, "Depot")
        self.emit(20003, key, "Depot", what="DepotInfo", details={"done": True, "data": {"30011": amount}})
        self.emit(10002, key, "Depot")

    def test_only_current_matching_chain_counts_with_or_without_switch_event(self):
        self.wake(1, switch=True, result=10000)
        self.assertFalse(self.ledger.account_verified)
        self.wake(2, "not-this-account")
        self.assertFalse(self.ledger.account_verified)
        self.wake(3)
        self.assertTrue(self.ledger.account_verified)
        self.stock(4, 10)
        self.assertEqual(self.ledger.stock("30011"), 10)
        self.ledger.end()
        self.assertFalse(self.ledger.account_verified)
        self.ledger.begin(self.profile)
        self.emit(10002, 3, "StartUp")
        self.assertFalse(self.ledger.account_verified)
        self.wake(5, switch=True)
        self.assertTrue(self.ledger.account_verified)
        self.assertNotIn(PRIVATE, str(self.bus.recent()))
        self.assertNotIn(PRIVATE, self.path.read_text(encoding="utf-8"))

    def test_only_current_attempt_and_matching_task_server_and_started_chain_can_authorize(self):
        params = dict(account_name=PRIVATE, client_type="Official")
        with self.assertRaises(RuntimeError):
            self.ledger.bind(8, call(key="other", **params))
        self.ledger.bind(9, call(**params))
        self.emit(10001, 9, "StartUp")
        self.emit(20003, 9, "StartUp", what="AccountSwitch", details={"account_name": PRIVATE})
        self.assertFalse(self.ledger.account_verified)
        self.ledger.bind(10, call(**params))
        self.emit(10002, 9, "StartUp")  # Previous attempt.
        self.emit(10002, 10, "StartUp")  # No start.
        self.emit(10001, 10, "Award")
        self.emit(10002, 10, "StartUp")
        self.emit(10001, 10, "StartUp")
        self.emit(10002, 10, "Fight")
        self.assertFalse(self.ledger.account_verified)
        for patch in ({"client_type": "Bilibili"}, {"enable": False}, {"account_name": "other"}):
            self.ledger.bind(11, call(**{**params, **patch}))
            self.emit(10001, 11, "StartUp")
            self.emit(10002, 11, "StartUp")
            self.assertFalse(self.ledger.account_verified)
            self.assertFalse(self.ledger.task_succeeded("wake"))
        self.ledger.bind(12, call("Depot", "stale"))
        self.wake(13)
        self.emit(10001, 12, "Depot")
        self.assertNotIn("inventory", self.ledger.snapshot(self.profile))
        self.assertTrue(self.ledger.account_verified)
        self.assertTrue(self.ledger.task_succeeded("wake"))

    def test_unconfirmed_run_cannot_overwrite_stock_reports_progress_history_or_interval(self):
        self.wake(1)
        self.stock(2, 10)
        self.ledger.end()
        self.ledger.begin(self.profile)
        self.ledger._tools_root = self.root
        before = self.path.read_bytes()
        self.stock(3, 50)
        for key, kind, event in ((4, "Fight", "StageDrops"), (5, "OperProgress", "OperProgressDetail")):
            self.ledger.bind(key, call(kind, "test"))
            self.emit(10001, key, kind)
            self.emit(20003, key, kind, what=event, details={"name": "wrong", "stage": {"stageCode": "1-7"}})
            self.emit(10002, key, kind)
        self.assertFalse(self.ledger.task_succeeded("data:depot"))
        with self.assertRaises(RuntimeError):
            self.ledger.mark_userdata("data")
        with self.assertRaises(RuntimeError):
            self.ledger.stock("30011")
        self.assertEqual(list(self.root.iterdir()), [self.path])
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(self.ledger.snapshot(self.profile)["inventory"]["items"], {"30011": 10})
