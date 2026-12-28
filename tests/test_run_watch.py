"""Synthetic, in-memory report projections and a caller-controlled UTC clock."""
import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone

from app.run_summary import summarize_run
from app.run_watch import RunWatch


NOW = datetime(2026, 12, 28, tzinfo=timezone.utc)


def live(kind='CloseDown'):
    # A running step may predate the first server observation by hours.
    stamp = (NOW - timedelta(hours=2)).isoformat()
    step = dict(kind=kind, order=1, attempt=1, status='running', started_at=stamp, ended_at=None, reason='')
    return dict(id='f' * 32, status='running', simulated=False, started_at=stamp, ended_at=None,
                omitted=0, reason='', steps=[step])


def past(index, seconds):
    row = live()
    begin = NOW - timedelta(days=index + 1)
    end = begin + timedelta(seconds=seconds)
    row.update(id=f'{index:032x}', status='completed', started_at=(begin - timedelta(minutes=1)).isoformat(),
               ended_at=(end + timedelta(minutes=1)).isoformat())
    row['steps'][0].update(status='completed', started_at=begin.isoformat(), ended_at=end.isoformat())
    return row


class RunWatchTest(unittest.TestCase):
    def setUp(self):
        self.watch = RunWatch()
        self.now, self.run, self.history = NOW, live(), []

    def poll(self, seconds=0):
        self.now += timedelta(seconds=seconds)
        return self.watch.observe(self.run, self.history, self.now)

    def advance(self, seconds):
        # Every intermediate poll must remain silent, not just the last.
        while seconds > 60:
            self.assertIsNone(self.poll(60))
            seconds -= 60
        return self.poll(seconds)

    def test_first_observation_restart_exact_floor_and_closed_output(self):
        self.run.update(log='private', account='private')
        self.run['steps'][0]['details'] = 'private'
        before = deepcopy(self.run)
        self.assertIsNone(self.poll())
        self.assertIsNone(self.advance(299.999))
        expected = dict(run_id='f' * 32, order=1, attempt=1, kind='CloseDown', quiet_seconds=300,
                        threshold_seconds=300, samples=0, p90_seconds=None)
        self.assertEqual(self.poll(0.001), expected)
        self.assertEqual(self.run, before)
        self.poll()['kind'] = 'private'
        self.run['log'] = 'unrelated text'
        self.assertEqual(self.poll(15.8), {**expected, 'quiet_seconds': 315})
        self.assertIsNone(RunWatch().observe(self.run, [], self.now))

    def test_gaps_clock_rollback_and_naive_time_forget_previous_hint(self):
        self.assertIsNone(self.poll())
        for delta in (-1, 120.001):
            self.assertIsNotNone(self.advance(300))
            self.assertIsNone(self.poll(delta))
        self.assertIsNotNone(self.advance(300))
        self.assertIsNone(self.watch.observe(self.run, [], self.now.replace(tzinfo=None)))
        self.assertIsNone(self.poll())
        self.assertIsNone(self.advance(180))
        self.assertEqual(self.poll(120)['quiet_seconds'], 300)
        self.assertIsNone(self.watch.observe(None, [], self.now))
        self.assertIsNone(self.poll())

    def test_identity_run_step_and_attempt_cannot_borrow_quiet_time(self):
        self.assertIsNone(self.poll())
        for row, change in [(self.run, {'identity': 'a' * 64}), (self.run, {'identity': 'b' * 64}),
                            (self.run, {'id': '1' * 32}), (self.run['steps'][0], {'order': 2}),
                            (self.run['steps'][0], {'attempt': 2}),
                            (self.run['steps'][0], {'started_at': NOW.isoformat()})]:
            self.assertIsNotNone(self.advance(300))
            row.update(change)
            self.assertIsNone(self.poll(1))
        self.assertEqual(self.advance(300)['attempt'], 2)

    def test_only_one_confirmed_active_real_step_without_missing_evidence(self):
        future = (NOW + timedelta(days=1)).isoformat()
        step = live()['steps'][0]
        bad = [None, {}, {**live(), 'id': 'private'}, {**live(), 'simulated': True}, {**live(), 'simulated': 0},
               {**live(), 'reason': 'missing_receipt'}, {**live(), 'omitted': 1}, {**live(), 'ended_at': future},
               {**live(), 'started_at': future}, {**live(), 'steps': []}, {**live(), 'steps': [step, step]},
               {**live(), 'steps': [dict(step, status='unconfirmed', reason='missing_receipt'), step]}]
        bad += [dict(live(), status=s) for s in ('review', 'interrupted', 'completed', 'stopped', 'unconfirmed')]
        bad += [dict(live(), steps=[dict(step, **changes)]) for changes in (
            {'status': 'queued'}, {'status': 'not_run'}, {'status': 'unconfirmed'}, {'attempt': True},
            {'order': 0}, {'kind': []}, {'reason': 'missing_receipt'}, {'started_at': None},
            {'started_at': future}, {'started_at': 'invalid'}, {'ended_at': NOW.isoformat()})]
        for row in bad:
            with self.subTest(row=row):
                self.assertIsNone(self.poll())
                self.assertIsNotNone(self.advance(300))
                self.assertIsNone(self.watch.observe(row, [], self.now))
                self.assertIsNone(self.poll())

    def test_unknown_and_open_ended_tasks_have_no_deadline(self):
        for kind in ('Roguelike', 'Reclamation', 'Copilot', 'Custom', 'unknown', 'private', 'Fight'):
            self.run = live(kind)
            self.assertIsNone(self.poll())
            self.assertIsNone(self.advance(7200))

    def test_only_the_running_step_of_a_queue_sets_the_floor(self):
        for kind, floor in [('StartUp', 600), ('Award', 600), ('Mall', 900)]:
            self.run = live(kind)
            waiting = dict(self.run['steps'][0], kind='Roguelike', order=2, status='not_run', started_at=None)
            self.run['steps'].append(waiting)
            self.assertIsNone(self.poll())
            self.assertIsNone(self.advance(floor - 1))
            waiting.update(status='skipped', reason='conditions')
            self.assertIsNone(self.poll(1))
            hint = self.advance(floor)
            self.assertEqual((hint['kind'], hint['threshold_seconds']), (kind, floor))

    def test_p90_counts_clean_prior_steps_once_and_rounds_up(self):
        rows = [past(i, sec) for i, sec in enumerate([30, 31, 33, 34, 35, 40, 45, 70, 180.000001, 999])]
        rows[0]['steps'].append(deepcopy(rows[0]['steps'][0]))
        invalid = [dict(past(20, 999), **fields) for fields in (
            {'status': 'partial'}, {'simulated': True}, {'omitted': 1}, {'reason': 'timeout'},
            {'identity': 'a' * 64}, {'id': self.run['id']}, {'ended_at': NOW.isoformat()})]
        for i, fields in enumerate(({'status': 'recovered'}, {'kind': 'Mall'}, {'attempt': False},
                                    {'reason': 'missing_receipt'}, {'started_at': 'invalid'}, {'ended_at': None},
                                    {'ended_at': NOW.isoformat()}), 30):
            row = past(i, 999)
            row['steps'][0].update(fields)
            invalid.append(row)
        self.history = [self.run, *rows, rows[-1], *invalid, past(40, 0), past(41, -1)]
        before = deepcopy(self.history)
        self.assertIsNone(self.poll())
        self.assertIsNone(self.advance(361))
        hint = self.poll(1)
        self.assertEqual((hint['samples'], hint['p90_seconds'], hint['threshold_seconds']), (10, 181, 362))
        self.assertEqual(self.history, before)

    def test_sparse_or_short_samples_never_lower_the_floor(self):
        self.history = [past(i, 400) for i in range(4)]
        self.assertIsNone(self.poll())
        hint = self.advance(300)
        self.assertEqual((hint['samples'], hint['p90_seconds'], hint['threshold_seconds']), (4, None, 300))
        self.history = [past(i, 12) for i in range(5)]
        hint = self.poll()
        self.assertEqual((hint['samples'], hint['p90_seconds'], hint['threshold_seconds']), (5, 12, 300))

    def test_infrast_room_reentry_and_receipt_changes_restart_the_clock(self):
        self.run = live('Infrast')
        step = self.run['steps'][0]
        room = dict(facility='Dorm', index=0, visits=1, elapsed_ms=None, operators=0, confirms=0, issues=[])
        base = dict(plan_index=None, rooms=[room, dict(room, index=1)], process=[], truncated=False)
        self.assertIsNone(self.poll())
        self.assertIsNone(self.advance(1199))
        step.update(infrast=base, recent_room=1)
        for obj, change in [(step, {'recent_room': 0}), (room, {'visits': 2}), (room, {'swipes': 1}),
                            (room, {'confirms': 1}), (base, {'process': [dict(facility='Dorm', errors=1, recovered=0)]})]:
            self.assertIsNone(self.poll(1))
            self.assertIsNone(self.advance(1199))
            obj.update(change)
        self.assertIsNone(self.poll(1))
        self.assertEqual(self.advance(1200)['quiet_seconds'], 1200)
        base['truncated'] = True
        self.assertIsNone(self.poll(1))
        self.assertIsNone(self.advance(1200))

    def test_fight_needs_this_attempt_and_tracks_numeric_settlements_only(self):
        self.run = live('Fight')
        step = self.run['steps'][0]
        report = dict(run_id=self.run['id'], rounds=1, battles=2, stage='private', drops={})
        receipts = self.run['receipts'] = summarize_run(dict(reports=[report]), report['run_id'])
        self.assertIsNone(self.poll())
        self.assertIsNone(self.advance(3600))  # A segment could be from an earlier step.
        fight = step['fight'] = {'first': 120, 'last': 120, 'from': 0, 'to': 0, 'short': 0, 'exhausted': False}
        for obj, change in [(fight, {'last': 108}), (fight, {'from': 6, 'to': 3}), (step, {'target': 1}),
                            (receipts['fights'][0], {'battles': 4}), (receipts, {'omitted': 1})]:
            self.assertIsNone(self.poll(1))
            self.assertIsNone(self.advance(3599))
            obj.update(change)
        self.assertIsNone(self.poll(1))
        hint = self.advance(3600)
        self.assertNotIn('private', repr(hint))
        self.assertEqual(hint['threshold_seconds'], 3600)
        receipts['fights'][0]['stage'] = 'not a counter'
        self.assertIsNotNone(self.poll(15))
        fight['last'] = True
        self.assertIsNone(self.poll())

    def test_recruit_counters_must_be_linked_and_not_truncated(self):
        self.run = live('Recruit')
        self.run['receipts'] = None
        self.assertIsNone(self.poll())
        self.assertIsNone(self.advance(899))
        pending = dict(events=[{'kind': 'detected'}], truncated=False)
        receipts = self.run['receipts'] = summarize_run({}, self.run['id'], pending)
        self.assertIsNone(self.poll(1))
        self.assertIsNone(self.advance(899))
        receipts['recruit']['confirm'] = 1
        self.assertIsNone(self.poll(1))
        self.assertEqual(self.advance(900)['quiet_seconds'], 900)
        receipts['run_id'] = 'c' * 32
        self.assertIsNone(self.poll(1))
        self.assertIsNone(self.advance(900))
        receipts['run_id'] = self.run['id']
        receipts['recruit']['truncated'] = True
        self.assertIsNone(self.advance(960))
