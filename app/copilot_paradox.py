"""Read-only Paradox preview, using one local battle data snapshot per batch."""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from pathlib import Path

from .options import battle_characters, operator_records


class ParadoxCatalogue:
    def __init__(self, source: Path, client: str):
        chars = battle_characters(source)
        self.by_stage = defaultdict(list)
        self.by_code = defaultdict(list)
        self.operators = {op["id"]: op for op in operator_records(chars, client, include_ids=True)
                          if "id" in op and not op.get("is_virtual")}
        # Index before filtering by client so an unavailable exact match
        # can never be silently replaced by a different operator.
        for key, row in chars.items():
            if not isinstance(row, dict):
                continue
            stage = row.get("handbookStageId")
            if isinstance(stage, str) and stage:
                self.by_stage[stage].append(key)
            match = re.fullmatch(r"char_[0-9]+_([a-zA-Z0-9_]+)", key)
            if match:
                self.by_code[match[1]].append(key)

    def target(self, row: dict) -> dict:
        stage = row["stage"]
        ids = self.by_stage.get(stage)
        method = "handbook"
        if not ids:
            match = re.fullmatch(r"mem_([a-zA-Z0-9_]+)_[0-9]+", stage)
            ids = self.by_code.get(match[1]) if match else None
            method = "codename"
        if not ids:
            return {"method": "unknown"}
        if len(ids) != 1:
            return {"method": "ambiguous"}
        op = self.operators.get(ids[0])
        if not op or not re.fullmatch(r"char_[0-9]+_[a-zA-Z0-9_]{1,96}", ids[0]):
            return {"method": "unavailable"}
        name = op["name"]
        if not name.strip() or len(name) > 64 or any(unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in name):
            return {"method": "unavailable"}
        # ParadoxRecognitionTask checks every operator group, including
        # localized names. Do not guess which conflicting declaration wins.
        names = {name, *op["names"].values()}
        groups = [row["operators"], *(group["operators"] for group in row["choices"])]
        skills = {entry["skill"] or 1 for group in groups for entry in group if entry["name"] in names}
        limit = op.get("skill_count")
        skill = next(iter(skills), 1)
        if limit == 0:
            skill = 0
        elif limit is None or len(skills) > 1 or skill > limit:
            skill = None
        return {"method": method, "id": ids[0], "name": name, "role": op["role"], "skill": skill}
