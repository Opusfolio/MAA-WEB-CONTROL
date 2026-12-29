"""Exercise the actual locked filesystem writes and in-browser save queue offline."""
import json
import shutil
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from app.storage import ProfileConflict, ProfileStore, _etag


@dataclass
class Draft:
    description: str
    name: str = "daily"

    def model_dump(self, **kwargs):
        return asdict(self)


class ProfileVersionsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ProfileStore(Path(tmp.name))
        self.path = self.store.root / "daily.json"

    def write(self, value, tag=None):
        return self.store.save_versioned(Draft(value), expected=tag)

    def test_revision_represents_exact_bytes_no_metadata_in_legacy_files(self):
        revision = self.write("测试")
        self.assertRegex(revision, '^"[a-f0-9]{64}"$')
        self.assertEqual(revision, _etag(self.path.read_bytes()))
        self.assertEqual(revision, self.write("测试", revision))
        self.assertEqual(json.loads(self.path.read_bytes()), dict(description="测试", name="daily"))
        self.assertEqual([self.path], list(self.store.root.iterdir()))

    def test_two_editors_cannot_overwrite_delete_or_resurrect(self):
        old = self.write("original")
        new = self.write("user A", old)
        for wrong in (None, old, "*", "", "W/" + new):
            with self.subTest(wrong=wrong):
                with self.assertRaises(ProfileConflict):
                    self.write("user B", wrong)
                with self.assertRaises(ProfileConflict):
                    self.store.delete_versioned("daily", expected=wrong)
                self.assertEqual(new, _etag(self.path.read_bytes()))
        self.store.delete_versioned("daily", expected=new)
        with self.assertRaises(ProfileConflict):
            self.write("stale", new)
        self.assertFalse(self.path.exists())

    def test_external_update_defaults_and_failed_save_leave_new_data_untouched(self):
        old = self.write("before")
        self.path.write_bytes(b'{"external":true}')
        with self.assertRaises(ProfileConflict):
            self.write("stale", old)
        self.assertEqual(self.store.ensure_defaults([Draft("default")]), [])
        tag = _etag(self.path.read_bytes())
        with patch("app.storage._replace_with_retry", side_effect=OSError("out of space")):
            with self.assertRaises(OSError):
                self.write("failed", tag)
        self.assertEqual(self.path.read_bytes(), b'{"external":true}')
        self.assertEqual(list(self.store.root.iterdir()), [self.path])
        self.assertNotEqual(self.write("retry", tag), tag)

    def test_simultaneous_submit_has_exactly_one_winner(self):
        for initial in (None, "shared"):
            tag = None if initial is None else self.write(initial, _etag(self.path.read_bytes()))
            barrier = Barrier(8)

            def submit(index):
                barrier.wait(timeout=5)
                try:
                    return self.write(str(index), tag)
                except ProfileConflict:
                    return None

            with ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(submit, range(8)))
            self.assertEqual([r for r in results if r], [_etag(self.path.read_bytes())])
            self.assertEqual(results[int(json.loads(self.path.read_bytes())["description"])], _etag(self.path.read_bytes()))


@unittest.skipUnless(shutil.which("node"), "node is not available")
class BrowserVersionTest(unittest.TestCase):
    def run_js(self, test):
        script = r"""
        const vm = require('node:vm'), fs = require('node:fs'), assert = require('node:assert/strict');
        const state = {profiles:['daily','backup'],runnerState:'Idle',currentView:'basement'};
        const elements = {}, requests = [], pending = [], errors = [];
        const $ = id => elements[id] ||= {hidden:true,open:false,showModal(){this.open=true},close(){this.open=false}};
        const context = vm.createContext({state,assert,$,requests,pending,errors,
          fetch:async (path,options)=>{
            requests.push({path,...options});
            return new Promise(resolve => pending.push((status,result,n)=>resolve({status,ok:status===200,
              headers:{get:key=>key==='ETag' && n ? '"'+String(n).repeat(64)+'"':null},
              json:async()=>result,text:async()=>JSON.stringify(result)})));
          },
          window:{confirm:()=>true}, clearTimeout, setTimeout, structuredClone,
          appUrl:require('./tests/app_url.cjs')(),
          document:{querySelector:()=>$('label'),querySelectorAll:()=>[]},
          isSettingsEditingLocked:()=>false, renderWindowTitle(){}, setText(){}, showToast(){},
          profileLabel:()=>state.profile.display_name,
          PROFILE_NAME_PATTERN:/^[\p{L}\p{N}_.-]+$/u, TextEncoder, cloneObject:structuredClone,
          SELECTED_TASK_KEY:'tasks', FALLBACK_PROFILE_KEY:'default',
          MaaStorage:{readObject:()=>({}),writeObject(){}},preferredTaskIndex:()=>0,
          loadProfiles:async()=>{},collectTaskEditor(){},renderAll(){},showError:e=>errors.push(e),addLocalLog(){},
          BUSY_RUNNER_STATES:new Set(['Running']), frame:()=>new Promise(r=>setImmediate(r))
        });
        for(const file of ['core/api','views/basement/profiles','views/basement/runner','views/basement/taskList',
                          'views/basement/taskEditor','views/settings/sections/config']) {
          vm.runInContext(fs.readFileSync(`web/${file}.js`,'utf8'),context,{filename:file});
        }
        let done=false;
        process.on('beforeExit',()=>assert.ok(done,'unresolved browser action'));
        const init = `syncRunnerControls=()=>{}; refreshStatus=async()=>{};
          const reply=(...args)=>pending.shift()(...args), tag=n=>'"'+String(n).repeat(64)+'"';
          const original={name:'daily',tasks:[{id:'a',type:'Fight',params:{times:1}}],adb:{client_type:'Official'}};
          const loading=loadProfile('daily'); reply(200,structuredClone(original),1); await loading;
          requests.length=0;`;
        vm.runInContext('(async()=>{'+init+__TEST__+'})()',context).then(()=>{done=true}).catch(e=>{
          done=true; console.error(e);process.exitCode=1;
        });
        """
        result = subprocess.run(["node", "-e", script.replace("__TEST__", json.dumps(test))],
                                cwd=Path(__file__).resolve().parents[1], capture_output=True, encoding="utf-8", timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_single_run_keeps_unsaved_login_context_disabled_but_visible_to_server(self):
        self.run_js(r"""
          state.profile.tasks.unshift({id:'login',type:'StartUp',enabled:true,params:{account:'draft-only'}});
          state.profile.tasks.push({id:'extra',type:'Mall',enabled:true,params:{}});
          state.selectedTask=0;
          const before=JSON.stringify(state.profile);
          const start=runTaskOnce(1);
          assert.equal(requests.length,1);assert.equal(requests[0].path,'/api/run');
          assert.equal(requests[0].headers['If-Match'],tag(1));
          const submitted=JSON.parse(requests[0].body).profile;
          assert.deepEqual(submitted.tasks.map(t=>[t.type,t.enabled]),[['StartUp',false],['Fight',true]]);
          assert.equal(submitted.tasks[0].params.account,'draft-only');
          reply(400,{detail:'换号不可跳过'});await start;
          assert.match(errors[0].message,/换号/);assert.equal(before,JSON.stringify(state.profile));
        """)

    def test_separate_reporting_draft_waits_for_versioned_save_and_never_leaks_after_conflict(self):
        self.run_js(r"""
          const priorReporting = JSON.stringify(state.profile);
          const draft = JSON.parse(priorReporting);
          draft.tasks[0].params.report_to_penguin = true;
          draft.tasks[0].params.penguin_id = 'private-draft';
          await assert.rejects(persistProfile(false,profileEditVersion,{...draft,name:'backup'}),/配置已变化/);
          assert.equal(requests.length,0);
          const saving = persistProfile(false,profileEditVersion,draft);
          assert.equal(requests[0].headers['If-Match'],tag(1));
          assert.equal(JSON.parse(requests[0].body).tasks[0].params.penguin_id,'private-draft');
          assert.equal(JSON.stringify(state.profile),priorReporting);
          reply(412,{});
          await assert.rejects(saving,/未覆盖/);
          assert.equal(JSON.stringify(state.profile),priorReporting);
          assert.equal(profileSession.conflict,true);
          assert.equal(requests.length,1);
        """)

    def test_serialize_two_edits_and_do_not_revert_local_draft(self):
        self.run_js(r"""
          state.profile.tasks[0].params.times=2;
          const first=persistProfile(false,bumpProfileEditVersion());
          state.profile.tasks[0].params.times=3;
          const second=persistProfile(false,bumpProfileEditVersion());
          assert.equal(requests.length,1);
          assert.equal(requests[0].headers['If-Match'],tag(1));
          assert.equal(JSON.parse(requests[0].body).tasks[0].params.times,2);
          reply(200,JSON.parse(requests[0].body),2); await first; await frame();
          assert.equal(requests[1].headers['If-Match'],tag(2));
          assert.equal(state.profile.tasks[0].params.times,3);
          reply(200,JSON.parse(requests[1].body),3); await second;
          assert.equal(profileSession.tag,tag(3));
        """)

    def test_conflict_freezes_all_writes_and_allows_create_only_rescue(self):
        self.run_js(r"""
          state.profile.tasks[0].params.times=7;
          const batch=Promise.allSettled([persistProfile(false),persistProfile(false),runProfile()]);
          reply(412,{});
          assert.ok((await batch).every(r=>r.status==='rejected'));
          assert.ok($('profileConflictDialog').open);
          assert.equal(state.profile.tasks[0].params.times,7);
          await assert.rejects(deleteProfile('daily'),/冲突/);
          await runTaskOnce(0);
          assert.match(errors[0].message,/冲突/);
          assert.equal(requests.length,1);
          const copy=copyCurrentProfile('copy');
          assert.equal(requests.at(-1).headers['If-None-Match'],'*');
          reply(412,{}); await assert.rejects(copy,/同名/);
          assert.equal(state.profile.name,'daily');
          const rescue=copyCurrentProfile('copy2');
          reply(200,JSON.parse(requests.at(-1).body),2); await rescue;
          assert.equal(state.profile.name,'copy2');
          assert.equal(state.profile.tasks[0].params.times,7);
          assert.ok(!profileSession.conflict && !$('profileConflictDialog').open);
        """)

    def test_label_save_keeps_id_and_newer_draft_and_freezes_on_conflict(self):
        self.run_js(r"""
          for(const invalid of ['x'.repeat(49), 'a\u202eb', '\u200b']) {
            $('label').value=invalid;
            await assert.rejects(saveProfileLabel(),/显示名/);
          }
          assert.equal(requests.length,0);
          $('label').value='  收菜  ';
          const save=saveProfileLabel();
          await saveProfileLabel();
          assert.equal(requests.length,1);
          assert.equal(requests[0].headers['If-Match'],tag(1));
          assert.equal(requests[0].path,'/api/profiles/daily');
          const body=JSON.parse(requests[0].body);
          assert.equal(JSON.stringify(body),JSON.stringify({...original,display_name:'收菜'}));
          profileSession.labelDraft=$('label').value='上班';
          reply(200,body,2);await save;
          assert.equal(profileSession.labelDraft,'上班');
          assert.equal(state.profile.display_name,'收菜');
          const next=saveProfileLabel();
          assert.equal(requests[1].headers['If-Match'],tag(2));
          reply(412,{});await assert.rejects(next,/未覆盖/);
          assert.equal(state.profile.display_name,'上班');
          assert.equal(state.profile.name,'daily');
          assert.ok(profileSession.conflict && !profileSession.savingLabel);
        """)

    def test_hidden_task_editor_does_not_mutate_a_different_profile_on_switch(self):
        self.run_js(r"""
          collectTaskEditor=()=>{throw Error('should not collect hidden editor')};
          state.currentView='basement';
          assert.throws(collectTaskForm,/hidden editor/);
          state.currentView='settings';
          const save=switchProfileConfig('backup');
          await frame();
          assert.equal(requests[0].path,'/api/profiles/daily');
          reply(200,JSON.parse(requests[0].body),2);await frame();
          reply(200,{...original,name:'backup'},3);await save;
          assert.equal(state.profile.name,'backup');
        """)

    def test_duplicate_or_invalid_target_does_not_flush_switch_or_copy(self):
        self.run_js(r"""
          for(const id of ['backup', 'BaCkUp', 'nul', '', ' 自己', '...', '../demo']) {
            await assert.rejects(copyCurrentProfile(id),/ID/);
            await assert.rejects(createProfile(id),/ID/);
          }
          assert.equal(requests.length,0);
          assert.equal(state.profile.name,'daily');
          assert.equal(profileSession.tag,tag(1));
        """)

    def test_change_after_save_or_after_challenge_blocks_actual_start(self):
        self.run_js(r"""
          const launch=runProfile();
          reply(200,structuredClone(original),2); await frame();
          assert.equal(requests[1].path,'/api/profiles/daily/run');
          assert.equal(requests[1].headers['If-Match'],tag(2));
          reply(428,{detail:{message:'test',confirmation:'one'}}); await frame();
          assert.equal(requests[2].headers['If-Match'],tag(2));
          assert.equal(requests[2].headers['X-MAA-Confirmation'],'one');
          reply(412,{}); await assert.rejects(launch,/未覆盖/);
          assert.equal(requests.length,3);
          assert.ok(profileSession.conflict);
        """)

    def test_failed_load_unknown_etag_and_late_responses_do_not_replace_draft(self):
        self.run_js(r"""
          const old=loadProfile('stale'), fresh=loadProfile('latest');
          pending.pop()(200,{name:'latest',tasks:[]},2); await fresh;
          reply(200,{name:'stale',tasks:[]},3); await old;
          assert.equal(state.profile.name,'latest');
          assert.equal(profileSession.tag,tag(2));
          const bad=loadProfile('broken'); reply(200,{name:'broken',tasks:[]});
          await assert.rejects(bad,/配置版本/);
          const late=loadProfile('another'); bumpProfileEditVersion();
          reply(200,{name:'another',tasks:[]},4); await assert.rejects(late,/草稿/);
          assert.equal(state.profile.name,'latest');
          assert.equal(profileSession.tag,tag(2));
        """)
