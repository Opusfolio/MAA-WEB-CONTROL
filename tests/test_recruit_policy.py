import unittest
from copy import deepcopy
from types import SimpleNamespace

from app.recruit_policy import recognition_params, recruit_params
from app.run_safety import check_scheduled_profile, risk_reasons


class RecruitPolicyTest(unittest.TestCase):
    def test_legacy_flags_and_independent_explicit_arrays(self):
        daily = recruit_params(dict(confirm_3=True, confirm_4=True, confirm_5=True, max_times=4))
        self.assertEqual(daily["select"], [5, 4])
        self.assertEqual(daily["confirm"], [5, 4, 3])
        self.assertEqual(daily["preserve_tags"], ["支援机械"])
        original = dict(select=[3, 1, 3, "2"], confirm=[], confirm_6=True, skip_robot=True,
                        preserve_tags=[], auto_expedited=True, expedite=False, max_times=7, times=11,
                        first_tags=["ignored"], extra_tags=" Heal ; Heal； Healing，Top Operator ",
                        force_refresh=True, refresh=False, level3_recruitment_permit_reserve=17)
        before = deepcopy(original)
        mapped = recruit_params(original)
        self.assertEqual(mapped["select"], [3, 1, 2])
        self.assertEqual(mapped["confirm"], [])
        self.assertEqual(mapped["preserve_tags"], [])
        self.assertEqual(mapped["first_tags"], ["Heal", "Healing", "Top Operator"])
        self.assertEqual(mapped["times"], 7)
        self.assertFalse(mapped["force_refresh"] or mapped["expedite"])
        self.assertNotIn("confirm_6", mapped)
        self.assertEqual(mapped["level3_recruitment_permit_reserve"], 0)
        self.assertEqual(original, before)
        original.update(confirm=[3], refresh=True)
        self.assertEqual(recruit_params(original)["level3_recruitment_permit_reserve"], 17)
        self.assertTrue(recruit_params(original)["force_refresh"])

    def test_explicit_time_overrides_only_that_star_and_old_reporting_still_works(self):
        mapped = recruit_params(dict(time3="7:40", recruitment_time={"3": 60, "4": 530, "5": 450},
                                    report_to_yituliu=True, yituliu_id="old", report_to_penguin=False,
                                    preserve_tags="支援机械;元素;支援机械", first_tags=[" A ", "A", "B"]))
        self.assertEqual(mapped["recruitment_time"], {"3": 460, "4": 530, "5": 450, "6": 540})
        self.assertTrue(mapped["report_to_yituliu"])
        self.assertEqual(mapped["yituliu_id"], "old")
        self.assertFalse(mapped["report_to_penguin"])
        self.assertEqual(mapped["preserve_tags"], ["支援机械", "元素"])
        self.assertEqual(mapped["first_tags"], ["A", "B"])
        self.assertEqual(recruit_params({"reserve_level_1": False})["preserve_tags"], [])

    def test_invalid_daily_values_cannot_enable_confirmation_or_drop_a_protection(self):
        for key, values in {"select": [1, [7], [-1], [True]], "confirm": [[-1], [0], None, "3"],
                            "confirm_6": ["false"], "refresh": ["true"], "auto_expedited": ["0", {}],
                            "extra_tags_mode": [True, 3], "preserve_tags": [False, [None], "x\x00", ["a" * 65]],
                            "time3": [59, "9:10", "7:60", 71, "unknown"], "max_times": [True, 1.1, -1, 10000],
                            "level3_recruitment_permit_reserve": [True, -1, 100000, 1.5, "2"]}.items():
            for value in values:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    recruit_params({key: value})

    def test_recognition_seals_calc_mode_even_for_old_browser_and_empty_payload(self):
        for supplied in ({}, {"times": 0, "confirm": []}, {"confirm": [-1], "select": [4]}):
            actual = recognition_params(supplied)
            self.assertEqual(actual["confirm"], [-1])
            self.assertEqual(actual["times"], 0)
            self.assertEqual(actual["select"], supplied.get("select", []))
            self.assertFalse(actual["set_time"])
            self.assertFalse(actual["refresh"] or actual["force_refresh"])
            self.assertNotIn("expedite", actual)
        for supplied in ({"times": True}, {"times": 1}, {"confirm": [3]}, {"confirm": [-1, 6]}, {"confirm": [-1.0]},
                         {"select": [1]}, {"select": [-1]}, {"expedite": True}, {"refresh": True},
                         {"report_to_penguin": True}, {"set_time": "false"}, {"recruitment_time": {"6": 550}}):
            with self.subTest(supplied=supplied), self.assertRaises(ValueError):
                recognition_params(supplied)

    def test_auto_expedite_is_an_unattended_risk_regardless_of_count(self):
        for params in (dict(auto_expedited=True), dict(expedite=True, expedite_times=0)):
            task = SimpleNamespace(type="Recruit", enabled=True, params=params)
            profile = SimpleNamespace(tasks=[task])
            with self.assertRaisesRegex(ValueError, "加急"):
                check_scheduled_profile(profile)
            self.assertIn("加急", str(risk_reasons([SimpleNamespace(type="Recruit", params=recruit_params(params))])))
            task.enabled = False
            check_scheduled_profile(profile)
            task.enabled = True
            params["expedite"] = False
            check_scheduled_profile(profile)
            self.assertFalse(risk_reasons([SimpleNamespace(type="Recruit", params=recruit_params(params))]))
