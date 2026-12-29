"""Offline, synthetic siblings only. Neither selected program is executable here."""
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from app import web_package, web_recovery as recovery, web_switch as switch
from app.default_profiles import build_default_profiles
from app.storage import ProfileStore
from app.version import _describe_version
from app.web_lock import LOCK_NAME, WebLeaseError, web_lease
from app.web_snapshot import PROGRAM_ROOT, SnapshotError, digest, read_source
from test_web_build import DEV, fixture


OLD, TAG = "v0.4.1", "v0.4.2"
PROJECT = (b'[build-system]\nrequires=["setuptools"]\n[project]\nname="maa-web-control"\n'
           b'requires-python=">=3.11"\ndependencies=["fastapi>=0.115"]\n')
MANAGED = [f"app/web_{name}.py" for name in ("supervisor", "self_update", "worker", "managed")]


def distribution(tag):
    files = fixture(tag)
    files["pyproject.toml"] = PROJECT
    for name in MANAGED:
        files[name] = b'raise AssertionError("never import selected modules")'
    if tag == OLD:
        files[".git_archival.txt"] = f"{tag}\n{'a' * 40}\n".encode()
        files["app/obsolete.py"] = b"# removed"
        files["web/old/code.js"] = b"// removed"
    else:
        files["app/candidate.py"] = b'raise AssertionError("never run")'
        files["web/ui/new.js"] = b'alert("never run")'
        files["run.sh"] = b"# replacement"
    return files


def program(files):
    return {k: v for k, v in files.items() if k in PROGRAM_ROOT or k.startswith(("app/", "web/"))}


def inventory(folder):
    return {p.relative_to(folder): (p.stat().st_ino, p.read_bytes() if p.is_file() else None)
            for p in folder.rglob("*")}


class WebSwitch(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root, self.work = self.base / "console", self.base / "private"
        self.work.mkdir(mode=0o700)
        self.supervisor = {name: b"supervisor-owned" for name in
                           ("supervisor.lock", "package.zip", "status.json", "request.json", "approval.json")}
        for name, raw in self.supervisor.items():
            (self.work / name).write_bytes(raw)
        self.old = program(distribution(OLD))
        self.new = distribution(TAG)
        self.data = self.root / "data"
        for name, raw in {**self.old, "app/__pycache__/main.cpython-311.pyc": b"old bytecode",
                          "operator.txt": b"not a program file", "docs/user-guide.md": b"local docs",
                           "data/runtime/private.log": b"never copied", "data/profiles/local.json":
                           b'{"name":"local","adb":{"address":"private-device"},"tasks":[]}',
                           "data/tools_state.lock": b"",
                          "data/run_guard.json": b'{"version":1,"phase":"idle"}',
                          "data/execution_ledger.json": b'{"profiles":{"private-id":{}}}',
                          "data/remote_control.json": b'{"config":{"enabled":true},"records":{}}',
                          "data/scheduler.json": b'{"enabled":true,"slots":[]}',
                          "data/web_update.json": b'{"startup":true,"scheduled":false,"auto_install":true,"channel":"stable"}',
                          "data/update_config.json": b'{"mirror_chyan_cdk":"private-key"}'}.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        with web_lease(self.data):
            pass
        self.original = inventory(self.root)
        self.payload = inventory(self.data)

    def install(self, tag=TAG, *, files=None, raw=None, pinned=None, workspace=None, label=None):
        if raw is None:
            raw = web_package.encode(files if files is not None else distribution(tag), _describe_version(tag))
        switch.install(self.root, workspace or self.work, raw, label or tag, pinned or digest(raw))

    def point(self):
        folder, = self.work.glob("backup-*")
        return folder

    def assertUnrelatedIntact(self):
        self.assertEqual({name: (self.work / name).read_bytes() for name in self.supervisor}, self.supervisor)
        self.assertEqual((self.root / "docs/user-guide.md").read_bytes(), b"local docs")
        self.assertEqual((self.root / "operator.txt").read_bytes(), b"not a program file")
        self.assertFalse((self.root / "tests").exists())

    def test_pending_then_commit_with_live_lease_and_private_standard_checkpoint(self):
        with patch("subprocess.Popen", side_effect=AssertionError):
            self.install()
        self.assertTrue(switch.pending(self.work))
        self.assertEqual(read_source(self.root, data=False), program(self.new))
        self.assertEqual(inventory(self.data), self.payload)
        folder = self.point()
        meta = json.loads((folder / "manifest.json").read_bytes())
        checkpoint = folder / "checkpoint"
        saved = recovery.load_checkpoint(checkpoint, meta["checkpoint_sha256"], root=self.root)
        self.assertEqual(program(saved), self.old)
        self.assertEqual({k: v for k, v in saved.items() if k.startswith("data/")}, read_source(self.root, program=False))
        self.assertNotIn("data/runtime/private.log", saved)
        if os.name == "posix":
            for path in (folder, checkpoint, *checkpoint.iterdir()):
                self.assertEqual(path.stat().st_mode & 0o777, 0o700 if path.is_dir() else 0o600)
            self.assertEqual((self.root / "run.sh").stat().st_mode & 0o777, 0o700)
        with self.assertRaises(SnapshotError):
            self.install()
        ProfileStore(self.data / 'profiles').ensure_defaults(build_default_profiles())
        (self.data / 'runtime/update_history.json').write_bytes(b'not business data')
        live = inventory(self.root)
        with web_lease(self.data), patch.object(switch, "web_lease", side_effect=AssertionError):
            switch.commit(self.root, self.work)
        self.assertFalse(switch.pending(self.work))
        switch.rollback(self.root, self.work)
        self.assertEqual(inventory(self.root), live)
        self.assertTrue((folder / "committed").is_dir())
        self.assertUnrelatedIntact()

    def test_worker_checks_original_v1_intent_before_initializing_and_rejects_drift(self):
        self.install()
        with self.assertRaises(SnapshotError):
            switch.candidate_data(self.root, self.work, OLD[1:])
        expected = switch.candidate_data(self.root, self.work, TAG[1:])
        self.assertEqual(expected, recovery._hashes(read_source(self.root, program=False)))
        (self.data / 'profiles/local.json').unlink()
        with self.assertRaises(SnapshotError):
            switch.candidate_data(self.root, self.work, TAG[1:])
        self.assertTrue(switch.pending(self.work))

    def test_commit_rechecks_business_data_even_for_valid_json_and_never_signals_on_drift(self):
        self.install()
        activate = Mock()
        for name, raw in (
            ('scheduler.json', b'{"enabled":true,"slots":[],"_runtime":{"fired":{"2026-01-01 00:00":[0]}}}'),
            ('profiles/local.json', None), ('profiles/local.json', b'{"name":"local","tasks":[]}'),
            ('profiles/extra.json', b'{"name":"extra","tasks":[]}'),
            ('profiles/daily-shoucai.json', b'{"name":"daily-shoucai","tasks":[]}'),
            ('run_guard.json', b'{"phase":"review"}'), ('execution_ledger.json', b'{"profiles":{}}'),
            ('remote_control.json', b'{"config":{},"records":{}}'), ('report_claims.json', b'{}'),
            ('update_config.json', b'{}'), ('web_update.json', None),
        ):
            with self.subTest(name=name):
                path = self.data / name
                previous = path.read_bytes() if path.exists() else None
                if raw is None:
                    path.unlink()
                else:
                    path.write_bytes(raw)
                live = inventory(self.data)
                with self.assertRaises(SnapshotError):
                    switch.commit(self.root, self.work, activate=activate)
                activate.assert_not_called()
                self.assertTrue(switch.pending(self.work))
                self.assertEqual(inventory(self.data), live)
                if previous is None:
                    path.unlink()
                else:
                    path.write_bytes(previous)

    def test_reject_rebinding_missing_source_but_allow_normal_tools_lock_creation(self):
        (self.data / 'tools_state.lock').unlink()
        (self.data / 'scheduler.json').write_bytes(b'{"slots":[{"profile_name":"DAILY-SHOUCAI"}]}')
        self.install()
        (self.data / 'tools_state.lock').touch()
        store = ProfileStore(self.data / 'profiles')
        store.ensure_defaults(build_default_profiles())
        with self.assertRaises(SnapshotError):
            switch.commit(self.root, self.work)
        (self.data / 'profiles/daily-shoucai.json').unlink()
        switch.commit(self.root, self.work)
        self.assertFalse(switch.pending(self.work))

    def test_drift_during_swap_restores_program_but_blocks_unattended_restart(self):
        rename = switch._rename
        receipt = b'{"profiles":{"private-id":{"daily":{"today":1}}}}'

        def inject(src, dst):
            rename(src, dst)
            if dst == self.root / 'app' and src.parent.name == 'new':
                (self.data / 'execution_ledger.json').write_bytes(receipt)

        with patch.object(switch, '_rename', inject), self.assertRaises(SnapshotError):
            self.install()
        self.assertEqual(read_source(self.root, data=False), self.old)
        self.assertTrue(switch.pending(self.work))
        with self.assertRaises(SnapshotError):
            switch.rollback(self.root, self.work, restart=True)
        self.assertTrue(switch.pending(self.work))
        self.assertEqual((self.data / 'execution_ledger.json').read_bytes(), receipt)

    def test_worker_exit_during_final_check_or_failed_activation_preserves_rollback(self):
        self.install()
        def broken_pipe():
            self.assertFalse(switch.pending(self.work))
            raise BrokenPipeError
        with self.assertRaises(SnapshotError):
            switch.commit(self.root, self.work, alive=lambda: False, activate=broken_pipe)
        self.assertTrue(switch.pending(self.work))
        with self.assertRaises(BrokenPipeError):
            switch.commit(self.root, self.work, alive=lambda: True, activate=broken_pipe)
        self.assertTrue(switch.pending(self.work))
        switch.rollback(self.root, self.work)
        self.assertEqual(inventory(self.root), self.original)

    def test_rollback_restores_original_files_not_new_receipts_credentials_or_guards(self):
        self.install()
        (self.root / "app/__pycache__").mkdir()
        (self.root / "app/__pycache__/worker.cpython-311.pyc").write_bytes(b"new bytecode")
        for name in ("run_guard", "execution_ledger", "scheduler", "remote_control", "update_config", "web_update", "report_claims"):
            (self.data / (name + ".json")).write_bytes(b"new evidence; not valid in the old schema")
        live = inventory(self.data)
        switch.rollback(self.root, self.work)
        switch.rollback(self.root, self.work)
        self.assertEqual(inventory(self.data), live)
        self.assertEqual(read_source(self.root, data=False), self.old)
        restored = inventory(self.root)
        for path, value in self.original.items():
            if path.parts[0] != "data":
                self.assertEqual(restored[path], value)
        self.assertFalse(switch.pending(self.work))
        self.assertUnrelatedIntact()

    def test_service_lease_blocks_install_and_rollback_but_not_commit(self):
        with web_lease(self.data), self.assertRaises(WebLeaseError):
            self.install()
        self.assertEqual(inventory(self.root), self.original)
        self.install()
        with web_lease(self.data), self.assertRaises(WebLeaseError):
            switch.rollback(self.root, self.work)
        self.assertTrue(switch.pending(self.work))
        switch.rollback(self.root, self.work)
        self.assertEqual(inventory(self.root), self.original)
        self.install()
        self.assertEqual(len(list(self.work.glob("backup-*"))), 2)

    def test_rejects_unpinned_noncanonical_wrong_or_incompatible_release(self):
        for tag in (OLD, "v0.4.0", "v0.5.0", "v1.4.2", DEV):
            with self.subTest(tag=tag), self.assertRaises(SnapshotError):
                self.install(tag)
        raw = web_package.encode(self.new, TAG[1:])
        for options in ({"label": "v0.4.3"}, {"pinned": "0" * 64}, {"raw": raw + b"extra"},
                        {"files": {**self.new, "data/run_guard.json": b"{}"}},
                        {"files": {**self.new, ".git_archival.txt": f"{TAG}\n{'a' * 40}\n".encode()}},
                        {"files": {**self.new, "pyproject.toml": PROJECT.replace(b"0.115", b"0.120")}}):
            with self.assertRaises(ValueError):
                self.install(**options)
        self.assertEqual(inventory(self.root), self.original)
        self.assertFalse(switch.pending(self.work))

    def test_both_images_must_be_managed_and_compilable(self):
        for key in MANAGED:
            with self.assertRaises(SnapshotError):
                self.install(files={k: v for k, v in self.new.items() if k != key})
            original = self.root / key
            original.unlink()
            with self.assertRaises(SnapshotError):
                self.install()
            original.write_bytes(self.old[key])
        with self.assertRaises(SyntaxError):
            self.install(files={**self.new, "app/candidate.py": b"return 1"})
        with self.assertRaises(SnapshotError):
            self.install(files={**self.new, "app/candidate.py": b"# coding: latin-1\n# not the reviewed codec"})
        (self.root / "app/main.py").write_bytes(b"break")
        with self.assertRaises(SyntaxError):
            self.install()
        self.assertFalse(switch.pending(self.work))

    def test_rejects_unsafe_source_data_links_git_and_wrong_directories(self):
        for workspace in (Path("relative"), self.data, self.root / "web", self.root):
            with self.assertRaises(ValueError):
                self.install(workspace=workspace)
        for name, raw in ((".git", b""), ("data/run_guard.json", b'{"phase":"running","version":1}'),
                          ("data/web_update.json", b'{"auto_install":true}'),
                          ("data/remote_control.json", b'{"config":{},"records":{"id":{"status":"PENDING"}}}'),
                          (".git_archival.txt", b"development\n")):
            path = self.root / name
            saved = path.read_bytes() if path.exists() else None
            path.write_bytes(raw)
            with self.assertRaises(ValueError):
                self.install()
            self.assertEqual(path.read_bytes(), raw)
            if saved is not None:
                path.write_bytes(saved)
            else:
                path.unlink()
        for name in ("app/main.py", "app/__pycache__/main.cpython-311.pyc", "data/update_config.json"):
            alias = self.base / "hardlink"
            alias.hardlink_to(self.root / name)
            with self.assertRaises(ValueError):
                self.install()
            alias.unlink()
        self.assertFalse(switch.pending(self.work))
        self.assertEqual(inventory(self.root), self.original)

    def test_cloned_root_workspace_or_replaced_data_and_lock_cannot_take_ownership(self):
        self.install()
        other, work = self.base / "clone", self.base / "another"
        shutil.copytree(self.root, other)
        shutil.copytree(self.work, work)
        for root, workspace in ((other, self.work), (self.root, work)):
            for action in (switch.rollback, switch.commit):
                with self.assertRaises(SnapshotError):
                    action(root, workspace)
        for path in (self.data, self.data / LOCK_NAME):
            saved = self.base / "original"
            path.rename(saved)
            if saved.is_dir():
                shutil.copytree(saved, path)
            else:
                path.touch()
            with self.assertRaises(SnapshotError):
                switch.rollback(self.root, self.work)
            path.rename(self.base / ("replacement-" + path.name))
            saved.rename(path)
        switch.rollback(self.root, self.work)
        self.assertEqual(inventory(self.root), self.original)

    def test_corrupt_pins_backup_or_image_never_authorize_a_partial_undo_or_commit(self):
        self.install()
        folder = self.point()
        for path in (self.work / "switch/pin", folder / "manifest.json", folder / "checkpoint/checkpoint.json",
                     folder / "checkpoint/0000.bin", folder / "package.zip", folder / "old/app/main.py",
                     self.root / "web/core/boot.js"):
            original = path.read_bytes()
            path.write_bytes(original + b"!")
            before = inventory(self.root)
            for action in (switch.commit, switch.rollback):
                with self.subTest(file=path.name, op=action.__name__), self.assertRaises(ValueError):
                    action(self.root, self.work)
                self.assertEqual(inventory(self.root), before)
                self.assertTrue(switch.pending(self.work))
            path.write_bytes(original)
        unexpected = self.root / "web/extra.js"
        unexpected.write_bytes(b"// unrelated change")
        with self.assertRaises(SnapshotError):
            switch.rollback(self.root, self.work)
        unexpected.unlink()
        alias = self.base / "alias"
        alias.hardlink_to(folder / "old/run.sh")
        with self.assertRaises(ValueError):
            switch.rollback(self.root, self.work)
        alias.unlink()
        switch.rollback(self.root, self.work)
        self.assertEqual(inventory(self.root), self.original)

    def test_untrusted_pointer_or_same_bytes_in_a_foreign_file_cannot_redirect_a_rename(self):
        self.install()
        marker = self.work / "switch/pin"
        original = marker.read_bytes()
        marker.write_bytes(b"../outside " + original.split(b" ")[1])
        with self.assertRaises(SnapshotError):
            switch.rollback(self.root, self.work)
        marker.write_bytes(original)
        launcher, displaced = self.root / "run.sh", self.base / "displaced"
        launcher.rename(displaced)
        launcher.write_bytes(displaced.read_bytes())
        before = inventory(self.root)
        for action in (switch.rollback, switch.commit):
            with self.assertRaises(SnapshotError):
                action(self.root, self.work)
        self.assertEqual(inventory(self.root), before)
        self.assertTrue(switch.pending(self.work))

    def test_partial_backup_or_prep_drift_never_publishes_intent(self):
        save = recovery._write
        for phase in ("0000.bin", "pin"):
            def fail(path, raw):
                save(path, raw)
                if path.name == phase:
                    if phase == "0000.bin":
                        raise OSError("simulated short write")
                    (self.data / "execution_ledger.json").write_bytes(b"new receipt")
            with patch.object(recovery, "_write", fail), self.assertRaises((OSError, SnapshotError)):
                self.install()
            self.assertFalse(switch.pending(self.work))
            self.assertEqual(read_source(self.root, data=False), self.old)
        self.assertEqual((self.data / "execution_ledger.json").read_bytes(), b"new receipt")

    def test_recheck_both_images_and_backup_before_first_live_rename(self):
        save = recovery._write
        for relative in ("checkpoint/0000.bin", "package.zip", "new/web/core/boot.js", "new/app/__pycache__"):
            def tamper(path, raw):
                save(path, raw)
                if path.name == "pin":
                    selected = path.parent.parent / relative
                    if relative.endswith("__pycache__"):
                        selected.mkdir()
                        (selected / "foreign.pyc").write_bytes(b"bytecode outside the release")
                    else:
                        selected.write_bytes(b"damaged")
            with (patch.object(recovery, "_write", tamper), patch.object(Path, "rename", side_effect=AssertionError),
                  self.assertRaises(SnapshotError)):
                self.install()
            self.assertFalse(switch.pending(self.work))
            self.assertEqual(inventory(self.root), self.original)

    def test_exception_after_actual_rename_automatically_undoes_even_an_evacuated_unit(self):
        rename = Path.rename
        for unit in ("ready", "run.sh", "web", "app"):
            def interrupt(src, dst):
                rename(src, dst)
                if src.name == unit and (src.parent == self.root or unit == "ready"):
                    raise KeyboardInterrupt
            with patch.object(Path, "rename", interrupt), self.assertRaises(KeyboardInterrupt):
                self.install()
            self.assertFalse(switch.pending(self.work))
            self.assertEqual(inventory(self.root), self.original)
            self.assertUnrelatedIntact()

    def test_second_interruption_then_fresh_rollback_reentry_at_each_boundary(self):
        rename = Path.rename

        def crash(src, dst):
            rename(src, dst)
            if src.name == "app" and (src.parent.name == "new" or dst.parent.name == "new"):
                raise OSError("lost supervisor after rename")

        with patch.object(Path, "rename", crash), self.assertRaises(OSError):
            self.install()
        self.assertTrue(switch.pending(self.work))
        self.assertFalse((self.root / "app").exists())
        with self.assertRaises(SnapshotError):
            switch.commit(self.root, self.work)
        # An unexpected occupant must not be replaced, even at a legal half-step.
        (self.root / "app").mkdir()
        with self.assertRaises(SnapshotError):
            switch.rollback(self.root, self.work)
        (self.root / "app").rmdir()

        def interrupt(src, dst):
            rename(src, dst)
            raise KeyboardInterrupt

        for _ in range(2 * (len(PROGRAM_ROOT) + 2)):
            self.assertTrue(switch.pending(self.work))
            with patch.object(Path, "rename", interrupt), self.assertRaises(KeyboardInterrupt):
                switch.rollback(self.root, self.work)
        self.assertFalse(switch.pending(self.work))
        switch.rollback(self.root, self.work)
        self.assertEqual(inventory(self.root), self.original)
        self.assertUnrelatedIntact()
