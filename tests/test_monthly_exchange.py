"""Offline Award tests with simulated native callbacks. No device or credentials."""
import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, Mock, patch

from app.award_policy import MONTHLY_EXCHANGES, award_params
from app.events import EventBus
from app.execution_ledger import ExecutionLedger
from app.mapper import TaskMappingError
from app.models import AppendCall, Profile, TaskDefinition
from app.options import build_ui_options
from app.routine_receipts import read_monthly
from app.run_safety import ConfirmationRequired, check_scheduled_profile
from app.runner import DryRunMaaAdapter, MaaRunnerService


GREEN = "green_ticket_floor2_recruitment_permit"
YELLOW = "yellow_ticket_module_data_block"
RED = "red_ticket_module_data_block"
BEFORE = datetime(2026, 12, 31, 19, 59, 59, tzinfo=timezone.utc)
NODES = ("MonthlyGreenTicketFloor2", "MonthlyYellowTicketSelected", "MonthlyRedTicketYellowSelected",
         "MonthlyGreenTicketCompleted", "MonthlyYellowTicketCompleted", "MonthlyRedTicketCompleted")


class MonthlyExchangeTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.resources = self.root / "resource/tasks/tasks.json"
        self.resources.parent.mkdir(parents=True)
        self.resources.write_text(json.dumps(dict.fromkeys(NODES, {"next": ["Stop"]})))
        self.profile = Profile(name="demo", tasks=[
            TaskDefinition(id="a", type="Award", params={"daily": False, GREEN: True, YELLOW: True, RED: True})
        ])
        self.params = self.profile.tasks[0].params
        self.adapter = DryRunMaaAdapter()
        self.adapter._core_dir = self.root
        self.adapter._asst_cls = Mock()
        self.version = self.adapter._asst_cls.get_version
        self.version.return_value = "v6.24.0"
        self.adapter.append_task = AsyncMock(return_value=17)
        self.clock = lambda: datetime.now(timezone.utc)
        self.restart()

    def restart(self):
        self.bus = EventBus()
        self.ledger = ExecutionLedger(self.root / "ledger.json", self.bus, now=lambda: self.clock())
        self.runner = MaaRunnerService(self.adapter, self.bus, ledger=self.ledger)

    def event(self, message, taskid=17, taskchain="Award", **extra):
        self.bus.emit("maa.callback", "simulated", detail={
            "message": message, "details": dict(taskid=taskid, taskchain=taskchain, **extra),
        })

    def node(self, task, message=20002, subtask="ProcessTask", **extra):
        self.event(message, subtask=subtask, details={"task": task}, **extra)

    async def challenge(self):
        with self.assertRaises(ConfirmationRequired) as raised:
            await self.runner.run(self.profile, confirmation="")
        return raised.exception.token

    async def run_nodes(self, *nodes):
        async def start(**_):
            self.event(10001)
            for node in nodes:
                self.node(node)
            self.event(10002)
            return True
        self.adapter.start = AsyncMock(side_effect=start)
        await self.runner.run(self.profile, confirmation=await self.challenge())
        return await self.runner.wait_for_completion()

    def test_partial_store_support_and_core_version(self):
        def stores():
            return build_ui_options(self.root, adapter=self.adapter)["award"]["monthly_stores"]
        self.assertEqual(stores(), ["green", "red", "yellow"])
        self.version.return_value = "v6.23.5"
        self.assertEqual(stores(), [])
        with self.assertRaisesRegex(TaskMappingError, "v6.24.0"):
            self.runner.preview(self.profile)
        self.version.return_value = "v6.24.0"
        self.resources.write_text(json.dumps({NODES[0]: {"a": 1}, NODES[3]: {"a": 1}, NODES[2]: {"a": 1}}))
        self.assertEqual(stores(), ["green"])
        with self.assertRaisesRegex(TaskMappingError, "专用商店资源"):
            self.runner.preview(self.profile)
        self.params.update({YELLOW: False, RED: False})
        preview = self.runner.preview(self.profile)
        self.assertIn("绿票二层招聘许可", preview["rows"][0]["detail"])
        self.assertNotIn("一层", preview["rows"][0]["detail"])
        self.assertTrue(preview["budget"]["unknown"])
        self.assertFalse(self.adapter.is_connected)

    async def test_only_manual_approved_selection_can_run(self):
        self.params.update(dict.fromkeys(MONTHLY_EXCHANGES, True))
        risks = str(self.runner.preview(self.profile)["risks"])
        for text in (*MONTHLY_EXCHANGES.values(), "258", "20", "不保留余额"):
            self.assertIn(text, risks)
        with self.assertRaisesRegex(ValueError, "月度兑换"):
            check_scheduled_profile(self.profile)
        with self.assertRaisesRegex(ValueError, "手动确认"):
            await self.runner.run(self.profile)
        token = await self.challenge()
        for args in ({"remote": True}, {"schedule": {}}):
            with self.assertRaisesRegex(ValueError, "手动确认"):
                await self.runner.run(self.profile, confirmation=token, **args)
        with self.assertRaisesRegex(ValueError, "配置队列"):
            await self.runner.run_external(self.profile, AppendCall(type="Award", task_id="a", params=self.params),
                                           confirmation=token)
        self.params[RED] = False
        with self.assertRaises(ConfirmationRequired):
            await self.runner.run(self.profile, confirmation=token)
        self.adapter.append_task.assert_not_awaited()

    async def test_downgrade_after_approval_aborts_before_append(self):
        self.version.side_effect = lambda: "v6.23.5" if self.adapter.is_connected else "v6.24.0"
        await self.runner.run(self.profile, confirmation=await self.challenge())
        self.assertEqual((await self.runner.wait_for_completion()).state, "Failed")
        self.adapter.append_task.assert_not_awaited()

    async def test_partial_no_replay_of_confirmed_store_and_no_private_params(self):
        status = await self.run_nodes("MonthlyGreenTicketCompleted", "MonthlyYellowTicketBalanceUnrecognized",
                                      "MonthlyRedTicketUnderfunded")
        self.assertEqual(status.state, "Partial", status.last_error)
        self.assertIn("余额识别失败", status.last_error)
        self.assertIn("凭证不足", status.last_error)
        call = self.adapter.append_task.await_args.args[0]
        self.assertEqual(call.type, "Award")
        self.assertEqual(call.params, {**award_params(self.params), "enable": True})
        self.assertEqual(self.ledger.missing_evidence(call), "missing_receipt")
        self.assertFalse(self.ledger.task_succeeded("a"))
        self.restart()
        receipt = self.ledger.snapshot(self.profile)["routine_receipts"][-1]
        self.assertEqual(receipt["seen"], [GREEN])
        self.assertEqual(receipt["incomplete"], {"yellow": "unrecognized", "red": "underfunded"})
        preview = self.runner.preview(self.profile)
        self.assertNotIn("绿票", str(preview["risks"]))
        self.assertIn("绿票", str(preview["warnings"]))
        self.assertIn("红票", str(preview["risks"]))
        self.assertTrue(self.params[GREEN])
        self.params["green_ticket_floor1"] = True
        self.assertIn("绿票", str(self.runner.preview(self.profile)["risks"]))

    async def test_all_confirmed_skips_store_only_but_keeps_mail_and_separates_profiles(self):
        status = await self.run_nodes(*NODES[3:])
        self.assertEqual(status.state, "Completed", status.last_error)
        self.restart()
        self.assertFalse(self.runner._compile_queue(self.profile).calls)
        self.assertFalse(self.runner.preview(self.profile)["risks"])
        self.params["mail"] = True
        calls = self.runner._compile_queue(self.profile).calls
        self.assertEqual(calls[0].params, award_params({"mail": True, "daily": False, "enable": True}))
        self.profile.adb.address = "127.0.0.1:5581"
        self.assertTrue(self.runner.preview(self.profile)["risks"])

    async def test_chain_only_is_partial(self):
        status = await self.run_nodes()
        self.assertEqual(status.state, "Partial")
        self.assertIn("未收到完成节点", status.last_error)
        self.assertNotIn("monthly_exchanges", self.ledger.snapshot(self.profile))

    def test_admission_only_matching_exact_completion_and_game_month(self):
        self.clock = lambda: BEFORE
        self.ledger.begin(self.profile)
        call = self.runner._compile_queue(self.profile, preview_at=BEFORE).calls[0]
        self.assertEqual(call.params["_monthly_review"], "2026-12")
        self.ledger.bind(17, self.ledger.prepare(call))
        self.ledger.dispatch_batch()
        self.node(NODES[3])
        self.event(10001)
        for args in ({"taskid": 99}, {"taskchain": "Custom"}, {"message": 20001}, {"subtask": "Other"},
                     {"first": ["MailBegin"]}):
            self.node(NODES[3], **args)
        self.node("Alias@" + NODES[3])
        self.assertNotIn("monthly_exchanges", self.ledger.snapshot(self.profile))
        self.node(NODES[3], first=["Monthly@GreenTicket@Store@Begin"])
        self.assertEqual(list(self.ledger.planning_state(self.profile)["monthly_exchanges"]), ["green"])
        with self.assertRaisesRegex(RuntimeError, "记录已变化"):
            self.ledger.prepare(call)
        self.clock = lambda: BEFORE + timedelta(seconds=1)
        self.node(NODES[4])
        self.event(10002)
        self.assertEqual(list(self.ledger.planning_state(self.profile)["monthly_exchanges"]), ["green"])
        with self.assertRaisesRegex(RuntimeError, "游戏月份"):
            self.ledger.prepare(call)
        new = self.runner._compile_queue(self.profile, preview_at=self.clock()).calls[0]
        self.assertEqual(new.params["_monthly_review"], "2027-01")
        self.assertTrue(new.params[GREEN])

    def test_storage_failure_does_not_mark_confirmed(self):
        self.ledger.begin(self.profile)
        call = self.runner._compile_queue(self.profile).calls[0]
        self.ledger.bind(17, self.ledger.prepare(call))
        self.ledger.dispatch_batch()
        self.event(10001)
        with patch.object(self.ledger, "_save", side_effect=OSError):
            self.node(NODES[3])
        self.assertNotIn("monthly_exchanges", self.ledger.snapshot(self.profile))
        self.assertEqual(self.ledger.missing_evidence(call), "storage_error")

    def test_reject_duplicates_unavailable_ledger_and_invalid_evidence(self):
        self.profile.tasks.append(self.profile.tasks[0].model_copy(update={"id": "b"}))
        with self.assertRaisesRegex(ValueError, "同一票据商店"):
            self.runner.preview(self.profile)
        self.ledger.available = False
        with self.assertRaisesRegex(ValueError, "执行记录"):
            self.runner.preview(self.profile)
        self.assertEqual(read_monthly({"red": {"month": "2026-12", "items": [GREEN]},
                                       "yellow": {"month": "2026-13", "items": [YELLOW]},
                                       "green": {"month": "2026-12", "items": [GREEN, GREEN]}}), {})
