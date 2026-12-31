"""v6.24 resource navigation, using local calendar fixtures and a fake adapter."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, Mock

from app.events import EventBus
from app.fight_plan import FightPlanRequest, preview_fight_plan
from app.inventory import inventory_plan
from app.mapper import TaskMappingError, profile_to_append_calls, task_to_append_call
from app.models import Profile, TaskDefinition
from app.options import build_ui_options, stage_availability
from app.profile_portable import export_template
from app.runner import DryRunMaaAdapter, MaaRunnerService


MONDAY = datetime(2026, 11, 8, 20, tzinfo=timezone.utc)  # Official game day 04:00
LEVELS = {"CE": 6, "LS": 6, "AP": 5, "SK": 5, "CA": 5}


def fight(*stages):
    return Profile(name="demo", tasks=[TaskDefinition(
        id="battle", type="Fight", params={"stage_plan": list(stages), "times": 1})])


class SupplyNavigationTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "resource/tasks/Stages/Supplies.json"
        self.data.parent.mkdir(parents=True)
        self.entries = {"Resource-" + code: {"baseTask": "ResourceStages"} for code in LEVELS}
        self.data.write_text(json.dumps(self.entries))
        self.adapter = DryRunMaaAdapter()
        self.adapter._core_dir = self.root
        self.adapter._asst_cls = Mock()
        self.version = self.adapter._asst_cls.get_version
        self.version.return_value = "v6.24.0"
        self.adapter.append_task = AsyncMock(return_value=101)
        self.runner = MaaRunnerService(self.adapter, EventBus())

    def options(self):
        result = build_ui_options(self.root, adapter=self.adapter, now_utc=MONDAY)
        return {key: {row["value"] for row in result[key]} for key in ("stages", "closed_stages")}

    def calendar(self, **data):
        path = self.root / "resource/gui/StageActivityV2.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"Official": data}))

    def check_selection(self, stage, now, expected):
        calls = profile_to_append_calls(fight(stage, "1-7"), source_dir=self.root, now_utc=now)
        calendar = stage_availability(self.root, "Official", now)
        context = {"known_stages": set(calendar), "open_stages": {s for s, ok in calendar.items() if ok}}
        task = TaskDefinition(id="goals", type="DepotMaintain", params={
            "targets": [{"stage": stage, "item_id": "4001", "quantity": 99}]})
        row, = inventory_plan(task_to_append_call(task).params, {"4001": 0}, context)
        self.assertEqual((calls[0].params["stage"], row["status"]),
                         (expected or "1-7", "run" if expected else "closed"))

    def test_all_27_numbered_stages_follow_the_same_game_week_in_all_three_paths(self):
        days = {"CE": "2467", "LS": "1234567", "CA": "2357", "AP": "1467", "SK": "1356"}
        for prefix, maximum in LEVELS.items():
            for n in range(1, maximum + 1):
                stage = f"{prefix}-{n}"
                rows = preview_fight_plan(FightPlanRequest(client_type="Official", stage_plan=[stage, "1-7"]),
                                          self.root, now=MONDAY)["rows"]
                self.assertEqual(len(rows), 7)
                for i, row in enumerate(rows):
                    with self.subTest(stage=stage, day=i):
                        expected = stage if str(i + 1) in days[prefix] else None
                        self.check_selection(stage, MONDAY + timedelta(days=i), expected)
                        self.assertEqual(row["stage"], expected or "1-7")

    def test_all_open_lower_levels_and_exact_number_validation(self):
        self.calendar(resourceCollection={"UtcStartTime": "2026/11/01 00:00:00",
                                          "UtcExpireTime": "2026/11/10 00:00:00"})
        options = self.options()
        for prefix, maximum in LEVELS.items():
            for n in range(1, maximum + 1):
                stage = f"{prefix}-{n}"
                self.assertIn(stage, options["stages"])
                self.assertNotIn(stage, options["closed_stages"])
                self.check_selection(stage.lower(), MONDAY, stage)
        for bad in ("AP-6", "CE-0", "LS-07", "CA-99", "SK-12"):
            self.check_selection(bad, MONDAY, None)
        self.version.return_value = "6.23.5"
        self.assertNotIn("LS-5", self.options()["stages"])
        with self.assertRaisesRegex(TaskMappingError, "v6.24.0"):
            self.runner.preview(fight("LS-5"))

    def test_first_phase_requires_live_window_and_navigation_and_respects_explicit_dates(self):
        active = {"UtcStartTime": "2026/11/01 00:00:00", "UtcExpireTime": "2026/11/10 00:00:00"}
        future = dict(active, UtcStartTime="2026/11/09 00:00:00")
        self.calendar(sideStoryStage={"event": {"Activity": active, "Stages": [
            {"Value": "XY-8"}, {"Value": "XY-4", "Activity": future}, {"Value": "ZY-EX-1"}]}})
        path = self.data.with_name("XY.json")
        self.check_selection("XY-3", MONDAY, None)
        nav = {"XY-OpenOpt": {"next": ["XY-Open"]}}
        path.write_text(json.dumps(nav))
        self.check_selection("xy-3", MONDAY, "XY-3")
        for bad in ("XY-0", "XY-01", "XY-4", "XY-9", "XY-100", "ZY-1", "ZZ-1"):
            self.check_selection(bad, MONDAY, None)
        self.check_selection("XY-3", MONDAY + timedelta(days=2), None)
        rows = preview_fight_plan(FightPlanRequest(client_type="Official", stage_plan=["XY-3", "XY-8"]),
                                  self.root, now=MONDAY)["rows"]
        self.assertEqual([r["stage"] for r in rows], ["XY-3", "XY-3"] + [None] * 5)
        path.write_text(json.dumps({**nav, "XY-CustomStageNavFlag": {}}))
        self.check_selection("XY-3", MONDAY, None)
        self.check_selection("XY-8", MONDAY, "XY-8")
        path.write_text(json.dumps({**nav, "XY-CustomStageNavFlag": {}, "XY-3": {"action": "ClickSelf"}}))
        self.check_selection("XY-3", MONDAY, "XY-3")

    def test_options_require_core_and_individual_resource_entries(self):
        for version in ("v6.23.5", "v6.24.0-beta.2", "unknown"):
            self.version.return_value = version
            self.assertFalse(any(stage.endswith("-AUTO") for values in self.options().values() for stage in values))
        self.version.return_value = "6.24.0+local"
        options = self.options()
        for code, maximum in LEVELS.items():
            key = "stages" if code in ("LS", "AP", "SK") else "closed_stages"
            self.assertTrue({code + "-AUTO", f"{code}-{maximum}"} <= options[key])
        self.entries.update({"Resource-AP": None, "Resource-LS": {}, "SK": {}})
        self.data.write_text(json.dumps(self.entries))
        options = self.options()
        self.assertIn("CE-AUTO", options["closed_stages"])
        self.assertFalse(any(stage.endswith("-AUTO") for stage in options["stages"]))

    def test_calendar_fallback_and_weekly_plan_keep_old_aliases(self):
        for code, maximum in LEVELS.items():
            automatic = code + "-AUTO"
            numbered = f"{code}-{maximum}"
            for choice, expected in ((automatic, code), (code, numbered), (numbered, numbered)):
                profile = fight(choice, "1-7")
                week = preview_fight_plan(FightPlanRequest(
                    client_type="Official", weekly_schedule=True,
                    weekly_plan={str(day): [choice, "1-7"] for day in range(7)}), self.root, now=MONDAY)
                for day in week["rows"]:
                    if day["stage"] != "1-7":
                        self.assertEqual(day["stage"], expected + ("（最高可代理关）" if choice == automatic else ""))
                self.assertTrue(any(day["stage"] != "1-7" for day in week["rows"]))
                calls = profile_to_append_calls(profile, source_dir=self.root, now_utc=MONDAY)
                self.assertEqual(calls[0].params["stage_plan"], [expected, "1-7"])
                self.assertEqual(calls[0].params["stage"], expected if code in ("LS", "AP", "SK") else "1-7")
                self.assertEqual(profile.tasks[0].params["stage_plan"], [choice, "1-7"])
        template = export_template(fight("LS-AUTO", "LS").model_dump(mode="json"))["document"]
        self.assertEqual(template["tasks"][0]["params"]["stage_plan"], ["LS-AUTO", "LS-6"])

    def test_inventory_targets_obey_closed_days_and_all_open_window(self):
        task = TaskDefinition(id="goals", type="DepotMaintain", params={
            "targets": [{"stage": "CE-AUTO", "item_id": "4001", "quantity": 99}]})
        params = task_to_append_call(task).params
        self.assertEqual(params["targets"][0]["stage"], "CE")
        for expected in ("closed", "run"):
            calendar = stage_availability(self.root, "Official", MONDAY)
            context = {"known_stages": set(calendar), "open_stages": {s for s, ok in calendar.items() if ok}}
            row = inventory_plan(params, {"4001": 0}, context)[0]
            self.assertEqual(row["status"], expected)
            if expected == "closed":
                path = self.root / "resource/gui/StageActivityV2.json"
                path.parent.mkdir()
                path.write_text(json.dumps({"Official": {"resourceCollection": {
                    "UtcStartTime": "2026/11/01 00:00:00", "UtcExpireTime": "2026/11/10 00:00:00"}}}))
        self.assertIn("CE-AUTO", self.options()["stages"])

    def test_preview_rechecks_compatibility_for_selected_stages_only(self):
        self.assertIn("最高可代理关", self.runner.preview(fight("LS-AUTO"))["rows"][0]["detail"])
        self.version.return_value = "v6.23.5"
        with self.assertRaisesRegex(TaskMappingError, "v6.24.0"):
            self.runner.preview(fight("LS-AUTO"))
        self.data.unlink()
        with self.assertRaisesRegex(TaskMappingError, "导航资源"):
            self.runner.preview(fight("LS-AUTO"))
        self.assertIn("LS-6", self.runner.preview(fight("LS", "LS-AUTO"))["rows"][0]["detail"])
        self.adapter._asst_cls.load.assert_not_called()
        self.assertFalse(self.adapter.is_connected)

    async def test_cold_start_checks_version_before_any_task_is_appended(self):
        profile = fight("LS-AUTO")
        profile.tasks.insert(0, TaskDefinition(id="startup", type="StartUp"))
        self.version.return_value = ""
        await self.runner.run(profile)
        result = await self.runner.wait_for_completion()
        self.assertEqual(result.state, "Failed")
        self.assertIn("v6.24.0", result.last_error)
        self.adapter.append_task.assert_not_awaited()
        self.adapter._asst_cls.load.assert_not_called()

    async def test_native_call_uses_unnumbered_stage_when_loaded_after_connect(self):
        self.version.side_effect = lambda *args: "v6.24.0" if self.adapter.is_connected else ""
        await self.runner.run(fight("LS-AUTO"))
        result = await self.runner.wait_for_completion()
        self.assertEqual(result.state, "Completed")
        self.assertEqual(self.adapter.append_task.await_args.args[0].params["stage"], "LS")
