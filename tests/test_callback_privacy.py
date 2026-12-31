"""Privacy at the MaaCore input boundary; no framework, handle or device."""
import json
import unittest

from app.callback_privacy import decode_callback_details, login_callback
from app.callback_safety import CallbackBarrier


SECRET = "测试登录名-9f85****97@private.invalid"
CHAIN = {"taskchain": "StartUp", "taskid": 17}


class CallbackPrivacyTest(unittest.TestCase):
    def decode(self, value):
        result = decode_callback_details(json.dumps(value, ensure_ascii=False).encode())
        self.assertNotIn(SECRET, json.dumps(result, ensure_ascii=False))
        return result

    def test_switch_ocr_is_not_a_public_login_receipt(self):
        route = {**CHAIN, "what": "AccountSwitch", "subtask": "AccountSwitchTask"}
        source = {**route, "details": {"account_name": SECRET, "current_account": SECRET,
                                      "extra": [{"ocr": SECRET}]}, "message": SECRET, "event": SECRET}
        self.assertEqual(self.decode(source), {**route, "details": {}})
        self.assertEqual(source["details"]["account_name"], SECRET)
        for alias in ({"event": "AccountSwitch"}, {"type": "switch-account"},
                      {"subtask": "class asst::AccountSwitchTask"}):
            self.assertEqual(self.decode({**alias, "details": SECRET}), {**alias, "details": {}})

    def test_no_free_text_or_unrelated_screenshot_events_in_login_route(self):
        for key in ("what", "type", "event", "subtask"):
            self.assertEqual(self.decode({**CHAIN, key: SECRET}), CHAIN)
        self.assertEqual(self.decode({"taskchain": SECRET, "what": "AccountSwitch"}), {"what": "AccountSwitch"})
        self.assertEqual(self.decode({**CHAIN, "what": "StageDrops"}), CHAIN)
        for reason in ("Disconnect", "ResolutionChanged"):
            self.assertEqual(self.decode({**CHAIN, "what": reason})["what"], reason)

    def test_nested_login_fields_removed_without_damaging_non_login_payloads(self):
        item = {"id": "char_100", "name": "示例", "level": 37}
        actor = {**item, "target-account": SECRET, "AccountName": SECRET, "current_account": SECRET,
                 "account": {"text": SECRET}, "login_name": SECRET, "userID": SECRET}
        payload = {"taskid": 19, "what": "OperBoxInfo", "details": {"own_opers": [actor], "done": True}}
        self.assertEqual(self.decode(payload)["details"], {"own_opers": [item], "done": True})
        self.assertEqual(decode_callback_details(payload), self.decode(payload))
        self.assertIn("account", actor)
        for callback in ({"what": "Screencap", "async_call_id": 23, "details": {"ret": True}},
                         {"what": "DepotInfo", "details": {"data": '{"30011":7}', "done": True}},
                         {"taskchain": "Fight", "details": {"stage": {"stageCode": "1-7"}}}):
            self.assertEqual(self.decode(callback), callback)
            self.assertFalse(login_callback(callback))

    def test_malformed_callbacks_never_echo_truncated_login_text(self):
        raw = '{"what":"AccountSwitch","details":{"account_name":"' + SECRET
        for value in (raw, raw.encode() + b'\xff', json.dumps(raw), json.dumps([SECRET]),
                      '[' * 1200 + raw, None, ""):
            self.assertEqual(decode_callback_details(value), {})

    def test_preserves_both_login_paths_and_exact_completion_ids(self):
        for switch in (False, True):  # Already selected accounts need not send AccountSwitch.
            barrier = CallbackBarrier([17], switch_ids=[17])
            self.assertTrue(barrier.accept(10001, self.decode({**CHAIN, "account_name": SECRET})))
            if switch:
                raw = {**CHAIN, "what": "AccountSwitch", "details": {"account_name": SECRET}}
                self.assertTrue(barrier.accept(20003, self.decode(raw)))
            self.assertFalse(barrier.task_completed(17))
            self.assertTrue(barrier.accept(10002, self.decode(CHAIN)))
            self.assertFalse(barrier.accept(3, self.decode({**CHAIN, "finished_tasks": [99]})))
            self.assertTrue(barrier.accept(3, self.decode({**CHAIN, "finished_tasks": [17]})))
            self.assertEqual(barrier.status, "Completed")

    def test_login_resource_error_keeps_dispatch_only_and_hides_private_names(self):
        barrier = CallbackBarrier([17], switch_ids=[17])
        self.assertTrue(barrier.accept(10001, CHAIN))
        error = self.decode({**CHAIN,"subtask":"ProcessTask","what":"UnknownTask",
                             "first":[SECRET],"details":{"tasks":[SECRET],"name":SECRET}})
        self.assertNotIn(SECRET,repr(error))
        self.assertTrue(barrier.accept(20000,error))
        self.assertEqual(barrier.reason,"resource_mismatch")

    def test_login_failure_retains_fatal_codes_but_no_ocr_or_diagnostics(self):
        for code in ("OutOfMemory", "GpuDeviceRemoved"):
            barrier = CallbackBarrier([17], switch_ids=[17])
            self.assertTrue(barrier.accept(10001, self.decode(CHAIN)))
            failed = self.decode({**CHAIN, "details": {"error": code, "output": SECRET}})
            self.assertTrue(login_callback(failed))
            self.assertTrue(barrier.accept(10000, failed))
            self.assertEqual(barrier.reason, "gpu_device_removed" if code == "GpuDeviceRemoved" else "out_of_memory")
        self.decode({**CHAIN, "details": {"error": SECRET}})

    def test_never_coerces_a_bad_id_into_an_accepted_receipt(self):
        barrier = CallbackBarrier([17], switch_ids=[17])
        self.assertTrue(barrier.accept(10001, self.decode(CHAIN)))
        self.assertTrue(barrier.accept(10002, self.decode(CHAIN)))
        for bad in ("17", False, None, {"account": SECRET}):
            self.assertFalse(barrier.accept(3, self.decode({**CHAIN, "taskid": bad, "finished_tasks": [17]})))
            self.assertFalse(barrier.accept(3, self.decode({**CHAIN, "finished_tasks": [bad]})))
        self.assertIsNone(barrier.status)
