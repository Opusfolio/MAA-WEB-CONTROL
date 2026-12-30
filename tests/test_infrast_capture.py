"""No device or server required."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.infrast_capture import InfrastCapture


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, MAA_WEB_ADB_CAPTURE_DIR=str(self.root)))
        self.capture = InfrastCapture()
        self.path = self.root / "infrast-native"

    def send(self, msg, sub="InfrastDormTask", task=7, chain="Infrast"):
        self.capture.observe(msg, {"taskid": task, "taskchain": chain, "subtask": sub})

    def test_restrict_capture_to_the_current_dorm_or_assistant(self):
        self.send(20001)
        self.assertFalse(self.path.exists())
        self.send(10001)
        for bad in [dict(sub="ProcessTask"), dict(task=True), dict(task=8), dict(chain="Fight")]:
            self.send(20001, **bad)
            self.assertFalse(self.path.exists())
        self.send(20001)
        self.send(20000, "ProcessTask")
        self.assertTrue(self.path.is_dir())
        self.send(20002)
        self.assertFalse(self.path.exists())
        self.send(20001, "InfrastAssistantChangeTask")
        self.assertTrue(self.path.is_dir())
        self.send(20000, "InfrastAssistantChangeTask")
        self.assertFalse(self.path.exists())

    def test_stop_disconnect_and_drain_reset_scope(self):
        for msg in (0, 1, 2, 3, 5, 10000, 10002, 10004):
            self.send(10001)
            self.send(20001)
            self.capture.observe(msg, {"what": "Disconnect"})
            self.send(20001)
            self.assertFalse(self.path.exists())

    def test_general_adb_does_not_modify_the_host_marker(self):
        self.capture = InfrastCapture(enabled=False)
        self.send(10001)
        self.send(20001)
        self.assertFalse(self.path.exists())
        self.path.mkdir()
        self.send(10002)
        self.assertTrue(self.path.is_dir())
