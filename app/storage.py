from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING

from .profile_metadata import display_label, profile_key
from .progression import prune_growth_tasks
from .task_copy import CopyError, insert_copy, review_copy

if TYPE_CHECKING:
    from .models import Profile


class ProfileConflict(ValueError):
    def __init__(self) -> None:
        super().__init__("配置版本不一致，文件已被修改、删除或同名配置已存在。请重新载入或另存草稿。")


class CopyTargetChanged(ValueError):
    def __init__(self) -> None:
        super().__init__("目标配置已变化或不存在，请重新选择并核对。")


def _unique_fields(pairs: list) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise CopyError("存在重复 JSON 键，请修复配置后重试。")
    return result


def _etag(content: bytes) -> str:
    return '"' + hashlib.sha256(content).hexdigest() + '"'


def _require_version(path: Path, expected: str | None) -> None:
    """Must run under the same lock as replace/unlink. None means create only."""
    try:
        actual = _etag(path.read_bytes())
    except FileNotFoundError:
        actual = None
    if expected != actual:
        raise ProfileConflict()


class ProfileStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self._write_lock = Lock()

    def list_names(self) -> list[str]:
        return sorted(path.stem for path in self.root.glob("*.json"))

    def catalog(self) -> dict:
        names = self.list_names()
        labels = {}
        for key in names:
            try:
                path = self._path_for(key)
                if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024 * 1024:
                    continue
                doc = json.loads(path.read_bytes())
                if isinstance(doc, dict) and doc.get("name") == key:
                    label = display_label(doc.get("display_name", ""))
                    if label:
                        labels[key] = label
            except (ValueError, RecursionError, OSError):
                # A damaged or concurrently removed file must not hide others.
                continue
        return {"profiles": names, "display_names": labels}

    def load(self, name: str, *, expected: str | None = None) -> Profile:
        return self.load_versioned(name, expected=expected)[0]

    def load_versioned(self, name: str, *, expected: str | None = None) -> tuple[Profile, str]:
        from .models import Profile

        path = self._path_for(name)
        # Derive both the snapshot and revision from exactly the same bytes.
        try:
            content = path.read_bytes()
        except FileNotFoundError as exc:
            if expected is not None:
                raise ProfileConflict() from exc
            raise FileNotFoundError(f"Profile not found: {name}") from exc
        revision = _etag(content)
        if expected is not None and expected != revision:
            raise ProfileConflict()
        return Profile.model_validate_json(content), revision

    def save(self, profile: Profile) -> Profile:
        # Internal setup/maintenance only. HTTP writers must use save_versioned.
        self._write(profile, check=False)
        return profile

    def save_versioned(self, profile: Profile, *, expected: str | None) -> str:
        return self._write(profile, check=True, expected=expected)

    def _write(self, profile: Profile, *, check: bool, expected: str | None = None) -> str:
        if expected is None:
            profile_key(profile.name)
        path = self._path_for(profile.name)
        payload = profile.model_dump(mode="json", exclude_none=True)
        content = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        with self._write_lock:
            if check:
                if expected is None and any(profile.name.casefold() == key.casefold() for key in self.list_names()):
                    raise ProfileConflict()
                _require_version(path, expected)
            _replace_bytes(path, content)
        return _etag(content)

    def copy_task(self, source: str, target: str, task_id: str, *, source_etag: str,
                  target_etag: str | None = None, position: int | None = None) -> dict:
        """Review without writing, or add exactly one row under both version checks.

        Use stored dictionaries, not completed models: a target may contain
        extension keys or omitted defaults that must survive this operation.
        """
        if not source_etag:
            raise ProfileConflict()
        if (target_etag is None) != (position is None):
            raise CopyTargetChanged()
        with self._write_lock:
            try:
                origin, _ = self._copy_input(source, source_etag)
            except FileNotFoundError:
                raise ProfileConflict() from None
            try:
                destination, version = self._copy_input(target, target_etag)
            except (FileNotFoundError, ProfileConflict):
                raise CopyTargetChanged() from None
            if position is None:
                return {**review_copy(origin, destination, task_id), "target_etag": version}
            updated = insert_copy(origin, destination, task_id, position)
            content = (json.dumps(updated, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8")
            if len(content) > 1024 * 1024:
                raise CopyError("插入后配置超过 1 MiB，未写入。")
            _replace_bytes(self._path_for(target), content)
            return {"target": target, "position": position, "enabled": False, "target_etag": _etag(content)}

    def prune_growth(self, name: str, expected: str, receipts: dict[str, dict]) -> dict | None:
        """Apply a verified run once, only while its stored profile is unchanged."""
        if not expected:
            raise ProfileConflict()
        with self._write_lock:
            raw, _ = self._copy_input(name, expected)
            removed, disabled = prune_growth_tasks(raw.get("tasks", []), receipts)
            if not removed:
                return None
            content = (json.dumps(raw, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8")
            if len(content) > 1024 * 1024:
                raise ValueError("更新后的配置超过大小限制。")
            path = self._path_for(name)
            _require_version(path, expected)
            _replace_bytes(path, content)
            return {"previous": expected, "revision": _etag(content), "removed": removed, "disabled": disabled}

    def _copy_input(self, name: str, expected: str | None) -> tuple[dict, str]:
        path = self._path_for(name)
        if path.is_symlink() or path.stat().st_size > 1024 * 1024 or not path.is_file():
            raise CopyError("复制仅支持 1 MiB 以内的普通配置文件。")
        content = path.read_bytes()
        version = _etag(content)
        if expected is not None and expected != version:
            raise ProfileConflict()
        data = json.loads(content.decode("utf-8"), object_pairs_hook=_unique_fields)
        if not isinstance(data, dict) or data.get("name") != name:
            raise CopyError("配置 ID 与文件名不符。")
        return data, version

    def delete_versioned(self, name: str, *, expected: str | None) -> None:
        path = self._path_for(name)
        if not expected:
            raise ProfileConflict()
        with self._write_lock:
            _require_version(path, expected)
            path.unlink()

    def ensure_defaults(self, profiles: list[Profile], *, reserved: tuple[str, ...] = ()) -> list[str]:
        # A missing source may be intentional. Do not turn a stale binding
        # into a runnable default after a restart.
        existing_bindings = {name.casefold() for name in reserved}
        created: list[str] = []
        for profile in profiles:
            if profile.name.casefold() in existing_bindings:
                continue
            try:
                self.save_versioned(profile, expected=None)
            except ProfileConflict:
                continue
            created.append(profile.name)
        return created

    def _path_for(self, name: str) -> Path:
        return self.root / f"{profile_key(name, legacy_posix=os.name == 'posix')}.json"


def _replace_bytes(path: Path, content: bytes) -> None:
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with tmp:
            tmp.write(content)
            tmp.flush()
            os.fsync(tmp.fileno())
        _replace_with_retry(Path(tmp.name), path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def _replace_with_retry(src: Path, dst: Path, *, retries: int = 5, delay: float = 0.05) -> None:
    for attempt in range(retries):
        try:
            src.replace(dst)
            return
        except PermissionError:
            if attempt == retries - 1:
                raise
            time.sleep(delay)
