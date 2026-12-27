import unittest
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone

from app.schedule_policy import plan_minute, requires_once_confirmation, resolve_once_at


MONDAY = datetime(2026, 1, 5, 8, 30, 59, 999999)
MINUTE = "2026-01-05 08:30"


@dataclass
class LegacySlot:
    enabled: bool = True
    once: bool = True
    time: str = "08:30"
    weekdays: list[int] = field(default_factory=lambda: list(range(7)))
    profile_name: str = "daily"
    force_start: bool = False


@dataclass
class Slot(LegacySlot):
    once_at: str | None = None


class OnceDateTest(unittest.TestCase):
    def test_new_enabled_or_switched_to_once_uses_host_minute_not_submitted_date(self):
        slot = Slot(once_at="2030-01-01 08:30")
        for previous in (None, Slot(once=False), Slot(enabled=False, once_at="2025-01-01 08:30")):
            with self.subTest(previous=previous):
                self.assertEqual(resolve_once_at(slot, previous, MONDAY), MINUTE)
        self.assertEqual(slot.once_at, "2030-01-01 08:30")
        self.assertIsNone(resolve_once_at(Slot(enabled=False), None, MONDAY))
        self.assertIsNone(resolve_once_at(Slot(once=False), slot, MONDAY))

    def test_sunday_rollover_year_boundary_and_leap_day(self):
        sunday = datetime(2023, 12, 31, 23, 59, 59)
        self.assertEqual(resolve_once_at(Slot(time="0", weekdays=[6, 0]), None, sunday), "2024-01-01 00:00")
        self.assertEqual(resolve_once_at(Slot(weekdays=[6]), None, sunday), "2024-01-07 08:30")
        leap_eve = datetime(2024, 2, 28, 8, 31)
        self.assertEqual(resolve_once_at(Slot(weekdays=[3]), None, leap_eve), "2024-02-29 08:30")

    def test_rollback_skips_occupied_minutes_regardless_of_index(self):
        fired = {MINUTE: {8}, "2026-01-12 08:30": {0, 1}}
        for now in (MONDAY, MONDAY - timedelta(days=1)):
            with self.subTest(now=now):
                self.assertEqual(resolve_once_at(Slot(weekdays=[0]), None, now, fired), "2026-01-19 08:30")
        self.assertEqual(resolve_once_at(Slot(), None, MONDAY, fired), "2026-01-06 08:30")

    def test_empty_indices_do_not_erase_a_claimed_minute(self):
        occupied = {MINUTE: set()}
        self.assertEqual(resolve_once_at(Slot(), None, MONDAY, occupied), '2026-01-06 08:30')
        decision = plan_minute([Slot(once=False), Slot(once_at=MINUTE)], MONDAY, occupied)
        self.assertIsNone(decision.dispatch)
        self.assertEqual(decision.conflicts, (0, 1))
        self.assertEqual(decision.disable, (1,))
        self.assertEqual(occupied, {MINUTE: set()})

    def test_ordinary_save_never_moves_a_deadline_even_if_expired_or_claimed(self):
        original = Slot(weekdays=[0, 6], once_at=MINUTE)
        edited = Slot(weekdays=[6, 0, 6], time="8:30", profile_name="other", force_start=True)
        for now in (MONDAY - timedelta(days=10), MONDAY, MONDAY + timedelta(days=7)):
            with self.subTest(now=now):
                self.assertEqual(resolve_once_at(edited, original, now, {MINUTE: {1}}), MINUTE)
        self.assertEqual(resolve_once_at(replace(edited, enabled=False), original, MONDAY), MINUTE)

    def test_only_rearm_or_actual_rule_change_derives_another_date(self):
        original = Slot(weekdays=[0], once_at=MINUTE)
        later = MONDAY + timedelta(minutes=1)
        disabled = replace(original, enabled=False)
        self.assertEqual(resolve_once_at(disabled, disabled, later), MINUTE)
        self.assertEqual(resolve_once_at(original, disabled, later), "2026-01-12 08:30")
        edited = replace(original, time="9:5")
        self.assertEqual(resolve_once_at(edited, original, later), "2026-01-05 09:05")
        self.assertEqual(resolve_once_at(Slot(weekdays=[1]), original, later), "2026-01-06 08:30")

    def test_no_selected_days_is_not_legacy_or_daily(self):
        empty = Slot(weekdays=[])
        self.assertIsNone(resolve_once_at(empty, None, MONDAY))
        self.assertIsNone(resolve_once_at(empty, Slot(once_at=MINUTE), MONDAY))
        self.assertEqual(resolve_once_at(Slot(), empty, MONDAY), MINUTE)
        plan = plan_minute([empty, replace(empty, once=False)], MONDAY)
        self.assertIsNone(plan.dispatch)
        self.assertEqual((plan.review, plan.disable, plan.claimed), ((), (), ()))

    def test_invalid_input_is_rejected_not_coerced(self):
        for bad in ("", "24:00", "8:60", "8:", "8:30:00", "-1", "+8", "8.30", "０８:３０", None, 830):
            with self.subTest(time=bad), self.assertRaises(ValueError):
                resolve_once_at(Slot(time=bad), None, MONDAY)
        for bad in ([True], [1.0], ["0"], [-1], [7], None, "0"):
            with self.subTest(weekdays=bad), self.assertRaises(ValueError):
                resolve_once_at(Slot(weekdays=bad), None, MONDAY)
        for slot in (Slot(enabled=1), Slot(once="false")):
            with self.assertRaises(ValueError):
                resolve_once_at(slot, None, MONDAY)
        with self.assertRaises(ValueError):
            resolve_once_at(Slot(), None, datetime.max)
        with self.assertRaises(ValueError):
            plan_minute([Slot()], MONDAY.replace(tzinfo=timezone.utc))


class LegacySaveTest(unittest.TestCase):
    def test_consumed_single_cannot_be_rearmed_or_erased_without_confirmation(self):
        consumed = Slot(enabled=False, once_at=MINUTE)
        for updated in ([], [Slot(once=False, enabled=False)], [Slot(once=False)], [Slot(once_at=MINUTE)]):
            with self.subTest(updated=updated):
                self.assertTrue(requires_once_confirmation([consumed], updated))
        self.assertTrue(requires_once_confirmation([LegacySlot(enabled=False)], [Slot()]))

    def test_only_server_resolved_renewals_need_confirmation_on_an_active_single(self):
        active = Slot(once_at=MINUTE)
        edited = replace(active, time="09:00")
        edited.once_at = resolve_once_at(edited, active, MONDAY)
        self.assertTrue(requires_once_confirmation([active], [edited]))
        self.assertFalse(requires_once_confirmation([active], [replace(active, profile_name="edited")]))
        self.assertFalse(requires_once_confirmation([active], [replace(active, enabled=False)]))
        self.assertFalse(requires_once_confirmation([LegacySlot()], [Slot()]))
        self.assertFalse(requires_once_confirmation([], [active]))
        self.assertFalse(requires_once_confirmation([Slot(once=False)], [active]))


class MinutePlanTest(unittest.TestCase):
    def test_missing_invalid_or_inconsistent_stored_date_requires_review_not_renewal(self):
        slots = [LegacySlot(), Slot(), Slot(once_at="2026-02-30 08:30"), Slot(once_at="2026-01-05 08:30:00"),
                 Slot(once_at="2026-01-05 08:30Z"), Slot(once_at="2026-01-05 08:31"),
                 Slot(once_at=MINUTE, weekdays=[1])]
        for previous in slots:
            submitted = Slot(weekdays=previous.weekdays, once_at=MINUTE)
            with self.subTest(previous=previous):
                self.assertIsNone(resolve_once_at(submitted, previous, MONDAY))
        plan = plan_minute(slots, MONDAY)
        self.assertEqual(plan.review, tuple(range(len(slots))))
        self.assertEqual(plan.disable, plan.review)
        self.assertEqual((plan.expired, plan.claimed), ((), ()))
        self.assertIsNone(plan.dispatch)

    def test_never_catches_up_or_repeats_on_the_same_weekday(self):
        slot = Slot(once_at=MINUTE, weekdays=[0])
        for delta in (timedelta(microseconds=1), timedelta(days=1), timedelta(days=7), timedelta(days=365)):
            with self.subTest(delta=delta):
                plan = plan_minute([slot], MONDAY + delta)
                self.assertEqual((plan.expired, plan.disable), ((0,), (0,)))
                self.assertEqual(plan.claimed, ())
                self.assertIsNone(plan.dispatch)
        # A caller persists disable even with no new claims, before a rollback.
        self.assertIsNone(plan_minute([replace(slot, enabled=False)], MONDAY).dispatch)
        self.assertEqual(plan_minute([slot], MONDAY - timedelta(days=7)).disable, ())

    def test_first_due_wins_once_and_all_other_due_slots_are_consumed_in_order(self):
        slots = [Slot(enabled=False), Slot(time="08:30:oops", once=False), Slot(once=False, weekdays=[1]),
                 Slot(once_at="2026-01-12 08:30"), Slot(once_at=MINUTE, profile_name=""),
                 LegacySlot(once=False, force_start=True), Slot(once_at=MINUTE)]
        original = deepcopy(slots)
        plan = plan_minute(slots, MONDAY)
        self.assertEqual(plan.minute, MINUTE)
        self.assertEqual(plan.dispatch, 4)
        self.assertEqual(plan.conflicts, (5, 6))
        self.assertEqual(plan.disable, (4, 6))
        self.assertEqual(plan.claimed, (4, 5, 6))
        self.assertEqual(slots, original)

    def test_expired_review_and_malformed_rules_cannot_block_a_valid_winner(self):
        slots = [Slot(once_at="2025-12-31 08:30"), LegacySlot(), Slot(time="25:01"), LegacySlot(once=False)]
        plan = plan_minute(slots, MONDAY)
        self.assertEqual(plan.expired, (0,))
        self.assertEqual(plan.review, (1, 2))
        self.assertEqual(plan.disable, (0, 1, 2))
        self.assertEqual(plan.dispatch, 3)
        self.assertEqual(plan.claimed, (3,))

    def test_occupied_minute_prevents_new_winners_even_after_edits_and_clock_fold(self):
        fired = {MINUTE: {0, 2}}
        slots = [Slot(once=False), Slot(once=False), Slot(once_at=MINUTE), Slot(once_at=MINUTE)]
        plan = plan_minute(slots, MONDAY.replace(fold=1), fired)
        self.assertIsNone(plan.dispatch)
        self.assertEqual(plan.conflicts, (1, 3))
        self.assertEqual(plan.claimed, (1, 3))
        self.assertEqual(plan.disable, (2, 3))
        self.assertEqual(fired, {MINUTE: {0, 2}})

    def test_claims_do_not_depend_on_history_limit(self):
        slots = [Slot(once=False) for _ in range(51)]
        first = plan_minute(slots, MONDAY)
        self.assertEqual(first.dispatch, 0)
        self.assertEqual(first.conflicts, tuple(range(1, 51)))
        replay = plan_minute(slots, MONDAY, {MINUTE: set(first.claimed)})
        self.assertEqual(replay.claimed, ())
        self.assertIsNone(replay.dispatch)


if __name__ == "__main__":
    unittest.main()
