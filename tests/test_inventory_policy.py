"""No adapter, resource tree or real ledger required."""
import copy
import unittest

from app.inventory import (
    CORE_UNLIMITED_TIMES, inventory_paused, inventory_plan, inventory_recheck, normalize_inventory_params,
    stock_with_dual_chips,
)
from app.inventory_presets import inventory_presets


def target(key="30011", goal=10, stage="1-7", **fields):
    return dict(item_id=key, quantity=goal, stage=stage, **fields)


class InventoryPolicyTests(unittest.TestCase):
    def test_recheck_limits_to_eligible_prior_skips_in_new_progress_order(self):
        params = dict(targets=[target(), target("30012"), target("30013", stage="CE-6"),
                               target("30014"), target("30015"), target("30016"), target("30017")],
                      only_first=True, sort_by_progress=True, skip_during_activity=True)
        context = dict(known_stages={"CE-6", "1-7"}, open_stages={"1-7"})
        previous = {0: 11, 1: 10, 2: 20, 3: 10, 4: 10, 6: 9}
        current = dict(zip(("30011", "30012", "30013", "30014", "30016", "30017"), (6, 3, 0, 12, 0, 0)))
        before = copy.deepcopy((params, previous, current))
        note, = inventory_recheck(params, previous, current, context)
        self.assertIn("#2 30012", note)
        self.assertIn("3/10，还差 7", note)
        self.assertEqual(inventory_recheck(params, previous, current, dict(context, activity_open=True)), [])
        notes = inventory_recheck(dict(params, only_first=False), previous, current, context)
        self.assertEqual(len(notes), 2)
        self.assertEqual(notes[0], note)
        self.assertIn("#1 30011", notes[1])
        self.assertEqual((params, previous, current), before)

    def test_recheck_requires_confirmed_dual_chip_inputs(self):
        params = dict(targets=[target("3212")], count_dual_chips=True)
        context = dict(items={"3213": {"formula": {"3212": 2, "32001": 1}}})
        for items in (None, {}, {"3212": 3}, {"3212": 3, "3213": 4}):
            self.assertEqual(inventory_recheck(params, {0: 11}, items, context), [])
        note, = inventory_recheck(params, {0: 11}, {"3212": 3, "3213": 2}, context)
        self.assertIn("7/10（原有 3 + 折算 4），还差 3", note)

    def test_desktop_presets_are_ordered_and_use_no_recovery_by_default(self):
        presets = inventory_presets()
        self.assertEqual([p["label"] for p in presets], ["芯片", "芯片组", "龙门币", "采购凭证", "技巧概要·卷3"])
        targets = [target for p in presets for target in p["targets"]]
        rows = normalize_inventory_params({"targets": targets})["targets"]
        self.assertEqual(len(rows), 19)
        for level, goal in ((1, 20), (2, 32)):
            chips = rows[(level - 1) * 8:level * 8]
            self.assertEqual([row["stage"] for row in chips], [f"PR-{letter}-{level}" for letter in "AABBCCDD"])
            self.assertEqual([row["item_id"] for row in chips], [f"32{digit}{level}" for digit in "63541728"])
            self.assertTrue(all(row["quantity"] == goal for row in chips))
        self.assertEqual([(r["stage"], r["item_id"], r["quantity"]) for r in rows[16:]],
                         [("CE-6", "4001", 5000000), ("AP-5", "4006", 8000), ("CA-5", "3303", 400)])
        self.assertFalse(any(r["use_stone"] or r["use_medicine"] for r in rows))
        self.assertEqual(inventory_plan({"targets": [targets[16]]}, {"4001": 100}, {})[0]["deficit"], 4999900)
        for item, quantity in (("4001", 5000001), ("4006", 1000000)):
            with self.assertRaises(ValueError):
                normalize_inventory_params({"targets": [target(item, quantity)]})

    def test_legacy_defaults_and_stage_normalization(self):
        original = {"targets": [target(30011, stage=" CE ")], "enable": True}
        result = normalize_inventory_params(original, normalize_stage=lambda value: {"CE": "CE-6"}[value])
        self.assertEqual(original["targets"], [target(30011, stage=" CE ")])
        self.assertEqual(result["targets"], [target(stage="CE-6", medicine=0, stone=0, use_medicine=False, use_stone=False)])
        self.assertTrue(result["update_depot"])
        self.assertFalse(result["use_stone"])
        self.assertEqual(result["max_times"], CORE_UNLIMITED_TIMES)
        self.assertEqual(normalize_inventory_params(result), result)

    def test_malformed_plans_and_duplicate_materials(self):
        for rows in [None, {}, [], [1], [target(), target(30011, stage="R8-11")], [target(), target(" 30011 ")],
                     [target(str(i + 1)) for i in range(101)]]:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                normalize_inventory_params(dict(targets=rows))
        for item in [None, True, 1.2, "0", "04004", "-1", "4004", "１２３", "1" * 17, [123]]:
            with self.subTest(item=item), self.assertRaises(ValueError):
                normalize_inventory_params(dict(targets=[target(item)]))
        for stage in [None, False, [], " ", "CurrentStage", "currentstage", "当前", "上次", "当前/上次",
                      "1-7\n", "1-7;CE-6", "1-7，CE-6", "SSReopen-AB"]:
            with self.subTest(stage=stage), self.assertRaises(ValueError):
                normalize_inventory_params(dict(targets=[target(stage=stage)]))
        with self.assertRaises(ValueError):
            normalize_inventory_params(dict(targets=[target()]), normalize_stage=lambda _: "")

    def test_never_coerce_costs_flags_or_invalid_limit_to_unlimited(self):
        for key, upper in (("quantity", 999999), ("medicine", 999), ("stone", 999), ("max_times", CORE_UNLIMITED_TIMES)):
            for value in [None, True, False, -1, 1.0, "1", "", upper + 1] + ([0] if key in ("quantity", "max_times") else []):
                p = dict(targets=[target()])
                (p if key == "max_times" else p["targets"][0])[key] = value
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    normalize_inventory_params(p)
        params = normalize_inventory_params(dict(targets=[target()]))
        for group in [params, params["targets"][0]]:
            for key in [k for k, v in group.items() if type(v) is bool]:
                original = group[key]
                for value in [1, 0, "true", "false", None]:
                    group[key] = value
                    with self.subTest(flag=key, value=value), self.assertRaises(ValueError):
                        normalize_inventory_params(params)
                group[key] = original

    def test_stable_progress_order_excludes_closed_met_unknown_and_paused(self):
        rows = [target(), target("30012", 20), target("30013", 100), target("30014", stage="CE-6"),
                target("30015"), target("30016"), target("30017", stage="S3-2")]
        p = dict(targets=rows, sort_by_progress=True)
        counts = {"30011": 5, "30012": 10, "30013": 25, "30014": 0, "30015": 11, "30017": 0}
        context = dict(known_stages={"CE-6", "1-7"}, open_stages={"1-7"})
        before = copy.deepcopy((p, counts, context))
        plan = inventory_plan(p, counts, context)
        self.assertEqual([r["index"] for r in plan], list(range(7)))
        self.assertEqual([r["priority"] for r in plan], [3, 4, 2, None, None, None, 1])
        self.assertEqual([r["status"] for r in plan], ["run", "run", "run", "closed", "met", "unknown", "run"])
        self.assertEqual([r["deficit"] for r in plan], [5, 10, 75, 10, 0, None, 10])
        self.assertEqual(before, (p, counts, context))
        first = inventory_plan(dict(p, only_first=True), counts, context)
        self.assertEqual([r["status"] for r in first], ["deferred"] * 3 + ["closed", "met", "unknown", "run"])
        self.assertEqual(inventory_plan(dict(p, sort_by_progress=False), counts, context)[0]["priority"], 1)
        for key, active in [("skip_during_activity", "activity_open"), ("skip_during_resource_collection", "resource_open")]:
            paused = dict(p, **{key: True})
            current = dict(context, **{active: True})
            self.assertTrue(inventory_paused(paused, current))
            self.assertFalse(inventory_paused(p, current))
            self.assertTrue(all(r["status"] == "skipped" and r["priority"] is None for r in inventory_plan(paused, counts, current)))

    def test_independent_expiring_and_double_gated_budgets(self):
        for master in [True, False]:
            for local in [True, False]:
                p = dict(use_stone=master, use_medicine=not master, use_expiring_medicine=True,
                         targets=[target(medicine=1, stone=2, use_stone=local, use_medicine=local)])
                row, = inventory_plan(p, {"30011": 0}, {})
                self.assertEqual(row["stone"], 2 if master and local else 0)
                self.assertEqual(row["medicine"], 1 if not master and local else 0)
                self.assertEqual(row["medicine_expire_days"], 2)

    def test_activity_expiry_uses_only_calendar_and_explicit_switches(self):
        base = dict(targets=[target()], medicine_expire_days=999)
        self.assertNotIn("medicine_expire_days", normalize_inventory_params(base))
        self.assertFalse(normalize_inventory_params(base)["use_activity_expire"])
        with self.assertRaises(ValueError):
            normalize_inventory_params(dict(base, use_activity_expire="false"))
        for fixed, activity, days, expected in [
            (False, False, 5, 0), (True, False, 5, 2), (False, True, 5, 5),
            (True, True, 1, 2), (True, True, 7, 7), (False, True, True, 0),
            (False, True, 8, 0), (False, True, 0, 0),
        ]:
            with self.subTest(fixed=fixed, activity=activity, days=days):
                p = dict(base, use_expiring_medicine=fixed, use_activity_expire=activity)
                row, = inventory_plan(p, {"30011": 0}, {"activity_expire_days": days})
                self.assertEqual((row["medicine_expire_days"], row["medicine"], row["stone"]), (expected, 0, 0))

    def test_missing_invalid_or_unconfirmed_is_not_zero(self):
        for items in [None, {}, *({"30011": value} for value in [False, -1, "0", 0.0, None, 2**31])]:
            with self.subTest(items=items):
                row, = inventory_plan(dict(targets=[target()]), items, {})
                self.assertEqual((row["current"], row["deficit"], row["priority"]), (None, None, None))
                with self.assertRaises(RuntimeError):
                    stock_with_dual_chips("30011", items, {}, False)

    def test_conversion_needs_raw_product_and_valid_recipe(self):
        p = dict(targets=[target("3212")], count_dual_chips=True)
        items = {"3212": 3, "3213": 4}
        definitions = {"3213": {"formula": {"3212": 2, "32001": 1}}, "other": {"formula": {"3212": 9}}}
        row, = inventory_plan(p, items, dict(items=definitions))
        self.assertEqual((row["raw"], row["current"], row["status"]), (3, 11, "met"))
        for missing in [{"3212": 3}, {"3213": 4}]:
            self.assertIsNone(inventory_plan(p, missing, dict(items=definitions))[0]["current"])
        for ratio in [None, True, -2, 0, "2"]:
            definitions["3213"]["formula"]["3212"] = ratio
            self.assertIsNone(inventory_plan(p, items, dict(items=definitions))[0]["current"])
        self.assertIsNone(inventory_plan(p, items, {})[0]["current"])
        self.assertEqual(items, {"3212": 3, "3213": 4})
