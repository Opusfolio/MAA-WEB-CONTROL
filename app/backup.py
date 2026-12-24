"""Offline backup of the console's four data sets. Never imports app.main."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import zipfile
import zlib
from datetime import datetime, timezone
from importlib.util import find_spec
from pathlib import Path
from typing import Any

from .profile_metadata import display_label
from .schedule_snapshots import validate_snapshots
from .version import WEB_VERSION


_DEFAULT_DATA = Path(__file__).absolute().parents[1] / "data"
_FIXED = ("scheduler.json", "execution_ledger.json", "notifications.json")
_PROFILE = re.compile(r"profiles/([A-Za-z0-9_.-]+)\.json")
_MANIFEST = "manifest.json"
_FORMAT = "maa-web-control"
_VERSION = 1
_MAX_FILES = 1024
_MAX_FILE = 32 * 1024 * 1024
_MAX_TOTAL = 128 * 1024 * 1024
_WARNING = (
    "仅限停服操作。备份为明文，可能包含账号、执行记录、宿主机命令、通知令牌和密码。"
    "请妥善保管，仅恢复可信来源；SHA-256 只能检查完整性，不能认证来源。"
)


class BackupError(ValueError):
    """Safe to display: never include configuration contents or validation input."""


def _check(condition: object, reason: str = "数据结构无效") -> None:
    if not condition:
        raise BackupError(reason)


def _stat(path: Path, *, directory: bool = False) -> os.stat_result | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    reparse = getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    valid = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    _check(valid and not reparse, "拒绝链接、重解析点或非预期文件类型")
    return info


def _local(path: Path) -> Path:
    path = Path(path)
    _check(not path.drive.startswith("\\\\") and ".." not in path.parts, "请使用不含 .. 的本地路径")
    path = path.absolute()
    _check(not any(":" in part for part in path.parts[1:]), "拒绝备用数据流路径")
    for ancestor in reversed(path.parents):
        _check(_stat(ancestor, directory=True), "父目录不存在")
    return path


def _validate_names(names: list[str]) -> None:
    _check(0 < len(names) <= _MAX_FILES, "备份为空或文件过多")
    _check(len({n.casefold() for n in names}) == len(names), "备份成员重名")
    for name in names:
        if name in _FIXED:
            continue
        match = _PROFILE.fullmatch(name)
        _check(match and match[1].strip(".") and len(match[1]) <= 250, "非法的备份成员路径")
        _check(not re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]", match[1].split(".")[0], re.I),
               "拒绝设备名称")


def _unique(pairs: list[tuple[str, Any]]) -> dict:
    result = dict(pairs)
    _check(len(result) == len(pairs), "JSON 存在重复字段")
    return result


def _document(raw: bytes) -> dict:
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        # Also reject non-finite numbers and unpaired UTF-16 surrogates.
        json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValueError, RecursionError):
        raise BackupError("JSON 损坏、重复字段或编码无效") from None
    _check(isinstance(value, dict), "JSON 根节点必须是对象")
    return value


def _fields(obj: Any, **types: type) -> None:
    _check(isinstance(obj, dict) and all(key not in obj or type(obj[key]) is kind for key, kind in types.items()))


def _validate(name: str, raw: bytes) -> dict:
    doc = _document(raw)
    if name == "execution_ledger.json":
        _check(isinstance(doc.get("profiles"), dict))
        for state in doc["profiles"].values():
            _fields(state, inventory=dict, daily=dict, userdata=dict, reports=list, progress=dict, infrast=dict)
        return doc
    if name == "scheduler.json":
        _fields(doc, enabled=bool, slots=list, post_action=dict, emulator_launch=dict, _runtime=dict)
        for slot in doc.get("slots", []):
            _fields(slot, enabled=bool, time=str, profile_name=str, weekdays=list, once=bool,
                    force_start=bool, start_emulator=bool)
            _check(all(type(day) is int and 0 <= day <= 6 for day in slot.get("weekdays", [])))
        try:
            validate_snapshots(doc.get("slots", []), doc.get("_snapshots", {}))
        except ValueError:
            raise BackupError("定时快照不完整或绑定异常") from None
        runtime = doc.get("_runtime", {})
        _fields(runtime, fired=dict, history=list)
        for indices in runtime.get("fired", {}).values():
            _check(isinstance(indices, list) and all(type(i) is int and i >= 0 for i in indices))
        for entry in runtime.get("history", []):
            _fields(entry, scheduled_at=str, slot_index=int, profile_name=str, status=str, message=str)
            _check({"scheduled_at", "slot_index", "profile_name"} <= entry.keys())
    elif name == "notifications.json":
        _fields(doc, enabled=bool, webhook=dict, channels=list, blacklist=list, log_pattern=str)
        hook = doc.get("webhook", {})
        _fields(hook, enabled=bool, url=str, headers=dict, body_template=str)
        _check(hook.get("method", "POST") in ("POST", "PUT") and len(doc.get("channels", [])) <= 16)
        for channel in doc.get("channels", []):
            _fields(channel, enabled=bool, id=str, options=dict)
            _check(channel.get("type") in ("smtp", "telegram", "bark", "gotify", "qmsg", "serverchan", "discord", "dingtalk"))
    else:
        _check(doc.get("name") == Path(name).stem, "配置名称与文件名不符")
        try:
            display_label(doc.get("display_name", ""))
        except ValueError:
            raise BackupError("配置显示名无效") from None
        _fields(doc, adb=dict, tasks=list, hidden_builtins=list)
        for task in doc.get("tasks", []):
            _fields(task, id=str, type=str, enabled=bool, params=dict, strategy=dict)
            _check(task.get("id") and task.get("type"))

    # Standalone recovery works with the standard library. A broken installed
    # application is not the same as an absent dependency: never ignore import errors.
    if find_spec("pydantic") is not None:
        from .models import NotificationConfig, Profile, SchedulerConfig
        from .scheduler import _Runtime
        try:
            if name == "scheduler.json":
                SchedulerConfig.model_validate(doc)
                _Runtime.model_validate(doc.get("_runtime", {}))
                for record in doc.get("_snapshots", {}).values():
                    Profile.model_validate(record["profile"])
            elif name == "notifications.json":
                NotificationConfig.model_validate(doc)
            else:
                Profile.model_validate(doc)
        except (TypeError, ValueError, RecursionError):
            raise BackupError("数据未通过应用模型校验") from None
    return doc


def _read_file(path: Path) -> bytes | None:
    info = _stat(path)
    if info is None:
        return None
    _check(info.st_size <= _MAX_FILE, "数据文件过大")
    with path.open("rb") as stream:
        raw = stream.read(_MAX_FILE + 1)
    _check(len(raw) == info.st_size, "备份时文件发生变化")
    return raw


def _new_file(path: Path):
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
    return os.fdopen(os.open(path, flags, 0o600), "wb")


def create_backup(data_dir: Path, archive: Path) -> int:
    root, archive = _local(data_dir), _local(archive)
    _check(not archive.is_relative_to(root), "备份文件必须位于 data 目录之外")
    _check(_stat(root, directory=True), "数据目录不存在")
    names = [name for name in _FIXED if _stat(root / name)]
    if _stat(root / "profiles", directory=True):
        names.extend(sorted(f"profiles/{p.name}" for p in (root / "profiles").iterdir() if p.name.lower().endswith(".json")))
    _validate_names(names)
    manifest = {
        "format": _FORMAT, "version": _VERSION, "web_version": WEB_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(), "sensitive": True, "files": {},
    }
    total = 0
    output = _new_file(archive)  # Exclusive: never truncate an existing backup.
    try:
        with output:
            with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
                for name in names:
                    raw = _read_file(root / name)
                    if raw is None:
                        raise BackupError("备份期间源文件消失")
                    total += len(raw)
                    _check(total <= _MAX_TOTAL, "数据总量过大")
                    _validate(name, raw)
                    manifest["files"][name] = hashlib.sha256(raw).hexdigest()
                    bundle.writestr(name, raw)
                bundle.writestr(_MANIFEST, json.dumps(manifest, indent=2))
            output.flush()
            os.fsync(output.fileno())
    except BaseException:
        archive.unlink(missing_ok=True)
        raise
    return len(names)


def _read_archive(archive: Path) -> dict[str, bytes]:
    info = _stat(archive)
    _check(info and info.st_size <= _MAX_TOTAL + 4 * 1024 * 1024, "归档不存在或体积过大")
    try:
        with zipfile.ZipFile(archive) as bundle:
            entries = bundle.infolist()
            names = [item.filename for item in entries if item.filename != _MANIFEST]
            _validate_names(names)
            _check(len(entries) == len(names) + 1, "清单缺失或重复")
            _check(sum(item.file_size for item in entries if item.filename != _MANIFEST) <= _MAX_TOTAL, "解压总量过大")
            for item in entries:
                limit = 1024 * 1024 if item.filename == _MANIFEST else _MAX_FILE
                _check(item.filename == item.orig_filename and 0 < item.file_size <= limit, "文件名或大小无效")
                _check(stat.S_IFMT(item.external_attr >> 16) in (0, stat.S_IFREG)
                       and not item.external_attr & (stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_DIRECTORY),
                       "拒绝归档内链接或特殊文件")
                _check(not item.flag_bits & 1 and item.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED),
                       "不支持此压缩或加密格式")

            def read(name: str) -> bytes:
                size = bundle.getinfo(name).file_size
                with bundle.open(name) as stream:
                    raw = stream.read(size + 1)
                _check(len(raw) == size, "归档成员大小不符")
                return raw

            manifest = _document(read(_MANIFEST))
            _check(manifest.get("format") == _FORMAT and type(manifest.get("version")) is int
                   and manifest["version"] == _VERSION, "备份格式或版本不兼容")
            _check(manifest.get("sensitive") is True and isinstance(manifest.get("web_version"), str)
                   and isinstance(manifest.get("created_at"), str), "备份清单不完整")
            hashes = manifest.get("files")
            _check(isinstance(hashes, dict) and set(hashes) == set(names), "清单与归档成员不匹配")
            files = {}
            for name in names:
                raw = read(name)
                _check(hashlib.sha256(raw).hexdigest() == hashes[name], "文件 SHA-256 校验失败")
                _validate(name, raw)
                files[name] = raw
            return files
    except (zipfile.BadZipFile, EOFError, zlib.error, UnicodeError, NotImplementedError):
        raise BackupError("ZIP 损坏或格式不支持") from None


def verify_backup(archive: Path) -> int:
    return len(_read_archive(_local(archive)))


def _install(root: Path, files: dict[str, bytes]) -> None:
    # Stage on the same filesystem. Never swap the whole data or profiles directory.
    made: list[Path] = []
    plan: list[tuple[Path, Path, Path | None]] = []
    stage = None
    keep_stage = False
    try:
        for folder in (root, root / "profiles"):
            if folder != root and not any(name.startswith("profiles/") for name in files):
                continue
            if not _stat(folder, directory=True):
                folder.mkdir(mode=0o700)
                made.append(folder)
            else:
                # On Windows, Daily.json and daily.json would otherwise overwrite one another.
                wanted = {Path(name).name.casefold(): Path(name).name for name in files if (root / name).parent == folder}
                for entry in folder.iterdir():
                    _check(wanted.get(entry.name.casefold(), entry.name) == entry.name, "目标存在大小写不同的同名文件")
        stage = Path(tempfile.mkdtemp(prefix=".maa-restore-", dir=root))
        for name, raw in files.items():
            target, new = root / name, stage / "new" / name
            old = None
            if _stat(target):
                old = stage / "old" / name
                old.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, old)
            new.parent.mkdir(parents=True, exist_ok=True)
            with _new_file(new) as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            plan.append((target, new, old))
        for target, new, _ in plan:
            os.replace(new, target)
    except BaseException:
        # On a second interruption during rollback, never discard the old copies.
        keep_stage = True
        rollback_failed = False
        for target, new, old in reversed(plan):
            try:
                # A successful rename consumes the staged file, even if Python
                # was interrupted immediately after the filesystem operation.
                if new.exists():
                    continue
                if old is None:
                    target.unlink()
                else:
                    os.replace(old, target)
            except OSError:
                rollback_failed = True
        if rollback_failed:
            raise BackupError(f"回滚未完成，请保持停服，检查原件目录：{stage / 'old'}") from None
        keep_stage = False
        raise
    finally:
        if stage is not None and not keep_stage:
            shutil.rmtree(stage)
        for folder in reversed(made):
            if not any(folder.iterdir()):
                folder.rmdir()


def restore_backup(archive: Path, data_dir: Path) -> int:
    root, archive = _local(data_dir), _local(archive)
    _check(not archive.is_relative_to(root), "备份文件必须位于 data 目录之外")
    files = _read_archive(archive)
    _stat(root, directory=True)
    # Even a partial backup must not leave a pre-existing schedule active.
    name = "scheduler.json"
    scheduler = files.get(name) or _read_file(root / name)
    if scheduler is not None:
        doc = _validate(name, scheduler)
        doc["enabled"] = False
        for slot in doc.get("slots", []):
            slot["enabled"] = False
        disabled = (json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        _check(len(disabled) <= _MAX_FILE, "停用后的定时文件超过大小限制")
        files = {name: disabled, **{key: raw for key, raw in files.items() if key != name}}
    _install(root, files)
    return len(files)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=_WARNING)
    commands = parser.add_subparsers(dest="command", required=True)
    for action, help_text in (("create", "创建备份，不覆盖已有文件"), ("verify", "校验备份，不写入数据"),
                              ("restore", "覆盖同名文件，保留其他数据并关闭所有定时")):
        command = commands.add_parser(action, help=help_text, description=f"{help_text}。{_WARNING}")
        command.add_argument("archive", type=Path, help="data 外的本地 ZIP 路径")
        if action != "verify":
            command.add_argument("--data-dir", type=Path, default=_DEFAULT_DATA, help="数据目录（默认：仓库 data）")
            command.add_argument("--offline", action="store_true", required=True, help="确认已停止 Web 服务且无其他写入")
    args = parser.parse_args(argv)
    print(_WARNING, file=sys.stderr)
    if find_spec("pydantic") is None:
        print("未安装 Pydantic，使用标准库进行完整性和结构检查，建议在目标应用环境再校验。", file=sys.stderr)
    try:
        if args.command == "create":
            print(f"已备份 {create_backup(args.data_dir, args.archive)} 个文件。")
        elif args.command == "verify":
            print(f"校验通过：{verify_backup(args.archive)} 个文件。")
        else:
            print(f"已恢复 {restore_backup(args.archive, args.data_dir)} 个文件；全部定时已关闭，请核对后手动启用。")
    except BackupError as exc:
        print(f"操作失败：{exc}", file=sys.stderr)
        return 1
    except (OSError, ImportError, ValueError) as exc:
        print(f"操作失败（{type(exc).__name__}），请检查路径、权限、文件和依赖。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
