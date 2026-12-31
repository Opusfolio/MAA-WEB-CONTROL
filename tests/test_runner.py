import asyncio
import platform
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from app.events import EventBus
from app.models import AppendCall, PostAction, Profile, TaskDefinition
from app.runner import DryRunMaaAdapter, MaaRunnerService
from app.run_guard import ReviewRequired, RunGuard


class FakeRunnerAdapter:
    def __init__(self, final_status="Completed", append_error=None, wait_for_stop=False):
        self._task_chain_status = final_status
        self.append_error = append_error
        self.wait_for_stop = wait_for_stop
        self.started = asyncio.Event()
        self.stop_called = False
        self.appended: list[AppendCall] = []
        self.start_calls = 0
        self.connect_calls = 0

    @property
    def task_chain_status(self):
        return self._task_chain_status

    async def connect(self, profile):
        self.connect_calls += 1
        return True

    async def append_task(self, call: AppendCall):
        self.appended.append(call)
        if self.append_error:
            raise self.append_error
        return 100

    async def start(self, wait: bool = True):
        self.start_calls += 1
        self.started.set()
        while self.wait_for_stop and not self.stop_called:
            await asyncio.sleep(0)
        return True

    async def stop(self):
        self.stop_called = True
        self._task_chain_status = "Stopped"
        return True


class SequenceStatusAdapter(FakeRunnerAdapter):
    def __init__(self, statuses):
        super().__init__("Completed")
        self.statuses = list(statuses)

    async def start(self, wait: bool = True):
        await super().start()
        if self.statuses:
            self._task_chain_status = self.statuses.pop(0)
        return True


def profile_with_task():
    return Profile(name="daily", tasks=[TaskDefinition(id="award", type="Award")])


def profile_with_startup_retry():
    return Profile(name="daily", tasks=[
        TaskDefinition(
            id="startup",
            type="StartUp",
            params={
                "start_game_enabled": True,
                "startup_retry_times": 3,
                "startup_retry_command_a": "docker stop redroid",
                "startup_retry_wait_a_seconds": 7,
                "startup_retry_command_b": "docker start redroid",
                "startup_retry_wait_b_seconds": 11,
            },
        ),
        TaskDefinition(id="award", type="Award"),
    ])


def _extract_card_text(card) -> str:
    if not isinstance(card, dict):
        return ""
    return "\n".join(item.get("content", "") for item in card.get("items", []))


class DevicePostActionTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.docker = self.enterContext(patch("app.host_commands._docker", new_callable=AsyncMock))
        self.adapter = SequenceStatusAdapter(["Completed", "Completed"])
        self.adapter.task_completed = Mock(return_value=True)
        self.adapter.invalidate_connection = Mock()
        self.notices = []
        self.events = EventBus()

        async def notify(kind, payload):
            self.notices.append(kind)

        self.runner = MaaRunnerService(self.adapter, self.events, run_event_callback=notify)
        self.profile = profile_with_task()
        self.profile.adb.client_type = "Bilibili"

    async def finish(self, action):
        self.runner.set_post_action(PostAction(type=action, command="docker stop unrelated"))
        await self.runner.run(self.profile)
        return await self.runner.wait_for_completion()

    def types(self):
        return [e.type for e in self.events.recent()]

    async def test_close_game_requires_a_separate_batch_and_exact_native_receipt(self):
        append = self.adapter.append_task

        async def numbered(call):
            await append(call)
            return 99 + len(self.adapter.appended)

        self.adapter.append_task = numbered
        result = await self.finish("exit_game")
        self.assertEqual((result.state, result.appended_tasks, result.total_tasks), ("Completed", 1, 1))
        self.assertEqual(self.adapter.start_calls, 2)
        self.assertEqual([c.type for c in self.adapter.appended], ["Award", "CloseDown"])
        self.assertEqual(self.adapter.appended[-1].params["client_type"], "Bilibili")
        self.adapter.task_completed.assert_called_once_with(101)
        self.assertFalse(self.adapter.stop_called)
        self.assertLess(self.types().index("runner.post_action.completed"), self.types().index("runner.completed"))
        self.docker.assert_not_awaited()

    async def test_explicit_last_close_reuses_its_exact_receipt(self):
        self.profile.tasks = [TaskDefinition(id="end", type="CloseDown", params={"client_type": "Bilibili"})]
        result = await self.finish("exit_game")
        self.assertEqual(result.state, "Completed")
        self.assertEqual([c.type for c in self.adapter.appended], ["CloseDown"])
        self.adapter.task_completed.assert_called_once_with(100)

    async def test_missing_close_receipt_blocks_success_and_further_runs(self):
        self.adapter.task_completed.return_value = False
        result = await self.finish("exit_game")
        self.assertEqual((result.state, result.review["reason"]), ("Failed", "missing_receipt"))
        self.assertIn("runner.post_action.error", self.types())
        self.assertNotIn("complete", self.notices)

    async def test_native_failure_makes_successful_queue_partial(self):
        self.adapter.statuses = ["Completed", "Failed"]
        result = await self.finish("exit_game")
        self.assertEqual(result.state, "Partial")
        self.assertIn("退出游戏", result.last_error)
        self.assertEqual(self.notices, ["start", "completed_with_errors"])
        self.assertNotIn("runner.completed", self.types())

    async def test_stop_same_redroid_by_id_then_verify(self):
        key = "a" * 64
        self.docker.side_effect = [f"/redroid|{key}|running", key, f"/redroid|{key}|exited"]
        result = await self.finish("stop_redroid")
        self.assertEqual(result.state, "Completed")
        self.assertEqual([c.args[-1] for c in self.docker.await_args_list], ["redroid", key, key])
        self.assertEqual([c.args[0] for c in self.docker.await_args_list], ["inspect", "stop", "inspect"])
        self.assertEqual(self.adapter.start_calls, 1)
        self.assertFalse(self.adapter.stop_called)
        self.adapter.invalidate_connection.assert_called_once()
        self.assertIn("runner.post_action.completed", self.types())

    async def test_docker_command_success_without_exit_is_partial(self):
        observed = "/redroid|" + "b" * 64 + "|running"
        self.docker.side_effect = [observed, "", observed]
        result = await self.finish("stop_redroid")
        self.assertEqual(result.state, "Partial")
        self.assertIn("未确认", result.last_error)
        self.assertNotIn("complete", self.notices)
        self.assertIn("runner.post_action.error", self.types())
        self.adapter.invalidate_connection.assert_called_once()

    async def test_post_action_changed_during_inspect_never_stops_container(self):
        async def inspect(*args):
            self.runner.set_post_action(PostAction())
            return "/redroid|" + "a" * 64 + "|running"

        self.docker.side_effect = inspect
        result = await self.finish("stop_redroid")
        self.assertEqual(result.state, "Partial")
        self.docker.assert_awaited_once()

    async def test_dry_run_has_no_device_effects(self):
        self.runner.set_adapter(DryRunMaaAdapter())
        await self.finish("stop_redroid")
        await self.finish("exit_game")
        self.docker.assert_not_awaited()
        self.assertEqual(self.types().count("runner.post_action.skipped"), 2)

    async def test_failed_or_stopped_queues_skip_both_device_actions(self):
        for outcome, action in (("Failed", "exit_game"), ("Stopped", "stop_redroid"), ("Failed", "stop_redroid")):
            self.adapter.statuses = [outcome]
            result = await self.finish(action)
            self.assertEqual(result.state, outcome)
        self.assertNotIn("runner.post_action", self.types())
        self.assertEqual(self.adapter.start_calls, 3)
        self.docker.assert_not_awaited()


class RunnerStateTest(unittest.IsolatedAsyncioTestCase):
    async def test_custom_command_manual_stop_policy_and_preview(self):
        async def notify(kind, payload):
            if kind == "stopped":
                await asyncio.sleep(0)  # Simulate delivery after the stop receipt.

        for policy, hint in (("skip", "手动停止时跳过"), ("legacy", "沿用旧设置"), ("manual", "战斗后停止时也可能")):
            with self.subTest(policy=policy):
                commands = AsyncMock()
                adapter = FakeRunnerAdapter(wait_for_stop=True)
                runner = MaaRunnerService(adapter, EventBus(), command_runner=commands,
                                          run_event_callback=notify if policy == "legacy" else None)
                runner.set_post_action(PostAction(type="run_command", command="docker stop redroid",
                                                  command_stop_policy=policy))
                preview = runner.preview(profile_with_task())
                self.assertIn(hint, str(preview["warnings"]))
                self.assertNotIn("docker stop redroid", str(preview))
                await runner.run(profile_with_task())
                await asyncio.wait_for(adapter.started.wait(), 2)
                await runner.stop()
                self.assertEqual((await runner.wait_for_completion()).state, "Stopped")
                self.assertEqual(commands.await_count, int(policy != "skip"))

    async def test_manual_stop_command_requires_successful_stop_acknowledgement(self):
        for accepted in (True, False):
            commands, drain, reply = AsyncMock(), asyncio.Event(), asyncio.Event()
            adapter = FakeRunnerAdapter(wait_for_stop=True)

            async def slow_stop():
                adapter.stop_called = True
                drain.set()
                await reply.wait()
                return accepted

            adapter.stop = slow_stop
            runner = MaaRunnerService(adapter, EventBus(), command_runner=commands)
            runner.set_post_action(PostAction(type="run_command", command="docker stop redroid", command_stop_policy="manual"))
            await runner.run(profile_with_task())
            await asyncio.wait_for(adapter.started.wait(), 2)
            pending = asyncio.create_task(runner.stop())
            await asyncio.wait_for(drain.wait(), 2)
            await asyncio.sleep(0)
            commands.assert_not_awaited()
            reply.set()
            if accepted:
                await pending
            else:
                with self.assertRaises(ReviewRequired):
                    await pending
            result = await runner.wait_for_completion()
            self.assertEqual(bool(result.review), not accepted)
            self.assertEqual(commands.await_count, int(accepted))

    async def test_manual_stop_command_cannot_run_on_shutdown_or_changed_settings(self):
        for change in (True, False):
            commands = AsyncMock()
            adapter = FakeRunnerAdapter(wait_for_stop=True)
            runner = MaaRunnerService(adapter, EventBus(), command_runner=commands)
            action = PostAction(type="run_command", command="docker stop redroid", command_stop_policy="manual")
            runner.set_post_action(action)
            await runner.run(profile_with_task())
            await asyncio.wait_for(adapter.started.wait(), 2)
            if change:
                runner.set_post_action(action.model_copy(update={"command_stop_policy": "skip"}))
                await runner.stop()
            else:
                await runner.shutdown()
            self.assertEqual((await runner.wait_for_completion()).state, "Stopped")
            commands.assert_not_awaited()

    async def test_core_stopping_itself_does_not_authorise_a_manual_stop_command(self):
        commands = AsyncMock()
        runner = MaaRunnerService(FakeRunnerAdapter("Stopped"), EventBus(), command_runner=commands)
        runner.set_post_action(PostAction(type="run_command", command="docker stop redroid", command_stop_policy="manual"))
        await runner.run(profile_with_task())
        self.assertEqual((await runner.wait_for_completion()).state, "Stopped")
        commands.assert_not_awaited()

    def test_existing_disk_command_is_distinct_from_a_new_command(self):
        from app.models import SchedulerConfig
        existing = {"post_action": {"type": "run_command", "command": "docker stop redroid"}}
        saved = SchedulerConfig.model_validate(existing, context={"from_disk": True})
        self.assertEqual(saved.post_action.command_stop_policy, "legacy")
        self.assertEqual(SchedulerConfig.model_validate(existing).post_action.command_stop_policy, "skip")
        for policy in ("skip", "manual", "legacy"):
            saved.post_action.command_stop_policy = policy
            restored = SchedulerConfig.model_validate_json(saved.model_dump_json(), context={"from_disk": True})
            self.assertEqual(restored, saved)
        with self.assertRaises(ValueError):
            PostAction(command_stop_policy="yes")

    async def test_rogue_zero_skips_and_large_counts_require_direct_approval(self):
        from app.run_safety import ConfirmationRequired, check_scheduled_profile
        adapter, commands = FakeRunnerAdapter(), AsyncMock()
        runner = MaaRunnerService(adapter, EventBus(), command_runner=commands)
        profile = Profile(name="daily", tasks=[TaskDefinition(id="r", type="Roguelike", params={"starts_count": 0})])
        runner.set_post_action(PostAction(type="run_command", command="must-not-run"))
        preview = runner.preview(profile)
        self.assertEqual(preview["rows"][0]["status"], "skipped")
        self.assertEqual(preview["post_action"], "无")
        await runner.run(profile)
        self.assertEqual((await runner.wait_for_completion()).state, "Stopped")
        commands.assert_not_awaited()
        profile.tasks[0].params = {"starts_count": "99999", "investment_enabled": True, "invest_count": 5}
        with self.assertRaisesRegex(ValueError, "定时"):
            check_scheduled_profile(profile)
        with self.assertRaisesRegex(ValueError, "手动"):
            await runner.run(profile)
        with self.assertRaises(ConfirmationRequired) as approval:
            await runner.run(profile, confirmation="")
        self.assertIn("投资上限 5 次", runner.preview(profile)["rows"][0]["detail"])
        profile.tasks[0].params["starts_count"] = 100000
        with self.assertRaises(ConfirmationRequired):
            await runner.run(profile, confirmation=approval.exception.token)
        self.assertEqual((adapter.connect_calls, adapter.start_calls, adapter.appended), (0, 0, []))

    async def test_rogue_roles_come_from_current_adapter_and_not_profile_params(self):
        adapter = FakeRunnerAdapter()
        runner = MaaRunnerService(adapter, EventBus())
        profile = Profile(name='daily', tasks=[TaskDefinition(id='r', type='Roguelike', params={
            'core_char_list':[{'name':'A'}, {'name':'B'}], 'source_dir':'unused', 'private':'unused'})])
        with tempfile.TemporaryDirectory() as folder:
            adapter._core_dir = folder
            resource = Path(folder) / 'resource'
            resource.mkdir()
            path = resource / 'battle_data.json'
            path.write_text('{"chars":{"x":{"name":"A","profession":"MEDIC"},"y":{"name":"B","profession":"MEDIC"}}}')
            with self.assertRaisesRegex(ValueError, '职业'):
                runner.preview(profile)
            path.write_text('broken')
            with self.assertRaisesRegex(ValueError, '职业'):
                await runner.run(profile)
            self.assertEqual(adapter.connect_calls, 0)
            path.write_text('{"chars":{"x":{"name":"A","profession":"MEDIC"},"y":{"name":"B","profession":"TANK"}}}')
            await runner.run(profile)
            self.assertEqual((await runner.wait_for_completion()).state, 'Completed')
            self.assertNotIn('unused', str(adapter.appended))

    async def test_stop_interrupts_recovery_delay_without_another_command_or_connect(self):
        adapter = SequenceStatusAdapter(["Failed", "Completed"])
        commands = AsyncMock()
        events = EventBus()
        waiting = asyncio.Event()
        events.add_listener(lambda event: waiting.set() if event.type == "runner.startup_retry.waiting" else None)
        runner = MaaRunnerService(adapter, events, command_runner=commands)
        await runner.run(profile_with_startup_retry())
        await asyncio.wait_for(waiting.wait(), 1)
        await runner.stop()
        result = await asyncio.wait_for(runner.wait_for_completion(), 1)
        self.assertEqual(result.state, "Stopped")
        self.assertEqual((adapter.connect_calls, adapter.start_calls), (1, 1))
        commands.assert_awaited_once()
        self.assertIsNone(result.review)

    async def test_disconnect_during_final_notification_suppresses_post_command(self):
        adapter = FakeRunnerAdapter()
        commands = AsyncMock()

        async def notify(kind, payload):
            if kind == "complete":
                adapter.uncertain_reason = "disconnected"

        runner = MaaRunnerService(adapter, EventBus(), command_runner=commands, run_event_callback=notify)
        runner.set_post_action(PostAction(type="run_command", command="docker stop redroid"))
        await runner.run(profile_with_task())
        result = await runner.wait_for_completion()
        self.assertEqual(result.review["reason"], "disconnected")
        commands.assert_not_awaited()

    async def test_incomplete_startup_cannot_run_recovery_or_post_action_or_force_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "guard.json"
            adapter = FakeRunnerAdapter(None)
            commands = AsyncMock()
            runner = MaaRunnerService(adapter, EventBus(), guard=RunGuard(path), command_runner=commands)
            runner.set_post_action(PostAction(type="run_command", command="docker stop redroid"))
            profile = profile_with_startup_retry()
            initial = await runner.run(profile)
            self.assertRegex(initial.run_id, r"^[0-9a-f]{32}$")
            self.assertEqual(RunGuard(path).review(idle=True)["reason"], "interrupted")
            result = await runner.wait_for_completion()
            self.assertEqual(result.state, "Failed")
            self.assertEqual(result.review["reason"], "missing_receipt")
            self.assertTrue(result.review["can_acknowledge"])
            self.assertEqual(result.run_id, initial.run_id)
            self.assertEqual(adapter.start_calls, 1)
            self.assertEqual([call.type for call in adapter.appended], ["StartUp"])
            self.assertTrue(adapter.stop_called)
            commands.assert_not_awaited()
            with self.assertRaises(ReviewRequired):
                await runner.run(profile, force_start=True)
            with self.assertRaises(ReviewRequired):
                await runner.run_external(profile, AppendCall(task_id="tool", type="Award", params={}))
            self.assertFalse(runner.begin_maintenance())
            self.assertTrue(RunGuard(path).blocked)
            self.assertTrue(runner.preview(profile)["rows"])
            self.assertIsNone(runner.acknowledge_review(result.review["id"]).review)
            self.assertEqual(adapter.start_calls, 1)
            commands.assert_not_awaited()
            self.assertFalse(RunGuard(path).blocked)
            runner.set_post_action(PostAction())
            adapter._task_chain_status = "Completed"
            await runner.run(profile_with_task())
            self.assertEqual((await runner.wait_for_completion()).state, "Completed")

    async def test_cancelled_stop_request_cannot_leave_late_native_stop_racing_another_job(self):
        adapter = FakeRunnerAdapter(wait_for_stop=True)
        entered, release = asyncio.Event(), asyncio.Event()
        async def stop():
            adapter.stop_called = True
            entered.set()
            await release.wait()
            return False
        adapter.stop = stop
        runner = MaaRunnerService(adapter, EventBus())
        await runner.run(profile_with_task())
        await asyncio.wait_for(adapter.started.wait(), 1)
        stop_task = asyncio.create_task(runner.stop())
        await asyncio.wait_for(entered.wait(), 1)
        stop_task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await stop_task
        await asyncio.wait_for(runner.wait_for_completion(), 1)
        self.assertTrue(runner.is_running())
        with self.assertRaises(RuntimeError):
            await runner.run(profile_with_task())
        release.set()
        await runner.shutdown()
        self.assertFalse(runner.is_running())
        review = runner.status().review
        self.assertEqual(review["reason"], "stop_failed")
        self.assertFalse(review["can_acknowledge"])
        with self.assertRaises(ReviewRequired):
            runner.acknowledge_review(review["id"])

    async def test_external_acknowledgement_does_not_make_disconnect_a_success(self):
        adapter = FakeRunnerAdapter()
        release = asyncio.Event()
        adapter.wait_until_idle = release.wait
        runner = MaaRunnerService(adapter, EventBus())
        result = await runner.run_external(profile_with_task(), AppendCall(task_id="tool", type="Award", params={}))
        self.assertTrue(result["ok"])
        adapter.uncertain_reason = "disconnected"
        release.set()
        status = await runner.wait_for_completion()
        self.assertEqual(status.state, "Failed")
        self.assertEqual(status.review["reason"], "disconnected")
        self.assertTrue(adapter.stop_called)

    async def test_marker_failure_blocks_before_any_device_access(self):
        adapter = FakeRunnerAdapter()
        runner = MaaRunnerService(adapter, EventBus())
        with patch.object(runner.guard, "_write", side_effect=OSError("disk full")):
            with self.assertRaises(ReviewRequired):
                await runner.run(profile_with_task())
        self.assertFalse(runner.is_running())
        self.assertEqual(adapter.connect_calls, 0)
        self.assertEqual(adapter.start_calls, 0)
        self.assertFalse(adapter.stop_called)
        self.assertEqual(runner.status().review["reason"], "storage_error")

    async def test_expired_fight_is_logged_and_does_not_block_later_tasks(self):
        with tempfile.TemporaryDirectory() as directory:
            adapter = FakeRunnerAdapter()
            adapter._core_dir = Path(directory)
            runner = MaaRunnerService(adapter, EventBus())
            profile = Profile(name="daily", tasks=[
                TaskDefinition(id="fight", type="Fight", params={"stage_plan": ["DS-6", "LS-6", "1-7"]}),
                TaskDefinition(id="closed", type="Fight", params={"stage": "DS-6"}),
                TaskDefinition(id="award", type="Award"),
            ])
            await runner.run(profile)
            result = await runner.wait_for_completion()
            self.assertEqual(result.state, "Completed")
            self.assertEqual([c.task_id for c in adapter.appended], ["fight", "award"])
            self.assertEqual(adapter.appended[0].params["stage"], "LS-6")
            messages = "\n".join(_extract_card_text(c) for c in runner.log_service.cards())
            self.assertIn("DS-6 未开放，改用 LS-6", messages)
            self.assertIn("跳过本项作战", messages)

    async def test_only_closed_fight_does_not_connect_or_start(self):
        with tempfile.TemporaryDirectory() as directory:
            adapter = FakeRunnerAdapter()
            adapter._core_dir = Path(directory)
            runner = MaaRunnerService(adapter, EventBus())
            runner.set_post_action(PostAction(type="exit_game"))
            await runner.run(Profile(name="daily", tasks=[
                TaskDefinition(id="fight", type="Fight", params={"stage": "DS-6"}),
            ]))
            self.assertEqual((await runner.wait_for_completion()).state, "Stopped")
            self.assertEqual((adapter.connect_calls, adapter.start_calls), (0, 0))
            self.assertFalse(adapter.stop_called)

    async def test_completed_callback_status_finishes_completed(self):
        events = EventBus()
        runner = MaaRunnerService(FakeRunnerAdapter("Completed"), events)

        await runner.run(profile_with_task())
        await runner._task

        self.assertEqual(runner.status().state, "Completed")
        self.assertEqual(events.recent()[-1].type, "runner.completed")

    async def test_run_event_callback_fires_on_complete(self):
        events = EventBus()
        captured: list[tuple[str, dict]] = []

        async def callback(event_type: str, payload: dict) -> None:
            captured.append((event_type, payload))

        runner = MaaRunnerService(FakeRunnerAdapter("Completed"), events, run_event_callback=callback)
        await runner.run(profile_with_task())
        await runner._task

        self.assertEqual([event for event, _ in captured], ["start", "complete"])
        self.assertEqual(captured[-1][1]["profile"], "daily")
        self.assertEqual(captured[-1][1]["state"], "Completed")

    async def test_run_event_callback_fires_on_timeout(self):
        events = EventBus()
        captured: list[tuple[str, dict]] = []

        async def callback(event_type: str, payload: dict) -> None:
            captured.append((event_type, payload))

        class HangingAdapter(FakeRunnerAdapter):
            async def start(self, wait: bool = True):
                await asyncio.sleep(60)
                return True

        runner = MaaRunnerService(HangingAdapter("Completed"), events, run_event_callback=callback)
        runner.set_task_timeout_minutes(0)
        runner._task_timeout_minutes = 0
        # Force the timeout window short by patching internal field
        runner._task_timeout_minutes = 1 / 600  # ~100ms in minutes for test purposes

        await runner.run(profile_with_task())
        await runner._task

        self.assertEqual([event for event, _ in captured], ["start", "timeout"])
        self.assertEqual(runner.status().state, "Failed")
        self.assertEqual(runner.status().review["reason"], "timeout")

    async def test_mixed_queue_uses_only_error_marked_completion(self):
        adapter = FakeRunnerAdapter("Failed")
        adapter.completed_with_errors = True
        captured = []

        async def callback(kind, payload):
            captured.append((kind, payload))

        runner = MaaRunnerService(adapter, EventBus(), run_event_callback=callback)
        await runner.run(profile_with_task())
        self.assertEqual((await runner.wait_for_completion()).state, "Completed")
        self.assertEqual([kind for kind, _ in captured], ["start", "completed_with_errors"])
        self.assertIn("失败", captured[-1][1]["last_error"])

    @patch.dict("os.environ", MAA_WEB_ALLOW_ARBITRARY_SHELL="1")
    async def test_post_action_run_command_executes_shell(self):
        events = EventBus()
        runner = MaaRunnerService(FakeRunnerAdapter("Completed"), events)
        if platform.system() == "Windows":
            command = 'cmd /c "echo hello-from-post-action"'
        else:
            command = "echo hello-from-post-action"
        runner.set_post_action(PostAction(type="run_command", command=command, command_timeout_seconds=10))

        await runner.run(profile_with_task())
        await runner._task

        log_text = "\n".join(_extract_card_text(card) for card in runner.log_service.cards("current"))
        self.assertIn("hello-from-post-action", log_text)
        event_types = [event.type for event in events.recent()]
        self.assertNotIn("runner.post_action.error", event_types)

    @patch.dict("os.environ", MAA_WEB_ALLOW_ARBITRARY_SHELL="1")
    async def test_post_action_run_command_reports_failure(self):
        events = EventBus()
        runner = MaaRunnerService(FakeRunnerAdapter("Completed"), events)
        if platform.system() == "Windows":
            command = "cmd /c exit 7"
        else:
            command = "sh -c 'exit 7'"
        runner.set_post_action(PostAction(type="run_command", command=command, command_timeout_seconds=10))

        await runner.run(profile_with_task())
        await runner._task

        event_types = [event.type for event in events.recent()]
        self.assertIn("runner.post_action.error", event_types)

    async def test_post_action_run_command_skips_when_empty(self):
        events = EventBus()
        runner = MaaRunnerService(FakeRunnerAdapter("Completed"), events)
        runner.set_post_action(PostAction(type="run_command", command="   "))

        await runner.run(profile_with_task())
        await runner._task

        event_types = [event.type for event in events.recent()]
        self.assertNotIn("runner.post_action.error", event_types)

    async def test_run_event_callback_fires_on_chain_failure(self):
        events = EventBus()
        captured: list[tuple[str, dict]] = []

        async def callback(event_type: str, payload: dict) -> None:
            captured.append((event_type, payload))

        runner = MaaRunnerService(FakeRunnerAdapter("Failed"), events, run_event_callback=callback)
        await runner.run(profile_with_task())
        await runner._task

        self.assertEqual([event for event, _ in captured], ["start", "error"])
        self.assertEqual(captured[-1][1]["state"], "Failed")

    async def test_error_callback_status_finishes_failed(self):
        events = EventBus()
        runner = MaaRunnerService(FakeRunnerAdapter("Failed"), events)

        await runner.run(profile_with_task())
        await runner._task

        self.assertEqual(runner.status().state, "Failed")
        self.assertEqual(events.recent()[-1].type, "runner.failed")

    async def test_stopped_callback_status_finishes_stopped(self):
        events = EventBus()
        runner = MaaRunnerService(FakeRunnerAdapter("Stopped"), events)

        await runner.run(profile_with_task())
        await runner._task

        self.assertEqual(runner.status().state, "Stopped")
        self.assertEqual(events.recent()[-1].type, "runner.stopped")

    async def test_stop_after_start_does_not_publish_completed(self):
        events = EventBus()
        adapter = FakeRunnerAdapter(wait_for_stop=True)
        runner = MaaRunnerService(adapter, events)

        await runner.run(profile_with_task())
        await adapter.started.wait()
        await runner.stop()
        await runner._task

        event_types = [event.type for event in events.recent()]
        self.assertEqual(runner.status().state, "Stopped")
        self.assertIn("runner.stopped", event_types)
        self.assertNotIn("runner.completed", event_types)

    async def test_shutdown_stops_running_task_before_returning(self):
        events = EventBus()
        adapter = FakeRunnerAdapter(wait_for_stop=True)
        runner = MaaRunnerService(adapter, events)

        await runner.run(profile_with_task())
        await adapter.started.wait()
        await runner.shutdown()

        self.assertTrue(adapter.stop_called)
        self.assertTrue(runner._task.done())
        self.assertEqual(runner.status().state, "Stopped")

    async def test_append_failure_publishes_error_log(self):
        events = EventBus()
        runner = MaaRunnerService(FakeRunnerAdapter(append_error=RuntimeError("append failed")), events)

        await runner.run(profile_with_task())
        await runner._task

        self.assertEqual(runner.status().state, "Failed")
        self.assertEqual(events.recent()[-1].type, "runner.failed")
        self.assertIn("append failed", events.recent()[-1].message)

    async def test_startup_retry_runs_commands_between_failed_attempts(self):
        events = EventBus()
        adapter = SequenceStatusAdapter(["Failed", "Completed", "Completed"])
        actions: list[str] = []

        async def command_runner(command: str, timeout_seconds: int) -> tuple[str, str, int]:
            actions.append(f"cmd:{command}:{timeout_seconds}")
            return "", "", 0

        async def sleep(seconds: float) -> None:
            actions.append(f"sleep:{int(seconds)}")

        runner = MaaRunnerService(adapter, events, command_runner=command_runner, sleep=sleep)

        await runner.run(profile_with_startup_retry())
        await runner._task

        self.assertEqual(runner.status().state, "Completed")
        self.assertEqual([call.type for call in adapter.appended], ["StartUp", "StartUp", "Award"])
        self.assertEqual(adapter.start_calls, 3)
        self.assertEqual(adapter.connect_calls, 3)
        self.assertEqual(actions, [
            "cmd:docker stop redroid:60",
            "sleep:7",
            "cmd:docker start redroid:60",
            "sleep:11",
        ])

    async def test_startup_retry_exhausted_continues_remaining_tasks(self):
        events = EventBus()
        adapter = SequenceStatusAdapter(["Failed", "Failed", "Failed", "Completed"])
        runner = MaaRunnerService(adapter, events, command_runner=lambda command, timeout: None, sleep=lambda seconds: None)

        await runner.run(profile_with_startup_retry())
        await runner._task

        self.assertEqual(runner.status().state, "Completed")
        self.assertEqual([call.type for call in adapter.appended], ["StartUp", "StartUp", "StartUp", "Award"])
        self.assertEqual(adapter.start_calls, 4)
        self.assertEqual(adapter.connect_calls, 4)


if __name__ == "__main__":
    unittest.main()
