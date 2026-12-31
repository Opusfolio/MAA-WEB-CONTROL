"""No device, network, container or command execution."""
import asyncio
import unittest
from dataclasses import replace
from unittest.mock import AsyncMock, Mock, patch

from app.events import EventBus
from app.manual_review import ManualReview
from app.models import PostAction
from app.runner import MaaRunnerService
from app.run_duration import RunDurationLimit
from test_runner import FakeRunnerAdapter, profile_with_task


class DurationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.adapter = FakeRunnerAdapter()
        self.runner = MaaRunnerService(self.adapter, EventBus())
        self.addAsyncCleanup(self.runner.shutdown)
        self.profile = profile_with_task()
        self.runner.set_post_action(PostAction(type="stop_redroid"))
        self.stop_redroid = self.enterContext(patch("app.runner.stop_redroid", new_callable=AsyncMock))
        self.stop_redroid.side_effect = lambda check: check()

    async def start(self):
        review = ManualReview('"saved"', {"post_action":None, "duration_limit":{
            "minutes":2, "execute_post_actions":True}}, [])
        expected = self.runner.preview(self.profile, manual=review)["plan_id"]
        await self.runner.run(self.profile, manual=replace(review, expected=expected), confirmation="")

    async def done(self):
        status = await asyncio.wait_for(self.runner.wait_for_completion(), 2)
        self.assertIsNone(self.runner.status().duration_remaining_seconds)
        return status

    async def test_profile_limit_applies_to_unattended_runs_and_is_frozen_before_worker(self):
        self.adapter.wait_for_stop = True
        for options in ({"schedule": {"slot": 2}}, {"remote": True}, {}):
            self.adapter.started.clear()
            self.adapter.stop_called = False
            self.profile.duration_limit = RunDurationLimit(minutes=2)
            preview = self.runner.preview(self.profile)
            self.assertIn("配置运行时长上限 2 分钟", str(preview["warnings"]))
            await self.runner.run(self.profile, **options)
            self.profile.duration_limit = RunDurationLimit(minutes=5, execute_post_actions=True)
            await asyncio.wait_for(self.adapter.started.wait(), 2)
            self.assertIn(self.runner.status().duration_remaining_seconds, (119,120))
            self.runner._deadline._fire()
            self.assertEqual((await self.done()).state, "Stopped")
            self.stop_redroid.assert_not_called()

    async def test_wait_for_start_confirmation_before_arming_and_disarm_before_post(self):
        entered, accept, running = asyncio.Event(), asyncio.Event(), asyncio.Event()
        async def start(wait=True):
            self.assertFalse(wait)
            entered.set()
            await accept.wait()
            return True
        self.adapter.start = start
        self.adapter.wait_until_idle = running.wait
        await self.start()
        async with asyncio.timeout(2):
            await entered.wait()
            deadline = self.runner._deadline
            self.assertIsNone(self.runner.status().duration_remaining_seconds)
            accept.set()
            while self.runner.status().duration_remaining_seconds is None:
                await asyncio.sleep(0)
            self.assertIn(self.runner.status().duration_remaining_seconds, (119,120))
            def on_post(check):
                self.assertTrue(deadline._closed)
                deadline._fire()
                check()
            self.stop_redroid.side_effect = on_post
            running.set()
            self.assertEqual((await self.done()).state, "Completed")
        self.stop_redroid.assert_awaited_once()
        self.assertFalse(self.adapter.stop_called)

    async def test_delayed_core_stop_must_settle_before_device_action(self):
        self.adapter.wait_for_stop = True
        finished = asyncio.Event()
        async def stop():
            self.adapter.stop_called = True
            await finished.wait()
            return True
        self.adapter.stop = stop
        await self.start()
        async with asyncio.timeout(2):
            await self.adapter.started.wait()
            self.runner._deadline._fire()
            while not self.adapter.stop_called:
                await asyncio.sleep(0)
            await asyncio.sleep(0)
            self.stop_redroid.assert_not_called()
            finished.set()
            status = await self.done()
        self.assertEqual(status.state, "Stopped")
        self.assertIsNone(status.review)
        self.stop_redroid.assert_awaited_once()

    async def test_user_stop_during_timed_stop_cancels_post_and_joins_existing_request(self):
        self.adapter.wait_for_stop = True
        finished = asyncio.Event()
        async def stop():
            self.adapter.stop_called = True
            await finished.wait()
            return True
        self.adapter.stop = AsyncMock(side_effect=stop)
        await self.start()
        async with asyncio.timeout(2):
            await self.adapter.started.wait()
            self.runner._deadline._fire()
            while not self.adapter.stop_called:
                await asyncio.sleep(0)
            manual_stop = asyncio.create_task(self.runner.stop())
            await asyncio.sleep(0)
            finished.set()
            await manual_stop
            self.assertEqual((await self.done()).state, "Stopped")
        self.adapter.stop.assert_awaited_once()
        self.stop_redroid.assert_not_called()

    async def test_unconfirmed_stop_holds_for_review_without_any_post(self):
        self.adapter.wait_for_stop = True
        async def fail():
            self.adapter.stop_called = True
            return False
        self.adapter.stop = fail
        await self.start()
        await asyncio.wait_for(self.adapter.started.wait(), 2)
        self.runner._deadline._fire()
        status = await self.done()
        self.assertEqual(status.review["reason"], "stop_failed")
        self.assertEqual(status.state, "Failed")
        self.stop_redroid.assert_not_called()

    async def test_global_timeout_has_priority_and_no_fallback_command(self):
        self.runner._task_timeout_minutes = .001
        self.runner._command_runner = Mock()
        self.runner.set_post_action(PostAction(type="run_command", command="docker stop redroid",
                                               command_stop_policy="manual"))
        self.adapter.wait_for_stop = True
        await self.start()
        status = await self.done()
        self.assertEqual(status.review["reason"], "timeout")
        self.assertEqual(status.state, "Failed")
        self.runner._command_runner.assert_not_called()
        self.stop_redroid.assert_not_called()
