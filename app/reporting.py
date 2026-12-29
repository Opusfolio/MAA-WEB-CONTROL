"""Third-party reporting fields shared by Fight and Recruit."""
from typing import Any


SERVICES = (("penguin", "企鹅物流"), ("yituliu", "一图流"))


def compile_reporting(p: dict[str, Any]) -> dict[str, Any]:
    result = {}
    for name, label in SERVICES:
        flag, key = f"report_to_{name}", f"{name}_id"
        if flag not in p:
            continue
        value = p[flag]
        if type(value) not in (bool, int) or value not in (0, 1):
            raise ValueError(f"{label}上报开关必须是布尔值。")
        result[flag] = bool(value)
        if not value or p.get(key) is None:
            continue
        raw = p[key]
        if type(raw) not in (str, int):
            raise ValueError(f"请检查{label}上报 ID。")
        identifier = str(raw).strip()
        if identifier:
            result[key] = identifier
    return result


def reporting_summary(p: dict[str, Any]) -> str:
    labels = [label for name, label in SERVICES if p.get(f"report_to_{name}") is True]
    return " · 已开启上报 " + "、".join(labels) if labels else ""
