"""Synthetic callbacks only; exercise the real admission and archive paths."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace as Row
from unittest.mock import patch

from app.events import EventBus
from app.infrast_policy import INFRAST_FACILITY_VALUES
from app.run_reports import MAX_BYTES, MAX_STEPS, RunReports, read_run_history


class InfrastTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'runs.json'
        self.events = EventBus()
        self.now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.history = RunReports(self.path, self.events, now=lambda: self.now)
        self.identity = 'b' * 64

    def start(self, simulated=False, duplicate=False):
        task = Row(type='Infrast', task_id='private-key', params={'mode': 10000, 'plan_index': 9})
        run_id = '2' * 32 if duplicate else '1' * 32
        self.history.begin(run_id, self.identity, '2026-01-01', [task], source='queue', simulated=simulated)
        self.history.appending(task)
        self.history.bound(1, Row(type='Infrast', params={'mode': 10000, 'plan_index': 0, 'filename': 'private.json'}))
        if duplicate:
            self.history.bound(1, task)
        self.history.dispatch()

    def emit(self, msg, key=1, chain='Infrast', **kwargs):
        self.events.publish(Row(type='maa.callback', detail=dict(message=msg, details=dict(
            taskid=key, taskchain=chain, account='private', **kwargs))))

    def extra(self, what='EnterFacility', facility='Mfg', index=0, **kwargs):
        self.emit(20003, what=what, details=dict(facility=facility, index=index, names=['private']), **kwargs)

    def step(self):
        return self.history.snapshot(self.identity)['runs'][0]['steps'][0]

    def test_layout_failure_before_first_room_survives_final_error_and_archiving(self):
        from app.report_text import anomaly_text
        task = Row(type='Infrast', task_id='test', params={'mode': 0})
        self.history.begin('4'*32, self.identity, '2026-01-01', [task], source='queue', simulated=False)
        self.history.appending(task)
        self.history.bound(1, task)
        self.history.dispatch()
        self.emit(10001)
        failure = dict(subtask='InfrastInfoTask', what='FacilityLayoutRecognitionFailed',
                       details={'attempts': 3, 'filename': 'private'})
        self.emit(20003, **failure)
        self.emit(20000, key=2, **failure)
        self.emit(20000, chain='Fight', **failure)
        self.emit(20000, **{**failure, 'subtask': 'InfrastOtherTask'})
        self.assertNotIn('infrast', self.step())
        self.emit(20000, **failure)
        self.emit(20000, **{**failure, 'details': {}})
        self.emit(10000)
        self.history.finish('Failed', None)
        run = read_run_history(self.path.read_bytes())[0]
        step, = run['steps']
        self.assertEqual(step['status'], 'failed')
        self.assertEqual(step['infrast']['layout_failed_attempts'], 3)
        self.assertFalse(step['infrast']['rooms'])
        self.assertIn('布局识别失败（尝试 3 次）', anomaly_text(run, None))
        self.assertNotIn('private', repr(run))

    def test_layout_failure_alone_never_confirms_a_shift_and_rejects_corrupt_counts(self):
        from app.infrast_receipts import InfrastReceipts, valid_infrast
        receipt = InfrastReceipts({'mode': 0})
        receipt.observe(20000, dict(taskchain='Infrast', subtask='InfrastInfoTask',
                        what='FacilityLayoutRecognitionFailed', details={'attempts': '3'}), lambda: self.now)
        self.assertEqual(receipt.conclude(), 'task_error')
        self.assertEqual(receipt.data['layout_failed_attempts'], 0)
        self.assertTrue(valid_infrast(receipt.data))
        for invalid in [True, -1, 100, None, '3', 1.5]:
            self.assertFalse(valid_infrast({**receipt.data, 'layout_failed_attempts': invalid}))

    def test_recycle_product_dialog_does_not_imply_a_room_visit_or_assignment(self):
        self.start()
        self.emit(10001)
        self.emit(20003, what='InfrastRecycleProduct', subtask='InfrastRewardRecycleProductTask',
                  details={'drops': [{'itemId': '30011', 'itemName': '源岩', 'quantity': 2}]})
        self.assertNotIn('infrast', self.step())
        self.emit(20001, subtask='InfrastRecycleTask')
        self.extra(facility='Recycle')
        self.emit(20002, subtask='InfrastRecycleTask')
        self.emit(10002)
        room, = self.step()['infrast']['rooms']
        self.assertEqual(room['facility'], 'Recycle')
        self.assertFalse(room.get('confirms'))

    def test_native_shaped_trace_only_writes_at_boundaries(self):
        self.start()
        self.emit(10001)
        with patch.object(self.history, '_save') as save:
            for facility, count, errors in [('Mfg', 4, 1), ('Trade', 3, 0), ('Power', 3, 0), ('Office', 1, 0),
                                            ('Reception', 1, 5), ('Control', 1, 0), ('Dorm', 4, 5)]:
                sub = f'Infrast{facility}Task'
                self.emit(20001, subtask=sub)
                for index in range(count):
                    self.extra(facility=facility, index=index)
                    self.extra('CustomInfrastRoomOperators', facility, index)
                    self.extra('InfrastConfirmButton', facility, index)
                    self.now += timedelta(seconds=2)
                if facility in ('Mfg', 'Dorm'):
                    self.extra(facility=facility)
                    self.now += timedelta(seconds=1)
                    if facility == 'Mfg':
                        self.extra('InfrastConfirmButton')
                for _ in range(errors):
                    self.emit(20000, subtask='ProcessTask')
                self.emit(20002, subtask=sub)
            save.assert_not_called()
        self.assertIsNone(self.step()['infrast']['rooms'][-4]['elapsed_ms'])
        self.assertEqual(self.history.latest(self.identity)['steps'][0]['recent_room'], 13)
        self.assertNotIn('recent_room', self.step())
        self.assertNotIn('infrast', read_run_history(self.path.read_bytes())[0]['steps'][0])
        self.emit(10002)
        self.assertNotIn('recent_room', self.history.latest(self.identity)['steps'][0])
        self.history.finish('Completed', None)
        raw = self.path.read_bytes()
        self.assertNotIn(b'private', raw)
        row = read_run_history(raw)[0]
        self.assertEqual(row['status'], 'completed')
        data = row['steps'][0]['infrast']
        self.assertEqual(data['plan_index'], 0)
        self.assertEqual(len(data['rooms']), 17)
        self.assertEqual([sum(r[k] for r in data['rooms']) for k in ('visits', 'operators', 'confirms', 'elapsed_ms')],
                         [19, 17, 18, 36000])
        self.assertEqual([(p['facility'], p['errors'], p['recovered']) for p in data['process']],
                         [('Mfg', 1, 1), ('Reception', 5, 5), ('Dorm', 5, 5)])

    def test_assistant_revisit_splits_dorm_time_and_preserves_physical_room_order(self):
        self.start()
        self.emit(10001)
        for facility, count in [('Mfg', 4), ('Trade', 3), ('Power', 3), ('Control', 1),
                                ('Office', 1), ('Reception', 1), ('Dorm', 4)]:
            sub = f'Infrast{facility}Task'
            self.emit(20001, subtask=sub)
            for index in range(count):
                for what in ('EnterFacility', 'CustomInfrastRoomOperators', 'InfrastConfirmButton'):
                    self.extra(what, facility, index, subtask=sub)
                seconds = 38 if (facility, index) == ('Dorm', 3) else 26
                self.now += timedelta(seconds=seconds)
            self.emit(20002, subtask=sub)
        sub = 'InfrastAssistantChangeTask'
        self.now += timedelta(seconds=3)
        self.emit(20001, subtask=sub, details=dict(facility='Control', index=0))
        self.now += timedelta(seconds=2)
        self.extra(facility='Control', subtask=sub)
        self.now += timedelta(seconds=57)
        self.extra('InfrastConfirmButton', 'Control', subtask=sub)
        self.now += timedelta(seconds=6)
        self.emit(20002, subtask=sub, details=dict(facility='Control', index=0))
        step = self.history.latest(self.identity)['steps'][0]
        self.assertEqual(step['recent_room'], 10)
        self.assertIsNone(step['infrast']['rooms'][10]['elapsed_ms'])
        self.now += timedelta(seconds=3)
        self.emit(10002)
        raw = self.path.read_bytes()
        self.assertNotIn(b'private', raw)
        rooms = read_run_history(raw)[0]['steps'][0]['infrast']['rooms']
        self.assertEqual(len(rooms), 17)
        self.assertEqual([sum(r[k] for r in rooms) for k in ('visits', 'operators', 'confirms')], [18, 17, 18])
        self.assertEqual(rooms[-1]['elapsed_ms'], 43000)
        self.assertEqual(rooms[10], dict(facility='Control', index=0, visits=2, operators=1, confirms=2,
                                         assistant_visits=1, assistant_confirms=1, issues=[], elapsed_ms=92000))

    def test_assistant_subchain_scope_mismatches_and_failed_completion(self):
        self.start()
        self.emit(10001)
        assistant, control = 'InfrastAssistantChangeTask', 'InfrastControlTask'
        self.extra(facility='Control', subtask=control)
        self.extra('CustomInfrastRoomOperators', 'Control', subtask=control)
        self.extra('InfrastConfirmButton', 'Control', subtask=assistant)
        for sub, facility, index in [(assistant, 'Control', 1), (assistant, 'Dorm', 0),
                                     ('InfrastDormTask', 'Control', 0)]:
            self.extra(facility=facility, index=index, subtask=sub)
        self.emit(20000, subtask='ProcessTask')
        self.emit(20000, subtask=control)
        for end in (20000, 20002):
            self.emit(20001, subtask=assistant)
            self.emit(20000, subtask='ProcessTask')
            self.extra(facility='Control', subtask=assistant)
            self.emit(20002, subtask=control)
            self.extra('InfrastConfirmButton', 'Control', subtask=control)
            self.extra('InfrastConfirmButton', 'Control', index=1, subtask=assistant)
            self.extra('CustomInfrastRoomOperators', 'Control', subtask=assistant)
            if end == 20002:
                self.extra('InfrastConfirmButton', 'Control', subtask=assistant)
            self.emit(end, subtask=assistant)
            self.extra('InfrastConfirmButton', 'Control', subtask=assistant)
        self.emit(10002)
        doc = json.loads(self.path.read_bytes())
        data = doc['runs'][0]['steps'][0]['infrast']
        room, = data['rooms']
        self.assertEqual((room['visits'], room['operators'], room['confirms']), (3, 1, 1))
        self.assertEqual((room['assistant_visits'], room['assistant_confirms']), (2, 1))
        self.assertEqual(data['process'], [dict(facility='Control', errors=1, recovered=0),
                                           dict(facility='AssistantChange', errors=2, recovered=1)])
        for field, bad in [('assistant_visits', True), ('assistant_visits', 4), ('assistant_confirms', 2),
                           ('assistant_confirms', -1), ('facility', 'Dorm'), ('index', 1)]:
            with patch.dict(room, {field: bad}), self.assertRaises(ValueError):
                read_run_history(json.dumps(doc).encode())
        for field in ('assistant_visits', 'assistant_confirms'):
            with patch.dict(room), self.assertRaises(ValueError):
                del room[field]
                read_run_history(json.dumps(doc).encode())

    def test_assistant_error_before_room_entry_is_not_an_ordinary_process_retry(self):
        self.start()
        self.emit(10001)
        self.emit(20001, subtask='InfrastAssistantChangeTask')
        self.emit(20000, subtask='InfrastAssistantChangeTask')
        self.emit(10002)
        self.history.finish('Completed', None)
        doc = json.loads(self.path.read_bytes())
        row = read_run_history(self.path.read_bytes())[0]
        self.assertEqual((row['status'], row['steps'][0]['status']), ('partial', 'failed'))
        detail = doc['runs'][0]['steps'][0]['infrast']
        self.assertEqual((detail['rooms'], detail['process'], detail['assistant']), ([], [], 'failed'))
        detail['assistant'] = 'private'
        with self.assertRaises(ValueError):
            read_run_history(json.dumps(doc).encode())

    def test_assistant_requires_its_own_confirmation(self):
        self.start()
        self.emit(10001)
        for event in ('EnterFacility', 'InfrastConfirmButton'):
            self.extra(event, 'Control', subtask='InfrastControlTask')
        self.emit(20001, subtask='InfrastAssistantChangeTask')
        self.emit(20002, subtask='InfrastAssistantChangeTask')
        self.emit(10002)
        self.assertEqual(self.step()['status'], 'unconfirmed')
        self.assertEqual(self.step()['infrast']['assistant'], 'unconfirmed')

    def test_invalid_or_late_receipts_never_attach(self):
        self.start()
        self.extra()
        self.emit(10001, chain='Fight')
        self.extra()
        self.emit(10001)
        self.extra(key=True)
        self.extra(key=2)
        self.extra(chain='Fight')
        self.extra(index=False)
        self.extra(index=-1)
        self.extra(facility='private')
        self.emit(20003.0, what='EnterFacility', details={'facility': 'Mfg', 'index': 0})
        self.emit(2, what='Disconnect')
        self.extra()
        self.emit(10002)
        self.history.drained()
        self.extra()
        self.assertNotIn('infrast', self.step())

    def test_simulation_and_duplicate_native_ids(self):
        for options in [{'simulated': True}, {'duplicate': True}]:
            self.start(**options)
            self.emit(10001)
            self.extra()
            self.emit(10002)
            self.assertNotIn('infrast', self.step())
            self.history.finish('Completed', None)

    def test_warnings_independent_of_success_and_wrong_subchain(self):
        self.start()
        self.emit(10001)
        self.extra()
        for what in ('NotEnoughStaff', 'ProductIncorrect', 'CustomInfrastRoomGroupsMatchFailed', 'NotEnoughStaff'):
            self.extra(what)
        self.extra('InfrastConfirmButton', 'Trade')
        self.emit(20000, subtask='ProcessTask')
        self.emit(20002, subtask='InfrastDormTask')
        self.emit(10002)
        self.extra()
        step = self.step()
        room = step['infrast']['rooms'][0]
        self.assertEqual(room['issues'], ['staff', 'product', 'group'])
        self.assertEqual((room['visits'], room['confirms'], room['elapsed_ms']), (1, 0, None))
        self.assertEqual(step['infrast']['process'][0]['recovered'], 0)
        self.assertEqual(step['status'], 'completed')

    def test_rollback_and_incomplete_revisit_never_show_partial_totals(self):
        self.start()
        self.emit(10001)
        self.extra()
        self.now += timedelta(seconds=5)
        self.extra(index=1)
        self.now -= timedelta(seconds=1)
        self.extra()
        self.history.drained()
        self.history.finish('Failed', None)
        self.assertEqual([r['elapsed_ms'] for r in self.step()['infrast']['rooms']], [None, None])

    def test_observed_list_swipes_and_last_unchanged_reason_only_in_this_visit(self):
        self.start()
        self.emit(10001)
        def swipe(task='InfrastOperListSwipeToTheLeft', msg=20002):
            self.emit(msg, subtask='ProcessTask', details={'task':task, 'result':'private'})
        def kept(reason, index=0):
            self.emit(20003, what='CustomInfrastRoomKeptUnchanged',
                      details=dict(facility='Dorm', index=index, reason=reason))
        swipe()
        self.extra(facility='Dorm')
        swipe(msg=20001)
        swipe()
        swipe('Infrast@InfrastOperListSlowlySwipeToTheRight')
        swipe('Other@InfrastOperListSlowlySwipeToTheRight')
        swipe('SwipeToTheRight')
        kept('room_no_intent')
        kept('candidates_low_mood')
        kept('private')
        kept('candidates_working', index=1)
        self.emit(20002, subtask='InfrastDormTask')
        self.emit(20001, subtask='InfrastDormTask')
        swipe()
        kept('facility_empty')
        self.emit(10002)
        raw = self.path.read_bytes()
        self.assertNotIn(b'private', raw)
        room, = read_run_history(raw)[0]['steps'][0]['infrast']['rooms']
        self.assertEqual((room['swipes'], room['kept']), (2, 'candidates_low_mood'))

    def test_room_actions_need_completed_process_inside_matching_room(self):
        from app.infrast_receipts import missing_dorms, valid_infrast
        self.start()
        self.emit(10001)
        def action(name, code=20002, **fields):
            self.emit(code, subtask='ProcessTask', details={'task':name, 'name':'private'}, **fields)
        action('UnlockClues')
        self.extra(facility='Reception')
        action('UnlockClues', 20001)
        action('UnlockClues', key=2)
        action('InfrastDormDoubleConfirmButton')
        for name in ('UnlockClues', 'UnlockCluesIsFake', 'Infrast@SendClues', 'InfrastClueQuickSendDuplicates',
                     'ClueGiveTo1stConfirm', 'ClueGiveTo3rdConfirm', 'ClueGiveTo4th', 'Unknown@SendClues'):
            action(name)
        self.emit(20002, subtask='InfrastReceptionTask')
        action('UnlockClues')
        self.extra(facility='Dorm')
        action('InfrastDormDoubleConfirmButton')
        action('SendClues')
        self.emit(10002)
        raw = self.path.read_bytes()
        self.assertNotIn(b'private', raw)
        data = read_run_history(raw)[0]['steps'][0]['infrast']
        reception, dorm = data['rooms']
        self.assertEqual(reception['actions'], dict(exchange=1, recheck=1, send=1, quick_send=1, send_confirm=2))
        self.assertEqual(dorm['actions'], dict(transfer=1))
        self.assertEqual(dorm['confirms'], 0)
        self.assertEqual(missing_dorms(dict(data, planned={'Dorm':['roster']})), [1])
        for bad in ({}, {'send':1}, {'transfer':0}, {'transfer':True}, {'transfer':10000}, {'other':1}, []):
            self.assertFalse(valid_infrast(dict(data, rooms=[dict(dorm, actions=bad)])))

    def test_repeated_subchains_and_stopping_are_separate_boundaries(self):
        self.start()
        self.emit(10001)
        self.emit(20000, subtask='ProcessTask')
        self.extra()
        self.emit(20000, subtask='ProcessTask')
        self.emit(20000, subtask='InfrastMfgTask')
        self.emit(20001, subtask='InfrastMfgTask')
        self.emit(20000, subtask='ProcessTask')
        self.emit(20002, subtask='InfrastMfgTask')
        self.emit(20002, subtask='InfrastMfgTask')
        self.events.publish(Row(type='runner.stopping'))
        self.extra(index=1)
        self.emit(10002)
        self.emit(10004)
        step = self.step()
        self.assertEqual(step['status'], 'stopped')
        self.assertEqual(len(step['infrast']['rooms']), 1)
        self.assertEqual(step['infrast']['process'], [dict(facility='unknown', errors=1, recovered=0),
                                                      dict(facility='Mfg', errors=2, recovered=1)])

    def test_bounded_archive_and_closed_schema(self):
        self.start()
        self.emit(10001)
        for i in range(32):
            self.extra(index=i)
        self.extra(facility='Dorm')
        self.emit(10002)
        doc = json.loads(self.path.read_bytes())
        step = doc['runs'][0]['steps'][0]
        data = step['infrast']
        self.assertTrue(data['truncated'])
        self.assertEqual(len(data['rooms']), 32)
        data['planned'] = {name: ['roster'] * 9 for name in INFRAST_FACILITY_VALUES.values() if name != 'AssistantChange'}
        for room in data['rooms']:
            room.update(facility='AssistantChange', visits=9999, operators=9999, confirms=9999,
                        elapsed_ms=86400000, issues=['staff', 'product', 'group'], swipes=9999, kept='candidates_unavailable')
        data['process'] = [dict(facility=name, errors=9999, recovered=9999) for name in INFRAST_FACILITY_VALUES.values()]
        data['process'].append(dict(facility='unknown', errors=9999, recovered=0))
        doc['runs'][0]['steps'] = [step] * MAX_STEPS
        raw = json.dumps(doc, separators=(',', ':')).encode()
        self.assertLess(len(raw), MAX_BYTES)
        self.assertEqual(len(read_run_history(raw)[0]['steps']), MAX_STEPS)
        for item in data['rooms']:
            if item['index'] == 0:
                item.update(facility='Reception', actions=dict(exchange=9999, recheck=9999, send=9999,
                                                               send_confirm=9999, quick_send=9999))
            else:
                item.update(facility='Dorm', actions={'transfer': 9999})
        raw = json.dumps(doc, separators=(',', ':')).encode()
        self.assertLess(len(raw), MAX_BYTES)
        self.assertEqual(len(read_run_history(raw)[0]['steps']), MAX_STEPS)
        doc['runs'][0]['steps'] = [step]
        for target, field, bad in [(step, 'kind', 'Fight'), (data, 'plan_index', True), (data, 'rooms', data['rooms'] * 2),
                                   (data, 'planned', {'Dorm': ['private']}), (data, 'planned', {'Dorm': ['auto'] * 10}),
                                   (data, 'planned', {'AssistantChange': ['auto']}), (data, 'plan_index', None),
                                   (room, 'kept', 'private'), (room, 'swipes', 0),
                                   (room, 'issues', ['staff', 'staff']), (room, 'operators', 10000),
                                   (data['process'][0], 'recovered', -1), (room, 'names', ['private'])]:
            with patch.dict(target, {field: bad}), self.assertRaises(ValueError):
                read_run_history(json.dumps(doc).encode())
