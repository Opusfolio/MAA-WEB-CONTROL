"""Exercise the real update section with synthetic snapshots, no server or browser."""

import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
HARNESS = r"""
const assert = require('node:assert/strict');
const SETTINGS_STATE = { clientType: 'Official', updateSource: 'Github' };
const calls = [], replies = [];
const api = async (url, options) => {
  calls.push([url, options?.method || 'GET']);
  assert.ok(replies.length, `unexpected API request ${url}`);
  return replies.shift();
};
const renderSettingsView = () => {};
const document = {querySelector: () => null};
const setTimeout = fn => fn();
const escapeHtml = value => String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;')
  .replaceAll('>', '&gt;').replaceAll('"', '&quot;');
const core = {current:'v6.23.3', latest:'v6.23.5', source:'MaaApi', has_update:true};
const update = {core, checked_at:'2026-09-08T10:00:42.123456+00:00', rollback:{rollback_available:true}};
const snapshot = {web_version:'0.3.0', core_version:core.current, resource_version:'活动',
  resource_time:'2026-09-08 10:00:00', update};
const row = key => renderVersionReview().split(`data-version-review="${key}">`)[1]?.split('</dd>')[0];
"""


@unittest.skipUnless(shutil.which("node"), "node is not available")
class VersionReviewTest(unittest.TestCase):
    def run_js(self, body):
        settings = ROOT / "web/views/settings"
        source = "\n".join((settings / path).read_text(encoding="utf-8")
                           for path in ("helpers.js", "sections/update.js"))
        result = subprocess.run(
            ["node", "-"], cwd=ROOT, capture_output=True, encoding="utf-8", timeout=10,
            input=HARNESS + source + "\n(async () => {\n" + body + "\n})().then(() => console.log('done'));",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "done", result.stderr)

    def test_review_is_passive_and_uses_actual_source_not_config(self):
        self.run_js("""
          SETTINGS_STATE.updateSource = 'MirrorChyan';
          applyVersionInfo(snapshot);
          assert.match(row('loaded'), /v6.23.3/);
          assert.match(row('reference'), /v6.23.5.*版本号不同/);
          assert.match(row('candidate'), /候选 v6.23.5（Maa API）.*2026-09-08 10:00 UTC/);
          assert.match(row('rollback'), /指针.*校验/);
          assert.match(renderUpdateSection(), /data-settings-action="coreRollback">/);
          assert.match(renderVersionReview(), /资源可单独更新/);
          assert.match(renderVersionReview(), /不代表已安装或已验证兼容/);
          SETTINGS_STATE.updateBusy = 'core';
          assert.match(renderUpdateSection(), /data-settings-action="coreRollback" disabled/);
          assert.deepEqual(calls, []);
        """)

    def test_web_release_and_development_labels_do_not_change_core_review(self):
        self.run_js("""
          for (const web_version of ['0.4.0-beta.1', '0.4.0-beta.2.dev3+gabc123456789.dirty', '0.4.1-dev1+gabc123456789']) {
            applyVersionInfo({...snapshot, web_version});
            assert.equal(SETTINGS_STATE.webVersion, web_version);
            assert.ok(renderUpdateSection().includes(web_version));
            assert.match(row('loaded'), /v6.23.3/);
          }
          assert.deepEqual(calls, []);
        """)

    def test_reference_is_not_a_certification_and_failed_read_drops_old_client(self):
        self.run_js("""
          applyVersionInfo({...snapshot,core_version:'6.23.5'});
          assert.match(row('reference'), /版本号一致，仍需核对资源/);
          replies.push(Promise.reject(new Error('private request details')));
          await loadVersionInfo();
          assert.match(row('reference'), /无法比较/);
          assert.match(row('rollback'), /未确认/);
          assert.equal(SETTINGS_STATE.rollbackAvailable, false);
          assert.doesNotMatch(renderUpdateSection(), /private request details|v6.23.3/);
        """)

    def test_stale_or_malformed_results_cannot_become_candidates(self):
        self.run_js("""
          applyVersionInfo({...snapshot,core_version:'v6.24.0'});
          assert.match(row('candidate'), /请重新检查/);
          assert.doesNotMatch(row('candidate'), /候选/);
          for (const bad of ['—', '6.23', 'v1.2.03', 'v1.2.3-rc..1', 'v1.2.3-01', 'v1.2.3'+'0'.repeat(120),
              'error v6.23.5', 'v6.23.5<img src=x>', ['v1.2.3'], null, 123]) {
            applyVersionInfo({...snapshot,update:{core:{...core, latest:bad}}});
            assert.match(row('candidate'), /信息不足/);
            assert.doesNotMatch(renderUpdateSection(), /<img|均为最新/);
          }
          applyVersionInfo({...snapshot,update:{core:{...core,latest:'6.23.3'}}});
          assert.match(row('candidate'), /冲突/);
          applyVersionInfo({...snapshot,update:{core:{...core,latest:'v6.23.3',has_update:false}}});
          assert.match(row('candidate'), /未发现更新/);
          applyVersionInfo({...snapshot,update:{core:{...core,source:'MirrorChyan',latest:'v6.24.0-beta.2+build.7'}}});
          assert.ok(row('candidate').includes('v6.24.0-beta.2+build.7（Mirror酱）'));
        """)

    def test_missing_snapshot_fields_clear_old_data_and_escape_text(self):
        self.run_js("""
          applyVersionInfo(snapshot);
          const html = '<img src=x>';
          applyVersionInfo({resource_version:html, update:{core:{...core,source:html},
            resource:{has_update:true,release_note:html}, rollback:{rollback_available:'true'}}});
          assert.match(row('loaded'), /未知/);
          assert.doesNotMatch(renderUpdateSection(), /<img|活动|2026-09-08|候选 v6/);
          assert.match(renderUpdateSection(), /&lt;img src=x&gt;/);
          assert.match(renderUpdateSection(), /data-settings-action="coreRollback" disabled/);
          applyVersionInfo({maa_version:'v7.0.1'});
          assert.match(row('loaded'), /v7.0.1/);
          assert.match(row('candidate'), /尚无记录/);
          assert.match(row('rollback'), /未确认/);
        """)

    def test_restart_manual_download_and_rollback_are_not_loaded_versions(self):
        self.run_js("""
          const action = {state:'completed',ok:true,version:'v6.24.1',restart_required:true,restart_scheduled:false};
          replies.push({core_version:core.current,update:{core_action:action}});
          await waitForCoreUpdate(core.current);
          assert.match(row('loaded'), /v6.23.3.*缓存/);
          assert.match(row('action'), /目标 v6.24.1.*手动重启/);
          assert.match(updateStatusText(), /手动重启/);
          applyVersionInfo({update:{core_action:{...action,state:'restarting',rollback:true,version:null}}});
          assert.match(row('action'), /回滚.*等待服务重启/);
          assert.doesNotMatch(row('loaded') + row('candidate') + row('action') + row('rollback'), /v6[.]/);
          assert.match(row('reference'), /v6.23.5.*无法比较/);
          applyVersionInfo({update:{core_action:{state:'completed',package:'secret-path',version:core.latest}}});
          assert.match(row('action'), /已下载.*未确认安装/);
          assert.doesNotMatch(renderVersionReview(), /secret-path/);
        """)

    def test_out_of_order_versions_cannot_restore_pointer_or_trigger_old_job(self):
        self.run_js("""
          let finish;
          replies.push(new Promise(resolve => finish = resolve), {core_version:'7.2.1',update:{rollback:{rollback_available:false}}});
          const slow = loadVersionInfo();
          SETTINGS_STATE.clientType = 'YoStarEN';
          await loadVersionInfo();
          finish({...snapshot,update:{...update,resource_action:{job_id:'old',state:'running'}}});
          await slow;
          assert.match(row('loaded'), /7.2.1/);
          assert.match(row('rollback'), /无有效/);
          assert.equal(SETTINGS_STATE.rollbackAvailable, false);
          assert.equal(calls.length, 2);
        """)

    def test_manual_check_does_not_add_requests_or_claim_missing_versions_current(self):
        self.run_js("""
          const missing = {core:{current:'—',has_update:false},resource:{has_update:false}};
          replies.push(missing, {update:missing});
          await checkUpdateNow();
          assert.match(row('candidate'), /信息不足/);
          assert.doesNotMatch(renderUpdateSection(), /均为最新|未发现更新/);
          assert.deepEqual(calls,[['/api/update/check','POST'],['/api/version?client_type=Official','GET']]);
        """)

    def test_poll_skips_invalid_tags_and_never_calls_a_target_loaded(self):
        self.run_js("""
          replies.push({core_version:'error v7.0.0'}, {core_version:'—'},
            {core_version:'v6.23.5',update:{core_action:{state:'restarting',version:'v6.23.5'}}},
            {core_version:'v6.24.1'});
          await waitForCoreUpdate('v6.23.3');
          assert.equal(calls.length, 4);
          assert.match(row('loaded'), /v6.24.1/);
          replies.push({core_version:'v7.0.0'});
          await waitForCoreUpdate('—');
          assert.doesNotMatch(updateStatusText(), /已更新/);
        """)
