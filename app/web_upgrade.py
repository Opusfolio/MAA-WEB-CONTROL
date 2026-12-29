"""Offline Web upgrade review and two-way file rehearsal. Never run either distribution."""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path

from . import backup, web_package, web_recovery as recovery
from .run_guard import RunGuard
from .version import release_key
from .web_lock import WebLeaseError, check_lease, web_lease
from .web_snapshot import (
    MAX_BYTES, MAX_COUNT, PROGRAM_ROOT, SnapshotError, digest, disjoint, local, program_version,
    read_file, read_source, require,
)


@dataclass(frozen=True)
class Upgrade:
    checkpoint: Path
    checkpoint_sha256: str
    package: Path
    package_sha256: str
    target: str


def _program(files: dict[str, bytes]) -> dict[str, bytes]:
    # Deliberately separate from the checkpoint data. Never merge that data into a trial directory.
    return {name: raw for name, raw in files.items() if name in PROGRAM_ROOT or name.startswith(("app/", "web/"))}


def _changes(old: dict, new: dict) -> dict:
    return {"added": len(new.keys() - old.keys()), "removed": len(old.keys() - new.keys()),
            "modified": sum(new[k] != old[k] for k in old.keys() & new.keys()),
            "launchers_changed": any(new[k] != old[k] for k in ("run.sh", "run.bat"))}


def _dependencies(files: dict) -> tuple:
    doc = tomllib.loads(files["pyproject.toml"].decode())
    project = doc["project"]
    dependencies = project.get("dependencies")
    build = doc.get("build-system", {})
    require(isinstance(build, dict) and all(isinstance(group, list) and group
            and all(isinstance(x, str) and x.strip() for x in group) for group in (dependencies, build.get("requires"))),
            "缺少明确的项目依赖或构建声明。")
    return project["requires-python"], dependencies, project.get("optional-dependencies"), build


def _inspect(pair: Upgrade, root: Path | None = None) -> tuple[dict, dict, dict]:
    require(release_key(pair.target), "请明确指定目标发行标签，预发布也必须给出完整标签。")
    info, archive = web_package.inspect_package(pair.package, pair.package_sha256)
    require(info["kind"] == "release" and "v" + info["web_version"] == pair.target, "候选不是指定发行版，不接受开发包。")
    candidate = _program(archive)
    saved = recovery.load_checkpoint(pair.checkpoint, pair.checkpoint_sha256, root=root)
    disjoint(pair.checkpoint, pair.package)
    current = recovery._review(saved)["web_version"]
    previous = _program(saved)
    commit = previous[".git_archival.txt"].decode("ascii").splitlines()[1]
    require(release_key("v" + current) < release_key(pair.target) <= recovery.REVIEWED_THROUGH and info["commit"] != commit,
            "只支持同系列、不同提交的更高发行版本。")
    require(_dependencies(previous) == _dependencies(candidate), "依赖或构建声明已变化，请另行核对运行环境，不能自动试装。")

    # Real checkpoint data only passes through the trusted maintenance models in memory.
    data = {k: v for k, v in saved.items() if k.startswith("data/")}
    protected = recovery._protect(data)
    for program in (previous, candidate):
        require(len(program) + len(protected) <= MAX_COUNT
                and sum(map(len, program.values())) + sum(map(len, protected.values())) <= MAX_BYTES
                and all(len(raw) <= backup._MAX_FILE for raw in protected.values()), "受保护副本超出维护工具限制。")
    details = {"current_version": current, "current_commit": commit, "target_version": info["web_version"],
               "target_commit": info["commit"], "changes": _changes(previous, candidate),
               "data_check": "maintenance_models_only", "runtime_checked": False, "activated": False}
    # Bind the operator's confirmation to these two exact immutable inputs and policy, not just the version names.
    plan = digest(recovery._json({"policy": 1, "checkpoint": pair.checkpoint_sha256, "package": pair.package_sha256,
                                  "target": pair.target, "details": details}))
    return {**details, "plan_sha256": plan}, saved, candidate


def review(pair: Upgrade) -> dict:
    details, _, _ = _inspect(pair)
    return {**details, "source_checked": False, "rehearsed": False}


def _trial(path: Path, program: dict, expected_version: str, recheck) -> None:
    require(_program(program) == program, "禁止向试装目录写入配置或额外文件。")
    # No credentials, addresses, profile names, commands or receipts from the original installation.
    synthetic = recovery._protect({"data/profiles/offline.json": b'{"name":"offline","tasks":[]}'})
    recovery.stage(path, {**program, **synthetic}, recheck)
    console = path / "console"
    files = read_source(console)
    require(program_version(files) == expected_version and _program(files) == program, "试装程序与预期不符。")
    require({k: v for k, v in files.items() if k.startswith("data/")} == synthetic, "试装数据发生变化。")
    recovery._validate_data(files, protected=True)
    guard = RunGuard(console / "data/run_guard.json")
    require(guard.blocked and guard.start_token is None and guard.review(idle=True)["reason"] == "unknown",
            "未能确认试装副本的执行保护。")


def rehearse(pair: Upgrade, root: Path, output: Path, confirm_plan: str) -> dict:
    root, output = recovery.installation(root), local(output, exists=False)
    require(pair.package.is_absolute() and backup._stat(backup._local(pair.package)), "请提供本地普通 ZIP 文件。")
    disjoint(root, local(pair.checkpoint), pair.package, output)
    with web_lease(root / "data") as lease:
        details, saved, candidate = _inspect(pair, root)
        require(confirm_plan == details["plan_sha256"], "方案与已核对内容不一致，请重新预检。")
        expected = recovery._hashes(saved)

        def recheck():
            # Unlike disaster recovery, require the original program AND data to still be intact.
            read_source(root, expected=expected)
            check_lease(root / "data", lease)

        recheck()
        output.mkdir(mode=0o700)
        with tempfile.TemporaryDirectory(dir=output, prefix=".pending-") as tmp:
            _trial(Path(tmp) / "target", candidate, details["target_version"], recheck)
            _trial(Path(tmp) / "fallback", _program(saved), details["current_version"], recheck)

        report = {**details, "source_checked": True, "rehearsed": True, "trial_data": "synthetic_only",
                  "rollback_rehearsed": True, "review_required": True}
        with tempfile.TemporaryDirectory(dir=output, prefix=".pending-") as tmp:
            pending = Path(tmp) / "report"
            raw = recovery._json(report)
            recovery._write(pending, raw)
            require(read_file(pending, len(raw)) == raw, "演练报告回读失败。")
            recovery.load_checkpoint(pair.checkpoint, pair.checkpoint_sha256, root=root, compare=saved)
            require(digest(read_file(backup._local(pair.package), web_package.MAX_PACKAGE)) == pair.package_sha256,
                    "候选包已变化，请重新预检。")
            recheck()
            require(not os.path.lexists(output / "rehearsal.json"), "报告目标已存在。")
            pending.rename(output / "rehearsal.json")
        return report


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "参数不完整或无效，请使用 --help 查看用法。\n")


def main(argv=None) -> int:
    parser = _Parser(description="离线核对 Web 发行附件与升级前检查点，不安装或执行程序。", allow_abbrev=False)
    commands = parser.add_subparsers(dest="action", required=True)
    for action, help_text in (("review", "只读比较两个归档，不检查原安装"), ("rehearse", "停服后用虚构数据演练试装和回退")):
        cmd = commands.add_parser(action, help=help_text, allow_abbrev=False)
        cmd.add_argument("--checkpoint", type=Path, required=True, help="检查点目录绝对路径")
        cmd.add_argument("--checkpoint-sha256", required=True, help="独立保存的检查点清单摘要")
        cmd.add_argument("--package", type=Path, required=True, help="受信任的 Web 发行 ZIP 绝对路径")
        cmd.add_argument("--package-sha256", required=True, help="独立保存的 ZIP 摘要")
        cmd.add_argument("--target", required=True, help="明确目标标签，包含 v 前缀")
        if action == "rehearse":
            cmd.add_argument("--root", type=Path, required=True, help="停服的原安装绝对路径")
            cmd.add_argument("--output", type=Path, required=True, help="不存在的独立报告目录绝对路径")
            cmd.add_argument("--confirm-plan", required=True, help="人工核对后的 plan_sha256")
            cmd.add_argument("--offline", action="store_true", required=True, help="确认已停服、停写、关闭自动拉起")
    args = parser.parse_args(argv)
    pair = Upgrade(args.checkpoint, args.checkpoint_sha256, args.package, args.package_sha256, args.target)
    print("仅核对受信任的本地文件，不验证来源或运行兼容性；检查点可能含明文凭据。", file=sys.stderr)
    try:
        report = review(pair) if args.action == "review" else rehearse(pair, args.root, args.output, args.confirm_plan)
    except (SnapshotError, WebLeaseError) as exc:
        print(f"已停止：{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("演练已中断，保留原件，不要使用临时输出。", file=sys.stderr)
        return 130
    except Exception:
        print("无法确认检查完成，请核对文件、依赖和目录权限，不要使用中间结果。", file=sys.stderr)
        return 1
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
