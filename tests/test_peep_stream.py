"""No device or network. Exercise both frame pacing and socket lifecycle."""
import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi import WebSocketDisconnect

from app.api import peep_socket
from app.image_codec import EncodedImage
from app.peep_rate import PeepRate


class RateTests(unittest.TestCase):
    def test_interval_counts_capture_time_and_never_builds_a_backlog(self):
        rate = PeepRate()
        self.assertTrue(rate.request({"fps": 20}))
        self.assertAlmostEqual(rate.delay(.015), .035)
        self.assertGreater(rate.delay(.090), 0)
        self.assertAlmostEqual(rate.delay(.015), .035)
        for bad in (None, 2, {}, {"fps": "1e2"}, {"fps": True}, {"fps": []}, {"fps": 2.5}):
            self.assertFalse(rate.request(bad))
        self.assertEqual(rate.target, 20)
        self.assertTrue(rate.request({"fps": "300"}))
        self.assertEqual(rate.limit, 30)
        self.assertTrue(rate.request({"fps": -1}))
        self.assertEqual(rate.limit, 1)

    def test_sustained_overload_recovers_without_changing_saved_target(self):
        rate = PeepRate()
        rate.request({"fps": 20})
        for cost in (.1, .1, .01, .1, .1):
            rate.observe(cost)
        self.assertEqual(rate.limit, 20)
        rate.observe(.1)
        self.assertEqual(rate.limit, 8)
        self.assertFalse(rate.request({"fps": 20}))  # repeated by older clients
        for _ in range(15):
            rate.observe(.01)
        self.assertEqual(rate.limit, 8)
        rate.observe(.01)
        self.assertEqual(rate.limit, 10)
        for _ in range(300):
            rate.observe(.01)
            self.assertLessEqual(rate.limit, rate.target)
        self.assertEqual(rate.limit, 20)
        for _ in range(5):
            rate.observe(1.2)
        self.assertEqual((rate.limit, rate.target), (1, 20))
        self.assertTrue(rate.request({"fps": 12}))
        self.assertEqual(rate.limit, 12)


class StreamTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.frames = asyncio.Queue()
        self.commands = asyncio.Queue()
        self.capture = AsyncMock(return_value=b"frame")
        self.adapter = SimpleNamespace(get_image=self.capture)
        self.socket = SimpleNamespace(accept=AsyncMock(), receive_json=self.receive, send_json=self.frames.put)
        self.enterContext(patch("app.api.encode_peep_frame", return_value=EncodedImage(b"abc", "image/jpeg")))

    async def receive(self):
        value = await self.commands.get()
        if isinstance(value, Exception):
            raise value
        return value

    def start(self):
        task = asyncio.create_task(peep_socket(self.socket, SimpleNamespace(adapter=self.adapter)))
        self.addCleanup(task.cancel)
        return task

    async def test_live_changes_interrupt_sleep_and_disconnect_releases_reader(self):
        self.commands.put_nowait({"fps": 1})
        task = self.start()
        async with asyncio.timeout(2):
            frame = await self.frames.get()
            self.assertEqual(frame["data"], "YWJj")
            self.assertEqual(frame["limit_fps"], 1)
            for packet in (ValueError(), None, [], {"fps": True}, {"fps": 20}):
                self.commands.put_nowait(packet)
            next_frame = await asyncio.wait_for(self.frames.get(), .7)
            self.assertEqual(next_frame["target_fps"], 20)
            self.assertEqual(next_frame["limit_fps"], 20)
            self.commands.put_nowait(WebSocketDisconnect())
            await task
        self.assertEqual(self.capture.await_count, 2)
        self.socket.accept.assert_awaited_once()

    async def test_no_second_capture_or_late_image_while_disconnecting(self):
        started, finish = asyncio.Event(), asyncio.Event()
        async def slow():
            started.set()
            await finish.wait()
            return b"frame"
        self.capture.side_effect = slow
        task = self.start()
        async with asyncio.timeout(2):
            await started.wait()
            self.commands.put_nowait({"fps": 30})
            self.commands.put_nowait(WebSocketDisconnect())
            await asyncio.sleep(.1)
            finish.set()
            await task
        self.capture.assert_awaited_once()
        self.assertTrue(self.frames.empty())

    async def test_empty_image_reports_failure_once_then_stops(self):
        self.capture.return_value = None
        await asyncio.wait_for(self.start(), 2)
        self.assertFalse(self.frames.get_nowait()["ok"])
        self.assertTrue(self.frames.empty())
        self.capture.assert_awaited_once()
