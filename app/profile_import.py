"""Pure staging for the create-only, deliberately lossy profile transfer."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from .profile_metadata import display_label, profile_key
from .profile_portable import build_profile, read_template
from .storage import ProfileConflict


class ImportChanged(ValueError):
    pass


def check_new_target(name: str, *, existing: list[str], scheduled: list[str], remote: str = "") -> None:
    key = profile_key(name).casefold()
    if key in {item.casefold() for item in existing}:
        raise ProfileConflict()
    check_unbound(name, scheduled=scheduled, remote=remote)


def check_unbound(name: str, *, scheduled: list[str], remote: str) -> None:
    key = name.casefold()
    # A previously deleted source can still be referenced, even by a fixed
    # slot. Creating a profile must not silently make that slot runnable again.
    if key in {item.casefold() for item in scheduled}:
        raise ImportChanged("此配置 ID 仍被定时引用，请先解除对应绑定或改用其他 ID。")
    if key == remote.casefold():
        raise ImportChanged("此配置 ID 仍被远控引用，请先更换远控配置或改用其他 ID。")


@dataclass(frozen=True)
class ImportPlan:
    profile: dict
    summary: dict

    def verify(self, expected: str) -> None:
        if self.summary["plan_id"] != expected:
            raise ImportChanged("文件、目标或导入规则已变，请重新预览。")


def stage_import(document: str, name: str, display_name: str, *, builtins: list[str]) -> ImportPlan:
    name, title = profile_key(name), display_label(display_name)
    projection = read_template(document)
    profile = build_profile(projection["document"], name, title)
    tasks = profile["tasks"]
    ids = {task["id"] for task in tasks}
    if (not tasks or len(ids) != len(tasks) or len(projection["rows"]) != len(tasks)
            or any(task.get("enabled") is not False for task in tasks)):
        raise ValueError("导入队列未通过一致性检查。")
    # complete_profile_tasks must not grow a disabled template on its next GET.
    profile["hidden_builtins"] = [key for key in builtins if key not in ids]
    summary = {"name": name, "display_name": title, "rows": projection["rows"],
               "warnings": projection["warnings"], "document": projection["document"]}
    # Bind the complete input, even data which was discarded during sanitization.
    material = [document, display_name, profile, summary]
    summary["plan_id"] = hashlib.sha256(json.dumps(material, sort_keys=True, ensure_ascii=False,
                                                  allow_nan=False, separators=(",", ":")).encode()).hexdigest()
    return ImportPlan(profile, summary)
