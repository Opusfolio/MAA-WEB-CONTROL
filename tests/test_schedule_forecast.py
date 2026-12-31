"""No framework, wall-clock changes, profile reads or service instances."""
import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.schedule_forecast import _host_offset, forecast, inspect_queue
from app.schedule_policy import plan_minute, plan_week


NOW = datetime(2024, 2, 28, 8, 30, 59)


def slot(clock="08:30", **kw):
    values = dict(enabled=True, once=False, time=clock, weekdays=list(range(7)), profile_name="daily",
                  force_start=False, start_emulator=False, snapshot_id=None)
    return SimpleNamespace(**{**values, **kw})


class CalendarTest(unittest.TestCase):
    def test_rolling_host_minutes_include_now_exclude_same_minute_next_week(self):
        slots = [slot("8:30"), slot("8:29", weekdays=[2, 2]), slot("0", weekdays=[3])]
        data = plan_week(slots, NOW)
        self.assertEqual((data["start"], data["until"]), ("2024-02-28 08:30", "2024-03-06 08:30"))
        dates = [item["scheduled_at"] for item in data["rows"]]
        self.assertEqual(len(dates), 9)
        self.assertEqual(dates[:2], ["2024-02-28 08:30", "2024-02-29 00:00"])
        self.assertEqual(dates[-1], "2024-03-06 08:29")
        self.assertEqual(dates, sorted(set(dates)))
        self.assertEqual(data["notices"], [])
        with self.assertRaises(ValueError):
            plan_week(slots, NOW.replace(tzinfo=timezone.utc))

    def test_diagnostics_once_only_and_not_a_claim_or_automatic_rearm(self):
        slots = [slot(once=True), slot(once=True, once_at="2024-02-27 08:30"),
                 slot(once=True, once_at="2024-03-06 08:30"), slot("08:9:00"), slot(weekdays=[]),
                 slot(enabled=False), slot(once=True, once_at="private-legacy"),
                 slot(once=True, once_at="2024-02-28 08:30", weekdays=[0]),
                 slot("24:00", once=True), slot(once=True, once_at="2024-02-28 08:30")]
        original = deepcopy(slots)
        data = plan_week(slots, NOW)
        self.assertEqual(slots, original)
        self.assertEqual([(r["slot_index"], r["status"]) for r in data["notices"]],
                         [(0, "review"), (1, "expired"), (2, "later"), (3, "invalid"), (4, "no_days"),
                          (6, "review"), (7, "review"), (8, "review")])
        self.assertNotIn("private-legacy", str(data))
        self.assertEqual(data["notices"][2]["scheduled_at"], "2024-03-06 08:30")
        self.assertEqual(data["rows"], [dict(slot_index=9, status="candidate", winner=None,
                                             scheduled_at="2024-02-28 08:30")])

    def test_seven_day_equivalence_with_10080_actual_minute_decisions(self):
        start = datetime(2023, 12, 31, 23, 59)
        slots = [slot(enabled=False), slot("0:0", once=True, once_at="2024-01-01 00:00", profile_name=""),
                 slot("00:00", force_start=True), slot("0", weekdays=[0, 1, 2]),
                 slot("23:59", weekdays=[6]), slot("23:59"), slot("6:8", once=True, once_at="2024-01-07 06:08"),
                 slot("0", once=True, once_at="2024-01-01 00:00")]
        claims = {"2024-01-02 00:00": set(), "2024-01-03 00:00": {2, 44}}
        original = deepcopy((slots, claims))
        result = plan_week(slots, start, claims)
        self.assertEqual((slots, claims), original)
        expected = []
        for minute in range(7 * 24 * 60):
            when = start + timedelta(minutes=minute)
            decision = plan_minute(slots, when, claims)
            if decision.dispatch is not None:
                expected.append((decision.minute, decision.dispatch, "candidate", None))
            if decision.minute in claims:
                for index in plan_minute(slots, when).claimed:
                    expected.append((decision.minute, index, "occupied", None))
            else:
                for index in decision.conflicts:
                    expected.append((decision.minute, index, "conflict", decision.dispatch))
            for index in decision.disable:
                slots[index].enabled = False
        self.assertEqual([(r["scheduled_at"], r["slot_index"], r["status"], r["winner"]) for r in result["rows"]],
                         expected)
        self.assertIn(("2024-01-01 00:00", 2, "conflict", 1), expected)
        self.assertIn(("2024-01-02 00:00", 2, "occupied", None), expected)

    def test_host_fold_gap_and_conversion_errors_do_not_guess_an_instant(self):
        with patch("app.schedule_forecast.datetime") as dt:
            local = dt.fromisoformat.return_value
            instant = local.astimezone.return_value
            roundtrip = instant.astimezone.return_value
            roundtrip.replace.return_value = local
            # Both folds map to different instants for an ambiguous hour.
            self.assertIsNone(_host_offset("2026-11-01 01:12"))
            local.replace.return_value.astimezone.return_value = instant
            roundtrip.replace.return_value = NOW  # A skipped hour cannot round-trip.
            self.assertIsNone(_host_offset("2026-03-08 02:12"))
            local.astimezone.side_effect = OSError("clock unavailable")
            self.assertIsNone(_host_offset("2026-01-01 00:00"))

    def test_unique_host_offsets_per_minute_and_no_executable_parameters(self):
        slots = [slot(weekdays=[2, 3]), slot(weekdays=[2, 3], start_emulator=True,
                                            snapshot_id="private-key", force_start=True)]
        config = SimpleNamespace(slots=slots, enabled=True, revision=5,
                                 emulator_launch=SimpleNamespace(enabled=True, command="secret"))
        with patch("app.schedule_forecast._host_offset", side_effect=[None, "+08:00"]) as offset:
            result = forecast(config, NOW, {}, blocked=True)
        self.assertEqual(offset.call_count, 2)
        self.assertEqual([r["status"] for r in result["rows"]], ["clock", "clock", "candidate", "conflict"])
        self.assertTrue(all(r["winner"] is None for r in result["rows"] if r["status"] == "clock"))
        self.assertNotIn("secret", str(result))
        self.assertNotIn("private-key", str(result))
        self.assertTrue(result["blocked"])
        self.assertEqual(result["slots"][1], dict(slot_index=1, profile_name="daily", mode="snapshot", once=False,
                                                  force_start=True, launch=True))
        config.slots *= 65
        with self.assertRaisesRegex(ValueError, "128"):
            forecast(config, NOW, {}, blocked=False)
        config.enabled = False
        result = forecast(config, NOW, {}, blocked=False)
        self.assertEqual((result["slots"], result["rows"], result["notices"]), ([], [], []))


class QueueCheckTest(unittest.TestCase):
    def setUp(self):
        self.profile = SimpleNamespace(tasks=[])
        self.launch = SimpleNamespace(enabled=True, command="docker start hidden-target", wait_seconds=90)
        self.now = NOW.replace(tzinfo=timezone.utc)
        self.view = dict(rows=[dict(type="Fight", id="hidden-id", status="ready", detail="1-7")],
                         client_type="Official", game_day="2024-02-28", post_action="无", budget={},
                         risks=[], warnings=["hidden-log"])

    def test_does_not_start_a_second_check_when_the_first_would_block(self):
        for status, extra in (("adapter", dict(blocker="hidden-reason")), ("risk", dict(risks=["风险"])),
                              ("empty", dict(rows=[]))):
            preview = Mock(return_value={**self.view, **extra})
            result = inspect_queue(self.profile, self.now, self.launch, preview)
            preview.assert_called_once_with(self.profile, at=self.now)
            self.assertEqual(result["status"], status)
            self.assertNotIn("hidden", str(result))
        self.profile.tasks.append(SimpleNamespace(enabled=True, type="Award", params=dict(free_gacha=True)))
        self.assertEqual(inspect_queue(self.profile, self.now, self.launch, Mock(return_value=self.view))["status"],
                         "policy")

    def test_only_external_roster_does_not_predict_device_launch_or_wait(self):
        self.view["rows"] = [dict(type="Depot", status="skipped", detail="done"),
                             dict(type="Yituliu", status="ready", detail="sync")]
        preview = Mock(return_value=self.view)
        result = inspect_queue(self.profile, self.now, self.launch, preview)
        self.assertTrue(result["skip_launch"])
        self.assertNotIn("after_wait", result)
        preview.assert_called_once()
        self.view["rows"][0]["status"] = "ready"
        self.assertIn("after_wait", inspect_queue(self.profile, self.now, self.launch, preview))

    def test_legacy_wait_outside_editor_range_is_not_silently_clamped(self):
        for seconds in (-1, 0, 301, 10**40):
            self.launch.wait_seconds = seconds
            preview = Mock(return_value=self.view)
            result = inspect_queue(self.profile, self.now, self.launch, preview)
            preview.assert_called_once_with(self.profile, at=self.now)
            self.assertEqual(result["status"], "wait" if seconds else "eligible")
            self.assertNotIn("after_wait", result)

    def test_second_check_includes_real_elapsed_seconds_and_redacts_parse_errors(self):
        preview = Mock(side_effect=[self.view, ValueError("hidden-path")])
        result = inspect_queue(self.profile, self.now, self.launch, preview)
        self.assertEqual(preview.call_args.kwargs["at"], self.now + timedelta(seconds=90))
        self.assertEqual(result["after_wait"]["status"], "invalid")
        self.assertIsNone(result["after_wait"]["summary"])
        self.assertNotIn("hidden", str(result))
