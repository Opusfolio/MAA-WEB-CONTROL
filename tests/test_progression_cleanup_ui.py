import subprocess
import unittest
from pathlib import Path


class GrowthRefreshTest(unittest.TestCase):
    def test_only_matching_revision_refreshes_without_touching_drafts(self):
        script = r"""
        const assert = require("node:assert/strict");
        const state = {}, oldTag = '"' + "a".repeat(64) + '"', tag = '"' + "b".repeat(64) + '"';
        const status = {state:"Completed", current_profile:"daily", progression_cleanup:{previous:oldTag, revision:tag, removed:1}};
        let requests=0, warnings=0, renders=0, draft=false, hook=()=>{}, nextTag=tag;
        const selectedTask=()=>state.profile.tasks[0], lastTaskForm="", taskFormValues=()=>"";
        const manualQueueActive=()=>false, isRunnerBusy=()=>false, document={querySelector:()=>draft};
        const renderTasks=()=>{}, renderEditor=()=>renders++, showNotice=(_,level)=>{if(level==="warning")warnings++};
        async function api(path,options,read) {
          assert.equal(path,"/api/profiles/daily");
          assert.equal(options.cache,"no-store");
          requests++;
          hook();
          read({headers:{get:()=>nextTag}});
          return {name:"daily", tasks:[{type:"OperProgress",id:"t",enabled:false}]};
        }
        function setup() {
          profileSession={name:"daily",tag:oldTag,savedVersion:profileEditVersion};
          state.profile={name:"daily",tasks:[{type:"OperProgress",id:"t",enabled:true}]};
        }
        (async()=>{
          setup();
          await syncProgressionCleanup({...status,current_profile:"another"});
          await syncProgressionCleanup({...status,state:"Running"});
          assert.equal(requests,0);
          await Promise.all([syncProgressionCleanup(status),syncProgressionCleanup(status)]);
          assert.equal(requests,1);
          assert.equal(renders,1);
          assert.equal(profileSession.tag,tag);
          assert.equal(selectedTask().enabled,false);
          setup(); draft=true;
          await syncProgressionCleanup(status);
          assert.equal(requests,1);
          setup(); draft=false; nextTag=oldTag;
          await syncProgressionCleanup(status);
          assert.equal(profileSession.tag,oldTag);
          setup(); nextTag=tag; hook=()=>profileEditVersion++;
          await syncProgressionCleanup(status);
          assert.equal(profileSession.tag,oldTag);
          assert.equal(selectedTask().enabled,true);
          assert.equal(renders,1);
          assert.equal(warnings,3);
        })().catch(e=>{console.error(e);process.exitCode=1});
        """
        root = Path(__file__).resolve().parents[1]
        src = (root / "web/views/basement/profiles.js").read_text(encoding="utf-8")
        subprocess.run(["node", "-"], input=src + script, encoding="utf-8", check=True, timeout=15)
