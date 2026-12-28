"""Positive evidence of navigation, never a blacklist of expensive actions."""
from __future__ import annotations


# MaaCore's entry lists reference <return node>@QuickSwitch@<destination>#next
# and <scope>@ReturnButtons#next. No confirmation or reward nodes are here.
# AbstractTask shortens details.task to its last component. Only the NEXT
# callback's pre_task can attest which Open/Entry (or loading wait) just ran.
_ROUTES = {
    'RecruitBegin': ('Recruit', 'RecruitBegin', 'ToRecruit'),
    'InfrastBegin': ('Infrast', 'Infrast@MainThemes', 'ToInfrast'),
    'StageBegin': ('Fight', 'Fight@GoLastBattle', 'ToTerminal'),
    'VisitBegin': ('Visit', 'VisitBegin', 'ToHome'),
    'MallBegin': ('Mall', 'MallBegin', 'ToMall'),
    'AwardBegin': ('Award', 'AwardBegin', 'ToHome'),
    'MailBegin': ('MailReturnToHome', 'MailReturnToHome', 'ToHome'),
}

# A homepage tile is a nested ProcessTask, not a QuickSwitch. In particular,
# the outer DoNothing starts a subtask. Never accept it by itself, nor a
# guessed '*Default' name, a theme change, or the mail collection flow.
_HOME = {
    'RecruitBegin': ('Recruit', 'Recruit'),
    'InfrastBegin': ('Infrast', 'Infrast'),
    'StageBegin': ('Fight', 'Terminal'),
    'VisitBegin': ('Visit', 'Friends'),
    'MallBegin': ('Mall', 'Mall'),
    'AwardBegin': ('Award', 'Task'),
}


def _home_sequence(entry: str, clicks: int):
    parent, tile = _HOME[entry]
    first, button = tile + '-Entry', tile + 'Default'
    outer = (entry, entry, parent, 'DoNothing', 1, 'MatchTemplate')
    yield (20001, *outer)
    for msg in (20001, 20002):
        yield (msg, first, '', first, 'DoNothing', 1, 'JustReturn')
    for n in range(1, clicks + 1):
        for msg in (20001, 20002):
            yield (msg, first, first if n == 1 else button, button, 'ClickSelf', n, 'MatchTemplate')
    # A normal local Stop has no matching SubTaskCompleted. It is NOT evidence
    # of an expired login. The outer task must then close on its original ID.
    yield (20001, first, button, 'Stop', 'Stop', 1, 'JustReturn')
    yield (20002, *outer)


class NavigationProof:
    """One uninterrupted ProcessTask, from its first Begin to the dialog.

    Only retain known names and counters. Never infer safety from the absence
    of a business receipt, or from the action being DoNothing (it can run sub).
    """
    def __init__(self, entry: str):
        self.entry = entry
        self.previous = entry
        scope, self._return_node, destination = _ROUTES[entry]
        switch = f'{self._return_node}@QuickSwitch@{destination}'
        self._open, self._select = switch + '@Open', switch + '@Entry'
        self._back = scope + '@ReturnButton'
        self._icon = self._back + '@LoadingIcon'
        self._text = self._back + '@LoadingText'
        self._delay = self._back + '@LoadingTextPostDelay'
        self._counts = {entry: 1}
        self._pending: tuple[str, str, str, int] | None = None
        self._home_paths: list[tuple] = []
        self._before = ''  # pre_task on the last completed node (also on a miss)
        self.navigated = False

    def _next(self) -> tuple[tuple[str, str], ...]:
        previous = self.previous
        if previous == self._open:
            return ((self._select, 'ClickSelf'),)
        if previous == self._select:
            # Never follow a click into a battle or the mail collection flow.
            if self._return_node in (self.entry, 'Infrast@MainThemes'):
                return ((self._return_node, 'DoNothing'),)
            return ()
        if previous == self._text:
            return ((self._text, 'DoNothing'), (self._delay, 'DoNothing'))
        if previous == 'Recruit':
            return (('RecruitBegin', 'DoNothing'),)
        if previous in ('Infrast', 'Infrast@InfrastLoading'):
            return (('Infrast@InfrastLoading', 'DoNothing'),)
        choices = ()
        if previous in (self.entry, self._back, self._icon, self._delay):
            choices = ((self._back, 'ClickSelf'), (self._open, 'ClickSelf'))
        if previous in (self._back, self._icon):
            choices += ((self._icon, 'DoNothing'), (self._text, 'DoNothing'))
        if self.entry == 'InfrastBegin' and previous in (self.entry, 'Infrast@MainThemes', 'InfrastBegin@InfrastLoading'):
            choices += (('InfrastBegin@InfrastLoading', 'DoNothing'),)
        return choices

    def missed(self, previous: str) -> bool:
        # Do not certify a truncated Open/Entry, shortened name or unpaired
        # click just because the following recognition failed.
        return (not self._home_paths and self._pending is None and previous == self._before
                and self.previous in (self.entry, _HOME.get(self.entry, (None,))[0], 'Infrast@MainThemes',
                                      'Infrast@InfrastLoading', 'InfrastBegin@InfrastLoading'))

    def observe(self, message: int, first: str, previous: str, detail: dict, *, hit: bool) -> bool:
        task, action, count = detail.get('task'), detail.get('action'), detail.get('exec_times')
        if type(count) is not int or not isinstance(task, str):
            return False
        if (not self._home_paths and self.entry in _HOME and self.previous == self.entry
                and not self.navigated and not self._pending and task == _HOME[self.entry][0]):
            self._home_paths = [tuple(_home_sequence(self.entry, n)) for n in (1, 2)]
        if self._home_paths:
            record = (message, first, previous, task, action, count, detail.get('algorithm'))
            matches = [p[1:] for p in self._home_paths if p[0] == record]
            if not matches:
                return False
            self._home_paths = [p for p in matches if p]
            if not self._home_paths:
                self._before, self.previous = self.entry, _HOME[self.entry][0]
                self.navigated = True
            return True
        if first != self.entry or previous != self.previous:
            return False
        if hit:
            return self._pending is None and count == 1 and previous not in (self._open, self._text)
        if message == 20001 and self._pending is None:
            for name, expected in self._next():
                if (task in (name, name.rsplit('@', 1)[-1]) and action == expected
                        and count == self._counts.get(name, 0) + 1):
                    self._pending = (name, task, expected, count)
                    return True
        elif message == 20002 and self._pending is not None:
            name, started, expected, times = self._pending
            if (task, action, count) == (started, expected, times):
                self._pending = None
                self._counts[name] = count
                self._before, self.previous = self.previous, name
                self.navigated |= name in (self._select, self._back)
                return True
        return False
