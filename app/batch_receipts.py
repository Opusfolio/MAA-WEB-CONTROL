"""Strict, serial admission for accounting that needs an unambiguous native task."""
from collections import deque


class BatchReceipts:
    def __init__(self) -> None:
        self._bound: set[int] = set()
        self.reset()

    def reset(self) -> None:
        self._queue: deque[int] = deque()
        self._invalid = self._dispatched = self._started = self.stopping = False
        self._hold = False
        self._terminal = None

    def bind(self, core_id: int, enabled: bool) -> None:
        if self._dispatched:
            self.reset()
        if type(core_id) is not int or not 0 < core_id <= 2_147_483_647 or core_id in self._bound:
            self._invalid = True
            return
        self._bound.add(core_id)
        if enabled:
            self._queue.append(core_id)

    def dispatch(self, *, monitored: bool = False) -> tuple[int, ...]:
        if self._invalid:
            self._queue.clear()
        self._dispatched = True
        self._hold = monitored and len(self._queue) == 1
        return tuple(self._queue)

    @property
    def monitored(self) -> bool:
        return self._hold

    def defer_terminal(self, event) -> bool:
        """Hold only the terminal of a monitored singleton until native idle.

        The adapter and raw event stream are unchanged. Costs and other action
        evidence are still processed immediately; a late dialog before drain
        must not leave a committed 'success' in either accounting consumer.
        """
        if not self._hold or not self._queue:
            return False
        msg, outer = event.detail.get('message'), event.detail.get('details')
        if msg == 3:
            return True  # Defer the queue reset too; the owner checks the drain.
        if (type(msg) is not int or msg < 10000 or not isinstance(outer, dict)
                or type(outer.get('taskid')) is not int or outer['taskid'] != self._queue[0]):
            return False
        if self._terminal is not None:
            return True  # ChainReceipt still sees late callbacks and can veto success.
        if msg in (10000, 10002, 10004):
            self._terminal = event
            return True
        return False

    def take_terminal(self):
        self._hold = False
        event, self._terminal = self._terminal, None
        return event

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
