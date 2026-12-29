import unittest
from dataclasses import asdict, dataclass
from itertools import product
from types import SimpleNamespace
from unittest.mock import patch

from app.award_policy import AWARD_LABELS, award_params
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
                       ["GreenTicket@Store@Begin", "YellowTicket@Store@Begin", "Monthly@RedTicket@Store@Begin",
                        "MonthlyRedTicketYellowSelected", "GachaTenTimes"]]]:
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

    def test_ticket_stores_are_rejected_before_unattended_dispatch(self):
        for color in ("Green", "Yellow", "Red"):
            name = f"Monthly@{color}Ticket@Store@Begin".swapcase()
            for key in ("custom_tasks", "task_names"):
                task = SimpleNamespace(type="Custom", enabled=True, params={key: [name]})
                with self.assertRaisesRegex(ValueError, "票据商店"):
                    check_scheduled_profile(SimpleNamespace(tasks=[task]))
        task = SimpleNamespace(type="Award", enabled=True, params={"red_ticket_module_data_block": True})
        with self.assertRaisesRegex(ValueError, "月度兑换"):
            check_scheduled_profile(SimpleNamespace(tasks=[task]))
        task.enabled = False
        check_scheduled_profile(SimpleNamespace(tasks=[task]))

    def test_scheduled_aliases_and_disabled_tasks(self):
        for key in ("free_gacha", "recruit"):
            task = SimpleNamespace(type="Award", enabled=True, params={key: True})
            profile = SimpleNamespace(tasks=[task])
            with self.assertRaisesRegex(ValueError, "单抽"):
                check_scheduled_profile(profile)
            task.enabled = False
            check_scheduled_profile(profile)

    def test_award_counts_effective_calls_but_schedule_checks_both_source_keys(self):
        on = {"free_gacha": False, "recruit": True}
        off = {"free_gacha": True, "recruit": False}
        for params in (on, off, {**on, "enable": False}):
            task = SimpleNamespace(type="Award", enabled=True, params=params)
            with self.assertRaisesRegex(ValueError, "定时配置不能包含每日免费单抽"):
                check_scheduled_profile(SimpleNamespace(tasks=[task]))
        safe = [Call("Award", off), Call("Award", {**on, "enable": False}),
                Call("Award", {"mail": True}), Call("Recruit", {"recruit": True})]
        self.assertEqual(risk_reasons(safe), [])
        calls = safe + [Call("Award", on), Call("Award", {"free_gacha": True, "private": "SECRET"})]
        reasons = risk_reasons(calls)
        self.assertEqual(len(reasons), 1)
        self.assertRegex(reasons[0], "2 项.*免费单抽.*可能消耗.*定时.*远控")
        self.assertNotIn("SECRET", reasons[0])
        approvals = RunApprovals()
        with self.assertRaisesRegex(ConfirmationRequired, "2 项") as first:
            approvals.check(None, calls, interactive=True)
        with self.assertRaisesRegex(ValueError, "仅允许手动"):
            approvals.check(None, calls, first.exception.token, interactive=False)
        with self.assertRaisesRegex(ConfirmationRequired, "1 项"):
            approvals.check(None, calls[:-1], first.exception.token, interactive=True)

    def test_only_the_64_draw_combinations_require_a_fresh_execution_challenge(self):
        guarded = []
        for bits in product((False, True), repeat=7):
            if not any(bits):  # Invalid at compilation, not an executable queue.
                continue
            params = award_params(dict(zip(AWARD_LABELS, bits)))
            call = Call("Award", params)
            approvals = RunApprovals()
            if not params["recruit"]:
                approvals.check(None, [call])
                approvals.check(None, [call], interactive=True)
                continue
            guarded.append(call)
            with self.assertRaisesRegex(ValueError, "仅允许手动"):
                approvals.check(None, [call])
            with self.assertRaisesRegex(ConfirmationRequired, "1 项"):
                approvals.check(None, [call], "开启单抽", interactive=True)
        self.assertEqual(len(guarded), 64)
        with self.assertRaisesRegex(ConfirmationRequired, "64 项.*免费单抽"):
            RunApprovals().check(None, guarded, interactive=True)

    def test_award_malformed_switch_is_not_a_challenge_or_an_unattended_bypass(self):
        for field in ("free_gacha", "recruit", "enable"):
            for interactive in (False, True):
                with self.subTest(field=field, interactive=interactive), self.assertRaisesRegex(ValueError, "布尔值") as exc:
                    RunApprovals().check(None, [Call("Award", {field: "SECRET"})], interactive=interactive)
                self.assertNotIsInstance(exc.exception, ConfirmationRequired)
                self.assertNotIn("SECRET", str(exc.exception))

    def test_custom_award_draw_entry_and_subnodes_also_require_manual_confirmation(self):
        for name in ("RecruitingActivitiesBegin", "SECRET@rEcRuItInGAcTiViTiEsConfirm#next", "SECRET@FreeRecruit"):
            for key in ("custom_tasks", "task_names"):
                task = SimpleNamespace(type="Custom", enabled=True, params={key: [name]})
                with self.assertRaisesRegex(ValueError, "寻访"):
                    check_scheduled_profile(SimpleNamespace(tasks=[task]))
            calls = [Call("Custom", {"task_names": [name]})]
            with self.assertRaisesRegex(ValueError, "仅允许手动.*1 项.*免费单抽") as blocked:
                RunApprovals().check(None, calls)
            self.assertNotIn("SECRET", str(blocked.exception))
            with self.assertRaisesRegex(ConfirmationRequired, "1 项.*免费单抽"):
                RunApprovals().check(None, calls, interactive=True)
        self.assertEqual(risk_reasons([Call("Custom", {"task_names": ["RecruitBegin", "AwardBegin"]})]), [])

    @patch.dict("os.environ", MAA_WEB_ADB_PATH="/opt/adb", MAA_WEB_ALLOW_ARBITRARY_SHELL="0")
    def test_adb_executable_is_host_controlled(self):
        for path in ("adb", "adb.exe", "/opt/adb"):
            validate_adb_path(path)
        for path in ("", "/tmp/adb", "other.exe", "adb --flag"):
            with self.assertRaises(ValueError):
                validate_adb_path(path)
