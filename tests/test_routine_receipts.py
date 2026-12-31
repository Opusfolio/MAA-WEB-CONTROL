"""Native-shaped events, temporary files and plain DTOs; no adapter or API imports."""
import asyncio
import json
import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from app.award_policy import AWARD_ENTRIES, AWARD_LABELS, award_params
from app.events import EventBus
from app.execution_ledger import ExecutionLedger, profile_identity
from app.mall_policy import compile_mall
from app.routine_receipts import MAX_ROUTINES, read_routines
from app.run_guard import ReviewRequired, RunGuard


NOW = datetime(2026,12,31,19,59,59,tzinfo=timezone.utc)
SECRET = 'never-store-private-raw'


class Row(SimpleNamespace):
    def model_copy(self, *, deep):
        assert deep
        return deepcopy(self)


class RoutineReceiptTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.root / 'history.json'
        self.now = NOW
        self.profile = Row(name=SECRET, adb=Row(address=SECRET,client_type='Official'), tasks=[])
        self.restart()

    def restart(self):
        self.bus = EventBus()
        self.ledger = ExecutionLedger(self.path,self.bus,now=lambda:self.now)
        self.ledger.begin(self.profile)

    def state(self):
        return self.ledger.snapshot(self.profile)

    def history(self):
        return self.state().get('routine_receipts',[])

    def event(self,code,key=1,kind='Mall',**kw):
        outer = dict(taskid=key,taskchain=kind,**kw)
        self.bus.publish(Row(type='maa.callback', detail=dict(message=code,details=outer)))

    def node(self,name='VisitLimited',key=1,kind='Mall',first=None,code=20002):
        self.event(code,key,kind,first=first,subtask='ProcessTask',details={'task':name,'result':SECRET})

    def bind(self,key=1,kind='Mall',**p):
        params = compile_mall(p) if kind=='Mall' else award_params(p)
        call = Row(type=kind,task_id=SECRET+str(key),params=params)
        target = self.ledger.prepare(call)
        self.ledger.bind(key,target)
        return target

    def start(self,key=1,kind='Mall',**p):
        call = self.bind(key,kind,**p)
        self.ledger.dispatch_batch()
        self.event(10001,key,kind)
        return call

    def test_ignored_visit_failure_survives_chain_completion_and_does_not_charge_daily(self):
        self.start(visit_once=True)
        for _ in range(2):
            self.node(SECRET, first=['VisitBegin'], code=20000)
        self.event(10002)
        self.restart()
        row, = self.history()
        self.assertTrue(row['visit_failed'])
        self.assertEqual((row['status'],row['confirmed_days'],row['seen']), ('completed',{},[]))
        self.assertFalse(self.state().get('daily'))
        self.assertNotIn(SECRET, self.path.read_text(encoding='utf-8'))
        self.assertTrue(self.start(key=2,visit_once=True).params['visit_friends'])
        self.node('VisitLimited',2)
        self.node(SECRET,2,first=['VisitBegin'],code=20000)
        self.event(10002,2)
        self.restart()
        self.assertTrue(self.history()[-1]['visit_failed'])
        self.assertEqual(self.history()[-1]['seen'],['visit_friends'])
        self.assertFalse(self.start(key=3,visit_once=True).params['visit_friends'])
        self.node(SECRET,3,first=['VisitBegin'],code=20000)
        self.event(10002,3)
        self.assertNotIn('visit_failed',self.history()[-1])

    def test_visit_error_rejects_wrong_context_and_untrusted_history_flags(self):
        self.start()
        for attrs in [dict(key=2),dict(kind='Award'),dict(first=['MallBegin']),dict(first='VisitBegin'),
                      dict(what='UnknownTask'),dict(subtask='Other'),dict(first=['Mall@VisitBegin'])]:
            self.event(20000,**{'first':['VisitBegin'],'subtask':'ProcessTask',**attrs})
        self.event(10002)
        self.node(SECRET,first=['VisitBegin'],code=20000)
        row, = self.history()
        self.assertNotIn('visit_failed',row)
        self.assertEqual(read_routines([{**row,'visit_failed':1}]),[row])
        self.assertNotIn('visit_failed',read_routines([{**row,'steps':['mall'],'visit_failed':True}])[0])

    def test_visit_and_fight_once_per_action_survive_midnight_repeats_and_failure(self):
        p = dict(credit_fight=True,visit_once=True,mall_fight_once=True,shopping=True)
        self.start(**p)
        self.node('Mall@VisitNextBlack')
        self.event(10001)
        self.now += timedelta(seconds=1)
        self.node('VisitLimited')
        self.node('VisitNextBlack')
        self.node('Copilot@StageDrops-Stars-3')
        self.node('StageDrops-Stars-3')
        self.event(10000)
        self.event(10002)
        self.node('VisitNextBlack')
        expected = {'2026-12-31':{'visit_friends':True},'2027-01-01':{'credit_fight':True}}
        self.assertEqual(self.state()['daily'],expected)
        self.restart()
        row, = self.history()
        self.assertEqual(row['status'],'failed')
        self.assertEqual(row['seen'],['visit_friends','credit_fight'])
        self.assertEqual(row['confirmed_days'],dict(visit_friends='2026-12-31',credit_fight='2027-01-01'))
        target = self.start(key=2,**p)
        self.assertTrue(target.params['shopping'] and target.params['visit_friends'])
        self.assertFalse(target.params['credit_fight'])
        self.node('StageDrops-Stars-3',2)
        self.event(10002,2)
        self.assertNotIn('credit_fight',self.history()[-1]['steps'])
        self.assertEqual(self.state()['daily'],expected)
        self.assertNotIn(SECRET,self.path.read_text(encoding='utf-8'))

    def test_earlier_limit_disabled_still_records_proof_but_does_not_disable_next_unlimited(self):
        self.start(visit_once=False)
        self.node()
        self.event(10002)
        for key,once in [(2,True),(3,False)]:
            actual = self.start(key,visit_once=once)
            self.assertEqual(actual.params['visit_friends'],not once)
            self.assertNotIn('visit_once',actual.params)
            self.event(10002,key)
        self.assertEqual(len(self.history()),3)
        self.assertEqual(self.history()[1]['steps'],['mall','shopping'])

    def test_no_unrequested_foreign_prestart_wrong_type_or_stale_callback(self):
        self.bind(1,credit_fight=False,shopping=False)
        self.bind(2,credit_fight=True)
        self.event(10001)
        self.node()
        self.ledger.dispatch_batch()
        self.node()
        self.event(10001,2)
        self.node(key=2)
        self.event(10001)
        for key in [None,'1',True,1.0,0,2]:
            self.node(key=key)
        for kind in [None,'','Fight','Award']:
            self.node(kind=kind)
        self.node(code=20001)
        self.node(code=20002.0)
        self.node('VisitFriendsFailed')
        self.node('StageDrops-Stars-3')
        self.node({'task':'VisitLimited'})
        self.event(20002,details={'task':'VisitLimited'})
        self.event(20002,subtask='ProcessTask',details=SECRET)
        self.event(20003,what='CreditFullOnlyBuyDiscount',details={'credit':888})
        self.assertFalse(self.path.exists())
        self.event(10002)
        self.event(10001,2)
        self.node('VisitNextBlack',1)
        self.event(10002,2)
        self.assertNotIn('daily',self.state())
        self.assertEqual([r['seen'] for r in self.history()],[[],[]])
        self.assertEqual(self.history()[0]['steps'],['visit_friends','mall'])

    def test_stopped_disconnected_drained_rebound_or_new_batch_rejects_late_receipts(self):
        for reason in ('runner.stopping','runner.appending','runner.failed','runner.timeout','Disconnect',
                       'ResolutionChanged','drain','reuse','restart'):
            with self.subTest(reason=reason):
                self.restart()
                self.start()
                if reason.startswith('runner.'):
                    self.bus.publish(Row(type=reason,detail={}))
                elif reason=='drain':
                    self.event(3)
                elif reason=='reuse':
                    self.start()
                elif reason=='restart':
                    self.ledger.end()
                    self.ledger.begin(self.profile)
                else:
                    self.event(2,what=reason)
                self.node()
                self.event(10002)
                self.assertFalse(self.path.exists())

    def test_credit_overflow_signal_is_not_a_charge_and_requires_eligible_normal_phase(self):
        for key,flags in enumerate([{},dict(shopping=False,discount_only=True),
                                    dict(discount_only=True,overflow_blacklist=True),dict(discount_only=True)],1):
            self.start(key,buy_first=[SECRET],blacklist=[SECRET],**flags)
            for amount in (300,-1,301.0,'333',None,True,2**40):
                self.event(20003,key,what='CreditFullOnlyBuyDiscount',details={'credit':amount})
            self.assertEqual(len(self.history()),key-1)
            self.node('Any',key,first=['MallBegin'],code=20001)
            with patch.object(self.ledger,'_save',wraps=self.ledger._save) as save:
                for _ in range(3):
                    self.event(20003,key,what='CreditFullOnlyBuyDiscount',details={'credit':123456,'more':SECRET})
                self.assertEqual(save.call_count,int(key==4))
            self.event(10002,key)
        self.restart()
        self.assertEqual([row['credit_full'] for row in self.history()],[False,False,False,True])
        self.assertEqual([row['seen'] for row in self.history()],[['mall']]*4)
        self.assertNotIn('daily',self.state())
        for word in (SECRET,'123456','Any','MallBegin'):
            self.assertNotIn(word,str(self.state()))

    def test_award_requires_single_outer_first_process_node_and_selected_switch(self):
        self.start(1,'Award',daily=False,mail=True,monthly_card=True,signinevent=True)
        for first in ([],None,'MailBegin',['MailBegin','SignInEventBegin'],[{}],['AwardBegin'],['RecruitingActivitiesBegin']):
            self.node('X',kind='Award',first=first)
        self.node(' ',kind='Award',first=['SignInEventBegin'])
        self.event(20001,1,'Award',subtask='ProcessTask',details=dict(task='X',first=['MailBegin']))
        self.node(kind='Mall',first=['MailBegin'])
        self.node(kind='Award',first=['MailBegin'],code=20003)
        self.assertFalse(self.path.exists())
        for entry in ('SpecialAccessActivitiesBegin','MailBegin'):
            for code in (20001,20002,20001):
                self.node(SECRET,kind='Award',first=[entry],code=code)
        self.event(10002,1,'Award')
        self.node(kind='Award',first=['SignInEventBegin'])
        self.restart()
        row, = self.history()
        self.assertEqual(row['steps'],['mail','specialaccess','signinevent'])
        self.assertEqual(row['seen'],['mail','specialaccess'])
        self.assertEqual(row['status'],'completed')
        self.assertNotIn(SECRET,self.path.read_text(encoding='utf-8'))

    def test_all_award_entries_in_protocol_order_not_order_of_arrival(self):
        self.start(1,'Award',**dict.fromkeys(AWARD_LABELS,True))
        for entry in reversed(AWARD_ENTRIES):
            self.node(SECRET,kind='Award',first=[entry])
        self.event(10004,kind='Award')
        self.assertEqual(self.history()[0]['seen'],list(AWARD_LABELS))
        self.assertEqual(self.history()[0]['status'],'stopped')
        self.start(2,'Award',free_gacha=True)
        self.event(10002,2,'Award')
        self.assertEqual(self.history()[-1]['seen'],[])

    def test_first_node_persists_even_if_chain_never_finishes(self):
        self.start(1,'Award',mail=True)
        self.node(SECRET,kind='Award',first=['AwardBegin'])
        self.event(2,what='Disconnect')
        self.node(SECRET,kind='Award',first=['MailBegin'])
        self.restart()
        self.assertEqual(self.history()[0]['status'],'unconfirmed')
        self.assertEqual(self.history()[0]['seen'],['award'])

    def test_identity_isolation_unverified_login_and_wrong_chain_never_bind(self):
        self.start()
        self.node()
        self.event(10002)
        for change in ('name','client_type','address','account'):
            alternate = deepcopy(self.profile)
            if change=='name':
                alternate.name='other'
            elif change=='account':
                alternate.tasks=[Row(id='wake',type='StartUp',params=dict(account_name='test-account'))]
            else:
                setattr(alternate.adb,change,'YoStarJP' if change=='client_type' else 'test-address')
            self.assertEqual(self.ledger.snapshot(alternate),{})
        self.profile = alternate
        self.ledger.begin(self.profile)
        self.start()
        self.node()
        self.event(10002)
        self.assertEqual(self.state(),{})
        self.ledger.bind(2,Row(type='StartUp',task_id='wake',params=dict(account_name='test-account',client_type='Official')))
        self.event(10001,2,'StartUp')
        self.event(10002,2,'StartUp')
        self.start(3)
        self.node(key=3)
        self.assertTrue(self.state()['daily']['2026-12-31']['visit_friends'])

    def test_replacement_failure_restores_both_views_and_cleans_temporary_copy(self):
        self.start(credit_fight=True)
        self.node()
        before = self.state()
        content = self.path.read_bytes()
        with patch('app.storage._replace_with_retry',side_effect=PermissionError(SECRET)):
            self.node('StageDrops-Stars-3')
        self.event(10002)
        with self.assertRaisesRegex(RuntimeError,'保存失败') as error:
            self.ledger.check()
        self.assertNotIn(SECRET,str(error.exception))
        self.assertEqual(before,self.state())
        self.assertEqual(content,self.path.read_bytes())
        self.assertEqual(list(self.root.iterdir()),[self.path])
        self.restart()
        self.assertEqual(before,self.state())

    def test_stop_racing_failed_daily_write_requires_review_even_after_restart(self):
        path = self.root / 'run.json'
        guard = RunGuard(path)
        guard.begin()
        core = Row(task_chain_status='Stopped', stopped=False)

        async def start():
            self.start(visit_once=True)
            with patch('app.storage._replace_with_retry',side_effect=PermissionError(SECRET)):
                self.node()
            core.stopped = True
            self.bus.publish(Row(type='runner.stopping',detail={}))
            self.event(10004)
            return True

        core.start = start
        with self.assertRaisesRegex(ReviewRequired,'记账') as exc:
            asyncio.run(guard.execute(core,stopped=lambda:core.stopped,verify=self.ledger.check))
        self.assertNotIn(SECRET,str(exc.exception))
        self.assertEqual(self.state(),{})
        self.assertFalse(self.path.exists())
        guard.finish()
        reboot = RunGuard(path)
        self.assertTrue(reboot.blocked)
        self.assertEqual(reboot.review(idle=True)['reason'],'unknown')
        self.assertNotIn(SECRET,path.read_text(encoding='utf-8'))
        with self.assertRaises(ReviewRequired):
            reboot.begin()

    def test_bounded_history_and_game_days_with_validation_on_reopen(self):
        for key in range(1,MAX_ROUTINES+4):
            self.now+=timedelta(days=1)
            self.start(key)
            self.node(key=key)
            self.event(10002,key)
        self.restart()
        self.assertEqual(len(self.history()),MAX_ROUTINES)
        self.assertEqual(len(self.state()['daily']),8)
        row = self.history()[0]
        dirty = [None,[],{},dict(row,kind=SECRET),dict(row,seen=['visit_friends','visit_friends']),
                 dict(row,confirmed_days={}),dict(row,steps=['mall','visit_friends']),dict(row,status=[SECRET]),
                 dict(row,day='2026-12-32'),dict(row,credit_full=True),dict(row,started_at=SECRET),
                 dict(row,started_at='2026-01-01'+SECRET),dict(row,steps=['shopping']),dict(row,raw=SECRET)]
        self.assertEqual(read_routines(dirty),[row])
        self.path.write_text(json.dumps({'profiles':{profile_identity(self.profile):dict(routine_receipts=dirty)}}),encoding='utf-8')
        self.restart()
        self.assertTrue(self.ledger.available)
        self.assertEqual(self.history(),[row])

    def test_damaged_daily_records_cannot_be_silently_reopened(self):
        call = Row(task_id='shop',type='Mall',params=compile_mall({'visit_once':True}))
        data = {'profiles':{profile_identity(self.profile):dict(daily={'2026-12-31':{'visit_friends':0}})}}
        self.path.write_text(json.dumps(data),encoding='utf-8')
        self.restart()
        with self.assertRaisesRegex(ValueError,'损坏'):
            self.ledger.prepare(call)
        self.ledger.available=False
        with self.assertRaisesRegex(RuntimeError,'不可用'):
            self.ledger.prepare(call)
        self.assertEqual(json.loads(self.path.read_bytes()),data)
