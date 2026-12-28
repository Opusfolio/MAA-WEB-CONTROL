"""A second process must not initialize a service or read a checkpoint under maintenance."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from app.web_lock import LOCK_NAME, WebLeaseError, web_lease


class MaintenanceLease(unittest.TestCase):
    def setUp(self):
        self.data = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "data"

    def test_conflicting_process_refused_and_close_releases_without_deleting_file(self):
        script = """
from pathlib import Path
import sys
from app.web_lock import WebLeaseError, web_lease
try:
    with web_lease(Path(sys.argv[1])): pass
except WebLeaseError:
    sys.exit(21)
"""
        def attempt():
            return subprocess.run([sys.executable, "-B", "-c", script, str(self.data)],
                                  cwd=Path(__file__).resolve().parents[1], timeout=10).returncode
        with web_lease(self.data, initialize=True):
            with self.assertRaises(WebLeaseError):
                web_lease(self.data, initialize=True)
            self.assertEqual(attempt(), 21)
        self.assertEqual(attempt(), 0)
        self.assertEqual((self.data / LOCK_NAME).stat().st_size, 0)

    def test_missing_directory_and_hardlink_are_not_accepted(self):
        with self.assertRaises(WebLeaseError):
            web_lease(self.data)
        self.assertFalse(self.data.exists())
        self.data.mkdir()
        target = self.data / "private"
        target.write_bytes(b"sentinel")
        (self.data / LOCK_NAME).hardlink_to(target)
        with self.assertRaises(WebLeaseError):
            web_lease(self.data)
        self.assertEqual(target.read_bytes(), b"sentinel")
