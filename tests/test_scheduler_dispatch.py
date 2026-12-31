import asyncio
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, Mock, call, patch

from app.events import EventBus
from app.models import EmulatorLaunchConfig, SchedulerConfig, TimerSlot
from app.run_guard import RunGuard
from app.scheduler import SchedulerConflict, SchedulerService


MONDAY = datetime(2026, 1, 5, 8, 30)


def slot(name="daily", *, time="08:30", **options):
    return TimerSlot(enabled=True, time=time, profile_name=name, **options)


def config(*slots, launch=False):
    return SchedulerConfig(
        enabled=True, slots=list(slots),
        emulator_launch=EmulatorLaunchConfig(enabled=launch, command="docker start test", wait_seconds=0),
    )


class SchedulerDispatchTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "scheduler.json"
        self.events = EventBus()
        self.run_profile = AsyncMock()
        self.scheduler = self.service()
        self.clock = self.enterContext(patch("app.scheduler.datetime"))
        self.clock.now.return_value = MONDAY
        self.spawn = self.enterContext(patch("app.scheduler.spawn_command", new_callable=AsyncMock))

    def service(self, **kwargs):
        service = SchedulerService(self.events, self.path, self.run_profile, **kwargs)
        self.addAsyncCleanup(service.stop)
        return service

    async def drain(self, service):
        await asyncio.gather(*service._dispatches, return_exceptions=True)
        self.assertFalse(service._dispatches)

    async def run_in_separate_minutes(self, service, names, *, launch=False):
        # Each callback result needs its own winning minute, not a conflict.
        times = [MONDAY + timedelta(minutes=i) for i in range(len(names))]
        slots = [slot(name, time=when.strftime("%H:%M")) for name, when in zip(names, times)]
        service.update_config(config(*slots, launch=launch))
        for when in times:
            service._tick(when)
            await self.drain(service)

    async def test_origin_is_captured_before_edits_and_history_links_only_launched_run(self):
        service = self.service(include_run_origin=True)
        self.run_profile.return_value = Mock(run_id='b' * 32)
        service.update_config(config(slot('first', time='08:29'),slot('second', once=True),slot('conflict')))
        service._tick(MONDAY)
        await self.drain(service)
        self.run_profile.assert_awaited_once_with('second', force_start=False, schedule={
            'slot':2,'time':'08:30','mode':'follow','once':True,'force':False})
        winner, other = self.service().history[:2]
        self.assertEqual(winner['run_id'],'b' * 32)
        self.assertEqual(other['status'],'conflict')
        self.assertNotIn('run_id',other)

    async def test_invalid_optional_callback_id_cannot_corrupt_schedule_file(self):
        service = self.service(include_run_origin=True)
        self.run_profile.return_value = Mock(run_id='private')
        service.update_config(config(slot()))
        service._tick(MONDAY)
        await self.drain(service)
        saved = self.service().history[0]
        self.assertEqual(saved['status'],'dispatched')
        self.assertNotIn('run_id',saved)

    async def test_claim_survives_settings_updates_restart_and_clock_rollback(self):
        scheduler = self.scheduler
        scheduler.update_config(config(slot(force_start=True)))
        scheduler._tick(MONDAY)
        self.run_profile.assert_not_awaited()
        # Claim and snapshot precede all callbacks and any subsequent settings PUT.
        scheduler.update_config(config(slot("edited")))
        scheduler._tick(MONDAY.replace(second=59))
        await self.drain(scheduler)
        self.run_profile.assert_awaited_once_with("daily", force_start=True)
        self.assertEqual(scheduler.history[0]["scheduled_at"], "2026-01-05 08:30")
        self.assertEqual(scheduler.history[0]["status"], "dispatched")
        self.assertNotIn("_runtime", scheduler.config.model_dump())

        restarted = self.service()
        restarted._tick(MONDAY)
        self.assertFalse(restarted._dispatches)
        updated = restarted.config
        updated.slots[0].time = "08:31"
        restarted.update_config(updated)
        restarted._tick(MONDAY + timedelta(minutes=1))
        await self.drain(restarted)
        restarted.update_config(config(slot()))
        restarted._tick(MONDAY)
        restarted._tick(MONDAY + timedelta(days=1))
        await self.drain(restarted)
        self.assertEqual(self.run_profile.await_args_list, [
            call("daily", force_start=True), call("edited", force_start=False), call("daily", force_start=False),
        ])

    async def test_weekday_default_empty_and_missed_minutes(self):
        legacy = {"enabled": True, "time": "08:30", "profile_name": "legacy"}
        self.path.write_text(json.dumps({"enabled": True, "slots": [legacy]}), encoding="utf-8")
        scheduler = self.service()
        updated = scheduler.config
        self.assertEqual(updated.slots[0].weekdays, list(range(7)))
        self.assertFalse(updated.slots[0].once)
        updated.slots.extend([slot("empty", weekdays=[]), slot("sun", weekdays=[6]),
                              TimerSlot(enabled=True, time="08:30:oops", profile_name="invalid")])
        scheduler.update_config(updated)
        scheduler._tick(MONDAY - timedelta(seconds=1))
        scheduler._tick(MONDAY + timedelta(minutes=1))
        self.assertFalse(scheduler._dispatches)
        scheduler._tick(MONDAY + timedelta(days=6))
        await self.drain(scheduler)
        self.assertEqual([item["profile_name"] for item in scheduler.history], ["legacy", "sun"])
        self.assertEqual([item["status"] for item in scheduler.history], ["dispatched", "conflict"])
        self.run_profile.assert_awaited_once_with("legacy", force_start=False)
        for day in (-1, 7, True, 1.5):
            with self.assertRaises(ValueError):
                TimerSlot(weekdays=[day])

    async def test_once_is_disabled_atomically_before_busy_callback(self):
        self.run_profile.side_effect = RuntimeError("busy")
        self.scheduler.update_config(config(slot(once=True, weekdays=[0])))
        self.scheduler._tick(MONDAY - timedelta(days=1))
        self.assertTrue(self.scheduler.config.slots[0].enabled)
        self.scheduler._tick(MONDAY)
        self.assertFalse(self.scheduler.config.slots[0].enabled)
        on_disk = self.service()
        self.assertFalse(on_disk.config.slots[0].enabled)
        self.assertEqual(on_disk.history[0]["status"], "interrupted")
        self.run_profile.assert_not_awaited()
        await self.drain(self.scheduler)
        restarted = self.service()
        self.assertEqual(restarted.history[0]["status"], "busy")
        restarted._tick(MONDAY + timedelta(days=7))
        self.assertFalse(restarted._dispatches)
        self.run_profile.assert_awaited_once()

    async def test_conflicts_are_durable_and_never_promoted_when_the_winner_fails(self):
        preflight = Mock(side_effect=FileNotFoundError())
        scheduler = self.service(preflight=preflight)
        scheduler.update_config(config(
            slot("missing", once=True), slot("other", once=True, force_start=True), slot("weekly"), launch=True,
        ))
        scheduler._tick(MONDAY)
        preflight.assert_not_called()
        on_disk = self.service()
        self.assertEqual(on_disk.config.revision, 2)  # One atomic change for both disablements.
        self.assertEqual([s.enabled for s in on_disk.config.slots], [False, False, True])
        self.assertEqual([h["status"] for h in on_disk.history], ["interrupted", "conflict", "conflict"])
        self.assertEqual(on_disk._runtime.fired["2026-01-05 08:30"], {0, 1, 2})
        await self.drain(scheduler)
        self.assertEqual([h["status"] for h in scheduler.history], ["missing_profile", "conflict", "conflict"])
        preflight.assert_called_once_with("missing")
        self.spawn.assert_not_awaited()
        self.run_profile.assert_not_awaited()

    async def test_new_slot_cannot_win_an_already_claimed_minute_after_restart(self):
        self.scheduler.update_config(config(slot("first")))
        self.scheduler._tick(MONDAY)
        await self.drain(self.scheduler)
        restarted = self.service()
        self.assertEqual(restarted.config.revision, 1)  # Runtime-only updates don't invalidate settings.
        restarted.update_config(config(slot("first"), slot("late", force_start=True)))
        restarted._tick(MONDAY.replace(second=50))
        self.assertFalse(restarted._dispatches)
        self.assertEqual([h["status"] for h in restarted.history], ["conflict", "dispatched"])
        self.assertEqual(self.service()._runtime.fired["2026-01-05 08:30"], {0, 1})
        self.run_profile.assert_awaited_once_with("first", force_start=False)

    async def test_stale_and_legacy_clients_cannot_renew_or_reactivate_consumed_once(self):
        self.assertEqual(self.scheduler.config.revision, 0)
        first = self.scheduler.update_config(config(slot(once=True, once_at="2099-01-01 08:30")))
        self.assertEqual((first.revision, first.slots[0].once_at), (1, "2026-01-05 08:30"))
        with self.assertRaises(SchedulerConflict):
            self.scheduler.update_config(config(slot(once=True, time="09:00")))
        self.scheduler._tick(MONDAY)
        await self.drain(self.scheduler)
        restarted = self.service()
        self.assertEqual(restarted.config.revision, 2)
        previous = self.path.read_bytes()
        for stale in (first, config(slot(once=True)), config(slot(once=False)), config(), config(TimerSlot())):
            with self.subTest(stale=stale), self.assertRaises(SchedulerConflict):
                restarted.update_config(stale)
        self.assertEqual(self.path.read_bytes(), previous)
        self.assertFalse(restarted.config.slots[0].enabled)
        current = restarted.config
        current.slots[0].enabled = True
        rearmed = restarted.update_config(current)
        self.assertEqual((rearmed.revision, rearmed.slots[0].once_at), (3, "2026-01-06 08:30"))
        restarted._tick(MONDAY)
        self.assertFalse(restarted._dispatches)
        self.run_profile.assert_awaited_once()

    async def test_late_save_does_not_move_deadline_and_expiry_alone_survives_rollback(self):
        self.scheduler.update_config(config(slot(once=True, weekdays=[0])))
        self.clock.now.return_value = MONDAY + timedelta(minutes=1)
        edited = config(slot("renamed", once=True, weekdays=[0], once_at="2099-01-01 08:30"))
        saved = self.scheduler.update_config(edited)
        self.assertEqual(saved.slots[0].once_at, "2026-01-05 08:30")
        self.scheduler._tick(self.clock.now.return_value)
        restarted = self.service()
        self.assertEqual(restarted.config.revision, 3)
        self.assertFalse(restarted.config.slots[0].enabled)
        self.assertEqual(restarted.history[0]["status"], "expired")
        self.assertEqual(restarted.history[0]["scheduled_at"], "2026-01-05 08:30")
        self.assertEqual(restarted._runtime.fired, {})
        restarted._tick(MONDAY)
        restarted._tick(MONDAY + timedelta(days=7))
        self.assertFalse(restarted._dispatches)
        self.assertEqual(len(restarted.history), 1)
        self.run_profile.assert_not_awaited()

    async def test_legacy_once_needs_review_but_empty_weekdays_remain_inert(self):
        legacy = {"enabled": True, "time": "08:30", "once": True, "profile_name": "legacy"}
        self.path.write_text(json.dumps({
            "enabled": True, "slots": [legacy, {**legacy, "weekdays": []}],
        }), encoding="utf-8")
        scheduler = self.service()
        updated = scheduler.config
        self.assertEqual(updated.revision, 0)
        updated.post_action.type = "exit_game"
        self.assertIsNone(scheduler.update_config(updated).slots[0].once_at)
        scheduler._tick(MONDAY)
        self.assertFalse(scheduler._dispatches)
        restarted = self.service()
        self.assertEqual(restarted.config.revision, 2)
        self.assertEqual([s.enabled for s in restarted.config.slots], [False, True])
        self.assertEqual([h["status"] for h in restarted.history], ["review"])
        self.assertEqual(restarted._runtime.fired, {})
        self.run_profile.assert_not_awaited()

    async def test_failed_atomic_replace_neither_dispatches_nor_consumes_the_slot(self):
        initial = self.scheduler.update_config(config(slot(once=True)))
        previous = self.path.read_bytes()
        with patch("app.scheduler._replace_with_retry", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.scheduler._tick(MONDAY)
            edited = config(slot("edited"))
            edited.revision = initial.revision
            with self.assertRaises(OSError):
                self.scheduler.update_config(edited)
        self.assertEqual(self.path.read_bytes(), previous)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        self.assertEqual(self.scheduler.config, initial)
        self.assertFalse(self.scheduler._dispatches)
        self.assertEqual(self.scheduler.history, [])
        self.scheduler._tick(MONDAY)
        await self.drain(self.scheduler)
        self.run_profile.assert_awaited_once()

    async def test_callback_results_are_categorized_and_history_is_a_copy(self):
        async def run(name, *, force_start):
            if name != "ok":
                raise {"busy": RuntimeError, "gone": FileNotFoundError, "blocked": ValueError, "err": OSError}[name]()

        self.run_profile.side_effect = run
        names = ["ok", "busy", "gone", "blocked", "err", ""]
        await self.run_in_separate_minutes(self.scheduler, names)
        history = self.scheduler.history[::-1]
        self.assertEqual([entry["status"] for entry in history], [
            "dispatched", "busy", "missing_profile", "policy_rejected", "error", "missing_profile",
        ])
        history[0]["status"] = "changed"
        self.assertEqual(self.scheduler.history[-1]["status"], "dispatched")
        self.assertEqual(self.run_profile.await_count, 5)

    async def test_host_only_preflight_skips_launch_but_still_dispatches(self):
        service = self.service(preflight=lambda profile: False)
        await self.run_in_separate_minutes(service, ["sync"], launch=True)
        self.spawn.assert_not_awaited()
        self.run_profile.assert_awaited_once_with("sync", force_start=False)

    async def test_preflight_rejection_precedes_any_host_side_effect(self):
        preflight = Mock(side_effect=[FileNotFoundError(), ValueError()])
        scheduler = self.service(preflight=preflight)
        await self.run_in_separate_minutes(scheduler, ["missing", "forbidden"], launch=True)
        self.assertEqual(preflight.call_args_list, [call("missing"), call("forbidden")])
        self.assertEqual([entry["status"] for entry in reversed(scheduler.history)], ["missing_profile", "policy_rejected"])
        self.spawn.assert_not_awaited()
        self.run_profile.assert_not_awaited()

    async def test_review_blocks_even_force_start_and_consumes_the_once_minute(self):
        guard = RunGuard()
        guard.protect("interrupted")
        service = self.service(guard=guard)
        service.update_config(config(slot(once=True, force_start=True), launch=True))
        service._tick(MONDAY)
        await self.drain(service)
        self.assertEqual(service.history[0]["status"], "review")
        self.assertFalse(service.config.slots[0].enabled)
        guard.acknowledge(guard.review(idle=True)["id"], idle=True)
        service._tick(MONDAY)
        service._tick(MONDAY + timedelta(days=1))
        self.spawn.assert_not_awaited()
        self.run_profile.assert_not_awaited()

    async def test_mid_launch_protection_invalidates_already_claimed_task_even_after_ack(self):
        guard = RunGuard()
        service = self.service(guard=guard)
        async def simulate_launch(_):
            guard.protect("missing_receipt")
            guard.acknowledge(guard.review(idle=True)["id"], idle=True)
        with patch.object(service, "_launch_emulator", side_effect=simulate_launch):
            await self.run_in_separate_minutes(service, ["daily"], launch=True)
        self.assertEqual(service.history[0]["status"], "review")
        self.run_profile.assert_not_awaited()

    async def test_unsafe_missing_or_unsuccessful_launch_never_starts_run(self):
        proc = Mock(returncode=None)

        async def wait():
            proc.returncode = 1
            return 1

        proc.wait = AsyncMock(side_effect=wait)
        self.spawn.side_effect = [ValueError(), FileNotFoundError(), proc]
        await self.run_in_separate_minutes(self.scheduler, ["a", "b", "c"], launch=True)
        proc.wait.assert_awaited_once()
        self.assertEqual([entry["status"] for entry in reversed(self.scheduler.history)], [
            "policy_rejected", "launch_failed", "launch_failed",
        ])
        self.run_profile.assert_not_awaited()

    async def test_blocked_docker_wait_does_not_delay_other_slots_or_ticks_and_is_reaped(self):
        waiting, killed = asyncio.Event(), asyncio.Event()
        proc = Mock(returncode=None)

        async def wait():
            waiting.set()
            await killed.wait()
            proc.returncode = -9
            return -9

        proc.wait = AsyncMock(side_effect=wait)
        proc.kill.side_effect = killed.set
        self.spawn.return_value = proc
        self.scheduler.update_config(config(slot("slow"), slot("fast", start_emulator=False), launch=True))
        self.scheduler._tick(MONDAY)
        await asyncio.wait_for(waiting.wait(), timeout=2)
        self.run_profile.assert_not_awaited()
        self.assertEqual(self.scheduler.history[1]["status"], "conflict")
        updated = self.scheduler.config
        updated.slots[1].time = "08:31"
        self.scheduler.update_config(updated)
        self.scheduler._tick(MONDAY + timedelta(minutes=1))
        await asyncio.sleep(0)
        self.run_profile.assert_awaited_once_with("fast", force_start=False)
        updated = self.scheduler.config
        updated.slots[1].time = "08:32"
        self.scheduler.update_config(updated)
        self.scheduler._tick(MONDAY + timedelta(minutes=2))
        await asyncio.sleep(0)
        self.assertEqual(self.run_profile.await_count, 2)
        await asyncio.wait_for(self.scheduler.stop(), timeout=2)
        self.assertFalse(self.scheduler._dispatches)
        proc.kill.assert_called_once()
        self.assertEqual(proc.returncode, -9)
        self.assertEqual([entry["status"] for entry in self.service().history], [
            "dispatched", "dispatched", "cancelled", "conflict",
        ])

    async def test_history_limit_is_independent_of_current_minute_claims(self):
        self.scheduler.update_config(config(*(slot(str(index)) for index in range(51))))
        self.scheduler._tick(MONDAY)
        await self.drain(self.scheduler)
        restarted = self.service()
        self.assertEqual(len(restarted.history), 50)
        self.assertEqual(restarted.history[0]["status"], "dispatched")
        self.assertTrue(all(entry["status"] == "conflict" for entry in restarted.history[1:]))
        self.assertEqual(restarted._runtime.fired["2026-01-05 08:30"], set(range(51)))
        restarted._tick(MONDAY.replace(second=50))
        self.assertFalse(restarted._dispatches)
        self.assertEqual(restarted.history, self.scheduler.history)
        self.run_profile.assert_awaited_once_with("0", force_start=False)
