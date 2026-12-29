"""Explicitly selected regression suite, not a fallback for full discovery.

Run from the repository root: python -B tests/offline.py [--browser]
Does not import the app entry point, install dependencies, or start a server.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
# Review additions: the purpose of the allowlist is to avoid silently running
# integration tests just because a package happens to be available on the host.
SUITES = """
access activity_resources resource_overrides backup core_rollback daily_ledger game_update host_commands
frontend_core_update version_review web_version web_releases web_lock web_build frontend_fight frontend_guards frontend_modern frontend_task_forms
web_assets web_self_update_ui update_history
frontend_task_list mobile_layout recruit_calc run_safety scheduler_frontend
stronghold.StrongholdFrontendTest tools_state queue_preview queue_preview_ui
profile_versions schedule_policy schedule_forecast post_action_revision run_guard callback_safety
guard_recovery run_review_ui schedule_snapshots slot_binding timer_snapshots_ui timer_forecast_ui
manual_queue manual_review manual_form_ui
profile_portable profile_import profile_transfer_ui
task_copy task_copy_storage queue_edits_ui
startup_policy callback_privacy startup_form
fight_plan fight_series fight_stages_ui fight_targets fight_targets_ui drop_round_faults fight_attempts
recruit_policy recruit_form_ui recruit_receipts recruit_recognition recruit_review_ui
infrast_policy infrast_form_ui infrast_rooms infrast_checks_ui infrast_draft_ui
infrast_dispatch infrast_receipts infrast_review_ui infrast_insights_ui
mall_policy mall_form_ui award_policy award_form_ui routine_receipts
roguelike_policy roguelike_form_ui
inventory_policy inventory_form_ui progression_policy progression_form_ui
run_reports run_summary fight_stats_ui run_history_ui run_monitor_ui run_trends_ui recognition_review_ui
daily_metrics run_watch daily_overview_ui sanity_planner_ui material_plan_ui stage_advice
notice_claims report_text report_settings_ui
support_bundle backup_review support_ui
settings_search_ui quick_actions_ui reporting
copilot_files copilot_list_ui copilot_review_ui
""".split()


def syntax_checks(node: str) -> tuple[int, int]:
    sources = [file for folder in ("app", "tests") for file in Path(folder).rglob("*.py")]
    for file in sources:
        compile(file.read_bytes(), str(file), "exec")
    count = subprocess.check_output([node, "-e", r"""
        const fs = require('node:fs'), vm = require('node:vm');
        const sources = ['web','tests'].flatMap(base => fs.readdirSync(base,{ recursive:true })
          .filter(name => /\.c?js$/.test(name)).map(name => base+'/'+name));
        for(const filename of sources) new vm.Script(fs.readFileSync(filename,'utf8'), { filename });
        console.log(sources.length);
    """])
    return len(sources), int(count)


def selected_suite():
    return unittest.defaultTestLoader.loadTestsFromNames([f"test_{name}" for name in SUITES])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", action="store_true", help="also run temporary Chrome fixtures (MAA_TEST_CHROME)")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()
    node = shutil.which("node")
    if not node:
        parser.error("Node.js is required for UI checks. No tests were run.")
    if args.browser and not Path(os.environ.get("MAA_TEST_CHROME", "")).is_absolute():
        parser.error("--browser requires MAA_TEST_CHROME pointing to a Chrome executable")
    os.chdir(ROOT)
    sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
    python_count, js_count = syntax_checks(node)
    print(f"Python syntax: {python_count} files\nJS/CJS syntax: {js_count} files", flush=True)
    print("Selected offline tests only (not full API or device integration)", flush=True)
    suite = selected_suite()
    result = unittest.TextTestRunner(verbosity=2 if args.verbose else 1).run(suite)
    if not result.wasSuccessful() or result.skipped or not result.testsRun:
        return 1
    if args.browser:
        return subprocess.run([node, "tests/browser_smoke.cjs"]).returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())
