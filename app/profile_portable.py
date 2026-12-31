"""Lossy, shareable queue templates. No framework, filesystem or MAA resources.

Only a projection of known fields ever crosses this boundary. In particular,
neither a profile nor a task is copied and then 'redacted'. A v1 document is
checked again when building a profile, including after a successful preview.
"""
from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal

from .fight_stages import FOLLOW_REGULAR
from .inventory_presets import inventory_quantity_limit
from .profile_metadata import display_label, profile_key, remaining_sanity
from .schedule_snapshots import validate_candidate


_FORMAT = "maa-web-control-template"
_LIMIT = 512 * 1024
_TOO_LARGE = "单配置或模板不能超过 512 KiB。"
_INVALID = "模板字段、类型、取值或层级无效，请使用支持的共享模板。"
_INVALID_JSON = "请提供有效的 UTF-8 JSON，不能包含重复键、异常字符或非有限数字。"
_PROFILE = "请选择一个原始 Web 配置，不能使用整站备份、定时文件或其他格式。"
_NAMES = {
    "StartUp": "开始唤醒", "Fight": "理智作战", "Infrast": "基建换班", "Recruit": "自动公招",
    "Mall": "信用收支", "Award": "领取奖励", "Roguelike": "自动肉鸽", "Depot": "仓库识别",
    "OperBox": "干员识别", "DepotMaintain": "库存保持", "UserDataUpdate": "更新用户数据",
}


class PortableError(ValueError):
    """Safe to show verbatim. Never interpolate any user input in messages."""


def _require(condition, message: str = _INVALID) -> None:
    if not condition:
        raise PortableError(message)


def _unique(pairs: list) -> dict:
    obj = dict(pairs)
    _require(len(obj) == len(pairs), _INVALID_JSON)
    return obj


def _inspect(value, depth: int = 0) -> None:
    _require(depth <= 16)
    if type(value) is dict:
        for key, child in value.items():
            _require(type(key) is str and key not in {"__proto__", "prototype", "constructor"})
            _require("\0" not in key and "\ufffd" not in key, _INVALID_JSON)
            _inspect(child, depth + 1)
    elif type(value) is list:
        for child in value:
            _inspect(child, depth + 1)
    elif type(value) is str:
        _require("\0" not in value and "\ufffd" not in value, _INVALID_JSON)
    else:
        _require(value is None or type(value) in (bool, int, float), _INVALID_JSON)


def _check_object(value) -> None:
    _require(type(value) is dict)
    try:
        # Check the compact byte size and encoding even on Python dict inputs.
        size = 0
        encoder = json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        for part in encoder.iterencode(value):
            size += len(part.encode("utf-8"))
            _require(size <= _LIMIT, _TOO_LARGE)
    except PortableError:
        raise
    except (ValueError, TypeError, OverflowError, RecursionError):
        raise PortableError(_INVALID_JSON) from None
    _inspect(value)
    tasks = value.get("tasks")
    _require(type(tasks) is list and 1 <= len(tasks) <= 128, "请提供 1 至 128 项任务。")


def _integer(lo: int, hi: int):
    def check(n):
        _require(type(n) is int and lo <= n <= hi)
        return n
    return check


def _flag(v):
    _require(type(v) is bool)
    return v


def _one_of(choices):
    def check(s):
        _require(type(s) is str and s in choices)
        return s
    return check


def _array(check, limit: int, *, unique=False):
    def items(values):
        _require(type(values) is list and len(values) <= limit)
        clean = [check(v) for v in values]
        _require(not unique or len(clean) == len(set(clean)))
        return clean
    return items


# Keep the security boundary local: no runtime catalog lookup or implicit
# acceptance of future, possibly privileged, mapper options.
_ANNIHILATION = {"Annihilation", "Chernobog@Annihilation", "LungmenOutskirts@Annihilation",
                 "LungmenDowntown@Annihilation"}
_STAGE = re.compile(r"(?:[A-Z]{0,2}[0-9]{1,2}|[A-Z]{2,3})-[0-9]{1,2}|PR-[ABCD]-[12]|OF-F3|(?:CE|LS|CA|AP|SK)-AUTO")
_ALIASES = {
    "当前/上次": "", "当前": "", "上次": "", "CurrentStage": "", "CE": "CE-6", "龙门币": "CE-6",
    "龙门币-6/5": "CE-6", "LS": "LS-6", "经验": "LS-6", "经验-6/5": "LS-6", "狗粮": "LS-6",
    "CA": "CA-5", "技能": "CA-5", "技能-5": "CA-5", "AP": "AP-5", "红票": "AP-5", "红票-5": "AP-5",
    "SK": "SK-5", "碳": "SK-5", "碳-5": "SK-5", "炭": "SK-5", "AN": "Annihilation",
    "当期剿灭": "Annihilation", "剿灭": "Annihilation", "剿灭模式": "Annihilation",
    "龙门外环": "LungmenOutskirts@Annihilation", "龙门市区": "LungmenDowntown@Annihilation",
    "切尔诺伯格": "Chernobog@Annihilation",
    **{s.split("@")[0]: s for s in _ANNIHILATION},
    **{label + "芯片" + suffix: f"PR-{code}-{i}" for code, label in zip("ABCD", ("奶/盾", "术/狙", "先/辅", "近/特"))
       for i, suffix in enumerate(("", "组"), 1)},
}
# Mirrors the excluded item IDs in options.py. Numeric IDs are deliberately
# short; never export an arbitrary numeric identifier or localized item name.
_EXCLUDED = {"3213", "3223", "3233", "3243", "3253", "3263", "3273", "3283", "7001", "7002", "7003",
             "7004", "4004", "4005", "3105", "3131", "3132", "3133", "6001", "3141", "4002", "32001",
             "30115", "30125", "30135", "30145", "30155", "30165"}
_FACILITIES = dict(zip(
    "Mfg Trade Control Power Reception Office Recycle Dorm Processing Training AssistantChange".split(),
    "制造站 贸易站 控制中枢 发电站 会客室 办公室 回收站 宿舍 加工站 训练室 更换助理".split(),
))
_THEMES = {"Phantom": "傀影", "Mizuki": "水月", "Sami": "萨米", "Sarkaz": "萨卡兹",
           "JieGarden": "界园", "BlackFlow": "黑流树海"}


def _stage(s):
    _require(type(s) is str and (s == "" or s in _ANNIHILATION or _STAGE.fullmatch(s)))
    return s


def _week(plan):
    _require(type(plan) is dict and plan.keys() <= set("0123456"))
    return {day: stages if stages == FOLLOW_REGULAR else _array(_stage, 16)(stages) for day, stages in plan.items()}


def _item(s):
    _require(type(s) is str and re.fullmatch(r"[1-9][0-9]{3,4}", s) and s not in _EXCLUDED)
    return s


def _drops(drops):
    _require(type(drops) is dict and len(drops) <= 100)
    return {_item(key): _integer(1, 999999)(n) for key, n in drops.items()}


def _target(row):
    _require(type(row) is dict and row.keys() == {"item_id", "quantity", "stage"} and row["stage"])
    item = _item(row["item_id"])
    return {"item_id": item, "quantity": _integer(1, inventory_quantity_limit(item))(row["quantity"]),
            "stage": _stage(row["stage"])}


def _duration(t):
    _require(type(t) is str and re.fullmatch(r"0[1-8]:[0-5]0|09:00", t))
    return t


_SCHEMA = {
    "StartUp": {"start_game_enabled": _flag},
    "Fight": {
        "stage": _stage, "stage_plan": _array(_stage, 16), "weekly_schedule": _flag,
        "weekly_plan": _week, "use_alternate_stage": _flag, "times": _integer(1, 10),
        "series": _integer(0, 10), "use_drops": _flag, "drops": _drops,
    },
    "Recruit": {
        "max_times": _integer(0, 4), "level3_recruitment_permit_reserve": _integer(0, 99999),
        "set_time": _flag, "refresh": _flag, "confirm_3": _flag, "confirm_4": _flag,
        "time3": _duration, "time4": _duration, "extra_tags_mode": _integer(0, 2),
    },
    "Infrast": {
        "facilities": _array(_one_of(_FACILITIES.values()), 11, unique=True), "mood": _integer(0, 100),
        "dorm_trust": _flag, "skip_entered": _flag, "collect_credit": _flag, "clue_exchange": _flag,
        "use_pinus_sylvestris": _flag, "use_perception_information": _flag, "use_worldly_plight": _flag,
        "use_abyssal_hunter": _flag, "weekly_schedule": _flag, "weekdays": _array(_integer(0, 6), 7, unique=True),
    },
    "Mall": {"visit_friends": _flag, "visit_friends_once": _flag},
    "Award": {"daily": _flag, "mail": _flag, "orundum": _flag, "limited_orundum": _flag,
              "monthly_card": _flag, "signinevent": _flag},
    "Roguelike": {"theme": _one_of(_THEMES.values()), "stop_at_final_boss": _flag, "stop_at_max_level": _flag},
    "Depot": {}, "OperBox": {},
    "UserDataUpdate": {"trigger_interval": _one_of({"EveryTime", "Daily", "Weekly"}),
                       "update_oper_box": _flag, "update_depot": _flag, "skip_if_yituliu_synced": _flag},
    "DepotMaintain": {
        "targets": _array(_target, 100), "max_times": _integer(1, 10), "sort_by_progress": _flag,
        "only_first": _flag, "count_dual_chips": _flag, "use_auto_series": _flag, "skip_during_activity": _flag,
        "skip_during_resource_collection": _flag,
    },
}


def _safe_params(kind: str, params: dict) -> dict:
    schema = _SCHEMA[kind]
    _require(type(params) is dict and params.keys() <= schema.keys())
    result = {key: schema[key](v) for key, v in params.items()}
    if kind == "Fight":
        _require(not result.get("weekly_schedule") or "weekly_plan" in result)
        if "stage_plan" in result:
            plan = result["stage_plan"]
            _require(plan and result.get("stage", plan[0]) == plan[0])
        _require(not result.get("use_drops") or result.get("drops"))
        _require(result.get("series", 1) <= result.get("times", 1))
    if kind == "Infrast":
        _require(not result.get("weekly_schedule") or "weekdays" in result)
    if kind == "DepotMaintain":
        _require(result.get("targets"))
    return result


def _old_drops(p: dict) -> dict:
    value = p.get("drop")
    rows = value if type(value) is list else [value]
    drops = {}
    for row in rows:
        if type(row) is dict:
            key = row.get("item_id", row.get("name"))
            amount = row.get("count", row.get("quantity", 1))
        else:
            key, amount = row, p.get("drop_count", p.get("drop_quantity", 1))
        _require(type(key) is str and key not in drops)
        drops[key] = amount
    return drops


def _old_fight(p: dict, fields: dict) -> None:
    def stage(value):
        _require(type(value) is str)
        name = _ALIASES.get(value.strip(), value.strip())
        if name == "Annihilation" and p.get("custom_annihilation") is True:
            other = p.get("annihilation_stage") or name
            _require(type(other) is str)
            name = _one_of(_ANNIHILATION)(_ALIASES.get(other, other))
        return name

    # Do not silently change an unrecognized stage (notably SSReopen) into
    # 'current', nor drop a weekly restriction or an active stop condition.
    plan = _array(stage, 16)(p.get("stage_plan", [p.get("stage", "")]))
    _require(plan)
    if p.get("use_alternate_stage") is False and not p.get("weekly_schedule"):
        plan = plan[:1]
    fields.update(stage_plan=plan, stage=plan[0])
    if "weekly_plan" in p:
        _require(type(p["weekly_plan"]) is dict)
        fields["weekly_plan"] = {day: row if row == FOLLOW_REGULAR else _array(stage, 16)(row)
                                 for day, row in p["weekly_plan"].items()}
    elif p.get("weekly_schedule") is True:
        # As in profile_to_append_calls: an unconfigured week skips every day.
        fields["weekly_plan"] = {}
    if p.get("use_drops") is True and "drops" not in p:
        fields["drops"] = _old_drops(p)
    times = _integer(1, 2147483647)(p.get("times", 1)) if _flag(p.get("has_times_limited", True)) else 1
    fields["times"] = min(10, times) if times != 99999 else 1
    series = _integer(-1, 10)(p.get("series", 1))
    fields["series"] = series if 0 <= series <= fields["times"] else 1


def _legacy_params(kind: str, p: dict) -> dict:
    if kind == "UserDataUpdate" and p.get("update_oper_box", True):
        # Do not convert a host-authorized read into a game scan on another host.
        _require(p.get("oper_box_source", "game") == "game")
    fields = {key: p[key] for key in _SCHEMA[kind] if key in p}
    if kind == "Fight":
        _old_fight(p, fields)
    elif kind == "DepotMaintain":
        rows = p.get("targets")
        _require(type(rows) is list and all(type(row) is dict for row in rows))
        fields["targets"] = [{"item_id": r.get("item_id"), "quantity": r.get("quantity"),
                              "stage": r.get("stage")} for r in rows]
        fields["max_times"] = min(10, _integer(1, 2147483647)(p.get("max_times", 1)))
    elif kind == "Infrast":
        _require(p.get("mode", 0) in ("常规模式", 0, "0"))
        if "mood" not in p and "threshold" in p:
            raw = p["threshold"]
            _require(type(raw) in (float, int) and 0 <= raw <= 100)
            percent = Decimal(str(raw)) * (100 if raw <= 1 else 1)
            # Template v1 accepts whole percentages only. Skip a non-representable
            # row rather than silently changing a shift's working threshold.
            _require(percent == int(percent))
            fields["mood"] = int(percent)
        values = p.get("facilities", p.get("facility", []))
        _require(type(values) is list and all(type(v) is str for v in values))
        fields["facilities"] = [_FACILITIES.get(v, v) for v in values]
    elif kind == "Recruit":
        fields["max_times"] = min(4, _integer(0, 2147483647)(p.get("max_times", p.get("times", 0))))
        if type(p.get("confirm")) is list:
            for level in (3, 4):
                fields[f"confirm_{level}"] = level in p["confirm"] or str(level) in p["confirm"]
    elif kind == "Roguelike":
        theme = p.get("theme", "萨卡兹")
        _require(type(theme) is str)
        fields["theme"] = _THEMES.get(theme, theme)
    aliases = {
        "Infrast": {"dorm_trust_enabled": "dorm_trust", "dorm_notstationed_enabled": "skip_entered",
                    "reception_message_board": "collect_credit", "reception_clue_exchange": "clue_exchange"},
        "Award": {"award": "daily", "mining": "limited_orundum", "specialaccess": "monthly_card"},
    }
    for old, key in aliases.get(kind, {}).items():
        if old in p:
            fields[key] = p[old]
    if kind == "Mall" and "visit_once" in p:
        fields.setdefault("visit_friends_once", p["visit_once"])
    return _safe_params(kind, fields)


def _document(tasks: list) -> dict:
    return {"format": _FORMAT, "version": 1, "tasks": tasks}


def _strict(template: dict) -> dict:
    _check_object(template)
    _require(template.keys() == {"format", "version", "tasks"} and template["format"] == _FORMAT
             and type(template["version"]) is int and template["version"] == 1, "模板格式或版本不受支持。")
    tasks = []
    for task in template["tasks"]:
        _require(type(task) is dict and task.keys() in ({"type", "params"}, {"type", "params", "role"}))
        kind = task["type"]
        _require(type(kind) is str and kind in _SCHEMA)
        clean = {"type": kind, "params": _safe_params(kind, task["params"])}
        if "role" in task:
            _require(kind == "Fight" and task["role"] == "remaining")
            clean["role"] = "remaining"
        tasks.append(clean)
    return _document(tasks)


def _report(doc: dict, warnings: list[str]) -> dict:
    rows = [{"type": t["type"], "fields": len(t["params"])} for t in doc["tasks"]]
    kinds = {r["type"] for r in rows}
    warnings.append("只共享部分参数，不是备份。导入后全部停用，需重新核对连接、账号、顺序与每项设置。")
    if kinds & {"Fight", "DepotMaintain"}:
        warnings.append("仅自然理智。普通作战每项及库存保持每个目标限 1–10 次；请核对倍率、材料、周计划与当前关卡。")
    if "Recruit" in kinds:
        warnings.append("公招至多计划 4 次，不带加急、高星确认及自定标签，保留支援机械和资深标签。")
    if "Infrast" in kinds:
        warnings.append("基建仅保留常规模式部分参数，不启用无人机、补货、训练或赠送线索。")
    if kinds & {"Award", "Mall", "Roguelike"}:
        warnings.append("不带购物、信用作战或免费抽。肉鸽重置为刷等级一次、不投资。")
    return {"document": doc, "rows": rows, "warnings": warnings}


def export_template(profile: dict) -> dict:
    """Export a Web profile, including disabled rows, in original order."""
    _check_object(profile)
    _require(profile.keys() <= {"name", "display_name", "description", "tasks", "adb",
                                "hidden_builtins", "duration_limit", "adb_address_history"}, _PROFILE)
    try:
        validate_candidate(profile)
        profile_key(profile["name"])
    except ValueError:
        raise PortableError(_PROFILE) from None
    tasks = []
    for row in profile["tasks"]:
        kind = row["type"]
        if kind not in _SCHEMA:
            continue
        try:
            task = {"type": kind, "params": _legacy_params(kind, row.get("params", {}))}
        except PortableError:
            continue  # An unrepresentable task must not become an actionable fallback.
        if kind == "Fight" and remaining_sanity(row["id"]):
            task["role"] = "remaining"
        tasks.append(task)
    _require(tasks, "没有可安全共享的任务。请检查任务类型、关卡、材料或参数。")
    doc = _document(tasks)
    _check_object(doc)
    warnings = ["不含原名称、任务编号、开关、策略、连接、账号、路径、命令、上报或自由文本。"]
    if profile.get("duration_limit") is not None:
        warnings.append("不含运行时长上限和到点后置动作设置。")
    skipped = len(profile["tasks"]) - len(tasks)
    if skipped:
        warnings.append(f"已略过 {skipped} 项：作业、自定义、特殊模式、非标准关卡或其他不支持的任务与参数。")
    return _report(doc, warnings)


def read_template(document: str) -> dict:
    """Accept strict v1 or a single legacy Web profile, never a hybrid."""
    _require(type(document) is str, _INVALID_JSON)
    try:
        _require(len(document) <= _LIMIT and len(document.encode("utf-8")) <= _LIMIT, _TOO_LARGE)
        data = json.loads(document, object_pairs_hook=_unique)
    except PortableError:
        raise
    except (ValueError, OverflowError, RecursionError):
        raise PortableError(_INVALID_JSON) from None
    _require(type(data) is dict, _PROFILE)
    if "format" in data or "version" in data:
        return _report(_strict(data), ["已按共享模板第 1 版校验。"])
    report = export_template(data)
    report["warnings"].insert(0, "已从原始 Web 配置提取白名单字段。原文件可能含敏感信息，请勿直接分享。")
    return report


def _local_params(kind: str, params: dict) -> dict:
    # These settings are created locally, not accepted from a shared file.
    if kind == "Fight":
        params.setdefault("times", 1)
        params.setdefault("series", 1)
        params.update(has_times_limited=True, use_medicine=False, medicine=0, use_stone=False, stone=0,
                      use_expiring_medicine=False, use_activity_expire=False, auto_restart=False,
                      report_to_penguin=False, report_to_yituliu=False)
    elif kind == "DepotMaintain":
        params.setdefault("max_times", 1)
        params.update(update_depot=True, use_medicine=False, use_stone=False, use_expiring_medicine=False,
                      use_activity_expire=False)
    elif kind == "Recruit":
        for key in ("confirm_3", "confirm_4", "refresh"):
            params.setdefault(key, False)
        params.setdefault("max_times", 0)
        params.update(confirm_5=False, confirm_6=False, auto_expedited=False, force_refresh=False,
                      preserve_tags=["支援机械", "资深干员", "高级资深干员"], report_to_penguin=False, report_to_yituliu=False)
    elif kind == "Mall":
        params.update(shopping=False, credit_fight=False)
    elif kind == "Award":
        params.update(free_gacha=False)
    elif kind == "Infrast":
        params.setdefault("facilities", [])
        params.update(mode="常规模式", drone="不使用无人机", stone_fragment=False, send_clue=False, continue_training=False)
    elif kind == "Roguelike":
        params.setdefault("theme", "萨卡兹")
        params.update(starts_count=1, strategy="刷等级，尽可能稳定地打更多层数", investment_enabled=False)
    return params


def build_profile(template: dict, name: str, display_name: str) -> dict:
    """Build only disabled rows. Caller handles hidden built-ins and create-only storage."""
    doc = _strict(template)
    try:
        key, label = profile_key(name), display_label(display_name)
    except ValueError:
        raise PortableError("新配置的编号或显示名无效。") from None
    # Stable across preview and submit, but never reuse an imported ID as the
    # interval/ledger key. Include the local profile ID for cross-profile isolation.
    payload = json.dumps([key, doc], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    prefix = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
    tasks = []
    for i, row in enumerate(doc["tasks"], 1):
        kind = row["type"]
        remaining = row.get("role") == "remaining"
        stem = "portable-remaining" if remaining else "portable"
        tasks.append({"id": f"{stem}-{prefix}-{i}", "name": "剩余理智" if remaining else _NAMES[kind],
                      "type": kind, "enabled": False, "params": _local_params(kind, row["params"])})
    result = {"name": key, "display_name": label, "tasks": tasks}
    _check_object(result)
    return result
