"""Run the production, unbundled Copilot modules with no real browser storage, clipboard or transport."""
import shutil
import subprocess
import unittest
from pathlib import Path


HARNESS = r"""
const fs=require('node:fs'),vm=require('node:vm');
const storage=new Map();
const context=vm.createContext({window:{},document:{getElementById:()=>null,querySelector:()=>null},navigator:{},
  localStorage:{getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v)},assert:require('node:assert/strict'),
  AbortController,TextDecoder,TextEncoder,setTimeout,clearTimeout});
for(const file of ['core/storage','core/state','core/api','views/basement/profiles',
    ...['listEditor','formation','sources','review','index'].map(name=>'views/copilot/'+name)]) {
  vm.runInContext(fs.readFileSync('web/'+file+'.js','utf8'), context,{filename:file});
}
const input=fs.readFileSync(0,'utf8');
vm.runInContext('(async()=>{'+input+'})()',context).then(()=>console.log('done'),error=>{console.error(error);process.exitCode=1});
"""

SETUP = r"""
const s=COPILOT_STATE, calls=[], notices=[];
Object.assign(state,{currentView:'copilot',profile:{name:'demo',adb:{client_type:'Official'}},runnerState:'Idle',
                    runnerStartToken:'c'.repeat(32),runnerStatusReady:true});
profileSession={name:'demo',tag:'"'+'a'.repeat(64)+'"',savedVersion:0,pending:0};
showNotice=msg=>notices.push(msg);
const realRender=renderCopilotView;
renderCopilotView=()=>{};
globalThis.isRunnerBusy=(value=state.runnerState)=>BUSY_RUNNER_STATES.has(value);
const defer=()=>{let resolve; const promise=new Promise(ok=>resolve=ok); return {resolve,promise}};
const source=(name)=>({ok:true,path:`/${name}.json`,info:{stage_name:name,operation_type:'Copilot'}});
const row={stage:'1-7',actions:2,operators:[{name:'甲',skill:0}],choices:[],groups:0,stage_names:[],
           direct_inputs:0,set_locations:0,duplicate:false,fingerprint:'e'.repeat(12)};
const job={profile_name:'demo',task_type:'Copilot',filename:'/a.json'};
const plan={profile_name:'demo',task_type:'Copilot',client_type:'Official',plan_id:'a'.repeat(64),rows:[row],settings:{}};
s.filename=job.filename;
function panel(){
  return copilotReview={dialog:{open:true},session:profileSession,tag:profileSession.tag,version:0,
    generation:runnerStartGeneration,body:JSON.stringify(job),status:{},start:{disabled:false},consent:{checked:true},plan};
}
"""


@unittest.skipUnless(shutil.which('node'), 'Node.js required')
class CopilotReviewTest(unittest.TestCase):
    def js(self, body):
        result = subprocess.run(['node', '-e', HARNESS], input=SETUP + body, encoding='utf-8',
                                capture_output=True, cwd=Path(__file__).resolve().parents[1], timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        self.assertEqual(result.stdout.strip(), 'done')

    def test_map_and_video_use_only_the_current_job_and_known_hosts(self):
        self.js(r"""
          Object.assign(s,{resolvedFor:s.filename,resolvedInfo:{stage_name:'main_01-07',operation_type:'Copilot',
            details:'见 https://other.invalid/video/bv1AbCdEfGh9/?p=12&ref=private <img>'}});
          const html=renderCopilotLinks();
          assert.ok(html.includes('https://map.ark-nights.com/map/main_01-07?coord_override=maa'));
          assert.ok(html.includes('https://www.bilibili.com/video/BV1AbCdEfGh9/?p=12"'));
          assert.equal((html.match(/rel="noopener noreferrer"/g)||[]).length,3);
          assert.doesNotMatch(html,/other.invalid|private|<img>/);
          for(const key of ['resolveBusy','resolveError','resolvedSet']) {
            s[key]=true;
            assert.doesNotMatch(renderCopilotLinks(),/main_01|bilibili/);
            s[key]=null;
          }
          s.filename='other.json';
          assert.doesNotMatch(renderCopilotLinks(),/main_01|bilibili/);
          s.filename=s.resolvedFor;s.tab=1;
          assert.doesNotMatch(renderCopilotLinks(),/main_01|bilibili/);
          Object.assign(s.resolvedInfo,{operation_type:'SSSCopilot',stage_name:'保全',details:'攻略 AV233?p=2'});
          assert.ok(renderCopilotLinks().includes('/map/'+encodeURIComponent('保全')+'?coord_override=maa'));
          assert.match(renderCopilotLinks(),/video\/av233\/\?p=2"/);
          resetCopilotResolve();
          assert.doesNotMatch(renderCopilotLinks(),/\/map\/|bilibili/);
        """)

    def test_document_text_never_supplies_a_link_or_unchecked_map_path(self):
        self.js(r"""
          Object.assign(s,{resolvedFor:s.filename,resolvedInfo:{stage_name:'../../bad?next=secret',operation_type:'Copilot'}});
          for(const text of ['javascript:alert(1)','https://other.invalid','Xav123', 'bv12345678901', 'av0','av123x']) {
            s.resolvedInfo.details=text;
            const links=renderCopilotLinks();
            assert.ok(links.includes('/areas?coord_override=maa'));
            assert.doesNotMatch(links,/bilibili|other.invalid|secret|javascript/);
          }
          s.resolvedInfo.details='av123/?p=4&redirect=https://other.invalid av777';
          assert.match(renderCopilotLinks(),/video\/av123\/\?p=4"/);
          assert.doesNotMatch(renderCopilotLinks(),/redirect|other.invalid|av777/);
        """)

    def test_legacy_display_name_never_becomes_navigation_and_modes_stay_separate(self):
        self.js(r"""
          MaaStorage.writeObject(COPILOT_STORAGE_KEY,{tab:0,tasks:[{name:'old-label.json',path:'a.json',raid:true},
            {name:'bad',path:'',checked:false}],useCopilotList:true,launching:true,resolvedPath:'wrong.json'});
          Object.assign(s,restoreCopilotState());
          assert.equal(s.launching,false);assert.equal(s.resolvedPath,'');
          assert.deepEqual(copilotStartPayload().copilot_list,[{filename:'a.json',is_raid:true}]);
          s.tasks[1].checked=true;assert.throws(copilotStartPayload,/路径/);s.tasks[1].checked=false;
          s.taskName='1-7';addCopilotTask(false);persistCopilotState();
          const saved=restoreCopilotState();assert.equal(saved.tasks[2].nav,'1-7');
          assert.equal(copilotStartPayload().copilot_list[1].nav_name_override,'1-7');
          setCopilotTab(2);assert.throws(copilotStartPayload,/勾选/);assert.equal(s.filename,'');s.filename='/a.json';addCopilotTask(true);
          assert.deepEqual(copilotStartPayload(),{profile_name:'demo',task_type:'ParadoxCopilot',list:['/a.json']});
          setCopilotTab(0);assert.equal(s.tasks.length,3);
          setCopilotTab(25);assert.equal(s.tab,0);
        """)

    def test_only_effective_options_are_sent_and_no_numeric_fallback(self):
        self.js(r"""
          Object.assign(s,{form:true,addTrust:true,ignoreRequirements:true,loop:true,loopTimes:'3',useSinglePotion:true,
            useFormation:true,formationIndex:'4',useSupportUnit:true,supportUsage:'3',supportUnitName:'ignored',
            addUserAdditional:true,userAdditional:'甲，０；乙,3\n丙'});
          assert.deepEqual(copilotStartPayload(),{...job,formation:true,formation_index:4,support_unit_usage:3,
            add_trust:true,ignore_requirements:true,loop_times:3,use_sanity_potion:true,
            user_additional:[{name:'甲',skill:0},{name:'乙',skill:3},{name:'丙',skill:0}]});
          s.supportUsage='2';s.supportUnitName='  ';assert.throws(copilotStartPayload,/干员/);
          s.supportUnitName='指定';assert.equal(copilotStartPayload().support_unit_name,'指定');
          s.form=false;assert.deepEqual(copilotStartPayload(),{...job,use_sanity_potion:true,loop_times:3});
          for(const value of ['0','',1.5,'1e3',10000]){s.loopTimes=value;assert.throws(copilotStartPayload,/整数/)}
          s.loopTimes=4;setCopilotTab(1);s.filename='/a.json';assert.deepEqual(copilotStartPayload(),{...job,task_type:'SSSCopilot',loop_times:4});
          setCopilotTab(2);s.filename='/a.json';assert.deepEqual(copilotStartPayload(),{...job,task_type:'ParadoxCopilot'});
          for(const text of ['甲,','甲,2,3','甲,1.5','甲,4','Ａ;A','x,1;x,2','a\u202e',',1',Array.from({length:13},(_,i)=>`甲${i}`).join(';')]){
            assert.throws(()=>parseUserAdditional(text));
          }
        """)

    def test_changed_or_cleared_input_rejects_late_resolution_before_debounce(self):
        self.js(r"""
          const waiting=defer();api=(path,opts)=>{calls.push(opts);return waiting.promise};
          s.filename='maa://1';const first=triggerCopilotResolve(s.filename);
          s.filename='maa://12';scheduleCopilotResolve();assert.equal(calls[0].signal.aborted,true);
          waiting.resolve(source('wrong'));await first;
          assert.equal(s.resolvedPath,'');assert.equal(s.resolveBusy,false);assert.throws(copilotStartPayload,/解析/);
          assert.equal(calls.length,1); // typing another code is not permission to download it
          api=async()=>source('right');await triggerCopilotResolve(s.filename);
          assert.equal(s.filename,'maa://12');assert.equal(copilotStartPayload().filename,'/right.json');
          s.filename='';scheduleCopilotResolve();assert.throws(copilotStartPayload,/请选择/);
          const old=defer();api=()=>old.promise;s.filename='maa://99';const late=triggerCopilotResolve(s.filename);
          leaveCopilotView();old.resolve(source('late'));await late;assert.equal(s.resolvedInfo,null);
        """)

    def test_set_index_preview_does_not_append_and_import_uses_the_confirmed_ids_only(self):
        self.js(r"""
          const index={ok:true,set_id:42,name:'<img src=x>',copilot_ids:[9,8,9]};
          api=async(url,opts)=>{
            const code=JSON.parse(opts.body).code;calls.push([url,code]);
            if(url==='/api/copilot/set')return index;
            const member=source(code.slice(7));member.info.upstream_id=9;member.info.difficulty=2;
            return member;
          };
          s.filename='prts://s42';scheduleCopilotResolve();
          assert.equal(calls.length,0);assert.equal(s.resolveBusy,false);
          await triggerCopilotResolve(s.filename);
          assert.deepEqual(calls,[['/api/copilot/set','prts://s42']]);
          assert.equal(s.tasks.length,0);assert.equal(s.useCopilotList,false);
          assert.doesNotMatch(renderCopilotInfoBlock(),/<img/);assert.match(renderCopilotInfoBlock(),/1 个重复编号/);
          assert.throws(copilotFilePath,/作业集/);assert.throws(copilotStartPayload,/尚未加入/);
          assert.equal(restoreCopilotState().resolvedSet,undefined);
          s.useCopilotList=true;s.importDeclaredDifficulty=true;
          index.copilot_ids[0]=77;
          await runCopilotAction('importSet');
          assert.deepEqual(calls.slice(1).map(c=>c[1]),['prts://9','prts://8','prts://9']);
          assert.match(s.batchNotice,/第 2 份.*编号/);assert.equal(s.resolvedSet,null);
          assert.deepEqual(copilotStartPayload().copilot_list,Array(2).fill({filename:'/9.json',is_raid:true}));
          assert.ok(!s.launching && !copilotReview);
        """)

    def test_set_paste_cancel_and_stale_response_cannot_restore_a_previous_selection(self):
        self.js(r"""
          const index={ok:true,set_id:10,name:'demo',copilot_ids:[33,34]};
          const waiting=defer();let signal;
          api=(url,opts)=>{calls.push(url);signal=opts.signal;return waiting.promise};
          s.filename='s10';const loading=triggerCopilotResolve(s.filename);
          s.filename='s20';scheduleCopilotResolve();waiting.resolve(index);await loading;
          assert.equal(signal.aborted,true);assert.equal(s.resolvedSet,null);
          navigator.clipboard={readText:async()=>'PRTS://S10'};
          api=async(url)=>{calls.push(url);return index};
          await runCopilotAction('pasteSet');
          const stale=s.resolvedSet;assert.equal(stale.id,10);
          await runCopilotAction('dismissSet');assert.equal(s.resolvedSet,null);
          await importCopilotSources(null,true,stale);assert.equal(calls.length,2);
          await runCopilotAction('pasteTask');assert.equal(s.resolvedSet.id,10);
          const member=defer();
          api=(url,opts)=>{calls.push(url);signal=opts.signal;return member.promise};
          const pending=runCopilotAction('importSet');assert.ok(copilotBatch);
          stopCopilotImport();assert.ok(signal.aborted);
          member.resolve({...source('33'),info:{upstream_id:33}});await pending;
          assert.equal(s.tasks.length,0);assert.equal(calls.length,4);
          assert.equal(s.resolvedSet,null);assert.ok(!copilotBatch);
          setCopilotTab(2);s.filename='s10';await triggerCopilotResolve('s10');
          assert.match(s.resolveError,/主线/);assert.equal(calls.length,4);
        """)

    def test_set_preview_validates_limits_and_rejects_overflow_before_member_requests(self):
        self.js(r"""
          s.filename='s1';
          for(const ids of [[],[true],[1,null],[1,'2'],[1,0],Array(65).fill(1)]){
            api=async()=>({ok:true,set_id:1,copilot_ids:ids});await triggerCopilotResolve('s1');
            assert.ok(s.resolveError);assert.equal(s.resolvedSet,null);
          }
          api=async()=>({ok:true,set_id:2,copilot_ids:[1]});await triggerCopilotResolve('s1');
          assert.equal(s.resolvedSet,null);
          api=async(url)=>{calls.push(url);return {ok:true,set_id:1,copilot_ids:[1,2]}};
          s.tasks=Array.from({length:63},()=>({path:'/x.json',checked:true}));
          await triggerCopilotResolve('s1');await runCopilotAction('importSet');
          assert.match(notices.pop(),/64/);assert.equal(s.tasks.length,63);
          assert.deepEqual(calls,['/api/copilot/set']);assert.ok(s.resolvedSet);
          leaveCopilotView();assert.equal(s.resolvedSet,null);
        """)

    def test_file_drop_confirms_before_reading_and_uses_the_right_destination(self):
        self.js(r"""
          const file={name:'A.JSON',size:2,arrayBuffer:async()=>{calls.push('read');return new TextEncoder().encode('{}')}};
          const second={...file,name:'b.json'}, prompts=[];
          api=async(path,options)=>{
            const body=JSON.parse(options.body);
            calls.push(path);
            if(path==='/api/copilot/upload') return {ok:true,path:'/'+body.name};
            if(path==='/api/copilot/resolve') return {ok:true,path:body.code,info:{operation_type:s.tab===1?'SSSCopilot':'Copilot'}};
            assert.fail(path);
          };
          window.confirm=msg=>{prompts.push(msg);return false;};
          s.useCopilotList=s.importDeclaredDifficulty=true;
          await confirmCopilotDrop([file,second]);
          assert.match(prompts[0],/2 份 JSON.*4 字节/);
          assert.match(prompts[0],/作业列表/);
          assert.equal(s.importDeclaredDifficulty,true);
          assert.equal(s.filename,job.filename);
          assert.deepEqual(calls,[]);
          window.confirm=msg=>{prompts.push(msg);return true;};
          s.useCopilotList=s.importDeclaredDifficulty=false;
          await confirmCopilotDrop([file]);
          assert.match(prompts.at(-1),/替换当前输入/);
          assert.equal(s.filename,'/A.JSON');
          assert.deepEqual(calls,['read','/api/copilot/upload','/api/copilot/resolve']);
          await confirmCopilotDrop([second,file]);
          assert.deepEqual(s.tasks.map(t=>t.path),['/b.json','/A.JSON']);
          assert.ok(s.useCopilotList);
          s.tab=1;s.useCopilotList=false;s.tasks=[];
          await confirmCopilotDrop([file,second]);
          assert.match(prompts.at(-1),/作业收藏/);
          assert.equal(s.tasks.length,2);assert.equal(s.useCopilotList,false);
        """)

    def test_unsupported_or_busy_drops_cannot_upload_or_change_selection(self):
        self.js(r"""
          const file={name:'good.json',size:2*1024*1024};
          window.confirm=()=>assert.fail('unexpected confirmation');
          api=()=>assert.fail('unexpected upload');
          for(const files of [[],Array(65).fill(file),Array(9).fill(file),[{...file,size:0}],
              [{...file,size:file.size+1}],[file,{...file,name:'bad.txt'}]]) await confirmCopilotDrop(files);
          s.tasks=Array(64).fill({path:'old.json'});s.useCopilotList=true;
          await confirmCopilotDrop([file]);
          assert.equal(notices.length,7);
          assert.equal(s.filename,job.filename);assert.equal(s.tasks.length,64);
          s.tasks=[];s.resolveBusy=true;await confirmCopilotDrop([file]);
          s.resolveBusy=false;s.idle=false;await confirmCopilotDrop([file]);
          assert.equal(notices.length,7);
        """)

    def test_batch_lock_cancellation_and_file_limits_use_fakes(self):
        self.js(r"""
          const wait=defer();api=async(url,opts)=>{calls.push(url);return wait.promise};
          const file={name:'a.json',size:2,arrayBuffer:async()=>new TextEncoder().encode('{}')};
          const loading=importCopilotSources([file,file],true);await Promise.resolve();await Promise.resolve();
          assert.ok(copilotEditingLocked());setCopilotTab(1);assert.equal(s.tab,0);
          await runCopilotAction('start');assert.equal(copilotReview,null);
          stopCopilotImport();wait.resolve(source('stale'));await loading;
          assert.equal(s.tasks.length,0);assert.deepEqual(calls,['/api/copilot/upload']);
          await importCopilotSources(Array(65).fill(file),true);assert.match(s.batchNotice,/64/);
          await importCopilotSources(Array(9).fill({...file,size:2*1024*1024}),true);assert.match(s.batchNotice,/16 MiB/);
          await importCopilotSources([{...file,size:2*1024*1024+1}],true);assert.match(s.batchNotice,/第 1 份/);
          assert.equal(calls.length,1);assert.equal(copilotEditingLocked(),false);
        """)

    def test_declared_difficulty_import_is_one_shot_and_keeps_normal_then_raid(self):
        self.js(r"""
          Object.assign(s,{useCopilotList:true,importDeclaredDifficulty:true});
          navigator.clipboard={readText:async()=>'0;1;2;3;4'};
          api=async(url,opts)=>{
            const code=JSON.parse(opts.body).code,res=source(code);
            res.info.difficulty=+code;calls.push(url);return res;
          };
          await runCopilotAction('pasteSet');
          assert.deepEqual(s.tasks.map(t=>[t.name,t.raid]),[['0',false],['1',false],['2',true],['3',false],['3',true]]);
          assert.match(s.batchNotice,/添加普通 3 条、突袭 2 条.*第 5 份/);
          assert.equal(s.importDeclaredDifficulty,false);
          assert.equal(restoreCopilotState().importDeclaredDifficulty,undefined);
          assert.deepEqual(copilotStartPayload().copilot_list.slice(-2),[
            {filename:'/3.json',is_raid:false},{filename:'/3.json',is_raid:true}]);
          navigator.clipboard.readText=async()=>'3';
          await runCopilotAction('pasteSet');
          assert.equal(s.tasks.length,6);assert.equal(s.tasks.at(-1).raid,false);
          s.importDeclaredDifficulty=true;setCopilotTab(2);
          assert.equal(s.importDeclaredDifficulty,false);
          await runCopilotAction('pasteSet');
          assert.deepEqual(copilotStartPayload().list,['/3.json']);
          assert.ok(calls.every(url=>url==='/api/copilot/resolve'));
        """)

    def test_declared_difficulty_never_splits_a_pair_at_the_limit_or_overrides_manual_choice(self):
        self.js(r"""
          const tasks=Array.from({length:63},()=>({name:'A',path:'/a.json',checked:true}));
          Object.assign(s,{useCopilotList:true,importDeclaredDifficulty:true,tasks});
          navigator.clipboard={readText:async()=>'3;2'};
          api=async(url,opts)=>{
            const code=JSON.parse(opts.body).code,res=source(code);
            res.info.difficulty=+code;return res;
          };
          await importCopilotSources(null,true);
          assert.match(s.batchNotice,/第 1 份.*64/);
          assert.equal(s.tasks.length,64);assert.equal(s.tasks.at(-1).name,'2');assert.equal(s.tasks.at(-1).raid,true);
          for(const flag of [true,-1,'1',null,undefined,{}]) assert.throws(()=>copilotImportModes(flag),/难度/);
          const choice={...job,copilot_list:[{filename:'/a.json',is_raid:false}]};
          delete choice.filename;
          const markup=(difficulty)=>copilotReviewMarkup({...plan,rows:[{...row,is_raid:false,difficulty}]},choice);
          assert.match(markup(2),/作业声明支持突袭，列表选择了普通/);
          assert.match(markup(-1),/难度声明无效/);
          assert.doesNotMatch(markup(3),/请核对难度/);
          assert.match(copilotDifficultyNotice(1,true),/列表选择了突袭/);
          assert.equal(choice.copilot_list[0].is_raid,false);
          s.importDeclaredDifficulty=true;leaveCopilotView();assert.equal(s.importDeclaredDifficulty,false);
        """)

    def test_pasted_codes_must_resolve_before_adding_no_silent_retry(self):
        self.js(r"""
          navigator.clipboard={readText:async()=>'maa://1；bad\nmaa://3'};
          api=async(url,opts)=>{const code=JSON.parse(opts.body).code;calls.push([url,code]);
            return code==='bad'?{ok:false,message:'解析失败'}:source(code.slice(6));};
          await runCopilotAction('pasteSet');
          assert.equal(calls.length,3);assert.ok(calls.every(c=>c[0]==='/api/copilot/resolve'));
          assert.match(s.batchNotice,/第 2 份/);assert.equal(s.useCopilotList,true);
          assert.deepEqual(s.tasks.map(x=>x.path),['/1.json','/3.json']);
          assert.deepEqual(restoreCopilotState().tasks,s.tasks);
          assert.ok(!copilotReview && !s.launching && !s.form);
        """)

    def test_review_never_authorizes_stale_or_different_parameters(self):
        self.js(r"""
          const p=panel();checkCopilotPanel(p,true);
          for(const [target,key,value] of [[profileSession,'pending',1],[profileSession,'deferred',{}],[profileSession,'tag','old'],
            [profileSession,'conflict',true],[s,'filename','wrong.json'],[s,'loop',true],[s,'useSinglePotion',true],
            [state,'currentView','tools'],[state,'eventsDisconnected',true],[state,'runnerState','Connecting'],
            [state,'runReview',{}],[state,'runnerStartToken',null],[p.consent,'checked',false]]){
            const old=target[key];target[key]=value;assert.throws(()=>checkCopilotPanel(p,true),Error,key);target[key]=old;
          }
          ++runnerStartGeneration;syncCopilotReview();assert.equal(p.start.disabled,true);assert.equal(p.plan,null);
          const newer=panel();++profileEditVersion;assert.throws(()=>checkCopilotPanel(newer,true));
        """)

    def test_operator_role_must_match_catalogue_id_for_training_and_scan(self):
        self.js(r"""
          globalThis.toolsReady=()=>true;
          globalThis.toolSnapshotDate=()=> 'today';
          globalThis.progressionRole=r=>({Caster:'术师',Warrior:'近卫'})[r];
          const entries=new Map([['char_a',{role:'Caster',name:'甲'}],['char_b',{role:'Warrior',name:'甲'}]]);
          globalThis.operCatalogue=()=>entries;
          const first={name:'甲',id:'char_a',elite:2,level:70,mastery:[0],own:true};
          const second={name:'甲',id:'char_b',elite:1,level:10,mastery:[0],own:true};
          const caster={name:'甲',skill:1,role:'Caster',requirements:{elite:2}};
          const guard={...caster,role:'Warrior'};
          const one={version:'one',operators:[first]};
          globalThis.TOOLS_STATE={yituliu:one,yituliuReview:'one',operDone:true,operSyncTime:'now',
                   operOwnList:[first],operNotOwnList:[]};
          let roster=copilotRoster();
          assert.equal(checkTraining(caster,roster),'');
          assert.match(checkTraining(guard,roster),/职业形态待核对/);
          assert.match(checkTraining({name:'甲'},roster),/待核对/);
          assert.match(checkTraining({...caster,role:'Unknown'},roster),/待核对/);
          one.operators.push(second);
          roster=copilotRoster();
          assert.equal(checkTraining(caster,roster),'');
          assert.match(checkTraining(guard,roster),/精英阶段不足/);
          assert.match(copilotOperators([guard],roster),/甲（近卫）/);
          const grouped={operators:[guard],choices:[{name:'后备',operators:[caster]}]};
          assert.match(copilotLineup(grouped,roster),/可确认 1 \/ 2/);
          second.elite=2;
          assert.match(copilotLineup(grouped,roster),/可确认 1 \/ 2/);
          TOOLS_STATE.yituliuReview='';
          assert.equal(copilotRecord(copilotRoster(),caster),true);
          assert.equal(copilotRecord(copilotRoster(),guard),null);
          assert.match(copilotLineup(grouped,copilotRoster()),/暂不推测助战人选/);
          TOOLS_STATE.operNotOwnList=[{...second,own:false}];
          assert.equal(copilotRecord(copilotRoster(),guard),false);
          assert.doesNotMatch(copilotLineup(grouped,copilotRoster()),/助战补缺试排/);
          entries.set('char_c',{role:'Caster',name:'甲'});
          assert.equal(copilotRecord(copilotRoster(),caster),null);
          entries.clear();
          assert.equal(copilotRecord(copilotRoster(),guard),null);
        """)

    def test_empty_groups_are_disclosed_without_using_slots_or_inventing_support_needs(self):
        self.js(r"""
          const settings={formation:true,add_trust:true};
          Object.assign(plan.settings,settings);
          Object.assign(job,settings);
          const review=()=>copilotReviewMarkup(plan,job);
          row.empty_groups=['<img>', '备用'];
          const html=review();
          assert.match(html,/0 个有效干员组/);
          assert.match(html,/跳过 2 个空组，不占名额/);
          assert.match(html,/&lt;img&gt;/);
          assert.match(html,/自有余位 11/);
          assert.doesNotMatch(html,/<img>|借一人|助战补缺试排/);
          for(const bad of [null,[false],[''],[' '.repeat(2)],['a'.repeat(257)],Array(129).fill('甲')]){
            row.empty_groups=bad; assert.throws(review);
          }
          delete row.empty_groups;
          assert.doesNotMatch(review(),/空组/);
        """)

    def test_training_assist_is_distinct_from_preview_and_bound_to_the_record(self):
        self.js(r"""
          globalThis.toolsReady=()=>true;
          globalThis.toolSnapshotDate=()=> 'today';
          const version='b'.repeat(32);
          globalThis.TOOLS_STATE={yituliu:{version,operators:[{name:'甲',elite:1,level:20,mastery:[]}]},yituliuReview:version};
          s.form=true;
          plan.settings={formation:true};
          assert.deepEqual(copilotStartPayload(),{...job,formation:true});
          assert.match(copilotReviewMarkup(plan,copilotStartPayload()),/仅用于试排/);
          TOOLS_STATE.yituliuReview='';
          TOOLS_STATE.yituliuAssist=version;
          assert.equal(copilotTrainingSnapshot(),null);
          assert.match(copilotTrainingMarkup(),/缺少技能数据.*仅可试排/);
          assert.match(copilotTrainingMarkup(),/核对练度/);
          assert.doesNotMatch(copilotTrainingMarkup(),/operboxAssist/);
          assert.throws(copilotStartPayload,/重新核对/);
          TOOLS_STATE.yituliu.operators.push({name:'乙',elite:0,level:1,mastery:[0]});
          assert.match(copilotTrainingMarkup(),/operboxAssist/);
          const assisted=copilotStartPayload();
          assert.deepEqual(assisted,{...job,formation:true,operbox_version:version});
          assert.throws(()=>copilotReviewMarkup(plan,assisted),/练度不一致/);
          plan.settings.operbox_version=version;
          assert.match(copilotReviewMarkup(plan,assisted),/预检并辅助编队/);
          persistCopilotState();
          assert.ok(!JSON.stringify(restoreCopilotState()).includes(version));
          profileSession.pending=1;
          assert.throws(copilotStartPayload,/重新核对/);
          profileSession.pending=0;
          TOOLS_STATE.yituliu.version='f'.repeat(32);
          assert.throws(()=>copilotReviewMarkup(plan,assisted),/练度不一致/);
          assert.throws(copilotStartPayload,/重新核对/);
          setCopilotTab(3);
          assert.equal(TOOLS_STATE.yituliuAssist,'');
        """)

    def test_yituliu_review_is_opt_in_and_does_not_fill_unverified_slots(self):
        self.js(r"""
          globalThis.toolsReady=()=>true;
          globalThis.toolSnapshotDate=()=> 'today';
          const first={name:'甲',level:75,elite:2,skill:7,mastery:[3,1],potential:4};
          const second={name:'乙',level:50,elite:1,skill:6,mastery:[0],potential:5};
          globalThis.TOOLS_STATE={yituliu:{version:'one',operators:[first,second]}};
          assert.equal(copilotRoster(),null);
          TOOLS_STATE.yituliuReview='one';
          const roster=copilotRoster(), op=(name,requirements,skill=1)=>({name,skill,requirements});
          assert.match(checkTraining(op('甲',{skill_level:10},2),roster),/技能不足/);
          assert.match(checkTraining(op('甲',{skill_level:10},3),roster),/待核对/);
          assert.match(checkTraining(op('甲',{skill_level:7},3),roster),/技能待核对/);
          assert.match(checkTraining(op('甲',{},3),roster),/技能待核对/);
          assert.equal(checkTraining(op('乙',{skill_level:6}),roster),"");
          assert.match(checkTraining(op('甲',{module:1}),roster),/模组待核对/);
          first.modules={X:2};
          assert.match(checkTraining(op('甲',{module:1,module_level:3}),roster),/模组不足/);
          assert.equal(checkTraining(op('甲',{module:1}),roster),"");
          assert.match(checkTraining(op('乙',{},3),roster),/精英阶段不足/);
          assert.match(checkTraining(op('乙',{elite:2}),roster),/不足/);
          assert.match(checkTraining(op('丙',{}),roster),/未收录/);
          const choices=[{name:'第一组',operators:[op('乙',{level:80}),op('甲',{skill_level:10})]}];
          const fixed=[op('乙',{potential:5})];
          const rendered=copilotLineup({operators:fixed,choices},roster);
          assert.match(rendered,/可确认 2 \/ 2/);
          assert.match(rendered,/第一组.*→\s*甲/);
          assert.match(copilotLineup({operators:[op('甲',{})],choices},roster),/可确认 1 \/ 2/);
          assert.match(copilotReviewMarkup(plan,job),/一图流练度/);
          profileSession.pending=1;
          assert.equal(copilotRoster(),null);
          profileSession.pending=0;
          TOOLS_STATE.yituliu.operators.push(first);
          assert.match(checkTraining(op('甲',{}),copilotRoster()),/未收录/);
          TOOLS_STATE.yituliuReview='stale';
          assert.equal(copilotRoster(),null);
        """)

    def test_elite_conflict_only_for_explicit_phase_below_native_skill_or_module_requirement(self):
        self.js(r"""
          for (const elite of [undefined,-1,0,1,2]) for (let skill=0;skill<=3;skill++) {
            for(let skill_level=0;skill_level<=10;skill_level++) for(let module=-1;module<=5;module++) {
              const requirements={skill_level,module};
              if(elite!==undefined) requirements.elite=elite;
              const op={name:'甲',skill,requirements};
              const expected=elite!==undefined && (skill>elite+1 || (elite<1 && skill_level>=5) ||
                  (elite<2 && (skill_level>=8 || module>0)));
              assert.equal(Boolean(copilotEliteConflict(op)), expected, JSON.stringify(op));
            }
          }
          const op={name:'甲',skill:3,requirements:{elite:1,skill_level:8,module:1}};
          const roster=new Map([['甲',true]]);
          roster.training=new Map([['甲',{elite:2,level:90,skill:7,mastery:[3,3,3],modules:{X:3}}]]);
          const result=copilotTrainingStatus(op,roster);
          assert.match(result.text,/精英阶段 1.*第 3 技能、技能等级 8、启用模组至少要求精英阶段 2/);
          assert.equal(result.borrow,false);
          assert.doesNotMatch(copilotOperators([op],roster),/满足已列要求/);
          assert.equal(checkTraining({...op,requirements:{...op.requirements,elite:2}},roster),'');
          assert.equal(copilotEliteConflict({skill:0,requirements:{elite:0,skill_level:'<img>',module:'<img>'}}),'');
        """)

    def test_bad_alternative_warns_per_file_even_without_training_and_when_ignoring_requirements(self):
        self.js(r"""
          const problem={...row,groups:1,choices:[{name:'组',operators:[
            {name:'乙',skill:1},{name:'<img>',skill:2,requirements:{elite:0}}]}]};
          const settings={formation:true,ignore_requirements:true,user_additional:[{name:'丁',skill:1}]};
          const batch={...job,...settings,copilot_list:[{filename:'/a'},{filename:'/b'}]};
          const data={...plan,rows:[problem,row],settings};
          const before=JSON.stringify([data,batch]);
          const html=copilotReviewMarkup(data,batch);
          const [bad,good]=html.split('</li>');
          assert.match(bad,/有 1 处精英阶段.*忽略干员属性要求/);
          assert.match(bad,/&lt;img&gt;.*第 2 技能至少要求精英阶段 1/);
          assert.doesNotMatch(bad,/<img>|cpCapacity|cpMatch/);
          assert.match(good,/cpCapacity/);
          assert.doesNotMatch(good,/要求冲突/);
          assert.equal(JSON.stringify([data,batch]),before);
          const task_type='SSSCopilot';
          assert.match(copilotReviewMarkup({...plan,task_type,rows:[{...problem,stage_names:['保全']}]},
            {...job,task_type}),/可能拒绝整份作业/);
        """)

    def test_skill_limits_follow_the_exact_form_for_owned_missing_and_support_candidates(self):
        self.js(r"""
          globalThis.toolsReady=()=>true;
          globalThis.toolSnapshotDate=()=> 'today';
          const catalogue=new Map([
            ['caster',{name:'甲',role:'Caster',skill_count:3}],
            ['guard',{name:'甲',role:'Warrior',skill_count:2}],
            ['other',{name:'乙',role:'Medic',skill_count:1}],
            ['robot',{name:'丙',role:'Medic',skill_count:0}],
            ['legacy',{name:'丁',role:'Medic'}]]);
          globalThis.operCatalogue=()=>catalogue;
          const caster={name:'甲',role:'Caster',skill:3},guard={...caster,role:'Warrior'};
          const a={id:'caster',name:'甲',own:true,elite:2,level:80,skill:7,mastery:[3,3,3]};
          const b={...a,id:'guard'}, other={name:'乙',skill:1};
          const team={operators:[],choices:[{name:'替补',operators:[guard,{...other,skill:2},other]}]};
          const snapshot={version:'one',operators:[a,b]};
          const before=JSON.stringify([snapshot,team]);
          globalThis.TOOLS_STATE={yituliu:snapshot,yituliuReview:'one',operDone:true,operSyncTime:'now',
            operOwnList:[a,b],operNotOwnList:[{id:'other',name:'乙',own:false}]};
          const roster=copilotRoster();
          assert.equal(checkTraining(caster,roster),'');
          assert.match(checkTraining(guard,roster),/目录范围/);
          assert.match(checkTraining({name:'甲',skill:3},roster),/待核对/);
          assert.equal(copilotTrainingStatus({...other,skill:2},roster).borrow,false);
          assert.equal(copilotTrainingStatus({name:'丙',skill:1},roster).borrow,false);
          assert.equal(copilotTrainingStatus({name:'丙',skill:0},roster).borrow,true);
          assert.equal(copilotTrainingStatus({name:'丁',skill:2},roster).borrow,true);
          TOOLS_STATE.yituliuReview='';
          for (const value of [roster,copilotRoster()]) {
            const html=copilotLineup(team,value);
            assert.match(html,/助战补缺试排 · 1 名人选/);
            assert.match(html,/借 <bdi>乙.*1 技/);
            assert.doesNotMatch(html,/借 <bdi>甲|2 技/);
            assert.match(copilotOperators([guard],value),/指定技能超出/);
            assert.doesNotMatch(copilotLineup({operators:[guard],choices:[]},value),/借 <bdi>|同名位置冲突/);
          }
          assert.equal(before,JSON.stringify([snapshot,team]));
        """)

    def test_training_support_replaces_an_owned_copy_and_respects_unknown_records(self):
        self.js(r"""
          globalThis.toolsReady=()=>true;
          globalThis.toolSnapshotDate=()=> 'today';
          const entries=new Map(['甲','乙','丙','<img>'].map(name=>['id'+name,{role:'Caster',name}]));
          globalThis.operCatalogue=()=>entries;
          const operators=['甲','乙'].map(name=>({id:'id'+name,name,elite:1,level:50,skill:7,mastery:[0,0]}));
          globalThis.TOOLS_STATE={yituliu:{version:'one',operators},yituliuReview:'one'};
          const roster=copilotRoster();
          const op=(name,elite=1)=>({name,role:'Caster',skill:2,requirements:{elite}});
          const high=op('甲',2);
          const team={operators:[],choices:[{name:'普通',operators:[op('甲'),op('乙')]},
            {name:'高要求',operators:[high,op('<img>'),op('未核实')]}]};
          const cfg={formation:true,support_unit_usage:1,operbox_version:'one',ignore_requirements:true};
          const original=JSON.stringify([team,cfg,operators]);
          const html=copilotLineup(team,roster,cfg);
          assert.match(html,/可确认 1 \/ 2/);
          assert.match(html,/助战补缺试排 · 2 名人选/);
          assert.match(html,/借 <bdi>甲（Caster）.*2 技.*高要求.*改用.*乙.*普通.*借 <bdi>&lt;img&gt;/);
          assert.doesNotMatch(html,/<img>|借 <bdi>未核实/);
          assert.match(html,/已启用补缺/);
          assert.match(html,/仍按原要求核对/);
          assert.match(copilotLineup(team,roster),/本次未启用自动借助战/);
          assert.equal(JSON.stringify([team,cfg,operators]),original);
          assert.match(copilotLineup({...row,operators:[high]},roster),/借 <bdi>甲/);
          assert.doesNotMatch(copilotLineup({...row,operators:[op('甲'),high]},roster),/助战补缺试排/);
          assert.match(copilotLineup({...row,operators:[op('丙'),high]},roster),/多个位置尚未确认/);
          for(const item of [{...high,role:'Unknown'},{...high,skill:3},
              {...high,requirements:{elite:2,invalid:true}},{...high,requirements:{module:1}}]) {
            assert.doesNotMatch(copilotLineup({...row,operators:[item]},roster),/助战补缺试排/);
          }
          entries.set('alt',{name:'丙',role:'Caster'});
          assert.doesNotMatch(copilotLineup({...row,operators:[op('丙')]},copilotRoster()),/助战补缺试排/);
        """)

    def test_training_support_matches_all_small_slot_specific_requirements(self):
        self.js(r"""
          const names=['A','B','C'];
          function covers(slots,loan,used=new Set()) {
            if(used.size===slots.length) return true;
            return slots[used.size].operators.some(op=>!used.has(op.name)&&(op.ok||op.name===loan)&&
              covers(slots,loan,new Set([...used,op.name])));
          }
          let checked=0;
          // Each slot/name pair is absent, qualified or requires a stronger copy.
          for(let pattern=0;pattern<3**9;pattern++){
            const assessment=new Map();
            const slots=names.map((_,i)=>({operators:names.flatMap((name,j)=>{
              const value=Math.floor(pattern/3**(3*i+j))%3;
              if(!value) return [];
              const op={name,ok:value===1};
              assessment.set(op,{text:op.ok?'':'不足',borrow:!op.ok});
              return [op];
            })}));
            const known=copilotMatch(slots,(_,op)=>op.ok);
            if(known.filter(Boolean).length!==2) continue;
            const expected=names.filter(name=>covers(slots,name));
            const paths=copilotTrainingChoices(slots,known,assessment);
            assert.deepEqual(paths.map(path=>path[0].op.name).sort(),expected);
            for(const path of paths){
              const lineup=known.slice();
              for(const [i,{slot,op}] of path.entries()){
                assert.ok(slots[slot].operators.includes(op));
                assert.equal(op.ok,i!==0);
                lineup[slot]=op;
              }
              assert.equal(new Set(lineup.map(op=>op.name)).size,3);
            }
            checked++;
          }
          assert.ok(checked>3000);
        """)

    def test_paradox_preview_explains_target_provenance_and_skill_without_trusting_html(self):
        self.js(r"""
          const task_type='ParadoxCopilot';
          const target={name:'<img>',id:'char_001_test',role:'Caster',method:'handbook',skill:2};
          const show=paradox=>copilotReviewMarkup({...plan,task_type,rows:[{...row,paradox}]},{...job,task_type});
          assert.match(show(target),/悖论目标.*&lt;img&gt;.*预计 2 技.*关卡映射/);
          assert.doesNotMatch(show(target),/<img>/);
          assert.match(show({...target,method:'codename',skill:null}),/技能待核对.*完整代号/);
          assert.match(show({...target,skill:0}),/无需选技能/);
          for(const method of ['unknown','unavailable','ambiguous']) assert.match(show({method}),/cpWarn/);
          assert.match(show(undefined),/手动核对/);
          for(const field of [{id:'../file'},{name:5},{method:'fake'},{skill:4},{role:'invalid'}])
            assert.throws(()=>show({...target,...field}),/悖论目标/);
          assert.doesNotMatch(copilotReviewMarkup({...plan,rows:[{...row,paradox:target}]},job),/悖论目标/);
        """)

    def test_review_checks_summary_and_only_uses_matched_roster(self):
        self.js(r"""
          globalThis.toolsReady=()=>true;
          globalThis.TOOLS_STATE={operDone:true,operSyncTime:'2026-01-01',operOwnList:[{name:'甲',own:true}],operNotOwnList:[]};
          assert.match(copilotReviewMarkup(plan,job),/已有/);
          TOOLS_STATE.operNotOwnList=[{name:'甲',own:false}];assert.match(copilotReviewMarkup(plan,job),/未知/);
          globalThis.toolsReady=()=>false;assert.doesNotMatch(copilotReviewMarkup(plan,job),/已有|未拥有/);
          const attack='<img src=x>';const untrusted={...row,stage:attack,operators:[{name:attack,skill:1}],minimum:attack};
          assert.ok(!copilotReviewMarkup({...plan,rows:[untrusted]},job).includes('<img'));
          for(const bad of [{plan_id:''},{profile_name:'wrong'},{client_type:'YoStarEN'},{rows:[]},{rows:[{...row,is_raid:true}]},
              {rows:[{...row,operators:[{name:'甲',skill:attack}]}]},{rows:[{...row,direct_inputs:3}]},{plan_id:[plan.plan_id]},
              {settings:{use_sanity_potion:true}},{settings:{formation_index:2}},{settings:{user_additional:[{name:'甲'}]}}]){
            assert.throws(()=>copilotReviewMarkup({...plan,...bad},job));
          }
          assert.match(copilotReviewMarkup({...plan,task_type:'SSSCopilot',rows:[{...row,actions:0,stage_names:['一层']}]},
            {...job,task_type:'SSSCopilot'}),/一层/);
        """)

    def test_extra_skill_edits_preserve_other_rows_and_respect_lock(self):
        self.js(r"""
          Object.assign(s,{form:true,addUserAdditional:true,userAdditional:'甲，２；乙'});
          const area={},warning={hidden:false},ops={};
          const root={querySelector:key=>({'textarea':area,'[data-cp-extra-error]':warning,'[data-cp-ops]':ops})[key]};
          const target={dataset:{cpEditSkill:'1'},value:'3',closest:()=>root,isConnected:true,disabled:false};
          const change=()=>onCopilotChange({target});
          change();assert.equal(area.value,'甲,2;乙,3');assert.equal(warning.hidden,true);
          assert.equal(restoreCopilotState().userAdditional,area.value);
          assert.deepEqual(copilotStartPayload().user_additional,[{name:'甲',skill:2},{name:'乙',skill:3}]);
          target.value='1';s.launching=true;change();s.launching=false;
          target.disabled=true;change();target.disabled=false;
          target.isConnected=false;change();target.isConnected=true;
          target.value='1e0';change();assert.match(notices.pop(),/技能/);
          target.dataset.cpEditSkill='2';change();assert.match(notices.pop(),/序号/);
          assert.equal(s.userAdditional,'甲,2;乙,3');
          target.dataset.cpEditSkill='0';target.value='0';change();assert.equal(s.userAdditional,'甲,0;乙,3');
          s.userAdditional='<img src=x>",3';
          const html=copilotExtraMarkup();
          assert.doesNotMatch(html,/<img/);assert.match(html,/&quot;的技能/);assert.match(html,/value="3" selected/);
        """)

    def test_version_notice_uses_loaded_core_only_and_orders_numbered_prereleases(self):
        self.js(r"""
          assert.equal(copilotVersionNotice(''),'');
          assert.match(copilotVersionNotice('v6.23.5'),/无法比较/);
          const settings=globalThis.SETTINGS_STATE={webVersion:'v99.0.0',updateState:{core:{latest:'v99.0.0'}}};
          const releases=['v6.9.0','6.10.0-alpha.1','v6.10.0-beta.2','v6.10.0-beta.10','v6.10.0-rc.1','6.10.0','v6.10.1','7.0.0'];
          releases.forEach((label,i)=>{
            settings.coreVersion=label+'+build.1';
            releases.forEach((minimum,j)=>assert.match(copilotVersionNotice(minimum),i<j?/低于作业要求/:/已达到版本要求/));
          });
          settings.coreVersion='v6.23.3';
          for(const minimum of ['v6.23.05','v6.23.5-dev.12','v6.23.3-rc.01','v6.23.5+','<img src=a>']){
            const msg=copilotVersionNotice(minimum);
            assert.match(msg,/无法比较/);assert.doesNotMatch(msg,/<img/);
          }
          for(const action of [{state:'running'},{state:'restarting'},{restart_required:true}]){
            settings.updateState.core_action=action;
            assert.match(copilotVersionNotice('v6.22.0'),/无法比较/);
          }
          settings.updateState.core_action=null;
          s.resolvedInfo={minimum_required:'v6.23.5'};
          assert.match(renderCopilotInfoBlock(),/v6\.23\.3 低于作业要求/);
          assert.match(copilotReviewMarkup({...plan,rows:[{...row,minimum:'v6.23.5'}]},job),/v6\.23\.3 低于作业要求/);
          assert.deepEqual(copilotStartPayload(),job);
          assert.equal(calls.length,0);
        """)

    def test_review_bounds_match_the_job_inspector_before_matching(self):
        self.js(r"""
          const ops=n=>Array(n).fill(row.operators[0]);
          const group=n=>({name:'组',operators:ops(n)});
          const valid=(fixed,choices)=>validCopilotRow({...row,operators:ops(fixed),choices,groups:choices.length},false);
          assert.ok(valid(128,[group(128),group(128)]));
          assert.ok(valid(0,Array(128).fill(group(2))));
          assert.ok(!valid(129,[]));
          assert.ok(!valid(0,[group(129)]));
          assert.ok(!valid(0,Array(129).fill(group(1))));
          assert.ok(!valid(0,[group(128),group(128),group(1)]));
        """)

    def test_step_warnings_are_localized_and_reject_out_of_range_metadata(self):
        self.js(r"""
          const note={code:'timeout_conflict',stage:2,step:1,count:2};
          const audit={resets:1,waits:2,notes:[note]};
          const item={...row,stage_names:['A-1','<img>'],action_review:audit};
          assert.ok(validCopilotRow(item,true));
          const html=copilotActionReview(item);
          assert.match(html,/重置 1 次 · 等待条件 2 处/);
          assert.match(html,/&lt;img&gt;.*第 1 步（同类共 2 处）.*skip_if_not_ready/);
          assert.doesNotMatch(html,/<img>/);
          for (const invalid of [{code:'constructor'},{code:'<img>'},{count:3},{step:0},{stage:3},{step:'1'}]){
            assert.ok(!validCopilotRow({...item,action_review:{...audit,notes:[{...note,...invalid}]}},true));
          }
          assert.ok(!validCopilotRow({...item,action_review:{...audit,notes:[note,note]}},true));
          assert.ok(!validCopilotRow({...item,action_review:{...audit,waits:-1}},true));
          assert.equal(copilotActionReview(row),'');
        """)

    def test_additional_quota_matches_every_small_group_assignment_and_input_prefix(self):
        self.js(r"""
          const names=['甲','乙','丙','丁'];
          const extra=['甲','外援','乙','丁'].map(name=>({name,skill:1}));
          function assignments(slots, used, results) {
            if (used.size===slots.length) return results.push(used);
            for(const op of slots[used.size].operators) if(!used.has(op.name)){
              assignments(slots,new Set([...used,op.name]),results);
            }
          }
          for(let mask=0;mask<4096;mask++){
            const slots=[0,1,2].map(i=>({operators:names.flatMap((name,j)=>
              mask&(1<<(i*4+j)) ? [{name}] : [])}));
            const lineups=[];
            assignments(slots,new Set(),lineups);
            const bounds=copilotExtraBounds(slots,extra);
            if(!lineups.length){assert.equal(bounds,null);continue;}
            const counts=lineups.map(used=>extra.filter(op=>!used.has(op.name)).length);
            assert.equal(bounds.least,Math.min(...counts));
            assert.equal(bounds.most,Math.max(...counts));
            bounds.rows.forEach((entry,i)=>{
              const present=lineups.filter(used=>used.has(entry.op.name));
              assert.equal(entry.required,present.length===lineups.length);
              assert.equal(entry.duplicate,present.length>0);
              if(entry.required) return;
              const prefix=lineups.filter(used=>!used.has(entry.op.name))
                .map(used=>extra.slice(0,i).filter(op=>!used.has(op.name)).length);
              assert.equal(entry.first,Math.min(...prefix));
              assert.equal(entry.last,Math.max(...prefix));
            });
          }
        """)

    def test_capacity_follows_job_order_and_distinguishes_support_from_an_extra_borrow(self):
        self.js(r"""
          const op=name=>({name,skill:1}), fixed=Array.from({length:10},(_,i)=>op('干员'+i));
          const data={...row,operators:fixed,groups:1,choices:[{name:'可换',operators:[op('甲'),op('乙')]}]};
          const options={...job,formation:true,add_trust:true,support_unit_usage:2,support_unit_name:'甲',
            user_additional:['干员1','甲','<丙>','丁'].map(op)};
          const before=JSON.stringify([data,options]);
          const html=copilotCapacity(data,options);
          assert.match(html,/自有编队 1 \/ 4 · 助战补缺 2 \/ 4/);
          assert.match(html,/干员1.*同名已占位，跳过/);
          assert.match(html,/甲.*未选中同名时尝试/);
          assert.match(html,/&lt;丙&gt;.*视候选组选择而定.*助战补缺 可尝试追加/);
          assert.match(html,/丁.*自有编队 名额不足.*助战补缺 视候选组选择而定/);
          assert.match(html,/额外借人不增加追加名额/);
          assert.doesNotMatch(html,/<丙>/);
          assert.equal(JSON.stringify([data,options]),before);
          const variable=copilotCapacity({...data,operators:fixed.slice(0,5)},options);
          assert.match(variable,/自有编队 2–3 \/ 4/);
          for(const task_type of ['SSSCopilot','ParadoxCopilot']) assert.equal(copilotCapacity(data,{...options,task_type}),'');
          assert.equal(copilotCapacity(data,job),'');
          assert.doesNotMatch(copilotCapacity(data,{...options,support_unit_usage:0}),/助战补缺/);
          assert.match(copilotCapacity({...data,choices:[{name:'冲突',operators:[fixed[0]]}]},options),/无法同时填满/);
        """)

    def test_overfull_jobs_do_not_offer_infeasible_lineups_or_modify_the_start_options(self):
        self.js(r"""
          const operators=Array.from({length:13},(_,i)=>({name:'干员'+i,skill:0}));
          const options={...job,formation:true}, data={...row,operators};
          const roster=new Map(operators.map(op=>[op.name,true]));
          assert.match(copilotCapacity(data,options),/超出 12 个自有位/);
          assert.equal(copilotLineup(data,roster,options),'');
          const assisted={...options,support_unit_usage:1};
          assert.match(copilotCapacity(data,assisted),/需要助战补缺/);
          assert.match(copilotCapacity({...row,operators:[...operators,{name:'末位',skill:0}]},assisted),/和 1 个助战位/);
          const settings={formation:true,user_additional:[operators[0]]};
          const doc={...plan,settings,rows:[{...row,operators:operators.slice(0,12)}]};
          const before=JSON.stringify([doc,settings]);
          assert.match(copilotReviewMarkup(doc,{...job,...settings}),/自有编队 0 \/ 1/);
          assert.equal(JSON.stringify([doc,settings]),before);
        """)

    def test_support_plan_moves_candidates_without_enabling_a_loan(self):
        self.js(r"""
          const op=(name,skill=0)=>({name,skill});
          const roster=new Map([['甲',true],['乙',true],['丙',false],['<img>',false]]);
          const team={...row,operators:[],groups:3,choices:[
            {name:'前排',operators:[op('甲'),op('丙',3)]},
            {name:'侧面',operators:[op('乙'),op('甲',1)]},
            {name:'<img>',operators:[op('乙',2),op('<img>')]}]};
          const cfg={formation:true,support_unit_usage:2,support_unit_name:'指定'};
          const before=JSON.stringify([team,cfg]);
          const html=copilotLineup(team,roster,cfg);
          assert.match(html,/助战补缺试排 · 2 名人选/);
          assert.match(html,/借 <bdi>&lt;img&gt;.*借 <bdi>丙.*3 技.*前排.*改用.*甲.*1 技.*侧面.*改用.*乙.*2 技/);
          assert.doesNotMatch(html,/<img>|指定/);
          assert.match(html,/已启用补缺/);
          assert.match(copilotLineup(team,roster),/本次未启用自动借助战/);
          assert.equal(JSON.stringify([team,cfg]),before);
          roster.set('丙',null);
          assert.doesNotMatch(copilotLineup(team,roster,cfg),/助战补缺试排/);
          roster.set('甲',false);
          assert.match(copilotLineup(row,roster,cfg),/借 <bdi>甲/);
          assert.match(copilotLineup({...row,operators:[op('甲'),op('<img>')]},roster,cfg),/一名助战仍无法/);
          assert.match(copilotLineup({...row,operators:[op('乙'),op('乙')]},roster,cfg),/同名位置冲突/);
        """)

    def test_all_small_complete_rosters_match_independent_support_enumeration(self):
        self.js(r"""
          const names=['A','B','C'];
          function covers(slots,allowed,used=new Set()) {
            if (used.size===slots.length) return true;
            return slots[used.size].operators.some(op=>allowed.has(op.name)&&!used.has(op.name)&&
              covers(slots,allowed,new Set([...used,op.name])));
          }
          let checked=0;
          for(let pattern=0;pattern<343;pattern++){
            const slots=names.map((name,i)=>({name,operators:names.filter((_,j)=>
              (Math.floor(pattern/7**i)%7+1)&(1<<j)).map(name=>({name}))}));
            for(let mask=0;mask<8;mask++){
              const roster=new Map(names.map((name,i)=>[name,Boolean(mask&(1<<i))]));
              const known=copilotMatch(slots,n=>roster.get(n));
              if(known.filter(Boolean).length!==2) continue;
              const owned=names.filter(n=>roster.get(n));
              const expected=names.filter(n=>!roster.get(n)&&covers(slots,new Set([...owned,n])));
              const paths=copilotSupportChoices(slots,roster,known);
              assert.deepEqual(paths.map(path=>path[0].op.name).sort(),expected);
              for(const path of paths){
                const lineup=known.slice();
                for(const {slot,op} of path){
                  assert.ok(slots[slot].operators.includes(op));
                  lineup[slot]=op;
                }
                assert.equal(new Set(lineup.map(op=>op.name)).size,3);
              }
              checked++;
            }
          }
          assert.ok(checked>500);
        """)

    def test_lineup_reassigns_shared_candidates_respects_fixed_and_reports_ambiguity(self):
        self.js(r"""
          const op=(name,skill=1)=>({name,skill});
          const team={...row,groups:3,choices:[
            {name:'A',operators:[op('甲'),op('乙'),op('丙',2)]},
            {name:'B',operators:[op('乙',3)]},
            {name:'<img src=test>',operators:[op('甲'),op('丁')]}]};
          const saved=JSON.stringify(team);
          const roster=new Map([['甲',true],['乙',true],['丙',true],['丁',false]]);
          const html=copilotLineup(team,roster);
          assert.match(html,/可匹配 3 \/ 4/);
          assert.match(html,/A<\/bdi> → 丙 · 2 技/);
          assert.match(html,/B<\/bdi> → 乙 · 3 技/);
          assert.match(html,/与其他位置冲突/);
          assert.match(html,/1 个位置无法同时匹配/);
          assert.doesNotMatch(html,/<img/);
          roster.set('丁',null);
          const unknown=copilotLineup(team,roster);
          assert.match(unknown,/存在未确认的干员/);
          assert.doesNotMatch(unknown,/无法同时匹配/);
          roster.set('丁',true);
          assert.match(copilotLineup(team,roster),/可匹配 4 \/ 4/);
          assert.equal(copilotLineup(team,null),'');
          assert.equal(copilotLineup(team,new Map()),'');
          assert.equal(copilotLineup(row,roster),'');
          assert.equal(JSON.stringify(team),saved);
          const tags=copilotOperators([{name:'甲',skill:2,requirements:{level:80,elite:2,module:0,skill_level:10,
            potential:'<img>',invalid:true}}],roster);
          assert.match(tags,/精英阶段 2.*等级 80.*技能等级 10.*模组编号 0（不使用）.*练度要求待核对/);
          assert.match(copilotRequirements({requirements:{module:4,module_level:3,potential:6}}),
            /模组编号 4（Δ）.*模组等级 3（仅展示）.*潜能 6（仅展示）/);
          assert.match(copilotRequirements({requirements:{module:9}}),/练度要求待核对/);
          assert.doesNotMatch(tags,/<img/);
        """)

    def test_small_lineups_always_use_each_available_operator_once_at_most(self):
        self.js(r"""
          const names=['A','B','C'];
          function best(slots,index,used) {
            if(index===slots.length)return 0;
            let n=best(slots,index+1,used);
            for(const op of slots[index].operators) if(!used.has(op.name))
              n=Math.max(n,1+best(slots,index+1,new Set([...used,op.name])));
            return n;
          }
          for(let mask=0;mask<512;mask++) {
            const slots=names.map((name,i)=>({name,operators:names.filter((_,j)=>mask & (1<<(3*i+j))).map(name=>({name}))}));
            const hits=copilotMatch(slots,()=>true).filter(Boolean);
            assert.equal(hits.length,new Set(hits.map(op=>op.name)).size);
            assert.equal(hits.length,best(slots,0,new Set()));
          }
        """)

    def test_disconnect_invalidates_pending_displayed_and_approval_retries(self):
        self.js(r"""
          for(const stage of ['loading','ready','sending']) {
            const p=panel();p.request=new AbortController();
            if(stage==='loading') p.plan=null;
            p.sending=stage==='sending';
            state.eventsDisconnected=true;syncCopilotReview();
            state.eventsDisconnected=false;syncCopilotReview();
            if(!p.sending) {assert.ok(p.start.disabled && p.consent.disabled);assert.ok(p.request.signal.aborted)}
            p.plan=plan;assert.throws(()=>checkCopilotPanel(p,true),/重新核对/);
          }
        """)

    def test_failed_replacement_never_reuses_an_old_file_or_leaks_potion_options(self):
        self.js(r"""
          s.useSanityPotion=true;persistCopilotState();assert.deepEqual(copilotStartPayload(),job);
          await importCopilotSources([{name:'broken.txt',size:1}],false);
          assert.throws(copilotStartPayload,/请选择/);assert.equal(restoreCopilotState().filename,'');
          s.filename='first.json';setCopilotTab(1);s.filename='second.json';setCopilotTab(3);s.filename='third.json';persistCopilotState();
          const restored=restoreCopilotState();assert.equal(restored.sourcesByTab[0].filename,'first.json');
          assert.equal(restored.sourcesByTab[1].filename,'second.json');assert.equal(restored.filename,'third.json');
        """)

    def test_single_inflight_start_and_missing_receipt_force_fresh_review(self):
        self.js(r"""
          const p=panel(),wait=defer();document.getElementById=()=>({});
          let reconcile=0;reconcileRunnerStart=()=>reconcile++;
          profileRequest=async(session,url,opts)=>{opts.beforeStart();calls.push([session,url,JSON.parse(opts.body)]);return wait.promise};
          const launching=startReviewedCopilot(p);await startReviewedCopilot(p);
          assert.equal(calls.length,1);assert.equal(calls[0][1],'/api/copilot/start');
          assert.deepEqual(calls[0][2],{...job,plan_id:plan.plan_id});
          assert.equal(leaveCopilotView(),false);wait.resolve({ok:true,task_id:1});await launching;
          assert.equal(p.plan,null);assert.equal(reconcile,1);assert.equal(p.sending,false);assert.match(p.status.textContent,/未确认/);
          await startReviewedCopilot(p);assert.equal(calls.length,1);
        """)

    def test_confirmed_list_start_applies_each_clear_once_across_status_refreshes(self):
        self.js(r"""
          s.useCopilotList=true;
          s.tasks=[{name:'skip',path:'/a.json',checked:false},{name:'A',path:'/a.json',checked:true},
                   {name:'A',path:'/a.json',checked:true,raid:true}];
          persistCopilotState();
          const p=panel(),run='a'.repeat(32);
          p.body=JSON.stringify(copilotStartPayload());
          p.request=new AbortController();p.dialog.close=p.dialog.remove=()=>{};
          document.getElementById=id=>id==='cpClose'?{}:null;
          reconcileRunnerStart=()=>{};syncRunnerControls=()=>{};
          profileRequest=async(session,url,opts)=>{opts.beforeStart();return {
            ok:true,run_id:run,current_profile:'demo',task_type:'Copilot',task_id:7}};
          await startReviewedCopilot(p);
          assert.equal(copilotSelection?.run,run,p.status.textContent);
          function update(current,phase,cleared,finished=false){
            applyRunnerStatus({state:finished?'Completed':'Running',copilot:true,current_profile:'demo',
              run_id:run,start_token:finished?'b'.repeat(32):null,copilot_progress:{total:2,current,phase,cleared}});
          }
          update(1,'battle',[]);assert.match(renderCopilotListEditor(),/战斗中/);
          update(1,'settled',[1,1]);update(1,'settled',[2]);update(1,'loaded',[1]);
          assert.equal(s.tasks[1].checked,true);
          update(2,'loaded',[1]);update(2,'loaded',[1]);
          assert.deepEqual(restoreCopilotState().tasks.map(t=>t.checked),[false,false,true]);
          assert.match(renderCopilotListEditor(),/本轮通关 1 \/ 2/);
          update(2,'settled',[1,2],true);
          assert.deepEqual(restoreCopilotState().tasks.map(t=>t.checked),[false,false,false]);
          assert.equal(renderCopilotListEditor().match(/已确认通关/g).length,2);
          assert.ok(!MaaStorage.get(COPILOT_STORAGE_KEY).includes(run));
        """)

    def test_copilot_receipt_cannot_change_other_runs_profiles_or_edited_lists(self):
        self.js(r"""
          s.useCopilotList=true;
          for (const reason of ['run','profile','session','edit','storage','new-list']) {
            s.tasks=[{path:'/a.json',checked:true}];persistCopilotState();
            const status={copilot:true,current_profile:'demo',run_id:'a'.repeat(32),
              copilot_progress:{total:1,current:1,phase:'settled',cleared:[1]}};
            copilotSelection={...captureCopilotSelection(panel(),copilotStartPayload()),run:status.run_id};
            if (reason==='run') status.run_id='b'.repeat(32);
            if (reason==='profile') status.current_profile='other';
            if (reason==='session') profileSession={...profileSession};
            if (reason==='edit') s.tasks[0].raid=true;
            if (reason==='storage') MaaStorage.writeObject(COPILOT_STORAGE_KEY,{tab:1});
            if (reason==='new-list') s.tasks=s.tasks.slice();
            const before=MaaStorage.get(COPILOT_STORAGE_KEY);
            applyCopilotProgress(status);
            assert.equal(s.tasks[0].checked,true);
            assert.equal(MaaStorage.get(COPILOT_STORAGE_KEY),before);
            assert.equal(copilotSelection,null);
          }
        """)

    def test_stop_does_not_claim_a_daily_task_or_unknown_owner(self):
        self.js(r"""
          api=async path=>calls.push(path);refreshRunnerStatus=async()=>{};
          state.runnerState='Running';await fireCopilotStop();assert.equal(calls.length,0);
          state.runnerCopilotRunId='d'.repeat(32);state.runnerStatusUnavailable=true;await fireCopilotStop();assert.equal(calls.length,0);
          state.runnerStatusUnavailable=false;await fireCopilotStop();assert.deepEqual(calls,['/api/copilot/stop?run_id='+'d'.repeat(32)]);
        """)
