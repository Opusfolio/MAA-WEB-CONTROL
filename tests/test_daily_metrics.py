"""Synthetic, in-memory receipts only. No runner, adapter or data directory."""
import json
import unittest
from copy import deepcopy

from app.daily_metrics import daily_metrics


DAY, OTHER = '2024-02-29', '2024-03-01'
START, END = '2024-03-01T00:00:00.250000+00:00', '2024-03-01T00:00:03+00:00'


def step(kind, order=1, status='completed', reason='', attempt=1):
    return dict(kind=kind, order=order, status=status, reason=reason, attempt=attempt,
                started_at=START, ended_at=END)


def run(i, status='completed', *, source='queue', **changes):
    schedule = dict(slot=1, time='08:00', mode='follow', once=False, force=False) if source == 'scheduled' else None
    row = dict(id=f'{i:032x}', identity='f' * 64, source=source, schedule=schedule, simulated=False,
               day=DAY, status=status, started_at=START, ended_at=END, reason='', post_action='none',
               omitted=0, steps=[step('Fight')])
    return {**row, **changes}


def fight(i, **changes):
    row = dict(id=f'{i + 100:032x}', run_id=f'{i:032x}', day=DAY, started_at=START,
               stage='private-stage', battles=3, rounds=1, status='completed', sanity=18, sanity_known=True,
               medicine=0, expiring_medicine=0, stone=0, drops={'30012': dict(name='固源岩', quantity=2)})
    return {**row, **changes}


class DailyMetricsTest(unittest.TestCase):
    def test_independent_sources_unavailable_vs_empty(self):
        self.assertEqual(daily_metrics(DAY, None, None), dict(runs=None, fight=None, recruit=None, infrast=None))
        ledger = daily_metrics(DAY, None, {'reports': [fight(1)]})
        self.assertEqual(ledger['fight']['battles'], 3)
        for key in ('runs', 'infrast', 'recruit'):
            self.assertIsNone(ledger[key])
        history = daily_metrics(DAY, [run(1)], None)
        self.assertEqual(history['runs']['total'], 1)
        self.assertIsNone(history['fight'])
        self.assertIsNone(history['recruit'])
        empty = daily_metrics(DAY, [], {})
        self.assertEqual(empty['recruit'], {'confirm': 0, 'truncated': False})
        self.assertEqual(empty['infrast'], {'completed': 0})
        self.assertEqual(empty['runs']['duration_samples'], 0)
        self.assertIsNone(empty['runs']['duration_seconds'])
        self.assertEqual(empty['fight']['sessions'], 0)
        for key in ('sanity', 'medicine', 'expiring_medicine', 'stone'):
            self.assertIsNone(empty['fight'][key])

    def test_start_day_all_sources_outcomes_and_valid_timed_samples_only(self):
        base = step('Infrast')
        runs = [run(1, steps=[base, step('Infrast', 2)]),
                run(2, 'partial', source='single', steps=[base, step('Infrast', 2, 'failed')]),
                run(3, 'failed', source='tool', ended_at='2024-03-01T00:00:00.249999+00:00'),
                run(4, 'stopped', source='copilot', ended_at=START),
                run(5, 'interrupted', source='remote', ended_at=None),
                run(6, 'running', source='scheduled', steps=[base, step('Infrast', 2, 'running')], ended_at=None),
                run(7, 'review', steps=[step('Infrast', status='unconfirmed')]),
                run(8, 'unconfirmed', source='manual'), run(9, 'skipped', steps=[]),
                run(10, 'unconfirmed', simulated=True, steps=[base]), run(11, day=OTHER, steps=[base])]
        result = daily_metrics(DAY, runs, {})
        counts = result['runs']
        self.assertEqual(counts['total'], 9)
        for row in runs[:9]:
            self.assertEqual(counts[row['status']], 1)
        self.assertEqual((counts['duration_samples'], counts['duration_seconds']), (3, 5.5))
        self.assertEqual(result['infrast'], {'completed': 4})

    def test_login_expiry_is_per_scheduled_run_not_inferred_from_retry(self):
        wake = step('StartUp')
        lost = step('Recruit', 2, 'unconfirmed', 'login_expired')
        retry = [step('StartUp', attempt=2), step('Recruit', 2, attempt=2)]
        recovered = [wake, {**lost, 'status': 'recovered'}, *retry]
        runs = [run(1, 'partial', source='scheduled', steps=recovered),
                run(2, 'failed', source='scheduled', steps=[*recovered, step('Award', 3, 'failed', 'login_expired')]),
                run(3, 'review', source='scheduled', steps=[wake, lost, *retry]),
                run(4, 'running', source='scheduled', steps=[wake, lost], ended_at=None),
                run(5, 'unconfirmed', source='scheduled', steps=recovered, omitted=1),
                run(6, 'failed', source='single', steps=[lost]),
                run(7, 'failed', source='scheduled', day=OTHER, steps=[lost]),
                run(8, 'unconfirmed', source='scheduled', simulated=True, steps=[lost])]
        counts = daily_metrics(DAY, runs, None)['runs']
        self.assertEqual((counts['login_expired'], counts['login_recovered']), (5, 1))

    def test_settlement_day_and_last_segment_not_run_day_or_run_id(self):
        runs = [run(1, day=OTHER), run(2), run(3, 'unconfirmed', simulated=True, day=OTHER)]
        old = fight(1, status='continued')
        current = {**old, 'rounds': 2, 'battles': 5, 'sanity': 30, 'status': 'failed'}
        reports = [old, current, fight(2, day=OTHER), fight(3), fight(4, simulated=True),
                   fight(5, status='running'),  # The corresponding run has rolled out of history.
                   fight(6), fight(6, day=OTHER),  # Deduplicate before filtering.
                   fight(7, run_id=old['run_id'], uncertain_rounds=True)]
        result = daily_metrics(DAY, runs, {'reports': reports})
        self.assertEqual(result['runs']['total'], 1)
        data = result['fight']
        self.assertEqual((data['sessions'], data['rounds'], data['battles'], data['sanity']), (3, 4, 11, 66))
        self.assertTrue(data['uncertain_rounds'])
        self.assertEqual(data['drops'], [dict(id='30012', name='固源岩', quantity=6)])

    def test_legacy_unknown_costs_consumable_only_and_invalid_receipts(self):
        legacy = dict(day=DAY, rounds=1, battles=1, sanity=0, medicine=0, expiring_medicine=True)
        spent = fight(2, run_id=None, battles=0, rounds=0, drops={}, sanity=0, medicine=2, status='stopped')
        invalid = [None, {}, fight(3, rounds=True), fight(4, battles=-1), fight(5, rounds='3'),
                   fight(6, battles=0, rounds=0), fight(7, day='2024-02-30'), fight(8, run_id=[])]
        data = daily_metrics(DAY, [], {'reports': [legacy, spent, *invalid]})['fight']
        self.assertEqual((data['sessions'], data['battles'], data['medicine']), (2, 1, 2))
        self.assertEqual(data['unknown'], ['sanity', 'expiring_medicine', 'stone'])
        for key in data['unknown']:
            self.assertIsNone(data[key])
        reports = [legacy, fight(9, sanity_known=False, sanity=6, medicine='1', stone=1), fight(10)]
        data = daily_metrics(DAY, [], {'reports': reports})['fight']
        self.assertEqual((data['sanity'], data['stone'], data['medicine']), (24, 1, None))
        self.assertEqual(data['unknown'], ['sanity', 'medicine', 'expiring_medicine', 'stone'])
        self.assertFalse(data['uncertain_rounds'])

    def test_recruit_is_a_signal_joined_to_real_start_day_only(self):
        rows = [run(1, 'failed'), run(2, day=OTHER), run(3, 'unconfirmed', simulated=True)]
        receipt = dict(id='c' * 32, run_id=rows[0]['id'], status='failed', started_at=START, ended_at=END,
                       events=[{'kind': k} for k in ('confirm', 'detected', 'confirm', 'result')], truncated=False)
        others = [dict(receipt, id=f'{i:032x}', run_id=key, truncated=True)
                  for i, key in enumerate((rows[1]['id'], rows[2]['id'], 'd' * 32, None))]
        receipts = [receipt, receipt, *others]
        self.assertEqual(daily_metrics(DAY, rows, {'recruit_receipts': receipts})['recruit'],
                         {'confirm': 2, 'truncated': False})
        receipts.append(dict(receipt, id='e' * 32, status='stopped', truncated=True, events=[{'kind': 'confirm'}]))
        self.assertEqual(daily_metrics(DAY, rows, {'recruit_receipts': receipts})['recruit'],
                         {'confirm': 3, 'truncated': True})

    def test_top_drops_aggregate_first_bound_sanitize_and_never_touch_input(self):
        drops = {f'M{i}': dict(name='材料', quantity=i + 1) for i in range(11)}
        drops.update({'bad/path': dict(name='private', quantity=90), 'bad': dict(quantity=True),
                      'nan': dict(quantity=1.5), 'huge': dict(quantity=2 ** 63), 'broken': None,
                      run(1)['id']: dict(name='private', quantity=40), 'C': dict(name=run(1)['id'], quantity=11),
                      'A': dict(name='<private>', quantity=12, raw='private'), 'B': dict(name='源岩', quantity=12)})
        runs = [run(1)]
        record = dict(reports=[fight(1, drops=drops, stats=[dict(quantity=999)]),
                               fight(2, drops={'M0': dict(name='材料', quantity=20)})],
                      inventory={'items': {'private': 99}}, progress={'private': {}},
                      recruit_receipts=[dict(id='c' * 32, run_id=runs[0]['id'], events=[{'kind': 'private'}])])
        before = deepcopy((runs, record))
        result = daily_metrics(DAY, runs, record)
        self.assertEqual((runs, record), before)
        self.assertNotRegex(json.dumps(result), 'private|999|2024|0{31}1|f{64}')
        top = result['fight']['drops']
        self.assertTrue(result['fight']['drops_truncated'])
        self.assertEqual(len(top), 8)
        self.assertEqual(top[:3], [dict(id='M0', name='材料', quantity=21), dict(id='A', name='A', quantity=12),
                                  dict(id='B', name='源岩', quantity=12)])
        top[0]['quantity'] = 0
        self.assertEqual((runs, record), before)
