import unittest
from copy import deepcopy

from app.progression import compile_progression, prune_growth_tasks


class ProgressionPolicyTest(unittest.TestCase):
    def test_cleanup_flag_stays_local_and_never_coerces_old_values(self):
        params = {"plans": [{"name": "甲", "skill_level": 5}]}
        for enabled in (True, False):
            self.assertEqual(compile_progression(dict(params, remove_finished=enabled)), compile_progression(params))
        for flag in (0, 1, "true", None):
            with self.assertRaises(ValueError):
                compile_progression(dict(params, remove_finished=flag))

    def test_cleanup_requires_matching_task_and_plan_and_preserves_other_slots(self):
        plans = [dict(name=" 甲 ", role="Caster", elite=2, skill_level=7, skill_mastery=[1, 0, 3]),
                 dict(name="甲", role="Warrior", elite=1)]
        params = dict(plans=plans, remove_finished=True)
        receipt = dict(plans=compile_progression(params)["plans"], cleared=[(0, "elite"), (0, "0")])
        task = dict(id="t", type="OperProgress", params=params)
        for tasks in ([task, task], [dict(task, enabled=False)], [dict(task, id="other")],
                      [dict(task, params=dict(params, plans=plans[::-1]))],
                      [dict(task, params=dict(params, remove_finished=False))]):
            before = deepcopy(tasks)
            self.assertEqual(prune_growth_tasks(tasks, {"t": receipt}), (0, 0))
            self.assertEqual(tasks, before)
        self.assertEqual(prune_growth_tasks([task], {"t": receipt}), (2, 0))
        self.assertEqual(params["plans"], [dict(name=" 甲 ", role="Caster", skill_level=7, skill_mastery=[0, 0, 3]),
                                           dict(name="甲", role="Warrior", elite=1)])

    def test_wpf_omission_and_legacy_zeros_preserve_order_and_input(self):
        params = {"enable": False, "plans": [
            {"name": " 甲 ", "role": "", "elite": 1, "skill_mastery": [0, 0, 0]},
            {"name": "乙", "role": "Medic", "skill_level": 2},
            {"name": "丙", "skill_mastery": [3, 0, 1]},
            {"name": "丁", "elite": 2, "skill_level": 7, "skill_mastery": [0, 2, 3]},
        ]}
        original = deepcopy(params)
        result = compile_progression(params)
        self.assertEqual(result, {"enable": False, "plans": [
            {"name": "甲", "elite": 1}, *original["plans"][1:],
        ]})
        result["plans"][2]["skill_mastery"][1] = 2
        self.assertEqual(params, original)
        self.assertTrue(compile_progression({"plans": params["plans"]})["enable"])

    def test_rejects_unknown_fields_invalid_types_and_no_op_rows(self):
        valid = {"name": "甲", "elite": 2}
        for params in (None, [], {}, {"plans": None}, {"plans": {}}, {"plans": []},
                       {"plans": [valid], "enable": 1}, {"plans": [valid], "enable": None},
                       {"plans": [valid], "other": True}):
            with self.subTest(params=params), self.assertRaises(ValueError):
                compile_progression(params)
        for bad in (None, [], {}, {"name": "甲"}, {"name": "甲", "skill_mastery": [0, 0, 0]},
                    {**valid, "show_role": True}, {**valid, "level": 30}):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "第 2 行"):
                compile_progression({"plans": [valid, bad]})
        for key, cases in {
            "name": [None, "", "  ", "a\x00b", 1, []],
            "role": [False, None, {}, [], "Drone", "Unknown", "caster"],
            "elite": [None, True, 1.0, "2", 0, 3],
            "skill_level": [None, False, 2.0, "7", 1, 8],
            "skill_mastery": [None, 2, "000", [0], [0] * 4, [0, 1, -1], [4, 0, 1],
                              [False, 0, 0], [0, 1.0, 0], [None, 0, 0], [0, 0, "3"]],
        }.items():
            for value in cases:
                with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, "第 1 行"):
                    compile_progression({"plans": [{**valid, key: value}]})

    def test_duplicate_protection_handles_inferred_roles_in_either_order(self):
        auto = {"name": "甲", "elite": 1}
        caster = {"name": " 甲", "role": "Caster", "skill_level": 4}
        medic = {**auto, "role": "Medic"}
        for rows in ([auto, auto], [auto, caster], [caster, auto], [caster, medic, caster]):
            with self.subTest(rows=rows), self.assertRaisesRegex(ValueError, "重复"):
                compile_progression({"plans": rows})
        self.assertEqual([p["role"] for p in compile_progression({"plans": [caster, medic]})["plans"]],
                         ["Caster", "Medic"])

    def test_catalog_optional_but_when_present_checks_role_and_name(self):
        catalog = [{"name": "甲", "role": role} for role in ("Caster", "Warrior")]
        catalog += [{"name": "乙", "role": "Tank"}] * 2
        for row in ({"name": "甲"}, {"name": "甲", "role": "Medic"}, {"name": "丙"}):
            with self.subTest(row=row), self.assertRaises(ValueError):
                compile_progression({"plans": [{**row, "elite": 2}]}, catalog)
        params = {"plans": [{"name": "甲", "role": "Warrior", "elite": 2}, {"name": "乙", "skill_level": 4}]}
        for operators in (catalog, [], None):
            self.assertEqual(compile_progression(params, operators)["plans"], params["plans"])
