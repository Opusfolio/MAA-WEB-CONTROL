import json
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

from app.queue_preview import queue_preview, require_unattended_queue
from app.queue_rules import (
    game_day, mall_params, userdata_due, validate_compiled_calls, validate_queue_source,
)


NOW = datetime(2026, 12, 20, 20, 0, tzinfo=timezone.utc)


def task(key, kind, **params):
    return NS(id=key, type=kind, params=params, name="检查" + key, enabled=True)


def call(key, kind, **params):
    return NS(task_id=key, type=kind, params=params)


def profile(*tasks):
    return NS(tasks=tasks, adb=NS(adb_path="adb", client_type="Official", address="private-host:5555"))


class ProjectionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def preview(self, draft, calls, state=None, action="none", messages=None):
        state = {} if state is None else state
        before = deepcopy((draft, calls, state, messages))
        result = queue_preview(draft, calls, state=state, source_dir=self.root, now=NOW,
                               messages=messages or [], post_action=NS(type=action, command="private-command"))
        self.assertEqual((draft, calls, state, messages), before)
        self.assertNotIn("private-", json.dumps(result))
        return result

    def test_order_fallback_skips_expansion_and_secret_omission(self):
        disabled = task("old", "Fight")
        disabled.enabled = False
        draft = profile(disabled, task("a", "StartUp"), task("b", "Fight"), task("d", "UserDataUpdate"),
                        task("i", "Infrast"), task("f", "Fight"), task("s", "Mall"))
        calls = [call("a", "StartUp", account_name="private-user", startup_retry_command_a="private-retry"),
                 call("d:depot", "Depot"), call("d:operbox", "OperBox"),
                 call("f", "Fight", stage="1-7", drops={"30011": 2}, series=3, times=6, medicine=2, stone=1,
                      penguin_id="private-id"), call("s", "Mall", shopping=True, credit_fight=False)]
        result = self.preview(draft, calls, action="run_command", messages=["关卡未开放，改用 1-7。"])
        rows = result["rows"]
        self.assertEqual([r["id"] for r in rows], ["a", "b", "d:depot", "d:operbox", "i", "f", "s"])
        self.assertEqual([r["id"] for r in rows if r["status"] == "skipped"], ["b", "i"])
        self.assertIn("1-7 · 指定 6 次 · 3 倍代理 · 掉落目标 30011 × 2", rows[5]["detail"])
        self.assertIn("宿主机命令", result["post_action"])
        self.assertIn("至纯源石", result["risks"][0])
        self.assertIn("改用 1-7", result["warnings"][0])
        self.assertEqual(result["budget"], dict(medicine=2, stone=1, expiring=False, recruit=0,
                         expedited=False, shopping=True, unlimited=False, unknown=False))

    def test_switch_theme_preview_distinguishes_entries_and_distinct_names(self):
        draft = profile(task("t", "SwitchTheme"))
        result = self.preview(draft, [], action="run_command")
        self.assertEqual(result["rows"][0]["status"], "skipped")
        self.assertIn("未填写候选主题", result["rows"][0]["detail"])
        self.assertEqual(result["post_action"], "无")
        for names, expected in [([], "跳过"), (["private-a"], "固定使用"),
                                (["private-a", "private-b"], "共 2 种主题"),
                                (["private-a", "private-a", "private-b"], "3 项含重复名称")]:
            row = self.preview(draft, [call("t", "SwitchTheme", themes=names)])["rows"][0]
            self.assertIn(expected, row["detail"])
            self.assertEqual(row["status"], "conditional" if names else "skipped")

    def test_reclamation_shows_active_strategy_and_warns_without_item_names(self):
        def preview(**params):
            result = self.preview(profile(task("ra", "Reclamation")), [call("ra", "Reclamation", **params)])
            self.assertTrue(result["budget"]["unknown"])
            return result["rows"][0]["detail"], " ".join(result["warnings"])

        detail, warnings = preview()
        self.assertIn("不购买商店", detail)
        self.assertIn("可能删除现有存档", warnings)
        self.assertIn("结束后购买商店", preview(mode=0, clear_store=True)[0])
        detail, warnings = preview(mode=1, tools_to_craft=["private-one", "private-two"], increment_mode=1,
                                   num_craft_batches=3, clear_store=True)
        self.assertIn("2 项支援道具 · 每项最多 3 轮 · 长按", detail)
        self.assertNotIn("商店", detail)
        self.assertNotIn("删除", warnings)
        for params in ({"tools_to_craft": []}, {"tools_to_craft": ["private-one"], "num_craft_batches": 0}):
            self.assertIn("可能不会组装", preview(mode=1, **params)[1])
        for mode, stage in ((16, "RA-1"), (48, "RA-4"), (32, "RA-15")):
            detail, warnings = preview(theme="RelaunchAnchor", mode=mode)
            self.assertEqual(detail, "重启锚点 · " + stage)
            self.assertNotIn("存档", warnings)

    def test_reporting_names_without_ids_and_only_for_effective_tasks(self):
        for kind in ("Fight", "Recruit"):
            for enabled in (True, False):
                args = dict(enable=enabled, report_to_penguin=True, penguin_id="private-id",
                            report_to_yituliu=True, yituliu_id="private-key")
                result = self.preview(profile(task("a", kind)), [call("a", kind, **args)])
                self.assertEqual("已开启上报 企鹅物流、一图流" in result["rows"][0]["detail"], enabled)

    def test_grandet_preview_only_with_a_stone_budget(self):
        for stone, grandet in [(0, True), (1, False), (1, True)]:
            result = self.preview(profile(task("a", "Fight")), [call("a", "Fight", stone=stone, DrGrandet=grandet)])
            self.assertEqual("饿朗台" in result["rows"][0]["detail"], bool(stone and grandet))
            self.assertEqual(result["budget"]["stone"], stone)

    def test_limited_and_unknown_budgets_never_cancel_one_another(self):
        result = self.preview(profile(task("a", "Fight"), task("b", "Fight"), task("r", "Recruit"), task("x", "Custom")), [
            call("a", "Fight", stage="SSReopen-AB", medicine_expire_days=2, times=2),
            call("b", "Fight", medicine=4, stone=2, times=99999, series=-1),
            call("r", "Recruit", times=4, expedite=True, expedite_times=2, confirm=[6]),
            call("x", "Custom", task_names=["GreenTicket@Store@Begin"], params={"data": "private-data"})])
        self.assertEqual(result["budget"], dict(medicine=4, stone=2, expiring=True, recruit=4,
                         expedited=True, shopping=False, unlimited=True, unknown=True))
        self.assertEqual(len(result["risks"]), 5)
        for word in ["不受普通次数", "当前/上次", "不切换倍率", "自动加急（无用券上限）", "临期药期限 2 天", "定时"]:
            self.assertIn(word, str(result))

    def test_custom_candidates_show_match_mode_without_identifiers(self):
        result = self.preview(profile(task("x", "Custom")), [call(
            "x", "Custom", task_names=["FirstPrivate", "SecondPrivate"], params={"note": "private-option"})])
        self.assertEqual(result["rows"][0]["status"], "conditional")
        self.assertIn("2 个候选，仅执行首个匹配项", result["rows"][0]["detail"])
        self.assertTrue(result["budget"]["unknown"])
        self.assertNotIn("private", str(result).lower())

    def test_recruit_choices_not_raw_tags_and_zero_is_not_recognition(self):
        result = self.preview(profile(task("r", "Recruit")), [call(
            "r", "Recruit", times=0, select=[4], confirm=[5, 3], force_refresh=True, refresh=True,
            level3_recruitment_permit_reserve=7, first_tags=["private-first"], extra_tags_mode=2,
            preserve_tags=["private-hidden", "private-more"])])
        self.assertEqual(result["rows"][0]["status"], "ready")
        for text in ("仍可能领取", "点选星级 4", "确认星级 3/5", "无许可也尝试", "三星保留 7", "三星首选词 1",
                     "保留标签 2", "可能冲突", "自动确认五星"):
            self.assertIn(text, str(result))

    def test_stock_cap_uses_both_switches_and_first_is_not_sum(self):
        targets = [dict(use_medicine=True, medicine=4, use_stone=True, stone=1),
                   dict(use_medicine=False, medicine=8, use_stone=True, stone=2),
                   dict(use_medicine=True, medicine=1, use_stone=False, stone=8)]
        for first, meds, stones in [(True, 4, 2), (False, 5, 3)]:
            for enabled in (False, True):
                with self.subTest(first=first, enabled=enabled):
                    result = self.preview(profile(task("t", "DepotMaintain")), [call(
                        "t", "DepotMaintain", targets=targets, only_first=first, use_expiring_medicine=True,
                        use_medicine=enabled, use_stone=enabled, update_depot=True, max_times=2147483647)])
                    self.assertEqual(result["rows"][0]["status"], "conditional")
                    self.assertEqual(result["budget"]["medicine"], meds if enabled else 0)
                    self.assertEqual(result["budget"]["stone"], stones if enabled else 0)
                    self.assertEqual(bool(result["risks"]), enabled)
                    if enabled:
                        self.assertIn(f"至多 {stones} 颗", result["risks"][0])

    def test_inventory_activity_medicine_shows_effective_days_and_warning(self):
        for fixed, days, expected in [(False, 0, 0), (True, 1, 2), (False, 6, 6)]:
            result = self.preview(profile(task("t", "DepotMaintain")), [call(
                "t", "DepotMaintain", targets=[dict(use_medicine=False, use_stone=False)],
                use_medicine=False, use_stone=False, only_first=False, update_depot=True, max_times=8,
                use_expiring_medicine=fixed, use_activity_expire=True, medicine_expire_days=days)])
            self.assertEqual(result["budget"]["expiring"], bool(expected))
            self.assertIn(f"临期药期限最多 {expected} 天" if expected else "本次不用临期药", result["rows"][0]["detail"])
            self.assertEqual(any("临期药按期限" in warning for warning in result["warnings"]), bool(expected))

    def test_scan_preview_uses_kind_before_old_combined_entry(self):
        draft = profile(task("u", "UserDataUpdate", trigger_interval="Daily"),
                        task("v", "UserDataUpdate", trigger_interval="Weekly"))
        calls = [call("u:depot", "Depot"), call("u:operbox", "OperBox"), call("v:operbox", "OperBox")]
        state = {"userdata": {"u": "2026-12-21"}, "userdata_sync": {"Depot": "2026-12-21"}}
        result = self.preview(draft, calls, state)
        self.assertEqual([row["status"] for row in result["rows"]], ["skipped", "ready", "conditional"])
        self.assertIn("本游戏日已更新", result["rows"][0]["detail"])
        self.assertIn("区服时间 2026-12-22 04:00", result["rows"][0]["detail"])
        self.assertNotIn("旧任务记录", result["rows"][0]["detail"])
        self.assertIn("前序同类识别成功后跳过", result["rows"][2]["detail"])
        state["userdata_sync"]["OperBox"] = "2026-12-21"
        result = self.preview(draft, calls, state, action="run_command")
        self.assertEqual(result["post_action"], "无")
        self.assertIn("本周已更新", result["rows"][2]["detail"])
        self.assertIn("区服时间 2026-12-28 04:00", result["rows"][2]["detail"])
        for value in (False, [], "bad", "2026-12-22"):
            state["userdata_sync"]["Depot"] = value
            self.assertEqual(self.preview(draft, calls, state)["rows"][0]["status"], "ready")

    def test_scan_boundary_follows_server_game_day_across_iso_year(self):
        draft = profile(task("u", "UserDataUpdate", trigger_interval="Weekly"))
        draft.adb.client_type = "YoStarJP"
        state = {"userdata": {"u": "2026-12-31"}}
        calls = [call("u:depot", "Depot")]
        boundary = datetime(2027, 1, 3, 19, 0, tzinfo=timezone.utc)

        def at(instant):
            return queue_preview(draft, calls, state=state, source_dir=self.root, now=instant,
                                 messages=[], post_action=NS(type="none"))["rows"][0]

        before = at(boundary - timedelta(seconds=1))
        self.assertEqual(before["status"], "skipped")
        self.assertIn("沿用旧任务记录", before["detail"])
        self.assertIn("区服时间 2027-01-04 04:00", before["detail"])
        self.assertEqual(at(boundary)["status"], "ready")
        self.assertNotIn("下个周期", at(boundary)["detail"])

    def test_daily_and_weekly_success_do_not_consume_or_reopen_limits(self):
        draft = profile(task("u", "UserDataUpdate", trigger_interval="Weekly"), task("m", "Mall"))
        credit = call("m", "Mall", shopping=True, visit_friends=True, visit_friends_once=True,
                      credit_fight=True, credit_fight_once=True, buy_first=["private-item"], blacklist=["private-item"])
        calls = [call("u:depot", "Depot"), credit]
        state = {"userdata": {"u": "2026-12-21"}, "daily": {"2026-12-21": {"credit_fight": True}}}
        result = self.preview(draft, calls, state)
        self.assertEqual(result["game_day"], "2026-12-21")
        self.assertEqual(result["rows"][0]["status"], "skipped")
        self.assertIn("OF-1今日已完成", result["rows"][1]["detail"])
        self.assertIn("存在相同商品", str(result["warnings"]))
        self.assertTrue(mall_params(credit.params, {})["credit_fight"])
        self.assertFalse(userdata_due("2026-12-31", "2027-01-01", "Weekly"))
        self.assertTrue(userdata_due("2026-12-31", "2027-01-01", "Daily"))
        self.assertTrue(userdata_due("2026-12-20", "2026-12-21", "Weekly"))

    def test_false_empty_and_suppressed_tasks_do_not_inflate_budget(self):
        for result in (self.preview(profile(), []), self.preview(profile(task("t", "Fight")), []),
                       self.preview(profile(task("t", "Fight")), [call("t", "Fight", enable=False, medicine=3)])):
            self.assertEqual(result["budget"]["medicine"], 0)
            self.assertIn("没有可执行", str(result))

    def test_custom_plan_read_never_changes_rotation_or_exposes_path(self):
        draft = profile(task("t", "Infrast"))
        calls = [call("t", "Infrast", mode=10000, filename="private-plan.json", plan_mode="rotate")]
        with self.assertRaisesRegex(ValueError, "不存在"):
            self.preview(draft, calls)
        path = self.root / "resource/custom_infrast/private-plan.json"
        path.parent.mkdir(parents=True)
        path.write_text('{"plans": [{"rooms":{}}, {"rooms":{}}]}', encoding="utf-8")
        state = {"infrast": {"t": {path.name: 1}}}
        for _ in range(2):
            self.assertIn("第 2 班", self.preview(draft, calls, state)["rows"][0]["detail"])
        self.assertEqual(list(path.parent.iterdir()), [path])

    def test_malformed_numbers_and_hidden_update_rejected(self):
        for n in (True, "private-invalid", -1, 2**32):
            with self.assertRaisesRegex(ValueError, "药剂数量"):
                self.preview(profile(task("x", "Fight")), [call("x", "Fight", medicine=n)])
        with self.assertRaisesRegex(ValueError, "仅允许通过开始唤醒"):
            self.preview(profile(task("x", "Custom")), [call("x", "Custom", task_names=["WebGameUpdateWait"])])

    def test_unattended_requires_runnable_noninteractive_plan_before_launch(self):
        draft = profile(task("t", "Fight"))
        for calls in ([], [call("t", "Fight", stone=1)], [call("t", "Fight", stage="SSReopen-AB")]):
            with self.assertRaises(ValueError):
                require_unattended_queue(draft, self.preview(draft, calls))
        require_unattended_queue(draft, self.preview(draft, [call("t", "Fight", stage="1-7")]))
        award = profile(task("x", "Award", free_gacha=True))
        with self.assertRaisesRegex(ValueError, "免费单抽"):
            require_unattended_queue(award, self.preview(award, [call("x", "Award", recruit=False)]))


class QueueRulesTest(unittest.TestCase):
    def test_one_clock_game_day_and_week_boundary(self):
        self.assertEqual(str(game_day("B服", NOW)), "2026-12-21")
        self.assertEqual(str(game_day("YoStarEN", NOW)), "2026-12-20")
        self.assertEqual(str(game_day("Official", NOW.replace(hour=19, minute=59))), "2026-12-20")

    def test_expanded_receipt_collisions_in_both_orders(self):
        for a, b in [(task("id", "UserDataUpdate"), task("id:depot", "Depot")),
                     (task("id", "DepotMaintain", targets=[{}]), task("id:fight-0", "Fight")),
                     (task("id", "Mall"), task("id", "Fight"))]:
            for draft in (profile(a, b), profile(b, a)):
                with self.assertRaisesRegex(ValueError, "重复"):
                    validate_queue_source(draft)
            b.enabled = False
            validate_queue_source(profile(a, b))

    @patch.dict("os.environ", MAA_WEB_ALLOW_ARBITRARY_SHELL="0", MAA_WEB_ADB_PATH="")
    def test_unsafe_source_and_missing_ledger_blocked(self):
        p = profile()
        for field, value in (("client_type", "../bad"), ("adb_path", "other.exe")):
            bad = deepcopy(p)
            setattr(bad.adb, field, value)
            with self.assertRaises(ValueError):
                validate_queue_source(bad)
        for calls in ([call("t", "DepotMaintain")], [call("t", "Mall", visit_friends_once=True)],
                      [call("t", "Infrast", mode=10000)], [call("t", "StartUp", startup_retry_command_b="bad")],
                      [call("a", "Fight"), call("t", "StartUp", auto_update_game=True)],
                      [call("t", "StartUp", auto_update_game=True, client_type="Bilibili")]):
            with self.assertRaises(ValueError):
                validate_compiled_calls(p, calls, has_ledger=False)
        validate_compiled_calls(p, [call("a", "StartUp", auto_update_game=True)], has_ledger=True)
