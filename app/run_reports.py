"""Bounded, read-only evidence of execution. Never a queue, guard or accounting input.

Only bounded numbers, flags, dates and closed enums reach disk. Task keys, commands, raw OCR, resource
paths, selected accounts, exception strings and raw callbacks are never copied.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable
from copy import deepcopy
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable

from .batch_receipts import BatchReceipts
from .callback_safety import (CLIENT_FAILURES, NATIVE_FATAL, TASK_ISSUES, client_failure, fatal_reason,
                              subtask_abort, task_issue)
from .copilot_receipts import valid_clears
from .fight_attempts import FightAttempts, valid_fight
from .infrast_receipts import InfrastReceipts, valid_infrast
from .models import CopilotProgress
from .profile_metadata import task_step_ids
from .storage import _replace_bytes

MAX_RUNS, MAX_PER_IDENTITY, MAX_STEPS = 1000, 200, 500
MAX_BYTES = 6 * 1024 * 1024
_KINDS = set("StartUp Fight Infrast Recruit Mall Award SwitchTheme Roguelike Copilot SSSCopilot ParadoxCopilot CloseDown Depot OperBox OperProgress DepotMaintain Reclamation Custom UserDataUpdate StrongholdProtocol unknown".split())
_SOURCES = set("queue single manual scheduled remote tool copilot".split())
_STATUSES = set("running completed partial failed stopped interrupted review unconfirmed skipped".split())
_STEPS = set("not_run queued running completed failed skipped stopped unconfirmed recovered".split())
_REASONS = {"", *NATIVE_FATAL, *CLIENT_FAILURES, *TASK_ISSUES, *"interrupted disconnected missing_receipt stop_failed timeout storage_error cancelled unknown connect append dispatch post_action task_error disabled conditions not_due stock_unknown stock_met closed paused deferred stopped simulated insufficient not_reached login_expired".split()}
_KEYS = set("identity id day started_at ended_at source schedule status simulated reason post_action steps omitted".split())
_STEP_KEYS = set("order kind attempt status reason started_at ended_at".split())
_IO_ERRORS = (OSError, ValueError, TypeError, OverflowError, RecursionError)


def _require(ok: bool) -> None:
    if not ok:
        raise ValueError("逐轮战报格式不正确。")


def _unique(pairs: list) -> dict:
    row = dict(pairs)
    _require(len(row) == len(pairs))
    return row


def _number(value, minimum: int = 1) -> bool:
    return type(value) is int and minimum <= value <= 2147483647


def _time(value) -> bool:
    return (isinstance(value, str) and len(value) <= 32 and value.endswith('+00:00')
            and datetime.fromisoformat(value).isoformat() == value)


def _valid_schedule(slot) -> bool:
    return (type(slot) is dict and slot.keys() == {'slot', 'time', 'mode', 'once', 'force'}
            and _number(slot['slot']) and isinstance(slot['time'], str)
            and bool(re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', slot['time']))
            and slot['mode'] in ('snapshot', 'follow') and type(slot['once']) is type(slot['force']) is bool)


def _recovery_complete(steps: list[dict], index: int) -> bool:
    if index + 2 >= len(steps):
        return False
    original, wake, retry = steps[index:index + 3]
    return (original['kind'] in ('Recruit', 'Infrast', 'Fight', 'Mall', 'Award')
            and original['attempt'] == 1 and 'target' not in original and 'target' not in retry
            and original['started_at'] and original['ended_at'] and original['reason'] == 'login_expired'
            and wake['kind'] == 'StartUp' and wake['attempt'] > 1 and wake['status'] == 'completed'
            and any(s['kind'] == 'StartUp' and s['status'] == 'completed' and s['order'] == wake['order']
                    and s['attempt'] + 1 == wake['attempt'] for s in steps[:index])
            and retry['status'] == 'completed' and retry['kind'] == original['kind']
            and retry['order'] == original['order'] and retry['attempt'] == original['attempt'] + 1)


def _validate(row: dict) -> None:
    _require(type(row) is dict and row.keys() == _KEYS and re.fullmatch('[0-9a-f]{64}', row['identity'])
             and re.fullmatch('[0-9a-f]{32}', row['id']) and date.fromisoformat(row['day']).isoformat() == row['day']
             and _time(row['started_at']) and (row['ended_at'] is None or _time(row['ended_at']))
             and row['source'] in _SOURCES and row['status'] in _STATUSES and type(row['simulated']) is bool
             and row['reason'] in _REASONS and row['post_action'] in ('none', 'requested', 'completed', 'skipped', 'error')
             and type(row['steps']) is list and len(row['steps']) <= MAX_STEPS and _number(row['omitted'], 0))
    _require(_valid_schedule(row['schedule']) if row['source'] == 'scheduled' else row['schedule'] is None)
    for step in row['steps']:
        _require(type(step) is dict and step.keys() - {'target', 'infrast', 'fight', 'copilot'} == _STEP_KEYS and _number(step['order'])
                 and step['kind'] in _KINDS and _number(step['attempt']) and step['status'] in _STEPS
                 and (step['reason'] in _REASONS or step['reason'] == 'annihilation_missing')
                 and (step['started_at'] is None or _time(step['started_at']))
                 and (step['ended_at'] is None or _time(step['ended_at'])))
        if 'target' in step:
            _require(step['kind'] == 'Fight' and _number(step['target']))
        if step['reason'] == 'annihilation_missing':
            _require(step['kind'] == 'Fight' and step['status'] == 'skipped' and not row['simulated']
                     and step['started_at'] and step['ended_at'])
        if 'copilot' in step:
            data = step['copilot']
            _require(row['source'] == 'copilot' and step['kind'] == 'Copilot' and not row['simulated']
                     and step['started_at'] and step['status'] in ('running', 'completed', 'failed', 'stopped', 'unconfirmed')
                     and valid_clears(data) and (step['status'] != 'completed' or len(data['cleared']) == data['total']))
        if 'infrast' in step:
            _require(step['kind'] == 'Infrast' and not row['simulated'] and step['started_at']
                     and step['status'] in ('running', 'completed', 'failed', 'stopped', 'unconfirmed', 'recovered')
                     and valid_infrast(step['infrast']))
        if 'fight' in step:
            _require(step['kind'] == 'Fight' and not row['simulated'] and step['started_at']
                     and step['status'] in ('running', 'completed', 'failed', 'stopped', 'unconfirmed', 'recovered')
                     and valid_fight(step['fight']) and (not step['fight']['exhausted'] or step['ended_at']))
        if step['status'] == 'completed':
            _require(not row['simulated'] and step['started_at'] and step['ended_at'] and not step['reason'])
    recovered = [i for i, s in enumerate(row['steps']) if s['status'] == 'recovered']
    if recovered:
        _require(len(recovered) == 1 and row['source'] == 'scheduled' and _recovery_complete(row['steps'], recovered[0]))
    if row['status'] == 'completed':
        _require(not row['simulated'] and not row['reason'] and not row['omitted'] and row['ended_at']
                 and any(s['status'] == 'completed' for s in row['steps'])
                 and all(s['status'] in ('completed', 'skipped', 'recovered') for s in row['steps']))


def read_run_history(raw: bytes) -> list[dict]:
    """Shared by the offline backup verifier and the runtime loader."""
    try:
        _require(len(raw) <= MAX_BYTES)
        doc = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique)
        _require(type(doc) is dict and doc.keys() == {'version', 'runs'} and type(doc['version']) is int
                 and doc['version'] == 1 and type(doc['runs']) is list and len(doc['runs']) <= MAX_RUNS)
        seen, counts = set(), {}
        for position, row in enumerate(doc['runs']):
            _validate(row)
            _require(row['id'] not in seen and (position == 0 or row['status'] != 'running'))
            seen.add(row['id'])
            key = row['identity']
            counts[key] = counts.get(key, 0) + 1
            _require(counts[key] <= MAX_PER_IDENTITY)
        return doc['runs']
    except _IO_ERRORS:
        raise ValueError('逐轮战报格式不正确。') from None


def _encoded(row: dict) -> bytes:
    return json.dumps(row, separators=(',', ':'), allow_nan=False).encode('ascii')


def _close_steps(steps: Iterable[dict], reason: str, *, final: bool = True) -> None:
    for step in steps:
        if step['status'] in ('queued', 'running'):
            step.update(status='unconfirmed', reason=reason)
        elif final and step['status'] == 'not_run' and not step['reason']:
            step['reason'] = 'not_reached'


class RunReports:
    """One writer on the runner event loop. Persist before native start and on receipts.

    The archive is independent of execution_ledger: a reporting I/O error can
    never advance a counter, suppress a guard or cause a task to be retried.
    """
    def __init__(self, path: Path | None, events, *, now: Callable[[], datetime] | None = None):
        self.path, self.events, self.available = path, events, path is not None
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._rows: list[dict] = []
        self._active: dict | None = None
        # One process-local association only, never a field of an archived row.
        self._monitor_run = None
        self._monitor_tasks: list[tuple[str, str, str]] = []
        self._prior = b''
        self._reset()
        if path is None:
            return
        try:
            if path.is_symlink():
                raise ValueError('invalid history path')
            with path.open('rb') as src:
                self._rows = read_run_history(src.read(MAX_BYTES + 1))
        except FileNotFoundError:
            pass
        except _IO_ERRORS:
            self._disable()
            return
        if self._rows and self._rows[0]['status'] == 'running':
            # Do not fabricate an end time or resume the previous process's queue.
            old = self._rows[0]
            old.update(status='interrupted', reason='interrupted', ended_at=None)
            _close_steps(old['steps'], 'interrupted')
            self._cache_prior()
            self._save()
        events.add_listener(self._observe)

    def _reset(self) -> None:
        self._by_key: dict[str, dict] = {}
        self._pending: dict[int, dict] = {}
        self._infrast: dict[int, InfrastReceipts] = {}
        self._fights: dict[int, FightAttempts] = {}
        self._step_issues: dict[int, str] = {}
        self._queue = BatchReceipts()
        self._dispatching = False
        self._external = False
        self._appending = None
        self._interrupted: int | None = None
        self._stage = 'connect'

    def _stamp(self) -> str:
        return self._now().astimezone(timezone.utc).isoformat()

    def _disable(self) -> None:
        self.available = False
        self._active = None
        self._reset()
        self.events.emit('history.error', '逐轮战报读写异常，已保留原文件并停用本次服务的逐轮记录。', level='error')

    def _cache_prior(self) -> None:
        # Previously closed rows are immutable; encode them only once per run.
        parts = [b',' + _encoded(row) for row in self._rows[1:]]
        self._sizes = [len(part) for part in parts]
        self._prior = b''.join(parts)

    def _save(self) -> None:
        try:
            first = self._rows[0]
            _validate(first)
            prefix = b'{"version":1,"runs":[' + _encoded(first)
            while len(prefix) + len(self._prior) + 3 > MAX_BYTES and len(self._rows) > 1:
                self._rows.pop()
                self._prior = self._prior[:-self._sizes.pop()]
            _require(len(prefix) + len(self._prior) + 3 <= MAX_BYTES)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            _replace_bytes(self.path, prefix + self._prior + b']}\n')
        except _IO_ERRORS:
            self._disable()

    def snapshot(self, identity: str) -> dict:
        rows = [{k: deepcopy(v) for k, v in row.items() if k != 'identity'} for row in self._rows
                if self.available and row['identity'] == identity]
        return {'history_available': self.available, 'runs': rows}

    def active_identity(self) -> str | None:
        return self._active['identity'] if self.available and self._active else None

    def running_fight(self, run_id: str, identity: str, key: int) -> bool:
        return bool(self.available and self._dispatching and self._active and not self._active['simulated']
                    and self._active['source'] in ('queue', 'manual', 'single')
                    and self._active['identity'] == identity and self._active['id'] == run_id
                    and key in self._fights and self._pending.get(key, {}).get('status') == 'running')

    def reduce_fight_limit(self, key: int, times: int) -> None:
        if key in self._fights:
            self._fights[key].reduce_limit(times)

    def retained(self, identity: str) -> list[dict] | None:
        """Borrow rows for synchronous internal projections only; never return them from an API."""
        if not self.available:
            return None
        return [{k: v for k, v in row.items() if k != 'identity'} for row in self._rows if row['identity'] == identity]

    def latest(self, identity: str) -> dict | None:
        row = next((r for r in self._rows if r['identity'] == identity), None)
        if not self.available or row is None:
            return None
        result = {k: deepcopy(v) for k, v in row.items() if k != 'identity'}
        if row is self._active and self._infrast:
            hints = {id(self._pending[key]): receipt.recent_room()
                     for key, receipt in self._infrast.items() if key in self._pending}
            for step, projected in zip(row['steps'], result['steps']):
                index = hints.get(id(step))
                if index is not None and step['status'] == 'running':
                    projected['recent_room'] = index
        return result

    def task_positions(self, identity: str, run_id: str, tasks) -> list[int]:
        """Match execution order to the current saved profile, including single-task runs.

        Return one-based positions only. Zero means the task no longer has an
        unambiguous match. Never include names, keys or parameters in receipts.
        """
        if not self.available or self._monitor_run != (identity, run_id) or not self._monitor_tasks:
            return []
        positions = {}
        for index, task in enumerate(tasks, 1):
            positions[task.id] = 0 if task.id in positions else index
        result = []
        for key, kind, name in self._monitor_tasks:
            index = positions.get(key, 0)
            if index and name and (tasks[index-1].type, tasks[index-1].name) == (kind, name):
                result.append(index)
            else:
                result.append(0)
        return result if any(result) else []

    def begin(self, run_id: str, identity: str, day: str, calls: list, *, source: str, simulated: bool,
              tasks=(), schedule: dict | None = None, post_action: bool = False) -> None:
        if not self.available or not identity:
            return
        self._reset()
        # Remote profile queues also contain ordinary daily recruitment.
        self._external = source == 'tool' or (source == 'remote' and not tasks)
        self._monitor_run = (identity, run_id)
        self._monitor_tasks = [(t.id, t.type, getattr(t, 'name', '')) for t in tasks[:MAX_STEPS]]
        seen = 1
        prior = []
        for row in self._rows:
            if row['identity'] == identity:
                seen += 1
                if seen > MAX_PER_IDENTITY:
                    continue
            prior.append(row)
        self._active = dict(identity=identity, id=run_id, day=day, started_at=self._stamp(), ended_at=None,
                            source=source, schedule=deepcopy(schedule), status='running', simulated=simulated,
                            reason='', post_action='skipped' if post_action else 'none', steps=[], omitted=0)
        self._rows = [self._active, *prior[:MAX_RUNS-1]]
        self._cache_prior()
        # Record what was selected as well as what was expanded by the compiler.
        by_id = {c.task_id: (i, c) for i, c in enumerate(calls)}
        for order, task in enumerate(tasks, 1):
            if not task.enabled:
                self._step(None, task.type, order, skip='disabled')
                continue
            keys = task_step_ids(task.id, task.type, task.params)
            matches = sorted(by_id.pop(key) for key in keys if key in by_id)
            if not matches:
                self._step(None, task.type, order, skip='conditions')
            for _, call in matches:
                self._plan(call, order)
        for order, (_, call) in enumerate(by_id.values(), len(tasks)+1):
            self._plan(call, order)
        self._save()

    def _plan(self, call, order: int) -> None:
        if call.params.get('enable') is False:
            self._step(None, call.type, order, skip='disabled')
        elif call.type == 'DepotMaintain':
            if call.params.get('update_depot'):
                self._step(call.task_id + ':depot', 'Depot', order)
            for i, _ in enumerate(call.params.get('targets', [])):
                self._step(f'{call.task_id}:fight-{i}', 'Fight', order, target=i+1)
        else:
            # Keep the existing archive vocabulary. A host sync is not an OperBox receipt.
            self._step(call.task_id, 'UserDataUpdate' if call.type == 'Yituliu' else call.type, order)

    def _step(self, key, kind, order, *, skip='', attempt=1, target=None) -> dict | None:
        steps = self._active['steps']
        if len(steps) >= MAX_STEPS:
            self._active['omitted'] += 1
            return None
        step = dict(order=order, kind=kind if kind in _KINDS else 'unknown', attempt=attempt,
                    status='skipped' if skip else 'not_run', reason=skip, started_at=None, ended_at=None)
        if target is not None:
            step['target'] = target
        steps.append(step)
        if key is not None:
            self._by_key[key] = step
        return step

    def skip(self, key: str, reason: str) -> None:
        step = self._by_key.get(key)
        if step and step['status'] == 'not_run':
            step.update(status='skipped', reason=reason)

    def roster_sync(self, key: str, status: str) -> None:
        step = self._by_key.get(key)
        if not step or step['kind'] != 'UserDataUpdate':
            return
        if status == 'running' and step['status'] == 'not_run':
            self._stage = 'task_error'
            step.update(status=status, started_at=self._stamp())
        elif step['status'] == 'running' and status in ('completed', 'failed', 'stopped'):
            reason = {'failed': 'task_error', 'stopped': 'stopped'}.get(status, '')
            step.update(status=status, ended_at=self._stamp(), reason=reason)
        else:
            return
        self._save()

    def skip_inventory(self, key: str, reason: str) -> None:
        self.skip(key + ':depot', reason)
        for name in self._by_key:
            if name.startswith(key + ':fight-') and name[len(key)+7:].isdigit():
                self.skip(name, reason)

    def login_recovered(self, key: str) -> None:
        if self._active and self._interrupted is not None:
            steps, i = self._active['steps'], self._interrupted
            self._interrupted = None
            if _recovery_complete(steps, i) and steps[i + 2] is self._by_key.get(key):
                steps[i]['status'] = 'recovered'
                self._save()

    def appending(self, call) -> None:
        if not self._active:
            return
        self._stage = 'append'
        step = self._by_key.get(call.task_id)
        if step and step['status'] != 'not_run':
            previous = step
            step = self._step(call.task_id, call.type, step['order'], attempt=step['attempt'] + 1,
                              target=step.get('target'))
            if step:
                # Keep ordinary startup attempts together too: a successful
                # second attempt may be the one authorising a later recovery.
                steps = self._active['steps']
                if self._interrupted is not None:
                    index = self._interrupted + (1 if call.type == 'StartUp' else 2)
                else:
                    index = steps.index(previous) + 1
                steps.insert(index, steps.pop())
        self._appending = step

    def bound(self, key: int, call, *, planned_rooms: dict | None = None) -> None:
        if self._active:
            enabled = call.params.get('enable') is not False
            self._queue.bind(key, enabled)
            if self._appending:
                if enabled:
                    # BatchReceipts rejects the entire ambiguous batch. Keep
                    # both affected entries instead of losing the first one.
                    if type(key) is not int or key in self._pending:
                        self._appending.update(status='unconfirmed', reason='missing_receipt')
                    else:
                        self._pending[key] = self._appending
                        if self._appending['kind'] == call.type == 'Infrast':
                            self._infrast[key] = InfrastReceipts(call.params, planned_rooms)
                        elif self._appending['kind'] == call.type == 'Fight':
                            self._fights[key] = FightAttempts(call.params)
                else:
                    self.skip(call.task_id, 'conditions')
            self._appending = None
            self._stage = 'dispatch'

    def dispatch(self, *, monitored: bool = False) -> None:
        if not self._active:
            return
        self._dispatching = True
        self._queue.dispatch(monitored=monitored)
        for step in self._pending.values():
            step.update(status='queued')
        self._save()

    def drained(self, *, returned: bool = True, login_expired: bool = False) -> None:
        if not self._active:
            return
        terminal = self._queue.take_terminal()
        if returned and terminal is not None:
            self._observe(terminal, expired=login_expired and not self._queue.stopping)
            if not self._active:
                return  # The report could not be persisted.
        self._dispatching = False
        self._stage = 'task_error' if returned else 'dispatch'
        # A concurrent host-side sync outlives this native batch.
        _close_steps(self._pending.values(), 'simulated' if self._active['simulated'] else 'missing_receipt', final=False)
        self._pending.clear()
        self._infrast.clear()
        self._fights.clear()
        self._step_issues.clear()
        self._queue.reset()

    def copilot_progress(self, key: int, progress: CopilotProgress) -> None:
        # The runner subscribes after the report listener admits the chain start.
        # Only the normal chain boundaries write history to disk.
        step = self._pending.get(key)
        if (self._active and self._active['source'] == 'copilot' and not self._active['simulated']
                and step and step['kind'] == 'Copilot' and step['status'] == 'running'):
            step['copilot'] = {'total': progress.total, 'cleared': list(progress.cleared)}

    def evidence(self, task_id: str, reason: str) -> None:
        """Only an admitted terminal can be upgraded by verified evidence."""
        step = self._by_key.get(task_id)
        if (not step or not step['ended_at'] or not step['started_at']
                or step['reason'] == 'login_expired' or step['reason'] in NATIVE_FATAL):
            return
        if reason and step['status'] in ('completed', 'unconfirmed'):
            step.update(status='unconfirmed' if reason == 'missing_receipt' else 'failed', reason=reason)
        elif not reason and step['status'] == 'unconfirmed' and step['reason'] == 'missing_receipt':
            if 'copilot' in step:
                return  # Only item settlements can establish a list clear.
            step.update(status='completed', reason='')
        else:
            return
        self._save()

    def _observe(self, event, *, expired: bool = False) -> None:
        if not self._active:
            return
        post = {'runner.post_action': 'requested', 'runner.post_action.completed': 'completed',
                'runner.post_action.error': 'error', 'runner.post_action.skipped': 'skipped'}
        if event.type in post:
            self._active['post_action'] = post[event.type]
            self._save()
            return
        if not self._dispatching or self._active['simulated']:
            return
        if event.type == 'runner.stopping':
            self._queue.stopping = True
        if event.type != 'maa.callback' or not isinstance(event.detail, dict):
            return
        if self._queue.defer_terminal(event):
            return
        msg, outer = event.detail.get('message'), event.detail.get('details')
        if type(msg) is not int:
            return
        if msg in (0, 1, 3, 5) or (msg == 2 and isinstance(outer, dict) and outer.get('what') in ('Disconnect', 'ResolutionChanged')):
            self._queue.reset()
            return
        if msg not in (10000, 10001, 10002, 10004, 20000, 20001, 20002, 20003) or not isinstance(outer, dict):
            return
        key = outer.get('taskid')
        if type(key) is not int or key not in self._pending:
            return
        step = self._pending[key]
        if not self._queue.admit(key, msg, outer.get('taskchain') == step['kind']):
            return
        if key in self._fights:
            attempts = self._fights[key]
            detail = outer.get('details')
            attempts.observe(10000 if expired and msg == 10002 else msg, outer, detail if isinstance(detail, dict) else {})
            if attempts.data:
                step['fight'] = attempts.data
        if msg >= 20000:
            if msg == 20000 and (failure := client_failure(outer)):
                self._step_issues[key] = failure
            if conflict := task_issue(msg, outer):
                self._step_issues.setdefault(key, conflict)
            if abort := subtask_abort(msg, outer, monitored=self._queue.monitored):
                # The barrier rejects any later success for this batch. Retain
                # the cause on the affected attempt without storing task names.
                step.update(status='unconfirmed', reason=abort, ended_at=self._stamp())
                self._save()
                return
            if key in self._infrast:
                receipts = self._infrast[key]
                receipts.observe(msg, outer, self._now)
                if receipts.data['rooms'] or receipts.data['process'] or 'layout_failed_attempts' in receipts.data:
                    step['infrast'] = receipts.data
            return  # Only persist at the usual chain boundaries.
        if msg == 10001:
            step.update(status='running', started_at=self._stamp(), reason='')
            if key in self._infrast and 'planned' in self._infrast[key].data:
                step['infrast'] = self._infrast[key].data
        else:
            status, reason = {10000: ('failed', 'task_error'), 10002: ('completed', ''), 10004: ('stopped', 'stopped')}[msg]
            diagnostic = self._step_issues.pop(key, None)
            if msg == 10000:
                reason = fatal_reason(outer) or diagnostic or reason
            elif msg == 10002 and diagnostic in TASK_ISSUES:
                status, reason = 'failed', diagnostic
            if msg == 10002 and (items := step.get('copilot')) and len(items['cleared']) < items['total']:
                status, reason = 'unconfirmed', 'missing_receipt'
            if msg == 10002 and (step['kind'] in ('Depot', 'OperBox', 'OperProgress') or
                                 step['kind'] == 'Recruit' and self._external):
                status, reason = 'unconfirmed', 'missing_receipt'
            if msg == 10002 and not expired and key in self._infrast:
                receipts = self._infrast[key]
                reason = receipts.conclude()
                if reason:
                    step['infrast'] = receipts.data
                    status = 'failed' if reason == 'task_error' else 'unconfirmed'
            if status == 'completed' and key in self._fights and self._fights[key].annihilation_skipped:
                status, reason = 'skipped', 'annihilation_missing'
            if expired and reason not in NATIVE_FATAL:
                status, reason = ('failed' if msg == 10000 else 'unconfirmed'), 'login_expired'
                if self._active['source'] == 'scheduled':
                    self._interrupted = self._active['steps'].index(step)
            step.update(status=status, ended_at=self._stamp(), reason=reason)
            if key in self._infrast:
                self._infrast.pop(key).close_visit(datetime.fromisoformat(step['ended_at']))
            self._fights.pop(key, None)
            self._pending.pop(key)
        self._save()

    def finish(self, state: str, review: dict | None, *, partial: bool = False) -> None:
        row = self._active
        if not row:
            return
        if self._appending and state == 'Failed':
            self._appending.update(status='failed', reason='append', ended_at=self._stamp())
        _close_steps(row['steps'], 'simulated' if row['simulated'] else 'missing_receipt')
        outcomes = {s['status'] for s in row['steps']}
        if review:
            status, reason = 'review', review.get('reason', 'unknown')
        elif state == 'Failed':
            status, reason = 'failed', self._stage
        elif state == 'Stopped' and outcomes != {'skipped'}:
            status, reason = 'stopped', 'stopped'
        elif row['simulated']:
            status, reason = 'unconfirmed', 'simulated'
        elif row['post_action'] == 'error':
            status, reason = 'partial', 'post_action'
        elif partial or state == 'Partial' or outcomes.intersection({'failed', 'stopped'}):
            status, reason = 'partial', 'task_error'
        elif not outcomes or outcomes == {'skipped'}:
            status, reason = 'skipped', 'conditions'
        elif (state != 'Completed' or row['omitted'] or 'completed' not in outcomes
              or not outcomes.issubset({'completed', 'skipped', 'recovered'})):
            status, reason = 'unconfirmed', 'missing_receipt'
        else:
            status, reason = 'completed', ''
        row.update(status=status, reason=reason, ended_at=self._stamp())
        self._active = None
        self._reset()
        self._save()
