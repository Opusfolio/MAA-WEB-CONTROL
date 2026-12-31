"""No web framework, resource catalog, live profile, account or filesystem."""
from __future__ import annotations

import copy
import json
import unittest

from app.profile_portable import PortableError, build_profile, export_template, read_template


SECRET = "secret-private-value"


def profile(*tasks):
    return {"name": SECRET, "display_name": SECRET, "description": SECRET, "hidden_builtins": [SECRET],
            "adb": {"address": SECRET, "connect_config": {"token": SECRET}, "adb_path": SECRET},
            "tasks": [{"id": f"{SECRET}-{i}", "type": kind, "params": params, "enabled": bool(i % 2),
                       "name": SECRET, "strategy": {"command": SECRET}, "extra": SECRET}
                      for i, (kind, params) in enumerate(tasks)]}


def template(kind="Fight", **params):
    return {"format": "maa-web-control-template", "version": 1, "tasks": [{"type": kind, "params": params}]}


class PortableTemplateTest(unittest.TestCase):
    def test_portable_queue_never_exports_address_history(self):
        source = profile(("Fight", {"stage": "1-7"}))
        expected = export_template(source)
        source["adb_address_history"] = ["device.internal:5555"]
        self.assertEqual(export_template(source), expected)

    def test_portable_queue_never_exports_deadline_or_post_action(self):
        source = profile(("Fight", {"stage": "1-7"}))
        expected = export_template(source)["document"]
        source["duration_limit"] = {"minutes": 120, "execute_post_actions": True}
        portable = export_template(source)
        self.assertEqual(portable["document"], expected)
        self.assertIn("不含运行时长上限", str(portable["warnings"]))
        source["duration_limit"]["minutes"] = False
        self.reject(export_template, source)

    def reject(self, fn, *args):
        with self.assertRaises(PortableError) as caught:
            fn(*args)
        self.assertNotIn(SECRET, str(caught.exception))
        self.assertRegex(str(caught.exception), "[一-龥]")

    def reject_template(self, doc):
        self.reject(read_template, json.dumps(doc))
        self.reject(build_profile, doc, "clean", "")

    def test_share_document_has_no_profile_task_or_hidden_fields(self):
        raw = profile(("StartUp", {"account_name": SECRET, "connection": SECRET, "start_game_enabled": True,
                                   "host_command": SECRET, "auto_update_game": True}),
                      ("Fight", {"stage": "1-7", "times": 7, "series": 3, "report_to_penguin": True,
                                 "penguin_id": SECRET, "client_type": SECRET, "stage_reset": SECRET,
                                 "use_stone": True, "stone": 5, "use_expiring_medicine": True}),
                      ("Custom", {"task_names": [SECRET]}), ("Award", {"mail": True, "free_gacha": True}))
        original = copy.deepcopy(raw)
        out = export_template(raw)
        self.assertEqual(out["document"], {
            "format": "maa-web-control-template", "version": 1,
            "tasks": [{"type": "StartUp", "params": {"start_game_enabled": True}},
                      {"type": "Fight", "params": {"stage": "1-7", "stage_plan": ["1-7"], "times": 7, "series": 3}},
                      {"type": "Award", "params": {"mail": True}}]})
        self.assertEqual(out["rows"], [{"type": "StartUp", "fields": 1}, {"type": "Fight", "fields": 4},
                                      {"type": "Award", "fields": 1}])
        self.assertTrue(any("略过 1 项" in m for m in out["warnings"]))
        legacy = read_template(json.dumps(raw))
        strict = read_template(json.dumps(out["document"]))
        self.assertIn("原始 Web", legacy["warnings"][0])
        self.assertIn("第 1 版", strict["warnings"][0])
        for report in (out, strict, legacy):
            self.assertNotIn(SECRET, json.dumps(report))
            self.assertEqual(report["document"], out["document"])
        self.assertEqual(raw, original)

    def test_periodic_roster_template_only_preserves_the_explicit_preference(self):
        params = dict(update_oper_box=True, trigger_interval="Daily", skip_if_yituliu_synced=True)
        raw = profile(("UserDataUpdate", dict(params, token=SECRET, synced_at=SECRET, operators=[SECRET])))
        doc = export_template(raw)["document"]
        self.assertEqual(doc, template("UserDataUpdate", **params))
        rebuilt = build_profile(doc, "clean", "")
        self.assertFalse(rebuilt["tasks"][0]["enabled"])
        self.assertNotIn(SECRET, json.dumps(rebuilt))
        self.assertEqual(export_template(rebuilt)["document"], doc)

    def test_build_is_detached_stable_and_disabled_with_new_unique_ids(self):
        raw = profile(("Fight", {}), ("Fight", {}), ("Fight", {}), ("UserDataUpdate", {}))
        raw["tasks"][1]["id"] = "remaining-sanity"
        doc = export_template(raw)["document"]
        before = copy.deepcopy(doc)
        result = build_profile(doc, "new-name", " 本地名 ")
        self.assertEqual(result, build_profile(json.loads(json.dumps(doc, sort_keys=True)), "new-name", "本地名"))
        self.assertEqual(set(result), {"name", "display_name", "tasks"})
        self.assertEqual(result["display_name"], "本地名")
        self.assertEqual(result["tasks"][1]["name"], "剩余理智")
        self.assertNotIn(SECRET, json.dumps(result))
        self.assertEqual(len({t["id"] for t in result["tasks"]}), 4)
        self.assertNotEqual(result["tasks"][3]["id"], build_profile(doc, "newer", "")["tasks"][3]["id"])
        self.assertTrue(all(t["enabled"] is False and "strategy" not in t for t in result["tasks"]))
        self.assertEqual(export_template(result)["document"], doc)
        result["tasks"][0]["params"]["stage_plan"].clear()
        self.assertEqual(doc, before)
        self.assertEqual(result["tasks"][2]["params"]["stage_plan"], [""])
        for key, label in (("../bad", ""), ("NUL", ""), ("valid", "\n" + SECRET)):
            self.reject(build_profile, doc, key, label)

    def test_fight_candidates_days_natural_sanity_and_active_materials(self):
        raw = profile(("Fight", {"stage_plan": ["CE", "PR-A-2", "S3-6"], "use_alternate_stage": True,
                                 "weekly_schedule": True, "weekly_plan": {"1": ["1-7", "当前/上次"], "2": [],
                                 "5": ["龙门市区", "剿灭", "OF-F3", "M8-6", "JT8-3", "CA-5"]},
                                 "use_drops": True, "drops": {"30013": 12}, "times": 90, "series": 6,
                                 "DrGrandet": True, "medicine": 9, "stone": 9, "use_stone": True,
                                 "use_activity_expire": True, "medicine_expire_days": 999, "expiring_medicine": 1}),
                      ("Fight", {"stage": "AN", "custom_annihilation": True, "annihilation_stage": "龙门外环",
                                 "times": 99999, "series": -1, "use_drops": True,
                                 "drop": [{"name": "30012", "count": 2, "other": SECRET}]}),
                      ("Fight", {"stage_plan": ["1-7", "CE-6"], "use_alternate_stage": False,
                                 "times": 5, "has_times_limited": False, "series": 3}))
        doc = export_template(raw)["document"]
        a, b, c = [row["params"] for row in build_profile(doc, "local", "")["tasks"]]
        self.assertEqual(a["stage_plan"], ["CE-6", "PR-A-2", "S3-6"])
        self.assertEqual(a["weekly_plan"]["1"], ["1-7", ""])
        self.assertEqual(a["weekly_plan"]["2"], [])
        self.assertEqual(a["weekly_plan"]["5"][0], "LungmenDowntown@Annihilation")
        self.assertEqual((a["drops"], a["times"], a["series"]), ({"30013": 12}, 10, 6))
        self.assertEqual(b["stage"], "LungmenOutskirts@Annihilation")
        self.assertEqual(b["drops"], {"30012": 2})
        self.assertEqual(c["stage_plan"], ["1-7"])
        for p in (b, c):
            self.assertEqual((p["times"], p["series"]), (1, 1))
        for p in (a, b, c):
            self.assertIs(p["has_times_limited"], True)
            for key in ("medicine", "stone", "use_medicine", "use_stone", "medicine_expire_days", "DrGrandet",
                        "use_activity_expire", "expiring_medicine", "use_expiring_medicine", "report_to_penguin"):
                self.assertFalse(p.get(key))

    def test_unrepresentable_stage_or_stop_rule_is_not_changed_to_current(self):
        for fields in ({"stage": SECRET}, {"stage": "SSReopen-XZ"}, {"weekly_plan": {"0": [SECRET]}},
                       {"stage_plan": []}, {"stage_plan": ["CE-6", SECRET]}, {"use_drops": True, "drop": SECRET},
                       {"use_drops": True, "drops": {}}, {"use_drops": True, "drops": {"1234567890": 10}}):
            with self.subTest(fields=fields):
                self.reject(export_template, profile(("Fight", fields)))

    def test_follow_regular_survives_template_round_trip_without_expanding_fixed_days(self):
        raw = profile(("Fight", {"stage_plan": ["CE", "1-7"], "weekly_schedule": True,
                                 "weekly_plan": {"0": "@regular", "2": ["1-7"], "3": []},
                                 "use_alternate_stage": False, "times": 4}))
        doc = export_template(raw)["document"]
        params = build_profile(doc, "local", "")["tasks"][0]["params"]
        self.assertEqual(params["weekly_plan"], {"0": "@regular", "2": ["1-7"], "3": []})
        self.assertFalse(params["use_alternate_stage"])
        self.assertEqual(params["stage_plan"], ["CE-6", "1-7"])

    def test_empty_or_missing_week_never_promotes_a_stage_or_shift(self):
        raw = profile(("Fight", {"stage": "1-7", "weekly_schedule": True, "series": 0}),
                      ("Fight", {"stage_plan": [], "stage": "1-7"}),
                      ("Infrast", {"weekly_schedule": True, "weekdays": []}),
                      ("Infrast", {"weekly_schedule": True}))
        doc = export_template(raw)["document"]
        fight, base = [t["params"] for t in build_profile(doc, "local", "")["tasks"]]
        self.assertTrue(fight["weekly_schedule"] and base["weekly_schedule"])
        self.assertEqual(fight["weekly_plan"], {})
        self.assertEqual(fight["series"], 0)
        self.assertEqual(base["weekdays"], [])
        for kind in ("Fight", "Infrast"):
            self.reject_template(template(kind, weekly_schedule=True))

    def test_stock_targets_are_projected_from_scratch_and_revalidated(self):
        lmd = {"item_id": "4001", "stage": "CE-6", "quantity": 5000000}
        lmd_doc = export_template(profile(("DepotMaintain", {"targets": [lmd]})))["document"]
        self.assertEqual(build_profile(lmd_doc, "local", "")["tasks"][0]["params"]["targets"], [lmd])
        self.reject_template(template("DepotMaintain", targets=[{**lmd, "quantity": 5000001}]))
        self.reject_template(template("DepotMaintain", targets=[{**lmd, "item_id": "4006"}]))
        target = {"item_id": "30012", "stage": "1-7", "quantity": 3}
        raw = profile(("DepotMaintain", {"targets": [{**target, "use_stone": True, "medicine": 9, "name": SECRET}],
                                         "use_medicine": True, "max_times": 2147483647, "sort_by_progress": True,
                                         "use_activity_expire": True, "use_expiring_medicine": True,
                                         "update_depot": False, "use_auto_series": True, "skip_during_activity": True}))
        doc = export_template(raw)["document"]
        self.assertEqual(doc["tasks"][0]["params"]["targets"], [target])
        p = build_profile(doc, "local", "")["tasks"][0]["params"]
        self.assertTrue(p["update_depot"] and p["sort_by_progress"] and p["skip_during_activity"] and p["use_auto_series"])
        self.assertFalse(p["use_medicine"] or p["use_stone"] or p["use_expiring_medicine"])
        self.assertIs(p["use_activity_expire"], False)
        self.assertEqual(p["max_times"], 10)
        for delta in ({"stone": 1}, {"extra": SECRET}, {"quantity": False}, {"stage": ""}, {"stage": "SSReopen-XX"},
                      {"item_id": "30012\n"}, {"item_id": "4004"}, {"item_id": "123456789"}, {"item_id": "３００１２"}):
            self.reject_template(template("DepotMaintain", targets=[{**target, **delta}]))
        for bad in ([], [target] * 101, [None]):
            self.reject_template(template("DepotMaintain", targets=bad))

    def test_daily_projection_and_unsafe_aliases(self):
        raw = profile(("Recruit", {"confirm": [6, 5, 4, 3], "auto_expedited": True, "expedite": True,
                                   "expedite_times": 99, "time3": "07:40", "time4": "09:00", "max_times": 30,
                                   "level3_recruitment_permit_reserve": 10, "preserve_tags": [SECRET], "first_tags": SECRET}),
                      ("Award", {"award": False, "mail": True, "mining": True, "free_gacha": True, "recruit": True}),
                      ("Mall", {"visit_once": True, "shopping": True, "credit_fight": True, "buy_first": [SECRET]}),
                      ("Infrast", {"facility": ["Mfg", "宿舍"], "weekly_schedule": True, "weekdays": [0, 2, 6],
                                   "dorm_trust_enabled": True, "continue_training": True, "custom_infrast_file": SECRET}),
                      ("Roguelike", {"theme": "Sami", "investment_enabled": True, "mode": 1, "operator": SECRET}),
                      ("UserDataUpdate", {"trigger_interval": "Daily", "update_depot": False}),
                      ("OperBox", {"file": SECRET}), ("Depot", {"name": SECRET}))
        report = export_template(raw)
        self.assertNotIn(SECRET, json.dumps(report))
        r, a, m, i, rog, update, box, depot = [t["params"] for t in build_profile(report["document"], "ok", "")["tasks"]]
        self.assertEqual((r["max_times"], r["time3"], r["level3_recruitment_permit_reserve"]), (4, "07:40", 10))
        self.assertTrue(r["confirm_3"] and r["confirm_4"] and "高级资深干员" in r["preserve_tags"])
        self.assertFalse(r["confirm_5"] or r["confirm_6"] or r["auto_expedited"] or r.get("expedite"))
        self.assertTrue(a["mail"] and a["limited_orundum"] and not a["daily"] and not a["free_gacha"])
        self.assertTrue(m["visit_friends_once"] and not m["shopping"] and not m["credit_fight"])
        self.assertEqual((i["facilities"], i["weekdays"], i["drone"]), (["制造站", "宿舍"], [0, 2, 6], "不使用无人机"))
        self.assertTrue(i["dorm_trust"] and not i["continue_training"])
        self.assertEqual((rog["theme"], rog["starts_count"], rog["investment_enabled"]), ("萨米", 1, False))
        self.assertEqual(update, {"trigger_interval": "Daily", "update_depot": False})
        self.assertEqual((box, depot), ({}, {}))

    def test_hidden_schedule_is_private_and_legacy_threshold_does_not_change_units(self):
        for raw, expected in [(0.29,29),(1,100),(0.01,1),(30,30)]:
            draft = profile(('Infrast',dict(facility=['Dorm'],threshold=raw,inline_plan={'plans':[{'name':SECRET}]})))
            report = export_template(draft)
            self.assertNotIn(SECRET,json.dumps(report))
            self.assertEqual(report['document']['tasks'][0]['params'],{'facilities':['宿舍'],'mood':expected})
        for value in (False,0.305,-1,'1'):
            self.reject(export_template,profile(('Infrast',{'threshold':value})))
        self.reject(export_template,profile(('Infrast',{'mode':10000,'inline_plan':{'plans':[]}})))

    def test_nonportable_tasks_and_empty_lists_rejected(self):
        for kind in ("Custom", "Copilot", "SSSCopilot", "OperProgress", "SwitchTheme", "Reclamation", "CloseDown", SECRET):
            self.reject(export_template, profile((kind, {})))
            self.reject_template(template(kind))
        self.reject(export_template, profile(("Infrast", {"mode": 10000, "filename": SECRET})))
        self.reject(export_template, profile())
        self.reject_template({**template(), "tasks": []})

    def test_strict_no_new_capabilities_or_extra_fields(self):
        for kind, keys in {
            "Recruit": ("confirm_5", "confirm_6", "confirm", "expedite", "auto_expedited", "report_to_yituliu"),
            "Award": ("free_gacha", "recruit"), "Mall": ("shopping", "credit_fight", "buy_first"),
            "StartUp": ("account", "account_name", "auto_update_game", "address", "enable", "client_type"),
            "Fight": ("stone", "use_stone", "medicine", "use_activity_expire", "medicine_expire_days", "DrGrandet",
                      "has_times_limited", "remaining_sanity_stage", "auto_restart", "penguin_id", "stage_reset"),
            "Infrast": ("mode", "plan_index", "filename", "continue_training", "send_clue", "replenish"),
            "Roguelike": ("strategy", "mode", "starts_count", "investment_enabled"), "Depot": ("command",),
        }.items():
            for key in keys:
                self.reject_template(template(kind, **{key: True}))
        for change in ({"format": None}, {"format": SECRET}, {"version": 2}, {"version": True}, {"version": 1.0},
                       {"profile": {}}, {"name": SECRET}, {"tasks": [None]}, {"tasks": [dict(type="Fight")]},
                       {"tasks": [dict(type="Award", role="remaining", params={})]}):
            self.reject_template({**template(), **change})
        for key in ("name", "id", "enabled", "strategy", "role"):
            doc = template()
            doc["tasks"][0][key] = SECRET
            self.reject_template(doc)

    def test_invalid_values_are_not_coerced_or_silently_removed(self):
        for params in ({"times": True}, {"times": 0}, {"times": 1.0}, {"times": "2"}, {"times": 11},
                       {"series": -1}, {"series": 5, "times": 3}, {"stage": "1-7\n"}, {"stage": "SSReopen-AB"},
                       {"stage": "A/1"}, {"stage_plan": "1-7"}, {"stage_plan": ["1-7"], "stage": "CE-6"},
                       {"stage_plan": ["1-7"] * 17}, {"weekly_schedule": 1}, {"weekly_plan": {"0": "1-7"}},
                       {"weekly_plan": {"7": []}}, {"weekly_plan": {"0": [None]}}, {"drops": {"30012": 0}},
                       {"use_drops": True}, {"drops": {"30012": 9999999}}, {"drops": {"30012": False}}):
            with self.subTest(params=params):
                self.reject_template(template(**params))
        for kind, p in (("Recruit", {"time3": "99:87"}), ("Recruit", {"max_times": 5}),
                        ("Infrast", {"weekdays": [0, 0]}), ("Infrast", {"facilities": [SECRET]}),
                        ("Infrast", {"mood": False}), ("Roguelike", {"theme": []}),
                        ("UserDataUpdate", {"trigger_interval": "any"})):
            self.reject_template(template(kind, **p))

    def test_hybrid_unrecognized_or_malformed_source_is_not_a_web_profile(self):
        raw = profile(("Fight", {}))
        for data in ([raw], {"profiles": [raw]}, {"slots": []}, {"tasks": raw["tasks"]},
                     {**raw, "name": "../escape"}, {**raw, "version": 1}, {**raw, "format": "bad"},
                     {**raw, "tasks": raw["tasks"] * 2}, {**raw, "adb": []}, {**raw, "description": {}}):
            self.reject(read_template, json.dumps(data))
        for field, invalid in (("type", []), ("id", 1), ("enabled", 1), ("strategy", []), ("params", 2)):
            obj = copy.deepcopy(raw)
            obj["tasks"][0][field] = invalid
            self.reject(export_template, obj)

    def test_bad_json_and_even_ignored_fields_are_checked(self):
        prefix = '{"name":"daily","tasks":[{"type":"Award","id":"row","params":'
        for fragment in ('{"a":0,"\\u0061":1}', '{"key":NaN}', '{"key":Infinity}', '{"key":1e999}',
                         '{"key":"\\ud800"}', '{"key":"\udc00"}', '{"constructor":{}}', '{"__proto__":null}',
                         '{"x":[{"prototype":{}}]}', '{"x":' + '[' * 20 + ']' * 20 + '}',
                         '{"x":' + '[' * 5000 + ']' * 5000 + '}', '{"x":' + '7' * 5000 + '}'):
            self.reject(read_template, prefix + fragment + '}]}')
        for value in (None, {}, b"{}", "", "{", "{}\t{}", "\ufeff{}", "\x00"):
            self.reject(read_template, value)
        cyclic = []
        cyclic.append(cyclic)
        for value in (cyclic, ("x",), {3: SECRET}, object(), float("nan"), "\ud800", "\x00", "\ufffd"):
            self.reject(export_template, profile(("Award", {"ignored": value})))

    def test_byte_and_row_boundaries_cover_direct_and_serialized_inputs(self):
        raw = profile(*[("Award", {})] * 128)
        doc = export_template(raw)["document"]
        self.assertEqual(len(build_profile(doc, "local", "")["tasks"]), 128)
        raw["tasks"].append({"id": "new", "type": "Award"})
        self.reject(export_template, raw)
        doc["tasks"].append(doc["tasks"][0])
        self.reject_template(doc)
        text = json.dumps(template()).ljust(512 * 1024)
        self.assertTrue(read_template(text)["rows"])
        self.reject(read_template, text + " ")
        huge = profile(("Award", {"ignored": "汉" * 180000}))
        self.reject(export_template, huge)
        self.reject(read_template, json.dumps(huge, ensure_ascii=False))
