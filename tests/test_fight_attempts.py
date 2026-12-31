"""Synthetic reproduction of a 10→2 auto batch and three low-sanity exits."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from app.events import EventBus
from app.execution_ledger import ExecutionLedger
from app.fight_attempts import FightAttempts
from app.fight_targets import FightReceipts
from test_fight_targets import Row, profile


def extra(what, **data):
    return 20003, dict(what=what, details=data)


def process(name, msg=20001):
    return msg, dict(subtask='ProcessTask', details={'task': 'Fight@' + name})


def reading(current):
    return extra('SanityBeforeStage', current_sanity=current, max_sanity=210, report_time='private')


def batch(series, completed=0):
    return extra('FightTimes', series=series, sanity_cost=series * 6, times_finished=completed)


def drops(**changes):
    items = [('30012', 3), ('2001', 2), ('4001', 144)]
    return extra('StageDrops', **{**dict(stage={'stageCode': '1-7'}, cur_times=2, stars=3,
                 drops=[dict(itemId=k, quantity=n) for k, n in items],
                 stats=[dict(itemId=k, quantity=999, addQuantity=n) for k, n in items]), **changes})


OPEN = [process('StartButton1'), process('StartButton1', 20002), process('UseMedicine'), process('UseMedicine', 20002)]
CLOSE = process('CloseStonePage')
FINAL = process('CloseStonePageExceeded')
INTENT = [reading(15), batch(10)]
RETRY = [*INTENT, *OPEN, CLOSE, reading(15), batch(2)]
COMBAT = [process(n) for n in ('StartButton1', 'StartButton2', 'StartButton2TryAgain', 'StartButton2WaitTime', 'EndOfAction')]
LOW = [reading(3), batch(1, 2), *OPEN]
EXCEEDED = (20003, dict(what='ExceededLimit', subtask='ProcessTask',
                       details=dict(task='Fight@CloseStonePage', max_times=2, exec_times=2)))
TAIL = [*LOW, CLOSE, *LOW, CLOSE, *LOW, EXCEEDED, FINAL, process('Stop')]
REPLAY = [*RETRY, *COMBAT, drops(), *TAIL]


def pair(name):
    return [process(name), process(name, 20002)]


SELECTOR = [process('FightSeries-Open'), *pair('FightSeries-Opened'), process('FightSeries-Open', 20002),
            process('Stop'), *pair('FightSeries-CloseList'), *pair('FightSeries-NotClosed'),
            *pair('FightSeries-Close'), *pair('FightSeries-CloseList'), *pair('FightSeries-Closed'), process('Stop')]


def plugin(name, event):
    msg, payload = event if isinstance(event, tuple) else (event, {'details': {}})
    return msg, dict(payload, subtask=name + 'Task')


def single():
    def intent(current, series, done, selector=()):
        return [plugin('FightTimes', e) for e in (20001, reading(current))] + list(selector) + [
            plugin('FightTimes', e) for e in (batch(series, done), 20002)]

    drop = drops()
    del drop[1]['details']['cur_times']
    low = [*intent(2, 1, 1), *OPEN]
    return [*intent(8, 10, 0, SELECTOR), *OPEN, CLOSE, *intent(8, 1, 0, SELECTOR),
            *pair('StartButton1'), *pair('StartButton2'), *pair('StartButton2TryAgain'),
            *pair('StartButton2WaitTime'), *pair('Animation'), process('EndOfAction'),
            *(plugin('StageDrops', e) for e in (20001, drop, 20002)), process('EndOfAction', 20002),
            *pair('Navigation'), *low, CLOSE, *low, CLOSE, *low, EXCEEDED, FINAL, process('Stop')]


def confirmed(events, end=10002, **params):
    receipts = FightReceipts()
    receipts.expect(1, {'series': 0, **params})
    for msg, payload in [(10001, {}), *events, (end, {})]:
        outer = dict(taskchain='Fight', **payload)
        receipts.observe(outer.get('taskid', 1), msg, outer, outer.get('details', {}))
    return receipts.confirmed


class AttemptTests(unittest.TestCase):
    def run_ledger(self, events, end=10002):
        path = Path(self.enterContext(TemporaryDirectory())) / 'trial.json'
        bus, target = EventBus(), profile()
        ledger = ExecutionLedger(path, bus)
        ledger.begin(target)
        for key, kind, signals in [(1, 'Depot', [extra('DepotInfo', done=True, data={'30012': 31})]), (2, 'Fight', events)]:
            ledger.bind(key, Row(type=kind, task_id=kind, params={'stage': '1-7', 'series': 0}))
            ledger.dispatch_batch()
            for msg, outer in [(10001, {}), *signals, (10002 if key == 1 else end, {})]:
                bus.publish(Row(type='maa.callback', detail=dict(message=msg, details={
                    'taskchain': kind, 'taskid': key, **outer})))
            ledger.check()
        ledger.end()
        reopened = ExecutionLedger(path, EventBus())
        reading = reopened.stock_reading(target, '30012')
        self.assertEqual(ledger.earlier_fights_confirmed, reading is not None)
        return reopened.snapshot(target).get('reports', []), reading.count if reading else None

    def test_selector_single_waits_for_independent_count_and_normal_completion(self):
        events = single()
        params = {'series': 0, 'stage': '1-7'}
        attempts, receipts = FightAttempts(params), FightReceipts()
        receipts.expect(1, params)
        for msg, payload in [(10001, {}), *events, (10002, {})]:
            outer = dict(payload, taskchain='Fight')
            detail = outer.get('details', {})
            attempts.observe(msg, outer, detail)
            self.assertFalse(receipts.observe(1, msg, outer, detail))
            self.assertEqual(receipts.confirmed, msg == 10002)
        self.assertEqual(attempts.data, {'first': 8, 'last': 2, 'from': 10, 'to': 1, 'short': 3, 'exhausted': True})
        (row,), stock = self.run_ledger(events)
        self.assertFalse(row.get('uncertain_rounds'))
        self.assertEqual((row['rounds'], row['battles'], row['sanity'], row['stars'], stock), (1, 1, 6, 3, 34))

    def test_only_complete_ordered_selector_preserves_the_reading(self):
        for pos in (1, len(RETRY) - 1):
            def replay(selector):
                return confirmed([*RETRY[:pos], *selector, *RETRY[pos:], drops()])
            self.assertTrue(replay(SELECTOR))
            for i, event in enumerate(SELECTOR):
                for replacement in ([], [event, event], [process('FightSeries-Other')],
                                    [(event[0], dict(event[1], subtask='Other'))]):
                    with self.subTest(pos=pos, index=i, replacement=replacement):
                        self.assertFalse(replay([*SELECTOR[:i], *replacement, *SELECTOR[i+1:]]))

    def test_missing_single_count_needs_unique_ordered_battle_and_exhaustion(self):
        events = single()
        start = events.index(process('StartButton2'))
        nxt = events.index(plugin('FightTimes', batch(1, 1)))
        for i in [*range(start - 2, nxt + 1), events.index(EXCEEDED), events.index(FINAL)]:
            for change in ([], [events[i], events[i]]):
                with self.subTest(i=i, change=change):
                    self.assertFalse(confirmed([*events[:i], *change, *events[i+1:]]))
        self.assertFalse(confirmed(events, stage='different'))
        self.assertFalse(confirmed([*pair('StartButton2'), *events]))
        self.assertFalse(confirmed([*events[:start], *pair('EndOfAction'), *events[start:]]))
        animation = events.index(process('Animation'))
        self.assertFalse(confirmed([*events[:animation], *pair('OfflineConfirm'), *events[animation:]]))
        self.assertFalse(confirmed([*events[:animation], *pair('OfflineConfirmAfterBattle'), *events[animation:]]))
        for count in (True, 2):
            altered = single()
            altered[animation + 1][1]['details']['exec_times'] = count
            self.assertFalse(confirmed(altered))
        for pos in (events.index(SELECTOR[0]), start, events.index(process('EndOfAction'))):
            altered = single()
            # Copy before changing: selector entries are shared fixtures.
            msg, payload = altered[pos]
            altered[pos] = msg, dict(payload, details=dict(payload['details'], exec_times=2))
            self.assertFalse(confirmed(altered))
        for bad in (batch(1, 0), batch(1, 2), batch(2, 1), batch(1, True),
                    extra('FightTimes', series=1, sanity_cost=5, times_finished=1)):
            self.assertFalse(confirmed([*events[:nxt], plugin('FightTimes', bad), *events[nxt+1:]]))
        for end in (10000, 10004):
            self.assertFalse(confirmed(events, end))
        for key in ('medicine', 'stone', 'medicine_expire_days', 'expiring_medicine', 'series'):
            self.assertFalse(confirmed(events, **{key: 1}))
        for injected in (process('StoneConfirm'), extra('UseMedicine', count=1), process('Stop')):
            self.assertFalse(confirmed([*events[:start], injected, *events[start:]]))
        for changes in ({'cur_times': None}, {'cur_times': True}, {'cur_times': 2}, {'stars': 2}, {'stats': []}):
            altered = single()
            next(p['details'] for _, p in altered if p.get('what') == 'StageDrops').update(changes)
            self.assertFalse(confirmed(altered))
        for incomplete in (events[:nxt], events[:nxt-2], [*events[:nxt-1], plugin('FightTimes', reading(1)), *events[nxt:]]):
            (row,), stock = self.run_ledger(incomplete)
            self.assertTrue(row['uncertain_rounds'])
            self.assertIsNone(stock)

    def test_settled_only_once_and_scanned_stock_advances_once(self):
        for signals in (REPLAY, [*RETRY, drops()], [batch(2), drops(), *TAIL]):
            (row,), stock = self.run_ledger(signals)
            self.assertFalse(row.get('uncertain_rounds'))
            self.assertEqual((row['stage'], row['rounds'], row['battles'], row['stars']), ('1-7', 1, 2, 3))
            self.assertTrue(row['sanity_known'])
            self.assertEqual((row['sanity'], row['medicine'], row['expiring_medicine'], row['stone']), (12, 0, 0, 0))
            self.assertEqual([d['quantity'] for d in row['drops'].values()], [3, 2, 144])
            self.assertEqual(stock, 34)

    def test_no_phantom_settlement_or_unlock_without_a_drop(self):
        self.assertEqual(self.run_ledger([reading(3), batch(1), *OPEN, FINAL]), ([], None))
        for end in (10004, 10000):
            self.assertFalse(confirmed(REPLAY, end))
        self.assertFalse(confirmed([*RETRY, drops(stats=[]), *TAIL]))

    def test_explicit_limits_must_match_config_and_actual_count(self):
        for value in (True, '2', None, 0, 1, 2, 3):
            events = [batch(2), drops(), extra('FightTimes', finished=True, times_finished=value)]
            self.assertEqual(confirmed(events, times=2), value == 2)
            self.assertFalse(confirmed(events, times=3))
            self.assertFalse(confirmed([*events[:-1], batch(1), events[-1]], times=2))

    def test_native_plugin_envelopes_and_unprefixed_tasks(self):
        def wrapper(name, msg):
            return msg, {'subtask':name, 'details':{}}
        events = []
        for msg, payload in REPLAY:
            task = payload['details'].get('task', '').removeprefix('Fight@')
            if task:
                payload = dict(payload, details={**payload['details'], 'task':task})
            if payload.get('what') == 'SanityBeforeStage':
                events.append(wrapper('FightTimesTask', 20001))
            if task == 'UseMedicine' and msg == 20001:
                events.extend(wrapper('MedicineCounterTask', m) for m in (20001, 20002))
            events.append((msg, payload))
            if payload.get('what') == 'FightTimes':
                events.append(wrapper('FightTimesTask', 20002))
            if msg == 20001 and task in ('CloseStonePage', 'CloseStonePageExceeded', 'Stop'):
                events.append((20002, payload))
        self.assertTrue(confirmed(events))

    def test_missing_counters_intervening_events_and_delayed_charges_fail_closed(self):
        no_count = [reading(15), extra('FightTimes', series=10, sanity_cost=60), *OPEN, CLOSE,
                    reading(15), extra('FightTimes', series=2, sanity_cost=12), drops()]
        self.assertFalse(confirmed(no_count))
        for evidence in [(20001, {'subtask':'UnexpectedTask'}), (20002, {'subtask':'ProcessTask'}),
                         (20002, {'subtask':'UnexpectedTask'}), process('Stop', 20002)]:
            for pos in (1, 4, 7, 8):
                with self.subTest(evidence=evidence, pos=pos):
                    self.assertFalse(confirmed([*RETRY[:pos], evidence, *RETRY[pos:], drops()]))
        for charge in [extra('UseMedicine', count=1), process('StoneConfirm'), process('ExpiringMedicineConfirm')]:
            for events in ([*RETRY, charge, drops()], [*RETRY, drops(), charge]):
                self.assertFalse(confirmed(events))
        (row,), stock = self.run_ledger([*RETRY, drops(), extra('UseMedicine', count=1, is_expiring=True)])
        self.assertEqual((row['expiring_medicine'], stock, row['uncertain_rounds']), (1, None, True))
        self.assertFalse(confirmed([*INTENT, *OPEN, CLOSE, (20001, {'subtask':'StageDropsTask'}), drops()]))

    def test_false_positives_do_not_suppress_unresolved_boundaries(self):
        for signal in [process('StartButton2'), process('StartButton2', 20002), process('EndOfAction'),
                       process('StoneConfirm'), process('MedicineConfirm'), process('Unknown'),
                       extra('UseMedicine', count=1), (20000, {'subtask': 'ProcessTask'}),
                       extra('StageQueueMissionCompleted', stage_code='1-7')]:
            for position in (2, 4, 6, 7, 8):
                with self.subTest(signal=signal, position=position):
                    self.assertFalse(confirmed([*RETRY[:position], signal, *RETRY[position:], drops()]))
        for change in [{'series': 2}, {'medicine': 1}, {'stone': 1}, {'medicine_expire_days': 2},
                       {'expiring_medicine': True}, {'stage': 'SSReopen-XX'}]:
            self.assertFalse(confirmed(REPLAY, **change))

    def test_matching_reading_batch_order_and_chain_required(self):
        fake_close = (20001, dict(subtask='ProcessTask', details={'task': 'Other@CloseStonePage'}))
        for index, substitutes in [(0, [reading(True), reading(-1), reading(60), reading('15'), reading(16)]),
                (1, [batch(11), batch(True), batch(10, 1), extra('FightTimes', series=10, sanity_cost=59)]),
                (2, [process('UseMedicine')]), (4, [process('StartButton1')]),
                (6, [fake_close, (20001, dict(CLOSE[1], taskid=2)), FINAL]),
                (7, [reading(14), extra('SanityBeforeStage', current_sanity=15, max_sanity=False)]),
                (8, [batch(3), batch(2, 1), extra('FightTimes', series=2, sanity_cost=16)])]:
            for signal in substitutes:
                with self.subTest(signal=signal, index=index):
                    self.assertFalse(confirmed([*RETRY[:index], signal, *RETRY[index + 1:], drops()]))
        for pos in [0, 2, 4, 6, 7]:
            self.assertFalse(confirmed([*RETRY[:pos], *RETRY[pos+1:], drops()]))

    def test_prior_failure_late_drops_missing_tail_and_real_charge_stay_uncertain(self):
        for events in ([batch(1), *REPLAY], [*INTENT, *OPEN, CLOSE, drops()], [*RETRY, drops(cur_times=10)], [*RETRY, drops(), drops()],
                       [*RETRY, drops(), *LOW, CLOSE], [*RETRY, drops(), *LOW, FINAL, process('StartButton2')]):
            (row,), stock = self.run_ledger(events)
            self.assertTrue(row['uncertain_rounds'])
            self.assertIsNone(stock)
        (row,), stock = self.run_ledger([*INTENT, *OPEN, extra('UseMedicine', count=1), CLOSE, reading(15), batch(2), drops()])
        self.assertEqual((stock, row['medicine'], row['uncertain_rounds']), (None, 1, True))

    def test_unknown_replacement_does_not_inherit_rejected_cost(self):
        (row,), stock = self.run_ledger([*RETRY[:-1], extra('FightTimes'), drops()])
        self.assertEqual((row['sanity'], row['sanity_known'], row['uncertain_rounds'], stock), (0, False, True, None))
