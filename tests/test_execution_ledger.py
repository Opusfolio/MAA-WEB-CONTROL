import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.events import EventBus
from app.execution_ledger import ExecutionLedger, profile_identity
from app.inventory import stock_with_dual_chips
from app.models import AdbConfig, AppendCall, EventRecord, Profile, TaskDefinition
from app.tools_state import read_tools_state


class ExecutionLedgerTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "ledger.json"
        self.events = EventBus()
        self.clock = datetime(2026, 11, 10, 19, 59, tzinfo=timezone.utc)
        self.ledger = ExecutionLedger(self.path, self.events, now=lambda: self.clock)
        self.profile = Profile(name="daily")
        self.ledger.begin(self.profile)

    def emit(self, message, core_id=1, **outer):
        if core_id in self.ledger._bindings:
            outer.setdefault('taskchain', self.ledger._bindings[core_id].type)
        self.events.publish(EventRecord.now("maa.callback", "", detail={
            "message": message, "details": {"taskid": core_id, **outer},
        }))

    def start(self, kind, core_id=1, **params):
        key = "startup" if kind == "StartUp" else f"test-{core_id}"
        if kind == "StartUp":
            params.setdefault("client_type", "Official")
        self.ledger.bind(core_id, AppendCall(task_id=key, type=kind, params=params))
        self.ledger.dispatch_batch()
        self.emit(10001, core_id, taskchain=kind)

    def depot(self, core_id=1, items=None, terminal=10002):
        self.start("Depot", core_id)
        self.emit(20003, core_id, what="DepotInfo", details={"done": True, "data": items or {"30011": 10}})
        self.emit(terminal, core_id)

    def test_scan_dates_survive_restart_and_use_game_day_and_profile_identity(self):
        self.depot()
        restored = ExecutionLedger(self.path, EventBus(), now=lambda: self.clock)
        self.assertEqual(restored.planning_state(self.profile)["userdata_sync"], {"Depot": "2026-11-10"})
        restored.begin(self.profile)
        self.assertFalse(restored.userdata_due("other", "Daily", "Depot"))
        self.assertTrue(restored.userdata_due("other", "Daily", "OperBox"))
        self.assertTrue(restored.userdata_due("other", "EveryTime", "Depot"))
        self.clock = datetime(2026, 11, 10, 20, 0, tzinfo=timezone.utc)
        self.assertTrue(restored.userdata_due("other", "Daily", "Depot"))
        self.assertFalse(restored.userdata_due("other", "Weekly", "Depot"))
        alternate = self.profile.model_copy(deep=True)
        alternate.adb.address = "other.invalid:5555"
        restored.begin(alternate)
        self.assertTrue(restored.userdata_due("other", "Weekly", "Depot"))
        self.assertNotIn("userdata_sync", restored.planning_state(alternate))

    def test_depot_requires_done_and_same_task_success(self):
        self.start("Depot")
        self.emit(20003, what="DepotInfo", details={"done": True, "data": {"30011": 10}})
        with self.assertRaises(RuntimeError):
            self.ledger.stock("30011")
        self.emit(10002, 2)
        with self.assertRaises(RuntimeError):
            self.ledger.stock("30011")
        self.emit(10002)
        self.assertEqual(self.ledger.stock("30011"), 10)
        self.depot(2, terminal=10000)
        with self.assertRaises(RuntimeError):
            self.ledger.stock("30011")

    def test_tool_snapshots_require_verified_complete_depot_and_survive_failed_scan(self):
        root = Path(self.temp.name)
        self.ledger._tools_root = root
        identity = profile_identity(self.profile)
        self.depot(1, {"A": 20})
        self.depot(2, {"A": 14}, terminal=10000)
        self.depot(3, {"A": 11})
        self.emit(10002, 3)
        self.ledger.account_verified = False
        self.depot(4, {"B": 5})
        data = read_tools_state(root, identity=identity)["depot"]
        self.assertEqual(data["items"][0]["count"], 11)
        self.assertEqual(data["previous"]["items"][0]["count"], 20)
        self.assertNotIn("previous", data["previous"])
        self.assertEqual(read_tools_state(root), {})

    def test_recycle_products_are_not_battle_drops_or_confirmed_stock(self):
        root = self.ledger._tools_root = Path(self.temp.name)
        identity = profile_identity(self.profile)
        self.depot(1, {"30011": 4})
        depot = read_tools_state(root, identity=identity)["depot"]
        self.start("Infrast", 2, mode=0, facility=["Recycle"])
        self.emit(20003, 2, what="InfrastRecycleProduct", subtask="InfrastRewardRecycleProductTask",
                  details={"drops": [{"itemId": "30011", "itemName": "源岩", "quantity": 3}]})
        self.emit(10002, 2)
        self.assertEqual(self.ledger.depot_gains(identity, depot), {})
        self.assertEqual(self.ledger.stock("30011"), 4)
        self.assertEqual(read_tools_state(root, identity=identity)["depot"], depot)

    def test_depot_gains_require_same_scan_verified_drop_and_terminal(self):
        root = self.ledger._tools_root = Path(self.temp.name)
        identity = profile_identity(self.profile)
        self.depot(1, {"30011": 4, "3401": 2, "event": 1})
        depot = read_tools_state(root, identity=identity)["depot"]
        self.assertEqual(self.ledger.depot_gains(identity, depot), {})
        self.start("Fight", 2)
        self.emit(20003, 2, what="FightTimes", details={"series": 1, "sanity_cost": 6})
        ids = ["30011", "30012", "3401", "event"]
        self.emit(20003, 2, what="StageDrops", details={
            "stage": {"stageCode": "1-7"}, "cur_times": 1,
            "drops": [{"itemId": key, "quantity": 2} for key in ids],
            "stats": [{"itemId": key, "quantity": 999, "addQuantity": 2} for key in ids]})
        self.assertIsNone(self.ledger.depot_gains(identity, depot))
        self.emit(10002, 2)
        restored = ExecutionLedger(self.path, EventBus())
        self.assertEqual(restored.depot_gains(identity, depot), {"30011": 2})
        self.assertEqual(read_tools_state(root, identity=identity)["depot"], depot)
        self.assertIsNone(restored.depot_gains("different", depot))
        for patch in ({"scan_id": "other"}, {"synced_at": "old"}, {"items": []}, {"items": depot["items"][:1]*3}):
            self.assertIsNone(restored.depot_gains(identity, {**depot, **patch}))
        self.depot(3, {"30011": 4, "3401": 2, "event": 1})
        self.assertIsNone(self.ledger.depot_gains(identity, depot))  # timestamp reused
        latest = read_tools_state(root, identity=identity)["depot"]
        self.assertEqual(self.ledger.depot_gains(identity, latest), {})
        self.start("Fight", 4)
        self.emit(20003, 4, what="StageDrops", details={"drops": [{"itemId": "30011", "quantity": 1}]})
        self.emit(10002, 4)
        self.assertIsNone(self.ledger.depot_gains(identity, latest))

    def test_two_depots_bound_before_first_run_do_not_restore_failed_snapshot(self):
        for core_id in (1, 2):
            self.ledger.bind(core_id, AppendCall(task_id=str(core_id), type="Depot", params={}))
        self.ledger.dispatch_batch()
        self.emit(10001)
        self.emit(20003, what="DepotInfo", details={"done": True, "data": {"30011": 12}})
        self.emit(10002)
        self.assertEqual(self.ledger.snapshot(self.profile)["inventory"]["items"]["30011"], 12)
        self.assertIsNone(self.ledger.dispatched_stock("30011"))  # second scan still in flight
        self.emit(10001, 2)
        self.emit(10000, 2)
        self.assertFalse(self.ledger.snapshot(self.profile)["inventory"]["trusted"])

    def test_missing_or_empty_depot_data_never_becomes_trusted(self):
        for data in (None, {}, {"30011": -1}, {"30011": True}, {" 30011": 3}, {"a": 1, "b": 1.5},
                     '{"30011": 3, "30011": 4}', {"a": 2147483648}):
            with self.subTest(data=data):
                self.ledger.begin(self.profile)
                self.start("Depot")
                self.emit(20003, what="DepotInfo", details={"done": True, "data": data})
                self.emit(10002)
                with self.assertRaises(RuntimeError):
                    self.ledger.inventory()

    def test_account_alias_disabled_startup_and_unknown_login(self):
        self.profile.tasks = [TaskDefinition(id="startup", type="StartUp", enabled=False, params={"account_name": "account-a"})]
        identity = profile_identity(self.profile)
        self.profile.tasks[0].enabled = True
        self.assertEqual(identity, profile_identity(self.profile))
        self.ledger.begin(self.profile)
        self.depot()
        with self.assertRaisesRegex(RuntimeError, "账号"):
            self.ledger.stock("30011")
        self.start("StartUp", 2, account_name="account-a")
        self.emit(10002, 2, taskchain="StartUp")
        self.depot(3)
        self.assertEqual(self.ledger.stock("30011"), 10)
        other = self.profile.model_copy(deep=True)
        other.adb.address = "other:5555"
        self.assertEqual(self.ledger.snapshot(other), {})

    def test_disabled_startup_does_not_verify_account_or_pollute_old_stock(self):
        self.profile.tasks = [TaskDefinition(id="startup", type="StartUp", params={"account_name": "account-b"})]
        self.ledger.begin(self.profile)
        self.start("StartUp", 8, account_name="account-b")
        self.emit(10002, 8, taskchain="StartUp")
        self.depot()
        self.ledger.begin(self.profile)
        self.start("StartUp", 2, account_name="account-b", enable=False)
        self.emit(10002, 2, taskchain="StartUp")
        self.assertFalse(self.ledger.account_verified)
        self.start("Fight", 3)
        self.emit(20003, 3, what="StageDrops", details={"stats": [{"itemId": "30011", "addQuantity": 100}]})
        self.assertEqual(self.ledger.snapshot(self.profile)["inventory"]["items"]["30011"], 10)
        self.start("StartUp", 4, account_name="account-b")
        self.emit(10002, 4, taskchain="StartUp")
        self.assertTrue(self.ledger.account_verified)
        self.start("StartUp", 5, account_name="account-a")
        self.assertFalse(self.ledger.account_verified)

    def test_credit_once_requires_success_callback_and_resets_at_server_four(self):
        call = AppendCall(task_id="mall", type="Mall", params={"visit_friends": True, "visit_friends_once": True, "credit_fight": True, "credit_fight_once": True})
        self.start("Mall", credit_fight=True)
        self.emit(10002)
        self.emit(20002, subtask="ProcessTask", details={"task": "StageDrops-Stars-3"})
        self.assertTrue(self.ledger.prepare(call).params["credit_fight"])
        self.start("Mall", 2, visit_friends=True, credit_fight=True)
        self.emit(20002, 2, subtask="ProcessTask", details={"task": "Copilot@StageDrops-Stars-3"})
        self.assertFalse(self.ledger.prepare(call).params["credit_fight"])
        self.assertTrue(self.ledger.prepare(call).params["visit_friends"])
        self.emit(20002, 2, subtask="ProcessTask", details={"task": "VisitLimited"})
        self.assertFalse(self.ledger.prepare(call).params["visit_friends"])
        before_reset = ExecutionLedger(self.path, EventBus(), now=lambda: self.clock)
        before_reset.begin(self.profile)
        self.assertFalse(before_reset.prepare(call).params["credit_fight"])
        self.clock = datetime(2026, 11, 10, 20, 0, tzinfo=timezone.utc)
        self.assertTrue(self.ledger.prepare(call).params["visit_friends"])
        reloaded = ExecutionLedger(self.path, EventBus(), now=lambda: self.clock)
        reloaded.begin(self.profile)
        self.assertTrue(reloaded.prepare(call).params["credit_fight"])

    def test_mall_success_is_scoped_to_enabled_subtask_account_and_active_binding(self):
        call = AppendCall(task_id="mall", type="Mall", params={
            "visit_friends": True, "visit_once": True, "credit_fight": True, "mall_fight_once": True, "shopping": True,
        })
        self.start("Mall", visit_friends=True, credit_fight=False)
        self.emit(20001, subtask="ProcessTask", details={"task": "VisitLimited"})
        self.emit(20002, subtask="ProcessTask", taskchain="Fight", details={"task": "VisitLimited"})
        self.emit(20002, subtask="ProcessTask", details={"task": "StageDrops-Stars-3"})
        self.emit(20002, subtask="ProcessTask", details={"task": "VisitFriendsFailed"})
        self.assertNotIn("daily", self.ledger.snapshot(self.profile))
        self.emit(20002, subtask="ProcessTask", details={"task": "Mall@VisitNextBlack"})
        self.emit(10000)  # A later failure cannot undo a confirmed subtask.
        self.assertEqual(self.ledger.prepare(call).params, {"visit_friends": False, "credit_fight": True, "shopping": True})
        self.assertTrue(call.params["visit_friends"])
        self.profile.tasks = [TaskDefinition(id="startup", type="StartUp", params={"account_name": "other"})]
        self.ledger.begin(self.profile)
        self.start("Mall", visit_friends=True)
        self.emit(20002, subtask="ProcessTask", details={"task": "VisitNextBlack"})
        self.assertTrue(self.ledger.prepare(call).params["visit_friends"])

    def test_rotate_only_on_matching_verified_success_and_resume_by_task_file_and_profile(self):
        root = self.path.parent
        plans = root / "resource" / "custom_infrast"
        plans.mkdir(parents=True)
        for filename in ("a.json", "b.json"):
            (plans / filename).write_text('{"plans": [{"rooms":{}}, {"rooms":{}}, {"rooms":{}}]}', encoding="utf-8")
        call = AppendCall(task_id="base", type="Infrast", params={
            "mode": 10000, "filename": "a.json", "plan_mode": "rotate", "plan_index": 1,
            "weekly_schedule": True, "weekdays": [0],
        })
        for core_id, terminal in enumerate((10000, 10004, 10002), start=1):
            prepared = self.ledger.prepare(call, source_dir=root)
            self.assertEqual(prepared.params["plan_index"], 1)
            self.assertEqual(Path(prepared.params["filename"]), (plans / "a.json").resolve())
            self.assertFalse({"plan_mode", "weekly_schedule", "weekdays"} & prepared.params.keys())
            self.ledger.bind(core_id, prepared)
            self.ledger.dispatch_batch()
            self.emit(10002, core_id)  # Not started.
            self.emit(10001, core_id, taskchain="Infrast")
            self.emit(10002, core_id + 10)
            self.emit(10002, core_id, taskchain="Mall")
            self.emit(terminal, core_id, taskchain="Infrast")
            self.emit(10002, core_id)  # Never advance on a duplicate or late completion.
            self.ledger.finish_rotations(True)
        restarted = ExecutionLedger(self.path, EventBus())
        restarted.begin(self.profile)
        self.assertEqual(restarted.prepare(call, source_dir=root).params["plan_index"], 2)
        other = call.model_copy(deep=True)
        other.task_id = "other"
        self.assertEqual(restarted.prepare(other, source_dir=root).params["plan_index"], 1)
        other.task_id = call.task_id
        other.params["filename"] = "b.json"
        self.assertEqual(restarted.prepare(other, source_dir=root).params["plan_index"], 1)
        restarted.begin(Profile(name="other"))
        self.assertEqual(restarted.prepare(call, source_dir=root).params["plan_index"], 1)
        self.profile.tasks = [TaskDefinition(id="startup", type="StartUp", params={"account_name": "unverified"})]
        self.ledger.begin(self.profile)
        self.ledger.bind(5, self.ledger.prepare(call, source_dir=root))
        self.emit(10001, 5)
        self.emit(10002, 5)
        self.assertNotIn("infrast", self.ledger.snapshot(self.profile))

    def test_fight_chain_timestamps_preserve_first_settlement_and_rounds(self):
        begin = self.clock
        self.start("Fight", stage="1-7")
        for step in (1, 2):
            self.emit(20003, what="FightTimes", details={"series": 6, "sanity_cost": 36})
            self.clock = begin + timedelta(seconds=step*150)
            self.emit(20003, what="StageDrops", details={"stage": {"stageCode": "1-7"}, "drops": []})
        self.clock += timedelta(seconds=6)
        self.emit(10002)
        report, = ExecutionLedger(self.path, EventBus()).snapshot(self.profile)["reports"]
        self.assertEqual(report["chain_started_at"], begin.isoformat())
        self.assertEqual(report["chain_ended_at"], self.clock.isoformat())
        self.assertEqual(report["started_at"], (begin + timedelta(seconds=150)).isoformat())
        self.assertEqual(report["day"], "2026-11-11")
        self.assertEqual((report["rounds"], report["battles"]), (2, 12))

    def test_no_time_for_cancelled_reversed_or_split_chains(self):
        for core_id, end in enumerate((10000, 10004, 10002, 10002, 10002), 1):
            self.start("Fight", core_id, stage="1-7")
            self.emit(20003, core_id, what="FightTimes", details={"series": 1, "sanity_cost": 6})
            self.clock += timedelta(minutes=2)
            self.emit(20003, core_id, what="StageDrops", details={"stage": {"stageCode": "1-7"}, "drops": []})
            if core_id == 3:
                self.clock -= timedelta(minutes=1)
            if core_id == 4:
                self.emit(20003, core_id, what="FightTimes", details={"series": 1, "sanity_cost": 6})
                self.emit(20003, core_id, what="StageDrops", details={"stage": {"stageCode": "1-8"}, "drops": []})
            if core_id == 5:
                self.emit(20003, core_id, what="StageDrops", details={"stage": {"stageCode": "1-7"}, "drops": []})
            self.emit(end, core_id)
        rows = self.ledger.snapshot(self.profile)["reports"]
        self.assertEqual(len(rows), 6)
        self.assertTrue(all("chain_started_at" not in r and "chain_ended_at" not in r for r in rows))

    def test_reopen_multidigit_queue_receipts_and_drops_count_once_in_either_order(self):
        self.start("Fight", stage="SSReopen-XX")
        stages = ["XX-10", "XX-11", "XX-12", "XX-24", "XX-100"]
        for index, stage in enumerate(stages):
            self.emit(20003, what="FightTimes", details={"sanity_cost": 18, "series": 1})
            drops = {"stage": {"stageCode": stage}, "drops": [{"itemId": "A", "quantity": 2}]}
            if index % 2 == 0:
                self.emit(20003, what="StageDrops", details=drops)
            self.emit(20003, what="StageQueueMissionCompleted", details={"stage_code": stage, "stars": 3})
            if index == 1:
                self.emit(20003, what="StageDrops", details=drops)
        self.emit(10002)
        reports = self.ledger.snapshot(self.profile)["reports"]
        self.assertEqual([row["stage"] for row in reports], stages)
        self.assertEqual(sum(row["drops"].get("A", {}).get("quantity", 0) for row in reports), 8)
        for row in reports:
            self.assertEqual((row["battles"], row["rounds"], row["stars"], row["sanity"]), (1, 1, 3, 18))

    def test_fight_counts_per_round_not_cumulative_and_consumes_multiplier(self):
        self.depot()
        self.start("Fight", 2)
        self.emit(20003, 2, what="FightTimes", details={"series": 6, "sanity_cost": 37})
        for invalid in ({"count":True}, {"count":"bad"}, {"count":1, "is_expiring":"false"}):
            self.emit(20003, 2, what="UseMedicine", details=invalid)
        self.emit(20003, 2, what="UseMedicine", details={"count": 2})
        self.emit(20003, 2, what="UseMedicine", details={"count": 1, "is_expiring": True})
        self.emit(20001, 2, subtask="ProcessTask", details={"task": "StoneConfirm"})
        details = {"stage": {"stageCode": "1-7"}, "cur_times": 6,
                   "drops": [{"itemId": "30011", "quantity": 7}],
                   "stats": [{"itemId": "30011", "quantity": 999, "addQuantity": 7}]}
        self.emit(20003, 2, what="StageDrops", details=details)
        self.emit(20003, 2, what="StageDrops", details={"drops": [{"itemId": "30011", "quantity": 1}]})
        self.emit(10002, 2)
        report = self.ledger.snapshot(self.profile)["reports"][0]
        self.assertEqual((report["battles"], report["rounds"], report["sanity"]), (7, 2, 37))
        self.assertFalse(report["sanity_known"])
        self.assertEqual((report["medicine"], report["expiring_medicine"], report["stone"]), (2, 1, 1))
        self.assertEqual(report["drops"]["30011"]["quantity"], 8)
        self.assertEqual(self.ledger.snapshot(self.profile)["inventory"]["items"]["30011"], 17)
        with self.assertRaises(RuntimeError):  # second settlement lacks stats.addQuantity
            self.ledger.stock("30011")

    def test_unstarted_callbacks_ignored_and_report_day_change_closes_previous(self):
        self.ledger.bind(1, AppendCall(task_id="fight", type="Fight", params={}))
        self.ledger.dispatch_batch()
        self.emit(20003, what="StageDrops", details={})
        self.assertNotIn("reports", self.ledger.snapshot(self.profile))
        self.emit(10001)
        self.emit(20003, what="StageDrops", details={"stage": {"stageCode": "1-7"}})
        self.clock = datetime(2026, 11, 10, 20, 0, tzinfo=timezone.utc)
        self.emit(20003, what="StageDrops", details={"stage": {"stageCode": "1-7"}})
        self.emit(10000)
        self.emit(10004)
        reports = self.ledger.snapshot(self.profile)["reports"]
        self.assertEqual([r["status"] for r in reports], ["continued", "failed"])
        self.assertEqual([r["day"] for r in reports], ["2026-11-10", "2026-11-11"])

    def test_one_success_cannot_supply_another_plans_missing_evidence(self):
        self.start('OperProgress', plans=[dict(name='甲', role='Warrior', elite=2), dict(name='甲', role='Medic', elite=1)])
        call = self.ledger._bindings[1]
        for _ in range(2):
            self.emit(20003, what='OperProgressDetail', details=dict(name='甲',role='Warrior',elite=1,result='Success'))
        self.assertEqual(self.ledger.missing_evidence(call), 'missing_receipt')
        self.emit(20003, what='OperProgressDetail', details=dict(name='甲',role='Medic',elite=1,result='Success'))
        # Even a success for every operator cannot stand in for each target and the final summary.
        self.assertEqual(self.ledger.missing_evidence(call), 'missing_receipt')
        self.emit(20003, what='OperProgressDetail', details=dict(name='甲',role='Warrior',result='Failed'))
        self.assertEqual(self.ledger.missing_evidence(call), 'task_error')
        self.emit(10002)
        self.start('Award', 2, award=True)
        self.emit(10002, 2)
        self.start('Recruit', 3, times=1)
        self.emit(10002, 3)
        data = ExecutionLedger(self.path, EventBus()).snapshot(self.profile)
        key = self.ledger._run
        self.assertEqual(data['progress']['Medic:甲']['actions'][0]['run_id'], key)
        self.assertEqual(data['routine_receipts'][-1]['run_id'], key)
        self.assertEqual(data['recruit_receipts'][0]['run_id'], key)

    def test_mastery_start_is_an_action_but_not_a_confirmed_level(self):
        self.start("OperProgress", plans=[dict(name="甲", role="Medic", skill_mastery=[2, 1, 0])])
        base = dict(name="甲", role="Medic", result="Success")

        def send(reason, levels, **fields):
            self.emit(20003, what="OperProgressDetail", details={
                **base, "result_detail": reason, "skill_mastery": levels, **fields})

        for reason, levels in (("PrerequisiteTraining", [2, 0, 0]), ("Completed", [1, 0, 0]),
                               ("AlreadySatisfied", [1, 0, 0]), ("AlreadySatisfied", [0, 0, 3]),
                               ("Completed", [2, 1, 0]), ("Completed", [0, True, 0]),
                               ("PrerequisiteTraining", []), ("Completed", [0, 0, 0])):
            send(reason, levels)
        send("PrerequisiteTraining", [1, 0, 0], elite=1)
        self.assertNotIn("progress", self.ledger.snapshot(self.profile))
        send("PrerequisiteTraining", [1, 0, 0])
        self.assertEqual(self.ledger.missing_evidence(self.ledger._bindings[1]), "missing_receipt")
        send("Completed", [2, 0, 0])
        item = self.ledger.snapshot(self.profile)["progress"]["Medic:甲"]
        self.assertNotIn("skill_mastery", item)
        self.assertEqual([a["training_mastery"] for a in item["actions"]], [[1, 0, 0], [2, 0, 0]])
        send("AlreadySatisfied", [0, 3, 0])
        stored = ExecutionLedger(self.path, EventBus()).snapshot(self.profile)["progress"]["Medic:甲"]
        self.assertEqual(stored["skill_mastery"], [0, 3, 0])
        self.assertEqual(stored["actions"][-1]["skill_mastery"], [0, 3, 0])

    def test_only_admitted_growth_chain_can_authorize_this_runs_cleanup(self):
        plan = dict(name="甲", role="Caster", elite=2, skill_mastery=[0, 2, 0])
        self.start("OperProgress", plans=[plan])
        common = dict(name="甲", role="Caster", result="Success", result_detail="Completed")
        for fields in (dict(elite=2), dict(skill_mastery=[0, 2, 0])):
            self.emit(20003, what="OperProgressDetail", details={**common, **fields})
        self.emit(20003, what="OperProgressSummary", details=dict(success=2, failed=0, skipped=0, finished=[plan]))
        self.assertFalse(self.ledger.verified_growth())
        call = self.ledger._bindings[1]
        self.emit(10002)
        evidence = self.ledger.verified_growth()
        self.assertEqual(self.ledger.missing_evidence(call), "")
        self.assertEqual(evidence["test-1"]["cleared"], [(0, "elite")])
        self.assertEqual(evidence["test-1"]["training"], 1)
        evidence["test-1"]["plans"].clear()
        self.assertEqual(self.ledger.verified_growth()["test-1"]["plans"], [plan])
        self.emit(20003, what="OperProgressDetail", details={**common, "elite": 2})
        self.emit(10002)
        self.ledger.end()
        self.assertFalse(self.ledger.verified_growth())
        restored = ExecutionLedger(self.path, EventBus())
        self.assertEqual(restored.snapshot(self.profile)["progression_runs"], [
            dict(run_id=self.ledger._run, verified=True, total=2, reached=1, training=1)])
        restored.begin(self.profile)
        self.assertFalse(restored.verified_growth())
        other = self.profile.model_copy(deep=True)
        other.adb.address = "other"
        self.assertNotIn("progression_runs", restored.snapshot(other))

    def test_incomplete_and_failed_growth_chains_never_reuse_a_past_success(self):
        plan = dict(name="甲", role="Caster", elite=1)
        for terminal, summary in [(10000, True), (10004, True), (10002, False)]:
            self.ledger.begin(self.profile)
            self.start("OperProgress", plans=[plan])
            self.emit(20003, what="OperProgressDetail", details=dict(plan, result="Success", result_detail="Completed"))
            if summary:
                self.emit(20003, what="OperProgressSummary", details=dict(success=1, failed=0, skipped=0, finished=[plan]))
            self.emit(terminal)
            self.assertFalse(self.ledger.verified_growth())
            self.assertFalse(self.ledger.snapshot(self.profile)["progression_runs"][-1]["verified"])

    def test_progress_aggregates_actions_and_separates_roles(self):
        self.start("OperProgress", plans=[dict(name="阿米娅", role="Caster", elite=2, skill_level=7, skill_mastery=[1, 3, 0]),
                                         dict(name="阿米娅", role="Warrior", elite=1)])
        for detail in ({"elite": 2}, {"skill_level": 7}, {"skill_mastery": [1, 0, 0]}, {"skill_mastery": [0, 3, 0]}, {"result": "Failed"}):
            self.emit(20003, what="OperProgressDetail", details={"name": "阿米娅", "role": "Caster", "result": "Success", **detail})
        self.emit(20003, what="OperProgressDetail", details={"name": "阿米娅", "role": "Warrior", "elite": 1, "result": "Success"})
        progress = self.ledger.snapshot(self.profile)["progress"]
        self.assertEqual(progress["Caster:阿米娅"]["skill_mastery"], [1, 3, 0])
        self.assertEqual(progress["Caster:阿米娅"]["elite"], 2)
        self.assertEqual(progress["Caster:阿米娅"]["skill_level"], 7)
        self.assertEqual(progress["Warrior:阿米娅"]["elite"], 1)

    def test_corrupt_ledger_is_preserved_and_optional(self):
        self.path.write_text("{broken", encoding="utf-8")
        ledger = ExecutionLedger(self.path, self.events)
        self.assertFalse(ledger.available)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{broken")

    def test_pre_dispatch_wrong_chain_duplicate_and_late_receipts_never_authenticate_a_depot(self):
        self.ledger.bind(1, AppendCall(task_id="scan", type="Depot", params={}))
        def scan(chain="Depot"):
            self.emit(10001, taskchain=chain)
            self.emit(20003, taskchain=chain, what="DepotInfo", details={"done": True, "data": {"30011": 0}})
            self.emit(10002, taskchain=chain)
        scan()
        self.assertFalse(self.path.exists())
        self.ledger.dispatch_batch()
        scan("Fight")
        self.assertFalse(self.ledger.task_succeeded("scan"))
        self.assertIsNone(self.ledger.dispatched_stock("30011"))
        self.emit(10001)
        self.emit(20003, what="DepotInfo", taskchain="Fight", details={"done": True, "data": {"30011": 10}})
        self.emit(10002)
        scan()
        self.assertFalse(self.ledger.task_succeeded("scan"))
        self.depot(2, {"30011": 0})
        self.assertEqual(self.ledger.stock("30011"), 0)
        with self.assertRaises(RuntimeError):
            self.ledger.stock("30012")
        self.start("Depot", 3)
        for n in (2, 10):
            self.emit(20003, 3, what="DepotInfo", details={"done": True, "data": {"30011": n}})
        self.emit(10002, 3)
        self.assertFalse(self.ledger.task_succeeded("test-3"))
        self.assertIsNone(ExecutionLedger(self.path, EventBus()).stock_reading(self.profile, "30011"))

    def test_shutdown_fence_survives_reopen_even_without_start_or_terminal(self):
        for kind in ("Fight", "OperProgress", "Depot"):
            with self.subTest(kind=kind):
                self.ledger.begin(self.profile)
                self.depot()
                self.ledger.bind(2, AppendCall(task_id="second", type=kind, params={}))
                self.ledger.dispatch_batch()
                self.assertIsNone(ExecutionLedger(self.path, EventBus()).stock_reading(self.profile, "30011"))
                self.emit(10001, 2)
                self.events.emit("runner.stopping", "")
                self.emit(10002, 2)
                self.ledger.end()
                self.assertIsNone(ExecutionLedger(self.path, EventBus()).stock_reading(self.profile, "30011"))
                self.ledger.begin(self.profile)
                self.start("Fight", 3)
                self.emit(20003, 3, what="StageDrops", details={"drops":[{"itemId":"30011", "quantity":1}],
                          "stats":[{"itemId":"30011", "addQuantity":1}]})
                self.emit(10002, 3)
                self.assertIsNone(self.ledger.dispatched_stock("30011"))
                self.depot(4, {"30011": 23})
                self.assertEqual(self.ledger.stock("30011"), 23)

    def test_progress_requires_matching_objective_and_only_success_advances(self):
        self.depot()
        self.start("OperProgress", 2, plans=[dict(name="甲", role="Medic", elite=1)])
        action = dict(name="甲", role="Medic", elite=1, result="Success")
        for change in (dict(name="乙"), dict(role="Sniper"), dict(result=None), dict(elite=2),
                       dict(elite=True), dict(elite=None, skill_mastery=[1, 2, 0])):
            self.emit(20003, 2, what="OperProgressDetail", details={**action, **change})
        self.assertNotIn("progress", self.ledger.snapshot(self.profile))
        self.emit(20003, 2, what="OperProgressDetail", details={**action, "result":"Failed", "unrelated":"private"})
        self.emit(10000, 2)
        self.emit(20003, 2, what="OperProgressDetail", details=action)
        record = self.ledger.snapshot(self.profile)["progress"]["Medic:甲"]
        self.assertNotIn("elite", record)
        self.assertNotIn("private", str(record))
        self.assertIsNone(self.ledger.dispatched_stock("30011"))
        self.assertIsNone(ExecutionLedger(self.path, EventBus()).stock_reading(self.profile, "30011"))

    def test_material_synthesis_also_expires_preexisting_stock(self):
        self.depot()
        self.start("Custom", 2, task_names=["MiniGame@MaterialSynthesis@Begin"])
        self.emit(10002, 2)
        self.assertIsNone(self.ledger.dispatched_stock("30011"))
        self.assertIsNone(ExecutionLedger(self.path, EventBus()).stock_reading(self.profile, "30011"))

    def test_ambiguous_id_is_rejected_before_stock_changing_batch(self):
        self.depot()
        self.ledger.bind(1, AppendCall(task_id="fight", type="Fight", params={}))
        with self.assertRaisesRegex(RuntimeError, "重复"):
            self.ledger.dispatch_batch()
        self.assertEqual(self.ledger.stock("30011"), 10)

    def test_dual_chip_formula_is_counted_without_consuming_materials(self):
        items = {"3212": 3, "3213": 2, "32001": 99}
        definitions = {"3213": {"formula": {"3212": 2, "32001": 1}}, "other": {"formula": {"3212": 3}}}
        self.assertEqual(stock_with_dual_chips("3212", items, definitions, True), 7)
        self.assertEqual(stock_with_dual_chips("3212", items, definitions, False), 3)
        self.assertEqual(items["32001"], 99)
