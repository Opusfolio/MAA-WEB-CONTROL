import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import create_api_router
from app.events import EventBus
from app.inventory import activity_inventory_presets
from app.mapper import TaskMappingError, profile_to_append_calls
from app.models import Profile, TaskDefinition
from app.options import _permanent_stage_tip_lines, build_ui_options, operator_options
from app.resource_paths import resolve_maa_root
from app.runner import DryRunMaaAdapter, MaaRunnerService
from app.storage import ProfileStore


class ResourceOptionsTest(unittest.TestCase):
    def test_open_supplies_show_confirmed_lmd_and_weighted_record_exp(self):
        stock = {"4001": 0, "2001": 1, "2002": 2, "2003": 3, "2004": 4}
        monday = _permanent_stage_tip_lines(1, stock=stock)
        self.assertFalse(any("CE-6" in line for line in monday))
        self.assertIn("LS-6: 经验（折算 12,000）", monday)
        self.assertIn("CE-6: 龙门币（库存 0）", _permanent_stage_tip_lines(1, True, stock))
        self.assertIn("LS-6: 经验（已知 1/4 种，折算 0）", _permanent_stage_tip_lines(2, stock={"2002": 0}))
        self.assertIn("LS-6: 经验（已知 1/4 种，折算 4,294,967,294,000）",
                      _permanent_stage_tip_lines(2, stock={"2004": 2_147_483_647}))
        self.assertEqual(_permanent_stage_tip_lines(2, stock={"4002": 12}), _permanent_stage_tip_lines(2))

    def test_virtual_forms_stay_in_resources_but_not_in_growth_plans(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            chars = {
                "char_512_aprot": {"name": "暮落", "profession": "TANK", "rarity": 5},
                "char_4025_aprot2": {"name": "暮落", "profession": "TANK", "rarity": 5},
                "char_508_aguard": {"name": "Sharp", "profession": "WARRIOR", "rarity": 5},
                "char_609_acguad": {"name": "Sharp", "profession": "WARRIOR", "rarity": 6},
                "char_618_acrbot": {"name": "测试", "profession": "MEDIC", "rarity": 1},
                "char_618_other": {"name": "正式", "profession": "MEDIC", "rarity": 4},
            }
            self._write_json(root / "resource" / "battle_data.json", {"chars": chars})
            operators = build_ui_options(root)["by_client"]["Official"]["operators"]
            self.assertEqual({o["id"] for o in operators if o.get("is_virtual")},
                             {"char_512_aprot", "char_508_aguard", "char_609_acguad", "char_618_acrbot"})
            self.assertEqual(len(operator_options(root, "Official")), 6)

            def mapped(name, levels):
                profile = Profile(name="test", tasks=[TaskDefinition(id="growth", type="OperProgress", enabled=True,
                    params={"plans": [{"name": name, "skill_mastery": levels}]})])
                return profile_to_append_calls(profile, source_dir=root)

            self.assertEqual(mapped("暮落", [1, 0, 0])[0].params["plans"], [{"name": "暮落", "skill_mastery": [1, 0, 0]}])
            with self.assertRaisesRegex(TaskMappingError, "不存在的技能"):
                mapped("暮落", [0, 0, 1])
            with self.assertRaisesRegex(TaskMappingError, "干员"):
                mapped("Sharp", [1, 0, 0])
            self._write_json(root / "resource" / "battle_data.json", {"chars": {"char_508_aguard": chars["char_508_aguard"]}})
            with self.assertRaisesRegex(TaskMappingError, "只有临时干员"):
                mapped("Sharp", [1, 0, 0])

    def test_growth_slots_use_the_same_form_in_options_and_mapping(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            chars = {f"char_{n}": {"name": str(n), "profession": "MEDIC", "rarity": n} for n in range(1, 7)}
            chars.update({
                "char_002_amiya": {"name": "阿米娅", "profession": "CASTER", "rarity": 5},
                "char_1001_amiya2": {"name": "阿米娅", "profession": "WARRIOR", "rarity": 5},
                "char_old": {"name": "旧", "profession": "MEDIC", "rarity": True},
            })
            self._write_json(root / "resource" / "battle_data.json", {"chars": chars})
            rows = build_ui_options(root)["by_client"]["Official"]["operators"]
            counts = {row["id"]: row.get("skill_count") for row in rows}
            self.assertEqual([counts[f"char_{n}"] for n in range(1, 7)], [0, 0, 1, 2, 2, 3])
            self.assertEqual(counts["char_002_amiya"], 3)
            self.assertEqual(counts["char_1001_amiya2"], 2)
            self.assertIsNone(counts["char_old"])
            for plan, valid in [({"name": "阿米娅", "role": "Caster"}, True),
                                ({"name": "阿米娅", "role": "Warrior"}, False),
                                ({"name": "4"}, False), ({"name": "6"}, True), ({"name": "旧"}, True)]:
                row = {**plan, "skill_mastery": [0, 0, 2]}
                profile = Profile(name="test", tasks=[TaskDefinition(
                    id="grow", type="OperProgress", enabled=True, params={"plans": [row]})])
                if valid:
                    call, = profile_to_append_calls(profile, source_dir=root)
                    self.assertEqual(call.params["plans"], [row])
                else:
                    with self.assertRaisesRegex(TaskMappingError, "不存在的技能"):
                        profile_to_append_calls(profile, source_dir=root)
                self.assertEqual(profile.tasks[0].params["plans"][0]["skill_mastery"], [0, 0, 2])

    def test_only_valid_resource_stars_reach_the_ui_picker(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            chars = {f"char_{i}": {"name": str(i), "profession": "MEDIC", "rarity": value}
                     for i, value in enumerate((1, 6, 0, 7, True, "5", None))}
            self._write_json(root / "resource" / "battle_data.json", {"chars": chars})
            rows = build_ui_options(root)["by_client"]["Official"]["operators"]
            self.assertEqual([row.get("rarity") for row in rows], [1, 6, None, None, None, None, None])
            self.assertTrue(all("rarity" not in row for row in operator_options(root, "Official", strict=True)))

    def test_ui_operator_roles_keep_form_ids_without_changing_task_options(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._write_json(root / "resource" / "battle_data.json", {"chars": {
                "char_002_amiya": {"name": "阿米娅", "profession": "CASTER"},
                "char_1001_amiya2": {"name": "阿米娅", "profession": "WARRIOR", "name_en_unavailable": True},
                "trap_627_xb2amy": {"name": "阿米娅", "profession": "TRAP"},
            }})
            clients = build_ui_options(root)["by_client"]
            self.assertEqual([(r["id"], r["role"]) for r in clients["Official"]["operators"]],
                             [("char_002_amiya", "Caster"), ("char_1001_amiya2", "Warrior")])
            self.assertEqual([r["id"] for r in clients["YoStarEN"]["operators"]], ["char_002_amiya"])
            self.assertTrue(all("id" not in r for r in operator_options(root, "Official", strict=True)))

    def test_operator_names_only_include_available_translations(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "resource").mkdir()
            row = {"name": "甲", "profession": "MEDIC", "name_en": " Alpha ", "name_jp": "未上线",
                   "name_jp_unavailable": True, "name_tw": None, "name_kr": 2}
            (root / "resource" / "battle_data.json").write_text(json.dumps({"chars": {"a": row}}), encoding="utf-8")
            self.assertEqual(operator_options(root, "Official"), [{"name": "甲", "role": "Medic", "names": {"en": "Alpha"}}])
            self.assertEqual(operator_options(root, "YoStarJP"), [])

    def test_resolve_maa_root_prefers_adapter_then_config_then_env(self):
        with tempfile.TemporaryDirectory() as directory:
            project_root = Path(directory)
            configured = project_root / "configured-maa"
            (project_root / "data").mkdir()
            (project_root / "data" / "adapter.json").write_text(
                json.dumps({"adapter": "official", "core_dir": str(configured)}),
                encoding="utf-8",
            )

            adapter = type("Adapter", (), {"_core_dir": project_root / "adapter-maa"})()
            self.assertEqual(resolve_maa_root(adapter=adapter, project_root=project_root), project_root / "adapter-maa")
            self.assertEqual(resolve_maa_root(project_root=project_root, env={"MAA_CORE_DIR": "env-maa"}), configured)

        with tempfile.TemporaryDirectory() as directory:
            project_root = Path(directory)
            self.assertEqual(
                resolve_maa_root(project_root=project_root, env={"MAA_CORE_DIR": "env-core", "MAA_SOURCE_DIR": "env-source"}),
                Path("env-core"),
            )
            self.assertEqual(resolve_maa_root(project_root=project_root, env={"MAA_SOURCE_DIR": "env-source"}), Path("env-source"))

    def test_build_ui_options_returns_client_scoped_resource_values(self):
        with tempfile.TemporaryDirectory() as directory:
            core = Path(directory)
            self._write_resource_fixture(core)

            options = build_ui_options(core, now_utc=datetime(2026, 5, 5, 12, tzinfo=timezone.utc))

        self.assertEqual(options["resource"]["root"], str(core))
        self.assertIn("Bilibili", options["by_client"])
        self.assertEqual(options["by_client"]["Official"]["report_material_ids"], ["30011", "31103"])
        self.assertEqual(options["by_client"]["YoStarEN"]["report_material_ids"], ["30011"])
        self.assertEqual(options["by_client"]["YoStarJP"]["report_material_ids"], [])
        self.assertEqual(options["by_client"]["Official"]["report_item_order"], ["31103", "30011"])
        self.assertEqual(options["by_client"]["YoStarEN"]["report_item_order"], ["30011"])
        self.assertEqual(options["by_client"]["YoStarJP"]["report_item_order"], [])
        self.assertIn({"label": "Bilibili服", "value": "Bilibili"}, options["resource"]["clients"])
        official_stages = options["by_client"]["Official"]["stages"]
        self.assertEqual(
            official_stages,
            [
                {"label": "当前/上次", "value": "CurrentStage"},
                {"label": "EA-8", "value": "EA-8"},
                {"label": "17-11", "value": "17-11"},
                {"label": "17-5", "value": "17-5"},
                {"label": "1-7", "value": "1-7"},
                {"label": "R8-11", "value": "R8-11"},
                {"label": "12-17-HARD", "value": "12-17-HARD"},
                {"label": "龙门币-6/5", "value": "CE-6"},
                {"label": "技能-5", "value": "CA-5"},
                {"label": "经验-6/5", "value": "LS-6"},
                {"label": "当期剿灭", "value": "Annihilation"},
                {"label": "术/狙芯片", "value": "PR-B-1"},
                {"label": "术/狙芯片组", "value": "PR-B-2"},
                {"label": "近/特芯片", "value": "PR-D-1"},
                {"label": "近/特芯片组", "value": "PR-D-2"},
            ],
        )
        self.assertNotIn({"label": "红票-5", "value": "AP-5"}, official_stages)
        self.assertNotIn({"label": "切尔诺伯格", "value": "Chernobog@Annihilation"}, official_stages)
        self.assertNotIn({"label": "CE-6", "value": "CE-6"}, options["by_client"]["Official"]["stages"])
        self.assertIn({"label": "EA-8", "value": "EA-8"}, options["by_client"]["Official"]["stages"])
        self.assertIn({"label": "EA-8", "value": "EA-8"}, options["by_client"]["Bilibili"]["stages"])
        self.assertIn({"label": "OS-9", "value": "OS-9"}, options["by_client"]["YoStarEN"]["stages"])
        self.assertIn({"label": "源岩", "value": "30011"}, options["by_client"]["Official"]["drops"])
        self.assertIn({"label": "源岩", "value": "30011"}, options["by_client"]["YoStarEN"]["drops"])
        self.assertNotIn({"label": "双芯片", "value": "3213"}, options["by_client"]["Official"]["drops"])
        self.assertEqual(options["by_client"]["Official"]["drops"][0], {"label": "不选择", "value": ""})
        self.assertEqual(options["by_client"]["Official"]["copilot"]["files"][0]["relative_path"], "demo.json")
        self.assertEqual(options["by_client"]["Official"]["infrast"]["custom_files"][0]["value"], "plan.json")
        self.assertIn("萨卡兹", options["by_client"]["Official"]["roguelike"]["operators"])
        self.assertEqual(
            options["by_client"]["Official"]["stage_tips"]["text"],
            "\n".join([
                "今日关卡小提示:",
                "[相变临界] 剩余天数: 9",
                "17-11: 电极单元",
                "17-5: 液化高能气体",
                "CE-6: 龙门币",
                "CA-5: 技能",
                "LS-6: 经验",
                "PR-B-1/2: 术&狙芯片",
                "PR-D-1/2: 近&特芯片",
            ]),
        )

    def test_activity_inventory_presets_filter_by_server_window_and_material(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._write_resource_fixture(root)
            path = root / "cache/gui/StageActivityV2.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            group = data["Official"]["sideStoryStage"]["Act"]
            group["Stages"] = [
                {"Value": "EA-1", "Drop": "30011"},
                {"Value": "EA-2", "Drop": "30011", "OrundumEfficiency": "0.25"},
                {"Value": "EA-3", "Drop": "30011", "orundumEfficiency": 1},
                {"Value": "EA-4", "Drop": "31103", "OrundumEfficiency": 0},
                {"Value": "EA-5", "Drop": "3213"}, {"Value": "EA-6", "Drop": "12345"},
                {"Value": "EA-7", "Drop": "30011", "Activity": {**group["Activity"], "UtcStartTime": "2026/05/11 07:00:00"}},
                {"Value": "EA-8;EA-7", "Drop": "30011"}, {"Value": "SSReopen-AS", "Drop": "30011"},
                None, {"Display": "EA-9", "Drop": "30011"}, {"Value": "EA-10"},
            ]
            data["YoStarEN"] = data["Official"]
            self._write_json(path, data)
            now = datetime(2026, 5, 6, tzinfo=timezone.utc)
            rows = activity_inventory_presets(root, "Bilibili", now_utc=now)
            self.assertEqual(rows["client_type"], "Bilibili")
            self.assertEqual([p["label"] for p in rows["presets"]], ["Act", "相变临界"])
            self.assertEqual(rows["presets"][0]["targets"], [
                {"stage": "EA-1", "item_id": "30011", "quantity": 200},
                {"stage": "EA-4", "item_id": "31103", "quantity": 200},
            ])
            en = activity_inventory_presets(root, "YoStarEN", now_utc=now)
            self.assertEqual([p["key"] for p in en["presets"]], ["Act"])
            self.assertEqual(len(en["presets"][0]["targets"]), 1)
            for when in (now.replace(month=4), now.replace(day=15)):
                self.assertEqual(activity_inventory_presets(root, "Official", now_utc=when)["presets"], [])
            with self.assertRaises(ValueError):
                activity_inventory_presets(root, "../Official", now_utc=now)

    def test_api_options_uses_project_adapter_config_path(self):
        with tempfile.TemporaryDirectory() as directory:
            project_root = Path(directory)
            core = project_root / "maa"
            self._write_resource_fixture(core)
            (project_root / "data").mkdir()
            (project_root / "data" / "adapter.json").write_text(
                json.dumps({"adapter": "official", "core_dir": str(core)}),
                encoding="utf-8",
            )
            events = EventBus()
            runner = MaaRunnerService(DryRunMaaAdapter(), events)
            store = ProfileStore(project_root / "profiles")
            app = FastAPI()
            app.include_router(create_api_router(store, runner, events, project_root=project_root))

            with TestClient(app) as client:
                response = client.get("/api/options")
                with patch("app.inventory.datetime") as clock:
                    clock.now.return_value = datetime(2026, 5, 6, tzinfo=timezone.utc)
                    activity = client.get("/api/options/inventory-activities?client_type=Bilibili")
                    self.assertEqual(activity.status_code, 200)
                    self.assertEqual(activity.headers["cache-control"], "no-store")
                    self.assertEqual(activity.json()["presets"][0]["label"], "相变临界")
                    self.assertNotIn(str(core), str(activity.json()))
                    self.assertEqual(client.get("/api/options/inventory-activities?client_type=bad").status_code, 400)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["resource"]["root"], str(core))
        self.assertEqual(len(response.json()["inventory_presets"]), 5)

    def _write_resource_fixture(self, core: Path) -> None:
        self._write_json(core / "resource" / "item_index.json", {
            "30011": {"name": "源岩", "classifyType": "MATERIAL", "sortId": 3},
            "31103": {"name": "液化高能气体", "classifyType": "MATERIAL", "sortId": 1},
            "31113": {"name": "电极单元", "sortId": True},
            "3213": {"name": "双芯片"},
        })
        self._write_json(core / "resource" / "global" / "YoStarEN" / "resource" / "item_index.json", {
            "30011": {"name": "Orirock", "classifyType": "MATERIAL", "sortId": 9},
        })
        self._write_json(core / "cache" / "gui" / "StageActivityV2.json", {
            "Official": {
                "sideStoryStage": {
                    "Act": {
                        "Activity": {
                            "UtcStartTime": "2026/05/01 07:00:00",
                            "UtcExpireTime": "2026/05/15 03:59:59",
                            "TimeZone": 8,
                        },
                        "Stages": [{"Display": "EA-8", "Value": "EA-8"}],
                    },
                    "Main17": {
                        "Activity": {
                            "StageName": "相变临界",
                            "UtcStartTime": "2026/05/01 07:00:00",
                            "UtcExpireTime": "2026/05/15 03:59:59",
                            "TimeZone": 8,
                        },
                        "Stages": [
                            {"Display": "17-11", "Value": "17-11", "Drop": "31113"},
                            {"Display": "17-5", "Value": "17-5", "Drop": "31103"},
                        ],
                    },
                },
            },
            "YoStarEN": {
                "sideStoryStage": {
                    "Act": {
                        "Activity": {
                            "UtcStartTime": "2026/05/01 07:00:00",
                            "UtcExpireTime": "2026/05/15 03:59:59",
                            "TimeZone": 8,
                        },
                        "Stages": [{"Display": "OS-9", "Value": "OS-9"}],
                    },
                },
            },
        })
        self._write_json(core / "resource" / "roguelike" / "Sarkaz" / "recruitment.json", {
            "priority": [{"opers": [{"name": "维什戴尔", "is_start": True}]}],
        })
        self._write_json(core / "resource" / "copilot" / "demo.json", {})
        self._write_json(core / "resource" / "custom_infrast" / "plan.json", {})

    def _write_json(self, path: Path, data: object) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
