"""Program-only swap for an independent, trusted supervisor holding its lifetime lock.

The source is stopped during install and rollback. A single atomic rename publishes
or retires the intent; the locations of the two images are the progress journal.
Never import from either image, launch a command, delete a tree or restore data.
"""
from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from . import backup, web_package, web_recovery as recovery, web_upgrade as upgrade
from .version import release_key
from .web_lock import LOCK_NAME, check_lease, web_lease
from .web_postflight import verify_data
from .web_snapshot import (MAX_BYTES, MAX_COUNT, PROGRAM_ROOT, SnapshotError, check_name, digest, disjoint,
                           local, program_version, read_file, read_source, require)


_MANAGED = {f"app/web_{name}.py" for name in ("supervisor", "self_update", "worker", "managed")}
_UNITS = (*sorted(PROGRAM_ROOT), "web", "app")
_END = 2 * len(_UNITS)
_FORMAT = "maa-web-switch-v1"


def _review(source: dict, package: bytes, tag: str, sha256: str) -> tuple[dict, dict]:
    require(isinstance(package, bytes), "请提供完整的发行包字节。")
    info, archive = web_package.decode(package, sha256)
    before, after = upgrade._program(source), upgrade._program(archive)
    current = release_key("v" + program_version(before))
    target = release_key(tag)
    require(info["kind"] == "release" and tag == "v" + program_version(after)
            and target and current and current[:2] == target[:2] and current < target
            and info["commit"] != before[".git_archival.txt"].decode("ascii").splitlines()[1],
            "仅支持同主次版本、不同提交且与指定标签一致的更高发行版。")
    require(upgrade._dependencies(before) == upgrade._dependencies(after), "依赖或构建声明已变化。")
    require(len(source) - len(before) + len(after) <= MAX_COUNT and sum(map(len, after.values()))
            + sum(len(raw) for name, raw in source.items() if name.startswith("data/")) <= MAX_BYTES)
    for files in (before, after):
        require(_MANAGED <= files.keys(), "发行版缺少托管更新组件。")
        for name, raw in files.items():
            check_name(name)
            if name.startswith("app/"):
                # Don't select a codec from the candidate. Also reject a source
                # cookie that would change the worker's interpretation later.
                text = raw.decode("utf-8-sig")
                for line in re.split(r"\r\n?|\n", text, maxsplit=2)[:2]:
                    cookie = re.match(r"^[ \t\f]*#.*?coding[:=][ \t]*([-\w.]+)", line, re.ASCII)
                    require(not cookie or cookie[1].lower() in ("utf-8", "utf8", "utf_8"), "程序源文件须为 UTF-8。")
                # A valid AST alone does not rule out e.g. return outside a function.
                compile(text, name, "exec", dont_inherit=True)
    return before, after


def _roots(root: Path, workspace: Path) -> None:
    recovery.installation(root)
    local(workspace)
    disjoint(root, workspace)
    require(root.parent == workspace.parent and root.stat().st_dev == workspace.stat().st_dev,
            "维护目录必须独立且与安装目录同级。")
    wanted = {name.casefold(): name for name in (*_UNITS, "data")}
    for path in root.iterdir():
        key = path.name.casefold()
        require(key != ".git" and wanted.get(key, path.name) == path.name, "安装目录存在 Git 或重名路径。")
        require(backup._stat(path, directory=stat.S_ISDIR(path.lstat().st_mode)))


def _id(path: Path, *, directory=True) -> str:
    info = backup._stat(path, directory=directory)
    require(info and info.st_ino, "无法确认切换文件身份。")
    return f"{info.st_dev}:{info.st_ino}"


def _instance(root: Path, workspace: Path) -> str:
    _roots(root, workspace)
    return digest(recovery._json({"root": [str(root.resolve()), _id(root)], "data": recovery._data_id(root),
                                  "lock": _id(root / "data" / LOCK_NAME, directory=False),
                                  "workspace": [str(workspace.resolve()), _id(workspace)]}))


def _storage(folder: Path, marker: Path) -> list[str]:
    return [_id(path) for path in (folder, folder / "checkpoint", folder / "old", folder / "new", marker)]


def _units(folder: Path) -> dict:
    return {name: _id(folder / name, directory=name not in PROGRAM_ROOT) for name in _UNITS}


def _sync(folder: Path) -> None:
    if os.name == "posix":
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _absent(path: Path) -> None:
    try:
        path.lstat()
    except FileNotFoundError:
        return
    raise SnapshotError("切换目标已存在，拒绝覆盖。")


def _rename(src: Path, dst: Path) -> None:
    # Fixed, checked names on the same filesystem; never fall back to copy/delete.
    require(backup._local(src) == src and backup._local(dst) == dst
            and backup._stat(src, directory=src.name not in PROGRAM_ROOT))
    _absent(dst)
    src.rename(dst)
    _sync(dst.parent)
    _sync(src.parent)


def _tree(files: dict) -> dict:
    tree = {}
    for name, raw in files.items():
        node = tree
        *parts, leaf = name.split("/")
        for part in parts:
            node = node.setdefault(part, {})
        node[leaf] = raw
    require(tree.keys() == set(_UNITS))
    return tree


def _stage(folder: Path, tree: dict) -> None:
    folder.mkdir(mode=0o700)
    for name, value in tree.items():
        path = folder / name
        if isinstance(value, dict):
            _stage(path, value)
        else:
            recovery._write(path, value)
            if name == "run.sh" and os.name == "posix":
                require(backup._stat(path))
                path.chmod(0o700)
    _sync(folder)


def _verify(path: Path, value: bytes | dict, *, allow_cache=False) -> None:
    if isinstance(value, bytes):
        require(read_file(path, len(value)) == value, "程序内容已变化，拒绝切换。")
        return
    require(backup._stat(path, directory=True))
    names = {item.name for item in path.iterdir()}
    # Python may create these during a health check. Never follow or silently
    # move an unreviewed subtree/link inside the snapshot's cache exclusion.
    if allow_cache and "__pycache__" in names:
        cache = path / "__pycache__"
        require(backup._stat(cache, directory=True))
        for item in cache.iterdir():
            require(item.suffix == ".pyc" and backup._stat(item))
        names.remove("__pycache__")
    require(names == value.keys(), "程序目录存在缺失或额外文件。")
    for name, child in value.items():
        _verify(path / name, child)


def _checkpoint(folder: Path, files: dict, root: Path) -> str:
    folder.mkdir(mode=0o700)
    manifest = recovery._json({"format": recovery._FORMAT, "source": recovery._data_id(root),
                               "files": recovery._hashes(files)})
    for index, name in enumerate(sorted(files)):
        recovery._write(folder / f"{index:04d}.bin", files[name])
    recovery._write(folder / recovery._MANIFEST, manifest)
    _sync(folder)
    return digest(manifest)


@dataclass(frozen=True)
class _Transaction:
    root: Path
    folder: Path
    meta: dict
    before: dict
    after: dict
    data_hashes: dict[str, str]

    @property
    def marker(self):
        return self.folder.parent / "switch"

    @property
    def pin(self):
        return f"{self.folder.name} {digest(recovery._json(self.meta))}\n".encode("ascii")

    def guard(self, lease, *, preparing=False):
        marker = self.folder / "ready" if preparing else self.marker
        require(_instance(self.root, self.folder.parent) == self.meta["instance"]
                and _storage(self.folder, marker) == self.meta["storage"], "切换事务不属于原安装，拒绝跨实例操作。")
        if lease is not None:
            check_lease(self.root / "data", lease)
        names = {"checkpoint", "new", "old", "package.zip", "manifest.json"}
        if preparing:
            names.add("ready")
        require({p.name for p in self.folder.iterdir()} == names
                and {p.name for p in marker.iterdir()} == {"pin"} and read_file(marker / "pin", 128) == self.pin
                and read_file(self.folder / "manifest.json", 8192) == recovery._json(self.meta)
                and digest(read_file(self.folder / "checkpoint" / recovery._MANIFEST, 2 * 1024 * 1024))
                == self.meta["checkpoint_sha256"], "切换清单已变化。")

    def verify_unit(self, folder, name, previous, *, staged=False):
        path = folder / name
        require(_id(path, directory=name not in PROGRAM_ROOT) == self.meta["old" if previous else "new"][name],
                "切换文件不属于原事务。")
        _verify(path, (self.before if previous else self.after)[name], allow_cache=name == "app" and not staged)

    def progress(self) -> int:
        old = {p.name for p in (self.folder / "old").iterdir()}
        new = {p.name for p in (self.folder / "new").iterdir()}
        # Each unit is first evacuated, then replaced. Only a prefix of these
        # operations is legal, including when interrupted halfway through a pair.
        count = len(old) + len(_UNITS) - len(new)
        require(0 <= count <= _END and old == set(_UNITS[:(count + 1) // 2]) and new == set(_UNITS[count // 2:]),
                "切换进度不一致，请保持停服。")
        if count % 2:
            _absent(self.root / _UNITS[count // 2])
        return count

    def position(self, lease, *, preparing=False) -> int:
        self.guard(lease, preparing=preparing)
        count = self.progress()
        for index, name in enumerate(_UNITS):
            self.verify_unit(self.folder / "old" if count > 2 * index else self.root, name, True)
            self.verify_unit(self.folder / "new" if count <= 2 * index + 1 else self.root, name, False, staged=preparing)
        return count

    def move(self, step: int, lease, *, undo=False):
        name = _UNITS[step // 2]
        previous = step % 2 == 0
        src, dst = (self.root, self.folder / "old") if previous else (self.folder / "new", self.root)
        if undo:
            src, dst = dst, src
        self.guard(lease)
        require(self.progress() == step + int(undo), "切换进度已变化。")
        # Check both halves of this pair before consuming either one.
        self.verify_unit(self.folder / ("new" if previous else "old"), name, not previous, staged=previous and not undo)
        self.verify_unit(src, name, previous, staged=not previous and not undo)
        _rename(src / name, dst / name)

    def retire(self, lease, *, commit=False, alive=None, restart=False):
        require(self.position(lease) == (_END if commit else 0), "切换尚未完成。")
        if commit or restart:
            # On automatic recovery, restore the old image FIRST. If claims or
            # receipts changed, retain the intent so a supervisor restart cannot
            # silently run either scheduler with unverified state.
            verify_data(self.root, self.data_hashes, initialized=True)
        self.guard(lease)
        if alive is not None:
            require(alive(), "新进程已在最终校验期间退出。")
        _rename(self.marker, self.folder / ("committed" if commit else "rolled-back"))

    def undo(self, lease, *, restart=False):
        for step in reversed(range(self.position(lease))):
            self.move(step, lease, undo=True)
        self.retire(lease, restart=restart)


def _intent(root: Path, workspace: Path) -> tuple[Path, dict]:
    marker = local(workspace / "switch")
    pin = read_file(marker / "pin", 128)
    match = re.fullmatch(rb"(backup-[a-f0-9]{32}) ([a-f0-9]{64})\n", pin)
    require(match, "切换记录无效。")
    folder = local(workspace / match[1].decode("ascii"))
    raw = read_file(folder / "manifest.json", 8192)
    require(digest(raw).encode("ascii") == match[2], "切换清单损坏。")
    meta = backup._document(raw)
    require(meta.keys() == {"format", "instance", "storage", "tag", "package_sha256", "checkpoint_sha256", "old", "new"}
            and meta["format"] == _FORMAT and raw == recovery._json(meta) and meta["instance"] == _instance(root, workspace)
            and meta["storage"] == _storage(folder, marker), "切换事务不属于原安装，拒绝跨实例操作。")
    return folder, meta


def candidate_data(root: Path, workspace: Path, version: str) -> dict[str, str]:
    """Worker-side check before importing the live application, including under a v1 supervisor."""
    folder, meta = _intent(root, workspace)
    require(meta["tag"] == "v" + version, "候选 Web 版本与切换目标不符。")
    saved = recovery.load_checkpoint(folder / "checkpoint", meta["checkpoint_sha256"], root=root)
    expected = recovery._hashes(saved, data_only=True)
    del saved
    verify_data(root, expected)
    return expected


def _open(root: Path, workspace: Path) -> _Transaction:
    folder, meta = _intent(root, workspace)
    saved = recovery.load_checkpoint(folder / "checkpoint", meta["checkpoint_sha256"], root=root)
    package = read_file(folder / "package.zip", web_package.MAX_PACKAGE)
    before, after = _review(saved, package, meta["tag"], meta["package_sha256"])
    return _Transaction(root, folder, meta, _tree(before), _tree(after), recovery._hashes(saved, data_only=True))


def pending(workspace: Path) -> bool:
    """An invalid published intent must stop startup, not be treated as absent."""
    return backup._stat(local(workspace) / "switch", directory=True) is not None


def install(root: Path, workspace: Path, package: bytes, tag: str, sha256: str) -> None:
    _roots(root, workspace)
    require(not pending(workspace), "必须先处理未提交的切换。")
    with web_lease(root / "data") as lease:
        instance = _instance(root, workspace)
        files = read_source(root)
        before, after = _review(files, package, tag, sha256)
        recovery._validate_data(files)
        folder = local(workspace / ("backup-" + uuid4().hex), exists=False)
        folder.mkdir(mode=0o700)
        ready = folder / "ready"
        ready.mkdir(mode=0o700)
        (folder / "old").mkdir(mode=0o700)
        sha = _checkpoint(folder / "checkpoint", files, root)
        incoming = _tree(after)
        _stage(folder / "new", incoming)
        recovery._write(folder / "package.zip", package)
        meta = {"format": _FORMAT, "instance": instance, "storage": _storage(folder, ready), "tag": tag,
                "package_sha256": sha256, "checkpoint_sha256": sha, "old": _units(root), "new": _units(folder / "new")}
        tx = _Transaction(root, folder, meta, _tree(before), incoming, recovery._hashes(files, data_only=True))
        recovery._write(folder / "manifest.json", recovery._json(meta))
        recovery._write(ready / "pin", tx.pin)
        for path in (ready, folder, workspace):
            _sync(path)
        require(tx.position(lease, preparing=True) == 0)
        recovery.load_checkpoint(folder / "checkpoint", sha, root=root, compare=files)
        require(read_file(folder / "package.zip", web_package.MAX_PACKAGE) == package)
        read_source(root, expected=recovery._hashes(files))
        tx.guard(lease, preparing=True)
        try:
            _rename(ready, tx.marker)
            for step in range(_END):
                tx.move(step, lease)
            require(tx.position(lease) == _END)
            verify_data(root, tx.data_hashes)
            check_lease(root / "data", lease)
        except BaseException:
            # Also handles an interruption immediately AFTER an atomic rename.
            # If undo itself fails, keep the durable intent for the next supervisor.
            if pending(workspace):
                tx.undo(lease, restart=True)
            raise


def rollback(root: Path, workspace: Path, *, restart=False) -> None:
    """Undo program moves only. Automatic restart also requires intact business data."""
    _roots(root, workspace)
    if pending(workspace):
        require(backup._stat(root / "data" / LOCK_NAME), "原实例锁不存在。")
        with web_lease(root / "data") as lease:
            _open(root, workspace).undo(lease, restart=restart)


def commit(root: Path, workspace: Path, *, alive=None, activate=None) -> None:
    """Only the supervisor after health confirmation; the child now owns the lease."""
    _roots(root, workspace)
    tx = _open(root, workspace)
    tx.retire(None, commit=True, alive=alive)
    if activate is not None:
        try:
            activate()
        except OSError:
            # The sole unbuffered write failed. This worker cannot have gone
            # live. Re-arm only this exact intent; rollback revalidates it again
            # after the supervisor has stopped the worker and recovered the lease.
            marker = tx.folder / 'committed'
            require(_storage(tx.folder, marker) == tx.meta['storage'] and read_file(marker / 'pin', 128) == tx.pin)
            _rename(marker, tx.marker)
            raise
