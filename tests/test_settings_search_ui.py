"""Isolated settings search tests: classic scripts, synthetic state and DOM only."""
import subprocess
import unittest
from pathlib import Path


SETTINGS = Path(__file__).resolve().parents[1] / 'web' / 'views' / 'settings'
BOOT = r'''
const vm = require('node:vm');
const fs = require('node:fs');
const context = vm.createContext({assert: require('node:assert/strict')});
function run(code) { return vm.runInContext(code, context); }
function load(name) { run(fs.readFileSync(name + '.js', 'utf8')); }
run(`
  const window = globalThis;
  const state = {currentView:'settings', profiles:[]};
  const localStorage = {getItem: () => null};
  const escapeHtml = String, appUrl = String;
  const profileSession = {labelDraft:'private-draft', conflict:true};
  const schedulerBindings = [], schedulerLegacy = true, schedulerValidationMessage = '';
  const schedulerHistory = [], schedulerHistoryError = '';
  const schedulerEditingBlocked = () => false, timerWeekdays = t => t.weekdays;
`);
load('../../core/storage'); load('state'); load('helpers'); load('search');
'''

DOM = r'''
class Node {
  constructor() {
    this.children = []; this.events = {}; this.parts = {}; this.value = ''; this.isConnected = true;
  }
  addEventListener(type, fn) { this.events[type] = fn; }
  emit(type, props = {}) {
    this.events[type]({target:this, preventDefault(){}, stopPropagation(){}, ...props});
  }
  setAttribute(k,v) { this[k] = v; }
  removeAttribute(k) { delete this[k]; }
  querySelector(key) { return this.parts[key]; }
  append(node) { this.children.push(node); }
  replaceChildren() { this.children = []; }
  focus() { document.activeElement = this; }
  scrollIntoView(opts) { this.scrolled = opts.block; }
  matches(selector) { assert.equal(selector, ':disabled'); return this.disabled; }
  getClientRects() { return this.hidden ? [] : [{}]; }
  showModal() { this.open = true; }
  close() { this.open = false; }
  remove() { this.isConnected = false; }
  set innerHTML(template) {
    assert.equal(this.id, 'settingsSearchDialog');
    assert(!template.includes('private'));
    for (const key of ['input','button','[role=listbox]','[role=status]']) this.parts[key] = new Node();
  }
}
const root = new Node(), opener = new Node(), fold = new Node(), head = new Node(), body = new Node();
const field = new Node(), icon = new Node();
root.parts['[data-settings-search]'] = opener;
root.contains = e => e === opener;
root.parts['[data-settings-section="connection"]'] = fold;
fold.parts['.settingsFoldHead'] = head; fold.parts['.settingsFoldBody'] = body;
head.parts.span = icon;
body.parts['[data-settings-field="adbPath"]'] = field;
body.hidden = true; SETTINGS_STATE.expanded.connection = false;
field.value = 'private-edit';
let nav = 0, suppress = 0;
function syncSettingsNavActive() { nav++; }
function suppressSettingsScroll(ms) { suppress = ms; }
const $ = id => id === 'settingsViewRoot' ? root : null;
const document = {
  body:new Node(), activeElement:opener, createElement:() => new Node(),
  querySelector:selector => document.body.children.find(d => d.open)
};
function openSearch() {
  openSettingsSearch();
  const dialog = document.body.children.at(-1);
  const input = dialog.parts.input;
  assert.equal(document.activeElement, input);
  return {
    dialog, input, list:dialog.parts['[role=listbox]'], status:dialog.parts['[role=status]'],
    type(value) { input.value = value; input.emit('input'); },
    key(key, props) { dialog.emit('keydown', {key, target:input, ...props}); }
  };
}
'''


class SettingsSearchTests(unittest.TestCase):
    def node(self, code):
        result = subprocess.run(['node', '-'], cwd=SETTINGS, input=BOOT + code,
                                encoding='utf-8', capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def dom(self, case):
        self.node('run(`' + DOM + case + '`);')

    def test_advanced_groups_keep_existing_indices_and_restore_only_visible_selection(self):
        self.node(r'''
run(`
  assert.equal(SETTINGS_STATE.showAdvancedSettings,false);
  assert.equal(SETTINGS_SECTIONS[SETTINGS_STATE.selected].key,'timer');
  assert.deepEqual(SETTINGS_ADVANCED.map(section=>section.key),['config','performance','remote']);
  assert.deepEqual(SETTINGS_ADVANCED.map(section=>section.index),[0,3,9]);
  assert.equal(new Set(SETTINGS_DISPLAY_ORDER).size, SETTINGS_SECTIONS.length);
  assert.deepEqual(settingsSearchResults('').map(item=>item.key), SETTINGS_DISPLAY_ORDER.map(item=>item.key));
  assert.equal(settingsSearchResults('高级设置 OCR')[0].key, 'performance');
  const restore=record=>{
    localStorage.getItem=()=>JSON.stringify(record);
    return restoreSettingsState();
  };
  for (const {key,index} of SETTINGS_ADVANCED) {
    const old=restore({selected:index,expanded:{[key]:false}});
    assert.equal(old.selected,index);
    assert.equal(old.showAdvancedSettings,true);
    assert.equal(old.expanded[key],false);
    const closed=restore({selected:index,showAdvancedSettings:false});
    assert.equal(closed.showAdvancedSettings,false);
    assert.equal(SETTINGS_SECTIONS[closed.selected].key,'timer');
  }
  assert.equal(restore({selected:4,showAdvancedSettings:true}).showAdvancedSettings,true);
  assert.equal(restore({selected:4,showAdvancedSettings:"false"}).showAdvancedSettings,undefined);
  let saved;
  localStorage.setItem=(key,value)=>{saved=JSON.parse(value);};
  SETTINGS_STATE.showAdvancedSettings=true;
  persistSettingsState();
  assert.equal(saved.showAdvancedSettings,true);
`);
''')

    def test_targets_exist_in_rendered_sections(self):
        self.node(r'''
load('../../tasks/index'); load('profileSync');
for (const {key} of run('SETTINGS_SECTIONS')) load('sections/' + key);
run(`
  Object.assign(SETTINGS_STATE, {maaAdapterType:'official',
    proxyType:'http', emulatorLaunchEnabled:true});
  const sections = settingsSearchResults('  ');
  assert.equal(sections.length, SETTINGS_SECTIONS.length);
  for (const {key, render} of SETTINGS_SECTIONS) {
    assert(sections.some(r => r.key === key && !r.selector));
    let html = render();
    assert.doesNotMatch(html, /DirectML|MAA[.]Updater|Windows|[.]exe|MaaCore[.]dll|暂未接入|托盘|阻止休眠|主界面可选择按钮功能/);
    if (['game','startup','ui'].includes(key)) assert.doesNotMatch(html, / disabled/);
    if (key === 'maacore') assert.match(html, /libMaaCore[.]so/);
    if (key === 'startup') assert.match(html, /docker start redroid/);
    if (key === 'notification') assert.match(html, /taskTimeoutMinutes/);
    if (key === 'connection') assert.match(html, /自动检测连接/);
    if (key === 'update') {
      assert.equal(settingsSearchResults('CNB')[0].selector, '[data-web-channel]');
      SETTINGS_STATE.updateSource = 'MirrorChyan';
      html += render();
    }
    const rows = settingsSearchResults(key).filter(r => r.key === key);
    assert.equal(rows.length, SETTINGS_SEARCH_GROUPS[key].length);
    for (const {selector} of rows) {
      if (!selector) continue;
      const attr = selector.slice(1, -1);
      const tags = html.match(/<(input|textarea|select) [^>]+>/g) || [];
      assert(tags.some(tag => tag.split(/[\\s>]+/).some(token => token === attr || token.startsWith(attr + '='))), key + ': ' + selector);
    }
  }
`);
''')

    def test_recent_adb_addresses_commit_only_and_stale_selection_rejected(self):
        self.node(r'''
load('profileSync'); load('sections/connection'); load('events');
run(`
  const document={querySelector:()=>null}, clearTimeout=()=>{}, showError=()=>assert.fail();
  let profileEditVersion=0, writes=0, busy=false;
  const isRunnerBusy=()=>busy, bumpProfileEditVersion=()=>++profileEditVersion;
  const persistProfile=async()=>{writes++};
  profileSession.name='A'; profileSession.conflict=false;
  const p=state.profile={name:'A', adb:{address:'original',adb_path:'/custom',client_type:'YoStarJP'},
    tasks:[{type:'StartUp',params:{account_name:'unchanged'}}]};
  assert.equal(settingsSearchResults('历史地址')[0].selector, '[data-settings-field="adbAddress"]');
  renderAdbHistory();
  const input={dataset:{settingsField:'adbAddress'},value:' 127.0.0.1 ； 5555 '};
  updateSettingsField(input,{commit:false});
  assert.equal(p.adb.address,'original'); assert.equal(writes,0);
  updateSettingsField(input);
  assert.equal(input.value,'127.0.0.1:5555');
  assert.deepEqual(p.adb_address_history,['127.0.0.1:5555','original']);
  for (const a of ['one','two','three','one','four','five']) commitAdbAddress(a);
  assert.deepEqual(p.adb_address_history,['five','four','one','three','two']);
  assert.deepEqual(p.adb,{address:'five',adb_path:'/custom',client_type:'YoStarJP'});
  assert.deepEqual(p.tasks[0].params,{account_name:'unchanged'});
  const choice={dataset:{adbChoice:'one',adbRevision:String(adbHistoryViews.settings.revision)},hasAttribute:()=>false};
  busy=true; chooseAdbAddress(choice); busy=false;
  profileSession.conflict=true; commitAdbAddress('other'); profileSession.conflict=false;
  renderAdbHistory(); chooseAdbAddress(choice);
  assert.equal(writes,7); assert.equal(p.adb.address,'five');
  state.profile={name:'B',adb:{address:''}};
  assert.equal(renderAdbHistory(),'');
  assert(!commitAdbAddress('other')); assert.equal(writes,7);
  assert.deepEqual(recentAdbAddresses({adb_address_history:['<bad>', 'a:0', '-d', '[::1]:5555']}),['[::1]:5555']);
`);
''')

    def test_late_adb_scan_cannot_replace_newer_results_or_manual_address(self):
        self.node(r'''
load('sections/connection'); load('events');
run(`
  const document={querySelector:()=>null}, renderSettingsView=()=>{}, api=()=>{}, showError=e=>{throw e};
  const pending=[], profileRequest=()=>new Promise(resolve=>pending.push(resolve));
  const profileEditVersion=1;
  Object.assign(profileSession,{name:'A',conflict:false,savedVersion:1});
  const p=state.profile={name:'A',adb:{address:'original'}};
  renderAdbHistory();
  (async () => {
  const old=runSettingsAdbDetect(), latest=runSettingsAdbDetect();
  pending[1]({ok:true,devices:['second','third'],address:'second'});
  await latest;
  const id=String(adbScan.id);
  pending[0]({ok:true,devices:['old'],address:'old'});
  await old;
  assert.equal(String(adbScan.id),id);
  assert.match(renderAdbScan(),/second/);
  chooseDetectedDevice({dataset:{adbDevice:'second',adbScanId:'stale'}});
  chooseDetectedDevice({dataset:{adbDevice:'forged',adbScanId:id}});
  assert.equal(p.adb.address,'original');
  const scan=runSettingsAdbDetect();
  updateSettingsField({dataset:{settingsField:'adbAddress'},value:'draft'},{commit:false});
  pending[2]({ok:true,devices:['late'],address:'late'});
  await scan;
  assert.equal(adbScan,null); assert.equal(p.adb.address,'original');
  const switched=runSettingsAdbDetect();
  state.profile={name:'B',adb:{address:'B'}};
  pending[3]({ok:true,devices:['unrelated'],address:'unrelated'});
  await switched;
  assert.equal(adbScan,null); assert.equal(state.profile.adb.address,'B');
})()`).catch(e=>{ console.error(e); process.exitCode=1; });
''')

    def test_two_adb_presets_are_offered_even_with_old_profile_and_cache(self):
        self.node(r'''
load('../../tasks/index'); load('../../tasks/startup'); load('profileSync'); load('sections/connection');
run(`
  let cache = {connectConfig:'LDPlayer',ldExtrasPath:'old',mumuBridge:true,adbPath:'adb',adbAddress:'private'};
  localStorage.getItem = () => JSON.stringify(cache);
  localStorage.setItem = (_, value) => { cache = JSON.parse(value); };
  assert(!Object.hasOwn(restoreSettingsState(), 'connectConfig'));
  assert(!Object.hasOwn(cache, 'adbAddress'));
  assert.deepEqual(cache, {adbPath:'adb'});
  assert.equal(settingsSearchResults('General')[0].selector, '[data-settings-field="connectConfig"]');
  for (const term of ['雷电', 'LDPlayer', 'MuMu', 'LD 截图增强']) {
    assert.equal(settingsSearchResults(term).length, 0);
  }
  for (const preset of ['LDPlayer', 'MuMuEmulator12']) {
    state.profile = {adb:{connect_config:{preset}}};
    syncSettingsFromProfile();
    assert.equal(SETTINGS_STATE.connectConfig, 'General');
    const html = renderConnectionSection();
    assert(html.includes('<option value="General" selected>通用ADB</option>'));
    assert(html.includes('<option value="ModifiedADB">快速ADB</option>'));
    assert.doesNotMatch(html, /雷电|LDPlayer|MuMu|ldExtras/);
    applySettingsToProfile();
    assert.equal(state.profile.adb.connect_config.preset, 'General');
    assert(!Object.hasOwn(state.profile.adb, 'ld_player_extras'));
  }
  state.profile = {adb:{connect_config:{preset:'custom'}}, tasks:[{type:'StartUp',params:{connection:'custom-template'}}]};
  syncSettingsFromProfile();
  applySettingsToProfile();
  assert.equal(state.profile.adb.connect_config.preset, 'custom');
  assert.equal(state.profile.tasks[0].params.connection, 'custom-template');
  assert(renderConnectionSection().includes('自定义（保留）'));
`);
''')

    def test_korean_account_must_be_reenabled_after_changing_client_in_settings(self):
        self.node(r'''
load('../../tasks/index'); load('../../tasks/startup'); load('profileSync'); load('sections/connection');
run(`
  state.profile = {adb:{client_type:'YoStarKR'},tasks:[{type:'StartUp',
    params:{client_type:'YoStarKR',account:'saved',kr_switch_enabled:true}}]};
  syncSettingsFromProfile();
  const p = firstTaskParams('StartUp');
  applySettingsToProfile('adbAddress');
  assert.equal(p.kr_switch_enabled,true);
  for (const client of ['YoStarEN','YoStarKR']) {
    SETTINGS_STATE.clientType = client;
    applySettingsToProfile('clientType');
    assert.equal(p.client_type,client);
    assert.equal(p.kr_switch_enabled,false);
    assert.equal(p.account,'saved');
  }
`);
''')

    def test_legacy_touch_mode_is_consistent_across_editors_without_writing_on_load(self):
        self.node(r'''
load('../../tasks/index'); load('../../tasks/startup'); load('profileSync'); load('sections/connection');
run(`
  for (const [raw, label] of [['MaaFwAdb',TOUCH_MODES[0]], ['maaframework',TOUCH_MODES[0]],
      ['MaaFramework（实验功能）',TOUCH_MODES[0]], ['3',TOUCH_MODES[0]], ['maatouch',TOUCH_MODES[1]],
      ['ADB',TOUCH_MODES[2]], ['custom-mode','custom-mode']]) {
    state.profile = {adb:{client_type:'Official',touch_mode:raw}, tasks:[{type:'StartUp',params:{touch_mode:'adb'}}]};
    const initial = JSON.stringify(state.profile);
    syncSettingsFromProfile();
    const settings = renderConnectionSection();
    const task = renderStartUpGeneral(state.profile.tasks[0].params, escapeHtml);
    for (const html of [settings,task]) {
      assert(html.includes('<option value="' + label + '" selected>'));
      assert(!html.includes('MaaFramework'));
      assert.equal(html.includes('旧实验触控'), legacyTouchMode(raw));
    }
    assert.equal(JSON.stringify(state.profile), initial);
    SETTINGS_STATE.touchMode = TOUCH_MODES[1];
    applySettingsToProfile("touchMode");
    const expected = JSON.parse(initial);
    expected.adb.touch_mode = expected.tasks[0].params.touch_mode = TOUCH_MODES[1];
    assert.deepEqual(state.profile, expected);
  }
`);
''')

    def test_pause_toggle_isolated_and_legacy_incompatible_selection_can_be_cleared(self):
        self.node(r'''
load('../../tasks/index'); load('../../tasks/startup'); load('profileSync');
load('sections/connection'); load('sections/game');
run(`
  assert.equal(settingsSearchResults('暂停部署')[0].selector, '[data-settings-field="deploymentWithPause"]');
  for (const [touch, expected] of [['adb', '不支持暂停部署'], ['ADB Input（不推荐使用）', '不支持暂停部署'],
      ['Minitouch', 'pressEsc'], ['MaaFwAdb', 'pressEsc'], ['maatouch', '按键通道'], ['custom', '未知']]) {
    state.profile = {adb:{touch_mode:touch,connect_config:{name:'custom-template'},adb_path:'/custom/adb',
      address:'test',deployment_with_pause:true},tasks:[{type:'StartUp',params:{account:'keep',touch_mode:'adb'}}]};
    const initial = JSON.stringify(state.profile);
    syncSettingsFromProfile();
    const game = renderGameSection();
    for (const html of [game,renderConnectionSection(),renderStartUpGeneral(state.profile.tasks[0].params,escapeHtml)]) {
      assert(html.includes(expected), touch);
    }
    assert(game.includes('data-settings-field="deploymentWithPause" checked />'));
    assert.equal(JSON.stringify(state.profile), initial);
    SETTINGS_STATE.deploymentWithPause = false;
    applySettingsToProfile('deploymentWithPause');
    const saved = JSON.parse(initial);
    saved.adb.deployment_with_pause = false;
    assert.deepEqual(state.profile, saved);
    assert.equal(renderGameSection().includes('data-settings-field="deploymentWithPause" disabled'),
                 touchModeLabel(touch) === TOUCH_MODES[2]);
    assert(!renderConnectionSection().includes('data-pause-note'));
    assert(!renderStartUpGeneral(state.profile.tasks[0].params,escapeHtml).includes('data-pause-note'));
  }
`);
''')

    def test_modified_adb_round_trip_and_legacy_direct_entry(self):
        self.node(r'''
load('../../tasks/index'); load('../../tasks/startup'); load('profileSync'); load('sections/connection');
run(`
  for (const query of ["通用ADB", "快速ADB", "通用 ADB", "快速 ADB"]) {
    assert.equal(settingsSearchResults(query)[0].selector, '[data-settings-field="connectConfig"]');
  }
  for (const key of ['preset', 'name', 'config']) {
    state.profile = {adb:{adb_path:'adb', address:'device-1', connect_config:{[key]:'General',extra:42},
      adb_lite_enabled:true},tasks:[{type:'StartUp', params:{connection:'通用模式'}}]};
    syncSettingsFromProfile();
    SETTINGS_STATE.connectConfig='ModifiedADB';
    applySettingsToProfile();
    const saved = JSON.stringify(state.profile);
    assert.equal(state.profile.adb.connect_config[key], 'ModifiedADB');
    assert.equal(state.profile.adb.connect_config.extra, 42);
    assert.equal(state.profile.adb.adb_lite_enabled, false);
    assert.equal(state.profile.tasks[0].params.connection, 'ModifiedADB');
    state.profile = {adb:{adb_path:'adb'}};
    syncSettingsFromProfile();
    assert.equal(SETTINGS_STATE.connectConfig, 'General');
    state.profile = JSON.parse(saved);
    syncSettingsFromProfile();
    profileSession.adbBridge = 'ready';
    const html = renderConnectionSection();
    assert(html.includes('<option value="ModifiedADB" selected>快速ADB</option>'));
    assert(html.includes('原生截图'));
    assert(html.includes('data-settings-field="adbPath" readonly'));
    assert(html.includes('data-settings-field="adbLiteEnabled" disabled'));
    profileSession.adbBridge = 'unavailable';
    assert(renderConnectionSection().includes('尚未配置快速ADB'));
    SETTINGS_STATE.connectConfig='General';
    applySettingsToProfile();
    assert.equal(state.profile.adb.address,'device-1');
    assert.equal(state.profile.adb.adb_path,'adb');
    assert.equal(state.profile.adb.connect_config[key],'General');
    assert.equal(state.profile.tasks[0].params.connection,'通用模式');
  }
  profileSession.adbBridge = 'direct-fast';
  profileSession.directAdbPath = '/opt/maa-adb-fast';
  state.profile = {adb:{adb_path:profileSession.directAdbPath,connect_config:{preset:'General'}}};
  syncSettingsFromProfile();
  assert.equal(SETTINGS_STATE.connectConfig,'ModifiedADB');
  assert(renderConnectionSection().includes('旧版快速ADB'));
  applySettingsToProfile();
  assert.equal(state.profile.adb.adb_path,profileSession.directAdbPath);
  SETTINGS_STATE.connectConfig='General';
  applySettingsToProfile();
  assert.equal(state.profile.adb.adb_path,'adb');
  SETTINGS_STATE.connectConfig='ModifiedADB';
  applySettingsToProfile();
  assert.equal(state.profile.adb.connect_config.preset,'ModifiedADB');
`);
''')

    def test_static_names_only(self):
        self.node(r'''
run(`
  for (const key of Object.keys(SETTINGS_STATE)) {
    Object.defineProperty(SETTINGS_STATE, key, {get(){ throw Error('read ' + key); }});
  }
  assert.equal(settingsSearchResults(' ＡＤＢ  路径 ')[0].selector, '[data-settings-field="adbPath"]');
  assert.equal(settingsSearchResults('wEbHook header')[0].key, 'notification');
  assert.equal(settingsSearchResults('深色')[0].label, '界面主题');
  assert.equal(settingsSearchResults('snapshot')[0].key, 'timer');
  assert.equal(settingsSearchResults('private-draft').length, 0);
  assert.equal(settingsSearchResults('[.*<img>]').length, 0);
`);
''')

    def test_keyboard_composition_empty_and_cancel(self):
        self.dom(r'''
const s = openSearch(); openSettingsSearch();
assert.equal(document.body.children.length, 1);
assert.equal(s.list.children.length, SETTINGS_SECTIONS.length);
s.key('ArrowUp'); assert.equal(s.list.children.at(-1)['aria-selected'], 'true');
s.key('ArrowDown'); assert.equal(s.input['aria-activedescendant'], s.list.children[0].id);
s.input.emit('compositionstart'); s.type('nothing-matches');
s.key('Enter'); s.key('Escape'); s.dialog.emit('cancel');
assert(s.dialog.open); assert(s.list.children.length);
s.input.emit('compositionend'); assert.equal(s.list.children.length, 0);
assert.match(s.status.textContent, /未找到/);
assert(!s.input['aria-activedescendant']); s.key('Enter'); assert(s.dialog.open);
s.type('adb path'); s.key('Enter', {isComposing:true}); s.key('Enter', {keyCode:229});
s.key('Enter', {repeat:true}); assert(s.dialog.open);
s.key('Escape'); assert(!s.dialog.open); assert.equal(document.activeElement, opener);
assert.equal(nav, 0); assert(body.hidden);
''')

    def test_focus_without_write_or_rebuild(self):
        self.dom(r'''
const s = openSearch(); s.type('ADB'); s.key('ArrowDown'); s.key('Enter');
assert(!s.dialog.open); assert.equal(document.activeElement, field);
assert.equal(field.scrolled, 'center'); assert(!body.hidden); assert.equal(icon.textContent, '⌃');
assert.equal(SETTINGS_SECTIONS[SETTINGS_STATE.selected].key, 'connection');
assert(SETTINGS_STATE.expanded.connection); assert.equal(nav, 1); assert(suppress > 0);
assert.equal(field.value, 'private-edit'); assert.equal(profileSession.labelDraft, 'private-draft');
assert(profileSession.conflict);
''')

    def test_locked_hidden_missing_and_view_change(self):
        self.dom(r'''
for (const reason of ['disabled','hidden','absent']) {
  field.disabled = reason === 'disabled'; field.hidden = reason === 'hidden';
  if (reason === 'absent') body.parts = {};
  const s = openSearch(); s.type('adb path'); s.list.children[0].emit('click');
  assert.equal(document.activeElement, head); assert.equal(head.scrolled, 'center');
  assert.equal(field.disabled, reason === 'disabled'); assert.equal(field.value, 'private-edit');
}
const s = openSearch(); s.type('连接设置'); state.currentView = 'other'; s.key('Enter');
assert.equal(nav, 3); openSettingsSearch(); assert.equal(document.body.children.length, 4);
''')
