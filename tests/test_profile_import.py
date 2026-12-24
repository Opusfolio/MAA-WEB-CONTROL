"""Offline checks for the real projection, catalog, collision and review rules."""
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

from app.backup import BackupError, create_backup
from app.profile_import import ImportChanged, check_new_target, stage_import
from app.profile_metadata import display_label, profile_key, remaining_sanity
from app.schedule_snapshots import snapshot_changes, snapshot_identity_changed
from app.storage import ProfileConflict, ProfileStore


class ImportTest(unittest.TestCase):
    source = json.dumps({"name": "sensitive-id", "display_name": "sensitive-label",
                         "adb": {"address": "sensitive-device"}, "tasks": [
        {"id": "daily", "type": "Fight", "enabled": True, "params": {"stage": "1-7", "times": 3}},
        {"id": "remaining-sanity", "type": "Fight", "enabled": True},
        {"id": "sensitive-task", "type": "Award", "name": "sensitive-name", "params": {"free_gacha": True}},
    ]})

    def stage(self, document=None, name="demo", title="早班", builtins=("fight", "award")):
        return stage_import(document or self.source, name, title, builtins=list(builtins))

    def test_review_does_not_disclose_or_store_original_identifiers(self):
        plan = self.stage()
        self.assertNotIn("sensitive", json.dumps([plan.profile, plan.summary]))
        self.assertNotIn("adb", plan.profile)
        self.assertEqual(plan.summary["display_name"], "早班")
        self.assertEqual(plan.profile["hidden_builtins"], ["fight", "award"])
        self.assertEqual([t["type"] for t in plan.profile["tasks"]], ["Fight", "Fight", "Award"])
        self.assertEqual([row["fields"] for row in plan.summary["rows"]],
                         [len(t["params"]) for t in plan.summary["document"]["tasks"]])
        self.assertTrue(all(t["enabled"] is False for t in plan.profile["tasks"]))
        self.assertEqual([remaining_sanity(t["id"]) for t in plan.profile["tasks"]], [False, True, False])
        self.assertTrue(remaining_sanity("remaining-sanity"))
        self.assertFalse(remaining_sanity("portable-remaining-my-fight"))

    def test_reconfirm_on_any_change_even_omitted_private_data(self):
        review = self.stage().summary["plan_id"]
        self.assertRegex(review, "^[a-f0-9]{64}$")
        self.stage().verify(review)
        for other in (self.stage(name="demo2"), self.stage(title="晚班"), self.stage(title="早班 "),
                      self.stage(builtins=["extra"]), self.stage(self.source.replace("sensitive-device", "unrelated")),
                      self.stage(self.source.replace("1-7", "1-6"))):
            with self.assertRaises(ImportChanged):
                other.verify(review)

    def test_missing_pinned_or_following_source_and_remote_binding_cannot_be_revived(self):
        check_new_target("d", existing=["d-old"], scheduled=[""], remote="remote")
        for key in ("d", "D"):
            with self.assertRaises(ProfileConflict):
                check_new_target(key, existing=["d"], scheduled=["d"])
            with self.assertRaises(ImportChanged):
                check_new_target(key, existing=[], scheduled=["other", "d"])
            with self.assertRaises(ImportChanged):
                check_new_target(key, existing=[], scheduled=[], remote="d")

    def test_invalid_keys_for_new_files_and_ambiguous_labels(self):
        for key in (None, "", " 中文", "./test", "a/b", "...", "a\\b", "C:demo", "*.new", "a\n", "a" * 251,
                    "nul", "con.v1", "AUX", "lpt9", "prn.backup", "com2.demo", "COM¹.日常", "LPT²",
                    "中 文", "中文 ", "中\x00文", "中\u202e文", "中\ud800", "中\u2028文", "中\u2029文",
                    "中" * 83 + "12", "𠮷" * 63, *("中" + c + "文" for c in '<>:"/\\|?*')):
            with self.subTest(key=key), self.assertRaises(ValueError):
                profile_key(key)
        for key in (".old", "_123-v0.5", "a" * 250, "auxiliary", "__proto__", "官服.É_β-٢", "中" * 83 + "1", "𠮷" * 62 + "12"):
            self.assertEqual(profile_key(key), key)
        self.assertEqual(profile_key("aux", legacy_posix=True), "aux")
        with self.assertRaises(ValueError):
            profile_key("../aux", legacy_posix=True)
        self.assertEqual(display_label("  官服 1 · 收菜  "), "官服 1 · 收菜")
        self.assertEqual(display_label(" "), "")
        self.assertEqual(display_label("新" * 48), "新" * 48)
        for title in (None, 5, "x" * 49, "换\n行", "a\x00b", "x\u202ey", "\ud800", "x\u2028y", "\u200d"):
            with self.subTest(title=title), self.assertRaises(ValueError):
                display_label(title)

    def test_display_only_changes_are_not_an_identity_change_or_disclosed_in_diffs(self):
        base = {"name": "daily", "tasks": []}
        self.assertEqual(snapshot_changes(base, dict(base, display_name="")), [])
        labeled = dict(base, display_name="private")
        self.assertFalse(snapshot_identity_changed(base, labeled))
        notes = snapshot_changes(base, labeled)
        self.assertEqual(len(notes), 1)
        self.assertIn("显示名", notes[0])
        self.assertNotIn("private", notes[0])
        with self.assertRaises(ValueError):
            snapshot_changes(base, dict(base, display_name=42))


class Draft:
    def __init__(self, name):
        self.name = name

    def model_dump(self, **kwargs):
        return {"name": self.name, "display_name": "收菜", "description": "private-note", "tasks": []}


class ProfileCatalogTest(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = ProfileStore(self.base / "data" / "profiles")

    def test_catalog_lists_old_broken_and_duplicate_titles_without_exposing_any_config(self):
        for name in ["first", "second", "__proto__"]:
            self.store.save_versioned(Draft(name), expected=None)
        for name, body in (("broken", "{"), ("old", '{"name":"old"}'),
                           ("wrong", '{"name":"first","display_name":"wrong-id"}'),
                           ("bad", '{"name":"bad","display_name":4}')):
            (self.store.root / f"{name}.json").write_text(body, encoding="utf-8")
        result = self.store.catalog()
        self.assertEqual(result["profiles"], sorted(["first", "second", "__proto__", "broken", "old", "wrong", "bad"]))
        self.assertEqual(result["display_names"], {"first": "收菜", "second": "收菜", "__proto__": "收菜"})
        self.assertNotIn("private-note", str(result))

    def test_restart_seeds_only_unbound_default_keys(self):
        defaults = [Draft(name) for name in ("one", "two", "three")]
        self.assertEqual(self.store.ensure_defaults(defaults, reserved=("One", "", "two")), ["three"])
        self.assertEqual(self.store.list_names(), ["three"])
        restarted = ProfileStore(self.store.root)
        self.assertEqual(restarted.ensure_defaults(defaults, reserved=("one", "TWO")), [])
        self.assertEqual(restarted.list_names(), ["three"])

    def test_case_collisions_still_fail_under_lock_after_both_previews(self):
        barrier = Barrier(2)

        def submit(name):
            check_new_target(name, existing=self.store.list_names(), scheduled=[])
            barrier.wait(timeout=5)
            try:
                self.store.save_versioned(Draft(name), expected=None)
                return name
            except ProfileConflict:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(submit, ("daily", "DAILY")))
        self.assertEqual(results.count(None), 1)
        self.assertEqual(self.store.list_names(), [name for name in results if name])

    def test_backup_refuses_unsafe_title_even_without_application_dependencies(self):
        target = self.store.root / "daily.json"
        target.write_text('{"name":"daily","display_name":"invisible\\u202ename"}', encoding="utf-8")
        with self.assertRaises(BackupError):
            create_backup(self.store.root.parent, self.base / "invalid.zip")
        self.assertFalse((self.base / "invalid.zip").exists())
