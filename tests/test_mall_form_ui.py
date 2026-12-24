"""Exercise the Mall form, editor delegation and save boundary without running a browser."""

import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RUNNER = r"""
const fs = require('node:fs'), vm = require('node:vm');
const context = vm.createContext({assert: require('node:assert/strict'), Event});
for (const file of ['web/tasks/index.js', 'web/tasks/mall.js', 'web/views/basement/taskEditor.js']) {
  vm.runInContext(fs.readFileSync(file, 'utf8'), context, {filename: file});
}
vm.runInContext(fs.readFileSync(0, 'utf8'), context, {filename:'mall-form.vm.js'});
"""

FIXTURE = r"""
const task = {type:'Mall', id:'mall', name:'信用收支', params:{}};
const state = {profile:{tasks:[task], adb:{}}, currentView:'basement', settingMode:'general', selectedTask:0};
const document = {querySelectorAll(){return [];}};
let html, fields, actions, focused, locked = false, saves = 0, errors = [];
const isProfileEditingLocked = () => locked, showError = e => errors.push(e.message);
const escapeHtml = escapeHtmlFallback, scheduleSave = () => saves++;
const renderTasks = () => {}, renderStageTips = () => {}, syncProfileEditingControls = () => {};
const decode = s => s.replaceAll('&quot;', '"').replaceAll('&lt;', '<').replaceAll('&gt;', '>').replaceAll('&amp;', '&');
const $ = id => id === 'taskEditor' ? editor : fields[id] || null;
function field(id, tag, value) {
  const dataset = {mallJson:tag.match(/data-mall-json="([^"]+)"/)?.[1]};
  fields[id] = {id, value:decode(value), dataset, checked:/\schecked\b/.test(tag), disabled:/\sdisabled\b/.test(tag),
    setAttribute(k,v){if (k==='data-mall-json') dataset.mallJson=v; else this[k]=v;}, focus(){focused=id;},
    dispatchEvent(event){assert.ok(event.bubbles); assert.equal(event.type,'change'); onTaskEditorChange({target:this});}};
}
function preview(id, markup) {
  let content;
  fields[id] = {get innerHTML(){return content;}, set innerHTML(text){
    content = text;
    for (const [action, button] of Object.entries(actions)) {
      if (button.owner === id) {button.isConnected = false; delete actions[action];}
    }
    for (const [tag, action] of text.matchAll(/<button [^>]*data-mall-action="([^"]+)"[^>]*>/g)) {
      actions[action] = {owner:id, disabled:/\sdisabled\b/.test(tag), dataset:{mallAction:action},
        closest(selector){return selector === '[data-mall-action]' ? this : null;}};
    }
  }};
  fields[id].innerHTML = markup;
}
// Feed the actual rendered controls back to collectTaskForm, including the lastTaskForm snapshot.
const editor = {
  querySelectorAll(){return Object.values(fields).filter(f => 'value' in f);},
  set innerHTML(markup){
    fields = {}; actions = {}; html = markup;
    for (const [tag,id] of markup.matchAll(/<input\b[^>]*\bid="([^"]+)"[^>]*>/g)) field(id, tag, tag.match(/value="([^"]*)"/)?.[1] || '');
    for (const [,id,tag,options] of markup.matchAll(/<select id="([^"]+)"([^>]*)>([\s\S]*?)<\/select>/g)) {
      field(id, tag, options.match(/value="([^"]*)" selected/)[1]);
    }
    for (const [,id,value] of markup.matchAll(/<textarea id="([^"]+)">([\s\S]*?)<\/textarea>/g)) field(id,'',value);
    for (const [tag,id,text] of markup.matchAll(/<p [^>]*id="([^"]+)"[^>]*>([^<]*)<\/p>/g)) fields[id] = {textContent:text, hidden:/\shidden\b/.test(tag)};
    for (const [,id,text] of markup.matchAll(/<div [^>]*id="(param\w+Preview)">([\s\S]*?)<\/div>/g)) preview(id, text);
  }
};
function mount(params, mode='advanced') {
  task.params = params;
  state.settingMode = mode;
  renderEditor();
  return html;
}
function change(id, value) {
  const target = $(id);
  if (typeof value === 'boolean') target.checked = value;
  else target.value = String(value);
  onTaskEditorChange({target, preventDefault(){}});
}
function click(action) {
  assert.ok(actions[action], 'missing button ' + action);
  onTaskEditorClick({target:actions[action], preventDefault(){}});
}
"""


@unittest.skipUnless(shutil.which("node"), "node is not available")
class MallFormTest(unittest.TestCase):
    def check_js(self, code):
        result = subprocess.run(["node", "-e", RUNNER], input=FIXTURE + code, cwd=ROOT, timeout=20,
                                capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_sparse_profile_and_daily_limits_follow_independent_parents(self):
        self.check_js(r"""
          assert.match(mount({}, 'general'), /04:00/);
          assert.ok($('visit_friends').checked && $('shopping').checked && !$('credit_fight').checked);
          assert.ok(!$('paramVisitOnce').checked && !$('credit_fight_once').checked && $('credit_fight_once').disabled);
          assert.deepEqual(collectParams('Mall', {}), {});
          change('taskNameInput','只改名称');
          assert.deepEqual(task.params, {});
          change('credit_fight',true);
          assert.ok(!$('credit_fight_once').disabled && !$('credit_fight_once').checked && !$('mallFightNote').hidden);
          change('credit_fight_once',true);
          change('credit_fight',false);
          change('paramVisitOnce',true);
          change('visit_friends',false);
          assert.ok($('credit_fight_once').disabled && $('paramVisitOnce').disabled);
          assert.ok($('credit_fight_once').checked && $('paramVisitOnce').checked);
          change('shopping',false);
          assert.match($('mallSummary').textContent, /MallBegin.*不会购买/);
          assert.deepEqual(task.params, {credit_fight:false,credit_fight_once:true,visit_friends:false,
                                        visit_once:true,visit_friends_once:true,shopping:false});
          mount(defaultParams('Mall'), 'general');
          assert.ok($('credit_fight_once').checked && $('credit_fight_once').disabled);
          assert.match($('mallSummary').textContent, /优先 → 普通/);
          assert.deepEqual(errors, []);
        """)

    def test_precedence_and_writes_do_not_leave_a_true_alias_enabled(self):
        self.check_js(r"""
          for (const [id, key, alias, mode] of [
            ['paramVisitOnce','visit_friends_once','visit_once','general'],
            ['credit_fight_once','credit_fight_once','mall_fight_once','general'],
            ['discount_only','only_buy_discount','discount_only'],
            ['stop_if_low','reserve_max_credit','stop_if_low'],
            ['overflow_blacklist','force_shopping_if_credit_full','overflow_blacklist']]) {
            const p = {credit_fight:true, other:{v:1}, [key]:false, [alias]:true};
            mount(p, mode);
            assert.equal($(id).checked, false);
            assert.deepEqual(collectParams('Mall', p), {});
            change(id,true); change(id,false);
            assert.deepEqual(task.params,{...p,[alias]:false});
            mount({...p,[key]:true,[alias]:false}, mode);
            assert.equal($(id).checked, true);
            change(id,false);
            assert.deepEqual(task.params,{...p,[alias]:false});
          }
          const old = {shopping:'false',credit_fight:1,visit_once:null};
          assert.match(mount(old,'general'), /不是布尔值/);
          assert.ok(!$('shopping').checked && !$('credit_fight').checked && !$('paramVisitOnce').checked);
          change('visit_friends',false);
          assert.deepEqual(task.params,{...old,visit_friends:false});
          assert.deepEqual(errors, []);
        """)

    def test_formation_and_disabled_shopping_do_not_change_hidden_values(self):
        self.check_js(r"""
          const p = {credit_fight:true, shopping:false, select_formation:' 0003 ', buy_first:['a','a'],
                     blacklist:['a'],exclude_operators:true,force_shopping_if_credit_full:true};
          assert.match(mount(p), /MallBegin/);
          assert.match(html,/value="0">0 · 当前编队/);
          assert.equal($('paramMallFormation').value,'3');
          for (const id of ['paramBuyFirst','paramBlacklist','exclude_operators','overflow_blacklist','discount_only','stop_if_low']) {
            assert.ok($(id).disabled);
          }
          click('dedupe-first'); click('remove-conflicts');
          assert.equal(saves,0);
          $('paramBlacklist').value = '';
          change('paramMallFormation',4);
          assert.deepEqual(task.params,{...p,formation_index:4,select_formation:4});
          const count = saves;
          for (const bad of ['',-1,5,'2.5','true']) change('paramMallFormation',bad);
          assert.equal(errors.length,5);
          assert.equal(saves,count);
          assert.equal($('paramMallFormation').value,'4');
          mount({...p,formation_index:0});
          assert.equal($('paramMallFormation').value,'0');
          mount({...p,formation_index:true});
          assert.equal($('paramMallFormation').value,'');
          assert.deepEqual(collectParams('Mall',task.params),{});
          mount({});
          assert.ok($('paramMallFormation').disabled);
          assert.match(html,/优先购买[\s\S]*普通购买[\s\S]*溢出购买/);
          assert.match(html,/最后一笔.*低于 300/);
          assert.match(html,/溢出轮不受黑名单、折扣和保留信用限制/);
        """)

    def test_order_substrings_duplicates_and_atomic_array_items(self):
        self.check_js(r"""
          const p = {buy_first:' A B；a，A B, 龙门币 ;招聘许可; ; ',blacklist:['龙门',' 招聘许可加急 ','A,B','龙门']};
          const page = mount(p);
          assert.match(page,/重复/);
          assert.match(page,/龙门币.*与「龙门」冲突/);
          assert.match(page,/招聘许可.*与「招聘许可加急」冲突/);
          assert.match(page,/aria-describedby="mallListHelp paramBuyFirstStatus"/);
          assert.match(page,/5 项 · 1 项重复 · 2 个冲突词/);
          assert.equal($('paramBuyFirst').value,'A B;a;A B;龙门币;招聘许可');
          assert.deepEqual(collectMallParams().blacklist,['龙门','招聘许可加急','A,B','龙门']);
          assert.deepEqual(collectParams('Mall',p),{});
          change('paramBuyFirst','A B,a；A B; 龙门币,招聘许可');
          assert.deepEqual(task.params,p);
          change('discount_only',true);
          assert.deepEqual(task.params,{...p,discount_only:true});
          click('dedupe-blacklist');
          assert.deepEqual(task.params.blacklist,['龙门','招聘许可加急','A,B']);
          assert.equal(focused,'paramBlacklist');
          click('dedupe-first');
          assert.deepEqual(task.params.buy_first,['A B','a','龙门币','招聘许可']);
          click('remove-conflicts');
          assert.deepEqual(task.params,{...p,discount_only:true,buy_first:['A B','a'],blacklist:['龙门','招聘许可加急','A,B']});
          assert.equal(focused,'paramBuyFirst');
          change('paramBlacklist','["A,B","C;D"," E F "]');
          assert.deepEqual(task.params.blacklist,['A,B','C;D','E F']);
          change('paramBlacklist','["E F"]');
          assert.equal($('paramBlacklist').value,'E F');
          assert.deepEqual(collectMallParams().blacklist,['E F']);
          change('paramBuyFirst','');
          assert.deepEqual(task.params.buy_first,[]);
          assert.deepEqual(errors, []);
        """)

    def test_operator_conflicts_are_client_local_opt_in_and_never_written_back(self):
        self.check_js(r"""
          const names = {Official:'讯使',Bilibili:'坚雷',YoStarEN:'Courier',YoStarJP:'クーリエ',YoStarKR:'가비알',txwy:'嘉維爾'};
          const by_client = Object.fromEntries(Object.entries(names).map(([k,v]) => [k,{mall:{operators:[v]}}]));
          setTaskFormOptions({by_client});
          for (const [client,name] of Object.entries(names)) {
            state.profile.adb.client_type = client;
            const p = {buy_first:[name.slice(0,1),'courier','Recruitment Permit'],blacklist:[]};
            mount(p);
            assert.ok(!actions['remove-conflicts']);
            change('exclude_operators',true);
            assert.ok($('paramBuyFirstPreview').innerHTML.includes(`与「${name}」冲突`));
            click('remove-conflicts');
            assert.deepEqual(task.params,{...p,buy_first:['courier','Recruitment Permit'],exclude_operators:true});
          }
          state.profile.adb.client_type = 'YoStarEN';
          const p = {buy_first:['讯使','Courier'],exclude_operators:true};
          const top = {mall:{operators:['Courier']},resource:{default_client:'YoStarEN'}};
          for (const options of [null,{mall:top.mall},{...top,resource:{default_client:'Official'}},
                                 {...top,by_client:{Official:by_client.Official}}]) {
            setTaskFormOptions(options);
            assert.match(mount(p),/名单未加载/);
            assert.ok(!actions['remove-conflicts']);
          }
          setTaskFormOptions(top); mount(p);
          click('remove-conflicts');
          assert.deepEqual(task.params,{...p,buy_first:['讯使']});
          assert.deepEqual(errors, []);
        """)

    def test_invalid_legacy_data_and_rejected_inputs_do_not_clear_or_save(self):
        self.check_js(r"""
          for (const bad of [null,{},42,[false],['valid',12],'x'.repeat(65),'a\nb','\ud800',['\x00A']]) {
            const p = {buy_first:bad,blacklist:['keep']};
            assert.match(mount(p),/原值未改/);
            change('stop_if_low',true);
            assert.deepEqual(task.params,{...p,stop_if_low:true});
          }
          mount({blacklist:['keep',12]});
          change('paramBlacklist','["keep"]');
          assert.deepEqual(task.params,{blacklist:['keep']});
          const items = ['🐈'.repeat(64), ...Array(99).fill('item')];
          change('paramBuyFirst',items.join(';'));
          assert.deepEqual(task.params.buy_first,items);
          const count = saves;
          for (const bad of ['🐈'.repeat(65),items.join(';')+';last','bad\titem','x\x7fy','\udfff']) change('paramBlacklist',bad);
          assert.equal(errors.length,5);
          assert.equal(saves,count);
          assert.equal($('paramBlacklist').value,'keep');
          assert.deepEqual(task.params,{blacklist:['keep'],buy_first:items});
        """)

    def test_escaping_action_scope_and_stale_buttons(self):
        self.check_js(r"""
          const bad = '"><img src=x onerror=alert(1)>';
          state.profile.adb.client_type = 'YoStarEN';
          setTaskFormOptions({by_client:{YoStarEN:{mall:{operators:[bad]}}}});
          const p = {buy_first:[bad,bad],blacklist:[bad],exclude_operators:true};
          assert.doesNotMatch(mount(p),/<img/);
          assert.match(html,/&lt;img/);
          const stale = actions['dedupe-first'];
          locked = true; click('dedupe-first'); locked = false;
          state.currentView = 'settings'; click('dedupe-first'); state.currentView = 'basement';
          state.settingMode = 'general'; click('dedupe-first'); state.settingMode = 'advanced';
          editMall({dataset:{mallAction:'unknown'}});
          editMall({dataset:{mallAction:'dedupe-blacklist'}});
          assert.equal(saves,0);
          change('paramBuyFirst','new;new');
          assert.equal(stale.isConnected,false);
          editMall(stale);
          assert.equal(saves,1);
          assert.deepEqual(task.params,{...p,buy_first:['new','new']});
          click('dedupe-first');
          assert.equal(saves,2);
          assert.deepEqual(task.params,{...p,buy_first:['new']});
          assert.deepEqual(errors, []);
        """)
