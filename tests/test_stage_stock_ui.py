"""No browser or adapter. Simulate profile/runner changes during a stage-tip read."""
import shutil
import subprocess
import unittest
from pathlib import Path


@unittest.skipUnless(shutil.which("node"), "Node not available")
class StageStockTests(unittest.TestCase):
    def test_read_is_bound_to_saved_profile_version_and_runner(self):
        code = r"""
        const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
        const state={currentView:'basement',profile:{name:'demo'}};
        let profileSession={tag:'v1',name:'demo',savedVersion:1}, profileEditVersion=1, runnerStartGeneration=1;
        let client='Official',busy=false,pending,requests=0;
        const activeClientOptions=()=>({stage_tips:{text:'today'}});
        const activeClientType=()=>client, isProfileEditingLocked=()=>busy,runnerStartBlocked=()=>false;
        const profileUrl=name=>'/api/profiles/'+name;
        function profileRequest(session,path,options){
          assert.equal(session,profileSession);
          assert.equal(path,'/api/profiles/demo/stage-tips');
          assert.deepEqual(options,{method:'GET',cache:'no-store',redirect:'error'});
          requests++;
          return new Promise(resolve=>pending=resolve);
        }
        const panel={replaceChildren(button,out){if(this.button)this.button.isConnected=false;this.button=button;this.out=out;},
          querySelector(){return this.button;}};
        const document={getElementById:()=>panel,createElement:()=>({dataset:{},isConnected:true,setAttribute(){},focus(){}})};
        vm.runInThisContext(fs.readFileSync('web/views/basement/stageTips.js','utf8'));
        const data={client_type:'Official',scanned_at:'2026-11-11T01:00:00Z',as_of:'2026-11-12T01:00:00Z',lines:['EX-1 库存 0']};
        (async()=>{
          renderStageTips();
          busy=true;await panel.button.onclick();busy=false;
          profileSession.pending=true;await panel.button.onclick();profileSession.pending=false;
          assert.equal(requests,0);
          for(const change of [()=>client='txwy',()=>profileEditVersion++,()=>profileSession.tag='v2',
            ()=>profileSession={...profileSession},()=>busy=true,()=>runnerStartGeneration++,()=>resetStageStock()]){
            const work=panel.button.onclick();change();pending(data);await work;
            assert.equal(panel.out.textContent,'today');
            client='Official';profileEditVersion=1;busy=false;profileSession.tag='v1';
          }
          const work=panel.button.onclick();pending(data);await work;
          assert.match(panel.out.textContent,/库存 0/);
          runnerStartGeneration++;syncStageStock();assert.equal(panel.out.textContent,'today');
          for(const delta of [{scanned_at:3},{as_of:'invalid'},{scanned_at:'2030-01-01T00:00:00Z'},
            {client_type:'Bilibili'},{lines:[5]}]) assert.throws(()=>stageStockText({...data,...delta},'Official'));
          assert.match(stageStockText({...data,scanned_at:null,lines:[]},'Official'),/暂无可信库存/);
        })().catch(e=>{console.error(e);process.exitCode=1;});
        """
        result = subprocess.run(["node", "-"], input=code, capture_output=True,
                                cwd=Path(__file__).resolve().parents[1], encoding="utf-8", timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
