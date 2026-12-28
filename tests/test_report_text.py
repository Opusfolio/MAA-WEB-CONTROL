"""Synthetic projections only; no adapters, stores or notification transports."""
import unittest
from copy import deepcopy

from app.report_text import anomaly_text, daily_text, quiet_text


DAY = '2024-02-29'
RUN_ID = 'e' * 32
PRIVATE = 'private\nhttps://example.invalid/secret'


def report(status='completed', **fields):
    row = dict(id=RUN_ID, source='scheduled', simulated=False, status=status, reason='', steps=[],
               day=DAY, identity='b' * 64, schedule={'profile_name': PRIVATE}, log=PRIVATE)
    return {**row, **fields}


class ReportTextTest(unittest.TestCase):
    def closed(self, body):
        self.assertIsInstance(body, str)
        self.assertLessEqual(len(body), 400)
        self.assertNotRegex(body, r'private|secret|https|b{64}|e{32}|30012|True|False|None')

    def test_only_canonical_game_day_and_distinguish_missing_from_empty(self):
        for day in (None, False, 20240229, [], '2023-02-29', '20240229', '2024-W09-4', DAY + '\n', PRIVATE):
            self.assertIsNone(daily_text({'day': day}))
        missing = daily_text(dict(day=DAY, runs=None, fight=None, recruit=None, infrast=None))
        self.closed(missing)
        self.assertIn('逐轮记录不可用', missing)
        self.assertIn('作战账本不可用', missing)
        self.assertNotIn('0 场', missing)
        empty = daily_text(dict(day=DAY, runs={'total': 0, 'completed': 0}, fight={'sessions': 0},
                                recruit={'confirm': 0}, infrast={'completed': 0}))
        self.assertIn('已完成 0/0', empty)
        self.assertIn('公招确认信号 0', empty)
        self.assertIn('无留存结算，场次和消耗未知', empty)
        self.assertNotIn('作战 0 场', empty)
        self.assertNotIn('理智 0', empty)

    def test_daily_retention_signals_and_partial_costs_not_names_or_future_plans(self):
        runs = dict(total=12, completed=3, partial=1, failed=2, interrupted=1, review=1, unconfirmed=2,
                    running=1, stopped=1, skipped=0, login_expired=3, login_recovered=2)
        fight = dict(sessions=2, battles=8, rounds=4, sanity=18, medicine=None, expiring_medicine=1, stone=0,
                     unknown=['medicine', 'sanity', PRIVATE], uncertain_rounds=True,
                     drops=[dict(name=PRIVATE, id='30012', quantity=123456)])
        data = dict(day=DAY, identity='b'*64, as_of=PRIVATE, schedule={'next': PRIVATE}, causes={PRIVATE: 1},
                    runs=runs, fight=fight, recruit=dict(confirm=4, truncated=True), infrast={'completed': 5})
        before = deepcopy(data)
        body = daily_text(data)
        self.closed(body)
        self.assertEqual(data, before)
        for signal in (DAY, '非模拟轮次', '已完成 3/12', '部分失败 1', '失败 2', '中断 1', '待核 3', '进行中 1',
                       '定时登录失效 3', '受阻项恢复 2', '基建完成 5 步', '公招确认信号 4', '截断', '作战 8 场',
                       '结算待核', '已知小计', '理智 至少 18', '药剂 未知', '临期药 1', '源石 0', '留存', '跨日'):
            self.assertIn(signal, body)
        self.assertNotRegex(body, '下一|123456|录用')

    def test_numbers_are_never_coerced_or_unbounded(self):
        for bad in (True, 4.5, '123456', PRIVATE, -1, 2**31, [], {}):
            row = dict(day=DAY, runs=dict(total=bad, completed=bad, review=bad, unconfirmed=1, clock_conflicts=bad),
                       fight=dict(battles=bad, medicine=bad, sanity=bad, unknown=['sanity']),
                       recruit=dict(confirm=bad), infrast=dict(completed=bad))
            body = daily_text(row)
            self.closed(body)
            self.assertIn('已完成 未知/未知', body)
            self.assertIn('待核 未知', body)
            self.assertNotRegex(body.replace(DAY, ''), r'\d')

    def test_widest_allowed_counts_keep_scope_note_and_uncertainty(self):
        fields = 'total completed partial failed interrupted running stopped skipped login_expired login_recovered'
        runs = dict(dict.fromkeys(fields.split(), 200), review=100, unconfirmed=100, clock_conflicts=200)
        costs = ['medicine', 'expiring_medicine', 'sanity', 'stone']
        fight = dict(dict.fromkeys(costs, 2**31 - 1), sessions=1, battles=2**31 - 1, unknown=costs,
                     uncertain_rounds=True)
        body = daily_text(dict(day=DAY, runs=runs, fight=fight, recruit=dict(confirm=2**31 - 1, truncated=True),
                               infrast=dict(completed=100_000)))
        self.closed(body)
        self.assertIn('时间待核 200 轮', body)
        self.assertIn('结算待核', body)
        self.assertIn('跨日作战按结算日', body)

    def test_ignore_nonterminal_simulated_normal_skipped_and_ordinary_stops(self):
        missing = dict(kind='Fight', status='unconfirmed', reason='missing_receipt')
        for row in (None, {}, report(), report('stopped', reason='stopped', steps=[missing]),
                    report('skipped'), report('running', reason='timeout'), report(PRIVATE),
                    *(report('failed', simulated=v) for v in (True, 0, None))):
            self.assertIsNone(anomaly_text(row, None))
        self.assertIsNone(anomaly_text(report('running'), dict(run_id=RUN_ID, fights=[{'uncertain_rounds': True}])))

    def test_explicit_recovery_and_second_expiry(self):
        recovered = dict(kind='Fight', reason='login_expired', status='recovered')
        lost = dict(recovered, status='unconfirmed')
        self.assertIsNone(anomaly_text(report(steps=[recovered]), None))
        body = anomaly_text(report('partial', steps=[recovered, lost]), None)
        self.closed(body)
        self.assertIn('定时登录失效', body)
        self.assertIn('未见恢复回执', body)
        self.assertNotIn('定时', anomaly_text(report('failed', source='manual', steps=[lost]), None))
        self.assertNotIn('登录失效', anomaly_text(report('failed', steps=[recovered], reason='timeout'), None))

    def test_room_warnings_and_unresolved_process_independent_of_overall_success(self):
        room = dict(issues=[], operators=PRIVATE, kept='candidates_low_mood', confirms=0)
        process = dict(facility=PRIVATE, errors=3, recovered=3)
        step = dict(kind='Infrast', status='completed', infrast=dict(rooms=[room], process=[process]))
        row = report(steps=[step] * 500)
        for bad in (3, True, -1, '0', None):
            process['recovered'] = bad
            self.assertIsNone(anomaly_text(row, None))
        process['recovered'] = 2
        self.assertIn('基建流程异常', anomaly_text(row, None))
        room['issues'] = ['staff', 'group', 'product', PRIVATE]
        before = deepcopy(row)
        body = anomaly_text(row, None)
        self.assertEqual(row, before)
        self.closed(body)
        self.assertEqual(body.count('基建房间异常'), 1)
        self.assertIn('基建流程异常', body)
        self.assertIn('人手不足', body)
        process['recovered'] = 3
        self.assertIn('基建房间异常', anomaly_text(row, None))

    def test_only_same_run_settlement_evidence_not_missing_cost_or_partial_drops(self):
        segment = dict(partial=True, sanity_known=False, stage=PRIVATE, drops=[dict(name=PRIVATE)])
        receipts = dict(run_id=RUN_ID, fights=[segment], omitted=1)
        for flag in (False, 1, PRIVATE):
            segment['uncertain_rounds'] = flag
            self.assertIsNone(anomaly_text(report(), receipts))
        segment['uncertain_rounds'] = True
        for key in (None, '', 'f' * 32):
            self.assertIsNone(anomaly_text(report(id=key), receipts))
            self.assertIsNone(anomaly_text(report(), dict(receipts, run_id=key)))
        self.assertIsNone(anomaly_text(report(id=None), dict(receipts, run_id=None)))
        body = anomaly_text(report(), receipts)
        self.closed(body)
        self.assertIn('作战结算待核', body)

    def test_terminal_evidence_without_invented_causes_or_end_time(self):
        for status, reason, signal in [('review', 'disconnected', '连接中断'), ('failed', 'connect', '连接'),
                                       ('review', 'timeout', '超时'), ('partial', 'post_action', '后置操作'),
                                       ('failed', 'insufficient', '库存目标未达标'),
                                       ('interrupted', 'interrupted', '中断'), ('unconfirmed', PRIVATE, '待核')]:
            body = anomaly_text(report(status, reason=reason, ended_at=None), None)
            self.closed(body)
            self.assertIn(signal, body)
            self.assertNotRegex(body, '网络|游戏|封禁')
        for kind in ('Depot', 'OperBox', 'OperProgress'):
            step = dict(kind=kind, status='unconfirmed', reason='missing_receipt')
            body = anomaly_text(report('partial', reason='task_error', steps=[step]), None)
            self.assertIn('识别缺少回执', body)

    def test_quiet_hint_uses_watch_threshold_and_closed_kinds_only(self):
        hint = dict(run_id=RUN_ID, kind='Infrast', order=1, attempt=1, quiet_seconds=1260,
                    threshold_seconds=1200, samples=8, p90_seconds=421, detail=PRIVATE)
        for kind in ('StartUp', 'Fight', 'Infrast', 'Recruit', 'Mall', 'Award', 'CloseDown'):
            body = quiet_text(dict(hint, kind=kind, quiet_seconds=3600, threshold_seconds=3600))
            self.closed(body)
            self.assertIn('不代表卡死', body)
        self.assertIn('基建\n连续 21 分钟', quiet_text(hint))
        for changes in (dict(kind='Custom'), dict(kind=PRIVATE), dict(kind=[]), dict(quiet_seconds=1199),
                        dict(quiet_seconds=2**31), dict(quiet_seconds='1260'), dict(quiet_seconds=1260.0),
                        dict(threshold_seconds=True), dict(threshold_seconds=0), dict(threshold_seconds=None)):
            self.assertIsNone(quiet_text(dict(hint, **changes)))
