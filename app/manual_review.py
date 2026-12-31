"""A manual preview is a comparison point, never a permit to start work."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .models import AppendCall, PostAction
    from .run_duration import RunDurationLimit


class ManualPlanChanged(ValueError):
    pass


@dataclass(frozen=True)
class ManualReview:
    source_etag: str
    request: dict
    changes: list[str]
    expected: str | None = None

    @property
    def duration_limit(self) -> RunDurationLimit | None:
        from .run_duration import RunDurationLimit
        limit = self.request.get("duration_limit")
        return RunDurationLimit.model_validate(limit) if limit is not None else None

    def describe(self, *, preview: dict, calls: list[AppendCall], action: PostAction) -> dict:
        # The request binds the original source, scope and overrides. Include
        # the actual compiled calls *and* public projection: either can change
        # independently on rollover, a resource refresh or a new ledger receipt.
        material = [self.source_etag, self.request, self.changes, preview,
                    [call.model_dump(mode="json") for call in calls], action.model_dump(mode="json")]
        digest = hashlib.sha256(json.dumps(material, ensure_ascii=False, sort_keys=True,
                                           allow_nan=False, separators=(",", ":")).encode()).hexdigest()
        can_run = (bool(calls) and not preview.get("blocker")
                   and any(row["status"] in ("ready", "conditional") for row in preview["rows"]))
        return {"plan_id": digest, "preview": preview, "changes": self.changes, "can_run": can_run}

    def verify(self, description: dict) -> None:
        if not description["can_run"]:
            raise ManualPlanChanged("当前范围已无可执行任务，未启动。")
        if not self.expected or self.expected != description["plan_id"]:
            raise ManualPlanChanged("队列、执行条件或后置动作已变化，请重新校验。")
