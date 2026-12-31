"""One-use, run-local reductions for an already active ordinary Fight."""
from __future__ import annotations

import secrets
from copy import deepcopy
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field


class ReduceFight(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    run_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    token: str = Field(pattern=r"^[0-9a-f]{32}$")
    times: int = Field(ge=1, le=2147483647)
    medicine: int = Field(ge=0, le=999)


class LimitConflict(Exception):
    pass


@dataclass
class FightLimit:
    params: dict
    token: str = field(default_factory=lambda: secrets.token_hex(16))
    busy: bool = False

    @classmethod
    def offer(cls, params: dict):
        # The native API reapplies a complete Fight. Exclude alternate ways to
        # pay, target-driven tasks and reporting credentials, even if dormant.
        stage = params.get("stage", "")
        if (not isinstance(stage, str) or stage.lower().startswith("ssreopen") or "annihilation" in stage.lower()
                or params.get("enable", True) is not True or type(params.get("series")) is not int
                or params["series"] not in (0, 1)
                or any(type(params.get(k, 0)) is not int or params.get(k, 0) != 0
                       for k in ("stone", "medicine_expire_days", "expiring_medicine"))
                or any(params.get(k) for k in (
                       "drops", "report_to_penguin", "report_to_yituliu", "penguin_id", "yituliu_id"))):
            return None
        times, medicine = params.get("times", 2147483647), params.get("medicine", 0)
        if (type(times) is not int or not 1 <= times <= 2147483647
                or type(medicine) is not int or not 0 <= medicine <= 999 or (times == 1 and medicine == 0)):
            return None
        return cls(deepcopy(params))

    def view(self):
        return {"token": self.token, "times": self.params.get("times", 2147483647),
                "medicine": self.params.get("medicine", 0)}

    def reduced(self, request: ReduceFight):
        old = self.view()
        if self.busy or self.token != request.token:
            raise LimitConflict("作战上限已变化，请刷新本轮摘要。")
        if (request.times > old["times"] or request.medicine > old["medicine"] or
                (request.times == old["times"] and request.medicine == old["medicine"])):
            raise LimitConflict("只能下调作战次数或普通药剂上限。")
        params = deepcopy(self.params)
        for name in ("times", "medicine"):
            if getattr(request, name) < old[name]:
                params[name] = getattr(request, name)
        return params
