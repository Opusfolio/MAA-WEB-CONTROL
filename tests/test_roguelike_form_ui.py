"""Exercise the shipped classic-script form, including the rendered values on both tabs."""
import shutil
import subprocess
import unittest
from pathlib import Path


HARNESS = r'''
const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
let fields = {};
const $ = id => fields[id] || null;
const escapeHtml = s => escapeHtmlFallback(s);
for (const file of ['index','roguelike','roguelike-modern']) {
  vm.runInThisContext(fs.readFileSync(`web/tasks/${file}.js`, 'utf8'), {filename:file});
}
function decode(s) {
  return s.replaceAll('&quot;', '"').replaceAll('&gt;', '>').replaceAll('&lt;', '<').replaceAll('&amp;', '&');
}
function render(p, advanced=false) {
  fields = {};
  const html = advanced ? renderRoguelikeAdvanced(p) : renderRoguelikeGeneral(p, escapeHtml);
  for (const [,tag,attrs,id,rest,body] of html.matchAll(/<(input|select|textarea)([^>]*?)id="([^"]+)"([^>]*)>(?:(.*?)<\/\1>|)/gs)) {
    const text = attrs + rest, type = /type="([^"]+)"/.exec(text)?.[1] || tag;
    const value = tag === 'textarea' ? body : tag === 'select' ? /value="([^"]*)" selected/.exec(body)?.[1] : /value="([^"]*)"/.exec(text)?.[1];
    assert.ok(!$(id), `duplicate ${id}`);
    fields[id] = { id, type, value:decode(value ?? ''), checked:/\bchecked\b/.test(text), disabled:/\bdisabled\b/.test(text) };
  }
  return html;
}
function edit(p, updates, advanced=false) {
  render(p, advanced);
  for (const [id,value] of Object.entries(updates)) {
    assert.ok($(id) && !$(id).disabled, `missing or disabled: ${id}`);
    if (typeof value === 'boolean') $(id).checked = value;
    else $(id).value = value;
  }
  return collectRoguelikeParams(p);
}
'''


@unittest.skipUnless(shutil.which('node'), 'node is not available')
class RoguelikeFormTests(unittest.TestCase):
    def check_js(self, test):
        proc = subprocess.run(['node', '-e', HARNESS + test], cwd=Path(__file__).resolve().parents[1],
                              capture_output=True, text=True, encoding='utf-8', timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_six_themes_difficulty_and_strategies(self):
        self.check_js(r'''
        for (const [theme, max, modes] of [
          ['Phantom',15,[0,1,4,6,7]], ['Mizuki',18,[0,1,4,6,7]], ['Sami',15,[0,1,4,5,6,7]],
          ['Sarkaz',18,[0,1,4,6,7,10001]], ['JieGarden',18,[0,1,4,6,7,20001]], ['BlackFlow',16,[0,1,30001,30003]]
        ]) {
          for (const [difficulty, display] of [[-1,'不切换 (-1)'], [0,'MIN (0)'], [max,String(max)], ['6','6'], [2147483647,`MAX (${max})`]]) {
            const p = {theme, difficulty, strategy:'刷开局', mode:'0'};
            render(p);
            assert.equal($('paramRoguelikeDifficulty').value,display);
            assert.equal($('paramRoguelikeStrategy').value,ROGUELIKE_STRATEGIES[0]);
            assert.deepEqual(roguelikeStrategyOptions($('paramRoguelikeTheme').value).map(roguelikeModeForStrategy).sort((a,b)=>a-b),modes);
          }
          for (const mode of modes) {
            const p = {theme,mode,difficulty:6,starts_count:2,investment_enabled:false};
            for (const tab of [false,true]) assert.deepEqual(edit(p,{},tab),{}, `${theme} ${mode} ${tab}`);
          }
        }
        render({theme:'Sami',mode:3,strategy:'刷等级',difficulty:99});
        assert.equal($('paramRoguelikeStrategy').value,'');
        assert.equal($('paramRoguelikeDifficulty').value,'');
        const switched = edit({theme:'Sami', mode:5, difficulty:'MAX (15)',squad:'生活至上分队'}, {paramRoguelikeTheme:'黑流树海'});
        assert.equal(switched.mode,0); assert.equal(switched.squad,'指挥分队'); assert.equal(switched.difficulty,'MAX (16)');
        assert.equal(edit({theme:'JieGarden'},{paramRoguelikeStrategy:ROGUELIKE_THEME_STRATEGIES['界园'][0]}).find_playTime_target,1);
        ''')

    def test_aliases_are_read_only_until_edited(self):
        self.check_js(r'''
        const p = {theme:'Sarkaz',mode:1,strategy:'刷等级',squad:'后勤分队',roles:'稳扎稳打',difficulty:7,
          core_char:'芬', operator:'山',use_support:false,use_support_unit:true, start_with_seed:'a_b',seed:'other',
          investment_enabled:true, investments_count:21,invest_count:22,stop_when_investment_full:false,stop_when_deposit_full:true,
          investment_with_more_score:false,invest_with_more_score:true,stop_when_level_max:true,unknown:{extra:1}};
        for (const tab of [true,false]) {
          assert.deepEqual(edit(p,{},tab),{});
          assert.deepEqual(edit(p,{paramRoguelikeStarts:'5'},tab),{starts_count:5});
        }
        render(p); assert.equal($('startOper0').value,'芬'); assert.equal($('startOperSupport0').checked,false);
        render(p,true); assert.equal($('paramRoguelikeSeed').value,'a_b'); assert.equal($('stop_at_max_level').checked,true);
        assert.equal($('stop_when_investment_full').checked,false); assert.equal($('investment_with_more_score').checked,false);
        assert.equal(edit(p,{paramRoguelikeSeed:'new'},true).start_with_seed,'new');
        assert.equal(edit(p,{start_with_seed:false},true).seed,'a_b');
        for(const text of ['a\u0000b','a&b','false','TRUE','a'.repeat(65)]) assert.throws(()=>edit(p,{paramRoguelikeSeed:text},true));
        assert.deepEqual(edit(p,{paramRoguelikeInvestCount:'0'}),{investments_count:0,invest_count:0});
        render({...p,core_char_list:[]}); assert.equal($('startOper0').value,'');
        const s = {theme:'Sami', mode:4,squad:'生活至上分队',first_floor_foldartal:'生命', first_floor_foldartal_name:'旧',
          start_foldartal_list:['风声'], first_floor_foldartals:['感知'],collectible_mode_start_list:{hot_water:false,热水:true,护盾:true}};
        assert.deepEqual(edit(s,{},true),{});
        assert.equal($('paramRoguelikeFoldartalName').value,'生命'); assert.equal($('paramRoguelikeFoldartals').value,'风声');
        assert.equal($('collectibleAward_hot_water').checked,false); assert.equal($('collectibleAward_shield').checked,true);
        assert.deepEqual(edit(s,{paramRoguelikeFoldartals:'A，B'},true).start_foldartal_list,['A','B']);
        ''')

    def test_safe_counts_and_dependent_fields(self):
        self.check_js(r'''
        render({}); assert.equal($('paramRoguelikeTheme').value,'傀影');
        assert.equal($('paramRoguelikeStarts').value,'1'); assert.equal($('investment_enabled').checked,false);
        const bad={starts_count:'oops', investment_enabled:'false',stop_at_max_level:1};
        assert.deepEqual(edit(bad,{},true),{}); assert.equal($('paramRoguelikeStarts').value,'');
        assert.equal($('investment_enabled').checked,false); assert.equal($('stop_at_max_level').checked,false);
        for(const value of ['', '-1', '1.2','1e2','2147483648',' ']) {
          assert.throws(()=>edit({},{paramRoguelikeStarts:value}));
          assert.throws(()=>edit({investment_enabled:true},{paramRoguelikeInvestCount:value}));
        }
        assert.deepEqual(edit({},{paramRoguelikeStarts:'0'}),{starts_count:0});
        assert.match(render({starts_count:0}),/本任务不运行/);
        assert.match(render({starts_count:2147483647}),/长时间运行/);
        render({theme:'Phantom'},true); assert.ok(!$('stop_at_final_boss') && !$('start_with_elite_two'));
        render({theme:'Mizuki',mode:6}); assert.ok(!$('startOper0') && !$('paramRoguelikeRoles'));
        render({theme:'Mizuki',mode:6},true); assert.ok($('monthly_squad_auto_iterate') && !$('deep_exploration_auto_iterate'));
        render({theme:'Sami',mode:5},true); assert.ok($('paramRoguelikeCollapsal') && !$('use_foldartal').checked);
        render({theme:'JieGarden',mode:4},true); assert.ok(!$('collectibleAward_hope') && $('collectibleAward_ticket') && !$('find_playTime_target'));
        render({theme:'Sarkaz',mode:1,squad:'点刺成锭分队'}); assert.ok(!$('startOper0'));
        ''')

    def test_operators_order_and_conflicts(self):
        self.check_js(r'''
        setTaskFormOptions({operators:[{name:'山',role:'Warrior'},{name:'银灰',role:'Warrior'},{name:'芬',role:'Pioneer'}]});
        const p = {theme:'Sami',mode:4,core_char_list:[{name:'山',use_support:true},{name:'芬',use_support:false}]};
        assert.throws(()=>edit(p,{startOper1:'银灰'}),/职业/);
        assert.throws(()=>edit(p,{startOper1:'山'}),/重复/);
        assert.deepEqual(edit(p,{startOper0:''}).core_char_list,[{name:'芬',use_support:false}]);
        render(p,true); assert.equal($('start_with_elite_two').disabled,true);
        render({...p,core_char_list:[{name:'芬'}],start_with_elite_two:true}); assert.equal($('startOperSupport0').disabled,true);
        assert.ok($('startOper2').disabled);
        ''')

    def test_korean_blackflow_confirmation_is_specific_and_explicit(self):
        self.check_js(r'''
        globalThis.state = {profile:{adb:{client_type:'YoStarKR'}}};
        const p = {theme:'BlackFlow'};
        assert.match(render(p), /默认关闭/);
        assert.equal($('kr_blackflow_enabled').checked,false);
        assert.deepEqual(edit(p,{}),{});
        assert.deepEqual(edit(p,{kr_blackflow_enabled:true}),{kr_blackflow_enabled:true});
        assert.match(render({...p,kr_blackflow_enabled:true},true), /v6.24.0/);
        render({...p,kr_blackflow_enabled:'true'});
        assert.equal($('kr_blackflow_enabled').checked,false);
        render({theme:'Sami'});
        assert.equal($('kr_blackflow_enabled'),null);
        for (const client of ['Official','Bilibili','YoStarJP','YoStarEN','txwy']) {
          state.profile.adb.client_type=client;
          render(p);
          assert.equal($('kr_blackflow_enabled'),null);
        }
        ''')

    def test_blackflow_modes_preparation_and_rewards(self):
        self.check_js(r'''
        const basic = {theme:'BlackFlow',mode:0,difficulty:6};
        render(basic,true); assert.ok($('blackflow_strategy') && !$('blackflowAnimal0'));
        assert.throws(()=>edit(basic,{blackflow_strategy:'burn_with_investment'},true),/显式开启投资/);
        const animal = {...basic,...edit(basic,{paramRoguelikeStrategy:'刷襁褓动物'})};
        assert.equal(animal.mode,30001); assert.equal(animal.blackflow_cultivation_target,'swaddled_cat');
        render(animal,true); assert.ok($('blackflow_cultivation_target') && !$('blackflow_strategy'));
        const p={...basic,...edit(basic,{paramRoguelikeStrategy:roguelikeStrategyOptions('黑流树海').at(-1)})};
        assert.equal(p.mode,30003); assert.deepEqual(p.blackflow_start_animals,[]); assert.equal(p.blackflow_start_rewards,0);
        render({...p,difficulty:5},true); assert.ok($('blackflow_start_utopia').disabled);
        assert.ok(!$('blackflow_strategy') && $('blackflowReward6').disabled && !$('prepOper0'));
        assert.deepEqual(edit(p,{blackflowPreparationOverride:true},true),{collectible_mode_core_char_list:[]});
        const prep = {...p,collectible_mode_core_char_list:[],blackflow_start_animals:[BLACKFLOW_SERPENT]};
        assert.deepEqual(edit(prep,{blackflowPreparationOverride:false},true),{collectible_mode_core_char_list:null});
        assert.deepEqual(edit(prep,{prepOper0:'机械师'},true).collectible_mode_core_char_list,[{name:'机械师',use_support:false}]);
        assert.throws(()=>edit(prep,{blackflowAnimal1:BLACKFLOW_SERPENT},true),/羽蛇/);
        assert.equal(edit(prep,{blackflowReward11:true,blackflowReward0:true},true).blackflow_start_rewards,2049);
        assert.throws(()=>edit({...prep,blackflow_start_rewards:64},{blackflowAnimal0:''},true),/羽蛇/);
        const utopia = {...p,...edit(p,{blackflow_start_utopia:true},true)};
        assert.equal(new Set(utopia.blackflow_start_reward_priority).size,12);
        assert.deepEqual(edit(utopia,{},true),{});
        assert.throws(()=>edit(utopia,{paramRoguelikeDifficulty:'5'}),/实托邦/);
        for(const value of ['', '坏值','天马','pegasus\n襁褓天马']) assert.throws(()=>edit(utopia,{blackflowPriority:value},true));
        assert.deepEqual(edit(utopia,{blackflowPriority:'襁褓天马\n空间租赁'},true).blackflow_start_reward_priority,['pegasus','space_lease']);
        const partial = {...utopia,blackflow_start_reward_priority:['space_lease','pegasus']};
        const markup = render(partial,true);
        assert.match(markup,/1\. 空间租赁/);
        assert.match(markup,/2\. 襁褓天马/);
        assert.equal((markup.match(/data-reward-key=/g)||[]).length,2);
        assert.deepEqual(edit(partial,{},true),{});
        assert.ok($('blackflowReward6').disabled);
        assert.match(render(prep,true),/下一局支援增加一个随机蓝色/);
        assert.match(render(animal,true),/初始源石锭 \+5/);
        assert.match(markup,/花费 6 源石锭/);
        assert.equal(blackFlowPriorityRows(['pegasus','pegasus']),'');
        assert.equal(blackFlowPriorityRows(['<img src=x>']),'');
        const bad = render({...utopia,blackflow_start_reward_priority:['</textarea><img src=x>']},true);
        assert.ok(!bad.includes('<img') && bad.includes('id="rogue-priority-text" open'));
        assert.equal((render({...p,blackflow_start_utopia:true},true).match(/data-reward-key=/g)||[]).length,0);
        ''')

    def test_production_editor_rename_and_shortcuts(self):
        self.check_js(r'''
        vm.runInThisContext(fs.readFileSync('web/views/basement/taskEditor.js','utf8'));
        const p = {theme:'Sarkaz',mode:'1',strategy:'刷等级',starts_count:'7',core_char:'芬',operator:'旧',
                   squad:'后勤分队',start_with_seed:'Test_1', seed:'other',stop_when_level_max:false};
        const task = {type:'Roguelike',id:'rogue',params:structuredClone(p),name:'old'};
        const state = {profile:{tasks:[task]},selectedTask:0,currentView:'basement'};
        const isProfileEditingLocked = () => false;
        for (const tab of [false,true]) {
          render(p,tab);
          Object.assign(fields, {taskIdInput:{value:'rogue'},taskNameInput:{value:'new'},taskTypeInput:{value:'Roguelike'},taskStrategyInput:{value:'{}'}});
          collectTaskEditor(task);
          assert.equal(task.name,'new'); assert.deepEqual(task.params,p);
        }
        let saved = 0;
        const scheduleSave = () => saved++, renderTasks = () => {}, renderStageTips = () => {};
        const button = {dataset:{rogueAction:'starts-5'},closest:selector=>selector==='[data-rogue-action]'?button:null};
        fields.rogueForm = {contains:()=>true}; fields.rogueWarning = {};
        fields.paramRoguelikeStarts.focus = () => {};
        fields.paramRoguelikeStarts.dispatchEvent = () => onTaskEditorChange({target:fields.paramRoguelikeStarts});
        onTaskEditorClick({target:button});
        assert.equal(saved,1); assert.deepEqual(task.params,{...p,starts_count:5});
        ''')
