import json
import unittest
from copy import deepcopy
from datetime import datetime, timezone
from uuid import UUID

from app.schedule_snapshots import (
    make_snapshot, snapshot_changes, snapshot_identity_changed, validate_candidate,
    validate_snapshots, validate_transition,
)


SECRET = "NOT_FOR_DISPLAY"


def profile():
    return {
        "name": "daily", "description": "测试", "hidden_builtins": [],
        "adb": {"address": "127.0.0.1:5555", "client_type": "Official", "adb_path": "adb",
                "connect_config": {"name": "General"}},
        "tasks": [
            {"id": "wake", "type": "StartUp", "enabled": True,
             "params": {"account": SECRET, "client_type": "Official", "start_game_enabled": True}},
            {"id": "fight", "type": "Fight", "enabled": True, "name": "作战", "strategy": {},
             "params": {"stage": "1-7", "medicine": 1, "stone": 0, "times": 5, "series": 2}},
            {"id": "recruit", "type": "Recruit", "params": {"max_times": 4}},
        ],
    }


def slot(key):
    return {"profile_name": "daily", "snapshot_id": key}


class RecordsTest(unittest.TestCase):
    def test_duration_in_snapshots_is_strict_and_review_includes_post_policy(self):
        base = profile()
        self.assertEqual(snapshot_changes(base, dict(base, duration_limit=None)), [])
        fixed = dict(base, duration_limit={"minutes": 30})
        self.assertEqual(snapshot_changes(fixed, dict(base, duration_limit={
            "minutes": 30, "execute_post_actions": False})), [])
        changed = dict(base, duration_limit={"minutes": 30, "execute_post_actions": True})
        self.assertEqual(snapshot_changes(fixed, changed),
                         ["运行时长上限：30 分钟，到点跳过后置动作 → 30 分钟，到点按条件执行后置动作。"])
        self.assertFalse(snapshot_identity_changed(fixed, changed))
        self.assertIn("关闭", snapshot_changes(base, fixed)[0])
        for limit in ([], {}, {"minutes": 5, "command": SECRET}, {"minutes": 5, "execute_post_actions": 1},
                      *({"minutes": m} for m in [True, 0, 3.5, "10", 11452])):
            self.assert_invalid(validate_candidate, dict(base, duration_limit=limit))

    def assert_invalid(self, function, *args):
        with self.assertRaises(ValueError) as caught:
            function(*args)
        self.assertNotIn(SECRET, str(caught.exception))

    def test_creation_detaches_nested_values_and_survives_json_reformatting(self):
        original = profile()
        original["tasks"][1]["extension"] = {"计划": [1, 2.5, True, None]}
        key, record = make_snapshot(2, original)
        self.assertRegex(key, r"^[0-9a-f]{32}$")
        self.assertEqual(UUID(hex=key).version, 4)
        self.assertNotEqual(make_snapshot(2, original)[0], key)
        self.assertEqual(record["slot_index"], 2)
        self.assertEqual(datetime.fromisoformat(record["created_at"]).tzinfo, timezone.utc)
        self.assertEqual(record["profile"], original)
        original["tasks"][1]["extension"]["计划"].clear()
        self.assertEqual(len(record["profile"]["tasks"][1]["extension"]["计划"]), 4)
        records = json.loads(json.dumps({key: record}, indent=4, allow_nan=False))
        records[key]["profile"] = dict(reversed(records[key]["profile"].items()))
        validate_snapshots([{}, {"snapshot_id": None}, slot(key)], records)
        record["profile"]["adb"]["address"] = SECRET
        self.assertEqual(original["adb"]["address"], "127.0.0.1:5555")

    def test_legacy_and_sparse_slots_do_not_consume_quota(self):
        validate_snapshots([], {})
        slots = [{}, {"profile_name": ""}, {"snapshot_id": None}] * 100
        validate_snapshots(slots, {})
        records = {}
        for _ in range(16):
            key, records_entry = make_snapshot(len(slots), {"name": "daily", "tasks": [{"id": "a", "type": "Fight"}]})
            records[key] = records_entry
            slots.extend([slot(key), {}])
        validate_snapshots(slots, records)
        key, record = make_snapshot(len(slots), profile())
        self.assert_invalid(validate_snapshots, [*slots, slot(key)], {**records, key: record})

    def test_bijection_and_source_name_are_mandatory_even_for_disabled_slots(self):
        key, record = make_snapshot(0, profile())
        fixed, records = slot(key), {key: record}
        for slots, data in (
            (None, {}), ([None], {}), ([], None), ([], []), ([], records), ([fixed], {}),
            ([{}], records), ([fixed, fixed], records), ([{}, fixed], records),
            ([{**fixed, "enabled": False, "profile_name": "Daily"}], records),
            ([{"snapshot_id": key}], records), ([fixed], {key: record, "b" * 32: record}),
            ([fixed], {key: None}), ([fixed], {key: {}}),
        ):
            with self.subTest(case=type(data)):
                self.assert_invalid(validate_snapshots, slots, data)
        for invalid in ("", " ", SECRET, "a" * 31, "A" * 32, 0, False, [], {}):
            self.assert_invalid(validate_snapshots, [slot(invalid)], {})

    def test_rekeying_moving_or_editing_otherwise_valid_payload_fails(self):
        key, record = make_snapshot(0, profile())
        replacement = make_snapshot(0, profile())[0]
        self.assert_invalid(validate_snapshots, [slot(replacement)], {replacement: record})
        self.assert_invalid(validate_snapshots, [{}, slot(key)], {key: {**record, "slot_index": 1}})
        for patch in (
            {"created_at": "2024-01-01T00:00:00.000000+00:00"}, {"created_at": SECRET},
            {"created_at": "2025-01-01T00:00:00"}, {"sha256": SECRET}, {"version": 2},
            {"version": True}, {"slot_index": False}, {"slot_index": 0.0}, {"extra": SECRET},
            {"profile": {**profile(), "description": SECRET}},
        ):
            self.assert_invalid(validate_snapshots, [slot(key)], {key: {**record, **patch}})
        for field in record:
            missing = record.copy()
            del missing[field]
            self.assert_invalid(validate_snapshots, [slot(key)], {key: missing})
        record["profile"]["tasks"][1]["params"]["times"] += 1
        self.assert_invalid(validate_snapshots, [slot(key)], {key: record})

    def test_malformed_profiles_and_tasks_are_not_coerced(self):
        for index in (-1, False, 0.0, "0", None):
            self.assert_invalid(make_snapshot, index, profile())
        for bad in (None, [], {}, {"name": " "}, {"name": []}, {"name": "daily", "tasks": {}},
                    {"name": "daily", "adb": {"address": []}}, {"name": "daily", "hidden_builtins": [1]},
                    {"name": "daily", "adb": {"connect_config": []}}):
            self.assert_invalid(make_snapshot, 0, bad)
        task = {"id": SECRET, "type": "Fight"}
        for tasks in ([task, task], [None], [{}], [{"id": SECRET}], [{"type": SECRET}],
                      *([{**task, key: value}] for key, value in (
                          ("id", " "), ("id", 1), ("type", ""), ("type", []), ("enabled", 1),
                          ("name", 2), ("params", []), ("strategy", None)))):
            self.assert_invalid(make_snapshot, 0, {"name": "daily", "tasks": tasks})

    def test_json_must_be_lossless_finite_and_encodable(self):
        cycle = []
        cycle.append(cycle)
        for value in (float("nan"), float("inf"), -float("inf"), b"bytes", (1, 2),
                      {1: SECRET}, "\ud800", cycle, object()):
            bad = profile()
            bad["tasks"][1]["params"][SECRET] = [value]
            self.assert_invalid(make_snapshot, 0, bad)
            key, record = make_snapshot(0, profile())
            record["profile"] = bad
            self.assert_invalid(validate_snapshots, [slot(key)], {key: record})

    def test_candidate_is_checked_for_review_without_freeze_quota(self):
        candidate = profile()
        candidate["description"] = "x" * (512 * 1024)
        validate_candidate(candidate)
        self.assert_invalid(make_snapshot, 0, candidate)
        candidate["tasks"].append(deepcopy(candidate["tasks"][0]))
        self.assert_invalid(validate_candidate, candidate)
        candidate["tasks"].pop()
        candidate["tasks"][1]["params"][SECRET] = [float("nan")]
        self.assert_invalid(validate_candidate, candidate)

    def test_limit_includes_metadata_and_counts_utf8_bytes_not_characters(self):
        base = {"name": "daily", "description": "", "tasks": []}
        _, sample = make_snapshot(0, base)
        overhead = len(json.dumps(sample, ensure_ascii=False, separators=(",", ":")).encode())
        count, rest = divmod(512 * 1024 - overhead, 3)
        base["description"] = "汉" * count + "a" * rest
        key, record = make_snapshot(0, base)
        validate_snapshots([slot(key)], {key: record})
        base["description"] += "x"
        self.assert_invalid(make_snapshot, 0, base)
        record["profile"] = base
        self.assert_invalid(validate_snapshots, [slot(key)], {key: record})


class TransitionTest(unittest.TestCase):
    def test_ordinary_rule_edits_and_unbound_slots_are_independent(self):
        fixed = slot("a" * 32)
        before = [{}, fixed, {"profile_name": "other"}]
        after = [{"snapshot_id": None}, {**fixed, "enabled": True, "time": "09:15", "once": True,
                                         "weekdays": [0], "once_at": "2026-01-05 09:15"}]
        validate_transition(before, after)
        validate_transition(after, before)

    def test_ordinary_save_cannot_attach_move_rename_replace_or_remove_a_snapshot(self):
        first, second = slot("a" * 32), slot("b" * 32)
        for after in ([], [{}], [slot(None)], [second], [{}, first], [first, first],
                      [{**first, "profile_name": "other"}], [{**first, "snapshot_id": ""}]):
            for before, updated in (([first], after), (after, [first])):
                with self.assertRaises(ValueError):
                    validate_transition(before, updated)
        with self.assertRaises(ValueError):
            validate_transition([first, second], [second, first])


class IdentityTest(unittest.TestCase):
    def test_account_alias_matches_mapper_including_explicit_empty_value(self):
        fixed, source = profile(), profile()
        params = source["tasks"][0]["params"]
        params["account_name"] = params.pop("account")
        self.assertFalse(snapshot_identity_changed(fixed, source))
        params["account"] = "ignored"
        self.assertFalse(snapshot_identity_changed(fixed, source))
        params["account_name"] = ""
        self.assertTrue(snapshot_identity_changed(fixed, source))
        self.assertIn("账号", "".join(snapshot_changes(fixed, source)))

    def test_all_wake_targets_matter_even_when_the_first_is_disabled(self):
        fixed = profile()
        fixed["tasks"].append({**deepcopy(fixed["tasks"][0]), "id": "other"})
        fixed["tasks"][0]["enabled"] = False
        for index in (0, -1):
            for field, value in (("account", "new"), ("client_type", "Bilibili"), ("enable", False),
                                 ("start_game_enabled", False), ("connection", "other")):
                source = deepcopy(fixed)
                source["tasks"][index]["params"][field] = value
                self.assertTrue(snapshot_identity_changed(fixed, source))
        source = deepcopy(fixed)
        source["tasks"][0]["enabled"] = True
        self.assertTrue(snapshot_identity_changed(fixed, source))
        source["tasks"].pop(0)
        self.assertTrue(snapshot_identity_changed(fixed, source))

    def test_connection_changes_include_nested_device_selection(self):
        for field, value in (("address", SECRET), ("adb_path", SECRET), ("client_type", "Bilibili"),
                             ("connect_config", {"name": SECRET}), ("connect_config", {"preset": SECRET})):
            source = profile()
            source["adb"][field] = value
            self.assertTrue(snapshot_identity_changed(profile(), source))
        a, b = profile(), profile()
        a["adb"]["connect_config"] = {"flag": True}
        b["adb"]["connect_config"] = {"flag": 1}
        self.assertTrue(snapshot_identity_changed(a, b))

    def test_ordinary_tasks_and_non_target_wake_settings_do_not_block(self):
        source = profile()
        source["tasks"][1]["params"].update(stage="new", times=20, account="not-a-login")
        source["tasks"][0]["params"].update(auto_update_game=True, startup_retry_times=5)
        source["tasks"][0].update(id="renamed", name="other")
        source["tasks"].insert(0, {"id": "another", "type": "Award"})
        source["tasks"].pop()
        self.assertFalse(snapshot_identity_changed(profile(), source))


class ChangesTest(unittest.TestCase):
    def test_review_is_directional_and_distinguishes_order_add_remove_switch_and_budget(self):
        fixed, source = profile(), profile()
        self.assertEqual(snapshot_changes(fixed, source), [])
        wake, fight, _ = source["tasks"]
        fight["enabled"] = False
        fight["params"].update(times=8, medicine=3, stone=2, stage=SECRET)
        source["tasks"] = [fight, wake, {"id": SECRET, "type": "Custom"}]
        before = deepcopy((fixed, source))
        report = "\n".join(snapshot_changes(fixed, source))
        for expected in ("顺序", "删除", "自动公招", "新增", "自定义任务", "开关", "关闭", "任务参数",
                         "药剂 1 → 3", "源石 0 → 2", "作战次数 5 → 8", "查看来源配置"):
            self.assertIn(expected, report)
        self.assertNotIn(SECRET, report)
        self.assertEqual(before, (fixed, source))
        source["tasks"] = [wake, fight]
        self.assertNotIn("顺序", "".join(snapshot_changes(fixed, source)))

    def test_profile_and_task_metadata_and_type_changes_have_safe_labels(self):
        a, b = profile(), profile()
        b["description"] = SECRET
        b["tasks"][1].update(name=SECRET, strategy={SECRET: SECRET}, type=SECRET)
        report = "\n".join(snapshot_changes(a, b))
        for label in ("配置说明", "策略", "任务类型", "其他任务"):
            self.assertIn(label, report)
        self.assertNotIn(SECRET, report)

    def test_public_review_never_echoes_free_text_or_non_budget_numbers(self):
        fixed, source = profile(), profile()
        source["adb"]["address"] = "192.0.2.88:5555"
        source["tasks"][0]["params"].update(account_name="other-account", startup_retry_command_a="private.exe")
        source["tasks"][1]["params"].update(medicine="1234567", custom="free-text", stone=10 ** 40)
        for data, amount in ((fixed, 408912), (source, 619027)):
            data["tasks"].append({"id": "private-id", "type": "untrusted-type", "name": "private-name",
                                  "params": {"times": amount, "task_names": ["private-command"]}})
        source["tasks"][2]["params"]["max_times"] = 7
        report = "\n".join(snapshot_changes(fixed, source))
        for text in (SECRET, "127.0.0.1", "192.0.2.88", "other-account", "private", "untrusted-type", "free-text",
                     "1234567", str(10 ** 40), "408912", "619027", "daily", "1-7"):
            self.assertNotIn(text, report)
        for expected in ("连接", "唤醒账号", "其他任务", "公招上限 4 → 7"):
            self.assertIn(expected, report)

    def test_many_changes_are_bounded_without_losing_identity_warnings(self):
        source = profile()
        source["adb"]["address"] = SECRET
        source["tasks"] = [{"id": f"{SECRET}{i}", "type": SECRET * 30} for i in range(100)]
        changes = snapshot_changes(profile(), source)
        self.assertLessEqual(len(changes), 12)
        self.assertTrue(all(len(s) < 100 and SECRET not in s for s in changes))
        self.assertIn("查看来源配置", changes[-1])
        self.assertIn("连接", changes[0])
        self.assertIn("账号", changes[1])


if __name__ == "__main__":
    unittest.main()
