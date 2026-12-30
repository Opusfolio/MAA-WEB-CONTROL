"""Test the exact bytes being packed. No checkout, dependency installation, tagging or publication."""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from . import backup, web_package as package
from .version import release_key
from .web_snapshot import PROGRAM_ROOT, SnapshotError, digest, local, read_file, require


ROOT = Path(__file__).resolve().parents[1]
# Existing managed installations accept only the standard Web ZIP layout.
# The optional Linux bridge and its shell integration test ship independently.
_INPUTS = sorted(PROGRAM_ROOT | {"app", "web", "tests", "docs", "tools"})
_HOST_FILES = {"tools/maa-adb-infrast.sh": "100755", "tests/test_adb_host.py": "100644"}
_SCREENS = {(1280, 800), (1440, 960), (960, 540), (800, 600), (844, 390), (640, 800), (390, 844), (320, 640)}


def _git(*args: str) -> bytes:
    # A partial clone must fail on missing objects, never go to the remote.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="", GIT_TERMINAL_PROMPT="0")
    options = ["--no-optional-locks", "--no-replace-objects", "-c", "core.fsmonitor=false"]
    if args[0] == "archive":
        options += ["-c", "core.autocrlf=false", "-c", "core.eol=lf"]  # Honor only explicit project EOL rules.
    return subprocess.check_output(["git", *options, *args],
                                   cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)


def _baseline(commit: str, tag: str | None) -> str:
    require(re.fullmatch(package.OBJECT_ID, commit) and (ROOT / ".git").exists(), "请固定当前工作区的完整提交号。")
    require(_git("rev-parse", "HEAD").strip().decode("ascii") == commit
            and _git("rev-parse", "--is-shallow-repository").strip() == b"false", "提交不符或历史不完整。")
    require(not _git("status", "--porcelain=v1", "--untracked-files=normal"), "工作树不干净，拒绝打包。")
    label = _git("describe", "--tags", "--match=v[0-9]*.[0-9]*.[0-9]*", "--abbrev=12", commit).strip().decode("ascii")
    if tag is None:
        require(not release_key(label), "发行提交须以 --tag 明确确认已有标签。")
    else:
        require(release_key(tag) and label == tag
                and _git("rev-parse", f"refs/tags/{tag}^{{commit}}").strip().decode("ascii") == commit,
                "标签与提交不符，不能把开发提交当作发行版。")
    return label


def _export(commit: str, label: str, *, git=None) -> dict[str, bytes]:
    git = git or _git
    listing = git("ls-tree", "-rlz", commit, "--", *_INPUTS)
    names, total = set(), 0
    for item in listing.removesuffix(b"\0").split(b"\0"):
        header, name = item.decode("ascii").split("\t", 1)
        mode, kind, _, size = header.split()
        if name not in _HOST_FILES:
            package.check_member(name)
        expected = _HOST_FILES.get(name, "100755" if name == "run.sh" else "100644")
        require(kind == "blob" and mode == expected, "拒绝链接、子模块或异常权限。")
        names.add(name)
        total += int(size)
        require(len(names) <= package.MAX_FILES and int(size) <= package.MAX_FILE and total <= package.MAX_PACKAGE,
                "提交待归档内容过大。")
    raw = git("archive", "--format=zip", "-0", commit, "--", *_INPUTS)
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        members = [f for f in archive.infolist() if not f.is_dir()]
        require(archive.comment == commit.encode() and len(members) == len(names)
                and names == {f.filename for f in members}, "Git 导出与清单不一致。")
        files = {f.filename: archive.read(f) for f in members if f.filename not in _HOST_FILES}
    require(files.get(".git_archival.txt") == f"{label}\n{commit}\n".encode(), "Git 归档版本与预期不符。")
    return files


def _environment(work: Path) -> dict[str, str]:
    # Only use trusted, preinstalled tooling. No real service credentials, proxy, core, or browser profile.
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATH", "PATHEXT", "LANG", "LC_ALL", "TZ", "PYTHONPATH"}}
    # Keep the CDP fixture's temporary profile outside the simulated default user
    # data roots. Chrome can refuse debugging when these roots alias each other.
    for subdir, keys in (("home", ("HOME", "USERPROFILE")), ("home/AppData/Local", ("LOCALAPPDATA",)),
                         ("home/AppData/Roaming", ("APPDATA",)), ("temp", ("TEMP", "TMP", "TMPDIR")),
                         ("cache", ("XDG_CACHE_HOME",)), ("config", ("XDG_CONFIG_HOME",)), ("share", ("XDG_DATA_HOME",))):
        location = work / subdir
        location.mkdir(mode=0o700, parents=True, exist_ok=True)
        env.update(dict.fromkeys(keys, str(location)))
    env.update(MAA_CORE_DIR=str(work / "empty-core"), PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    return env


def _browser_report(output: bytes) -> dict:
    lines = output.splitlines()
    require(len(lines) == len(_SCREENS) + 1, "缺少浏览器检查记录。")
    summary = re.fullmatch(rb"([1-9][0-9]*) local fixture paths; 0 console/resource errors", lines[-1])
    require(summary, "浏览器资源或控制台检查未通过。")
    remaining = _SCREENS.copy()
    checks = hits = 0
    for line in lines[:-1]:
        row = backup._document(line)
        size = tuple(row["viewport"])
        require(size in remaining and row["issues"] == []
                and all(type(row[key]) is int and row[key] > 0 for key in ("checks", "hits")), "浏览器回放缺失或异常。")
        remaining.remove(size)
        checks += row["checks"]
        hits += row["hits"]
    return {"screens": len(_SCREENS), "checks": checks, "hits": hits, "fixture_paths": int(summary[1])}


def _gates(work: Path, files: dict[str, bytes]) -> dict:
    chrome = Path(os.environ.get("MAA_TEST_CHROME", ""))
    node = shutil.which("node")
    require(node and chrome.is_absolute() and chrome.is_file(), "请提供 Node.js 22+ 和 MAA_TEST_CHROME 绝对路径。")
    source = work / "source"
    for name, raw in files.items():
        path = source / name
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with backup._new_file(path) as stream:
            stream.write(raw)
    env = _environment(work)

    def run(phase, *args):
        print(f"正在独立副本检查：{phase}", file=sys.stderr, flush=True)
        try:
            return subprocess.check_output(args, timeout=300, cwd=source, env=env,
                                           stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            raise SnapshotError(f"{phase} 未完成。请在隔离环境单独复跑该阶段。") from None

    require(int(run("Node.js", node, "-p", "process.versions.node.split('.')[0]")) >= 22, "需要 Node.js 22+。")
    report = {}
    version = package.identity(files)["web_version"]
    for phase, keys in (("full", {"full"}), ("selected", {"python", "javascript", "selected"})):
        output = run(phase, sys.executable, "-B", "-X", "utf8", "tests/bundle_checks.py", phase)
        row = backup._document(output)
        require(row.pop("version", None) == version, "归档副本报告的 Web 版本不符。")
        require(row.keys() == keys and all(type(n) is int and n > 0 for n in row.values()), "测试结果不完整。")
        report.update(row)
    require(report["full"] >= report["selected"] and report["python"] == sum(k.endswith(".py") for k in files)
            and report["javascript"] == sum(k.endswith((".js", ".cjs")) for k in files), "测试或语法检查范围不完整。")
    env["MAA_TEST_CHROME"] = str(chrome)
    report.update(_browser_report(run("browser", node, "tests/browser_smoke.cjs")))
    require({f.relative_to(source).as_posix() for f in source.rglob("*") if not f.is_dir()} == files.keys()
            and all(read_file(source / name, package.MAX_FILE) == raw for name, raw in files.items()),
            "检查期间源文件发生变化。")
    return report


def build(output: Path, commit: str, tag: str | None = None) -> dict:
    output = local(output, exists=False)
    resolved = output.resolve()
    require(not resolved.is_relative_to(ROOT) or resolved.is_relative_to(ROOT / "dist")
            or resolved.is_relative_to(ROOT / ".tmp"), "请将构建放在独立目录或 dist 下。")
    label = _baseline(commit, tag)
    files = _export(commit, label)
    info = package.identity(files)
    require(info["commit"] == commit and info["kind"] == ("release" if tag else "development"), "归档身份不符。")
    raw = package.encode(files, info["web_version"])
    sha = digest(raw)
    verified, tested = package.decode(raw, sha)
    require(tested == files, "归档成员未正确写入。")
    output.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(dir=output, prefix=".pending-") as tmp:
        work = Path(tmp)
        gates = _gates(work, tested)
        require(_baseline(commit, tag) == label, "检查期间版本已变化。")
        ready = work / "verified"
        ready.mkdir(mode=0o700)
        filename = f"MAA-WEB-CONTROL-{info['web_version']}.zip"
        report = {**verified, "checks": gates, "published": False}
        for name, data in ((filename, raw), (filename + ".sha256", f"{sha}  {filename}\n".encode()),
                           ("checks.json", (json.dumps(report, sort_keys=True) + "\n").encode())):
            path = ready / name
            with backup._new_file(path) as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            require(read_file(path, package.MAX_PACKAGE) == data, "构建输出回读不一致。")
        require(not os.path.lexists(output / "verified"), "目标已存在。")
        ready.rename(output / "verified")
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="本地验证和打包，不创建标签、不发布。", allow_abbrev=False)
    subs = parser.add_subparsers(dest="action", required=True)
    create = subs.add_parser("build", allow_abbrev=False, help="在隔离环境运行可信提交的测试并打包")
    create.add_argument("output", type=Path, help="不存在的本地绝对目录")
    create.add_argument("--commit", required=True, help="本地 HEAD 完整提交号")
    create.add_argument("--tag", help="仅发行包需要：已存在且指向该提交的版本标签")
    create.add_argument("--offline", action="store_true", required=True, help="确认可信源码、断网且无真实资源")
    verify = subs.add_parser("verify", allow_abbrev=False, help="只读校验本工具生成的 ZIP，不运行归档代码")
    verify.add_argument("archive", type=Path)
    verify.add_argument("--sha256", required=True, help="独立保管的 SHA-256")
    args = parser.parse_args(argv)
    try:
        if args.action == "verify":
            result, _ = package.inspect_package(args.archive, args.sha256)
        else:
            result = build(args.output, args.commit, args.tag)
    except KeyboardInterrupt:
        print("已中断，不要使用未确认的输出。", file=sys.stderr)
        return 130
    except SnapshotError as exc:
        print(f"已停止：{exc}", file=sys.stderr)
        return 1
    except Exception:
        print("检查未完成，请复核本地提交、依赖、目录权限和归档。不要使用中间结果。", file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
