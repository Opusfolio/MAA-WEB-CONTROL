"""Exercise the real update section with synthetic snapshots, no server or browser."""

import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
HARNESS = r"""
const assert = require('node:assert/strict');
const SETTINGS_STATE = { clientType: 'Official', updateSource: 'Github' };
const calls = [], replies = [], optionsSeen = [];
const api = async (url, options) => {
  optionsSeen.push(options);
  calls.push([url, options?.method || 'GET']);
  assert.ok(replies.length, `unexpected API request ${url}`);
  return replies.shift();
};
const renderSettingsView = () => {};
const document = {querySelector: () => null};
const timers = new Map();
const setTimeout = (fn, ms) => {
  if (ms !== 18000) return fn();
  timers.set(fn, ms);
  return fn;
};
const clearTimeout = fn => timers.delete(fn);
const state = {currentView:'settings'}, window = {confirm:()=>true};
const button = {isConnected:true,disabled:false};
const publication = {tag:'v0.4.0-beta.1',published_at:'2026-12-24T06:00:00Z',notes:'<svg onload="private">',truncated:false,comparison:'newer'};
const feed = {current:'0.3.0',build:'release',checked_at:'2026-12-24T08:00:00.112233+00:00',stable:null,preview:publication};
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
                           for path in ("helpers.js", "webReleases.js", "sections/update.js"))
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
          assert.match(row('reference'), /v6.24.0.*版本号不同/);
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

    def test_web_check_requires_confirmation_and_channel_is_local_only(self):
        self.run_js(r"""
          applyVersionInfo(snapshot);
          const saved = JSON.stringify(SETTINGS_STATE);
          window.confirm = () => false;
          await checkWebReleases(button);
          assert.deepEqual(calls, []);
          window.confirm = text => text.includes('Opusfolio/MAA-WEB-CONTROL');
          replies.push({...feed,preview:{...publication,url:'https://untrusted.invalid',truncated:true}});
          await checkWebReleases(button);
          assert.match(webReleaseResult(), /未找到公开稳定版/);
          assert.doesNotMatch(webReleaseResult(), /beta|最新|<a /);
          selectWebChannel('preview');
          assert.match(webReleaseResult(), /有更高版本/);
          assert.match(webReleaseResult(), /已截断/);
          assert.match(webReleaseResult(), /&lt;svg/);
          assert.doesNotMatch(webReleaseResult(), /<svg|untrusted/);
          assert.match(webReleaseResult(), /releases\/tag\/v0\.4\.0-beta\.1" target="_blank" rel="noopener noreferrer"/);
          assert.match(renderUpdateSection(), /value="preview" selected/);
          selectWebChannel('stable');
          assert.deepEqual(calls, [['/api/update/web/check','POST']]);
          assert.deepEqual(JSON.parse(optionsSeen[0].body), {confirm:'github-releases'});
          assert.equal(optionsSeen[0].redirect,'error');
          assert.equal(optionsSeen[0].cache,'no-store');
          assert.equal(JSON.stringify(SETTINGS_STATE),saved);
          assert.equal(timers.size,0);
        """)

    def test_web_check_validates_version_order_channel_and_source_before_rendering(self):
        self.run_js(r"""
          const candidate = {...publication,tag:'v0.3.0',comparison:'same'};
          const check = result => reviewedWebReleases({...feed,...result},feed.current);
          assert.ok(check({stable:candidate}));
          for (const patch of [{current:'v0.3.0'},{build:'unknown'},{checked_at:'2026-02-30T00:00:00Z'},
              {stable:publication},{stable:candidate,preview:null},{preview:undefined},
              {preview:candidate},{stable:{...candidate,tag:'v0.5.0',comparison:'newer'}},
              {stable:candidate,preview:{...candidate,notes:'conflict'}}]) assert.equal(check(patch),null);
          for (const patch of [{tag:'v0.4.0-rc.02'}, {tag:'v0.4.0-beta.1?url=private'}, {tag:'v0.4.0-beta.1.dev2+g0123456789ab'},
              {tag:'v0.4.0-beta.1\n<img>'}, {comparison:'same'}, {published_at:'2026-12-24T09:00:00Z'},
              {notes:'\u202e'}, {notes:[]}, {notes:'x'.repeat(4097)}, {truncated:1}]) {
            assert.equal(check({preview:{...publication,...patch}}),null);
          }
          for (const [current,build,comparison] of [['0.4.0-beta.1','release','same'], ['0.4.0-beta.1.dev2+gabc123456789','development','newer'],
              ['0.4.0-beta.2.dev9+gabc123456789','development','older'],['0.4.0-rc.1.dev3+gabc123456789','development','older'],
              ['0.4.0-dev1+gabc123456789','development','newer'],['0.4.0-dev2+gabc123456789.dirty','dirty','unknown'],
              ['0.0.0-dev0+gabc123456789','unknown','unknown'],['0.0.0-dev0+unknown','unknown','unknown']]) {
            assert.ok(reviewedWebReleases({...feed,build,current,preview:{...publication,comparison}},current));
          }
        """)

    def test_web_check_discards_late_results_timeout_and_changed_execution_environment(self):
        self.run_js("""
          applyVersionInfo(snapshot);
          let old, fresh;
          replies.push(new Promise(resolve => old=resolve),new Promise(resolve => fresh=resolve));
          const first=checkWebReleases(button);
          await checkWebReleases(button);
          assert.equal(calls.length,1);
          assert.match(renderUpdateSection(),/data-web-check disabled/);
          selectWebChannel('preview');
          clearWebReleases();
          assert.ok(optionsSeen[0].signal.aborted);
          const second=checkWebReleases(button);
          old(feed); await first;
          assert.equal(webReleases.snapshot,null);
          assert.ok(webReleases.request);
          fresh(feed);await second;
          assert.match(webReleaseResult(),/v0.4.0-beta.1/);
          let late;
          replies.push(new Promise(resolve => late=resolve));
          const third=checkWebReleases(button);
          assert.doesNotMatch(webReleaseResult(),/v0.4.0/);
          [...timers.keys()][0]();
          late(feed);await third;
          assert.match(webReleaseResult(),/超时/);
          assert.equal(timers.size,0);
          replies.push(feed);
          const fourth = checkWebReleases(button);
          applyVersionInfo({...snapshot, web_version:'0.4.0'});
          applyVersionInfo(snapshot);
          await fourth;
          assert.equal(webReleases.snapshot,null);
          state.eventsDisconnected=true;
          await checkWebReleases(button);
          assert.equal(calls.length,4);
        """)

    def test_failed_web_refresh_removes_notes_and_suppresses_response_details(self):
        self.run_js("""
          applyVersionInfo(snapshot); selectWebChannel('preview');
          for(const status of [400,401,429,502,503,504,0]) {
            replies.push(feed); await checkWebReleases(button);
            assert.match(webReleaseResult(),/更新说明/);
            replies.push(Promise.reject(Object.assign(new Error('private'),{status})));
            await checkWebReleases(button);
            assert.doesNotMatch(webReleaseResult(), /private|最新|更新说明|<a |beta/);
            assert.equal(webReleases.snapshot,null);
            assert.equal(webReleases.request,null);
            assert.equal(timers.size,0);
            assert.match(row('candidate'), /候选 v6.23.5/);
          }
        """)

    def test_new_features_use_reported_version_and_never_the_candidate(self):
        self.run_js("""
          for(const label of ['v6.23.5','6.24.0-rc.1','v6.24.0-beta.1+build']) {
            applyVersionInfo({...snapshot,core_version:label,update:{core:{...core,current:label,latest:'v6.25.0'}}});
            assert.match(row('features'), /自动选关.*辅助编队.*红票商店.*需 v6.24.0.*旧版/);
          }
          for(const label of ['v6.24.0','6.24.0+build.7','6.24.1','v6.25.0','7.0.0']) {
            applyVersionInfo({...snapshot,core_version:label});
            assert.match(row('features'),/达到版本要求.*仍需核对/);
            if (label.includes('+')) assert.match(row('reference'),/版本号一致/);
          }
          applyVersionInfo({...snapshot,core_version:'v6.24.0',update:{core_action:{restart_required:true}}});
          assert.match(row('features'),/重启后/);
          applyVersionInfo({...snapshot,core_version:'v6.24.0',update:{resource_action:{reason:'reload_failed'}}});
          assert.match(row('features'),/重载失败/);
          applyVersionInfo({...snapshot,core_version:'v6.24.0',update:{resource_action:{state:'running'}}});
          assert.match(row('features'),/正在更新/);
          applyVersionInfo({...snapshot,core_version:'unexpected'});
          assert.match(row('features'),/版本未知/);
          assert.deepEqual(calls,[]);
        """)

    def test_reference_is_not_a_certification_and_failed_read_drops_old_client(self):
        self.run_js("""
          applyVersionInfo({...snapshot,core_version:'6.24.0'});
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
          applyVersionInfo({update:{core_action:{...action,updater_started:true}}});
          assert.match(row('action'), /停服.*确认安装完成/);
          applyVersionInfo({update:{core_action:{...action,state:'restarting',rollback:true,version:null}}});
          assert.match(row('action'), /回滚.*等待服务重启/);
          assert.doesNotMatch(row('loaded') + row('candidate') + row('action') + row('rollback'), /v6[.]/);
          assert.match(row('reference'), /v6.24.0.*无法比较/);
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

    def test_partial_results_are_independent_and_followup_cannot_hide_a_failure(self):
        self.run_js(r"""
          const failed = {...core,ok:false,stage:'check',reason:'http',http_status:502,attempts:3,
            message:'请求被更新源拒绝，请稍后再试。',url:'https://private.invalid/?cdk=secret'};
          const resource = {ok:true,source:'Github',current:snapshot.resource_time,latest:'2026-09-08 10:45:30.001',
            has_update:true,release_note:'private',url:'private'};
          replies.push({core:failed,resource},snapshot);
          await checkUpdateNow();
          assert.match(row('candidate'), /检查失败.*Maa API.*更新源拒绝.*HTTP 502.*尝试 3 次/);
          assert.doesNotMatch(row('candidate'), /候选|最新|未发现/);
          assert.match(row('resource'), /新资源.*10:45:30.001.*GitHub/);
          assert.match(updateStatusText(), /核心检查失败/);
          assert.doesNotMatch(renderUpdateSection(), /secret|private/);
          const denied = {...resource,ok:false,has_update:false,reason:'requires_cdk',source:'MirrorChyan'};
          applyVersionInfo({...snapshot,update:{core,resource:denied}});
          assert.match(row('candidate'), /候选 v6\.23\.5/);
          assert.match(row('resource'), /检查失败.*Mirror酱.*CDK/);
          assert.doesNotMatch(row('resource'), /最新|未发现/);
          for (const bad of [{ok:'true'}, {current:''}, {latest:'2026-02-30 12:00:00'}, {latest:'private'},
               {current:'2025-12-01 12:00:00'}, {ok:false,message:'资源已是最新',reason:'no_update'}]) {
            applyVersionInfo({...snapshot,update:{resource:{...resource,...bad}}});
            assert.doesNotMatch(row('resource'), /最新|未发现|新资源|private/);
          }
          applyVersionInfo({...snapshot,update:{resource:{...resource,ok:undefined,has_update:false,latest:resource.current}}});
          assert.match(row('resource'), /未发现资源更新/);
          assert.equal(calls.length,2);
        """)

    def test_failed_check_and_update_actions_never_echo_transport_errors(self):
        self.run_js(r"""
          applyVersionInfo(snapshot);
          const bad = () => Promise.reject(Object.assign(new Error('secret-path'),{status:502}));
          replies.push(bad()); await checkUpdateNow();
          assert.match(updateStatusText(), /检查失败.*HTTP 502/);
          assert.doesNotMatch(renderUpdateSection(), /secret|候选 v6\.23\.5|未发现更新/);
          replies.push({accepted:true,state:'running'},{...snapshot,update:{core_action:{state:'completed',ok:false,
            message:'核心更新失败（HTTPError）',stage:'download',http_status:403,reason:'http',attempts:2}}});
          await updateCoreNow();
          assert.match(row('action'), /失败.*网络.*下载.*HTTP 403.*尝试 2 次/);
          assert.doesNotMatch(renderUpdateSection(), /HTTPError|secret/);
          assert.equal(SETTINGS_STATE.updateStatusLevel,'err');
          replies.push({state:'failed',message:'拒绝 https://private.invalid/?cdk=secret',reason:'permission'});
          await updateResourceNow();
          assert.match(row('resource-action'), /权限不足/);
          assert.doesNotMatch(renderUpdateSection(), /private|secret/);
          for (const operation of [updateResourceNow,updateCoreNow,saveUpdateConfig]) {
            replies.push(bad()); await operation();
            assert.equal(SETTINGS_STATE.updateStatusLevel,'err');
            assert.doesNotMatch(updateStatusText(), /secret/);
          }
          assert.equal(calls.length,7);
        """)

    def test_superseded_background_polls_stop_and_do_not_replay(self):
        self.run_js(r"""
          const job = {job_id:'original',state:'running',ok:true};
          let finish;
          for (const kind of ['core','resource']) {
            replies.push(new Promise(resolve => finish=resolve));
            const poll = kind==='core' ? waitForCoreUpdate('v6.23.3') : followResourceUpdate(job);
            await new Promise(resolve => setImmediate(resolve));
            replies.push({...snapshot,core_version:'v6.25.0'}); await loadVersionInfo();
            finish(kind==='core' ? snapshot : {resource_action:{...job,state:'completed',message:'old job'}});
            if (kind==='core') await assert.rejects(poll,/已变化/); else await poll;
            assert.equal(SETTINGS_STATE.coreVersion,'v6.25.0');
            assert.doesNotMatch(updateStatusText(), /old job/);
          }
          assert.equal(calls.length,4); assert.ok(calls.every(([,method])=>method==='GET'));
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
