"""Infrastructure projection only; no resources, queues, or service imports."""

import unittest
from copy import deepcopy

from app.infrast_policy import infrast_params, infrast_weekdays


NORMAL = ["Power", "Office", "Control", "Mfg", "Trade", "Reception", "Recycle", "Dorm",
          "Processing", "Training", "AssistantChange"]
COMBOS = ["use_pinus_sylvestris", "use_perception_information", "use_worldly_plight", "use_abyssal_hunter"]


class InfrastPolicyTest(unittest.TestCase):
    def test_missing_fields_do_not_enable_spending_or_expand_a_draft(self):
        actual = infrast_params({"weekly_schedule": True, "weekdays": [], "unrelated": "hidden"})
        self.assertEqual(actual, {
            "mode": 0, "facility": [], "drones": "_NotUse", "threshold": 0.3,
            "dorm_notstationed_enabled": False, "dorm_trust_enabled": False,
            "replenish": False, "continue_training": False, "fiammetta_recovery_enabled": False,
            "reception_message_board": True, "reception_clue_exchange": True, "reception_send_clue": True,
            **dict.fromkeys(COMBOS, False),
        })
        self.assertTrue(all(type(v) is bool for k, v in actual.items() if k not in {"mode", "facility", "drones", "threshold"}))

    def test_facility_order_is_a_projection_and_only_normal_is_sorted(self):
        hand = list(reversed(NORMAL))
        raw = dict(facility=hand, drone="贸易站-龙门币", mood=45)
        for mode in (0, "0", "常规模式", 10000, "10000", "自定义基建配置", 20000, "20000", "队列轮换"):
            with self.subTest(mode=mode):
                compiled = infrast_params({**raw, "mode": mode})
                self.assertIs(type(compiled["mode"]), int)
                self.assertEqual(compiled["facility"], NORMAL if mode in (0, "0", "常规模式") else hand)
                self.assertEqual(compiled["drones"], "_NotUse" if compiled["mode"] == 10000 else "Money")
                self.assertEqual(compiled["threshold"], 0.45)
                compiled["facility"].clear()
                self.assertEqual(hand, list(reversed(NORMAL)))
        self.assertEqual(infrast_params(dict(facilities=["宿舍", "Mfg", "办公室"]))["facility"], ["Office", "Mfg", "Dorm"])

    def test_old_aliases_obey_the_previous_mapper_precedence_including_false(self):
        aliases = {"dorm_trust_enabled": "dorm_trust", "dorm_notstationed_enabled": "skip_entered",
                   "replenish": "stone_fragment", "reception_message_board": "collect_credit",
                   "reception_clue_exchange": "clue_exchange", "reception_send_clue": "send_clue"}
        for actual in (True, False):
            raw = dict.fromkeys(aliases.values(), not actual)
            self.assertTrue(all(infrast_params(raw)[key] is not actual for key in aliases))
            raw.update(dict.fromkeys(aliases, actual))
            compiled = infrast_params(raw)
            self.assertTrue(all(compiled[key] is actual for key in aliases))
            self.assertTrue(compiled.keys().isdisjoint(aliases.values()))
        prepared = infrast_params(dict(facilities=[], facility=["Dorm"], drone="不使用无人机", drones="Money",
                                       mood=0, threshold=1, enable=False, continue_training=True))
        self.assertEqual((prepared["facility"], prepared["drones"], prepared["threshold"]), ([], "_NotUse", 0))
        self.assertIs(prepared["enable"], False)
        self.assertIs(prepared["continue_training"], True)

    def test_mood_is_percent_even_at_one_and_legacy_threshold_accepts_both_units(self):
        for value in (0, 1, 30, 99, 100):
            self.assertEqual(infrast_params({"mood": value})["threshold"], value / 100)
            self.assertEqual(infrast_params({"threshold": value / 100})["threshold"], value / 100)
        self.assertEqual(infrast_params({"mood": 1, "threshold": 1})["threshold"], 0.01)
        self.assertEqual(infrast_params({"threshold": 1})["threshold"], 1.0)
        self.assertEqual(infrast_params({"threshold": 45})["threshold"], 0.45)

    def test_drone_labels_and_protocol_names(self):
        choices = {"不使用无人机": "_NotUse", "贸易站-龙门币": "Money", "贸易站-合成玉": "SyntheticJade",
                   "制造站-经验书": "CombatRecord", "制造站-赤金": "PureGold", "制造站-源石碎片": "OriginStone",
                   "制造站-芯片组": "Chip"}
        for label, code in choices.items():
            self.assertEqual(infrast_params({"drone": label})["drones"], code)
            self.assertEqual(infrast_params({"drones": code})["drones"], code)

    def test_recovery_requires_normal_dorm_and_combo_preference_stays_with_core(self):
        raw = dict(fiammetta_recovery_enabled=True, fiammetta_targets=[" 清流 ", "", "巫恋"],
                   facilities=["宿舍"], **dict.fromkeys(COMBOS, True))
        compiled = infrast_params(raw)
        self.assertEqual(compiled["fiammetta_targets"], ["清流", "巫恋"])
        self.assertTrue(all(compiled[key] for key in COMBOS))
        for change in (dict(facilities=["制造站"]), dict(fiammetta_recovery_enabled=False), dict(mode=10000), dict(mode=20000)):
            disabled = infrast_params({**raw, **change})
            self.assertIs(disabled["fiammetta_recovery_enabled"], False)
            self.assertNotIn("fiammetta_targets", disabled)
            for key in COMBOS:
                self.assertIs(disabled[key], "mode" not in change)
        for name in ("清流", "可露希尔", "但书", "巫恋", "龙舌兰", "歌蕾蒂娅", "琴柳", "承曦格雷伊", "温蒂", "槐琥", "至简", "旅骨"):
            self.assertEqual(infrast_params({**raw, "fiammetta_targets": [name]})["fiammetta_targets"], [name])
        for values in (None, [], "清流", [None], [""], ["未知"], ["清流", " 清流"], ["龙舌兰", "但书", "巫恋", "温蒂"]):
            with self.subTest(values=values), self.assertRaises(ValueError):
                infrast_params({**raw, "fiammetta_targets": values})

    def test_plan_metadata_only_for_custom_and_inline_is_detached(self):
        # Legacy custom sample in test_mapper.py has no facilities yet.
        legacy = infrast_params(dict(mode="自定义基建配置", custom_infrast_file="plan.json", plan_index="2"))
        self.assertEqual((legacy["filename"], legacy["plan_mode"], legacy["plan_index"]), ("plan.json", "fixed", 2))
        self.assertNotIn("custom_infrast_file", legacy)
        raw = dict(mode=10000, filename="", custom_infrast_file="old.json", inline_plan={"plans": [{"rooms": {}}]},
                   plan_mode="rotate", plan_index=1, drones="Money", facility=["Dorm", "Trade"])
        before = deepcopy(raw)
        custom = infrast_params(raw)
        self.assertEqual((custom["filename"], custom["plan_mode"], custom["plan_index"]), ("", "rotate", 1))
        self.assertEqual(custom["inline_plan"], raw["inline_plan"])
        custom["inline_plan"]["plans"].clear()
        self.assertEqual(raw, before)
        for mode in (0, 20000):
            result = infrast_params({**raw, "mode": mode})
            self.assertTrue(result.keys().isdisjoint({"filename", "custom_infrast_file", "plan_mode", "plan_index", "inline_plan"}))
            self.assertEqual(result["drones"], "Money")

    def test_invalid_plan_source_or_index_never_falls_back_to_another(self):
        for change in (dict(filename=None), dict(custom_infrast_file={}), dict(filename="plan.json", inline_plan={}),
                       dict(inline_plan=None), dict(inline_plan="{}"), dict(inline_plan=[]), dict(plan_mode="other"),
                       dict(plan_mode=[]), dict(plan_index="1.5"), dict(plan_index=True), dict(plan_index=0.0),
                       dict(plan_index=-1), dict(plan_index=2**31), dict(plan_index="1" * 100)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                infrast_params({"mode": 10000, **change})

    def test_weekly_gate_is_strict_and_never_forwarded(self):
        self.assertIsNone(infrast_weekdays({"weekly_schedule": False, "weekdays": []}))
        self.assertEqual(infrast_weekdays({"weekly_schedule": True}), list(range(7)))
        for days in ([], [0, 2, 6]):
            p = {"weekly_schedule": True, "weekdays": days}
            self.assertEqual(infrast_weekdays(p), days)
            self.assertTrue(infrast_params(p).keys().isdisjoint(p))
        for bad in ([1, 1], [7], [-1], [True], "0", [1.0], None):
            with self.assertRaises(ValueError):
                infrast_weekdays({"weekly_schedule": True, "weekdays": bad})

    def test_wrong_types_unknown_names_duplicates_and_nonfinite_values_rejected(self):
        for key in ("weekly_schedule", "enable", "stone_fragment", "replenish", "continue_training", "skip_entered",
                    "dorm_trust", "collect_credit", "clue_exchange", "send_clue", "fiammetta_recovery_enabled", *COMBOS):
            for value in ("false", 1, 0, [], None):
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    infrast_params({key: value})
        for key, values in {"mode": [False, 0.0, "1", 1, [], None], "drone": [False, "", {}, "bad"],
                            "facilities": ["Mfg", None, [None], ["Trade", "贸易站"], ["Other"]],
                            "mood": [True, "1", None, -1, 101, float("nan")],
                            "threshold": [True, "0.3", 101, -1, float("inf")]}.items():
            for value in values:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    infrast_params({key: value})
