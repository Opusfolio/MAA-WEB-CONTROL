"""Offline Web checkpoint and guarded side-by-side recovery. No live writes or service startup."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from . import backup
from .version import release_key
from .web_lock import WebLeaseError, check_lease, web_lease
from .web_snapshot import (
    MAX_BYTES, MAX_COUNT, SnapshotError, check_name, digest, disjoint, local, program_version,
    read_file, read_source, require,
)


_FORMAT = "maa-web-checkpoint-v1"
_MANIFEST = "checkpoint.json"
_DISPATCH_RECORDS = {"dispatched", "interrupted", "conflict", "expired", "review", "missing_profile", "error",
                     "policy_rejected", "launch_failed", "busy", "cancelled"}
_WARNING = ("仅限可信的停服发行目录。检查点与恢复副本含程序、明文凭据和执行记录，请单独保管。"
            "不含核心、作业、运行缓存、资源覆盖和环境；校验和不能认证来源。")


def _json(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")) + "\n").encode()


def _write(path: Path, raw: bytes) -> None:
    with backup._new_file(path) as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())


def _hashes(files: dict[str, bytes], *, data_only=False) -> dict[str, str]:
    return {name: digest(raw) for name, raw in files.items() if not data_only or name.startswith("data/")}


def _validate_data(files: dict[str, bytes], *, protected=False) -> None:
    """Validate with the trusted maintenance environment, not the selected release's Python."""
    from .models import AdapterConfig, InferenceConfig, RemoteControlConfig, RunnerConfig, UpdateConfig
    from .notice_claims import _decode
    from .recruit_receipts import read_receipts
    from .routine_receipts import read_monthly, read_routines

    models = {"adapter.json": AdapterConfig, "runner_config.json": RunnerConfig,
              "update_config.json": UpdateConfig, "inference.json": InferenceConfig}
    require(any(name.startswith("data/profiles/") for name in files), "未发现可核对的本地配置。")
    if protected:
        require(all(f"data/{key}.json" in files for key in ("run_guard", "scheduler", "notifications", "remote_control",
                                                           "adapter", "update_config")), "缺少离线副本保护设置。")
    evidence = False
    for path, raw in files.items():
        if not path.startswith("data/"):
            continue
        name = path[5:]
        if name in models:
            config = models[name].model_validate(backup._document(raw), strict=True, context={"from_disk": True})
            if protected and name == "adapter.json":
                require(config.adapter == "dry-run" and not config.core_dir, "副本不是模拟适配器。")
            if protected and name == "update_config.json":
                require(not (config.startup_update_check or config.scheduled_update_check or config.auto_download_update_package
                             or config.auto_install_update_package), "副本仍允许自动更新。")
        elif name == "web_update.json":
            from .web_managed import settings
            web = settings(backup._document(raw))
            require(not protected or not (web['startup'] or web['scheduled'] or web['auto_install']),
                    "离线副本仍允许 Web 自动更新。")
        elif name == "remote_control.json":
            # The reporter retries saved results independently of the polling
            # switch. Never carry an outbox forward or mark it delivered here.
            doc = backup._document(raw)
            require(doc.keys() == {"config", "records"} and isinstance(doc["records"], dict), "远控记录格式不符。")
            remote = RemoteControlConfig.model_validate(doc["config"], strict=True)
            require(not protected or not remote.enabled)
            require(all(isinstance(row, dict) and row.get("status") in ("SUCCESS", "FAILED")
                        and row.get("reported") is True for row in doc["records"].values()),
                    "有未确认的远控任务或汇报，不能复制、重发或替代确认。")
        elif name == "run_guard.json":
            record = backup._document(raw)
            if protected:
                from .run_guard import _validate
                _validate(record)
                require(record["phase"] == "review")
            else:
                require(len(raw) <= 2048 and type(record.get("version")) is int and record == {"version": 1, "phase": "idle"},
                        "执行标记不为空闲，请在原服务核查运行结果，不能用恢复解除保护。")
        elif name == "report_claims.json":
            require(len(raw) <= 1024 * 1024)
            _decode(raw)
        elif name == "userdata_state.json":
            backup._document(raw)
        elif name == 'daily_rock_quota.json':
            # Legacy deployment-only settings: pin the bytes for a program swap.
            # The current runner never consumes them; don't reactivate old consent
            # when building an independent recovery tree.
            require(len(raw) <= 65536 and isinstance(backup._document(raw), dict))
            require(not protected)
        elif name != "ui/background.jpg":
            doc = backup._validate(name, raw)
            if name == "run_history.json":
                require(not any(row["status"] == "running" for row in doc["runs"]), "仍有未结束的战报，请先核查。")
                evidence |= bool(doc["runs"])
            elif name == "execution_ledger.json":
                for state in doc["profiles"].values():
                    if "recruit_receipts" in state:
                        read_receipts(state["recruit_receipts"])
                    if "routine_receipts" in state:
                        read_routines(state["routine_receipts"])
                    if "monthly_exchanges" in state:
                        read_monthly(state["monthly_exchanges"])
                evidence |= bool(doc["profiles"])
            elif name == "scheduler.json":
                history = doc.get("_runtime", {}).get("history", [])
                require(all(row.get("status") in _DISPATCH_RECORDS for row in history), "仍有未确认或不支持的定时派发。")
                # 'interrupted' is a historical unknown, never a success or permission to replay it.
                evidence |= any(row["status"] in ("dispatched", "interrupted") or row.get("run_id") for row in history)
                if protected:
                    require(doc.get("enabled") is False and doc.get("_require_revision") is True
                            and doc.get("post_action") == {"type": "none"} and doc.get("emulator_launch") == {"enabled": False}
                            and all(slot.get(key) is False for slot in doc.get("slots", [])
                                    for key in ("enabled", "force_start", "start_emulator")), "副本的定时或启动动作未关闭。")
            elif protected and name == "notifications.json":
                require(all(doc.get(key) is False for key in ("enabled", "send_anomalies", "send_dispatch", "send_daily"))
                        and doc.get("send_advance", False) is False
                        and not doc.get("report_profile") and not doc.get("report_identity"), "副本仍保留通知订阅。")
    require(not evidence or "data/run_guard.json" in files, "已有运行记录却缺少执行标记，请先核查。")


def _protect(files: dict[str, bytes]) -> dict[str, bytes]:
    """New directory only. Do not revive unattended consent or consume a previous review token."""
    result = files.copy()
    result.pop('data/daily_rock_quota.json', None)

    def replace(name, **changes):
        key = "data/" + name + ".json"
        doc = backup._document(files[key]) if key in files else {}
        doc.update(changes)
        result[key] = _json(doc)

    scheduler = backup._document(files.get("data/scheduler.json", b"{}"))
    for slot in scheduler.get("slots", []):
        slot.update(enabled=False, start_emulator=False, force_start=False)
    scheduler.update(enabled=False, revision=backup._restore_revision(scheduler, scheduler), _require_revision=True,
                     post_action={"type": "none"}, emulator_launch={"enabled": False})
    result["data/scheduler.json"] = _json(scheduler)
    replace("notifications", enabled=False, send_daily=False, send_anomalies=False, send_dispatch=False, send_advance=False,
            report_profile="", report_identity="")
    remote = backup._document(files.get("data/remote_control.json", b'{"config":{},"records":{}}'))
    remote["config"]["enabled"] = False
    result["data/remote_control.json"] = _json(remote)
    replace("adapter", adapter="dry-run", core_dir="")
    replace("update_config", startup_update_check=False, scheduled_update_check=False,
            auto_download_update_package=False, auto_install_update_package=False)
    if "data/web_update.json" in files:
        replace("web_update", startup=False, scheduled=False, auto_install=False, channel="stable")
    result["data/run_guard.json"] = _json(dict(version=1, phase="review", id=uuid4().hex, reason="unknown",
                                                since=datetime.now(timezone.utc).isoformat()))
    _validate_data(result, protected=True)
    return result


REVIEWED_THROUGH = release_key('v0.4.10')


def _review(files: dict[str, bytes]) -> dict:
    version = program_version(files)
    # Only this release line has been reviewed for the guard, scheduler and
    # outbox layouts. Do not guess that a newer release has the same defaults.
    require(release_key("v0.4.0-beta.1") <= release_key("v" + version) <= REVIEWED_THROUGH,
            "此检查点格式只支持 0.4.0 Beta 1 至 0.4.10。")
    _validate_data(files)
    return {"web_version": version, "files": len(files), "data_files": sum(n.startswith("data/") for n in files),
            "bytes": sum(map(len, files.values()))}


def _data_id(root: Path) -> str:
    # Bind this rollback point to the original data directory without recording a host path.
    info = backup._stat(root / "data", directory=True)
    require(info and info.st_ino, "不能确认原数据目录。")
    return digest(f"{info.st_dev}:{info.st_ino}".encode("ascii"))


def installation(root: Path) -> Path:
    root = local(root)
    require(not os.path.lexists(root / ".git"), "拒绝操作 Git 工作区。")
    _data_id(root)
    return root


def load_checkpoint(folder: Path, sha256: str, *, root: Path | None = None, compare: dict | None = None) -> dict[str, bytes]:
    """Pin the complete manifest before interpreting any name. Blobs are non-executable, flat and numbered."""
    folder = local(folder)
    raw = read_file(folder / _MANIFEST, 2 * 1024 * 1024)
    require(re.fullmatch("[0-9a-f]{64}", sha256) and digest(raw) == sha256, "清单与保存的 SHA-256 不符。")
    meta = backup._document(raw)
    hashes = meta.get("files")
    require(meta.keys() == {"format", "files", "source"} and meta["format"] == _FORMAT and isinstance(hashes, dict)
            and isinstance(meta["source"], str) and re.fullmatch("[0-9a-f]{64}", meta["source"])
            and 0 < len(hashes) <= MAX_COUNT and len({key.casefold() for key in hashes}) == len(hashes))
    require(root is None or _data_id(root) == meta["source"], "检查点不属于原数据目录，拒绝跨安装回退。")
    remaining, files = MAX_BYTES, {}
    expected = {_MANIFEST}
    for index, (name, checksum) in enumerate(sorted(hashes.items())):
        check_name(name)
        blob = f"{index:04d}.bin"
        expected.add(blob)
        content = read_file(folder / blob, remaining)
        require(digest(content) == checksum, "检查点内容与清单不符。")
        remaining -= len(content)
        if compare is not None:
            require(compare.get(name) == content, "检查点回读不一致。")
        else:
            files[name] = content
    require(all(entry.name in expected for entry in folder.iterdir()), "检查点目录有额外文件。")
    if compare is not None:
        require(len(hashes) == len(compare))
    return files


def create(root: Path, output: Path) -> dict:
    root, output = installation(root), local(output, exists=False)
    disjoint(root, output)
    with web_lease(root / "data") as lease:
        source = _data_id(root)
        files = read_source(root)
        info = _review(files)
        hashes = _hashes(files)
        manifest = _json({"format": _FORMAT, "source": source, "files": hashes})
        sha = digest(manifest)
        output.mkdir(mode=0o700)
        # Publish the manifest last. Partial, unconfirmed output must never be used.
        for index, name in enumerate(sorted(files)):
            _write(output / f"{index:04d}.bin", files[name])
        read_source(root, expected=hashes)
        _write(output / _MANIFEST, manifest)
        load_checkpoint(output, sha, root=root, compare=files)
        check_lease(root / "data", lease)
        return {**info, "manifest_sha256": sha}


def verify(folder: Path, sha256: str) -> dict:
    return _review(load_checkpoint(folder, sha256))


def stage(output: Path, files: dict[str, bytes], recheck) -> None:
    """Reserve a private parent. A console directory appears only after all checks pass."""
    output.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(dir=output, prefix=".pending-") as tmp:
        staged = Path(tmp) / "console"
        staged.mkdir(mode=0o700)
        for name, raw in sorted(files.items(), key=lambda pair: (pair[0] == "app/main.py", pair[0])):
            check_name(name)
            path = staged / name
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            _write(path, raw)
            if name == "run.sh" and os.name == "posix":
                path.chmod(0o700)
        read_source(staged, expected=_hashes(files))
        recheck()
        require(not os.path.lexists(output / "console"), "恢复目标已变化。")
        staged.rename(output / "console")


def restore(root: Path, folder: Path, sha256: str, output: Path) -> dict:
    root, folder, output = installation(root), local(folder), local(output, exists=False)
    disjoint(root, folder, output)
    with web_lease(root / "data") as lease:
        files = load_checkpoint(folder, sha256, root=root)
        info = _review(files)
        expected = _hashes(files, data_only=True)

        def recheck():
            # The installed code can be missing or broken. Its data must still
            # match byte for byte; never rewind a new receipt, claim or run guard.
            read_source(root, program=False, expected=expected)
            check_lease(root / "data", lease)

        recheck()
        stage(output, _protect(files), recheck)
        return {"web_version": info["web_version"], "staged": True, "activated": False, "review_required": True}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=_WARNING, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for action, help_text in (("create", "生成升级前检查点"), ("verify", "只读校验检查点"),
                              ("restore", "比对原数据，恢复到全新目录并强制复核")):
        command = commands.add_parser(action, description=help_text, help=help_text, allow_abbrev=False)
        command.add_argument("checkpoint", type=Path, help="独立的检查点目录（绝对路径）")
        if action != "create":
            command.add_argument("--sha256", required=True, help="创建时另存的清单 SHA-256")
        if action != "verify":
            command.add_argument("--root", type=Path, required=True, help="原安装目录（绝对路径）")
            command.add_argument("--offline", action="store_true", required=True, help="确认停服、取消自动重启且无其他写入")
        if action == "restore":
            command.add_argument("--output", type=Path, required=True, help="不存在的独立目录（绝对路径）")
            command.add_argument("--confirm-restore", action="store_true", required=True)
    args = parser.parse_args(argv)
    print(_WARNING, file=sys.stderr)
    try:
        if args.command == "create":
            result = create(args.root, args.checkpoint)
            print("检查点已回读。请将清单 SHA-256 另存到可信位置。", file=sys.stderr)
        elif args.command == "verify":
            result = verify(args.checkpoint, args.sha256)
        else:
            result = restore(args.root, args.checkpoint, args.sha256, args.output)
            print("已生成受保护的 console 副本，未切换服务。请保持停服，先核对配置和执行结果。", file=sys.stderr)
    except KeyboardInterrupt:
        print("维护中断，保持停服。不要使用未核验的输出，请保留原件和检查点。", file=sys.stderr)
        return 130
    except (SnapshotError, WebLeaseError) as exc:
        print(f"已停止：{exc}", file=sys.stderr)
        return 1
    except Exception:
        print("无法确认操作完成，请保留原件，检查目录权限、空间、数据、程序和依赖。不要启动中间副本。", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
