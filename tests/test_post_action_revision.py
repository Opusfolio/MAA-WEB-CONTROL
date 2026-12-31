import shutil
import subprocess
import unittest
from pathlib import Path


@unittest.skipUnless(shutil.which("node"), "node is not available")
class PostActionConcurrencyTest(unittest.TestCase):
    def test_paused_command_preserves_legacy_fields_and_only_explicit_enabling_rearms_it(self):
        script = r"""
        const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
        const root={},requests=[],state={postAction:{type:'run_command',command:'docker stop redroid',command_timeout_seconds:90}};
        const ctx=vm.createContext({state,assert,root,requests,busy:false,document:{querySelector:()=>root},
          escapeHtml:s=>s,isRunnerBusy:()=>ctx.busy,showError:e=>{throw e},
          api:async(url,options,onResponse)=>{
            assert.equal(url,'/api/post-action');
            const body=JSON.parse(options.body);
            requests.push(body);
            onResponse({headers:{get:()=>String(Number(options.headers['X-MAA-Scheduler-Revision'])+1)}});
            return body;
          }});
        for(const name of ['basement/postAction','settings/scheduler'])
          vm.runInContext(fs.readFileSync(`web/views/${name}.js`,'utf8'),ctx);
        let done=false;
        process.on('beforeExit',()=>assert.ok(done));
        vm.runInContext(`(async()=>{
          schedulerRevision=4;
          const change=async(id,value,checked=false)=>{
            onPostActionChange({target:{closest:selector=>selector==='#postAction'+id?{value,checked}:null}});
            await schedulerSave;
          };
          renderPostActionControl();
          assert.match(root.innerHTML,/id="postActionCommandEnabled" type="checkbox" checked/);
          assert.match(root.innerHTML,/value="legacy" selected/);
          await change("CommandEnabled",null,false);
          assert.equal(requests[0].type,'none');
          assert.equal(requests[0].command_stop_policy,'skip');
          assert.equal(requests[0].command,'docker stop redroid');
          assert.equal(requests[0].command_timeout_seconds,90);
          assert.equal(currentPostActionPayload().type,'none');
          assert.match(root.innerHTML,/未启用/);
          postCommandEditing=false;renderPostActionControl();
          await change('Input','run_command');
          assert.equal(requests.length,1);
          assert.doesNotMatch(root.innerHTML,/checkbox" checked/);
          await change('CommandInput','docker start redroid');
          await change('TimeoutInput','120');
          assert.equal(requests[1].type,'none');
          assert.equal(requests[2].type,'none');
          busy=true;
          await change('CommandEnabled',null,true);
          assert.equal(requests.length,3);
          busy=false;
          await change('CommandEnabled',null,true);
          assert.equal(requests[3].type,'run_command');
          assert.equal(requests[3].command,'docker start redroid');
          assert.equal(requests[3].command_timeout_seconds,120);
          assert.equal(requests[3].command_stop_policy,'skip');
          assert.doesNotMatch(root.innerHTML,/value="legacy"/);
          await change('StopPolicy','manual');
          assert.equal(requests[4].command_stop_policy,'manual');
          assert.equal(currentPostActionPayload().command_stop_policy,'manual');
          await change('CommandInput','docker stop redroid');
          assert.equal(requests[5].command_stop_policy,'skip');
          await change('CommandInput','');
          await change('CommandEnabled',null,true);
          assert.equal(requests.length,7);
          assert.equal(requests[6].type,'none');
          await change('Input','exit_game');
          await change('Input','run_command');
          assert.deepEqual(Array.from(requests.slice(-2),r=>r.type),['exit_game','none']);
          assert.equal(schedulerRevision,13);
        })()`,ctx).then(()=>done=true).catch(e=>{done=true;console.error(e);process.exitCode=1});
        """
        subprocess.run(["node", "-e", script], cwd=Path(__file__).resolve().parents[1], check=True, timeout=15)

    def test_timers_and_post_actions_share_revision_without_implicit_retries(self):
        script = r"""
        const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
        const requests=[], state={currentView:'basement',postAction:{type:'none'}};
        const context=vm.createContext({state,requests,assert,SETTINGS_STATE:{timers:[]},
          document:{querySelector:()=>null},isRunnerBusy:()=>false,clampNumber:()=>0,
          showError:e=>{throw e},addLocalLog(){},persistSettingsState(){},
          api:async(url,options,onResponse)=>{
            if(!options) {
              assert.equal(url,'/api/post-action');
              return {type:'none'};
            }
            const body=JSON.parse(options.body);
            requests.push([url,options.headers?.['X-MAA-Scheduler-Revision'] ?? body.revision]);
            if(url==='/api/scheduler')return {...body,revision:body.revision+1};
            if(body.type==='stop_redroid')throw Object.assign(Error('conflict'),{status:409});
            onResponse({headers:{get:()=>String(Number(options.headers['X-MAA-Scheduler-Revision'])+1)}});
            return body;
          }});
        for(const name of ['basement/postAction','settings/scheduler'])
          vm.runInContext(fs.readFileSync(`web/views/${name}.js`,'utf8'),context,{filename:name});
        let done=false;
        process.on('beforeExit',()=>assert.ok(done,'unresolved scheduler queue'));
        vm.runInContext(`(async()=>{
          assert.deepEqual(POST_ACTION_OPTIONS.map(o=>o.value),['none','exit_game','stop_redroid','run_command']);
          for(const type of ['exit_emulator','exit_maa','shutdown','sleep','hibernate'])
            assert.equal(normalizePostAction({type}).type,'none');
          schedulerRevision=4;
          await Promise.all([savePostAction('exit_game'),syncTimersToScheduler(),savePostAction('none')]);
          assert.equal(JSON.stringify(requests), JSON.stringify([
            ['/api/post-action','4'],['/api/scheduler',5],['/api/post-action','6']]));
          assert.equal(schedulerRevision,7);
          assert.equal(state.postAction.type,'none');
          const stale=savePostAction('stop_redroid');
          const queued=syncTimersToScheduler();
          await assert.rejects(stale,/conflict/);await queued;
          assert.equal(state.postAction.type,'none');
          assert.ok(schedulerConflict);
          assert.equal(schedulerRevision,7);
          assert.equal(requests.length,4);
          await syncTimersToScheduler();
          assert.equal(requests.length,4);
        })()`,context).then(()=>{done=true}).catch(error=>{done=true;console.error(error);process.exitCode=1});
        """
        result = subprocess.run(["node", "-e", script], cwd=Path(__file__).resolve().parents[1],
                                capture_output=True, encoding="utf-8", timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
