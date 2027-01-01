"""Explicit, single-use feedback on a resolved online operation."""

import json
import secrets
import threading
import time
from collections import OrderedDict
from urllib import request

from .copilot_files import decode_document
from .copilot_resolver import _NoRedirect
from .models import CopilotInfo, CopilotRatingRequest


def _send(operation: int, rating: str) -> str:
    payload = json.dumps({"id": operation, "rating": rating}).encode()
    req = request.Request("https://prts.maa.plus/copilot/rating", data=payload,
                          headers={"Content-Type": "application/json", "User-Agent": "maa-web-control/1.0"})
    opener = request.build_opener(request.ProxyHandler({}), _NoRedirect())
    with opener.open(req, timeout=8) as response:
        if response.status != 200:
            return "unknown"
        result = decode_document(response.read(16385), 16384)
    if result.get("status_code") not in (200, "200") or result.get("success", True) is not True:
        return "unknown"
    data = result.get("data")
    if data is False or (isinstance(data, dict) and (
        data.get("rating_type") not in (None, rating) or str(data.get("id", operation)) != str(operation)
    )):
        return "unknown"
    return "sent"


class CopilotRatings:
    """Per-server deduplication across tabs. Never retry an uncertain write."""

    def __init__(self):
        self._lock = threading.Lock()
        self._tickets: OrderedDict[int, tuple[str, float]] = OrderedDict()
        self._active: set[int] = set()
        self._recent: OrderedDict[int, str] = OrderedDict()

    def offer(self, info: CopilotInfo) -> dict[str, str] | None:
        key = info.upstream_id
        if info.source != "prts.plus" or info.validation or not key or not 1 <= key <= 999999999:
            return None
        with self._lock:
            if key in self._active:
                return {"status": "pending"}
            if key in self._recent:
                return {"status": self._recent[key]}
            now = time.monotonic()
            if key not in self._tickets or self._tickets[key][1] <= now:
                self._tickets[key] = secrets.token_hex(16), now + 900
            self._tickets.move_to_end(key)
            if len(self._tickets) > 256:
                self._tickets.popitem(last=False)
            return {"status": "available", "token": self._tickets[key][0]}

    def submit(self, job: CopilotRatingRequest) -> str:
        key = job.id
        with self._lock:
            ticket = self._tickets.get(key)
            if not job.confirmed or not ticket or ticket[1] <= time.monotonic() or not secrets.compare_digest(
                ticket[0], job.token
            ):
                return "unavailable"
            del self._tickets[key]
            self._active.add(key)
        try:
            status = _send(key, job.rating)
        except Exception:
            # A timeout can happen after the service counted a vote.
            status = "unknown"
        with self._lock:
            self._active.remove(key)
            self._recent[key] = status
            if len(self._recent) > 1024:
                self._recent.popitem(last=False)
        return status
