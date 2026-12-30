"""Per-operation, in-memory progress shared by the worker and HTTP poller."""
from collections import deque
from threading import Lock
from time import monotonic


class UpdateProgress:
    def __init__(self, stage="check", source=""):
        self._lock = Lock()
        self._start = monotonic()
        self._samples = deque(maxlen=20)
        self.stage(stage, source=source)

    def stage(self, stage, *, source="", total=None, offset=0, attempt=None):
        with self._lock:
            self._stage = stage
            self._source = source or getattr(self, "_source", "")
            self._attempt = attempt or getattr(self, "_attempt", 1)
            self._total = total
            self._bytes = offset
            self._samples.clear()
            self._samples.append((monotonic(), offset))

    def received(self, count):
        with self._lock:
            self._bytes = count
            now = monotonic()
            if now - self._samples[-1][0] >= 0.5:
                self._samples.append((now, count))

    def snapshot(self):
        with self._lock:
            now = monotonic()
            while len(self._samples) > 1 and now - self._samples[0][0] > 10:
                self._samples.popleft()
            then, start = self._samples[0]
            speed = (int((self._bytes - start) / max(0.5, now - then))
                     if now - self._samples[-1][0] < 10 else 0)
            return dict(stage=self._stage, source=self._source, attempt=self._attempt,
                        downloaded=self._bytes, total=self._total, speed=speed,
                        elapsed=int(now - self._start))
