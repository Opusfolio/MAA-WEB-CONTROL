"""Synthetic Git/export, strict offline checks and private source ZIPs. No real Git or browser."""
import io
import json
import os
import subprocess
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import bundle_checks
from app import web_build as build, web_package as package, web_snapshot as snapshot
from app.version import _web_version


COMMIT = "ab" * 20
TAG = "v0.4.0-beta.2"
DEV = f"v0.4.0-beta.1-12-g{COMMIT[:12]}"
VERSION = "0.4.0-beta.2.dev12+g" + COMMIT[:12]


def fixture(label=DEV):
    members = {name: b"# fixture\n" for name in package._ESSENTIAL | snapshot._REQUIRED}
    members.update({".git_archival.txt": f"{label}\n{COMMIT}\n".encode(),
                    "pyproject.toml": b'[project]\nname="maa-web-control"\nrequires-python=">=3.11"\n',
                    "web/index.html": b'<script src="core/boot.js"></script>',
                    "app/main.py": b'raise AssertionError("never run")', "web/core/boot.js": b"throw Error('never run')"})
    return members


def browser_lines():
    return [json.dumps(dict(viewport=screen, checks=5, hits=10, issues=[])).encode() for screen in build._SCREENS] + [
        b"23 local fixture paths; 0 console/resource errors"]


class WebPackage(unittest.TestCase):
    def test_stored_reproducible_zip_with_unix_permissions_and_matching_version(self):
        for label, expected, kind in ((DEV, VERSION, "development"), (TAG, TAG[1:], "release")):
            files = fixture(label)
            raw = package.encode(files, expected)
            self.assertEqual(raw, package.encode(dict(reversed(list(files.items()))), expected))
            info, verified = package.decode(raw, snapshot.digest(raw))
            self.assertEqual(verified, files)
            self.assertEqual((info["web_version"], info["kind"], info["commit"]), (expected, kind, COMMIT))
            with zipfile.ZipFile(io.BytesIO(raw)) as archive, tempfile.TemporaryDirectory() as directory:
                for member in archive.infolist():
                    self.assertEqual(member.external_attr >> 16, 0o100755 if member.filename.endswith("/run.sh") else 0o100644)
                archive.extractall(directory)  # Only the verified synthetic archive above.
                self.assertEqual(_web_version(next(Path(directory).iterdir())), expected)
            if kind == "development":
                with self.assertRaises(snapshot.SnapshotError):
                    snapshot.program_version(files)

    def test_unpinned_or_changed_zip_fails_before_parsing(self):
        raw = package.encode(fixture(), VERSION)
        with patch.object(zipfile, "ZipFile", side_effect=AssertionError), self.assertRaises(snapshot.SnapshotError):
            package.decode(raw + b"!", snapshot.digest(raw))

    def test_even_rehashed_extra_metadata_symlinks_and_nonstandard_containers_are_rejected(self):
        raw = package.encode(fixture(), VERSION)
        modified = io.BytesIO()
        with zipfile.ZipFile(modified, "w") as z:
            for name, content in fixture().items():
                entry = zipfile.ZipInfo(f"MAA-WEB-CONTROL-{VERSION}/{name}")
                entry.external_attr = (0o120777 if name == "app/main.py" else 0o100644) << 16
                z.writestr(entry, content)
        for bad in (raw + b"extra", b"prefix" + raw, package.encode(fixture(), TAG), modified.getvalue()):
            with self.assertRaises(snapshot.SnapshotError):
                package.decode(bad, snapshot.digest(bad))

    def test_unknown_paths_runtime_data_aliases_and_oversize_are_not_allowed(self):
        for name in ("data/run_guard.json", "data/profiles/account.json", "app/config.json", "web/.env", "tests/tmp.py",
                     "app/Main.py", "app/CON.py", "../test", "docs/../../hidden.md", "LICENSE:other", "web/b\\a.js"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                # Windows ZipInfo normalizes backslashes at write time. Inject the
                # original spelling into both headers so the reader actually sees it.
                portable = name.replace("\\", "/")
                raw = package.encode({**fixture(), portable: b"private"}, VERSION).replace(portable.encode(), name.encode())
                package.decode(raw, snapshot.digest(raw))
        raw = package.encode(fixture(), VERSION)
        with patch.object(package, "MAX_FILE", 5), self.assertRaises(snapshot.SnapshotError):
            package.decode(raw, snapshot.digest(raw))

    def test_metadata_hash_label_and_required_inputs_are_mandatory(self):
        for label in (DEV + "-dirty", DEV[:-1] + "f", TAG + "-0-g" + COMMIT[:12], "", "bad", "v0.4.0-rc.01"):
            with self.assertRaises(snapshot.SnapshotError):
                package.identity(fixture(label))
        for name in ("LICENSE.spdx", "app/main.py", "tests/browser_smoke.cjs", "tests/bundle_checks.py", "docs/user-guide.md"):
            files = fixture()
            del files[name]
            with self.assertRaises(snapshot.SnapshotError):
                package.identity(files)


class BundleGates(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root, self.out = self.base / "checkout", self.base / "output"
        (self.root / ".git").mkdir(parents=True)
        self.enterContext(patch.object(build, "ROOT", self.root))
        self.label, self.status, self.shallow = DEV, b"", b"false"
        self.git = self.enterContext(patch.object(build, "_git", side_effect=self.mock_git))

    def mock_git(self, *args):
        if args[0] == "status":
            return self.status
        if args[0] == "rev-parse":
            return self.shallow if args[1] == "--is-shallow-repository" else COMMIT.encode()
        if args[0] == "describe":
            return self.label.encode()
        self.assertIn(COMMIT, args)
        files = fixture(self.label)
        files.update({"tools/maa-adb-infrast.sh": b"#!/bin/sh\n", "tests/test_adb_host.py": b"# host test\n"})
        if args[0] == "ls-tree":
            executable = {"run.sh", "tools/maa-adb-infrast.sh"}
            return b"".join(f"{100755 if name in executable else 100644} blob {COMMIT} {len(raw)}\t{name}\0".encode()
                            for name, raw in files.items())
        self.assertEqual(args[0], "archive")
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as archive:
            archive.comment = COMMIT.encode()
            for name, raw in files.items():
                archive.writestr(name, raw)
        return out.getvalue()

    def test_build_uses_only_pinned_export_and_publishes_local_evidence_last(self):
        (self.root / "data").mkdir()
        (self.root / "data/secret").write_bytes(b"private-value")
        def gate(work, files):
            self.assertEqual(files, fixture())
            self.assertFalse((self.out / "verified").exists())
            return {"full": 12}
        with patch.object(build, "_gates", gate):
            result = build.build(self.out, COMMIT)
        ready = self.out / "verified"
        self.assertEqual(json.loads((ready / "checks.json").read_bytes()), result)
        self.assertFalse(result["published"])
        self.assertEqual(result["kind"], "development")
        archive = next(ready.glob("*.zip"))
        self.assertEqual(next(ready.glob("*.sha256")).read_bytes(), f"{result['sha256']}  {archive.name}\n".encode())
        self.assertNotIn(b"private-value", archive.read_bytes())
        with patch.object(build, "_gates", side_effect=AssertionError), patch.object(build, "_git", side_effect=AssertionError):
            with redirect_stdout(io.StringIO()) as stdout:
                self.assertEqual(build.main(["verify", str(archive), "--sha256", result["sha256"]]), 0)
            self.assertNotIn("checks", json.loads(stdout.getvalue()))
        with self.assertRaises(snapshot.SnapshotError):
            build.build(self.out, COMMIT)

    def test_dirty_shallow_unpinned_tag_mismatch_and_wrong_commit_cannot_build(self):
        for commit, label, tag, dirty, shallow in (("HEAD", DEV, None, b"", b"false"), (COMMIT, TAG, None, b"", b"false"),
                ("b"*40, DEV, None, b"", b"false"), (COMMIT, DEV, TAG, b"", b"false"), (COMMIT, DEV, None, b"?", b"false"),
                (COMMIT, DEV, None, b"", b"true"), (COMMIT, TAG, "v0.4.0", b"", b"false")):
            self.label, self.status, self.shallow = label, dirty, shallow
            with self.assertRaises(snapshot.SnapshotError):
                build.build(self.out, commit, tag)
            self.assertFalse(self.out.exists())
        self.label = TAG
        with patch.object(build, "_gates", return_value={"full": 8}):
            self.assertEqual(build.build(self.out, COMMIT, TAG)["kind"], "release")

    def test_checkout_link_or_unknown_path_stops_before_git_archive(self):
        for mode, path in ((120000, "app/test.py"), (100644, "tests/.env"), (100755, "app/run.py"),
                           (120000, "tools/maa-adb-infrast.sh"), (100755, "tools/other.sh")):
            self.git.side_effect = None
            self.git.return_value = f"{mode} blob {COMMIT} 3\t{path}\0".encode()
            with self.assertRaises(snapshot.SnapshotError):
                build._export(COMMIT, DEV)
            self.assertEqual(self.git.call_args.args[0], "ls-tree")

    def test_failed_or_interrupted_checks_and_head_drift_leave_no_verified_output(self):
        def change(*args):
            self.status = b" M web/index.html"
            return {"full": 1}
        for i, effect in enumerate([KeyboardInterrupt(), PermissionError(), change]):
            out = self.base / f"trouble-{i}"
            with patch.object(build, "_gates", side_effect=effect), self.assertRaises((KeyboardInterrupt, OSError, ValueError)):
                build.build(out, COMMIT)
            self.assertFalse(any(out.iterdir()))

    def test_environment_has_private_home_no_tokens_proxy_core_or_arbitrary_commands(self):
        with patch.dict(os.environ, {k: "private" for k in ("MAA_CORE_DIR", "MAA_WEB_TOKEN", "MAA_TEST_CHROME", "HOME",
                                                           "MAA_WEB_ALLOW_ARBITRARY_SHELL", "HTTPS_PROXY", "NODE_OPTIONS")}):
            env = build._environment(self.base)
        self.assertNotIn("private", env.values())
        for name in ("HOME", "LOCALAPPDATA", "APPDATA", "XDG_CONFIG_HOME"):
            self.assertTrue(Path(env[name]).is_relative_to(self.base) and Path(env[name]).is_dir())
            self.assertFalse(Path(env["TEMP"]).is_relative_to(env[name]))
        self.assertNotEqual(env["LOCALAPPDATA"], env["APPDATA"])
        self.assertFalse(bundle_checks.permitted("socket.connect", (None, ("example.invalid", 80))))
        self.assertFalse(bundle_checks.permitted("subprocess.Popen", ("adb", ["adb", "devices"])))
        self.assertFalse(bundle_checks.permitted("import", ("app.main",)))
        for command, line, extra in (("cmd.exe", 'cmd.exe /c "cmd /c exit 7"', 'cmd.exe /c "cmd /c exit 7 & extra"'),
                                     ("sh", ["sh", "-c", "echo hello-from-post-action"],
                                      ["sh", "-c", "echo hello-from-post-action; extra"])):
            self.assertTrue(bundle_checks.permitted("subprocess.Popen", (command, line)))
            self.assertFalse(bundle_checks.permitted("subprocess.Popen", (command, extra)))

    def test_no_skip_missing_count_timeout_or_unreported_success(self):
        skipped = unittest.FunctionTestCase(lambda: self.skipTest("synthetic"))
        for tests in ([], [skipped], [unittest.FunctionTestCase(lambda: self.fail("synthetic"))]):
            with self.assertRaises(RuntimeError):
                bundle_checks.run_suite(unittest.TestSuite(tests))
        responses = [b'{}', *(json.dumps(dict(version=VERSION, full=n)).encode() for n in [0, True]),
                     subprocess.TimeoutExpired("private", 300)]
        for i, response in enumerate(responses):
            self.out = self.base / str(i)
            with (patch.dict(os.environ, MAA_TEST_CHROME=str(Path(__file__).resolve())),
                  patch.object(build.shutil, "which", return_value="node"),
                  patch.object(build.subprocess, "check_output", side_effect=[b"22", response]),
                  redirect_stderr(io.StringIO()), self.assertRaises(snapshot.SnapshotError)):
                build.build(self.out, COMMIT)
            self.assertFalse((self.out / "verified").exists())

    def test_wrong_tested_version_partial_syntax_or_mutated_source_stops_publication(self):
        files = fixture()
        for stage in ("version", "syntax", "changed", "ok"):
            def fake_check(args, *, cwd, **kwargs):
                if args[-1] == "full":
                    return json.dumps(dict(version=TAG[1:] if stage == "version" else VERSION, full=11)).encode()
                if args[-1] == "selected":
                    return json.dumps(dict(version=VERSION, selected=8,
                                           python=sum(k.endswith(".py") for k in files),
                                           javascript=1 if stage == "syntax" else 3)).encode()
                if args[-1] == "tests/browser_smoke.cjs":
                    if stage == "changed":
                        (cwd / "app/main.py").write_bytes(b"changed")
                    return b"\n".join(browser_lines())
                return b"22"

            out = self.base / stage
            with (patch.dict(os.environ, MAA_TEST_CHROME=str(Path(__file__).resolve())),
                  patch.object(build.shutil, "which", return_value="node"),
                  patch.object(build.subprocess, "check_output", side_effect=fake_check), redirect_stderr(io.StringIO())):
                if stage == "ok":
                    self.assertEqual(build.build(out, COMMIT)["checks"]["screens"], 8)
                else:
                    with self.assertRaises(snapshot.SnapshotError):
                        build.build(out, COMMIT)
                    self.assertFalse((out / "verified").exists())

    def test_browser_requires_every_viewport_and_a_clean_summary(self):
        lines = browser_lines()
        self.assertEqual(build._browser_report(b"\n".join(lines)), dict(checks=40, hits=80, screens=8, fixture_paths=23))
        for bad in (lines[:-1], [*lines[1:3], *lines[2:]], [*lines[:-1], lines[-1].replace(b"0 console", b"1 console")],
                    [lines[0].replace(b"[]", b'["bad"]'), *lines[1:]]):
            with self.assertRaises(snapshot.SnapshotError):
                build._browser_report(b"\n".join(bad))

    def test_cli_requires_consent_does_not_echo_paths_or_tool_output(self):
        args = ["build", str(self.out), "--commit", COMMIT]
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            with self.assertRaises(SystemExit):
                build.main(args)
            with patch.object(build, "_gates", side_effect=OSError("private-canary")):
                self.assertEqual(build.main(args + ["--offline"]), 1)
        self.assertNotIn("private-canary", output.getvalue())
        self.assertNotIn(str(self.base), output.getvalue())
