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
const output = control('[data-web-result]'), statusLine = control('[data-web-status]');
const channel = control('[data-web-channel]'), check = control('[data-web-check]');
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
                   "sections/update.js", "search.js", "index.js")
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
            if(call.method==='GET') { assert.equal(call.path, '/api/update/web/state'); assert.equal(call.body, undefined); }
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
