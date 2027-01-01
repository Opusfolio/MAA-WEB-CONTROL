"""Real settings scripts and API transport, with an offline DOM, fetch and clock."""

import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SETTINGS = ROOT / "web/views/settings"
HARNESS = r"""
const assert = require('node:assert/strict');
const state = {currentView:'settings', runnerStartToken:'must-not-leak'};
const window = {}, calls = [], replies = [], unexpected = [], confirmations = [];
const refuse = () => { throw Error('profile, core settings or browser storage touched'); };
const MaaStorage = {readObject:()=>null, pick:refuse, writeObject:refuse};
const appUrl = String, syncSettingsConfigs = () => {}, syncSettingsFromProfile = () => {};
const requestAnimationFrame = () => {}, saveSettingsProfile = refuse;
const escapeHtml = value => String(value).replaceAll('&','&amp;').replaceAll('<','&lt;')
  .replaceAll('>','&gt;').replaceAll('"','&quot;');
let approve = false, visible = true, locked = false;
const isProfileEditingLocked = () => locked;
window.confirm = text => { confirmations.push(text); return approve; };
const timers = new Map();
const setTimeout = (fn, delay) => { timers.set(fn,delay); return fn; };
const clearTimeout = fn => timers.delete(fn);
const tick = delay => {
  const entry = [...timers.entries()].find(([,ms]) => ms === delay);
  assert.ok(entry, 'timer missing: '+delay); timers.delete(entry[0]); return entry[0]();
};
const flush = () => new Promise(resolve=>setImmediate(resolve));
const error = status => Object.assign(new Error('private server response'), {status});
const fetch = async (path, options) => {
  calls.push({path,...options});
  if (!replies.length) { unexpected.push(path); throw error(0); }
  const reply = await replies.shift();
  if (reply instanceof Error && !reply.status) throw reply;
  return {ok:!(reply instanceof Error), status:reply.status || 200,
    json:async()=>reply, text:async()=>reply.message};
};
const nodes = new Map();
function control(selector, dataset={}, match=selector) {
  const node = {dataset, isConnected:true, disabled:false, matches:s=>s===match,
    closest:s=>s===match ? node : null};
  nodes.set(selector,node); return node;
}
const availability = control('[data-web-availability]');
const output = control('[data-web-result]'), statusLine = control('[data-web-status]');
const historyPanel = control('[data-update-history-panel]'), exportsSeen = [];
const saveSupportBlob = (blob,name) => exportsSeen.push({blob,name});
const historyClick = (key, preview=true) => {
  const target = control(`[data-update-history="${key}"]`, {updateHistory:key}, '[data-update-history]');
  target.closest = s => s==='[data-update-history]' || (preview && s==='details[open]') ? target : null;
  return onSettingsClick({target});
};
const channel = control('[data-web-channel]'), check = control('[data-web-check]');
const sourceHint = control('[data-web-source-hint]');
control('[data-web-options]');
const actions = {}, flags = {};
for(const key of ['refresh','save','install']) actions[key] = control(`[data-web-action="${key}"]`, {webAction:key}, '[data-web-action]');
for(const key of ['startup','scheduled','auto_install']) flags[key] = control(`[data-web-option="${key}"]`, {webOption:key}, '[data-web-option]');
const body = {hidden:false}, head = {setAttribute(){},querySelector:()=>null};
const fold = {querySelector:s=>s==='.settingsFoldHead' ? head : body};
const root = {querySelector:s=>s==='[data-settings-section="update"]' ? fold : null,
  querySelectorAll:()=>[], classList:{toggle(){}}};
const $ = id=>id==='settingsViewRoot' ? root : null;
const document = {querySelector:s=>s.startsWith('#view-settings.active ')
  ? (visible && !body.hidden ? output : null) : nodes.get(s)};
const click = key => onSettingsClick({target:key==='check' ? check : actions[key]});
const change = target => { onSettingsInput({target}); onSettingsChange({target}); };
const toggle = (key, checked=true) => change(Object.assign(flags[key], {checked}));
const select = value => change(Object.assign(channel, {value}));
const paths = () => calls.map(c=>c.method+' '+c.path);
const digest = 'b'.repeat(64);
const stable = {tag:'v1.0.1', comparison:'newer', notes:'<img src="secret"> [link](https://bad.invalid)',
  published_at:'2026-12-26T02:00:00Z', truncated:false, asset:{id:17, size:4096, sha256:digest}};
const preview = {...stable, tag:'v1.0.2-rc.2', asset:{id:18, size:8192, sha256:'c'.repeat(64)}};
const feed = {current:'1.0.0', build:'release', checked_at:'2026-12-27T06:12:00+00:00', stable, preview};
const config = {startup:false, scheduled:false, channel:'stable', auto_install:false};
const local = {current:feed.current, instance:'test', revision:'a'.repeat(32), managed:true,
  config, allow_preview:true, can_configure:true, reason:'', snapshot:feed, checking:false,
  phase:'idle', message:'', can_install:true, checked_reason:''};
const load = async (data=local) => { replies.push(data); await ensureWebUpdateState(); };
"""


@unittest.skipUnless(shutil.which("node"), "node is not available")
class WebSelfUpdateUI(unittest.TestCase):
    def node(self, body):
        scripts = ("../../core/api.js", "helpers.js", "state.js", "events.js", "webReleases.js",
                   "sections/update.js", "updateHistory.js", "search.js", "index.js")
        source = "\n".join((SETTINGS / path).read_text(encoding="utf-8") for path in scripts)
        before = """
        window.renderUpdateSection = renderUpdateSection;
        SETTINGS_STATE.webVersion = local.current;
        SETTINGS_STATE.mirrorChyanCdk = 'core-secret';
        SETTINGS_STATE.proxyAddress = 'private-proxy';
        const initialCore = JSON.stringify(updateConfigPayload());
        (async()=>{
        """
        after = """
          assert.deepEqual(unexpected, []);
          assert.equal(replies.length, 0);
          assert.equal(timers.size, 0);
          assert.equal(JSON.stringify(updateConfigPayload()), initialCore);
          for (const call of calls) {
            assert.equal(call.cache, 'no-store'); assert.equal(call.redirect, 'error');
            assert.deepEqual(call.headers, {'Content-Type':'application/json'});
            assert.doesNotMatch(JSON.stringify(call), /must-not-leak|core-secret|private-proxy/);
            if(call.method==='GET') {
              assert.ok(['/api/update/web/state','/api/update/history'].includes(call.path)); assert.equal(call.body, undefined);
            }
          }
        })().then(()=>console.log('ok'));
        """
        result = subprocess.run(["node", "-"], cwd=ROOT, capture_output=True, encoding="utf-8", timeout=10,
                                input=HARNESS + source + before + body + after)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "ok", result.stderr)

    def test_open_visible_section_only_reads_local_state_once_and_escapes_it(self):
        self.node(r"""
          state.currentView = 'basement'; renderSettingsView();
          state.currentView = 'settings'; visible = false; renderSettingsView();
          visible = true; setSettingsFoldExpanded('update',false); renderSettingsView();
          assert.deepEqual(calls, []);
          let finish; replies.push(new Promise(resolve=>finish=resolve));
          setSettingsFoldExpanded('update',true); renderSettingsView(); await ensureWebUpdateState();
          assert.deepEqual(paths(), ['GET /api/update/web/state']);
          assert.ok(check.disabled && actions.install.disabled);
          finish({...local,message:'<svg onload="bad">',checked_reason:'<script>bad</script>'}); await flush();
          renderSettingsView(); assert.equal(calls.length,1); assert.deepEqual(confirmations, []);
          assert.match(root.innerHTML, /1\.0\.0 → v1\.0\.1/);
          assert.match(root.innerHTML, /最近成功检查.*有更高版本/s);
          assert.match(root.innerHTML, /北京时间 04:00、22:00/);
          assert.match(root.innerHTML, /&lt;svg.*&lt;script.*&lt;img/s);
          assert.doesNotMatch(root.innerHTML, /<svg onload|<img src="secret"|<script>|href="https:\/\/bad/);
          assert.ok(root.innerHTML.includes(digest)); assert.equal(channel.value,'stable');
          assert.doesNotMatch(webUpdateOptions(), /checked/);
          assert.equal(actions.install.disabled,false);
          locked = true; syncSettingsEditingLock(); assert.ok(actions.install.disabled && flags.scheduled.disabled);
          locked = false; syncSettingsEditingLock(); assert.equal(actions.install.disabled,false);
        """)

    def test_automatic_source_and_three_live_meters_share_one_grid(self):
        self.node(r"""
          await load({...local, automatic_source:true});
          renderSettingsView();
          assert.equal((root.innerHTML.match(/settingsSplit settingsUpdateGrid/g)||[]).length,1);
          assert.doesNotMatch(root.innerHTML,/data-web-source[ >]/);
          assert.match(sourceHint.textContent,/CNB.*GitHub/);
          assert.match(root.innerHTML,/Web 版本[\s\S]*核心版本[\s\S]*资源版本[\s\S]*构建日期[\s\S]*资源日期/);
          assert.equal((root.innerHTML.match(/data-update-progress=/g)||[]).length,3);
          assert.equal(actions.install.disabled,false);
          await click('install'); assert.match(confirmations.at(-1),/CNB.*GitHub/);
          assert.equal(calls.length,1);
          assert.equal(reviewedWebUpdateState({...local,config:{...config,source:'bad'}}),null);
        """)

    def test_always_shows_three_actions_when_current_or_install_not_permitted(self):
        self.node(r"""
          const same = {...stable, tag:'v1.0.0', comparison:'same'};
          await load({...local, can_install:false,snapshot:{...feed,stable:same}});
          renderSettingsView();
          assert.match(root.innerHTML,/class="updateActions"[^]*?>Web 更新<[^]*?>核心更新<[^]*?>资源更新</);
          assert.equal((root.innerHTML.match(/data-web-action="install"/g)||[]).length,1);
          assert.equal(availability.textContent,'Web 已是最新版');
          assert.ok(actions.install.disabled);
          await click('install');
          assert.equal(calls.length,1);
          assert.deepEqual(confirmations,[]);
          assert.match(root.innerHTML,/自动加速（GitHub）/);
          assert.match(root.innerHTML,/GH-Proxy/);
        """)

    def test_meters_show_only_measured_download_percentage_and_safe_fields(self):
        self.node(r"""
          const progress = {stage:'download',source:'Github',total:4096,downloaded:1024,speed:1024,elapsed:72};
          await load({...local, phase:'downloading',progress});
          assert.match(updateProgressContent('web'), /Web · 下载.*25%[\s\S]*value="25"[\s\S]*GitHub.*1.0 KiB.*4.0 KiB.*1.0 KiB.s.*1:12/);
          clearWebReleases();
          assert.equal(updateProgressContent('web'),'');
          SETTINGS_STATE.updateBusy='resource';
          SETTINGS_STATE.updateState={resource_action:{state:'running',progress:{...progress,total:null,source:'<img>'}}};
          assert.match(updateProgressContent('resource'),/资源 · 下载[\s\S]*1.0 KiB/);
          assert.doesNotMatch(updateProgressContent('resource'),/value=|%|<img>/);
          SETTINGS_STATE.updateState.resource_action.progress={...progress,source:'GHProxy',attempt:2};
          assert.match(updateProgressContent('resource'),/GH-Proxy · 第 2 次/);
          SETTINGS_STATE.updateBusy='core';
          SETTINGS_STATE.updateState={core_action:{state:'running',progress:{...progress,stage:'verify'}}};
          assert.match(updateProgressContent('core'),/核心 · 校验/);
          assert.doesNotMatch(updateProgressContent('core'),/value=|%|KiB/);
          assert.equal(updateProgressContent('resource'),'');
        """)

    def test_only_explicit_confirmed_save_sends_the_four_web_fields(self):
        self.node(r"""
          await load({...local,config:{...config, unknown:'never echo this'}});
          select('preview'); toggle('auto_install');
          assert.match(statusLine.innerHTML,/需开启/); assert.ok(actions.save.disabled);
          toggle('startup'); toggle('scheduled'); renderSettingsView();
          assert.match(root.innerHTML,/data-web-option="scheduled" checked/);
          assert.match(output.innerHTML,/v1\.0\.2-rc\.2/); assert.ok(actions.install.disabled);
          await click('save'); await click('refresh'); assert.equal(calls.length,1);
          assert.match(confirmations[0],/Beta.*04:00.*22:00.*api\.github\.com.*SHA256/s);
          approve = true;
          const next = {startup:true,scheduled:true,auto_install:true,channel:'preview'};
          replies.push({...local,config:next,revision:'2'.repeat(32)});
          const save = click('save'); await click('save'); await save;
          assert.deepEqual(paths(), ['GET /api/update/web/state','PUT /api/update/web/config']);
          assert.deepEqual(JSON.parse(calls[1].body), {config:next,revision:local.revision,confirm:'web-settings'});
          assert.match(statusLine.innerHTML,/已保存/);
          assert.ok(actions.save.disabled && !actions.install.disabled);
          assert.equal(webUpdate.local.revision,'2'.repeat(32));
        """)

    def test_backup_versions_label_the_source_and_never_offer_installation(self):
        self.node(r"""
          const hint = ({tag,comparison}) => ({tag,comparison});
          const snapshot = {...feed, fallback:'CNB', stable:hint(stable), preview:hint(preview)};
          await load({...local,snapshot});
          assert.match(output.innerHTML,/CNB 标签 v1\.0\.1.*仅供参考/s);
          assert.match(webAvailability(),/备用检查.*v1\.0\.1/);
          assert.doesNotMatch(output.innerHTML,/更新说明|SHA256|最新版/);
          assert.ok(actions.install.disabled);
          assert.equal(reviewedWebReleases({...snapshot, stable},feed.current),null);
          assert.equal(reviewedWebReleases({...snapshot, fallback:'other'},feed.current),null);
          approve = true;
          replies.push({...local,snapshot:{...snapshot,fallback:'GHProxy'}});
          await click('refresh'); select('preview');
          assert.match(output.innerHTML,/GH-Proxy 发行列表 v1\.0\.2-rc\.2/);
          assert.ok(actions.install.disabled);
          const core = {current:'v6.23.4',latest:'v6.23.5',source:'MaaApi2',has_update:true};
          assert.match(coreCandidateText(core,core.current),/v6\.23\.5.*MAA 备用接口/);
          const manifest = {...core, source:'GithubManifest', package_available:false};
          assert.match(coreCandidateText(manifest,core.current),/v6\.23\.5.*暂无.*Linux 安装包.*GitHub 官方清单/);
          assert.match(coreCandidateText({...manifest,package_available:true},core.current),/候选.*GitHub 官方清单/);
          assert.doesNotMatch(coreCandidateText({...manifest,has_update:false},core.current),/暂无/);
          const stamp = '2026-12-28 01:02:03.000';
          const resource = {current:stamp,latest:stamp,source:'CNB',has_update:false};
          assert.match(resourceCandidateText(resource),/CNB 备用版本 2026-12-28.*镜像可能延迟/);
        """)

    def test_update_supplements_only_show_public_source_labels(self):
        self.node(r"""
          assert.equal(resourceMetadataDetails({}), "");
          const markup = resourceMetadataDetails({
            stage_activity:{ok:true,source:"MaaApi2"},
            incremental_tasks:{ok:false,source:"private-host",message:"private-message"}
          });
          assert.match(markup,/活动关卡表.*同步成功.*MAA 备用接口.*任务增量.*同步失败/);
          assert.doesNotMatch(markup,/private/);
          assert.doesNotMatch(resourceMetadataDetails({stage_activity:{ok:true,source:"<private>"}}),/private/);
        """)

    def test_host_github_access_only_displays_known_server_states(self):
        self.node(r"""
          assert.equal(githubAccessText(undefined), "");
          assert.equal(githubAccessText("<private>"), "");
          for (const [status, text] of Object.entries({configured:"尚未验证",accepted:"上次",rejected:"更换令牌",
                                                       limited:"稍后再试",unavailable:"文件不可用"})) {
            applyUpdateResult("check", {github_access:status});
            assert.ok(githubAccessText(SETTINGS_STATE.updateState.github_access).includes(text));
            assert.equal(updateConfigPayload().github_access, undefined);
          }
          applyUpdateResult("check", {});
          assert.equal(githubAccessText(SETTINGS_STATE.updateState.github_access), "");
        """)

    def test_manual_check_preserves_draft_but_requires_fresh_authority_to_install(self):
        self.node(r"""
          await load({...local,snapshot:null,can_install:false});
          toggle('startup'); await click('check'); assert.equal(calls.length,1);
          approve = true;
          replies.push(feed,{...local,snapshot:null}); await click('check');
          assert.deepEqual(JSON.parse(calls[1].body), {confirm:'github-releases'});
          assert.match(output.innerHTML,/v1\.0\.1/); assert.equal(webUpdate.draft.startup,true);
          toggle('startup',false); assert.ok(actions.install.disabled);
          replies.push(feed,{...local,revision:'5'.repeat(32)}); await click('check');
          assert.equal(actions.install.disabled,false);
          assert.deepEqual(paths(),['GET /api/update/web/state','POST /api/update/web/check','GET /api/update/web/state',
            'POST /api/update/web/check','GET /api/update/web/state']);
          assert.equal(webUpdate.local.revision,'5'.repeat(32));
        """)

    def test_failed_manual_check_or_changed_confirmation_cannot_use_previous_revision(self):
        self.node(r"""
          await load({...local,checked_reason:'scheduled'});
          assert.match(statusLine.innerHTML,/定时检查/);
          window.confirm = () => { select('preview'); return true; };
          await click('install'); assert.equal(calls.length,1);
          window.confirm = () => { toggle('startup'); return true; };
          await click('save'); assert.equal(calls.length,1);
          window.confirm = () => true;
          replies.push(error(429)); await click('check');
          assert.doesNotMatch(output.innerHTML,/更新说明|<a |private/);
          assert.match(statusLine.innerHTML,/刷新本地状态/);
          assert.ok(actions.save.disabled && actions.install.disabled);
          replies.push({...local,revision:'2'.repeat(32)}); await click('refresh');
          assert.deepEqual(paths(),['GET /api/update/web/state','POST /api/update/web/check','GET /api/update/web/state']);
          assert.equal(actions.install.disabled,false);
        """)

    def test_legacy_or_denied_api_keeps_manual_check_without_retries(self):
        self.node(r"""
          for(const status of [403,404,405,503]) {
            clearWebReleases(); await load(error(status)); renderSettingsView(); await ensureWebUpdateState();
            assert.match(statusLine.innerHTML,/无权|不支持|无法读取/); assert.doesNotMatch(statusLine.innerHTML,/private/);
            assert.equal(webUpdateOptions(),''); assert.equal(check.disabled,false);
            approve = true; replies.push(feed); await click('check'); select('preview');
            assert.match(output.innerHTML,/更新说明/); assert.ok(actions.install.disabled);
            assert.deepEqual(paths().slice(-2),['GET /api/update/web/state','POST /api/update/web/check']);
          }
          assert.equal(calls.length,8);
        """)

    def test_server_policies_invalid_assets_and_wrong_versions_fail_closed(self):
        self.node(r"""
          approve = true;
          const badAssets = [null,{size:0},{size:24*1024*1024+1},{id:1.1},{id:'1'},
            {sha256:'f'.repeat(63)},{sha256:'<img src=x>'},{sha256:'G'.repeat(64)}];
          const patches = [{managed:false},{can_install:false},{can_configure:false},{revision:'old'},
            {current:'1.1.0'}, {phase:'unexpected'}, {checking:'true'}, {config:{...config,auto_install:1}},
            {allow_preview:false,config:{...config,channel:'preview'}},
            {snapshot:{...feed,stable:{...stable,comparison:'same'}}},
            ...badAssets.map(fields=>({snapshot:{...feed,stable:{...stable,asset:fields && {...stable.asset,...fields}}}}))];
          for (const patch of patches) {
            clearWebReleases(); await load({...local,...patch});
            assert.ok(actions.install.disabled,JSON.stringify(patch));
            actions.install.disabled = false; await click('install');
            assert.doesNotMatch(output.innerHTML,/<img/);
          }
          clearWebReleases(); await load({...local,allow_preview:false,managed:false,instance:'standalone'});
          select('preview'); assert.ok(flags.auto_install.disabled && actions.save.disabled);
          assert.match(statusLine.innerHTML,/不允许保存预发布/);
          select('stable'); toggle('scheduled'); assert.equal(actions.save.disabled,false);
          assert.ok(calls.every(c=>c.method==='GET')); assert.deepEqual(confirmations,[]);
        """)

    def test_install_confirmation_poll_disconnect_and_read_only_reconnect(self):
        self.node(r"""
          await load(); await click('install'); assert.equal(calls.length,1);
          assert.match(confirmations[0], /1\.0\.0 → v1\.0\.1.*SHA256.*下载.*校验.*备份.*重启/s);
          assert.ok(confirmations[0].includes(digest));
          approve = true; replies.push({...local,phase:'downloading',can_install:false});
          const submit = click('install'); await click('install'); await submit;
          assert.deepEqual(JSON.parse(calls[1].body), {revision:local.revision,tag:stable.tag,sha256:digest,confirm:'install-web'});
          assert.ok(check.disabled && actions.install.disabled && flags.startup.disabled);
          assert.match(statusLine.innerHTML,/下载并校验/);
          replies.push({...local,phase:'restarting'}); await tick(3000);
          assert.match(statusLine.innerHTML,/正在重启/); await click('install'); await click('check');
          state.eventsDisconnected = true; clearWebReleases(); await ensureWebUpdateState();
          assert.match(statusLine.innerHTML,/连接已断开.*不会重发/);
          assert.equal(timers.size,0); assert.doesNotMatch(output.innerHTML,/v1\.0\.1/);
          state.eventsDisconnected = false;
          await load({...local,current:'1.0.1',phase:'updated',snapshot:null,can_install:false});
          assert.match(statusLine.innerHTML,/已更新.*1\.0\.1.*刷新/);
          assert.deepEqual(paths(),['GET /api/update/web/state','POST /api/update/web/install','GET /api/update/web/state','GET /api/update/web/state']);
        """)

    def test_conflicts_and_lost_replies_require_a_new_read_not_replay(self):
        self.node(r"""
          approve = true; await load(); toggle('scheduled'); replies.push(error(409)); await click('save');
          assert.match(statusLine.innerHTML,/状态已变化.*未自动重发/);
          assert.equal(webUpdate.local,null); await click('save'); renderSettingsView();
          assert.equal(calls.length,2); replies.push(local); await click('refresh');
          replies.push(error(0)); await click('install'); renderSettingsView(); await click('install');
          assert.match(statusLine.innerHTML,/结果未确认.*未自动重发/); assert.doesNotMatch(statusLine.innerHTML,/private/);
          replies.push({...local,phase:'rolled_back',can_install:false}); await click('refresh');
          assert.match(statusLine.innerHTML,/已回滚/);
          assert.deepEqual(paths(),['GET /api/update/web/state','PUT /api/update/web/config','GET /api/update/web/state',
            'POST /api/update/web/install','GET /api/update/web/state']);
        """)

    def test_collapse_timeout_and_late_write_cannot_repopulate_new_state(self):
        self.node(r"""
          let finish;
          const read = load(new Promise(resolve=>finish=resolve)); setSettingsFoldExpanded('update',false);
          assert.ok(calls[0].signal.aborted); finish(local); await read; assert.equal(webUpdate.local,null);
          replies.push({...local,checking:true}); setSettingsFoldExpanded('update',true); await flush();
          assert.ok(check.disabled); setSettingsFoldExpanded('update',false); assert.equal(timers.size,0);
          replies.push(local); setSettingsFoldExpanded('update',true); await flush();
          approve = true; replies.push(new Promise(resolve=>finish=resolve)); const write = click('install');
          tick(18000); assert.ok(calls.at(-1).signal.aborted); assert.match(output.innerHTML,/未自动重发/);
          replies.push({...local,phase:'failed',snapshot:null,can_install:false}); await click('refresh');
          finish({...local,phase:'downloading'}); await write;
          assert.match(statusLine.innerHTML,/更新失败/); assert.equal(webReleases.snapshot,null);
          assert.equal(calls.filter(c=>c.method==='POST').length,1);
        """)

    def test_check_permission_is_independent_of_save_and_install(self):
        self.node(r"""
          const standalone = {...local,managed:false,instance:'standalone',can_check:true,can_configure:false,can_install:false,
            reason:'请启用访问令牌。',snapshot:null};
          await load(standalone);
          assert.match(statusLine.innerHTML,/独立实例.*可手动检查版本.*不能保存.*访问令牌.*手动维护/s);
          assert.match(statusLine.innerHTML,/https:\/\/github\.com\/Opusfolio\/MAA-WEB-CONTROL\/releases"/);
          assert.equal(check.disabled,false); await click('check');
          assert.equal(calls.length,1); assert.equal(confirmations.length,1);
          approve=true; replies.push(feed,{...standalone,snapshot:feed}); await click('check');
          assert.match(output.innerHTML,/有更高版本/);
          assert.ok(actions.install.disabled && actions.save.disabled && flags.startup.disabled);
          actions.install.disabled=false; await click('install');
          assert.deepEqual(paths(),['GET /api/update/web/state','POST /api/update/web/check','GET /api/update/web/state']);
          for (const can_check of [false,'true',1,null]) {
            replies.push({...standalone,can_check}); await click('refresh'); assert.ok(check.disabled);
            assert.match(statusLine.innerHTML,/不允许手动检查/);
            check.disabled=false; await click('check');
          }
          assert.equal(confirmations.length,2); assert.equal(calls.length,7);
        """)

    def test_proxy_address_and_cdk_are_not_in_browser_storage_or_history(self):
        self.node(r"""
          let saved={proxyAddress:'private-proxy',mirrorChyanCdk:'core-secret',proxyType:'http',selected:2};
          MaaStorage.readObject=()=>({...saved});
          MaaStorage.writeObject=(_,value)=>{saved=value;};
          MaaStorage.pick=(obj,keys)=>Object.fromEntries(keys.map(k=>[k,obj[k]]));
          assert.deepEqual(readSettingsStorage(), {proxyType:'http',selected:2});
          assert.deepEqual(saved,{proxyType:'http',selected:2});
          persistSettingsState();
          assert.doesNotMatch(JSON.stringify(saved),/proxyAddress|mirrorChyanCdk|private-proxy|core-secret/);
          assert.equal(updateConfigPayload().proxy,'private-proxy');
          assert.equal(updateConfigPayload().mirror_chyan_cdk,'core-secret');
          assert.deepEqual(calls,[]);
        """)

    def test_preflight_preserves_neutral_checks_and_denials_block_install(self):
        self.node(r"""
          approve=true;
          const checks = [{label:'目录绑定与权限',ok:true,message:'目录可用。'},
            {label:'维护窗口',ok:null,message:'未接入调度。'}];
          const preflight = {allowed:true,checks,budget_minutes:10,next_dispatch:null};
          await load({...local,preflight});
          assert.match(statusLine.innerHTML,/安装预检：通过.*10 分钟.*目录绑定与权限.*不适用/s);
          assert.equal(actions.install.disabled,false);
          const blocked = {...preflight,allowed:false,next_dispatch:'2026-12-29 23:10',
            checks:[...checks,{label:'任务冲突',ok:false,message:'请稍后再试。'}]};
          replies.push({...local,preflight:blocked});await click('refresh');
          assert.match(statusLine.innerHTML,/未通过.*任务冲突.*请稍后再试.*23:10.*主机时间/s);
          for(const patch of [{...blocked,allowed:true},{...preflight,allowed:false},{...preflight,allowed:'false'},
              {...preflight,next_dispatch:'<script>private'}, {...preflight,checks:[{label:'私密',ok:true,message:'https://private'}]}]) {
            replies.push({...local,preflight:patch});await click('refresh');assert.ok(actions.install.disabled);
            actions.install.disabled=false; await click('install');
            assert.doesNotMatch(statusLine.innerHTML,/private|<script>/);
          }
          assert.ok(calls.every(call=>call.method==='GET'));assert.deepEqual(confirmations,[]);
        """)

    def test_long_download_has_time_to_finish_and_retry_requires_new_confirmation(self):
        self.node(r"""
          await load({...local,phase:'downloading',can_install:false});
          assert.match(statusLine.innerHTML,/下载最多等待 20 分钟/);
          for(let i=0;i<200;i++) {
            replies.push({...local,phase:'downloading',can_install:false}); await tick(3000);
          }
          replies.push({...local,phase:'failed',message:'下载超时，未切换程序。'});await tick(3000);
          assert.equal(timers.size,0); assert.ok(calls.every(c=>c.method==='GET'));
          assert.match(statusLine.innerHTML,/更新失败.*下载超时.*手动重试/s);
          assert.match(availability.textContent,/可重试 Web 更新/);
          await click('install'); assert.equal(calls.length,202);
          approve=true; replies.push({...local,phase:'downloading',can_install:false}); await click('install');
          assert.equal(calls.filter(call=>call.method==='POST').length,1);assert.equal(confirmations.length,2);
          clearWebReleases();
        """)

    def test_stale_web_poll_and_state_timeout_do_not_restore_check_authority(self):
        self.node(r"""
          await load({...local,phase:'downloading',can_install:false});
          const oldPoll = webUpdate.poll;
          clearWebReleases(); await load({...local,can_check:false});
          await oldPoll(); assert.equal(calls.length,2);
          let finish; replies.push(new Promise(resolve=>finish=resolve));
          const refresh=click('refresh'); tick(18000);
          finish({...local,can_check:true}); await refresh;
          assert.ok(check.disabled);check.disabled=false;approve=true;await click('check');
          assert.deepEqual(confirmations,[]);assert.equal(calls.length,3);
          replies.push({...local,can_check:true});await click('refresh');assert.equal(check.disabled,false);
          assert.ok(calls.every(c=>c.method==='GET'));
        """)

    def test_history_is_lazy_and_exports_only_the_reviewed_projection(self):
        self.node(r"""
          await load();renderSettingsView();assert.equal(calls.length,1);
          const item = {component:'core',action:'install',status:'failed',trigger:'scheduled',started_at:'2026-12-24T00:30:20Z',
            finished_at:'2026-12-24T00:31:00+00:00',current:'v6.23.4',target:'v6.23.5-beta.1+build.1',stage:'download',
            reason:'http',http_status:403,attempts:2,token:'private',message:'<img src=x>',url:'https://private'};
          const entries = [item,{component:'resource',status:'ok',action:'check',current:'2026-12-12 13:14:15.111'},
            {component:'web',action:'install',trigger:'__proto__',status:'pending_restart',current:'v1.2.3',target:'v1.2.4-rc.1'},
            {...item,stage:'private',reason:'private',http_status:'403',attempts:100,current:'v1.2.3-private',target:'v1.2.3+private',
             started_at:'2026-02-30T00:00:00Z',finished_at:'private',status:'interrupted'},
            {...item,status:'toString'}, {...item,component:'constructor'}, {...item,action:'private'},null];
          replies.push({available:true,entries,secret:'private'});await historyClick('read');
          assert.deepEqual(paths(),['GET /api/update/web/state','GET /api/update/history']);
          const html=historyPanel.innerHTML;
          assert.match(html,/最近成功：资源检查.*最近失败：核心安装.*HTTP 403.*尝试 2 次.*待重启核对.*已中断/s);
          assert.doesNotMatch(html,/private|secret|__proto__|constructor|<img|2026-02-30|must-not-leak/);
          await historyClick('export',false); assert.equal(exportsSeen.length,0);
          await historyClick('export'); assert.equal(exportsSeen.length,1);
          const text = await exportsSeen[0].blob.text();
          assert.ok(html.includes(escapeHtml(text)));
          const rows=JSON.parse(text).entries;
          assert.equal(rows.length,4); assert.equal(rows[0].target,'v6.23.5-beta.1+build.1');
          assert.equal(rows[1].current,'2026-12-12 13:14:15.111'); assert.equal(rows[2].target,'v1.2.4-rc.1');
          assert.equal(rows[3].http_status,null); assert.equal(rows[3].attempts,null);
          assert.doesNotMatch(text,/url|message|private|token|secret|__proto__|<img|2026-02-30/);
          renderSettingsView();assert.equal(calls.length,2);await historyClick('close');
          await historyClick('export'); assert.equal(exportsSeen.length,1);
          assert.doesNotMatch(historyPanel.innerHTML,/HTTP 403/);
        """)

    def test_history_late_reads_and_errors_do_not_repopulate_or_poll(self):
        self.node(r"""
          await load();
          const entry = {component:'web',action:'download',status:'ok',target:'v1.2.3'};
          let finish;
          replies.push(new Promise(resolve=>finish=resolve));
          const read=historyClick('read'); await historyClick('read');assert.equal(calls.length,2);
          setSettingsFoldExpanded('update',false); assert.ok(calls[1].signal.aborted);
          replies.push(local); setSettingsFoldExpanded('update',true);await flush();
          replies.push({available:true,entries:[]});await historyClick('read');
          finish({available:true,entries:[entry]});await read;
          assert.match(historyPanel.innerHTML,/暂无更新记录/);
          for(const data of [{available:false,entries:[entry]}, {available:true,entries:Array(61).fill(entry)},error(503)]) {
            replies.push(data); await historyClick('read');
            assert.match(historyPanel.innerHTML,/不可用|无法读取/);
            assert.doesNotMatch(historyPanel.innerHTML,/v1\.2\.3|private|导出这份/);
          }
          replies.push(new Promise(resolve=>finish=resolve));const slow=historyClick('read');
          tick(18000); assert.ok(calls.at(-1).signal.aborted);
          finish({available:true,entries:[entry]}); await slow;
          assert.match(historyPanel.innerHTML,/超时/);assert.doesNotMatch(historyPanel.innerHTML,/v1\.2\.3/);
          assert.ok(calls.every(c=>c.method==='GET'));assert.equal(exportsSeen.length,0);
        """)
