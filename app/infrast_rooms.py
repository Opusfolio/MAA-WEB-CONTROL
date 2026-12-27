"""Pure allow-list for MaaCore custom shifts. Never read/write the source file here."""

import re
import unicodedata


_FACILITIES = {
    "manufacture": "Mfg", "trading": "Trade", "power": "Power", "control": "Control",
    "meeting": "Reception", "hire": "Office", "dormitory": "Dorm", "processing": "Processing",
    "training": "Training", "recycle": "Recycle",
}
_PRODUCTS = {
    "manufacture": {"Battle Record", "Pure Gold", "Dualchip", "Originium Shard"},
    "trading": {"LMD", "Orundum"},
}
_MAX_ROOMS = 9
_TIME = re.compile(r"(?:[01]?[0-9]|2[0-3]):[0-5][0-9]")
_TIME_SHAPE = re.compile(r"[0-9]{1,2}:[0-9]{2}")
_LINK_OR_PATH = re.compile(r"[/\\]|[a-zA-Z]:|\.\.|\w\.[^\W\d_]{2}|[0-9]+(?:\.[0-9]+){3}")


def _intent(room: dict) -> str:
    if room.get('skip'):
        return 'skip'
    if room.get('use_operator_groups') and room.get('operators'):
        return 'group'
    if any(room.get(key) for key in ('operators', 'candidates', 'operatorsA', 'operatorsB')):
        return 'roster'
    return 'auto' if room.get('autofill') else 'keep'


def room_intents(rooms: dict) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Project only staffing intent from the sanitized shift, not names or products."""
    return tuple((_FACILITIES[k], tuple(map(_intent, entries))) for k, entries in rooms.items()
                 if k in _FACILITIES and entries)


def valid_intents(value) -> bool:
    return (type(value) is dict and 1 <= len(value) <= len(_FACILITIES)
            and all(k in _FACILITIES.values() and type(entries) is list and 1 <= len(entries) <= _MAX_ROOMS
                    and all(v in ('skip', 'keep', 'group', 'roster', 'auto') for v in entries)
                    for k, entries in value.items()))


def _object(value, field: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"{field} 必须是对象。")
    return value


def _array(value, field: str) -> list:
    if not isinstance(value, list):
        raise ValueError(f"{field} 必须是数组。")
    return value


def _text(value, field: str) -> str:
    if not isinstance(value, str) or len(value) > 64:
        raise ValueError(f"{field} 必须是最多 64 字的字符串。")
    # Normalize for inspection only: changing an operator, product or group name
    # could turn an ignored entry into a real selection.
    check = unicodedata.normalize("NFKC", value)
    if not check.isprintable() or _LINK_OR_PATH.search(check):
        raise ValueError(f"{field} 不能包含控制字符、链接或路径。")
    return value


def _label(plan: dict, imported: bool) -> str:
    try:
        name = _text(plan.get("name", ""), "班次名").strip()
    except ValueError:
        if imported:
            raise
        name = ""
    if name:
        return name
    # Description is optional commentary, not a required core field. Only use
    # its first line if the entire line itself is a safe short title.
    description = plan.get("description")
    first = description.partition("\n")[0].removesuffix("\r") if isinstance(description, str) else ""
    try:
        return _text(first, "班次名").strip()
    except ValueError:
        return ""


def _periods(value, imported: bool) -> list[list[str]]:
    result = []
    for pair in _array(value, "period"):
        if (not isinstance(pair, list) or len(pair) != 2
                or not all(isinstance(t, str) and _TIME_SHAPE.fullmatch(t) for t in pair)):
            raise ValueError("period 的每项须是两个时间字符串。")
        start, end = pair
        # Historical resources can still run in fixed mode. Selection and
        # coverage check their clock semantics when the periods are needed.
        if imported:
            if not _TIME.fullmatch(start) or not (_TIME.fullmatch(end) or end == "24:00"):
                raise ValueError("period 须使用 HH:MM 时间，结束时间可为 24:00。")
            if start.zfill(5) == end.zfill(5):
                raise ValueError("period 的起止时间不能相同。")
        result.append([start, end])
    return result


def _flags(source: dict, *fields: str) -> dict:
    result = {}
    for field in fields:
        if field in source:
            if type(source[field]) is not bool:
                raise ValueError(f"{field} 必须是布尔值。")
            result[field] = source[field]
    return result


def _names(value, field: str, *, group: bool = False) -> list[str]:
    names = []
    for item in _array(value, field):
        name = _text(item, field)
        if not name and not group:  # Core skips empty room entries, not empty group members.
            continue
        if not name.strip():
            raise ValueError(f"{field} 不能使用空白名称。")
        names.append(name)
    return names


def _groups(value, imported: bool) -> list[dict]:
    result = []
    seen = set()
    for entry in _array(value, "groups"):
        group = _object(entry, "编组")
        name = _text(group.get("name"), "编组名")
        members = _names(group.get("operators"), "编组干员", group=True)
        if not name.strip() or (imported and (name in seen or not members)):
            raise ValueError("编组须有唯一的组名且干员名单不能为空。")
        seen.add(name)
        result.append({"name": name, "operators": members})
    return result


def _room(value, facility: str, groups: set[str], imported: bool) -> dict:
    room = _object(value, "房间")
    result = _flags(room, "skip", "autofill", "sort", "use_operator_groups")
    fields = ["operators", "candidates"]
    if facility == "training":
        fields.extend(("operatorsA", "operatorsB"))
    for field in fields:
        if field in room:
            result[field] = _names(room[field], field)
    if imported and result.get("use_operator_groups") and not groups.issuperset(result.get("operators", [])):
        raise ValueError("房间引用了未定义的干员编组。")
    if "product" in room:
        product = _text(room["product"], "product")
        if product and product not in _PRODUCTS.get(facility, ()):
            # An unknown built-in product is ignored by core. A known product
            # in the wrong facility, on the other hand, may trigger a change.
            if imported or any(product in values for values in _PRODUCTS.values()):
                raise ValueError("产品与房间类型不匹配或不受支持。")
        result["product"] = product
    return result


def _action(value, field: str, rooms: dict, imported: bool) -> dict:
    action = _object(value, field)
    result = _flags(action, "enable")
    enabled = result.get("enable", True)
    if "order" in action:
        if action["order"] not in ("pre", "post"):
            raise ValueError(f"{field} 的顺序须为 pre 或 post。")
        result["order"] = action["order"]
    if field == "Fiammetta":
        if "target" in action:
            result["target"] = _text(action["target"], "菲亚梅塔目标")
        if imported and enabled and not result.get("target", "").strip():
            raise ValueError("启用菲亚梅塔须指定目标干员。")
        return result

    room = _text(action.get("room", ""), "无人机设施")
    if (room and room not in _PRODUCTS) or (imported and enabled and not room):
        raise ValueError("无人机须指定制造站或贸易站。")
    index = action.get("index", 1)
    # In the double-pre case core allocates a separate room vector up to index.
    if type(index) is not int or not 1 <= index <= _MAX_ROOMS or (enabled and room and index > len(rooms.get(room, []))):
        raise ValueError("无人机房间号必须从 1 开始且不能超出对应设施的房间数。")
    if "room" in action:
        result["room"] = room
    if "index" in action:
        result["index"] = index
    return result


def _plan(value, imported: bool) -> dict:
    plan = _object(value, "班次")
    result = {}
    if name := _label(plan, imported):
        result["name"] = name
    if "period" in plan:
        result["period"] = _periods(plan["period"], imported)
    if "groups" in plan:
        result["groups"] = _groups(plan["groups"], imported)
    groups = {group["name"] for group in result.get("groups", [])}
    rooms = {}
    for facility, entries in _object(plan.get("rooms"), "rooms").items():
        entries = _array(entries, "设施的房间")
        if facility not in _FACILITIES:
            if imported:
                raise ValueError("rooms 包含不受支持的设施。")
            continue
        if len(entries) > _MAX_ROOMS:
            raise ValueError(f"每个设施最多配置 {_MAX_ROOMS} 间房间。")
        rooms[facility] = [_room(entry, facility, groups, imported) for entry in entries]
    result["rooms"] = rooms
    for field in ("drones", "Fiammetta"):
        if field in plan:
            result[field] = _action(plan[field], field, rooms, imported)
    return result


def sanitize_schedule(data: dict, *, imported: bool = True) -> dict:
    """Build a detached, idempotent core document; imported=False is for built-in previews."""
    plans = _array(_object(data, "排班文件").get("plans"), "plans")
    if not 1 <= len(plans) <= 32:
        raise ValueError("plans 须包含 1 至 32 个班次。")
    result = []
    for number, plan in enumerate(plans, 1):
        try:
            result.append(_plan(plan, imported))
        except ValueError as exc:
            raise ValueError(f"第 {number} 班：{exc}") from None
    return {"plans": result}
