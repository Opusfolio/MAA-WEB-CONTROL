import unittest
from copy import deepcopy

from app.manual_queue import ManualQueueError, ManualSourceChanged, prepare_manual


SECRET = "SENSITIVE_USER_TEXT"


def profile():
    return {
        "name": SECRET, "adb": {"address": SECRET, "client_type": "Official"},
        "tasks": [
            {"id": "wake", "type": "StartUp", "enabled": True, "params": {"account": ""}},
            {"id": "fight", "type": "Fight", "enabled": True, "name": SECRET, "strategy": {"step": [1]},
             "params": {"stage": SECRET, "times": 5, "series": 3, "has_times_limited": False,
                        "medicine": 4, "use_medicine": True, "stone": 5, "use_stone": True,
                        "use_activity_expire": True, "use_expiring_medicine": True, "medicine_expire_days": 7,
                        "medicine_expire_hours": "72h", "expiring_medicine": 99}},
            {"id": "hr", "type": "Recruit", "enabled": False,
             "params": {"expedite": True, "auto_expedited": True, "expedite_times": 10, "max_times": 4}},
            {"id": "stock", "type": "DepotMaintain", "enabled": True,
             "params": {"use_medicine": True, "use_expiring_medicine": True, "use_stone": True, "use_activity_expire": True,
                        "targets": [{"item_id": "30012", "stage": SECRET, "quantity": 50,
                                     "use_medicine": True, "medicine": 3, "use_stone": True, "stone": 1}]}},
            {"id": SECRET, "type": SECRET, "enabled": False, "params": {}},
        ],
    }


def flags(result):
    return [task["enabled"] for task in result["tasks"]]


class ManualQueueTest(unittest.TestCase):
    def setUp(self):
        self.source = profile()
        self.baseline = profile()

    def prepare(self, *edits, scope="all", anchor=None):
        result, changes = prepare_manual(self.source, self.baseline, scope, anchor, list(edits))
        self.assertNotIn(SECRET, "".join(changes))
        self.assertEqual([t["id"] for t in result["tasks"]], [t["id"] for t in self.source["tasks"]])
        return result, "\n".join(changes)

    def invalid(self, *edits, scope="all", anchor=None, expected=ManualQueueError):
        with self.assertRaises(expected) as error:
            self.prepare(*edits, scope=scope, anchor=anchor)
        self.assertNotIn(SECRET, str(error.exception))

    def test_detached_non_identity_draft_and_public_notes(self):
        self.source["tasks"][1]["params"]["stage"] = SECRET + "_DRAFT"
        saved = deepcopy(self.source)
        edits = [{"id": "fight", "enabled": False}, {"id": SECRET, "enabled": True}]
        result, notes = self.prepare(*reversed(edits))
        self.assertEqual(flags(result), [True, False, False, True, True])
        self.assertIn("整队", notes)
        self.assertLess(notes.index("第 2 项：临时跳过"), notes.index("第 5 项：临时加入"))
        self.assertEqual(result["tasks"][1]["params"]["stage"], SECRET + "_DRAFT")
        result["adb"]["address"] = "changed"
        result["tasks"][1]["strategy"]["step"].clear()
        result["tasks"][3]["params"]["targets"].clear()
        self.assertEqual(self.source, saved)
        self.assertEqual(self.baseline, profile())
        self.assertEqual(edits, [{"id": "fight", "enabled": False}, {"id": SECRET, "enabled": True}])

    def test_single_forces_selected_even_if_temporarily_skipped_and_ignores_other_rows(self):
        result, notes = self.prepare({"id": "fight", "enabled": True, "times": 33, "stone": 555},
                                     {"id": "hr", "enabled": False, "expedite_times": 0},
                                     {"id": "stock", "natural": True}, scope="single", anchor="hr")
        self.assertEqual(flags(result), [False, False, True, False, False])
        self.assertIn("仅第 3 项", notes)
        self.assertIn("临时加入", notes)
        self.assertIn("单项运行忽略临时跳过", notes)
        self.assertIn("关闭加急", notes)
        self.assertNotIn("555", notes)
        self.assertNotIn("自然理智", notes)
        for i in (1, 3):
            self.assertEqual(result["tasks"][i]["params"], self.source["tasks"][i]["params"])
        self.assertEqual(result["tasks"][2]["params"], dict(expedite=False, auto_expedited=False,
                                                            expedite_times=0, max_times=4))

    def test_from_includes_anchor_with_effective_flags_and_skips_unselected_parameters(self):
        result, notes = self.prepare({"id": "wake", "enabled": True}, {"id": "hr", "expedite_times": 42},
                                     {"id": "stock", "enabled": False, "natural": True},
                                     scope="from", anchor="fight")
        self.assertEqual(flags(result), [False, True, False, False, False])
        self.assertIn("从第 2 项开始", notes)
        self.assertIn("第 4 项：临时跳过", notes)
        self.assertNotIn("42", notes)
        self.assertNotIn("自然理智", notes)
        self.assertEqual(result["tasks"][2], self.source["tasks"][2])
        self.assertEqual(result["tasks"][3]["params"], self.source["tasks"][3]["params"])
        result, _ = self.prepare({"id": "hr", "enabled": True}, scope="from", anchor="hr")
        self.assertEqual(flags(result), [False, False, True, True, False])

    def test_invalid_scopes_anchors_and_empty_ranges(self):
        for scope, anchor in (("all", ""), ("all", "fight"), ("single", None), ("from", []),
                              ("from", SECRET + "missing"), (None, None), ([], None), ("ALL", None)):
            self.invalid(scope=scope, anchor=anchor)
        self.invalid(scope="from", anchor=SECRET)
        self.invalid({"id": "stock", "enabled": False}, scope="from", anchor="hr")
        self.source["tasks"] = self.baseline["tasks"] = []
        self.invalid()

    def test_bad_edits_rejected_even_outside_range(self):
        for bad in (None, {}, (), "", True):
            with self.assertRaises(ManualQueueError):
                prepare_manual(self.source, self.baseline, "all", None, bad)
        self.invalid({"id": "fight"}, {"id": "fight", "times": 2}, scope="single", anchor="hr")
        for bad in (None, 0, [], {}, {"id": []}, {"id": "missing"}, {"id": 1}, {"id": " "},
                    {"id": "fight", SECRET: 4}, {"id": "fight", "enabled": 1}, {"id": "fight", "natural": "yes"},
                    {"id": "stock", "stone": 0}, {"id": "stock", "times": 1}, {"id": "wake", "account": SECRET},
                    {"id": "fight", "expedite_times": 2}, {"id": "hr", "natural": False}, {"id": SECRET, "series": 1}):
            self.invalid(bad, scope="from", anchor="stock")

    def test_strict_number_types_and_endpoints(self):
        for key, low, high in (("times", 1, 9999), ("series", 0, 10), ("medicine", 0, 999),
                               ("stone", 0, 999), ("expire_days", 0, 999), ("expedite_times", 0, 999)):
            task = "hr" if key == "expedite_times" else "fight"
            for bad in (False, True, 1.0, "1", [1], {}, None, low - 1, high + 1, float("nan")):
                with self.subTest(key=key, bad=bad):
                    self.invalid({"id": task, key: bad}, scope="single", anchor="stock")
            for good in (low, high):
                result, _ = self.prepare({"id": task, key: good}, scope="single", anchor=task)
                params = next(t for t in result["tasks"] if t["enabled"])["params"]
                self.assertEqual(params["medicine_expire_days" if key == "expire_days" else key], good)

    def test_explicit_caps_clear_legacy_expiry_without_resetting_other_fields(self):
        for days in (0, 2):
            result, notes = self.prepare({"id": "fight", "expire_days": days, "stone": 0})
            params = result["tasks"][1]["params"]
            self.assertIs(params["use_stone"], False)
            self.assertEqual(params["stone"], 0)
            self.assertEqual(params["medicine"], 4)
            self.assertTrue(params["use_medicine"])
            self.assertIs(params["use_expiring_medicine"], days > 0)
            self.assertEqual(params["medicine_expire_days"], days)
            self.assertIs(params["use_activity_expire"], False)
            self.assertFalse({"medicine_expire_hours", "expiring_medicine"}.intersection(params))
            self.assertIn("临期药", notes)
        result, _ = self.prepare({"id": "fight", "medicine": 0, "stone": 3})
        params = result["tasks"][1]["params"]
        self.assertEqual((params["medicine"], params["use_medicine"], params["stone"], params["use_stone"]),
                         (0, False, 3, True))
        self.assertTrue(params["use_activity_expire"])

    def test_count_series_remainder_and_no_implicit_rounding_or_unlimited_math(self):
        result, notes = self.prepare({"id": "fight", "times": 11, "series": 4})
        params = result["tasks"][1]["params"]
        self.assertEqual((params["times"], params["series"], params["has_times_limited"]), (11, 4, True))
        self.assertIn("2 整轮，余 3 次", notes)
        for edit in ({"series": 4}, {"times": 3}, {"times": 5, "series": 1}):
            self.assertNotIn("整轮", self.prepare({"id": "fight", **edit})[1])
        for count in (99999, 2147483647):
            self.source["tasks"][1]["params"].update(times=count, has_times_limited=True)
            self.assertNotIn("整轮", self.prepare({"id": "fight", "series": 2})[1])

    def test_auto_is_explicit_and_only_replaces_series(self):
        params = self.source["tasks"][1]["params"]
        del params["has_times_limited"]
        params["series"] = -1
        before = deepcopy(params)
        self.assertNotIn("整轮", self.prepare()[1])
        result, notes = self.prepare({"id": "fight", "series": 0})
        self.assertEqual(result["tasks"][1]["params"], dict(before, series=0))
        self.assertEqual(params, before)
        self.assertIn("自动倍率", notes)
        self.assertNotIn("0 倍代理", notes)
        self.assertNotIn("整轮", notes)
        result, notes = self.prepare({"id": "fight", "series": 10})
        self.assertEqual(result["tasks"][1]["params"], dict(before, series=10))
        self.assertIn("0 整轮，余 5 次", notes)

    def test_reopen_candidates_never_promise_an_ordinary_limit(self):
        p = self.source["tasks"][1]["params"]
        p["has_times_limited"] = True
        p["stage"] = " SSReopen-IC "
        self.assertNotIn("整轮", self.prepare()[1])
        p.update(stage="1-7", stage_plan=["1-7", "SSReopen-XX"])
        self.assertNotIn("整轮", self.prepare()[1])
        p["use_alternate_stage"] = False
        self.assertIn("1 整轮，余 2 次", self.prepare()[1])
        p.update(weekly_schedule=True, weekly_plan={"0": ["1-7", "SSReopen-IC"]})
        self.assertNotIn("整轮", self.prepare()[1])

    def test_natural_clears_both_levels_and_disallows_conflicting_resource_edits(self):
        for key in ("medicine", "stone", "expire_days"):
            self.invalid({"id": "fight", "natural": True, key: 0})
        result, notes = self.prepare({"id": "fight", "natural": True, "times": 9, "series": 3},
                                     {"id": "stock", "natural": True})
        self.assertEqual(notes.count("仅用自然理智"), 2)
        fight, stock = [result["tasks"][i]["params"] for i in (1, 3)]
        for params in (fight, stock, stock["targets"][0]):
            for field in ("medicine", "stone"):
                self.assertEqual(params[field], 0)
                self.assertIs(params[f"use_{field}"], False)
        for params in (fight, stock):
            self.assertFalse(params["use_expiring_medicine"] or params["use_activity_expire"])
            self.assertEqual(params["medicine_expire_days"], 0)
        self.assertEqual(fight["times"], 9)
        self.assertEqual(stock["targets"][0]["quantity"], 50)
        self.assertEqual(self.source, profile())
        self.source["tasks"][3]["params"]["targets"] = [SECRET]
        self.invalid({"id": "stock", "natural": True})

    def test_recruit_overrides_both_switches_not_hiring_count(self):
        self.source["tasks"][2]["params"].update(auto_expedited=False, expedite=False)
        result, notes = self.prepare({"id": "hr", "expedite_times": 1, "enabled": True})
        self.assertEqual(result["tasks"][2]["params"],
                         dict(expedite=True, auto_expedited=True, expedite_times=1, max_times=4))
        self.assertIn("不保证耗券上限", notes)

    def test_source_and_baseline_must_both_be_valid_before_selection(self):
        for target in (self.source, self.baseline):
            target["tasks"].append(deepcopy(target["tasks"][-1]))
            self.invalid(scope="single", anchor="wake")
            target["tasks"].pop()
            for value in (float("nan"), float("inf"), {1: SECRET}, (1,), "\ud800"):
                target["tasks"][-1]["params"][SECRET] = value
                self.invalid(scope="single", anchor="wake")
            target["tasks"][-1]["params"].clear()

    def test_identity_check_precedes_even_a_skip_or_invalid_override(self):
        for patch in ({"account_name": SECRET}, {"client_type": "Bilibili"}, {"start_game_enabled": False},
                      {"enable": False}, {"switch_account": True}):
            self.source = profile()
            self.source["tasks"][0]["params"].update(patch)
            self.invalid({"id": "wake", "enabled": False}, scope="from", anchor="fight", expected=ManualSourceChanged)
        self.source = profile()
        self.source["tasks"][0]["enabled"] = False
        self.invalid({"id": "wake", "enabled": True}, expected=ManualSourceChanged)
        for patch in ({"name": "other"}, {"adb": {"address": SECRET + "new"}}):
            self.source = {**profile(), **patch}
            self.invalid({"id": "unknown"}, expected=ManualSourceChanged)

    def test_account_switch_must_be_effective_first_and_unambiguous(self):
        for field in ("account", "account_name"):
            self.source = profile()
            self.source["tasks"][0]["params"][field] = SECRET
            self.baseline = deepcopy(self.source)
            self.prepare()
            self.prepare(scope="single", anchor="wake")
            self.invalid({"id": "wake", "enabled": False})
            self.invalid(scope="single", anchor="fight")
            self.invalid(scope="from", anchor="fight")
            self.source["tasks"][0]["params"]["enable"] = False
            self.baseline = deepcopy(self.source)
            self.invalid(scope="single", anchor="wake")
        self.source["tasks"][0]["params"]["enable"] = True
        self.source["tasks"].reverse()
        self.baseline = deepcopy(self.source)
        self.invalid()
        self.source["tasks"].insert(0, {"type": "StartUp", "id": "other", "enabled": False})
        self.baseline = deepcopy(self.source)
        self.invalid(scope="single", anchor="wake")

    def test_disabled_account_requires_explicit_selection_and_an_effective_target(self):
        wake = self.source["tasks"][0]
        wake["enabled"] = False
        wake["params"].update(account_name=SECRET, switch_account=True)
        self.baseline = deepcopy(self.source)
        self.invalid()
        self.prepare({"id": "wake", "enabled": True})
        self.prepare(scope="single", anchor="wake")
        self.source["tasks"].append({"id": "again", "type": "StartUp"})
        self.baseline = deepcopy(self.source)
        self.invalid({"id": "wake", "enabled": True})
        self.prepare({"id": "wake", "enabled": True}, {"id": "again", "enabled": False})
        for account in (None, 12, " ", ""):
            wake["params"]["account_name"] = account
            self.baseline = deepcopy(self.source)
            self.invalid(scope="single", anchor="wake")

    def test_shared_dicts_and_omitted_model_defaults(self):
        params = {"stone": 3}
        data = {"name": SECRET, "tasks": [{"type": "Fight", "id": key, "params": params} for key in ("a", "b")]}
        self.source = self.baseline = data
        result, _ = self.prepare({"id": "a", "stone": 0})
        self.assertEqual(flags(result), [True, True])
        self.assertEqual(result["tasks"][1]["params"], {"stone": 3})
        self.assertEqual(params, {"stone": 3})
