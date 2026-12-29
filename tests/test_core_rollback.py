import json
import os
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from app.core_rollback import rollback_core, rollback_status, validate_core_package
from app.update_helpers import (core_package_path, extract_archive, install_full_package, run_maa_cli_update,
                                sync_maa_cli_install, update_plan)


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_package(root: Path, version: str) -> None:
    write(root / "libMaaCore.so", version)
    write(root / "resource/version.json", json.dumps({"last_updated": version}))
    write(root / "resource/tasks/tasks.json", '{"StartUp": {}}')
    # Intentionally not executable: a validation import would fail immediately.
    methods = ["load", "get_version", "connect", "append_task", "start", "running", "stop"]
    write(root / "Python/asst/asst.py", "raise AssertionError('not imported')\nclass Asst:\n" +
          "".join(f"    def {name}(self): pass\n" for name in methods))


class CoreRollbackTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("app.update_helpers.platform.system", return_value="Linux"))
        # Tests never execute the external CLI, regardless of assertion failures.
        self.enterContext(patch("app.update_helpers.subprocess.run", side_effect=AssertionError("unexpected command")))
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(directory).resolve()
        self.core = self.root / "MAA"
        self.payload = self.root / "payload"
        self.store = self.root / ".MAA.maa-rollback"
        self.pointer = self.store / "previous.json"
        make_package(self.core, "old")
        make_package(self.payload, "new")
        self.kept = ["config/settings.json", "data/session", "debug/trace", "cache/local", "MAA.Updater.exe"]
        for item in self.kept:
            write(self.core / item, "user")
            write(self.payload / item, "package")
        write(self.core / "maa", "cli")
        write(self.core / "resource/stale.json", "old resource")

    def version(self, root=None):
        return ((root or self.core) / "libMaaCore.so").read_text(encoding="utf-8")

    def test_downloads_can_only_name_local_archives_not_live_components_or_links(self):
        self.assertEqual(core_package_path(self.core, "../core.tar.gz"), self.core / "core.tar.gz")
        os.link(self.core / "libMaaCore.so", self.core / "old.zip")
        for name in ["..", "", "MAA.Updater.exe", "old.zip", "NUL.zip", "name:ads.zip", "..\\MaaCore.dll"]:
            with self.subTest(name=name), self.assertRaises((ValueError, RuntimeError)):
                core_package_path(self.core, name)
        self.assertEqual(self.version(), "old")

    def test_windows_full_update_preserves_local_state_regardless_of_case(self):
        live, package = self.root / "windows", self.root / "full"
        for base in [live, package]:
            for name in ["Config/settings.json", "DATA/private", "maa.updater.EXE", "MaaCore.dll"]:
                write(base / name, "fixture")
        plan = update_plan(live, package, "release.zip")
        self.assertEqual(plan["removeList"], ["MaaCore.dll"])
        self.assertEqual(plan["moveList"], ["MaaCore.dll"])

    def test_windows_ota_lists_cannot_target_parent_or_local_state(self):
        root = self.root / "ota"
        package = "MAAComponent-OTA-1_2.zip"
        write(root / "new.dll", "new")
        for name in ["../outside", r"C:\other", "x:stream", r"config\a", "DATA/secret", "MAA.Updater.exe"]:
            write(root / "changes.json", json.dumps({"deleted": [name]}))
            with self.subTest(name=name), self.assertRaises(RuntimeError):
                update_plan(self.core, root, package)
        write(root / "changes.json", '{"deleted":["resource/old.json"]}')
        self.assertEqual(update_plan(self.core, root, package)["moveList"], ["new.dll"])
        write(root / "cache/old.json", "new")
        with self.assertRaises(RuntimeError):
            update_plan(self.core, root, package)

    def backup(self):
        return self.store / json.loads(self.pointer.read_text(encoding="utf-8"))["backup"]

    def assert_local_state(self, text="user"):
        for item in self.kept:
            self.assertEqual((self.core / item).read_text(encoding="utf-8"), text)
        self.assertEqual((self.core / "maa").read_text(encoding="utf-8"), "cli")

    def test_install_and_one_step_rollback_keep_current_config_and_restore_exact_resources(self):
        self.assertFalse(rollback_status(self.core)["rollback_available"])
        install_full_package(self.payload, self.core)
        self.assertTrue(rollback_status(self.core)["rollback_available"])
        self.assertEqual(self.version(), "new")
        self.assertFalse((self.core / "resource/stale.json").exists())
        self.assert_local_state()
        self.assertEqual(self.version(self.backup()), "old")
        for item in self.kept:
            self.assertFalse((self.backup() / item).exists())
            write(self.core / item, "changed")
        self.assertTrue(rollback_core(self.core)["ok"])
        self.assertEqual(self.version(), "old")
        self.assertTrue((self.core / "resource/stale.json").is_file())
        self.assert_local_state("changed")
        self.assertFalse(rollback_status(self.core)["rollback_available"])
        with self.assertRaises(RuntimeError):
            rollback_core(self.core)

    def test_custom_schedule_survives_new_core_and_rollback_but_stale_tasks_do_not(self):
        for name in ('local.json', 'shared.json'):
            write(self.core / 'resource/custom_infrast' / name, 'local')
        write(self.payload / 'resource/custom_infrast/shared.json', 'different')
        write(self.payload / 'resource/custom_infrast/added.json', 'new')
        install_full_package(self.payload, self.core)
        for name in ('local.json', 'shared.json'):
            self.assertEqual((self.core / 'resource/custom_infrast' / name).read_text(), 'local')
        self.assertFalse((self.core / 'resource/stale.json').exists())
        self.assertTrue((self.core / 'resource/custom_infrast/added.json').is_file())
        self.assertTrue(rollback_core(self.core)['ok'])
        self.assertEqual((self.core / 'resource/custom_infrast/shared.json').read_text(), 'local')

    def test_second_update_replaces_pointer_only_after_success(self):
        install_full_package(self.payload, self.core)
        first = self.backup()
        make_package(self.payload, "latest")
        with patch("app.core_rollback._publish", side_effect=OSError("disk full")):
            with self.assertRaises(RuntimeError):
                install_full_package(self.payload, self.core)
        self.assertEqual(self.version(), "new")
        self.assertEqual(self.backup(), first)
        self.assertEqual(self.version(first), "old")
        self.assert_local_state()
        install_full_package(self.payload, self.core)
        self.assertEqual(self.version(), "latest")
        self.assertFalse(first.exists())
        self.assertEqual(self.version(self.backup()), "new")
        rollback_core(self.core)
        self.assertEqual(self.version(), "new")

    def test_bad_contract_never_borrows_old_files_or_switches(self):
        for name, bad in [
            ("libMaaCore.so", ""), ("resource/version.json", "not JSON"),
            ("resource/version.json", '{"last_updated":false}'), ("resource/tasks/tasks.json", "[]"),
            ("resource/tasks/tasks.json", "{}"), ("Python/asst/asst.py", "class Asst(:"),
            ("Python/asst/asst.py", "class Asst: pass"),
        ]:
            with self.subTest(name=name, content=bad):
                make_package(self.payload, "new")
                write(self.payload / name, bad)
                with self.assertRaises(RuntimeError):
                    install_full_package(self.payload, self.core)
                self.assertEqual(self.version(), "old")
                self.assert_local_state()
                self.assertFalse(self.pointer.exists())
        make_package(self.payload, "new")
        legacy = self.root / "legacy"
        make_package(legacy, "legacy")
        (legacy / "resource/tasks").rename(legacy / "resource/moved")
        write(legacy / "resource/tasks.json", '{"StartUp":{}}')
        validate_core_package(legacy)

    def test_failed_activation_or_rollback_restores_tree_and_pointer(self):
        real = Path.rename

        def fail_once(path, target):
            if Path(target) == self.core and path != restore_from[0]:
                raise PermissionError("busy")
            if path == self.core:
                restore_from[0] = Path(target)
            return real(path, target)

        restore_from = [None]
        with patch.object(Path, "rename", fail_once):
            with self.assertRaises(RuntimeError):
                install_full_package(self.payload, self.core)
        self.assert_local_state()
        self.assertEqual(self.version(), "old")
        install_full_package(self.payload, self.core)
        backup = self.backup()
        with patch.object(Path, "rename", fail_once):
            with self.assertRaises(RuntimeError):
                rollback_core(self.core)
        self.assertEqual(self.version(), "new")
        self.assert_local_state()
        self.assertEqual(self.backup(), backup)
        self.assertEqual(self.version(backup), "old")

    def test_corrupt_backup_non_contract_file_and_pointer_escape_are_rejected(self):
        install_full_package(self.payload, self.core)
        write(self.backup() / "resource/stale.json", "changed after backup")
        with self.assertRaisesRegex(RuntimeError, "完整性"):
            rollback_core(self.core)
        for token in ["../payload", str(self.payload), "..\\payload", "f" * 32]:
            write(self.pointer, json.dumps({"version": 1, "backup": token, "sha256": "0" * 64}))
            self.assertFalse(rollback_status(self.core)["rollback_available"])
            with self.assertRaises(RuntimeError):
                rollback_core(self.core)
        self.assertEqual(self.version(), "new")
        self.assertEqual(self.version(self.payload), "new")
        self.assert_local_state()

    def test_linked_payload_and_overlapping_directories_are_rejected(self):
        with self.assertRaises(RuntimeError):
            install_full_package(self.core, self.core)
        write(self.root / "outside.txt", "not part of the package")
        try:
            os.link(self.root / "outside.txt", self.payload / "linked")
        except OSError:
            self.skipTest("hardlinks unavailable")
        with self.assertRaisesRegex(RuntimeError, "链接"):
            install_full_package(self.payload, self.core)
        self.assert_local_state()
        self.assertEqual(self.version(), "old")

    def test_failed_pointer_consumption_reinstates_live_core_and_keeps_rollback_available(self):
        install_full_package(self.payload, self.core)
        real = Path.unlink

        def refuse_pointer(path, **kwargs):
            if path == self.pointer:
                raise PermissionError("read-only pointer")
            return real(path, **kwargs)

        with patch.object(Path, "unlink", refuse_pointer):
            with self.assertRaises(RuntimeError):
                rollback_core(self.core)
        self.assertEqual(self.version(), "new")
        self.assert_local_state()
        self.assertTrue(rollback_status(self.core)["rollback_available"])
        self.assertEqual(self.version(self.backup()), "old")

    def test_archive_members_are_checked_before_extraction(self):
        archive = self.root / "bad.zip"
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("libMaaCore.so", "ignored")
            z.writestr("../outside", "ignored")
        linked = self.root / "bad.tar.gz"
        with tarfile.open(linked, "w:gz") as tar:
            entry = tarfile.TarInfo("link")
            entry.type, entry.linkname = tarfile.SYMTYPE, "../outside"
            tar.addfile(entry)
        for path in (archive, linked):
            with self.assertRaises(RuntimeError):
                extract_archive(path, self.root / "extract")
            self.assertFalse((self.root / "outside").exists())
            self.assertFalse((self.root / "extract/libMaaCore.so").exists())

    def test_out_of_tree_cli_sync_requires_new_resource_contract_and_keeps_wrapper(self):
        library = self.root / "managed/lib"
        resource = self.root / "managed/resource"
        write(library / "libMaaCore.so", "cli update")
        write(resource / "version.json", '{"last_updated":"updated"}')
        with patch("app.update_helpers._maa_cli_dir", side_effect=[library, resource] * 2):
            result = sync_maa_cli_install(self.core)
            self.assertFalse(result["ok"])
            self.assertIn("tasks.json", result["message"])
            self.assertEqual(self.version(), "old")
            self.assertFalse(self.pointer.exists())
            write(resource / "tasks/tasks.json", '{"StartUp":{}}')
            self.assertTrue(sync_maa_cli_install(self.core)["ok"])
        self.assertEqual(self.version(), "cli update")
        self.assertFalse((self.core / "resource/stale.json").exists())
        self.assertTrue((self.core / "Python/asst/asst.py").exists())
        self.assert_local_state()
        rollback_core(self.core)
        self.assertEqual(self.version(), "old")

    def test_same_path_cli_is_snapshotted_before_mutation_and_recovers_after_bad_exit(self):
        def update(*_):
            write(self.core / "libMaaCore.so", "broken")
            return {"ok": False, "message": "simulated failure"}

        with patch("app.update_helpers._run_maa_cli", side_effect=update):
            self.assertFalse(run_maa_cli_update(self.core, "stable")["ok"])
        self.assertEqual(self.version(), "old")
        self.assertFalse(self.pointer.exists())
        self.assert_local_state()

    def test_same_path_cli_can_rollback_and_restores_on_invalid_new_contract(self):
        def update(*_):
            write(self.core / "libMaaCore.so", "from cli")
            if broken:
                write(self.core / "Python/asst/asst.py", "not valid syntax!")
            return {"ok": True, "message": "success"}

        for broken in (True, False):
            with patch("app.update_helpers._run_maa_cli", side_effect=update), \
                    patch("app.update_helpers._maa_cli_dir", side_effect=[self.core, self.core / "resource"]):
                result = run_maa_cli_update(self.core, "stable")
            self.assertEqual(result["ok"], not broken)
            self.assertEqual(self.version(), "old" if broken else "from cli")
            self.assert_local_state()
            validate_core_package(self.core)
        self.assertEqual(self.version(self.backup()), "old")
        rollback_core(self.core)
        self.assertEqual(self.version(), "old")
