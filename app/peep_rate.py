"""Frame pacing for one screenshot stream, independent of the game frame rate."""
from __future__ import annotations


class PeepRate:
    def __init__(self) -> None:
        self.target = self.limit = 2
        self._slow = self._fast = 0

    def request(self, message: object) -> bool:
        value = message.get("fps") if isinstance(message, dict) else None
        if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 3:
            value = int(value)
        if type(value) is not int:
            return False
        target = min(30, max(1, value))
        # Older pages repeat the same setting for every received image.
        if target == self.target:
            return False
        self.target = self.limit = target
        self._slow = self._fast = 0
        return True

    def observe(self, cost: float) -> None:
        # Count capture, encoding and socket backpressure together. Keep a
        # single capture in flight and leave headroom for the task queue.
        self._slow = self._slow + 1 if cost * self.limit >= 1 else 0
        self._fast = self._fast + 1 if cost * (self.limit + 1) <= .8 else 0
        if self._slow >= 3:
            self.limit = max(1, int(.85 / cost))
            self._slow = 0
        elif self.limit < self.target and self._fast >= max(5, self.limit * 2):
            self.limit = min(self.target, self.limit + max(1, self.limit // 4))
            self._fast = 0

    def delay(self, cost: float) -> float:
        # Count work towards the frame interval. Never accumulate missed frames.
        return max(1 / self.limit - cost, min(.05, cost * .10))
