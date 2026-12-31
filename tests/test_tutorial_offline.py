"""The practice view must be usable without any profile, runner, or network."""
import shutil
import subprocess
import unittest
from pathlib import Path


@unittest.skipUnless(shutil.which('node'), 'node is not available')
class TutorialIsolation(unittest.TestCase):
    def test_restore_and_grade_in_empty_context(self):
        script = r"""
        const vm=require("node:vm"),fs=require("node:fs"),assert=require("node:assert/strict");
        const code=["core/storage","views/tools/tutorial"].map(f=>fs.readFileSync("web/"+f+".js","utf8")).join("\n");
        const saved={AddFight:true,StagePriority:"true",unknown:true};
        const context=vm.createContext({escapeHtml:String,localStorage:{
            getItem(k){assert.equal(k,"maa-web.tutorial.v1");return JSON.stringify(saved);},
            setItem(){throw Error("disabled");}
        }});
        const api=vm.runInContext(code+"\nMaaTutorial",context);
        const html=api.render();
        assert.match(html,/1 \/ 12/);
        assert.match(html,/data-practice-go="1"[^>]*aria-current="step"/);
        assert.doesNotMatch(html,/unknown|data-settings-|data-tools-action|data-stock-field|name="param/);
        const control={focus(){},scrollIntoView(){}};
        const host={querySelector(){return {querySelector(){return control;}}}};
        const root={parentElement:host,querySelector(){return {};}};
        const input=(practiceKey,value)=>api.edit({target:{dataset:{practiceKey},value,closest:()=>root}});
        const click=dataset=>api.click({target:{closest:()=>({dataset,closest:()=>root})}});
        click({practiceGo:"2"});
        input("item","固源岩");
        input("count","10");
        click({practiceAction:"check"});
        assert.match(host.innerHTML,/回答正确/);
        assert.match(host.innerHTML,/2 \/ 12/);
        click({practiceAction:"check"});
        assert.match(host.innerHTML,/2 \/ 12/);
        click({practiceAction:"reset"});
        assert.match(host.innerHTML,/value="5"/);
        assert.match(host.innerHTML,/2 \/ 12/);
        """
        result = subprocess.run(['node','-e',script], cwd=Path(__file__).resolve().parents[1],
                                capture_output=True, encoding='utf-8', timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
