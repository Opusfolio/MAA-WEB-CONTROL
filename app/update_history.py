"""Bounded maintenance evidence, never an update request, retry queue or authorization.

Share one instance between the service's update workers. Internal operation IDs live
only in this process. Neither the file nor the public view contains free-form text.
"""
from __future__ import annotations

import json
import re
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from uuid import uuid4

from . import backup
from .storage import _replace_bytes
from .version import release_key
from .web_snapshot import _part, read_file


MAX_ENTRIES = 60
MAX_BYTES = 64 * 1024
_COMPONENTS = {'core', 'resource', 'web'}
_ACTIONS = {'check', 'download', 'install', 'rollback'}
_TRIGGERS = {'manual', 'startup', 'scheduled', 'automatic'}
_RESULTS = {'ok', 'failed', 'blocked', 'interrupted', 'pending_restart', 'rolled_back'}
_STAGES = {'', 'check', 'download', 'verify', 'extract', 'backup', 'install', 'reload', 'rollback', 'restart', 'handoff', 'health'}
_REASONS = {'', 'busy', 'stopping', 'policy', 'unavailable', 'no_update', 'no_package', 'requires_cdk', 'timeout',
            'network', 'http', 'rate_limited', 'invalid_response', 'invalid_package', 'permission', 'storage',
            'approval', 'conflict', 'cancelled', 'interrupted', 'reload_failed', 'unknown'}
_ENUMS = {'component': _COMPONENTS, 'action': _ACTIONS, 'trigger': _TRIGGERS, 'status': _RESULTS | {'running'},
          'stage': _STAGES, 'reason': _REASONS}
_FIELDS = {*_ENUMS, 'started_at', 'finished_at', 'current', 'target', 'http_status', 'attempts'}
_NUM = r'(?:0|[1-9][0-9]{0,5})'
_CORE = re.compile(rf'v?{_NUM}\.{_NUM}\.{_NUM}(?:-(?:alpha|beta|rc)\.{_NUM})?(?:\+build\.{_NUM})?')
_RESOURCE = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?')


def _version(component: str, value: str) -> str:
    # Resource names, arbitrary SemVer identifiers and build hashes are not safe labels.
    if type(value) is not str or not value or len(value) > 48:
        return ''
    if component == 'web':
        return value if release_key('v' + value.removeprefix('v')) else ''
    if component == 'core':
        return value if _CORE.fullmatch(value) else ''
    if component == 'resource' and _RESOURCE.fullmatch(value):
        try:
            datetime.fromisoformat(value)
            return value
        except ValueError:
            pass
    return ''


def _choice(value, allowed: set[str], fallback='') -> str:
    return value if type(value) is str and value in allowed else fallback


def _number(value, low: int, high: int) -> int | None:
    return value if type(value) is int and low <= value <= high else None


def _timestamp(value) -> bool:
    return (type(value) is str and len(value) <= 32 and value.endswith('+00:00')
            and datetime.fromisoformat(value).isoformat() == value)


def _valid(row) -> bool:
    if type(row) is not dict or row.keys() != _FIELDS:
        return False
    if not all(type(row[k]) is str and row[k] in choices for k, choices in _ENUMS.items()):
        return False
    if not _timestamp(row['started_at']):
        return False
    if row['finished_at'] == '':
        if row['status'] not in ('running', 'interrupted'):
            return False
    elif row['status'] == 'running' or not _timestamp(row['finished_at']):
        return False
    return (all(row[k] == _version(row['component'], row[k]) for k in ('current', 'target'))
            and row['http_status'] == _number(row['http_status'], 100, 599)
            and row['attempts'] == _number(row['attempts'], 0, 99))


def validate_history(raw: bytes) -> list[dict]:
    """Reject the whole document rather than projecting unrecognized fields into an export."""
    try:
        if type(raw) is bytes and len(raw) <= MAX_BYTES:
            doc = backup._document(raw)
            if (doc.keys() == {'version', 'entries'} and type(doc['version']) is int and doc['version'] == 1
                    and type(doc['entries']) is list and len(doc['entries']) <= MAX_ENTRIES
                    and all(_valid(row) for row in doc['entries'])):
                return doc['entries']
    except (ValueError, TypeError, OverflowError, RecursionError):
        pass
    raise ValueError('维护历史格式不正确。')


def _local(path: Path) -> Path:
    path = Path(path)
    if not path.name or (path.drive and not path.root) or '..' in path.parts:
        raise ValueError
    path = path.absolute()
    if str(path).startswith(('\\\\', '//')):
        raise ValueError
    for part in path.parts[1:]:
        _part(part)
    return path


def _read(path: Path, *, create=False) -> bytes | None:
    # Check each ancestor before descending; mkdir(parents=True) could follow a link.
    for parent in reversed(path.parents):
        if backup._stat(parent, directory=True) is None:
            if not create:
                return None
            parent.mkdir(mode=0o700, exist_ok=True)
            if not backup._stat(parent, directory=True):
                raise ValueError
    return read_file(path, MAX_BYTES) if backup._stat(path) else None


class UpdateHistory:
    def __init__(self, path: Path) -> None:
        self._lock = Lock()
        self._available = False
        self._rows: list[tuple[str, dict]] = []
        try:
            self._path = _local(path)
            self._prior = _read(self._path)
            rows = validate_history(self._prior) if self._prior is not None else []
            for row in rows:
                # No worker survives a process restart. Do not invent an end time,
                # restart the work, or write during a read-only health probe.
                if row['status'] == 'running':
                    row.update(status='interrupted', reason='interrupted')
                self._rows.append(('', row))
            self._available = True
        except Exception:
            # An unreadable or unsafe history disables only this optional recorder.
            pass

    def snapshot(self) -> dict:
        with self._lock:
            entries = [row.copy() for _, row in self._rows] if self._available else []
            return {'available': self._available, 'entries': entries}

    @contextmanager
    def _record(self):
        # Keep every recorder failure (including clock and ID generation errors)
        # out of the installation path. Never claim that an unsaved row is durable.
        with self._lock:
            try:
                yield
            except Exception:
                self._available = False

    def _save(self) -> None:
        doc = {'version': 1, 'entries': [row for _, row in self._rows]}
        raw = (json.dumps(doc, separators=(',', ':'), allow_nan=False) + '\n').encode('ascii')
        # Under the single-service lease any external replacement, even valid
        # JSON, is unexpected. Preserve it for review instead of overwriting it.
        if len(raw) > MAX_BYTES or _read(self._path, create=True) != self._prior:
            raise ValueError
        _replace_bytes(self._path, raw)
        self._prior = raw

    def begin(self, component: str, action: str, *, trigger='manual', current='', target='') -> str:
        with self._record():
            if (not self._available or not _choice(component, _COMPONENTS) or not _choice(action, _ACTIONS)
                    or not _choice(trigger, _TRIGGERS)):
                return ''
            key = uuid4().hex
            row = dict(component=component, action=action, trigger=trigger, status='running',
                       started_at=datetime.now(timezone.utc).isoformat(), finished_at='',
                       current=_version(component, current), target=_version(component, target),
                       stage='', reason='', http_status=None, attempts=None)
            self._rows.insert(0, (key, row))
            del self._rows[MAX_ENTRIES:]
            self._save()
            return key
        return ''

    def finish(self, id: str, status: str, *, stage='', reason='', http_status=None, attempts=None,
               current='', target='') -> None:
        with self._record():
            if not self._available or type(id) is not str or not id:
                return
            row = next((row for key, row in self._rows if key == id), None)
            if row is None or row['status'] != 'running':
                return
            if not _choice(status, _RESULTS):
                status, reason = 'interrupted', 'unknown'
            component = row['component']
            row.update(status=status, stage=_choice(stage, _STAGES), reason=_choice(reason, _REASONS, 'unknown'),
                       http_status=_number(http_status, 100, 599), attempts=_number(attempts, 0, 99),
                       current=_version(component, current) or row['current'],
                       target=_version(component, target) or row['target'],
                       finished_at=datetime.now(timezone.utc).isoformat())
            self._save()

    def reconcile_web(self, phase: str, current: str) -> None:
        """Consume a committed supervisor result once. A restart alone proves nothing."""
        if type(phase) is not str or phase not in ('updated', 'failed', 'rolled_back'):
            return
        with self._record():
            if not self._available:
                return
            # Never search past a more recent installation to close an older one.
            row = next((row for _, row in self._rows if row['component'] == 'web' and row['action'] == 'install'
                        and row['status'] != 'blocked'), None)
            if row is None or row['status'] != 'pending_restart':
                return
            expected = row['target' if phase == 'updated' else 'current'].removeprefix('v')
            if not expected or expected != _version('web', current).removeprefix('v'):
                row.update(status='interrupted', reason='interrupted', finished_at='')
            else:
                row.update(status='ok' if phase == 'updated' else phase, stage='handoff' if phase == 'failed' else 'health',
                           reason='unknown' if phase == 'failed' else '', finished_at=datetime.now(timezone.utc).isoformat())
            self._save()
