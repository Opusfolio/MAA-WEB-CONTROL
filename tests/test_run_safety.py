import unittest
from dataclasses import asdict, dataclass
from types import SimpleNamespace
from unittest.mock import patch

from app.host_commands import validate_adb_path
from app.run_safety import ConfirmationRequired, RunApprovals, check_scheduled_profile, risk_reasons


@dataclass
class Call:
    type: str
    params: dict

    def model_dump(self, **kwargs):
        return asdict(self)


class SafetyTest(unittest.TestCase):
    def test_risk_matrix(self):
        for call in [Call("Fight", {"stone": 1}), Call("Recruit", {"confirm": [3, 6]}),
                     Call("Award", {"recruit": True}), Call("Recruit", {"expedite": True, "expedite_times": 0}),
                     Call("DepotMaintain", {"use_stone": True, "targets": [{"use_stone": True, "stone": 2}]}),
                     Call("Fight", {"stage": "SSReopen-XY"}),
                     *[Call("Custom", {"task_names": [name]}) for name in
                       ["GreenTicket@Store@Begin", "YellowTicket@Store@Begin", "GachaTenTimes"]]]:
            with self.subTest(call=call):
                approvals = RunApprovals()
                self.assertTrue(risk_reasons([call]))
                with self.assertRaises(ConfirmationRequired) as exc:
                    approvals.check(None, [call], interactive=True)
                token = exc.exception.token
                with self.assertRaisesRegex(ValueError, "仅允许手动"):
                    approvals.check(None, [call], token)
                approvals.check(None, [call], token, interactive=True)
                with self.assertRaises(ConfirmationRequired):
                    approvals.check(None, [call], token, interactive=True)
        self.assertFalse(risk_reasons([Call("Fight", {"stone": 0}), Call("Recruit", {"confirm": [3, 4]})]))

    def test_challenge_expires_and_change_consumes_it(self):
        approvals = RunApprovals()
        with patch("app.run_safety.time.monotonic", return_value=5) as clock:
            calls = [Call("Fight", {"stone": 1})]
            with self.assertRaises(ConfirmationRequired) as initial:
                approvals.check(None, calls, interactive=True)
            with self.assertRaises(ConfirmationRequired) as changed:
                approvals.check(None, [Call("Fight", {"stone": 2})], initial.exception.token, interactive=True)
            with self.assertRaises(ConfirmationRequired):
                approvals.check(None, calls, initial.exception.token, interactive=True)
            clock.return_value = 95
            with self.assertRaises(ConfirmationRequired):
                approvals.check(None, [Call("Fight", {"stone": 2})], changed.exception.token, interactive=True)

    def test_approval_cannot_follow_a_changed_device_account_or_reordered_queue(self):
        target = Call("daily", {"address": "a", "account": "one"})
        queue = [Call("StartUp", {}), Call("Fight", {"stone": 1})]
        for other, calls in [(Call("daily", {"address": "b", "account": "one"}), queue),
                             (Call("daily", {"address": "a", "account": "two"}), queue),
                             (target, queue[::-1])]:
            approvals = RunApprovals()
            with self.subTest(target=other, queue=calls):
                with self.assertRaises(ConfirmationRequired) as initial:
                    approvals.check(target, queue, interactive=True)
                with self.assertRaises(ConfirmationRequired):
                    approvals.check(other, calls, initial.exception.token, interactive=True)
                with self.assertRaises(ConfirmationRequired):
                    approvals.check(target, queue, initial.exception.token, interactive=True)

    def test_custom_task_cannot_invoke_the_update_click_outside_startup(self):
        for name in ["StartUp@WebGameUpdateConfirm", "webgameupdateprompt", "WebGameUpdateWait#next"]:
            for interactive in (True, False):
                with self.subTest(name=name, interactive=interactive), self.assertRaisesRegex(ValueError, "开始唤醒"):
                    RunApprovals().check(None, [Call("Custom", {"task_names": [name]})], interactive=interactive)

    def test_scheduled_aliases_and_disabled_tasks(self):
        for key in ("free_gacha", "recruit"):
            task = SimpleNamespace(type="Award", enabled=True, params={key: True})
            profile = SimpleNamespace(tasks=[task])
            with self.assertRaisesRegex(ValueError, "单抽"):
                check_scheduled_profile(profile)
            task.enabled = False
            check_scheduled_profile(profile)

    @patch.dict("os.environ", MAA_WEB_ADB_PATH="/opt/adb", MAA_WEB_ALLOW_ARBITRARY_SHELL="0")
    def test_adb_executable_is_host_controlled(self):
        for path in ("adb", "adb.exe", "/opt/adb"):
            validate_adb_path(path)
        for path in ("", "/tmp/adb", "other.exe", "adb --flag"):
            with self.assertRaises(ValueError):
                validate_adb_path(path)
