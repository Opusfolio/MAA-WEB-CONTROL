"""Exercise the actual browser API helper with a closed in-memory transport."""

import shutil
import subprocess
import unittest
from pathlib import Path


@unittest.skipUnless(shutil.which("node"), "node is not available")
class FrontendGuardTest(unittest.TestCase):
    def test_approval_is_one_retry_only_and_never_leaks_to_the_next_request(self):
        script = r"""
        const assert = require('node:assert/strict'), vm = require('node:vm'), fs = require('node:fs');
        let accept = false, prompts = 0, logins = 0;
        const sent = [], responses = [];
        const context = vm.createContext({
          window:{confirm:message=>{ assert.match(message, /碎石/); prompts++; return accept; }},
          promptForAccess:()=>logins++,
          appUrl:require('./tests/app_url.cjs')('/proxy/maa/'),
          fetch:async (url, init)=>{
            sent.push({url, ...init, headers:{...init.headers}});
            const status = responses.shift();
            assert.ok(status, 'unexpected request');
            return {status, ok:status===200, text:async()=>String(status), json:async()=>status===428
              ? {detail:{message:'碎石',confirmation:'single-use'}} : {ok:true}};
          }
        });
        vm.runInContext(fs.readFileSync('web/core/api.js','utf8'),context);
        const options = {method:'POST',body:'{"profile_name":"fixture"}',headers:{'X-Example':'test'}};
        const run = ()=>context.api('/api/run',options);
        (async()=>{
          responses.push(428);
          await assert.rejects(run(),/取消/);
          assert.equal(sent.length,1);
          accept = true;
          responses.push(428,200,200);
          assert.equal((await run()).ok,true);
          assert.equal((await run()).ok,true);
          assert.equal(sent.length,4);
          assert.equal(sent[2].headers['X-MAA-Confirmation'],'single-use');
          assert.equal(sent[2].headers['X-Example'],'test');
          assert.equal(options.headers['X-MAA-Confirmation'],undefined);
          assert.equal(sent[3].headers['X-MAA-Confirmation'],undefined);
          assert.ok(sent.every(r=>r.url==='/proxy/maa/api/run' && r.body===options.body));
          responses.push(428,428);
          await assert.rejects(run(),/失效/);
          assert.equal(prompts,3);
          assert.equal(sent.length,6);
          responses.push(401);
          await assert.rejects(run(),/401/);
          assert.equal(logins,1);
          assert.equal(sent.length,7);
        })().catch(e=>{ console.error(e); process.exitCode=1; });
        """
        result = subprocess.run(["node", "-e", script], cwd=Path(__file__).resolve().parents[1],
                                capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
