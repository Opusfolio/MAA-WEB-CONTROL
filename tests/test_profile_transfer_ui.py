"""Run the real transfer controller, request guards and download helper against a local VM DOM."""

import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
HARNESS = r"""
const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict');
const elements={}, focus=[], notices=[], calls=[], downloads=[], blobs=[], revoked=[], timers=new Map();
function element(id, attrs='') {
  const node = elements[id] = {id, value:'', textContent:'', hidden:attrs.includes('hidden'),
    disabled:attrs.includes('disabled'), classList:{toggle(){}}, scrollIntoView(){},
    showModal(){this.open=true}, close(){this.open=false; this.onclose?.()},
    click(){if (!this.hidden && !this.disabled) return this.onclick()},
    get innerHTML(){return this.html||''},
    set innerHTML(html){
      this.replaceChildren(); this.html=html;
      for(const [,child,attrs] of html.matchAll(/id="(profileTransfer\w+)"([^>]*)>/g)) {
        this.children.push(element(child,attrs));
      }
    },
    children:[], replaceChildren(){
      for(const child of this.children){child.replaceChildren();delete elements[child.id]}
      this.children=[];this.html='';
    }};
  return node;
}
const dialog=element('profileTransferDialog');
for(const key of ['Dialog','Button','Name','Status']) element('profileConflict'+key);
const context=vm.createContext({assert, dialog, focus, notices, calls, downloads, blobs, revoked, timers,
  AbortController, TextDecoder, TextEncoder, Blob, window:{}, locked:false, isSettingsEditingLocked:()=>context.locked,
  document:{getElementById:id=>elements[id], querySelector:s=>({focus(){focus.push(s)}}),
    createElement:tag=>{assert.equal(tag,'a');return {click(){downloads.push(this.download)},remove(){}}},
    body:{appendChild(){}}},
  URL:{createObjectURL:blob=>{blobs.push(blob);return 'blob:fixture'},revokeObjectURL:url=>revoked.push(url)},
  MaaStorage:{get:()=>null}, frame:()=>new Promise(resolve=>setImmediate(resolve)),
  setTimeout:(fn,delay)=>{timers.set(fn,delay);return fn},clearTimeout:key=>timers.delete(key),
  fetch:(url,options)=>new Promise((resolve,reject)=>calls.push({url,...options,reject,
    reply:(value,status=200)=>resolve({status,ok:status===200,json:async()=>value,text:async()=>'PRIVATE ERROR'})}))
});
for(const name of ['core/state','core/api','shared/toast','views/basement/profiles','views/settings/profileTransfer']) {
  vm.runInContext(fs.readFileSync(`web/${name}.js`,'utf8'),context,{filename:name});
}
let done=false;
process.on('beforeExit',()=>assert.ok(done,'unresolved transfer promise'));
const setup = `
  const field = suffix=>$('profileTransfer'+suffix), status=()=>field('Status').textContent;
  const last=()=>calls.at(-1), tick=ms=>{for(const [fn,time] of timers) if(time===ms){timers.delete(fn);fn()}};
  const tag=JSON.stringify('a'.repeat(64)), nextTag=JSON.stringify('e'.repeat(64));
  state.currentView='settings';state.profile={name:'daily',draft:'DO-NOT-SHARE'};profileSession={name:'daily',tag};
  const saved=state.profile, summary={rows:[{type:'Fight',fields:1}],warnings:['已脱敏 <img src=x>'],
    document:{format:'maa-web-control-template',version:1,tasks:[{type:'Fight',role:'remaining',params:{times:3}}]}};
  const target={name:'官服-早班_Α２',display_name:'中文显示名'}, plan={...summary,...target, plan_id:'f'.repeat(64)};
  const source=JSON.stringify({name:'PRIVATE',adb:{address:'DO-NOT-SHARE'}});
  let reads=0, answer=true, paints=0;
  const refresh=[], prompts=[]; window.confirm=msg=>{prompts.push(msg);return answer;};
  globalThis.showToast=(...args)=>notices.push(args);
  globalThis.loadProfiles=async options=>refresh.push(options);
  globalThis.renderSettingsView=()=>{paints++;syncProfileTransferLock()};
  const file=(data=source)=>{
    const bytes=typeof data==='string'?new TextEncoder().encode(data):data;
    return {name:'PRIVATE.json',size:bytes.byteLength,arrayBuffer:async()=>{reads++;return bytes.buffer}};
  };
  const pick=(f=file())=>{field('File').files=[f];field('File').onchange()};
  const edit=(k,value)=>{field(k).value=value;field(k).oninput()};
  const begin=(f=file())=>{openProfileTransfer('import');pick(f);edit('Name',target.name);edit('DisplayName',target.display_name)};
  const preview=()=>field('Preview').click(), create=()=>field('Create').click(), close=()=>field('Close').click();
  const review=async()=>{const op=preview();await frame();assert.equal(last().url,'/api/profile-import/preview');
    last().reply(plan);await op;assert.ok(!field('Create').disabled,status());};
  const redact=()=>{
    const html=(field('Result')?.innerHTML||'')+(field('Json')?.textContent||'')+(field('Status')?.textContent||'');
    assert.doesNotMatch(html+JSON.stringify([downloads,notices,prompts]),/DO-NOT-SHARE|PRIVATE|<img/);
  };
`;
vm.runInContext('(async()=>{'+setup+fs.readFileSync(0,'utf8')+';redact()})()',context).then(()=>{
  done=true;
}).catch(err=>{done=true; console.error(err); process.exitCode=1;});
"""


@unittest.skipUnless(shutil.which("node"), "node is not available")
class ProfileTransferUITest(unittest.TestCase):
    def js(self, script):
        result = subprocess.run(["node", "-e", HARNESS], input=script, cwd=ROOT,
                                capture_output=True, encoding="utf-8", timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)

    def test_export_waits_for_etag_downloads_only_reviewed_template_and_restores_focus(self):
        self.js(r"""
          let resolve;profileSession.pending=new Promise(yes=>resolve=yes);
          const op=openProfileTransfer('export');assert.equal(calls.length,0);
          profileSession.tag=nextTag;resolve();await frame();
          assert.equal(last().url,'/api/profiles/daily/template');assert.equal(last().method,'POST');
          assert.equal(last().headers['If-Match'],nextTag);assert.equal(last().cache,'no-store');
          assert.equal(last().redirect,'error');assert.equal(last().body,undefined);
          last().reply({...summary,unrelated:'DO-NOT-SHARE'});await op;redact();
          assert.match(field('Result').innerHTML,/剩余理智/);assert.match(field('Result').innerHTML,/&lt;img/);
          assert.equal(blobs.length,0);field('Download').click();
          assert.equal(downloads.join(''),'maa-web-control-template.json');
          const text=await blobs[0].text();assert.equal(text,field('Json').textContent);
          assert.deepEqual(JSON.parse(text),summary.document);tick(1000);assert.equal(revoked.join(''),'blob:fixture');
          close();assert.ok(!dialog.open);assert.equal(dialog.children.length,0);
          assert.equal(focus.at(-1),'[data-profile-transfer="export"]');
        """)

    def test_invalid_template_role_or_extra_fields_and_exact_size_bound(self):
        self.js(r"""
          const task=summary.document.tasks[0];
          for(const invalid of [{role:'unknown'},{type:'Mall'},{id:'PRIVATE'},{params:{}}]) {
            const candidate={...task,...invalid};
            const op=openProfileTransfer('export');last().reply({...summary,rows:[{type:candidate.type,fields:1}],
              document:{...summary.document,tasks:[candidate]}});await op;
            assert.ok(field('Download').disabled);assert.equal(field('Json'),undefined);close();
          }
          task.params={stage:''};
          const limit=512*1024;
          task.params.stage='x'.repeat(limit-JSON.stringify(summary.document).length);
          const exact=openProfileTransfer('export');last().reply(summary);await exact;
          field('Download').click();assert.equal(blobs[0].size,limit);close();
          task.params.stage+='x';const large=openProfileTransfer('export');last().reply(summary);await large;
          assert.ok(field('Download').disabled);assert.equal(blobs.length,1);
        """)

    def test_export_conflict_stale_tag_switch_and_late_response(self):
        self.js(r"""
          const old=openProfileTransfer('export'), stale=last();close();assert.ok(stale.signal.aborted);
          const op=openProfileTransfer('export');stale.reply(summary);await old;
          assert.ok(field('Download').disabled);last().reply(summary);await op;
          profileSession.tag=nextTag;field('Download').click();assert.equal(blobs.length,0);
          assert.ok(field('Download').hidden);close();
          const switched=openProfileTransfer('export');profileSession={...profileSession};last().reply(summary);
          await switched;assert.ok(!dialog.open);
          const conflict=openProfileTransfer('export');last().reply({},412);await conflict;
          assert.ok(profileSession.conflict && $('profileConflictDialog').open);assert.match(status(),/冲突/);
          assert.ok(field('Download').disabled);
        """)

    def test_import_consent_preview_exact_create_and_no_switch_or_replay(self):
        self.js(r"""
          begin();assert.equal(reads,0);assert.equal(calls.length,0);
          assert.match(dialog.innerHTML,/可信/);assert.match(dialog.innerHTML,/原文/);
          const op=preview();preview();await frame();assert.equal(calls.length,1);
          assert.equal(last().url,'/api/profile-import/preview');assert.equal(last().method,'POST');
          assert.deepEqual(JSON.parse(last().body),{document:source,...target});
          last().reply(plan);await op;redact();
          assert.match(field('Result').innerHTML,/<details>/);assert.deepEqual(JSON.parse(field('Json').textContent),plan.document);
          answer=false;create();assert.equal(calls.length,1);answer=true;
          const save=create();create();close();dialog.oncancel({preventDefault(){}});assert.ok(dialog.open);
          assert.equal(calls.length,2);assert.equal(last().url,'/api/profile-import/create');
          assert.equal(last().headers['If-None-Match'],'*');assert.equal(last().redirect,'error');
          assert.deepEqual(JSON.parse(last().body),{document:source,...target,plan_id:plan.plan_id});
          last().reply(target);await save;
          assert.equal(reads,1);assert.equal(paints,1);assert.equal(refresh.length,1);assert.equal(refresh[0].selectInitial,false);
          assert.equal(state.profile,saved);assert.equal(profileSession.tag,tag);assert.match(notices[0][0],/连接/);
          assert.equal(dialog.children.length,0);assert.equal(focus.at(-1),'[data-profile-transfer="import"]');
        """)

    def test_local_validation_refuses_oversize_bad_encoding_and_invalid_names_before_upload(self):
        self.js(r"""
          for (const id of ['中文', '朝日.É_β-٢', '𠮷'.repeat(62)+'12', '中'.repeat(83)+'1', 'A'.repeat(250)]) {
            assert.equal(newProfileId(id),id);
            assert.equal(profileUrl(id),'/api/profiles/'+encodeURIComponent(id));
          }
          begin();for(const bad of ['', '...', 'COM7.backup', 'cOn', 'LPT².中文', ' 中文', '中 文', '中文 ',
            '中\u202e文','中\u2028文','中\u2029文','中\ud800','中文\n','中\\文','中/文','中:文','中*文',
            'A'.repeat(251),'中'.repeat(83)+'12','𠮷'.repeat(63)]) {
            edit('Name',bad);await preview();assert.match(status(),/ID/);
          }
          edit('Name',target.name);
          for(const bad of ['名'.repeat(49),'a\u2066','a\u2028','a\ud800']) {
            edit('DisplayName',bad);await preview();assert.match(status(),/显示名/);
          }
          edit('DisplayName','🟢'.repeat(48));
          for(const invalid of [file(''),{...file(),name:'a.zip'},{...file(),size:512*1024+1}]) {
            pick(invalid);await preview();assert.match(status(),/512/);
          }
          assert.equal(reads,0);pick(file(new Uint8Array([0xd0,0x40])));await preview();assert.equal(calls.length,0);
          pick(file('a'.repeat(512*1024)));const op=preview();await frame();assert.equal(calls.length,1);
          assert.equal(JSON.parse(last().body).display_name,'🟢'.repeat(48));last().reply({},400);await op;
        """)

    def test_file_edits_close_pending_read_newer_previews_and_confirm_changes(self):
        self.js(r"""
          let resolve;begin({...file(),arrayBuffer:()=>new Promise(yes=>resolve=yes)});
          const reading=preview();close();resolve(new TextEncoder().encode(source).buffer);await reading;
          assert.equal(calls.length,0);begin();const old=preview();await frame();const prior=last();
          pick();assert.ok(prior.signal.aborted);const fresh=preview();await frame();prior.reply(plan);await old;
          assert.ok(field('Create').disabled);last().reply(plan);await fresh;assert.ok(!field('Create').disabled);
          edit('Name',target.name);assert.ok(field('Create').hidden);assert.equal(field('Json'),undefined);
          await review();edit('DisplayName',target.display_name);assert.ok(field('Create').disabled);
          await review();window.confirm=()=>{field('File').files=[file()];return true};create();
          assert.ok(field('Create').disabled);assert.ok(calls.every(c=>c.url.endsWith('/preview')));
        """)

    def test_import_rejects_mismatched_preview_and_redacts_all_api_errors(self):
        self.js(r"""
          begin();for(const invalid of [{name:'other'},{display_name:'other'},{plan_id:'f'.repeat(63)},
                                      {document:null},{document:{...summary.document,adb:'PRIVATE'}}]) {
            const op=preview();await frame();last().reply({...plan,...invalid});await op;
            assert.ok(field('Create').disabled);redact();
          }
          for(const [code,hint] of [[409,/定时或远控/],[412,/已存在/],[400,/参数/]]) {
            await review();const save=create();last().reply({},code);await save;assert.match(status(),hint);redact();
            assert.ok(field('Create').disabled && !profileSession.conflict && !field('Preview').disabled);
          }
          assert.equal(refresh.length,0);
        """)

    def test_locks_timeout_lost_reply_and_malformed_success_never_retry(self):
        self.js(r"""
          locked=true;openProfileTransfer('import');assert.ok(!dialog.open);locked=false;
          begin();await review();locked=true;syncProfileTransferLock();
          assert.ok(field('Name').disabled && field('Preview').disabled && field('Create').disabled);
          field('Create').onclick();assert.equal(calls.length,1);
          locked=false;syncProfileTransferLock();const op=create();const pending=last();tick(30000);
          assert.ok(pending.signal.aborted);assert.match(status(),/未确认/);assert.ok(!field('Close').disabled);
          pending.reply(target);await op;assert.equal(refresh.length,0);create();preview();assert.equal(calls.length,2);
          for(const lost of [true,false]) {
            close();begin();await review();const saving=create();
            if(lost) last().reject(new Error('PRIVATE'));else last().reply({...target,name:'other'});
            await saving;assert.match(status(),/未自动重试/);redact();
            assert.ok(field('Preview').disabled && field('Create').disabled);
          }
          assert.equal(refresh.length,0);assert.equal(calls.length,6);
        """)

    def test_switch_during_create_discards_reply_and_failed_refresh_is_not_an_import_failure(self):
        self.js(r"""
          begin();await review();const old=create();profileSession={...profileSession};syncProfileTransferLock();
          assert.ok(!dialog.open && last().signal.aborted);last().reply(target);await old;assert.equal(refresh.length,0);
          profileSession=null;state.profile=null;begin();await review();
          globalThis.loadProfiles=async options=>{refresh.push(options);throw Error('PRIVATE')};
          const save=create();last().reply(target);await save;
          assert.equal(refresh[0].selectInitial,false);assert.equal(state.profile,null);assert.equal(paints,0);
          assert.match(notices[0][0],/已创建.*刷新失败/);assert.ok(!dialog.open);assert.equal(calls.length,4);
        """)

    def test_timeout_drops_deferred_export_and_late_list_refresh_preserves_receipt(self):
        self.js(r"""
          let resume;profileSession.pending=new Promise(yes=>resume=yes);
          const pending=openProfileTransfer('export');tick(30000);assert.match(status(),/超时/);
          resume();await pending;assert.equal(calls.length,0);close();
          begin();await review();globalThis.loadProfiles=()=>new Promise(yes=>resume=yes);
          const save=create();last().reply(target);await frame();tick(30000);
          assert.match(status(),/已创建.*刷新超时/);assert.ok(field('Preview').disabled);
          close();begin();resume();await save;
          assert.equal(paints,0);assert.equal(calls.length,2);assert.ok(dialog.open && field('Create').hidden);
        """)
