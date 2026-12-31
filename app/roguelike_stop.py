"""One optional stop request per running Roguelike battle, owned by the event loop."""
from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator
from uuid import uuid4

from .models import AppendCall, BattleStopView, EventRecord


WAIT_SECONDS = 600


def battle_groups(calls: list[AppendCall], enabled: set[str]) -> Iterator[list[AppendCall]]:
    # The core can enter the next chain before Python sees the first one's end.
    # Only an isolated chain can be interrupted through the native callback barrier.
    start = 0
    for i, call in enumerate(calls):
        if call.type == "Roguelike" and call.task_id in enabled:
            if i > start:
                yield calls[start:i]
            yield [call]
            start = i + 1
    if start < len(calls):
        yield calls[start:]


class BattleStop:
    def __init__(self, core_id: int, interrupt: Callable[[int, bool], None]) -> None:
        self.core_id = core_id
        self._interrupt = interrupt
        self._started = self._closed = False
        self._battle_id: str | None = None
        self._timer: asyncio.TimerHandle | None = None
        self.requested = False

    def view(self) -> BattleStopView | None:
        if self._battle_id:
            return BattleStopView(battle_id=self._battle_id, waiting=self.requested)
        return None

    def request(self, battle_id: str) -> bool:
        if not self._battle_id or battle_id != self._battle_id:
            raise ValueError("这场战斗已经结束，请刷新运行状态。")
        if self.requested:
            return False  # A second tab must not extend the deadline.
        self.requested = True
        self._timer = asyncio.get_running_loop().call_later(WAIT_SECONDS, self._finish, True)
        return True

    def close(self) -> None:
        self._closed = True
        self._battle_id = None
        if self._timer:
            self._timer.cancel()
            self._timer = None

    def _finish(self, timeout: bool) -> None:
        if self._closed or not self.requested:
            return
        self.close()
        self._interrupt(self.core_id, timeout)

    def observe(self, event: EventRecord) -> None:
        if self._closed or event.type != "maa.callback":
            return
        message, data = event.detail.get("message"), event.detail.get("details")
        if type(message) is not int or not isinstance(data, dict):
            return
        if message == 3:
            self.close()
            return
        if (type(data.get("taskid")) is not int or data["taskid"] != self.core_id
                or data.get("taskchain") != "Roguelike"):
            return
        if message in (10000, 10002, 10004):
            self.close()
        elif message == 10001:
            self._started = True
        elif message == 20003 and self._started:
            what = data.get("what")
            if what == "StageInfo" and not self.requested:
                self._battle_id = uuid4().hex
            elif what == "RoguelikeCombatEnd":
                self._battle_id = None
                self._finish(False)
