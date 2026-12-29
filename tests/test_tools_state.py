import shutil
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch

from app.tools_state import read_tools_state, record_depot, write_tools_state


ROOT = Path(__file__).resolve().parents[1]
STAMP = "2026-01-01T08:00:00+08:00"


class ToolsStateTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "data/tools_state.json"

    def read(self, identity="A"):
        return read_tools_state(self.root, identity=identity)

    def test_legacy_api_whitelist_and_isolation(self):
        self.assertEqual(read_tools_state(self.root), {})
        self.assertEqual(write_tools_state(self.root, {"evil": 1, "depot": {"items": []}}), {"depot": {"items": []}})
        legacy = {"items": [{"itemId": "30011", "count": 5}], "synced_at": "12:30:02"}
        write_tools_state(self.root, {"depot": legacy})
        write_tools_state(self.root, {"operbox": {"own": [{"name": "阿米娅"}]}})
        self.assertEqual(self.read(), {})
        self.assertTrue(record_depot(self.root, "A", "run:1", {"30011": 7}, STAMP))
        self.assertTrue(record_depot(self.root, "B", "run:1", {"30011": 9}, STAMP))
        self.assertEqual(self.read("B")["depot"]["items"][0]["count"], 9)
        self.assertNotIn("previous", self.read("B")["depot"])
        self.assertEqual(self.read("C"), {})
        result = write_tools_state(self.root, {
            "_profiles": {"B": {}}, "depot": legacy, "recruit": {"tags": ["医疗"]},
        }, identity="A")
        self.assertEqual(set(result), {"depot", "recruit"})
        self.assertEqual(result["depot"]["items"][0]["count"], 7)
        self.assertNotIn("recruit", self.read("B"))
        self.assertEqual(read_tools_state(self.root), {"depot": legacy, "operbox": {"own": [{"name": "阿米娅"}]}})

    def test_last_two_complete_scans_keep_equal_results_but_not_replays(self):
        self.assertTrue(record_depot(self.root, "A", "run:1", {"30011": 5}, STAMP, item_names={"30011": "源岩"}))
        first = self.read()["depot"]
        self.assertEqual(first["items"], [{"itemId": "30011", "count": 5, "itemName": "源岩"}])
        self.assertNotIn("previous", first)
        self.assertTrue(record_depot(self.root, "A", "run:2", first["items"], STAMP))
        second = self.read()["depot"]
        self.assertEqual(second["previous"], first)
        self.assertTrue(record_depot(self.root, "A", "run:3", {"other": 0}, STAMP))
        latest = self.read()["depot"]
        self.assertEqual(latest["previous"]["scan_id"], "run:2")
        self.assertNotIn("previous", latest["previous"])
        with patch("app.tools_state.os.replace") as replace:
            for scan in ("run:1", "run:2", "run:3"):
                self.assertFalse(record_depot(self.root, "A", scan, {"other": 42}, STAMP))
            self.assertFalse(record_depot(self.root, "A", "old", {"other": 42}, "2025-12-31T23:59:59Z"))
            replace.assert_not_called()
        self.assertEqual(self.read()["depot"], latest)

    def test_failed_partial_or_malformed_scan_keeps_both_snapshots(self):
        for scan in ("a", "b"):
            self.assertTrue(record_depot(self.root, "A", scan, {"x": 2}, STAMP))
        before = self.path.read_bytes()
        for items in (None, [], {}, "{}", {"x": 1, "y": -1}, {"x": True}, {"x": 0.5}, {"x": "2"},
                      {"": 2}, {"x": 2**53}, [None], [{"itemId": "x", "count": 1}] * 2):
            with self.subTest(items=items):
                self.assertFalse(record_depot(self.root, "A", "invalid", items, STAMP))
        self.assertFalse(record_depot(self.root, "", "c", {"x": 1}, STAMP))
        self.assertFalse(record_depot(self.root, "A", "", {"x": 1}, STAMP))
        self.assertFalse(record_depot(self.root, "A", "c", {"x": 1}, "bad"))
        write_tools_state(self.root, {"depot": {"done": False, "items": []}}, identity="A")
        self.assertEqual(self.path.read_bytes(), before)

    def test_atomic_replace_failure_and_corrupt_input_never_destroy_history(self):
        record_depot(self.root, "A", "a", {"id": 2}, STAMP)
        before = self.path.read_bytes()
        with patch("app.tools_state.os.replace", side_effect=PermissionError("locked")):
            with self.assertRaises(PermissionError):
                record_depot(self.root, "A", "b", {"id": 3}, STAMP)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(list(self.path.parent.glob("*.tmp")), [])
        for broken in ("{", "[]", '{"_profiles":false}'):
            self.path.write_text(broken, encoding="utf-8")
            with self.assertRaises(ValueError):
                write_tools_state(self.root, {"recruit": {"tags": []}})
            self.assertEqual(self.path.read_text(encoding="utf-8"), broken)

    def test_parallel_put_and_duplicate_callback_commit_once(self):
        barrier = Barrier(8)

        def attempt(index):
            barrier.wait(timeout=10)
            if index < 2:
                return write_tools_state(self.root, {("recruit", "operbox")[index]: {"value": index}}, identity="A")
            return record_depot(self.root, "A", "same:42", {"id": 123}, STAMP)

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(attempt, range(8)))
        self.assertEqual(sum(result is True for result in results), 1)
        self.assertEqual(set(self.read()), {"depot", "recruit", "operbox"})
        self.assertNotIn("previous", self.read()["depot"])

    def test_separate_processes_share_the_same_read_modify_write_lock(self):
        script = """
import sys
from pathlib import Path
from app.tools_state import write_tools_state
for index in range(6):
    write_tools_state(Path(sys.argv[1]), {'recruit': {'index': index}}, identity=f'{sys.argv[2]}:{index}')
"""

        def run(worker):
            subprocess.run([sys.executable, "-B", "-c", script, str(self.root), str(worker)], cwd=ROOT, check=True, timeout=25)

        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(run, range(3)))
        for worker in range(3):
            for index in range(6):
                self.assertEqual(self.read(f"{worker}:{index}"), {"recruit": {"index": index}})

    @unittest.skipUnless(shutil.which("node"), "node is not available")
    def test_diff_first_equal_new_disappeared_and_escaped(self):
        script = r"""
const assert = require('node:assert/strict'), vm = require('node:vm'), fs = require('node:fs');
const ctx = vm.createContext({ escapeHtml: s => s.replaceAll('<', '&lt;').replaceAll('>', '&gt;') });
vm.runInContext(fs.readFileSync('web/views/tools/depotDiff.js', 'utf8'), ctx);
const row = (itemId, count, itemName) => ({itemId, count, itemName});
const previous = {scan_id:'a',synced_at:'<time>',items:[row('a',2),row('b',10),row('c',7,'<old>'),row('d',2)]};
assert.equal(ctx.renderDepotDiff(null), '');
assert.match(ctx.renderDepotDiff(previous), /首次/);
assert.match(ctx.renderDepotDiff({...previous, scan_id:'b', previous}), /相同/);
assert.equal(ctx.renderDepotDiff({...previous, previous}), '');
assert.equal(ctx.renderDepotDiff({items:[row('a',-1)], previous}), '');
assert.equal(ctx.renderDepotDiff({items:[row('a',1),row('a',2)], previous}), '');
const current = {scan_id:'b',items:[row('b',8),row('a',8),row('e',4,'<new>'),row('d',2)], previous};
const changes = ctx.depotChanges(current, previous);
assert.equal(changes.map(r=>`${r.id}:${r.delta}`).join(','), 'a:6,e:4,b:-2,c:-7');
const html = ctx.renderDepotDiff(current);
for (const token of ['增加 2 种','减少 2 种','新增','消失','+6','+4','-2','-7','&lt;old&gt;','&lt;new&gt;','&lt;time&gt;']) {
  assert.ok(html.includes(token), token);
}
assert.doesNotMatch(html, /<old>|<new>|<time>/);
"""
        subprocess.run(["node", "-e", script], cwd=ROOT, check=True, timeout=15)

    @unittest.skipUnless(shutil.which("node"), "node is not available")
    def test_tool_view_rejects_late_reads_and_never_puts_replayed_depot_events(self):
        script = r"""
const assert = require('node:assert/strict'), vm = require('node:vm'), fs = require('node:fs');
const pending = [], state = {profile: {name:'A'}};
const ctx = vm.createContext({window:{}, state, MaaStorage:{readObject:()=>null}, URLSearchParams,
  api: (url, options) => new Promise(resolve => pending.push({url, options, resolve})),
  escapeHtml: String, unavailableAttr: () => '', $: () => null
});
for (const file of ['web/views/tools/depotDiff.js','web/views/tools/snapshotExport.js','web/views/tools/index.js']) {
  vm.runInContext(fs.readFileSync(file, 'utf8'), ctx);
}
const tools = vm.runInContext('TOOLS_STATE', ctx);
const result = (identity, count) => ({identity, depot:{scan_id:identity, items:[{itemId:'id',count}]}});
(async () => {
  const a = ctx.loadToolsStateFromServer();
  state.profile = {name:'B'};
  const b = ctx.loadToolsStateFromServer();
  assert.match(pending[1].url, /profile_name=B/);
  pending[1].resolve(result('two',2)); await b;
  pending[0].resolve(result('one',1)); await a;
  assert.equal(tools.depotItems[0].count, 2);
  const replay = {type:'maa.tools.depot', detail:{identity:'two',done:true,items:[{itemId:'id',count:42}]}};
  ctx.handleToolEvent(replay); ctx.handleToolEvent(replay);
  ctx.handleToolEvent({type:'maa.tools.depot_skipped',detail:{identity:'two'},message:'未保存，保留以前结果'});
  assert.match(tools.depotInfo, /未保存/);
  ctx.handleToolEvent({type:'maa.tools.depot_saved',detail:{identity:'one'}});
  assert.equal(pending.length, 2);
  assert.equal(tools.depotItems[0].count, 2);
  ctx.handleToolEvent({type:'maa.tools.depot_saved',detail:{identity:'two'}});
  assert.equal(pending.length, 3);
  assert.ok(pending.every(item => !item.options?.method || item.options.method === 'GET'));
  const next = result('two',5);
  next.depot.previous = {scan_id:'old',items:[{itemId:'id',count:2}]};
  pending[2].resolve(next); await new Promise(setImmediate);
  assert.match(ctx.renderDepotTool(), /\+3/);
  state.profile.adb = {address:'another-device'};
  const switched = ctx.loadToolsStateFromServer();
  assert.equal(tools.depotItems.length, 0);
  pending[3].resolve({identity:'new-device'}); await switched;
  assert.equal(tools.depotSnapshot, null);
})().catch(error => {console.error(error); process.exitCode=1;});
"""
        subprocess.run(["node", "-e", script], cwd=ROOT, check=True, timeout=15)
