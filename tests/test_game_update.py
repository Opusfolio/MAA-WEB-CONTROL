import json
import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from app.game_update import load_game_update


ENTRY = "StartUp@StartUpThemes"
BASE = ["GameStart", "MainThemes#next", "CloseAnnos#next", "OfflineConfirm", "GameStartUpdateOCR"]


def write_tasks(root, tasks, filename="tasks/tasks.json"):
    path = root / "resource" / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(tasks, ensure_ascii=False), encoding="utf-8-sig")
    return path


class GameUpdateTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.core = Path(tmp.name) / "core"
        self.user = Path(tmp.name) / "user"
        self.source = write_tasks(self.core, {"StartUpThemes": {"next": BASE}})
        self.asst = Mock()
        self.asst.load.side_effect = self.capture
        self.resources = []

    def capture(self, core_dir, *, incremental_path):
        self.assertEqual(core_dir, self.core)
        self.assertEqual(incremental_path.parent, self.user)
        path = incremental_path / "resource" / "tasks" / "tasks.json"
        self.resources.append(json.loads(path.read_text(encoding="utf-8")))
        return True

    def load(self, enabled, client="Official"):
        return load_game_update(self.asst, self.core, self.user, enabled, client_type=client)

    def test_two_separate_ocr_regions_before_the_only_click_then_wait(self):
        before = self.source.read_bytes()
        self.assertTrue(self.load(True))
        tasks, = self.resources
        self.assertTrue(all(name.startswith("StartUp@") for name in tasks))
        prompt_name, *original = tasks[ENTRY]["next"]
        self.assertEqual(original, [f"StartUp@{name}" for name in BASE])
        prompt = tasks[prompt_name]
        confirm_name, = prompt["next"]
        self.assertNotIn(confirm_name, tasks[ENTRY]["next"])
        confirm = tasks[confirm_name]
        self.assertEqual(prompt["algorithm"], confirm["algorithm"])
        self.assertEqual(prompt["algorithm"], "OcrDetect")
        self.assertEqual(prompt["text"], ["检测到新的资源包"])
        self.assertEqual(prompt["action"], "DoNothing")
        self.assertEqual(confirm["text"], ["需要更新后才能进行游戏"])
        self.assertLess(prompt["roi"][0] + prompt["roi"][2], confirm["roi"][0])
        self.assertEqual([name for name, node in tasks.items() if node.get("action", "").startswith("Click")], [confirm_name])
        self.assertEqual(confirm["action"], "ClickRect")
        self.assertEqual(confirm["specificRect"], [839, 491, 8, 8])
        self.assertEqual(confirm["maxTimes"], 1)
        self.assertEqual(confirm["exceededNext"], original)
        wait_name, resume = confirm["next"]
        self.assertEqual(resume, f"{ENTRY}#next")
        self.assertEqual(tasks[wait_name]["action"], "DoNothing")
        self.assertEqual(tasks[wait_name]["text"], ["正在获取更新"])
        self.assertEqual(tasks[wait_name]["next"], ["#self", resume])
        self.assertEqual(self.source.read_bytes(), before)
        self.assertEqual(list(self.core.rglob("*.json")), [self.source])
        self.assertEqual(list(self.user.iterdir()), [])

    def test_cache_priority_and_explicit_disarm_after_enabling(self):
        cache = self.core / "cache"
        write_tasks(cache, {"StartUpThemes": {"next": ["OldLayout"]}}, "tasks.json")
        write_tasks(cache, {"StartUpThemes": {"next": ["BiliNotification", *BASE]}})
        self.assertTrue(self.load(True, "Bilibili"))
        self.assertEqual(self.resources[0][ENTRY]["next"][1], "StartUp@BiliNotification")
        write_tasks(cache, {"StartUpThemes": {"next": ["NewLayout", *BASE]}})
        self.assertTrue(self.load(False))
        on, off = self.resources
        self.assertEqual(off[ENTRY]["next"], [f"StartUp@{name}" for name in ["NewLayout", *BASE]])
        for name in on.keys() - {ENTRY}:
            self.assertEqual(off[name]["action"], "DoNothing")
            self.assertEqual(off[name]["next"], [])

    def test_disable_after_switch_reads_current_regional_chain(self):
        write_tasks(self.core / "cache", {"Unrelated": {}})
        for root, first in ((self.core, "Regional"), (self.core / "cache", "RegionalCache")):
            write_tasks(root / "resource/global/YoStarKR", {"StartUpThemes": {"next": [first, *BASE]}})
        self.assertTrue(self.load(True))
        self.assertTrue(self.load(False, "YoStarKR"))
        self.assertEqual(self.resources[-1][ENTRY]["next"][0], "StartUp@RegionalCache")

    def test_invalid_or_unsupported_inputs_never_load(self):
        for value in (1, "true", None):
            self.assertFalse(self.load(value))
        for client in ("", "unknown", "txwy", "YoStarJP", "YoStarKR", "YoStarEN"):
            self.assertFalse(self.load(True, client))
        self.assertFalse(self.load(False, "../untrusted"))
        with self.assertLogs("app.game_update", level="WARNING"):
            self.assertFalse(load_game_update(self.asst, self.core, self.core / "data", True))
        self.assertFalse((self.core / "data").exists())
        self.asst.load.assert_not_called()

    def test_malformed_or_ambiguous_tasks_do_not_fall_back_to_clicking(self):
        malformed = [None, [], "GameStart", [*BASE, ""], [*BASE, 42], [*BASE, "StartUpThemes#next"],
                     [*BASE, "Other@GameStart"], [*BASE, "(A+B)#next"], ["GameStart"]]
        with self.assertLogs("app.game_update", level="WARNING"):
            for names in malformed:
                with self.subTest(names=names):
                    write_tasks(self.core / "cache", {"StartUpThemes": {"next": names}})
                    self.assertFalse(self.load(True))
            write_tasks(self.core / "cache", {ENTRY: {"next": BASE}})
            self.assertFalse(self.load(True))
            write_tasks(self.core / "cache", {"StartUpThemes": {"next": BASE}})
            write_tasks(self.core, {})
            self.assertFalse(self.load(True))
            self.source.write_text("{", encoding="utf-8")
            self.assertFalse(self.load(True))
        self.asst.load.assert_not_called()

    def test_failed_incremental_load_is_not_treated_as_success(self):
        self.asst.load.side_effect = None
        self.asst.load.return_value = False
        self.assertFalse(self.load(True))
        self.assertFalse(self.load(False))
        self.assertEqual(list(self.user.iterdir()), [])

    @unittest.skipUnless(shutil.which("node"), "node is not available")
    def test_frontend_opt_in_and_switching_clients(self):
        script = r"""
const assert = require('node:assert/strict'), vm = require('node:vm'), fs = require('node:fs');
const fields = {}, ctx = vm.createContext({ $: id => fields[id] || null });
for (const file of ['web/tasks/index.js', 'web/tasks/startup.js']) {
  vm.runInContext(fs.readFileSync(file, 'utf8'), ctx);
}
function toggle(p) { return ctx.renderStartUpGeneral(p, String).match(/id="auto_update_game"[^>]*>/)[0]; }
assert.doesNotMatch(toggle({}), /checked|disabled/);
assert.doesNotMatch(toggle({auto_update_game: 'true'}), /checked/);
assert.match(toggle({client_type:'Bilibili',auto_update_game:true}), /checked/);
assert.match(toggle({client_type:'YoStarJP',auto_update_game:true}), /disabled/);
assert.doesNotMatch(toggle({client_type:'YoStarJP',auto_update_game:true}), /checked/);
assert.equal('auto_update_game' in ctx.collectStartUpParams(), false); // advanced tab
fields.paramClientType = {value:'Official'};
fields.auto_update_game = {checked:true};
assert.equal(ctx.collectStartUpParams().auto_update_game, true);
fields.paramClientType.value = 'txwy';
assert.equal(ctx.collectStartUpParams().auto_update_game, false);
assert.equal(fields.auto_update_game.disabled, true);
fields.paramClientType.value = 'Bilibili';
assert.equal(ctx.collectStartUpParams().auto_update_game, false);
assert.equal(fields.auto_update_game.disabled, false);
"""
        subprocess.run(["node", "-e", script], cwd=Path(__file__).resolve().parents[1], check=True, timeout=15)
