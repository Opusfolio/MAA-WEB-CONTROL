"""Display fight intent only at a start action. No settlement or stock mutations."""
from __future__ import annotations

from .fight_attempts import medicine_count
from .logs import MaaLogService


def _integer(value: object, minimum: int = 0) -> bool:
    return type(value) is int and minimum <= value <= 2_147_483_647


def _medicine_detail(values: dict, count: int) -> list[str]:
    # v6.23.5 emits one entry per selected stack. -1 is unrecognized, not permanent.
    items = values.get("medicines")
    if not isinstance(items, list) or not 1 <= len(items) <= 32:
        return []
    lines = []
    total = 0
    for item in items:
        if not isinstance(item, dict):
            return []
        used, inventory, days = (item.get(k) for k in ("use", "inventory", "expire_days"))
        if not _integer(used, 1) or not _integer(inventory) or not _integer(days, -1):
            return []
        total += used
        expiry = f" · {days} 天内到期" if days > 0 else ""
        lines.append(f"使用 {used} 瓶 · 识别库存 {inventory} 瓶{expiry}")
    return lines if total == count else []


class FightLog:
    def __init__(self, task_id: int | None = None):
        self.task_id = task_id
        self.sanity = ""
        self.intent = ""
        self.medicine = self.expiring = self.stone_attempts = 0

    def observe(self, log: MaaLogService, message: int, outer: dict, raw: dict) -> None:
        task_id = outer.get("taskid")
        same_task = (_integer(task_id, 1) and task_id == self.task_id and outer.get("taskchain") == "Fight")
        data = outer.get("details")
        values = data if isinstance(data, dict) else {}
        what = outer.get("what")
        if message == 20003 and what == "UseMedicine":
            if same_task:
                self.sanity = ""
            reading = medicine_count(values)
            if not reading:
                log.append("理智药使用数量待核对", color_key="WarningLogBrush", raw=raw)
                return
            count, expiring = reading
            if same_task:
                if expiring:
                    self.expiring += count
                else:
                    self.medicine += count
            label = "临期理智药" if expiring else "理智药"
            lines = [f"已使用{label} +{count}", *_medicine_detail(values, count)]
            log.append("\n".join(lines), color_key="InfoLogBrush", raw=raw)
            return
        if not same_task:
            return
        if message == 20003:
            if what == "SanityBeforeStage":
                self.intent = self.sanity = ""
                cur, cap = values.get("current_sanity"), values.get("max_sanity")
                if _integer(cur) and _integer(cap, 1):
                    self.sanity = f"开战前理智 {cur}/{cap}"
            elif what == "FightTimes":
                self.intent = ""
                finished = values.get("finished", False)
                if finished is not False:
                    self.sanity = ""
                    return
                done, series, cost = (values.get(k) for k in ("times_finished", "series", "sanity_cost"))
                if _integer(done) and _integer(series, 1) and series <= 10 and _integer(cost):
                    rounds = str(done + 1) if series == 1 else f"{done + 1}–{done + series}"
                    self.intent = f"计划第 {rounds} 次 · 本批预计消耗 {cost} 理智"
            elif what in ("StageDrops", "StageQueueMissionCompleted"):
                self.intent = self.sanity = ""
            return
        if message != 20001 or outer.get("subtask") != "ProcessTask":
            return
        name = values.get("task")
        task = name.rsplit("@", 1)[-1] if isinstance(name, str) else ""
        if task == "StoneConfirm":
            self.stone_attempts += 1
            self.sanity = ""
            log.append(f"正在确认使用源石（本任务第 {self.stone_attempts} 次）", color_key="WarningLogBrush", raw=raw)
        elif task in ("StartButton2", "AnnihilationConfirm"):
            title = "正在确认剿灭作战" if task == "AnnihilationConfirm" else "正在确认作战"
            lines = [title, self.intent, self.sanity]
            if self.medicine or self.expiring:
                lines.append(f"本任务已用理智药 {self.medicine + self.expiring} 瓶（临期 {self.expiring} 瓶）")
            if self.stone_attempts:
                lines.append(f"本任务源石确认 {self.stone_attempts} 次")
            self.intent = self.sanity = ""
            log.append("\n".join(filter(None, lines)), color_key="InfoLogBrush", split_mode="Before", raw=raw)
        elif task in ("AbandonAction", "FightMissionFailedAndStop"):
            self.intent = self.sanity = ""
            text = "代理指挥失误，正在放弃作战。" if task == "AbandonAction" else "作战失败，核心正在停止任务。"
            log.append(text, color_key="ErrorLogBrush", weight="Bold", raw=raw)
