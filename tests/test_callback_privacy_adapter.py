"""Exercise actual adapter publication with synthetic receipts, no Core or ADB."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from app.callback_safety import CallbackBarrier
from app.events import EventBus
from app.logs import MaaLogService
from app.maa_adapter import OfficialMaaAdapter


class AdapterCallbackPrivacyTest(unittest.IsolatedAsyncioTestCase):
    async def test_unbound_start_plugin_is_diagnostic_only_during_live_startup(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        bus = EventBus()
        logs = MaaLogService(bus)
        captures = []
        logs.set_thumbnail_callback(captures.append)
        adapter = OfficialMaaAdapter(root, root, python_dir=None, events=bus, log_service=logs)
        adapter._receipts = CallbackBarrier([17, 18])
        startup = {'taskchain':'StartUp', 'taskid':17}
        fault = {**startup, 'taskid':0, 'subtask':'StartGameTask', 'details':{'ocr':'private-ocr'}}
        adapter._handle_callback(20000, fault)
        adapter._handle_callback(10001, startup)
        adapter._handle_callback(20000, fault)
        adapter._has_started = True
        for key in (False, 0.0, None, 18, -1, '0'):
            adapter._handle_callback(20000, {**fault, 'taskid':key})
        adapter._consume_callback(adapter._generation, CallbackBarrier([17]), 20000, fault)
        adapter._handle_callback(20000, fault)
        self.assertIsNone(adapter.task_chain_status)
        adapter._handle_callback(10002, startup)
        adapter._handle_callback(20000, fault)
        adapter._handle_callback(10001, {'taskchain':'Award', 'taskid':18})
        adapter._handle_callback(20000, fault)
        adapter._handle_callback(10002, {'taskchain':'Award', 'taskid':18})
        adapter._handle_callback(3, {'finished_tasks':[17,18]})
        self.assertEqual(adapter.task_chain_status, "Completed")
        self.assertNotIn(20000, [e.detail["message"] for e in adapter.callback_events])
        errors = [e for e in bus.recent() if e.type == 'maa.sub_task.error']
        self.assertEqual(len(errors), 1)
        self.assertIn('启动游戏客户端失败', errors[0].message)
        self.assertIn('启动游戏客户端失败', str(logs.cards()))
        self.assertNotIn('private-ocr', str(bus.recent()))
        self.assertEqual(captures, [])

    async def test_bound_game_plugin_failures_do_not_publish_raw_client_details(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for chain, plugin, label in [('StartUp','StartGameTask','启动游戏客户端失败'),
                                     ('CloseDown','StopGameTask','退出游戏失败')]:
            bus = EventBus()
            logs = MaaLogService(bus)
            adapter = OfficialMaaAdapter(root, root, python_dir=None, events=bus, log_service=logs)
            adapter._receipts = CallbackBarrier([17,18])
            adapter._has_started = True
            data = {'taskid':17, 'taskchain':chain}
            adapter._handle_callback(10001, data)
            fault = {**data, 'subtask':plugin, 'what':'private-client', 'details':{'command':'private-adb'}}
            adapter._handle_callback(20000, {**fault, 'taskid':18})
            if chain == 'CloseDown':
                adapter._handle_callback(20000, {**fault, 'taskid':0})
            adapter._handle_callback(20000, json.dumps(fault).encode())
            self.assertIsNone(adapter.task_chain_status)
            adapter._handle_callback(10000, data)
            adapter._handle_callback(20000, fault)
            self.assertEqual(adapter.task_chain_status, 'Failed')
            self.assertEqual([e.detail['message'] for e in adapter.callback_events], [10001,20000,10000])
            self.assertEqual(adapter.callback_events[1].detail['details'], {**data, 'subtask':plugin})
            self.assertIn(label, str(logs.cards()))
            self.assertNotIn('private-', str(bus.recent()) + str(logs.cards()))

    async def test_delayed_error_thumbnail_cannot_cross_a_login_boundary(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        bus = EventBus()
        adapter = OfficialMaaAdapter(root, root, python_dir=None, events=bus, log_service=MaaLogService(bus))
        adapter._asst = object()
        adapter.get_image = AsyncMock()
        epoch = adapter._thumbnail_epoch
        adapter._receipts = CallbackBarrier([17, 18])
        chain = {'taskid':17, 'taskchain':'Recruit'}
        adapter._handle_callback(10001, chain)
        adapter._handle_callback(20001, {**chain, 'subtask':'ProcessTask', 'details':{
            'task':'Recruit@OfflineConfirm','action':'Stop'}})
        adapter._handle_callback(10001, {'taskid':18, 'taskchain':'Award'})
        with patch('app.maa_adapter.LOG_THUMBNAIL_CAPTURE_DELAY', 0):
            await adapter._capture_and_attach_thumbnail('old', adapter._generation, epoch)
        adapter.get_image.assert_not_awaited()

    async def test_login_never_reaches_history_subscribers_semantic_events_or_log_cards(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        bus = EventBus()
        logs = MaaLogService(bus)
        captures, heard = [], []
        logs.set_thumbnail_callback(captures.append)
        bus.add_listener(heard.append)
        queue = bus.add_subscriber()
        adapter = OfficialMaaAdapter(root, root, python_dir=None, events=bus, log_service=logs)
        adapter._loop = asyncio.get_running_loop()
        adapter._receipts = CallbackBarrier([17], switch_ids=[17])
        secret = "PRIVATE-LOGIN-ff13"
        chain = {"taskchain": "StartUp", "taskid": 17}
        for code, fields in ((10001, {}), (20003, {"what": "AccountSwitch"}),
                             (10000, {}), (3, {"finished_tasks": [17]})):
            data = {**chain, **fields, "details": {"account_name": secret, "message": secret}}
            await asyncio.to_thread(adapter._handle_callback, code, json.dumps(data).encode())
        await asyncio.sleep(0)  # Drain call_soon_threadsafe publications.
        self.assertEqual(adapter.task_chain_status, "Failed")
        self.assertEqual([event.detail["message"] for event in adapter.callback_events], [10001, 20003, 10000, 3])
        self.assertEqual(captures, [])  # The account picker may still be visible.
        self.assertTrue(logs.cards())
        self.assertNotIn(secret, json.dumps(logs.cards()))
        self.assertEqual(heard, bus.recent())
        self.assertEqual(heard, [queue.get_nowait() for _ in range(queue.qsize())])
        self.assertTrue(any(e.type == "maa.sub_task.extra" and e.detail["what"] == "AccountSwitch" for e in heard))
        self.assertTrue(any(e.type == "maa.log.item" for e in heard))
        for event in heard + adapter.callback_events:
            self.assertNotIn(secret, event.model_dump_json())
