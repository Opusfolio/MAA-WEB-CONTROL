"""Native Web script tests. All responses are controlled by the in-memory fixture."""

from pathlib import Path
import shutil
import subprocess
import unittest


BOOT = r"""
const fs = require('node:fs'), vm = require('node:vm');
const ctx = vm.createContext({assert:require('node:assert/strict'), window:{}, URLSearchParams, TextEncoder,
  document:{getElementById:()=>null, querySelector:()=>null, querySelectorAll:()=>[]}});
for (const file of ['core/storage','core/state','tasks/progression','views/tools/index','views/tools/operatorRoster','views/tools/recruitCalc',
                    'views/tools/recruitReview','views/tools/records','views/tools/depotDiff','views/tools/snapshotExport',
                    'views/tools/operFile']) {
  vm.runInContext(fs.readFileSync('web/'+file+'.js','utf8'), ctx, {filename:file});
}
vm.runInContext('(async()=>{'+fs.readFileSync(0, 'utf8')+'})()',ctx)
  .catch(error=>{console.error(error);process.exitCode=1;});
"""

FIXTURE = r"""
const pending = [];
function api(url, options={}) {return new Promise((resolve,reject)=>pending.push({url,options,resolve,reject}));}
function activeClientType() {return state.profile.adb.client_type;}
const login = {account:'original'};
state.profile = {name:'local',adb:{client_type:'Bilibili',address:'private'},tasks:[{type:'StartUp',params:login}]};
const profileSession = {tag:'version',savedVersion:1}, profileEditVersion=1;
Object.assign(globalThis,{api,activeClientType,profileSession,profileEditVersion});
const ops = [{id:'a',name:'甲',level:5}, {id:'b',name:'乙',level:3}, {id:'c',name:'丙',level:4}];
const combo = {tags:['治疗'],level:3,opers:ops};
const data = {identity:'one',operbox:{own:[{...ops[0],own:true,potential:4}, {...ops[2],own:true,potential:6}],
  not_own:[{...ops[1],own:false}], synced_at:'2026-11-30T16:01:00Z'},recruit:{result:[combo],tags:['治疗'],special:'治疗'}};
const load = loadToolsStateFromServer();
assert.equal(pending[0].options.headers['If-Match'],'version');
pending.shift().resolve(data);await load;
const render = () => recruitResults([combo],'Official');
"""


@unittest.skipUnless(shutil.which("node"), "node is not available")
class RecruitReviewTest(unittest.TestCase):
    def check_js(self, script):
        result = subprocess.run(["node", "-e", BOOT], input=FIXTURE + script, cwd=Path(__file__).resolve().parents[1],
                                capture_output=True, encoding="utf-8", timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_downloads_only_contain_public_snapshot_fields_and_guard_table_labels(self):
        self.check_js(r"""
        const s=TOOLS_STATE;
        const raw={id:'=12',name:'=SUM("x")|<img>[link](a)',rarity:6,elite:0,level:80,potential:6,own:true,
                   hidden:'secret',skills:[{id:'secret'}]};
        s.operOwnList=[raw];
        s.operNotOwnList=[{id:'other',name:'未拥有',own:false,level:90,potential:6},
                          {id:'alt',name:raw.name,own:false}];
        operBrowse().text='no matches';s.operListTab='notHave';
        const before=JSON.stringify(s);
        const file=snapshotFile('oper','json');
        assert.equal(file.count,2);assert.equal(file.text,snapshotFile('oper','copy').text);
        assert.deepEqual(JSON.parse(file.text),[
          {id:raw.id,name:raw.name,rarity:6,elite:0,level:80,potential:6,own:true},
          {id:'other',name:'未拥有',own:false}]);
        const csv=snapshotFile('oper','csv').text;
        assert.ok(csv.startsWith('\ufeff'));assert.ok(csv.includes('"\'=SUM(""x"")'));
        assert.ok(csv.includes('"\'=12"'));assert.doesNotMatch(csv,/secret|private/);
        const md=snapshotFile('oper','md').text;
        assert.match(md,/&#124;.*&#60;img&#62;/);assert.doesNotMatch(md,/<img>|\[link\]|secret/);
        assert.ok(md.split('\n').every(line=>line.split('|').length===9));
        assert.equal(JSON.stringify(s),before);
        s.operNotOwnList[0].id=raw.id;
        assert.throws(()=>snapshotFile('oper','json'),/异常/);
        s.operDone=false;assert.throws(()=>snapshotFile('oper','json'),/识别/);
        s.depotDone=true;s.depotItems=[{itemId:'a',itemName:'＠a',count:0,other:'secret'}];
        assert.match(snapshotFile('depot','csv').text,/'＠a/);
        assert.match(snapshotFile('depot','md').text,/\| a \| ＠a \| 0 \|/);
        assert.throws(()=>snapshotFile('depot','json'));
        s.depotItems.push({...s.depotItems[0]});assert.throws(()=>snapshotFile('depot','csv'));
        s.depotItems=[{itemId:'a',count:-1}];assert.throws(()=>snapshotFile('depot','md'));
        """)

    def test_desktop_and_web_json_can_be_viewed_without_mutating_snapshots(self):
        self.check_js(r"""
        const before=JSON.stringify(TOOLS_STATE);
        const one={id:'char_1',name:'<img>',own:true,elite:2,level:90,rarity:6,potential:4,private:'hidden',
          mainSkillLevel:7,skills:[{id:'sk1',level:3},{id:'sk2',level:0},{id:'sk3',level:2}],
          equips:[{id:'first',type:'D',level:1},{id:'skip',type:'B',level:0}]};
        const two={...one,id:'char_2',name:'未拥有',own:false,elite:0,potential:0,level:0};
        const parsed=parseOperFile('\ufeff'+JSON.stringify([one,two]));
        assert.deepEqual(parsed[1],{id:'char_2',name:'未拥有',own:false,rarity:6});
        const html=operFileRows(parsed);
        assert.match(html,/&lt;img&gt;/);assert.match(html,/技能等级 7 · 专精 3\/0\/2 · 模组 Δ \(D\) 1 级/);
        assert.doesNotMatch(html,/<img>|hidden|skip|β/);
        assert.doesNotMatch(JSON.stringify(parsed),/private/);
        assert.equal(parseOperFile(snapshotFile('oper','json').text).length,3);
        assert.equal(JSON.stringify(TOOLS_STATE),before);assert.equal(pending.length,0);
        """)

    def test_desktop_file_training_filters_include_later_pages_and_ignore_missing_fields(self):
        self.check_js(r"""
        const raw=Array.from({length:100},(_,i)=>({id:'char_'+i,own:i!==0,name:'干员'+i}));
        const skill={id:'s',level:3},equip={id:'e',type:'Y',level:3};
        for (const i of [0,1,99]) Object.assign(raw[i],{skills:[skill],equips:[equip],potential:1,mainSkillLevel:7});
        raw[2].skills=[{...skill,level:2}];raw[3].equips=[{...equip,level:1}];
        raw[4].skills=[{...skill,level:0}];raw[4].equips=[{...equip,level:0}];
        const rows=parseOperFile(JSON.stringify(raw)), before=JSON.stringify(rows);
        const page=(view,text="",n=0)=>operFilePage(rows,{view,text,page:n});
        for(const [key,n] of Object.entries({own:99,missing:1,low:2,rank7:2,mastery:3,max:2,module:3,mod3:2,other:0}))
          assert.equal(page(key).matches.length,n,key);
        assert.equal(page('module','ＣＨＡＲ＿９９').items[0].name,'干员99');
        assert.equal(page('own','干员0').items.length,0);
        assert.equal(page('all','',100).page,2);assert.equal(page('all','',2).items.length,20);
        assert.equal(page('rank7','',100).page,0);
        assert.equal(JSON.stringify(rows),before);
        """)

    def test_training_exports_keep_order_and_do_not_expose_hidden_fields(self):
        self.check_js(r"""
        const rows=parseOperFile(JSON.stringify([
          {name:'=x|<img>',id:'@1',own:true,elite:0,mainSkillLevel:7,private:'hidden',
           skills:[{id:'hidden-a',level:3},{id:'hidden-b',level:0}],
           equips:[{id:'hidden-x',type:'X',level:2},{id:'hidden-y',type:'Y',level:0},{id:'hidden-d',type:'D',level:1}]},
          {name:'乙',id:'b',own:false,elite:2,level:90,mainSkillLevel:7}]));
        const csv=operFileTable(rows,'csv'), md=operFileTable(rows,'md');
        assert.ok(csv.startsWith('\ufeff'));assert.match(csv,/"'=x\|<img>","'@1"/);
        assert.match(csv,/"7","3\/0","X2 D1"/);
        assert.match(csv,/"乙","b","","","","否","","","",""/);
        assert.doesNotMatch(md,/hidden|<img>|Y0/);assert.match(md,/&#124;.*&#60;img/);
        assert.ok(md.split('\n').every(line=>line.split('|').length===12));
        assert.doesNotMatch(operFileTable(rows.slice(1),'csv'),/技能专精|模组/);
        assert.throws(()=>operFileTable([],'csv'));assert.throws(()=>operFileTable(rows,'json'));
        """)

    def test_synced_training_table_uses_local_names_and_only_confirmed_fields(self):
        self.check_js(r"""
        const input=[{name:"甲",id:"char_1",elite:2,level:80,skill:7,potential:4,mastery:[3,null,0],
          modules:{X:3,Y:0,D:null,other:2},token:"secret",private:"hide"},
          {name:"乙",id:"char_2",elite:0,level:1,skill:null,potential:null,mastery:[],modules:{}}];
        const before=JSON.stringify(input);
        const local=new Map([["char_1",{name:"甲",rarity:6,names:{en:"One"}}],
          ["char_2",{name:"旧干员",rarity:5,names:{en:"Two"}}]]);
        const rows=trainingTableRows(input,local);
        const view=(text,view)=>operFilePage(rows,{text,view,page:0}).matches;
        assert.equal(view("ＯＮＥ","mod3")[0].rarity,6);
        assert.equal(view("Two","all").length,0);
        assert.equal(view("char_2","all")[0].rarity,undefined);
        for (const key of ["low","mastery","rank7","max","module","mod3"]) assert.equal(view("",key).length,1);
        assert.equal(view("","missing").length,0);
        assert.match(operFileRows(rows),/专精 3\/\?\/0.*部分模组等级未知/);
        const csv=operFileTable(rows,"csv",true);
        assert.match(csv,/"甲","char_1","6","2","80","是","4","7","3\/\?\/0","X3"/);
        assert.doesNotMatch(csv,/secret|hide|other|Y0|One|Two/);
        assert.match(operFileTable(rows.slice(1),"md",true),/技能等级.*技能专精.*模组/);
        assert.equal(before,JSON.stringify(input));
        """)

    def test_training_json_roundtrip_only_exports_public_data_and_preserves_skill_positions(self):
        self.check_js(r"""
        const base={name:'甲',id:'char_002_amiya',elite:2,level:70,potential:3,skill:7,
          mastery:[0,3],skill_ids:['skcom_quickattack1','skchr_amiya_2'],modules:{X:2},
          module_ids:{X:'uniequip_002_amiya'},token:'secret'};
        const index=new Map([[base.id,{name:'甲',rarity:5,names:{en:'private alias'}}]]);
        const rows=trainingTableRows([base],index);
        const {text,partial}=trainingExport(rows);
        assert.equal(partial,0);
        assert.doesNotMatch(text,/secret|private|aliases|version|token|module_ids|skill_ids/);
        assert.deepEqual(parseOperFile(text),[{id:base.id,name:'甲',own:true,rarity:5,elite:2,
          level:70,potential:3,mainSkillLevel:7,
          skills:[{id:'skcom_quickattack1',level:0},{id:'skchr_amiya_2',level:3}],
          equips:[{id:'uniequip_002_amiya',type:'X',level:2}]}]);
        const old=trainingTableRows([{...base,skill_ids:undefined,module_ids:undefined}],index);
        const legacy=trainingExport(old);
        assert.equal(legacy.partial,1);
        assert.doesNotMatch(legacy.text,/skills|equips/);
        assert.equal(parseOperFile(legacy.text)[0].mainSkillLevel,7);
        const incomplete=trainingTableRows([{...base,mastery:[null,3]}],index);
        const fallback=trainingExport(incomplete);
        assert.equal(fallback.partial,1);
        assert.doesNotMatch(fallback.text,/skills/);
        assert.match(fallback.text,/uniequip_002_amiya/);
        assert.match(operFileTable(incomplete,'csv',true),/\?\/3/);
        assert.throws(()=>trainingExport([...rows,...rows]));
        assert.throws(()=>trainingExport([]));
        assert.throws(()=>trainingExport(Array.from({length:1800},(_,i)=>({
          ...rows[0],id:'char_'+i,name:'界'.repeat(200)
        }))),/缩小筛选范围/);
        """)

    def test_desktop_file_malformed_rows_do_not_admit_partial_results(self):
        self.check_js(r"""
        const ok={id:'a',name:'甲',own:true};
        for(const input of ['null','{}','[]','invalid',' '.repeat(1048577),JSON.stringify([ok,ok]),
          JSON.stringify(Array.from({length:4097},(_,i)=>({...ok,id:'a'+i})))]) assert.throws(()=>parseOperFile(input));
        const skill={id:'s',level:1};
        for(const data of [{id:''},{own:1},{name:'\n'},{level:91},{rarity:7},{elite:3},{potential:'6'},{mainSkillLevel:8},
            {skills:[skill,skill]},{skills:[{id:'s',level:4}]},{equips:[{...skill,type:'<a>'}]},{equips:{}}]) {
          assert.throws(()=>parseOperFile(JSON.stringify([ok,{...ok,id:'b',...data}])),/第 2 行/);
        }
        """)

    def test_depot_sort_search_and_filters_preserve_the_complete_snapshot(self):
        self.check_js(r"""
        const items=[{itemId:'B',itemName:'<img>',count:0},{itemId:'b2',itemName:'新材料',count:3},
          {itemId:'a',count:2},{itemId:'A1',itemName:'已知',count:3}];
        const before=JSON.stringify(items);
        const options={report_item_order:['b2','a'],report_material_ids:['a'],drops:[{value:'a',label:'源岩'}]};
        const list=filter=>depotBrowseRows(items,options,filter).map(r=>r.itemId).join();
        assert.equal(list({}),'b2,a,A1,B');
        assert.equal(list({sort:'less'}),'B,a,b2,A1');
        assert.equal(list({sort:'more'}),'b2,A1,a,B');
        assert.equal(list({sort:'scan'}),'B,b2,a,A1');
        assert.equal(list({kind:'material',text:'源岩'}),'a');
        assert.equal(list({kind:'positive',text:'ｂ'}),'b2');
        assert.equal(list({kind:'zero'}),'B');
        assert.equal(JSON.stringify(items),before);
        TOOLS_STATE.depotItems=items;TOOLS_STATE.depotDone=true;
        assert.doesNotMatch(depotBrowseResult({}),/<img>/);
        assert.equal(snapshotFile('depot','csv').count,4);
        for(const bad of [[...items,items[0]],[{itemId:'a',count:null}],[{itemId:'x',count:'<img>'}]]) {
          assert.equal(depotBrowseRows(bad,options,{}),null);
        }
        """)

    def test_confirmed_depot_gains_are_view_only_and_ignore_unbased_deltas(self):
        self.check_js(r"""
        const items=[{itemId:'1',count:0},{itemId:'2',count:2}];
        const filter={sort:'more',gains:true};
        const read=gains=>depotBrowseRows(items,null,filter,gains).map(r=>[r.itemId,r.count]);
        assert.deepEqual(read({'1':3}),[['1',3],['2',2]]);
        for(const invalid of [null,{'1':1,'3':9},{'1':-1},{'1':true},{'2':Number.MAX_SAFE_INTEGER}])
          assert.deepEqual(read(invalid),[['2',2],['1',0]]);
        assert.equal(depotBrowseRows(items,null,{...filter,kind:'zero'},{'1':3}).length,0);
        Object.assign(TOOLS_STATE,{depotItems:items,depotGains:{'1':3},depotDone:true});
        assert.match(depotBrowseResult(filter),/已确认掉落 \+3/);
        assert.doesNotMatch(depotBrowseResult({}),/已确认掉落/);
        assert.equal(JSON.parse(buildDepotExportText('lolicon'))['1'],0);
        assert.equal(items[0].count,0);
        """)

    def test_full_snapshot_copy_is_explicit_and_rejects_stale_profiles(self):
        self.check_js(r"""
        TOOLS_STATE.tab=1;state.currentView='tools';
        const downloads=[],copies=[],notices=[];
        globalThis.downloadTextFile=(text,name)=>downloads.push(name);
        globalThis.copyTextToClipboard=async text=>{copies.push(JSON.parse(text));return false;};
        globalThis.showNotice=message=>notices.push(message);
        let value='copy';
        const btn={isConnected:true,disabled:false,dataset:{snapshotExport:'oper'},
          closest:()=>({querySelector:()=>({value})})};
        await exportToolSnapshot(btn);
        assert.equal(copies[0].length,3);assert.equal(downloads.length,0);assert.match(notices.pop(),/剪贴板/);
        value='csv';await exportToolSnapshot(btn);assert.equal(downloads.length,1);
        profileSession.pending=true;await exportToolSnapshot(btn);profileSession.pending=false;
        btn.isConnected=false;await exportToolSnapshot(btn);btn.isConnected=true;
        login.account='other';await exportToolSnapshot(btn);
        assert.equal(downloads.length,1);assert.equal(pending.length,0);
        """)

    def test_avatar_mode_requires_matching_name_id_and_active_page(self):
        self.check_js(r"""
        const s=TOOLS_STATE;
        const one={id:'char_012_only',name:'甲',role:'Medic'};
        const wrong={id:'char_013_other',name:'乙',role:'Medic'};
        const dupe={id:'char_014_same',name:'丙',role:'Medic'};
        const bad={id:'char_015_/path',name:'<img>',role:'Medic'};
        globalThis.UI_OPTIONS={by_client:{Bilibili:{operators:[one,wrong,dupe,dupe,bad]}}};
        s.operListTab='notHave';s.operNotOwnList=[one,{...wrong,name:'旧名'},dupe,bad];
        assert.doesNotMatch(operPage().rows,/data-oper-avatar/);
        s.tab=1;s.operAvatarMode=true;
        const rows=operPage().rows;
        assert.equal((rows.match(/data-oper-avatar=/g)||[]).length,1);
        assert.match(rows,/data-oper-avatar="char_012_only"/);
        assert.match(rows,/operCard unowned/);
        assert.doesNotMatch(rows,/<img>|潜能/);
        let trigger, images=0;
        document.createElement=()=>{images++;return {};};
        Object.assign(globalThis,{clearTimeout:()=>{},setTimeout:cb=>{trigger=cb},
          AbortController:class {signal={};abort(){this.signal.aborted=true;}}});
        const slot={isConnected:true,dataset:{operAvatar:one.id}};
        const list={isConnected:true,querySelectorAll:()=>[slot,slot]};
        loadOperAvatars(list);
        const first=trigger();
        const request=pending.shift();
        assert.deepEqual(JSON.parse(request.options.body),{ids:[one.id]});
        assert.equal(request.url,'/api/tools/oper-avatars');
        loadOperAvatars(null);
        assert.equal(request.options.signal.aborted,true);
        request.resolve({[one.id]:'iVBORw0KGgoAAAA='});
        await first;
        assert.equal(images,0);
        loadOperAvatars(list);
        const again=trigger();
        pending.shift().resolve({[one.id]:'https://invalid.example/remote.png'});
        await again;
        assert.equal(images,0);
        """)

    def test_roster_role_and_aliases_require_unique_exact_form_in_current_client(self):
        self.check_js(r"""
        const entries=[
          {id:'char_1',name:'甲',role:'Medic',names:{en:'Doctor',jp:'メディック'}},
          {id:'char_2',name:'甲',role:'Caster',names:{en:'Mage'}},
          {id:'char_3',name:'旧名',role:'Medic'},
          {id:'char_4',name:'丙',role:'Medic'},{id:'char_4',name:'丙',role:'Caster'},
          {id:'char_5',name:'丁',role:'<img>'}];
        globalThis.UI_OPTIONS={by_client:{Bilibili:{operators:entries}}};
        globalThis.SETTINGS_STATE={operatorLanguage:'en'};
        const s=TOOLS_STATE, f=operBrowse();
        s.operOwnList=['甲','甲','乙','丙','丁'].map((name,i)=>({name,id:'char_'+(i+1),rarity:5,own:true}));
        const snapshot=JSON.stringify(s.operOwnList);
        assert.match(renderOperTabs(),/全部职业/);assert.doesNotMatch(operPage().rows,/<img>/);
        f.role='Medic';f.text='メディック';assert.equal(operPage().count,1);
        assert.match(operPage().rows,/Doctor/);assert.match(operPage().rows,/医疗/);
        f.role='Caster';assert.equal(operPage().count,0);
        f.text='ＭＡＧＥ';assert.match(operPage().rows,/术师/);
        let copied='';globalThis.exportToolText=text=>{copied=text};
        runToolAction('copyOper');assert.equal(copied,'Mage');
        f.text='';f.role='unknown';assert.equal(operPage().count,3);
        f.rarity=6;assert.equal(operPage().count,0);
        f.rarity=0;state.profile.adb.client_type='YoStarJP';assert.equal(operPage().count,5);
        assert.equal(JSON.stringify(s.operOwnList),snapshot);
        """)

    def test_desktop_order_uses_real_numbers_and_training_never_applies_to_unowned(self):
        self.check_js(r"""
        const s=TOOLS_STATE,f=operBrowse();
        const make=(id,extra={})=>({id:'char_'+id+'_x',name:'人'+id,own:true,rarity:5,elite:1,level:60,potential:2,...extra});
        s.operOwnList=[make(3),make(10),make(6,{elite:2}),make(5,{level:61}),make(4,{potential:6}),
          make(11,{potential:'6'}),make(9,{rarity:6,elite:0}),make(1,{id:'char_485_pallas',rarity:3})];
        const before=JSON.stringify(s.operOwnList);
        f.sort='desktop';
        assert.equal(visibleOperators().map(op=>op.name).join(), '人1,人9,人6,人5,人4,人10,人3,人11');
        for(const [filter,n] of Object.entries({e0:1,e1:6,e2:1,full:1,unknown:1,low:6})) {
          f.progress=filter;assert.equal(operPage().count,n);
        }
        f.progress='full';let copied='';
        globalThis.exportToolText=text=>{copied=text};runToolAction('copyOper');assert.equal(copied,'人4');
        assert.equal(JSON.stringify(s.operOwnList),before);
        s.operListTab='notHave';
        s.operNotOwnList=[make(5,{own:false,level:90}),make(8,{own:false,level:1})];
        assert.equal(visibleOperators().map(op=>op.name).join(),'人8,人5');
        assert.doesNotMatch(operPage().rows,/Lv|潜能/);
        s.operListTab='have';assert.equal(operPage().count,1);
        """)

    def test_roster_paging_search_and_copy_include_matches_beyond_first_200(self):
        self.check_js(r"""
        const s=TOOLS_STATE;
        s.operOwnList=Array.from({length:245}, (_,i)=>({name:'干员'+i,id:'char_'+i,own:true,rarity:1+i%6}));
        const untouched=JSON.stringify(s.operOwnList);
        const browse=operBrowse();
        browse.page=99;
        assert.equal(operPage().page,6);assert.match(operPage().rows,/干员244/);
        globalThis.operatorDisplayName=name=>name==='干员244'?'Local Name':name;
        for (const text of [' LOCAL Name ','ＣＨＡＲ＿２４４','干员244']) {
          browse.text=text;assert.equal(operPage().count,1);assert.match(operPage().rows,/Local Name/);
        }
        browse.rarity=6;assert.equal(operPage().count,0);
        browse.text='';browse.page=1;
        let copied='';
        globalThis.exportToolText=text=>{copied=text};
        runToolAction('copyOper');
        assert.equal(copied.split('\n').length,40);
        browse.rarity=0;runToolAction('copyOper');assert.equal(copied.split('\n').length,245);
        assert.ok(copied.endsWith('Local Name'));assert.equal(JSON.stringify(s.operOwnList),untouched);
        assert.ok(!TOOLS_PERSISTED_FIELDS.includes('operBrowse'));
        s.operListTab='notHave';s.operNotOwnList=[{name:'<img>',id:'<b>',rarity:'5',potential:3}];
        assert.doesNotMatch(operPage().rows,/<img>|<b>|★|潜能/);
        browse.text='private';login.account='different';
        const reset=loadToolsStateFromServer();assert.equal(operBrowse().text,'');
        pending.shift().resolve({identity:'two'});await reset;
        assert.equal(operPage().count,0);
        """)

    def test_shortlist_filters_complete_combinations_without_pruning_candidates(self):
        self.check_js(r"""
        assert.match(render(), /甲 · 潜能 4/);
        assert.match(renderOperTabs(), /潜能 4/);
        const original = JSON.stringify(state.profile);
        const extra = {tags:['输出'],level:4,opers:[ops[2]]};
        RECRUIT_REVIEW.picks.set('a','甲');
        for (const view of ['picked','low','missing']) {
          RECRUIT_REVIEW.view = view;
          const text = recruitResults([combo,extra], 'Official');
          for (const token of ['1 / 2 组','甲','乙 · 未拥有','丙 · 潜能 6','最低 3★']) assert.ok(text.includes(token));
          assert.doesNotMatch(text,/输出/);
        }
        TOOLS_STATE.showPotential=false;
        assert.match(render(), /乙/);
        assert.doesNotMatch(render(),/潜能 4|未拥有/);
        const many = Array.from({length:25},()=>({...combo,opers:Array.from({length:16},(_,i)=>({...ops[1],name:'候选'+i}))}));
        assert.equal(recruitResults(many,'Official').match(/候选15/g).length,25);
        assert.equal(JSON.stringify(state.profile),original);
        assert.equal(pending.length,0);
        """)

    def test_recruit_candidate_order_and_max_potential_keep_whole_combinations(self):
        self.check_js(r"""
        recruitReviewScope('Official');const roster=recruitRoster('Official');
        const candidates=[ops[2],ops[0],ops[1]].map(op=>({...op,level:4}));
        const mixed={tags:['近卫干员'],level:4,opers:[...candidates,{name:'稀有',level:5,id:'special'}]};
        const before=JSON.stringify(mixed);
        const order=(row,box)=>orderedRecruitCandidates(row,box).map(op=>op.id).join();
        assert.equal(order(mixed,roster),'special,b,a,c');
        assert.equal(order(mixed,null),'special,c,a,b');
        assert.equal(order({...mixed,level:3},roster),'special,c,a,b');
        assert.equal(order({level:1,opers:candidates.map(op=>({...op,level:1}))},roster),'b,a,c');
        const extra={tags:['远程位'],level:4,opers:[ops[2]]};
        const show=view=>{ RECRUIT_REVIEW.view=view;return recruitResults([mixed,extra],'Official'); };
        assert.match(show('full'),/2 \/ 2 组/);
        assert.match(show('full'),/潜能 6（满潜）/);
        assert.match(show('improve'),/1 \/ 2 组/);
        assert.match(show('improve'),/最低 4★.*稀有.*乙 · 未拥有.*甲 · 潜能 4.*丙 · 潜能 6/s);
        assert.doesNotMatch(show('improve'),/远程位/);
        TOOLS_STATE.showPotential=false;
        assert.doesNotMatch(show('full'),/data-rec-state|满潜|未拥有/);
        assert.equal(RECRUIT_REVIEW.view,'all');
        assert.equal(JSON.stringify(mixed),before);
        """)

    def test_recruit_potential_source_is_explicit_version_bound_and_never_merges_missing(self):
        self.check_js(r"""
        const s=TOOLS_STATE, version='b'.repeat(32);
        s.yituliu={version,synced_at:'2026-12-21T00:00:00Z',
          operators:[{id:'a',name:'Alias',potential:6},{id:'c',name:'丙',potential:1}]};
        const before=JSON.stringify([s.yituliu,s.operOwnList,s.operNotOwnList,combo,buildRecruitCalcParams()]);
        const choose=(checked=true)=>changeRecruitTraining({checked,dataset:{recTraining:version}});
        assert.match(render(),/甲 · 潜能 4/);
        RECRUIT_REVIEW.view='missing';
        choose();
        const html=render();
        assert.equal(RECRUIT_REVIEW.view,'all');
        assert.match(html,/甲 · 潜能 6（满潜）/);
        assert.match(html,/乙 · 未知/);
        assert.match(html,/丙 · 潜能 1/);
        assert.doesNotMatch(html,/未拥有|Alias/);
        assert.equal(JSON.stringify([s.yituliu,s.operOwnList,s.operNotOwnList,combo,buildRecruitCalcParams()]),before);
        assert.ok(!s.yituliuReview && !s.yituliuAssist);
        RECRUIT_REVIEW.view='full';
        assert.match(render(),/最低 3★/);
        s.yituliu={...s.yituliu,version:'a'.repeat(32)};
        choose();assert.equal(RECRUIT_REVIEW.training,'');
        RECRUIT_REVIEW.view='all';
        assert.match(render(),/甲 · 潜能 4/);
        assert.equal(pending.length,0);
        """)

    def test_synced_potential_without_a_scan_still_requires_current_identity_client_and_unique_ids(self):
        self.check_js(r"""
        const s=TOOLS_STATE, version='f'.repeat(32);
        s.operDone=false;
        s.yituliu={version,synced_at:'2026-12-21T00:00:00Z',
          operators:[{id:'a',potential:6},{id:'a',potential:3},{id:'b',potential:2},{id:'c',potential:null}]};
        render();
        const choose=()=>changeRecruitTraining({checked:true,dataset:{recTraining:version}});
        choose();
        const html=render();
        assert.match(html,/甲 · 未知/);
        assert.match(html,/乙 · 潜能 2/);
        assert.match(html,/丙 · 已拥有 · 潜能未知/);
        assert.doesNotMatch(recruitResults([combo],'YoStarEN'),/data-rec-training|潜能 2/);
        assert.doesNotMatch(render(),/潜能 2/);
        choose();profileSession.pending=1;
        assert.doesNotMatch(render(),/data-rec-training|潜能 2/);
        profileSession.pending=0;choose();login.account='other';
        assert.doesNotMatch(render(),/data-rec-training|潜能 2/);
        assert.equal(RECRUIT_REVIEW.training,'');
        assert.equal(pending.length,0);
        """)

    def test_malformed_missing_or_cross_client_roster_is_never_matched_by_name(self):
        self.check_js(r"""
        TOOLS_STATE.operOwnList.push({...ops[0],own:true,potential:2});
        TOOLS_STATE.operOwnList[1].potential='1';
        TOOLS_STATE.operNotOwnList[0].own=undefined;
        assert.doesNotMatch(render(),/潜能 [124]/);
        assert.match(render(),/甲 · 未知/);
        assert.match(render(),/乙 · 未知/);
        assert.match(render(),/丙 · 已拥有 · 潜能未知/);
        assert.equal(recruitRoster('YoStarJP'),null);
        RECRUIT_REVIEW.picks.set('a','甲');
        assert.match(recruitResults([combo],'YoStarJP'),/无同服完整/);
        assert.equal(RECRUIT_REVIEW.picks.size,0);
        assert.match(recruitResults([{...combo,opers:[...ops,null]}],'Official'),/数据不完整/);
        const invalid=loadToolsStateFromServer();
        pending.shift().resolve({identity:'one',operbox:{own:[{...ops[0],own:true,potential:3}],synced_at:'bad'}});
        await invalid;
        assert.equal(recruitRoster('Official'),null);
        assert.equal(TOOLS_STATE.recruitCombinations.length,0);
        """)

    def test_replayed_results_only_request_a_server_read_and_old_records_never_cross_accounts(self):
        self.check_js(r"""
        const saved={type:'maa.tools.recognition',detail:{identity:'one',tool:'recruit',saved:true}};
        for (const identity of [undefined,'other']) handleToolEvent({...saved,detail:{...saved.detail,identity}});
        for (const type of ['maa.tools.operbox','maa.tools.recruit_calc']) {
          handleToolEvent({type,detail:{identity:'one',done:true,what:'result',tags:['old'],result:[combo]}});
        }
        assert.equal(pending.length,0);
        const newer=handleToolEvent(saved);
        assert.match(pending[0].url,/tools\/state/);
        assert.ok(!pending[0].options.method);
        pending.shift().resolve({...data,recruit:{tags:['输出'],result:[]}});await newer;
        assert.deepEqual(TOOLS_STATE.recruitTags,['输出']);
        assert.equal(TOOLS_STATE.recruitSpecialTag,'');
        const failed={...saved,message:'未覆盖',detail:{...saved.detail,saved:false}};
        handleToolEvent(failed);
        assert.equal(TOOLS_STATE.recruitInfo,'未覆盖');
        const older=loadExecutionRecords(), latest=loadExecutionRecords();
        const a=pending.shift(), b=pending.shift();
        assert.match(a.url,/profile_name=local&identity=one/);
        b.resolve({id:2});await latest;
        a.resolve({id:1});await older;
        assert.equal(executionRecords.id,2);
        const delayed = loadExecutionRecords(), late=pending.shift();
        login.account='new';
        assert.match(renderToolTab(), /配置来源已变化/);
        assert.equal(recruitRoster('Official'),null);
        handleToolEvent(saved);assert.equal(pending.length,0);
        for (const account of ['new','original']) {
          login.account=account;
          const switched=loadToolsStateFromServer();
          pending.shift().resolve({identity:account==='new'?'two':'one'});await switched;
        }
        late.resolve({id:3});await delayed;
        assert.equal(executionRecords,null);
        """)

    def test_result_during_autosave_waits_for_the_new_version_then_reads_once(self):
        self.check_js(r"""
        globalThis.profileEditVersion=2;
        handleToolEvent({type:'maa.tools.recognition',detail:{identity:'one',tool:'operbox',saved:true}});
        assert.equal(pending.length,0);
        profileSession.savedVersion=2;
        profileSession.tag='next';
        const read=refreshToolsIdentity();
        const next=pending.shift();
        assert.equal(next.options.headers['If-Match'],'next');
        next.resolve({...data,operbox:{...data.operbox,own:[{...ops[0],own:true,potential:5}]}});
        await read;
        assert.match(render(),/甲 · 潜能 5/);
        refreshToolsIdentity();
        assert.equal(pending.length,0);
        """)

    def test_replay_uses_calculation_only_and_normalizes_translations(self):
        self.check_js(r"""
        const html=renderRecruitHistory([{ended_at:'2026-12-24',status:'failed',truncated:true,events:[
          {kind:'detected',tags:['<img src=x>']}, {kind:'special',tag:'<script>'}, {kind:'confirm'},
          {kind:'result',level:4,combinations:[{level:4,tags:['<test>']}]}, {kind:'selected',tags:['<test>']}]}]);
        assert.doesNotMatch(html,/<img|<script|<test>/);
        assert.match(html,/任务失败.*部分记录/);
        assert.match(html,/尝试点选/);
        assert.match(html,/不代表招募成功/);
        const reasons=renderRecruitHistory([{ended_at:'2026-12-24',status:'failed',events:[
          {kind:'refresh_request'}, {kind:'refreshed',count:1},
          {kind:'refreshed',count:4,refresh_limit:3,requested:true}, {kind:'error',reason:'refresh_limit',refresh_limit:3},
          {kind:'error',reason:'recognition'}, {kind:'error'}, {kind:'error',reason:'refresh_limit',refresh_limit:'<img>'}]}]);
        assert.match(reasons,/未收到次数回执/);
        assert.match(reasons,/尝试刷新 1 次，/);
        assert.match(reasons,/已发起标签刷新确认，核心报告尝试刷新 4 次（核心上限 3）/);
        assert.doesNotMatch(reasons,/已刷新/);
        assert.match(reasons,/刷新已达到上限（核心上限 3）/);
        assert.match(reasons,/自动公招识别失败.*公招子任务报错/);
        assert.doesNotMatch(reasons,/<img/);
        assert.equal(recruitReplayButton([]),'');
        state.profile.adb.client_type='YoStarEN';
        toolsScope=currentToolsScope();
        editRecruitReview({dataset:{recReplay:'["Healing"]'}});
        assert.equal(TOOLS_STATE.tab,9);
        const q=pending.shift();
        assert.equal(q.url,'/api/tools/recruit/calculate');
        assert.deepEqual(JSON.parse(q.options.body),{client_type:'YoStarEN',tags:['Healing'],nine_hours:true});
        q.resolve({tags:[{value:'治疗',label:'Healing'}],selected:['治疗'],combinations:[combo],pool_size:3});
        await Promise.resolve();
        assert.match(renderRecruitCalcPicker(),/data-rc-tag="治疗" checked/);
        assert.equal(pending.length,0);
        """)

    def test_tool_time_is_bounded_and_identity_is_sent_on_live_action_only(self):
        self.check_js(r"""
        updateRecruitTime('4-h','8');updateRecruitTime('4-m','59');
        assert.equal(buildRecruitCalcParams().recruitment_time['4'],530);
        updateRecruitTime('4-h','9');
        assert.equal(buildRecruitCalcParams().recruitment_time['4'],540);
        assert.deepEqual(buildRecruitCalcParams().confirm,[-1]);
        TOOLS_STATE.recruitInfo='正在识别……';
        fireToolBackend('startRecruit');
        const q=pending.shift();
        assert.equal(q.options.headers['X-MAA-Tools-Identity'],'one');
        handleToolEvent({type:'maa.tools.recognition',message:'未覆盖',detail:{identity:'one',tool:'recruit',saved:false}});
        q.resolve({ok:true});await Promise.resolve();
        assert.equal(TOOLS_STATE.recruitInfo,'未覆盖');
        """)
