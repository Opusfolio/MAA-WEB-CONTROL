"""Local, single-writer reservations for at-most-once notification attempts."""
from __future__ import annotations

import hashlib
import json
import re
import stat
from datetime import date, datetime, timedelta, timezone
from pathlib import Path, PureWindowsPath
from threading import Lock

from .storage import _replace_bytes


_MAX_CLAIMS = 8192
_MAX_BYTES = 1024 * 1024
_US = timedelta(microseconds=1)
_RETENTION_US = timedelta(days=31) // _US
_EPOCH = datetime.min.replace(tzinfo=timezone.utc)
_MAX_TIME = (datetime.max.replace(tzinfo=timezone.utc) - _EPOCH) // _US


class NoticeClaimError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("无法安全记录通知发送标记，本次通知已跳过。")


def _digest(kind: str, identity: str, key: str) -> str:
    if (type(kind) is not str or type(identity) is not str or type(key) is not str
            or not re.fullmatch(r"[0-9A-Fa-f]{64}", identity)):
        raise ValueError
    if kind == "daily":
        if len(key) != 10 or date.fromisoformat(key).isoformat() != key:
            raise ValueError
    elif kind not in ("anomaly", "quiet", "dispatch", "advance") or not re.fullmatch(r"[0-9a-f]{32}", key):
        raise ValueError
    return hashlib.sha256(f"{kind}:{identity.lower()}:{key}".encode("ascii")).hexdigest()


def _local_path(path: Path) -> Path:
    # Check from the root down, without resolving a link or probing a share.
    if (not isinstance(path, Path) or not path.name or ".." in path.parts
            or str(path).startswith(("\\\\", "//")) or (path.drive and not path.root)):
        raise ValueError
    path = path.absolute()
    if path.drive.startswith("\\\\"):
        raise ValueError
    for part in path.parts[1:]:
        if ":" in part or part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved():
            raise ValueError
    for parent in reversed(path.parents):
        info = parent.lstat()
        if (not stat.S_ISDIR(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError
    return path


def _read_local(path: Path) -> bytes | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > _MAX_BYTES
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError
    with path.open("rb") as stream:
        raw = stream.read(_MAX_BYTES + 1)
    if len(raw) != info.st_size:
        raise ValueError
    return raw


def _encode(claims: dict[str, int]) -> bytes:
    checksum = hashlib.sha256(json.dumps(claims).encode("ascii")).hexdigest()
    return (json.dumps({"version": 1, "claims_us": claims, "sha256": checksum}) + "\n").encode("ascii")


def _decode(raw: bytes) -> dict[str, int]:
    doc = json.loads(raw.decode("ascii"))
    claims = doc.get("claims_us") if isinstance(doc, dict) else None
    if not isinstance(claims, dict) or not 1 <= len(claims) <= _MAX_CLAIMS:
        raise ValueError
    for digest, stamp in claims.items():
        if not re.fullmatch(r"[0-9a-f]{64}", digest) or type(stamp) is not int or not 0 <= stamp <= _MAX_TIME:
            raise ValueError
    # Machine-owned format: also reject duplicate fields, wrong versions and
    # checksum mismatches. The checksum detects damage, not hostile writers.
    if _encode(claims) != raw:
        raise ValueError
    return claims


class NoticeClaims:
    """Use one instance per server. A successful claim is never rolled back on send failure."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = Lock()
        self._snapshot: bytes | None = None
        self._claims: dict[str, int] = {}

    def claim(self, kind: str, identity: str, key: str, now: datetime, *, quiet_repeat_minutes: int = 0) -> bool:
        """Only opt-in quiet reminders can renew a reservation, in place."""
        try:
            digest = _digest(kind, identity, key)
            if (type(quiet_repeat_minutes) is not int or not 0 <= quiet_repeat_minutes <= 11451
                    or quiet_repeat_minutes and kind != "quiet"):
                raise ValueError
            if not isinstance(now, datetime) or now.utcoffset() != timedelta(0):
                raise ValueError
            stamp = (now - _EPOCH) // _US
            with self._lock:
                self._path = _local_path(self._path)
                raw = _read_local(self._path)
                if self._snapshot is None and raw is not None:
                    self._claims = _decode(raw)
                    self._snapshot = raw
                elif raw != self._snapshot:
                    # Under the single-writer contract, deletion or external
                    # replacement (even with an older valid file) is unsafe.
                    raise ValueError

                cutoff = stamp - _RETENTION_US
                last = self._claims.get(digest)
                if last is not None and last > cutoff:
                    if not quiet_repeat_minutes or stamp - last < quiet_repeat_minutes * 60_000_000:
                        return False
                # The most recent successful write is also the clock fence.
                if self._claims and max(self._claims.values()) > stamp:
                    raise ValueError
                kept = {k: t for k, t in self._claims.items() if t > cutoff}
                if digest not in kept and len(kept) >= _MAX_CLAIMS:
                    raise ValueError
                kept[digest] = stamp
                content = _encode(kept)
                _replace_bytes(self._path, content)
                self._snapshot, self._claims = content, kept
                return True
        except (OSError, ValueError, TypeError, OverflowError, RecursionError):
            raise NoticeClaimError() from None
