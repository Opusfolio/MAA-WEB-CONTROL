"""One monotonic deadline over all batches of a main queue."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from math import ceil

from pydantic import BaseModel, ConfigDict, Field

from .profile_metadata import MAX_RUN_MINUTES


class RunDurationLimit(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    minutes: int = Field(ge=1, le=MAX_RUN_MINUTES)
    execute_post_actions: bool = False


class RunDeadline:
    def __init__(self, limit: RunDurationLimit, expire: Callable[[RunDeadline], None]):
        self.limit = limit
        self._expire = expire
        self._timer: asyncio.TimerHandle | None = None
        self._time: Callable[[], float] = asyncio.get_running_loop().time
        self._closed = False
        self.reached = False
        self.allow_post = False
        self.stop_task: asyncio.Task[None] | None = None

    def arm(self) -> None:
        if not self._closed and self._timer is None:
            self._timer = asyncio.get_running_loop().call_later(self.limit.minutes * 60, self._fire)

    def remaining(self) -> int | None:
        if self._timer is not None:
            return max(0, ceil(self._timer.when() - self._time()))
        return 0 if self.reached else None

    def close(self) -> None:
        self._closed = True
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def _fire(self) -> None:
        if self._closed or self._timer is None:
            return
        self.close()
        self._expire(self)
