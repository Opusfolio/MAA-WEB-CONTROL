import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from app.events import EventBus
from app.mapper import TaskMappingError, profile_to_append_calls
from app.models import Profile
from app.options import has_korean_blackflow_resources
from app.runner import MaaRunnerService, _check_core_features


PREFIX = "BlackFlow@Roguelike@"
KR = "resource/global/YoStarKR/resource"


class KoreanBlackFlowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.profile = Profile(name="kr", adb={"client_type": "YoStarKR"}, tasks=[{
            "type": "Roguelike", "id": "kr-rogue", "enabled": True,
            "params": {"theme": "黑流树海", "mode": 0, "kr_blackflow_enabled": True}}])
        self.params = self.profile.tasks[0].params
        self.adapter = SimpleNamespace(_core_dir=self.root)
        self.runner = MaaRunnerService(self.adapter, EventBus())
        self.template = self.root / KR / "template/Roguelike/BlackFlow" / (PREFIX + "StartAction.png")
        self.template.parent.mkdir(parents=True)
        self.template.write_bytes(b"\x89PNG\r\n\x1a\n")
        self.nodes = {name: {"text": ["원류"]} for name in ("SelectTheme", "CheckLevel", "NextLevel")}
        self.nodes["StartAction"] = {"template": self.template.name}
        for key in ("MapNodeName", "MovePreviewDisplayedName"):
            self.nodes[key] = {"ocrReplace": [["작전", "作战"], ["긴급작전", "紧急作战"], ["우연한만남", "不期而遇"]]}
        self.nodes["MovementPanelTitle"] = {"ocrReplace": [["이동방식선택", "选择移动方式"]]}
        self.write(self.nodes)

    def write(self, nodes, cache=False):
        path = (self.root / "cache" if cache else self.root) / KR / "tasks/Roguelike/BlackFlow.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({PREFIX + k: v for k, v in nodes.items()}), encoding="utf-8")
        return path

    def test_only_explicit_korean_opt_in_and_no_extra_native_fields(self):
        self.params.pop("kr_blackflow_enabled")
        for value in (None, "true", 1, False):
            if value is not None:
                self.params["kr_blackflow_enabled"] = value
            with self.assertRaisesRegex(TaskMappingError, "启用韩服黑流"):
                profile_to_append_calls(self.profile)
        self.params["kr_blackflow_enabled"] = True
        for client in ("YoStarJP", "YoStarEN", "txwy"):
            self.profile.adb.client_type = client
            with self.assertRaisesRegex(TaskMappingError, "暂不支持"):
                profile_to_append_calls(self.profile)
        for client in ("Official", "Bilibili", "YoStarKR"):
            self.profile.adb.client_type = client
            for mode in (0, 1, 30001, 30003):
                self.params["mode"] = mode
                call, = profile_to_append_calls(self.profile)
                self.assertEqual((call.params["theme"], call.params["mode"]), ("BlackFlow", mode))
                self.assertNotIn("kr_blackflow_enabled", call.params)

    def test_preview_and_connected_core_recheck(self):
        preview = str(self.runner.preview(self.profile))
        self.assertIn("实验性", preview)
        self.assertIn("连接后", preview)
        calls = profile_to_append_calls(self.profile)
        def check():
            return _check_core_features(calls, self.adapter, connected=True, client_type="YoStarKR")
        with self.assertRaisesRegex(TaskMappingError, "v6.24.0"):
            check()
        self.adapter._asst_cls = SimpleNamespace(get_version=lambda: "v6.23.5")
        with self.assertRaisesRegex(TaskMappingError, "v6.24.0"):
            self.runner.preview(self.profile)
        self.adapter._asst_cls.get_version = lambda: "v6.24.0"
        self.assertEqual(check(), "")
        self.template.write_bytes(b"broken")
        with self.assertRaisesRegex(TaskMappingError, "地图导航"):
            check()
        self.template.unlink()
        with self.assertRaisesRegex(TaskMappingError, "地图导航"):
            self.runner.preview(self.profile)
        self.profile.adb.client_type = "Official"
        self.assertNotIn("韩服", str(self.runner.preview(self.profile)))

    def test_broken_or_stale_overlay_does_not_fall_back_to_old_mapping(self):
        for key in self.nodes:
            self.write({key: None}, cache=True)
            self.assertFalse(has_korean_blackflow_resources(self.root, 0), key)
        for entry in ([], ["작전"], [[{}, []]], [["战斗", "作战"]], [["작전", "作战"]]):
            self.write({"MapNodeName": {"ocrReplace": entry}}, cache=True)
            self.assertFalse(has_korean_blackflow_resources(self.root, 0))
        self.write({"SelectTheme": {"text": ["黑流"]}}, cache=True)
        self.assertFalse(has_korean_blackflow_resources(self.root, 0))
        path = self.write({"SelectTheme": {"text": ["스택"]}}, cache=True)
        self.assertTrue(has_korean_blackflow_resources(self.root, 1))
        path.write_text("{", encoding="utf-8")
        self.assertFalse(has_korean_blackflow_resources(self.root, 0))

    def test_strategy_specific_requirements_and_skipped_runs(self):
        self.params["mode"] = 30001
        with self.assertRaisesRegex(TaskMappingError, "策略识别"):
            self.runner.preview(self.profile)
        self.write({"CultivateHarvestItems": {"ocrReplace": [["강보", name] for name in (
            "襁褓中的猫", "襁褓羽蛇", "襁褓中的狗", "襁褓三头犬")]}}, cache=True)
        self.assertTrue(has_korean_blackflow_resources(self.root, 30001))
        self.assertFalse(has_korean_blackflow_resources(self.root, 30003))
        self.params.update(mode=30003, starts_count=0)
        self.assertEqual(profile_to_append_calls(self.profile), [])
