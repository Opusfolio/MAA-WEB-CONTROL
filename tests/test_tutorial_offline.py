"""The practice view must be usable without any profile, runner, or network."""
import shutil
import subprocess
import unittest
from pathlib import Path


@unittest.skipUnless(shutil.which('node'), 'node is not available')
class TutorialIsolation(unittest.TestCase):
    def test_progress_and_difficulty_filters_preserve_draft_and_find_visible_lessons(self):
        script = r"""
        const vm=require("node:vm"),fs=require("node:fs"),assert=require("node:assert/strict");
        const code=["core/storage","views/tools/tutorial"].map(f=>fs.readFileSync("web/"+f+".js","utf8")).join("\n");
        const saved={AddFight:true,ChipStock:true};
        const context=vm.createContext({escapeHtml:String,localStorage:{
          getItem(k){return k==="maa-web.tutorial.v1"?JSON.stringify(saved):null;},
          setItem(){throw Error("storage disabled");}
        }});
        const api=vm.runInContext(code+"\nMaaTutorial",context);
        const list={}, next={}, control={focus(){},scrollIntoView(){}};
        const host={querySelector(){return {querySelector(){return control;}}}};
        const root={parentElement:host,querySelector:s=>s==="[data-practice-list]"?list:next,querySelectorAll:()=>[]};
        const edit=(dataset,value)=>api.edit({target:{dataset,value,closest:()=>root}});
        const filter=(practiceFilter,value)=>edit({practiceFilter},String(value));
        const input=(practiceKey,value)=>edit({practiceKey},value);
        const click=dataset=>api.click({target:{closest:()=>({dataset,closest:()=>root})}});
        const ids=()=>[...list.innerHTML.matchAll(/data-practice-go="(\d+)"/g)].map(m=>Number(m[1]));
        assert.match(api.render(),/data-practice-go="1"[^>]*aria-current/);
        filter("difficulty",2);
        assert.deepEqual(ids(),[1,4,6,7]);
        filter("progress",2);
        assert.deepEqual(ids(),[4]);
        filter("difficulty",3);
        assert.deepEqual(ids(),[]);
        assert.match(list.innerHTML,/没有符合条件/);
        filter("difficulty",2);
        filter("progress",1);
        assert.deepEqual(ids(),[1,6,7]);
        input("enabled",true);input("s0","AP");input("s1","CE");input("s2","1-7");
        filter("difficulty",1);
        filter("difficulty",2);
        click({practiceAction:"check"});
        assert.match(host.innerHTML,/回答正确/);
        assert.doesNotMatch(host.innerHTML,/data-practice-go="1"/);
        click({practiceAction:"next"});
        assert.match(host.innerHTML,/data-practice-go="6"[^>]*aria-current/);
        filter("difficulty",3);
        assert.deepEqual(ids(),[11]);
        click({practiceAction:"clearFilters"});
        assert.equal(ids().length,12);
        assert.deepEqual(saved,{AddFight:true,ChipStock:true});
        """
        result = subprocess.run(['node','-e',script], cwd=Path(__file__).resolve().parents[1],
                                capture_output=True, encoding='utf-8', timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_coin_totals_are_derived_from_valid_exercises_and_unique_purchases(self):
        script = r"""
        const vm=require("node:vm"),fs=require("node:fs"),assert=require("node:assert/strict");
        const code=["core/storage","views/tools/tutorial"].map(f=>fs.readFileSync("web/"+f+".js","utf8")).join("\n");
        const key="maa-web.tutorial.rewards.v1", lessons="maa-web.tutorial.v1";
        const storage={
          [lessons]:{AddFight:true,StagePriority:true,Unknown:true,TimerOnce:"yes"},
          [key]:{owned:["solar","solar","unknown","ridge"],selected:"ridge",balance:999999}
        };
        let writable=false;
        const context=vm.createContext({escapeHtml:String,localStorage:{
          getItem(k){return JSON.stringify(storage[k]);},
          setItem(k,v){if(!writable) throw Error("blocked");storage[k]=JSON.parse(v);}
        }});
        const api=vm.runInContext(code+"\nMaaTutorial",context);
        assert.match(api.render(),/商城 · 3 牛牛币/);
        assert.equal(api.themeChoices().options.length,0);
        assert.equal(api.selectTheme("ridge"),false);
        storage[lessons].DragDropUpdate=true;
        assert.match(api.render(),/商城 · 2.75 牛牛币/);
        assert.equal(api.themeChoices().options.length,1);
        assert.equal(api.selectTheme("solar"),false);
        writable=true;
        assert.equal(api.selectTheme("solar"),true);
        assert.equal(api.themeChoices().selected,"solar");
        assert.equal(api.selectTheme("unknown"),false);
        assert.equal(api.selectTheme(""),true);
        assert.deepEqual(storage[key],{owned:["solar"],selected:""});
        assert.match(api.render(),/商城 · 2.75 牛牛币/);
        """
        result = subprocess.run(['node','-e',script], cwd=Path(__file__).resolve().parents[1],
                                capture_output=True, encoding='utf-8', timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_restore_and_grade_in_empty_context(self):
        script = r"""
        const vm=require("node:vm"),fs=require("node:fs"),assert=require("node:assert/strict");
        const code=["core/storage","views/tools/tutorial"].map(f=>fs.readFileSync("web/"+f+".js","utf8")).join("\n");
        const saved={AddFight:true,StagePriority:"true",unknown:true};
        const context=vm.createContext({escapeHtml:String,localStorage:{
            getItem(k){return k==="maa-web.tutorial.v1"?JSON.stringify(saved):null;},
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
