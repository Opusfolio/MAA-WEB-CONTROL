"""Small public subset of MaaCore ConnectionInfo. Never forward ADB commands or UUIDs."""
from __future__ import annotations

from typing import Any

_FAILURES = {
    "ConnectFailed": "本次设备连接失败，请检查 ADB 路径、设备地址与授权。",
    "ResolutionError": "无法获取设备分辨率。",
    "ResolutionChanged": "设备分辨率已改变，当前连接失效，请重新连接。",
    "Disconnect": "设备已断开，重连失败。",
    "ScreencapFailed": "设备截图失败，请检查连接和画面。",
    "TouchModeNotAvailable": "当前触控模式不可用，请检查连接设置。",
}
_FIELDS = {
    "ResolutionInfo": ("width", "height"),
    "UnsupportedResolution": ("width", "height"),
    "ResolutionGot": ("width", "height"),
    "ResolutionChanged": ("width", "height"),
    "ScreencapCost": ("min", "avg", "max", "fault_times"),
    "EmulatorFPS": ("fps",),
    "Reconnecting": ("times",),
}
_METHODS = frozenset({"RawByNc", "RawBySocket", "RawWithGzip", "Encode", "ARPS", "ModAvdExtras", "UnknownYet",
                      "MaaLinuxControlUnit"})
_EVENTS = set(_FAILURES) | set(_FIELDS) | {"Connected", "Reconnected", "UuidGot", "FastestWayToScreencap"}


def _measurement(data: dict, legacy: bool = False) -> dict:
    method = data.get("method")
    cost = data.get("cost")
    if legacy:
        method = data.get("method", data.get("way", data.get("screencap", data.get("name"))))
        cost = data.get("cost", data.get("ms", data.get("time")))
    item = {"method": method if isinstance(method, str) and method in _METHODS else "Unknown"}
    if (type(cost) is int and 0 <= cost <= 3_600_000 or isinstance(cost, str) and
            (cost == "???" or len(cost) <= 7 and cost.isascii() and cost.isdecimal() and int(cost) <= 3_600_000)):
        item["cost"] = cost
    return item


def public_connection(data: dict, *, legacy_screenshot: bool = False) -> dict:
    """Both the original callback history and the rendered log use this receipt."""
    what = data.get("what")
    if not isinstance(what, str) or what not in _EVENTS:
        return {}
    inner = data.get("details", data)
    if not isinstance(inner, dict):
        inner = {}
    detail = {k: inner[k] for k in _FIELDS.get(what, ())
              if type(inner.get(k)) is int and 0 <= inner[k] <= 3_600_000}
    # A missing fault count means no failures. A malformed one must not
    # turn a broken measurement into a healthy window.
    if what == "ScreencapCost" and "fault_times" in inner and "fault_times" not in detail:
        detail = {}
    if what == "FastestWayToScreencap":
        detail = _measurement(inner, legacy_screenshot)
        options = inner.get("alternatives")
        if isinstance(options, list):
            detail["alternatives"] = [_measurement(x, legacy_screenshot) for x in options[:16] if isinstance(x, dict)]
    return {"what": what, "details": detail}


class ConnectionDiagnostics:
    """One handle's most recent measurements. Cost callbacks repeat every ten captures."""

    def __init__(self, client_type: str = ""):
        self.client_type = client_type
        self.metrics: dict[str, Any] = {}
        self._fps_band = ""

    def observe(self, receipt: dict) -> tuple[str, str] | None:
        what = receipt.get("what")
        values = receipt.get("details", {})
        if what in ("Disconnect", "ResolutionChanged", "ConnectFailed", "Reconnecting", "Reconnected"):
            self.metrics.clear()
            self._fps_band = ""
        if what in _FAILURES:
            return _FAILURES[what], "ErrorLogBrush"
        if what == "Reconnecting":
            index = values.get("times")
            attempt = f"（第 {index + 1} 次）" if index is not None else ""
            return f"设备连接中断，正在重连{attempt}。", "WarningLogBrush"
        if what == "Reconnected":
            return "设备重连成功。", "SuccessLogBrush"
        if what in ("ResolutionInfo", "UnsupportedResolution"):
            w, h = values.get("width", 0), values.get("height", 0)
            size = f"{w} × {h}" if 0 < w <= 65535 and 0 < h <= 65535 else ""
            if what == "UnsupportedResolution":
                self.metrics.pop("resolution", None)
                return f"设备分辨率{size}不受支持，请使用 16:9 横屏且至少 1280 × 720。", "ErrorLogBrush"
            if size:
                self.metrics["resolution"] = {"width": w, "height": h}
                if self.client_type == "YoStarEN" and (w, h) != (1920, 1080):
                    return f"当前分辨率为 {size}，YoStarEN 需要 1920 × 1080。", "ErrorLogBrush"
        if what == "ScreencapCost":
            low, avg, high = (values.get(k) for k in ("min", "avg", "max"))
            faults = values.get("fault_times", 0)
            # ADB and MaaFw count sub-millisecond captures as successful 0 ms samples.
            if None not in (low, avg, high) and 0 <= low <= avg <= high and 0 <= faults < 30:
                self.metrics["cost"] = {"min": low, "avg": avg, "max": high, "fault_times": faults}
        if what == "EmulatorFPS":
            fps = values.get("fps", 0)
            if not 0 < fps <= 1000:
                return None
            self.metrics["fps"] = fps
            band = "high" if fps > 60 else "normal" if fps == 60 else "low" if fps >= 30 else "critical"
            previous, self._fps_band = self._fps_band, band
            if previous != band and band != "normal":
                tip = "检查是否开启插帧" if fps > 60 else "检查后台降帧设置"
                color = "ErrorLogBrush" if fps < 30 else "WarningLogBrush"
                return f"设备帧率为 {fps} FPS，请{tip}，建议使用 60 FPS。", color
        return None
