import asyncio
import os
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import yituliu_queue
from app.api import create_api_router
from app.events import EventBus
from app.execution_ledger import ExecutionLedger, profile_identity
from app.models import AppendCall, PostAction, Profile, TaskDefinition
from app.profile_portable import export_template
from app.runner import DryRunMaaAdapter, MaaRunnerService
from app.storage import ProfileStore
from app.tools_state import read_tools_state, save_yituliu
from test_tracked_runner import CallbackAdapter


class QueueImportTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.events = EventBus()
        self.ledger = ExecutionLedger(self.root / "ledger.json", self.events, tools_root=self.root)
        self.adapter = CallbackAdapter(self.events)
        self.runner = MaaRunnerService(self.adapter, self.events, ledger=self.ledger)
        self.profile = Profile(name="daily", tasks=[TaskDefinition(id="data", type="UserDataUpdate", params={
            "oper_box_source": "yituliu", "update_depot": False, "trigger_interval": "Daily"})])
        self.params = self.profile.tasks[0].params
        self.identity = profile_identity(self.profile)
        private = self.root / "private"
        private.mkdir()
        self.enterContext(patch.dict(os.environ, MAA_WEB_YITULIU_DIR=str(private)))
        self.file = private / ("yituliu-" + self.identity)
        self.file.write_bytes(b"fixture-secret\n")
        self.file.chmod(0o600)
        self.enterContext(patch("app.yituliu.operator_options", return_value=[dict(id="char_a", name="A")]))
        self.fetch = self.enterContext(patch("app.yituliu.fetch", return_value=[
            dict(id="char_a", evolvePhase=2, level=60)]))

    async def execute(self, **kwargs):
        await self.runner.run(self.profile, **kwargs)
        return await self.runner.wait_for_completion()

    def record(self):
        return read_tools_state(self.root, identity=self.identity).get("yituliu")

    def history(self):
        return self.runner.reports.snapshot(self.identity)["runs"][0]

    async def test_host_only_scheduled_then_skip_without_adapter_post_or_device_receipt(self):
        self.runner.set_post_action(PostAction(type="stop_redroid"))
        self.runner._execute_post_action = AsyncMock()
        with patch("app.yituliu_queue._token", side_effect=AssertionError) as token:
            preview = self.runner.preview(self.profile)
            token.assert_not_called()
        self.assertNotIn("blocker", preview)
        self.assertEqual(preview["post_action"], "无")
        self.assertEqual(preview["rows"][0]["type"], "Yituliu")
        status = await self.execute(schedule={"slot": 2, "time": "12:08", "mode": "snapshot", "force": False, "once": True})
        self.assertEqual((status.state, status.appended_tasks), ("Completed", 0))
        self.assertEqual(self.record()["operators"][0]["level"], 60)
        run = self.history()
        self.assertEqual((run["status"], run["source"], run["post_action"]), ("completed", "scheduled", "none"))
        self.assertEqual(run["steps"][0]["kind"], "UserDataUpdate")
        self.assertNotIn("OperBox", self.ledger.planning_state(self.profile).get("userdata_sync", {}))
        self.assertIn("已同步一图流", self.runner.preview(self.profile)["rows"][0]["detail"])
        self.assertEqual((await self.execute()).state, "Stopped")
        self.assertEqual(self.history()["steps"][0]["reason"], "not_due")
        self.fetch.assert_called_once_with("fixture-secret")
        self.runner._execute_post_action.assert_not_awaited()
        self.assertFalse(self.adapter.is_connected or self.adapter.calls or self.adapter.stop_calls)
        self.assertNotIn("fixture-secret", str((self.events.recent(), preview, run, self.record())))

    async def test_complete_sync_does_not_require_credentials_to_scan_the_depot(self):
        await self.execute()
        self.file.unlink()
        self.params["update_depot"] = True
        self.fetch.reset_mock()
        with patch("app.yituliu_queue.available", side_effect=AssertionError), \
                patch("app.yituliu_queue._token", side_effect=AssertionError):
            for interval in ("Daily", "Weekly"):
                self.params["trigger_interval"] = interval
                preview = self.runner.preview(self.profile)
                self.assertNotIn("blocker", preview)
                self.assertEqual([s["status"] for s in preview["rows"]], ["ready", "skipped"])
            status = await self.execute(schedule={"slot":1, "time":"04:00", "mode":"follow", "force":False, "once":False})
            self.assertEqual(status.state, "Completed")
            self.assertEqual(self.adapter.batches, [["Depot"]])
            self.assertEqual([s["status"] for s in self.history()["steps"]], ["completed", "skipped"])
            self.assertEqual((await self.execute()).state, "Stopped")
        self.fetch.assert_not_called()

    async def test_missing_binding_still_blocks_due_steps_and_future_periods(self):
        await self.execute()
        self.file.unlink()
        for interval, delta in (("Daily", 1), ("Weekly", 7)):
            self.params["trigger_interval"] = interval
            self.assertNotIn("blocker", self.runner.preview(self.profile))
            later = datetime.now(timezone.utc) + timedelta(days=delta)
            preview = self.runner.preview(self.profile, at=later)
            self.assertIn("凭据", preview["blocker"])
        self.profile.tasks.append(TaskDefinition(id="always", type="UserDataUpdate",
                                                 params={**self.params, "trigger_interval":"EveryTime"}))
        with self.assertRaisesRegex(ValueError, "凭据"):
            await self.execute()
        self.profile.tasks.pop()
        save_yituliu(self.root, self.identity, None, self.record()["version"])
        with self.assertRaisesRegex(ValueError, "凭据"):
            await self.execute()
        self.assertFalse(self.adapter.is_connected)
        self.fetch.assert_called_once()

    async def test_mixed_steps_do_not_dispatch_api_to_core_or_repeat_after_receipt(self):
        self.params["update_depot"] = True
        self.profile.tasks.append(TaskDefinition(id="same", type="UserDataUpdate",
                                                 params={**self.params, "update_depot": False}))
        self.profile.tasks.append(TaskDefinition(id="after", type="Fight", params={"stage": "1-7", "times": 1}))
        self.assertEqual((await self.execute()).state, "Completed")
        self.assertEqual(self.adapter.batches, [["Depot"], ["Fight"]])
        self.fetch.assert_called_once()
        self.assertEqual([s["status"] for s in self.history()["steps"]],
                         ["completed", "completed", "skipped", "completed"])
        self.profile.tasks = self.profile.tasks[:1]
        save_yituliu(self.root, self.identity, None, self.record()["version"])
        self.adapter.is_connected = False
        self.assertEqual((await self.execute()).state, "Completed")
        self.assertFalse(self.adapter.is_connected)
        self.assertEqual(self.fetch.call_count, 2)
        self.assertEqual(set(self.ledger.planning_state(self.profile)["userdata_sync"]), {"Depot"})

    async def test_every_time_and_manual_sync_share_only_external_record(self):
        self.params["trigger_interval"] = "EveryTime"
        for _ in range(2):
            self.assertEqual((await self.execute()).state, "Completed")
        self.assertEqual(self.fetch.call_count, 2)
        self.params.update(trigger_interval="Weekly", oper_box_source="game")
        self.assertEqual(self.runner.preview(self.profile)["rows"][0]["status"], "ready")
        self.params["skip_if_yituliu_synced"] = True
        self.assertEqual(self.runner.preview(self.profile)["rows"][0]["status"], "skipped")

    def paired_queue(self):
        self.params["update_depot"] = True
        self.profile.tasks.append(TaskDefinition(id="after", type="Fight", params={"stage":"1-7", "times":1}))

    async def test_same_task_reads_overlap_and_followers_wait_for_both(self):
        self.paired_queue()
        self.profile.tasks.insert(0, TaskDefinition(id="prior", type="Award"))
        started, release, scanned = threading.Event(), threading.Event(), asyncio.Event()
        start = self.adapter.start
        order = []
        def receive(token):
            order.append("read")
            started.set()
            release.wait(6)
            return self.fetch.return_value
        async def run(wait=True):
            kind = self.adapter.queue[0][1].type
            if kind == "Depot":
                self.assertTrue(await asyncio.to_thread(started.wait, 3))
            ok = await start(wait)
            order.append(kind)
            if kind == "Depot":
                scanned.set()
            return ok
        self.fetch.side_effect, self.adapter.start = receive, run
        try:
            await self.runner.run(self.profile)
            await asyncio.wait_for(scanned.wait(), 4)
            self.assertEqual(order, ["Award", "read", "Depot"])
            self.assertTrue(self.runner.is_running())
            self.assertIsNone(self.record())
            self.assertEqual(self.adapter.batches, [["Award"], ["Depot"]])
        finally:
            release.set()
        self.assertEqual((await self.runner.wait_for_completion()).state, "Completed")
        self.assertEqual(order[-1], "Fight")
        self.assertEqual(self.record()["operators"][0]["level"], 60)
        self.assertEqual([s["status"] for s in self.history()["steps"]], ["completed"] * 4)

    async def test_host_finishes_first_but_followers_wait_for_depot(self):
        self.paired_queue()
        finished = asyncio.Event()
        self.events.add_listener(lambda event: finished.set() if event.type == "maa.tools.yituliu" else None)
        start = self.adapter.start

        async def hold(wait=True):
            if self.adapter.queue[0][1].type == "Depot":
                await asyncio.wait_for(finished.wait(), 3)
                self.assertEqual([s["status"] for s in self.history()["steps"]],
                                 ["queued", "completed", "not_run"])
                self.assertEqual(self.adapter.batches, [])
            return await start(wait)

        self.adapter.start = hold
        self.assertEqual((await self.execute()).state, "Completed")
        self.assertEqual(self.adapter.batches, [["Depot"], ["Fight"]])
        self.assertEqual([s["status"] for s in self.history()["steps"]], ["completed"] * 3)

    async def test_network_failure_keeps_the_depot_receipt_and_stops_followers(self):
        self.paired_queue()
        self.fetch.side_effect = OSError("fixture-secret")
        result = await self.execute()
        self.assertEqual(result.state, "Failed")
        self.assertEqual(self.adapter.batches, [["Depot"]])
        self.assertIsNone(self.record())
        self.assertEqual([s["status"] for s in self.history()["steps"]], ["completed", "failed", "not_run"])
        self.assertNotIn("fixture-secret", str((result, self.history(), self.events.recent())))
        self.assertEqual([s["status"] for s in self.runner.preview(self.profile)["rows"][:2]], ["skipped", "ready"])

    async def test_missing_depot_data_preserves_successful_external_step_without_starting_fight(self):
        self.paired_queue()
        self.adapter.depot_data = False
        result = await self.execute()
        self.assertEqual(result.state, "Failed")
        self.assertIn("仓库识别", result.last_error)
        self.assertEqual(self.adapter.batches, [["Depot"]])
        self.assertEqual(self.record()["operators"][0]["level"], 60)
        self.assertEqual([s["status"] for s in self.history()["steps"]], ["unconfirmed", "completed", "not_run"])
        self.assertEqual([s["status"] for s in self.runner.preview(self.profile)["rows"][:2]], ["ready", "skipped"])

    async def test_stopping_a_pair_discards_late_network_data(self):
        self.paired_queue()
        started, release, returned = threading.Event(), threading.Event(), threading.Event()
        def receive(token):
            started.set()
            release.wait(6)
            returned.set()
            return self.fetch.return_value
        self.fetch.side_effect = receive
        try:
            await self.runner.run(self.profile)
            self.assertTrue(await asyncio.to_thread(started.wait, 3))
            await self.runner.stop()
            status = await asyncio.wait_for(self.runner.wait_for_completion(), 2)
            self.assertEqual(status.state, "Stopped")
        finally:
            release.set()
        self.assertTrue(await asyncio.to_thread(returned.wait, 2))
        self.assertIsNone(self.record())
        self.assertNotIn("Fight", [c.type for c in self.adapter.calls])
        self.assertEqual(self.history()["steps"][1]["status"], "stopped")

    async def test_unconfirmed_account_switch_never_starts_either_read(self):
        self.paired_queue()
        self.profile.tasks.insert(0, TaskDefinition(id="wake", type="StartUp", params={"account":"private-account"}))
        path = self.file.with_name("yituliu-" + profile_identity(self.profile))
        path.write_bytes(b"fixture-secret\n")
        path.chmod(0o600)
        self.adapter.emit = lambda *args, **kwargs: None
        self.adapter.task_completed = lambda key: True
        result = await self.execute()
        self.assertEqual(result.state, "Failed")
        self.assertEqual(self.adapter.batches, [["StartUp"]])
        self.fetch.assert_not_called()

    async def test_auto_import_rejects_partial_records_and_stops_before_later_tasks(self):
        await self.execute()
        first = self.record()
        self.params["trigger_interval"] = "EveryTime"
        self.fetch.return_value.append(dict(id="char_unknown"))
        self.profile.tasks.append(TaskDefinition(id="after", type="Fight", params={"stage": "1-7", "times": 1}))
        self.assertEqual((await self.execute()).state, "Failed")
        self.assertFalse(self.adapter.calls)
        self.assertEqual([step["status"] for step in self.history()["steps"]], ["failed", "not_run"])
        self.assertEqual(self.record(), first)

    async def test_error_never_includes_token_or_attempts_game_fallback(self):
        self.fetch.side_effect = OSError("fixture-secret")
        status = await self.execute()
        self.assertEqual(status.state, "Failed")
        self.assertEqual(self.history()["status"], "failed")
        self.assertFalse(self.adapter.is_connected or self.adapter.calls or self.adapter.stop_calls)
        self.assertNotIn("fixture-secret", str((status, self.events.recent(), self.history())))

    async def test_concurrent_manual_import_wins(self):
        def receive(token):
            save_yituliu(self.root, self.identity, dict(skipped=0, operators=[
                dict(id="char_a", elite=2, level=70)]), "")
            return self.fetch.return_value
        self.fetch.side_effect = receive
        status = await self.execute()
        self.assertEqual(status.state, "Failed")
        self.assertIn("变化", status.last_error)
        self.assertEqual(self.record()["operators"][0]["level"], 70)

    async def test_stop_while_reading_does_not_publish_late_result(self):
        started, release, finished = threading.Event(), threading.Event(), threading.Event()
        def slow(token):
            started.set()
            release.wait(5)
            finished.set()
            return self.fetch.return_value
        self.fetch.side_effect = slow
        try:
            await self.runner.run(self.profile)
            self.assertTrue(await asyncio.to_thread(started.wait, 2))
            await self.runner.stop()
            status = await asyncio.wait_for(self.runner.wait_for_completion(), 2)
            self.assertEqual(status.state, "Stopped")
            self.assertEqual(self.history()["steps"][0]["status"], "stopped")
        finally:
            release.set()
        self.assertTrue(await asyncio.to_thread(finished.wait, 2))
        self.assertFalse(self.adapter.stop_calls)
        self.assertIsNone(self.record())

    async def test_binding_scope_simulation_and_external_call_guards(self):
        self.assertTrue(self.runner.sync_available(self.identity))
        with self.assertRaisesRegex(ValueError, "远程"):
            await self.execute(remote=True)
        with self.assertRaisesRegex(ValueError, "配置队列"):
            await self.runner.run_external(self.profile, AppendCall(task_id="fake", type="Yituliu", params={}))
        simulated = MaaRunnerService(DryRunMaaAdapter(), self.events, ledger=self.ledger)
        with self.assertRaisesRegex(ValueError, "模拟"):
            await simulated.run(self.profile)
        other = self.profile.model_copy(deep=True)
        other.adb.address = "127.0.0.1:6001"
        with self.assertRaisesRegex(ValueError, "已变化"):
            await self.runner.run(self.profile, context_profile=other)
        self.assertIn("blocker", self.runner.preview(other))
        self.file.write_bytes(b"")
        self.assertIn("blocker", self.runner.preview(self.profile))
        with self.assertRaisesRegex(ValueError, "凭据"):
            await self.execute()
        self.params["oper_box_source"] = "unknown"
        with self.assertRaisesRegex(ValueError, "来源"):
            await self.execute()
        self.fetch.assert_not_called()
        self.assertFalse(self.adapter.is_connected)

    def host_client(self, runner=None):
        store = ProfileStore(self.root / "data/profiles")
        store.save(self.profile)
        store.save(Profile(name="other"))
        app = FastAPI()
        app.include_router(create_api_router(store, runner or self.runner, self.events, project_root=self.root))
        client = self.enterContext(TestClient(app))
        def submit(data, name="daily", identity=None):
            headers = {"If-Match": client.get("/api/profiles/" + name).headers["etag"],
                       "X-MAA-Tools-Identity": identity or self.identity}
            response = client.post("/api/tools/yituliu?profile_name=" + name, headers=headers, json=data)
            self.assertNotIn("fixture-secret", response.text)
            self.assertFalse(self.adapter.is_connected)
            return response
        return submit

    def test_tool_host_read_reuses_scoped_binding_and_rejects_stale_or_ambiguous_requests(self):
        submit = self.host_client()
        request = {"use_host": True, "version": ""}
        for data in ({"use_host": 1}, {"use_host": False}, {"clear": True}, {"token": "fixture-secret"},
                     {"path": "fixture-secret"}, {"url": "fixture-secret"}):
            self.assertEqual(submit({**request, **data}).status_code, 400)
        self.assertEqual(submit(request, "other").status_code, 409)
        self.assertEqual(submit(request, "other", profile_identity(Profile(name="other"))).status_code, 400)
        self.fetch.assert_not_called()
        response = submit(request)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.fetch.assert_called_once_with("fixture-secret")
        record = self.record()
        self.assertEqual(record["operators"][0]["level"], 60)
        self.assertEqual(submit(request).status_code, 409)
        self.assertEqual(self.fetch.call_count, 1)
        self.fetch.return_value.append(dict(id="char_future", level=1))
        self.assertEqual(submit({**request, "version": record["version"]}).status_code, 400)
        self.assertEqual(self.record(), record)
        self.assertNotIn("fixture-secret", str(self.events.recent()))

    def test_simulated_tool_cannot_use_host_credentials(self):
        submit = self.host_client(MaaRunnerService(DryRunMaaAdapter(), self.events, ledger=self.ledger))
        self.assertEqual(submit({"use_host": True, "version": ""}).status_code, 400)
        self.fetch.assert_not_called()

    def test_host_button_cannot_overwrite_a_newer_record_or_read_a_revoked_binding(self):
        submit = self.host_client()
        request = {"use_host": True, "version": ""}

        def concurrent_change(_token):
            save_yituliu(self.root, self.identity, {"skipped": 0, "operators": [
                {"id": "char_a", "name": "A", "level": 78}]}, "")
            return self.fetch.return_value

        self.fetch.side_effect = concurrent_change
        self.assertEqual(submit(request).status_code, 409)
        saved = self.record()
        self.assertEqual(saved["operators"][0]["level"], 78)
        self.file.unlink()
        self.assertEqual(submit({**request, "version": saved["version"]}).status_code, 400)
        self.assertEqual(self.record(), saved)
        self.assertEqual(self.fetch.call_count, 1)

    def test_host_availability_is_scoped_and_portable_profiles_do_not_grant_access(self):
        store = ProfileStore(self.root / "data/profiles")
        store.save(self.profile)
        store.save(Profile(name="other"))
        app = FastAPI()
        app.include_router(create_api_router(store, self.runner, self.events, project_root=self.root))
        with TestClient(app) as client, patch("app.yituliu_queue._token") as token:
            response = client.get("/api/tools/state?profile_name=daily")
            self.assertTrue(response.json()["yituliu_queue_available"])
            self.assertNotIn("fixture-secret", response.text)
            self.assertNotIn("yituliu_queue_available", client.get("/api/tools/state?profile_name=other").json())
            token.assert_not_called()
        self.profile.tasks.append(TaskDefinition(id="normal", type="UserDataUpdate", params={"update_depot": True}))
        report = export_template(self.profile.model_dump())
        self.assertEqual(len(report["rows"]), 1)
        self.assertNotIn("oper_box_source", str(report["document"]))

    def test_only_absolute_directory_and_private_regular_files(self):
        with patch.dict(os.environ, MAA_WEB_YITULIU_DIR="relative"):
            self.assertFalse(yituliu_queue.available(self.identity))
        self.assertFalse(yituliu_queue.available("../anything"))
        self.file.write_bytes(b"a" * 1027)
        self.assertFalse(yituliu_queue.available(self.identity))
        if os.name == "posix":
            self.file.write_bytes(b"example")
            self.file.chmod(0o644)
            self.assertFalse(yituliu_queue.available(self.identity))
            self.file.unlink()
            self.file.symlink_to(self.root / "ledger.json")
            self.assertFalse(yituliu_queue.available(self.identity))
