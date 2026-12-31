"""Bounded infrastructure receipts. Only explicit final evidence qualifies a custom shift."""
from datetime import datetime, timedelta, timezone
from typing import Callable

from .infrast_policy import INFRAST_FACILITY_VALUES
from .infrast_rooms import valid_intents


_FACILITIES = frozenset(INFRAST_FACILITY_VALUES.values())
_SUBTASKS = {f'Infrast{name}Task': name for name in _FACILITIES}
_ASSISTANT_ROOM = ('Control', 0)
_ASSISTANT_COUNTS = {'assistant_visits', 'assistant_confirms'}
_ISSUES = {'NotEnoughStaff': 'staff', 'ProductIncorrect': 'product', 'ProductUnknown': 'product',
           'ProductChangeFail': 'product', 'CustomInfrastRoomGroupsMatchFailed': 'group'}
_SIGNALS = {'CustomInfrastRoomOperators': 'operators', 'InfrastConfirmButton': 'confirms'}
_KEPT = ('facility_empty', 'room_no_intent', 'candidates_working', 'candidates_low_mood', 'candidates_unavailable')
_SWIPES = ('InfrastOperListSlowlySwipeToTheRight', 'InfrastOperListSwipeToTheLeft')
_ROOM_ACTIONS = {
    'InfrastDormDoubleConfirmButton': ('Dorm', 'transfer', '宿舍已执行调动在岗干员的二次确认操作。'),
    'UnlockClues': ('Reception', 'exchange', '会客室已点击开启线索交流。'),
    'UnlockCluesIsFake': ('Reception', 'recheck', '仍检测到开启交流按钮，请核对线索交流状态。'),
    'SendClues': ('Reception', 'send', '会客室已点击赠送线索入口。'),
    'InfrastClueQuickSendDuplicates': ('Reception', 'quick_send', '已点击快捷传递重复线索。'),
    **{f'ClueGiveTo{rank}Confirm': ('Reception', 'send_confirm', '已执行赠送线索确认操作。')
       for rank in ('1st', '2nd', '3rd', '4th')},
}
_ACTION_ROOMS = {key: facility for facility, key, _ in _ROOM_ACTIONS.values()}


def _action_room(room: dict) -> bool:
    # InfrastReceptionTask only enters the single reception room at index 0.
    return room['facility'] == 'Dorm' or (room['facility'] == 'Reception' and room['index'] == 0)


def room_action(data: dict) -> tuple[str, str, str] | None:
    if data.get('subtask') != 'ProcessTask':
        return None
    detail = data.get('details')
    task = detail.get('task') if type(detail) is dict else None
    return _ROOM_ACTIONS.get(task.removeprefix('Infrast@')) if type(task) is str else None


# Limit both signal counts and room cardinality; a full run must still fit the archive.
_LIMIT, _COUNT, _DAY_MS = 32, 9999, 86400000


def _number(v, low=0, high=_COUNT):
    return type(v) is int and low <= v <= high


def _room_key(d):
    name, index = d.get('facility'), d.get('index')
    if type(name) is str and name in _FACILITIES and _number(index, 0, _LIMIT - 1):
        return name, index
    return None


def missing_dorms(data: dict) -> list[int]:
    """Only require a staffing action for planned rooms. Keeping eligible candidates is intentional."""
    dorms = data.get('planned', {}).get('Dorm', [])
    settled = {r['index'] for r in data['rooms'] if r['facility'] == 'Dorm' and (r['confirms'] or r.get('kept'))}
    return [i + 1 for i, intent in enumerate(dorms) if intent not in ('skip', 'keep') and i not in settled]


def layout_failure(msg: int, outer: dict) -> int | None:
    """A failed layout can precede the first room. Zero means count unavailable."""
    if (msg != 20000 or outer.get('taskchain') != 'Infrast' or outer.get('subtask') != 'InfrastInfoTask'
            or outer.get('what') != 'FacilityLayoutRecognitionFailed'):
        return None
    detail = outer.get('details')
    attempts = detail.get('attempts') if isinstance(detail, dict) else None
    return attempts if _number(attempts, 1, 99) else 0


def layout_warning(attempts: int) -> str:
    return '基建设施布局识别失败' + (f'（尝试 {attempts} 次）' if attempts else '')


def infrast_warning(data: dict) -> str:
    notes = [f"宿舍 {i} 缺少换班确认" for i in missing_dorms(data)]
    if 'layout_failed_attempts' in data:
        notes.insert(0, layout_warning(data['layout_failed_attempts']))
    if data.get('assistant') == 'failed':
        notes.append('更换助理失败')
    elif data.get('assistant') == 'unconfirmed':
        notes.append('更换助理缺少确认')
    return '，'.join(notes)


def valid_infrast(data) -> bool:
    if not (type(data) is dict and data.keys() - {'planned', 'assistant', 'layout_failed_attempts'}
            == {'plan_index', 'rooms', 'process', 'truncated'}
            and (data['plan_index'] is None or _number(data['plan_index'], 0, 2147483647))
            and ('planned' not in data or _number(data['plan_index'], 0, 31) and valid_intents(data['planned']))
            and type(data['truncated']) is bool and type(data['rooms']) is list and len(data['rooms']) <= _LIMIT
            and type(data['process']) is list and len(data['process']) <= len(_FACILITIES) + 1
            and ('assistant' not in data or data['assistant'] in ('failed', 'unconfirmed'))
            and ('layout_failed_attempts' not in data or _number(data['layout_failed_attempts'], 0, 99))
            and (data['rooms'] or data['process'] or data.get('planned') or data.get('assistant')
                 or 'layout_failed_attempts' in data)):
        return False
    seen = set()
    for room in data['rooms']:
        if not (type(room) is dict and room.keys() - {'swipes', 'kept', 'actions'} - _ASSISTANT_COUNTS == {
                    'facility', 'index', 'visits', 'elapsed_ms', 'operators', 'confirms', 'issues'}
                and ('swipes' not in room or _number(room['swipes'], 1))
                and ('kept' not in room or room['kept'] in _KEPT)
                and _room_key(room) and _room_key(room) not in seen and _number(room['visits'], 1)
                and (room['elapsed_ms'] is None or _number(room['elapsed_ms'], 1, _DAY_MS))
                and _number(room['operators']) and _number(room['confirms']) and type(room['issues']) is list
                and len(room['issues']) <= 3 and all(i in _ISSUES.values() for i in room['issues'])
                and len(set(room['issues'])) == len(room['issues'])):
            return False
        if 'actions' in room:
            actions = room['actions']
            if (not _action_room(room) or type(actions) is not dict or not actions
                    or any(_ACTION_ROOMS.get(k) != room['facility'] or not _number(n, 1) for k, n in actions.items())):
                return False
        if room.keys() & _ASSISTANT_COUNTS:
            if not (_room_key(room) == _ASSISTANT_ROOM
                    and _number(room.get('assistant_visits'), 1, room['visits'])
                    and _number(room.get('assistant_confirms'), 0, room['confirms'])):
                return False
        seen.add(_room_key(room))
    seen.clear()
    for item in data['process']:
        if not (type(item) is dict and item.keys() == {'facility', 'errors', 'recovered'}
                and type(item['facility']) is str and item['facility'] in _FACILITIES | {'unknown'}
                and item['facility'] not in seen and _number(item['errors'], 1)
                and _number(item['recovered'], 0, item['errors'])
                and (item['facility'] != 'unknown' or not item['recovered'])):
            return False
        seen.add(item['facility'])
    return True


class InfrastReceipts:
    """One native invocation; callers gate every event through BatchReceipts."""

    def __init__(self, params: dict, planned: dict | None = None):
        mode = params.get('mode')
        plan = params.get('plan_index') if type(mode) is int and mode == 10000 else None
        self.data = dict(plan_index=plan if _number(plan, 0, 2147483647) else None,
                         rooms=[], process=[], truncated=False)
        if _number(plan, 0, 31) and valid_intents(planned):
            self.data['planned'] = {k: list(v) for k, v in planned.items()}
        facilities = params.get('facility')
        self._assistant_expected = type(facilities) is list and 'AssistantChange' in facilities
        self._assistant_failed = False
        self._assistant_confirmed = False
        self._rooms, self._process = {}, {}
        self._room = self._entered = self._previous = None
        self._in_room = False
        self._facility = None
        self._pending_errors = 0

    def conclude(self) -> str:
        """Only on an admitted, non-interrupted TaskChainCompleted, never on login recovery."""
        if self._assistant_failed:
            self.data['assistant'] = 'failed'
        if 'layout_failed_attempts' in self.data or self._assistant_failed:
            return 'task_error'
        if self._assistant_expected and not self._assistant_confirmed:
            self.data['assistant'] = 'unconfirmed'
        return 'missing_receipt' if self.data.get('assistant') or missing_dorms(self.data) else ''

    def recent_room(self) -> int | None:
        # In-memory hint only. First-visit order is not reliable on re-entry.
        return self.data['rooms'].index(self._room) if self._room is not None else None

    def close_visit(self, end: datetime) -> None:
        if self._room is None:
            return
        # Never display an earlier subtotal as the total of an incomplete revisit.
        if self._previous is not None:
            ms = (end - self._entered) // timedelta(milliseconds=1)
            if ms > 0 and ms + self._previous <= _DAY_MS:
                self._room['elapsed_ms'] = self._previous + ms
        self._room = None

    def _enter(self, key, now, scope):
        self._in_room = False
        if key is None:
            self._room = None  # An invalid boundary cannot time the preceding visit.
            self._scope(None)
            self.data['truncated'] = True
            return
        self.close_visit(now)
        self._scope(scope)
        if key not in self._rooms:
            if len(self._rooms) >= _LIMIT:
                self.data['truncated'] = True
                return
            room = dict(facility=key[0], index=key[1], visits=0, elapsed_ms=None, operators=0, confirms=0, issues=[])
            self._rooms[key] = room
            self.data['rooms'].append(room)
        room = self._rooms[key]
        self._previous = room['elapsed_ms'] if room['visits'] else 0
        room['elapsed_ms'] = None
        if self._increment(room, 'visits'):
            if scope == 'AssistantChange' and key == _ASSISTANT_ROOM:
                room.setdefault('assistant_visits', 0)
                room.setdefault('assistant_confirms', 0)
                self._increment(room, 'assistant_visits')
            self._room, self._entered = room, now
            self._in_room = True

    def _increment(self, item, field):
        if item[field] == _COUNT:
            self.data['truncated'] = True
            return False
        item[field] += 1
        return True

    def _scope(self, facility):
        if self._facility != facility:
            self._facility = facility
            self._pending_errors = 0

    def observe(self, msg: int, outer: dict, now: Callable[[], datetime]) -> None:
        if (attempts := layout_failure(msg, outer)) is not None:
            self.data['layout_failed_attempts'] = max(attempts, self.data.get('layout_failed_attempts', 0))
            return
        sub = outer.get('subtask')
        facility = _SUBTASKS.get(sub) if type(sub) is str else None
        if facility == 'AssistantChange':
            if msg == 20001:
                self._assistant_expected = True
                self._assistant_confirmed = False
            elif msg == 20000:
                # Entry can fail before a Control room or a ProcessTask is ever reported.
                self._assistant_failed = True
        if msg == 20002 and sub == 'ProcessTask' and self._in_room and self._room:
            # Completed UI actions are not evidence of successful staffing or a transfer of clues.
            detail = outer.get('details')
            task = detail.get('task') if type(detail) is dict else None
            if type(task) is str and task.removeprefix('Infrast@') in _SWIPES:
                self._room.setdefault('swipes', 0)
                self._increment(self._room, 'swipes')
            elif (_action_room(self._room) and (action := room_action(outer))
                    and action[0] == self._room['facility'] == self._facility):
                counts = self._room.setdefault('actions', {})
                counts.setdefault(action[1], 0)
                self._increment(counts, action[1])
        elif msg == 20000 and sub == 'ProcessTask':
            name = self._facility or 'unknown'
            if name not in self._process:
                self._process[name] = dict(facility=name, errors=0, recovered=0)
                self.data['process'].append(self._process[name])
            if self._increment(self._process[name], 'errors'):
                self._pending_errors += 1
        elif msg == 20001 and facility:
            self._in_room = False
            self._scope(facility)
            self._pending_errors = 0
        elif msg in (20000, 20002) and facility and self._facility == facility:
            self._in_room = False
            if msg == 20002 and self._pending_errors:
                self._process[facility]['recovered'] += self._pending_errors
            self._scope(None)
        elif msg == 20003:
            what, details = outer.get('what'), outer.get('details')
            if type(what) is not str or type(details) is not dict:
                return
            key = _room_key(details)
            # v6.23.3: assistant changes revisit the physical Control room, but
            # ProcessTask failures and completions still belong to AssistantChange.
            assistant = facility == 'AssistantChange' and key == _ASSISTANT_ROOM
            if assistant and what not in ('EnterFacility', 'InfrastConfirmButton'):
                return
            if facility and key and facility != key[0] and not assistant:
                return
            scope = facility or (key and key[0])
            if what == 'EnterFacility':
                self._enter(key, now().astimezone(timezone.utc), scope)
            elif self._in_room and self._room and key and self._facility == scope and self._rooms.get(key) is self._room:
                if what in _SIGNALS:
                    if self._increment(self._room, _SIGNALS[what]) and assistant:
                        self._increment(self._room, 'assistant_confirms')
                        self._assistant_confirmed = True
                        self._assistant_failed = False
                elif what in _ISSUES and _ISSUES[what] not in self._room['issues']:
                    self._room['issues'].append(_ISSUES[what])
                elif what == 'CustomInfrastRoomKeptUnchanged' and details.get('reason') in _KEPT:
                    self._room['kept'] = details['reason']
