import json
import shutil
import subprocess
import textwrap
import unittest
from pathlib import Path


HARNESS = r"""
const fs = require("fs");
const vm = require("vm");

// 极简 DOM：按 id 提供 checkbox / input，$ 与 document.querySelectorAll 均由此驱动。
function makeElement(id, value) {
  const isBool = typeof value === "boolean";
  return {
    id,
    type: isBool ? "checkbox" : "text",
    checked: isBool ? value : false,
    value: isBool ? "" : String(value),
  };
}

const FIELDS = __FIELDS__;
const elements = Object.fromEntries(
  Object.entries(FIELDS).map(([id, value]) => [id, makeElement(id, value)])
);

const context = {
  console, window: {},
  localStorage: { getItem: () => null },
  document: { querySelectorAll: () => [], getElementById: (id) => elements[id] || null },
};
vm.createContext(context);
for (const file of ["web/core/storage.js", "web/core/state.js", "web/views/settings/state.js", "web/views/basement/profiles.js",
                    "web/tasks/index.js", "web/tasks/startup.js", "web/tasks/fight.js", "web/tasks/recruit.js", "web/tasks/mall.js", "web/tasks/award.js",
                    "web/tasks/roguelike.js", "web/tasks/roguelike-modern.js", "web/tasks/progression.js", "web/tasks/inventory.js",
                    "web/tasks/reclamation.js", "web/tasks/userdata.js"]) {
  vm.runInContext(fs.readFileSync(file, "utf8"), context, { filename: file });
}
vm.runInContext("state.profile = { adb: { client_type: 'Official' }, tasks: [] };", context);
const result = vm.runInContext(__CALL__, context);
console.log(JSON.stringify(result));
"""


def run_collect(fields: dict, call: str):
    script = HARNESS.replace("__FIELDS__", json.dumps(fields, ensure_ascii=False)).replace("__CALL__", json.dumps(call))
    completed = subprocess.run(
        ["node", "-e", textwrap.dedent(script)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=Path(__file__).resolve().parents[1],
        timeout=30,
    )
    if completed.returncode != 0:
        raise AssertionError(completed.stderr)
    return json.loads(completed.stdout.strip().splitlines()[-1])


class FrontendTaskFormTest(unittest.TestCase):
    def setUp(self):
        if shutil.which("node") is None:
            self.skipTest("node is not available")

    def test_new_profile_uses_safe_fallbacks_without_capabilities(self):
        profile = run_collect({}, "buildProfile('fresh')")
        tasks = {task["id"]: task["params"] for task in profile["tasks"]}
        self.assertIs(tasks["startup"]["auto_update_game"], False)
        for task_id in ("fight", "remaining-sanity"):
            fight = tasks[task_id]
            self.assertEqual(fight["stage"], "")
            self.assertEqual(fight["stage_plan"], [""])
            self.assertFalse(fight["use_expiring_medicine"])
            self.assertFalse(fight["report_to_penguin"])
            self.assertEqual(fight["penguin_id"], "")
            self.assertEqual((fight["medicine"], fight["stone"]), (0, 0))
        self.assertEqual(tasks["recruit"]["max_times"], 4)
        self.assertTrue(tasks["recruit"]["refresh"] and tasks["recruit"]["force_refresh"])
        self.assertTrue(tasks["infrast"]["dorm_trust"])
        self.assertEqual(len(tasks["infrast"]["facilities"]), 11)
        self.assertTrue(tasks["mall"]["credit_fight_once"])
        self.assertFalse(tasks["mall"]["credit_fight"])
        self.assertTrue(tasks["mall"]["exclude_operators"])
        self.assertEqual(tasks["mall"]["buy_first"], ["招聘许可"])
        self.assertEqual(tasks["mall"]["blacklist"], ["碳", "家具", "加急许可"])
        self.assertEqual([k for k, v in tasks["award"].items() if v], ["daily"])
        self.assertEqual(tasks["roguelike"]["starts_count"], 1)
        self.assertEqual(tasks["roguelike"]["difficulty"], "不切换 (-1)")
        self.assertFalse(tasks["roguelike"]["investment_enabled"])
        self.assertTrue(tasks["roguelike"]["delay_abort"])

    def test_update_data_shows_independent_periods_and_disabled_items(self):
        params, text, empty, unknown = run_collect({
            "update_depot": False, "update_oper_box": True, "paramUserDataInterval": "Weekly",
        }, """
            const params = collectParams('UserDataUpdate',{});
            [params, userDataSummary(params), userDataSummary({...params,update_oper_box:false}),
             userDataSummary({trigger_interval:'legacy'})]
        """)
        self.assertEqual(params, {"update_depot": False, "update_oper_box": True, "trigger_interval": "Weekly"})
        self.assertIn("每周一 04:00", text)
        self.assertIn("干员箱", text)
        self.assertNotIn("仓库", text)
        self.assertIn("跳过", empty)
        self.assertIn("每次执行", unknown)

    def test_reclamation_native_mode_and_theme_switch_do_not_enable_shopping(self):
        general, advanced, anchor = run_collect({"paramReclamationTheme": "重启锚点", "paramReclamationStrategy": "0"}, """
            const old = {theme:"Tales", mode:0, strategy:"有存档", clear_store:true};
            [renderReclamationGeneral(old, escapeHtml), renderReclamationAdvanced(old, escapeHtml),
             collectParams('Reclamation', old)]
        """)
        self.assertIn('value="0" selected', general)
        self.assertIn("可能删除", general)
        self.assertIn('id="clear_store"', advanced)
        self.assertNotIn('paramReclamationTool', advanced)
        self.assertEqual(anchor["mode"], 16)
        self.assertFalse(anchor["clear_store"])
        tales = run_collect({"paramReclamationTheme": "沙洲遗闻", "paramReclamationMode": "48"}, """
            state.profile.adb.client_type = 'YoStarEN';
            collectParams('Reclamation', {theme:"RelaunchAnchor", mode:48, clear_store:true})
        """)
        self.assertEqual(tales["mode"], 1)
        self.assertFalse(tales["clear_store"])
        self.assertEqual(tales["tool_to_craft"], "Glow Stick")

    def test_reclamation_advanced_preserves_arrays_and_replaces_legacy_defaults(self):
        html, params, empty, literal = run_collect({
            "paramReclamationTool": "Glow Stick； Lamp ;Glow Stick", "paramReclamationIncrement": "1",
            "paramReclamationCraftCount": "4",
        }, """
            const old = {theme:'Tales',mode:1, tool_to_craft:'old', tools_to_craft:['A;B'], max_craft_count:5,
                         num_craft_batches:0, increment_mode:'长按 (1)', extra:20};
            const html = renderReclamationAdvanced(old,escapeHtml);
            const params = collectParams('Reclamation',old);
            const field = $('paramReclamationTool');
            field.value = '';
            const empty = collectParams('Reclamation',old);
            field.dataset = {raJson:'true'};
            field.value = JSON.stringify(old.tools_to_craft);
            [html, params, empty, collectParams('Reclamation',old)]
        """)
        self.assertIn('data-ra-json="true"', html)
        self.assertIn('value="1" selected', html)
        self.assertIn('value="0"', html)
        self.assertEqual(params, {"theme": "Tales", "mode": 1, "tools_to_craft": ["Glow Stick", "Lamp", "Glow Stick"],
                                  "increment_mode": 1, "num_craft_batches": 4, "extra": 20})
        self.assertEqual(empty["tools_to_craft"], [])
        self.assertEqual(literal["tools_to_craft"], ["A;B"])

    def test_reclamation_invalid_form_does_not_replace_previous_values(self):
        rejected = run_collect({"paramReclamationTool": "Glow Stick", "paramReclamationIncrement": "1",
                                "paramReclamationCraftCount": "0"}, """
            const old = {mode:1,num_craft_batches:2};
            const invalid = value => {
              $('paramReclamationCraftCount').value = value;
              try { collectParams('Reclamation',old); return false; }
              catch { return old.num_craft_batches === 2; }
            };
            [invalid(''),invalid('2.5'),invalid('-1'),invalid('2147483648'),invalid('0')]
        """)
        self.assertEqual(rejected, [True, True, True, True, False])

    def test_startup_uses_the_same_account_as_the_ledger_and_clears_both_aliases(self):
        rendered, edited = run_collect({"paramAccount": ""}, """
            const old = {account_name:'1234', account:'9999'};
            [renderStartUpGeneral(old, escapeHtml), collectParams('StartUp', old)]
        """)
        self.assertIn('value="1234"', rendered)
        self.assertNotIn('value="9999"', rendered)
        self.assertEqual(edited, {"account": "", "account_name": ""})
        self.assertEqual(run_collect({}, "collectParams('StartUp', {account_name:'1234'})"), {})

    def test_fight_form_round_trips_empty_stage_and_old_current_alias(self):
        result = run_collect({}, """
            document.querySelectorAll = () => [{value:'CurrentStage'}, {value:'1-7'}];
            [collectParams('Fight', defaultParams('Fight')), collectParams('Fight', {stage_plan:['CurrentStage']})]
        """)
        for params, first in zip(result, ("", "CurrentStage")):
            self.assertEqual(params["stage"], first)
            self.assertEqual(params["stage_plan"], [first, "1-7"])

    def test_missing_fields_render_safely_and_explicit_choices_survive(self):
        default, custom = run_collect({}, """
            const forms = p => [renderFightAdvanced(p, escapeHtml), renderAwardGeneral(p), renderRecruitGeneral(p),
                                renderRoguelikeAdvanced(p), renderMallAdvanced(p, escapeHtml)].join('');
            [forms({}), forms({max_times:99, starts_count:42, investment_enabled:true, use_expiring_medicine:true,
                               orundum:true, exclude_operators:true})]
        """)
        for key in ("use_expiring_medicine", "orundum", "investment_enabled", "exclude_operators"):
            self.assertNotIn(f'id="{key}" type="checkbox" checked', default)
            self.assertIn(f'id="{key}" type="checkbox" checked', custom)
        self.assertRegex(default, r'id="paramRecruitTimes"[^>]+value="0"')
        self.assertRegex(run_collect({}, 'renderRecruitGeneral(defaultParams("Recruit"))'),
                         r'id="paramRecruitTimes"[^>]+value="4"')
        self.assertRegex(default, r'id="paramRoguelikeStarts"[^>]+value="1"')
        self.assertRegex(custom, r'id="paramRecruitTimes"[^>]+value="99"')
        self.assertRegex(custom, r'id="paramRoguelikeStarts"[^>]+value="42"')
        self.assertEqual(run_collect({"exclude_operators": False}, "collectMallParams()"), {"exclude_operators": False})

    def test_timers_default_off_and_restore_only_saved_choices(self):
        fresh, restored = run_collect({}, """
            localStorage.getItem = () => JSON.stringify({forceStart:true, enablePenguin:true, timers:[
                {enabled:true, hour:7, minute:30, once:true, weekdays:[6,6,2,0,-1,7,'3']},
                {enabled:true}, {once:'true', weekdays:[]}
            ]});
            [SETTINGS_STATE, restoreSettingsState()]
        """)
        self.assertFalse(fresh["forceStart"])
        self.assertNotIn("enablePenguin", fresh)
        self.assertEqual(len(fresh["timers"]), 8)
        for timer in fresh["timers"]:
            self.assertFalse(timer["enabled"])
            self.assertFalse(timer["once"])
            self.assertEqual(timer["weekdays"], list(range(7)))
        self.assertTrue(restored["forceStart"])
        self.assertNotIn("enablePenguin", restored)  # Never carry an old browser flag into another profile.
        self.assertEqual(restored["timers"][0], {
            "enabled": True, "hour": 7, "minute": 30, "config": "", "once": True, "weekdays": [0, 2, 6],
        })
        self.assertEqual(restored["timers"][1]["weekdays"], list(range(7)))
        self.assertFalse(restored["timers"][2]["once"])
        self.assertEqual(restored["timers"][2]["weekdays"], [])
        self.assertFalse(any(t["enabled"] for t in restored["timers"][2:]))

    def test_roguelike_collects_official_award_keys(self):
        params = run_collect(
            {
                "paramRoguelikeTheme": "水月",
                "collectibleAward_hot_water": True,
                "collectibleAward_shield": False,
                "collectibleAward_ingot": True,
                "collectibleAward_hope": False,
                "collectibleAward_random": False,
                "collectibleAward_key": True,
                "collectibleAward_dice": False,
            },
            "collectRoguelikeParams()",
        )

        self.assertEqual(
            params["collectible_mode_start_list"],
            {"hot_water": True, "shield": False, "ingot": True, "hope": False, "random": False, "key": True, "dice": False},
        )

    def test_roguelike_collects_explicit_web_wait_preference(self):
        for enabled in (True, False):
            params = run_collect({"delay_abort": enabled}, "collectRoguelikeParams()")
            self.assertIs(params["delay_abort"], enabled)
        self.assertNotIn("delay_abort", run_collect({}, "collectRoguelikeParams()"))

    def test_roguelike_collects_foldartal_name_and_list(self):
        params = run_collect(
            {
                "paramRoguelikeTheme": "萨米",
                "first_floor_foldartal": True,
                "paramRoguelikeFoldartalName": "生命",
                "paramRoguelikeFoldartals": "风声,感知",
            },
            "collectRoguelikeParams()",
        )

        self.assertTrue(params["first_floor_foldartal"])
        self.assertEqual(params["first_floor_foldartal_name"], "生命")
        self.assertEqual(params["first_floor_foldartals"], ["风声", "感知"])

    def test_fight_auto_restart_drives_client_type(self):
        enabled = run_collect({"auto_restart": True}, "collectFightParams()")
        disabled = run_collect({"auto_restart": False}, "collectFightParams()")

        self.assertEqual(enabled["client_type"], "Official")
        self.assertEqual(disabled["client_type"], "")

    def test_fight_no_longer_collects_dead_fields(self):
        params = run_collect(
            {
                "use_activity_expire": True,
                "hide_series": True,
                "hide_unavailable_stage": False,
                "allow_stone_save": True,
                "weekly_schedule": True,
                "use_remaining_sanity_stage": True,
                "paramExpiringMedicineCount": "5",
                "paramStageReset": "CurrentStage",
                "paramRemainingSanityStage": "1-7",
            },
            "collectFightParams()",
        )

        self.assertTrue(params["use_activity_expire"])
        self.assertTrue(params["weekly_schedule"])
        self.assertTrue(params["hide_series"])
        self.assertIs(params["hide_unavailable_stage"], False)
        self.assertNotIn("use_activity_expire", run_collect({}, "collectFightParams()"))
        for dead in (
            "allow_stone_save",
            "use_remaining_sanity_stage",
            "expiring_medicine_count",
            "stage_reset",
        ):
            self.assertNotIn(dead, params)

    def test_recruit_collects_force_refresh_separately(self):
        params = run_collect(
            {
                "refresh": True,
                "force_refresh": False,
                "paramPreserveTags": "支援机械",
                "reserve_level_1": True,
                "paramExpediteTimes": "3",
            },
            "collectRecruitParams()",
        )

        self.assertTrue(params["refresh"])
        self.assertFalse(params["force_refresh"])
        self.assertEqual(params["preserve_tags"], ["支援机械"])
        self.assertNotIn("skip_robot", params)
        self.assertNotIn("reserve_level_1", params)
        self.assertNotIn("expedite_times", params)


if __name__ == "__main__":
    unittest.main()
