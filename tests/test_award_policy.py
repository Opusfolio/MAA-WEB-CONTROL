import unittest
from copy import deepcopy
from itertools import product

from app.award_policy import AWARD_ENTRIES, AWARD_LABELS, MONTHLY_EXCHANGES, award_params


CORE = ("award", "mail", "recruit", "orundum", "mining", "specialaccess", "signinevent")
WEB = ("daily", "mail", "free_gacha", "orundum", "limited_orundum", "monthly_card", "signinevent")
SECRET = "<private-value-which-must-not-appear>"


class AwardPolicyTest(unittest.TestCase):
    def test_monthly_exchange_settings_only_forward_explicit_enabled_items(self):
        self.assertEqual(set(MONTHLY_EXCHANGES), {
            "green_ticket_floor1", "green_ticket_floor2_headhunting_permit", "green_ticket_floor2_recruitment_permit",
            "yellow_ticket_headhunting_permit", "yellow_ticket_module_data_block", "red_ticket_module_data_block",
        })
        for key, label in MONTHLY_EXCHANGES.items():
            self.assertEqual(award_params({key: False}), award_params({}))
            self.assertEqual(award_params({key: True, "mail": True}), {**award_params({"mail": True}), key: True})
            self.assertNotIn(key, award_params({key: True, "enable": False}))
            self.assertFalse(award_params({key: True, "daily": False})["award"])
            for value in (1, 0, "false", None, SECRET):
                with self.assertRaisesRegex(ValueError, "布尔值") as error:
                    award_params({key: value})
                self.assertNotIn(SECRET, str(error.exception))

    def test_public_order_entries_and_defaults(self):
        self.assertEqual(tuple(AWARD_LABELS), CORE)
        self.assertEqual(tuple(AWARD_ENTRIES.values()), CORE)
        self.assertEqual(tuple(AWARD_ENTRIES), (
            "AwardBegin", "MailBegin", "RecruitingActivitiesBegin", "OrundumActivitiesBegin",
            "MiningActivitiesBegin", "SpecialAccessActivitiesBegin", "SignInEventBegin",
        ))
        self.assertEqual(len(set(AWARD_LABELS.values())), 7)
        self.assertIn("免费单抽", AWARD_LABELS["recruit"])
        self.assertEqual(award_params({}), {key: key == "award" for key in CORE})
        self.assertEqual(award_params({"enable": True}), {**award_params({}), "enable": True})
        self.assertEqual(award_params({"daily": False, "mail": True}), {key: key == "mail" for key in CORE})

    def test_all_128_combinations_and_both_spellings_with_opposite_shadows(self):
        for bits in product((False, True), repeat=7):
            expected = dict(zip(CORE, bits))
            web = dict(zip(WEB, bits))
            shadows = {alias: not web[alias] for alias in WEB if alias not in CORE}
            for source in (expected, web, {**expected, **shadows}, {**shadows, **expected}):
                with self.subTest(source=source):
                    raw = {**source, "ignored": {SECRET: [1]}, "confirmation": SECRET, "account_name": SECRET}
                    before = deepcopy(raw)
                    if any(bits):
                        result = award_params(raw)
                        self.assertEqual(result, expected)
                        self.assertEqual(tuple(result), CORE)
                        self.assertTrue(all(type(v) is bool for v in result.values()))
                        self.assertEqual(award_params(result), result)
                    else:
                        for active in (raw, {**raw, "enable": True}):
                            with self.assertRaisesRegex(ValueError, "至少选择一项") as error:
                                award_params(active)
                            self.assertNotIn(SECRET, str(error.exception))
                    self.assertEqual(award_params({**raw, "enable": False}), {**expected, "enable": False})
                    self.assertEqual(raw, before)

    def test_strict_json_switches_and_safe_errors_even_when_disabled(self):
        for key in set(CORE + WEB + ("enable",)):
            for bad in (0, 1, 0.0, None, "", "true", "false", SECRET, [SECRET], {SECRET: True}):
                with self.subTest(key=key, bad=bad):
                    p = {"enable": False, "mail": True, key: bad}
                    with self.assertRaisesRegex(ValueError, "布尔值") as error:
                        award_params(p)
                    self.assertNotIn(SECRET, str(error.exception))
        for core, alias in zip(CORE, WEB):
            if core != alias:
                with self.assertRaisesRegex(ValueError, "布尔值"):
                    award_params({core: None, alias: True})
        for raw in (None, [SECRET], SECRET, 0):
            with self.assertRaisesRegex(ValueError, "对象") as error:
                award_params(raw)
            self.assertNotIn(SECRET, str(error.exception))
