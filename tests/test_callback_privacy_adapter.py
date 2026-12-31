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
