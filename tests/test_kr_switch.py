import json
import tempfile
import unittest
from pathlib import Path

from app.manual_queue import ManualQueueError, prepare_manual
from app.mapper import TaskMappingError, task_to_append_call
from app.models import Profile
from app.options import has_korean_switch_resources
from app.queue_rules import validate_compiled_calls, validate_queue_source
from app.runner import _check_core_features


class KoreanSwitchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.relative = "resource/global/YoStarKR/resource/tasks/tasks.json"
        self.nodes = {key: {"roi": [100, 100, 50, 50]} for key in (
            "AccountManagerYostar", "AccountManagerListAccount", "AccountManagerLoginButton",
            "AccountCurrentOCR", "StartUpNotification", "YostarStartToWakeUp")}
        self.nodes["YostarStartToWakeUp"]["next"] = ["LoginOther"]
        self.nodes["LoginOther"] = {"next": ["AccountManagerYostar"]}
        self.profile = Profile(name="kr", adb={"client_type": "YoStarKR"}, tasks=[{
            "id": "wake", "type": "StartUp", "enabled": True,
            "params": {"client_type": "韩服 (YostarKR)", "account": "private-alias", "kr_switch_enabled": True}}])
        self.wake = self.profile.tasks[0]

    def write(self, data, cache=False):
        path = (self.root / "cache" if cache else self.root) / self.relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")

    def test_legacy_accounts_are_inert_without_explicit_activation(self):
        self.wake.params.pop("kr_switch_enabled")
        for flag in (None, False, 1, "true"):
            if flag is not None:
                self.wake.params["kr_switch_enabled"] = flag
            with self.assertRaisesRegex(ValueError, "启用韩服换号") as caught:
                validate_queue_source(self.profile)
            self.assertNotIn("private-alias", str(caught.exception))
            raw = self.profile.model_dump()
            with self.assertRaises(ManualQueueError):
                prepare_manual(raw, raw, "all", None, [])
        self.wake.params["account_name"] = ""
        validate_queue_source(self.profile)
        wake = task_to_append_call(self.wake)
        self.assertEqual(wake.params["account_name"], "")
        self.assertNotIn("kr_switch_enabled", wake.params)
        self.assertEqual(_check_core_features([wake], None, connected=True, source=self.root), "")

    def test_activation_preserves_client_target_and_first_wakeup_guards(self):
        validate_queue_source(self.profile)
        raw = self.profile.model_dump()
        prepare_manual(raw, raw, "all", None, [])
        wake = task_to_append_call(self.wake)
        self.assertEqual(wake.params["client_type"], "YoStarKR")
        self.assertEqual(wake.params["account_name"], "private-alias")
        self.assertNotIn("kr_switch_enabled", wake.params)
        validate_compiled_calls(self.profile, [wake], has_ledger=True)
        with self.assertRaises(ValueError):
            validate_compiled_calls(self.profile, [], has_ledger=True)
        self.profile.adb.client_type = "Official"
        with self.assertRaisesRegex(ValueError, "区服"):
            validate_queue_source(self.profile)

    def test_effective_resources_are_checked_at_preview_and_after_connect(self):
        wake = task_to_append_call(self.wake)
        for connected in (False, True):
            with self.assertRaisesRegex(TaskMappingError, "韩服资源"):
                _check_core_features([wake], None, connected=connected, source=self.root)
        self.write(self.nodes)
        self.assertEqual(_check_core_features([wake], None, connected=False, source=self.root), "")
        for bad in (None, "invalid", [1, 0, 0, 1], [0, 0, True, 1], [1200, 0, 100, 1]):
            self.write({"YostarStartToWakeUp": {"roi": bad}}, cache=True)
            with self.assertRaisesRegex(TaskMappingError, "韩服资源"):
                _check_core_features([wake], None, connected=True, source=self.root)
        self.write({"LoginOther": {"next": ["wrong"]}}, cache=True)
        self.assertFalse(has_korean_switch_resources(self.root))
        self.write({"StartUpNotification": {"text": ["확인"]}}, cache=True)
        self.assertTrue(has_korean_switch_resources(self.root))
        for key in ("StartUpNotification", "YostarStartToWakeUp", "AccountCurrentOCR", "LoginOther"):
            self.write({k: v for k, v in self.nodes.items() if k != key})
            self.assertFalse(has_korean_switch_resources(self.root), key)
