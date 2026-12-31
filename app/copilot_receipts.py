"""Attribute ordinary multi-copilot clears to submitted positions, never filenames."""
from collections.abc import Callable

from .copilot_files import MAX_JOBS
from .models import AppendCall, CopilotProgress, EventRecord, RunnerStatus


def numbered_jobs(call: AppendCall) -> int:
    rows = call.params.get("copilot_list")
    if call.type != "Copilot" or not isinstance(rows, list) or not 1 <= len(rows) <= MAX_JOBS:
        return 0
    if any(not isinstance(row, dict) or type(row.get("id")) is not int or row["id"] != i
           for i, row in enumerate(rows)):
        return 0
    return len(rows)


def valid_clears(data: object) -> bool:
    if type(data) is not dict or data.keys() != {"total", "cleared"}:
        return False
    total, cleared = data["total"], data["cleared"]
    return (type(total) is int and 1 <= total <= MAX_JOBS and type(cleared) is list and len(cleared) <= total
            and all(type(n) is int and 1 <= n <= total for n in cleared) and cleared == sorted(set(cleared)))


class CopilotReceipts:
    def __init__(self, status: RunnerStatus, task_id: int, total: int,
                 record: Callable[[int, CopilotProgress], None] | None = None):
        self.status = status
        self.record = record
        self.task_id = task_id
        self.live = self.closed = False
        status.copilot_progress = CopilotProgress(total=total)

    def observe(self, event: EventRecord) -> None:
        p = self.status.copilot_progress
        if self.closed or not p or event.type != "maa.callback":
            return
        msg, data = event.detail.get("message"), event.detail.get("details")
        if type(msg) is not int:
            return
        if msg == 3:
            self.closed = True
            return
        if (not isinstance(data, dict) or data.get("taskchain") != "Copilot"
                or type(data.get("taskid")) is not int or data["taskid"] != self.task_id or self.task_id <= 0):
            return
        if msg in (10000, 10002, 10004):
            self.closed = True
        elif msg == 10001:
            if self.live:
                self._invalidate(p)
            self.live = True
        elif self.live:
            details = data.get("details")
            if msg == 20003 and data.get("what") == "CopilotListLoadTaskFileSuccess":
                index = details.get("id") if isinstance(details, dict) else None
                if (data.get("subtask") not in ("MultiCopilotTask", "MultiCopilotTaskPlugin")
                        or type(index) is not int or index != p.current or index >= p.total):
                    # A subsequent star node has no file ID. Never guess after losing the sequence.
                    self._invalidate(p)
                else:
                    self.status.copilot_progress = p.model_copy(update={"current": index + 1, "phase": "loaded"})
            elif msg == 20001 and data.get("subtask") == "ProcessTask" and isinstance(details, dict):
                task = details.get("task")
                if task in ("BattleStartAll", "Copilot@BattleStartAll") and p.phase == "loaded":
                    self.status.copilot_progress = p.model_copy(update={"phase": "battle"})
                elif p.phase == "battle" and task in (
                    "StageDrops-Stars-3", "StageDrops-Stars-Adverse",
                    "Copilot@StageDrops-Stars-3", "Copilot@StageDrops-Stars-Adverse",
                ):
                    self.status.copilot_progress = p.model_copy(
                        update={"phase": "settled", "cleared": [*p.cleared, p.current]})
        if self.record and (msg == 10001 or self.status.copilot_progress is not p):
            self.record(self.task_id, self.status.copilot_progress)

    def _invalidate(self, p: CopilotProgress) -> None:
        self.status.copilot_progress = p.model_copy(update={"phase": "unverified"})
        self.closed = True
