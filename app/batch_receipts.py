"""Strict, serial admission for accounting that needs an unambiguous native task."""
from collections import deque


class BatchReceipts:
    def __init__(self) -> None:
        self._bound: set[int] = set()
        self.reset()

    def reset(self) -> None:
        self._queue: deque[int] = deque()
        self._invalid = self._dispatched = self._started = self.stopping = False

    def bind(self, core_id: int, enabled: bool) -> None:
        if self._dispatched:
            self.reset()
        if type(core_id) is not int or not 0 < core_id <= 2_147_483_647 or core_id in self._bound:
            self._invalid = True
            return
        self._bound.add(core_id)
        if enabled:
            self._queue.append(core_id)

    def dispatch(self) -> tuple[int, ...]:
        if self._invalid:
            self._queue.clear()
        self._dispatched = True
        return tuple(self._queue)

    def admit(self, core_id: int, message: int, chain_matches: bool) -> bool:
        if (not self._dispatched or not self._queue or self._queue[0] != core_id or not chain_matches
                or type(message) is not int or self.stopping and message != 10004):
            return False
        if message == 10001:
            if self._started:
                return False
            self._started = True
        if not self._started:
            return False
        if message in (10000, 10002, 10004):
            self._started = False
            self._queue.popleft()
            if message == 10004:
                self._queue.clear()
        return True
