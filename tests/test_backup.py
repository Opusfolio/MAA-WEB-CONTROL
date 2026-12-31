import hashlib
import io
import json
import os
import stat
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from app.backup import BackupError, create_backup, main, restore_backup, verify_backup
from app.schedule_snapshots import make_snapshot


def encoded(value):
    return (json.dumps(value, ensure_ascii=False) + "\n").encode("utf-8")


class BackupTest(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.source = self.base / "data"
        self.source.mkdir()
        self.target = self.base / "restored"
        self.archive = self.base / "backup.zip"
        self.scheduler = {
            "enabled": True,
            "slots": [{"enabled": True, "time": "08:00", "profile_name": "daily", "weekdays": [0, 6], "once": True},
                      {"enabled": True, "profile_name": "daily"}, {"time": "12:30"}],
            "_runtime": {"fired": {"2026-01-01 08:00": [0]}, "history": [
                {"scheduled_at": "2026-01-01 08:00", "slot_index": 0, "profile_name": "daily", "status": "dispatched"}
            ]},
        }
        self.files = {
            "profiles/daily.json": encoded({"name": "daily", "tasks": [{"id": "a", "type": "StartUp", "extra": "保留"}]}),
            "notifications.json": encoded({"enabled": True, "channels": [
                {"id": "one", "type": "telegram", "options": {"bot_token": "not-a-real-secret"}}
            ]}),
            "execution_ledger.json": encoded({"profiles": {"a" * 64: {"reports": [], "daily": {}}}}),
            "scheduler.json": encoded(self.scheduler),
        }

    def put(self, root, files):
        for name, raw in files.items():
            path = root / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(raw)

    def bundle(self, members, *, symlink=None, **overrides):
        manifest = {
            "format": "maa-web-control", "version": 1, "web_version": "0.3.0", "sensitive": True,
            "created_at": "2026-01-01T00:00:00+00:00",
            "files": {name: hashlib.sha256(raw).hexdigest() for name, raw in members.items()}, **overrides,
        }
        with zipfile.ZipFile(self.archive, "w") as archive:
            for name, raw in members.items():
                entry = zipfile.ZipInfo(name)
                if name == symlink:
                    entry.external_attr = (stat.S_IFLNK | 0o777) << 16
                archive.writestr(entry, raw)
            archive.writestr("manifest.json", encoded(manifest))

    def test_recovery_validates_duration_without_application_dependencies(self):
        with patch("app.backup.find_spec", return_value=None):
            for limit in (None, {"minutes": 11451, "execute_post_actions": True}):
                self.bundle({"profiles/daily.json": encoded({"name": "daily", "duration_limit": limit})})
                verify_backup(self.archive)
            for limit in ({"minutes": 0}, {"minutes": True}, {"minutes": 3, "execute_post_actions": "true"}):
                self.bundle({"profiles/daily.json": encoded({"name": "daily", "duration_limit": limit})})
                with self.assertRaisesRegex(BackupError, "运行时长"):
                    verify_backup(self.archive)

    def test_round_trip_changes_only_selected_files_and_disables_every_timer(self):
        self.put(self.source, {**self.files, "remote_control.json": b"excluded", "profiles/notes.txt": b"excluded"})
        preserved = {"profiles/other.json": b"unchanged", "runner_config.json": b"mine", "cache/blob": b"other"}
        self.put(self.target, {**preserved, "profiles/daily.json": b"replaced"})
        self.assertEqual(create_backup(self.source, self.archive), 4)
        self.assertEqual(verify_backup(self.archive), 4)
        with zipfile.ZipFile(self.archive) as archive:
            self.assertEqual(set(archive.namelist()), {*self.files, "manifest.json"})
            manifest = json.loads(archive.read("manifest.json"))
            self.assertTrue(manifest["sensitive"])
            self.assertEqual(manifest["version"], 1)
            for name, raw in self.files.items():
                self.assertEqual(archive.read(name), raw)
                self.assertEqual(manifest["files"][name], hashlib.sha256(raw).hexdigest())
        self.assertEqual(restore_backup(self.archive, self.target), 4)
        for name, raw in {**self.files, **preserved}.items():
            if name != "scheduler.json":
                self.assertEqual((self.target / name).read_bytes(), raw)
        self.assert_disabled(self.target)
        self.assertEqual((self.source / "scheduler.json").read_bytes(), self.files["scheduler.json"])
        self.assertFalse(list(self.target.glob(".maa-restore-*")))
        if os.name != "nt":
            self.assertEqual(self.archive.stat().st_mode & 0o077, 0)
            self.assertEqual((self.target / "notifications.json").stat().st_mode & 0o077, 0)

    def assert_disabled(self, root):
        restored = json.loads((root / "scheduler.json").read_bytes())
        self.assertIs(restored["enabled"], False)
        self.assertEqual(restored["slots"], [{**slot, "enabled": False} for slot in self.scheduler["slots"]])
        self.assertEqual(restored["_runtime"], self.scheduler["_runtime"])

    def test_restore_keeps_only_minute_blocks_not_local_dispatch_details(self):
        self.put(self.source, {"scheduler.json": encoded(self.scheduler)})
        local = {"_runtime": {"fired": {"2026-01-01 08:00": [8], "2026-01-02 08:00": [12]}, "history": [
            {"scheduled_at": f"2026-01-0{day} 08:00", "slot_index": 7, "profile_name": "private", "status": status}
            for day, status in ((3, "interrupted"), (4, "expired"), (5, "review"))]}}
        self.put(self.target, {"scheduler.json": encoded(local)})
        with patch('app.backup.find_spec', return_value=None):
            create_backup(self.source, self.archive)
            restore_backup(self.archive, self.target)
        data = (self.target / "scheduler.json").read_bytes()
        self.assertNotIn(b'private', data)
        runtime = json.loads(data)["_runtime"]
        self.assertEqual(runtime["history"], self.scheduler["_runtime"]["history"])
        self.assertEqual(runtime["fired"], {"2026-01-01 08:00": [0], "2026-01-02 08:00": [],
                                           "2026-01-03 08:00": [], "2026-01-05 08:00": []})

    def test_report_opt_ins_cannot_travel_with_an_archive_or_a_profile_only_restore(self):
        flags = dict(send_daily=True, send_anomalies=True, send_dispatch=True, send_advance=True)
        raw = encoded(dict(enabled=True, report_profile='daily', report_identity='d'*64, quiet_mode='fixed',
                           quiet_after_minutes=5, quiet_repeat_minutes=3, **flags))
        for i, bundle in enumerate(({'notifications.json':raw}, {'profiles/daily.json':self.files['profiles/daily.json']})):
            target = self.base / f'restored{i}'
            self.put(target, {'notifications.json':raw,'report_claims.json':b'never replaced'})
            self.bundle(bundle)
            restore_backup(self.archive, target)
            restored = json.loads((target/'notifications.json').read_bytes())
            self.assertTrue(restored['enabled'])
            self.assertEqual(restored['quiet_repeat_minutes'], 3)
            for key in (*flags,'report_identity','report_profile'):
                self.assertFalse(restored[key])
            self.assertEqual((target/'report_claims.json').read_bytes(),b'never replaced')

    def test_profile_only_backup_disables_existing_schedule_without_removing_missing_data(self):
        self.put(self.source, {"profiles/daily.json": self.files["profiles/daily.json"]})
        self.put(self.target, {"scheduler.json": encoded(self.scheduler), "notifications.json": b"keep"})
        create_backup(self.source, self.archive)
        restore_backup(self.archive, self.target)
        self.assert_disabled(self.target)
        self.assertEqual((self.target / "notifications.json").read_bytes(), b"keep")

    def test_backup_retains_fixed_tasks_but_never_activates_them_or_restores_a_run_marker(self):
        key, record = make_snapshot(1, {"name": "daily", "tasks": [{"id": "a", "type": "Award"}]})
        self.scheduler["slots"][1]["snapshot_id"] = key
        self.scheduler["_snapshots"] = {key: record}
        self.put(self.source, {"scheduler.json": encoded(self.scheduler), "run_guard.json": b"not part of backup"})
        self.put(self.target, {"run_guard.json": b"existing review"})
        self.assertEqual(create_backup(self.source, self.archive), 1)
        self.assertEqual(restore_backup(self.archive, self.target), 1)
        self.assert_disabled(self.target)
        self.assertEqual((self.target / "run_guard.json").read_bytes(), b"existing review")
        doc = json.loads((self.target / "scheduler.json").read_bytes())
        self.assertEqual(doc["_snapshots"][key], record)

    def test_reject_broken_timer_binding_even_with_recomputed_archive_digest(self):
        key, record = make_snapshot(0, {"name": "daily", "tasks": [{"id": "a", "type": "Award"}]})
        self.scheduler["slots"][0]["snapshot_id"] = key
        self.bundle({"scheduler.json": encoded(self.scheduler)})
        with self.assertRaisesRegex(BackupError, "快照"):
            verify_backup(self.archive)
        self.scheduler["_snapshots"] = {key: record}
        record["profile"]["tasks"][0]["params"] = {"secret": "spoofed"}
        self.bundle({"scheduler.json": encoded(self.scheduler)})
        with self.assertRaisesRegex(BackupError, "快照") as failure:
            restore_backup(self.archive, self.target)
        self.assertNotIn("spoofed", str(failure.exception))
        self.assertFalse((self.target / "scheduler.json").exists())

    def test_cli_requires_offline_confirmation_and_never_prints_credentials(self):
        self.put(self.source, self.files)
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            for command, directory in (("create", self.source), ("restore", self.target)):
                args = [command, str(self.archive), "--data-dir", str(directory)]
                with self.assertRaises(SystemExit) as error:
                    main(args)
                self.assertEqual(error.exception.code, 2)
                self.assertEqual(main([*args, "--offline"]), 0)
                self.assertEqual(main(["verify", str(self.archive)]), 0)
            self.archive.write_bytes(b"not-a-real-secret")
            self.assertEqual(main(["verify", str(self.archive)]), 1)
        self.assertIn("停服", output.getvalue())
        self.assertIn("明文", output.getvalue())
        self.assertNotIn("not-a-real-secret", output.getvalue())
        self.assert_disabled(self.target)

    def test_empty_invalid_or_existing_backup_never_overwrites_anything(self):
        with self.assertRaises(BackupError):
            create_backup(self.source, self.archive)
        self.put(self.source, {"profiles/daily.json": b'{"name":"different"}'})
        with self.assertRaises(BackupError):
            create_backup(self.source, self.archive)
        self.assertFalse(self.archive.exists())
        self.put(self.source, self.files)
        self.archive.write_bytes(b"old backup")
        with self.assertRaises(FileExistsError):
            create_backup(self.source, self.archive)
        self.assertEqual(self.archive.read_bytes(), b"old backup")
        with self.assertRaises(BackupError):
            create_backup(self.source, self.source / "inside.zip")

    def test_rejects_unlisted_missing_corrupt_and_incompatible_archives_before_writes(self):
        self.put(self.target, {"scheduler.json": b"keep"})
        for bad in ({"version": 2}, {"version": True}, {"format": "other"}, {"sensitive": False}, {"files": {}},
                    {"files": {**dict.fromkeys(self.files, "0" * 64), "profiles/missing.json": "0" * 64}},
                    {"files": dict.fromkeys(self.files, "0" * 64)}):
            self.bundle(self.files, **bad)
            with self.subTest(bad=bad), self.assertRaises(BackupError):
                restore_backup(self.archive, self.target)
        self.archive.write_bytes(self.archive.read_bytes()[:-12])
        with self.assertRaises(BackupError):
            restore_backup(self.archive, self.target)
        self.assertEqual((self.target / "scheduler.json").read_bytes(), b"keep")
        self.assertEqual(len(list(self.target.iterdir())), 1)

    def test_rejects_non_whitelisted_paths_case_collisions_links_and_excessive_expansion(self):
        for name in ("../escape.json", "/scheduler.json", "profiles/../other.json", "profiles/C:ads.json",
                     "profiles/NUL.json", "profiles/nested/name.json", "profiles/DAILY.json", "remote_control.json"):
            self.bundle({**self.files, name: encoded({"name": Path(name).stem})})
            with self.subTest(name=name), self.assertRaises(BackupError):
                restore_backup(self.archive, self.target)
        self.assertFalse(self.target.exists())
        self.assertFalse((self.base / "escape.json").exists())
        self.bundle(self.files, symlink="profiles/daily.json")
        with self.assertRaises(BackupError):
            verify_backup(self.archive)
        self.bundle(self.files)
        with patch("app.backup._MAX_FILE", 20), self.assertRaises(BackupError):
            verify_backup(self.archive)

    def test_checks_structure_even_if_hashes_are_consistent(self):
        for name, raw in (
            ("profiles/daily.json", b'{"name":"other"}'), ("profiles/daily.json", b'{"name":"daily","tasks":[{}]}'),
            ("scheduler.json", b'{"slots":[true]}'), ("scheduler.json", b'{"enabled":true,"enabled":false}'),
            ("scheduler.json", b'{"_runtime":{"history":[{}]}}'), ("notifications.json", b'{"channels":[{}]}'),
            ("notifications.json", b'{"quiet_mode":"always"}'), ("notifications.json", b'{"quiet_after_minutes":0}'),
            ("notifications.json", b'{"quiet_repeat_minutes":true}'), ("notifications.json", b'{"quiet_repeat_minutes":11452}'),
            ("execution_ledger.json", b'{"profiles":[]}'), ("execution_ledger.json", b'{"profiles":{"id":null}}'),
            ("notifications.json", b"\xff"), ("notifications.json", b'{"value":NaN}'),
        ):
            self.bundle({**self.files, name: raw})
            with self.subTest(name=name, raw=raw), self.assertRaises(BackupError):
                restore_backup(self.archive, self.target)
        self.assertFalse(self.target.exists())

    def test_hardlinks_are_never_followed_at_either_end(self):
        original = self.base / "unrelated.json"
        original.write_bytes(encoded(self.scheduler))
        self.target.mkdir()
        os.link(original, self.source / "scheduler.json")
        os.link(original, self.target / "scheduler.json")
        with self.assertRaises(BackupError):
            create_backup(self.source, self.archive)
        self.bundle(self.files)
        with self.assertRaises(BackupError):
            restore_backup(self.archive, self.target)
        self.assertEqual(original.read_bytes(), encoded(self.scheduler))
        self.assertFalse((self.target / "profiles").exists())

    def test_differently_cased_target_is_preserved_before_any_file_is_installed(self):
        self.bundle(self.files)
        self.put(self.target, {"profiles/Daily.json": b"other profile"})
        with self.assertRaises(BackupError):
            restore_backup(self.archive, self.target)
        self.assertEqual((self.target / "profiles/Daily.json").read_bytes(), b"other profile")
        self.assertFalse((self.target / "scheduler.json").exists())

    def test_rejects_data_stream_paths_and_parent_traversal(self):
        self.put(self.source, self.files)
        for path in (self.base / "file:stream.zip", self.source / ".." / "sibling.zip"):
            with self.subTest(path=path), self.assertRaises(BackupError):
                create_backup(self.source, path)

    def test_mid_install_failure_rolls_back_replacements_and_removes_new_files(self):
        self.put(self.source, self.files)
        self.put(self.target, {"scheduler.json": b"old schedule", "notifications.json": b"old secret"})
        create_backup(self.source, self.archive)
        replace = os.replace

        def fail_on_profile(src, dst):
            if dst.name == "daily.json":
                raise OSError("simulated failure")
            replace(src, dst)

        with patch("app.backup.os.replace", side_effect=fail_on_profile), self.assertRaises(OSError):
            restore_backup(self.archive, self.target)
        self.assertEqual({p.name: p.read_bytes() for p in self.target.iterdir()},
                         {"scheduler.json": b"old schedule", "notifications.json": b"old secret"})

    def test_if_rollback_also_fails_original_is_retained_for_manual_recovery(self):
        self.put(self.source, self.files)
        self.put(self.target, {"scheduler.json": b"original"})
        create_backup(self.source, self.archive)
        replace = os.replace

        def fail_after_first(src, dst):
            if dst.name != "scheduler.json" or src.parent.name == "old":
                raise PermissionError("simulated failure")
            replace(src, dst)

        with patch("app.backup.os.replace", side_effect=fail_after_first), self.assertRaisesRegex(BackupError, "回滚未完成"):
            restore_backup(self.archive, self.target)
        saved, = self.target.glob(".maa-restore-*/old/scheduler.json")
        self.assertEqual(saved.read_bytes(), b"original")

    def test_interruption_after_atomic_replace_also_restores_the_original(self):
        self.bundle({"scheduler.json": self.files["scheduler.json"]})
        self.put(self.target, {"scheduler.json": b"original"})
        replace = os.replace

        def interrupt(src, dst):
            replace(src, dst)
            if src.parent.name == "new":
                raise KeyboardInterrupt

        with patch("app.backup.os.replace", side_effect=interrupt), self.assertRaises(KeyboardInterrupt):
            restore_backup(self.archive, self.target)
        self.assertEqual((self.target / "scheduler.json").read_bytes(), b"original")
