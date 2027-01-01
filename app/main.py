from __future__ import annotations

import json
import os
import threading
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, WebSocket
from fastapi.staticfiles import StaticFiles

from .access import AccessMiddleware
from .api import create_api_router, events_socket, peep_socket
from .default_profiles import build_default_profiles
from .events import EventBus
from .execution_ledger import ExecutionLedger
from .logs import MaaLogService
from .maa_adapter import _item_id_to_name_map, create_maa_adapter
from .models import Profile
from .notice_claims import NoticeClaims
from .notifications import NotificationService
from .progress_service import ProgressService
from .queue_preview import require_unattended_queue, roster_only
from .report_delivery import ReportDelivery
from .runner import MaaRunnerService
from .run_guard import RunGuard
from .run_safety import check_scheduled_profile
from .remote_control import RemoteControlService
from .scheduler import SchedulerConflict, SchedulerService
from .storage import ProfileStore
from .update_service import UpdateService
from .version import WEB_VERSION
from .web_lock import web_lease
from .web_preflight import BUDGET_MINUTES
from .web_self_update import WebSelfUpdate


PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROFILE_DIR = PROJECT_ROOT / "data" / "profiles"
WEB_DIR = PROJECT_ROOT / "web"
SCHEDULER_CONFIG = PROJECT_ROOT / "data" / "scheduler.json"
USERDATA_STATE_PATH = PROJECT_ROOT / "data" / "userdata_state.json"
NOTIFICATION_CONFIG = PROJECT_ROOT / "data" / "notifications.json"
RUNNER_CONFIG = PROJECT_ROOT / "data" / "runner_config.json"
UPDATE_CONFIG = PROJECT_ROOT / "data" / "update_config.json"
UPDATE_CACHE = PROJECT_ROOT / "data" / "update_cache"
CORE_UPDATE_RESTART_DELAY_SECONDS = 2.0


def _initial_task_timeout_minutes() -> int:
    try:
        data = json.loads(RUNNER_CONFIG.read_text(encoding="utf-8"))
    except (OSError, FileNotFoundError, json.JSONDecodeError):
        return 0
    return int(data.get("task_timeout_minutes", 0)) if isinstance(data, dict) else 0


def _schedule_process_restart() -> None:
    timer = threading.Timer(CORE_UPDATE_RESTART_DELAY_SECONDS, lambda: os._exit(75))
    timer.daemon = True
    timer.start()


# Acquire before loading the adapter or any writable state. Keep the handle
# for this process's lifetime, including shutdown and pending background I/O.
_instance_lease = web_lease(PROJECT_ROOT / "data", initialize=True)
event_bus = EventBus()
log_service = MaaLogService(event_bus)
profile_store = ProfileStore(PROFILE_DIR)
notification_service = NotificationService(NOTIFICATION_CONFIG, event_bus)
runner = MaaRunnerService(
    create_maa_adapter(PROJECT_ROOT, event_bus, log_service=log_service),
    event_bus,
    log_service,
    userdata_state_path=USERDATA_STATE_PATH,
    profile_store=profile_store,
    run_event_callback=notification_service.dispatch_run_event,
    task_timeout_minutes=_initial_task_timeout_minutes(),
    guard=RunGuard(PROJECT_ROOT / "data" / "run_guard.json"),
    ledger=ExecutionLedger(PROJECT_ROOT / "data" / "execution_ledger.json", event_bus,
                           tools_root=PROJECT_ROOT, item_names=_item_id_to_name_map),
)


def _scheduler_preflight(profile: Profile) -> bool:
    preview = runner.preview(profile)
    require_unattended_queue(profile, preview)
    return not roster_only(preview["rows"])


async def _scheduler_run_callback(profile: Profile, *, force_start: bool = False,
                                  before_claim: Callable[[], None] | None = None, schedule: dict | None = None):
    check_scheduled_profile(profile)
    return await runner.run(profile, force_start=force_start, before_claim=before_claim, schedule=schedule)


scheduler = SchedulerService(event_bus, SCHEDULER_CONFIG, run_callback=_scheduler_run_callback,
                             preflight=_scheduler_preflight, guard=runner.guard, profile_store=profile_store,
                             include_run_origin=True)
progress = ProgressService(runner.reports, runner.ledger)
report_delivery = ReportDelivery(notification_service, NoticeClaims(PROJECT_ROOT / 'data' / 'report_claims.json'),
                                 profile_store, runner, scheduler, progress, event_bus)
remote_service = RemoteControlService(PROJECT_ROOT / "data" / "remote_control.json", profile_store, runner, event_bus)


def _maintenance_window() -> dict:
    return scheduler.maintenance_window(datetime.now(), minutes=BUDGET_MINUTES)


update_service = UpdateService(UPDATE_CONFIG, UPDATE_CACHE, runner, event_bus, restart_callback=_schedule_process_restart,
                               window=_maintenance_window)


def _web_busy() -> bool:
    remote = remote_service.state
    return bool(remote['active_task'] or remote['queued'] or update_service.blocks_web_restart()
                or scheduler.blocks_web_restart(datetime.now()))


web_update = WebSelfUpdate(PROJECT_ROOT, runner, busy=_web_busy, core_checking=lambda: update_service.checking,
                           history=update_service.history, window=_maintenance_window)
app = FastAPI(title="MAA Web Control", version=WEB_VERSION)
app.add_middleware(AccessMiddleware)
app.include_router(create_api_router(
    profile_store,
    runner,
    event_bus,
    log_service,
    scheduler,
    project_root=PROJECT_ROOT,
    notifications=notification_service,
    update_service=update_service,
    web_update=web_update,
    remote=remote_service,
    progress=progress,
))


@app.on_event("startup")
async def on_startup() -> None:
    if not web_update.managed:
        start_services()


def start_services() -> None:
    # A managed worker registers these tasks after its HTTP probes. Its event
    # loop remains gated until the independent supervisor commits the switch.
    try:
        scheduler.check_readable()
    except SchedulerConflict:
        pass  # The scheduler already reported the damage; don't seed unknown bindings.
    else:
        if not remote_service.state["last_error"]:
            profile_store.ensure_defaults(build_default_profiles(), reserved=(
                remote_service.config.profile_name, *(slot.profile_name for slot in scheduler.config.slots),
            ))
    notification_service.start()
    progress.start()
    report_delivery.start()
    scheduler.start()
    update_service.start(skip_startup=web_update.managed and os.environ.pop('MAA_WEB_SKIP_CORE_STARTUP', '') == '1')
    remote_service.start()
    web_update.start()


@app.on_event("shutdown")
async def on_shutdown() -> None:
    await web_update.stop()
    await report_delivery.stop()
    await progress.stop()
    await remote_service.shutdown()
    await update_service.stop()
    await scheduler.stop()
    await runner.shutdown()
    await notification_service.shutdown()


@app.websocket("/api/events")
async def websocket_events(websocket: WebSocket) -> None:
    await events_socket(websocket, event_bus)


@app.websocket("/api/peep")
async def websocket_peep(websocket: WebSocket) -> None:
    await peep_socket(websocket, runner)


class NoCacheStaticFiles(StaticFiles):
    """前端是免构建的静态文件，浏览器的启发式缓存会让升级后仍加载旧的 CSS/JS。"""

    def file_response(self, *args, **kwargs):  # type: ignore[override]
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
        return response


app.mount("/", NoCacheStaticFiles(directory=WEB_DIR, html=True), name="web")
