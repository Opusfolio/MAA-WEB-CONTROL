import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import create_api_router
from app.events import EventBus
from app.mapper import profile_to_append_calls
from app.models import AppendCall, Profile, TaskDefinition
from app.runner import DryRunMaaAdapter, MaaRunnerService
from app.scheduler import SchedulerService
from app.storage import ProfileStore


def make_profile(kind, **params):
    return Profile(name="daily", tasks=[TaskDefinition(id="task", type=kind, params=params)])


class DispatchTest(unittest.TestCase):
    def test_interlock_does_not_rewrite_profile(self):
        for stage in ("", "CurrentStage", "当前/上次", "1-7"):
            profile = make_profile("Mall", credit_fight=True)
            profile.tasks.append(TaskDefinition(id="fight", type="Fight", params={"stage": stage}))
            warnings = []
            calls = profile_to_append_calls(profile, report_stage=warnings.append)
            self.assertEqual(calls[0].params["credit_fight"], stage == "1-7")
            self.assertEqual("OF-1" in "".join(warnings), stage != "1-7")
            self.assertTrue(profile.tasks[0].params["credit_fight"])

    def test_api_challenge_rechecks_saved_profile_and_blocks_schedule(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = ProfileStore(root / "profiles")
            events = EventBus()
            adapter = DryRunMaaAdapter()
            runner = MaaRunnerService(adapter, events)
            scheduler = SchedulerService(events, root / "scheduler.json")
            app = FastAPI()
            app.include_router(create_api_router(store, runner, events, scheduler=scheduler))
            store.save(make_profile("Award", free_gacha=True))
            with TestClient(app) as client:
                result = client.put("/api/scheduler", json={"enabled": True, "slots": [
                    {"enabled": True, "profile_name": "daily"}]})
                self.assertEqual(result.status_code, 400)
                self.assertFalse(scheduler.config.enabled)
                url = "/api/profiles/daily/run"
                challenge = client.post(url)
                self.assertEqual(challenge.status_code, 428)
                store.save(make_profile("Fight", stage="1-7", stone=1))
                second = client.post(url, headers={"X-MAA-Confirmation": challenge.json()["detail"]["confirmation"]})
                self.assertEqual(second.status_code, 428)
                self.assertFalse(adapter.is_connected)
                self.assertFalse(runner.is_running())
                adapter._asst_cls = Mock()
                adapter._asst_cls.get_version.return_value = "v6.23.5"
                for invalid in ({"sequential": True, "task_names": ["RecruitBegin", "AwardBegin"]},
                                {"task_names": [False]}, {"task_names": []}):
                    bad = client.post("/api/tools/run", json={"tool": "custom", "params": invalid})
                    self.assertEqual(bad.status_code, 400)
                    self.assertFalse(adapter.is_connected)
                self.assertEqual(client.post("/api/tools/run", json={"tool": "custom", "params": {
                    "task_names": ["YellowTicket@Store@Begin"]}}).status_code, 428)
                red = client.post("/api/tools/run", json={"tool": "custom", "params": {
                    "task_names": ["Monthly@RedTicket@Store@Begin"]}})
                # Missing dedicated resources must fail even before a confirmation is issued.
                self.assertEqual(red.status_code, 400)
                self.assertIn("红票", red.json()["detail"])
                self.assertFalse(adapter.is_connected)
                self.assertEqual(client.post("/api/run", json={"profile": make_profile(
                    "Recruit", confirm=[6]).model_dump()}).status_code, 428)
                accepted = client.post(url, headers={"X-MAA-Confirmation": second.json()["detail"]["confirmation"]})
                self.assertEqual(accepted.status_code, 200)


class OwnershipTest(unittest.IsolatedAsyncioTestCase):
    async def test_busy_and_safe_force_switch(self):
        adapter = DryRunMaaAdapter()
        idle = asyncio.Event()
        adapter.wait_until_idle = idle.wait

        async def confirmed_stop():
            idle.set()
            return True

        adapter.stop = AsyncMock(side_effect=confirmed_stop)
        runner = MaaRunnerService(adapter, EventBus())
        await runner.run_external(make_profile("Award"), AppendCall(task_id="tool-x", type="Depot", params={}))
        with self.assertRaises(RuntimeError):
            await runner.run(make_profile("Award"))
        with self.assertRaises(RuntimeError):
            await runner.run_external(None, AppendCall(task_id="copilot", type="Copilot", params={}))
        with self.assertRaises(ValueError):
            await runner.run(make_profile("Award", recruit=True), force_start=True)
        adapter.stop.assert_not_awaited()
        await runner.run(make_profile("Award"), force_start=True)
        adapter.stop.assert_awaited_once()
        self.assertEqual((await runner.wait_for_completion()).state, "Completed")
        self.assertFalse(runner.is_running())

    @patch.dict("os.environ", MAA_WEB_ALLOW_ARBITRARY_SHELL="0")
    async def test_startup_commands_are_checked_before_connecting(self):
        runner = MaaRunnerService(DryRunMaaAdapter(), EventBus())
        with self.assertRaises(ValueError):
            await runner.run(make_profile("StartUp", startup_retry_command_b="docker start redroid && echo x"))
        self.assertFalse(runner.is_running())
        self.assertFalse(runner.adapter.is_connected)
