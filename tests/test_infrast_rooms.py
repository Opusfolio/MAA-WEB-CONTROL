"""Pure custom-shift policy and HTML preview, without server, core or game data."""

import copy
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from app.infrast_rooms import sanitize_schedule


def schedule(**fields):
    return {"plans": [{"rooms": {}, **fields}]}


class ScheduleTest(unittest.TestCase):
    def test_filter_detach_and_revalidate_after_json_roundtrip(self):
        rooms = {
            "manufacture": [{}, {"operators": ["B", "A"], "use_operator_groups": True,
                                  "candidates": ["丙"], "product": "Pure Gold", "sort": True}],
            "dormitory": [{"skip": True}, {"autofill": True, "operators": []}],
            "training": [{"operatorsA": ["甲"], "operatorsB": ["乙", "丙"]}],
            "meeting": [], "power": [{"candidates": ["丁"]}],
        }
        groups = [{"name": "A", "operators": ["甲"]}, {"name": "B", "operators": ["乙"]}]
        expected = schedule(name="夜班", period=[["23:00", "1:00"], ["22:00", "24:00"]],
                            groups=groups, rooms=rooms, drones={"room": "manufacture", "index": 2},
                            Fiammetta={"target": "丁"})
        source = copy.deepcopy(expected)
        source.update(author="作者", title="标题", url="https://example.invalid")
        plan = source["plans"][0]
        del plan["name"]
        plan.update(description="夜班\r\nhttps://example.invalid", filename="../../secret", other=True)
        plan["groups"][0]["extra"] = 1
        plan["rooms"]["power"][0].update(operatorsA=["训练室以外无效"], candidates=["", "丁"], extra=9)
        plan["drones"]["amount"] = 200
        plan["Fiammetta"]["extra"] = True
        original = copy.deepcopy(source)
        clean = sanitize_schedule(source)
        self.assertEqual(clean, expected)
        self.assertEqual(sanitize_schedule(json.loads(json.dumps(clean))), clean)
        self.assertEqual(sanitize_schedule(clean, imported=False), clean)
        clean["plans"][0]["rooms"]["power"][0]["candidates"].append("戊")
        clean["plans"][0]["period"][0][0] = "08:00"
        self.assertEqual(source, original)

    def test_empty_rooms_operators_and_disabled_actions_stay_inactive(self):
        doc = {"plans": [
            {"rooms": {}},
            {"rooms": {"hire": [], "control": [{}], "training": [{"operatorsA": [], "operatorsB": []}],
                       "processing": [{"operators": [], "skip": False}], "recycle": [{"candidates": []}]},
             "Fiammetta": {"enable": False, "order": "pre", "target": ""}, "drones": {"enable": False}},
        ]}
        self.assertEqual(sanitize_schedule(doc), doc)
        full = {"plans": doc["plans"] * 16}
        self.assertEqual(sanitize_schedule(full), full)
        with self.assertRaises(ValueError):
            sanitize_schedule({"plans": full["plans"] + [{"rooms": {}}]})

    def test_product_domains_and_fifth_room(self):
        rooms = {"trading": [{"product": "LMD"}, {"product": "Orundum"}],
                 "manufacture": [{"product": p} for p in ("Battle Record", "Pure Gold", "Dualchip", "Originium Shard", "")]}
        doc = schedule(rooms=rooms, drones={"room": "manufacture", "index": 5, "enable": True, "order": "post"})
        self.assertEqual(sanitize_schedule(doc), doc)
        for facility, product in [("power", "LMD"), ("manufacture", "Orundum"), ("trading", "Dualchip")]:
            for imported in (False, True):
                with self.subTest(facility=facility, imported=imported), self.assertRaises(ValueError):
                    sanitize_schedule(schedule(rooms={facility: [{"product": product}]}), imported=imported)

    def test_builtin_tolerance_never_promotes_actions_or_drops_references(self):
        room = {"operators": ["旧组"], "use_operator_groups": True, "product": "Future Product"}
        source = schedule(rooms={"manufacture": [room], "future": [{}]}, drones={}, Fiammetta={"target": ""})
        expected = schedule(rooms={"manufacture": [room]}, drones={}, Fiammetta={"target": ""})
        self.assertEqual(sanitize_schedule(source, imported=False), expected)
        for value in ({"product": "Future Product"}, {"use_operator_groups": True, "operators": ["旧组"]}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                sanitize_schedule(schedule(rooms={"manufacture": [value]}))
        with self.assertRaises(ValueError):
            sanitize_schedule(schedule(rooms={"future": [{}]}))

    def test_builtin_clock_semantics_are_deferred_but_text_is_never_exposed(self):
        for pair in (["00:00", "0:00"], ["24:00", "00:00"], ["00:00", "24:01"]):
            doc = schedule(period=[pair])
            self.assertEqual(sanitize_schedule(doc, imported=False), doc)
            with self.assertRaises(ValueError):
                sanitize_schedule(doc)
        for text in ("SECRET", "9:00\n", "000:00", "10:00:00", "１:３０", "../../SECRET"):
            with self.assertRaises(ValueError) as error:
                sanitize_schedule(schedule(period=[[text, "0:00"]]), imported=False)
            self.assertNotIn("SECRET", str(error.exception))

    def test_reject_bad_shapes_in_both_modes(self):
        errors = [
            None, [], {}, {"plans": []}, {"plans": [{}]}, {"plans": [None]}, {"plans": "SECRET"},
            schedule(rooms=[]), schedule(rooms={"power": {}}), schedule(rooms={"hire": [None]}),
            schedule(groups=[{"name": "A"}]), schedule(groups=[{"name": "A", "operators": [42]}]),
            schedule(groups=None), schedule(period="SECRET"), schedule(period=[[None, "4:00"]]),
            schedule(period=[["00:00"]]), schedule(rooms={"manufacture": [{}] * 10}),
            schedule(drones=[]), schedule(drones={"enable": 0}), schedule(drones={"room": "dormitory"}),
            schedule(Fiammetta="SECRET"), schedule(Fiammetta={"enable": "false", "target": "甲"}),
            schedule(Fiammetta={"target": ["甲"]}), schedule(Fiammetta={"target": "甲", "order": "SECRET"}),
        ]
        for field in ("operators", "candidates", "operatorsA", "operatorsB", "product", "use_operator_groups", "skip", "autofill", "sort"):
            errors.append(schedule(rooms={"training": [{field: 1}]}))
        for index in (None, True, 1.1, "1", -1, 0, 2, 2**80):
            errors.append(schedule(rooms={"trading": [{}]}, drones={"room": "trading", "index": index}))
        for doc in errors:
            for imported in (True, False):
                with self.subTest(doc=doc, imported=imported), self.assertRaises(ValueError) as error:
                    sanitize_schedule(doc, imported=imported)
                self.assertNotIn("SECRET", str(error.exception))

    def test_unsafe_names_and_failure_diagnostics(self):
        for text in ("C:\\SECRET", "../SECRET", "file:SECRET", "https://SECRET", "SECRET.example", "SECRET\x00",
                     "SECRET\n", "SECRET\u202e", "SECRET\udfff", "ＳＥＣＲＥＴ／路径", "SECRET" * 12):
            for doc in (schedule(name=text), schedule(rooms={"dormitory": [{"operators": [text]}]}),
                        schedule(Fiammetta={"target": text}), schedule(groups=[{"name": text, "operators": ["乙"]}])):
                with self.subTest(text=text), self.assertRaises(ValueError) as error:
                    sanitize_schedule(doc)
                self.assertNotIn("SECRET", str(error.exception))
        for text in ("https://SECRET\n正常内容", "C:\\SECRET", "长" * 70):
            self.assertEqual(sanitize_schedule(schedule(description=text)), schedule())

    def test_invalid_actions_and_groups_fail_entire_import(self):
        group = {"name": "编组", "operators": ["甲"]}
        for fields in ({"drones": {}}, {"drones": {"room": "trading"}}, {"Fiammetta": {"target": ""}},
                       {"groups": [group, group]}, {"groups": [{"name": "空", "operators": []}]},
                       {"groups": [group], "rooms": {"manufacture": [{"use_operator_groups": True, "operators": ["编组", "未定义"]}]}}):
            doc = {"plans": [{"rooms": {}}, {"rooms": {}, **fields}]}
            with self.subTest(fields=fields), self.assertRaisesRegex(ValueError, "第 2 班"):
                sanitize_schedule(doc)


@unittest.skipUnless(shutil.which("node"), "node is not available")
class RoomPreviewTest(unittest.TestCase):
    def check_js(self, code):
        runner = r"""
        const vm = require('node:vm'), fs = require('node:fs');
        const context = vm.createContext({assert: require('node:assert/strict')});
        for (const file of ['web/tasks/index.js', 'web/tasks/infrastRooms.js']) {
          vm.runInContext(fs.readFileSync(file, 'utf8'), context, {filename: file});
        }
        vm.runInContext(fs.readFileSync(0, 'utf8'), context, {filename: 'rooms.vm.js'});
        """
        result = subprocess.run(["node", "-e", runner], input=code, cwd=Path(__file__).resolve().parents[1],
                                capture_output=True, text=True, encoding="utf-8", timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_definition_order_facilities_slots_and_action_defaults(self):
        self.check_js(r"""
          const plan = {
            groups: [{name: '先选', operators: ['甲']}, {name: '后选', operators: ['乙']}],
            rooms: {trading: [{skip: true, product:'LMD'}], training: [{operatorsA:['庚'], operatorsB:['辛']}],
              manufacture: [{}, {operators:['后选','先选','先选'], use_operator_groups:true, candidates:['丙'],
                sort:true, autofill:true, product:'Pure Gold'}, {candidates:['丁']}], meeting: []},
            drones: {room:'trading'}, Fiammetta: {target:'戊'}
          };
          const before = JSON.stringify(plan);
          const html = renderInfrastRooms(plan, ['Mfg','Training','Reception','Power']);
          assert.equal(JSON.stringify(plan), before);
          assert.match(html, /先选（甲）.*后选（乙）.*备选：丙.*自动填充.*按名单顺序/);
          assert.equal(html.match(/先选/g).length, 1);
          assert.match(html, /制造站.*1 号.*不换人.*2 号.*赤金.*3 号.*备选：丁.*训练室.*协助位：庚.*训练位：辛/);
          assert.match(html, /会客室.*房间列表为空.*贸易站.*设施未启用.*跳过换班.*龙门币/);
          assert.match(html, /未配置：发电站/);
          assert.match(html, /无人机.*贸易站 1 号.*默认开启，默认换班前.*菲亚梅塔.*戊.*默认开启，默认换班前/);
          assert.match(html, /先使用无人机，再安排菲亚梅塔/);
          assert.match(html, /跳过换班仍可能消耗无人机/);
          plan.drones.order = 'post';
          plan.Fiammetta.enable = false;
          const after = renderInfrastRooms(plan, ['Trade']);
          assert.match(after, /贸易站 1 号.*换班后.*菲亚梅塔.*已关闭/);
          assert.doesNotMatch(after, /先使用无人机|戊/);
          assert.match(renderInfrastRooms({rooms:{}}, []), /没有配置房间/);
        """)

    def test_escape_every_dynamic_text_and_warn_on_legacy_entries(self):
        self.check_js(r"""
          const attack = `<img src=x onerror="'&">`;
          const html = renderInfrastRooms({
            rooms: {manufacture:[{operators:[attack, '未定义'+attack], use_operator_groups:true,
              candidates:[attack], product:attack}], training:[{operatorsA:[attack], operatorsB:[attack]}],
              recycle:[{operators:[attack]}]}, groups:[{name:attack, operators:[attack]}],
            drones:{room:attack, index:attack}, Fiammetta:{target:attack}
          }, ['Training','Mfg','Recycle']);
          assert.doesNotMatch(html, /<img|"'&/);
          assert.equal(html.split('&lt;img src=x onerror=&quot;&#39;&amp;&quot;&gt;').length - 1, 11);
          assert.match(html, /未知产品.*未定义编组/);
          const summaries = [...html.matchAll(/<summary>(.*?)<\/summary>/g)].map(match => match[1]);
          assert.equal(summaries.length, 3);
          assert.doesNotMatch(summaries.join(''), /设施未启用/);
        """)
