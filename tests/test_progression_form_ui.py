import shutil
import subprocess
import unittest
from pathlib import Path


@unittest.skipUnless(shutil.which("node"), "node is not available")
class ProgressionFormTest(unittest.TestCase):
    def run_js(self, body):
        script = r"""
        const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict');
        for (const file of ['web/tasks/index.js','web/tasks/progression.js'])
          vm.runInThisContext(fs.readFileSync(file,'utf8'),{filename:file});
        const operators = [{name:'甲',role:'Caster',names:{en:'Alpha'}}, {name:'甲',role:'Warrior'}, {name:'乙',role:'Medic'}];
        global.activeClientOptions = () => ({operators});
        global.escapeHtml = escapeHtmlFallback;
        const original = {name:'甲',role:'Caster',elite:2,skill_mastery:[0,3,0]};
        const task = {type:'OperProgress',params:{plans:[original]}};
        let rows = [], draft = null, saves = 0, locked = false, confirmed = true;
        const preview = {};
        function controls(plan) {
          const fields = {};
          for (const k of ['name','role','elite','skill_level']) fields[`[data-plan-field="${k}"]`] = {value:String(plan[k] ?? ''),focus(){}};
          for (const i of [0,1,2]) fields[`[data-plan-mastery="${i}"]`] = {value:String(plan.skill_mastery?.[i] ?? 0)};
          fields['[data-progress-status]'] = {classList:{toggle(){}}};
          fields['[data-progress-prerequisite]'] = {hidden:true};
          fields['[data-progress-action="commit"]'] = {};
          fields['[data-progress-matches]'] = {};
          return {querySelector:key=>fields[key],dataset:{progressDraft:'-1'}};
        }
        const host = {
          set innerHTML(markup){
            if (!markup) { draft=null; return; }
            // Simulate the submitted values of the actual controls rendered in the draft.
            draft=controls({});
            draft.dataset.progressDraft=markup.match(/data-progress-draft="(-?\d+)"/)[1];
            draft.querySelector('[data-plan-field="name"]').value=markup.match(/data-plan-field="name"[^>]*value="([^"]*)"/)[1];
            for (const [,key,options] of markup.matchAll(/<select (data-plan-[a-z]+="[^"]+")>(.*?)<\/select>/g))
              draft.querySelector(`[${key}]`).value=options.match(/value="([^"]*)" selected/)[1];
          },
          querySelector:key=>key==='[data-progress-draft]' ? draft : draft.querySelector(key)
        };
        const document = {
          querySelectorAll:()=>rows,
          querySelector:key=>({'[data-progression-preview]':preview,'[data-progress-draft]':draft,'[data-progress-draft-host]':host})[key]
        };
        const window={confirm:()=>confirmed};
        const selectedTask=()=>task, isProfileEditingLocked=()=>locked;
        const collectTaskForm=()=>{task.params=collectOperProgressParams();};
        const renderEditor=()=>{draft=null;rows=task.params.plans.map(controls);};
        const renderTasks=()=>{}, scheduleSave=()=>saves++, showError=e=>{throw e;};
        const click=(action,index=-1)=>editProgressPlans({dataset:{progressAction:action,planIndex:String(index)}});
        renderEditor();
        """
        result = subprocess.run(["node", "-e", script + body], cwd=Path(__file__).resolve().parents[1],
                                capture_output=True, text=True, encoding="utf-8", timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_render_search_preview_and_semantic_errors(self):
        self.run_js(r"""
        const markup = renderOperProgressGeneral(task.params,escapeHtml);
        for(const text of ['精英化 2 → 技能 2 专精 3','专精需要精二','自动合成','训练室占用','作战记录','制造站','凭证购买芯片助剂','data-oper-plan="0"','<option value="0" selected>不指定</option>'])
          assert.ok(markup.includes(text), text);
        assert.equal(progressionMatches(operators,'ALPH')[0].name,'甲');
        assert.equal(progressionMatches(operators,'近卫')[0].role,'Warrior');
        assert.match(progressionError({name:'甲',elite:1},[],operators),/同名/);
        assert.match(progressionError({name:'乙',elite:1,role:'Warrior'},[],operators),/不匹配/);
        assert.match(progressionError({name:'乙',skill_mastery:[0,0,0]},[],operators),/全零/);
        assert.equal(progressionError({name:'未知',skill_level:7},[],[]),'');
        rows[0].querySelector('[data-plan-field="skill_level"]').value='7';
        refreshProgressionPreview();
        assert.match(preview.innerHTML,/技能等级 7 → 技能 2 专精 3/);
        assert.equal(original.skill_level,undefined);
        assert.equal(collectOperProgressParams().plans[0].skill_level,7);
        """)

    def test_desktop_picker_orders_localized_names_and_keeps_saved_forms(self):
        self.run_js(r"""
        global.SETTINGS_STATE = {operatorLanguage:'en'};
        const hidden = ['char_002_amiya','char_1001_amiya2','char_1037_amiya3'].map((id,i)=>({
           id, name:'阿米娅',role:['Caster','Warrior','Medic'][i],rarity:5,names:{en:'Amiya'}}));
        operators.push(...hidden);
        Object.assign(operators[0],{rarity:4,id:'char_0'});
        Object.assign(operators[1],{rarity:6,id:'char_1',names:{en:'Zeta'}});
        Object.assign(operators[2],{rarity:6,id:'char_2',names:{en:'Beta'}});
        const before=JSON.stringify(operators);
        assert.deepEqual(progressionMatches(operators,''),[operators[2],operators[1],operators[0]]);
        assert.deepEqual(progressionMatches(operators,'Amiya'),[]);
        assert.deepEqual(progressionMatches(operators,' CHAR_1 '),[operators[1]]);
        const html=renderOperProgressGeneral(task.params,escapeHtml);
        assert.doesNotMatch(html,/阿米娅|Amiya/);
        assert.ok(html.indexOf('6★ Beta（乙）')<html.indexOf('6★ Zeta（甲）'));
        assert.equal(JSON.stringify(operators),before);
        const saved={name:'阿米娅',role:'Medic',elite:1};
        assert.deepEqual(parseProgressionBatch(JSON.stringify([saved]),[],operators),[saved]);
        click('add');click('pick',3);assert.equal(readProgressionRow(draft).name,'');
        click('pick',2);draft.querySelector('[data-plan-field="elite"]').value='1';click('commit');
        assert.deepEqual(task.params.plans[1],{name:'乙',role:'Medic',elite:1});
        operators[1].names.en='<img src=x>';
        assert.doesNotMatch(renderOperProgressGeneral(task.params,escapeHtml),/<img/);
        const more = Array.from({length:12},(_,i)=>({name:'Alpha'+i,role:'Medic',id:'char_0'+i,rarity:6}));
        for(const term of ['alpha','char_0']){
          const matches=progressionMatches([...more,...operators],term);
          assert.equal(matches.length,8);assert.equal(matches[0],operators[0]);
        }
        """)

    def test_virtual_units_cannot_shadow_an_obtainable_operator(self):
        self.run_js(r"""
        const real={id:'char_4025_aprot2',name:'暮落',role:'Tank',skill_count:2,names:{en:'Shalem'}};
        const temporary={...real,id:'char_512_aprot',is_virtual:true,names:{en:'Guest'}};
        const other={id:'char_508_aguard',name:'Sharp',is_virtual:true,role:'Warrior'};
        operators.splice(0,operators.length,temporary,other,real);
        const list=progressionOperators();
        assert.deepEqual(list,[real]);
        assert.deepEqual(progressionMatches(list,'Guest'),[]);
        assert.deepEqual(progressionMatches(list,'Shalem'),[real]);
        assert.match(progressionError({name:'暮落',skill_mastery:[0,0,1]},[],list),/不存在的技能/);
        assert.throws(()=>parseProgressionBatch('[{"name":"Sharp","elite":1}]',[],list),/不匹配/);
        assert.deepEqual(parseProgressionBatch('[{"name":"Shalem","elite":1}]',[],list),
                         [{name:'暮落',role:'Tank',elite:1}]);
        assert.equal(operators.length,3);
        """)

    def test_mastery_adjustments_are_explicit_and_draft_only(self):
        self.run_js(r"""
        const old={...original,skill_level:5,skill_mastery:[1,2,3]};
        const saved=JSON.stringify(old);
        task.params.plans=[old];renderEditor();
        assert.match(progressionPreview([old],operators,escapeHtml),/技能目标低于 7 级/);
        assert.equal(progressionSkillConflict(original),false);
        assert.equal(progressionSkillConflict({...old,skill_mastery:[0,0,0]}),false);
        click('edit',0);
        const notice=()=>draft.querySelector('[data-progress-prerequisite]');
        assert.equal(notice().hidden,false);
        locked=true;click('raiseSkill');locked=false;
        assert.equal(readProgressionRow(draft).skill_level,5);
        click('raiseSkill');assert.ok(notice().hidden);
        assert.deepEqual(readProgressionRow(draft),{...old,skill_level:7});
        click('clearMastery');assert.deepEqual(readProgressionRow(draft).skill_mastery,[1,2,3]);
        click('cancel');assert.equal(JSON.stringify(task.params.plans[0]),saved);
        assert.equal(saves,0);
        click('edit',0);click('clearMastery');
        assert.ok(notice().hidden);
        assert.equal(JSON.stringify(task.params.plans[0]),saved);
        assert.equal(readProgressionRow(draft).skill_mastery,undefined);
        click('commit');assert.equal(task.params.plans[0].skill_level,5);
        assert.equal(task.params.plans[0].skill_mastery,undefined);
        assert.equal(saves,1);assert.equal(JSON.stringify(old),saved);
        """)

    def test_missing_client_does_not_apply_another_clients_slots(self):
        self.run_js(r"""
        UI_OPTIONS={by_client:{Official:{operators:[{name:'乙',role:'Medic',skill_count:0}]}}};
        global.state={profile:{adb:{client_type:'YoStarEN'}}};
        const goal={name:'乙',role:'Medic',skill_mastery:[0,0,1]};
        assert.deepEqual(progressionOperators(),[]);
        assert.equal(progressionError(goal,[],progressionOperators()),'');
        assert.throws(()=>parseProgressionBatch(JSON.stringify([goal]),[],progressionOperators()),/目录/);
        state.profile.adb.client_type='Official';
        assert.match(progressionError(goal,[],progressionOperators()),/不存在的技能/);
        """)

    def test_slot_limits_follow_role_preserve_old_values_and_block_invalid_import(self):
        self.run_js(r"""
        operators[0].skill_count=3;operators[1].skill_count=2;operators[2].skill_count=0;
        const third={name:'甲',role:'Warrior',elite:1,skill_mastery:[0,0,3]};
        assert.match(progressionError(third,[],operators),/不存在的技能/);
        assert.equal(progressionError({...third,role:'Caster'},[],operators),'');
        assert.throws(()=>parseProgressionBatch(JSON.stringify([third]),[],operators),/第 1 行.*不存在的技能/);
        const markup=renderOperProgressGeneral({plans:[third]},escapeHtml);
        assert.match(markup,/请清除旧值/);assert.doesNotMatch(markup,/data-plan-mastery="2" disabled/);
        assert.match(markup,/value="3" selected>专三/);
        rows=[controls(third)];
        assert.deepEqual(collectOperProgressParams({plans:[third]}).plans,[third]);
        renderEditor();click('add');click('pick',2);
        const slot=i=>draft.querySelector('[data-plan-mastery="'+i+'"]');
        assert.ok([0,1,2].every(i=>slot(i).disabled));
        click('pick',0);assert.ok([0,1,2].every(i=>!slot(i).disabled));
        slot(2).value='3';click('pick',1);
        assert.equal(slot(2).value,'3');assert.equal(slot(2).disabled,false);
        assert.ok(draft.querySelector('[data-progress-action="commit"]').disabled);
        slot(2).value='0';slot(1).value='2';refreshProgressionPreview();
        assert.ok(slot(2).disabled);assert.ok(!slot(1).disabled);click('commit');
        assert.deepEqual(task.params.plans[1],{name:'甲',role:'Warrior',skill_mastery:[0,2,0]});
        for (const count of [undefined,null,true,-1,4,'2']) {
          operators[1].skill_count=count;assert.equal(progressionSkillCount(third,operators),3);
        }
        """)

    def test_desktop_json_import_normalizes_names_short_mastery_and_omitted_fields(self):
        self.run_js(r"""
        const source = [{name:'  ALPHA ',role:'Unknown',elite:0,skill_level:7,skill_mastery:[0,3]},
                        {name:'乙',role:null,elite:2,skill_level:null,skill_mastery:[]}];
        const plans = parseProgressionBatch(JSON.stringify(source),[],operators);
        assert.deepEqual(plans,[{name:'甲',role:'Caster',skill_level:7,skill_mastery:[0,3,0]},
                                {name:'乙',role:'Medic',elite:2}]);
        assert.deepEqual(parseProgressionBatch(progressionExport(plans,operators),[],operators),plans);
        assert.throws(()=>progressionExport([{...plans[0],secret:'not-for-export'}],operators),/不支持/);
        assert.throws(()=>progressionExport([],operators),/暂无/);
        assert.throws(()=>parseProgressionBatch('[]',[],[]),/目录/);
        for(const row of [{name:'甲',elite:1},{name:'Alpha',role:'Medic',elite:1},{name:'乙',skill_level:1},
                          {name:'乙',elite:true},{name:'乙',elite:0},{name:'乙',skill_mastery:[1,0,0,3]},
                          {name:'乙',elite:1,secret:'xxx'}, {name:'et',elite:1}, null]){
          assert.throws(()=>parseProgressionBatch(JSON.stringify([row]),[],operators),/第 1 行/);
        }
        """)

    def test_fold_plan_cards_without_touching_form_or_draft(self):
        self.run_js(r"""
        const markup = renderOperProgressGeneral(task.params,escapeHtml);
        assert.match(markup,/<details data-oper-plan="0" open>/);
        assert.match(markup,/计划 1 · 甲（术师） · 精英化 2 → 技能 2 专精 3/);
        assert.match(markup,/全部折叠/);assert.match(markup,/全部展开/);
        assert.doesNotMatch(renderOperProgressGeneral({plans:[]},escapeHtml),/全部折叠/);
        assert.match(progressionCaption(null,2,operators),/计划 3 · 需复核/);
        global.SETTINGS_STATE = {operatorLanguage:'en'};
        assert.match(progressionCaption(original,0,operators),/Alpha/);
        assert.doesNotMatch(progressionCaption({...original,role:'Warrior'},0,operators),/Alpha/);
        operators[0].names.en='<img>';
        assert.doesNotMatch(renderOperProgressGeneral(task.params,escapeHtml),/<img>/);
        const caption={}, get=rows[0].querySelector;
        rows[0].querySelector=key=>key==='summary'?caption:get(key);
        click('add');
        draft.querySelector('[data-plan-field="name"]').value='待选';
        get('[data-plan-field="elite"]').value='1';refreshProgressionPreview();
        assert.match(caption.textContent,/精英化 1/);
        const pending=draft;
        click('collapse');assert.equal(rows[0].open,false);
        assert.equal(collectOperProgressParams().plans[0].elite,1);
        click('expand');assert.equal(rows[0].open,true);
        assert.equal(draft,pending);assert.equal(readProgressionRow(draft).name,'待选');
        assert.equal(task.params.plans[0].elite,2);assert.equal(saves,0);
        """)

    def test_batch_duplicate_or_bad_last_row_does_not_apply_prefix(self):
        self.run_js(r"""
        const first = {name:'乙',skill_level:2};
        const before = JSON.stringify(task.params);
        for (const row of [first, original, {name:'Alpha',elite:1}, {name:'<img>',role:'Medic',elite:1}]) {
          assert.throws(()=>parseProgressionBatch(JSON.stringify([first,row]),task.params.plans,operators),/第 2 行/);
        }
        for (const text of ['[]','{}','["unterminated','null','x'.repeat(262145)]) {
          assert.throws(()=>parseProgressionBatch(text,task.params.plans,operators));
        }
        assert.equal(JSON.stringify(task.params),before);
        assert.equal(saves,0);
        """)

    def test_malformed_old_values_and_unknown_fields_survive_other_edits(self):
        self.run_js(r"""
        const raw={plans:[{name:'旧',elite:'2'},null,{name:'<img src=x>',skill_mastery:[1,2]},
          {name:'乙',skill_level:4},{name:'甲',role:'Caster',elite:1,skill_mastery:[0,0,0]}],enable:false,'<b>':2};
        const before=JSON.stringify(raw);
        const html=renderOperProgressGeneral(raw,escapeHtml);
        assert.ok(!html.includes('<img') && !html.includes('<b>'));
        assert.match(html,/已保留原值/);
        assert.match(html,/不支持的旧字段/);
        rows=raw.plans.map(p=>controls(p||{}));
        assert.deepEqual(collectOperProgressParams(raw),raw);
        rows[3].querySelector('[data-plan-field="elite"]').value='1';
        const changed=collectOperProgressParams(raw);
        assert.deepEqual(changed.plans[3],{name:'乙',elite:1,skill_level:4});
        assert.deepEqual(changed.plans[4].skill_mastery,[0,0,0]);
        assert.equal(JSON.stringify(raw),before);
        assert.deepEqual(collectOperProgressParams({plans:null}),{plans:null});
        assert.match(renderOperProgressGeneral({plans:null},escapeHtml),/不是列表/);
        rows[3].querySelector('[data-plan-field="name"]').value='甲';
        assert.throws(()=>collectOperProgressParams(raw),/重复/);
        """)

    def test_drafts_duplicate_checks_reorder_removal_and_lock(self):
        self.run_js(r"""
        click('copy',0);
        assert.ok(draft.querySelector('[data-progress-action="commit"]').disabled);
        assert.throws(()=>click('commit'),/重复/);
        assert.equal(saves,0);
        click('pick',2);
        assert.equal(draft.querySelector('[data-plan-field="role"]').value,'Medic');
        click('commit');
        assert.deepEqual(task.params.plans[1],{...original,name:'乙',role:'Medic'});
        assert.notEqual(task.params.plans[1].skill_mastery,original.skill_mastery);
        click('up',1); assert.equal(task.params.plans[0].name,'乙');
        click('down',0); assert.equal(task.params.plans[0].name,'甲');
        click('edit',1); click('pick',1); click('commit');
        assert.equal(task.params.plans[1].role,'Warrior');
        click('add'); click('pick',2);
        assert.throws(()=>click('commit'),/至少指定/);
        draft.querySelector('[data-plan-mastery="0"]').value='2';
        click('commit');
        assert.deepEqual(task.params.plans[2],{name:'乙',role:'Medic',skill_mastery:[2,0,0]});
        click('add'); click('cancel'); assert.equal(saves,5);
        confirmed=false; click('clear'); click('remove',0);
        confirmed=true; locked=true; click('clear'); click('down',0);
        locked=false; click('remove',-1); click('up',0); click('down',2);
        assert.equal(saves,5);
        click('remove',1); assert.equal(task.params.plans.length,2);
        click('clear'); assert.deepEqual(task.params.plans,[]); assert.equal(saves,7);
        """)
