"""Stored JSON only. No web stack, profiles on disk, or game resources."""
from __future__ import annotations

from copy import deepcopy
import json
import unittest
from unittest.mock import patch
from uuid import UUID

from app.task_copy import CopyError, insert_copy, review_copy


SECRET = "private-value"


def profile(name, *rows):
    return {"name": name, "tasks": list(rows)}


def row(key, kind="Fight", **fields):
    return {"id": key, "type": kind, **fields}


class TaskCopyTest(unittest.TestCase):
    def rejected(self, source, target, key):
        before = deepcopy((source, target))
        for fn, args in ((review_copy, ()), (insert_copy, (0,))):
            with self.assertRaises(CopyError) as caught:
                fn(source, target, key, *args)
            self.assertNotIn(SECRET, str(caught.exception))
            self.assertRegex(str(caught.exception), "[一-龥]")
            self.assertEqual((source, target), before)

    def test_review_is_a_display_projection_and_does_not_allocate_ids(self):
        source = profile("source", row(SECRET, name="作战", params={"stage": SECRET, "stone": 12345},
                                       strategy={"plan": SECRET}, extension=SECRET))
        source.update(description=SECRET, adb={"address": SECRET, "adb_path": SECRET})
        target = profile("target", row("id-" + SECRET, "StartUp", params={"account": SECRET}),
                         row(SECRET, name="作战", enabled=False), row("third", "Mall", name="作战 (2)"))
        target.update(adb={"client_type": "YoStarJP"}, hidden_builtins=[SECRET])
        before = deepcopy((source, target))
        with patch("app.task_copy.uuid4", side_effect=AssertionError):
            review = review_copy(source, target, SECRET)
        self.assertEqual(set(review), {"name", "type", "rows", "warnings"})
        self.assertEqual((review["name"], review["type"]), ("作战 (3)", "Fight"))
        self.assertEqual(review["rows"], [{"name": "StartUp", "type": "StartUp"},
                                          {"name": "作战", "type": "Fight"}, {"name": "作战 (2)", "type": "Mall"}])
        warnings = "".join(review["warnings"])
        for word in ("停用", "策略", "轮班记录", "跨区服", "理智药", "源石", "高风险", "远控", "唯一定位"):
            self.assertIn(word, warnings)
        for value in (SECRET, "12345", "YoStarJP", "params", "strategy"):
            self.assertNotIn(value, json.dumps(review))
        review["rows"][0]["name"] = "修改预览"
        self.assertEqual((source, target), before)
        self.assertEqual(insert_copy(source, target, SECRET, 1)["tasks"][1]["name"], review["name"])

    def test_deep_copy_changes_only_one_row_and_keeps_legacy_fields(self):
        task = row("duty", "Infrast", name="换班", enabled=True, params={"filename": SECRET, "mode": 10000},
                   strategy={"days": [1, 2]}, extension={"old": [None]})
        source = profile("source", task, row("ignored", "StartUp", params={"account": SECRET}))
        target = profile("target", row("duty", "Award", params={"old": ["x"]}), row("end", "CloseDown"))
        target.update(adb={"address": "original"}, hidden_builtins=["fight", "startup"], old={"v": None})
        before = deepcopy((source, target))
        self.assertIn("起始班次", "".join(review_copy(source, target, "duty")["warnings"]))
        result = insert_copy(source, target, "duty", 1)
        copied = result["tasks"].pop(1)
        self.assertEqual(result, target)
        self.assertRegex(copied["id"], r"^copy-[0-9a-f]{32}$")
        self.assertEqual(copied, dict(task, id=copied["id"], enabled=False))
        self.assertIs(copied["enabled"], False)
        copied["strategy"]["days"].append(4)
        copied["extension"]["old"].clear()
        copied["params"].clear()
        result["tasks"][0]["params"]["old"].clear()
        result["adb"].clear()
        result["hidden_builtins"].clear()
        self.assertEqual((source, target), before)

    def test_missing_defaults_no_builtin_completion_and_fresh_ids(self):
        source, target = profile("s", row("r", "Recruit")), {"name": "t"}
        self.assertEqual(review_copy(source, target, "r")["rows"], [])
        first = insert_copy(source, target, "r", 0)
        copied = first["tasks"][0]
        self.assertEqual(first, profile("t", row(copied["id"], "Recruit", name="Recruit", enabled=False)))
        self.assertEqual(target, {"name": "t"})
        again = insert_copy(source, first, "r", 0)
        self.assertNotEqual(again["tasks"][0]["id"], copied["id"])
        self.assertEqual(again["tasks"][0]["name"], "Recruit (2)")
        self.assertEqual(again["tasks"][1], copied)
        self.rejected(target, source, "fight")

    def test_names_use_first_available_suffix_and_blank_fallback(self):
        source = profile("s", row("a", name="    ", enabled=False))
        target = profile("t", row("b"), row("c", name="Fight (3)"))
        result = insert_copy(source, target, "a", 2)
        self.assertEqual(result["tasks"][-1]["name"], "Fight (2)")
        self.assertIs(result["tasks"][-1]["enabled"], False)

    def test_sensitive_custom_and_copilot_settings_are_kept_but_not_previewed(self):
        for kind, params, warning in (("Custom", {"task_names": [SECRET]}, "票据"),
                                      ("Copilot", {"filename": SECRET}, "作业文件")):
            source, target = profile("s", row("task", kind, params=params)), profile("t")
            review = review_copy(source, target, "task")
            self.assertNotIn(SECRET, json.dumps(review))
            self.assertIn(warning, "".join(review["warnings"]))
            copied = insert_copy(source, target, "task", 0)["tasks"][0]
            self.assertEqual(copied["params"], params)
            self.assertIs(copied["enabled"], False)

    def test_reject_same_profile_missing_or_privileged_task(self):
        source = profile("s", row(SECRET))
        self.rejected(source, source, SECRET)
        self.rejected(source, profile("S"), SECRET)
        self.rejected(source, profile("t"), "missing-" + SECRET)
        for kind in ("StartUp", "CloseDown"):
            task = row(SECRET, kind, enabled=False, params={"account": SECRET, "startup_retry_command_a": SECRET})
            self.rejected(profile("s", task), profile("t"), SECRET)

    def test_indices_are_strict_and_after_all_wakeups_even_disabled(self):
        source = profile("s", row("a"))
        target = profile("t", row("first", "StartUp"), row("middle"), row("last", "StartUp", enabled=False))
        before = deepcopy(target)
        for bad in (-1, 0, 1, 2, 4, "3", 3.0, None):
            with self.subTest(position=bad), self.assertRaises(CopyError):
                insert_copy(source, target, "a", bad)
        for bad in (False, True):
            with self.assertRaises(CopyError):
                insert_copy(source, profile("t", row("first")), "a", bad)
        self.assertEqual(insert_copy(source, target, "a", 3)["tasks"][:3], before["tasks"])
        self.assertEqual(target, before)

    def test_limit_is_128_stored_rows_not_32(self):
        source = profile("s", *(row(str(i)) for i in range(64)))
        target = profile("t", *(row(str(i)) for i in range(127)))
        self.assertEqual(len(review_copy(source, target, "63")["rows"]), 127)
        full = insert_copy(source, target, "63", 127)
        self.assertEqual(len(full["tasks"]), 128)
        self.assertEqual(full["tasks"][:-1], target["tasks"])
        self.rejected(source, full, "63")

    def test_reject_blank_or_conflicting_ids_in_either_queue(self):
        valid = profile("other", row("pick"))
        for clash in ([row("  ")], [row(SECRET), row(SECRET, enabled=False)],
                      [row(SECRET, "UserDataUpdate", enabled=False), row(SECRET + ":depot")],
                      [row(SECRET + ":operbox"), row(SECRET, "UserDataUpdate")],
                      [row(SECRET, "DepotMaintain"), row(SECRET + ":depot")],
                      [row(SECRET + ":fight-1", enabled=False),
                       row(SECRET, "DepotMaintain", params={"targets": [{}, {}]})]):
            with self.subTest(clash=clash):
                invalid = profile("bad", row("pick"), *clash)
                self.rejected(valid, invalid, "pick")
                self.rejected(invalid, valid, "pick")

    def test_new_id_must_not_reuse_source_or_collide_with_expanded_steps(self):
        fixed = UUID(int=1)
        key = "copy-" + fixed.hex
        with patch("app.task_copy.uuid4", return_value=fixed):
            with self.assertRaises(CopyError):
                insert_copy(profile("s", row(key)), profile("t"), key, 0)
            with self.assertRaises(CopyError):
                insert_copy(profile("s", row("pick", "UserDataUpdate")), profile("t", row(key + ":operbox")), "pick", 0)

    def test_remaining_role_depends_on_both_type_and_id(self):
        for key in ("remaining-sanity", "portable-remaining-0123456789abcdef-3"):
            source = profile("s", row(key))
            copied = insert_copy(source, profile("t"), key, 0)["tasks"][0]
            self.assertRegex(copied["id"], r"^copy-remaining-[0-9a-f]{32}$")
            self.assertNotIn("远控", "".join(review_copy(source, profile("t"), key)["warnings"]))
        for task in (row("remaining-sanity", "Recruit"), row("fight", name="剩余理智")):
            copied = insert_copy(profile("s", task), profile("t"), task["id"], 0)["tasks"][0]
            self.assertRegex(copied["id"], r"^copy-[0-9a-f]{32}$")
