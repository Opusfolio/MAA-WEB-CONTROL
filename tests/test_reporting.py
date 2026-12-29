import shutil
import subprocess
import unittest
from pathlib import Path

from app.mapper import TaskMappingError, task_to_append_call
from app.models import TaskDefinition


class ReportingTest(unittest.TestCase):
    def compile(self, kind, **params):
        return task_to_append_call(TaskDefinition(id="a", type=kind, params=params)).params

    def test_disabled_ids_filtered_without_rewriting_stored_values(self):
        for kind in ("Fight", "Recruit"):
            for service in ("penguin", "yituliu"):
                flag, key = f"report_to_{service}", f"{service}_id"
                for fields in ({}, {flag: False}, {flag: 0}):
                    task = TaskDefinition(id="a", type=kind, params={**fields, key: "private-id"})
                    self.assertNotIn(key, task_to_append_call(task).params)
                    self.assertEqual(task.params[key], "private-id")
                for value in (None, "", "   "):
                    self.assertNotIn(key, self.compile(kind, **{flag: True, key: value}))
                for value in (True, 1):
                    result = self.compile(kind, **{flag: value, key: " 00123 "})
                    self.assertIs(result[flag], True)
                    self.assertEqual(result[key], "00123")

    def test_invalid_flags_never_enable_reporting(self):
        for kind in ("Fight", "Recruit"):
            for service in ("penguin", "yituliu"):
                flag, key = f"report_to_{service}", f"{service}_id"
                for value in ("false", "true", 2, 1.0, [], {}, None):
                    with self.assertRaises(TaskMappingError) as problem:
                        self.compile(kind, **{flag: value, key: "private-id"})
                    self.assertNotIn("private-id", str(problem.exception))
                with self.assertRaises(TaskMappingError) as problem:
                    self.compile(kind, **{flag: True, key: {"id": "private-id"}})
                self.assertNotIn("private-id", str(problem.exception))

    @unittest.skipUnless(shutil.which("node"), "Node.js required")
    def test_web_edits_are_scoped_explicit_and_isolated(self):
        code = r"""
        const fs=require('node:fs'), vm=require('node:vm'), assert=require('node:assert/strict');
        vm.runInThisContext(fs.readFileSync('web/views/settings/reporting.js','utf8'));
        const a={type:'Fight',enabled:true,params:{penguin_id:'private',series:3,report_to_penguin:true}};
        const b={type:'Recruit',enabled:false,params:{report_to_penguin:false,penguin_id:'other'}};
        const c={type:'Custom',enabled:true,params:{}};
        const profile={name:'x',tasks:[a,b,c]}, before=JSON.stringify(profile);
        const keep={mode:'keep',idMode:'keep',id:'ignored'};
        const edit=(penguin,scope='all')=>reportingDraft(profile,scope,{penguin,yituliu:keep});
        assert.equal(edit(keep).count,0);
        assert.equal(edit(keep,'Custom').count,0);
        assert.equal(edit({...keep,mode:'on'}).count,1);
        const r=edit({...keep,mode:'on',idMode:'replace',id:'00123'},'Recruit');
        assert.equal(r.count,1);
        assert.equal(r.draft.tasks[0],a);
        assert.equal(r.draft.tasks[2],c);
        assert.equal(r.draft.tasks[1].enabled,false);
        assert.equal(r.draft.tasks[1].params.penguin_id,'00123');
        assert.doesNotMatch(JSON.stringify(r.actions), /00123|private|other/);
        const off=edit({...keep,mode:'off'},'Fight');
        assert.deepEqual(off.draft.tasks[0].params,{...a.params,report_to_penguin:false});
        assert.equal(edit({...keep,idMode:'auto'}).draft.tasks[1].params.penguin_id,'');
        for (const id of [' ','secret','a\nb','1'.repeat(129)]) {
          assert.throws(()=>edit({...keep,idMode:'replace',id}),/数字/);
        }
        assert.throws(()=>edit({...keep,mode:'invalid'}));
        assert.equal(JSON.stringify(profile),before);
        """
        run = subprocess.run(["node", "-"], input=code, cwd=Path(__file__).resolve().parents[1],
                             capture_output=True, encoding="utf-8", timeout=20)
        self.assertEqual(run.returncode, 0, run.stderr)
