"""Live Fight reductions against a fake native handle, with real reports and ledger."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import create_api_router
from app.callback_safety import CallbackBarrier
from app.events import EventBus
from app.execution_ledger import ExecutionLedger, profile_identity
from app.fight_limits import FightLimit, LimitConflict, ReduceFight
from app.maa_adapter import OfficialMaaAdapter
from app.models import AppendCall, Profile, RunnerStatus, TaskDefinition
from app.runner import MaaRunnerService
from app.storage import ProfileStore


PARAMS = dict(stage="1-7", times=8, series=1, medicine=2, stone=0, medicine_expire_days=0, DrGrandet=False)
RUN = "e" * 32


class CompiledQueueTests(unittest.IsolatedAsyncioTestCase):
    async def test_live_offer_in_compiled_queue_and_core_version_gate(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        profile = Profile(name="queue", tasks=[TaskDefinition(id="fight", type="Fight",
                                                             params=dict(stage="1-7", times=8, series=1))])
        for index, version in enumerate(("v6.24.0", "v6.23.5", "")):
            with self.subTest(version=version):
                bus = EventBus()
                views = []
                identity = profile_identity(profile)

                class Adapter:
                    _asst_cls = Mock(get_version=Mock(return_value=version))
                    task_chain_status = "Completed"

                    async def connect(self, profile):
                        return True

                    async def append_task(self, call):
                        return 17

                    async def reduce_fight(self, key, params, current):
                        raise AssertionError("reading a limit must not change it")

                    async def start(self):
                        for msg in (10001, 10002):
                            bus.emit("maa.callback", "", detail={"message": msg, "details": dict(taskid=17, taskchain="Fight")})
                            views.append(runner.fight_limit_view(identity, runner.status().run_id))
                        return True

                    async def stop(self):
                        return True

                ledger = ExecutionLedger(root / str(index) / "ledger.json", bus)
                runner = MaaRunnerService(Adapter(), bus, ledger=ledger)
                result = await runner.run(profile)
                final = await runner.wait_for_completion()
                self.assertEqual(len(views), 2, final)
                if index == 0:
                    self.assertEqual(views[0]["times"], 8)
                else:
                    self.assertIsNone(views[0])
                self.assertIsNone(views[1])
                self.assertIsNone(runner.fight_limit_view(identity, result.run_id))


class LiveFightTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = ProfileStore(root / "profiles")
        profile = self.store.save(Profile(name="test"))
        self.identity = profile_identity(profile)
        self.headers = {"If-Match": self.store.load_versioned("test")[1], "X-MAA-Tools-Identity": self.identity}
        self.events = EventBus()
        self.adapter = OfficialMaaAdapter(root, root / "user", events=self.events)
        self.native = self.adapter._asst = Mock()
        self.native.append_task.return_value = 17
        self.native.set_task_params.return_value = True
        ledger = ExecutionLedger(root / "ledger.json", self.events)
        runner = self.runner = MaaRunnerService(self.adapter, self.events, ledger=ledger)
        ledger.begin(profile, run_id=RUN)
        runner._profile = profile
        self.call = call = AppendCall(type="Fight", task_id="fight", params=PARAMS.copy())
        runner.reports.begin(RUN, self.identity, "2026-12-25", [call], source="queue", simulated=False)
        runner._status = RunnerStatus(run_id=RUN, current_profile=profile.name)
        runner._adjustable = {"fight": call}
        asyncio.run(runner._append_tasks([ledger.prepare(call)]))
        runner._status.state = "Running"
        ledger.dispatch_batch()
        runner.reports.dispatch()
        self.adapter._receipts = CallbackBarrier({17})
        self.adapter._has_started = True
        self.adapter._queued_ids.clear()
        app = FastAPI()
        app.include_router(create_api_router(self.store, runner, self.events))
        self.client = self.enterContext(TestClient(app))

    def emit(self, msg):
        self.events.emit("maa.callback", "", detail={"message": msg, "details": dict(taskid=17, taskchain="Fight")})

    def read(self):
        response = self.client.get("/api/execution/latest", params=dict(profile_name="test", identity=self.identity),
                                   headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json().get("fight_limit")

    def request(self):
        self.emit(10001)
        return dict(self.read(), run_id=RUN, times=5, medicine=1)

    def post(self, body, **headers):
        return self.client.post("/api/execution/reduce-fight?profile_name=test",
                                headers={**self.headers, **headers}, json=body)

    def test_one_use_lower_only_and_original_queue_unchanged(self):
        self.assertIsNone(self.read())
        body = self.request()
        self.assertEqual(self.post(body).json(), {"accepted": True})
        self.native.set_task_params.assert_called_once_with(17, dict(PARAMS, times=5, medicine=1))
        self.assertEqual(self.call.params, PARAMS)
        self.assertEqual(self.store.load_versioned("test")[1], self.headers["If-Match"])
        self.assertEqual(self.runner.reports._fights[17]._limit, 5)
        self.assertEqual(self.runner.ledger._fight_receipts._pending[17].attempts._limit, 5)
        self.assertEqual(self.post(body).status_code, 409)
        fresh = self.read()
        self.assertEqual(set(fresh), {"times", "medicine", "token"})
        self.assertNotEqual(fresh["token"], body["token"])
        self.assertEqual(self.post(dict(fresh, run_id=RUN, medicine=2, times=3)).status_code, 409)
        self.assertEqual(self.post(dict(fresh, run_id=RUN, times=1, medicine=0)).status_code, 200)
        self.assertIsNone(self.read())
        self.assertEqual(self.native.set_task_params.call_count, 2)

    def test_invalid_scope_increases_and_extras_never_reach_native(self):
        body = self.request()
        for patch in [dict(token="a"*32), dict(run_id="b"*32), dict(times=9),
                      dict(medicine=3), dict(times=8, medicine=2)]:
            self.assertEqual(self.post({**body, **patch}).status_code, 409)
        for patch in [dict(times=True), dict(medicine="0"), dict(times=0), dict(medicine=-1),
                      dict(stone=0), dict(stage="CE-6"), dict(drops={"a": 1})]:
            self.assertEqual(self.post({**body, **patch}).status_code, 422)
        self.assertEqual(self.post(body, **{"If-Match": '"stale"'}).status_code, 412)
        self.assertEqual(self.post(body, **{"X-MAA-Tools-Identity": "a"*64}).status_code, 409)
        for flag in ("_stop_requested", "_timed_out", "_switching"):
            setattr(self.runner, flag, True)
            self.assertEqual(self.post(body).status_code, 409)
            setattr(self.runner, flag, False)
        self.emit(10002)
        self.assertIsNone(self.read())
        self.assertEqual(self.post(body).status_code, 409)
        self.native.set_task_params.assert_not_called()

    def test_closed_barrier_even_if_report_still_running(self):
        body = self.request()
        self.adapter._receipts.request_interrupt(17)
        self.assertEqual(self.post(body).status_code, 409)
        self.native.set_task_params.assert_not_called()
        self.assertIsNone(self.read())

    def test_ambiguous_call_never_retried_or_reported_as_success(self):
        body = self.request()
        self.native.set_task_params.side_effect = RuntimeError("private native exception")
        response = self.post(body)
        self.assertEqual(response.status_code, 409)
        self.assertNotIn("private", response.text)
        self.assertIsNone(self.read())
        self.assertEqual(self.post(body).status_code, 409)
        self.native.set_task_params.assert_called_once()
        self.assertEqual(self.runner.reports._fights[17]._limit, 8)

    def test_rechecks_after_lock_and_rejects_double_submit(self):
        request = ReduceFight(**self.request())

        async def collide():
            async with self.adapter._native_lock:
                pending = asyncio.create_task(self.runner.reduce_fight(self.identity, request))
                await asyncio.sleep(0)
                self.assertIsNone(self.runner.fight_limit_view(self.identity, RUN))
                with self.assertRaises(LimitConflict):
                    await self.runner.reduce_fight(self.identity, request)
                self.runner._stop_requested = True
            with self.assertRaises(LimitConflict):
                await pending
        asyncio.run(collide())
        self.native.set_task_params.assert_not_called()

    def test_unsupported_or_sensitive_tasks_have_no_offer(self):
        for changes in [dict(stone=1), dict(stone=False), dict(medicine_expire_days=1), dict(series=True),
                        dict(drops={"a": 1}), dict(stage="SSReopen-1"), dict(stage="Annihilation"), dict(series=2),
                        dict(report_to_penguin=True), dict(yituliu_id="private"), dict(times=1, medicine=0)]:
            self.assertIsNone(FightLimit.offer({**PARAMS, **changes}), changes)
        self.assertEqual(FightLimit.offer(dict(stage="1-7", series=0)).view()["times"], 2147483647)
        self.emit(10001)
        for source in ("scheduled", "remote"):
            self.runner.reports._active["source"] = source
            self.assertIsNone(self.runner.fight_limit_view(self.identity, RUN))
        self.runner.reports._active.update(source="queue", simulated=True)
        self.assertIsNone(self.runner.fight_limit_view(self.identity, RUN))
