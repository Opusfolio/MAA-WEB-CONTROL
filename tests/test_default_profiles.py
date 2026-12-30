import unittest
from pathlib import Path

from app.capabilities import build_capabilities
from app.default_profiles import build_default_profiles, complete_profile_tasks
from app.mapper import profile_to_append_calls
from app.models import Profile, TaskDefinition


class DefaultProfilesTest(unittest.TestCase):
    def test_old_emulator_profiles_load_as_general_without_native_extensions(self):
        for key in ("preset", "config", "name"):
            for value in ("LDPlayer", "雷电模拟器", "MuMuEmulator12", "MuMu 模拟器", " mumu ",
                          "蓝叠模拟器", "应用宝模拟器", "Android 虚拟设备（AVD）", "夜神模拟器", "逍遥模拟器",
                          "PC 端", "WSA 旧版本", "兼容模式", "第二分辨率", "通用模式（屏蔽异常输出）"):
                profile = Profile.model_validate({
                    "name": "legacy",
                    "adb": {"connect_config": {key: value}, "ld_player_extras": {"enabled": True, "path": "old"}},
                    "tasks": [{"id": "wake", "type": "StartUp", "params": {"connection": value}}],
                })
                self.assertEqual(profile.adb.connect_config, {key: "General"})
                self.assertNotIn("ld_player_extras", profile.adb.model_dump())
                self.assertEqual(profile.tasks[0].params["connection"], "通用模式")

    def test_build_default_profiles_returns_expected_profiles(self):
        profiles = build_default_profiles()

        self.assertEqual([profile.name for profile in profiles], ["daily-shoucai", "daily-shualizhi"])
        self.assertEqual(
            [task.id for task in profiles[0].tasks],
            ["startup", "recruit", "infrast", "fight", "remaining-sanity", "mall", "award", "roguelike", "reclamation"],
        )
        self.assertEqual(
            [task.id for task in profiles[1].tasks],
            ["startup", "recruit", "infrast", "fight", "remaining-sanity", "mall", "award", "roguelike", "reclamation"],
        )
        self.assertEqual(
            [task.id for task in profiles[0].tasks if task.enabled],
            ["startup", "recruit", "infrast", "mall", "award"],
        )
        self.assertEqual(
            [task.id for task in profiles[1].tasks if task.enabled],
            ["startup", "fight", "award"],
        )

    def test_fresh_profiles_and_new_task_capabilities_share_safe_defaults(self):
        capabilities = build_capabilities()["tasks"]
        for profile in build_default_profiles():
            for task in profile.tasks:
                if task.type in {"StartUp", "Fight", "Recruit", "Infrast", "Mall", "Award", "Roguelike"}:
                    self.assertEqual(task.params, capabilities[task.type]["default_params"], task.id)

        self.assertIs(capabilities["StartUp"]["default_params"]["auto_update_game"], False)
        self.assertEqual(capabilities["StartUp"]["default_params"]["connection"], "通用模式")
        fight = capabilities["Fight"]["default_params"]
        self.assertEqual(fight["stage_plan"], [""])
        self.assertEqual(fight["stage"], "")
        self.assertFalse(fight["use_alternate_stage"])
        self.assertFalse(fight["use_remaining_sanity_stage"])
        self.assertFalse(fight["use_expiring_medicine"])
        self.assertFalse(fight["use_medicine"])
        self.assertFalse(fight["use_stone"])
        self.assertEqual(fight["medicine"], 0)
        self.assertEqual(fight["stone"], 0)
        self.assertEqual(fight["server"], "CN")

        recruit = capabilities["Recruit"]["default_params"]
        for params in (fight, recruit):
            self.assertFalse(params["report_to_penguin"])
            self.assertEqual(params["penguin_id"], "")
        self.assertEqual(recruit["max_times"], 4)
        self.assertTrue(recruit["refresh"])
        self.assertTrue(recruit["force_refresh"])

        infrast = capabilities["Infrast"]["default_params"]
        self.assertTrue(infrast["dorm_trust"])
        self.assertCountEqual(infrast["facilities"], [
            "制造站", "贸易站", "控制中枢", "发电站", "会客室", "办公室", "回收站", "宿舍", "加工站", "训练室", "更换助理",
        ])
        mall = capabilities["Mall"]["default_params"]
        self.assertFalse(mall["credit_fight"])
        self.assertTrue(mall["credit_fight_once"])
        self.assertTrue(mall["exclude_operators"])
        self.assertEqual(mall["buy_first"], ["招聘许可"])
        self.assertEqual(mall["blacklist"], ["碳", "家具", "加急许可"])
        award = capabilities["Award"]["default_params"]
        self.assertEqual([key for key, value in award.items() if value], ["daily"])

    def test_new_task_defaults_compile_to_safe_core_params(self):
        profile = build_default_profiles()[0]
        for task in profile.tasks:
            if task.type in {"Fight", "Roguelike"}:
                task.enabled = True
        calls = {call.task_id: call.params for call in profile_to_append_calls(profile, source_dir=Path(__file__).parent)}

        for task_id in ("fight", "remaining-sanity"):
            self.assertEqual(calls[task_id]["stage"], "")
            self.assertEqual(calls[task_id]["medicine_expire_days"], 0)
            self.assertFalse(calls[task_id]["report_to_penguin"])
        self.assertEqual(calls["recruit"]["times"], 4)
        self.assertTrue(calls["infrast"]["dorm_trust_enabled"])
        self.assertIn("Recycle", calls["infrast"]["facility"])
        self.assertIn("AssistantChange", calls["infrast"]["facility"])
        self.assertTrue(calls["award"]["award"])
        for field in ("mail", "recruit", "orundum", "mining", "specialaccess", "signinevent"):
            self.assertFalse(calls["award"][field])
        self.assertEqual(calls["roguelike"]["difficulty"], -1)
        self.assertEqual(calls["roguelike"]["starts_count"], 1)
        self.assertFalse(calls["roguelike"]["investment_enabled"])

    def test_mall_operator_exclusions_follow_client_without_mutating_profile(self):
        profile = build_default_profiles()[0]
        mall = next(task for task in profile.tasks if task.id == "mall")
        original = mall.model_copy(deep=True)
        expected = {
            "Official": ["讯使", "嘉维尔", "坚雷"],
            "Bilibili": ["讯使", "嘉维尔", "坚雷"],
            "YoStarEN": ["Courier", "Gavial", "Dur-nar"],
            "YoStarJP": ["クーリエ", "ガヴィル", "ジュナー"],
            "YoStarKR": ["쿠리어", "가비알", "듀나"],
            "txwy": ["訊使", "嘉維爾", "堅雷"],
        }
        for client, names in expected.items():
            with self.subTest(client=client):
                profile.adb.client_type = client
                params = next(c.params for c in profile_to_append_calls(profile) if c.type == "Mall")
                self.assertEqual(params["blacklist"], ["碳", "家具", "加急许可", *names])
                self.assertNotIn("exclude_operators", params)
                self.assertEqual(mall, original)

    def test_mall_blacklist_union_is_opt_in_and_stable(self):
        mall = TaskDefinition(id="mall", type="Mall", params={"blacklist": ["嘉维尔", "家具零件"]})
        profile = Profile(name="existing", tasks=[mall])
        for setting in (None, False, True):
            with self.subTest(exclude_operators=setting):
                if setting is not None:
                    mall.params["exclude_operators"] = setting
                expected = ["嘉维尔", "家具零件"] + (["讯使", "坚雷"] if setting else [])
                self.assertEqual(profile_to_append_calls(profile)[0].params["blacklist"], expected)

    def test_completion_leaves_saved_params_intact_and_only_seeds_missing_tasks(self):
        profile = Profile(name="daily-shoucai", tasks=[
            TaskDefinition(id="fight", type="Fight", params={
                "stage": "CE-6", "stage_plan": ["CE-6", "1-7"], "use_expiring_medicine": True,
                "report_to_penguin": True, "penguin_id": "user-id",
            }),
            TaskDefinition(id="recruit", type="Recruit", params={"max_times": 99, "refresh": False}),
            TaskDefinition(id="mall", type="Mall", params={"blacklist": [], "credit_fight_once": False}),
            TaskDefinition(id="roguelike", type="Roguelike", params={"starts_count": 15, "investment_enabled": True}),
        ])
        original = profile.model_copy(deep=True)
        completed = complete_profile_tasks(profile)
        self.assertEqual(completed.tasks[:len(profile.tasks)], original.tasks)
        remaining = next(t for t in completed.tasks if t.id == "remaining-sanity")
        self.assertFalse(remaining.enabled)
        self.assertEqual(remaining.params["stage_plan"], [""])
        completed.tasks[0].params["stage_plan"].clear()
        self.assertEqual(profile, original)

    def test_complete_profile_tasks_adds_missing_builtin_tasks_disabled(self):
        profile = Profile(
            name="daily",
            tasks=[
                TaskDefinition(id="startup", type="StartUp", enabled=True, name="开始唤醒"),
                TaskDefinition(id="award", type="Award", enabled=True, name="领取奖励"),
            ],
        )

        completed = complete_profile_tasks(profile)

        self.assertEqual(
            [task.id for task in completed.tasks],
            ["startup", "award", "recruit", "infrast", "fight", "remaining-sanity", "mall", "roguelike", "reclamation"],
        )
        self.assertEqual([task.id for task in completed.tasks if task.enabled], ["startup", "award"])
        self.assertEqual(next(task for task in completed.tasks if task.id == "fight").name, "理智作战")

    def test_complete_profile_tasks_preserves_user_order_and_extra_tasks(self):
        profile = Profile(
            name="daily",
            tasks=[
                TaskDefinition(id="award", type="Award", enabled=True),
                TaskDefinition(id="startup", type="StartUp", enabled=True),
                TaskDefinition(id="custom-1", type="Custom", enabled=False, name="额外任务"),
            ],
        )

        completed = complete_profile_tasks(profile)

        self.assertEqual([task.id for task in completed.tasks[:3]], ["award", "startup", "custom-1"])
        self.assertFalse(completed.tasks[2].enabled)


class HiddenBuiltinTaskTest(unittest.TestCase):
    def test_deleted_builtin_task_is_not_restored(self):
        """删除内置任务后，GET/PUT 不应再把它补回来。"""
        profile = Profile(
            name="daily",
            tasks=[TaskDefinition(id="startup", type="StartUp")],
            hidden_builtins=["fight", "roguelike"],
        )

        completed = complete_profile_tasks(profile)
        task_ids = [task.id for task in completed.tasks]

        self.assertIn("startup", task_ids)
        self.assertNotIn("fight", task_ids)
        self.assertNotIn("roguelike", task_ids)
        self.assertIn("mall", task_ids)
        self.assertEqual(completed.hidden_builtins, ["fight", "roguelike"])

    def test_hidden_entry_is_dropped_once_task_comes_back(self):
        profile = Profile(
            name="daily",
            tasks=[TaskDefinition(id="fight", type="Fight")],
            hidden_builtins=["fight"],
        )

        completed = complete_profile_tasks(profile)

        self.assertEqual(completed.hidden_builtins, [])
        self.assertIn("fight", [task.id for task in completed.tasks])
