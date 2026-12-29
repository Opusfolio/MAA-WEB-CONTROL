"""Read-only installation checks. Only fixed messages and a local minute may leave this module."""
from __future__ import annotations

import os

from .schedule_policy import validate_minute_key
from .web_managed import Managed


BUDGET_MINUTES = 10


class Preflight:
    def __init__(self):
        self.checks = []
        self.next_dispatch = None
        self.message = self.reason = ''

    def add(self, label: str, ok: bool | None, message: str, reason='policy') -> None:
        self.checks.append(dict(label=label, ok=ok, message=message))
        if ok is False and not self.message:
            self.message, self.reason = message, reason

    def directories(self, managed: Managed | None) -> None:
        label = '目录绑定与权限'
        if not managed:
            self.add(label, None, '未托管，无法核对维护目录。')
            return
        try:
            # Only owner metadata and directory stats. Never initialize, walk the
            # installation, write a test file, or claim the supervisor's lease.
            managed.verify()
            paths = (managed.root, managed.root / 'data', managed.workspace)
            accessible = all(os.access(path, os.R_OK | os.W_OK | os.X_OK) for path in paths)
        except (OSError, ValueError, RuntimeError) as exc:
            self.add(label, False, '无法核对实例和维护目录，请检查目录绑定、权限及是否为 Git 工作区。',
                     'permission' if isinstance(exc, OSError) else 'policy')
        else:
            self.add(label, accessible, '目录绑定与基础权限检查通过。' if accessible else
                     '程序、数据或维护目录权限不足，请由管理员核查。', 'permission')

    def window(self, callback) -> None:
        label = '维护窗口'
        if callback is None:
            self.add(label, None, '未接入定时调度。')
            return
        try:
            result = callback()
            blocked, minute = result['blocked'], result['next_dispatch']
            if type(blocked) is not bool or (minute is not None and not blocked):
                raise ValueError
            if minute is not None:
                self.next_dispatch = validate_minute_key(minute)
        except Exception:
            self.add(label, False, '无法核对定时派发，已暂停安装。', 'unavailable')
            return
        if self.next_dispatch:
            self.add(label, False, '维护窗口内有定时派发，请在任务结束后重试。', 'busy')
        elif blocked:
            self.add(label, False, '正在派发或定时配置异常，已暂停安装。', 'busy')
        else:
            self.add(label, True, f'当前及接下来 {BUDGET_MINUTES} 分钟内没有定时派发。')

    def public(self) -> dict:
        return dict(checks=self.checks, budget_minutes=BUDGET_MINUTES,
                    next_dispatch=self.next_dispatch, allowed=not self.message)
