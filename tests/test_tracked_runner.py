import asyncio
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

from app.events import EventBus
from app.execution_ledger import ExecutionLedger, profile_identity
from app.manual_queue import prepare_manual
from app.manual_review import ManualPlanChanged, ManualReview
from app.models import AppendCall, EventRecord, PostAction, Profile, TaskDefinition
from app.run_safety import ConfirmationRequired, check_scheduled_profile
from app.runner import DryRunMaaAdapter, MaaRunnerService
from app.storage import ProfileStore
from app.tools_state import save_yituliu


class CallbackAdapter:
    supports_switch_receipts = True

    def __init__(self, events):
        self.events = events
        self.calls = []
        self.queue = []
        self.starts = 0
        self.completed = set()
        self.batches = []
        self.is_connected = False
        self.task_chain_status = "Completed"
        self.depot_ok = True
        self.depot_data = True
        self.fight_drops = 0
        self.stop_calls = 0

    async def connect(self, profile):
        self.is_connected = True
        return True

    async def append_task(self, call):
        self.calls.append(call)
        core_id = len(self.calls)
        self.queue.append((core_id, call))
        return core_id

    def emit(self, message, core_id, **outer):
        if message == 10002:
            self.completed.add(core_id)
        outer.setdefault("taskchain", self.calls[core_id - 1].type)
        self.events.publish(EventRecord.now("maa.callback", "", detail={"message": message, "details": {"taskid": core_id, **outer}}))

    def task_completed(self, task_id):
        return task_id in self.completed

    async def start(self, wait=True):
        self.starts += 1
        self.completed.clear()
        self.batches.append([call.type for _, call in self.queue])
        self.task_chain_status = "Completed"
        for core_id, call in self.queue:
            self.emit(10001, core_id)
            if call.type == "Depot":
                if self.depot_data:
                    self.emit(20003, core_id, what="DepotInfo", details={"done": True, "data": {"30011": 2, "30012": 1}})
                self.emit(10002 if self.depot_ok else 10000, core_id)
                if not self.depot_ok:
                    self.task_chain_status = "Failed"
            elif call.type == "Mall":
                for flag, node in [('visit_friends','VisitLimited'),('credit_fight','Copilot@StageDrops-Stars-3')]:
                    if call.params.get(flag):
                        self.emit(20002, core_id, subtask='ProcessTask', details={'task':node})
                self.emit(10002, core_id)
            elif call.type == "Fight":
                item_id = next(iter(call.params.get("drops", {"30011": 1})))
                self.emit(20003, core_id, what="StageDrops", details={
                    "stage": {"stageCode": call.params.get("stage", "1-7")},
                    "drops": [{"itemId": item_id, "quantity": self.fight_drops}],
                    "stats": [{"itemId": item_id, "quantity": 999, "addQuantity": self.fight_drops}],
                })
                self.emit(10002, core_id)
            else:
                self.emit(10002, core_id)
        self.queue.clear()
        return True

    async def stop(self):
        self.stop_calls += 1
        self.queue.clear()
        return True


CONTEXT = {"items": {}, "known_stages": {"1-7", "CE-6"}, "open_stages": {"1-7"},
           "activity_open": False, "resource_open": False}


class TrackedRunnerTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.events = EventBus()
        self.ledger = ExecutionLedger(Path(self.temp.name) / "ledger.json", self.events)
        self.adapter = CallbackAdapter(self.events)
        self.runner = MaaRunnerService(self.adapter, self.events, ledger=self.ledger)

    async def run_profile(self, tasks):
        with patch("app.runner.inventory_context", return_value=CONTEXT):
            await self.runner.run(Profile(name="daily", tasks=tasks))
            return await self.runner.wait_for_completion()

    def inventory_task(self, **params):
        return TaskDefinition(id="stock", type="DepotMaintain", params={
            "targets": [{"item_id": "30011", "quantity": 10, "stage": "1-7"},
                        {"item_id": "30012", "quantity": 8, "stage": "1-7", "use_medicine": True, "medicine": 2, "use_stone": True, "stone": 3}],
            **params,
        })

    def history(self, name='daily'):
        return self.runner.reports.snapshot(profile_identity(Profile(name=name)))['runs']

    async def test_history_correlates_schedule_compiled_steps_and_reports_without_account_or_task_parameters(self):
        profile = Profile(name='daily', tasks=[TaskDefinition(id='private-id',name='private label', type='Fight',
                                                               params={'stage':'1-7', 'times':3})])
        slot = {'slot':2, 'time':'12:08', 'mode':'snapshot', 'force':False, 'once':True}
        self.adapter.fight_drops = 1
        initial = await self.runner.run(profile, schedule=slot)
        self.assertEqual(self.history()[0]['status'],'running')
        slot['mode'] = 'follow'
        await self.runner.wait_for_completion()
        row = self.history()[0]
        self.assertEqual(row['status'],'completed')
        self.assertEqual(row['source'],'scheduled')
        self.assertEqual(row['schedule']['mode'],'snapshot')
        self.assertEqual(row['id'],initial.run_id)
        self.assertEqual(self.ledger.snapshot(profile)['reports'][0]['run_id'],initial.run_id)
        self.assertNotIn('private', self.runner.reports.path.read_text())
        self.assertEqual(self.history('other'), [])
        for kwargs, expected in (({},'queue'),({'context_profile':profile},'single'),({'remote':True},'remote')):
            await self.runner.run(profile, **kwargs)
            await self.runner.wait_for_completion()
            self.assertEqual(self.history()[0]['source'],expected)
        for kind, source in [('Award','tool'),('Copilot','copilot'),('Custom','remote')]:
            await self.runner.run_external(profile, AppendCall(type=kind, task_id='external', params={}),remote=source=='remote')
            await self.runner.wait_for_completion()
            self.assertEqual(self.history()[0]['source'],source)
            self.assertEqual(self.history()[0]['status'],'completed')
        self.assertEqual(len({r['id'] for r in self.history()}),7)

    async def test_only_active_claims_are_recorded_and_no_scan_or_dry_run_can_invent_evidence(self):
        task = TaskDefinition(type='UserDataUpdate', id='u',params={'update_oper_box':False})
        profile = Profile(name='daily', tasks=[task])
        self.runner.preview(profile)
        self.assertFalse(self.runner.reports.path.exists())
        self.adapter.depot_data = False
        await self.run_profile([task])
        self.assertEqual(self.history()[0]['status'],'unconfirmed')
        self.assertEqual(self.history()[0]['steps'][0]['reason'],'missing_receipt')
        self.adapter.emit = lambda *args,**kwargs:None
        self.assertEqual((await self.run_profile([TaskDefinition(type='Award',id='a')])).state,'Completed')
        self.assertEqual(self.history()[0]['status'],'unconfirmed')
        self.runner.set_adapter(DryRunMaaAdapter())
        await self.run_profile([TaskDefinition(type='Award',id='a')])
        self.assertTrue(self.history()[0]['simulated'])
        self.assertEqual(self.history()[0]['reason'],'simulated')

    async def test_report_write_failure_does_not_modify_guard_or_trigger_replay(self):
        with patch('app.run_reports._replace_bytes',side_effect=OSError('private path')):
            self.assertEqual((await self.run_profile([TaskDefinition(type='Award',id='a')])).state,'Completed')
        self.assertFalse(self.runner.reports.available)
        self.assertNotIn('private path',str(self.events.recent()))
        self.assertEqual(self.adapter.starts,1)
        self.assertFalse(self.runner.guard.blocked)

    async def test_ordinary_profile_preserves_one_native_queue(self):
        status = await self.run_profile([TaskDefinition(id="award", type="Award"), TaskDefinition(id="recruit", type="Recruit")])
        self.assertEqual(status.state, "Completed")
        self.assertEqual(self.adapter.starts, 1)
        self.assertEqual([call.type for call in self.adapter.calls], ["Award", "Recruit"])

    async def test_core_disabled_routines_cannot_trigger_a_connection_or_post_action(self):
        self.runner._execute_post_action = AsyncMock()
        status = await self.run_profile([TaskDefinition(id=k, type=k, params={'enable':False}) for k in ('Mall','Award')])
        self.assertEqual(status.state,'Stopped')
        self.assertFalse(self.adapter.is_connected or self.adapter.calls)
        self.runner._execute_post_action.assert_not_awaited()

    async def test_later_shops_use_confirmed_daily_nodes_not_preflight_flags(self):
        params = dict(shopping=True, credit_fight=True, mall_fight_once=True, visit_once=True, select_formation=2)
        tasks = [TaskDefinition(id=key,type='Mall',params=params) for key in ('morning','evening')]
        self.adapter._core_dir = Path(self.temp.name)
        status = await self.run_profile(tasks)
        self.assertEqual((status.state,self.adapter.batches), ('Completed',[['Mall'],['Mall']]))
        for index,call in enumerate(self.adapter.calls):
            for flag in ('credit_fight','visit_friends'):
                self.assertEqual(call.params[flag],not index)
            self.assertTrue(call.params['shopping'])
            self.assertEqual(call.params['formation_index'],2)
            self.assertFalse(any(k.endswith('_once') or k.startswith('_') for k in call.params))
            self.assertEqual(tasks[index].params,params)
        self.assertEqual([r['seen'] for r in self.ledger.snapshot(Profile(name='daily'))['routine_receipts']],
                         [['visit_friends','credit_fight'],[]])

    async def test_mall_only_guard_uses_original_fight_and_requires_unchanged_account_identity(self):
        self.adapter._core_dir = Path(self.temp.name)
        profile = Profile(name='daily',tasks=[TaskDefinition(id='m',type='Mall',params={'credit_fight':True})])
        full = profile.model_copy(deep=True)
        full.tasks.append(TaskDefinition(id='f',type='Fight',params={'stage_plan':['当前/上次']}))
        changed = profile.model_copy(deep=True)
        changed.adb.address = 'localhost:9876'
        with self.assertRaisesRegex(ValueError,'核实并保存'):
            await self.runner.run(changed,context_profile=full)
        with self.assertRaisesRegex(ValueError,'信用收支'):
            await self.runner.run_external(full,AppendCall(task_id='m',type='Mall',params={}))
        self.assertFalse(self.adapter.is_connected)
        self.assertIn('范围外',str(self.runner.preview(profile,context_profile=full)['warnings']))
        self.assertFalse(self.ledger.path.exists())
        await self.runner.run(profile,context_profile=full)
        self.assertEqual((await self.runner.wait_for_completion()).state,'Completed')
        call, = self.adapter.calls
        self.assertFalse(call.params['credit_fight'])
        self.assertTrue(call.params['shopping'] and profile.tasks[0].params['credit_fight'])

    async def test_custom_shift_is_checked_after_previous_batch_and_drained_before_next(self):
        root = Path(self.temp.name)
        self.adapter._core_dir = root
        document = {"plans":[{"rooms":{"trading":[{"skip":True}]}},{"rooms":{"trading":[{}]}}]}
        shift = TaskDefinition(id="base", type="Infrast", params={"mode":10000,"facility":["Trade"],
                               "inline_plan":document,"plan_mode":"rotate"})
        tasks = [TaskDefinition(id="before", type="Award"), shift, TaskDefinition(id="after", type="Award")]
        original = self.adapter.append_task
        paths = []

        async def observe(native):
            if native.type == 'Infrast':
                self.assertTrue(native.params.keys().isdisjoint({'inline_plan','plan_mode','_shift_review'}))
                path = Path(native.params['filename'])
                self.assertEqual(json.loads(path.read_bytes()),document)
                paths.append(path)
            return await original(native)

        self.adapter.append_task = observe
        for i in (0,1):
            result = await self.run_profile(tasks)
            self.assertEqual(result.state,'Completed')
            self.assertEqual(self.adapter.batches[-3:],[['Award'],['Infrast'],['Award']])
            self.assertFalse(paths[-1].exists())
            self.assertEqual(self.adapter.calls[-2].params['plan_index'],i)
        self.assertEqual(shift.params['inline_plan'],document)
        self.assertNotIn('filename',shift.params)

    async def test_infrast_chain_completion_does_not_mask_missing_dorm_and_failed_assistant(self):
        self.adapter._core_dir = Path(self.temp.name)
        rooms = {"dormitory": [{"autofill": True}] * 4}
        shift = TaskDefinition(id="shift", type="Infrast", params={
            "mode": 10000, "facility": ["Dorm", "AssistantChange"], "plan_mode": "fixed",
            "inline_plan": {"plans": [{"rooms": rooms}]}, "plan_index": 0})
        results = []
        self.runner.set_run_event_callback(lambda name, payload: results.append(name))
        emit = self.adapter.emit
        for ok in (False, True):
            def replay(message, key, **outer):
                if message == 10002 and self.adapter.calls[key - 1].type == 'Infrast':
                    dorm, assistant = 'InfrastDormTask', 'InfrastAssistantChangeTask'
                    emit(20001, key, subtask=dorm)
                    for i in range(4):
                        for event in ('EnterFacility', 'CustomInfrastRoomOperators', 'InfrastConfirmButton'):
                            if ok or i < 3 or event != 'InfrastConfirmButton':
                                emit(20003, key, what=event, subtask=dorm, details={'facility': 'Dorm', 'index': i})
                    emit(20000, key, subtask='ProcessTask')
                    emit(20002, key, subtask=dorm)
                    emit(20001, key, subtask=assistant)
                    if ok:
                        for event in ('EnterFacility', 'InfrastConfirmButton'):
                            emit(20003, key, what=event, subtask=assistant, details={'facility': 'Control', 'index': 0})
                    emit(20002 if ok else 20000, key, subtask=assistant)
                emit(message, key, **outer)

            self.adapter.emit = replay
            result = await self.run_profile([shift, TaskDefinition(id='after', type='Award')])
            history = self.history()[0]
            first, second = history['steps']
            self.assertEqual(second['status'], 'completed')
            self.assertEqual(result.state, 'Completed' if ok else 'Partial')
            self.assertEqual(history['status'], 'completed' if ok else 'partial')
            self.assertEqual(first['status'], 'completed' if ok else 'failed')
            self.assertEqual(results[-1], 'complete' if ok else 'completed_with_errors')
            if not ok:
                self.assertIn('宿舍 4', result.last_error)
                self.assertIn('更换助理失败', result.last_error)
                self.assertEqual(first['infrast']['assistant'], 'failed')
                self.assertNotIn('complete', results)
            else:
                self.assertFalse(result.last_error)

    async def test_resource_changed_while_waiting_aborts_before_append(self):
        folder = Path(self.temp.name) / 'resource/custom_infrast'
        folder.mkdir(parents=True)
        path = folder / 'choice.json'
        path.write_bytes(b'{"plans":[{"rooms":{}}]}')
        shift = TaskDefinition(id='base',type='Infrast',params={'mode':10000,'facility':['Trade'],'filename':path.name})
        original = self.adapter.start

        async def replace(wait=True):
            path.write_bytes(b'{"plans":[{"rooms":{"trading":[{}]}}]}')
            return await original(wait=wait)

        self.adapter.start = replace
        with patch('app.runner.resolve_maa_root',return_value=Path(self.temp.name)):
            result = await self.run_profile([TaskDefinition(id='first',type='Award'),shift])
        self.assertEqual(result.state,'Failed')
        self.assertEqual([c.type for c in self.adapter.calls],['Award'])
        self.assertTrue(self.ledger.path.exists())  # preceding Award's independent chain receipt
        self.assertNotIn('infrast', self.ledger.snapshot(self.runner.profile()))

    async def stock_plan(self):
        self.adapter._core_dir = Path(self.temp.name)
        await self.run_profile([TaskDefinition(id='update',type='UserDataUpdate',params={'trigger_interval':'EveryTime'})])
        self.adapter.batches.clear()
        source = Profile(name='daily',tasks=[TaskDefinition(id=k,type='Fight',params={'stage':'1-7','times':5})
                                            for k in ('one','two')]).model_dump(mode='json')
        request = dict(profile=source, scope='all', anchor=None, post_action='none',
                       overrides=[dict(id='two',target_stock={'30011':10})])
        raw, notes = prepare_manual(source,source,'all',None,request['overrides'])
        profile = Profile.model_validate(raw)
        result = self.runner.preview(profile,manual=ManualReview('tag',request,notes))
        self.assertIn('30011 × 8', result['preview']['rows'][1]['detail'])
        return profile, ManualReview('tag',request,notes,result['plan_id'])

    async def test_second_fight_subtracts_first_settlement_only_after_native_batch_completes(self):
        effective, review = await self.stock_plan()
        self.adapter.fight_drops = 3
        await self.runner.run(effective,manual=review,confirmation='')
        self.assertEqual((await self.runner.wait_for_completion()).state, 'Completed')
        self.assertEqual(self.adapter.batches, [['Fight'],['Fight']])
        self.assertEqual(self.adapter.calls[-1].params['drops'],{'30011':5})
        self.assertEqual(effective.tasks[1].params['drops'],{'30011':1})
        self.assertEqual(self.history()[0]['source'],'manual')
        self.assertEqual([s['status'] for s in self.history()[0]['steps']],['completed','completed'])
        with self.assertRaises(ManualPlanChanged):
            await self.runner.run(effective,manual=review,confirmation='')
        self.assertEqual(len(self.adapter.batches),2)

    async def test_no_dynamic_append_after_empty_settlement(self):
        effective, review = await self.stock_plan()
        await self.runner.run(effective,manual=review,confirmation='')
        self.assertEqual((await self.runner.wait_for_completion()).state, 'Completed')
        self.assertEqual(self.adapter.batches, [['Fight']])
        self.assertEqual(self.history()[0]['steps'][-1]['reason'],'stock_unknown')

    async def test_inventory_uses_real_deficits_and_independent_budgets_even_if_first_incomplete(self):
        self.adapter.fight_drops = 1  # complete evidence, but far below either target
        status = await self.run_profile([self.inventory_task(use_medicine=True, use_stone=False, use_auto_series=True, use_expiring_medicine=True)])
        self.assertEqual(status.state, "Completed")
        self.assertEqual(self.history()[0]['status'],'partial')
        self.assertEqual([s['reason'] for s in self.history()[0]['steps']],['','insufficient','insufficient'])
        self.assertEqual([call.type for call in self.adapter.calls], ["Depot", "Fight", "Fight"])
        first, second = self.adapter.calls[1:]
        self.assertEqual(first.params["drops"], {"30011": 8})
        self.assertEqual(second.params["drops"], {"30012": 7})
        self.assertEqual((first.params["medicine"], second.params["medicine"], second.params["stone"]), (0, 2, 0))
        self.assertEqual(first.params["series"], 0)
        self.assertEqual(first.params["medicine_expire_days"], 2)
        self.assertEqual(first.params["times"], 2147483647)

    async def test_inventory_activity_expiry_is_bounded_by_queue_plan_and_each_dispatch(self):
        self.adapter.fight_drops = 1
        for cap, fixed, snapshots, expected in [
            (4, False, [6, 7, 0], [4, 0]),
            (4, True, [4, 1, 0], [2, 2]),
            (0, False, [5, 5, 5], [0, 0]),
            (7, False, [3, 5, 2], [3, 2]),
        ]:
            with self.subTest(cap=cap, fixed=fixed, snapshots=snapshots):
                before = len(self.adapter.calls)
                task = self.inventory_task(use_expiring_medicine=fixed, use_activity_expire=True, medicine_expire_days=7)
                contexts = [{**CONTEXT, "activity_expire_days": days} for days in snapshots]
                with patch("app.mapper.activity_medicine_days", return_value=cap), \
                        patch("app.runner.inventory_context", side_effect=contexts):
                    await self.runner.run(Profile(name="daily", tasks=[task]))
                    status = await self.runner.wait_for_completion()
                self.assertEqual(status.state, "Completed")
                calls = self.adapter.calls[before:]
                self.assertEqual([c.type for c in calls], ["Depot", "Fight", "Fight"])
                self.assertEqual([c.params["medicine_expire_days"] for c in calls[1:]], expected)
                self.assertTrue(all(c.params["medicine"] == c.params["stone"] == 0 for c in calls[1:]))

    async def test_lmd_preset_only_dispatches_confirmed_deficit_with_original_limits(self):
        emit = self.adapter.emit

        def sample(message, core_id, **extra):
            if extra.get("what") == "DepotInfo":
                extra["details"]["data"] = {"4001": 999000}
            emit(message, core_id, **extra)

        self.adapter.emit = sample
        task = self.inventory_task(max_times=3, use_medicine=True, use_stone=True,
                                   targets=[{"item_id": "4001", "stage": "CE-6", "quantity": 5000000}])
        with patch("app.runner.inventory_context", return_value={**CONTEXT, "open_stages": {"CE-6"}}):
            await self.runner.run(Profile(name="daily", tasks=[task]))
            await self.runner.wait_for_completion()
        self.assertEqual([call.type for call in self.adapter.calls], ["Depot", "Fight"])
        fight = self.adapter.calls[-1].params
        self.assertEqual(fight["drops"], {"4001": 4001000})
        self.assertEqual((fight["times"], fight["stone"], fight["medicine"]), (3, 0, 0))

    def log_text(self):
        return "\n".join(item["content"] for card in self.runner._logs.cards() for item in card["items"])

    async def test_later_depot_warns_once_for_previously_skipped_goals_without_extra_fights(self):
        emit = self.adapter.emit
        def replay(message, key, **outer):
            if outer.get("what") == "DepotInfo" and key == 1:
                outer["details"]["data"] = {"30011": 12, "30012": 8}
            emit(message, key, **outer)
        self.adapter.emit = replay
        scan = TaskDefinition(id="sync", type="UserDataUpdate", params={"update_oper_box":False})
        status = await self.run_profile([self.inventory_task(sort_by_progress=True, only_first=True), scan])
        self.assertEqual(status.state, "Completed")
        self.assertEqual([c.type for c in self.adapter.calls], ["Depot", "Depot"])
        self.assertIn("#2 30012 此前按库存 8 跳过，重新识别后为 1/8，还差 7", self.log_text())
        self.assertEqual(self.log_text().count("本轮不自动补刷"), 1)
        await self.run_profile([scan])
        self.assertNotIn("本轮不自动补刷", self.log_text())

    async def test_skips_are_rechecked_after_another_inventory_tasks_scan(self):
        emit = self.adapter.emit
        def replay(message, key, **outer):
            if outer.get("what") == "DepotInfo" and key == 1:
                outer["details"]["data"] = {"30011": 11, "30012": 10}
            emit(message, key, **outer)
        self.adapter.emit = replay
        second = self.inventory_task(targets=[dict(item_id="30012", quantity=1, stage="1-7")])
        second.id = "other"
        status = await self.run_profile([self.inventory_task(), second])
        self.assertEqual(status.state, "Completed")
        self.assertEqual(self.log_text().count("本轮不自动补刷"), 2)
        self.assertEqual([c.type for c in self.adapter.calls], ["Depot", "Depot"])

    async def test_unconfirmed_follow_up_scan_never_warns_about_stock(self):
        emit = self.adapter.emit
        def replay(message, key, **outer):
            if outer.get("what") == "DepotInfo":
                if key == 1:
                    outer["details"]["data"] = {"30011": 11, "30012": 10}
                else:
                    outer["details"]["done"] = False
            emit(message, key, **outer)
        self.adapter.emit = replay
        scan = TaskDefinition(id="sync", type="UserDataUpdate", params={"update_oper_box":False})
        await self.run_profile([self.inventory_task(), scan])
        self.assertIn("库存已达标", self.log_text())
        self.assertNotIn("本轮不自动补刷", self.log_text())
        self.assertEqual([c.type for c in self.adapter.calls], ["Depot", "Depot"])

    async def test_inventory_logs_keep_editor_indices_after_sort_and_reconcile_drops(self):
        self.adapter.fight_drops = 7
        items = {"30011": {"name": "错误\n伪造行"}, "30012": {"name": "固源岩"}}
        with patch("app.runner.inventory_context", return_value={**CONTEXT, "items": items}):
            await self.runner.run(Profile(name="daily", tasks=[self.inventory_task(sort_by_progress=True)]))
            await self.runner.wait_for_completion()
        self.assertEqual([c.task_id for c in self.adapter.calls], ["stock:depot", "stock:fight-1", "stock:fight-0"])
        text = self.log_text()
        self.assertIn("本轮预计顺序：#2 → #1", text)
        self.assertLess(text.index("#2 固源岩 (30012) 库存 1/8，还需 7"), text.index("#1 30011 库存 2/10，还需 8"))
        self.assertIn("#2 固源岩 (30012) 作战后库存已达标，8/8", text)
        self.assertIn("#1 30011 库存尚未达标，9/10，还需 1", text)
        self.assertNotIn("伪造行", text)

    async def test_inventory_logs_distinguish_unknown_closed_and_converted_stock(self):
        emit = self.adapter.emit

        def sample(message, core_id, **extra):
            if extra.get("what") == "DepotInfo":
                extra["details"]["data"] = {"3212": 3, "3213": 4}
            emit(message, core_id, **extra)

        self.adapter.emit = sample
        items = {"3213": {"formula": {"3212": 2, "32001": 1}}}
        task = self.inventory_task(count_dual_chips=True, targets=[
            {"item_id": "3212", "quantity": 10, "stage": "PR-C-2"},
            {"item_id": "30012", "quantity": 1, "stage": "1-7"},
            {"item_id": "4001", "quantity": 200, "stage": "CE-6"},
        ])
        with patch("app.runner.inventory_context", return_value={**CONTEXT, "items": items}):
            await self.runner.run(Profile(name="daily", tasks=[task]))
            await self.runner.wait_for_completion()
        self.assertEqual([c.type for c in self.adapter.calls], ["Depot"])
        text = self.log_text()
        self.assertIn("#1 3212 库存已达标，11/10（原有 3 + 折算 8）", text)
        self.assertIn("#2 30012 库存或折算读数未知", text)
        self.assertIn("#3 4001 今日关卡 CE-6 未开放", text)

    async def test_only_first_stops_after_first_dispatch(self):
        self.adapter.fight_drops = 1
        await self.run_profile([self.inventory_task(only_first=True)])
        self.assertEqual([call.type for call in self.adapter.calls], ["Depot", "Fight"])
        self.assertIn("#2 30012 本轮暂缓", self.log_text())
        self.assertNotIn("#2 30012 作战后", self.log_text())

    async def test_missing_material_is_skipped_and_prior_settlement_reduces_next_gap(self):
        self.adapter.fight_drops = 2
        original = self.adapter.emit

        def bonus(message, key, **data):
            if key == 2 and data.get("what") == "StageDrops":
                data["details"]["drops"].append({"itemId":"30012", "quantity":3})
                data["details"]["stats"].append({"itemId":"30012", "addQuantity":3})
            original(message, key, **data)
        self.adapter.emit = bonus
        task = self.inventory_task(max_times=4)
        task.params["targets"].insert(0, dict(item_id="30013", stage="1-7", quantity=50))
        status = await self.run_profile([task])
        self.assertEqual(status.state, "Completed")
        self.assertEqual([(c.task_id,c.params["drops"]) for c in self.adapter.calls[1:]],
                         [("stock:fight-1", {"30011":8}), ("stock:fight-2", {"30012":4})])
        self.assertEqual(self.adapter.calls[-1].params["times"],4)
        self.assertIn("#3 30012 库存 4/8，还需 4", self.log_text())

    async def test_other_material_first_and_incomplete_receipt_stops_remaining_targets(self):
        status = await self.run_profile([self.inventory_task(sort_by_progress=True)])
        self.assertEqual(status.state, "Failed")
        self.assertEqual([c.task_id for c in self.adapter.calls], ["stock:depot", "stock:fight-1"])
        self.assertNotIn("作战后库存已达标", self.log_text())
        self.assertIsNone(self.ledger.stock_reading(Profile(name="daily"), "30011"))

    async def test_fresh_scan_required_even_when_old_scan_and_adapter_claim_success(self):
        first = TaskDefinition(id="first", type="UserDataUpdate", params={"update_oper_box":False})
        self.assertEqual((await self.run_profile([first])).state, "Completed")
        self.assertIsNotNone(self.ledger.stock_reading(Profile(name="daily"), "30011"))
        self.adapter.emit = lambda *args, **kwargs: None
        status = await self.run_profile([self.inventory_task()])
        self.assertEqual(status.state, "Failed")
        self.assertEqual([c.type for c in self.adapter.calls], ["Depot", "Depot"])
        self.assertIsNone(self.ledger.stock_reading(Profile(name="daily"), "30011"))

    async def run_growth(self, *, enabled=True, change=None, training=False, summary=True,
                         second=None, command=False, **kwargs):
        store = ProfileStore(Path(self.temp.name) / "profiles")
        target = dict(name="甲", role="Caster", **({"skill_mastery": [1, 0, 0]} if training else {"elite": 1}))
        params = {"plans": [dict(target, skill_level=7) if second else target]}
        if enabled:
            params["remove_finished"] = True
        profile = Profile(name="daily", tasks=[TaskDefinition(id="grow", type="OperProgress", params=params)])
        store.save(profile)
        before = store.load_versioned("daily")[1]
        runner = MaaRunnerService(self.adapter, self.events, ledger=self.ledger, profile_store=store)
        self.runner = runner
        runner._execute_post_action = AsyncMock(return_value=None)
        if command:
            runner.set_post_action(PostAction(type="run_command", command="echo test"))

        async def start(wait=True):
            core_id, call = self.adapter.queue.pop()
            self.assertNotIn("remove_finished", call.params)
            self.adapter.task_chain_status = "Completed"
            self.adapter.emit(10001, core_id)
            self.adapter.emit(20003, core_id, what="OperProgressDetail",
                              details=dict(target, result="Success", result_detail="Completed"))
            if second in ("Failed", "Skipped"):
                self.adapter.emit(20003, core_id, what="OperProgressDetail", details=dict(
                    name="甲", role="Caster", result=second, skill_level=7,
                    result_detail="ResourceInsufficient" if second == "Failed" else "PrerequisiteNotMet"))
            if summary:
                self.adapter.emit(20003, core_id, what="OperProgressSummary",
                                  details=dict(success=1, failed=int(second == "Failed"),
                                               skipped=int(second == "Skipped"), finished=[target]))
            if change:
                store.save(profile.model_copy(update={"description": "changed"}))
            self.adapter.emit(10002, core_id)
            return True
        self.adapter.start = start
        await runner.run(profile, **kwargs)
        status = await runner.wait_for_completion()
        saved, revision = store.load_versioned("daily")
        return status, saved, before, revision

    async def test_growth_cleanup_only_disables_the_fully_completed_task(self):
        status, saved, before, after = await self.run_growth()
        self.assertEqual(status.state, "Completed")
        self.assertNotEqual(before, after)
        self.assertEqual(status.progression_cleanup, dict(removed=1, disabled=1, previous=before, revision=after))
        self.assertFalse(saved.tasks[0].enabled)
        self.assertEqual(saved.tasks[0].params, {"plans": [], "remove_finished": True})

    async def test_growth_uses_each_target_for_queue_report_and_notification(self):
        cases = [
            (dict(second="Failed"), "操作失败", "task_error"),
            (dict(second="Skipped"), "操作跳过", "missing_receipt"),
            (dict(second="absent"), "1 个目标未核实", "missing_receipt"),
            (dict(summary=False), "汇总未核实", "missing_receipt"),
        ]
        for kwargs, why, reason in cases:
            with self.subTest(kwargs=kwargs):
                status, saved, before, after = await self.run_growth(command=True, **kwargs)
                self.assertEqual(status.state, "Partial")
                self.assertIn(why, status.last_error)
                self.runner._execute_post_action.assert_not_awaited()
                self.assertTrue(any(e.type == "runner.post_action.skipped" for e in self.events.recent()))
                self.assertTrue(saved.tasks[0].enabled)
                if "second" in kwargs:
                    self.assertEqual(saved.tasks[0].params["plans"], [dict(name="甲", role="Caster", skill_level=7)])
                    self.assertEqual(status.progression_cleanup["removed"], 1)
                else:
                    self.assertEqual(before, after)
                row = next(item for item in self.history() if item["id"] == status.run_id)
                self.assertEqual(row["steps"][0]["reason"], reason)
                self.assertTrue(any(e.type == "runner.completed_with_errors" and why in e.message
                                    for e in self.events.recent()))
                self.assertFalse(any(e.type == "runner.completed" for e in self.events.recent()))

    async def test_training_only_is_an_executed_action_not_a_finished_goal(self):
        status, saved, before, after = await self.run_growth(training=True, command=True)
        self.runner._execute_post_action.assert_awaited_once()
        self.assertEqual(status.state, "Completed")
        self.assertIsNone(status.last_error)
        self.assertEqual(before, after)
        messages = [e.message for e in self.events.recent() if e.type == "maa.log.run.completed"]
        self.assertIn("专精已开训", messages[-1])
        self.assertNotIn("任务已全部完成", messages[-1])

    async def test_growth_cleanup_preserves_concurrent_edits(self):
        status, saved, before, after = await self.run_growth(change=True)
        self.assertEqual(status.state, "Completed")
        self.assertIsNone(status.progression_cleanup)
        self.assertNotEqual(before, after)
        self.assertEqual(saved.description, "changed")
        self.assertEqual(saved.tasks[0].params["plans"][0]["elite"], 1)

    async def test_growth_cleanup_requires_opt_in_and_current_evidence(self):
        for kwargs in (dict(enabled=False), dict(summary=False), dict(training=True),
                       dict(schedule=dict(mode="snapshot", slot=1, time="08:00", once=False, force=False)),
                       dict(remote=True)):
            with self.subTest(kwargs=kwargs):
                status, saved, before, after = await self.run_growth(**kwargs)
                self.assertIsNone(status.progression_cleanup)
                self.assertEqual(before, after)
                self.assertTrue(saved.tasks[0].enabled)

    async def test_progression_preview_and_challenge_bind_full_plan_without_exposing_names(self):
        task = TaskDefinition(id="growth", type="OperProgress", params={"plans":[
            {"name":"private-name", "elite":2, "skill_level":7, "skill_mastery":[1,0,2]}]})
        profile = Profile(name="daily", tasks=[task])
        preview = self.runner.preview(profile)
        self.assertNotIn("private-name", str(preview))
        self.assertTrue(preview["budget"]["unknown"])
        for fragment in ("精二 1", "专精 2 槽", "制造站", "采购凭证", "龙门币", "重新识别"):
            self.assertIn(fragment, str(preview))
        with self.assertRaisesRegex(ValueError, "精二"):
            check_scheduled_profile(profile)
        with self.assertRaisesRegex(ValueError, "手动确认"):
            await self.runner.run(profile)
        with self.assertRaises(ConfirmationRequired) as ask:
            await self.runner.run(profile, confirmation="")
        profile.tasks[0].params["plans"][0]["skill_level"] = 6
        with self.assertRaises(ConfirmationRequired) as changed:
            await self.runner.run(profile, confirmation=ask.exception.token)
        self.assertFalse(self.adapter.is_connected)

        async def replay(wait=True):
            key, call = self.adapter.queue.pop()
            plan = dict(call.params["plans"][0], role="Caster")
            self.adapter.emit(10001, key)
            for field in (dict(elite=2), dict(skill_level=6), dict(skill_mastery=[1, 0, 0]), dict(skill_mastery=[0, 0, 2])):
                self.adapter.emit(20003, key, what="OperProgressDetail",
                                  details=dict(name=plan["name"], role="Caster", result="Success",
                                               result_detail="AlreadySatisfied", **field))
            self.adapter.emit(20003, key, what="OperProgressSummary",
                              details=dict(success=4, failed=0, skipped=0, finished=[plan]))
            self.adapter.emit(10002, key)
            return True
        self.adapter.start = replay
        await self.runner.run(profile, confirmation=changed.exception.token)
        self.assertEqual((await self.runner.wait_for_completion()).state,"Completed")
        with self.assertRaises(ConfirmationRequired):
            await self.runner.run(profile, confirmation=changed.exception.token)
        self.assertEqual(len(self.adapter.calls), 1)
        for kind in ("OperProgress", "DepotMaintain"):
            with self.assertRaisesRegex(ValueError, "配置队列"):
                await self.runner.run_external(profile, AppendCall(type=kind, params={}, task_id="unvalidated"))
        with self.assertRaisesRegex(ValueError, "源石"):
            check_scheduled_profile(Profile(name="daily", tasks=[self.inventory_task(use_stone=True)]))

    async def test_progression_catalog_and_disabled_plan_never_connect(self):
        profile = Profile(name="daily", tasks=[TaskDefinition(id="growth", type="OperProgress", params={
            "plans":[{"name":"甲", "elite":1, "role":"Medic"}]})])
        with patch("app.mapper.operator_options", return_value=[{"name":"甲", "role":"Caster"}]) as options:
            with self.assertRaisesRegex(ValueError, "职业"):
                await self.runner.run(profile)
            self.assertTrue(options.call_args.kwargs["strict"])
        self.runner._execute_post_action = AsyncMock()
        for kind in ("OperProgress", "DepotMaintain"):
            off = TaskDefinition(id="off", type=kind, params={"enable":False})
            self.assertEqual((await self.run_profile([off])).state,"Stopped")
        self.assertFalse(self.adapter.is_connected)
        self.runner._execute_post_action.assert_not_awaited()

    async def test_inventory_cannot_reuse_pre_growth_stock_but_new_scan_supersedes_it(self):
        first = TaskDefinition(id="first", type="UserDataUpdate", params={"update_oper_box":False})
        grow = TaskDefinition(id="grow", type="OperProgress", params={"plans":[{"name":"甲", "elite":1}]})
        self.adapter.fight_drops = 2
        status = await self.run_profile([first, grow, self.inventory_task(update_depot=False)])
        self.assertEqual(status.state,"Failed")
        self.assertEqual([c.type for c in self.adapter.calls], ["Depot", "OperProgress"])
        status = await self.run_profile([self.inventory_task(only_first=True)])
        self.assertEqual(status.state,"Completed")
        self.assertEqual([c.type for c in self.adapter.calls[2:]], ["Depot", "Fight"])

    async def test_failed_or_missing_depot_never_dispatches_fight(self):
        for failed, missing in ((True, False), (False, True)):
            self.adapter.calls.clear()
            self.adapter.depot_ok = not failed
            self.adapter.depot_data = not missing
            status = await self.run_profile([self.inventory_task()])
            self.assertEqual(status.state, "Failed")
            self.assertEqual([call.type for call in self.adapter.calls], ["Depot"])

    async def test_no_baseline_and_closed_stage_do_not_farm(self):
        status = await self.run_profile([self.inventory_task(update_depot=False)])
        self.assertEqual(status.state, "Failed")
        self.assertEqual(self.adapter.calls, [])
        status = await self.run_profile([self.inventory_task(targets=[{"item_id": "30011", "quantity": 10, "stage": "CE-6"}])])
        self.assertEqual(status.state, "Completed")
        self.assertEqual([call.type for call in self.adapter.calls], ["Depot"])

    async def test_external_ownership_covers_connect_cancel_and_stop_failure(self):
        entered, release = asyncio.Event(), asyncio.Event()
        async def connect(profile):
            entered.set()
            await release.wait()
            return True
        async def stop():
            raise RuntimeError("stop failed")
        self.adapter.connect = connect
        self.adapter.stop = stop
        job = asyncio.create_task(self.runner.run_external(Profile(name="daily"), AppendCall(task_id="tool", type="Award", params={})))
        await entered.wait()
        with self.assertRaises(RuntimeError):
            await self.runner.run(Profile(name="other"))
        job.cancel()
        await asyncio.sleep(0)
        self.assertTrue(self.runner.is_running())
        release.set()
        with self.assertRaises(asyncio.CancelledError):
            await job
        self.assertFalse(self.runner.is_running())
        self.assertEqual(self.adapter.calls, [])

    async def test_stop_during_external_connect_prevents_late_start(self):
        entered, release = asyncio.Event(), asyncio.Event()
        async def connect(profile):
            entered.set()
            await release.wait()
            return True
        self.adapter.connect = connect
        job = asyncio.create_task(self.runner.run_external(Profile(name="daily"), AppendCall(task_id="copilot-test", type="Copilot", params={})))
        await entered.wait()
        await self.runner.stop()
        release.set()
        with self.assertRaises(RuntimeError):
            await job
        self.assertEqual(self.adapter.starts, 0)
        self.assertFalse(self.runner.is_running())

    async def test_stop_during_last_append_never_starts_late_task(self):
        entered, release = asyncio.Event(), asyncio.Event()
        original = self.adapter.append_task
        async def append(call):
            entered.set()
            await release.wait()
            return await original(call)
        self.adapter.append_task = append
        await self.runner.run(Profile(name="daily", tasks=[TaskDefinition(id="award", type="Award")]))
        await entered.wait()
        await self.runner.stop()
        release.set()
        status = await self.runner.wait_for_completion()
        self.assertEqual(status.state, "Stopped")
        self.assertEqual(self.adapter.starts, 0)
        self.assertEqual(self.adapter.queue, [])

    async def test_only_startup_retries_cannot_turn_failure_into_success(self):
        async def failed_start(wait=True):
            self.adapter.queue.clear()
            self.adapter.task_chain_status = "Failed"
            return True
        self.adapter.start = failed_start
        self.runner._sleep = lambda seconds: None
        status = await self.run_profile([TaskDefinition(id="startup", type="StartUp", params={"startup_retry_times": 2, "startup_retry_wait_a_seconds": 0, "startup_retry_wait_b_seconds": 0})])
        self.assertEqual(status.state, "Failed")

    def periodic_sync(self, *, client="Official", **params):
        root = Path(self.temp.name)
        task = TaskDefinition(id="data", type="UserDataUpdate",
                              params={"trigger_interval": "Daily", "skip_if_yituliu_synced": True, **params})
        profile = Profile(name="daily", tasks=[task])
        profile.adb.client_type = client
        self.ledger = ExecutionLedger(root / "test-sync.json", self.events, tools_root=root)
        self.runner = MaaRunnerService(self.adapter, self.events, ledger=self.ledger)
        record = save_yituliu(root, profile_identity(profile), dict(skipped=0, operators=[
            dict(id="char_002_amiya", name="private-name", elite=2, level=55)]), "")
        return profile, record

    async def test_periodic_import_only_skips_opted_in_step_and_never_marks_device_success(self):
        profile, record = self.periodic_sync()
        rows = self.runner.preview(profile)["rows"]
        self.assertEqual([row["status"] for row in rows], ["ready", "skipped"])
        self.assertIn("已同步一图流", rows[1]["detail"])
        self.assertNotIn("private-name", str(rows))
        self.assertNotIn(record["version"], str(rows))
        await self.runner.run(profile)
        self.assertEqual((await self.runner.wait_for_completion()).state, "Completed")
        self.assertEqual([call.type for call in self.adapter.calls], ["Depot"])
        self.assertEqual(self.adapter.calls[0].params, {"enable": True})
        state = self.ledger.planning_state(profile)
        self.assertEqual(set(state["userdata_sync"]), {"Depot"})
        self.assertNotIn("data", state["userdata"])
        self.assertEqual([r["status"] for r in self.runner.preview(profile)["rows"]], ["skipped", "skipped"])
        save_yituliu(Path(self.temp.name), profile_identity(profile), None, record["version"])
        self.assertEqual([r["status"] for r in self.runner.preview(profile)["rows"]], ["skipped", "ready"])

    async def test_periodic_import_noop_without_connection_or_post_action_and_does_not_affect_other_tasks(self):
        profile, _ = self.periodic_sync(update_depot=False)
        self.runner._execute_post_action = AsyncMock()
        await self.runner.run(profile)
        self.assertEqual((await self.runner.wait_for_completion()).state, "Stopped")
        self.assertFalse(self.adapter.is_connected)
        self.runner._execute_post_action.assert_not_awaited()
        profile.tasks.append(TaskDefinition(id="ordinary", type="UserDataUpdate",
                                            params={"update_depot": False, "trigger_interval": "Daily"}))
        self.assertEqual([r["status"] for r in self.runner.preview(profile)["rows"]], ["skipped", "ready"])
        await self.runner.run(profile)
        await self.runner.wait_for_completion()
        self.assertEqual([c.task_id for c in self.adapter.calls], ["ordinary:operbox"])

    async def test_clearing_import_invalidates_the_reviewed_queue(self):
        profile, record = self.periodic_sync()
        request = dict(profile=profile.model_dump(mode="json"), scope="all", anchor=None, post_action="none", overrides=[])
        review = ManualReview("tag", request, [])
        result = self.runner.preview(profile, manual=review)
        self.assertTrue(result["can_run"])
        review = ManualReview("tag", request, [], result["plan_id"])
        save_yituliu(Path(self.temp.name), profile_identity(profile), None, record["version"])
        with self.assertRaises(ManualPlanChanged):
            await self.runner.run(profile, confirmation="", manual=review)
        self.assertFalse(self.adapter.is_connected)

    async def test_periodic_import_respects_game_day_week_identity_and_real_clock(self):
        profile, _ = self.periodic_sync(client="YoStarJP", update_depot=False)
        file = Path(self.temp.name) / "data/tools_state.json"
        data = json.loads(file.read_text(encoding="utf-8"))
        record = data["_profiles"][profile_identity(profile)]["_yituliu"]
        boundary = datetime(2027, 1, 3, 19, tzinfo=timezone.utc)
        self.ledger._now = lambda: boundary
        def put(stamp):
            record["synced_at"] = stamp.isoformat()
            file.write_text(json.dumps(data), encoding="utf-8")
        def status(at=boundary):
            return self.runner.preview(profile, at=at)["rows"][0]["status"]
        put(boundary - timedelta(seconds=1))
        self.assertEqual(status(boundary - timedelta(seconds=1)), "skipped")
        for interval in ("Daily", "Weekly"):
            profile.tasks[0].params["trigger_interval"] = interval
            self.assertEqual(status(), "ready")
        put(boundary)
        self.assertEqual(status(), "skipped")
        self.assertEqual(status(boundary + timedelta(days=6)), "skipped")
        self.assertEqual(status(boundary + timedelta(days=7)), "ready")
        profile.tasks[0].params["trigger_interval"] = "Daily"
        self.assertEqual(status(boundary + timedelta(days=1)), "ready")
        self.assertEqual(status(boundary - timedelta(seconds=1)), "ready")
        put(boundary + timedelta(minutes=1))
        self.assertEqual(status(boundary + timedelta(minutes=5)), "ready")
        put(boundary)
        for key, value in (("skip_if_yituliu_synced", False), ("skip_if_yituliu_synced", "true"),
                           ("trigger_interval", "EveryTime"), ("trigger_interval", "other")):
            with patch.dict(profile.tasks[0].params, {key: value}):
                self.assertEqual(status(), "ready")
        profile.adb.address = "localhost:19999"
        self.assertEqual(status(), "ready")

    async def test_incomplete_or_unreadable_import_keeps_periodic_scan(self):
        profile, _ = self.periodic_sync(update_depot=False)
        file = Path(self.temp.name) / "data/tools_state.json"
        data = json.loads(file.read_text(encoding="utf-8"))
        record = data["_profiles"][profile_identity(profile)]["_yituliu"]
        for key, value in (("skipped", 1), ("skipped", False), ("synced_at", "2027-01-03"),
                           ("version", "bad"), ("operators", []), ("operators", record["operators"] * 2),
                           ("operators", [{"id": "a", "elite": 0, "level": False}])):
            with patch.dict(record, {key: value}):
                file.write_text(json.dumps(data), encoding="utf-8")
                self.assertEqual(self.runner.preview(profile)["rows"][0]["status"], "ready")
        file.write_text("{invalid", encoding="utf-8")
        self.assertEqual(self.runner.preview(profile)["rows"][0]["status"], "ready")
        self.assertEqual(file.read_text(encoding="utf-8"), "{invalid")

    async def test_userdata_success_is_independent_of_later_task_failure(self):
        original = self.adapter.start
        async def failing_batch(wait=True):
            await original(wait)
            self.adapter.task_chain_status = "Failed"
            return True
        self.adapter.start = failing_batch
        status = await self.run_profile([TaskDefinition(id="data", type="UserDataUpdate", params={"trigger_interval": "Daily"}), TaskDefinition(id="fight", type="Fight")])
        self.assertEqual(status.state, "Failed")
        self.assertIn("data", self.ledger.snapshot(Profile(name="daily"))["userdata"])
        restored = ExecutionLedger(self.ledger.path, EventBus())
        self.assertIn("data", restored.snapshot(Profile(name="daily"))["userdata"])

    async def test_stored_userdata_requires_complete_durable_roster_before_later_failure(self):
        root = Path(self.temp.name)
        for mode in ('missing', 'write_error', 'complete'):
            events = EventBus()
            ledger = ExecutionLedger(root / f'{mode}.json', events, tools_root=root)
            adapter = CallbackAdapter(events)
            self.runner = MaaRunnerService(adapter, events, ledger=ledger)

            async def run_batch(wait=True):
                depot, roster, fight = [key for key, _ in adapter.queue]
                adapter.emit(10001, depot)
                adapter.emit(20003, depot, what='DepotInfo', details={'done': True, 'data': {'30011': 2}})
                adapter.emit(10002, depot)
                adapter.emit(10001, roster)
                if mode != 'missing':
                    owned = [{'id': 'a', 'name': '甲', 'own': True}]
                    adapter.emit(20003, roster, what='OperBoxInfo', details={
                        'done': True, 'own_opers': owned, 'all_opers': owned})
                adapter.emit(10002, roster)
                adapter.emit(10001, fight)
                adapter.emit(10000, fight)
                adapter.task_chain_status = 'Failed'
                adapter.queue.clear()
                return True

            adapter.start = run_batch
            tasks = [TaskDefinition(id='data', type='UserDataUpdate', params={'trigger_interval': 'Daily'}),
                     TaskDefinition(id='fight', type='Fight')]
            if mode == 'write_error':
                with patch('app.execution_ledger.record_recognition', side_effect=OSError):
                    status = await self.run_profile(tasks)
            else:
                status = await self.run_profile(tasks)
            self.assertEqual(status.state, 'Failed')
            state = ExecutionLedger(ledger.path, EventBus()).snapshot(Profile(name='daily'))
            self.assertEqual('data' in state.get('userdata', {}), mode == 'complete', mode)
            self.assertIn('Depot', state['userdata_sync'])
            self.assertEqual('OperBox' in state['userdata_sync'], mode == 'complete', mode)

    async def test_failed_interval_write_does_not_leak_into_later_saves(self):
        profile = Profile(name='daily')
        self.ledger.begin(profile)
        with patch('app.execution_ledger._replace_bytes', side_effect=OSError), self.assertRaises(OSError):
            self.ledger.mark_userdata('failed')
        with patch('app.execution_ledger._replace_bytes', side_effect=OSError), self.assertRaises(OSError):
            self.ledger._save_userdata_date("userdata_sync", "OperBox", self.ledger._day())
        self.assertTrue(self.ledger.userdata_due("failed", "Daily", "OperBox"))
        self.assertTrue(self.ledger.userdata_due('failed', 'Daily'))
        self.ledger.mark_userdata('other')
        saved = ExecutionLedger(self.ledger.path, EventBus()).snapshot(profile)
        self.assertEqual(set(saved['userdata']), {'other'})
        self.assertNotIn("userdata_sync", saved)

    async def test_userdata_without_complete_depot_data_is_not_recorded(self):
        self.adapter.depot_data = False
        await self.run_profile([TaskDefinition(id="data", type="UserDataUpdate", params={"trigger_interval": "Daily"})])
        self.assertNotIn("data", self.ledger.snapshot(Profile(name="daily")).get("userdata", {}))

    async def test_single_task_cannot_borrow_login_from_full_profile_or_previous_run(self):
        full = Profile(name="daily", tasks=[TaskDefinition(id="startup", type="StartUp", params={"account_name": "named-account"}), TaskDefinition(id="fight", type="Fight", params={"stage": "1-7"})])
        single = full.model_copy(deep=True)
        single.tasks = [single.tasks[-1]]
        with self.assertRaisesRegex(ValueError, "换号"):
            await self.runner.run(single, context_profile=full)
        with self.assertRaisesRegex(ValueError, "来源"):
            await self.runner.run(full, context_profile=single)
        self.assertFalse(self.adapter.is_connected)
        self.assertFalse(self.ledger.path.exists())
        self.runner._execute_post_action = AsyncMock()
        await self.runner.run(full)
        status = await self.runner.wait_for_completion()
        self.assertEqual((status.state, status.total_tasks, status.appended_tasks), ("Completed", 2, 2))
        self.assertEqual(self.adapter.batches, [["StartUp"], ["Fight"]])
        self.runner._execute_post_action.assert_awaited_once()
        self.assertFalse(self.ledger.account_verified)
        with self.assertRaisesRegex(ValueError, "换号"):
            await self.runner.run(single, context_profile=full)
        for target in (full, None):
            with self.assertRaisesRegex(ValueError, "换号"):
                await self.runner.run_external(target, AppendCall(type="Depot", task_id="tool", params={}))
        self.assertEqual(len(self.ledger.snapshot(full)["reports"]), 1)
        self.assertEqual(self.ledger.snapshot(single), {})
        self.assertEqual([call.type for call in self.adapter.calls], ["StartUp", "Fight"])

    async def test_empty_theme_candidates_do_not_connect_or_run_post_action(self):
        self.runner._execute_post_action = AsyncMock()
        task = TaskDefinition(id="theme", type="SwitchTheme", params={"themes": ["  "]})
        status = await self.run_profile([task])
        self.assertEqual(status.state, "Stopped")
        self.assertFalse(self.adapter.is_connected)
        self.assertEqual(self.adapter.calls, [])
        self.runner._execute_post_action.assert_not_awaited()
        status = await self.run_profile([task, TaskDefinition(id="award", type="Award")])
        self.assertEqual(status.state, "Completed")
        self.assertEqual(self.adapter.batches, [["Award"]])

    async def test_switch_only_and_dynamically_skipped_rest_do_not_invoke_post_action(self):
        self.runner._execute_post_action = AsyncMock()
        wake = TaskDefinition(id="w", type="StartUp", params={"account": "test"})
        for tasks in ([wake], [wake, self.inventory_task(skip_during_activity=True)]):
            with patch("app.runner.inventory_context", return_value={**CONTEXT, "activity_open": True}):
                await self.runner.run(Profile(name="daily", tasks=tasks))
                self.assertEqual((await self.runner.wait_for_completion()).state, "Completed")
        self.assertEqual(self.adapter.batches, [["StartUp"], ["StartUp"]])
        self.runner._execute_post_action.assert_not_awaited()

    async def test_success_claim_without_ledger_callback_stops_before_real_work(self):
        self.adapter.emit = lambda *_args, **_kw: None
        self.adapter.task_completed = lambda key: True
        self.runner._execute_post_action = AsyncMock()
        status = await self.run_profile([TaskDefinition(id="w", type="StartUp", params={"account": "test"}),
                                         TaskDefinition(id="a", type="Award")])
        self.assertEqual(status.state, "Failed")
        self.assertEqual(self.runner.status().review["reason"], "missing_receipt")
        self.assertEqual(self.adapter.batches, [["StartUp"]])
        self.runner._execute_post_action.assert_not_awaited()
