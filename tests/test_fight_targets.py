"""Exercise the real decision, review, receipt and ledger layers without importing app.main."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from app.events import EventBus
from app.execution_ledger import ExecutionLedger
from app.fight_stages import fight_limit, select_stage
from app.fight_targets import FightReceipts, StockGoal, StockReading, bind_stock_goals, read_stock
from app.manual_queue import ManualQueueError, prepare_manual
from app.manual_review import ManualPlanChanged, ManualReview
from app.queue_preview import queue_preview


NOW = datetime(2026, 12, 21, 20, 0, tzinfo=timezone.utc)
SCANNED = NOW.isoformat()
ITEM = '30011'


class Row(SimpleNamespace):
    def model_copy(self, *, deep):
        assert deep
        return deepcopy(self)

    def model_dump(self, **kwargs):
        return deepcopy(vars(self))


def profile(**params):
    return Row(name='demo', adb=Row(address='local.invalid', client_type='Official'),
               tasks=[Row(id='f', type='Fight', name='作战', enabled=True, params=params)])


def projection(draft, calls, goals=None):
    return queue_preview(draft, calls, state={}, now=NOW, messages=[], source_dir=Path('unused'),
                         post_action=Row(type='none'), stock_goals=goals)


class FightStagesTest(unittest.TestCase):
    def resolve(self, codes, **extra):
        params = dict(stage_plan=codes, **extra)
        labels = {'CurrentStage': '', '龙门币': 'CE-6'}
        msgs = []
        selected = select_stage(params, {'CE-6': False, 'R8-11': True, 'DS-EX-1': False},
                                lambda stage: labels.get(stage, stage), msgs.append)
        return params if selected else None, msgs

    def test_order_alias_fallback_skips_and_hidden_candidates(self):
        plan = ['龙门币', 'DS-EX-1', 'DS-6', 'R8-11', 'CurrentStage']
        result, msg = self.resolve(plan)
        self.assertEqual(result['stage'], 'R8-11')
        self.assertEqual(result['stage_plan'], ['CE-6', 'DS-EX-1', 'DS-6', 'R8-11', ''])
        self.assertIn('改用 R8-11', msg[0])
        self.assertEqual(plan[0], '龙门币')
        self.assertIsNone(self.resolve(plan, use_alternate_stage=False)[0])
        self.assertEqual(self.resolve(plan, use_alternate_stage=False, weekly_schedule=True)[0]['stage'], 'R8-11')
        self.assertIsNone(self.resolve([])[0])
        for code in ('', 'OF-1', 'OF-F3', 'S2-12', '15-3-HARD', 'Annihilation'):
            self.assertEqual(self.resolve(['DS-6', code, '1-7'])[0]['stage'], code)
        self.assertEqual(self.resolve(['SSReopen-lz'])[0]['stage'], 'SSReopen-LZ')
        self.assertEqual(self.resolve(['1-7', None], use_alternate_stage=False)[0]['stage_plan'], ['1-7'])

    def test_malformed_or_nonselected_bad_candidate_never_means_current(self):
        for bad in [None, '1-7', 33, {}, [True], [None], ['  '], ['1-7', 'SSReopen-X'], ['1-7;CE-6'],
                    ['；'], ['\n'], [' , '], ['1-7', 'private,stage']]:
            with self.subTest(bad=bad), self.assertRaises(ValueError) as error:
                self.resolve(bad)
            self.assertNotIn('private', str(error.exception))

    def test_old_count_limits_and_invalid_values_never_turn_into_unlimited(self):
        self.assertIsNone(fight_limit({}, 99999))
        self.assertEqual(fight_limit({'times': 0}, 99999), 0)
        self.assertEqual(fight_limit({'times': ' 12 '}, 99999), 12)
        self.assertEqual(fight_limit({'times': 4, 'has_times_limited': False}, 99999), 99999)
        for data in [{'times': n} for n in (True, -1, 3.5, '1e2', 2147483648, None)] + [
                     {'has_times_limited': True}, {'has_times_limited': 0, 'times': 22}]:
            with self.assertRaises(ValueError):
                fight_limit(data, 99999)

    def test_preview_shows_effective_order_remainder_and_or_rule(self):
        p = dict(stage='1-7', stage_plan=['CE-6', '1-7', ''], series=3, times=7, drops={ITEM: 11, '30012': 5})
        def inspect(**extra):
            return projection(profile(**p), [Row(task_id='f', type='Fight', params={**p, **extra})])
        result = inspect()
        for text in ['CE-6 → 1-7 → 当前/上次', '第 2 项', '2 整轮，余 1 次', '任一达标']:
            self.assertIn(text, result['rows'][0]['detail'])
        self.assertIn('可能提前停止', str(result['warnings']))
        self.assertIn('可能无法开始', str(inspect(times=1)['warnings']))
        for patch in [dict(series=0), dict(series=-1), dict(times=99999), dict(times=2147483647), dict(stage='SSReopen-AB')]:
            self.assertNotIn('整轮', str(inspect(**patch)))
        self.assertNotIn('不足一轮', str(inspect(times=6)))


class ManualTargetTest(unittest.TestCase):
    def setUp(self):
        self.draft = {'name':'demo', 'adb':{'address':'local.invalid'}, 'tasks':[
            {'id':'f','type':'Fight','params':{'stage':'1-7','times':7,'stone':3,'use_drops':True,
                                                'drop':ITEM,'drop_count':9,'drop_quantity':4}},
            {'id':'other','type':'Award'}]}

    def apply(self, **edits):
        before = deepcopy(self.draft)
        effective, notes = prepare_manual(self.draft, before, 'all', None, [dict(id='f', **edits)])
        self.assertEqual(self.draft, before)
        return effective['tasks'][0]['params'], notes

    def test_replace_and_clear_do_not_revive_legacy_drops(self):
        targets = {ITEM:9,'30012':88}
        p, notes = self.apply(drop_targets=targets, natural=True)
        self.assertEqual(p['drops'], targets)
        self.assertIsNot(targets, p['drops'])
        self.assertIn('替换', str(notes))
        self.assertTrue(p['use_drops'])
        self.assertEqual(p['stone'], 0)
        p, notes = self.apply(drop_targets={})
        self.assertEqual(p['stone'], 3)
        self.assertFalse(p['use_drops'])
        self.assertEqual(p['drops'], {})
        self.assertFalse({'drop','drop_count','drop_quantity'}.intersection(p))
        self.assertIn('清空', str(notes))

    def test_invalid_stock_and_ambiguous_modes_rejected_even_out_of_scope(self):
        for edits in [{'target_stock':{}}, {'target_stock':{ITEM:1,'30012':9}},
                      {'target_stock':{ITEM:1},'drop_targets':{}},
                      {'drop_targets':{str(i + 100000):1 for i in range(101)}}] + [
                      {key: bad} for key in ('target_stock', 'drop_targets') for bad in
                      ([], None, {'private-item':1}, {'３':1}, {'04002':1}, {'4002':1}, {'3213':1}, {ITEM:0},
                       {ITEM:True}, {ITEM:'2'}, {ITEM:1000000}, {ITEM:1.1}, {'__proto__':1})]:
            with self.subTest(edits=edits), self.assertRaises(ManualQueueError) as ctx:
                prepare_manual(self.draft, self.draft, 'single', 'other', [dict(id='f', **edits)])
            self.assertNotIn('private', str(ctx.exception))
        for edits in [{'drop_targets':{}}, {'target_stock':{ITEM:9}}]:
            with self.assertRaises(ManualQueueError):
                prepare_manual(self.draft, self.draft, 'all', None, [dict(id='other', **edits)])

    def test_no_removing_limits_or_reopen_bypass(self):
        old = self.draft['tasks'][0]['params']
        for patch in [dict(has_times_limited=False), dict(times=99999), dict(times=0), dict(times=True),
                      dict(stage_plan=['1-7','SSReopen-XX']), dict(weekly_schedule=True,weekly_plan={'0':['SSReopen-LZ']}),
                      dict(weekly_schedule=True,weekly_plan={'0':'@regular'},stage_plan=['SSReopen-IC']),
                      dict(stage='AN',custom_annihilation=True,annihilation_stage='SSReopen-XY')]:
            self.draft['tasks'][0]['params'] = {**old, **patch}
            for edit in [dict(target_stock={ITEM:50}), dict(drop_targets={}), dict(drop_targets={ITEM:10})]:
                with self.assertRaises(ManualQueueError):
                    self.apply(**edit)
        self.draft['tasks'][0]['params'] = {**old, 'has_times_limited':False}
        self.assertTrue(self.apply(times=8, target_stock={ITEM:50})[0]['has_times_limited'])

    def test_skipped_override_is_not_applied_or_looked_up(self):
        edit = dict(id='f', target_stock={ITEM:7})
        out, _ = prepare_manual(self.draft, self.draft, 'single', 'other', [edit])
        self.assertEqual(out['tasks'][0]['params'], self.draft['tasks'][0]['params'])
        self.assertEqual(bind_stock_goals([], [edit], self.fail), ([], {}))

    def test_preview_binds_reading_gaps_and_no_approval_for_empty(self):
        edit = dict(id='f', target_stock={ITEM:50})
        p, _ = self.apply(target_stock={ITEM:50})
        call = Row(task_id='f', type='Fight', params=p)
        review = ManualReview('tag', {'overrides':[edit]}, [])
        def describe(count, scanned=SCANNED):
            calls, goals = bind_stock_goals([call], [edit], lambda _: StockReading(count, scanned) if count is not None else None)
            preview = projection(profile(**p), calls, goals)
            self.assertEqual(call.params['drops'], {ITEM:1})
            self.assertNotIn('local.invalid', str(preview))
            return review.describe(preview=preview, calls=calls, action=Row(type='none'))
        plan = describe(31)
        self.assertTrue(plan['can_run'])
        self.assertEqual(plan['preview']['rows'][0]['status'], 'conditional')
        self.assertIn('30011 × 19', str(plan))
        self.assertEqual(plan['preview']['budget']['stone'], 3)
        verified = ManualReview('tag', review.request, [], plan['plan_id'])
        verified.verify(describe(31))
        for change in (describe(30), describe(31, '2026-12-22T00:00:00+00:00')):
            with self.assertRaises(ManualPlanChanged):
                verified.verify(change)
        for n in [None, 50, 55]:
            skipped = describe(n)
            self.assertFalse(skipped['can_run'])
            self.assertFalse(skipped['preview']['risks'])
            self.assertEqual(skipped['preview']['budget']['stone'], 0)
            self.assertIn('无可信' if n is None else '已达标', str(skipped))


class StockReceiptTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / 'trial.json'
        self.bus = EventBus()
        self.ledger = ExecutionLedger(self.path, self.bus, now=lambda: NOW)
        self.profile = profile()
        self.ledger.begin(self.profile)

    def send(self, code, core_id, kind='Fight', **extra):
        details = dict(taskid=core_id,taskchain=kind,**extra)
        self.bus.publish(Row(type='maa.callback',detail={'message':code,'details':details}))

    def depot(self, count):
        self.ledger.bind(1, Row(type='Depot', task_id='scan', params={}))
        self.ledger.dispatch_batch()
        self.send(10001,1,'Depot')
        self.send(20003,1,'Depot',what='DepotInfo',details={'done':True,'data':{ITEM:count}})
        self.send(10002,1,'Depot')

    def test_no_lookup_mutation_unknown_not_zero_and_identity_separation(self):
        self.assertIsNone(self.ledger.stock_reading(self.profile, ITEM))
        self.assertFalse(self.path.exists())
        self.depot(0)
        before = self.path.read_bytes()
        self.assertEqual(self.ledger.stock_reading(self.profile, ITEM), StockReading(0, SCANNED))
        self.assertIsNone(self.ledger.stock_reading(self.profile, '30012'))
        for field in ('name', 'address', 'client_type', 'account'):
            other = profile()
            if field == 'name':
                other.name = 'other'
            elif field == 'account':
                other.tasks.insert(0, Row(type='StartUp', params={'account_name':'other'}))
            else:
                setattr(other.adb, field, 'other')
            self.assertIsNone(self.ledger.stock_reading(other, ITEM))
        self.assertEqual(before,self.path.read_bytes())

    def test_malformed_readings_are_not_estimates(self):
        valid = {'trusted':True, 'updated_at':SCANNED, 'items':{ITEM:0}}
        for bad in [dict(trusted=1), dict(trusted=False), dict(items={}), dict(updated_at='yesterday'),
                    dict(updated_at='2026-01-01'), dict(items=1)] + [dict(items={ITEM:v}) for v in
                    (-1, 1.5, True, '31', None, 2147483648)]:
            self.assertIsNone(read_stock({**valid,**bad}, ITEM))

    def test_only_reconciled_increments_after_success_reduce_gap(self):
        self.depot(31)
        goal = StockGoal(ITEM, 50, self.ledger.stock_reading(self.profile, ITEM))
        def dispatch():
            return goal.dispatch(self.ledger.dispatched_stock(ITEM), confirmed=self.ledger.earlier_fights_confirmed)[0]
        self.assertEqual(dispatch(), {ITEM:19})
        for i, n in enumerate((8, 11), 2):
            self.ledger.bind(i, Row(type='Fight',task_id=f'f{i}',params={}))
            self.ledger.dispatch_batch()
            self.assertFalse(dispatch())
            self.send(10001,i)
            self.send(20003,i,what='StageDrops',details={'drops':[{'itemId':ITEM,'quantity':n}],
                'stats':[{'itemId':ITEM,'quantity':999,'addQuantity':n}]})
            self.assertFalse(dispatch())
            self.send(10002,i)
            self.assertEqual(dispatch(), {ITEM:11} if i==2 else {})
        self.ledger.end()
        self.assertFalse(dispatch())
        for reading in [None, StockReading(29,SCANNED), StockReading(33,'2026-12-22T00:00:00+00:00')]:
            self.assertFalse(goal.dispatch(reading,confirmed=True)[0])

    def test_missing_drops_wrong_id_or_chain_failure_and_unmatched_deltas_never_unlock(self):
        valid = {'drops':[{'itemId':ITEM, 'quantity':1}], 'stats':[{'itemId':ITEM,'addQuantity':1}]}
        for bad in [None, {}, {'drops':[],'stats':[]}, {**valid,'stats':valid['stats'] * 2},
                    {**valid,'stats':[{'itemId':ITEM,'addQuantity':True}]}, {**valid,'drops':valid['drops'] * 2}]:
            receipts = FightReceipts()
            receipts.expect(2)
            outer = dict(taskchain='Fight',what='StageDrops')
            receipts.observe(2,10001,outer,{})
            receipts.observe(3,20003,outer,valid)
            if bad is not None:
                receipts.observe(2,20003,outer,bad)
            receipts.observe(2,10002,outer,{})
            self.assertFalse(receipts.confirmed)
        for kind, code in [('Mall',10002), ('Fight',10004), ('Fight',10000)]:
            receipts = FightReceipts()
            receipts.expect(2)
            receipts.observe(2,10001,dict(taskchain='Fight'),{})
            receipts.observe(2,20003,dict(taskchain=kind,what='StageDrops'),valid)
            receipts.observe(2,code,dict(taskchain='Fight'),{})
            self.assertFalse(receipts.confirmed)

    def test_partial_round_and_unscanned_deltas_do_not_become_a_future_baseline(self):
        self.depot(31)
        self.ledger.bind(2, Row(type='Fight', task_id='first', params={}))
        self.ledger.dispatch_batch()
        self.send(10001, 2)
        self.send(20003, 2, what='FightTimes', details={'series': 3, 'sanity_cost': 18})
        self.send(20003, 2, what='StageDrops', details={
            'drops':[{'itemId':'30012','quantity':2}], 'stats':[{'itemId':'30012','addQuantity':2}]})
        self.send(10002, 2)
        self.assertTrue(self.ledger.earlier_fights_confirmed)
        self.assertIsNone(self.ledger.dispatched_stock('30012'))
        self.assertEqual(self.ledger.dispatched_stock(ITEM).count, 31)
        self.ledger.bind(3, Row(type='Fight', task_id='second', params={}))
        self.ledger.dispatch_batch()
        self.send(10001, 3)
        self.send(20003, 3, what='FightTimes', details={})
        self.send(20003, 3, what='StageDrops', details={
            'drops':[{'itemId':ITEM,'quantity':2}], 'stats':[{'itemId':ITEM,'addQuantity':2}]})
        self.send(20003, 3, what='FightTimes', details={})
        self.send(10002, 3)
        self.assertFalse(self.ledger.earlier_fights_confirmed)
        other = ExecutionLedger(self.path, EventBus())
        self.assertIsNone(other.stock_reading(self.profile, ITEM))
        self.ledger.end()
        self.ledger.begin(self.profile)
        self.depot(41)
        self.assertEqual(self.ledger.dispatched_stock(ITEM).count, 41)
