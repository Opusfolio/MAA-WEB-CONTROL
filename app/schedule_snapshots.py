"""Server-owned timer snapshots, independent of the web stack and filesystem.

The checksum detects damage or a misplaced record, not a hostile file writer.
A snapshot is a saved profile, never permission to bypass dispatch checks.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from itertools import islice
from uuid import uuid4

from .profile_metadata import display_label, duration_summary


_VERSION = 1
_MAX_BYTES = 512 * 1024
_MAX_SNAPSHOTS = 16
_MAX_CHANGES = 12
_RECORD_KEYS = {"version", "slot_index", "created_at", "profile", "sha256"}


def _check_json_types(value: object) -> None:
    # json.dumps silently converts tuples and non-string object keys.
    if type(value) is dict:
        for key, item in value.items():
            if type(key) is not str:
                raise TypeError
            _check_json_types(item)
    elif type(value) is list:
        for item in value:
            _check_json_types(item)
    elif value is not None and type(value) not in (str, bool, int, float):
        raise TypeError


def _json(value: object) -> bytes:
    try:
        _check_json_types(value)
        return json.dumps(value, sort_keys=True, allow_nan=False, ensure_ascii=False,
                          separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError, OverflowError, RecursionError):
        raise ValueError("定时快照含有无效的 JSON 数据。") from None


def _fields(data: dict, **schema: type) -> None:
    if type(data) is not dict or any(k in data and type(data[k]) is not t for k, t in schema.items()):
        raise ValueError("定时快照配置字段无效。")


def _text(value: object) -> bool:
    return type(value) is str and bool(value.strip())


def _tasks(profile: dict) -> dict[str, dict]:
    """Check stored field types without coercion; permit omitted model defaults."""
    _fields(profile, description=str, adb=dict, tasks=list, hidden_builtins=list)
    display_label(profile.get("display_name", ""))
    duration_summary(profile.get("duration_limit"))
    if not _text(profile.get("name")) or any(type(v) is not str for v in profile.get("hidden_builtins", [])):
        raise ValueError("定时快照配置无效。")
    adb = profile.get("adb", {})
    _fields(adb, address=str, adb_path=str, client_type=str, touch_mode=str, deployment_with_pause=bool,
            adb_lite_enabled=bool, kill_adb_on_exit=bool, allow_adb_restart=bool, allow_adb_hard_restart=bool,
            connect_config=dict)
    tasks = {}
    for task in profile.get("tasks", []):
        _fields(task, enabled=bool, name=str, params=dict, strategy=dict)
        if not _text(task.get("id")) or not _text(task.get("type")) or task["id"] in tasks:
            raise ValueError("定时快照任务编号重复、为空或类型无效。")
        tasks[task["id"]] = task
    return tasks


def validate_candidate(profile: dict) -> None:
    """Validate the current source for review, without applying the frozen-record quota."""
    _tasks(profile)
    _json(profile)


def _record_bytes(record: dict) -> bytes:
    encoded = _json(record)
    if len(encoded) > _MAX_BYTES:
        raise ValueError("单份定时快照不能超过 512 KiB。")
    return encoded


def _checksum(snapshot_id: str, payload: dict) -> str:
    return hashlib.sha256(_json([snapshot_id, payload])).hexdigest()


def make_snapshot(index: int, profile: dict) -> tuple[str, dict]:
    """Freeze a detached copy, binding it to the slot's zero-based index."""
    if type(index) is not int or index < 0:
        raise ValueError("定时快照序号无效。")
    _tasks(profile)
    snapshot_id = uuid4().hex
    profile = {key: value for key, value in profile.items() if key != "adb_address_history"}
    record = dict(version=_VERSION, slot_index=index, profile=profile,
                  created_at=datetime.now(timezone.utc).isoformat(timespec="microseconds"))
    record["sha256"] = _checksum(snapshot_id, record)
    return snapshot_id, json.loads(_record_bytes(record))


def _bindings(slots: list[dict]) -> dict[str, tuple[int, str]]:
    if type(slots) is not list:
        raise ValueError("定时计划列表无效。")
    result = {}
    for index, slot in enumerate(slots):
        if type(slot) is not dict:
            raise ValueError("定时计划无效。")
        key = slot.get("snapshot_id")
        if key is None:
            continue
        if (type(key) is not str or not re.fullmatch(r"[0-9a-f]{32}", key)
                or key in result or not _text(slot.get("profile_name"))):
            raise ValueError("定时快照引用无效或重复。")
        if len(result) >= _MAX_SNAPSHOTS:
            raise ValueError("最多可固定 16 份定时快照。")
        result[key] = (index, slot["profile_name"])
    return result


def validate_snapshots(slots: list[dict], records: dict) -> None:
    """Require a bijection between fixed slots and valid private records."""
    bindings = _bindings(slots)
    if type(records) is not dict or records.keys() != bindings.keys():
        raise ValueError("定时快照缺失或存在未引用的记录。")
    for key, (index, name) in bindings.items():
        record = records[key]
        if type(record) is not dict or record.keys() != _RECORD_KEYS:
            raise ValueError("定时快照记录结构无效。")
        _fields(record, version=int, slot_index=int, created_at=str, sha256=str)
        if record["version"] != _VERSION or record["slot_index"] != index:
            raise ValueError("定时快照版本或所属计划不符。")
        try:
            created = datetime.fromisoformat(record["created_at"])
        except (ValueError, OverflowError):
            raise ValueError("定时快照时间无效。") from None
        if created.tzinfo != timezone.utc or created.isoformat(timespec="microseconds") != record["created_at"]:
            raise ValueError("定时快照时间无效。")
        _tasks(record["profile"])
        if record["profile"]["name"] != name:
            raise ValueError("定时快照与来源配置名称不符。")
        _record_bytes(record)
        payload = {k: v for k, v in record.items() if k != "sha256"}
        if record["sha256"] != _checksum(key, payload):
            raise ValueError("定时快照完整性校验失败。")


def validate_transition(before: list[dict], after: list[dict]) -> None:
    """Only dedicated snapshot operations may alter a binding, even when disabled."""
    if _bindings(before) != _bindings(after):
        raise ValueError("普通保存不能更改定时快照、所属计划或来源配置，请先解除固定。")


def _startup_targets(tasks: dict[str, dict]) -> list[dict]:
    # The ledger uses the first configured StartUp, even when disabled. The
    # queue may contain more than one. Keep their order, not unrelated tasks.
    targets = []
    for task in tasks.values():
        if task["type"] == "StartUp":
            p = task.get("params", {})
            targets.append({
                "enabled": task.get("enabled", True), "enable": p.get("enable", True),
                "account": p.get("account_name", p.get("account", "")),
                **{k: p[k] for k in ("start_game_enabled", "client_type", "connection",
                                      "address", "adb_path", "switch_account") if k in p},
            })
    return targets


def _identity_changes(fixed: dict, source: dict, old: dict, new: dict) -> list[str]:
    changes = []
    if fixed["name"] != source["name"]:
        changes.append("来源配置名称已变化。")
    if _json(fixed.get("adb", {})) != _json(source.get("adb", {})):
        changes.append("连接配置已变化，请核对设备和区服。")
    if _json(_startup_targets(old)) != _json(_startup_targets(new)):
        changes.append("唤醒账号或切换设置已变化，请核对来源配置。")
    return changes


def snapshot_identity_changed(fixed: dict, source: dict) -> bool:
    """Fail closed on a changed connection, ledger identity or wake-up target."""
    return bool(_identity_changes(fixed, source, _tasks(fixed), _tasks(source)))


# Never interpolate task ids, user-supplied labels, arbitrary types or parameter text.
_TASK_LABELS = {
    "StartUp": "开始唤醒", "Fight": "理智作战", "Infrast": "基建换班", "Recruit": "自动公招",
    "Mall": "信用收支", "Award": "领取奖励", "Copilot": "自动战斗", "SSSCopilot": "保全派驻",
    "Roguelike": "肉鸽", "Reclamation": "生息演算", "SwitchTheme": "更换主题", "OperProgress": "干员培养",
    "CloseDown": "关闭游戏", "Depot": "仓库识别", "OperBox": "干员识别", "DepotMaintain": "库存保持",
    "Custom": "自定义任务", "UserDataUpdate": "数据更新",
}
_BUDGET_FIELDS = {
    "Fight": {"use_stone": "使用源石", "stone": "源石", "use_medicine": "使用药剂", "medicine": "药剂",
              "has_times_limited": "限制次数", "times": "作战次数", "series": "代理倍率",
              "use_expiring_medicine": "使用临期药", "medicine_expire_days": "临期天数"},
    "Recruit": {"max_times": "公招上限", "times": "公招次数", "expedite_times": "加急次数",
                "auto_expedited": "自动加急", "expedite": "加急"},
    "DepotMaintain": {"max_times": "每项场次上限", "use_medicine": "使用药剂", "use_stone": "使用源石",
                      "use_expiring_medicine": "使用临期药", "use_activity_expire": "使用活动临期药"},
    "Roguelike": {"starts_count": "开始次数", "investments_count": "投资次数"},
}


def _label(task: dict) -> str:
    return _TASK_LABELS.get(task["type"], "其他任务")


def _budget_value(params: dict, key: str) -> str:
    if key not in params:
        return "未设"
    value = params[key]
    if type(value) is bool:
        return "开" if value else "关"
    if type(value) is int and -1 <= value <= 2_147_483_647:
        return str(value)
    return "已隐藏"


def _changed_keys(a: dict, b: dict) -> set[str]:
    # Python considers True == 1; the mapper distinguishes them.
    return (a.keys() ^ b.keys()) | {k for k in a.keys() & b.keys() if _json(a[k]) != _json(b[k])}


def _task_changes(old: dict, new: dict):
    if [k for k in old if k in new] != [k for k in new if k in old]:
        yield "共有任务的执行顺序已变化。"
    for pos, (key, task) in enumerate(old.items(), 1):
        if key not in new:
            yield f"来源已删除快照第 {pos} 项（{_label(task)}）。"
    for pos, (key, task) in enumerate(new.items(), 1):
        item = f"第 {pos} 项（{_label(task)}）"
        if key not in old:
            yield f"来源新增{item}。"
            continue
        prev = old[key]
        changed = _changed_keys(prev, task)
        if "type" in changed:
            yield f"来源{item}的任务类型已变化，原为{_label(prev)}。"
        if prev.get("enabled", True) != task.get("enabled", True):
            state = "启用" if task.get("enabled", True) else "关闭"
            yield f"来源{item}的任务开关已改为{state}。"
        if "params" in changed:
            a, b = prev.get("params", {}), task.get("params", {})
            keys = _changed_keys(a, b)
            if "type" not in changed:
                for field, label in _BUDGET_FIELDS.get(task["type"], {}).items():
                    if field in keys:
                        left, right = _budget_value(a, field), _budget_value(b, field)
                        if left != right:
                            yield f"来源{item}的任务参数：{label} {left} → {right}。"
                            keys.remove(field)
            if keys:
                yield f"来源{item}的任务参数已变化，请查看来源配置。"
        if changed - {"enabled", "type", "params"}:
            yield f"来源{item}的名称、策略或其他设置已变化。"


def snapshot_changes(fixed: dict, source: dict) -> list[str]:
    """Bounded, public review notes, always from frozen values to current values."""
    old, new = _tasks(fixed), _tasks(source)
    changes = _identity_changes(fixed, source, old, new)
    before = duration_summary(fixed.get("duration_limit"))
    after = duration_summary(source.get("duration_limit"))
    if before != after:
        changes.append(f"运行时长上限：{before} → {after}。")
    changes.extend(islice(_task_changes(old, new), _MAX_CHANGES + 1))
    if fixed.get("display_name", "") != source.get("display_name", ""):
        changes.append("配置显示名已变化，不影响设备或账号。")
    if fixed.get("description", "") != source.get("description", "") or (
        fixed.get("hidden_builtins", []) != source.get("hidden_builtins", [])
    ):
        changes.append("配置说明或隐藏的内置任务已变化。")
    if len(changes) > _MAX_CHANGES:
        return changes[:_MAX_CHANGES - 1] + ["还有其他变化，请查看来源配置。"]
    return changes
