"""Integration check for the separate Linux ADB host attachment. Uses mock endpoints only."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


class HostBridgeTest(unittest.TestCase):
    def test_only_exact_screencap_is_routed(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        bridge = Path(__file__).resolve().parents[1] / "tools/maa-adb-infrast.sh"
        script = bridge.read_bytes().decode("ascii")
        self.assertNotIn("\r", script)
        self.assertEqual(script.count('exec /usr/bin/adb "$@"'), 1)
        shell = "sh"
        if os.name == "nt":
            git = Path(shutil.which("git") or "git")
            shell = str(git.parent.parent / "bin/sh.exe")
        for name in ("fast", "native"):
            path = root / name
            path.write_bytes(f'#!/bin/sh\necho {name}\n'.encode())
            path.chmod(0o700)
        env = dict(os.environ, MAA_WEB_FAST_ADB_PATH="./fast", MAA_WEB_ADB_CAPTURE_DIR=".")
        (root / "bridge").write_bytes(script.replace("/usr/bin/adb", "./native").encode("ascii"))

        def invoke(*args):
            return subprocess.check_output([shell, "bridge", *args], cwd=root, text=True, env=env, timeout=10).strip()

        png = ["-s", "device", "exec-out", "screencap", "-p"]
        self.assertEqual(invoke(*png), "fast")
        marker = root / "infrast-native"
        marker.mkdir()
        self.assertEqual(invoke(*png), "native")
        for other in (png + ["file"], ["devices"], ["-s", "device", "shell", "screencap", "-p"]):
            self.assertEqual(invoke(*other), "fast")
        marker.rmdir()
        self.assertEqual(invoke(*png), "fast")


if __name__ == "__main__":
    unittest.main()
