"""Run classic browser scripts against fake controls and fake sockets. No live console."""
import shutil
import subprocess
import unittest
from pathlib import Path


PRELUDE = r'''
const fs=require('node:fs'),vm=require('node:vm');
const c=vm.createContext({assert:require('node:assert/strict')});
function js(code){return vm.runInContext(code,c);}
function load(file){js(fs.readFileSync(file,'utf8'));}
js(`
 const window=globalThis, ops=[], fields=new Map(), state={profile:{},currentView:'basement',runnerState:'Idle'};
 const isRunnerBusy=()=>state.runnerState==='Running';
 const document={activeElement:null,querySelector:()=>null};
 function $(id){
   if(!fields.has(id)) fields.set(id, {id,hidden:false,disabled:false,dataset:{},tabIndex:0,
     setAttribute(k,v){this[k]=v;},focus(){document.activeElement=this;},scrollIntoView(){},
     close(){this.open=false;},click(){ops.push('click:'+id);}});
   return fields.get(id);
 }
`);
'''

QUICK = r'''
load('shared/quickActions.js');
js(`
 const enabled=new Set(['basement','settings','copilot','tools']);
 const MaaFeatures=window.MaaFeatures={isEnabled:id=>enabled.has(id),has:()=>true};
 const navigateToView=id=>{state.currentView=id;return true;};
 const setToolsTab=id=>ops.push('tab:'+id);
 const locateSettingsResult=({key})=>ops.push('locate:'+key);
 const openSettingsSearch=()=>ops.push('search'),openSupport=()=>ops.push('support');
 const trigger=key=>{$('quickDialog').open=true;activateQuickAction(key);};
`);
'''


@unittest.skipUnless(shutil.which('node'), 'Node unavailable')
class QuickActionsUiTests(unittest.TestCase):
    def node(self, script, setup=QUICK):
        p = subprocess.run(['node', '-'], input=PRELUDE+setup+'js(`'+script+'`);',
                           encoding='utf-8', capture_output=True, timeout=12,
                           cwd=Path(__file__).resolve().parents[1]/'web')
        self.assertEqual(p.returncode,0,p.stderr)

    def test_no_dynamic_action_or_showing_disabled_features(self):
        self.node(r'''
          const list=()=>quickChoices.filter(quickAllowed).map(([key])=>key);
          assert.equal(list().length,10);
          enabled.delete('settings');state.profile=null;
          assert.deepEqual(list(),['status','editor','logs','copilot','support']);
          for (const k of ['search','restart','run','stop','review','preview','records','__proto__','constructor']) trigger(k);
          assert.deepEqual(ops,[]); assert.equal(state.currentView,'basement');
          enabled.add('settings');state.profile={};$('queuePreviewButton').disabled=true;trigger('preview');
          $('queuePreviewButton').disabled=false;
          for (const k of list()) trigger(k);
          assert.deepEqual(ops,['click:queuePreviewButton','tab:6','search','locate:timer','locate:connection','support']);
          document.querySelector=()=>({});trigger('preview');assert.equal(ops.length,6);
        ''')

    def test_shortcut_does_not_take_over_input_composition_and_dialogs(self):
        self.node(r'''
          const key=extra=>quickShortcut({key:'/',ctrlKey:true,...extra});
          assert(key());assert(key({ctrlKey:false,metaKey:true}));
          for (const extra of [{ctrlKey:false},{metaKey:true},{altKey:true},{shiftKey:true},{repeat:true},{key:'Enter'},
            {defaultPrevented:true},{isComposing:true},{keyCode:229},{target:{isContentEditable:true}},
            {target:{closest:desc=>desc.includes('select')}}]) assert(!key(extra));
          document.activeElement={closest:sel=>sel.includes('textarea')};assert(!key());
          document.activeElement=null;document.querySelector=sel=>sel.includes('dialog[open]');assert(!key());
          document.querySelector=()=>null;$('quickButton').disabled=true;assert(!key());
        ''')

    def test_keyboard_wraps_but_never_clicks_or_overrides_modifiers(self):
        self.node(r'''
          const buttons=['a','b','c','d'].map($),move=(key,i,extra)=>moveQuickFocus({key,preventDefault(){},...extra},buttons,i,2);
          assert(move('ArrowUp',0));assert.equal(document.activeElement.id,'c');
          assert(move('ArrowRight',3));assert.equal(document.activeElement.id,'a');
          assert(move('End',0));assert.equal(document.activeElement.id,'d');
          for (const extra of [{ctrlKey:true},{altKey:true},{shiftKey:true},{isComposing:true}]) assert(!move('Home',3,extra));
          assert(!move('Enter',0));assert(!move('Tab',0));assert(!move('Enter',-1));assert.deepEqual(ops,[]);
        ''')

    def test_badge_uses_state_only_and_review_does_not_clear_on_disconnect(self):
        self.node(r'''
          state.runnerState='Running'; syncQuickStatus();assert.equal($('quickBadge').textContent,'运行中');
          state.eventsDisconnected=true;syncQuickStatus();assert.equal($('quickButton').dataset.tone,'warn');
          state.runReview={reason:'private'};syncQuickStatus();assert.equal($('quickBadge').textContent,'需复核');
          assert(!String($('quickStatus').textContent).includes('private'));trigger('status');
          assert(state.runReview);assert.equal(document.activeElement.id,'runReviewPanel');assert.deepEqual(ops,[]);
          state.eventsDisconnected=false;state.runnerState='Idle';state.runReview=null;state.runnerStatusReady=false;
          syncQuickStatus();assert(!$('quickBadge').hidden);state.runnerStatusReady=true;syncQuickStatus();assert($('quickBadge').hidden);
        ''')

    def test_switching_away_from_monitor_closes_it_and_old_frames_do_not_touch_next_socket(self):
        self.node(r'''
          renderToolsView=()=>{};persistToolsState=()=>{};updatePeepFrame=()=>assert.fail('stale frame');
          TOOLS_STATE.tab=4;TOOLS_STATE.peeping=true;startPeepSocket();
          const old=peepSocket;setToolsTab(4);assert(TOOLS_STATE.peeping);
          setToolsTab(2);assert.equal(peepSocket,null);assert(!TOOLS_STATE.peeping);assert(old.closed);
          setToolsTab(4);assert.equal(peepSocket,null);
          TOOLS_STATE.peeping=true;startPeepSocket();const fresh=peepSocket;assert.notEqual(fresh,old);
          old.onopen();old.onmessage({data:JSON.stringify({ok:true,data:'private'})});old.onerror();old.onclose();
          assert.equal(peepSocket,fresh);assert(TOOLS_STATE.peeping);assert.deepEqual(ops,[]);
          fresh.onopen();assert.equal(ops.length,1);stopPeepStream();assert(fresh.closed);
        ''',setup=r'''
js(`
 const location={protocol:'https:',host:'mock'},appUrl=x=>'/proxy'+x;
 const MaaStorage={readObject:()=>null};
 class WebSocket {
    static OPEN=1;readyState=1;
    constructor(url){assert.equal(url,'wss://mock/proxy/api/peep');}
    send(frame){ops.push(frame);} close(){this.closed=true;}
 }
`);
load('views/tools/index.js');
''')

    def test_invalid_form_is_not_discarded_by_reselecting_or_cancelled_navigation(self):
        self.node(r'''
          const node=$('taskEditor');let text='invalid';node.querySelectorAll=()=>[{id:'id',value:text}];
          let accepted=false,count=0;window.confirm=()=>{count++;return accepted;};
          lastTaskForm='unchanged';taskFormRejected=true;
          assert.equal(canLeaveTaskEditor(),false);accepted=true;assert.equal(canLeaveTaskEditor(),true);
          lastTaskForm=taskFormValues();assert.equal(canLeaveTaskEditor(),true);assert.equal(count,2);
          text='edited';taskFormRejected=false;assert.equal(canLeaveTaskEditor(),true);assert.equal(count,2);
        ''',setup="load('views/basement/taskEditor.js');")

    def test_mode_only_navigation_does_not_save_or_change_review_version(self):
        self.node(r'''
          const node=$('taskEditor');let value='initial';node.querySelectorAll=()=>[{id:'id',value}];
          state.selectedTask=0;state.profile.tasks=[{type:'StartUp'}];
          const isProfileEditingLocked=()=>false,persistSettingMode=()=>{},scheduleSave=()=>ops.push('save');
          const collectTaskEditor=()=>ops.push('collected');renderEditor=()=>{lastTaskForm=taskFormValues();};
          renderEditor();setSettingMode('general');setSettingMode('advanced');assert.deepEqual(ops,[]);
          value='new draft';setSettingMode('general');assert.deepEqual(ops,['collected','save']);
        ''',setup="load('views/basement/taskEditor.js');")
