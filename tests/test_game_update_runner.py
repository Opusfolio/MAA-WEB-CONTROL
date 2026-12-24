import asyncio
import unittest
from unittest.mock import patch

from app.events import EventBus
from app.models import Profile, TaskDefinition
from app.runner import DryRunMaaAdapter, MaaRunnerService


def profile():
    return Profile(name="daily", tasks=[
        TaskDefinition(id="startup", type="StartUp", params={"auto_update_game": True}),
        TaskDefinition(id="award", type="Award"),
    ])


class SimulatedUpdate(DryRunMaaAdapter):
    def __init__(self):
        super().__init__()
        self.waiting = asyncio.Event()
        self.resume = asyncio.Event()
        self.receipt = 1
        self.calls = []
        self.modes = []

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
