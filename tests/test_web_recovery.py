"""New temporary trees, synthetic labels, no app.main, external requests, device or installation."""
import asyncio
import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from app import web_recovery as recovery, web_snapshot as snapshot
from app.backup import BackupError
from app.notice_claims import NoticeClaims
from app.remote_control import RemoteControlService
from app.run_guard import ReviewRequired, RunGuard
from app.run_reports import RunReports, read_run_history
from app.schedule_snapshots import make_snapshot
from app.scheduler import SchedulerConflict, SchedulerService
from app.update_service import UpdateService
from app.version import _web_version
from app.web_lock import LOCK_NAME, WebLeaseError, web_lease


def encoded(doc):
    return json.dumps(doc, ensure_ascii=False).encode()


def release(folder, tag="v0.4.0-beta.1"):
    files = {name: b"# source\n" for name in snapshot._REQUIRED}
    files.update({
        ".git_archival.txt": (tag + "\n" + "a" * 40 + "\n").encode(),
        "pyproject.toml": b'[project]\nname="maa-web-control"\nrequires-python=">=3.11"\n',
        "app/main.py": b'from .runner import Service\nraise RuntimeError("never run a selected release")\n',
        "web/index.html": b'<link href="styles/test.css"><script src="core/boot.js"></script>',
        "web/styles/test.css": b'body{}', "web/core/boot.js": b'throw Error("never run this");',
    })
    for name, raw in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(raw)
    return files


class WebRecovery(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root, self.checkpoint, self.out = [self.base / name for name in ("original", "point", "new")]
        self.program = release(self.root)
        self.data = self.root / "data"
        self.profile = {"name":"private-id", "adb":{"address":"private-device"},
                        "tasks":[{"id":"a", "type":"StartUp", "enabled":True}]}
        key, record = make_snapshot(0, self.profile)
        self.schedule = {"enabled":True, "revision":42, "slots":[{"enabled":True, "time":"18:05",
                         "profile_name":"private-id", "snapshot_id":key, "force_start":True, "start_emulator":True}],
                         "emulator_launch":{"enabled":True, "command":"private-launch"},
                         "post_action":{"type":"run_command", "command":"private-command"},
                         "_runtime":{"fired":{"2026-12-27 18:05":[0]}}, "_snapshots":{key:record}}
        self.docs = {"profiles/private-id.json":self.profile, "scheduler.json":self.schedule,
                     "notifications.json":{"enabled":True, "send_daily":True, "send_dispatch":True, "send_advance":True,
                                           "send_anomalies":True, "report_profile":"private-id", "report_identity":"a"*64},
                     "adapter.json":{"adapter":"official", "core_dir":"private-core"},
                     "remote_control.json":{"config":{"enabled":True, "poll_url":"private-remote"},
                                            "records":{"old":{"kind":"LinkStart", "status":"SUCCESS", "reported":True}}},
                     "update_config.json":{"mirror_chyan_cdk":"private-cdk", "auto_install_update_package":True},
                     "inference.json":{"backend":"cpu"}, "runner_config.json":{"task_timeout_minutes":30},
                     "run_history.json":{"version":1, "runs":[]}, "execution_ledger.json":{"profiles":{"a"*64:{}}},
                     "run_guard.json":{"version":1, "phase":"idle"}, "tools_state.json":{"_profiles":{}}}
        for name, doc in self.docs.items():
            self.put(name, doc)
        self.when = datetime(2026, 12, 28, tzinfo=timezone.utc)
        self.assertTrue(NoticeClaims(self.data / "report_claims.json").claim("daily", "a"*64, "2026-12-27", self.when))

    def put(self, name, value):
        path = self.data / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(encoded(value))

    def record(self):
        return {f.relative_to(self.root):f.read_bytes() for f in self.root.rglob("*") if f.is_file() and f.name != LOCK_NAME}

    def create(self):
        return recovery.create(self.root, self.checkpoint)["manifest_sha256"]

    def restore(self, sha):
        return recovery.restore(self.root, self.checkpoint, sha, self.out)

    def test_rollback_recreates_the_pair_in_quarantine_with_receipts_but_not_consent(self):
        self.put("runtime/not-part-of-checkpoint.json", {"secret":"private-logs"})
        self.put("resource_overrides/test.json", {})
        original = self.record()
        sha = self.create()
        self.assertEqual(original, self.record())
        self.assertEqual(recovery.verify(self.checkpoint, sha)["web_version"], "0.4.0-beta.1")
        self.assertFalse(any(item.suffix not in (".bin", ".json") for item in self.checkpoint.iterdir()))
        self.assertNotIn(b"private-logs", b"".join(item.read_bytes() for item in self.checkpoint.iterdir()))
        (self.root / "app/main.py").write_bytes(b"damaged installation")
        (self.root / "web/core/boot.js").unlink()
        broken = self.record()
        result = self.restore(sha)
        self.assertEqual(result, {"web_version":"0.4.0-beta.1", "staged":True, "activated":False, "review_required":True})
        self.assertEqual(self.record(), broken)
        root = self.out / "console"
        self.assertEqual(_web_version(root), "0.4.0-beta.1")
        for name, raw in self.program.items():
            self.assertEqual((root / name).read_bytes(), raw)
        data = root / "data"
        def doc(name):
            return json.loads((data / (name+".json")).read_bytes())
        for name in ["profiles/private-id.json", "run_history.json", "execution_ledger.json", "tools_state.json",
                     "inference.json", "runner_config.json", "report_claims.json"]:
            self.assertEqual((data / name).read_bytes(), (self.data / name).read_bytes())
        self.assertFalse(NoticeClaims(data / "report_claims.json").claim("daily", "a"*64, "2026-12-27", self.when))
        self.assertFalse((data / "runtime").exists())
        guard = RunGuard(data / "run_guard.json")
        self.assertIsNone(guard.start_token)
        self.assertEqual(guard.review(idle=True)["reason"], "unknown")
        with self.assertRaises(ReviewRequired):
            guard.begin()
        scheduler = SchedulerService(Mock(), data / "scheduler.json", guard=guard)
        scheduler.check_readable()
        with self.assertRaises(SchedulerConflict):
            scheduler.forecast(42)
        self.assertFalse(scheduler.config.enabled or scheduler.config.emulator_launch.enabled)
        self.assertEqual(scheduler.config.post_action.type, "none")
        self.assertFalse(any(slot.enabled or slot.force_start or slot.start_emulator for slot in scheduler.config.slots))
        self.assertTrue(doc("scheduler")["_require_revision"])
        for key in ["_runtime", "_snapshots"]:
            self.assertEqual(doc("scheduler")[key], self.schedule[key])
        self.assertEqual(doc("adapter"), {"adapter":"dry-run", "core_dir":""})
        remote = RemoteControlService(data / "remote_control.json", Mock(), Mock(), Mock())
        self.assertFalse(remote.config.enabled or remote.state["last_error"])
        self.assertEqual(doc("remote_control")["records"], self.docs["remote_control.json"]["records"])
        with patch("app.remote_control.asyncio.to_thread", side_effect=AssertionError):
            asyncio.run(remote.poll_once())
            asyncio.run(remote._report_pending(remote.config))
        for key in ["enabled", "send_daily", "send_dispatch", "send_anomalies", "send_advance", "report_profile", "report_identity"]:
            self.assertFalse(doc("notifications")[key])
        update = UpdateService(data / "update_config.json", data / "update_cache", Mock(), Mock())
        for key in ["startup_update_check", "scheduled_update_check", "auto_download_update_package", "auto_install_update_package"]:
            self.assertFalse(getattr(update.config, key))
        if os.name == "posix":
            self.assertEqual((data / "profiles/private-id.json").stat().st_mode & 0o077, 0)
            self.assertEqual((root / "run.sh").stat().st_mode & 0o777, 0o700)

    def test_initial_install_missing_optional_configs_never_inherits_automatic_update_defaults(self):
        for path in self.data.glob("*.json"):
            path.unlink()
        self.restore(self.create())
        data = self.out / "console/data"
        self.assertTrue(RunGuard(data / "run_guard.json").blocked)
        self.assertFalse(json.loads((data / "update_config.json").read_bytes())["startup_update_check"])

    def test_service_or_another_tool_excludes_create_and_restore(self):
        with web_lease(self.data), self.assertRaises(WebLeaseError):
            self.create()
        self.assertFalse(self.checkpoint.exists())
        sha = self.create()
        with web_lease(self.data), self.assertRaises(WebLeaseError):
            self.restore(sha)
        self.assertFalse(self.out.exists())

    def test_uncertain_run_marker_and_pending_dispatch_never_get_cleared(self):
        guard = self.data / "run_guard.json"
        guard.unlink()
        with self.assertRaises(snapshot.SnapshotError):
            self.create()
        for invalid in [b'{"version":1,"phase":"idle","phase":"idle"}', b'{"version":true,"phase":"idle"}',
                        b'{"version":1,"phase":"running"}',b'{"version":1,"phase":"review"}']:
            guard.write_bytes(invalid)
            with self.assertRaises(ValueError):
                self.create()
            self.assertEqual(guard.read_bytes(), invalid)
        self.put("run_guard.json", self.docs["run_guard.json"])
        self.schedule["_runtime"]["history"] = [dict(status="pending", slot_index=0, profile_name="private-id",
                                                    scheduled_at="2026-12-27 18:05")]
        self.put("scheduler.json", self.schedule)
        with self.assertRaisesRegex(snapshot.SnapshotError, "派发"):
            self.create()
        self.assertFalse(self.checkpoint.exists())

    def test_running_report_is_read_without_converting_it_to_interrupted(self):
        path = self.data / "run_history.json"
        RunReports(path, Mock(), now=lambda:self.when).begin("a"*32, "b"*64, "2026-12-28", [], source="queue", simulated=True)
        before = path.read_bytes()
        self.assertEqual(read_run_history(before)[0]["status"], "running")
        with self.assertRaisesRegex(snapshot.SnapshotError, "战报"):
            self.create()
        self.assertEqual(path.read_bytes(), before)

    def test_remote_outbox_requires_positive_acknowledgement_even_when_polling_is_disabled(self):
        for row in [{"status":"PENDING", "reported":True}, {"status":"FAILED", "reported":False},
                    {"status":"SUCCESS"}, {"status":"SUCCESS", "reported":1}]:
            doc = {"config":{"enabled":False}, "records":{"command":row}}
            self.put("remote_control.json", doc)
            with self.assertRaisesRegex(snapshot.SnapshotError, "远控"):
                self.create()
            self.assertEqual((self.data / "remote_control.json").read_bytes(), encoded(doc))
        self.assertFalse(self.checkpoint.exists())

    def test_source_change_or_different_install_with_identical_data_stops_before_staging(self):
        sha = self.create()
        second = self.base / "copy"
        shutil.copytree(self.root, second)
        with self.assertRaisesRegex(snapshot.SnapshotError, "跨安装"):
            recovery.restore(second, self.checkpoint, sha, self.out)
        for name in ("run_guard.json", "execution_ledger.json", "scheduler.json", "report_claims.json", "profiles/private-id.json"):
            path = self.data / name
            old = path.read_bytes()
            for change in (b"new", None):
                if change is None:
                    path.unlink()
                else:
                    path.write_bytes(change)
                with self.assertRaises(snapshot.SnapshotError):
                    self.restore(sha)
                self.assertFalse(self.out.exists())
                path.write_bytes(old)
        self.put("profiles/next.json", {"name":"next"})
        with self.assertRaises(snapshot.SnapshotError):
            self.restore(sha)
        self.assertFalse(self.out.exists())

    def test_recheck_before_manifest_and_before_publish_detects_changes(self):
        save = recovery._write
        def alter(path, raw):
            save(path, raw)
            if path.name in ("0001.bin", "main.py"):
                self.put("run_guard.json", {"version":1, "phase":"running"})
        with patch.object(recovery, "_write", alter), self.assertRaises(snapshot.SnapshotError):
            self.create()
        self.assertFalse((self.checkpoint / "checkpoint.json").exists())
        self.put("run_guard.json", self.docs["run_guard.json"])
        self.checkpoint = self.base / "other-point"
        sha = self.create()
        with patch.object(recovery, "_write", alter), self.assertRaises(snapshot.SnapshotError):
            self.restore(sha)
        self.assertFalse(any(self.out.iterdir()))

    def test_partial_disk_failure_or_interruption_never_switches_or_exposes_console(self):
        sha = self.create()
        original, save = self.record(), recovery._write
        for i, error in enumerate((OSError("private-disk"), KeyboardInterrupt())):
            self.out = self.base / f"failure-{i}"
            def fail(path, raw):
                save(path, raw)
                if path.name == "main.py":
                    raise error
            with patch.object(recovery, "_write", fail), self.assertRaises(type(error)):
                self.restore(sha)
            self.assertFalse(any(self.out.iterdir()))
            self.assertEqual(original, self.record())
            self.assertTrue(recovery.verify(self.checkpoint, sha))
        self.out = self.base / "failed-rename"
        with patch.object(Path, "rename", side_effect=PermissionError), self.assertRaises(PermissionError):
            self.restore(sha)
        self.assertFalse(any(self.out.iterdir()))

    def test_missing_untrusted_modified_or_extra_members_fail_closed(self):
        sha = self.create()
        with self.assertRaises(snapshot.SnapshotError):
            self.restore("0"*64)
        blob = self.checkpoint / "0000.bin"
        before = blob.read_bytes()
        blob.write_bytes(before + b"!")
        with self.assertRaises(snapshot.SnapshotError):
            self.restore(sha)
        blob.write_bytes(before)
        extra = self.checkpoint / "other"
        extra.touch()
        with self.assertRaises(snapshot.SnapshotError):
            self.restore(sha)
        extra.unlink()
        blob.unlink()
        with self.assertRaises(snapshot.SnapshotError):
            self.restore(sha)
        self.assertFalse(self.out.exists())

    def test_pinned_manifest_still_cannot_address_arbitrary_paths(self):
        self.create()
        path = self.checkpoint / "checkpoint.json"
        meta = json.loads(path.read_bytes())
        for bad in ("../escape", "/app/x.py", "web/../escape.js", "web/a.js:stream", "app/CON.py", "data/profiles/aux.json",
                    "web/.. /boot.js", "data/token.txt", "web/data.json", "app/patch.pth", "app/a\\b.py", "web/img.png"):
            raw = encoded({**meta,"files":{bad:"0"*64}})
            path.write_bytes(raw)
            with self.assertRaises(ValueError):
                self.restore(snapshot.digest(raw))
        self.assertFalse(self.out.exists())

    def test_rejects_links_oversize_unknown_files_nested_outputs_and_worktrees(self):
        with self.assertRaises(snapshot.SnapshotError):
            recovery.create(self.root, self.data / "point")
        with self.assertRaises(snapshot.SnapshotError):
            recovery.create(self.root, self.root / "web/point")
        with patch.object(snapshot, "MAX_BYTES", 1), self.assertRaises(snapshot.SnapshotError):
            self.create()
        (self.root / ".git").touch()
        with self.assertRaises(snapshot.SnapshotError):
            self.create()
        (self.root / ".git").unlink()
        foreign = self.data / "unknown.json"
        foreign.touch()
        with self.assertRaises(snapshot.SnapshotError):
            self.create()
        foreign.unlink()
        (self.root / "app/another.py").hardlink_to(self.root / "app/main.py")
        with self.assertRaises(BackupError):
            self.create()
        self.assertFalse(self.checkpoint.exists())

    def test_legacy_quota_is_preserved_in_checkpoint_but_not_reenabled_in_clone(self):
        self.put('daily_rock_quota.json', {'enabled': True, 'daily_target': 4})
        files = snapshot.read_source(self.root)
        self.assertIn('data/daily_rock_quota.json', files)
        recovery._review(files)
        self.assertNotIn('data/daily_rock_quota.json', recovery._protect(files))

    def test_release_layout_and_snapshot_integrity_are_not_inferred_from_folder_names(self):
        for name, raw in ((".git_archival.txt",b'v0.4.0-beta.1-3-gabcdef123456\n'+b'a'*40+b'\n'),
                          (".git_archival.txt",b'v0.4.10\n'+b'a'*40+b'\n'), (".git_archival.txt",b'v0.4.0\n'+b'a'*41+b'\n'),
                          (".git_archival.txt",b'\n'+b'a'*40+b'\n'), ("pyproject.toml",b'[project]\nname="other"'),
                          ("app/runner.py", b'from .missing import Service'), ("web/index.html",b'<script src="private"></script>')):
            path = self.root / name
            path.write_bytes(raw)
            with self.assertRaises(snapshot.SnapshotError):
                self.create()
            path.write_bytes(self.program[name])
        next(iter(self.schedule["_snapshots"].values()))["profile"]["name"] = "tampered"
        self.put("scheduler.json", self.schedule)
        with self.assertRaises(BackupError):
            self.create()
        self.assertFalse(self.checkpoint.exists())

    def test_no_overwrite_even_if_existing_directory_is_empty(self):
        sha = self.create()
        with self.assertRaises(snapshot.SnapshotError):
            self.create()
        self.out.mkdir()
        with self.assertRaises(snapshot.SnapshotError):
            self.restore(sha)
        self.assertFalse(any(self.out.iterdir()))

    def test_cli_explicit_acknowledgements_and_private_output(self):
        args = [str(self.checkpoint), "--root", str(self.root)]
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            with self.assertRaises(SystemExit):
                recovery.main(["create", *args])
            self.assertFalse(self.checkpoint.exists())
            self.assertEqual(recovery.main(["create", *args, "--offline"]), 0)
            sha = json.loads(stdout.getvalue())["manifest_sha256"]
            command = ["restore", *args, "--offline", "--sha256", sha, "--output", str(self.out)]
            with self.assertRaises(SystemExit):
                recovery.main(command)
            with patch.object(recovery, "_write", side_effect=OSError("private-cdk")):
                self.assertEqual(recovery.main([*command,"--confirm-restore"]), 1)
        self.assertNotIn("private-", stdout.getvalue() + stderr.getvalue())
        self.assertNotIn(str(self.base), stdout.getvalue() + stderr.getvalue())
        self.assertNotIn('"activated": true', stdout.getvalue())
