"""Canonical offline source ZIP. No extraction, imports from the archive, or network access."""
from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

from . import backup
from .version import _describe_version, release_key, web_build
from .web_snapshot import PROGRAM_ROOT, check_layout, check_name, digest, read_file, require


MAX_FILES = 1024
MAX_FILE = 4 * 1024 * 1024
MAX_PACKAGE = 24 * 1024 * 1024
OBJECT_ID = r"[0-9a-f]{40}(?:[0-9a-f]{24})?"
_EXTRA = {"docs/images/desktop.png", "docs/images/mobile.png", "docs/maa-three-way.html", "tools/verify.ps1",
          "tests/offline.py", "tests/bundle_checks.py", "tests/browser_smoke.cjs", "tests/app_url.cjs"}
_ESSENTIAL = _EXTRA | {"docs/user-guide.md", "docs/web-build.md", "docs/development-track.md", "app/web_package.py",
                       "app/web_build.py", "app/web_recovery.py", "tests/test_web_build.py", "tests/test_web_recovery.py"}


def check_member(name: str) -> None:
    # Never accept data/, even if a backup or a runtime file was accidentally committed.
    if name.startswith(("app/", "web/")):
        check_name(name)
    else:
        require(name in PROGRAM_ROOT or name in _EXTRA or re.fullmatch(r"docs/[a-z0-9-]+\.md|tests/test_[a-z0-9_]+\.py", name),
                "存在未审查的打包路径。")


def identity(files: dict[str, bytes]) -> dict:
    require(0 < len(files) <= MAX_FILES and _ESSENTIAL <= files.keys() and ".git_archival.txt" in files,
            "缺少程序、测试或使用说明。")
    require(len({name.casefold() for name in files}) == len(files), "打包路径重名。")
    for name, raw in files.items():
        check_member(name)
        require(len(raw) <= MAX_FILE, "打包文件过大。")
    require(sum(map(len, files.values())) <= MAX_PACKAGE, "归档体积超限。")
    meta = files[".git_archival.txt"].decode("ascii").splitlines()
    require(len(meta) == 2 and re.fullmatch(OBJECT_ID, meta[1]), "归档缺少完整提交号。")
    label, commit = meta
    version = _describe_version(label)
    kind, key = web_build(version)
    if kind == "development":
        match = re.fullmatch(r"(v.+)-[1-9][0-9]{0,8}-g([0-9a-f]{12,64})", label)
        require(match and release_key(match[1]) and commit.startswith(match[2]), "开发号与提交不一致。")
    else:
        require(kind == "release" and key and release_key(label), "只接受来自发布标签或其后续提交的干净版本。")
    check_layout(files)
    return {"kind": kind, "web_version": version, "commit": commit, "files": len(files)}


def encode(files: dict[str, bytes], version: str) -> bytes:
    """One deterministic representation, including order, prefix, timestamps and executable bit."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", allowZip64=False) as archive:
        for name, raw in sorted(files.items()):
            entry = zipfile.ZipInfo(f"MAA-WEB-CONTROL-{version}/{name}")
            entry.create_system = 3
            entry.external_attr = (0o100755 if name == "run.sh" else 0o100644) << 16
            archive.writestr(entry, raw)  # STORE: no decompressor or zlib version dependency.
    require(out.tell() <= MAX_PACKAGE, "归档体积超限。")
    return out.getvalue()


def decode(raw: bytes, sha256: str) -> tuple[dict, dict[str, bytes]]:
    require(len(raw) <= MAX_PACKAGE and digest(raw) == sha256, "ZIP 与独立保存的 SHA-256 不符。")
    files = {}
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        require(0 < len(archive.filelist) <= MAX_FILES, "归档文件数超限。")
        remaining = MAX_PACKAGE
        for entry in archive.infolist():
            prefix, sep, name = entry.orig_filename.partition("/")
            require(sep and prefix.startswith("MAA-WEB-CONTROL-") and name not in files, "目录结构异常或重复。")
            check_member(name)
            require(not entry.flag_bits and entry.compress_type == zipfile.ZIP_STORED
                    and 0 <= entry.file_size == entry.compress_size <= min(remaining, MAX_FILE), "非标准归档成员。")
            files[name] = archive.read(entry)
            remaining -= entry.file_size
    info = identity(files)
    # Reject aliases, path mismatches, symlinks, extras and non-canonical headers/trailing bytes.
    require(raw == encode(files, info["web_version"]), "ZIP 与标准布局不一致。")
    return {**info, "sha256": sha256, "bytes": len(raw)}, files


def inspect_package(path: Path, sha256: str) -> tuple[dict, dict[str, bytes]]:
    require(path.is_absolute() and path.suffix == ".zip", "请提供本地 ZIP 绝对路径。")
    return decode(read_file(backup._local(path), MAX_PACKAGE), sha256)
