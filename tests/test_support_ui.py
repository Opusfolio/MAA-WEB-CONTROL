"""No browser or requests: exercise the exported diagnostic boundary with fake controls."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from app.diagnostics import build_support_preview


BOOT = r"""
const vm = require('node:vm'), fs = require('node:fs');
const ctx = vm.createContext({assert:require('node:assert/strict'),window:{}, AbortController});
vm.runInContext(fs.readFileSync('web/shared/support.js','utf8'),ctx);
vm.runInContext('(async()=>{'+fs.readFileSync(0,'utf8')+'})()',ctx).catch(e=>{console.error(e);process.exitCode=1});
"""
FIXTURE = r"""
const elements = new Map();
function $(key) {
  if(!elements.has(key)) elements.set(key,{replaceChildren(){this.innerHTML='';},querySelector(n){return $(n);}});
  return elements.get(key);
}
$('supportDialog').open=true;
supportPanel={read:0,id:null,busy:false,abort:new AbortController()};
const reads=[], posts=[], saves=[];
const api=(path,opts)=>new Promise((resolve,reject)=>reads.push({path,opts,resolve,reject}));
const fetch=(url,opts)=>new Promise(resolve=>posts.push({url,opts,resolve}));
const appUrl=path=>'/proxy'+path;
Object.assign(globalThis, {$, api, fetch, appUrl});
saveSupportBlob=(b,name)=>saves.push(name);
const result = {preview,preview_id:'a'.repeat(32)};
const response=(mime='application/zip',size=1)=>({ok:true,headers:{get:()=>mime},blob:async()=>({size})});
"""


@unittest.skipUnless(shutil.which('node'), 'node is not available')
class SupportUiTest(unittest.TestCase):
    def js(self, script):
        data = build_support_preview(2, [dict(type='ledger.error',level='error')])
        process = subprocess.run(['node','-e',BOOT],input='const preview='+json.dumps(data)+';'+FIXTURE+script,
                                 text=True,encoding='utf-8',capture_output=True,timeout=12,cwd=Path(__file__).resolve().parents[1])
        self.assertEqual(process.returncode,0,process.stderr)

    def test_server_preview_and_scope_have_no_extensible_text_channels(self):
        self.js(r"""
        assert.match(supportSummary(result),/检查存储空间/);
        for(const bad of [{data:'private'},{web_version:'<img>'},{cards:true},{events:0},{advice:['check_x']},
          {errors:{...preview.errors,other:1}},{levels:{...preview.levels,info:9}},{categories:{...preview.categories,key:1}}]) {
          assert.throws(()=>supportSummary({...result,preview:{...preview,...bad}}));
        }
        const scope={files:2,profiles:0,notifications:false,execution_ledger:false,run_history:true,scheduler:false,tools_state:true};
        assert.match(supportScopeDescription(scope),/默认候选 1/);
        for(const bad of [{files:1},{tools_state:0},{profiles:-1},{extra:'private'}]) assert.throws(()=>supportScopeDescription({...scope,...bad}));
        """)

    def test_out_of_order_reads_close_and_expired_download(self):
        self.js(r"""
        const p=supportPanel;
        const old=loadSupport(p), latest=loadSupport(p);
        reads[1].resolve(result);await latest;
        reads[0].reject(Error('private'));await old;
        assert.equal(p.id,result.preview_id);
        assert.equal($('pre').textContent,JSON.stringify(preview,null,2));
        const pending=downloadSupport(p,false);
        await downloadSupport(p,false); assert.equal(posts.length,1);
        const {url,opts,resolve}=posts.shift();assert.equal(url,'/proxy/api/logs/support');
        assert.equal(opts.method,'POST');assert.equal(opts.redirect,'error');assert.equal(opts.body,JSON.stringify({preview_id:p.id}));
        resolve({ok:false,status:409});await pending;
        assert.equal(p.id,null);assert.equal($('supportDownload').disabled,true);
        await downloadSupport(p,false);assert.equal(posts.length,0);assert.equal(saves.length,0);
        const late=loadSupport(p);$('supportDialog').open=false;reads[2].resolve(result);await late;
        assert.equal(p.id,null);assert.equal($('pre').textContent,'');
        """)

    def test_detailed_export_requires_two_decisions_and_zip_download_cannot_outlive_dialog(self):
        self.js(r"""
        const p=supportPanel;p.id=result.preview_id;
        $('supportDetailed').open=true;window.confirm=()=>true;
        await downloadSupport(p,true);assert.equal(posts.length,0);
        $('supportConsent').checked=true;window.confirm=()=>false;
        await downloadSupport(p,true);assert.equal(posts.length,0);assert.equal($('supportConsent').checked,false);
        for(const res of [response('text/html'),response('application/zip',0),response()]) {
          $('supportConsent').checked=true;window.confirm=()=>true;
          const pending=downloadSupport(p,true);const call=posts.shift();
          assert.equal(call.url,'/proxy/api/logs/archive');assert.ok(!call.opts.body);
          call.resolve(res);await pending;assert.equal($('supportLogs').disabled,true);
        }
        assert.deepEqual(saves,['maa-logs.zip']);
        const late=downloadSupport(p,false);supportPanel=null;posts.shift().resolve(response());await late;
        assert.deepEqual(saves,['maa-logs.zip']);
        """)
