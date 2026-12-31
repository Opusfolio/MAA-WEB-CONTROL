"""Synthetic task boundaries, local calendars and retained segments only."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app.events import EventBus
from app.execution_ledger import ExecutionLedger, profile_identity
from app.options import stage_availability
from app.queue_rules import game_day
from app.run_reports import RunReports
from app.stage_advice import open_stages, stage_advice, stage_data
from test_fight_targets import Row, profile


NOW = datetime(2026, 12, 24, 9, tzinfo=timezone.utc)
ITEM = '30011'
CALENDAR = {'sideStoryStage': {'a': {
    'Activity': {'UtcStartTime':'2026/12/22 00:00:00','UtcExpireTime':'2026/12/25 04:00:00','TimeZone':8},
    'Stages': [{'Value':'XX-10','Drop':ITEM,'Display':'private'}, {'Value':'XX-100','Drop':'30012'},
               {'Value':'SSReopen-XX','Drop':ITEM}, {'Value':'<secret>','Drop':ITEM}]}}}


def fixture(i=1, code='1-7', amount=3, start=None, unit=6, battles=2, duration=120):
    start = start or NOW - timedelta(hours=i)
    end = start + timedelta(seconds=duration)
    rid, day = f'{i:032x}', game_day('Official', start).isoformat()
    step = dict(kind='Fight', status='completed', reason='', started_at=start.isoformat(), ended_at=end.isoformat())
    run = dict(id=rid, simulated=False, day=day, omitted=0, status='completed', reason='', steps=[step],
               started_at=start.isoformat(), ended_at=end.isoformat())
    drops = {ITEM:dict(quantity=amount, name='private')} if amount else {'30099':dict(quantity=9)}
    report = dict(id=f'{i+1000:032x}', run_id=rid, day=day, status='completed', stage=code, rounds=1, battles=battles,
                  stars=3, sanity_known=True, sanity=unit*battles, yield_unit=unit, drops=drops,
                  started_at=(end-timedelta(seconds=1)).isoformat())
    return run, report


def candidates(*pairs, calendar=None, now=NOW):
    runs, reports = zip(*pairs) if pairs else ([], [])
    advice = stage_advice('Official', now, [ITEM], calendar or {}, list(runs), {'reports':list(reports)})
    return advice['rows'][0]['stages']


class StageAdviceTest(unittest.TestCase):
    def test_calendar_does_not_recommend_orundum_stages_for_material_farming(self):
        for value in ("0.25", 1, "unknown", "1e999999"):
            data = deepcopy(CALENDAR)
            data["sideStoryStage"]["a"]["Stages"][0]["orundumEfficiency"] = value
            self.assertEqual(candidates(calendar=data), [])
            self.assertEqual(candidates(fixture(1, "XX-10"), calendar=data), [])

    def test_supply_samples_use_the_actual_level_and_same_open_window_as_the_selector(self):
        week = {"CE": "2467", "LS": "1234567", "CA": "2357", "AP": "1467", "SK": "1356"}
        for h in range(7):
            now = NOW + timedelta(days=h)
            opened = open_stages({}, 'Official', now, supplies=set(week))
            for prefix, days in week.items():
                top = 6 if prefix in ('LS', 'CE') else 5
                for n in range(1, top+1):
                    code = f"{prefix}-{n}"
                    self.assertEqual(code in opened, str(game_day('Official', now).isoweekday()) in days)
                    if code in opened:
                        self.assertEqual(opened[code], opened[f"{prefix}-{top}"])
                self.assertNotIn(prefix, opened)
                self.assertNotIn(f"{prefix}-{top+1}", opened)
        data = dict(resourceCollection={**CALENDAR['sideStoryStage']['a']['Activity'],
                                        'UtcExpireTime':'2026/12/24 18:00:00'})
        opened = open_stages(data, 'Official', NOW, supplies={'CA'})
        self.assertEqual(opened['CA-2'].until, NOW+timedelta(hours=1))
        self.assertNotIn('CE-5', opened)
        self.assertNotIn('CA-2', open_stages(data, 'Official', NOW+timedelta(hours=1), supplies={'CA'}))
        runs, reports = zip(fixture(1, "CE-5"), fixture(2, "CE-6"), fixture(3, "CE-5"))
        rows = stage_advice('Official', NOW, [ITEM], {}, runs=list(runs),
                            receipts={'reports':list(reports)}, supplies={'CE'})['rows'][0]['stages']
        self.assertEqual({row["code"]:row["amount"] for row in rows}, {"CE-5":6, "CE-6":3})

    def test_only_supported_activity_rows_can_guide_material_farming(self):
        data = deepcopy(CALENDAR)
        group = data["sideStoryStage"]["a"]
        group["minimumRequired"] = "v6.24.0"
        for version in ("", "—", "6.23.5", "v6.24.0-rc.2"):
            self.assertNotIn('XX-10', open_stages(data,'Official',NOW,core_version=version))
        self.assertIn('XX-10', open_stages(data,'Official',NOW,core_version="6.24.0"))
        group['Stages'][0]["MinimumRequired"] = "6.23.5"
        self.assertIn('XX-10', open_stages(data,'Official',NOW,core_version="6.23.5"))
        group['Stages'][0]["MinimumRequired"] = "bad"
        self.assertNotIn('XX-10', open_stages(data,'Official',NOW,core_version="6.24.0"))
        self.assertEqual(candidates(fixture(1,'XX-10'),calendar=data), [])

    def test_calendar_matches_selector_and_exact_window_boundaries(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'cache').mkdir()
            (root/'cache'/'StageActivityV2.json').write_text(json.dumps({'Official':CALENDAR}))
            for client in ('Official','Bilibili','YoStarEN','YoStarJP'):
                data = stage_data(root, client)
                for h in range(-72, 96):
                    now = NOW + timedelta(hours=h)
                    opened = open_stages(data, client, now)
                    selection = stage_availability(root, client, now)
                    for code in ('1-7','CA-5','PR-A-2','PR-D-2','CE-6','XX-10','XX-100','12-17-HARD'):
                        self.assertEqual(code in opened, selection.get(code,False), (client, h, code))
                    self.assertTrue({'SSReopen-XX','Annihilation','<secret>'}.isdisjoint(opened))
            self.assertNotIn('XX-10', open_stages(CALENDAR, 'Official', NOW.replace(day=21,hour=16)))
            self.assertNotIn('XX-10', open_stages(CALENDAR, 'Official', NOW.replace(hour=20)))
            self.assertEqual(open_stages(CALENDAR, 'unrecognized', NOW), {})

    def test_reset_resource_override_expiry_stage_override_and_ambiguity(self):
        resource = {**CALENDAR['sideStoryStage']['a']['Activity'], 'UtcExpireTime':'2026/12/24 18:00:00'}
        data = deepcopy(CALENDAR)
        data['resourceCollection'] = resource
        self.assertNotIn('CA-5', open_stages({}, 'Official', NOW))
        entries = data['sideStoryStage']['a']['Stages']
        entries[0]['activity'] = resource
        opened = open_stages(data,'Official',NOW)
        self.assertEqual(opened['CA-5'].until, NOW+timedelta(hours=1))
        self.assertEqual(opened['XX-10'].until, NOW+timedelta(hours=1))
        self.assertEqual(opened['CE-6'].until, NOW.replace(hour=20))
        self.assertIsNone(opened['1-7'].until)
        entries.append({'Value':'XX-10','Drop':ITEM})
        self.assertNotIn('XX-10', open_stages(data,'Official',NOW))

    def test_history_missing_calendar_hint_only_and_earlier_event_not_counted(self):
        expected = [dict(code='XX-10', source='calendar', until=NOW.replace(hour=20).isoformat())]
        result = stage_advice('Official',NOW,[ITEM],CALENDAR,None,None)
        self.assertFalse(result['history'])
        self.assertEqual(result['rows'][0]['stages'],expected)
        self.assertEqual(candidates(fixture(1,'XX-10',start=NOW-timedelta(days=4)),calendar=CALENDAR),expected)
        self.assertEqual(candidates(fixture(1,'XX-10'),calendar=CALENDAR)[0]['source'],'verified')
        self.assertEqual(candidates(fixture(1,'XX-10'),calendar=CALENDAR,now=NOW.replace(hour=20)),[])
        self.assertEqual(candidates(fixture(1,'XX-10'),fixture(2,'CA-5'),fixture(3,'unknown')),[])

    def test_denominator_includes_misses_but_not_legacy_or_different_price(self):
        legacy = fixture(4, amount=888)
        del legacy[1]['yield_unit']
        self.assertEqual(candidates(legacy),[dict(code='1-7',source='observed',until=None)])
        pairs = [fixture(1),fixture(2,amount=0),fixture(3,amount=1,duration=600),legacy]
        frozen = deepcopy(pairs)
        self.assertEqual(candidates(*pairs),[dict(code='1-7',source='verified',until=None,amount=4,runs=3,
                         sessions=3,battles=6,unit=6,elapsed_ms=840000)])
        self.assertEqual(frozen,pairs)
        self.assertEqual(candidates(*pairs,fixture(5,unit=12,amount=0)),[dict(code='1-7',source='changed',until=None)])
        self.assertEqual(candidates(fixture(amount=0)),[])

    def test_retention_clock_and_strict_type_checks(self):
        good = fixture()
        for patch in (dict(simulated=True),dict(status='failed'),dict(status='unconfirmed'),dict(omitted=1),
                      dict(reason='interrupted'),dict(ended_at=(NOW+timedelta(seconds=1)).isoformat()),dict(day='2000-01-01')):
            self.assertEqual(candidates(({**good[0],**patch},good[1])),[])
        for patch in (dict(uncertain_rounds=True),dict(status='continued'),dict(stars=2),dict(stars=True),
                      dict(sanity_known=1),dict(battles=True),dict(rounds=3),dict(sanity=0),dict(id=None),
                      dict(started_at='not-a-time'),dict(day='2000-01-01'),dict(drops={ITEM:{'quantity':True}}),
                      dict(simulated=True),dict(drops={ITEM:{'quantity':3},'other':{}})):
            self.assertEqual(candidates((good[0],{**good[1],**patch})),[])
        self.assertEqual(candidates(good,good),[])
        self.assertEqual(candidates(fixture(start=NOW-timedelta(days=30))),[])
        self.assertTrue(candidates(fixture(start=NOW-timedelta(days=29))))
        for unit in (1,True,0,None,'6'):
            self.assertEqual(candidates((good[0],{**good[1],'yield_unit':unit}))[0]['source'],'observed')

    def test_multiple_fights_require_one_unique_interval_each(self):
        earlier, r1 = fixture(2)
        later, r2 = fixture(1)
        run = dict(earlier, steps=earlier['steps']+later['steps'], ended_at=later['ended_at'])
        r2['run_id'] = r1['run_id']
        def check(*rows):
            return stage_advice('Official',NOW,[ITEM],{},[run],{'reports':list(rows)})['rows'][0]['stages']
        stage, = check(r1,r2)
        self.assertEqual((stage['sessions'],stage['runs'],stage['elapsed_ms']),(2,1,240000))
        self.assertEqual(check(r1),[])
        self.assertEqual(check(r2,r1),[])
        self.assertEqual(check(r1,{**r2,'id':r1['id']}),[])
        self.assertEqual(check(r1,{**r2,'started_at':r1['started_at']}),[])

    def test_reopened_run_and_ledger_agree_after_monitored_callbacks_and_expiry(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            bus, p = EventBus(), profile()
            identity = profile_identity(p)
            clock = NOW - timedelta(hours=4)
            ledger = ExecutionLedger(path/'ledger.json',bus,now=lambda:clock)
            history = RunReports(path/'reports.json',bus,now=lambda:clock)
            call = Row(type='Fight',task_id='f',params={'stage':'1-7'})

            def send(msg, **fields):
                bus.publish(Row(type='maa.callback',detail={'message':msg,'details':dict(taskid=1,taskchain='Fight',**fields)}))

            for index, qty in enumerate((3,0,1,777),1):
                expired = index == 4
                key = f'{index:032x}'
                history.begin(key,identity,game_day('Official',clock).isoformat(),[call],source='queue',simulated=False)
                ledger.begin(p,run_id=key)
                history.appending(call)
                history.bound(1,call)
                ledger.bind(1,call)
                ledger.dispatch_batch(monitored=True)
                history.dispatch(monitored=True)
                send(10001)
                send(20003,what='FightTimes',details={'series':2,'sanity_cost':12})
                clock += timedelta(seconds=100)
                item = ITEM if qty else '30099'
                send(20003,what='StageDrops',details=dict(stage={'stageCode':'1-7'},stars=3,cur_times=2,
                     drops=[{'itemId':item,'quantity':qty or 9}],stats=[{'itemId':item,'addQuantity':qty or 9,'quantity':888}]))
                clock += timedelta(seconds=20)
                send(10002)
                self.assertNotIn('yield_unit',ledger.snapshot(p)['reports'][-1])
                ledger.settle_monitored(returned=True,login_expired=expired,before_battle=None)
                history.drained(login_expired=expired)
                history.finish('Completed',None)
                ledger.check()
                ledger.end()
                clock += timedelta(seconds=5)
            fresh = EventBus()
            receipts = ExecutionLedger(path/'ledger.json',fresh).daily_receipts(identity)
            runs = RunReports(path/'reports.json',fresh).retained(identity)
            self.assertEqual([r.get('yield_unit') for r in receipts['reports']],[6,6,6,None])
            self.assertEqual([r['status'] for r in runs],['unconfirmed','completed','completed','completed'])
            result = stage_advice('Official',NOW,[ITEM],{},runs,receipts)
            self.assertEqual(result['rows'][0]['stages'],[dict(code='1-7',source='verified',until=None,amount=4,runs=3,
                             sessions=3,battles=6,unit=6,elapsed_ms=360000)])

    def test_terminal_seal_is_advisory_only_and_survives_reopening(self):
        fight = ('FightTimes',{'series':2,'sanity_cost':12})
        drop = dict(stage={'stageCode':'1-7'},stars=3,cur_times=2,drops=[{'itemId':ITEM,'quantity':3}],
                    stats=[{'itemId':ITEM,'addQuantity':3,'quantity':777}])
        def replay(*events, terminal=10002, requested='1-7'):
            with TemporaryDirectory() as folder:
                path = Path(folder)/'ledger.json'
                bus, p = EventBus(), profile()
                ledger = ExecutionLedger(path,bus,now=lambda:NOW)
                ledger.begin(p)
                ledger.bind(1,Row(type='Fight',task_id='f',params={'stage':requested}))
                ledger.dispatch_batch()
                def send(msg, **fields):
                    bus.publish(Row(type='maa.callback',detail={'message':msg,'details':dict(taskid=1,taskchain='Fight',**fields)}))
                send(10001)
                for what, details in events:
                    send(20003, what=what, details=details)
                self.assertNotIn('yield_unit',ledger.snapshot(p)['reports'][-1])
                send(terminal)
                ledger.check()
                saved = ExecutionLedger(path,EventBus()).snapshot(p)['reports'][-1]
                self.assertEqual(saved,ledger.snapshot(p)['reports'][-1])
                return saved.get('yield_unit'), ledger.earlier_fights_confirmed
        valid = ('StageDrops',drop)
        for requested, actual, expected in [('CE','CE-5',6),('AP','AP-1',6),('CA','CA-5',6),('LS','LS-6',6),
                                             ('SK','SK-2',6),('CE','CE-7',None),('CE','LS-5',None),
                                             ('CE-6','CE-5',None),('XX','XX-1',None),('CA','CA-01',None)]:
            stage = ('StageDrops', {**drop, 'stage':{'stageCode':actual}})
            self.assertEqual(replay(fight, stage, requested=requested),(expected, True))
        self.assertEqual(replay(fight,valid,fight,valid),(6,True))
        self.assertEqual(replay(fight,valid,terminal=10004),(None,False))
        self.assertEqual(replay(fight,valid,fight),(None,False))
        self.assertEqual(replay(fight,('StageDrops',{**drop,'stats':[]})),(None,False))
        self.assertEqual(replay(fight,valid,('StageQueueMissionCompleted',{'stage_code':'1-7'})),(None,True))
        self.assertEqual(replay(fight,valid,('FightTimes',{'series':2,'sanity_cost':18}),valid),(None,True))
        self.assertEqual(replay(fight,('StageDrops',{**drop,'stars':2}),fight,valid),(None,True))
        for patch in ({'stars':2},{'cur_times':1},{'cur_times':True},{'stage':{'stageCode':'1-70'}}):
            self.assertEqual(replay(fight,('StageDrops',{**drop,**patch})),(None,True))
        single = {k:v for k,v in drop.items() if k!='cur_times'}
        self.assertEqual(replay(fight,('StageDrops',single)),(None,True))
        self.assertEqual(replay(('FightTimes',{'series':1,'sanity_cost':6}),('StageDrops',single)),(6,True))
