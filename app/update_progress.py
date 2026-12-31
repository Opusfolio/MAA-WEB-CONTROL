"""Per-operation, in-memory progress shared by the worker and HTTP poller."""
from collections import deque
from threading import Lock
from time import monotonic


class UpdateProgress:
    def __init__(self, stage="check", source=""):
        self._lock = Lock()
        self._start = monotonic()
        self._samples = deque(maxlen=20)
        self._fallbacks = deque(maxlen=2)
        self.stage(stage, source=source)

    def fallback(self, source, reason, http_status=None):
        # Record only failed routes. Never keep an exception, URL or response.
        if source not in ("CNB", "GHProxy", "GithubTree"):
            return
        if reason not in ("unavailable", "timeout", "network", "rate_limited", "policy",
                          "http", "invalid_package", "invalid_response"):
            reason = "unavailable"
        item = dict(source=source, reason=reason)
        if type(http_status) is int and 100 <= http_status <= 599:
            item["http_status"] = http_status
        with self._lock:
            self._fallbacks.append(item)

    def routes(self):
        with self._lock:
            return {"fallbacks": [row.copy() for row in self._fallbacks]} if self._fallbacks else {}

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
