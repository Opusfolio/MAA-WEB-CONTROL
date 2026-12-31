import asyncio
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

import httpx
from fastapi import FastAPI

from app.api import create_api_router
from app.events import EventBus
from app.manual_review import ManualReview
from app.execution_ledger import ExecutionLedger
from app.maa_adapter import OfficialMaaAdapter
from app.models import BattleStopRequest, EventRecord, PostAction, Profile, TaskDefinition
from app.roguelike_stop import BattleStop
from app.runner import MaaRunnerService
from app.storage import ProfileStore
from test_maa_adapter import FakeAsst


class BattleCore(FakeAsst):
    """Exercise the real adapter and FIFO barrier with a local, controllable core."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.busy = False
        self.pending = []
        self.batches = []

    def append_task(self, type_name, params):
        super().append_task(type_name, params)
        key = len(self.append_calls)
        self.pending.append((key, type_name))
        return key

    def emit(self, code, **data):
        self.callback(code, json.dumps({"taskid": self.key, "taskchain": self.chain, **data}).encode(), None)

    def start(self):
        self.batches.append([kind for _, kind in self.pending])
        self.busy = True
        for self.key, self.chain in self.pending:
            self.emit(10001)
            if self.chain == "Roguelike" and len(self.pending) == 1:
                self.emit(20003, what="StageInfo", details={"name": "test"})
                return True
            self.emit(10002)
        self.drain()
        return True

    def drain(self):
        self.emit(3, finished_tasks=[i for i, _ in self.pending])
        self.pending.clear()
        self.busy = False

    def running(self):
        return self.busy

    def stop(self):
        if self.busy:
            self.emit(10004)
        self.pending.clear()
        self.busy = False
        return super().stop()


class BattleStopTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        FakeAsst.reset()
        self.enterContext(patch("app.maa_adapter.subprocess.run"))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        events = EventBus()
        adapter = OfficialMaaAdapter(core_dir=self.root, user_dir=self.root, asst_cls=BattleCore,
                                     events=events, poll_interval=.01)
        self.runner = MaaRunnerService(adapter, events, ledger=ExecutionLedger(self.root / "ledger.json", events))
        self.addAsyncCleanup(self.runner.shutdown)
        self.profile = Profile(name="test", tasks=[
            TaskDefinition(id="rogue", type="Roguelike", params={"delay_abort": True, "theme": "Phantom"}),
            TaskDefinition(id="next", type="Award"),
        ])

    async def start(self, **kwargs):
        await self.runner.run(self.profile, **kwargs)
        async with asyncio.timeout(3):
            while (not self.runner.status().battle_stop or
                   kwargs.get("manual") and self.runner.status().duration_remaining_seconds is None):
                if not self.runner.is_running():
                    self.fail(str(self.runner.status()))
                await asyncio.sleep(.01)
        self.core = FakeAsst.instances[-1]
        self.assertNotIn("delay_abort", self.core.append_calls[-1][1])
        status = self.runner.status()
        return BattleStopRequest(run_id=status.run_id, battle_id=status.battle_stop.battle_id)

    async def done(self):
        status = await asyncio.wait_for(self.runner.wait_for_completion(), 3)
        self.assertIsNone(self.runner.status().battle_stop)
        self.assertIsNone(status.review)
        return status.state

    def timed(self, *, post=False):
        request = {"duration_limit": {"minutes": 1, "execute_post_actions": post}, "post_action": None}
        review = ManualReview('"saved"', request, [])
        return dict(manual=replace(review, expected=self.runner.preview(self.profile, manual=review)["plan_id"]),
                    confirmation="")

    async def test_run_deadline_keeps_same_battle_then_stops_before_suffix_and_runs_post_once(self):
        self.runner.set_post_action(PostAction(type="exit_game"))
        self.profile.tasks.insert(0, TaskDefinition(type="Award", id="prefix"))
        await self.start(**self.timed(post=True))
        deadline = self.runner._deadline
        self.assertTrue(58 <= self.runner.status().duration_remaining_seconds <= 60)
        deadline._fire()
        self.assertTrue(self.runner.status().battle_stop.waiting)
        self.assertEqual(self.runner.status().duration_remaining_seconds, 0)
        self.assertEqual(self.core.stop_calls, 0)
        deadline._fire()
        self.core.emit(20003, what="RoguelikeCombatEnd")
        self.assertEqual(await self.done(), "Stopped")
        self.assertEqual(self.core.batches, [["Award"], ["Roguelike"], ["CloseDown"]])
        self.assertEqual(self.core.stop_calls, 1)
        self.assertIsNone(self.runner.status().duration_remaining_seconds)
        self.assertFalse(self.runner.is_running())

    async def test_manual_stop_during_deadline_wait_cancels_device_action(self):
        self.runner.set_post_action(PostAction(type="exit_game"))
        await self.start(**self.timed(post=True))
        self.runner._deadline._fire()
        await self.runner.stop()
        self.assertEqual(await self.done(), "Stopped")
        self.assertEqual(self.core.batches, [["Roguelike"]])

    async def test_timed_stop_does_not_arm_again_or_affect_next_run(self):
        await self.start(**self.timed())
        deadline = self.runner._deadline
        first_timer = deadline._timer
        deadline.arm()
        self.assertIs(deadline._timer, first_timer)
        self.core.emit(10002)
        self.core.drain()
        self.assertEqual(await self.done(), "Completed")
        self.assertTrue(first_timer.cancelled())
        request = await self.start()
        self.runner._deadline_reached(deadline)
        self.assertIsNone(self.runner.status().duration_remaining_seconds)
        self.assertEqual(self.runner.status().battle_stop.battle_id, request.battle_id)
        self.assertFalse(self.runner.status().battle_stop.waiting)
        await self.runner.stop()
        self.assertEqual(await self.done(), "Stopped")

    async def test_run_deadline_outside_combat_uses_immediate_stop_skips_post_by_default(self):
        self.runner.set_post_action(PostAction(type="exit_game"))
        await self.start(**self.timed())
        self.core.emit(20003, what="RoguelikeCombatEnd")
        self.assertIsNone(self.runner.status().battle_stop)
        self.runner._deadline._fire()
        self.assertEqual(await self.done(), "Stopped")
        self.assertEqual(self.core.stop_calls, 1)
        self.assertEqual(self.core.batches, [["Roguelike"]])

    async def test_deadline_commands_need_both_explicit_options_and_current_action(self):
        command = Mock()
        self.runner._command_runner = command
        for policy, post, change in [("manual", False, False), ("legacy", True, False), ("skip", True, False),
                                     ("manual", True, True), ("manual", True, False)]:
            self.runner.set_post_action(PostAction(type="run_command", command="docker stop redroid",
                                                   command_stop_policy=policy))
            await self.start(**self.timed(post=post))
            self.runner._deadline._fire()
            if change:
                self.runner.set_post_action(PostAction())
            self.core.emit(20003, what="RoguelikeCombatEnd")
            self.assertEqual(await self.done(), "Stopped")
            self.assertEqual(command.call_count, int(policy == "manual" and post and not change))

    async def test_wait_and_stop_with_real_adapter_and_api(self):
        app = FastAPI()
        app.include_router(create_api_router(ProfileStore(self.root / "profiles"), self.runner, self.runner.events,
                                             project_root=self.root))
        command = Mock()
        self.runner._command_runner = command
        self.runner.set_post_action(PostAction(type="run_command", command="docker stop redroid", command_stop_policy="legacy"))
        request = (await self.start()).model_dump()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            url = "/api/stop-after-battle"
            self.assertEqual((await client.post(url, json={**request, "timeout": 2})).status_code, 422)
            for key in request:
                self.assertEqual((await client.post(url, json={**request, key: "0"*32})).status_code, 409)
            for _ in range(2):
                self.assertEqual((await client.post(url, json=request)).status_code, 200)
            self.assertTrue((await client.get("/api/status")).json()["battle_stop"]["waiting"])
            self.assertEqual(self.core.stop_calls, 0)
            self.core.emit(20003, what="RoguelikeCombatEnd")
            self.assertEqual(await self.done(), "Stopped")
            self.assertEqual(self.core.stop_calls, 1)
            self.assertEqual(self.core.batches, [["Roguelike"]])
            self.assertEqual(len(self.core.append_calls), 1)
            command.assert_not_called()
            self.assertEqual((await client.post(url, json=request)).status_code, 409)

    async def test_explicit_manual_command_runs_after_confirmed_battle_stop_only(self):
        command = Mock()
        self.runner._command_runner = command
        self.runner.set_post_action(PostAction(type="run_command", command="docker stop redroid", command_stop_policy="manual"))
        request = await self.start()
        self.runner.stop_after_battle(request)
        command.assert_not_called()
        self.core.emit(20003, what="RoguelikeCombatEnd")
        self.assertEqual(await self.done(), "Stopped")
        command.assert_called_once_with("docker stop redroid", 60)

    async def test_offer_expires_between_battles_without_stopping_queue(self):
        self.profile.tasks.insert(0, TaskDefinition(type="Award", id="prefix"))
        request = await self.start()
        self.core.emit(20003, what="RoguelikeCombatEnd")
        self.assertIsNone(self.runner.status().battle_stop)
        self.core.emit(20003, what="StageInfo", details={"name": "test"})
        self.assertNotEqual(self.runner.status().battle_stop.battle_id, request.battle_id)
        with self.assertRaises(ValueError):
            self.runner.stop_after_battle(request)
        self.core.emit(10002)
        self.core.drain()
        self.assertEqual(await self.done(), "Completed")
        self.assertEqual(self.core.batches, [["Award"], ["Roguelike"], ["Award"]])
        self.assertEqual(self.core.stop_calls, 0)

    async def test_natural_finish_after_request_suppresses_suffix_without_second_stop(self):
        request = await self.start()
        self.runner.stop_after_battle(request)
        self.core.emit(10002)
        self.core.drain()
        self.assertEqual(await self.done(), "Stopped")
        self.assertEqual(self.core.stop_calls, 0)
        self.assertEqual(len(self.core.append_calls), 1)

    async def test_failed_chain_is_not_reported_as_an_intentional_stop(self):
        request = await self.start()
        self.runner.stop_after_battle(request)
        self.core.emit(10000)
        self.core.drain()
        self.assertEqual(await self.done(), "Failed")
        self.assertEqual(len(self.core.append_calls), 1)

    async def test_deadline_with_ledger_disabled(self):
        self.runner.ledger = None
        request = await self.start()
        with patch("app.roguelike_stop.WAIT_SECONDS", .02):
            self.runner.stop_after_battle(request)
        self.assertEqual(await self.done(), "Stopped")
        self.assertEqual(self.core.stop_calls, 1)
        self.assertEqual(len(self.core.append_calls), 1)

    async def test_scheduled_run_honours_an_explicit_battle_stop(self):
        request = await self.start(schedule={"slot": 1, "time": "12:00", "mode": "snapshot"})
        self.runner.stop_after_battle(request)
        self.core.emit(20003, what="RoguelikeCombatEnd")
        self.assertEqual(await self.done(), "Stopped")
        self.assertEqual(self.core.batches, [["Roguelike"]])

    async def test_rejected_stop_requires_review(self):
        command = Mock()
        self.runner._command_runner = command
        self.runner.set_post_action(PostAction(type="run_command", command="docker stop redroid", command_stop_policy="manual"))
        request = await self.start()
        self.core.stop = lambda: False
        self.runner.stop_after_battle(request)
        self.core.emit(20003, what="RoguelikeCombatEnd")
        status = await asyncio.wait_for(self.runner.wait_for_completion(), 3)
        self.assertEqual(status.state, "Failed")
        self.assertEqual(status.review["reason"], "stop_failed")
        command.assert_not_called()
        self.assertIsNone(self.runner.status().battle_stop)
        self.assertEqual(len(self.core.append_calls), 1)

    async def test_immediate_stop_disarms_timer_before_next_run(self):
        request = await self.start()
        with patch("app.roguelike_stop.WAIT_SECONDS", .08):
            self.runner.stop_after_battle(request)
        await self.runner.stop()
        self.assertEqual(await self.done(), "Stopped")
        await self.start()
        await asyncio.sleep(.12)
        with self.assertRaises(ValueError):
            self.runner.stop_after_battle(request)
        self.assertFalse(self.runner.status().battle_stop.waiting)
        self.core.emit(10002)
        self.core.drain()
        self.assertEqual(await self.done(), "Completed")

    async def test_old_or_disabled_option_preserves_native_batch(self):
        for value in (False, None):
            self.profile.tasks[0].params = {} if value is None else {"delay_abort": value}
            await self.runner.run(self.profile)
            self.assertEqual(await self.done(), "Completed")
            self.assertEqual(FakeAsst.instances[-1].batches[-1], ["Roguelike", "Award"])

    async def test_callbacks_are_scoped_to_a_started_chain_and_matching_id(self):
        interrupt = Mock()
        battle = BattleStop(1, interrupt)

        def emit(message, **data):
            battle.observe(EventRecord.now("maa.callback", "", detail={"message": message,
                            "details": {"taskid": 1, "taskchain": "Roguelike", **data}}))

        emit(20003, what="StageInfo")
        self.assertIsNone(battle.view())
        emit(10001)
        emit(20003, what="StageInfo")
        self.assertTrue(battle.request(battle.view().battle_id))
        timer = battle._timer
        self.assertAlmostEqual(timer.when() - asyncio.get_running_loop().time(), 600, delta=1)
        self.assertFalse(battle.request(battle.view().battle_id))
        self.assertIs(timer, battle._timer)
        for wrong in ({"taskid": True}, {"taskid": 2}, {"taskchain": "Fight"}):
            emit(20003, what="RoguelikeCombatEnd", **wrong)
        emit(20002, what="RoguelikeCombatEnd")
        interrupt.assert_not_called()
        emit(20003, what="RoguelikeCombatEnd")
        emit(20003, what="RoguelikeCombatEnd")
        interrupt.assert_called_once_with(1, False)
        self.assertTrue(timer.cancelled())
