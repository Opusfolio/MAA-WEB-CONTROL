from __future__ import annotations

import asyncio
import base64
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute

from .adb_connection import adb_executable, bridge_status, connection_target
from .backup import _document, backup_scope
from .capabilities import build_capabilities
from .copilot_files import CopilotFileError, save_upload
from .copilot_operbox import check_operbox_core, native_roster
from .copilot_rating import CopilotRatings
from .copilot_resolver import CopilotResolveError, extract_copilot_id, resolve as resolve_copilot, resolve_set
from .copilot_review import CopilotChanged, review_copilot
from .daily_overview import daily_overview
from .default_profiles import BUILTIN_TASK_ORDER, complete_profile_tasks
from .diagnostics import SupportPreviews, build_log_archive
from .events import EventBus
from .execution_ledger import profile_identity
from .fight_plan import FightPlanRequest, preview_fight_plan
from .fight_limits import LimitConflict, ReduceFight
from .fight_targets import valid_item
from .host_commands import validate_command
from .image_codec import encode_peep_frame
from .peep_rate import PeepRate
from .infrast_preview import preview_shifts
from .inventory import (
    activity_inventory_presets, inventory_context, inventory_definitions, inventory_paused, inventory_plan,
    review_chip_totals,
)
from .logs import MaaLogService
from .mapper import QueueTaskError, TaskMappingError, task_to_append_call
from .manual_queue import ManualQueueError, ManualSourceChanged, prepare_manual
from .manual_review import ManualPlanChanged, ManualReview
from .material_plan import inventory_scan_time, material_items, material_stock
from .stage_advice import stage_advice, stage_data
from .inference import inference_config_error, inference_devices, read_inference_config, save_inference_config
from .ocr_check import OcrRequest, OcrUnavailable, check_ocr
from .oper_avatars import AvatarPage, avatar_page
from .image_tools import pixel_paint, background_image
from .tool_tasks import tool_append_call
from .models import (
    AdbStatus,
    AdapterConfig,
    InferenceConfig,
    ImageToolRequest,
    RemoteControlConfig,
    AppendCall,
    CopilotJob,
    CopilotFetchRequest,
    CopilotRatingRequest,
    CopilotResolveRequest,
    CopilotResolveResponse,
    CopilotStartRequest,
    CopilotUploadRequest,
    NotificationConfig,
    NotificationTestRequest,
    ManualQueueRequest,
    ManualQueueRun,
    PostAction,
    Profile,
    ProfileImportCreate,
    ProfileImportRequest,
    RedroidStatus,
    BattleStopRequest,
    ReviewRequest,
    RunnerConfig,
    RunRequest,
    SchedulerConfig,
    SnapshotChange,
    TaskCopyApply,
    TaskCopyRequest,
    ToolRequest,
    UpdateConfig,
    UpdateRequest,
)
from .notifications import NotificationService
from .options import (CLIENT_TIMEZONE_OFFSETS, _load_stage_tips, build_ui_options, check_tool_game_versions,
                      reviewed_activity_game, selectable_supplies)
from .profile_import import ImportChanged, check_new_target, check_unbound, stage_import
from .profile_portable import PortableError, export_template
from .progress_service import ProgressService
from .queue_rules import game_day
from .recruit_calc import calculate_recruit
from .report_text import daily_text
from .resource_paths import normalize_client_type, resolve_maa_root
from .runner import MaaRunnerService
from .run_guard import ReviewRequired
from .run_safety import ConfirmationRequired, check_scheduled_profile
from .remote_control import RemoteControlService, remote_stage_preview
from .scheduler import SchedulerConflict, SchedulerService, profile_source
from .startup_policy import validate_switch_context
from .storage import CopyTargetChanged, ProfileConflict, ProfileStore, _replace_with_retry
from .task_copy import CopyError
from .mini_preferences import PreferenceConflict, validate_preference
from .tools_state import read_completed_roster, read_tools_state, save_mini_preference, save_yituliu, write_tools_state
from . import yituliu_queue
from .yituliu import SyncError, import_roster
from .update_service import UpdateService
from .web_releases import ReleaseBusy, ReleaseError, ReleaseLimited, ReleaseProxyError, WebReleaseChecks
from .web_self_update import WebConflict, WebSelfUpdate
from .maa_versions import get_maa_version_info, read_core_version


class PrivateValidationRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def safe_handler(request):
            try:
                return await handler(request)
            except RequestValidationError as exc:
                if self.path == "/api/logs/support":
                    raise HTTPException(400, "诊断预览请求格式无效。") from exc
                if self.path == "/api/fight/stage-preview":
                    raise HTTPException(400, "请检查关卡、次数、周计划和临期药设置。") from exc
                if self.path == "/api/profiles/{name}/infrast-preview":
                    raise HTTPException(status_code=400, detail="基建预览请求格式无效。") from exc
                if self.path == "/api/profiles/{name}/material-stock":
                    raise HTTPException(400, "请核对材料列表和配置来源。") from exc
                if self.path.startswith("/api/profiles/{name}/task-copy/"):
                    raise HTTPException(status_code=400, detail="请核对任务、插入位置和目标版本。") from exc
                if self.path == "/api/copilot/rating":
                    raise HTTPException(status_code=400, detail="请核对作业编号和评价，再重新解析。") from exc
                if self.path.startswith("/api/copilot/"):
                    raise HTTPException(status_code=400, detail="请检查作业来源、编队、技能和循环次数。") from exc
                if self.path.startswith("/api/profile-import/"):
                    raise HTTPException(status_code=400, detail="请检查导入字段、文件大小和预览版本。") from exc
                if self.path in {"/api/run", "/api/queue/preview", "/api/queue/manual/preview", "/api/queue/manual/run"}:
                    raise HTTPException(status_code=400, detail="队列校验请求无效，请检查配置字段。") from exc
                if self.path == "/api/notifications/preview":
                    raise HTTPException(400, "请检查日报预览的配置来源。") from exc
                if self.path not in {"/api/notifications", "/api/notifications/test", "/api/remote"}:
                    raise
                raise HTTPException(status_code=422, detail=[
                    {"loc": error["loc"], "type": error["type"], "msg": "配置字段无效"}
                    for error in exc.errors()
                ]) from exc
        return safe_handler


def create_api_router(
    store: ProfileStore,
    runner: MaaRunnerService,
    events: EventBus,
    log_service: MaaLogService | None = None,
    scheduler: SchedulerService | None = None,
    project_root: Path | None = None,
    notifications: NotificationService | None = None,
    update_service: UpdateService | None = None,
    remote: RemoteControlService | None = None,
    progress: ProgressService | None = None,
    web_update: WebSelfUpdate | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api", route_class=PrivateValidationRoute)
    logs = log_service or runner.log_service
    support = SupportPreviews()
    ratings = CopilotRatings()
    device_scan: asyncio.Task | None = None
    web_checks = WebReleaseChecks() if web_update is None else None
    if scheduler is not None:
        runner.set_post_action(scheduler.config.post_action)

    # ── Status & Profiles ──────────────────────────────────────────

    @router.get("/status")
    async def get_status(response: Response):
        response.headers["Cache-Control"] = "no-store"
        return runner.status()

    @router.post("/runner/review")
    async def acknowledge_run_review(request: ReviewRequest, response: Response):
        response.headers["Cache-Control"] = "no-store"
        try:
            return runner.acknowledge_review(request.id)
        except ReviewRequired as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.get("/profiles")
    async def list_profiles(response: Response):
        response.headers["Cache-Control"] = "no-store"
        return await asyncio.to_thread(store.catalog)

    @router.post("/profiles/{name}/template")
    async def profile_template(name: str, response: Response, if_match: str | None = Header(default=None)):
        response.headers["Cache-Control"] = "no-store"
        try:
            if not if_match:
                raise ProfileConflict()
            profile = store.load(name, expected=if_match)
            if profile.name != name:
                raise ProfileConflict()
            return export_template(profile.model_dump(mode="json"))
        except ProfileConflict as exc:
            raise HTTPException(status_code=412, detail=str(exc)) from exc
        except PortableError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except (ValueError, TypeError, OSError, RecursionError) as exc:
            raise HTTPException(status_code=400, detail="无法从此配置生成可共享的任务模板。") from exc

    def check_profile_binding(name: str, *, creating: bool = True):
        references = []
        if scheduler is not None:
            scheduler.check_readable()
            references = [slot.profile_name for slot in scheduler.config.slots]
        remote_name = remote.config.profile_name if remote is not None else ""
        if creating:
            check_new_target(name, existing=store.list_names(), scheduled=references, remote=remote_name)
        else:
            check_unbound(name, scheduled=references, remote=remote_name)

    def import_profile(request: ProfileImportRequest, response: Response):
        response.headers["Cache-Control"] = "no-store"
        try:
            # No await between the final schedule check and create-only write.
            check_profile_binding(request.name)
            plan = stage_import(request.document, request.name, request.display_name, builtins=BUILTIN_TASK_ORDER)
            saved = complete_profile_tasks(Profile.model_validate(plan.profile))
            if (len(saved.tasks) != len(plan.summary["rows"]) or any(task.enabled for task in saved.tasks)
                    or saved.name != request.name or saved.display_name != plan.summary["display_name"]):
                raise ValueError("invalid template result")
            if not isinstance(request, ProfileImportCreate):
                return plan.summary
            plan.verify(request.plan_id)
            if runner.is_running():
                raise ImportChanged("任务运行中，请稍后再导入。")
            revision = store.save_versioned(saved, expected=None)
            response.headers["ETag"] = revision
            response.headers["X-Profile-ETag"] = revision
            response.headers["X-Profile-ETag"] = revision
            return {"name": saved.name, "display_name": saved.display_name}
        except ProfileConflict as exc:
            raise HTTPException(status_code=412, detail=str(exc)) from exc
        except (SchedulerConflict, ImportChanged) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except PortableError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except OSError as exc:
            raise HTTPException(status_code=503, detail="配置存储不可用，请先核对配置列表。") from exc
        except (ValueError, TypeError, KeyError, RecursionError, OverflowError) as exc:
            raise HTTPException(status_code=400, detail="请检查配置 ID、显示名和文件格式。") from exc

    @router.post("/profile-import/preview")
    async def preview_profile_import(request: ProfileImportRequest, response: Response):
        return import_profile(request, response)

    @router.post("/profile-import/create")
    async def create_profile_import(request: ProfileImportCreate, response: Response,
                                    if_none_match: str | None = Header(default=None),
                                    if_match: str | None = Header(default=None)):
        if if_none_match != "*" or if_match is not None:
            raise HTTPException(status_code=412, detail="仅允许使用 If-None-Match: * 创建新配置。")
        return import_profile(request, response)

    def task_copy(name: str, request: TaskCopyRequest, response: Response, if_match: str | None):
        response.headers["Cache-Control"] = "no-store"
        if not if_match:
            raise HTTPException(status_code=412, detail="请提供来源配置的当前版本。")
        try:
            if isinstance(request, TaskCopyApply):
                if runner.is_running():
                    raise HTTPException(status_code=409, detail="任务运行中，请结束后重新核对。")
                return store.copy_task(name, request.target, request.task_id, source_etag=if_match,
                                       target_etag=request.target_etag, position=request.position)
            return store.copy_task(name, request.target, request.task_id, source_etag=if_match)
        except ProfileConflict as exc:
            raise HTTPException(status_code=412, detail=str(exc)) from exc
        except CopyTargetChanged as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except CopyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except (ValueError, TypeError, RecursionError, OverflowError) as exc:
            raise HTTPException(status_code=400, detail="请检查来源和目标配置的文件格式。") from exc
        except OSError as exc:
            raise HTTPException(status_code=500, detail="操作失败，请检查目标配置，不要重复提交。") from exc

    @router.post("/profiles/{name}/task-copy/preview")
    async def preview_task_copy(name: str, request: TaskCopyRequest, response: Response,
                                if_match: str | None = Header(default=None)):
        return task_copy(name, request, response, if_match)

    @router.post("/profiles/{name}/task-copy/apply")
    async def apply_task_copy(name: str, request: TaskCopyApply, response: Response,
                              if_match: str | None = Header(default=None)):
        return task_copy(name, request, response, if_match)

    @router.get("/inference")
    async def get_inference():
        if project_root is None:
            raise HTTPException(status_code=501, detail="Project root not configured")
        config = read_inference_config(project_root)
        configured = getattr(runner.adapter, "inference_config", InferenceConfig())
        prepared = getattr(runner.adapter, "_inference_prepared", False)
        return {"config": config, "active": configured if prepared else None,
                "static_options_accepted": prepared and configured.backend != "default",
                "resources_loaded": getattr(runner.adapter, "resources_loaded", False),
                "actual_backend": "unknown", "restart_required": config != configured,
                "error": inference_config_error(project_root)}

    @router.post("/inference/devices")
    async def list_inference_devices():
        nonlocal device_scan
        if device_scan is None or device_scan.done():
            device_scan = asyncio.create_task(asyncio.to_thread(inference_devices))
        return await asyncio.shield(device_scan)

    @router.post("/inference/ocr")
    async def run_ocr_check(config: OcrRequest):
        core = getattr(runner.adapter, "_core_dir", None)
        if not core:
            raise HTTPException(status_code=409, detail="请先启用 Linux 官方核心，再运行 OCR 自检。")
        if scheduler and scheduler.maintenance_window(datetime.now(), minutes=2)["blocked"]:
            raise HTTPException(status_code=409, detail="定时任务即将开始或定时状态待核，请稍后再试。")
        if not runner.begin_maintenance():
            raise HTTPException(status_code=409, detail="当前有任务、维护或待核记录，请稍后再试。")

        async def probe():
            try:
                return await asyncio.to_thread(check_ocr, Path(core), config)
            except OcrUnavailable as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            finally:
                runner.end_maintenance()

        # A disconnected browser must not release the core while the child is reading it.
        return await asyncio.shield(probe())

    @router.put("/inference")
    async def put_inference(config: InferenceConfig):
        if project_root is None:
            raise HTTPException(status_code=501, detail="Project root not configured")
        try:
            save_inference_config(project_root, config)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "config": config, "restart_required": True}

    @router.get("/remote")
    async def get_remote(response: Response):
        response.headers["Cache-Control"] = "no-store"
        if remote is None:
            raise HTTPException(status_code=501, detail="远控服务未启用")
        return {"config": remote.public_config(), "state": remote.public_state()}

    @router.get("/remote/stage-preview")
    async def preview_remote_stage(profile_name: str, response: Response):
        response.headers["Cache-Control"] = "no-store"
        if remote is None:
            raise HTTPException(status_code=501, detail="远控服务未启用")
        try:
            profile = store.load(profile_name)
        except (ValueError, OSError, RecursionError) as exc:
            raise HTTPException(status_code=400, detail="无法读取所选配置。") from exc
        try:
            return remote_stage_preview(profile)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.put("/remote")
    async def put_remote(config: RemoteControlConfig):
        if remote is None:
            raise HTTPException(status_code=501, detail="远控服务未启用")
        try:
            remote.update_config(config)
            return {"config": remote.public_config(), "state": remote.public_state()}
        except (ValueError, FileNotFoundError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/profiles/{name}/infrast-preview")
    async def infrast_preview(name: str, request: dict[str, Any], response: Response,
                              if_match: str | None = Header(default=None)):
        response.headers["Cache-Control"] = "no-store"
        try:
            if not if_match:
                raise ProfileConflict()
            profile = store.load(name, expected=if_match)
            if profile.name != name:
                raise ProfileConflict()
            state = runner.ledger.planning_state(profile) if runner.ledger else {}
            available = bool(runner.ledger and runner.ledger.available)
        except ProfileConflict as exc:
            raise HTTPException(status_code=412, detail=str(exc)) from exc
        except (ValueError, AttributeError, TypeError, OSError) as exc:
            raise HTTPException(status_code=400, detail="无法核对基建配置或执行记录。") from exc
        try:
            source = resolve_maa_root(adapter=runner.adapter, project_root=project_root)
            return await asyncio.to_thread(preview_shifts, profile, request, source, state,
                                           datetime.now(timezone.utc), available=available)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except (TypeError, OSError, RecursionError, OverflowError) as exc:
            raise HTTPException(status_code=400, detail="无法读取排班，请检查文件内容与时间。") from exc

    @router.post("/profiles/{name}/inventory-preview")
    async def preview_inventory(name: str, request: dict[str, Any], response: Response,
                                if_match: str | None = Header(default=None)):
        response.headers["Cache-Control"] = "no-store"
        try:
            if not if_match:
                raise ProfileConflict()
            profile = store.load(name, expected=if_match)
            if profile.name != name:
                raise ProfileConflict()
            if set(request) != {"task_id"} or not isinstance(request["task_id"], str) or not request["task_id"].strip():
                raise HTTPException(400, "请指定已保存的库存保持任务。")
            matches = [t for t in profile.tasks if t.id == request["task_id"]]
            if len(matches) != 1 or matches[0].type != "DepotMaintain":
                raise HTTPException(400, "未找到唯一的库存保持任务。")
            # Evaluate the saved row even if not checked in the daily queue.
            call = task_to_append_call(matches[0].model_copy(update={"enabled": True}))
            if not call:
                raise HTTPException(400, "该库存保持任务的内部开关已关闭。")
            if runner.is_running():
                raise HTTPException(409, "运行中库存可能变化，请待本轮结束再试算。")
            epoch = runner.guard.start_token
            source = resolve_maa_root(adapter=runner.adapter, project_root=project_root)
            context = await asyncio.to_thread(inventory_context, source, profile.adb.client_type)
            counts, scanned = runner.ledger.confirmed_inventory(profile) if runner.ledger else (None, None)
            rows = await asyncio.to_thread(inventory_plan, call.params, counts, context)
            store.load(name, expected=if_match)  # resource reads can outlive an edit
            if runner.is_running() or runner.guard.start_token != epoch:
                raise HTTPException(409, "运行状态已变化，请重新试算。")
            return dict(trusted=counts is not None, scanned_at=scanned, rows=rows,
                        activity_expiry=context.get("activity_expiry"),
                        update_depot=call.params["update_depot"], paused=inventory_paused(call.params, context))
        except ProfileConflict as exc:
            raise HTTPException(412, str(exc)) from exc
        except TaskMappingError as exc:
            raise HTTPException(400, str(exc)) from exc
        except (ValueError, TypeError, OSError, RecursionError, OverflowError) as exc:
            raise HTTPException(400, "无法核对库存目标或识别来源。") from exc

    @router.post("/fight/stage-preview")
    def fight_stage_preview(request: FightPlanRequest, response: Response):
        response.headers["Cache-Control"] = "no-store"
        try:
            source = resolve_maa_root(adapter=runner.adapter, project_root=project_root)
            return preview_fight_plan(request, source)
        except (ValueError, OSError) as exc:
            raise HTTPException(400, "无法预览选关，请核对区服、关卡、次数、周计划和临期药设置。") from exc

    @router.get("/profiles/{name}/fight-stock/{item_id}")
    async def fight_stock(name: str, item_id: str, response: Response, if_match: str | None = Header(default=None)):
        response.headers["Cache-Control"] = "no-store"
        if not valid_item(item_id):
            raise HTTPException(status_code=400, detail="请选择可作为掉落目标的材料。")
        try:
            if not if_match:
                raise ProfileConflict()
            profile = store.load(name, expected=if_match)
            if profile.name != name:
                raise ProfileConflict()
            reading = runner.ledger.stock_reading(profile, item_id) if runner.ledger else None
        except ProfileConflict as exc:
            raise HTTPException(status_code=412, detail=str(exc)) from exc
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=400, detail="无法核对库存来源。") from exc
        return {"item_id": item_id, "count": reading.count if reading else None,
                "scanned": reading.scanned if reading else None}

    @router.get("/profiles/{name}/stage-tips")
    async def stage_stock_tips(name: str, response: Response, if_match: str | None = Header(default=None)):
        """Render a fresh calendar with a single profile-scoped, confirmed stock snapshot."""
        response.headers["Cache-Control"] = "no-store"
        if not if_match:
            raise HTTPException(412, "请先载入当前配置版本。")
        try:
            profile = store.load(name, expected=if_match)
            if profile.name != name:
                raise ProfileConflict()
            generation = runner.guard.start_token
            if runner.is_running() or generation is None:
                raise HTTPException(409, "执行中或待复核，暂不能核对库存。")
            client = normalize_client_type(profile.adb.client_type)
            root = resolve_maa_root(adapter=runner.adapter, project_root=project_root)
            counts, scanned = runner.ledger.confirmed_inventory(profile) if runner.ledger else (None, None)
            now = datetime.now(timezone.utc)
            stamp = inventory_scan_time(counts, scanned, now)
            version = read_core_version(runner.adapter, load_if_missing=False)
            tips = await asyncio.to_thread(_load_stage_tips, root, client, now_utc=now, core_version=version,
                                           stock=counts if stamp else None)
            store.load(name, expected=if_match)
            if runner.is_running() or runner.guard.start_token != generation:
                raise HTTPException(409, "运行状态已变化，请重新核对。")
            return {"client_type": client, "as_of": now.isoformat(), "scanned_at": stamp, "lines": tips["lines"]}
        except ProfileConflict as exc:
            raise HTTPException(412, "配置版本已变化，请重新载入。") from exc
        except FileNotFoundError as exc:
            raise HTTPException(404, "找不到配置。") from exc
        except (OSError, TypeError, ValueError, RecursionError, OverflowError) as exc:
            raise HTTPException(400, "无法核对关卡或库存。") from exc

    @router.post("/profiles/{name}/material-stock")
    async def read_material_stock(name: str, request: dict[str, Any], response: Response,
                                  if_match: str | None = Header(default=None), stages: bool = False):
        """Read a single scoped ledger snapshot, not a series of per-item reads."""
        response.headers["Cache-Control"] = "no-store"
        if not if_match:
            raise HTTPException(412, "请先载入当前配置版本。")
        try:
            items = material_items(request)
            profile = store.load(name, expected=if_match)
            identity = profile_identity(profile)
            if profile.name != name or identity != request['identity']:
                raise HTTPException(409, "配置来源已变化，请重新载入。")
            generation = runner.guard.start_token
            if runner.is_running() or generation is None:
                raise HTTPException(409, "执行中或待复核，暂不能核对库存。")
            calendar = None
            if stages:
                root = resolve_maa_root(adapter=runner.adapter, project_root=project_root)
                try:
                    version = read_core_version(runner.adapter, load_if_missing=False)
                    supplies = await asyncio.to_thread(selectable_supplies, root, version)
                    calendar = await asyncio.to_thread(stage_data, root, profile.adb.client_type)
                except (OSError, ValueError, TypeError, RecursionError, OverflowError):
                    pass  # Optional guidance must not replace a valid stock reading.
                store.load(name, expected=if_match)
                if runner.is_running() or runner.guard.start_token != generation:
                    raise HTTPException(409, "运行状态已变化，请重新核对。")
            # No await between the final ownership check and both projections.
            now = datetime.now(timezone.utc)
            counts, scanned = runner.ledger.confirmed_inventory(profile) if runner.ledger else (None, None)
            result = material_stock(identity, items, counts, scanned, now)
            if calendar is not None:
                receipts = runner.ledger.daily_receipts(identity) if runner.ledger else None
                result['advice'] = stage_advice(profile.adb.client_type, now, items, calendar,
                                                runner.reports.retained(identity), receipts,
                                                supplies=supplies, core_version=version)
            return result
        except ProfileConflict as exc:
            raise HTTPException(412, "配置版本已变化，请重新载入。") from exc
        except FileNotFoundError as exc:
            raise HTTPException(404, "找不到配置。") from exc
        except (OSError, ValueError, TypeError, KeyError, RecursionError, OverflowError) as exc:
            raise HTTPException(400, "请核对材料列表和配置来源。") from exc

    @router.get("/execution/daily")
    async def daily_execution(profile_name: str, response: Response, identity: str = "",
                              previous: bool = False, if_match: str | None = Header(default=None)):
        response.headers["Cache-Control"] = "no-store"
        if not if_match:
            raise HTTPException(412, "请先载入当前配置版本。")
        try:
            profile, _ = store.load_versioned(profile_name, expected=if_match)
            if profile.name != profile_name or identity != profile_identity(profile):
                raise HTTPException(409, "配置来源已变化，请重新载入。")
            return daily_overview(profile, runner, scheduler, datetime.now(timezone.utc), previous=previous)
        except ProfileConflict as exc:
            raise HTTPException(412, "配置版本已变化，请重新载入。") from exc
        except FileNotFoundError as exc:
            raise HTTPException(404, "找不到配置。") from exc
        except (OSError, ValueError, TypeError, KeyError, RecursionError, OverflowError) as exc:
            raise HTTPException(400, "无法核对游戏日或当日记录。") from exc

    @router.get("/execution/latest")
    async def latest_execution(profile_name: str, response: Response, identity: str = "",
                               if_match: str | None = Header(default=None)):
        """No adapter, roster, inventory, logs or scheduler access, even while busy."""
        response.headers["Cache-Control"] = "no-store"
        if not if_match:
            raise HTTPException(412, "请先载入当前配置版本。")
        if not runner.reports.available:
            raise HTTPException(501, "逐轮战报未启用或不可用。")
        try:
            profile, _ = store.load_versioned(profile_name, expected=if_match)
            if profile.name != profile_name or identity != profile_identity(profile):
                raise HTTPException(409, "配置来源已变化，请重新载入。")
            # No await between checking ownership and taking both in-memory projections.
            run = runner.reports.latest(identity)
            receipts = None
            if run and not run['simulated'] and runner.ledger:
                receipts = runner.ledger.run_summary(identity, run['id'])
            now = datetime.now(timezone.utc)
            limit = runner.fight_limit_view(identity, run["id"]) if run and run["status"] == "running" else None
            positions = runner.reports.task_positions(identity, run["id"], profile.tasks) if run else []
            return {'identity': identity, 'as_of': now.isoformat(), 'run': run, 'receipts': receipts,
                    **({'task_positions': positions} if positions else {}),
                    **({'fight_limit': limit} if limit else {}),
                    'watch': progress.hint(identity, now, run, receipts) if progress else None}
        except ProfileConflict as exc:
            raise HTTPException(412, "配置版本已变化，请重新载入。") from exc
        except FileNotFoundError as exc:
            raise HTTPException(404, "找不到配置。") from exc
        except (OSError, ValueError, TypeError, KeyError, RecursionError) as exc:
            raise HTTPException(400, "无法核对此轮记录。") from exc

    @router.post("/execution/reduce-fight")
    async def reduce_fight(request: ReduceFight, profile_name: str, if_match: str | None = Header(default=None),
                           x_maa_tools_identity: str = Header(default="")):
        if not if_match or not profile_name:
            raise HTTPException(412, "请先载入当前配置版本。")
        identity = tools_identity(profile_name, if_match)
        if not identity or identity != x_maa_tools_identity or runner.status().current_profile != profile_name:
            raise HTTPException(409, "运行配置已变化，请重新核对。")
        try:
            await runner.reduce_fight(identity, request)
        except LimitConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"accepted": True}

    @router.get("/execution/state")
    async def get_execution_state(profile_name: str, response: Response, identity: str = "",
                                  if_match: str | None = Header(default=None)):
        response.headers["Cache-Control"] = "no-store"
        if runner.ledger is None and not runner.reports.available:
            raise HTTPException(status_code=501, detail="执行记录未启用")
        try:
            profile, revision = store.load_versioned(profile_name, expected=if_match)
            current = profile_identity(profile)
            if profile.name != profile_name or (identity and identity != current):
                raise HTTPException(status_code=409, detail="配置已变化，重新载入后再读取执行记录。")
            try:
                roster = await asyncio.to_thread(read_completed_roster, project_root, current)
            except (OSError, ValueError, TypeError, RecursionError, OverflowError):
                roster = None  # A damaged tool file must not hide the execution history.
            definitions = {}
            if runner.ledger and any(task.type == "DepotMaintain" and task.params.get("count_dual_chips") is True
                                     for task in profile.tasks):
                try:
                    source = resolve_maa_root(adapter=runner.adapter, project_root=project_root)
                    definitions = await asyncio.to_thread(inventory_definitions, source)
                except (OSError, ValueError, TypeError, RecursionError, OverflowError):
                    pass  # Missing resources must not block unrelated history.
            store.load(profile_name, expected=revision)
            result = runner.ledger.snapshot(profile) if runner.ledger else {}
            result.pop("chip_totals", None)
            if definitions:
                result["chip_totals"] = review_chip_totals(result.get("inventory"), definitions)
            return {**result, "identity": current, "operbox": roster, "ledger_available": bool(runner.ledger and runner.ledger.available),
                    **runner.reports.snapshot(current),
                    "game_utc_offset": CLIENT_TIMEZONE_OFFSETS.get(normalize_client_type(profile.adb.client_type)),
                    "game_day": game_day(profile.adb.client_type, datetime.now(timezone.utc)).isoformat()}
        except ProfileConflict as exc:
            raise HTTPException(412, "配置版本已变化，请重新载入并核对记录。") from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="找不到配置。") from exc
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            raise HTTPException(status_code=400, detail="执行记录来源无效，请先核对配置。") from exc

    @router.get("/backup/scope")
    async def get_backup_scope(response: Response):
        response.headers["Cache-Control"] = "no-store"
        if project_root is None:
            raise HTTPException(501, "服务未提供备份范围。")
        try:
            return await asyncio.to_thread(backup_scope, project_root / "data")
        except (ValueError, OSError, OverflowError):
            raise HTTPException(409, "无法安全核对备份范围，请停服后检查目录和文件。") from None

    @router.get("/logs/support")
    async def get_support_preview(response: Response):
        response.headers["Cache-Control"] = "no-store"
        # Do not materialize card payloads, raw callbacks, screenshots or paths.
        return support.issue(logs.card_count, [{"type": e.type, "level": e.level} for e in events.recent(300)])

    def zip_download(data: bytes, filename: str) -> Response:
        return Response(data, media_type="application/zip", headers={
            "Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff"})

    @router.post("/logs/support")
    async def export_support_preview(request: dict):
        key = request.get("preview_id")
        if request.keys() != {"preview_id"} or not isinstance(key, str) or len(key) != 32:
            raise HTTPException(400, "请先核对诊断预览。")
        payload = support.download(key)
        if payload is None:
            raise HTTPException(409, "诊断预览已失效，请重新获取。")
        return zip_download(payload, "maa-support.zip")

    @router.get("/logs/archive")
    async def get_log_archive():
        core_dir = getattr(runner.adapter, "_user_dir", None) or getattr(runner.adapter, "_core_dir", None)
        payload = await asyncio.to_thread(
            build_log_archive, logs.cards(),
            [event.model_dump(mode="json") for event in events.recent(300)],
            Path(core_dir) if core_dir else None,
        )
        return zip_download(payload, "maa-logs.zip")

    @router.get("/options")
    async def get_options():
        return await asyncio.to_thread(
            build_ui_options,
            adapter=runner.adapter,
            project_root=project_root,
        )

    @router.get("/options/inventory-activities")
    async def get_inventory_activities(response: Response, client_type: str = "Official"):
        response.headers["Cache-Control"] = "no-store"
        root = resolve_maa_root(adapter=runner.adapter, project_root=project_root)
        try:
            version = read_core_version(runner.adapter, load_if_missing=False)
            return await asyncio.to_thread(activity_inventory_presets, root, client_type, core_version=version)
        except ValueError as exc:
            raise HTTPException(400, "请核对当前区服及活动资源。") from exc

    @router.get("/capabilities")
    async def get_capabilities():
        return build_capabilities()

    @router.get("/version")
    async def get_version(client_type: str = "Official"):
        if update_service is not None:
            return await asyncio.to_thread(update_service.version_info, client_type)
        return await asyncio.to_thread(
            get_maa_version_info,
            runner,
            project_root=project_root,
            client_type=client_type,
        )

    @router.get("/adapter")
    async def get_adapter_config():
        active_type = "official" if hasattr(runner.adapter, "_core_dir") else "dry-run"
        saved: dict[str, Any] = {}
        if project_root is not None:
            config_file = project_root / "data" / "adapter.json"
            if config_file.exists():
                try:
                    saved = json.loads(config_file.read_text(encoding="utf-8"))
                except Exception:
                    pass
        return {
            "active_type": active_type,
            "adapter": saved.get("adapter", ""),
            "core_dir": saved.get("core_dir", ""),
        }

    @router.put("/adapter")
    async def update_adapter_config(config: AdapterConfig):
        if project_root is None:
            raise HTTPException(status_code=501, detail="Project root not configured")
        if runner.guard.blocked:
            raise HTTPException(status_code=409, detail="上次执行结果待复核，未切换适配器。")
        if runner.is_running():
            raise HTTPException(status_code=409, detail="正在执行任务或维护核心，未改动适配器配置。")
        if config.adapter in {"official", "real"} and not config.core_dir.strip():
            raise HTTPException(status_code=400, detail="MAA_CORE_DIR 不能为空（adapter 为 official 时必须填写）")
        config_file = project_root / "data" / "adapter.json"
        config_file.parent.mkdir(parents=True, exist_ok=True)
        config_file.write_text(
            json.dumps({"adapter": config.adapter, "core_dir": config.core_dir}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        from .maa_adapter import create_maa_adapter as _create_adapter
        try:
            new_adapter = _create_adapter(
                project_root,
                runner.events,
                env={"MAA_ADAPTER": config.adapter, "MAA_CORE_DIR": config.core_dir},
                log_service=runner.log_service,
            )
            runner.set_adapter(new_adapter)
            active = "official" if config.adapter in {"official", "real"} else "dry-run"
            return {"ok": True, "active_type": active, "hot_swapped": True}
        except RuntimeError as exc:
            return {"ok": True, "active_type": "pending", "hot_swapped": False, "note": str(exc)}

    @router.get("/profiles/{name}")
    async def get_profile(name: str, response: Response):
        try:
            profile, revision = store.load_versioned(name)
            response.headers["X-MAA-ADB-Bridge"] = bridge_status(profile.adb)
            response.headers["Cache-Control"] = "no-store"
            response.headers["ETag"] = revision
            return complete_profile_tasks(profile)
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.put("/profiles/{name}")
    async def put_profile(name: str, profile: Profile, response: Response,
                          if_match: str | None = Header(default=None),
                          if_none_match: str | None = Header(default=None)):
        if if_none_match is not None and (if_none_match != "*" or if_match is not None):
            raise HTTPException(status_code=400, detail="请只指定一种配置版本条件。")
        try:
            if if_match is None:
                check_profile_binding(name)
            saved = complete_profile_tasks(profile.model_copy(update={"name": name}))
            revision = store.save_versioned(saved, expected=if_match)
            response.headers["X-MAA-ADB-Bridge"] = bridge_status(saved.adb)
            response.headers["ETag"] = revision
            response.headers["X-Profile-ETag"] = revision
            response.headers["Cache-Control"] = "no-store"
            return saved
        except ProfileConflict as exc:
            raise HTTPException(status_code=412, detail=str(exc)) from exc
        except (SchedulerConflict, ImportChanged) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.delete("/profiles/{name}")
    async def delete_profile(name: str, if_match: str | None = Header(default=None)):
        try:
            if not if_match:
                raise ProfileConflict()
            check_profile_binding(name, creating=False)
            store.delete_versioned(name, expected=if_match)
            return {"ok": True}
        except ProfileConflict as exc:
            raise HTTPException(status_code=412, detail=str(exc)) from exc
        except (SchedulerConflict, ImportChanged) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="配置不存在。") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # ── Run & Stop ─────────────────────────────────────────────────

    def queue_task_problem(position: int, detail: str) -> JSONResponse:
        return JSONResponse({"detail": detail, "task_position": position},
                            status_code=400, headers={"Cache-Control": "no-store"})

    @router.post("/queue/preview")
    async def preview_queue(request: RunRequest, response: Response):
        response.headers["Cache-Control"] = "no-store"
        if (request.profile is None) == (request.profile_name is None):
            raise HTTPException(status_code=400, detail="请选择一份配置或提交一份队列草稿，不能同时指定。")
        try:
            profile, context = _resolve_run_profile(request, store)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="指定配置不存在。") from exc
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=400, detail="无法读取指定配置，请检查名称和配置内容。") from exc
        try:
            validate_switch_context(profile, context)
            return runner.preview(profile, context_profile=context)
        except QueueTaskError as exc:
            return queue_task_problem(exc.position, str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except (TypeError, AttributeError, KeyError, OverflowError, OSError) as exc:
            raise HTTPException(status_code=400, detail="无法校验队列，请检查任务参数、资源及执行记录。") from exc

    async def manual_queue(request: ManualQueueRequest, if_match: str | None,
                           token: str | None = None, confirmation: str = ""):
        try:
            if not if_match:
                raise ProfileConflict()
            execute = isinstance(request, ManualQueueRun)
            if execute:
                if not token:
                    raise HTTPException(status_code=409, detail="请先刷新运行状态并重新校验。")
                runner.guard.check_start(token)
            saved = complete_profile_tasks(store.load(request.profile.name, expected=if_match))
            inputs = request.model_dump(mode="json", exclude={"plan_id"})
            effective, changes = prepare_manual(inputs["profile"], saved.model_dump(mode="json"),
                                                request.scope, request.anchor, request.overrides)
            if request.post_action == "none":
                changes.append("仅本次禁用全局后置动作。")
            profile = Profile.model_validate(effective)
            review = ManualReview(if_match, inputs, changes, request.plan_id if execute else None)
            if not execute:
                try:
                    return runner.preview(profile, manual=review)
                except QueueTaskError as exc:
                    return queue_task_problem(exc.position, "请检查该项参数、倍率和本次临时调整，再重新校验。")
            return await runner.run(profile, manual=review, confirmation=confirmation)
        except ProfileConflict as exc:
            raise HTTPException(status_code=412, detail=str(exc)) from exc
        except (ManualPlanChanged, ManualSourceChanged, ReviewRequired) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ConfirmationRequired as exc:
            raise _confirmation_response(exc) from exc
        except ManualQueueError as exc:
            if not execute and exc.position is not None:
                return queue_task_problem(exc.position, str(exc))
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail="执行器不可用，请核对状态。") from exc
        except (ValueError, TypeError, OSError, KeyError, AttributeError, OverflowError) as exc:
            raise HTTPException(status_code=400, detail="请检查任务、倍率、连接与资源设置，再重新校验。") from exc

    @router.post("/queue/manual/preview")
    async def preview_manual_queue(request: ManualQueueRequest, response: Response,
                                   if_match: str | None = Header(default=None)):
        response.headers["Cache-Control"] = "no-store"
        return await manual_queue(request, if_match)

    @router.post("/queue/manual/run")
    async def start_manual_queue(request: ManualQueueRun, response: Response,
                                 if_match: str | None = Header(default=None),
                                 x_maa_start_token: str | None = Header(default=None),
                                 x_maa_confirmation: str = Header(default="")):
        response.headers["Cache-Control"] = "no-store"
        return await manual_queue(request, if_match, x_maa_start_token, x_maa_confirmation)

    @router.post("/profiles/{name}/run")
    async def run_profile(name: str, x_maa_confirmation: str = Header(default=""),
                          x_maa_start_token: str | None = Header(default=None),
                          if_match: str | None = Header(default=None)):
        try:
            runner.guard.check_start(x_maa_start_token)
            profile = store.load(name, expected=if_match)
            return await runner.run(profile, confirmation=x_maa_confirmation)
        except ProfileConflict as exc:
            raise HTTPException(status_code=412, detail=str(exc)) from exc
        except ConfirmationRequired as exc:
            raise _confirmation_response(exc) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/run")
    async def run_request(request: RunRequest, x_maa_confirmation: str = Header(default=""),
                          x_maa_start_token: str | None = Header(default=None),
                          if_match: str | None = Header(default=None)):
        try:
            runner.guard.check_start(x_maa_start_token)
            profile, context = _resolve_run_profile(request, store, expected=if_match)
            validate_switch_context(profile, context)
            if any(task.type == "StartUp" for task in profile.tasks) or profile.adb != context.adb:
                context = profile
            return await runner.run(profile, context_profile=context, confirmation=x_maa_confirmation)
        except ProfileConflict as exc:
            raise HTTPException(status_code=412, detail=str(exc)) from exc
        except ConfirmationRequired as exc:
            raise _confirmation_response(exc) from exc
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/stop-after-battle")
    async def stop_after_battle(request: BattleStopRequest):
        try:
            return runner.stop_after_battle(request)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/stop")
    async def stop_runner():
        try:
            return await runner.stop()
        except ReviewRequired as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    # ── Logs ───────────────────────────────────────────────────────

    @router.get("/logs/recent")
    async def recent_logs(limit: int = 100):
        return {"events": events.recent(limit)}

    @router.get("/logs/cards")
    async def log_cards(run_id: str = "current"):
        return {"run_id": run_id or "current", "cards": logs.cards(run_id)}

    @router.post("/logs/clear")
    async def clear_logs():
        logs.clear()
        return {"ok": True}

    @router.get("/logs/thumbnails/{thumbnail_id}")
    async def log_thumbnail(thumbnail_id: str):
        return logs.thumbnail_response(thumbnail_id)

    @router.get("/logs/thumbnails/{thumbnail_id}/original")
    async def log_thumbnail_original(thumbnail_id: str):
        return logs.thumbnail_original_response(thumbnail_id)

    # ── ADB & Device ───────────────────────────────────────────────

    def adb_profile(name: str, revision: str | None) -> Profile | None:
        if not name:
            return _resolve_status_profile(store, runner)
        try:
            return store.load(name, expected=revision)
        except ProfileConflict as exc:
            raise HTTPException(status_code=412, detail=str(exc)) from exc
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="请重新加载当前连接配置。") from exc

    @router.get("/adb/devices")
    async def adb_devices():
        profile = _resolve_status_profile(store, runner)
        return await asyncio.to_thread(_inspect_adb_status, profile)

    @router.post("/adb/test-screenshot")
    async def adb_test_screenshot(profile_name: str = "", if_match: str | None = Header(default=None)):
        profile = adb_profile(profile_name, if_match) if profile_name else None
        adapter = runner.adapter
        get_image = getattr(adapter, "get_image", None)
        if not callable(get_image):
            return {"ok": False, "message": "截图接口不可用（当前为 DryRun 模式或未连接）"}
        try:
            if getattr(adapter, "is_connected", None) is False:
                return {"ok": False, "message": "设备尚未连接，请先连接后再测试。"}
            target = connection_target(profile.adb) if profile else None
            if target and getattr(adapter, "connection_target", None) != target:
                return {"ok": False, "message": "当前连接与所选配置不同，请重新连接后再测试。"}
            image_data = await get_image()
            if (adapter is not runner.adapter or getattr(adapter, "is_connected", None) is False
                    or target and getattr(adapter, "connection_target", None) != target):
                return {"ok": False, "message": "设备连接已变化，请重新测试。"}
            if image_data:
                result = {
                    "ok": True,
                    "message": "截图成功",
                    "size": len(image_data),
                }
                benchmark = getattr(adapter, "screenshot_benchmark", None)
                if isinstance(benchmark, dict):
                    result["benchmark"] = benchmark
                metrics = getattr(adapter, "connection_metrics", None)
                if isinstance(metrics, dict) and metrics:
                    result["metrics"] = metrics
                return result
            image_error = getattr(adapter, "last_image_error", None)
            if image_error:
                return {"ok": False, "message": f"截图失败: {image_error}"}
            return {"ok": False, "message": "截图返回空数据，请检查连接"}
        except Exception as exc:
            return {"ok": False, "message": f"截图失败: {exc}"}

    @router.get("/redroid/status")
    async def redroid_status(container: str = "redroid"):
        return await asyncio.to_thread(_inspect_redroid, container)

    # ── Screenshot ─────────────────────────────────────────────────

    @router.get("/screenshot")
    async def get_screenshot():
        adapter = runner.adapter
        get_image = getattr(adapter, "get_image", None)
        if not callable(get_image):
            raise HTTPException(status_code=501, detail="截图接口不可用")
        image_data = await get_image()
        if not image_data:
            raise HTTPException(status_code=503, detail="截图返回空数据")
        return Response(content=image_data, media_type="image/png")

    @router.get("/screenshot/base64")
    async def get_screenshot_base64():
        adapter = runner.adapter
        get_image = getattr(adapter, "get_image", None)
        if not callable(get_image):
            return {"ok": False, "data": None, "message": "截图接口不可用"}
        image_data = await get_image()
        if not image_data:
            return {"ok": False, "data": None, "message": "截图返回空数据"}
        return {
            "ok": True,
            "data": base64.b64encode(image_data).decode("ascii"),
            "size": len(image_data),
        }

    # ── Tools ──────────────────────────────────────────────────────

    @router.post("/tools/pixel/preview")
    async def pixel_preview(request: ImageToolRequest):
        try:
            return await asyncio.to_thread(pixel_paint, request.image_base64, **request.model_dump(exclude={"image_base64"}))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.put("/ui/background")
    async def put_background(request: ImageToolRequest):
        if project_root is None:
            raise HTTPException(status_code=501, detail="Project root not configured")
        try:
            content = await asyncio.to_thread(background_image, request.image_base64)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        path = project_root / "data" / "ui" / "background.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(content)
        _replace_with_retry(tmp, path)
        return {"ok": True}

    @router.get("/ui/background")
    async def get_background():
        path = project_root / "data" / "ui" / "background.jpg" if project_root else None
        if path is None or not path.is_file():
            raise HTTPException(status_code=404, detail="未设置背景")
        return Response(path.read_bytes(), media_type="image/jpeg", headers={"Cache-Control": "no-cache"})

    @router.post("/tools/run")
    async def run_tool(request: ToolRequest, x_maa_confirmation: str = Header(default=""),
                       x_maa_tools_identity: str | None = Header(default=None),
                       x_maa_start_token: str | None = Header(default=None)):
        tool = request.tool
        try:
            runner.guard.check_start(x_maa_start_token)
            if tool == "activity_game":
                root = resolve_maa_root(adapter=runner.adapter, project_root=project_root)
                game = await asyncio.to_thread(reviewed_activity_game, root, request.params, runner.adapter)
                call = tool_append_call(ToolRequest(tool="custom", params={"task_names": [game]}))
            else:
                call = tool_append_call(request)
            profile = _resolve_tool_profile(store, runner, request.profile_name)
            if tool in {"event_shop", "activity_game"} and (not request.profile_name or not profile or not x_maa_tools_identity
                    or normalize_client_type(profile.adb.client_type) != request.params["client_type"]):
                raise HTTPException(status_code=409, detail="小游戏配置或区服已变化，请重新核对。")
            if x_maa_tools_identity is not None and (not profile or x_maa_tools_identity != profile_identity(profile)):
                raise HTTPException(status_code=409, detail="识别配置已变化，请重新载入后再启动。")
            if profile and tool != "activity_game" and call.type in {"Custom", "StrongholdProtocol"}:
                root = resolve_maa_root(adapter=runner.adapter, project_root=project_root)
                await asyncio.to_thread(check_tool_game_versions, root, profile.adb.client_type, call, runner.adapter)
            result = await runner.run_external(profile, call, confirmation=x_maa_confirmation)
            return {**result, "tool": tool}
        except ReviewRequired as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ConfirmationRequired as exc:
            raise _confirmation_response(exc) from exc
        except HTTPException:
            raise
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            return {"ok": False, "message": str(exc), "tool": tool}

    @router.post("/tools/stop")
    async def stop_tool():
        await stop_runner()
        return {"ok": True}

    @router.post("/tools/recruit/calculate")
    async def offline_recruit(payload: dict[str, Any]):
        try:
            root = resolve_maa_root(adapter=runner.adapter, project_root=project_root)
            return await asyncio.to_thread(calculate_recruit, root, payload)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    def tools_identity(name: str, expected: str | None = None) -> str:
        if not name:
            return ""  # Legacy, explicitly unscoped clients only.
        try:
            return profile_identity(store.load(name, expected=expected))
        except ProfileConflict as exc:
            raise HTTPException(status_code=412, detail="配置版本已变化，请重新载入识别配置。") from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="找不到识别配置。") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="识别配置无效。") from exc

    @router.post("/tools/oper-avatars")
    async def get_oper_avatars(page: AvatarPage, response: Response):
        # Keep the selected IDs out of access logs and shared HTTP caches.
        response.headers["Cache-Control"] = "no-store"
        root = resolve_maa_root(adapter=runner.adapter, project_root=project_root)
        return await asyncio.to_thread(avatar_page, root, page)

    @router.get("/tools/state")
    async def get_tools_state(response: Response, profile_name: str = "", if_match: str | None = Header(default=None)):
        response.headers["Cache-Control"] = "no-store"
        identity = tools_identity(profile_name, if_match)
        try:
            result = await asyncio.to_thread(read_tools_state, project_root, identity=identity)
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=500, detail="工具状态读取失败，请检查数据文件。") from exc
        if identity and identity != tools_identity(profile_name, if_match):
            raise HTTPException(status_code=409, detail="配置已变化，请重新读取识别结果。")
        if identity and runner.ledger is not None and "depot" in result:
            gains = runner.ledger.depot_gains(identity, result["depot"])
            if gains is not None:
                result["depot_gains"] = gains
        if identity and runner.sync_available(identity):
            result["yituliu_queue_available"] = True
        return {**result, "identity": identity} if identity else result

    @router.post("/tools/yituliu")
    async def sync_yituliu(request: Request, response: Response, profile_name: str = "",
                           if_match: str = Header(default=""), x_maa_tools_identity: str = Header(default="")):
        response.headers["Cache-Control"] = "no-store"
        if not profile_name or not if_match or not x_maa_tools_identity:
            raise HTTPException(409, "请先保存并载入当前配置。")
        identity = tools_identity(profile_name, if_match)
        if identity != x_maa_tools_identity:
            raise HTTPException(409, "配置身份已变化，请重新载入。")
        # Parse this secret-bearing body separately. Validation errors must
        # never echo an input, even for malformed JSON.
        try:
            payload = await request.json()
        except (ValueError, RecursionError):
            raise HTTPException(400, "请检查同步请求格式。") from None
        operations = ({"token", "version"}, {"clear", "version"}, {"use_host", "version"})
        if (not isinstance(payload, dict) or set(payload) not in operations
                or not isinstance(payload["version"], str)
                or any(key in payload and payload[key] is not True for key in ("clear", "use_host"))):
            raise HTTPException(400, "请重新核对同步操作。")
        try:
            profile = store.load(profile_name, expected=if_match)
            record = None
            if "token" in payload:
                root = resolve_maa_root(adapter=runner.adapter, project_root=project_root)
                record = await asyncio.to_thread(import_roster, payload["token"], root, profile.adb.client_type)
            elif "use_host" in payload:
                if not runner.sync_available(identity):
                    raise SyncError(yituliu_queue.UNAVAILABLE)
                root = resolve_maa_root(adapter=runner.adapter, project_root=project_root)
                _, record = await asyncio.to_thread(
                    yituliu_queue.fetch_update, project_root, root, identity, profile.adb.client_type,
                    expected_version=payload["version"],
                )
            if identity != tools_identity(profile_name, if_match):
                raise HTTPException(409, "配置已变化，本次结果已丢弃。")
            saved = await asyncio.to_thread(save_yituliu, project_root, identity, record, payload["version"])
            return {"identity": identity, "yituliu": saved}
        except SyncError as exc:
            raise HTTPException(400, str(exc)) from None
        except (ProfileConflict, PreferenceConflict, FileNotFoundError):
            raise HTTPException(409, "配置或练度已更新，请刷新后重试。") from None
        except (ValueError, OSError, RecursionError):
            raise HTTPException(500, "读取或保存练度失败，请检查本地数据。") from None

    @router.put("/tools/state")
    async def put_tools_state(payload: dict[str, Any], profile_name: str = "", identity: str = ""):
        current = tools_identity(profile_name)
        if identity and current != identity:
            raise HTTPException(status_code=409, detail="配置已变化，未保存旧识别结果。")
        try:
            return await asyncio.to_thread(write_tools_state, project_root, payload, identity=current)
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=500, detail="工具状态保存失败，未覆盖原文件。") from exc

    @router.put("/tools/preferences/{kind}")
    async def put_tool_preference(kind: str, payload: dict[str, Any], profile_name: str,
                                  if_match: str | None = Header(default=None),
                                  x_maa_tools_identity: str | None = Header(default=None)):
        if not profile_name or not if_match or not x_maa_tools_identity:
            raise HTTPException(status_code=409, detail="请保存并重新载入配置后再保存小游戏设置。")
        current = tools_identity(profile_name, if_match)
        if x_maa_tools_identity != current:
            raise HTTPException(status_code=409, detail="配置身份已变化，请重新载入。")
        if set(payload) != {"version", "value"} or not isinstance(payload["version"], str):
            raise HTTPException(status_code=400, detail="缺少小游戏设置或版本。")
        try:
            value = validate_preference(kind, payload["value"])
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        try:
            item = await asyncio.to_thread(save_mini_preference, project_root, current, kind, value, payload["version"])
            return {"identity": current, "kind": kind, **item}
        except PreferenceConflict as exc:
            raise HTTPException(status_code=409, detail="其他页面已修改这组小游戏设置，请重新读取后再保存。") from exc
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=500, detail="小游戏设置保存失败，未覆盖原文件。") from exc

    @router.post("/adb/detect")
    async def detect_adb(profile_name: str = "", if_match: str | None = Header(default=None)):
        return await asyncio.to_thread(_detect_adb_devices, adb_profile(profile_name, if_match))

    @router.post("/copilot/upload")
    async def upload_copilot(request: CopilotUploadRequest):
        """浏览器只能拿到文件名，作业内容必须由前端读出后上传到服务端 MAA 能读到的位置。"""
        target_dir = (project_root or Path()) / 'data' / 'copilot_upload'
        try:
            return await asyncio.to_thread(save_upload, target_dir, request.name, request.content)
        except CopilotFileError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # ── Copilot ────────────────────────────────────────────────────

    async def checked_copilot(request: CopilotStartRequest, if_match: str | None, *, execute=False, token=None):
        try:
            if not request.profile_name or not if_match:
                raise ProfileConflict()
            if execute:
                if not token or not request.plan_id:
                    raise CopilotChanged('请先刷新状态并核对作业。')
                runner.guard.check_start(token)
            elif request.plan_id is not None:
                raise CopilotFileError('预览时无需提交校验号。')
            profile = store.load(request.profile_name, expected=if_match)
            body = request.model_dump(mode='json', by_alias=True, exclude={'plan_id'})
            operbox = None
            if request.operbox_version:
                if request.task_type != "Copilot" or not request.formation:
                    raise CopilotFileError("一图流辅助编队仅支持已开启自动编队的普通作业。")
                check_operbox_core(runner.adapter, connected=False)
                identity = profile_identity(profile)
                client = profile.adb.client_type

                def read_operbox():
                    snapshot = read_tools_state(project_root, identity=identity).get("yituliu")
                    root = resolve_maa_root(adapter=runner.adapter, project_root=project_root)
                    return native_roster(snapshot, request.operbox_version, root, client)

                operbox = await asyncio.to_thread(read_operbox)

                def verified_operbox():
                    try:
                        current = store.load(request.profile_name, expected=if_match)
                        if profile_identity(current) == identity and read_operbox() == operbox:
                            return operbox
                    except (ValueError, OSError, TypeError):
                        pass
                    raise CopilotChanged("配置、干员资源或一图流练度已变化，请重新核对。")

            paradox_resources = None
            if request.task_type == "ParadoxCopilot":
                paradox_resources = (resolve_maa_root(adapter=runner.adapter, project_root=project_root),
                                     profile.adb.client_type)
            plan = await asyncio.to_thread(review_copilot, body, if_match, operbox=operbox,
                                           paradox_resources=paradox_resources)
            if not execute:
                profile = store.load(request.profile_name, expected=if_match)
                return {**plan.summary, 'client_type': profile.adb.client_type, 'plan_id': plan.plan_id}
            if request.plan_id != plan.plan_id:
                raise CopilotChanged('配置、参数、作业文件或编队与关卡资料已变化，请重新核对。')
            runner.guard.check_start(token)
            params = await asyncio.to_thread(plan.freeze, (project_root or Path()) / 'data' / 'copilot_runs')
            # The file work yielded to other requests. Recheck both revisions before claiming the runner.
            profile = store.load(request.profile_name, expected=if_match)
            runner.guard.check_start(token)
            call = AppendCall(task_id=f'copilot-{request.task_type}', type=request.task_type, params=params)
            if operbox:
                result = await runner.run_external(profile, call, operbox=verified_operbox)
            else:
                result = await runner.run_external(profile, call)
            return {**result, 'name': request.name, 'task_type': call.type}
        except (ProfileConflict, FileNotFoundError) as exc:
            raise HTTPException(status_code=412, detail='当前配置不存在或版本已变化，请重新载入。') from exc
        except (CopilotChanged, ReviewRequired) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except CopilotFileError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except (ValueError, OSError, TypeError) as exc:
            raise HTTPException(status_code=400, detail='请检查作业和当前配置。') from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail='未确认作业启动，请核对运行状态。') from exc

    @router.post('/copilot/preview')
    async def preview_copilot(request: CopilotStartRequest, response: Response, if_match: str | None = Header(default=None)):
        response.headers['Cache-Control'] = 'no-store'
        return await checked_copilot(request, if_match)

    @router.post("/copilot/start")
    async def start_copilot(request: CopilotStartRequest, x_maa_start_token: str | None = Header(default=None),
                            if_match: str | None = Header(default=None)):
        if if_match is not None or 'plan_id' in request.model_fields_set or request.operbox_version:
            return await checked_copilot(request, if_match, execute=True, token=x_maa_start_token)
        # Older API clients use raw server-side paths without a reviewed plan.
        return await _start_copilot(runner, request, _resolve_tool_profile(store, runner, request.profile_name),
                                    start_token=x_maa_start_token)

    @router.post("/copilot/run")
    async def run_copilot(job: CopilotJob, x_maa_start_token: str | None = Header(default=None)):
        return await _start_copilot(runner, _legacy_copilot_request(job), _resolve_tool_profile(store, runner),
                                    start_token=x_maa_start_token)

    @router.post("/copilot/stop")
    async def stop_copilot(run_id: str | None = None):
        status = runner.status()
        if not status.copilot or not status.run_id or (run_id is not None and status.run_id != run_id):
            raise HTTPException(status_code=409, detail="当前不是自动战斗任务，请从当前任务入口停止。")
        await stop_runner()
        return {"ok": True}

    @router.post("/copilot/set")
    async def resolve_copilot_set_endpoint(request: CopilotResolveRequest):
        try:
            index = await asyncio.to_thread(resolve_set, request.code)
        except CopilotResolveError as exc:
            return {"ok": False, "message": str(exc)}
        return {"ok": True, **index}

    @router.post("/copilot/resolve")
    async def resolve_copilot_endpoint(request: CopilotFetchRequest, response: Response):
        response.headers["Cache-Control"] = "no-store"
        cache_dir = (project_root / "data" / "copilot_cache") if project_root else Path("data/copilot_cache")
        try:
            path, info = await asyncio.to_thread(resolve_copilot, request.code, cache_dir, refresh=request.refresh)
        except CopilotResolveError as exc:
            return CopilotResolveResponse(ok=False, message=str(exc), retry_id=extract_copilot_id(request.code))
        return CopilotResolveResponse(ok=True, path=str(path), info=info, rating_action=ratings.offer(info))

    @router.post("/copilot/rating")
    async def rate_copilot(request: CopilotRatingRequest, response: Response):
        response.headers["Cache-Control"] = "no-store"
        status = await asyncio.to_thread(ratings.submit, request)
        return {"ok": status == "sent", "id": request.id, "status": status}

    # ── Scheduler ──────────────────────────────────────────────────

    @router.get("/scheduler")
    async def get_scheduler_config(response: Response):
        response.headers["Cache-Control"] = "no-store"
        if scheduler is None:
            return SchedulerConfig()
        try:
            scheduler.check_readable()
        except SchedulerConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return scheduler.config

    @router.get("/scheduler/history")
    async def get_scheduler_history():
        return scheduler.history if scheduler else []

    @router.get("/scheduler/forecast")
    async def get_scheduler_forecast(revision: int, response: Response):
        response.headers["Cache-Control"] = "no-store"
        if scheduler is None:
            raise HTTPException(status_code=501, detail="Scheduler not initialized")
        try:
            return scheduler.forecast(revision)
        except SchedulerConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    source = profile_source(store)

    @router.get("/scheduler/forecast/{index}")
    async def inspect_scheduler_forecast(index: int, revision: int, at: str, response: Response):
        response.headers["Cache-Control"] = "no-store"
        if scheduler is None:
            raise HTTPException(status_code=501, detail="Scheduler not initialized")
        try:
            return scheduler.forecast_detail(revision, index, at, source, runner.preview)
        except SchedulerConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="无法试算该时刻，请核对定时计划。") from exc

    def inspect_source(payload: dict) -> tuple[dict, bool]:
        profile = Profile.model_validate(payload)
        preview = runner.preview(profile)
        if preview.get("blocker"):
            return preview, False
        try:
            check_scheduled_profile(profile)
        except ValueError:
            return preview, False
        # Empty *today* isn't an error when reviewing a future weekly queue.
        return preview, True

    @router.get("/scheduler/slots/{index}/snapshot")
    async def inspect_timer_snapshot(index: int, revision: int, response: Response):
        response.headers["Cache-Control"] = "no-store"
        if scheduler is None:
            raise HTTPException(status_code=501, detail="Scheduler not initialized")
        try:
            return scheduler.binding(index, revision).compare(source, inspect_source)
        except SchedulerConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="无法核对快照，请检查来源与定时配置。") from exc

    @router.post("/scheduler/slots/{index}/snapshot")
    async def change_timer_snapshot(index: int, request: SnapshotChange, response: Response):
        response.headers["Cache-Control"] = "no-store"
        if scheduler is None:
            raise HTTPException(status_code=501, detail="Scheduler not initialized")
        try:
            return scheduler.update_binding(index, request, source, inspect_source)
        except SchedulerConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="无法应用快照，请核对来源、定时限制和队列校验。") from exc
        except OSError as exc:
            raise HTTPException(status_code=503, detail="快照保存失败，请检查存储后重新载入。") from exc

    @router.put("/scheduler")
    async def update_scheduler_config(config: SchedulerConfig):
        if scheduler is None:
            raise HTTPException(status_code=501, detail="Scheduler not initialized")
        try:
            scheduler.check_update(config)
            if config.emulator_launch.enabled and config.emulator_launch.command.strip():
                validate_command(config.emulator_launch.command)
            if config.post_action.type == "run_command" and config.post_action.command.strip():
                validate_command(config.post_action.command)
            for slot in config.slots:
                if config.enabled and slot.enabled and slot.profile_name:
                    profile, _ = scheduler.resolve(slot, source)
                    check_scheduled_profile(profile)
            updated = scheduler.update_config(config)
        except SchedulerConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        runner.set_post_action(updated.post_action)
        return updated

    # ── Runner config ──────────────────────────────────────────────

    @router.get("/runner/config")
    async def get_runner_config():
        return RunnerConfig(task_timeout_minutes=runner.task_timeout_minutes)

    @router.put("/runner/config")
    async def put_runner_config(config: RunnerConfig):
        runner.set_task_timeout_minutes(config.task_timeout_minutes)
        if project_root is not None:
            target = project_root / "data" / "runner_config.json"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(config.model_dump(mode="json"), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        return RunnerConfig(task_timeout_minutes=runner.task_timeout_minutes)

    # ── Updates ───────────────────────────────────────────────────

    @router.get("/update/config")
    async def get_update_config():
        if update_service is None:
            return UpdateConfig()
        return update_service.config

    @router.put("/update/config")
    async def put_update_config(config: UpdateConfig):
        if update_service is None:
            raise HTTPException(status_code=501, detail="Update service not initialized")
        try:
            return update_service.update_config(config)
        except ValueError:
            raise HTTPException(409, '更新设置暂时无法保存，请等待当前检查或维护结束。') from None

    @router.get('/update/history')
    async def get_update_history(response: Response):
        response.headers['Cache-Control'] = 'no-store'
        if update_service is None:
            return {'available': False, 'entries': []}
        return await asyncio.to_thread(update_service.history.snapshot)

    @router.get("/update/state")
    async def get_update_state():
        if update_service is None:
            return {}
        return update_service.state

    @router.get('/update/web/state')
    async def get_web_update(response: Response):
        response.headers['Cache-Control'] = 'no-store'
        if web_update is None:
            raise HTTPException(404, '此实例未启用 Web 更新服务。')
        return web_update.state()

    async def web_action(request: Request, response: Response, confirm: str, fields: set[str]):
        response.headers['Cache-Control'] = 'no-store'
        if web_update is None or not request.scope.get('maa.authenticated'):
            raise HTTPException(403, '请先启用内置鉴权并登录。')
        types = request.headers.getlist('content-type')
        invalid = HTTPException(400, '请重新确认 Web 更新参数。')
        if request.url.query or len(types) != 1 or types[0].split(';')[0].strip().lower() != 'application/json':
            raise invalid
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 1024:
                raise invalid
            body.extend(chunk)
        try:
            doc = _document(bytes(body))
            if doc.pop('confirm', None) != confirm or doc.keys() != fields | {'revision'}:
                raise invalid
            if confirm == 'web-settings':
                return web_update.configure(doc['revision'], doc['config'])
            return web_update.install(doc['revision'], doc['tag'], doc['sha256'])
        except ValueError:
            raise invalid from None
        except WebConflict as exc:
            raise HTTPException(409, str(exc)) from None

    @router.put('/update/web/config')
    async def configure_web_update(request: Request, response: Response):
        return await web_action(request, response, 'web-settings', {'config'})

    @router.post('/update/web/install', status_code=202)
    async def install_web_update(request: Request, response: Response):
        return await web_action(request, response, 'install-web', {'tag', 'sha256'})

    @router.post("/update/web/check")
    async def check_web_releases(request: Request, response: Response):
        """A manual check is always discovery only, even with unattended installation enabled."""
        response.headers['Cache-Control'] = 'no-store'
        types = request.headers.getlist('content-type')
        invalid = HTTPException(400, '请单独确认检查 Web 公开发行版本。')
        if request.url.query or len(types) != 1 or types[0].split(';')[0].strip().lower() != 'application/json':
            raise invalid
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 128:
                raise invalid
            body.extend(chunk)
        try:
            # Keep duplicate fields visible; no URL, token, proxy or profile is accepted.
            if json.loads(body.decode('utf-8'), object_pairs_hook=tuple) != (('confirm', 'github-releases'),):
                raise invalid
        except ValueError:
            raise invalid from None
        try:
            if web_update is not None:
                return await web_update.check()
            return await asyncio.wait_for(asyncio.to_thread(web_checks.check), timeout=15)
        except ReleaseBusy:
            raise HTTPException(429, '正在查询或距上次检查不足 15 秒。') from None
        except ReleaseLimited:
            raise HTTPException(503, 'GitHub 拒绝请求或已限流，请稍后再试。') from None
        except ReleaseProxyError:
            raise HTTPException(502, 'Web 更新专用代理无效，请管理员核对本机出口配置。') from None
        except TimeoutError:
            raise HTTPException(504, '检查 Web 版本超时，未判断更新。') from None
        except ReleaseError:
            raise HTTPException(502, '未取得完整可信的公开发行列表，无法判断更新。') from None

    @router.post("/update/check")
    async def post_update_check(request: UpdateRequest | None = None):
        if update_service is None:
            raise HTTPException(status_code=501, detail="Update service not initialized")
        return await update_service.check_updates((request or UpdateRequest()).client_type)

    @router.post("/update/resource", status_code=202)
    async def post_resource_update(request: UpdateRequest | None = None):
        if update_service is None:
            raise HTTPException(status_code=501, detail="Update service not initialized")
        return update_service.start_resource_update((request or UpdateRequest()).client_type)

    @router.post("/update/core", status_code=202)
    async def post_core_update(request: UpdateRequest | None = None):
        if update_service is None:
            raise HTTPException(status_code=501, detail="Update service not initialized")
        return update_service.start_core_update((request or UpdateRequest()).client_type)

    @router.post("/update/core/rollback", status_code=202)
    async def post_core_rollback(payload: dict[str, Any]):
        if update_service is None:
            raise HTTPException(status_code=501, detail="Update service not initialized")
        if payload.keys() != {"confirm"} or payload["confirm"] is not True:
            raise HTTPException(status_code=400, detail="请确认回滚至上一次备份并重启服务。")
        return update_service.start_core_update(rollback=True)

    # ── Notifications ──────────────────────────────────────────────

    def public_notifications() -> dict:
        result = notifications.public_config()
        if name := result['report_profile']:
            try:
                profile = store.load(name)
                result['report_paused'] = profile.name != name or profile_identity(profile) != notifications.config.report_identity
            except (ValueError, OSError, TypeError, RecursionError):
                result['report_paused'] = True
        return result

    @router.get("/notifications")
    async def get_notifications(response: Response):
        response.headers['Cache-Control'] = 'no-store'
        if notifications is None:
            return NotificationConfig().model_dump(exclude={'report_identity'})
        return public_notifications()

    @router.get("/notifications/history-preview")
    async def preview_notification_history(response: Response, x_maa_report_revision: str = Header(default="")):
        response.headers["Cache-Control"] = "no-store"
        if notifications is None:
            raise HTTPException(501, "外部通知不可用。")
        summary = notifications.history_preview(x_maa_report_revision)
        if summary is None:
            raise HTTPException(409, "通知配置版本已变化，请重新载入。")
        return summary

    def report_source(name: str, identity: str, expected: str | None) -> Profile:
        if not expected:
            raise HTTPException(412, '请先载入当前配置版本。')
        try:
            profile = store.load(name, expected=expected)
            if profile.name != name or not identity or profile_identity(profile) != identity:
                raise HTTPException(409, '订阅来源已变化，请重新载入并核对。')
            return profile
        except ProfileConflict as exc:
            raise HTTPException(412, '配置版本已变化，请重新载入。') from exc
        except (ValueError, OSError, TypeError, RecursionError) as exc:
            raise HTTPException(400, '无法核对订阅来源。') from exc

    @router.get('/notifications/preview')
    async def preview_daily_report(profile_name: str, response: Response, if_match: str | None = Header(default=None),
                                   x_maa_tools_identity: str = Header(default='')):
        response.headers['Cache-Control'] = 'no-store'
        profile = report_source(profile_name, x_maa_tools_identity, if_match)
        try:
            summary = daily_overview(profile, runner, None, datetime.now(timezone.utc), previous=True)
            text = daily_text(summary)
            if not text:
                raise ValueError
            return {'message': text}
        except (ValueError, OSError, KeyError, TypeError, OverflowError, RecursionError) as exc:
            raise HTTPException(400, '暂时无法预览昨日统计。') from exc

    @router.put("/notifications")
    async def put_notifications(config: NotificationConfig, if_match: str | None = Header(default=None),
                                x_maa_tools_identity: str | None = Header(default=None),
                                x_maa_report_revision: str | None = Header(default=None)):
        if notifications is None:
            raise HTTPException(status_code=501, detail="Notifications not initialized")
        # Identity is server-owned. Only an explicit, versioned binding can
        # change it. Ordinary channel edits never silently follow a new account.
        subscribing = config.send_daily or config.send_anomalies or config.send_dispatch or config.send_advance
        if not notifications.accepts_report_revision(x_maa_report_revision, subscribing=subscribing):
            raise HTTPException(409, '通知配置已变化，请刷新页面后核对。')
        if subscribing:
            if x_maa_tools_identity is not None:
                profile = report_source(config.report_profile, x_maa_tools_identity, if_match)
                config.report_identity = profile_identity(profile)
            else:
                old = notifications.config
                if not old.report_identity or old.report_profile != config.report_profile:
                    raise HTTPException(409, '请先绑定当前配置，再保存订阅。')
                config.report_identity = old.report_identity
        else:
            config.report_identity = config.report_profile = ''
        try:
            notifications.update_config(config)
            return public_notifications()
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/notifications/test")
    async def post_notifications_test(request: NotificationTestRequest | None = None):
        if notifications is None:
            raise HTTPException(status_code=501, detail="Notifications not initialized")
        override = request.config if request is not None else None
        try:
            return await notifications.dispatch_test(override)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # ── Post Action ────────────────────────────────────────────────

    @router.get("/post-action")
    async def get_post_action():
        return runner.post_action

    @router.put("/post-action")
    async def set_post_action(action: PostAction, response: Response,
                              x_maa_scheduler_revision: int | None = Header(default=None, ge=0)):
        if action.type == "run_command" and action.command.strip():
            try:
                validate_command(action.command)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        if scheduler is not None:
            config = scheduler.config
            try:
                # Forward the observed revision, not the server's latest one.
                # Otherwise a stale unversioned tab can still edit restored plans.
                updated = scheduler.update_config(config.model_copy(update={
                    "post_action": action, "revision": x_maa_scheduler_revision,
                }, deep=True))
            except SchedulerConflict as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            response.headers["X-MAA-Scheduler-Revision"] = str(updated.revision)
        return runner.set_post_action(action)

    return router


def _confirmation_response(exc: ConfirmationRequired) -> HTTPException:
    return HTTPException(status_code=428, detail={"confirmation": exc.token, "message": str(exc)},
                         headers={"Cache-Control": "no-store"})


async def adapter_stop_safe(runner: MaaRunnerService) -> None:
    try:
        await runner.adapter.stop()
    except Exception:
        pass


async def ensure_adapter_connected(runner: MaaRunnerService, profile: Profile | None) -> None:
    """小工具/自动战斗直接驱动 adapter，必须自己保证已经连接过一次模拟器。"""
    runner.guard.check()
    if runner.is_running():
        raise RuntimeError("一键长草任务正在运行，请先停止后再使用该功能。")
    if getattr(runner.adapter, "is_connected", True):
        return
    if profile is None:
        raise RuntimeError("没有可用的配置，无法连接 Android 设备。")
    if not await runner.adapter.connect(profile):
        raise RuntimeError("连接 Android 设备失败，请检查连接设置。")


async def _start_copilot(
    runner: MaaRunnerService,
    request: CopilotStartRequest,
    profile: Profile | None = None,
    *, start_token: str | None = None,
) -> dict[str, Any]:
    try:
        runner.guard.check_start(start_token)
        call = _copilot_append_call(request)
        result = await runner.run_external(profile, call)
        return {
            **result,
            "name": request.name,
            "task_type": call.type,
        }
    except ReviewRequired as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        return {"ok": False, "message": str(exc), "task_type": request.task_type}


def _legacy_copilot_request(job: CopilotJob) -> CopilotStartRequest:
    return CopilotStartRequest(
        name=job.name,
        filename=job.path,
        loop_times=max(1, job.loop_times),
        formation=job.formation > 0,
        formation_index=job.formation if job.formation > 0 else 0,
    )


def _copilot_append_call(request: CopilotStartRequest) -> AppendCall:
    params = _copilot_params(request)
    task_name = request.name or request.filename or request.task_type
    return AppendCall(task_id=f"copilot-{task_name}", type=request.task_type, params=params)


def _copilot_params(request: CopilotStartRequest) -> dict[str, Any]:
    if request.task_type == "Copilot":
        return _regular_copilot_params(request)
    if request.task_type == "SSSCopilot":
        return _sss_copilot_params(request)
    if request.task_type == "ParadoxCopilot":
        return _paradox_copilot_params(request)
    raise ValueError(f"Unsupported copilot task type: {request.task_type}")


def _regular_copilot_params(request: CopilotStartRequest) -> dict[str, Any]:
    params: dict[str, Any] = {}
    if request.copilot_list:
        params["copilot_list"] = [_compact_dict(item.model_dump(mode="json")) for item in request.copilot_list]
    elif request.filename:
        params["filename"] = request.filename
    else:
        raise ValueError("Copilot requires filename or copilot_list.")
    _add_loop_times(params, request.loop_times)
    if request.use_sanity_potion:
        params["use_sanity_potion"] = True
    if request.formation:
        params["formation"] = True
        _add_positive_int(params, "formation_index", request.formation_index)
    if request.add_trust:
        params["add_trust"] = True
    if request.ignore_requirements:
        params["ignore_requirements"] = True
    _add_positive_int(params, "support_unit_usage", request.support_unit_usage)
    if request.support_unit_name:
        params["support_unit_name"] = request.support_unit_name
    if request.user_additional:
        # The legacy Web API used skill 1 when omitted; reviewed plans use the core's default (0).
        params["user_additional"] = [
            {'name': item.name, 'skill': item.skill if 'skill' in item.model_fields_set else 1}
            for item in request.user_additional
        ]
    return params


def _sss_copilot_params(request: CopilotStartRequest) -> dict[str, Any]:
    if not request.filename:
        raise ValueError("SSSCopilot requires filename.")
    params: dict[str, Any] = {"filename": request.filename}
    _add_loop_times(params, request.loop_times)
    return params


def _paradox_copilot_params(request: CopilotStartRequest) -> dict[str, Any]:
    if request.paradox_list:
        return {"list": request.paradox_list}
    if request.filename:
        return {"filename": request.filename}
    raise ValueError("ParadoxCopilot requires filename or list.")


def _add_positive_int(params: dict[str, Any], key: str, value: int) -> None:
    if value > 0:
        params[key] = value


def _add_loop_times(params: dict[str, Any], value: int) -> None:
    if value > 1:
        params["loop_times"] = value


def _compact_dict(value: dict[str, Any]) -> dict[str, Any]:
    return {key: item for key, item in value.items() if item not in ("", None, [], {})}


def _resolve_run_profile(request: RunRequest, store: ProfileStore, *, expected: str | None = None) -> tuple[Profile, Profile]:
    """Always compare inline runs, even if they contain an empty replacement StartUp."""
    if (request.profile is None) == (request.profile_name is None):
        raise ValueError("请选择一份配置或提交一份队列草稿，不能同时指定。")
    draft = request.profile
    try:
        saved = store.load(draft.name if draft else request.profile_name, expected=expected)
    except FileNotFoundError:
        if draft is None:
            raise
        return draft, draft
    except ProfileConflict:
        raise
    except (ValueError, OSError) as exc:
        raise ValueError("无法读取对应的配置，请先核对原文件。") from exc
    return draft or saved, saved


def _resolve_tool_profile(store: ProfileStore, runner: MaaRunnerService, profile_name: str = "") -> Profile | None:
    """小工具/自动战斗要连接 Android 设备时用哪套配置：优先前端指定，其次运行器当前配置。"""
    # An empty string is the legacy no-selection sentinel. Do not turn a
    # malformed explicit target into that sentinel or another valid name.
    if profile_name:
        try:
            return store.load(profile_name)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="指定配置不存在，拒绝改用其他设备。") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="指定配置无效，拒绝改用其他设备。") from exc
    profile = _resolve_status_profile(store, runner)
    if profile is not None:
        # A stale anonymous runner context must not bypass a newer saved login.
        try:
            validate_switch_context(None, store.load(profile.name))
        except FileNotFoundError:
            pass  # The current profile may be an inline run; runner checks it too.
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=400, detail="无法沿用上次运行，请核对配置及换号设置。") from exc
    return profile


def _resolve_status_profile(store: ProfileStore, runner: MaaRunnerService) -> Profile | None:
    profile = runner.profile()
    if profile is not None:
        return profile
    current_name = runner.status().current_profile
    if current_name:
        try:
            return store.load(current_name)
        except (FileNotFoundError, ValueError):
            pass
    names = store.list_names()
    if len(names) != 1:
        return None
    try:
        return store.load(names[0])
    except (FileNotFoundError, ValueError):
        return None


def _inspect_redroid(container: str) -> RedroidStatus:
    name = (container or "redroid").strip() or "redroid"
    try:
        result = subprocess.run(
            ["docker", "inspect", "--format", "{{.State.Status}}|{{.State.Running}}", name],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
    except FileNotFoundError:
        return RedroidStatus(container=name, message="未找到 docker 命令；请确认已安装 Docker。")
    except subprocess.TimeoutExpired:
        return RedroidStatus(container=name, message="docker inspect 超时")
    if result.returncode != 0:
        err = (result.stderr or "").strip()
        if err and "No such object" in err:
            return RedroidStatus(container=name, message=f"容器 {name} 不存在")
        return RedroidStatus(container=name, message=err or "docker inspect 失败")
    state = (result.stdout or "").strip()
    status, _, running = state.partition("|")
    is_running = running.strip().lower() == "true"
    return RedroidStatus(
        container=name,
        available=is_running,
        message=f"容器 {name} 当前状态：{status or 'unknown'}",
    )


def _inspect_adb_status(profile: Profile | None) -> AdbStatus:
    if profile is None:
        return AdbStatus(message="ADB 未配置")
    address = (profile.adb.address or "").strip()
    if not address:
        return AdbStatus(message="ADB 未配置")
    try:
        adb_path = adb_executable(profile.adb)
    except ValueError as exc:
        return AdbStatus(message=str(exc))
    try:
        result = subprocess.run(
            [adb_path, "devices"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
    except FileNotFoundError:
        return AdbStatus(message=f"ADB 不可用：找不到 {adb_path}")
    except subprocess.TimeoutExpired:
        return AdbStatus(message="ADB 检测超时")
    return _adb_status_from_output(address, result.stdout or "", result.stderr or "", result.returncode)


def _adb_status_from_output(address: str, stdout: str, stderr: str, returncode: int) -> AdbStatus:
    devices = _parse_adb_devices(stdout)
    device_labels = [f"{serial} ({state})" for serial, state in devices]
    online = [serial for serial, state in devices if state == "device"]
    if address in online:
        return AdbStatus(available=True, devices=device_labels, message=f"ADB 已连接：{address}")
    if online:
        return AdbStatus(available=True, devices=device_labels, message=f"ADB 可用：{online[0]}")
    if devices:
        return AdbStatus(available=False, devices=device_labels, message="ADB 已发现设备，但没有在线设备")
    error_text = stderr.strip()
    if returncode != 0 and error_text:
        return AdbStatus(message=f"ADB 检测失败：{error_text}")
    return AdbStatus(message="ADB 未连接")


def _parse_adb_devices(output: str) -> list[tuple[str, str]]:
    devices: list[tuple[str, str]] = []
    for line in output.splitlines():
        text = line.strip()
        if not text or text.startswith("List of devices attached") or text.startswith("* "):
            continue
        parts = text.split()
        if len(parts) >= 2:
            devices.append((parts[0], parts[1]))
    return devices


# 保留通用 ADB 和其他模拟器的本机端口。
ADB_PROBE_PORTS = [5555, 5556, 5558, 21503, 21513, 59865, 62001, 62025]


def _detect_adb_devices(profile: Profile | None) -> dict[str, Any]:
    """Probe local ports, but only offer online serials reported by adb devices."""
    try:
        adb_path = adb_executable(profile.adb) if profile else "adb"
    except ValueError as exc:
        return {"ok": False, "devices": [], "message": str(exc)}

    def online_devices() -> list[str]:
        listed = subprocess.run(
            [adb_path, "devices"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5, check=False,
        )
        if listed.returncode != 0:
            raise OSError
        return list(dict.fromkeys(serial for serial, status in _parse_adb_devices(listed.stdout or "")
                                  if status == "device" and serial != "1234567890ABCDEF"))

    try:
        found = online_devices()
        probed = False
        for port in ADB_PROBE_PORTS:
            address = f"127.0.0.1:{port}"
            if address in found:
                continue
            probed = True
            try:
                subprocess.run(
                    [adb_path, "connect", address],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3, check=False,
                )
            except subprocess.TimeoutExpired:
                break
        if probed:
            found = online_devices()
    except FileNotFoundError:
        return {"ok": False, "devices": [], "message": f"找不到 ADB：{adb_path}"}
    except subprocess.TimeoutExpired:
        return {"ok": False, "devices": [], "message": "adb devices 超时"}
    except OSError:
        return {"ok": False, "devices": [], "message": "读取 ADB 设备失败，请检查路径和执行权限。"}

    if not found:
        return {"ok": False, "devices": [], "message": "未检测到可用的 ADB 设备"}
    return {"ok": True, "devices": found, "address": found[0] if len(found) == 1 else "",
            "requires_selection": len(found) > 1, "message": f"检测到 {len(found)} 个设备"}


async def events_socket(websocket: WebSocket, events: EventBus) -> None:
    await websocket.accept()
    queue = events.add_subscriber()
    receive_task = asyncio.create_task(websocket.receive())
    event_task = asyncio.create_task(queue.get())
    try:
        for event in events.recent(20):
            await websocket.send_json(event.model_dump(mode="json"))
        while True:
            done, _ = await asyncio.wait(
                {receive_task, event_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            if receive_task in done:
                message = receive_task.result()
                if message.get("type") == "websocket.disconnect":
                    break
                receive_task = asyncio.create_task(websocket.receive())
            if event_task in done:
                event = event_task.result()
                await websocket.send_json(event.model_dump(mode="json"))
                event_task = asyncio.create_task(queue.get())
    except (WebSocketDisconnect, asyncio.CancelledError):
        pass
    finally:
        await _cancel_tasks(receive_task, event_task)
        events.remove_subscriber(queue)


async def _cancel_tasks(*tasks: asyncio.Task[Any]) -> None:
    for task in tasks:
        if not task.done():
            task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


async def peep_socket(websocket: WebSocket, runner: MaaRunnerService) -> None:
    """WebSocket endpoint that streams screenshots as base64 frames.

    Client may send {"fps": N} at any time to adjust the capture rate (1–30).
    The stream runs continuously; the client does not need to send a message
    per frame — only when it wants to change the fps.
    """
    await websocket.accept()
    rate = PeepRate()
    wake = asyncio.Event()
    clock = asyncio.get_running_loop().time

    async def _receive_fps_updates() -> None:
        try:
            while True:
                try:
                    msg = await websocket.receive_json()
                except (ValueError, KeyError, TypeError):
                    continue
                if rate.request(msg):
                    wake.set()
        finally:
            wake.set()

    receive_task = asyncio.create_task(_receive_fps_updates())
    try:
        while not receive_task.done():
            start = clock()
            wake.clear()
            adapter = runner.adapter
            get_image = getattr(adapter, "get_image", None)
            if callable(get_image):
                image_data = await get_image()
                if receive_task.done():
                    break
                if image_data:
                    frame = await asyncio.to_thread(encode_peep_frame, image_data)
                    if receive_task.done():
                        break
                    await websocket.send_json({
                        "ok": True,
                        "target_fps": rate.target,
                        "limit_fps": rate.limit,
                        "data": base64.b64encode(frame.data).decode("ascii"),
                        "media_type": frame.media_type,
                        "size": len(frame.data),
                        "original_size": len(image_data),
                    })
                else:
                    await websocket.send_json({"ok": False, "message": "截图返回空数据"})
                    break
            else:
                await websocket.send_json({"ok": False, "message": "截图接口不可用"})
                break
            sent = clock()
            cost = sent - start
            if not wake.is_set():
                rate.observe(cost)
            # Recompute from the same start time after a live setting change.
            # Disconnects wake the producer even at the slowest frame rate.
            while not receive_task.done():
                wake.clear()
                remaining = sent + rate.delay(cost) - clock()
                if remaining <= 0:
                    break
                try:
                    await asyncio.wait_for(wake.wait(), remaining)
                except TimeoutError:
                    break
    except (WebSocketDisconnect, asyncio.CancelledError):
        pass
    finally:
        if not receive_task.done():
            receive_task.cancel()
        await asyncio.gather(receive_task, return_exceptions=True)
