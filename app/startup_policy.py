"""A login fragment is a routing hint, not proof of the logged-in account."""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from .resource_paths import normalize_client_type

if TYPE_CHECKING:
    from .models import AppendCall, Profile
    from .run_guard import RunGuard


class RunStopped(RuntimeError):
    """Raised when the run should finish as Stopped instead of Failed."""


def account_value(params: dict) -> Any:
    # In particular, an explicitly cleared canonical field wins over a stale alias.
    return params.get("account_name", params.get("account", ""))


def configured_account(profile: Profile) -> str:
    # Preserve the historical ledger key, including disabled first wake-ups.
    return next((str(account_value(t.params)) for t in profile.tasks if t.type == "StartUp"), "")


def _target(params: dict) -> str:
    value = account_value(params)
    if (not isinstance(value, str) or value != value.strip() or not value.isprintable()
            or (value and not value.strip("* "))):
        raise ValueError("唤醒账号格式无效，请填写可唯一识别的登录名片段或留空。")
    if params.get("switch_account") and not value:
        raise ValueError("切换账号缺少目标，请先检查开始唤醒设置。")
    return value


def validate_switch(wakeups: Iterable[tuple[bool, bool, dict]], client: str) -> None:
    """Each row is (selected, first selected task in the whole queue, params)."""
    rows = list(wakeups)
    for index, (selected, first, params) in enumerate(rows):
        if index and not selected:
            continue  # Later disabled rows neither run nor define ledger identity.
        if not _target(params):
            continue
        if (index or not selected or not first or params.get("enable", True) is not True
                or sum(enabled for enabled, _, _ in rows) != 1):
            raise ValueError("配置了切换账号，须将对应的开始唤醒作为本次首项启用，不能跳过或重复唤醒。")
        server = normalize_client_type(client)
        target = params.get("client_type", server)
        if (server not in {"Official", "Bilibili", "txwy", "YoStarKR"} or not isinstance(target, str)
                or not target or normalize_client_type(target) != server):
            raise ValueError("切换账号仅支持官服、B 服、繁中服和韩服，唤醒区服须与连接区服一致。")
        # An old Korean profile could contain an inert login fragment.
        if server == "YoStarKR" and params.get("kr_switch_enabled") is not True:
            raise ValueError("请在开始唤醒中核对片段并启用韩服换号，或清空片段后再运行。")


def validate_switch_context(profile: Profile | None, source: Profile) -> None:
    """A reduced queue may never borrow the source profile's login or identity."""
    wake = next((t for t in source.tasks if t.type == "StartUp"), None)
    if wake is None:
        return
    target = _target(wake.params)
    if any(t.enabled and t.type == "StartUp" and t is not wake and _target(t.params) for t in source.tasks):
        raise ValueError("其他唤醒也设置了切换账号，请先核对配置。")
    if not target:
        return
    if profile is None:
        raise ValueError("此配置要求本次先换号，不能单独启动工具或作业。请使用包含唤醒的队列。")
    first = next((t for t in profile.tasks if t.type == "StartUp"), None)
    if (first is None or first.id != wake.id or _target(first.params) != target or profile.name != source.name
            or profile.adb != source.adb):
        raise ValueError("不能跳过或替换已配置的换号唤醒，请核对并保存连接和账号设置。")


def validate_switch_calls(profile: Profile, calls: list[AppendCall]) -> None:
    wake = next((t for t in profile.tasks if t.type == "StartUp"), None)
    target = _target(wake.params) if wake else ""
    compiled = [c for c in calls if c.type == "StartUp"]
    if not target and not any(_target(c.params) for c in compiled):
        return
    if (not target or len(compiled) != 1 or compiled[0] is not calls[0] or calls[0].task_id != wake.id
            or calls[0].params.get("account_name") != target or calls[0].params.get("enable", True) is not True
            or calls[0].params.get("client_type") != normalize_client_type(profile.adb.client_type)):
        raise ValueError("换号唤醒与编译后的首项不一致，已停止派发。")


def switching(calls: list[AppendCall]) -> bool:
    return bool(calls and calls[0].type == "StartUp" and calls[0].params.get("account_name"))


def allow_post_action(calls: list[AppendCall], status: str, *, stopped: bool, errors: bool) -> bool:
    if switching(calls):
        # A successful switch on its own is not a request to shut down the device.
        return (status == "Completed" and not stopped and not errors
                and any(c.params.get("enable", True) is not False for c in calls[1:]))
    if any(c.type == "Infrast" and c.params.get("mode") == 10000 and c.params.get("enable") is not False for c in calls):
        # A late review failure (including a host-clock rollover) is not approval
        # to shut down the machine or run a command.
        return status == "Completed" and not stopped and not errors
    return not (calls and calls[0].params.get("auto_update_game") is True and status != "Completed")


def _bounded(value: Any, minimum: int, maximum: int, fallback: int) -> int:
    try:
        return max(minimum, min(maximum, int(value)))
    except (TypeError, ValueError, OverflowError):
        return fallback


@dataclass(frozen=True, repr=False)
class StartupRetryConfig:
    attempts: int
    auto_update_game: bool
    switch_account: bool
    command_a: str
    wait_a_seconds: int
    command_b: str
    wait_b_seconds: int

    @classmethod
    def from_params(cls, params: dict) -> StartupRetryConfig:
        return cls(
            attempts=_bounded(params.get("startup_retry_times"), 1, 10, 1),
            auto_update_game=params.get("auto_update_game") is True,
            switch_account=bool(params.get("account_name")),
            command_a=str(params.get("startup_retry_command_a") or ""),
            wait_a_seconds=_bounded(params.get("startup_retry_wait_a_seconds"), 0, 3600, 60),
            command_b=str(params.get("startup_retry_command_b") or ""),
            wait_b_seconds=_bounded(params.get("startup_retry_wait_b_seconds"), 0, 3600, 60),
        )

    @property
    def require_receipt(self) -> bool:
        return self.auto_update_game or self.switch_account


async def run_startup_attempts(cfg: StartupRetryConfig, *, guard: RunGuard, timeout: float,
                               stopped: Callable[[], bool], run: Callable[[int, bool], Awaitable[str]],
                               recover: Callable[[int], Awaitable[None]]) -> str:
    """Only an explicit ordinary chain failure can lead to a recovery command."""
    for attempt in range(1, cfg.attempts + 1):
        guard.check()
        if stopped():
            raise RunStopped("开始唤醒已停止。")
        try:
            if cfg.require_receipt:
                status = await asyncio.wait_for(run(attempt, True), timeout=timeout)
            else:
                status = await run(attempt, False)
        except TimeoutError as exc:
            guard.protect("timeout")
            raise RuntimeError("游戏资源更新或登录超时，已取消后续任务。") from exc
        guard.check()
        if stopped() or status == "Stopped":
            raise RunStopped("开始唤醒已停止。")
        if status == "Completed":
            return status
        if status != "Failed":
            guard.protect("missing_receipt")
            guard.check()
        if attempt < cfg.attempts:
            await recover(attempt)
    if cfg.switch_account:
        raise RuntimeError("换号唤醒未成功，已取消后续任务和后置动作，请核对登录状态。")
    if cfg.auto_update_game:
        raise RuntimeError("未确认游戏资源更新及唤醒成功，停止后续任务；请检查网络或客户端版本。")
    return "Failed"  # Legacy unguarded retry policy continues and reports a partial error.
