"""Simulated callback bus + production ledger + a temporary tools store, no browser writes."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.events import EventBus
from app.execution_ledger import ExecutionLedger, profile_identity
from app.maa_adapter import _split_oper_box
from app.recruit_recognition import _roster
from app.tools_state import read_completed_roster, read_tools_state, write_tools_state


class Row(SimpleNamespace):
    def model_copy(self, *, deep):
        return deepcopy(self)


TAGS = ["治疗", "输出"]
RESULT = dict(tags=TAGS, level=4, result=[dict(level=4, tags=TAGS[:1], opers=[
    dict(level=4, name="甲", id="a", other="secret"), dict(level=1, name="乙", id="b")])])
OWNED = dict(id="a", own=True, name="甲", rarity=4, potential=3, other="secret")
ROSTER = dict(done=True, own_opers=[OWNED], all_opers=[OWNED, dict(id="b", name="乙", own=False)])


class RecruitRecognitionTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.bus = EventBus()
        self.ledger = ExecutionLedger(self.root / "ledger.json", self.bus, tools_root=self.root)
        self.profile = Row(name="daily", adb=Row(client_type="Official", address="local.invalid"), tasks=[])
        self.identity = profile_identity(self.profile)

    def start(self, chain="Recruit", *, dispatch=True, begin=True, key=None):
        self.ledger.begin(self.profile)
        self.chain = chain
        call = Row(type=chain, params={"confirm": [-1]} if chain == "Recruit" else {},
                   task_id=key or ("tool-recruit_calc" if chain == "Recruit" else "tool-operbox"))
        self.ledger.bind(1, call)
        if dispatch:
            self.ledger.dispatch_recognition(1)
        if begin:
            self.send(10001)

    def send(self, code, what="", data=None, *, key=1, chain=None):
        outer = dict(taskid=key, taskchain=chain or self.chain, what=what, details=data or {})
        self.bus.publish(Row(type="maa.callback", detail=dict(message=code, details=outer)))

    def detected(self):
        self.send(20003, "RecruitTagsDetected", {"tags": TAGS})

    def saved(self):
        return read_tools_state(self.root, identity=self.identity)

    def test_no_browser_required_and_browser_replays_cannot_advance_results(self):
        self.start()
        self.detected()
        self.send(20003, "RecruitSpecialTag", {"tag": TAGS[0]})
        self.send(20003, "RecruitResult", RESULT)
        self.send(10002)
        self.send(20003, "RecruitTagsDetected", dict(tags=["新手"]))
        self.assertEqual(self.saved(), {})
        info = self.ledger.finish_recognition("Completed")
        self.assertEqual(info, {"identity": self.identity, "saved": True, "tool": "recruit"})
        self.assertIsNone(self.ledger.finish_recognition("Completed"))
        self.start("OperBox")
        self.send(20003, "OperBoxInfo", {**ROSTER, "done": False})
        self.send(20003, "OperBoxInfo", ROSTER)
        self.send(10002)
        self.assertTrue(self.ledger.finish_recognition("Completed")["saved"])
        current = self.saved()
        self.assertEqual(current["recruit"]["tags"], TAGS)
        self.assertEqual(current["recruit"]["special"], TAGS[0])
        self.assertEqual(len(current["recruit"]["result"][0]["opers"]), 2)
        self.assertEqual(current["operbox"]["own"][0]["potential"], 3)
        self.assertEqual(current["operbox"]["not_own"][0]["id"], "b")
        self.assertNotIn("secret", str(current))
        self.assertNotIn("recruit_receipts", self.ledger.snapshot(self.profile))
        self.assertEqual(write_tools_state(self.root, {"recruit": {}, "operbox": {}}, identity=self.identity), current)
        self.assertEqual(read_tools_state(self.root), {})
        self.profile.adb.address = "another.invalid"
        self.assertEqual(read_tools_state(self.root, identity=profile_identity(self.profile)), {})

    def test_daily_data_update_roster_after_another_task_does_not_replace_recruit_tool(self):
        self.ledger.begin(self.profile)
        self.ledger.bind(1, Row(type="Recruit", task_id="daily", params={"confirm": [3]}))
        self.ledger.bind(2, Row(type="OperBox", task_id="update:operbox", params={}))
        self.ledger.dispatch_batch(tags=set(TAGS))
        self.chain = "Recruit"
        self.send(10001)
        self.detected()
        self.send(20003, "RecruitResult", RESULT)
        self.send(10002)
        self.chain = "OperBox"
        self.send(10001, key=2)
        self.send(20003, "OperBoxInfo", ROSTER, key=2)
        self.send(10002, key=2)
        self.send(3)
        self.assertFalse(self.ledger.task_succeeded("update:operbox"))
        self.assertTrue(self.ledger.finish_recognition("Completed")["saved"])
        self.assertTrue(self.ledger.task_succeeded("update:operbox"))
        self.assertEqual(set(self.saved()), {"operbox"})
        self.assertEqual(len(self.ledger.snapshot(self.profile)["recruit_receipts"]), 1)
        self.start("OperBox")
        self.send(20003, "OperBoxInfo", {**ROSTER, "done": False})
        self.send(10002)
        self.assertFalse(self.ledger.task_succeeded("tool-operbox"))

    def test_late_success_after_interrupt_does_not_authorize_snapshot_or_interval(self):
        for reason in (0, 1, 5, "Disconnect", "ResolutionChanged", "runner.stopping", "runner.stopped",
                       "runner.timeout", "runner.failed", "runner.appending"):
            for before_terminal in (True, False):
                self.start("OperBox")
                self.send(20003, "OperBoxInfo", ROSTER)
                if not before_terminal:
                    self.send(10002)
                if isinstance(reason, int):
                    self.bus.publish(Row(type="maa.callback", detail={"message": reason}))
                elif reason.startswith("runner."):
                    self.bus.publish(Row(type=reason))
                else:
                    self.send(2, reason)
                self.send(10002)
                self.assertIsNone(self.ledger.finish_recognition("Completed"), reason)
                self.assertFalse(self.ledger.task_succeeded("tool-operbox"))
        self.assertEqual(self.saved(), {})

    def test_wrong_chain_start_task_or_result_cannot_publish(self):
        for setup in ({"key": "ordinary"}, {"dispatch": False}, {"begin": False}, {}):
            self.start(**setup)
            self.detected()
            for kwargs in ({"key": True}, {"key": 2}, {"chain": "OperBox"}):
                self.send(20003, "RecruitResult", RESULT, **kwargs)
            self.send(10002)
            self.assertFalse((self.ledger.finish_recognition("Completed") or {}).get("saved"))
        for terminal, status in ((None, "Completed"), (10000, "Completed"), (10004, "Completed"),
                                 (10002, "Failed"), (10002, "Stopped")):
            self.start()
            self.detected()
            self.send(20003, "RecruitResult", RESULT)
            if terminal:
                self.send(terminal)
            self.assertFalse(self.ledger.finish_recognition(status)["saved"])
        self.assertEqual(self.saved(), {})

    def test_never_mix_two_scans_or_hide_a_bad_candidate(self):
        for payload in ({"level": 5}, {"tags": ["新手"]}, {"result": []}, {"result": [None]},
                        {"result": [{**RESULT["result"][0], "tags": ["其他"]}]},
                        {"result": [RESULT["result"][0]] * 26},
                        *({"result": [dict(tags=TAGS, level=4, opers=[*RESULT["result"][0]["opers"], op])]}
                          for op in (None, {}, dict(name="丙", id="c", level=3), dict(name="丁", id="d", level=True)))):
            self.start()
            self.detected()
            self.send(20003, "RecruitResult", RESULT)
            self.detected()
            self.send(20003, "RecruitResult", {**RESULT, **payload})
            self.send(10002)
            self.assertFalse(self.ledger.finish_recognition("Completed")["saved"], payload)
        self.assertEqual(self.saved(), {})

    def test_alternate_form_in_catalogue_does_not_invalidate_or_inflate_the_scan(self):
        other_form = dict(id="a2", name="甲", rarity=4, own=True)
        for present in (True, False):
            roster = dict(ROSTER, all_opers=[*ROSTER["all_opers"], dict(other_form, own=present)])
            self.start("OperBox")
            self.send(20003, "OperBoxInfo", roster)
            self.send(10002)
            self.assertTrue(self.ledger.finish_recognition("Completed")["saved"])
            record = read_completed_roster(self.root, self.identity)
            self.assertEqual([op["id"] for op in record["own"]], ["a"])
            self.assertEqual(record["own"][0]["potential"], 3)
            self.assertEqual([op["id"] for op in record["not_own"]], ["b"])
            self.assertEqual(_split_oper_box(roster)[1], ROSTER["all_opers"][1:])
        both = dict(ROSTER, all_opers=[*ROSTER["all_opers"], other_form], own_opers=[OWNED, other_form])
        self.assertEqual([op["id"] for op in _roster(both)["own"]], ["a", "a2"])
        self.assertNotIn("potential", _roster(both)["own"][1])

    def test_reject_partial_roster_and_keep_previous_file_on_write_failure(self):
        write_tools_state(self.root, {"operbox": {"previous": True}}, identity=self.identity)
        for changes in ({"done": "true"}, {"done": False}, {"all_opers": [OWNED, OWNED]},
                        {"own_opers": []}, {"own_opers": [{**OWNED, "own": False}]}, {"own_opers": [{**OWNED, "id": "c"}]},
                        {"own_opers": [{**OWNED, "name": "乙"}]},
                        {"all_opers": [OWNED, dict(id="z", name="丙", own=True)]},
                        {"all_opers": [dict(OWNED, own=False), dict(id="z", name="甲", own=True)]}):
            self.start("OperBox")
            self.send(20003, "OperBoxInfo", {**ROSTER, **changes})
            self.send(10002)
            self.assertFalse(self.ledger.finish_recognition("Completed")["saved"])
        self.start("OperBox")
        self.send(20003, "OperBoxInfo", ROSTER)
        self.send(10002)
        with patch("app.tools_state.os.replace", side_effect=PermissionError("locked")):
            self.assertTrue(self.ledger.finish_recognition("Completed")["write_failed"])
        self.assertFalse(self.ledger.task_succeeded("tool-operbox"))
        self.assertEqual(self.saved(), {"operbox": {"previous": True}})
