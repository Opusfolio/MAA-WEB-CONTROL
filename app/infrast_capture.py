"""Opt-in Linux ADB bridge. The host owns the directory and both executables."""
import os
from pathlib import Path


class InfrastCapture:
    """Tell the fast ADB wrapper when a compressed frame is unsafe for recognition."""

    def __init__(self, *, enabled: bool = True):
        folder = os.environ.get("MAA_WEB_ADB_CAPTURE_DIR") if enabled else None
        self.marker = Path(folder) / "infrast-native" if folder and os.path.isabs(folder) else None
        self.task = None

    def reset(self):
        self.task = None
        if self.marker:
            try:
                self.marker.rmdir()
            except FileNotFoundError:
                pass

    def observe(self, msg, outer):
        if not self.marker:
            return
        if (msg in (0, 1, 3, 5, 10000, 10001, 10002, 10004)
                or msg == 2 and isinstance(outer, dict) and outer.get("what") in ("Disconnect", "ResolutionChanged")):
            self.reset()
            if msg == 10001 and isinstance(outer, dict) and outer.get("taskchain") == "Infrast":
                key = outer.get("taskid")
                if type(key) is int and key > 0:
                    self.task = key
            return
        if (self.task is None or not isinstance(outer, dict) or outer.get("taskchain") != "Infrast"
                or type(outer.get("taskid")) is not int or outer["taskid"] != self.task):
            return
        if outer.get("subtask") in ("InfrastDormTask", "InfrastAssistantChangeTask"):
            if msg == 20001:
                self.marker.mkdir(mode=0o700, exist_ok=True)
            elif msg in (20000, 20002) and self.marker.is_dir():
                self.marker.rmdir()
