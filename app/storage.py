from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .models import Profile


PROFILE_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+$")


class ProfileConflict(ValueError):
    def __init__(self) -> None:
        super().__init__("配置版本不一致，文件已被修改、删除或同名配置已存在。请重新载入或另存草稿。")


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
        path = self._path_for(profile.name)
        payload = profile.model_dump(mode="json", exclude_none=True)
        content = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        with self._write_lock:
            if check:
                _require_version(path, expected)
            tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
            try:
                with tmp:
                    tmp.write(content)
                    tmp.flush()
                    os.fsync(tmp.fileno())
                _replace_with_retry(Path(tmp.name), path)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
        return _etag(content)

    def delete_versioned(self, name: str, *, expected: str | None) -> None:
        path = self._path_for(name)
        if not expected:
            raise ProfileConflict()
        with self._write_lock:
            _require_version(path, expected)
            path.unlink()

    def ensure_defaults(self, profiles: list[Profile]) -> list[str]:
        created: list[str] = []
        for profile in profiles:
            try:
                self.save_versioned(profile, expected=None)
            except ProfileConflict:
                continue
            created.append(profile.name)
        return created

    def _path_for(self, name: str) -> Path:
        if not PROFILE_NAME_PATTERN.fullmatch(name):
            raise ValueError("Profile name can only contain letters, numbers, dot, dash, and underscore.")
        return self.root / f"{name}.json"


def _replace_with_retry(src: Path, dst: Path, *, retries: int = 5, delay: float = 0.05) -> None:
    for attempt in range(retries):
        try:
            src.replace(dst)
            return
        except PermissionError:
            if attempt == retries - 1:
                raise
            time.sleep(delay)
