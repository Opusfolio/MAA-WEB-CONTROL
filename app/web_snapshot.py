"""Static review of a trusted, stopped source distribution. Never import its code."""
from __future__ import annotations

import ast
import hashlib
import os
import re
import stat
import tomllib
from html.parser import HTMLParser
from pathlib import Path, PureWindowsPath

from . import backup
from .profile_metadata import profile_key
from .version import release_key
from .web_lock import LOCK_NAME


class SnapshotError(ValueError):
    """Only display fixed diagnostics. Do not include filenames, values or paths."""


def require(condition, message="Web 检查点格式或文件无效。") -> None:
    if not condition:
        raise SnapshotError(message)


def _part(name: str) -> None:
    require(name not in ("", ".", "..") and not name.endswith((" ", ".")) and not re.search(r'[\x00-\x1f<>:"/\\|?*]', name)
            and not PureWindowsPath(name).is_reserved(), "拒绝非法或保留路径。")


def local(path: Path, *, exists=True) -> Path:
    path = Path(path)
    require(path.is_absolute() and not str(path).startswith(("\\\\", "//")) and path.name,
            "请使用本地绝对目录，不能使用卷根目录或网络共享。")
    for part in path.parts[1:]:
        _part(part)
    path = backup._local(path)
    if exists:
        require(backup._stat(path, directory=True), "未找到指定目录。")
    else:
        require(not os.path.lexists(path), "输出目录已存在，拒绝覆盖。")
        for parent in path.resolve().parents:
            require(not (parent.name.casefold() == "web" and (parent.parent / "app").exists()),
                    "不能把私有文件放进 Web 静态目录。")
    return path


def disjoint(*paths: Path) -> None:
    # Also compare resolved paths, e.g. a Windows short-name alias of the source.
    canonical = [p.resolve() for p in paths]
    for i, path in enumerate(canonical):
        for other in canonical[:i]:
            require(not path.is_relative_to(other) and not other.is_relative_to(path),
                    "安装、检查点和输出目录必须相互独立，不能嵌套。")


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


PROGRAM_ROOT = {".git_archival.txt", "LICENSE", "LICENSE.spdx", "README.md", "pyproject.toml", "run.bat", "run.sh"}
_REQUIRED = PROGRAM_ROOT | {"web/index.html", "web/core/boot.js", "app/__init__.py", "app/main.py", "app/api.py",
                            "app/version.py", "app/models.py", "app/run_guard.py", "app/run_reports.py", "app/runner.py",
                            "app/execution_ledger.py", "app/scheduler.py", "app/notifications.py", "app/update_service.py",
                            "app/remote_control.py"}
DATA_ROOT = {*backup._FIXED, backup._TOOLS, "adapter.json", "runner_config.json", "update_config.json", "web_update.json",
             "inference.json", "remote_control.json", "run_guard.json", "report_claims.json", "userdata_state.json",
             "daily_rock_quota.json"}
EXCLUDED = {"runtime", "update_cache", "copilot_cache", "copilot_upload", "copilot_runs", "resource_overrides"}
MAX_COUNT = 2048
MAX_BYTES = 160 * 1024 * 1024


def check_name(name: str) -> None:
    require(isinstance(name, str) and len(name.encode()) <= 512)
    parts = name.split("/")
    require(len(parts) <= 8)
    for part in parts:
        _part(part)
    if name in PROGRAM_ROOT or name in ("web/index.html", "web/newlogo.ico", "data/ui/background.jpg"):
        return
    if name.startswith("data/profiles/") and len(parts) == 3 and name.endswith(".json"):
        profile_key(parts[-1][:-5])
        return
    require((len(parts) == 2 and parts[0] == "data" and parts[1] in DATA_ROOT)
            or re.fullmatch(r"app/[A-Za-z_]\w*\.py", name, re.ASCII)
            or re.fullmatch(r"web/(?:[\w-]+/)*[\w.-]+\.(?:js|css)", name, re.ASCII),
            "程序或数据存在未支持的文件，不能保证可回退。")


def _walk(folder: Path, prefix: str):
    require(backup._stat(folder, directory=True), "缺少安装目录或数据目录。")
    for path in folder.iterdir():
        name = prefix + "/" + path.name
        if name == "data/" + LOCK_NAME:
            require(backup._stat(path))
            continue
        if name == "data/tools_state.lock":
            # The tools store locks an empty sibling, not the replaced JSON inode.
            info = backup._stat(path)
            require(info and not info.st_size, "工具状态锁不是空文件，请先离线核对。")
            continue
        if name == "app/__pycache__" or (prefix == "data" and path.name in EXCLUDED):
            require(backup._stat(path, directory=True))
            continue
        if name in ("data/profiles", "data/ui") or (prefix.startswith("web") and stat.S_ISDIR(path.lstat().st_mode)):
            require(name.count("/") < 8)
            _part(path.name)
            yield from _walk(path, name)
        else:
            check_name(name)
            yield name


def read_file(path: Path, remaining: int) -> bytes:
    before = backup._stat(path)
    require(before and before.st_size <= min(remaining, backup._MAX_FILE), "检查点文件缺失或体积超限。")
    with path.open("rb") as stream:
        require(os.path.samestat(before, os.fstat(stream.fileno())))
        raw = stream.read(before.st_size + 1)
    after = backup._stat(path)
    require(after and os.path.samestat(before, after) and len(raw) == before.st_size == after.st_size
            and before.st_mtime_ns == after.st_mtime_ns and before.st_ctime_ns == after.st_ctime_ns,
            "读取期间文件变化，请保持停服。")
    return raw


def read_source(root: Path, *, program=True, data=True, expected: dict | None = None) -> dict[str, bytes]:
    def names():
        if program:
            require(not os.path.lexists(root / ".git"), "不支持 Git 工作区，请保留工作树并使用独立发行目录。")
            yield from PROGRAM_ROOT
            yield from _walk(root / "app", "app")
            yield from _walk(root / "web", "web")
        if data:
            yield from _walk(root / "data", "data")

    files, seen, remaining = {}, set(), MAX_BYTES
    for name in names():
        require(len(seen) < MAX_COUNT and name.casefold() not in seen, "文件过多或名称冲突。")
        seen.add(name.casefold())
        raw = read_file(root / name, remaining)
        remaining -= len(raw)
        if expected is None:
            files[name] = raw
        else:
            require(expected.get(name) == digest(raw), "文件集合或内容已变化，不能继续。")
    if expected is not None:
        require(len(seen) == len(expected), "发现缺失的文件，不能继续。")
    return files


class _Entry(HTMLParser):
    def __init__(self):
        super().__init__()
        self.references = set()

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "link"):
            target = dict(attrs).get("src" if tag == "script" else "href")
            if target:
                self.references.add("web/" + target)


def program_version(files: dict[str, bytes]) -> str:
    """A version and a consistent static layout are not proof of provenance or ABI compatibility."""
    check_layout(files)
    meta = files[".git_archival.txt"].decode("ascii").splitlines()
    require(len(meta) == 2 and release_key(meta[0]) and re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", meta[1]),
            "只支持带有完整发布标签和提交记录的项目发行附件。")
    return meta[0][1:]


def check_layout(files: dict[str, bytes]) -> None:
    """Common static checks; only the release-only wrapper above can authorize a checkpoint."""
    require(_REQUIRED <= files.keys() and all(raw or name == "app/__init__.py" for name, raw in files.items()
                                             if not name.startswith("data/")), "缺少 Web 运行文件或程序文件为空。")
    project = tomllib.loads(files["pyproject.toml"].decode()).get("project")
    require(isinstance(project, dict) and project.get("name") == "maa-web-control"
            and project.get("requires-python") == ">=3.11", "项目名称或 Python 兼容范围与本工具不匹配。")
    parser = _Entry()
    parser.feed(files["web/index.html"].decode())
    parser.close()
    require("web/core/boot.js" in parser.references and parser.references <= files.keys(), "网页静态依赖缺失或不支持。")
    for name, raw in files.items():
        if name.startswith("app/"):
            # Parse as UTF-8, never honor a supplied codec or execute the source.
            tree = ast.parse(raw.decode("utf-8-sig"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.level == 1 and node.module:
                    require(f"app/{node.module}.py" in files, "后端本地模块缺失。")
