"""No sockets, no device, no reports outside the test process."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

from app.events import EventBus
from app.game_data_reporting import ReportOptions, deliver, prepare_report
from app.logs import MaaLogService
from app.maa_adapter import OfficialMaaAdapter
from app.models import AppendCall


def request(chain="Fight", penguin=True, **extra):
    body = dict(server="CN", source="MaaAssistantArknights", version="v6.24.0")
    if chain == "Recruit" and not penguin:
        tags = ["治疗", "输出", "远程位", "近战位", "支援"]
        oper = dict(id="char_001", name="样例", level=4)
        body.update(tags=tags, result=[dict(tags=tags[:2], level=4, opers=[oper])], level=4, uuid="PRIVATE")
    else:
        body.update(stageId="recruit" if chain == "Recruit" else "main_01-07",
                    drops=[dict(dropType="NORMAL_DROP", itemId="30012", quantity=1)])
    body.update(extra)
    url = "https://backend.yituliu.cn/maa/upload/" + ("recruit" if chain == "Recruit" else "stageDrop")
    headers = {"authorization": "PenguinID PRIVATE", "X-Penguin-Idempotency-Key": "MAAabc123", "cookie": "PRIVATE"}
    return dict(subtask="ReportToPenguinStats" if penguin else "ReportToYituliu",
                url="https://penguin-stats.io/PenguinStats/api/v2/report" if penguin else url,
                body=json.dumps(body), headers=headers)


class PreparationTest(unittest.TestCase):
    def test_distinct_schemas_and_identities(self):
        for chain in ("Fight", "Recruit"):
            options = ReportOptions(chain, "CN", "001234", "example-id")
            penguin = prepare_report(request(chain), 1, options)
            self.assertEqual(penguin.headers["Authorization"], "PenguinID 001234")
            self.assertEqual(penguin.headers["X-Penguin-Idempotency-Key"], "MAAabc123")
            yitu = prepare_report(request(chain, False), 1, options)
            self.assertNotIn("Authorization", yitu.headers)
            self.assertNotIn("X-Penguin-Idempotency-Key", yitu.headers)
            self.assertEqual(json.loads(yitu.content).get("uuid"), "example-id" if chain == "Recruit" else None)
            for report in (penguin, yitu):
                self.assertNotIn("PRIVATE", repr((report.headers, report.content)))
                self.assertNotIn("001234", repr((options, report)))

    def test_malformed_or_wrong_target_never_constructs_a_request(self):
        options = ReportOptions("Fight", "CN", "", "")
        for change in (dict(taskid=True), dict(taskid=2), dict(taskchain="Recruit"), dict(subtask="other"),
                       dict(url="https://example.invalid/"), dict(headers={}), dict(body="not json"),
                       dict(body="{}" * 300000), dict(headers={"X-Penguin-Idempotency-Key": "MAA12\r\n"})):
            self.assertIsNone(prepare_report({**request(), **change}, 1, options))
        for body in (dict(drops=False), dict(times=True), dict(times=7), dict(server="US"), dict(stageId="recruit"),
                     dict(version="v1\nHeader"), dict(drops=[{"cookie": "unexpected"}]), dict(extra=1)):
            self.assertIsNone(prepare_report(request(**body), 1, options))
        data = request("Recruit", False)
        obj = json.loads(data["body"])
        obj["result"][0]["opers"][0]["extra"] = "PRIVATE"
        data["body"] = json.dumps(obj)
        self.assertIsNone(prepare_report(data, 1, ReportOptions("Recruit", "CN", "", "")))
        self.assertNotIn("Authorization", prepare_report(request(times=6), 1, options).headers)

    def test_needs_individual_consent_and_respects_client(self):
        for setting in (False, "true", 1, None):
            self.assertIsNone(ReportOptions.from_task("Fight", dict(report_to_penguin=setting), "Official"))
        config = dict(report_to_penguin=True, report_to_yituliu=True)
        self.assertIsNone(ReportOptions.from_task("StartUp", config, "Official"))
        options = ReportOptions.from_task("Fight", config, "txwy")
        self.assertIsNone(prepare_report(request(), 1, options))
        self.assertIsNotNone(prepare_report(request(penguin=False), 1, options))
        self.assertIsNone(prepare_report(request(), 1, ReportOptions("Fight", "CN", "not-digits", "")))

    @patch("app.game_data_reporting.http.client.HTTPSConnection")
    def test_only_keyed_penguin_uses_fixed_backup_on_server_error(self, connect):
        for penguin, status, attempts, ok in [(True, 503, 2, True), (True, 302, 1, False), (True, 403, 1, False),
                                              (False, 503, 1, False), (False, 200, 1, True)]:
            connect.reset_mock()
            first, second = MagicMock(), MagicMock()
            connect.side_effect = [first, second]
            first.getresponse.return_value.__enter__.return_value.status = status
            second.getresponse.return_value.__enter__.return_value.status = 200
            report = prepare_report(request(penguin=penguin), 1, ReportOptions("Fight", "CN", "", ""))
            self.assertEqual(deliver(report), ok)
            self.assertEqual(connect.call_count, attempts)
            first.close.assert_called_once()
            if attempts == 2:
                self.assertEqual(connect.call_args.args, ("penguin-stats.cn",))
                self.assertEqual(first.request.call_args, second.request.call_args)
                second.close.assert_called_once()


class DispatchTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.bus = EventBus()
        self.logs = MaaLogService(self.bus)
        self.core = OfficialMaaAdapter(Path(temp.name), Path(temp.name), python_dir=None,
                                       events=self.bus, log_service=self.logs)
        native = self.core._asst = Mock()
        native.append_task.side_effect = [7, 8, 9]
        native.start.return_value = True
        self.send = self.enterContext(patch("app.maa_adapter.deliver", return_value=True))
        for flags in (dict(report_to_penguin=True, penguin_id="0123456"), {}, dict(report_to_yituliu=True)):
            await self.core.append_task(AppendCall(task_id="a", type="Fight", params=flags))
        await self.core.start(wait=False)

    async def flush(self):
        await asyncio.gather(*self.core._pending_reports)
        self.assertNotIn("PRIVATE", repr((self.logs.cards(), self.bus.recent(), self.core.callback_events)))
        self.assertNotIn("0123456", repr((self.logs.cards(), self.bus.recent(), self.core.callback_events)))

    async def test_callback_thread_obeys_fifo_chain_scope_and_no_implicit_consent(self):
        def emit():
            cb = self.core._handle_callback
            cb(30000, request())
            for key in (7, 8, 9):
                chain = dict(taskid=key, taskchain="Fight")
                cb(10001, chain)
                cb(30000, json.dumps(request()).encode())
                cb(30000, request(penguin=False))
                cb(10002, chain)
                cb(30000, request())
            cb(3, dict(finished_tasks=[7, 8, 9]))
        await asyncio.to_thread(emit)
        await self.flush()
        self.assertEqual([c.args[0].service for c in self.send.call_args_list], ["企鹅物流", "一图流"])
        self.assertEqual(self.core.task_chain_status, "Completed")

    async def test_stale_cancelled_and_wrong_chain(self):
        cb = self.core._handle_callback
        cb(10001, dict(taskid=7, taskchain="Recruit"))
        cb(30000, request("Recruit"))
        cb(10001, dict(taskid=7, taskchain="Fight"))
        cb(30000, request(), generation=object())
        self.core._receipts.invalidate("disconnected")
        cb(30000, request())
        await self.flush()
        self.send.assert_not_called()

    async def test_bounded_background_errors_do_not_leak_or_terminate_game(self):
        self.send.side_effect = RuntimeError("PRIVATE")
        self.core._handle_callback(10001, dict(taskid=7, taskchain="Fight"))
        for _ in range(5):
            self.core._handle_callback(30000, request())
        await self.flush()
        self.assertIn("队列已满", repr(self.logs.cards()))
        self.assertIn("上报未获确认", repr(self.logs.cards()))
        self.assertEqual(self.send.call_count, 4)
        self.assertTrue(self.core._receipts.task_open(7))
