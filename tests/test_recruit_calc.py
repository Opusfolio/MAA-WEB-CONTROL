import json
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from app.recruit_calc import calculate_recruit, recruit_tags


def sample_pool():
    operators = [
        (1, "Robot", ["支援机械", "治疗", "元素"]),
        (2, "Starter", ["新手", "远程位"]),
        (3, "Medic", ["治疗", "远程位", "医疗干员", "支援", "群攻"]),
        (4, "Support", ["元素", "支援"]),
        (5, "Veteran", ["资深干员", "治疗", "远程位"]),
        (6, "Top", ["高级资深干员", "治疗", "召唤"]),
    ]
    tags = {tag: tag for _, _, keys in operators for tag in keys}
    tags["女性干员"] = "女性干员"  # Translation only, absent from the pool.
    return {"tags": tags, "operators": [
        {"id": f"char_{level}", "rarity": level, "name": name, "tags": tags}
        for level, name, tags in operators
    ]}


class RecruitCalcTest(unittest.TestCase):
    def setUp(self):
        self.root = Path("fixture-core")
        self.local = self.root / "resource/recruitment.json"
        self.files = {self.local: sample_pool()}

        def read(path, **kwargs):
            if path not in self.files:
                raise FileNotFoundError(path)
            return json.dumps(self.files[path])

        self.enterContext(patch.object(Path, "is_file", autospec=True, side_effect=self.files.__contains__))
        self.enterContext(patch.object(Path, "read_text", autospec=True, side_effect=read))

    def calc(self, tags, **options):
        return calculate_recruit(self.root, {"tags": tags, **options})

    def test_servers_use_distinct_pools_and_bilibili_shares_official(self):
        initial = self.calc([])
        self.assertEqual(initial, self.calc([], client_type="Bilibili"))
        self.assertEqual(initial["combinations"], [])
        self.assertNotIn("女性干员", [item["value"] for item in initial["tags"]])
        for client, label in (("YoStarEN", "Top Operator"), ("YoStarJP", "上級エリート"),
                              ("YoStarKR", "고급 특별 채용"), ("txwy", "高級資深幹員")):
            path = Path("resource/global") / client / "resource/recruitment.json"
            with self.subTest(client=client), self.assertRaises(ValueError):
                self.calc([], client_type=client)  # Do not fall back to the CN pool.
            self.assertEqual(recruit_tags(self.root, client), [])
            pool = sample_pool()
            pool["tags"]["高级资深干员"] = label
            self.files[self.root / path] = pool
            result = self.calc([label], client_type=client)
            self.assertEqual(recruit_tags(self.root, client), result["tags"])
            self.assertEqual(result["selected"], ["高级资深干员"])
            self.assertEqual(result["combinations"][0]["level"], 6)
            with self.assertRaises(ValueError):
                self.calc([label, "高级资深干员"], client_type=client)
            cached = sample_pool()
            cached["operators"][0]["name"] = client
            self.files[self.root / "cache" / path] = cached
            robot = self.calc(["支援机械"], client_type=client, nine_hours=False)
            self.assertEqual(robot["combinations"][0]["opers"][0]["name"], client)

    def test_ambiguous_translated_tag_cannot_replay_as_another_label(self):
        self.files[self.local]["tags"].update({"治疗": "ambiguous", "支援": "ambiguous"})
        with self.assertRaises(ValueError):
            self.calc(["ambiguous"])
        self.assertEqual(self.calc(["治疗"])["selected"], ["治疗"])
        self.files[self.local]["operators"] = []
        self.assertEqual(recruit_tags(self.root, "Official"), [])

    def test_top_operator_is_required_in_each_subset(self):
        rows = self.calc(["高级资深干员", "资深干员", "治疗", "召唤"])["combinations"]
        self.assertEqual(rows[0]["tags"], ["高级资深干员"])
        groups = {tuple(row["tags"]): [op["level"] for op in row["opers"]] for row in rows}
        self.assertEqual(groups["治疗",], [5, 3])
        self.assertEqual(groups["资深干员",], [5])
        self.assertEqual(groups["高级资深干员", "召唤"], [6])
        self.assertNotIn(("召唤",), groups)
        self.assertNotIn(("高级资深干员", "资深干员"), groups)

    def test_nine_hours_and_low_rarity_do_not_hardcode_elemental(self):
        tags = ["支援机械", "新手", "元素"]
        rows = self.calc(tags)["combinations"]
        self.assertEqual([(row["tags"], row["level"]) for row in rows], [(["元素"], 4)])
        all_rows = self.calc(tags, nine_hours=False)["combinations"]
        floors = {tuple(row["tags"]): row["level"] for row in all_rows}
        self.assertEqual(floors, {("支援机械",): 1, ("支援机械", "元素"): 1, ("元素",): 1, ("新手",): 2})

    def test_five_tags_yield_at_most_twenty_five_nonempty_subsets(self):
        rows = self.calc(["治疗", "远程位", "医疗干员", "支援", "群攻"])["combinations"]
        self.assertEqual(len({frozenset(row["tags"]) for row in rows}), 25)
        self.assertTrue(all(1 <= len(row["tags"]) <= 3 and row["opers"] for row in rows))

    def test_invalid_parameters_and_malformed_roster_fail_closed(self):
        for payload in ({"tags": "治疗"}, {"tags": [None]}, {"tags": ["女性干员"]}, {"tags": ["治疗", "治疗"]},
                        {"tags": ["治疗", "远程位", "新手", "支援", "群攻", "元素"]}, {"nine_hours": 1},
                        {"client_type": ".."}, {"client_type": []}, {"source_dir": "other"}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                calculate_recruit(self.root, payload)
        for field, value in (("rarity", True), ("rarity", 7), ("id", "char_1"), ("tags", ["缺失"])):
            self.files[self.local] = sample_pool()
            self.files[self.local]["operators"][2][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                self.calc(["治疗"])


class RecruitCalcFrontendTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node is not available")
    def test_manual_picker_filters_whole_combos_and_ignores_stale_requests(self):
        script = r"""
        const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict');
        const context = vm.createContext({assert, window:{}});
        for (const file of ['core/storage','core/state','views/tools/index','views/tools/recruitCalc','views/tools/recruitReview']) {
          vm.runInContext(fs.readFileSync('web/' + file + '.js','utf8'), context, {filename:file});
        }
        vm.runInContext(`
          const pending = [], events = {}, picker = {}, results = {};
          const root = {
            querySelector: sel => sel === '[data-rc-picker]' ? picker : results,
            addEventListener: (type, fn) => {assert.ok(!events[type]); events[type] = fn;}
          };
          function activeClientType() {return state.profile.adb.client_type;}
          function api(path, options) {
            assert.equal(path, '/api/tools/recruit/calculate');
            assert.equal(options.method, 'POST');
            return new Promise((resolve,reject) => pending.push({body:JSON.parse(options.body),resolve,reject}));
          }
          const change = (dataset, value, checked=true) => events.change({target:{dataset,value,checked}});
          const data = {tags:[{value:'治疗',label:'Healing'}], pool_size:2, combinations:[]};
          const row = {tags:['治疗'], level:3, opers:[{id:'a',name:'Medic <A>',level:5},{id:'b',name:'Other',level:3}]};
          (async () => {
            state.profile = {name:'test',adb:{client_type:'Bilibili'}};
            wireRecruitCalc(root); wireRecruitCalc(root);
            assert.match(renderRecruitCalc(), /官服/);
            renderRecruitCalc();
            assert.equal(pending.length,1);
            const first = pending.shift();
            assert.deepEqual(first.body,{client_type:'Official',tags:[],nine_hours:true});
            first.resolve(data); await Promise.resolve();
            assert.match(picker.innerHTML,/Healing/);
            const selected = change({rcTag:'治疗'});
            const request = pending.shift();
            assert.deepEqual(request.body.tags,['治疗']);
            request.resolve({...data,combinations:[row]}); await selected;
            events.input({target:{dataset:{rcField:'search'},value:'medic'}});
            assert.match(results.innerHTML,/Medic &lt;A&gt;/);
            assert.match(results.innerHTML,/Other/);
            change({rcField:'minimum'},'4');
            assert.doesNotMatch(results.innerHTML,/Medic/);
            assert.equal(pending.length,0);
            const older = change({rcField:'nine'},'',false);
            const newer = change({rcField:'client'},'YoStarJP');
            const oldReq = pending.shift(), newReq = pending.shift();
            assert.equal(oldReq.body.nine_hours,false);
            assert.deepEqual(newReq.body.tags,[]);
            newReq.resolve({...data,tags:[{value:'治疗',label:'治療'}]}); await newer;
            oldReq.reject(new Error('stale')); await older;
            assert.match(picker.innerHTML,/治療/);
            assert.doesNotMatch(results.innerHTML,/stale/);
            const failed = change({rcField:'client'},'txwy');
            pending.shift().reject(new Error(JSON.stringify({detail:'<missing>'}))); await failed;
            assert.match(results.innerHTML,/&lt;missing&gt;/);
            assert.doesNotMatch(picker.innerHTML,/治療/);
          })()
        `, context).catch(error => {console.error(error); process.exitCode = 1;});
        """
        result = subprocess.run(["node", "-e", script], cwd=Path(__file__).resolve().parents[1],
                                capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
