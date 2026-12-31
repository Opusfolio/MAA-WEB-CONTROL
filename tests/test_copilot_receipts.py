import unittest

from app.copilot_receipts import CopilotReceipts, numbered_jobs
from app.models import AppendCall, EventRecord, RunnerStatus


class CopilotReceiptTest(unittest.TestCase):
    def setUp(self):
        self.status = RunnerStatus()
        self.listener = CopilotReceipts(self.status, 6, 2)

    def emit(self, msg, **fields):
        data = dict(taskchain='Copilot', taskid=6, subtask='ProcessTask')
        data.update(fields)
        self.listener.observe(EventRecord.now('maa.callback', '', detail={'message': msg, 'details': data}))

    def load(self, i):
        self.emit(20003, subtask='MultiCopilotTask', what='CopilotListLoadTaskFileSuccess', details={'id':i})

    def battle(self, **fields):
        for node in ('BattleStartAll', 'Copilot@StageDrops-Stars-3'):
            self.emit(20001, details={'task': node}, **fields)

    def test_no_numbering_for_single_other_modes_or_legacy(self):
        for rows in (None, [], [{}], [{'id': False}], [{'id': 1}], [{'id':0}, {'id':0}],
                     [{'id': i} for i in range(65)]):
            self.assertEqual(numbered_jobs(AppendCall(type='Copilot', task_id='cp', params={'copilot_list':rows})), 0)
        self.assertEqual(numbered_jobs(AppendCall(type='ParadoxCopilot', task_id='cp',
                                                  params={'copilot_list':[{'id':0}]})), 0)

    def test_terminal_before_settlement_and_foreign_events(self):
        self.load(0)
        self.battle()
        self.emit(10001)
        self.load(0)
        for wrong in ({'taskid': 5}, {'taskid': 6.0}, {'taskchain':'Fight'}, {'subtask':'BattleProcessTask'}):
            self.battle(**wrong)
        self.assertEqual(self.status.copilot_progress.phase, 'loaded')
        self.emit(10002)
        self.battle()
        self.assertEqual(self.status.copilot_progress.cleared, [])

    def test_missing_malformed_duplicate_or_out_of_order_id_stops_further_credit(self):
        for invalid in (None, True, -1, '1', 0, 2, []):
            self.setUp()
            self.emit(10001)
            self.load(0)
            self.battle()
            previous = self.status.copilot_progress
            self.load(invalid)
            self.load(1)
            self.battle()
            self.assertEqual(previous.phase, 'settled')
            self.assertEqual(self.status.copilot_progress.phase, 'unverified')
            self.assertEqual(self.status.copilot_progress.cleared, [1])
