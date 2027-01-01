from __future__ import annotations

import asyncio
import json
import os
import platform
import shutil
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from time import monotonic
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from .core_rollback import rollback_core, rollback_status
from .events import EventBus
from .maa_versions import get_maa_version_info, read_resource_version
from .models import AdbConfig, EventRecord, Profile, UpdateConfig
from .resource_paths import DEFAULT_CLIENT_TYPE, resolve_maa_root
from .runner import MaaRunnerService
from .update_checking import VERSION_FEEDS, UpdateChecker
from .update_github import GitHubUpdateAccess
from .update_sources import fetch_core, fetch_resource
from .update_history import UpdateHistory
from .update_progress import UpdateProgress
from .update_transport import InvalidPackage, download, failure
from .version import WEB_VERSION
from .update_helpers import (
    GITHUB_RESOURCE_ZIP,
    GUI_STAGE_ACTIVITY_URLS,
    INCREMENTAL_TASKS_URLS,
    core_package_path,
    extract_archive,
    extract_zip,
    full_package_root,
    github_resource_root,
    install_full_package,
    install_resources,
    mirror_resource_root,
    run_maa_cli_update,
    start_updater,
)


CHECK_INTERVAL_SECONDS = 30
CORE_UPDATE_BUSY_STATES = {"Connecting", "AppendingTasks", "Running", "Stopping"}
CORE_UPDATE_RUNNING = "running"
CORE_UPDATE_COMPLETED = "completed"
CORE_UPDATE_FAILED = "failed"
CORE_UPDATE_RESTARTING = "restarting"
YJ_CLIENT_TIMEZONE = {"Official": 8, "Bilibili": 8, "txwy": 8, "YoStarEN": -7, "YoStarJP": 9, "YoStarKR": 9}


class UpdateService:
    def __init__(
        self,
        config_path: Path,
        cache_dir: Path,
        runner: MaaRunnerService,
        events: EventBus,
        restart_callback: Callable[[], None] | None = None,
        *, window: Callable[[], dict] | None = None,
    ) -> None:
        self._config_path = config_path
        self._cache_dir = cache_dir
        self._runner = runner
        self._events = events
        self._restart_callback = restart_callback
        self._window = window
        self.history = UpdateHistory(config_path.parent / 'runtime' / 'update_history.json')
        self._config = UpdateConfig()
        self._task: asyncio.Task[None] | None = None
        self._startup_task: asyncio.Task[dict[str, Any]] | None = None
        self._core_update_task: asyncio.Task[None] | None = None
        self._core_action: dict[str, Any] = {}
        self._resource_update_task: asyncio.Task[None] | None = None
        self._resource_action: dict[str, Any] = {}
        # Core and resource operations are mutually exclusive.
        self._progress = UpdateProgress()
        self._github = GitHubUpdateAccess()
        self._last_transfer: dict[str, UpdateProgress] = {}
        self._stopping = False
        self._checking = False
        self._last_yj_key = ""
        self._last_result: dict[str, Any] = {}
        self._last_versions: dict[str, dict[str, Any]] = {}
        self._version_lock = Lock()
        self.load_config()

    @property
    def config(self) -> UpdateConfig:
        return self._config.model_copy(deep=True)

    @property
    def state(self) -> dict[str, Any]:
        result = dict(self._last_result)
        if self._checking:
            result['checking'] = True
        if os.environ.get('MAA_UPDATE_PROXY', '').strip():
            result['host_proxy'] = True
        if status := self._github.status():
            result['github_access'] = status
        else:
            result.pop('github_access', None)
        if self._core_action:
            result["core_action"] = dict(self._core_action)
        if self._resource_action:
            result["resource_action"] = dict(self._resource_action)
        public = _public(result)
        for key in ("core_action", "resource_action"):
            if public.get(key, {}).get("state") == "running":
                public[key]["progress"] = self._progress.snapshot()
            if key in public and key in self._last_transfer:
                public[key].update(self._last_transfer[key].routes())
        return public

    @property
    def checking(self) -> bool:
        return self._checking

    def blocks_web_restart(self) -> bool:
        return bool(self._checking or self._stopping or self._core_action.get('restart_required')
                    or any(t and not t.done() for t in (self._core_update_task, self._resource_update_task)))

    def update_config(self, config: UpdateConfig) -> UpdateConfig:
        if self.blocks_web_restart():
            raise ValueError('检查或维护期间不能切换更新设置，请稍后再保存。')
        self._config = config.model_copy(deep=True)
        self._save_config()
        self._events.publish(EventRecord.now("update.config.updated", "Update config updated."))
        return self.config

    def version_info(self, client_type: str = DEFAULT_CLIENT_TYPE) -> dict[str, Any]:
        # Version lookup can implicitly load the native library. Do not wait for
        # downloads on a polling request or expose the new binary to the old process.
        if not self._version_lock.acquire(blocking=False):
            return {**self._last_versions.get(client_type, {}), "web_version": WEB_VERSION, "update": self.state}
        try:
            if (self._core_action.get("state") in {CORE_UPDATE_RUNNING, CORE_UPDATE_RESTARTING}
                    or self._core_action.get("restart_required") or self._resource_action.get("state") == "running"):
                return {**self._last_versions.get(client_type, {}), "web_version": WEB_VERSION, "update": self.state}
            info = get_maa_version_info(self._runner, project_root=self._project_root, client_type=client_type)
            self._last_versions[client_type] = dict(info)
            info["update"] = self.state
            info["update"]["rollback"] = rollback_status(resolve_maa_root(self._runner.adapter, self._project_root))
            return info
        finally:
            self._version_lock.release()

    def _exclusive_write(self, action: Callable, *args) -> dict[str, Any]:
        # A poll already in progress must drain before switching any files.
        with self._version_lock:
            return action(*args)

    def load_config(self) -> None:
        if not self._config_path.exists():
            return
        try:
            self._config = UpdateConfig.model_validate_json(self._config_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass

    def start(self, *, skip_startup=False) -> None:
        if self._task and not self._task.done():
            return
        self._stopping = False
        self._task = asyncio.create_task(self._tick_loop())
        if self._config.startup_update_check and not skip_startup:
            self._startup_task = asyncio.create_task(
                self.check_and_auto_update(self._current_client_type(), reason="startup")
            )
            self._startup_task.add_done_callback(self._startup_done)

    def _startup_done(self, task: asyncio.Task) -> None:
        if not task.cancelled() and task.exception() is not None:
            self._events.publish(EventRecord.now('update.error', '启动更新检查未完成，请查看维护记录。', level='error'))

    def _blocked(self) -> bool:
        if self._window is None:
            return False
        try:
            return self._window()['blocked'] is not False
        except Exception:
            return True  # Unknown dispatch state is never a maintenance window.

    def _conflict(self, component, action, manual=True):
        ref = self.history.begin(component, action, trigger='manual' if manual else 'automatic')
        result = dict(ok=False, accepted=False, state='failed', reason='conflict', stage=action,
                      message='未来 10 分钟有定时派发或计划状态不明，本次未切换，稍后请重新确认。')
        self.history.finish(ref, 'blocked', stage=action, reason='conflict')
        return result

    async def stop(self) -> None:
        self._stopping = True
        task = self._task
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._task = None
        startup_task = self._startup_task
        if startup_task and not startup_task.done():
            startup_task.cancel()
            await asyncio.gather(startup_task, return_exceptions=True)
        self._startup_task = None
        for update_task in (self._core_update_task, self._resource_update_task):
            if update_task and not update_task.done():
                await asyncio.gather(asyncio.shield(update_task), return_exceptions=True)

    async def check_updates(self, client_type: str = DEFAULT_CLIENT_TYPE) -> dict[str, Any]:
        return _public(await self._check(client_type, 'manual'))

    async def _check(self, client_type: str, trigger: str) -> dict[str, Any]:
        if (self._checking or self._core_action.get("restart_required")
                or self._core_action.get("state") in {CORE_UPDATE_RUNNING, CORE_UPDATE_RESTARTING}
                or self._resource_action.get("state") == "running"):
            return {"checking": True, "message": "检查或维护正在进行，请稍候。"}
        self._checking = True
        try:
            result = await asyncio.to_thread(self._check_updates_sync, client_type, trigger)
            if status := self._github.status():
                result['github_access'] = status
            self._last_result = _public(result)
            self._publish_result(self._last_result)
            return result
        finally:
            self._checking = False

    async def check_and_auto_update(self, client_type: str, *, reason: str = "manual") -> dict[str, Any]:
        result = await self._check(client_type, reason)
        if result.get('checking'):
            return result
        # A partial discovery is useful to a human, not automatic permission
        # to install. A manual action performs its own component-only check.
        if (any(result[k].get('ok') is not True for k in ('core', 'resource'))
                or result['resource'].get('source') == 'CNB'):
            return _public(result)
        if (result['core'].get('has_update') and result['core'].get('package_available') is not False
                and self._config.auto_download_update_package):
            result["core_action"] = await self.update_core(client_type, checked=result, manual=False)
        if self._should_auto_update_resource(result):
            result["resource_action"] = await self.update_resource(client_type, checked=result)
            if result["resource_action"].get("reason") == "reload_failed":
                result.pop("resource", None)
        result["reason"] = reason
        self._last_result = _public(result)
        return self.state

    async def update_resource(
        self,
        client_type: str = DEFAULT_CLIENT_TYPE,
        *,
        checked: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        action = self.start_resource_update(client_type, checked=checked)
        if not action["accepted"]:
            return action
        task = self._resource_update_task
        if task is not None:
            await asyncio.shield(task)
        return dict(self._resource_action)

    def start_resource_update(
        self, client_type: str = DEFAULT_CLIENT_TYPE, *, checked: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if self._stopping:
            return {"ok": False, "accepted": False, "state": "failed", "message": "服务正在停止，无法启动资源更新"}
        if self._resource_update_task and not self._resource_update_task.done():
            return {**self._resource_action, "existing": True, "message": "资源更新正在进行"}
        if self._core_action.get("restart_required") or self._core_action.get("state") == CORE_UPDATE_RESTARTING or (
            self._core_update_task and not self._core_update_task.done()
        ):
            return {"ok": False, "accepted": False, "state": "failed", "message": "核心正在更新，请稍后再更新资源"}
        if self._blocked():
            return self._conflict('resource', 'install', checked is None)
        if self._checking or not self._runner.begin_maintenance():
            return {"ok": False, "accepted": False, "state": "failed", "message": "任务或更新检查正在运行，无法更新资源"}
        self._progress = UpdateProgress(source=self._config.update_source)
        self._last_transfer["resource_action"] = self._progress
        self._resource_action = {
            "ok": True, "accepted": True, "existing": False, "state": "running",
            "job_id": uuid4().hex, "message": "资源正在后台更新……",
        }
        self._resource_update_task = asyncio.create_task(self._run_resource_update(client_type, checked))
        self._resource_update_task.add_done_callback(lambda _: self._runner.end_maintenance())
        return dict(self._resource_action)

    async def _run_resource_update(self, client_type: str, checked: dict[str, Any] | None) -> None:
        ref = self.history.begin('resource', 'install', trigger='automatic' if checked is not None else 'manual',
                                 current=self._last_versions.get(client_type, {}).get('resource_time', ''))
        try:
            result = await asyncio.to_thread(self._exclusive_write, self._update_resource_sync, client_type, checked)
        except Exception as exc:
            result = failure('resource', 'install', exc)
        self._finish(ref, result, 'install', target=result.get('resource_time', ''))
        self._resource_action = {
            **result, "job_id": self._resource_action["job_id"], "accepted": False,
            "existing": False, "state": "completed" if result.get("ok") else "failed",
        }
        if result.get("reason") == "reload_failed":
            # The files changed even though this process could not activate them.
            self._last_result.pop("resource", None)
        if not result.get("ok"):
            self._events.publish(EventRecord.now("update.resource.failed", self._resource_action["message"], level="error"))
            return
        # 已安装版本来自本地文件，不能因后续联网检查超时而把本次更新报成失败。
        self._last_result.pop("resource", None)

    async def update_core(
        self,
        client_type: str = DEFAULT_CLIENT_TYPE,
        *,
        checked: dict[str, Any] | None = None,
        manual: bool = True,
    ) -> dict[str, Any]:
        action = self.start_core_update(client_type, checked=checked, manual=manual)
        if not action.get("accepted"):
            return action
        task = self._core_update_task
        if task is not None:
            await asyncio.gather(asyncio.shield(task), return_exceptions=True)
        return dict(self._core_action)

    def start_core_update(
        self,
        client_type: str = DEFAULT_CLIENT_TYPE,
        *,
        checked: dict[str, Any] | None = None,
        manual: bool = True,
        rollback: bool = False,
    ) -> dict[str, Any]:
        if self._stopping:
            return {
                "ok": False,
                "accepted": False,
                "existing": False,
                "state": CORE_UPDATE_FAILED,
                "message": "服务正在停止，无法启动核心更新",
            }
        if self._core_action.get("state") == CORE_UPDATE_RESTARTING or self._core_action.get("restart_required"):
            return {"ok": False, "accepted": False, "state": CORE_UPDATE_FAILED, "message": "核心已安装，等待服务重启"}
        if self._core_update_task and not self._core_update_task.done():
            if bool(self._core_action.get("rollback")) != rollback:
                return {"ok": False, "accepted": False, "state": CORE_UPDATE_FAILED, "message": "正在执行其他核心维护操作"}
            return {**self._core_action, "accepted": True, "existing": True, "message": "核心更新正在进行"}
        if self._resource_update_task and not self._resource_update_task.done():
            return {"ok": False, "accepted": False, "state": CORE_UPDATE_FAILED, "message": "资源正在更新，请稍后再更新核心"}
        if self._blocked():
            return self._conflict('core', 'rollback' if rollback else 'install', manual)
        if self._checking or self._runner.status().state in CORE_UPDATE_BUSY_STATES or not self._runner.begin_maintenance():
            return {"ok": False, "accepted": False, "state": CORE_UPDATE_FAILED, "message": "任务正在运行或正在检查更新，无法切换核心"}
        action = {
            "ok": True,
            "accepted": True,
            "existing": False,
            "state": CORE_UPDATE_RUNNING,
            "rollback": rollback,
            "message": "核心回滚已开始" if rollback else "核心更新已开始",
        }
        self._progress = UpdateProgress("rollback" if rollback else "check")
        self._last_transfer["core_action"] = self._progress
        self._set_core_action(action)
        self._events.publish(EventRecord.now("update.core.started", action["message"], detail=action))
        operation = ('rollback' if rollback else 'download' if not manual and not self._config.auto_install_update_package else 'install')
        ref = self.history.begin('core', operation, trigger='manual' if manual else 'automatic',
                                 current=self._last_versions.get(client_type, {}).get('core_version', ''),
                                 target=(checked or {}).get('core', {}).get('latest', ''))
        job = self._run_rollback() if rollback else self._run_core_update(client_type, checked, manual)
        self._core_update_task = asyncio.create_task(job)
        self._core_update_task.add_done_callback(lambda task: self._handle_core_update_done(task, ref, operation))
        return dict(action)

    async def _run_rollback(self) -> None:
        # No remote checks or user-supplied filesystem paths in the recovery path.
        root = resolve_maa_root(self._runner.adapter, self._project_root)
        result = await asyncio.to_thread(self._exclusive_write, rollback_core, root)
        scheduled = self._schedule_restart() if result["ok"] else False
        result.update(rollback=True, restart_required=result["ok"], restart_scheduled=scheduled,
                      accepted=False, existing=False)
        if result["ok"]:
            result["message"] += "；服务将自动重启" if scheduled else "；请重启服务加载上一版核心"
        self._set_core_action({**result, "state": _core_action_state(result)})
        self._events.publish(EventRecord.now("update.core.rollback", result["message"], detail=_action_view(result)))

    async def _run_core_update(
        self,
        client_type: str,
        checked: dict[str, Any] | None,
        manual: bool,
    ) -> None:
        result = await asyncio.to_thread(self._exclusive_write, self._update_core_sync, client_type, checked, manual)
        # MAA.Updater.exe waits for this PID. A Web handoff must not restart
        # underneath it, nor may the new worker load a half-installed core.
        if result.get("updater_started") is True:
            result.update(restart_required=True, restart_scheduled=False)
        self._set_core_action({**result, "accepted": False, "existing": False, "state": _core_action_state(result)})

    def _handle_core_update_done(self, task: asyncio.Task[None], ref: str, operation: str) -> None:
        if not (self._core_action.get("restart_required") or self._core_action.get("restart_scheduled")):
            self._runner.end_maintenance()
        if task.cancelled():
            self.history.finish(ref, 'interrupted', stage=operation, reason='cancelled')
            return
        error = task.exception()
        if error is None:
            self._finish(ref, self._core_action, operation, target=self._core_action.get('version', ''))
            return
        action = {
            **failure('core', operation, error),
            "accepted": False,
            "existing": False,
            "state": CORE_UPDATE_FAILED,
        }
        self._finish(ref, action, operation)
        self._set_core_action(action)
        self._events.publish(EventRecord.now("update.core.failed", action["message"], level="error", detail=action))

    def _set_core_action(self, action: dict[str, Any]) -> None:
        self._core_action = dict(action)
        self._last_result = {**self._last_result, "core_action": dict(action)}

    @property
    def _project_root(self) -> Path:
        return self._config_path.parents[1]

    def _save_config(self) -> None:
        self._config_path.parent.mkdir(parents=True, exist_ok=True)
        self._config_path.write_text(
            json.dumps(self._config.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    async def _tick_loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(CHECK_INTERVAL_SECONDS)
                client_type = self._current_client_type()
                if self._config.scheduled_update_check and self._need_scheduled_check(client_type):
                    await self.check_and_auto_update(client_type, reason="scheduled")
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self._events.publish(EventRecord.now("update.error", f"更新检查失败（{type(exc).__name__}）", level="error"))

    def _finish(self, ref, result, stage, *, target=''):
        status = ('blocked' if result.get('reason') == 'conflict' else 'failed' if not result.get('ok') else
                  'pending_restart' if result.get('restart_required') else 'ok')
        self.history.finish(ref, status, stage=result.get('stage') or stage, reason=result.get('reason', ''),
                            http_status=result.get('http_status'), attempts=result.get('attempts'),
                            current=result.get('current', ''), target=target)

    def _discover(self, component: str, versions: dict, trigger: str) -> dict:
        core = component == 'core'
        current = versions.get('core_version' if core else 'resource_time', '')
        ref = self.history.begin(component, 'check', trigger=trigger, current=current)
        checker = UpdateChecker(self._config, self._fetch_json)
        try:
            item = checker.check_core(current) if core else checker.check_resource(versions)
            item.setdefault('ok', True)
        except Exception as exc:
            item = dict(failure(component, 'check', exc), has_update=False, current=current)
            if self._config.update_source == 'MirrorChyan' and item.get('http_status') in (401, 403):
                item['message'] += '请核对 Mirror酱 CDK 和授权。'
        item.setdefault('source', 'MaaApi' if core and self._config.update_source == 'Github' else self._config.update_source)
        self._finish(ref, item, 'check', target=item.get('latest', ''))
        return item

    def _check_updates_sync(self, client_type: str, trigger='manual') -> dict[str, Any]:
        with self._version_lock:
            try:
                versions = get_maa_version_info(self._runner, project_root=self._project_root, client_type=client_type)
            except Exception:
                result = {'checked_at': datetime.now(timezone.utc).isoformat()}
                for key in ('core', 'resource'):
                    ref = self.history.begin(key, 'check', trigger=trigger)
                    result[key] = dict(ok=False, reason='unavailable', stage='check', has_update=False,
                                       message='本机版本读取失败，请核对核心和资源目录。')
                    self._finish(ref, result[key], 'check')
                return result
            self._last_versions[client_type] = dict(versions)
        return {'checked_at': datetime.now(timezone.utc).isoformat(),
                'core': self._discover('core', versions, trigger),
                'resource': self._discover('resource', versions, trigger)}

    def _update_resource_sync(self, client_type: str, checked: dict[str, Any] | None) -> dict[str, Any]:
        core_dir = _require_core_dir(self._runner, self._project_root)
        resource = (checked or {}).get("resource", {})
        if self._config.update_source == "MirrorChyan":
            if not resource:
                versions = get_maa_version_info(self._runner, project_root=self._project_root, client_type=client_type)
                resource = self._discover('resource', versions, 'manual')
            if resource.get('ok') is False:
                return _project(resource)
            if resource.get('has_update') is False:
                return {'ok': True, 'message': resource['message'], 'reason': 'no_update'}
            if not resource.get("url"):
                return {"ok": False, "message": "发现资源更新，但 MirrorChyan 未返回下载链接"}
            return self._install_mirror_resource(core_dir, resource["url"], client_type)
        return self._install_github_resource(core_dir, client_type)

    def _update_core_sync(self, client_type: str, checked: dict[str, Any] | None, manual: bool) -> dict[str, Any]:
        if checked is None:
            versions = get_maa_version_info(self._runner, project_root=self._project_root, client_type=client_type)
            core = self._discover('core', versions, 'manual' if manual else 'automatic')
        else:
            core = checked.get('core') or {}
        if not core or core.get('ok') is False:
            return _project(core) if core else {'ok': False, 'message': '缺少核心检查结果，未执行更新。'}
        if not core.get("has_update"):
            return {"ok": True, "message": core.get("message", "核心已是最新"), 'reason': 'no_update'}
        if core.get('package_available') is False:
            return {'ok': False, 'message': core['message'], 'reason': 'no_package'}
        if self._runner.status().state in CORE_UPDATE_BUSY_STATES:
            return {"ok": False, "message": "任务正在运行，无法更新核心"}
        core_dir = _require_core_dir(self._runner, self._project_root)
        if platform.system() != "Windows" and (core.get("asset") or {}).get("browser_download_url"):
            if not manual and not self._config.auto_install_update_package:
                return self._download_core_package(self._cache_dir, core, install=False)
            return self._install_core_package(core_dir, core)
        if _can_update_with_maa_cli(core_dir):
            if not manual and not self._config.auto_install_update_package:
                return {"ok": True, "message": "发现核心更新，等待手动点击核心更新安装", "version": core.get("latest")}
            return self._update_core_with_maa_cli(core_dir, core)
        return self._download_core_package(core_dir, core, install=self._config.auto_install_update_package)

    def _fetch_core(self, core: dict, package_path: Path):
        asset = core['asset']
        self._progress.stage("connect", source="MirrorChyan" if core.get("source") == "MirrorChyan" else "Github")
        if core.get('source') in ('MaaApi', 'MaaApi2', 'GithubManifest'):
            return fetch_core(core, package_path, fetch=self._fetch_json, proxy=self._proxy_url(),
                              direct=self._config.force_github_global_source, blocked=self._blocked, progress=self._progress,
                              github=self._github)
        return self._download_file(asset['browser_download_url'], package_path)

    def _install_core_package(self, core_dir: Path, core: dict[str, Any]) -> dict[str, Any]:
        asset = core.get("asset") or {}
        package_path = core_package_path(self._cache_dir, str(asset.get("name") or ""))
        extract_dir = self._cache_dir / f"core-update-{uuid4().hex}"
        attempts = self._fetch_core(core, package_path)
        try:
            self._progress.stage("extract")
            extract_archive(package_path, extract_dir)
            if self._blocked():
                return _late_conflict()
            self._progress.stage("install")
            install_full_package(full_package_root(extract_dir), core_dir)
        finally:
            if extract_dir.resolve().parent == self._cache_dir.resolve() and extract_dir.name.startswith("core-update-"):
                shutil.rmtree(extract_dir, ignore_errors=True)
        response = {
            "ok": True,
            "attempts": attempts, "source": self._progress.snapshot()["source"],
            "message": f"核心已更新到 {core.get('latest') or '最新版本'}；服务将自动重启以加载新核心",
            "package": str(package_path),
            "version": core.get("latest"),
            "core_dir": str(core_dir),
            "restart_required": True,
            "restart_scheduled": self._schedule_restart(),
        }
        self._events.publish(EventRecord.now("update.core.updated", response["message"], detail=_action_view(response)))
        return response

    def _update_core_with_maa_cli(self, core_dir: Path, core: dict[str, Any]) -> dict[str, Any]:
        self._progress.stage("install", source="cli")
        response = run_maa_cli_update(core_dir, self._config.update_channel)
        response.update({"version": core.get("latest"), "core_dir": str(core_dir)})
        if not response.get("ok"):
            response['message'] = 'maa-cli 更新失败，请检查本地安装和网络。'
            self._events.publish(EventRecord.now("update.core.failed", response["message"], level="error", detail=_action_view(response)))
            return response
        action_message = response.get("message") or "核心更新完成"
        response["message"] = f"{action_message}，核心已更新到 {core.get('latest') or '最新版本'}；服务将自动重启以加载新核心"
        response["restart_required"] = True
        response["restart_scheduled"] = self._schedule_restart()
        self._events.publish(EventRecord.now("update.core.updated", response["message"], detail=_action_view(response)))
        return response

    def _download_core_package(self, core_dir: Path, core: dict[str, Any], *, install: bool) -> dict[str, Any]:
        asset = core.get("asset") or {}
        package_name = str(asset.get("name") or "")
        if not asset.get("browser_download_url") or not package_name:
            return {"ok": False, "message": "发现核心更新，但没有可用的下载包，请核对平台和更新源授权。", "reason": "no_package"}
        package_path = core_package_path(core_dir, package_name)
        attempts = self._fetch_core(core, package_path)
        response = {"ok": True, "source": self._progress.snapshot()["source"], "message": "核心更新包已下载", "package": str(package_path), "version": core.get("latest"), "attempts": attempts}
        if install:
            if self._blocked():
                return _late_conflict()
            response.update(start_updater(core_dir, package_path, package_path.name))
        self._events.publish(EventRecord.now("update.core.downloaded", response["message"], detail=_action_view(response)))
        return response

    def _schedule_restart(self) -> bool:
        if self._restart_callback is None:
            return False
        try:
            self._restart_callback()
        except Exception:
            self._events.publish(EventRecord.now("update.core.restart_failed", "核心更新后自动重启失败。", level="error"))
            return False
        return True

    def _install_github_resource(self, core_dir: Path, client_type: str) -> dict[str, Any]:
        package_path = self._cache_dir / "MaaResourceGithub.zip"
        extract_dir = self._cache_dir / "MaaResourceGithub"
        if self._config.force_github_global_source:
            self._progress.stage("connect", source="Github")
            attempts = self._download_file(GITHUB_RESOURCE_ZIP, package_path)
        else:
            attempts = fetch_resource(package_path, fetch=self._fetch_json, proxy=self._proxy_url(),
                                      blocked=self._blocked, progress=self._progress)
        self._progress.stage("extract")
        extract_zip(package_path, extract_dir)
        source = github_resource_root(extract_dir)
        self._progress.stage("verify")
        self._verify_resource(source, core_dir)
        self._progress.stage("install")
        if self._blocked() or not install_resources(source, core_dir, lambda: not self._blocked()):
            return _late_conflict()
        stage_activity = self._sync_stage_activity_metadata(core_dir)
        incremental_tasks = self._sync_incremental_tasks(core_dir)
        return dict(self._resource_updated(
            client_type, stage_activity=stage_activity, incremental_tasks=incremental_tasks
        ), attempts=attempts, source=self._progress.snapshot()["source"])

    @staticmethod
    def _verify_resource(source, core_dir):
        from .update_helpers import parse_mirror_time
        try:
            def stamp(folder):
                return parse_mirror_time(json.loads((folder / 'version.json').read_bytes())['last_updated'])
            latest = stamp(source)
            old = stamp(core_dir / 'resource') if (core_dir / 'resource/version.json').exists() else 0
            if not latest or latest < old:
                raise InvalidPackage
        except (KeyError, TypeError, OSError, ValueError):
            raise InvalidPackage from None

    def _install_mirror_resource(self, core_dir: Path, url: str, client_type: str) -> dict[str, Any]:
        package_path = self._cache_dir / "MaaResourceMirrorchyan.zip"
        extract_dir = self._cache_dir / "MaaResourceMirrorchyan"
        attempts = self._download_file(url, package_path)
        self._progress.stage("extract", source="MirrorChyan")
        extract_zip(package_path, extract_dir)
        if self._blocked():
            return _late_conflict()
        source = mirror_resource_root(extract_dir) / 'resource'
        self._progress.stage("verify")
        self._verify_resource(source, core_dir)
        self._progress.stage("install")
        if not install_resources(source, core_dir, lambda: not self._blocked()):
            return _late_conflict()
        shutil.rmtree(extract_dir, ignore_errors=True)
        package_path.unlink(missing_ok=True)
        stage_activity = self._sync_stage_activity_metadata(core_dir)
        incremental_tasks = self._sync_incremental_tasks(core_dir)
        return dict(self._resource_updated(
            client_type, stage_activity=stage_activity, incremental_tasks=incremental_tasks
        ), attempts=attempts)

    def _sync_stage_activity_metadata(self, core_dir: Path) -> dict[str, Any]:
        self._progress.stage("metadata")
        target = core_dir / "cache" / "gui" / "StageActivityV2.json"
        errors: list[str] = []
        for url in GUI_STAGE_ACTIVITY_URLS:
            temp = self._cache_dir / f"StageActivityV2-{uuid4().hex}.json"
            try:
                self._download_file(url, temp)
                data = json.loads(temp.read_text(encoding="utf-8"))
                if not isinstance(data, dict) or not data:
                    raise RuntimeError("响应不是有效的关卡元数据 JSON")
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(temp, target)
                return {"ok": True, "source": url, "path": str(target)}
            except Exception as exc:
                errors.append(failure('resource', 'download', exc)['message'])
            finally:
                temp.unlink(missing_ok=True)
        return {"ok": False, "path": str(target), "message": "关卡列表元数据同步失败", "errors": errors}

    def _sync_incremental_tasks(self, core_dir: Path) -> dict[str, Any]:
        """同步官方 API 的在线资源增量（tasks.json）。

        MaaCore 只在「已加载的资源里存在该关卡的任务定义」时接受这个关卡名
        （StageNavigationTask::set_stage_name -> Task.get(name) 命中，或名字匹配主线正则）。
        新活动关卡（例如 YW-8）两个条件都不满足：定义既不在 MaaResource 资源包里
        （它只有数据层），也不在 core 自带的 resource/tasks/Stages/ 里（那份随内核包发布）。

        MaaWpfGui 的做法是：把官方 API 的 resource/tasks.json 落到 cache/resource/tasks/tasks.json，
        再把 cache 目录当作增量资源根加载（见 MaaWpfGui AsstProxy.LoadResource / CopyTasksJson）。
        本项目的 resource_incremental_roots() 在 core_dir/cache/resource/ 存在时已经会把
        core_dir/cache 交给 Asst.load(incremental_path=...)，这里只差把文件放进去。

        注意：目标必须是 tasks/tasks.json（v5.15.4 起的新目录结构），不能只放 tasks.json；
        父目录必须真的建出来，resource_incremental_roots() 的判定就是 cache/resource/ 是不是目录。
        """
        self._progress.stage("tasks")
        target = core_dir / "cache" / "resource" / "tasks" / "tasks.json"
        errors: list[str] = []
        for url in INCREMENTAL_TASKS_URLS:
            temp = self._cache_dir / f"tasks-{uuid4().hex}.json"
            try:
                self._download_file(url, temp)
                data = json.loads(temp.read_text(encoding="utf-8"))
                if not isinstance(data, dict) or not data:
                    raise RuntimeError("响应不是有效的任务增量 JSON")
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(temp, target)
                return {"ok": True, "source": url, "path": str(target)}
            except Exception as exc:
                errors.append(failure('resource', 'download', exc)['message'])
            finally:
                temp.unlink(missing_ok=True)
        return {"ok": False, "path": str(target), "message": "任务增量同步失败", "errors": errors}

    def _resource_updated(
        self,
        client_type: str,
        *,
        stage_activity: dict[str, Any] | None = None,
        incremental_tasks: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        # Do not implicitly initialise MaaCore just to read the installed version.
        root = resolve_maa_root(adapter=self._runner.adapter, project_root=self._project_root)
        info = read_resource_version(root, client_type)
        detail = {"version": info["version"], "resource_time": info["time"]}
        if stage_activity is not None:
            detail["stage_activity"] = stage_activity
        if incremental_tasks is not None:
            detail["incremental_tasks"] = incremental_tasks
        if stage_activity is not None and not stage_activity.get("ok"):
            self._events.publish(EventRecord.now(
                "update.resource.stage_activity_failed",
                "关卡列表元数据同步失败。",
                level="warning",
                detail=_project(stage_activity),
            ))
        if incremental_tasks is not None and not incremental_tasks.get("ok"):
            self._events.publish(EventRecord.now(
                "update.resource.incremental_tasks_failed",
                "任务增量同步失败。",
                level="warning",
                detail=_project(incremental_tasks),
            ))
        self._progress.stage("reload")
        try:
            reloaded = self._reload_resources_when_possible(client_type)
        except Exception:
            # Native errors may contain host paths or upstream access details.
            reloaded = False
        if reloaded is False:
            return {"ok": False, "stage": "reload", "reason": "reload_failed",
                    "message": "资源文件已安装，但核心重载失败。请重启服务并核对资源版本，再运行任务。", **detail}
        failed = [
            name
            for name, result in (("关卡列表元数据", stage_activity), ("任务增量", incremental_tasks))
            if result is not None and not result.get("ok")
        ]
        message = "资源已更新，核心重载成功" if reloaded else "资源文件已安装，待下次连接时加载"
        if failed:
            message += f"，但{'、'.join(failed)}同步失败"
        self._events.publish(EventRecord.now("update.resource.updated", message, detail=_action_view(detail)))
        return {"ok": True, "message": message, **detail}

    def _reload_resources_when_possible(self, client_type: str) -> bool | None:
        adapter = self._runner.adapter
        asst_cls = getattr(adapter, "_asst_cls", None)
        load_resources = getattr(adapter, "_load_resources", None)
        if asst_cls is None or not callable(load_resources):
            return None
        profile = self._runner.profile() or Profile(name="resource-reload", adb=AdbConfig(client_type=client_type))
        profile.adb.client_type = client_type
        return load_resources(asst_cls, profile) is True

    def _download_file(self, url: str, target: Path) -> int:
        if url in VERSION_FEEDS and target.suffix == '.json':
            # Prefer the next independent endpoint to repeatedly waiting on the same one.
            return download(url, target, self._proxy_url(), attempts=1, timeout=5, github=self._github,
                            deadline=monotonic() + 10, limit=2 * 1024**2)
        if target.suffix == '.json':
            return download(url, target, self._proxy_url(), github=self._github)
        return download(url, target, self._proxy_url(), blocked=self._blocked, progress=self._progress)

    def _fetch_json(self, url: str) -> dict[str, Any]:
        target = self._cache_dir / f"fetch-{uuid4().hex}.json"
        try:
            self._download_file(url, target)
            data = json.loads(target.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        finally:
            target.unlink(missing_ok=True)

    def _need_scheduled_check(self, client_type: str) -> bool:
        offset = YJ_CLIENT_TIMEZONE.get(client_type, 8) - 4
        yj = datetime.fromtimestamp(datetime.now(timezone.utc).timestamp() + offset * 3600, timezone.utc)
        key = f"{yj:%Y-%m-%d-%H-%M}"
        if yj.minute == 0 and yj.hour in {0, 18} and key != self._last_yj_key:
            self._last_yj_key = key
            return True
        return False

    def _publish_result(self, result: dict[str, Any]) -> None:
        for key in ("core", "resource"):
            item = result.get(key, {})
            if item.get('ok') is False:
                self._events.publish(EventRecord.now(f'update.{key}.check_failed', item['message'], level='warning', detail=item))
            elif item.get("has_update"):
                self._events.publish(EventRecord.now(f"update.{key}.found", item.get("message", "发现更新"), detail=item))

    def _current_client_type(self) -> str:
        return self._runner.profile().adb.client_type if self._runner.profile() else DEFAULT_CLIENT_TYPE

    def _should_auto_update_resource(self, result: dict[str, Any]) -> bool:
        resource = result.get("resource", {})
        return (
            resource.get("has_update")
            and self._config.auto_install_update_package
            and self._config.update_source == "MirrorChyan"
            and bool(resource.get("url"))
        )

    def _proxy_url(self) -> str:
        configured = self._config.proxy.strip()
        proxy = configured or os.environ.get("MAA_UPDATE_PROXY", "").strip()
        if not proxy:
            return ""
        proxy_type = (self._config.proxy_type.strip() if configured else "") or "http"
        url = proxy if "://" in proxy else f"{proxy_type}://{proxy}"
        try:
            parsed = urlsplit(url)
            if (parsed.scheme in {"http", "https", "socks5"} and parsed.hostname
                    and parsed.port != 0 and not parsed.netloc.endswith(":")
                    and parsed.path in {"", "/"} and not parsed.query and not parsed.fragment
                    and "\\" not in url and url.isprintable() and not any(c.isspace() for c in url)):
                return url
        except ValueError:
            pass
        raise ValueError("更新代理地址无效，请检查协议、主机和端口。")


def _project(item: dict) -> dict:
    # Keep signed package URLs, release bodies and upstream credentials out of
    # the API, event stream, diagnostic log and persisted history.
    return {k: item[k] for k in ('ok', 'current', 'current_version', 'latest', 'has_update', 'source',
                                  'requires_cdk', 'package_available', 'reason', 'message', 'stage', 'http_status', 'attempts') if k in item}


def _action_view(item: dict) -> dict:
    keys = ('accepted', 'existing', 'state', 'job_id', 'rollback', 'updater_started', 'restart_required',
            'restart_scheduled', 'downloaded', 'version', 'resource_time')
    view = {**_project(item), **{k: item[k] for k in keys if k in item}}
    if item.get('package'):
        view['downloaded'] = True
    for key in ('stage_activity', 'incremental_tasks'):
        if key in item:
            view[key] = {'ok': item[key].get('ok') is True}
    return view


def _public(result: dict) -> dict:
    return {k: _project(v) if k in ('core', 'resource') else
            _action_view(v) if k in ('core_action', 'resource_action') else v for k, v in result.items()}


def _late_conflict():
    return dict(ok=False, reason='conflict', stage='install', message='下载后检测到临近派发或计划状态不明，已取消安装。')


def _require_core_dir(runner: MaaRunnerService, project_root: Path) -> Path:
    core_dir = resolve_maa_root(adapter=runner.adapter, project_root=project_root)
    if not (core_dir / "resource").is_dir():
        raise RuntimeError(f"MAA_CORE_DIR 无效或缺少 resource 目录：{core_dir}")
    return core_dir


def _can_update_with_maa_cli(core_dir: Path) -> bool:
    if platform.system() == "Windows":
        return False
    maa_cli = core_dir / "maa"
    return maa_cli.is_file() and os.access(maa_cli, os.X_OK)


def _core_action_state(result: dict[str, Any]) -> str:
    if not result.get("ok"):
        return CORE_UPDATE_FAILED
    if result.get("restart_scheduled"):
        return CORE_UPDATE_RESTARTING
    return CORE_UPDATE_COMPLETED
