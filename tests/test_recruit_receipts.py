"""Synthetic native-shaped events through the production EventBus and ledger."""
import json
import unittest
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from app.events import EventBus
from app.execution_ledger import ExecutionLedger, profile_identity
from app.callback_safety import CallbackBarrier
from app.logs import MaaLogService
from app.maa_adapter import OfficialMaaAdapter
from app.recruit_receipts import read_receipts


NOW = datetime(2026, 12, 21, tzinfo=timezone.utc)
TAGS = ["输出", "防护", "治疗", "支援机械", "高级资深干员"]
PRIVATE = "private-host.invalid:9999"


class Row(SimpleNamespace):
    def model_copy(self, *, deep):
        assert deep
        return deepcopy(self)


class RecruitReceiptsTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "ledger.json"
        self.bus = EventBus()
        self.ledger = ExecutionLedger(self.path, self.bus, now=lambda: NOW)
        self.profile = Row(name="local", adb=Row(address=PRIVATE, client_type="Official"), tasks=[])
        self.ledger.begin(self.profile)

    def bind(self, key=1, chain="Recruit", task_id=PRIVATE, **params):
        self.ledger.bind(key, Row(task_id=task_id, type=chain, params=params))

    def send(self, code, key=1, chain="Recruit", **extra):
        data = dict(taskid=key, taskchain=chain, **extra)
        self.bus.publish(Row(type="maa.callback", detail=dict(message=code, details=data)))

    def extra(self, what, key=1, **data):
        self.send(20003, key, what="Recruit" + what, details=data)

    def start(self, key=1, tags=TAGS):
        self.bind(key, confirm=[3, 4], times=4)
        self.ledger.dispatch_batch(tags=set(tags) if tags else None)
        self.send(10001, key)

    def history(self):
        return self.ledger.snapshot(self.profile).get("recruit_receipts", [])

    def test_summary_pending_and_closed_recruit_are_mutually_exclusive_and_identity_bound(self):
        identity, run = profile_identity(self.profile), self.ledger._run
        self.start()
        self.extra('TagsDetected', tags=TAGS, names=[PRIVATE])
        self.extra('PreservedTag', tag=TAGS[-1])
        pending = self.ledger.run_summary(identity, run)
        self.assertEqual((pending['recruit']['detected'], pending['recruit']['preserved'], pending['recruit']['confirm']), (1, 1, 0))
        self.assertNotIn(PRIVATE, str(pending))
        self.assertNotIn(TAGS[-1], str(pending))
        self.assertFalse(self.path.exists())
        self.assertIsNone(self.ledger.run_summary('b' * 64, run)['recruit'])
        self.assertIsNone(self.ledger.run_summary(identity, 'c' * 32)['recruit'])
        self.ledger.account_verified = False
        self.assertIsNone(self.ledger.run_summary(identity, run)['recruit'])
        self.ledger.account_verified = True
        self.send(10002)
        self.assertEqual(self.ledger.run_summary(identity, run), pending)
        self.ledger.end()
        self.assertEqual(ExecutionLedger(self.path, EventBus()).run_summary(identity, run), pending)

    def test_real_callback_shapes_project_only_evidence_and_persist_on_terminal(self):
        self.start()
        self.send(20000, what="RecruitError", why="recognition error")
        self.extra("TagsDetected", tags=TAGS, image=PRIVATE)
        self.extra("SpecialTag", tag=TAGS[-1], tags=TAGS)
        self.extra("PreservedTag", tag=TAGS[-2], tags=TAGS)
        self.extra("Result", level=6, tags=TAGS, result=[
            dict(level=6, tags=[TAGS[-1]], opers=[dict(name=PRIVATE, id=PRIVATE, level=6)]),
            dict(level=4, tags=TAGS[:2]), dict(level=3, tags=[TAGS[0]]), dict(level=3, tags=[TAGS[2]])])
        for what, data in [("NoPermit", {"continue": False}), ("PermitReserved", {"current": 0}),
                           ("PermitCountRecognitionFailed", {}), ("TagsRefreshed", dict(count=4, refresh_limit=3))]:
            self.extra("TagsDetected", tags=TAGS[:3])
            for _ in range(2):
                self.extra(what, **data)
        for _ in range(2):
            self.extra("TagsDetected", tags=TAGS[:2])
        self.extra("TagsSelected", tags=[TAGS[0]], account=PRIVATE)
        self.send(10001)  # repeated start does not erase evidence
        self.assertEqual(self.history(), [])
        self.assertFalse(self.path.exists())
        for _ in range(2):
            self.send(20001, subtask="ProcessTask", details=dict(task="RecruitConfirm", result=PRIVATE))
        self.send(10002)
        self.send(10000)
        self.extra("TagsDetected", tags=TAGS)
        receipt, = self.history()
        self.assertEqual((receipt["status"], receipt["started_at"], receipt["ended_at"], receipt["truncated"]),
                         ("completed", NOW.isoformat(), NOW.isoformat(), False))
        events = receipt["events"]
        self.assertEqual(events[0], {"kind": "error", "reason": "recognition"})
        self.assertEqual([e["kind"] for e in events], ["error", "detected", "special", "preserved", "result",
                         "detected", "no_permit", "detected", "reserved", "detected", "permit_unknown",
                         "detected", "refreshed", "detected", "selected", "confirm"])
        self.assertEqual(events[4]["combinations"], [dict(level=6, tags=[TAGS[-1]]), dict(level=4, tags=TAGS[:2]),
                                                   dict(level=3, tags=[TAGS[0]])])
        self.assertEqual(events[-1], {"kind": "confirm"})
        self.assertNotIn(PRIVATE, self.path.read_text(encoding="utf-8"))
        self.assertEqual(ExecutionLedger(self.path, EventBus()).snapshot(self.profile), {"recruit_receipts": [receipt]})

    def test_only_process_start_means_confirm_and_only_current_labels_are_archived(self):
        self.bind(times=0, confirm=[])
        allowed = {"Top Operator", "DP-Recovery"}
        self.ledger.dispatch_batch(tags=allowed)
        allowed.add("Other")
        self.send(10001)
        self.extra("TagsDetected", tags=["Top Operator", "DP-Recovery"])
        self.extra("SpecialTag", tag="Top Operator")
        self.extra("TagsSelected", tags=["DP-Recovery"])
        self.extra("Confirm")
        self.send(20002, subtask="ProcessTask", details=dict(task="RecruitConfirm"))
        self.send(20001, subtask="Other", details=dict(task="RecruitConfirm"))
        self.extra("TagsDetected", tags=["Other"])
        self.extra("Result", tags=["Other"], level=3, result=[dict(level=3, tags=["Other"])])
        self.send(10002)
        row, = self.history()
        self.assertEqual(row["events"], [dict(kind="detected", tags=["Top Operator", "DP-Recovery"]),
                         dict(kind="special", tag="Top Operator"), dict(kind="selected", tags=["DP-Recovery"]),
                         dict(kind="detected", tags=[]), dict(kind="result", tags=[], level=3, combinations=[])])

    def test_refresh_limit_error_is_explicit_and_redacted_across_reload(self):
        self.bind(1, confirm=[3])
        self.ledger.dispatch_batch(tags=set(TAGS))
        logs = MaaLogService(self.bus)
        adapter = OfficialMaaAdapter(self.path.parent, self.path.parent, python_dir=None, events=self.bus, log_service=logs)
        adapter._receipts = CallbackBarrier([1])
        def send(code, **fields):
            adapter._handle_callback(code, dict(taskchain="Recruit", taskid=1, subtask="AutoRecruitTask", **fields))
        send(10001)
        send(20003, what="RecruitTagsDetected", details={"tags": TAGS})
        send(20003, what="RecruitTagsRefreshed", details=dict(count=4, refresh_limit=3))
        self.assertIn("尝试刷新公招标签 4 次（核心上限 3）", repr(logs.cards()))
        self.assertNotIn("已达到上限", repr(logs.cards()))
        send(20003, what="RecruitTagsDetected", details={"tags": TAGS})
        send(20000, what="RecruitError", why="refresh count reached the limit",
             details=dict(refresh_limit=3, url=PRIVATE), trace=PRIVATE)
        self.assertIn("已达到上限（核心上限 3）", repr(logs.cards()))
        send(10002)
        row, = ExecutionLedger(self.path, EventBus()).snapshot(self.profile)["recruit_receipts"]
        self.assertEqual(row["events"][-1], dict(kind="error", reason="refresh_limit", refresh_limit=3))
        self.assertNotIn(PRIVATE, repr((adapter.callback_events, logs.cards(), self.bus.recent(), row)))
        row["events"] = [dict(kind="error"), dict(kind="error", reason=PRIVATE, why="recognition error"),
                         dict(kind="error", reason="refresh_limit", refresh_limit=True)]
        self.assertEqual(read_receipts([row])[0]["events"], [dict(kind="error"), dict(kind="error"),
                                                             dict(kind="error", reason="refresh_limit")])

    def test_refresh_prompt_matches_once_per_detection_without_proving_a_recruitment(self):
        self.start()
        step = dict(subtask="ProcessTask", details=dict(task="RecruitRefreshConfirm", action="ClickSelf", result=PRIVATE))
        self.extra("TagsDetected", tags=TAGS)
        self.send(20002, **step)
        self.send(20001, 2, **step)
        self.send(20001, subtask="ProcessTask", details=dict(task="RecruitRefreshConfirm", action="DoNothing"))
        self.extra("TagsRefreshed", count=1)
        self.extra("TagsDetected", tags=TAGS)
        self.send(20001, **step)
        self.send(20001, **step)
        self.send(20002, **step)
        self.extra("TagsRefreshed", count=2, refresh_limit=3)
        self.extra("TagsRefreshed", count=2, refresh_limit=3)
        self.extra("TagsDetected", tags=TAGS)
        self.send(20001, **step)
        identity, run = profile_identity(self.profile), self.ledger._run
        summary = self.ledger.run_summary(identity, run)["recruit"]
        self.assertEqual((summary["refreshed"], summary["confirm"]), (2, 0))
        self.send(10004)
        row, = ExecutionLedger(self.path, EventBus()).snapshot(self.profile)["recruit_receipts"]
        self.assertEqual(row["status"], "stopped")
        self.assertEqual([e for e in row["events"] if e["kind"] != "detected"], [
            dict(kind="refreshed", count=1), dict(kind="refreshed", count=2, refresh_limit=3, requested=True),
            dict(kind="refresh_request")])
        self.assertNotIn(PRIVATE, repr(row))
        self.assertEqual(self.ledger.run_summary(identity, run)["recruit"], summary)

    def test_refresh_prompt_card_rearms_on_detection_and_does_not_increment_confirmation(self):
        logs = MaaLogService(self.bus)
        adapter = OfficialMaaAdapter(self.path.parent, self.path.parent, python_dir=None, events=self.bus, log_service=logs)
        adapter._receipts = CallbackBarrier([1])
        task = dict(taskchain="Recruit", taskid=1)
        step = dict(task, subtask="ProcessTask", details=dict(task="RecruitRefreshConfirm", action="ClickSelf"))
        adapter._handle_callback(10001, task)
        for i in (1, 2):
            adapter._handle_callback(20003, dict(task, what="RecruitTagsDetected", details=dict(tags=TAGS)))
            for code in (20001, 20001, 20002):
                adapter._handle_callback(code, step)
            adapter._handle_callback(20003, dict(task, what="RecruitTagsRefreshed", details=dict(count=i)))
        adapter._handle_callback(20001, dict(step, details=dict(task="RecruitConfirm")))
        adapter._handle_callback(10002, task)
        text = " ".join(i["content"] for c in logs.cards() for i in c["items"])
        self.assertEqual(text.count("发起标签刷新确认"), 2)
        self.assertIn("第 1 次确认操作", text)
        self.assertNotIn("已刷新", text)

    def test_native_confirm_starts_count_per_task_and_bad_refresh_values_do_not_throw(self):
        logs = MaaLogService(self.bus)
        adapter = OfficialMaaAdapter(self.path.parent, self.path.parent, python_dir=None, events=self.bus, log_service=logs)
        adapter._receipts = CallbackBarrier([1, 2])
        for key, times in ((1, 2), (2, 1)):
            task = dict(taskchain="Recruit", taskid=key)
            adapter._handle_callback(10001, task)
            adapter._handle_callback(20003, dict(task, what="RecruitTagsRefreshed", details=dict(count=["bad"])))
            self.assertIn("次数待核对", logs.cards()[-1]["items"][-1]["content"])
            adapter._handle_callback(20000, dict(task, what="RecruitError", why="recognition error"))
            self.assertIn("公招识别失败", logs.cards()[-1]["items"][-1]["content"])
            step = dict(task, subtask="ProcessTask", details=dict(task="RecruitConfirm"))
            for _ in range(times):
                adapter._handle_callback(20001, step)
                adapter._handle_callback(20002, step)
            self.assertIn(f"第 {times} 次确认操作", logs.cards()[-1]["items"][-1]["content"])
            adapter._handle_callback(10002, task)
        items = [i["content"] for card in logs.cards() for i in card["items"]]
        self.assertEqual(sum("不代表已获得干员" in i for i in items), 3)

    def test_dispatch_head_and_strict_start_chain_and_id(self):
        self.bind(17, "Award", "first")
        self.bind(5, task_id="second")
        self.bind(1, task_id="third")
        self.ledger.dispatch_batch(tags=set(TAGS))
        self.send(10001, 17, "Award")
        self.send(10001, 5)
        self.send(10002, 5)
        self.send(10002, 17, "Award")
        self.send(10001, 5, "Fight")
        self.send(10001, 5, None)
        self.send(10001.0, 5)
        self.send(10002, 5)
        self.assertFalse(self.ledger.task_succeeded("second"))
        self.send(10001, 5)
        self.send(10001)
        self.send(10002)
        self.send(10002, 5, "Fight")
        self.send(10002.0, 5)
        before = self.ledger.snapshot(self.profile)
        self.assertEqual(set(before), {"routine_receipts"})
        self.assertEqual([r["kind"] for r in before["routine_receipts"]], ["Award"])
        self.send(10000, 5)
        for bad in (None, "1", True, 1.0, 0, -1, 2**40):
            self.send(10001, bad)
        self.send(10002)
        self.send(10001)
        self.extra("TagsDetected", tags=TAGS)
        self.send(10004)
        latest, first = self.history()
        self.assertEqual((latest["status"], first["status"], first["events"]), ("stopped", "failed", []))
        self.assertEqual(latest["events"], [dict(kind="detected", tags=TAGS)])

    def test_new_batch_attempt_and_run_cannot_reuse_prestart_or_old_bindings(self):
        wake = dict(account_name="test-account", client_type="Official")
        self.profile.tasks = [Row(id="login", type="StartUp", params=wake)]
        self.ledger.begin(self.profile)
        self.bind(1)
        self.bind(2, "StartUp", "login", **wake)
        self.send(10001, 2, "StartUp")
        self.send(10002, 2, "StartUp")
        self.bind(3)
        self.send(10001, 3)
        self.extra("TagsDetected", 3, tags=TAGS)
        self.send(10000, 3)
        self.ledger.dispatch_batch(tags=set(TAGS))
        self.send(10001, 1)
        self.send(10002, 1)
        self.send(10002, 3)
        self.send(10001, 3)
        self.extra("TagsDetected", 3, tags=TAGS)
        self.bus.publish(Row(type="runner.appending"))
        self.start(4)
        self.send(10002, 3)
        self.bind(5, "StartUp", "login", **wake)
        self.send(10002, 4)
        self.send(10001, 5, "StartUp")
        self.send(10002, 5, "StartUp")
        self.start(6)
        self.send(10002, 6)
        self.ledger.end()
        self.ledger.begin(self.profile)
        self.start(7)
        self.send(10002, 7)
        receipt, = self.history()
        self.assertEqual(receipt["events"], [])
        self.assertNotIn("test-account", self.path.read_text(encoding="utf-8"))
        for attr in ("name", "address", "client_type", "account"):
            other = deepcopy(self.profile)
            if attr == "account":
                other.tasks[0].params["account_name"] = "other"
            else:
                setattr(other if attr == "name" else other.adb, attr, "other")
            self.assertEqual(self.ledger.snapshot(other), {})

    def test_calculation_disabled_duplicate_id_and_abort_are_not_daily(self):
        for key, params in enumerate((dict(confirm=[-1]), dict(confirm=[4, -1]), dict(enable=False),
                                      dict(confirm=[True]), dict(task_id="tool-recruit_calc")), 1):
            self.bind(key, **params)
            self.ledger.dispatch_batch(tags=set(TAGS))
            self.send(10001, key)
            self.send(10002, key)
        self.start(5)
        self.send(10002, 5)
        self.start(6)
        self.send(2, 6, what="Disconnect")
        self.send(10002, 6)
        self.start(7)
        self.send(3, 7, finished_tasks=[7])
        self.send(10002, 7)
        self.start(8)
        self.bus.publish(Row(type="runner.stopping"))
        self.extra("TagsDetected", 8, tags=TAGS)
        self.send(10002, 8)
        self.assertFalse(self.path.exists())
        self.send(10004, 8)
        self.assertEqual([(r["status"], r["events"]) for r in self.history()], [("stopped", [])])

    def test_invalid_numbers_tags_and_untrusted_loaded_fields_are_not_evidence(self):
        self.start(tags=[*TAGS, "<script>", "../private", PRIVATE])
        self.send(20003, what=[], details=[])  # no ledger error or inventory mutation
        for bad in (True, 3.0, "3", -1, 10**30, [], {}):
            self.extra("PermitReserved", current=bad)
            self.extra("NoPermit", **{"continue": 1})
            self.extra("TagsRefreshed", count=bad, refresh_limit=3)
            self.extra("TagsRefreshed", count=1, refresh_limit=bad)
            self.extra("Result", level=bad, tags=TAGS)
        for bad in (["<script>"], ["../private"], [PRIVATE], [True], [TAGS[0]] * 2, TAGS * 2, ["x" * 200]):
            self.extra("TagsDetected", tags=bad)
        self.extra("TagsDetected", tags=TAGS)
        self.extra("Result", level=5, tags=TAGS, result=[dict(level=True, tags=TAGS[:1]), dict(level=4, tags=["X"])])
        self.extra("TagsSelected", tags=["治疗", "治疗"])
        self.send(10002)
        self.ledger.check()
        row, = self.history()
        self.assertEqual(row["events"], [dict(kind="detected", tags=TAGS), dict(kind="result", level=5, tags=TAGS, combinations=[])])
        altered = deepcopy(row)
        altered["private"] = PRIVATE
        altered["events"] += [dict(kind="detected", tags=["<script>"]), dict(kind="reserved", current=True)]
        state = dict(recruit_receipts=[altered, row, dict(row, id="<svg>")], inventory={"trusted": True})
        self.path.write_text(json.dumps({"profiles": {profile_identity(self.profile): state}}), encoding="utf-8")
        self.assertEqual(ExecutionLedger(self.path, EventBus()).snapshot(self.profile),
                         dict(recruit_receipts=[row], inventory={"trusted": True}))

    def test_no_resource_no_labels_and_per_identity_limits(self):
        for key in range(1, 32):
            self.start(key, tags=None)
            for _ in range(21 if key == 31 else 1):
                self.extra("TagsDetected", key, tags=TAGS)
                self.extra("SpecialTag", key, tag=TAGS[-1])
                self.extra("Result", key, level=6, result=[dict(level=6, tags=[TAGS[-1]])])
                self.extra("PermitReserved", key, current=key)
            self.send(10002, key)
        rows = self.history()
        self.assertEqual(len(rows), 30)
        self.assertEqual([row["events"][-1]["current"] for row in rows], list(range(31, 1, -1)))
        self.assertTrue(rows[0]["truncated"])
        self.assertEqual(len(rows[0]["events"]), 40)
        self.assertNotIn(TAGS[-1], self.path.read_text(encoding="utf-8"))
        self.assertEqual(ExecutionLedger(self.path, EventBus()).snapshot(self.profile)["recruit_receipts"], rows)
