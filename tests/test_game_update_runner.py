import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from app.events import EventBus
from app.models import Profile, TaskDefinition
from app.runner import DryRunMaaAdapter, MaaRunnerService


def profile():
    return Profile(name="daily", tasks=[
        TaskDefinition(id="startup", type="StartUp", params={"auto_update_game": True}),
        TaskDefinition(id="award", type="Award"),
    ])


class SimulatedUpdate(DryRunMaaAdapter):
    supports_switch_receipts = True

    def __init__(self):
        super().__init__()
        self.waiting = asyncio.Event()
        self.resume = asyncio.Event()
        self.receipt = 1
        self.calls = []
        self.modes = []
        self.outcome = "Completed"

    @property
    def task_chain_status(self):
        return self.outcome

    async def connect_for_game_update(self, profile):
        self.modes.append("update")
        return True

    async def connect(self, profile):
        self.modes.append("normal")
        return True

    async def append_task(self, call):
        self.calls.append(call)
        return len(self.calls)

    async def start(self, wait=True):
        self.waiting.set()
        await self.resume.wait()
        return True

    def task_completed(self, task_id):
        return self.receipt == task_id

    async def stop(self):
        self.resume.set()
        return True


class ResourceUpdateRunnerTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.adapter = SimulatedUpdate()
        self.runner = MaaRunnerService(self.adapter, EventBus())

    async def test_only_verified_startup_releases_the_original_queue(self):
        await self.runner.run(profile())
        await asyncio.wait_for(self.adapter.waiting.wait(), 1)
        self.assertEqual([c.type for c in self.adapter.calls], ["StartUp"])
        self.assertNotIn("auto_update_game", self.adapter.calls[0].params)
        self.adapter.resume.set()
        self.assertEqual((await self.runner.wait_for_completion()).state, "Completed")
        self.assertEqual(self.adapter.modes, ["update", "normal"])
        self.assertEqual([c.type for c in self.adapter.calls], ["StartUp", "Award"])

    async def test_switch_without_update_keeps_handle_and_sends_only_canonical_target(self):
        p = profile()
        p.tasks[0].params = {"account": "demo", "switch_account": True}
        await self.runner.run(p)
        await asyncio.wait_for(self.adapter.waiting.wait(), 1)
        self.assertEqual([c.type for c in self.adapter.calls], ["StartUp"])
        self.assertEqual(self.adapter.calls[0].params, {"account_name": "demo", "client_type": "Official", "enable": True})
        self.adapter.resume.set()
        self.assertEqual((await self.runner.wait_for_completion()).state, "Completed")
        self.assertEqual([c.type for c in self.adapter.calls], ["StartUp", "Award"])
        self.assertEqual(self.adapter.modes, ["normal"])
        self.assertEqual(p.tasks[0].params, {"account": "demo", "switch_account": True})

    async def test_failed_switch_does_not_consume_legacy_interval_or_post_action(self):
        state = Path(self.enterContext(tempfile.TemporaryDirectory())) / "interval.json"
        self.runner = MaaRunnerService(self.adapter, EventBus(), sleep=lambda _: None, userdata_state_path=state)
        self.runner._execute_post_action = AsyncMock()
        p = profile()
        p.tasks[0].params = {"account_name": "demo", "startup_retry_times": 2}
        p.tasks.append(TaskDefinition(id="u", type="UserDataUpdate", params={"trigger_interval": "Daily"}))
        self.adapter.outcome = "Failed"
        self.adapter.resume.set()
        await self.runner.run(p)
        self.assertEqual((await self.runner.wait_for_completion()).state, "Failed")
        self.assertEqual([c.type for c in self.adapter.calls], ["StartUp", "StartUp"])
        self.assertFalse(self.runner.guard.blocked)
        self.assertFalse(state.exists())
        self.runner._execute_post_action.assert_not_awaited()

    async def test_dry_run_does_not_impersonate_switch_receipt(self):
        p = profile()
        p.tasks[0].params = {"account": "demo"}
        runner = MaaRunnerService(DryRunMaaAdapter(), EventBus())
        self.assertIn("模拟", runner.preview(p)["blocker"])
        with self.assertRaisesRegex(ValueError, "模拟"):
            await runner.run(p)
        self.assertFalse(runner.is_running())
        self.assertFalse(runner.adapter.is_connected)
        self.assertFalse(runner.guard.blocked)

    async def test_all_tasks_completed_without_specific_receipt_is_insufficient(self):
        self.adapter.receipt = 42
        self.adapter.resume.set()
        draft = profile()
        draft.tasks[0].params["startup_retry_times"] = 3
        self.runner._sleep = lambda seconds: None
        await self.runner.run(draft)
        self.assertEqual((await self.runner.wait_for_completion()).state, "Failed")
        self.assertEqual(self.runner.status().review["reason"], "missing_receipt")
        self.assertEqual(len(self.adapter.calls), 1)

    async def test_stop_and_timeout_do_not_dispatch_rest(self):
        await self.runner.run(profile())
        await asyncio.wait_for(self.adapter.waiting.wait(), 1)
        await self.runner.stop()
        self.assertEqual((await self.runner.wait_for_completion()).state, "Stopped")
        self.assertEqual(len(self.adapter.calls), 1)
        self.adapter.resume.clear()
        with patch("app.runner.GAME_UPDATE_TIMEOUT_SECONDS", 0.02):
            await self.runner.run(profile())
            self.assertEqual((await self.runner.wait_for_completion()).state, "Failed")
        self.assertEqual([call.type for call in self.adapter.calls], ["StartUp", "StartUp"])

    async def test_not_available_as_a_blind_global_click(self):
        p = profile()
        p.adb.client_type = "txwy"
        with self.assertRaises(ValueError):
            await self.runner.run(p)
        p = profile()
        p.tasks.reverse()
        with self.assertRaises(ValueError):
            await self.runner.run(p)
        self.assertFalse(self.adapter.modes)
