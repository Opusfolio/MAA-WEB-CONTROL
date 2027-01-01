"""Only synthetic temporary installations and release labels. Never import either tested program."""
import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from app import web_package, web_recovery as recovery, web_upgrade as upgrade
from app.run_guard import RunGuard
from app.version import _describe_version
from app.web_lock import WebLeaseError, web_lease
from app.web_snapshot import SnapshotError, digest, read_source
from test_web_build import COMMIT, DEV, TAG, fixture
from test_web_recovery import release


PROJECT = (b'[build-system]\nrequires=["setuptools"]\n[project]\nname="maa-web-control"\n'
           b'requires-python=">=3.11"\ndependencies=["fastapi>=0.115"]\n')


class WebUpgrade(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root, self.point, self.out = (self.base / k for k in ("source", "snapshot", "proof"))
        release(self.root)
        (self.root / "pyproject.toml").write_bytes(PROJECT)
        self.data = self.root / "data"
        (self.data / "profiles").mkdir(parents=True)
        self.put("profiles/private-profile", {"name": "private-profile", "tasks": [], "adb": {"address": "private-device"}})
        self.put("run_guard", {"phase": "idle", "version": 1})
        self.put("execution_ledger", {"profiles": {"a" * 64: {"daily": {"private-week": {}}}}})
        self.put("scheduler", {"enabled": True, "revision": 21, "slots": [{"time": "18:10", "enabled": True,
                              "force_start": True, "start_emulator": True, "profile_name": "private-profile"}],
                              "_runtime": {"fired": {"2026-12-25 18:10": [0]}}})
        self.put("remote_control", {"config": {"enabled": True, "user": "private-user"}, "records": {}})
        self.put("update_config", {"mirror_chyan_cdk": "private-cdk"})
        self.put("notifications", {"enabled": True, "send_daily": True, "webhook": {"url": "private-url"}})
        self.sha = recovery.create(self.root, self.point)["manifest_sha256"]
        self.pair = self.package()

    def put(self, name, value):
        (self.data / (name + ".json")).write_bytes(json.dumps(value).encode())

    def package(self, tag=TAG, commit=COMMIT, project=PROJECT, script=b"# new binary fixture"):
        files = fixture(tag)
        files[".git_archival.txt"] = f"{tag}\n{commit}\n".encode()
        files["pyproject.toml"] = project
        files["app/new_module.py"] = b'raise RuntimeError("candidate should never load")'
        files["run.sh"] = script
        raw = web_package.encode(files, _describe_version(tag))
        path = self.base / (digest(raw) + ".zip")
        path.write_bytes(raw)
        return upgrade.Upgrade(self.point, self.sha, path, digest(raw), tag)

    def rehearse(self, pair=None, plan=None):
        pair = pair or self.pair
        return upgrade.rehearse(pair, self.root, self.out, plan or upgrade.review(pair)["plan_sha256"])

    def test_review_only_uses_the_two_pinned_files_and_never_claims_live_compatibility(self):
        with web_lease(self.data), patch.object(upgrade, "web_lease", side_effect=AssertionError), \
                patch.object(recovery, "_write", side_effect=AssertionError):
            report = upgrade.review(self.pair)
            self.assertEqual(report, upgrade.review(self.pair))
        self.assertFalse(report["source_checked"] or report["runtime_checked"] or report["activated"] or report["rehearsed"])
        self.assertEqual(report["current_version"], "0.4.0-beta.1")
        self.assertEqual(report["target_commit"], COMMIT)
        self.assertTrue(report["changes"]["launchers_changed"])
        self.assertGreater(report["changes"]["added"], 0)
        self.assertEqual(report["changes"]["removed"], 1)
        self.assertNotIn("private-", json.dumps(report))
        self.assertNotIn(self.sha, json.dumps(report))
        self.assertFalse(self.out.exists())

    def test_only_synthetic_data_written_both_directions_and_only_report_retained(self):
        old = read_source(self.root)
        original, save = recovery.stage, recovery._write
        trials = []

        def inspect(path, files, recheck):
            self.assertNotIn("data/execution_ledger.json", files)
            self.assertEqual(json.loads(files["data/profiles/offline.json"]), {"name": "offline", "tasks": []})
            original(path, files, recheck)
            guard = RunGuard(path / "console/data/run_guard.json")
            self.assertTrue(guard.blocked)
            self.assertIsNone(guard.start_token)
            trials.append(files[".git_archival.txt"].splitlines()[0])

        def write(path, raw):
            self.assertTrue(path.is_relative_to(self.out))
            self.assertNotIn("private-", str(path))
            self.assertNotIn(b"private-", raw)
            save(path, raw)

        with patch.object(recovery, "stage", inspect), patch.object(recovery, "_write", write):
            report = self.rehearse()
        self.assertEqual(trials, [TAG.encode(), b"v0.4.0-beta.1"])
        self.assertEqual(list(self.out.iterdir()), [self.out / "rehearsal.json"])
        self.assertEqual(json.loads((self.out / "rehearsal.json").read_bytes()), report)
        self.assertTrue(report["source_checked"] and report["rollback_rehearsed"] and report["rehearsed"])
        self.assertFalse(report["runtime_checked"] or report["activated"])
        self.assertEqual(read_source(self.root), old)
        self.assertEqual(recovery.verify(self.point, self.sha)["web_version"], "0.4.0-beta.1")

    def test_development_wrong_channel_relabel_and_new_series_are_not_upgrade_evidence(self):
        for pair in (replace(self.package(DEV), target=TAG), self.package("v0.4.0-beta.1"), self.package("v0.3.9"), self.package("v0.4.11"),
                     self.package(commit="a" * 40), replace(self.pair, target="v0.4.0"), replace(self.pair, target="latest")):
            with self.assertRaises(SnapshotError):
                upgrade.review(pair)
        for tag in ("v0.4.0-rc.1", "v0.4.0", "v0.4.1", "v0.4.2", "v0.4.3", "v0.4.4", "v0.4.5", "v0.4.6", "v0.4.7", "v0.4.8", "v0.4.9", "v0.4.10"):
            self.assertEqual(upgrade.review(self.package(tag))["target_version"], tag[1:])

    def test_changed_dependency_declarations_block_even_with_valid_digests(self):
        for project in (PROJECT.replace(b"0.115", b"0.120"), PROJECT.replace(b"setuptools", b"other"),
                        PROJECT.split(b"dependencies=")[0], PROJECT + b'[project.optional-dependencies]\ntest=["other"]\n'):
            with self.assertRaisesRegex(SnapshotError, "依赖"):
                upgrade.review(self.package(project=project))

    def test_both_pins_are_required_and_confirmation_cannot_follow_same_label_changes(self):
        for field in ("package_sha256", "checkpoint_sha256"):
            with self.assertRaises(SnapshotError):
                upgrade.review(replace(self.pair, **{field: "0" * 64}))
        plan = upgrade.review(self.pair)["plan_sha256"]
        changed = self.package(script=b"# different launcher")
        with self.assertRaisesRegex(SnapshotError, "方案"):
            self.rehearse(changed, plan)
        self.put("profiles/private-profile", {"name": "private-profile", "display_name": "changed"})
        second = self.base / "second"
        sha = recovery.create(self.root, second)["manifest_sha256"]
        with self.assertRaisesRegex(SnapshotError, "方案"):
            self.rehearse(replace(self.pair, checkpoint=second, checkpoint_sha256=sha), plan)
        self.assertFalse(self.out.exists())

    def test_source_identity_service_lock_nesting_and_existing_outputs(self):
        plan = upgrade.review(self.pair)["plan_sha256"]
        with web_lease(self.data), self.assertRaises(WebLeaseError):
            self.rehearse(plan=plan)
        other = self.base / "other"
        shutil.copytree(self.root, other)
        with self.assertRaisesRegex(SnapshotError, "跨安装"):
            upgrade.rehearse(self.pair, other, self.out, plan)
        for path in (self.point / "x", self.root / "web/out", self.data / "out", other):
            with self.assertRaises(SnapshotError):
                upgrade.rehearse(self.pair, self.root, path, plan)
        self.assertFalse(self.out.exists())

    def test_damaged_program_cannot_be_upgraded_but_original_recovery_still_available(self):
        (self.root / "web/index.html").write_bytes(b"broken")
        with self.assertRaises(SnapshotError):
            self.rehearse()
        self.assertFalse(self.out.exists())
        result = recovery.restore(self.root, self.point, self.sha, self.out)
        self.assertTrue(result["staged"] and result["review_required"])
        self.assertFalse(result["activated"])

    def test_new_execution_blocks_rehearsal_and_real_recovery(self):
        self.put("run_guard", {"version": 1, "phase": "running"})
        with self.assertRaises(SnapshotError):
            self.rehearse()
        with self.assertRaises(SnapshotError):
            recovery.restore(self.root, self.point, self.sha, self.out)
        self.assertFalse(self.out.exists())

    def test_unknown_dispatch_is_not_a_terminal_receipt_or_a_replay_grant(self):
        files = read_source(self.root)
        files.pop("data/execution_ledger.json")
        for status in ("pending", "future-state", "", "interrupted", "dispatched"):
            row = {"scheduled_at": "2026-12-25 18:10", "slot_index": 0, "profile_name": "private-profile", "status": status}
            files["data/scheduler.json"] = json.dumps({"_runtime": {"history": [row]}}).encode()
            if status in ("interrupted", "dispatched"):
                with self.assertRaisesRegex(SnapshotError, "缺少执行标记"):
                    recovery._validate_data({k: v for k, v in files.items() if k != "data/run_guard.json"})
                recovery._validate_data(files)
                result = recovery._protect(files)
                self.assertEqual(json.loads(result["data/scheduler.json"])["_runtime"]["history"], [row])
            else:
                with self.assertRaisesRegex(SnapshotError, "定时派发"):
                    recovery._validate_data(files)

    def test_input_drift_after_second_trial_withholds_report(self):
        original = upgrade._trial
        for path in (self.data / "execution_ledger.json", self.root / "app/main.py", self.pair.package, self.point / "0001.bin"):
            old = path.read_bytes()
            self.out = self.base / ("proof-" + path.name)
            def drift(folder, *args):
                original(folder, *args)
                if folder.name == "fallback":
                    path.write_bytes(old + b"!")
            with patch.object(upgrade, "_trial", drift), self.assertRaises(SnapshotError):
                self.rehearse()
            self.assertFalse(any(self.out.iterdir()))
            path.write_bytes(old)

    def test_failure_after_first_trial_or_during_report_never_returns_success(self):
        original = recovery._write
        before = read_source(self.root)
        for i, key in enumerate(("target", "fallback", "report")):
            self.out = self.base / f"out-{i}"
            def fail(path, raw):
                original(path, raw)
                if (path.name == "main.py" and key in path.parts) or path.name == key:
                    raise OSError("private-failure")
            with patch.object(recovery, "_write", fail), self.assertRaises(OSError):
                self.rehearse()
            self.assertFalse(any(self.out.iterdir()))
            self.assertEqual(read_source(self.root), before)

    def test_revalidate_effective_protection_including_missing_update_settings(self):
        protected = recovery._protect(read_source(self.root))
        for name, field, value in (("scheduler", "enabled", True), ("scheduler", "_require_revision", False),
                                   ("adapter", "adapter", "official"), ("notifications", "send_daily", True),
                                   ("update_config", "startup_update_check", True), ("update_config", "auto_download_update_package", True)):
            key = f"data/{name}.json"
            doc = json.loads(protected[key])
            doc[field] = value
            with self.assertRaises(SnapshotError):
                recovery._validate_data({**protected, key: json.dumps(doc).encode()}, protected=True)
        del protected["data/update_config.json"]
        with self.assertRaises(SnapshotError):
            recovery._validate_data(protected, protected=True)

    def test_cli_requires_complete_confirmation_and_has_no_private_output(self):
        pins = ["--checkpoint", str(self.point), "--checkpoint-sha256", self.sha, "--package", str(self.pair.package),
                "--package-sha256", self.pair.package_sha256, "--target", TAG]
        output, errors = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            self.assertEqual(upgrade.main(["review", *pins]), 0)
            plan = json.loads(output.getvalue())["plan_sha256"]
            run = ["rehearse", *pins, "--root", str(self.root), "--output", str(self.out)]
            for options in (["--confirm-plan", plan], ["--offline"], ["--off", "--confirm-plan", plan], ["private-argument"]):
                with self.assertRaises(SystemExit):
                    upgrade.main([*run, *options])
            self.assertFalse(self.out.exists())
            with patch.object(recovery, "stage", side_effect=OSError("private-token")):
                self.assertEqual(upgrade.main([*run, "--offline", "--confirm-plan", plan]), 1)
        self.assertNotIn("private-", output.getvalue() + errors.getvalue())
        self.assertNotIn(str(self.base), output.getvalue() + errors.getvalue())
        self.assertNotIn('"rehearsed": true', output.getvalue())
