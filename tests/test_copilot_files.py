import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from app.copilot_files import MAX_FILE, CopilotFileError, decode_document, read_document, save_upload, store_document
from app.copilot_review import inspect_job, review_copilot
from app.copilot_resolver import resolve


class CopilotFilesTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.doc = {'stage_name': '1-7', 'opers': [{'name': '样例', 'skill': 1}],
                    'actions': [{'type': 'Deploy', 'name': '样例', 'location': [3, 1]}]}
        self.path = self.root / '输入.json'
        self.path.write_text(json.dumps(self.doc), encoding='utf-8-sig')
        self.job = dict(task_type='Copilot', profile_name='daily', filename=str(self.path), copilot_list=[], list=[],
                        use_sanity_potion=False, loop_times=1, formation=False, formation_index=0, ignore_requirements=False,
                        user_additional=[], add_trust=False, support_unit_usage=0, support_unit_name='')

    def test_difficulty_metadata_agrees_with_preview_and_does_not_set_raid(self):
        request = dict(self.job, filename='', copilot_list=[dict(
            filename=str(self.path), is_raid=False, nav_name_override='')])
        for raw, expected in [({}, 0), *[({'difficulty': f}, f) for f in range(4)],
                              *[({'difficulty': f}, -1) for f in (True, False, 4, -1, 1.0, None, '2', [])]]:
            with self.subTest(raw=raw):
                self.path.write_text(json.dumps({**self.doc, **raw}), encoding='utf-8')
                _, info = resolve(str(self.path), self.root)
                plan = review_copilot(request, 'v1')
                row = plan.summary['rows'][0]
                self.assertEqual(info.difficulty, expected)
                self.assertEqual(row['difficulty'], expected)
                self.assertFalse(row['is_raid'])
                self.assertEqual(plan.sources[0][1], {'is_raid': False})

    def test_explicit_elite_sentinel_is_distinct_from_missing_and_never_rewrites_the_file(self):
        doc = dict(self.doc, opers=[{"name":"甲", "skill":2, "requirements":{"elite":-1, "level":-1}}],
                   groups=[{"name":"后备", "opers":[{"name":"乙", "skill":2, "requirements":{"level":-1}}]}])
        original = json.dumps(doc).encode()
        self.path.write_bytes(original)
        plan = review_copilot(self.job, "v1")
        row = plan.summary["rows"][0]
        self.assertEqual(row["operators"][0]["requirements"], {"elite": -1})
        self.assertEqual(row["choices"][0]["operators"][0]["requirements"], {})
        self.assertEqual(plan.sources[0][0], original)
        self.assertEqual(self.path.read_bytes(), original)

    def test_requirements_are_previewed_without_exposing_arbitrary_fields_or_modifying_files(self):
        req = {'elite': 2, 'skill_level': 10, 'module': 0, 'level': 90, 'module_level': 3, 'potential': 6}
        doc = dict(self.doc, opers=[dict(self.doc['opers'][0], requirements={**req, 'private': 'SECRET'})],
                   groups=[{'name': '重装', 'opers': [
                       {'name': 'A', 'requirements': {'elite': True, 'module': -1, 'level': 999}},
                       {'name': 'B', 'requirements': 'SECRET'},
                       {'name': 'C', 'requirements': {'level': -1, 'elite': 0}}]}])
        original = json.dumps(doc).encode()
        self.path.write_bytes(original)
        plan = review_copilot(self.job, 'v1')
        row = inspect_job(doc, 'Copilot')
        self.assertEqual(row['operators'][0]['requirements'], req)
        self.assertEqual([op['requirements'] for op in row['choices'][0]['operators']],
                         [{'invalid': True}, {'invalid': True}, {'elite': 0}])
        self.assertNotIn('SECRET', json.dumps(row))
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(plan.summary['rows'][0]['operators'], row['operators'])
        self.assertNotIn('requirements', plan.summary['settings'])
        self.assertEqual(plan.sources[0][0], original)

    def test_same_filename_different_bytes_cannot_replace_a_previous_upload(self):
        uploads = self.root / 'upload'
        def upload(n):
            return save_upload(uploads, '../..\\same.json', json.dumps({'n': n % 3}))
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(upload, range(15)))
        self.assertEqual(len(list(uploads.iterdir())), 3)
        for i, result in enumerate(results):
            self.assertEqual(result['name'], 'same.json')
            path = Path(result['path'])
            self.assertEqual(path.parent, uploads)
            self.assertEqual(read_document(path)[1], {'n': i % 3})
        first = Path(results[0]['path'])
        first.write_bytes(b'{"unrelated":true}')
        with self.assertRaises(CopilotFileError):
            upload(0)
        self.assertEqual(first.read_bytes(), b'{"unrelated":true}')

    def test_failed_write_does_not_publish_or_leave_partial_json(self):
        uploads = self.root / 'upload'
        with patch('app.copilot_files.os.fsync', side_effect=OSError('secret')):
            with self.assertRaisesRegex(CopilotFileError, '保存'):
                save_upload(uploads, 'x.json', '{}')
        self.assertEqual(list(uploads.iterdir()), [])
        with self.assertRaises(CopilotFileError):
            store_document(uploads, b'{}', name='../private.json')
        self.assertFalse((self.root / 'private.json').exists())

    def test_bounded_strict_json_and_local_files_only(self):
        for raw in (b'{}' + b' '*MAX_FILE, b'[]', b'{"x":1,"x":2}', b'{"a":{"b":0,"b":1}}', b'{"x":NaN}',
                    b'{"x":1e10000}', b'\xff', b'{"x":"\\udfff"}', b'[' * 2000 + b']' * 2000):
            with self.subTest(size=len(raw)), self.assertRaises(CopilotFileError):
                decode_document(raw)
        for path in (self.root, self.root/'missing.json', Path('maa://231'), Path('//fixture.invalid/share/file.json')):
            with self.assertRaises(CopilotFileError) as caught:
                read_document(path)
            self.assertNotIn(str(self.root), str(caught.exception))
        with patch.object(Path, 'is_symlink', return_value=True), self.assertRaises(CopilotFileError):
            read_document(self.path)

    def test_review_reads_only_and_freezes_exact_checked_bytes_afterwards(self):
        snapshot = self.root / 'dispatch'
        original = self.path.read_bytes()
        result = review_copilot(self.job, 'v1')
        self.assertEqual(list(self.root.iterdir()), [self.path])
        self.assertNotIn(str(self.root), json.dumps(result.summary))
        self.assertNotEqual(result.plan_id, review_copilot(self.job, 'v2').plan_id)
        self.assertNotEqual(result.plan_id, review_copilot({**self.job, 'loop_times': 2}, 'v1').plan_id)
        self.path.write_bytes(original + b' ')
        self.assertNotEqual(result.plan_id, review_copilot(self.job, 'v1').plan_id)
        saved = Path(result.freeze(snapshot)['filename'])
        self.assertEqual(saved.parent, snapshot)
        self.assertEqual(saved.read_bytes(), original.removeprefix(b'\xef\xbb\xbf'))

    def test_core_modes_and_formation_are_not_interchangeable(self):
        for extra in ({'list': ['x']}, {'copilot_list': [{}]}, {'formation_index': 3}, {'add_trust': True},
                      {'task_type': 'ParadoxCopilot', 'loop_times': 2}, {'task_type': 'SSSCopilot'},
                      {'formation': True, 'support_unit_usage': 2}, {'formation': True, 'support_unit_name': '甲'},
                      {'formation': True, 'user_additional': [{'name': 'Ａ'}, {'name': 'a'}]},
                      {'formation': True, 'user_additional': [{'name': '甲', 'skill': True}]}):
            with self.subTest(extra=extra), self.assertRaises(CopilotFileError):
                review_copilot({**self.job, **extra}, 'v1')
        for extra in ({'actions': [{}]}, {'actions': []}, {'actions': ['bad']}, {'stage_name': ' '}, {'groups': [{}]},
                      {'groups': [{'name': 'group', 'opers': None}]}, {'opers': [{'name': '甲', 'skill': -1}]}):
            with self.subTest(extra=extra), self.assertRaises(CopilotFileError):
                inspect_job({**self.doc, **extra}, 'Copilot')

    def test_empty_groups_do_not_consume_slots_but_are_bound_to_the_review(self):
        empty = {'name': '备用', 'opers': []}
        active = {'name': '候选', 'opers': [{'name': '乙', 'skill': 2}]}
        raw = json.dumps(dict(self.doc, groups=[empty, active])).encode()
        self.path.write_bytes(raw)
        plan = review_copilot(self.job, 'v1')
        row = plan.summary['rows'][0]
        self.assertEqual(row['groups'], 1)
        self.assertEqual(row['empty_groups'], ['备用'])
        self.assertEqual(row['choices'], [{'name': '候选', 'operators': active['opers']}])
        self.assertEqual(plan.sources[0][0], raw)
        self.assertEqual(self.path.read_bytes(), raw)
        self.path.write_text(json.dumps(dict(self.doc, groups=[active])), encoding='utf-8')
        self.assertNotEqual(review_copilot(self.job, 'v1').plan_id, plan.plan_id)
        only = inspect_job(dict(self.doc, groups=[empty]), 'Copilot')
        self.assertEqual((only['groups'], only['choices'], only['empty_groups']), (0, [], ['备用']))
        for groups in ([{'name':'备用'}], [{'opers':[]}], [dict(empty, name=' ')], [empty]*2,
                       [dict(empty, name='样例')], [dict(empty, name='候选'), active],
                       *[[dict(empty, opers=value)] for value in (False, 0, {}, '', None, [None])],
                       [dict(empty, name=str(i)) for i in range(129)]):
            with self.subTest(groups=groups), self.assertRaises(CopilotFileError):
                inspect_job(dict(self.doc, groups=groups), 'Copilot')

    def test_action_notes_respect_native_aliases_and_skipped_steps(self):
        actions = [
            {"type":"ResetStopwatch", "timeout":0, "skip_if_not_ready":False},
            {"type":"重置全局计时器", "elapsed_time":1},
            {"type":"Skill", "name":"甲", "location":[1,2], "elapsed_time":1000},
            {"type":"点击", "rect":[1,2,3,4], "location":[3,4]},
            {"type":"撤退", "location":[1,2], "name":"甲", "elapsed_time":True},
            {"type":"reSetStopWatch"}, {"type":"PRIVATE_FUTURE_ACTION"},
            {"type":"DoNothing"}, {"type":"RESETSTOPWATCH"}, {"type":"打印"},
            {"type":"抽牌"}, {"type":"Checkifstartover"}, {"type":"Skillusage"},
            {"name":"甲","location":[1,2]}]
        audit = inspect_job(dict(self.doc,actions=actions), 'Copilot')['action_review']
        self.assertEqual((audit['resets'],audit['waits']), (2,2))
        self.assertEqual({n['code']:(n['step'], n['count']) for n in audit['notes']}, {
            'timeout_conflict':(1,1),'timer_before_reset':(2,1),'prefer_location':(3,2),
            'prefer_rect':(4,1),'invalid_timer':(5,1),'unknown':(6,2)})
        self.assertNotIn("PRIVATE", repr(audit))
        self.assertTrue(all(n['stage'] == 1 for n in audit['notes']))

    def test_sss_timer_state_and_offsets_are_local_to_each_stage(self):
        stage = {'stage_name':'A-1', 'draw_as_possible':True, 'strategies':[],
                 'actions':[{'type':'Resetstopwatch'},{'type':'打印','elapsed_time':5}]}
        next_stage = dict(stage,stage_name='A-2',actions=[{'type':'打印','elapsed_time':5}]*10000)
        audit = inspect_job({'stage_name':'A','tool_men':{},'stages':[stage,next_stage]},'SSSCopilot')['action_review']
        self.assertEqual(audit, {'resets':1,'waits':10001,'notes':[
            {'code':'timer_before_reset','stage':2,'step':1,'count':10000}]})

    def test_sss_has_its_own_strategy_and_can_have_zero_actions(self):
        stage = {'stage_name': 'A-1', 'draw_as_possible': True, 'actions': [],
                 'strategies': [{'tool_men': {'先锋': 1}, 'location': [3, 4]}]}
        doc = {'stage_name': 'A', 'tool_men': {}, 'stages': [stage]}
        row = inspect_job(doc, 'SSSCopilot')
        self.assertEqual((row['actions'], row['stage_names']), (0, ['A-1']))
        for key in doc:
            with self.subTest(key=key), self.assertRaises(CopilotFileError):
                inspect_job({k: v for k, v in doc.items() if k != key}, 'SSSCopilot')
        for bad in ({'stage_name': ''}, {'actions': None}, {'draw_as_possible': 1}, {'strategies': [{}]},
                    {'strategies': [{'tool_men': {'先锋': True}, 'location': [3, 4]}]}):
            with self.subTest(bad=bad), self.assertRaises(CopilotFileError):
                inspect_job(dict(doc, stages=[dict(stage, **bad)]), 'SSSCopilot')

    def test_action_aliases_positions_direct_input_and_candidate_summary(self):
        rect = [1, 2, 3, 4]
        actions = [{'name': '甲', 'location': [1, 2]}, {'type': '点击', 'rect': rect}, {'type': 'Swipe', 'begin': rect, 'end': rect},
                   {'type': 'SetUnitLocation', 'name': '甲', 'location': [2, 3]}]
        groups = [{'name': '组一', 'opers': [{'name': '乙'}]}]
        row = inspect_job(dict(self.doc, actions=actions, groups=groups), 'Copilot')
        self.assertEqual((row['actions'], row['direct_inputs'], row['set_locations']), (4, 2, 1))
        self.assertEqual(row['choices'][0]['operators'], [{'name': '乙', 'skill': 0}])
        with self.assertRaisesRegex(CopilotFileError, '重复'):
            inspect_job(dict(self.doc, groups=[dict(groups[0], name='样例')]), 'Copilot')
        for bad in ({'name': '甲'}, {'type': 'Click'}, {'type': 'CLICK', 'rect': [1, 2, 3, 0]}, {'type': '滑动', 'begin': rect},
                    {'type': 'MoveCamera'}, {'type': '设置单位坐标', 'location': [1, 2]},
                    {'type': 'SetUnitLocation', 'name': '甲', 'location': [1, False]}):
            with self.subTest(bad=bad), self.assertRaises(CopilotFileError):
                inspect_job(dict(self.doc, actions=[bad]), 'Copilot')

    def test_list_limits_repetition_and_order(self):
        row = dict(filename=str(self.path), nav_name_override='', is_raid=False)
        job = dict(self.job, filename='', copilot_list=[row, dict(row, is_raid=True)])
        result = review_copilot(job, 'v1')
        self.assertEqual([r['duplicate'] for r in result.summary['rows']], [False, True])
        job['copilot_list'].reverse()
        self.assertNotEqual(result.plan_id, review_copilot(job, 'v1').plan_id)
        with self.assertRaisesRegex(CopilotFileError, '64'):
            review_copilot(dict(job, copilot_list=[row]*65), 'v1')
        with patch('app.copilot_review.MAX_BATCH', self.path.stat().st_size), self.assertRaisesRegex(CopilotFileError, '第 2 份'):
            review_copilot(job, 'v1')
