"""Use real binding policy and queue projection with JSON source documents."""
from __future__ import annotations

import json
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock

from app.queue_preview import queue_preview
from app.slot_binding import DispatchSource, SchedulerConflict, SlotBinding, resolve_binding
from app.storage import _etag


class SlotBindingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.doc = {"name": "daily", "adb": {"address": "private-host:5555", "client_type": "Official"},
                    "tasks": [dict(id="private-wake", type="StartUp", enabled=True, name="private-label",
                                   params={"account_name": "private-user", "startup_retry_command_a": "private-command"}),
                              dict(id="private-fight", type="Fight", enabled=True, name="private-title",
                                   params={"stage": "1-7", "times": 3, "medicine": 1, "series": 3})]}
        self.slots = [{"enabled": True, "profile_name": "daily", "time": "08:00", "once": True,
                       "once_at": "2026-12-24 08:00"}, {"enabled": True, "profile_name": "daily"}]
        self.initial = SlotBinding(12, 0, self.slots, {})

    def load(self, name):
        self.assertEqual(name, "daily")
        return deepcopy(self.doc), _etag(json.dumps(self.doc).encode())

    def inspect(self, payload):
        profile = NS(adb=NS(**payload["adb"]), tasks=[NS(**task) for task in payload["tasks"]])
        calls = [NS(task_id=t.id, type=t.type, params=t.params) for t in profile.tasks]
        result = queue_preview(profile, calls, state={}, source_dir=self.root,
                               now=datetime(2026, 12, 24, tzinfo=timezone.utc), messages=["private-raw-log"],
                               post_action=NS(type="run_command", command="private-post"))
        return result, True

    def mutate(self, binding, action, **options):
        args = dict(load=self.load, inspect=self.inspect, source_etag=self.load("daily")[1],
                    snapshot_id=binding.slot.get("snapshot_id"))
        slots, records = binding.change(action=action, **{**args, **options})
        return SlotBinding(binding.revision + 1, 0, slots, records)

    def test_read_only_views_omit_credentials_commands_task_ids_and_raw_warnings(self):
        before = deepcopy((self.doc, self.slots))
        live = self.initial.compare(self.load, self.inspect)
        self.assertIsNone(live["current"])
        self.assertTrue(live["can_sync"])
        self.assertEqual(live["source"]["budget"]["medicine"], 1)
        self.assertEqual([r["type"] for r in live["source"]["rows"]], ["StartUp", "Fight"])
        self.assertNotIn("private-", json.dumps(live))
        self.assertEqual((self.doc, self.slots), before)
        self.assertFalse(list(self.root.iterdir()))
        fixed = self.mutate(self.initial, "pin")
        self.assertFalse(fixed.slot["enabled"])
        self.assertIsNone(fixed.slot["once_at"])
        self.assertTrue(fixed.slot["once"])
        self.assertEqual(fixed.slots[1], self.slots[1])
        self.assertFalse(fixed.compare(self.load, self.inspect)["can_sync"])
        self.assertEqual((self.doc, self.slots), before)
        self.assertFalse(self.initial.records)

    def test_fixed_source_drift_sync_then_follow_replaces_only_one_record(self):
        fixed = self.mutate(self.initial, "pin")
        first = fixed.slot["snapshot_id"]
        self.doc["tasks"][1]["params"].update(medicine=4, times=6)
        prior = deepcopy(fixed.records)
        view = fixed.compare(self.load, self.inspect)
        self.assertTrue(view["changes"] and view["can_sync"])
        self.assertEqual(view["current"]["budget"]["medicine"], 1)
        self.assertEqual(view["source"]["budget"]["medicine"], 4)
        self.assertNotIn("private-", json.dumps(view))
        dispatch, _ = resolve_binding("daily", fixed.records[first], self.load)
        self.assertEqual(dispatch["tasks"][1]["params"]["times"], 3)
        dispatch["tasks"].clear()
        updated = self.mutate(fixed, "sync")
        second = updated.slot["snapshot_id"]
        self.assertNotEqual(first, second)
        self.assertEqual(list(updated.records), [second])
        self.assertEqual(fixed.records, prior)
        self.assertEqual(resolve_binding("daily", updated.records[second], self.load)[0], self.doc)
        live = self.mutate(updated, "follow")
        self.assertFalse(live.records)
        self.assertIsNone(live.slot["snapshot_id"])
        self.assertFalse(live.slot["enabled"])
        self.doc["tasks"][1]["params"]["times"] = 42
        self.assertEqual(resolve_binding("daily", None, self.load)[0], self.doc)

    def test_other_slot_cannot_be_changed_or_turned_on(self):
        first = self.mutate(self.initial, "pin")
        other = SlotBinding(13, 1, first.slots, first.records)
        slots, records = other.change(action="pin", load=self.load, source_etag=self.load("daily")[1],
                                      inspect=self.inspect, snapshot_id=None)
        old = deepcopy(records)
        self.doc["tasks"][1]["params"]["medicine"] = 7
        result = self.mutate(SlotBinding(14, 0, slots, records), "sync")
        self.assertEqual(len(result.records), 2)
        key = slots[1]["snapshot_id"]
        self.assertEqual(result.records[key], old[key])
        self.assertFalse(any(slot["enabled"] for slot in result.slots))

    def test_missing_invalid_or_changed_identity_never_executes_fixed_or_falls_back(self):
        fixed = self.mutate(self.initial, "pin")
        record = fixed.records[fixed.slot["snapshot_id"]]
        for error, state in ((FileNotFoundError(), "missing"), (ValueError("private-file"), "invalid"),
                             (OSError("private-path"), "invalid")):
            with self.subTest(state=state):
                load = Mock(side_effect=error)
                result = fixed.compare(load, self.inspect)
                self.assertEqual(result["source_state"], state)
                self.assertIsNone(result["source"])
                self.assertTrue(result["current"] and result["blockers"])
                self.assertFalse(result["can_sync"])
                self.assertNotIn("private-", json.dumps(result))
                with self.assertRaises(type(error)):
                    resolve_binding("daily", record, load)
                with self.assertRaises(ValueError):
                    self.mutate(fixed, "sync", load=load, source_etag=None)
                released = self.mutate(fixed, "follow", load=load, source_etag=None)
                self.assertFalse(released.records or released.slot["enabled"])
        self.doc["tasks"][0]["params"]["account_name"] = "private-other"
        with self.assertRaises(SchedulerConflict):
            resolve_binding("daily", record, self.load)
        self.doc["adb"]["address"] = "private-replaced"
        result = fixed.compare(self.load, self.inspect)
        self.assertTrue(result["blockers"] and result["can_sync"])
        self.assertNotIn("private-", json.dumps(result))

    def test_stale_etags_and_wrong_action_or_slot_are_rejected(self):
        fixed = self.mutate(self.initial, "pin")
        old = fixed.compare(self.load, self.inspect)["source_etag"]
        self.doc["tasks"][1]["params"]["times"] += 1
        for action in ("follow", "sync"):
            with self.assertRaises(SchedulerConflict):
                self.mutate(fixed, action, source_etag=old)
            with self.assertRaises(SchedulerConflict):
                self.mutate(fixed, action, snapshot_id="0" * 32)
        with self.assertRaises(SchedulerConflict):
            self.mutate(fixed, "pin")
        with self.assertRaises(SchedulerConflict):
            self.mutate(self.initial, "sync")
        for index in (-1, 2):
            with self.assertRaises(SchedulerConflict):
                SlotBinding(13, index, self.slots, {})

    def test_launch_window_rechecks_edition_and_prevents_late_target_substitution(self):
        fixed = self.mutate(self.initial, "pin")
        frozen = DispatchSource("daily", fixed.slot["snapshot_id"], 3)
        follow = DispatchSource("daily", None, 3)
        original, tag = frozen.resolve(3, fixed.records, self.load)
        self.assertEqual(follow.resolve(3, fixed.records, self.load), (original, tag))
        self.doc["tasks"][1]["params"]["medicine"] = 99
        with self.assertRaises(SchedulerConflict):
            follow.resolve(3, fixed.records, self.load, previous_etag=tag)
        self.assertEqual(frozen.resolve(3, fixed.records, self.load, previous_etag=tag)[0], original)
        with self.assertRaises(SchedulerConflict):
            frozen.resolve(3, {}, self.load, previous_etag=tag)
        self.doc["adb"]["address"] = "other-device"
        with self.assertRaises(SchedulerConflict):
            frozen.resolve(3, fixed.records, self.load, previous_etag=tag)
        for target in (frozen, follow):
            loader = Mock(side_effect=AssertionError("Changed schedule should abort before loading"))
            with self.assertRaises(SchedulerConflict):
                target.resolve(4, fixed.records, loader, previous_etag=tag)

    def test_duplicate_task_ids_in_modified_source_allow_detaching_but_not_syncing(self):
        fixed = self.mutate(self.initial, "pin")
        self.doc["tasks"].append(deepcopy(self.doc["tasks"][0]))
        view = fixed.compare(self.load, self.inspect)
        self.assertEqual(view["source_state"], "invalid")
        self.assertFalse(view["can_sync"])
        self.assertFalse(self.mutate(fixed, "follow", source_etag=None).records)

    def test_high_risk_or_uninspectable_source_cannot_be_pinned_or_synced(self):
        fixed = self.mutate(self.initial, "pin")
        self.doc["tasks"][1]["params"]["stone"] = 2
        view = fixed.compare(self.load, self.inspect)
        self.assertTrue(view["source"]["risks"])
        self.assertFalse(view["can_sync"])
        for slot, action in ((fixed, "sync"), (self.initial, "pin")):
            with self.assertRaises(ValueError):
                self.mutate(slot, action)
        broken = Mock(side_effect=ValueError("private-data"))
        view = fixed.compare(self.load, broken)
        self.assertFalse(view["can_sync"])
        self.assertNotIn("private-", json.dumps(view))
        with self.assertRaises(ValueError):
            self.mutate(fixed, "sync", inspect=broken)
