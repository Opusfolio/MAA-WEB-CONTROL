"""Local, instance-bound protocol between a Web process and its independent supervisor."""
from __future__ import annotations

import json
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

from . import backup
from .storage import _replace_bytes
from .version import release_key
from .web_snapshot import digest, disjoint, local, read_file, require


DEFAULTS = dict(startup=False, scheduled=False, auto_install=False, channel='stable')
HANDOFF = 76
OUTCOMES = {
    'idle': '', 'updated': 'Web 已升级，新进程通过健康检查。',
    'failed': 'Web 安装未完成，仍使用原程序。请检查发行包、权限、依赖和备份空间。',
    'rolled_back': '新 Web 未通过检查，已恢复原程序；没有覆盖现有数据。',
}


def settings(value: dict) -> dict:
    require(isinstance(value, dict) and value.keys() == DEFAULTS.keys()
            and value['channel'] in ('stable', 'preview')
            and all(type(value[k]) is bool for k in ('startup', 'scheduled', 'auto_install'))
            and (not value['auto_install'] or value['startup'] or value['scheduled']))
    return dict(value)


def atomic(path: Path, raw: bytes) -> None:
    # All callers use fixed filenames under an already validated, private directory.
    backup._stat(path)
    _replace_bytes(path, raw)


def save(path: Path, document: dict) -> None:
    atomic(path, (json.dumps(document, allow_nan=False, sort_keys=True) + '\n').encode())


def document(path: Path) -> dict:
    return backup._document(read_file(path, 4096))


def compatible(current: str, tag: str, instance: str) -> bool:
    old, new = release_key('v' + current), release_key(tag)
    return bool(old and new and old[:2] == new[:2] and new > old
                and (instance == 'test' or (instance == 'production' and '-' not in tag)))


@dataclass(frozen=True)
class Managed:
    root: Path
    instance: str
    boot: str

    @property
    def workspace(self) -> Path:
        return self.root.with_name('.maa-web-' + self.root.name)

    def verify(self, *, initialize=False) -> None:
        """Only provision from the supervisor. Neither root nor channel is selected by HTTP."""
        from .web_recovery import _data_id
        require(self.instance in ('production', 'test') and re.fullmatch('[0-9a-f]{32}', self.boot))
        root = local(self.root)
        require(not os.path.lexists(root / '.git') and root == root.resolve())
        area = self.workspace
        disjoint(root, area)
        owner = {'instance': self.instance, 'data': _data_id(root), 'root': digest(os.fsencode(str(root)))}
        if initialize and not os.path.lexists(area):
            local(area, exists=False).mkdir(mode=0o700)
            save(area / 'owner.json', owner)
        local(area)
        info = area.stat()
        if os.name != 'nt':
            require(info.st_uid == os.geteuid() and not stat.S_IMODE(info.st_mode) & 0o077)
        require(document(area / 'owner.json') == owner, '维护目录与实例不匹配。')

    def download_source(self) -> str:
        # The independently installed supervisor still validates exactly four
        # fields in data/web_update.json, including when taking a checkpoint.
        path = self.workspace / 'download-source.json'
        if not backup._stat(path):
            return 'github'
        value = document(path)
        require(value in ({'source': 'github'}, {'source': 'gitee'}))
        return value['source']

    def approved(self, tag: str, sha256: str) -> bool:
        try:
            self.verify()
            return document(self.workspace / 'approval.json') == {
                'instance': self.instance, 'tag': tag, 'sha256': sha256,
            }
        except (OSError, ValueError):
            return False

    def prepare(self, current: str, tag: str, sha256: str, automatic: bool, package: bytes) -> None:
        self.verify()
        require(compatible(current, tag, self.instance) and digest(package) == sha256)
        require(not automatic or self.approved(tag, sha256))
        atomic(self.workspace / 'package.zip', package)
        save(self.workspace / 'request.json', dict(boot=self.boot, current=current, instance=self.instance,
                                                  tag=tag, sha256=sha256, automatic=automatic))

    def consume(self, current: str) -> tuple[bytes, str, str]:
        from .web_package import MAX_PACKAGE
        self.verify()
        request = document(self.workspace / 'request.json')
        require(request.keys() == {'current', 'instance', 'boot', 'tag', 'sha256', 'automatic'}
                and request['current'] == current and request['boot'] == self.boot
                and request['instance'] == self.instance and type(request['automatic']) is bool)
        tag, sha = request['tag'], request['sha256']
        require(compatible(current, tag, self.instance))
        raw = read_file(self.workspace / 'package.zip', MAX_PACKAGE)
        require(digest(raw) == sha)
        if request['automatic']:
            require(self.approved(tag, sha))
            # Consume before installing. A rollback must not trigger another automatic attempt.
            (self.workspace / 'approval.json').rename(self.workspace / f'used-{self.boot}.json')
        return raw, tag, sha
