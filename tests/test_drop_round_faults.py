"""Synthetic Fight callbacks only; exercise both live and reopened inventory."""
import unittest
from itertools import permutations
from pathlib import Path
from tempfile import TemporaryDirectory

from app.events import EventBus
from app.execution_ledger import ExecutionLedger
from app.fight_targets import FightReceipts
from test_fight_targets import Row, profile as make_profile


ITEM = '30011'
ROUND = ('FightTimes', {'series': 1, 'sanity_cost': 6})
SERIES = ('FightTimes', {'series': 6, 'sanity_cost': 36})
DROP = ('StageDrops', {'stage': {'stageCode': 'XX-10'},
                       'drops': [{'itemId': ITEM, 'quantity': 2}],
                       'stats': [{'itemId': ITEM, 'quantity': 999, 'addQuantity': 2}]})
QUEUE = ('StageQueueMissionCompleted', {'stage_code': 'XX-10'})
OTHER = ('StageQueueMissionCompleted', {'stage_code': 'XX-100'})


class DropRoundFaults(unittest.TestCase):
    def test_equal_totals_cannot_conceal_backlogs_in_any_two_round_order(self):
        events = {'F': ROUND, 'Q': QUEUE, 'D': DROP}
        admitted = set()
        for order in set(permutations('FFQQDD')):
            receipts = FightReceipts()
            receipts.expect(1)
            receipts.observe(1, 10001, {'taskchain': 'Fight'}, {})
            for token in order:
                what, detail = events[token]
                receipts.observe(1, 20003, {'taskchain': 'Fight', 'what': what}, detail)
            receipts.observe(1, 10002, {'taskchain': 'Fight'}, {})
            if receipts.confirmed:
                admitted.add(''.join(order))
        self.assertEqual(admitted, {'FQDFQD', 'FQDFDQ', 'FDQFQD', 'FDQFDQ'})

    def replay(self, *receipts, expected=None, terminal=10002, follow_up=False):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'ledger.json'
            bus = EventBus()
            ledger = ExecutionLedger(path, bus)
            profile = make_profile()
            ledger.begin(profile)

            def chain(key, kind, events, end=10002):
                ledger.bind(key, Row(task_id=f'{kind}-{key}', type=kind, params={}))
                ledger.dispatch_batch()

                def emit(code, **extra):
                    bus.publish(Row(type='maa.callback', detail={
                        'message': code, 'details': dict(taskid=key, taskchain=kind, **extra)}))

                emit(10001)
                for what, details in events:
                    emit(20003, what=what, details=details)
                emit(end)
                ledger.check()

            chain(1, 'Depot', [('DepotInfo', {'done': True, 'data': {ITEM: 10}})])
            self.assertEqual(ledger.dispatched_stock(ITEM).count, 10)
            chain(2, 'Fight', receipts, terminal)
            if follow_up:
                chain(3, 'Fight', [ROUND, DROP])
            reopened = ExecutionLedger(path, EventBus())
            reading = reopened.stock_reading(profile, ITEM)
            self.assertEqual(reading.count if reading else None, expected)
            self.assertEqual(ledger.dispatched_stock(ITEM), reading)
            self.assertEqual(ledger.earlier_fights_confirmed, expected is not None)
            if expected is None:
                self.assertTrue(ledger.snapshot(profile)['inventory']['uncertain_drops'])
            reports = reopened.snapshot(profile)['reports']
            self.assertEqual(reports, ledger.snapshot(profile)['reports'])
            if follow_up:
                chain(4, 'Depot', [('DepotInfo', {'done': True, 'data': {ITEM: 23}})])
                self.assertTrue(ledger.earlier_fights_confirmed)
                after = ExecutionLedger(path, EventBus())
                self.assertEqual(after.stock_reading(profile, ITEM).count, 23)
                self.assertEqual(after.snapshot(profile)['reports'], reports)
            return reports

    def test_duplicate_then_missing_cannot_cancel(self):
        rows = self.replay(ROUND, ('UseMedicine', {'count': 1}), DROP, DROP, ROUND)
        self.assertTrue(rows[0]['uncertain_rounds'])
        self.assertEqual((rows[0]['medicine'], rows[0]['drops'][ITEM]['quantity']), (1, 4))

    def test_missing_then_duplicate_or_unframed(self):
        for events in [(ROUND, ROUND, DROP, DROP), (DROP, ROUND), (ROUND, DROP, ROUND)]:
            self.assertTrue(self.replay(*events)[0]['uncertain_rounds'])

    def test_queue_must_pair_in_same_round_and_stage(self):
        self.replay(ROUND, DROP, QUEUE, QUEUE, ROUND, DROP)
        self.replay(ROUND, DROP, ROUND, QUEUE, DROP, QUEUE)
        self.replay(ROUND, OTHER, DROP)
        self.replay(ROUND, DROP, ('StageQueueMissionCompleted', {}))
        self.replay(ROUND, QUEUE, ('StageDrops', dict(DROP[1], stage={})))
        self.replay(DROP, DROP, QUEUE, QUEUE)
        self.replay(QUEUE, DROP, DROP, OTHER)

    def test_compatible_settlements(self):
        for events in [(DROP, DROP), (ROUND, DROP, ROUND, DROP), (ROUND, QUEUE, DROP, ROUND, DROP, QUEUE),
                       (DROP, QUEUE, QUEUE, DROP)]:
            row, = self.replay(*events, expected=14)
            self.assertFalse(row.get('uncertain_rounds'))
            self.assertEqual((row['battles'], row['rounds']), (2, 2))
            self.assertEqual(row['drop_rounds'], 2)
        row, = self.replay(SERIES, ('StageDrops', dict(DROP[1], cur_times=6)), expected=12)
        self.assertEqual((row['battles'], row['rounds'], row['sanity']), (6, 1, 36))
        self.assertEqual(row['drop_rounds'], 1)
        self.assertFalse(row.get('uncertain_rounds'))

    def test_empty_list_is_distinct_from_missing_or_malformed_drop_details(self):
        for extra, count in [({}, 0), ({'drops': []}, 1), ({'drops': [], 'stats': DROP[1]['stats']}, 0),
                             ({'drops': [], 'stats': []}, 1), ({'drops': [{'itemId': ITEM}]}, 0),
                             ({'drops': [{'quantity': 2}]}, 0)]:
            details = {'stage': DROP[1]['stage'], **extra}
            row, = self.replay(ROUND, QUEUE, ('StageDrops', details))
            self.assertEqual((row['rounds'], row['drop_rounds']), (1, count))

    def test_only_segments_of_the_mismatched_chain_are_marked(self):
        first, second, next_task = self.replay(ROUND, OTHER, DROP, follow_up=True)
        self.assertEqual([row['stage'] for row in (first, second, next_task)], ['XX-100', 'XX-10', 'XX-10'])
        self.assertTrue(first['uncertain_rounds'] and second['uncertain_rounds'])
        self.assertFalse(next_task.get('uncertain_rounds'))

    def test_missing_increment_or_stopped_chain_does_not_imply_duplicate_rounds(self):
        for drop, end in [(('StageDrops', dict(DROP[1], stats=[])), 10002), (DROP, 10004)]:
            row, = self.replay(ROUND, drop, terminal=end)
            self.assertFalse(row.get('uncertain_rounds'))
            self.assertEqual(row['drops'][ITEM]['quantity'], 2)
