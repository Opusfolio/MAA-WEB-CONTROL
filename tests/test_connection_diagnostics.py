"""ConnectionInfo replay. No native calls or device I/O."""
import asyncio
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from app.connection_diagnostics import ConnectionDiagnostics
from app.events import EventBus
from app.logs import MaaLogService
from app.maa_adapter import OfficialMaaAdapter
from app.models import Profile


class DiagnosticsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.bus = EventBus()
        self.logs = MaaLogService(self.bus)
        self.adapter = OfficialMaaAdapter(Path(temp.name), Path(temp.name), python_dir=None,
                                          events=self.bus, log_service=self.logs)
        self.adapter._asst = object()
        self.adapter._connected = True

    def emit(self, what, **info):
        self.adapter._handle_callback(2, json.dumps({
            "what": what, "uuid": "HIDDEN", "why": "HIDDEN",
            "details": {"adb": "HIDDEN", "address": "HIDDEN", "cmd": "HIDDEN", **info},
        }).encode())

    @property
    def items(self):
        return [i for c in self.logs.cards() for i in c["items"]]

    def test_reconnection_numbers_fatality_and_privacy(self):
        self.emit("FastestWayToScreencap", method="HIDDEN", cost=17, alternatives=[
            {"method": "Encode", "cost": "???"}, {"method": "HIDDEN", "cost": "HIDDEN"}])
        self.assertEqual(self.adapter.screenshot_benchmark["method"], "Unknown")
        self.emit("ResolutionInfo", width=1920, height=1080)
        self.emit("Reconnecting", times=0)
        self.assertIn("第 1 次", self.items[-1]["content"])
        self.assertIsNone(self.adapter.screenshot_benchmark)
        self.assertEqual(self.adapter.connection_metrics, {})
        self.emit("Reconnecting", times=True)
        self.assertNotIn("第", self.items[-1]["content"])
        self.emit("Reconnected")
        self.assertTrue(self.adapter.is_connected)
        self.assertEqual(self.items[-1]["color_key"], "SuccessLogBrush")
        self.emit("Disconnect")
        self.assertEqual(self.adapter.uncertain_reason, "disconnected")
        self.assertFalse(self.adapter.is_connected)
        self.assertNotIn("HIDDEN", repr((self.adapter.callback_events, self.bus.recent(), self.logs.cards())))

    def test_cost_is_a_snapshot_without_log_spam(self):
        self.emit("ScreencapCost", min=7, avg=15, max=32, fault_times=2)
        self.assertEqual(self.adapter.connection_metrics["cost"]["fault_times"], 2)
        self.emit("ScreencapCost", min=7, avg=12, max=32)
        metrics = self.adapter.connection_metrics
        self.assertEqual(metrics["cost"]["fault_times"], 0)
        metrics["cost"]["avg"] = 9
        for value in (True, -1, "17", None, 40):
            self.emit("ScreencapCost", min=7, avg=value, max=32)
        self.assertEqual(self.adapter.connection_metrics["cost"]["avg"], 12)
        self.assertEqual(self.items, [])

    def test_screenshot_thresholds_and_unknown_cost_never_uses_alternative(self):
        for cost, color in [(0, "Trace"), ("400", "Trace"), (401, "Warning"), ("800", "Warning"),
                            (1000, "Warning"), ("???", "Error"), (True, "Error"), (-1, "Error"),
                            ("3600001", "Error"), (None, "Error")]:
            self.emit("FastestWayToScreencap", method="Encode", cost=cost,
                      alternatives=[{"method": "RawBySocket", "cost": 5}])
            self.assertEqual(self.items[-1]["color_key"], color + "LogBrush")
            if cost == 1000:
                self.assertIn("1,000ms", self.items[-1]["content"])
            if color == "Error":
                self.assertIn("测速不可用", self.items[-1]["content"])
                self.assertEqual(self.adapter.screenshot_benchmark["cost"], "???")
        self.emit("FastestWayToScreencap", time=15, alternatives=[{"method": "Encode", "cost": 10}])
        benchmark = self.adapter.screenshot_benchmark
        self.assertEqual((benchmark["method"], benchmark["cost"]), ("Unknown", "???"))
        self.assertEqual(benchmark["alternatives"], [{"method": "Encode", "cost": 10}])
        self.assertIsNone(self.adapter.uncertain_reason)
        self.assertTrue(self.adapter.is_connected)

    def test_legacy_screenshot_callback_uses_the_same_public_fields(self):
        payload = {"event": "FastestWayToScreencap", "taskchain": "HIDDEN", "details": {
            "way": "RawBySocket", "ms": "501", "cmd": "HIDDEN",
            "alternatives": [{"name": "HIDDEN", "time": "HIDDEN"}] * 25,
        }}
        self.adapter._handle_callback(20003, json.dumps(payload).encode())
        benchmark = self.adapter.screenshot_benchmark
        self.assertEqual((benchmark["method"], benchmark["cost"]), ("RawBySocket", "501"))
        self.assertEqual(benchmark["alternatives"], [{"method": "Unknown"}] * 16)
        self.assertEqual(self.items[-1]["color_key"], "WarningLogBrush")
        self.assertNotIn("HIDDEN", repr((self.adapter.callback_events, self.bus.recent(), self.logs.cards())))

    def test_zero_ms_success_replaces_old_window_and_linux_method_is_allowlisted(self):
        self.emit("FastestWayToScreencap", method="MaaLinuxControlUnit", cost=0)
        self.assertEqual(self.adapter.screenshot_benchmark, {
            "kind": "screenshot", "method": "MaaLinuxControlUnit", "cost": 0})
        self.assertIn("0ms (MaaLinuxControlUnit)", self.items[-1]["content"])
        self.emit("FastestWayToScreencap", method="/private/MaaLinuxControlUnit", cost=1)
        self.assertEqual(self.adapter.screenshot_benchmark["method"], "Unknown")
        self.emit("ScreencapCost", min=2, avg=4, max=6)
        self.emit("ScreencapCost", min=0, avg=1, max=3, fault_times=2)
        expected = {"min": 0, "avg": 1, "max": 3, "fault_times": 2}
        self.assertEqual(self.adapter.connection_metrics["cost"], expected)
        for faults in (True, -1, 30, "3", None, 4_000_000):
            self.emit("ScreencapCost", min=0, avg=0, max=0, fault_times=faults)
            self.assertEqual(self.adapter.connection_metrics["cost"], expected)
        self.emit("ScreencapCost", min=0, avg=0, max=0, fault_times=29)
        self.assertEqual(self.adapter.connection_metrics["cost"], {"min": 0, "avg": 0, "max": 0, "fault_times": 29})

    def test_fps_transitions_and_resolution_failures(self):
        self.adapter._connection_diagnostics = ConnectionDiagnostics("YoStarEN")
        self.emit("ResolutionInfo", width=1920, height=1080)
        self.emit("EmulatorFPS", fps=60)
        self.assertEqual(self.items, [])
        self.emit("ResolutionInfo", width=1280, height=720)
        self.assertIn("YoStarEN", self.items[-1]["content"])
        for fps in [0, 58, 30, 23, 60, 90, 120]:
            self.emit("EmulatorFPS", fps=fps)
        self.assertEqual([i["color_key"] for i in self.items[1:]],
                         ["WarningLogBrush", "ErrorLogBrush", "WarningLogBrush"])
        self.assertEqual(self.adapter.connection_metrics["fps"], 120)
        self.emit("UnsupportedResolution", width=720, height=1280)
        self.assertIn("16:9", self.items[-1]["content"])
        for event in ("ScreencapFailed", "ResolutionError", "TouchModeNotAvailable", "ConnectFailed"):
            self.emit(event)
            self.assertEqual(self.items[-1]["color_key"], "ErrorLogBrush")
            self.assertIsNone(self.adapter.uncertain_reason)
        self.emit("ResolutionChanged", width=720, height=1280)
        self.assertEqual(self.adapter.uncertain_reason, "disconnected")

    async def test_new_handle_drops_old_metrics_frame_and_callbacks(self):
        self.emit("EmulatorFPS", fps=60)
        previous = self.adapter._generation
        waiting = asyncio.Event()
        started = asyncio.Event()

        async def frame(_):
            started.set()
            await waiting.wait()
            return b"old"

        self.adapter._read_image = frame
        pending = asyncio.create_task(self.adapter.get_image())
        await asyncio.wait_for(started.wait(), timeout=2)
        self.adapter._connect_with_retry = AsyncMock(return_value=True)
        await self.adapter.connect(Profile(name="daily"))
        waiting.set()
        self.assertIsNone(await pending)
        self.adapter._handle_callback(2, {"what": "EmulatorFPS", "details": {"fps": 50}}, generation=previous)
        self.assertEqual(self.adapter.connection_metrics, {})

    @unittest.skipUnless(shutil.which("node"), "Node.js required")
    def test_manual_test_summary_and_concurrent_clicks(self):
        script = Path("web/views/settings/sections/connection.js").read_text(encoding="utf-8") + r"""
const assert = require("node:assert/strict");
const result = {getAttribute(k){return this[k]},setAttribute(k,v){this[k]=v},removeAttribute(k){delete this[k]}};
const document = {getElementById: () => result};
let calls = 0;
const api = async () => (++calls === 1 ? {ok:true, metrics:{resolution:{width:1920,height:1080}, fps:34,
  cost:{min:2,avg:4,max:6,fault_times:1}},benchmark:{method:"Encode",cost:3}} : {ok:false,message:"断开"});
(async () => {
  assert.deepEqual(formatConnectionMetrics(), []);
  assert.equal(formatScreenshotBenchmark(null),"");
  assert.equal(formatScreenshotBenchmark({method:"Encode",cost:0}),"核心最快方式 Encode 0 ms");
  assert(!formatScreenshotBenchmark({method:"Encode",cost:"400"}).includes("偏慢"));
  assert(formatScreenshotBenchmark({method:"Encode",cost:401}).includes("偏慢"));
  assert(formatScreenshotBenchmark({method:"Encode",cost:"1050"}).includes("1,050 ms"));
  for(const cost of [undefined, "", "???", false, -1, 2.3, "3600001", "2ms"])
    assert.equal(formatScreenshotBenchmark({method:"Encode",cost}),"核心截图测速不可用");
  assert.deepEqual(formatConnectionMetrics({fps:-1,cost:{min:12,avg:8,max:9}}), []);
  assert.deepEqual(formatConnectionMetrics({fps:0,cost:{min:0,avg:0,max:0}}), ["近期截图平均 0 ms（0–0 ms）"]);
  assert.deepEqual(formatConnectionMetrics({cost:{min:0,avg:1,max:3,fault_times:2}}),
    ["近期截图平均 1 ms（0–3 ms）","近期截图失败 2 次"]);
  for (const bad of [{min:-1},{avg:"0"},{max:3600001},{fault_times:30},{fault_times:false}])
    assert.deepEqual(formatConnectionMetrics({cost:{min:0,avg:0,max:0,...bad}}), []);
  await Promise.all([runSettingsScreenshotTest(),runSettingsScreenshotTest()]);
  assert.equal(calls,1);
  for (let t of ["请求往返","Encode 3 ms","1920 × 1080","34 FPS","平均 4 ms","失败 1 次"])
    assert.ok(result.textContent.includes(t),result.textContent);
  await runSettingsScreenshotTest();
  assert.equal(result.textContent,"截图失败: 断开");
})().catch(e=>{ console.error(e); process.exitCode=1; });
"""
        subprocess.run(["node", "-e", script], check=True, encoding="utf-8")
