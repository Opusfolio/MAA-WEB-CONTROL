from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Annotated, Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator

from .profile_metadata import display_label
from .run_duration import RunDurationLimit


RunnerStateName = Literal[
    "Idle",
    "Connecting",
    "AppendingTasks",
    "Running",
    "Stopping",
    "Stopped",
    "Completed",
    "Partial",
    "Failed",
]


def retired_connection(value: object) -> bool:
    # Accept old exports without passing retired presets to MaaCore.
    return isinstance(value, str) and "".join(value.split()).casefold() in {
        "ldplayer", "雷电模拟器", "mumuemulator12", "mumu模拟器", "mumuemulator", "mumu",
        # Legacy StartUp labels, never executable host presets.
        "蓝叠模拟器", "应用宝模拟器", "android虚拟设备（avd）", "夜神模拟器", "逍遥模拟器",
        "pc端", "wsa旧版本", "兼容模式", "第二分辨率", "通用模式（屏蔽异常输出）",
    }


class AdbConfig(BaseModel):
    address: str = "127.0.0.1:5555"
    adb_path: str = "adb"
    client_type: str = "Official"
    touch_mode: str = "minitouch"
    deployment_with_pause: bool = False
    adb_lite_enabled: bool = False
    kill_adb_on_exit: bool = False
    allow_adb_restart: bool = True
    allow_adb_hard_restart: bool = False
    connect_config: dict[str, Any] = Field(default_factory=dict)

    @field_validator("connect_config")
    @classmethod
    def normalize_connection(cls, config: dict[str, Any]) -> dict[str, Any]:
        for key in ("name", "config", "preset"):
            if retired_connection(config.get(key)):
                config[key] = "General"
        return config


class TaskDefinition(BaseModel):
    id: str
    type: str
    enabled: bool = True
    name: str = ""
    params: dict[str, Any] = Field(default_factory=dict)
    strategy: dict[str, Any] = Field(default_factory=dict)

    model_config = ConfigDict(extra="allow")

    @field_validator("params")
    @classmethod
    def normalize_startup(cls, params: dict[str, Any], info: ValidationInfo) -> dict[str, Any]:
        if info.data.get("type") == "StartUp":
            params.pop("auto_detect", None)
            params.pop("detect_every_time", None)
            if retired_connection(params.get("connection")):
                params["connection"] = "通用模式"
        return params


def is_recent_adb_address(address: str) -> bool:
    match = re.fullmatch(r"(?:[A-Za-z0-9_][A-Za-z0-9._-]*|\[[0-9A-Fa-f:]+\])(?::([0-9]{1,5}))?", address)
    return bool(match and len(address) <= 255 and (not match[1] or 1 <= int(match[1]) <= 65535))


class Profile(BaseModel):
    name: str
    display_name: str = ""
    description: str = ""
    duration_limit: RunDurationLimit | None = None
    adb: AdbConfig = Field(default_factory=AdbConfig)
    # UI suggestions only. Never include these in the device/runner identity.
    adb_address_history: list[str] | None = Field(default=None, max_length=5)
    tasks: list[TaskDefinition] = Field(default_factory=list)
    # 用户主动删除的内置任务 id，避免每次读写又被模板补回来。
    hidden_builtins: list[str] = Field(default_factory=list)

    @field_validator("adb_address_history")
    @classmethod
    def validate_address_history(cls, rows: list[str] | None) -> list[str] | None:
        if not rows:
            return rows
        if len(set(rows)) != len(rows):
            raise ValueError("最近连接地址不能重复。")
        for address in rows:
            if not is_recent_adb_address(address):
                raise ValueError("最近连接地址格式无效。")
        return rows

    @field_validator("display_name")
    @classmethod
    def validate_display_name(cls, value: str) -> str:
        return display_label(value)


class ProfileImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str
    display_name: str = ""
    document: str = Field(min_length=1, max_length=512 * 1024)


class ProfileImportCreate(ProfileImportRequest):
    plan_id: str = Field(pattern=r"^[0-9a-f]{64}$")


class TaskCopyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    target: str = Field(min_length=1, max_length=250)
    task_id: str = Field(min_length=1, max_length=512)


class TaskCopyApply(TaskCopyRequest):
    target_etag: str = Field(pattern=r'^"[0-9a-f]{64}"$')
    position: int = Field(ge=0, lt=128)


class AppendCall(BaseModel):
    task_id: str
    type: str
    params: dict[str, Any]


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[0-9a-f]{32}$")


class BattleStopRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    battle_id: str = Field(pattern=r"^[0-9a-f]{32}$")


class BattleStopView(BaseModel):
    battle_id: str
    waiting: bool


class CopilotProgress(BaseModel):
    """One-based positions within this run's selection. Zero means no file loaded."""
    total: int
    current: int = 0
    phase: Literal["waiting", "loaded", "battle", "settled", "unverified"] = "waiting"
    cleared: list[int] = Field(default_factory=list)


class RunnerStatus(BaseModel):
    state: RunnerStateName = "Idle"
    run_id: str | None = None
    copilot: bool = False
    copilot_progress: CopilotProgress | None = None
    progression_cleanup: dict[str, Any] | None = None
    battle_stop: BattleStopView | None = None
    duration_remaining_seconds: int | None = None
    start_token: str | None = None
    review: dict[str, Any] | None = None
    current_profile: str | None = None
    current_task: str | None = None
    total_tasks: int = 0
    appended_tasks: int = 0
    last_error: str | None = None


class EventRecord(BaseModel):
    ts: str
    level: Literal["debug", "info", "warning", "error"] = "info"
    type: str
    message: str
    detail: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def now(
        cls,
        event_type: str,
        message: str,
        level: Literal["debug", "info", "warning", "error"] = "info",
        detail: dict[str, Any] | None = None,
    ) -> "EventRecord":
        ts = datetime.now(timezone.utc).isoformat()
        return cls(ts=ts, level=level, type=event_type, message=message, detail=detail or {})


class RunRequest(BaseModel):
    profile: Profile | None = None
    profile_name: str | None = None


class ManualQueueRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    profile: Profile
    scope: Literal["all", "single", "from"]
    anchor: str | None
    post_action: Literal["none"] | None
    duration_limit: RunDurationLimit | None = None
    overrides: list[dict[str, Any]]


class ManualQueueRun(ManualQueueRequest):
    plan_id: str = Field(pattern=r"^[0-9a-f]{64}$")


class AdbStatus(BaseModel):
    available: bool = False
    devices: list[str] = Field(default_factory=list)
    message: str = "ADB 未配置"


class RedroidStatus(BaseModel):
    available: bool = False
    container: str = "redroid"
    message: str = "redroid 未启用"


class PostAction(BaseModel):
    type: Literal["none", "exit_game", "stop_redroid", "run_command"] = "none"
    only_if_no_other_maa: bool = False
    command: str = ""
    command_timeout_seconds: int = 60
    command_stop_policy: Literal["skip", "legacy", "manual"] = "skip"

    @model_validator(mode="before")
    @classmethod
    def existing_command(cls, value: Any, info: ValidationInfo) -> Any:
        # Retain the previous immediate-stop behaviour only for enabled commands
        # loaded from disk. It never grants permission for a new battle-stop path.
        if ((info.context or {}).get("from_disk") and isinstance(value, dict)
                and value.get("type") == "run_command" and "command_stop_policy" not in value):
            return {**value, "command_stop_policy": "legacy"}
        return value

    @field_validator("type", mode="before")
    @classmethod
    def retired_action(cls, value: Any, info: ValidationInfo) -> Any:
        # Existing timers must never acquire permission to stop a container.
        if (info.context or {}).get("from_disk") and value in (
            "exit_emulator", "exit_maa", "shutdown", "hibernate", "sleep"
        ):
            return "none"
        return value


class TimerSlot(BaseModel):
    enabled: bool = False
    time: str = "00:00"
    profile_name: str = ""
    snapshot_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    force_start: bool = False
    start_emulator: bool = True
    # datetime.weekday(): Monday=0, Sunday=6. Legacy slots run every day.
    weekdays: list[Annotated[int, Field(strict=True, ge=0, le=6)]] = Field(
        default_factory=lambda: list(range(7))
    )
    once: bool = False
    once_at: str | None = None


class SnapshotChange(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    revision: int = Field(ge=0)
    action: Literal["pin", "sync", "follow"]
    snapshot_id: str | None = Field(pattern=r"^[0-9a-f]{32}$")
    source_etag: str | None = Field(pattern=r'^"[0-9a-f]{64}"$')


class EmulatorLaunchConfig(BaseModel):
    enabled: bool = False
    command: str = ""
    wait_seconds: int = 60


class SchedulerConfig(BaseModel):
    revision: int | None = Field(default=None, ge=0)
    enabled: bool = False
    slots: list[TimerSlot] = Field(default_factory=list)
    post_action: PostAction = Field(default_factory=PostAction)
    emulator_launch: EmulatorLaunchConfig = Field(default_factory=EmulatorLaunchConfig)


class CopilotJob(BaseModel):
    name: str = Field("", max_length=256)
    path: str = ""
    formation: int = Field(0, ge=0, le=4)
    loop_times: int = Field(1, ge=0, le=9999)


class CopilotListItem(BaseModel):
    filename: str
    stage_name: str = ""
    nav_name_override: str | None = None
    is_raid: bool = Field(False, strict=True)


class UserAdditionalOperator(BaseModel):
    name: str
    skill: int = Field(0, ge=0, le=3, strict=True)


class CopilotStartRequest(BaseModel):
    name: str = Field("", max_length=256)
    profile_name: str = ""
    plan_id: str | None = Field(None, pattern=r'^[a-f0-9]{64}$')
    task_type: Literal["Copilot", "SSSCopilot", "ParadoxCopilot"] = "Copilot"
    filename: str = ""
    copilot_list: list[CopilotListItem] = Field(default_factory=list)
    paradox_list: list[str] = Field(default_factory=list, alias="list")
    loop_times: int = Field(1, ge=1, le=9999, strict=True)
    use_sanity_potion: bool = Field(False, strict=True)
    formation: bool = Field(False, strict=True)
    operbox_version: str = Field("", pattern=r"^(?:[0-9a-f]{32})?$")
    formation_index: int = Field(0, ge=0, le=4, strict=True)
    add_trust: bool = Field(False, strict=True)
    ignore_requirements: bool = Field(False, strict=True)
    support_unit_usage: int = Field(0, ge=0, le=3, strict=True)
    support_unit_name: str = ""
    user_additional: list[UserAdditionalOperator] = Field(default_factory=list, max_length=12)

    model_config = ConfigDict(populate_by_name=True)


class CopilotOperatorInfo(BaseModel):
    name: str = ""
    skill: int = 1


class CopilotInfo(BaseModel):
    stage_name: str = ""
    title: str = ""
    details: str = ""
    opers: list[CopilotOperatorInfo] = Field(default_factory=list)
    group_count: int = 0
    action_count: int = 0
    difficulty: int = 0
    minimum_required: str = ""
    source: Literal["local", "prts.plus"] = "local"
    retrieval: Literal["local", "cached", "downloaded", "refreshed"] = "local"
    upstream_id: int | None = None
    rating_level: int | None = None
    uploader: str = ""
    validation: str = ""
    operation_type: str = ""


class CopilotUploadRequest(BaseModel):
    name: str = "copilot.json"
    content: str


class CopilotResolveRequest(BaseModel):
    code: str = Field(max_length=4096)


class CopilotFetchRequest(CopilotResolveRequest):
    refresh: bool = Field(default=False, strict=True)


class CopilotRatingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: int = Field(ge=1, le=999999999)
    rating: Literal["Like", "Dislike"]
    token: str = Field(pattern=r"^[0-9a-f]{32}$")
    confirmed: bool


class CopilotResolveResponse(BaseModel):
    ok: bool
    path: str = ""
    info: CopilotInfo | None = None
    message: str = ""
    rating_action: dict[str, str] | None = None
    retry_id: int | None = None


class ToolRequest(BaseModel):
    tool: str
    params: dict[str, Any] = Field(default_factory=dict)
    profile_name: str = ""


FrameFraction = Annotated[float, Field(strict=True, ge=0, le=1, allow_inf_nan=False)]


class ImageToolRequest(BaseModel):
    image_base64: str = Field(max_length=12_000_000)
    fit: Literal["cover", "contain", "stretch"] = "cover"
    # 旧客户端按布尔值传抖动选项，并依赖整张画布（含白色）都绘制。
    dither: bool | Literal["none", "illustration", "floyd_steinberg", "atkinson"] = False
    paint_white: bool = True
    trim_border: bool = False
    # 去边图上的左上角和等比取景尺寸，旧版默认使用完整画幅。
    view: tuple[FrameFraction, FrameFraction, FrameFraction] = (0, 0, 1)
    brightness: float = Field(default=1, ge=0, le=3)
    contrast: float = Field(default=1, ge=0, le=3)
    saturation: float = Field(default=1, ge=0, le=3)


class AdapterConfig(BaseModel):
    adapter: str = ""
    core_dir: str = ""


class InferenceConfig(BaseModel):
    backend: Literal["default", "cpu", "auto", "webgpu"] = "default"
    device: int = Field(default=0, ge=0, le=128)

    @field_validator("backend", mode="before")
    @classmethod
    def retired_backend(cls, value: Any, info: ValidationInfo) -> Any:
        return "default" if (info.context or {}).get("from_disk") and value == "directml" else value


class RemoteControlConfig(BaseModel):
    enabled: bool = False
    poll_url: str = ""
    report_url: str = ""
    interval_ms: int = Field(default=1000, ge=1000, le=60000)
    user: str = Field(default="", max_length=256)
    device: str = Field(default="", max_length=256)
    profile_name: str = ""


class UpdateConfig(BaseModel):
    startup_update_check: bool = True
    scheduled_update_check: bool = False
    auto_download_update_package: bool = True
    auto_install_update_package: bool = False
    update_channel: Literal["stable", "beta", "alpha"] = "stable"
    update_source: Literal["Github", "MirrorChyan"] = "Github"
    force_github_global_source: bool = False
    mirror_chyan_cdk: str = ""
    proxy_type: str = ""
    proxy: str = ""

    @field_validator("update_source", mode="before")
    @classmethod
    def normalize_update_source(cls, value: Any) -> Any:
        return "Github" if value == "Overseas" else value


class UpdateRequest(BaseModel):
    client_type: str = "Official"


class WebhookNotificationConfig(BaseModel):
    enabled: bool = False
    url: str = ""
    method: Literal["POST", "PUT"] = "POST"
    headers: dict[str, str] = Field(default_factory=dict)
    body_template: str = ""


class NotificationChannel(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex, max_length=64)
    type: Literal["smtp", "telegram", "bark", "gotify", "qmsg", "serverchan", "discord", "dingtalk"]
    enabled: bool = False
    options: dict[str, Any] = Field(default_factory=dict)


class NotificationConfig(BaseModel):
    enabled: bool = False
    send_on_complete: bool = True
    send_on_error: bool = True
    send_on_stopped: bool = False
    send_on_timeout: bool = True
    include_details: bool = True
    send_on_start: bool = False
    send_anomalies: bool = Field(default=False, strict=True)
    quiet_mode: Literal["adaptive", "off", "fixed"] = "adaptive"
    quiet_after_minutes: int = Field(default=30, ge=1, le=11451, strict=True)
    quiet_repeat_minutes: int = Field(default=0, ge=0, le=11451, strict=True)
    send_dispatch: bool = Field(default=False, strict=True)
    send_advance: bool = Field(default=False, strict=True)
    advance_minutes: int = Field(default=5, ge=1, le=1440, strict=True)
    send_daily: bool = Field(default=False, strict=True)
    report_profile: str = Field(default="", max_length=250)
    report_identity: str = Field(default="", pattern=r"^(?:[0-9a-f]{64})?$")
    log_count: int = Field(default=0, ge=0, le=10000)
    log_pattern: str = Field(default="", max_length=200)
    history_lines: int = Field(default=0, ge=0, le=100)
    history_minutes: int = Field(default=0, ge=0, le=10080, strict=True)
    filter_history: bool = Field(default=False, strict=True)
    blacklist: list[str] = Field(default_factory=list)
    channels: list[NotificationChannel] = Field(default_factory=list, max_length=16)
    webhook: WebhookNotificationConfig = Field(default_factory=WebhookNotificationConfig)

    @field_validator("log_pattern")
    @classmethod
    def validate_log_pattern(cls, value: str) -> str:
        import regex
        try:
            regex.compile(value)
        except regex.error as exc:
            raise ValueError("日志触发正则无效") from exc
        return value


class NotificationTestRequest(BaseModel):
    config: NotificationConfig | None = None


class RunnerConfig(BaseModel):
    task_timeout_minutes: int = 0
