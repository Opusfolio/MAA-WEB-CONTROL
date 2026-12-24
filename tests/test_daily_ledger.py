import json
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from app.infrast_plans import select_infrast_plan


class InfrastPlanTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.path = self.root / "resource" / "custom_infrast" / "sub" / "shift.json"
        self.path.parent.mkdir(parents=True)
        self.write_plans([
            {"period": [["22:00", "06:00"]]},
            {"period": [["06:00", "08:00"], ["16:00", "22:00"]]},
            {"period": [["08:00", "16:00"]]},
        ])

    def write_plans(self, plans):
        self.path.write_text(json.dumps({"plans": [{"rooms": {}, **row} for row in plans]}), encoding="utf-8-sig")

    def select(self, hour=12, minute=0, *, cursors=None, **params):
        return select_infrast_plan(
            self.root, {"filename": r"sub\shift.json", **params},
            datetime(2026, 1, 5, hour, minute), cursors or {},
        )

    def test_fixed_rotation_and_existing_cursors(self):
        cursor = {"sub/shift.json": 2}
        fixed = self.select(plan_index=1, cursors=cursor)
        self.assertEqual((fixed.index, fixed.next_index), (1, None))
        start = self.select(plan_mode="rotate", plan_index=1)
        self.assertEqual((start.index, start.next_index), (1, 2))
        rotated = self.select(plan_mode="rotate", cursors=cursor)
        self.assertEqual((rotated.index, rotated.next_index), (2, 0))
        self.assertEqual(cursor, {"sub/shift.json": 2})

    def test_period_at_boundaries_midnight_and_multiple_windows(self):
        for hour, minute, expected in [(5, 59, 0), (6, 0, 1), (8, 0, 2), (16, 0, 1), (22, 0, 0), (0, 0, 0)]:
            with self.subTest(hour=hour, minute=minute):
                plan = self.select(hour, minute, plan_mode="period", plan_index=99)
                self.assertEqual((plan.index, plan.next_index), (expected, None))
        self.write_plans([{"period": [["00:00", "24:00"]]}])
        self.assertEqual(self.select(23, 59, plan_mode="period").index, 0)

    def test_no_silent_fallback_on_bad_period_overlap_gap_or_index(self):
        for params in ({"plan_index": -1}, {"plan_index": True}, {"plan_index": 3}, {"plan_mode": "unknown"}):
            with self.assertRaises(ValueError):
                self.select(**params)
        for plans in ([], [{}], [{"period": "09:00"}], [{"period": [["12:00"]]}],
                      [{"period": [["00:00", "25:00"]]}], [{"period": [["06:00", "07:00"]]}],
                      [{"period": [["08:00", "14:00"]]}, {"period": [["10:00", "16:00"]]}]):
            self.write_plans(plans)
            with self.assertRaises(ValueError):
                self.select(plan_mode="period")

    def test_filename_must_stay_in_resource_directory(self):
        for filename in ("", "../secret.json", r"..\secret.json", r"C:\secret.json", "/secret.json",
                         "//server/file.json", "sub/shift.txt", "missing.json"):
            with self.assertRaises(ValueError):
                self.select(filename=filename)
        self.path.write_text("{broken", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.select()


class DailyTaskEditorTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node is not available")
    def test_infrast_and_mall_form_roundtrip(self):
        script = r"""
        const fs = require('fs'), vm = require('vm'), assert = require('node:assert/strict');
        const fields = {
          paramInfrastPlanMode: {value: 'period'}, paramInfrastPlanIndex: {value: '1'},
          paramInfrastFilename: {value: 'shift.json'}, infrastWeeklySchedule: {checked: true},
          infrastWeek0: {checked: true}, infrastWeek6: {checked: true},
          paramVisitOnce: {checked: false}, credit_fight_once: {checked: true},
        };
        const context = vm.createContext({assert, $: id => fields[id]});
        for (const file of ['index', 'infrast', 'mall']) {
          vm.runInContext(fs.readFileSync(`web/tasks/${file}.js`, 'utf8'), context);
        }
        vm.runInContext(`
          const params = collectInfrastParams();
          assert.deepEqual(params.weekdays, [0,6]);
          assert.equal(params.weekly_schedule, true);
          assert.equal(params.plan_index, 1);
          assert.equal(params.plan_mode, 'period');
          const html = renderInfrastAdvanced({...params, mode: 10000});
          assert.match(html, /value="period" selected/);
          assert.match(html, /服务器本地时间/);
          assert.match(html, /id="infrastWeek0".*checked/);
          assert.doesNotMatch(renderInfrastAdvanced({mode: 20000}), /paramInfrastPlanMode/);
          const mall = collectMallParams();
          assert.equal(mall.visit_friends_once, false);
          assert.equal(mall.visit_once, false);
          assert.equal(mall.credit_fight_once, true);
          assert.match(renderMallGeneral({visit_once: true}), /id="paramVisitOnce" type="checkbox" checked/);
          assert.match(renderMallGeneral(mall), /信用战斗每日一次/);
        `, context);
        """
        result = subprocess.run(
            ["node", "-e", script], cwd=Path(__file__).resolve().parents[1],
            capture_output=True, text=True, encoding="utf-8", timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
