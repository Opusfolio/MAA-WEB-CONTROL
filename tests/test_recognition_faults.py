"""Offline receipt, restart and publication faults with synthetic callbacks only."""
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

from app.events import EventBus
from app.execution_ledger import ExecutionLedger, profile_identity
from app.models import AppendCall, PostAction, Profile, TaskDefinition
from app.run_reports import RunReports, read_run_history
from app.runner import MaaRunnerService
from app.tools_state import read_tools_state, record_depot
from test_tracked_runner import CallbackAdapter


class RecognitionFaults(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.clock = datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc)
        self.events = EventBus()
        self.adapter = CallbackAdapter(self.events)
        self.profile = Profile(name='synthetic', tasks=[TaskDefinition(
            id='scan', type='UserDataUpdate', params={'trigger_interval': 'Daily', 'update_oper_box': False})])
        self.identity = profile_identity(self.profile)
        self.path = self.root / 'run_history.json'

    def runner(self, publish=True):
        self.ledger = ExecutionLedger(self.root / 'ledger.json', self.events, now=lambda: self.clock,
                                      tools_root=self.root if publish else None)
        return MaaRunnerService(self.adapter, self.events, ledger=self.ledger)

    def latest(self):
        return read_run_history(self.path.read_bytes())[0]

    async def test_restart_between_terminal_and_batch_return(self):
        reports = RunReports(self.path, self.events)
        call = AppendCall(task_id='tool-operbox', type='OperBox', params={})
        reports.begin('a' * 32, self.identity, '2026-01-01', [call], source='tool', simulated=False)
        reports.appending(call)
        reports.bound(await self.adapter.append_task(call), call)
        reports.dispatch()
        self.adapter.emit(10001, 1)
        self.adapter.emit(10002, 1)
        row = RunReports(self.path, EventBus()).snapshot(self.identity)['runs'][0]
        self.assertEqual((row['status'], row['steps'][0]['status']), ('interrupted', 'unconfirmed'))

    async def test_exception_after_terminal_never_confirms_roster(self):
        runner = self.runner()
        original = self.adapter.start

        async def interrupted(wait=True):
            await original(wait)
            raise RuntimeError('synthetic interruption')

        self.adapter.start = interrupted
        self.profile.tasks[0].params = {'update_depot': False, 'update_oper_box': True}
        await runner.run(self.profile)
        await runner.wait_for_completion()
        self.assertEqual(self.latest()['steps'][0]['status'], 'unconfirmed')

    async def test_native_only_interval_is_not_roster_evidence(self):
        runner = self.runner(publish=False)
        self.profile.tasks[0].params = {'trigger_interval': 'Daily', 'update_depot': False}
        await runner.run(self.profile)
        await runner.wait_for_completion()
        self.assertIn('scan', self.ledger.snapshot(self.profile)['userdata'])
        self.assertEqual(self.latest()['steps'][0]['status'], 'unconfirmed')

    async def test_tool_roster_upgrade_persisted_before_run_closes(self):
        runner = self.runner()
        observed = []

        async def roster(wait=True):
            key, _ = self.adapter.queue.pop()
            owned = [{'id': 'a', 'name': '甲', 'own': True}]
            self.adapter.emit(10001, key)
            self.adapter.emit(20003, key, what='OperBoxInfo', details={
                'done': True, 'own_opers': owned, 'all_opers': owned})
            self.adapter.emit(10002, key)
            observed.append(self.latest()['steps'][0]['status'])
            return True

        finish = runner.reports.finish

        def before_finish(*args, **kwargs):
            observed.append(self.latest()['steps'][0]['status'])
            finish(*args, **kwargs)

        self.adapter.start = roster
        runner.reports.finish = before_finish
        await runner.run_external(self.profile, AppendCall(task_id='tool-operbox', type='OperBox', params={}))
        await runner.wait_for_completion()
        self.assertEqual(observed, ['unconfirmed', 'completed'])
        self.assertIn('operbox', read_tools_state(self.root, identity=self.identity))
        self.assertEqual(self.latest()['status'], 'completed')
        self.profile.tasks[0].params['update_oper_box'] = True
        preview = runner.preview(self.profile, at=self.clock)
        self.assertEqual([row['status'] for row in preview['rows']], ['ready', 'skipped'])

    async def test_roster_saved_but_interval_write_failed_retries_and_reports_storage_error(self):
        runner = self.runner()

        async def recognize(wait=True):
            key, _ = self.adapter.queue.pop()
            owned = [{'id': 'a', 'name': '甲', 'own': True}]
            self.adapter.emit(10001, key)
            self.adapter.emit(20003, key, what='OperBoxInfo', details={
                'done': True, 'own_opers': owned, 'all_opers': owned})
            self.adapter.emit(10002, key)
            return True

        self.adapter.start = recognize
        with patch('app.execution_ledger._replace_bytes', side_effect=OSError):
            await runner.run_external(self.profile, AppendCall(task_id='tool-operbox', type='OperBox', params={}))
            self.assertEqual((await runner.wait_for_completion()).state, 'Failed')
        self.assertIn('operbox', read_tools_state(self.root, identity=self.identity))
        self.assertNotIn('userdata_sync', self.ledger.snapshot(self.profile))
        self.assertEqual(self.latest()['steps'][0]['reason'], 'storage_error')
        self.profile.tasks[0].params['update_oper_box'] = True
        self.assertEqual([r['status'] for r in runner.preview(self.profile, at=self.clock)['rows']], ['ready', 'ready'])

    @staticmethod
    def scan_logs(runner):
        return [entry["content"] for card in runner._logs.cards() for entry in card["items"]
                if "下个周期" in entry["content"] or "均未勾选" in entry["content"]]

    async def test_unselected_scans_are_not_reported_as_recent_successes(self):
        runner = self.runner()
        self.profile.tasks[0].params['update_depot'] = False
        preview = runner.preview(self.profile, at=self.clock)['rows'][0]
        self.assertEqual(preview['status'], 'skipped')
        self.assertIn('均未勾选', preview['detail'])
        self.assertNotIn('已更新', preview['detail'])
        with patch.object(self.adapter, 'connect') as connect:
            await runner.run(self.profile)
            self.assertEqual((await runner.wait_for_completion()).state, 'Stopped')
            connect.assert_not_awaited()
        self.assertEqual(self.scan_logs(runner), [preview['detail'] + '。'])

    async def test_missing_depot_payload_warns_and_holds_device_action_until_a_confirmed_retry(self):
        runner = self.runner()
        runner.set_post_action(PostAction(type="stop_redroid"))
        runner._execute_post_action = AsyncMock(return_value=None)
        self.adapter.depot_data = False
        await runner.run(self.profile)
        status = await runner.wait_for_completion()
        self.assertEqual(status.state, 'Partial')
        self.assertIn('仓库识别', status.last_error)
        self.assertEqual(self.latest()['status'], 'partial')
        self.assertEqual(self.latest()['steps'][0]['reason'], 'missing_receipt')
        self.assertTrue(any(e.type == 'runner.completed_with_errors' for e in self.events.recent()))
        self.assertFalse(any(e.type == 'runner.completed' for e in self.events.recent()))
        runner._execute_post_action.assert_not_awaited()
        self.adapter.depot_data = True
        await runner.run(self.profile)
        self.assertEqual((await runner.wait_for_completion()).state, 'Completed')
        self.assertEqual(self.latest()['status'], 'completed')
        runner._execute_post_action.assert_awaited_once()

    async def test_both_missing_scan_results_are_named_once(self):
        runner = self.runner()
        self.adapter.depot_data = False
        self.profile.tasks[0].params['update_oper_box'] = True
        await runner.run(self.profile)
        status = await runner.wait_for_completion()
        self.assertEqual(status.state, 'Partial')
        self.assertEqual(status.last_error.count('仓库识别'), 1)
        self.assertEqual(status.last_error.count('干员箱识别'), 1)
        self.assertEqual([s['status'] for s in self.latest()['steps']], ['unconfirmed'] * 2)

    async def test_partial_success_only_retries_missing_kind_then_skips_before_connection(self):
        runner = self.runner()
        self.profile.tasks[0].params['update_oper_box'] = True
        await runner.run(self.profile)
        status = await runner.wait_for_completion()
        self.assertEqual(status.state, 'Partial')
        self.assertIn('干员箱识别', status.last_error)
        self.assertNotIn('仓库识别', status.last_error)
        self.assertEqual(self.adapter.batches, [['Depot', 'OperBox']])
        self.assertEqual(list(self.ledger.snapshot(self.profile)['userdata_sync']), ['Depot'])
        self.assertNotIn('scan', self.ledger.snapshot(self.profile).get('userdata', {}))
        self.assertEqual([r['status'] for r in runner.preview(self.profile, at=self.clock)['rows']], ['skipped', 'ready'])

        async def roster(wait=True):
            self.assertEqual([call.type for _, call in self.adapter.queue], ['OperBox'])
            key, _ = self.adapter.queue.pop()
            owned = [{'id': 'a', 'name': '甲', 'own': True}]
            self.adapter.emit(10001, key)
            self.adapter.emit(20003, key, what='OperBoxInfo', details={
                'done': True, 'own_opers': owned, 'all_opers': owned})
            self.adapter.emit(10002, key)
            return True

        self.adapter.start = roster
        await runner.run(self.profile)
        await runner.wait_for_completion()
        self.assertEqual(self.scan_logs(runner), ['跳过仓库识别：本游戏日已更新，下个周期从区服时间 2026-12-23 04:00 开始。'])
        self.assertEqual(set(self.ledger.snapshot(self.profile)['userdata_sync']), {'Depot', 'OperBox'})
        self.assertEqual([r['status'] for r in runner.preview(self.profile, at=self.clock)['rows']], ['skipped', 'skipped'])
        self.profile.tasks[0].id = 'copy'
        with patch.object(self.adapter, 'connect') as connect, patch.object(runner, '_execute_post_action') as post:
            await runner.run(self.profile)
            self.assertEqual((await runner.wait_for_completion()).state, 'Stopped')
            connect.assert_not_awaited()
            post.assert_not_awaited()
        self.assertEqual([s['reason'] for s in self.latest()['steps']], ['not_due', 'not_due'])
        self.assertEqual(self.scan_logs(runner), [
            f'跳过{target}识别：本游戏日已更新，下个周期从区服时间 2026-12-23 04:00 开始。'
            for target in ('仓库', '干员箱')])

    async def test_combined_scans_recheck_previous_receipt_but_every_time_still_runs(self):
        runner = self.runner()
        second = self.profile.tasks[0].model_copy(deep=True)
        second.id = 'second'
        second.params['trigger_interval'] = 'Weekly'
        always = second.model_copy(deep=True)
        always.id = 'always'
        always.params['trigger_interval'] = 'EveryTime'
        self.profile.tasks.extend([second, always])
        await runner.run(self.profile)
        await runner.wait_for_completion()
        self.assertEqual([c.task_id for c in self.adapter.calls], ['scan:depot', 'always:depot'])
        self.assertEqual(self.latest()['steps'][1]['reason'], 'not_due')
        self.assertEqual(self.scan_logs(runner), ['跳过仓库识别：本周已更新，下个周期从区服时间 2026-12-28 04:00 开始。'])

    async def test_external_depot_storage_failure(self):
        runner = self.runner()
        with patch('app.execution_ledger.record_depot', return_value=False):
            await runner.run_external(self.profile, AppendCall(task_id='tool-depot', type='Depot', params={}))
            status = await runner.wait_for_completion()
        self.assertEqual(status.state, 'Failed')
        self.assertEqual(self.latest()['steps'][0]['reason'], 'storage_error')

    async def test_remote_recruit_writer_error_is_not_a_missing_native_receipt(self):
        runner = self.runner()
        call = AppendCall(task_id='tool-recruit_calc', type='Recruit', params={'confirm': [-1]})

        async def recognize(wait=True):
            key, _ = self.adapter.queue.pop()
            self.adapter.emit(10001, key)
            self.adapter.emit(20003, key, what='RecruitTagsDetected', details={'tags': ['治疗']})
            self.adapter.emit(20003, key, what='RecruitResult', details={
                'tags': ['治疗'], 'level': 4, 'result': [{'level': 4, 'tags': ['治疗'],
                    'opers': [{'name': '甲', 'id': 'a', 'level': 4}]}]})
            self.adapter.emit(10002, key)
            return True

        self.adapter.start = recognize
        with patch('app.execution_ledger.record_recognition', side_effect=OSError) as write:
            await runner.run_external(self.profile, call, remote=True)
            status = await runner.wait_for_completion()
        write.assert_called_once()
        self.assertEqual(status.state, 'Failed')
        step = self.latest()['steps'][0]
        self.assertEqual((step['status'], step['reason']), ('failed', 'storage_error'))
        self.assertEqual(read_tools_state(self.root, identity=self.identity), {})

    async def check_publication(self, *, publish=True, failure=None):
        runner = self.runner(publish)
        if failure:
            writer = self.enterContext(patch('app.execution_ledger.record_depot', **failure))
        await runner.run(self.profile)
        status = await runner.wait_for_completion()
        restored = ExecutionLedger(self.ledger.path, EventBus())
        self.assertEqual(restored.confirmed_inventory(self.profile)[0], {'30011': 2, '30012': 1})
        row = self.latest()
        step = row['steps'][0]
        marked = 'scan' in restored.snapshot(self.profile).get('userdata', {})
        self.assertEqual('Depot' in restored.snapshot(self.profile).get('userdata_sync', {}), not failure)
        if failure:
            writer.assert_called_once()
            self.assertEqual(status.state, 'Partial')
            self.assertIn('仓库识别', status.last_error)
            self.assertIn('写入失败', status.last_error)
            self.assertEqual((row['status'], step['status'], step['reason'], marked),
                             ('partial', 'failed', 'storage_error', False))
            self.assertTrue(status.last_error)
        else:
            self.assertEqual((row['status'], step['status'], marked), ('completed', 'completed', True))

    async def test_depot_writer_raises(self):
        await self.check_publication(failure={'side_effect': OSError})

    async def test_depot_writer_refuses(self):
        await self.check_publication(failure={'return_value': False})

    async def test_failed_history_retains_previous_until_new_explicit_success(self):
        self.assertTrue(record_depot(self.root, self.identity, 'previous', {'30011': 99}, '2000-01-01T00:00:00Z'))
        runner = self.runner()
        with patch('app.tools_state._save', side_effect=OSError):
            await runner.run(self.profile)
            await runner.wait_for_completion()
        self.assertEqual(self.adapter.starts, 1)
        self.assertEqual(read_tools_state(self.root, identity=self.identity)['depot']['items'][0]['count'], 99)
        self.assertNotIn('scan', self.ledger.snapshot(self.profile).get('userdata', {}))
        self.assertEqual(self.latest()['steps'][0]['reason'], 'storage_error')
        await runner.run(self.profile)
        await runner.wait_for_completion()
        self.assertEqual(self.adapter.starts, 2)
        snapshot = read_tools_state(self.root, identity=self.identity)['depot']
        self.assertEqual(snapshot['items'][0]['count'], 2)
        self.assertEqual(snapshot['previous']['items'][0]['count'], 99)
        self.assertIn('scan', self.ledger.snapshot(self.profile)['userdata'])
        self.assertEqual([item['status'] for item in read_run_history(self.path.read_bytes())], ['completed', 'partial'])

    async def test_depot_writer_not_configured(self):
        await self.check_publication(publish=False)

    async def test_depot_writer_succeeds(self):
        await self.check_publication()
