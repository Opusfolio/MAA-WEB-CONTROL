"""Isolated host-clock selection, private import, and production receipt gates."""
from __future__ import annotations

import json
import unittest
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from app.events import EventBus
from app.execution_ledger import ExecutionLedger, profile_identity
from app.infrast_plans import IMPORT_LIMIT, RESOURCE_LIMIT, coverage, import_schedule, list_resources, load_schedule
from app.infrast_policy import infrast_params
from app.infrast_preview import preview_shifts
from app.queue_preview import queue_preview
from app.queue_rules import bind_shift_reviews, game_day, selected_plan, validate_compiled_calls
from app.startup_policy import allow_post_action


NOW = datetime(2026, 12, 21, 8, tzinfo=timezone.utc)
PLANS = [
    {"name": "夜班", "rooms": {"dormitory": [{"operators": ["私有干员"]}]},
     "period": [["21:00", "05:00"], ["23:30", "02:00"], ["05:00", "06:00"]]},
    {"name": "日班", "rooms": {"manufacture": [{"product": "Pure Gold"}]}, "period": [["08:00", "22:00"]],
     "drones": {"room": "manufacture"}, "Fiammetta": {"target": "甲"}},
]


class Row(SimpleNamespace):
    def model_copy(self, *, deep):
        assert deep
        return deepcopy(self)


class ShiftTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.resource = self.root / 'resource/custom_infrast/sub/sample.json'
        self.resource.parent.mkdir(parents=True)
        self.doc = json.dumps({'plans': PLANS, 'author': 'private-name'}, ensure_ascii=False)
        self.resource.write_text(self.doc, encoding='utf-8-sig')
        self.task = Row(type='Infrast', id='base', name='基建', enabled=True, params={
            'mode':10000, 'facilities':['宿舍', '制造站'], 'plan_mode':'rotate', 'filename':r'sub\sample.json'})
        self.profile = Row(name='local', adb=Row(address='a:1', client_type='Official'), tasks=[self.task])
        self.clock = NOW
        self.path = self.root / 'ledger.json'
        self.bus = EventBus()
        self.ledger = ExecutionLedger(self.path, self.bus, now=lambda:self.clock)
        self.ledger.begin(self.profile)

    def call(self, **changes):
        return Row(type='Infrast', task_id=self.task.id, params=infrast_params({**self.task.params, **changes}))

    def arm(self, call, *, available=True):
        state = self.ledger.planning_state(self.profile)
        bind_shift_reviews([call], state, self.root, self.clock, available=available, profile=self.profile)
        return call

    def send(self, message, key=7, chain='Infrast', **extra):
        self.bus.publish(Row(type='maa.callback', detail={'message':message,
                            'details':dict(taskid=key, taskchain=chain, **extra)}))

    def append(self, call=None, key=7, *, dispatch=True):
        with self.ledger.infrast_dispatch(self.arm(call or self.call()), self.root) as native:
            path = Path(native.params['filename'])
            self.assertTrue(path.is_absolute() and path.is_file())
            self.assertEqual(json.loads(path.read_bytes())['plans'], PLANS)
            self.assertFalse({'plan_mode', '_shift_review', 'inline_plan', 'weekdays'} & native.params.keys())
        self.assertFalse(path.parent.exists())
        self.ledger.bind(key, native)
        if dispatch:
            self.ledger.dispatch_batch()
        return native.params['plan_index']

    def report(self, *, available=True, **kwargs):
        return preview_shifts(self.profile, {'task_id':self.task.id, **kwargs}, self.root,
                              self.ledger.planning_state(self.profile), self.clock, available=available)

    def test_only_bound_room_intents_leave_the_selected_shift(self):
        from app.run_reports import RunReports, read_run_history
        rooms = {'manufacture': [{'skip': True, 'operators': ['private']}, {'autofill': True},
                                 {'operators': ['private-group'], 'use_operator_groups': True}, {},
                                 {'candidates': ['private']}],
                 'training': [{'operatorsB': ['private']}], 'meeting': [{'operators': ['excluded']}]}
        document = {'plans': [PLANS[0], {'rooms': rooms}]}
        self.resource.write_text(json.dumps(document), encoding='utf-8')
        call = self.arm(self.call(plan_mode='fixed', plan_index=1, facilities=['制造站', '训练室']))
        path = self.root / 'history.json'
        reports = RunReports(path, self.bus, now=lambda: self.clock)
        reports.begin('1' * 32, '2' * 64, '2026-12-21', [call], source='queue', simulated=False)
        reports.appending(call)
        with self.ledger.infrast_dispatch(call, self.root) as target:
            self.assertNotIn('planned', target.params)
            self.assertEqual(json.loads(Path(target.params['filename']).read_bytes()), document)
        self.resource.write_text(self.doc, encoding='utf-8')  # Never read the new file during review.
        planned = self.ledger.bind(7, target)
        reports.bound(7, target, planned_rooms=planned)
        planned.clear()
        self.ledger.dispatch_batch()
        reports.dispatch()
        self.assertNotIn('infrast', reports.latest('2' * 64)['steps'][0])
        self.send(10001)
        self.send(10002)
        reports.finish('Completed', None)
        data = read_run_history(path.read_bytes())[0]['steps'][0]['infrast']
        self.assertEqual(data['planned'], {'Mfg':['skip', 'auto', 'group', 'keep', 'roster'], 'Training':['roster']})
        self.assertEqual((data['plan_index'], data['rooms']), (1, []))
        self.assertNotIn(b'private', path.read_bytes())
        self.assertNotIn('infrast', self.ledger.snapshot(self.profile))

    def test_mismatched_bind_drops_room_intents_and_rotation(self):
        for key, changes in enumerate([{'plan_index':1}, {'filename':'other.json'}, {'mode':0}], 7):
            with self.ledger.infrast_dispatch(self.arm(self.call()), self.root) as target:
                target.params.update(changes)
            self.assertIsNone(self.ledger.bind(key, target))
            self.assertNotIn(key, self.ledger._rotations)

    def test_full_day_coalesces_one_shift_and_exposes_distinct_conflicts(self):
        self.assertEqual(coverage(PLANS), [
            dict(start=0, end=360, choices=[0]), dict(start=360, end=480, choices=[]),
            dict(start=480, end=1260, choices=[1]), dict(start=1260, end=1320, choices=[0,1]),
            dict(start=1320, end=1440, choices=[0])])
        self.task.params.update(plan_mode='period', plan_index=31, weekly_schedule=True, weekdays=[])
        for at, index in (('00:00',0), ('6:00',None), ('08:00',1), ('21:15',None), ('22:00',0)):
            with self.subTest(at=at):
                result = self.report(at=at)
                self.assertEqual(result['selected'],index)
                self.assertIn('周计划', str(result['warnings']))
                self.assertEqual(result['following'],None)
                self.assertEqual(game_day('Official', datetime.fromisoformat(result['local'])).isoformat(), result['game_day'])
                self.assertEqual(index is None, '匹配' in str(result['warnings']))
        for at in ('24:00','01:01:02','00:01Z','-1:00',None,True):
            with self.assertRaises(ValueError):
                self.report(at=at)
        self.assertEqual(self.ledger._data, {'profiles':{}})
        self.assertFalse(self.path.exists())

    def test_import_is_detached_non_writing_and_source_independent(self):
        original = deepcopy(self.profile)
        self.resource.write_text('{bad', encoding='utf-8')
        result = self.report(document='\ufeff'+self.doc)
        self.assertEqual((result['source'], result['selected'], result['following']), ('upload',0,1))
        self.assertEqual(result['facilities'],['Dorm','Mfg'])
        self.assertNotIn('private-name',str(result))
        self.assertEqual(self.profile, original)
        self.assertEqual(self.resource.read_bytes(),b'{bad')
        self.assertFalse(self.path.exists())
        for request in ({'filename':'other.json'},{'task_id':'missing'}, {'task_id':None}, {'document':None}):
            with self.assertRaises(ValueError):
                self.report(**request)
        self.task.params.update(filename='',inline_plan={'plans':result['plans']})
        self.assertEqual(self.report()['source'],'inline')
        self.assertIsNone(self.report(available=False)['selected'])
        self.assertIn('不可用',str(self.report(available=False)['warnings']))
        with self.assertRaises(ValueError):
            self.arm(self.call(),available=False)
        self.task.params['plan_index']=2
        self.assertIsNone(self.report()['selected'])

    def test_reject_duplicate_keys_invalid_numbers_surrogates_and_limits(self):
        for doc in ('not-json', None, [], '{"plans":[{"rooms":{},"rooms":{}}]}',
                    '{"plans":[{"rooms":{}}],"some":1e999}', '{"plans":[{"rooms":{}}],"other":NaN}',
                    '{"plans":[{"rooms":{}}],"other":"\\udfff"}', '\udfff', '['*2000+']'*2000,
                    ' '*IMPORT_LIMIT+self.doc, json.dumps({'plans':[{'rooms':{}, 'period':[['0:00','1:00']]*33}]})):
            with self.assertRaises(ValueError):
                import_schedule(doc)
        self.assertEqual(import_schedule(self.doc),{'plans': PLANS})
        self.resource.write_bytes(b'{"plans":[{"rooms":{},"rooms":{}}]}')
        with self.assertRaises(ValueError):
            self.arm(self.call())
        self.resource.write_bytes(b' ' * RESOURCE_LIMIT + b'{}')
        with self.assertRaisesRegex(ValueError,'1024'):
            self.arm(self.call())
        with self.assertRaises(ValueError):
            load_schedule(self.root,{'filename':'sub/sample.json','inline_plan':{}})
        with self.assertRaises(ValueError):
            load_schedule(self.root,{'inline_plan':{'plans': PLANS,'huge':'中'*48000}})

    def test_chinese_relative_and_imported_schedule_and_legacy_migration(self):
        name = '分组/日常排班.json'
        path = self.root / 'resource/custom_infrast' / name
        path.parent.mkdir()
        path.write_text(self.doc, encoding='utf-8')
        self.assertEqual(load_schedule(self.root, {'filename': name}).plans, PLANS)
        self.assertEqual(load_schedule(self.root, {'inline_plan': import_schedule(self.doc)}).plans, PLANS)
        for absolute in ('/old/日常.json', r'C:\old\日常.json'):
            with self.assertRaisesRegex(ValueError, 'resource/custom_infrast/.*相对路径.*导入排班.*inline_plan'):
                load_schedule(self.root, {'filename': absolute})

    def test_resource_aliases_links_and_unsafe_paths(self):
        self.assertEqual(list_resources(self.root),['sub/sample.json'])
        for name in (r'..\hidden.json','//host/test.json','sub/AUX.json','./sub/sample.json:stream.json',
                     'x\0.json',r'sub\..\sample.json','\\x.json','sub/. /sample.json','folder. /private.json'):
            with self.assertRaises(ValueError) as err:
                self.arm(self.call(filename=name))
            self.assertNotIn(name,str(err.exception))
        linked = self.resource.with_name('link.json')
        linked.hardlink_to(self.resource)
        with self.assertRaisesRegex(ValueError, '普通文件'):
            self.arm(self.call(filename='sub/link.json'))
        self.assertEqual(list_resources(self.root),[])

    def test_period_change_or_replaced_file_after_validation_aborts_even_for_fixed(self):
        self.clock = datetime(2026, 12, 21, 1, 15).astimezone()
        reviewed = self.arm(self.call(plan_mode='period'))
        self.clock = datetime(2026, 12, 21, 10, 15).astimezone()
        with self.assertRaisesRegex(ValueError,'班次已改变'):
            self.ledger.prepare(reviewed, source_dir=self.root)
        first = self.arm(self.call(plan_mode='fixed'))
        self.resource.write_text(self.doc.replace('私有干员','替换'),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'班次已改变'):
            with self.ledger.infrast_dispatch(first, self.root):
                self.fail('dispatch reached')
        self.assertNotEqual(first.params['_shift_review'], self.arm(self.call(plan_mode='fixed')).params['_shift_review'])
        self.assertFalse(self.path.exists())

    def test_changed_region_day_blocks_weekly_shift_even_without_host_period_change(self):
        self.task.params.update(weekly_schedule=True, weekdays=[0])
        self.clock = datetime(2026, 12, 21, 19, 59,tzinfo=timezone.utc)
        call = self.arm(self.call(plan_mode='fixed'))
        self.assertNotIn('_shift_day', self.ledger.prepare(call,source_dir=self.root).params)
        self.clock = datetime(2026, 12, 21, 20, 0,tzinfo=timezone.utc)
        with self.assertRaisesRegex(ValueError, '已换日'):
            self.ledger.prepare(call,source_dir=self.root)

    def test_append_failure_cleans_private_copy_and_never_forwards_web_params(self):
        call = self.arm(self.call(filename='',inline_plan=json.loads(self.doc)))
        with self.assertRaisesRegex(RuntimeError, 'refused'):
            with self.ledger.infrast_dispatch(call,self.root) as native:
                filename = Path(native.params['filename'])
                self.assertEqual(json.loads(filename.read_bytes()), {'plans':PLANS})
                self.assertFalse({'inline_plan','plan_mode','_shift_review'} & native.params.keys())
                raise RuntimeError('refused')
        self.assertFalse(filename.parent.exists())
        self.assertIn('inline_plan',call.params)
        self.assertEqual(self.ledger.prepare(self.call(enable=False, filename='../../bad.json')).params,{'enable':False})
        self.assertFalse(self.path.exists())

    def test_public_queue_summary_keeps_personal_details_private_and_matches_order(self):
        call = self.arm(self.call(plan_mode='fixed',plan_index=1))
        result = queue_preview(self.profile,[call],state={},source_dir=self.root,now=self.clock,
                               messages=[],post_action=Row(type='none',only_if_no_other_maa=False))
        for text in ('宿舍 → 制造站','第 2 班','无人机','菲亚梅塔'):
            self.assertIn(text,result['rows'][0]['detail'])
        for text in ('日班','私有干员','private-name','sample.json',call.params['_shift_review']):
            self.assertNotIn(text,str(result))
        self.clock = datetime(2026,12,21,12).astimezone()
        trial = queue_preview(self.profile,[self.arm(self.call(plan_mode='period',mood=1))],state={},
                              source_dir=self.root,now=self.clock,messages=[],post_action=Row(type='none'))
        self.assertIn('心情阈值 1%',trial['rows'][0]['detail'])
        self.assertIn('其他时间有空档或重叠',str(trial['warnings']))
        with self.assertRaisesRegex(ValueError,'设施'):
            validate_compiled_calls(self.profile,[self.call(facilities=[])],has_ledger=True)
        with self.assertRaisesRegex(ValueError,'记录'):
            validate_compiled_calls(self.profile,[call],has_ledger=False)

    def confirm_dorm(self):
        for what in ('EnterFacility', 'InfrastConfirmButton'):
            self.send(20003, what=what, subtask='InfrastDormTask', details={'facility': 'Dorm', 'index': 0})

    def test_missing_dorm_confirmation_prevents_cursor_advance(self):
        self.append()
        self.send(10001)
        self.send(20003, what='EnterFacility', details={'facility': 'Dorm', 'index': 0})
        self.send(20002, subtask='InfrastDormTask')
        self.send(10002)
        self.ledger.finish_rotations(True)
        self.assertFalse(self.ledger.task_succeeded('base'))
        self.assertEqual(self.report()['selected'], 0)
        self.assertIn('宿舍 1', self.ledger.shift_warning('base'))

    def test_rotate_only_after_drain_restart_resume_and_plan_isolation(self):
        reviewed = self.arm(self.call())
        self.assertEqual(self.append(),0)
        self.send(10002)
        self.send(10001)
        self.confirm_dorm()
        self.send(10002)
        self.send(10002)
        self.assertFalse(self.path.exists())
        self.send(3, finished_tasks=[7])
        self.ledger.finish_rotations(True)
        self.ledger.finish_rotations(True)
        self.assertEqual(self.report()['selected'],1)
        with self.assertRaisesRegex(ValueError,'班次已改变'):
            self.ledger.prepare(reviewed, source_dir=self.root)
        clean = self.path.read_text(encoding='utf-8')
        self.assertNotIn('私有干员',clean)
        self.assertNotIn('sample.json',clean)
        self.ledger = ExecutionLedger(self.path,self.bus,now=lambda:self.clock)
        self.ledger.begin(self.profile)
        self.assertEqual(self.report()['selected'],1)
        self.assertEqual(self.report(document=self.doc)['selected'],0)
        self.task.params['plan_index']=1
        self.assertEqual(self.append(key=8),1)
        self.send(10001,8)
        self.send(10002,8)
        self.ledger.finish_rotations(True)
        self.assertEqual(self.report()['selected'],0)
        self.task.params['plan_index']=0
        self.assertEqual(self.report()['selected'],1)
        self.resource.write_text(self.doc.replace('日班','新班'),encoding='utf-8')
        self.assertEqual(self.report()['selected'],0)
        self.resource.write_text(self.doc,encoding='utf-8')
        self.task.id='other'
        self.assertEqual(self.report()['selected'],0)
        self.task.id='base'
        self.profile.adb.address='other:2'
        self.assertEqual(self.report()['selected'],0)

    def test_legacy_migrates_only_on_verified_write_and_malformed_cursors_block(self):
        key = profile_identity(self.profile)
        state = self.ledger._data['profiles'][key] = {'infrast':{'base':{'sub/sample.json':1}}}
        self.assertIn('旧文件名',str(self.report()['warnings']))
        self.assertEqual(self.append(),1)
        self.send(10001); self.send(10002)
        self.assertIn('sub/sample.json',state['infrast']['base'])
        self.ledger.finish_rotations(True)
        self.assertNotIn('sub/sample.json',state['infrast']['base'])
        self.assertEqual(self.report()['selected'],0)
        for invalid in (None,True,42,{'base':None},{'base':{'sub/sample.json':True}},{'base':{'sub/sample.json':3}}):
            with self.assertRaises(ValueError):
                selected_plan(self.call(),{'infrast':invalid},self.root,self.clock)

    def test_untrusted_incomplete_late_and_wrong_receipts_never_advance(self):
        for fault in ('no_dispatch','different','bad_id','chain','start','terminal','drain','disconnect','abort',
                      'stop','failed','timeout','wrong_order','account','duplicate','chain_error','stopped'):
            with self.subTest(fault=fault):
                self.ledger.begin(self.profile)
                if fault in ('wrong_order','duplicate'):
                    self.ledger.bind(7 if fault=='duplicate' else 6,Row(type='Award',task_id='a',params={}))
                self.append(dispatch=fault!='no_dispatch')
                if fault=='account':
                    self.ledger.account_verified = False
                if fault!='start':
                    self.send(10001)
                if fault in ('stop','failed','timeout'):
                    self.bus.publish(Row(type='runner.'+('stopping' if fault=='stop' else fault)))
                if fault=='disconnect':
                    self.send(2,what='Disconnect')
                if fault in ('chain_error','stopped'):
                    self.send(10000 if fault=='chain_error' else 10004)
                if fault!='terminal':
                    self.send(10002,key=8 if fault=='different' else 7.0 if fault=='bad_id' else 7,
                              chain=None if fault=='chain' else 'Infrast')
                if fault=='abort':
                    self.send(2,what='ResolutionChanged')
                self.ledger.finish_rotations(fault!='drain')
                self.assertNotIn('infrast',self.ledger.snapshot(self.profile))
                self.assertFalse(self.path.exists())

    def test_failed_write_does_not_publish_a_cursor_in_memory_or_on_disk(self):
        self.append()
        self.send(10001); self.confirm_dorm(); self.send(10002)
        with patch('app.storage._replace_with_retry',side_effect=PermissionError('private')):
            self.ledger.finish_rotations(True)
        self.assertFalse(self.path.exists())
        with self.assertRaisesRegex(RuntimeError,'轮换记录保存失败'):
            self.ledger.check()
        self.assertNotIn('infrast',self.ledger.snapshot(self.profile))

    def test_missing_matching_chain_at_native_idle_requires_review(self):
        self.append()
        self.send(10001,chain='other')
        self.send(10002)
        self.send(3,finished_tasks=[7])
        self.ledger.finish_rotations(True, require_receipts=True)
        with self.assertRaisesRegex(RuntimeError,'回执'):
            self.ledger.check()
        self.assertFalse(self.path.exists())

    def test_custom_shift_abort_does_not_authorize_global_post_action(self):
        calls = [Row(type='Award',params={}),self.call()]
        for status, stopped, errors in [('Completed',True,False),('Completed',False,True),('Failed',False,False),
                                        ('Stopped',True,False)]:
            self.assertFalse(allow_post_action(calls,status,stopped=stopped,errors=errors))
        self.assertTrue(allow_post_action(calls,'Completed',stopped=False,errors=False))
        self.assertTrue(allow_post_action([self.call(mode=20000)],'Stopped',stopped=True,errors=False))
