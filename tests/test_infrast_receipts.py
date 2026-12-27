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
        doc['runs'][0]['steps'] = [step]
        for target, field, bad in [(step, 'kind', 'Fight'), (data, 'plan_index', True), (data, 'rooms', data['rooms'] * 2),
                                   (data, 'planned', {'Dorm': ['private']}), (data, 'planned', {'Dorm': ['auto'] * 10}),
                                   (data, 'planned', {'AssistantChange': ['auto']}), (data, 'plan_index', None),
                                   (room, 'kept', 'private'), (room, 'swipes', 0),
                                   (room, 'issues', ['staff', 'staff']), (room, 'operators', 10000),
                                   (data['process'][0], 'recovered', -1), (room, 'names', ['private'])]:
            with patch.dict(target, {field: bad}), self.assertRaises(ValueError):
                read_run_history(json.dumps(doc).encode())
