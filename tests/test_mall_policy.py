"""Pure protocol and preview checks. Never load a profile store or an adapter."""
import unittest
from copy import deepcopy
from datetime import datetime, timezone
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Row

from app.award_policy import award_params
from app.mall_policy import (MALL_OPERATORS, bind_mall_reviews, compile_mall, daily_for,
                             guard_credit_fights, mall_params)
from app.manual_queue import ManualQueueError, prepare_manual
from app.options import build_ui_options
from app.queue_preview import queue_preview


DAY = '2026-12-21'
SECRET = 'store-private-do-not-forward'
NOW = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)
NATIVE = {'enable', 'buy_first', 'blacklist', 'reserve_max_credit', 'only_buy_discount',
          'force_shopping_if_credit_full', 'formation_index', 'shopping', 'visit_friends', 'credit_fight'}


def shop(**kw):
    return Row(type='Mall', task_id='m', params=compile_mall(kw))


class MallPolicyTest(unittest.TestCase):
    def test_six_servers_native_keys_order_and_filtering(self):
        with TemporaryDirectory() as root:
            options = build_ui_options(Path(root), now_utc=NOW)['by_client']
        self.assertEqual(set(options), set(MALL_OPERATORS))
        self.assertEqual(len(options), 6)
        for client, names in MALL_OPERATORS.items():
            self.assertEqual(options[client]['mall']['operators'], list(names))
            for visit, fight, shopping, priority, exclude, force, discount, reserve in product((False, True), repeat=8):
                source = dict(client_type=client, visit_friends=visit, credit_fight=fight, shopping=shopping,
                              buy_first=' LMD; ; Skill Summary ，LMD；x, ' if priority else [],
                              blacklist=[' x ', names[0], 'x', 'a,b', ''], exclude_operators=exclude,
                              overflow_blacklist=force, discount_only=discount, stop_if_low=reserve,
                              select_formation=' 04 ', other=SECRET, _mall_review=dict(blocked=['credit_fight']))
                untouched = deepcopy(source)
                compiled = compile_mall(source)
                native = mall_params(compiled, {})
                self.assertEqual(set(native), NATIVE)
                self.assertEqual(native['blacklist'], ['x', names[0], 'a,b', *(names[1:] if exclude else [])])
                self.assertEqual(native['buy_first'], ['LMD', 'Skill Summary', 'LMD', 'x'] if priority else [])
                self.assertEqual(native['formation_index'], 4)
                self.assertEqual([native[k] for k in ('visit_friends', 'credit_fight', 'shopping',
                                 'force_shopping_if_credit_full', 'only_buy_discount', 'reserve_max_credit')],
                                 [visit, fight, shopping, force, discount, reserve])
                self.assertEqual(untouched, source)
                self.assertNotIn(SECRET, repr(native))

    def test_old_profiles_keep_defaults_but_primary_false_always_wins(self):
        legacy = compile_mall({})
        self.assertTrue(legacy['visit_friends'] and legacy['shopping'])
        self.assertEqual({k for k in legacy if legacy[k]}, {'visit_friends', 'shopping', 'enable'})
        for core, old in [('visit_friends_once','visit_once'),('credit_fight_once','mall_fight_once'),
                          ('force_shopping_if_credit_full','overflow_blacklist'),('reserve_max_credit','stop_if_low'),
                          ('only_buy_discount','discount_only')]:
            self.assertTrue(compile_mall({old:True})[core])
            self.assertFalse(compile_mall({core:False,old:True})[core])
        self.assertEqual(compile_mall({'formation_index':0,'select_formation':3})['formation_index'], 0)
        self.assertEqual(compile_mall(dict(exclude_operators=True, client_type='日服 (YostarJP)'))['blacklist'],
                         list(MALL_OPERATORS['YoStarJP']))

    def test_invalid_values_fail_without_coercing_or_echoing(self):
        bad = [None, [], SECRET, dict(exclude_operators=True,client_type=SECRET)]
        for key in ('visit_friends','credit_fight','shopping','visit_once','credit_fight_once','enable',
                    'discount_only','reserve_max_credit','force_shopping_if_credit_full','exclude_operators'):
            bad.extend({key:v} for v in ('false',1,None,{},[SECRET]))
        for key in ('formation_index','select_formation'):
            bad.extend({key:v} for v in (True,-1,5,1.0,'+2','2.0',None,'','2 3','9'*5000))
        for key in ('buy_first','blacklist'):
            bad.extend({key:v} for v in (None, {}, 0, [1], ['a\x00z'], ['a\ud800z'], ['a\nz'], 'x'*65, ['x']*101))
        for raw in bad:
            with self.assertRaises(ValueError) as invalid:
                compile_mall(raw)
            self.assertNotIn(SECRET, str(invalid.exception))

    def test_range_guard_matches_current_candidate_without_dispatch_or_leak(self):
        for plan, protect in [({},True), ({'stage':'CurrentStage'},True), ({'stage':'1-7'},False),
                              ({'weekly_schedule':True,'weekly_plan':{'1':['']}},False),
                              ({'weekly_schedule':True,'weekly_plan':{'0':'@regular'},'stage_plan':['CE-6','']},True),
                              ({'weekly_schedule':True,'weekly_plan':{'0':'@regular'},'stage_plan':['CE-6',''],
                                'use_alternate_stage':False},False),
                              ({'weekly_schedule':True,'weekly_plan':{'1':'@regular'},'stage_plan':['']},False),
                              ({'weekly_schedule':True,'weekly_plan':{'0':['CE-6','当前']}},True),
                              ({'stage_plan':['1-7','']},False), ({'stage_plan':[]},False),
                              ({'stage_plan':['CE-6',''],'use_alternate_stage':False},False),
                              ({'stage_plan':['CE-6',''],'times':0},False),
                              ({'stage':'Annihilation','custom_annihilation':True,'annihilation_stage':'当前'},True),
                              ({'stage':'1-7','use_remaining_sanity_stage':True,'remaining_sanity_stage':' 上次 '},True),
                              ({'enable':False},False), ({'weekly_schedule':True,'weekly_plan':{SECRET:1}}, True),
                              ({'stage_plan':[SECRET,{}]},True)]:
            original = deepcopy(plan)
            calls = [shop(credit_fight=True,formation_index=3),shop(credit_fight=True,visit_once=True)]
            notes = []
            guard_credit_fights(calls,[plan],0,lambda:{'CE-6':False},
                                lambda s:'' if s in ('当前','上次','CurrentStage') else s,notes.append)
            self.assertEqual(len(calls),2)
            self.assertEqual(notes != [],protect,plan)
            self.assertNotIn(SECRET,str(notes))
            for call in calls:
                self.assertEqual(call.params['credit_fight'],not protect,plan)
                self.assertTrue(call.params['shopping'] and call.params['visit_friends'])
            self.assertEqual(original,plan)

    def test_preview_to_dispatch_can_only_narrow_an_approved_action(self):
        call = shop(credit_fight=True, visit_once=True, mall_fight_once=True)
        state = {'daily':{DAY:{'visit_friends':True}}}
        with self.assertRaisesRegex(ValueError,'限次'):
            bind_mall_reviews([call],state,DAY,available=False)
        for bad in ([], {DAY:False}, {DAY:{'credit_fight':0}}, {DAY:{'visit_friends':'yes'}}):
            with self.assertRaisesRegex(ValueError,'损坏'):
                bind_mall_reviews([call],{'daily':bad},DAY,available=True)
        bind_mall_reviews([call],state,DAY,available=True)
        initial = mall_params(call.params,daily_for(state,DAY))
        self.assertFalse(initial['visit_friends'])
        self.assertTrue(initial['credit_fight'])
        for day, daily in [(DAY,{'credit_fight':True}),('2026-12-22',{})]:
            effective = mall_params(call.params,daily,day=day)
            self.assertEqual(set(effective),NATIVE)
            self.assertFalse(effective['visit_friends'] or effective['credit_fight'])
            self.assertTrue(effective['shopping'])
        self.assertTrue(call.params['credit_fight'])
        self.assertEqual(state,{'daily':{DAY:{'visit_friends':True}}})

    def test_dormant_child_never_reactivates_or_reads_unused_limits(self):
        call = shop(visit_friends=False, visit_once=True, credit_fight=False, credit_fight_once=True)
        state = {'daily': {DAY:False}}
        bind_mall_reviews([call],state,DAY,available=False)
        self.assertNotIn('_mall_review',call.params)
        self.assertFalse(mall_params(call.params,{})['credit_fight'])
        with self.assertRaisesRegex(ValueError,'损坏'):
            bind_mall_reviews([shop(visit_once=False)],state,DAY,available=True)

    def preview(self,*calls):
        tasks = [Row(id=c.task_id, type=c.type, name='', params=c.params, enabled=True) for c in calls]
        profile = Row(tasks=tasks, adb=Row(client_type='Official'))
        with TemporaryDirectory() as tmp:
            return queue_preview(profile,list(calls),state={},now=NOW,source_dir=Path(tmp),messages=[],post_action=Row(type='none'))

    def test_no_false_reserve_or_cost_promise_no_raw_terms(self):
        call = shop(buy_first=[SECRET,SECRET,'嘉维'],blacklist=[SECRET],exclude_operators=True,discount_only=True,
                    stop_if_low=True,overflow_blacklist=True,credit_fight=True,formation_index=2)
        result = self.preview(call)
        self.assertTrue(result['budget']['shopping'])
        for word in ('第 2 编队','优先购买 3 项','黑名单 4 项','无折扣时停止','购买前 ≤300','最后一笔','溢出补购',
                     '存在相同商品','子串冲突','重复项','可能买到干员'):
            self.assertIn(word,str(result))
        for word in ('嘉维',SECRET,'buy_first','干员名'):
            self.assertNotIn(word,str(result))
        call.params.update(shopping=False,visit_friends=False,credit_fight=False)
        disabled = self.preview(call)
        self.assertFalse(disabled['budget']['shopping'])
        self.assertIn('进入信用交易所 · 不自动购物',str(disabled))
        self.assertNotIn('优先购买',str(disabled))

    def test_manual_suppressions_only_reduce_scope_without_altering_sources(self):
        doc = dict(name='daily',tasks=[dict(id='m',type='Mall',enabled=True,params=dict(credit_fight=True,shopping=True)),
                  dict(id='a',type='Award',enabled=True,params=dict(mail=True,free_gacha=True,recruit=True,mining=True,
                                                                   yellow_ticket_module_data_block=True))])
        before = deepcopy(doc)
        overrides = [dict(id='m',skip_shopping=True,skip_credit_fight=True,skip_visits=True),
                     dict(id='a',skip_free_gacha=True,skip_mail=True,skip_monthly_exchanges=True)]
        edited, changes = prepare_manual(doc,doc,'all',None,overrides)
        self.assertEqual(doc,before)
        self.assertIn('本次跳过免费单抽',str(changes))
        self.assertIn('本次跳过月度兑换',str(changes))
        m,a = [t['params'] for t in edited['tasks']]
        self.assertFalse(any(m[k] for k in ('credit_fight','shopping','visit_friends')))
        self.assertFalse(a['recruit'] or a['free_gacha'] or a['mail'])
        self.assertFalse(a['yellow_ticket_module_data_block'])
        award = Row(task_id='a',type='Award',params=award_params(a))
        result = self.preview(shop(**m),award)
        self.assertFalse(result['risks'] or result['budget']['shopping'])
        self.assertIn('2/7：日周任务 → 限时开采',str(result))
        self.assertTrue(self.preview(Row(task_id='a',type='Award',params=award_params(doc['tasks'][1]['params'])))['risks'])
        for edit in [dict(id='a',skip_free_gacha=False),dict(id='m',skip_shopping=1),dict(id='a',recruit=True),
                     dict(id='m',skip_mail=True),dict(id='a',skip_credit_fight=True)]:
            with self.assertRaises(ManualQueueError):
                prepare_manual(doc,doc,'single','m',[edit])
        single,_ = prepare_manual(doc,doc,'single','a',overrides)
        self.assertEqual(single['tasks'][0]['params'],doc['tasks'][0]['params'])
