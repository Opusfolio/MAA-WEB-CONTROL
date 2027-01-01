"""Translate a scoped training snapshot for MaaCore's append-time Copilot precheck."""
from __future__ import annotations

import json
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .copilot_files import CopilotFileError
from .copilot_review import CopilotChanged
from .maa_versions import MISSING_VERSION, read_core_version
from .options import operator_options, supports_core_624


def check_operbox_core(adapter, *, connected: bool) -> None:
    version = read_core_version(adapter, load_if_missing=False)
    if version == MISSING_VERSION and not connected:
        return
    if not supports_core_624(version):
        raise CopilotFileError("一图流辅助编队需要 MaaCore v6.24.0 或以上，请更新核心或关闭辅助编队。")


def _integer(value, low: int, high: int, *, optional=False) -> int:
    if optional and value is None:
        return 0
    if type(value) is not int or not low <= value <= high:
        raise CopilotFileError("已同步的练度字段无效，请重新同步。")
    return value


def native_roster(snapshot: dict | None, version: str, root: Path, client: str) -> bytes:
    if not version or not isinstance(snapshot, dict) or snapshot.get("version") != version:
        raise CopilotChanged("一图流练度已变化或已清除，请重新选择并核对。")
    rows = snapshot.get("operators")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 4096:
        raise CopilotFileError("一图流练度不可用，请先同步干员数据。")
    catalogue = {op["id"]: op for op in operator_options(root, client, include_ids=True)
                 if "id" in op and not op.get("is_virtual")}
    seen, own = set(), []
    for row in rows:
        key = row.get("id") if isinstance(row, dict) else None
        if not isinstance(key, str) or key in seen or key not in catalogue:
            raise CopilotFileError("一图流干员与当前资源不一致，请更新资源并重新同步。")
        seen.add(key)
        local = catalogue[key]
        mastery, modules = row.get("mastery"), row.get("modules")
        if not isinstance(mastery, list) or len(mastery) > 3 or not isinstance(modules, dict):
            raise CopilotFileError("已同步的技能或模组数据无效，请重新同步。")
        # Skill order matters. Missing mastery must not shift the indices of later skills.
        # The native reader uses level/type, not skill/equipment ids or free-form API text.
        own.append(dict(
            id=key, name=local["name"], own=True, rarity=local.get("rarity", 0),
            elite=_integer(row.get("elite"), 0, 2), level=_integer(row.get("level"), 1, 90),
            potential=_integer(row.get("potential"), 1, 6, optional=True),
            mainSkillLevel=_integer(row.get("skill"), 1, 7, optional=True),
            skills=[dict(level=_integer(value, 0, 3, optional=True)) for value in mastery],
            equips=[dict(type=kind, level=_integer(modules[kind], 0, 3))
                    for kind in ("X", "Y", "A", "D", "B") if modules.get(kind) is not None],
        ))
    # Same eligibility check as OperBoxAssistHelper.CheckData. A valid
    # zero-mastery slot counts, even if other operators have no skills.
    if not any(op["skills"] for op in own):
        raise CopilotFileError("一图流记录缺少技能数据，请先导入完整练度并重新同步，或关闭辅助编队。")
    return json.dumps(dict(done=True, source="yituliu", own_opers=own), ensure_ascii=False,
                      separators=(",", ":")).encode("utf-8")


@contextmanager
def operbox_call(call, data: bytes):
    # CopilotTask::set_params loads and prechecks all list entries synchronously.
    # Never persist the private roster in the content-addressed job cache.
    with tempfile.TemporaryDirectory(prefix="maa-operbox-") as directory:
        path = Path(directory) / "operbox.json"
        path.write_bytes(data)
        native = call.model_copy(deep=True)
        native.params["operbox_data_path"] = str(path)
        yield native
