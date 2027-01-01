import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from app.adb_connection import adb_executable, bridge_status
from app.callback_safety import CallbackBarrier
from app.events import EventBus
from app.logs import MaaLogService, PLACEHOLDER_PNG
from app.maa_adapter import LOG_THUMBNAIL_CAPTURE_DELAY, OfficialMaaAdapter, SCREENSHOT_BUFFER_SIZE, create_maa_adapter
from app.mapper import task_to_append_call
from app.models import AdbConfig, AppendCall, Profile, TaskDefinition
from app.queue_rules import validate_queue_source
from app.runner import DryRunMaaAdapter


class FakeAsst:
    load_calls = []
    instances = []
    image_error = None
    image_payload = b"png"

    @classmethod
    def reset(cls):
        cls.load_calls = []
        cls.instances = []
        cls.image_error = None
        cls.image_payload = b"png"

    @staticmethod
    def load(path, incremental_path=None, user_dir=None):
        FakeAsst.load_calls.append((path, incremental_path, user_dir))
        return True

    def __init__(self, callback=None, arg=None):
        self.callback = callback
        self.instance_option_calls = []
        self.connect_calls = []
        self.append_calls = []
        self.start_calls = 0
        self.running_calls = 0
        self.stop_calls = 0
        self.image_sizes = []
        self.running_values = [True, False]
        FakeAsst.instances.append(self)

    def connect(self, adb_path, address, config="General"):
        self.connect_calls.append((adb_path, address, config))
        return True

    def set_instance_option(self, key, value):
        self.instance_option_calls.append((key, value))
        return True

    def append_task(self, type_name, params):
        self.append_calls.append((type_name, params))
        return 123

    def start(self):
        self.start_calls += 1
        if self.callback is not None:
            self.callback(10001, b'{"what":"started"}', None)
            self.callback(10002, b'{"taskid":123}', None)
            self.callback(3, b'{"finished_tasks":[123]}', None)
        return True

    def running(self):
        self.running_calls += 1
        return self.running_values.pop(0) if self.running_values else False

    def stop(self):
        self.stop_calls += 1
        return True

    def get_image(self, size):
        self.image_sizes.append(size)
        if FakeAsst.image_error is not None:
            raise FakeAsst.image_error
        return FakeAsst.image_payload


class MaaAdapterFactoryTest(unittest.TestCase):
    def test_factory_defaults_to_dry_run(self):
        adapter = create_maa_adapter(Path("E:/Project/Python/maa-web-control"), EventBus(), env={})

        self.assertIsInstance(adapter, DryRunMaaAdapter)

    def test_official_mode_requires_core_dir(self):
        with self.assertRaisesRegex(RuntimeError, "MAA_CORE_DIR is required"):
            create_maa_adapter(
                Path("E:/Project/Python/maa-web-control"),
                EventBus(),
                env={"MAA_ADAPTER": "official"},
            )

    def test_official_mode_prefers_core_dir_python_wrapper(self):
        with tempfile.TemporaryDirectory() as directory:
            core_dir = Path(directory) / "MAA"
            python_dir = core_dir / "Python"
            python_dir.mkdir(parents=True)

            adapter = create_maa_adapter(
                Path("E:/Project/Python/maa-web-control"),
                EventBus(),
                env={"MAA_ADAPTER": "official", "MAA_CORE_DIR": str(core_dir)},
                asst_cls=FakeAsst,
            )

        self.assertIsInstance(adapter, OfficialMaaAdapter)
        self.assertEqual(adapter._python_dir, python_dir)

    def test_factory_prefers_persisted_config_over_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            project_root = Path(directory)
            configured = project_root / "configured-maa"
            (configured / "Python").mkdir(parents=True)
            (project_root / "data").mkdir()
            (project_root / "data" / "adapter.json").write_text(
                json.dumps({"adapter": "official", "core_dir": str(configured)}),
                encoding="utf-8",
            )

            adapter = create_maa_adapter(
                project_root,
                EventBus(),
                env=None,
                asst_cls=FakeAsst,
            )

        self.assertIsInstance(adapter, OfficialMaaAdapter)
        self.assertEqual(adapter._core_dir, configured)


class OfficialMaaAdapterTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        FakeAsst.reset()
        self.enterContext(patch("app.maa_adapter.subprocess.run"))  # never invoke local ADB

    async def test_named_queue_rows_with_the_same_native_type_are_distinguished_on_failure(self):
        from app.runner import MaaRunnerService
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        events = EventBus()
        logs = MaaLogService(events)
        class TwoAwards(FakeAsst):
            def append_task(self, kind, params):
                super().append_task(kind, params)
                return 100 + len(self.append_calls)

            def start(self):
                for key, terminal in [(101, 10002), (102, 10000)]:
                    payload = json.dumps({"taskid": key, "taskchain": "Award"}).encode()
                    self.callback(10001, payload, None)
                    self.callback(terminal, payload, None)
                self.callback(3, b'{"finished_tasks":[101,102]}', None)
                return True

        adapter = OfficialMaaAdapter(core_dir=root, user_dir=root, asst_cls=TwoAwards,
                                     events=events, log_service=logs, poll_interval=.01)
        runner = MaaRunnerService(adapter, events, logs)
        profile = Profile(name="test", tasks=[
            TaskDefinition(id="first", type="Award", name="日常领取"),
            TaskDefinition(id="last", type="Award", name="活动领取")])
        await runner.run(profile)
        await runner.wait_for_completion()
        rows = [item for card in logs.cards() for item in card["items"] if item.get("queue_label")]
        self.assertEqual([item["queue_label"] for item in rows], ["第 1 项 · 日常领取"] * 2 + ["第 2 项 · 活动领取"] * 2)
        self.assertIn("任务出错", rows[-1]["content"])
        self.assertNotIn("活动领取", str(TwoAwards.instances[-1].append_calls))
        self.assertFalse(logs.append("后续工具", chain={"taskid": 102, "taskchain": "Award"}).queue_label)

    async def test_fatal_inference_error_holds_the_queue_and_only_gpu_loss_requires_restart(self):
        from app.run_guard import ReviewRequired, RunGuard
        from app.runner import MaaRunnerService
        for code, reason, label in (("GpuDeviceRemoved", "gpu_device_removed", "GPU"),
                                     ("OutOfMemory", "out_of_memory", "内存不足")):
            root = Path(self.enterContext(tempfile.TemporaryDirectory()))
            events = EventBus()
            logs = MaaLogService(events)
            adapter = OfficialMaaAdapter(core_dir=root, user_dir=root, asst_cls=FakeAsst,
                                         events=events, log_service=logs, poll_interval=.01)
            path = root / "guard.json"
            runner = MaaRunnerService(adapter, events, logs, guard=RunGuard(path))
            await adapter.connect(Profile(name="test"))
            await adapter.append_task(AppendCall(task_id="one", type="Fight", params={}))
            logs.set_queue([TaskDefinition(id="one", type="Fight", name="夜间作战")])
            logs.bind_queue_step(123, "one", "Fight")
            native = FakeAsst.instances[-1]

            def fail():
                native.callback(10001, b'{"taskid":123,"taskchain":"Fight"}', None)
                native.callback(10000, json.dumps({"taskid":123,"taskchain":"Fight",
                                "details":{"error":code}}).encode(), None)
                native.callback(10004, b'{"taskid":123,"taskchain":"Fight"}', None)
                native.callback(3, b'{"finished_tasks":[123]}', None)
                return True

            native.start = fail
            with self.assertRaisesRegex(RuntimeError, label):
                await adapter.start()
            with self.assertRaises(ReviewRequired):
                runner.guard.check_adapter(adapter)
            await adapter.stop()
            self.assertEqual(adapter.task_chain_status, "Failed")
            self.assertIn(label, str(logs.cards()))
            self.assertTrue(any(item["queue_label"] == "第 1 项 · 夜间作战" and label in item["content"]
                                for card in logs.cards() for item in card["items"]))
            self.assertTrue(any(label in event.message and event.type == "maa.task_chain.error" for event in events.recent()))
            review = runner.status().review
            self.assertEqual(review["reason"], reason)
            self.assertEqual(review["can_acknowledge"], code == "OutOfMemory")
            if code == "GpuDeviceRemoved":
                with self.assertRaises(ReviewRequired):
                    runner.acknowledge_review(review["id"])
                with self.assertRaisesRegex(RuntimeError, "重启"):
                    await adapter.connect(Profile(name="test"))
            boot = RunGuard(path)
            self.assertEqual(boot.review(idle=True)["reason"], reason)
            self.assertIsNone(boot.start_token)
            boot.acknowledge(boot.review(idle=True)["id"], idle=True)
            self.assertIsNotNone(boot.start_token)

    async def test_native_resource_fault_stops_runner_and_survives_spurious_success(self):
        from app.run_guard import ReviewRequired, RunGuard
        from app.runner import MaaRunnerService
        for chain, subtask, what, field, label in [
            ("Award","ProcessTask","UnknownTask","tasks","Award@BadNode"),
            ("Depot","DepotRecognitionTask","DepotTemplateLoadError","item_ids","30011")]:
            with self.subTest(chain=chain):
                root = Path(self.enterContext(tempfile.TemporaryDirectory()))
                bus = EventBus()
                logs = MaaLogService(bus)
                path = root / "guard.json"
                initial = {"taskchain":chain, "taskid":123}

                class BrokenResources(FakeAsst):
                    def start(self):
                        self.start_calls += 1
                        self.callback(10001, json.dumps(initial).encode())
                        return True

                    def running(self):
                        if not self.running_calls:
                            error = dict(initial, subtask=subtask, what=what, first=["PRIVATE"],
                                         details={field:[label,label,"/PRIVATE/a","<PRIVATE>",None],"path":"PRIVATE"})
                            self.callback(20000, json.dumps(error).encode())
                            self.callback(10002, json.dumps(initial).encode())
                            self.callback(3, b'{"finished_tasks":[123]}')
                        self.running_calls += 1
                        return self.stop_calls == 0

                adapter = OfficialMaaAdapter(root, root, asst_cls=BrokenResources, events=bus, log_service=logs,
                                             poll_interval=.01)
                runner = MaaRunnerService(adapter,bus,logs,guard=RunGuard(path))
                profile = Profile(name="test", tasks=[TaskDefinition(id="a",type="Award")])
                async with asyncio.timeout(3):
                    if chain == "Award":
                        await runner.run(profile)
                    else:
                        await runner.run_external(profile, AppendCall(task_id="d",type="Depot",params={}))
                    result = await runner.wait_for_completion()
                native = FakeAsst.instances[-1]
                self.assertEqual((native.start_calls,native.stop_calls), (1,1))
                self.assertEqual(result.state,"Failed")
                self.assertFalse(adapter.task_completed(123))
                self.assertEqual(runner.status().review["reason"], "resource_mismatch")
                self.assertEqual(RunGuard(path).review(idle=True)["reason"], "resource_mismatch")
                with self.assertRaises(ReviewRequired):
                    await runner.run(profile)
                self.assertIn(label, str(logs.cards()))
                self.assertNotIn("PRIVATE",repr((logs.cards(),bus.recent(),adapter.callback_events)))
                self.assertNotIn("maa.task_chain.completed", [e.type for e in bus.recent()])

    async def test_container_stop_retires_old_handle_and_ignores_only_its_disconnect(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        adapter = OfficialMaaAdapter(core_dir=root, user_dir=root, asst_cls=FakeAsst)
        profile = Profile(name="test")
        await adapter.connect(profile)
        previous = FakeAsst.instances[-1]
        adapter.invalidate_connection()
        self.assertFalse(adapter.is_connected)
        self.assertIsNone(adapter.connection_target)
        previous.callback(2, b'{"what":"Disconnect"}', None)
        self.assertIsNone(adapter.uncertain_reason)
        await adapter.connect(profile)
        current = FakeAsst.instances[-1]
        self.assertIsNot(previous, current)
        previous.callback(2, b'{"what":"Disconnect"}', None)
        self.assertTrue(adapter.is_connected)
        current.callback(2, b'{"what":"Disconnect"}', None)
        self.assertEqual(adapter.uncertain_reason, "disconnected")

    async def test_modified_adb_uses_host_entry_for_retry_and_general_core_template(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        wrapper, fast = root / "bridge", root / "fast"
        for path in (wrapper, fast):
            path.touch()
            path.chmod(0o700)
        self.enterContext(patch.dict("os.environ", MAA_WEB_ADB_PATH=str(wrapper),
                                     MAA_WEB_FAST_ADB_PATH=str(fast), MAA_WEB_ADB_CAPTURE_DIR=str(root)))
        profile = Profile(name="daily", adb=AdbConfig(connect_config={"preset": "ModifiedADB"}))
        self.assertEqual(bridge_status(profile.adb), "ready")
        validate_queue_source(profile)
        adapter = OfficialMaaAdapter(core_dir=root, user_dir=root, asst_cls=FakeAsst)
        with patch("subprocess.run") as run, patch.object(FakeAsst, "connect", side_effect=[False, True]) as connect:
            self.assertTrue(await adapter.connect(profile))
        addr = profile.adb.address
        self.assertEqual([c.args for c in connect.call_args_list], [(str(wrapper), addr, "General")] * 2)
        self.assertEqual([c.args[0] for c in run.call_args_list], [
            [str(wrapper), "connect", addr], [str(wrapper), "kill-server"], [str(wrapper), "connect", addr]])
        self.assertEqual(adapter.connection_target, (str(wrapper), addr, "Official"))
        self.assertEqual(profile.adb.adb_path, "adb")
        self.assertEqual(adapter._infrast_capture.marker, root / "infrast-native")
        profile.adb.connect_config = {"preset": "General"}
        self.assertTrue(await adapter.connect(profile))
        self.assertEqual(FakeAsst.instances[-1].connect_calls, [("adb", addr, "General")])
        self.assertEqual(adapter.connection_target, ("adb", addr, "Official"))
        self.assertIsNone(adapter._infrast_capture.marker)
        profile.adb.adb_path = str(wrapper)
        self.assertEqual(bridge_status(profile.adb), "direct")
        self.assertTrue(await adapter.connect(profile))
        self.assertEqual(adapter._infrast_capture.marker, root / "infrast-native")

    async def test_modified_adb_preflight_refuses_unsafe_or_incomplete_host_settings(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict("os.environ", MAA_WEB_ADB_PATH="", MAA_WEB_ALLOW_ARBITRARY_SHELL="0",
                                     MAA_WEB_FAST_ADB_PATH="", MAA_WEB_ADB_CAPTURE_DIR=""))
        adapter = OfficialMaaAdapter(core_dir=root, user_dir=root, asst_cls=FakeAsst)
        for key in ("name", "config", "preset"):
            p = Profile(name="daily", adb=AdbConfig(connect_config={key: "ModifiedADB", "path": "bad.exe"}))
            self.assertEqual(bridge_status(p.adb), "unavailable")
            with self.assertRaisesRegex(ValueError, "快速ADB"):
                validate_queue_source(p)
            with self.assertRaisesRegex(ValueError, "快速ADB"):
                await adapter.connect(p)
        self.assertFalse(FakeAsst.instances)
        old = root / "maa-adb-fast"
        old.touch()
        old.chmod(0o700)
        with patch.dict("os.environ", MAA_WEB_ADB_PATH=str(old)):
            self.assertEqual(bridge_status(p.adb), "fast")
            self.assertEqual(adb_executable(p.adb), str(old))
            self.assertEqual(bridge_status(AdbConfig(adb_path=str(old))), "direct-fast")
            with patch.dict("os.environ", MAA_WEB_FAST_ADB_PATH=str(old), MAA_WEB_ADB_CAPTURE_DIR=str(root)):
                with self.assertRaisesRegex(ValueError, "不同"):
                    validate_queue_source(p)
            p.adb.adb_lite_enabled = True
            with self.assertRaisesRegex(ValueError, "ADB Lite"):
                validate_queue_source(p)
            p.adb.adb_path = "bad.exe"
            with self.assertRaisesRegex(ValueError, "自定义 ADB"):
                validate_queue_source(p)

    async def test_official_client_loads_main_and_cache_resources(self):
        with tempfile.TemporaryDirectory() as directory:
            core_dir = Path(directory) / "MAA"
            (core_dir / "resource").mkdir(parents=True)
            (core_dir / "cache" / "resource").mkdir(parents=True)
            adapter = OfficialMaaAdapter(
                core_dir=core_dir,
                python_dir=None,
                user_dir=Path(directory) / "maa-user",
                asst_cls=FakeAsst,
                events=EventBus(),
                poll_interval=0,
            )

            connected = await adapter.connect(Profile(name="daily", adb=AdbConfig(client_type="Official")))

        self.assertTrue(connected)
        self.assertEqual(FakeAsst.load_calls, [
            (core_dir, None, Path(directory) / "maa-user"),
            (core_dir, core_dir / "cache", None),
        ])

    async def test_overseas_client_loads_global_resource_layers(self):
        with tempfile.TemporaryDirectory() as directory:
            core_dir = Path(directory) / "MAA"
            (core_dir / "resource").mkdir(parents=True)
            (core_dir / "cache" / "resource").mkdir(parents=True)
            (core_dir / "resource" / "global" / "YoStarEN" / "resource").mkdir(parents=True)
            (core_dir / "cache" / "resource" / "global" / "YoStarEN" / "resource").mkdir(parents=True)
            adapter = OfficialMaaAdapter(
                core_dir=core_dir,
                python_dir=None,
                user_dir=Path(directory) / "maa-user",
                asst_cls=FakeAsst,
                events=EventBus(),
                poll_interval=0,
            )

            connected = await adapter.connect(Profile(name="daily", adb=AdbConfig(client_type="YoStarEN")))

        self.assertTrue(connected)
        self.assertEqual(FakeAsst.load_calls, [
            (core_dir, None, Path(directory) / "maa-user"),
            (core_dir, core_dir / "cache", None),
            (core_dir, core_dir / "resource" / "global" / "YoStarEN", None),
            (core_dir, core_dir / "cache" / "resource" / "global" / "YoStarEN", None),
        ])

    async def test_bilibili_client_reuses_official_resource_layers(self):
        with tempfile.TemporaryDirectory() as directory:
            core_dir = Path(directory) / "MAA"
            (core_dir / "resource").mkdir(parents=True)
            (core_dir / "cache" / "resource").mkdir(parents=True)
            (core_dir / "resource" / "global" / "Bilibili" / "resource").mkdir(parents=True)
            adapter = OfficialMaaAdapter(
                core_dir=core_dir,
                python_dir=None,
                user_dir=Path(directory) / "maa-user",
                asst_cls=FakeAsst,
                events=EventBus(),
                poll_interval=0,
            )

            connected = await adapter.connect(Profile(name="daily", adb=AdbConfig(client_type="Bilibili")))

        self.assertTrue(connected)
        self.assertEqual(FakeAsst.load_calls, [
            (core_dir, None, Path(directory) / "maa-user"),
            (core_dir, core_dir / "cache", None),
        ])

    async def test_connect_retries_with_adb_restart_when_initial_attempt_fails(self):
        class FlakyConnect(FakeAsst):
            def __init__(self, callback=None, arg=None):
                super().__init__(callback=callback, arg=arg)
                self._return_values = [False, True]

            def connect(self, adb_path, address, config="General"):
                self.connect_calls.append((adb_path, address, config))
                return self._return_values.pop(0) if self._return_values else False

        FakeAsst.reset()
        with tempfile.TemporaryDirectory() as directory:
            adapter = OfficialMaaAdapter(
                core_dir=Path("D:/MAA"),
                python_dir=None,
                user_dir=Path(directory) / "maa-user",
                asst_cls=FlakyConnect,
                events=EventBus(),
                poll_interval=0,
            )
            profile = Profile(
                name="daily",
                adb=AdbConfig(allow_adb_restart=True, allow_adb_hard_restart=False),
            )

            with patch("subprocess.run") as run_mock:
                connected = await adapter.connect(profile)

        self.assertTrue(connected)
        instance = FlakyConnect.instances[-1]
        self.assertEqual(len(instance.connect_calls), 2)
        self.assertEqual([call.args[0][1] for call in run_mock.call_args_list], ["connect", "kill-server", "connect"])

    async def test_connect_does_not_restart_adb_when_disabled(self):
        class AlwaysFails(FakeAsst):
            def connect(self, adb_path, address, config="General"):
                self.connect_calls.append((adb_path, address, config))
                return False

        FakeAsst.reset()
        with tempfile.TemporaryDirectory() as directory:
            adapter = OfficialMaaAdapter(
                core_dir=Path("D:/MAA"),
                python_dir=None,
                user_dir=Path(directory) / "maa-user",
                asst_cls=AlwaysFails,
                events=EventBus(),
                poll_interval=0,
            )
            profile = Profile(
                name="daily",
                adb=AdbConfig(allow_adb_restart=False, allow_adb_hard_restart=False),
            )

            with patch("subprocess.run") as run_mock:
                connected = await adapter.connect(profile)

        self.assertFalse(connected)
        instance = AlwaysFails.instances[-1]
        self.assertEqual(len(instance.connect_calls), 1)
        run_mock.assert_called_once()
        self.assertEqual(run_mock.call_args[0][0][1], "connect")

    async def test_connect_preconnects_tcp_adb_address(self):
        FakeAsst.reset()
        with tempfile.TemporaryDirectory() as directory:
            adapter = OfficialMaaAdapter(
                core_dir=Path("D:/MAA"),
                python_dir=None,
                user_dir=Path(directory) / "maa-user",
                asst_cls=FakeAsst,
                events=EventBus(),
                poll_interval=0,
            )
            profile = Profile(name="daily", adb=AdbConfig(address="127.0.0.1:5555", adb_path="adb"))

            with patch("subprocess.run") as run_mock:
                connected = await adapter.connect(profile)

        self.assertTrue(connected)
        run_mock.assert_called_once()
        self.assertEqual(run_mock.call_args[0][0], ["adb", "connect", "127.0.0.1:5555"])

    async def test_touch_mode_legacy_and_explicit_values_match_native_and_wakeup(self):
        with tempfile.TemporaryDirectory() as directory:
            adapter = OfficialMaaAdapter(core_dir=Path(directory), python_dir=None, user_dir=Path(directory) / "data",
                                         connect_config="General", asst_cls=FakeAsst, events=EventBus(), poll_interval=0)
            for value, expected in (("MaaFramework（实验功能）", "minitouch"), ("maaframework", "minitouch"),
                                    (" MaaFwAdb ", "minitouch"), ("3", "minitouch"), ("MaaTouch", "maatouch"),
                                    ("MaaTouch（实验功能）", "maatouch"), ("ADB Input（不推荐使用）", "adb"),
                                    ("adb", "adb"), ("custom-value", "custom-value")):
                with self.subTest(mode=value):
                    profile = Profile(name="daily", adb=AdbConfig(address="127.0.0.1:5555", touch_mode=value))
                    with patch("subprocess.run"):
                        self.assertTrue(await adapter.connect(profile))
                    self.assertIn((2, expected), FakeAsst.instances[-1].instance_option_calls[-5:])
                    task = TaskDefinition(id="wake", type="StartUp", params={"touch_mode": value})
                    self.assertEqual(task_to_append_call(task).params["touch_mode"], expected)
                    self.assertEqual(profile.adb.touch_mode, value)
                    self.assertEqual(task.params["touch_mode"], value)

    async def test_fake_asst_loads_connects_appends_starts_waits_and_stops(self):
        with tempfile.TemporaryDirectory() as directory:
            events = EventBus()
            adapter = OfficialMaaAdapter(
                core_dir=Path("D:/MAA"),
                python_dir=None,
                user_dir=Path(directory) / "maa-user",
                connect_config="EnvConfig",
                asst_cls=FakeAsst,
                events=events,
                poll_interval=0,
            )
            profile = Profile(
                name="daily",
                adb=AdbConfig(
                    address="127.0.0.1:5555",
                    adb_path="adb",
                    connect_config={"preset": "ProfileConfig"},
                    touch_mode="maatouch",
                    deployment_with_pause=True,
                    adb_lite_enabled=True,
                    kill_adb_on_exit=True,
                ),
            )

            connected = await adapter.connect(profile)
            task_id = await adapter.append_task(AppendCall(task_id="award", type="Award", params={"enable": True}))
            started = await adapter.start()
            stopped = await adapter.stop()
            await asyncio.sleep(0)

        fake = FakeAsst.instances[0]
        self.assertTrue(connected)
        self.assertEqual(task_id, 123)
        self.assertTrue(started)
        self.assertTrue(stopped)
        self.assertEqual(FakeAsst.load_calls[0][0], Path("D:/MAA"))
        self.assertEqual(fake.instance_option_calls, [
            (2, "maatouch"),
            (3, "1"),
            (4, "1"),
            (5, "1"),
            (6, "Official"),
        ])
        self.assertEqual(fake.connect_calls, [("adb", "127.0.0.1:5555", "ProfileConfig")])
        self.assertEqual(fake.append_calls, [("Award", {"enable": True})])
        self.assertEqual(fake.start_calls, 1)
        self.assertEqual(fake.running_calls, 2)
        self.assertEqual(fake.stop_calls, 1)

    async def test_get_image_passes_wrapper_buffer_size(self):
        FakeAsst.image_payload = PLACEHOLDER_PNG + (b"\x00" * 16)
        with tempfile.TemporaryDirectory() as directory:
            adapter = OfficialMaaAdapter(
                core_dir=Path("D:/MAA"),
                python_dir=None,
                user_dir=Path(directory),
                asst_cls=FakeAsst,
                events=EventBus(),
                poll_interval=0,
            )

            await adapter.connect(Profile(name="daily"))
            image = await adapter.get_image()

        fake = FakeAsst.instances[0]
        self.assertEqual(image, PLACEHOLDER_PNG)
        self.assertEqual(fake.image_sizes, [SCREENSHOT_BUFFER_SIZE])
        self.assertIsNone(adapter.last_image_error)

    async def test_get_image_records_wrapper_errors(self):
        FakeAsst.image_error = TypeError("missing required positional argument: 'size'")
        with tempfile.TemporaryDirectory() as directory:
            adapter = OfficialMaaAdapter(
                core_dir=Path("D:/MAA"),
                python_dir=None,
                user_dir=Path(directory),
                asst_cls=FakeAsst,
                events=EventBus(),
                poll_interval=0,
            )

            await adapter.connect(Profile(name="daily"))
            image = await adapter.get_image()

        self.assertIsNone(image)
        self.assertIn("TypeError", adapter.last_image_error or "")

    async def test_callback_is_published_to_event_bus(self):
        with tempfile.TemporaryDirectory() as directory:
            events = EventBus()
            adapter = OfficialMaaAdapter(
                core_dir=Path("D:/MAA"),
                python_dir=None,
                user_dir=Path(directory),
                asst_cls=FakeAsst,
                events=events,
                poll_interval=0,
            )
            profile = Profile(name="daily")

            await adapter.connect(profile)
            await adapter.append_task(AppendCall(task_id="award", type="Award", params={}))
            await adapter.start()
            await asyncio.sleep(0)

        recent = events.recent()
        callback_event = [event for event in recent if event.type == "maa.callback" and event.detail["message"] == 10001][-1]
        self.assertEqual(callback_event.detail["message"], 10001)
        self.assertEqual(callback_event.detail["details"], {"what": "started"})

    async def test_task_chain_callbacks_publish_semantic_events_and_status(self):
        with tempfile.TemporaryDirectory() as directory:
            events = EventBus()
            logs = MaaLogService(events)
            adapter = OfficialMaaAdapter(
                core_dir=Path("D:/MAA"),
                python_dir=None,
                user_dir=Path(directory),
                asst_cls=FakeAsst,
                events=events,
                log_service=logs,
                poll_interval=0,
            )

            await adapter.connect(Profile(name="daily"))
            FakeAsst.instances[0].callback(10000, b'{"taskchain":"Fight"}', None)
            await asyncio.sleep(0)

        recent = events.recent()
        self.assertEqual(recent[-1].type, "maa.task_chain.error")
        self.assertEqual(recent[-1].level, "error")
        self.assertEqual(adapter.task_chain_status, "Failed")
        log_event = [event for event in recent if event.type == "maa.log.item"][-1]
        self.assertEqual(log_event.detail["color_key"], "ErrorLogBrush")
        self.assertEqual(log_event.detail["split_mode"], "Both")

    async def test_all_tasks_completed_does_not_overwrite_chain_failure_status(self):
        with tempfile.TemporaryDirectory() as directory:
            events = EventBus()
            adapter = OfficialMaaAdapter(
                core_dir=Path("D:/MAA"),
                python_dir=None,
                user_dir=Path(directory),
                asst_cls=FakeAsst,
                events=events,
                poll_interval=0,
            )

            await adapter.connect(Profile(name="daily"))
            await adapter.append_task(AppendCall(task_id="wake", type="StartUp", params={}))
            FakeAsst.instances[0].start = lambda: True
            await adapter.start(wait=False)
            FakeAsst.instances[0].callback(10000, b'{"taskid":123,"taskchain":"StartUp"}', None)
            FakeAsst.instances[0].callback(3, b'{"taskid":123,"taskchain":"StartUp","finished_tasks":[123]}', None)
            await asyncio.wait_for(adapter.wait_until_idle(), 1)

        self.assertEqual(adapter.task_chain_status, "Failed")
        self.assertIsNone(adapter.uncertain_reason)

    async def test_callback_maps_common_subtask_extra_info_to_log_item(self):
        with tempfile.TemporaryDirectory() as directory:
            events = EventBus()
            logs = MaaLogService(events)
            adapter = OfficialMaaAdapter(
                core_dir=Path("D:/MAA"),
                python_dir=None,
                user_dir=Path(directory),
                asst_cls=FakeAsst,
                events=events,
                log_service=logs,
                poll_interval=0,
            )

            await adapter.connect(Profile(name="daily"))
            details = b'{"what":"EnterFacility","details":{"facility":"Manufacture","index":0}}'
            FakeAsst.instances[0].callback(20003, details, None)
            await asyncio.sleep(0)

        log_event = [event for event in events.recent() if event.type == "maa.log.item"][-1]
        self.assertEqual(log_event.message, "当前设施: 制造站 01")
        self.assertEqual(log_event.detail["split_mode"], "Before")
        self.assertEqual(log_event.detail["raw"]["what"], "EnterFacility")
        self.assertIsNone(logs.cards()[0]["thumbnail_id"])

    async def test_connection_callback_records_screenshot_benchmark_alternatives(self):
        with tempfile.TemporaryDirectory() as directory:
            events = EventBus()
            logs = MaaLogService(events)
            adapter = OfficialMaaAdapter(
                core_dir=Path("D:/MAA"),
                python_dir=None,
                user_dir=Path(directory),
                asst_cls=FakeAsst,
                events=events,
                log_service=logs,
                poll_interval=0,
            )

            await adapter.connect(Profile(name="daily"))
            payload = {
                "what": "FastestWayToScreencap",
                "details": {
                    "method": "RawBySocket",
                    "cost": 41,
                    "alternatives": [
                        {"method": "RawByNc", "cost": "931"},
                        {"method": "RawWithGzip", "cost": "1086"},
                        {"method": "Encode", "cost": "3411"},
                        {"method": "RawBySocket", "cost": "41"},
                    ],
                },
            }
            FakeAsst.instances[0].callback(2, json.dumps(payload).encode("utf-8"), None)
            await asyncio.sleep(0)

        tooltip = {
            "kind": "screenshot",
            "method": "RawBySocket",
            "cost": 41,
            "alternatives": [
                {"method": "RawByNc", "cost": "931"},
                {"method": "RawWithGzip", "cost": "1086"},
                {"method": "Encode", "cost": "3411"},
                {"method": "RawBySocket", "cost": "41"},
            ],
        }
        log_event = [event for event in events.recent() if event.type == "maa.log.item"][-1]
        self.assertEqual(log_event.message, "最快截图耗时: 41ms (RawBySocket)")
        self.assertEqual(log_event.detail["tooltip"], tooltip)
        self.assertEqual(adapter.screenshot_benchmark, tooltip)

    async def test_switch_theme_callbacks_show_outcome_in_execution_log(self):
        with tempfile.TemporaryDirectory() as directory:
            events = EventBus()
            logs = MaaLogService(events)
            adapter = OfficialMaaAdapter(
                core_dir=Path("D:/MAA"),
                python_dir=None,
                user_dir=Path(directory),
                asst_cls=FakeAsst,
                events=events,
                log_service=logs,
                poll_interval=0,
            )

            await adapter.connect(Profile(name="daily"))
            callback = FakeAsst.instances[0].callback
            callback(10001, b'{"taskchain":"SwitchTheme"}', None)
            for message, payload in [
                (20003, {"what": "SwitchThemeSkipped"}),
                (20003, {"what": "SwitchThemeNotFound", "details": {"theme": "银凇"}}),
                (20002, {"details": {"task": "SwitchThemeByNameLockedTheme"}}),
                (20002, {"details": {"task": "SwitchThemeByNameAlreadySet"}}),
                (20002, {"details": {"task": "SwitchThemeByNameConfirmTheme"}}),
            ]:
                callback(message, json.dumps({"taskchain": "SwitchTheme", **payload}).encode(), None)

        items = [item for card in logs.cards() for item in card["items"]]
        self.assertEqual(
            [(item["content"], item["color_key"]) for item in items],
            [
                ("开始任务: 更换主题", "MessageLogBrush"),
                ("未填写候选主题，跳过更换主题", "InfoLogBrush"),
                ("未找到主题", "ErrorLogBrush"),
                ("目标主题尚未解锁，未更换", "ErrorLogBrush"),
                ("已是目标主题，无需更换", "InfoLogBrush"),
                ("已更换主题", "SuccessLogBrush"),
            ],
        )

    async def test_mall_visit_failure_warns_even_if_the_chain_completes(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        bus = EventBus()
        logs = MaaLogService(bus)
        adapter = OfficialMaaAdapter(root, root, python_dir=None, events=bus, log_service=logs)
        process = dict(taskchain="Mall", subtask="ProcessTask", first=["VisitBegin"], taskid=5)
        adapter._receipts = CallbackBarrier([5])
        for ignored in (dict(first=["VisitNext"]), dict(first="VisitBegin"), dict(taskchain="Award"),
                        dict(first=["MallBegin"], details={"task":"VisitBegin"})):
            adapter._handle_callback(20000, {**process, **ignored})
        self.assertFalse(logs.cards())
        adapter._handle_callback(10001, {"taskchain":"Mall", "taskid":5})
        adapter._handle_callback(20000, process)
        adapter._handle_callback(10002, {"taskchain":"Mall", "taskid":5})
        items = [i for card in logs.cards() for i in card["items"]][1:]  # Skip the chain start.
        self.assertEqual([i["color_key"] for i in items], ["WarningLogBrush", "MessageLogBrush"])
        self.assertIn("访问好友失败", items[0]["content"])
        self.assertIn("分项回执", items[1]["content"])

    async def test_process_task_subtask_error_stays_out_of_execution_log(self):
        with tempfile.TemporaryDirectory() as directory:
            events = EventBus()
            logs = MaaLogService(events)
            adapter = OfficialMaaAdapter(
                core_dir=Path("D:/MAA"),
                python_dir=None,
                user_dir=Path(directory),
                asst_cls=FakeAsst,
                events=events,
                log_service=logs,
                poll_interval=0,
            )

            await adapter.connect(Profile(name="daily"))
            details = b'{"taskchain":"Infrast","subtask":"ProcessTask","details":{"task":"InfrastBegin"}}'
            FakeAsst.instances[0].callback(20000, details, None)
            await asyncio.sleep(0)

        recent = events.recent()
        self.assertTrue(any(event.type == "maa.sub_task.error" for event in recent))
        self.assertFalse(any(event.type == "maa.log.item" for event in recent))

    async def test_thumbnail_capture_waits_before_screenshot(self):
        with tempfile.TemporaryDirectory() as directory:
            events = EventBus()
            logs = MaaLogService(events)
            adapter = OfficialMaaAdapter(
                core_dir=Path("D:/MAA"),
                python_dir=None,
                user_dir=Path(directory),
                asst_cls=FakeAsst,
                events=events,
                log_service=logs,
                poll_interval=0,
            )

            await adapter.connect(Profile(name="daily"))
            logs.clear()
            logs.append("facility")
            sleep_mock = AsyncMock()
            with patch("app.maa_adapter.asyncio.sleep", sleep_mock):
                await adapter._capture_and_attach_thumbnail("current-card-001")

        sleep_mock.assert_awaited_once_with(LOG_THUMBNAIL_CAPTURE_DELAY)
        self.assertEqual(FakeAsst.instances[0].image_sizes, [SCREENSHOT_BUFFER_SIZE])


if __name__ == "__main__":
    unittest.main()
