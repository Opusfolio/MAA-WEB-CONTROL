"""Synthetic fixtures only. No device, template download, or stored game frames."""
import asyncio
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from PIL import Image, ImageDraw

from app.callback_safety import CallbackBarrier
from app.login_screen import is_wake_screen, wake_template
from app.maa_adapter import OfficialMaaAdapter


def fixture():
    tile = Image.new('L', (202, 65), 215)
    pen = ImageDraw.Draw(tile)
    for x in range(16, 180, 45):
        pen.rectangle((x, 14, x + 7, 52), fill=37)
        pen.rectangle((x, 18, x + 29, 23), fill=37)
        pen.rectangle((x + 17, 31, x + 29, 47), fill=37)
    pen.line([(5, 58), (196, 58)], fill=58, width=2)
    return tile


def png(tile=None, *, xy=(540, 480), size=(1280, 720)):
    im = Image.new('L', (1280, 720), 211)
    if tile is not None:
        im.paste(tile, xy)
    f = BytesIO()
    im.resize(size).save(f, 'PNG')
    return f.getvalue()


class TitleTemplates(unittest.TestCase):
    def test_wake_button_requires_matching_shape_and_expected_location(self):
        tile = fixture()
        for pos in ((540,480), (521,461), (558,495)):
            self.assertTrue(is_wake_screen(png(tile, xy=pos), tile), pos)
        self.assertTrue(is_wake_screen(png(tile, size=(1920,1080)), tile))
        for image in (png(), png(tile, xy=(100,100)), png(tile, size=(720,1280)),
                      png(tile, size=(1280,800)), b'', b'not a frame', png(tile)[:50]):
            self.assertFalse(is_wake_screen(image, tile))
        self.assertFalse(is_wake_screen(png(tile), Image.new('L', (202,65), 255)))

    def test_use_last_loaded_overlay_and_fail_closed_for_damaged_resource(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        layer = root/'cache'
        self.assertIsNone(wake_template((root,)))
        for folder in (root/'resource/template/WakeUp', layer/'resource/template'):
            folder.mkdir(parents=True)
            fixture().save(folder/'StartToWakeUp.png')
        path = layer/'resource/template/StartToWakeUp.png'
        fixture().transpose(Image.Transpose.FLIP_LEFT_RIGHT).save(path)
        self.assertEqual(wake_template((root, layer)).tobytes(), fixture().transpose(Image.Transpose.FLIP_LEFT_RIGHT).tobytes())
        path.write_bytes(b'bad png')
        self.assertIsNone(wake_template((root, layer)))
        self.assertEqual(wake_template((root,)).tobytes(), fixture().tobytes())


class PrivateScreenProbe(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        folder = root/'resource/template/WakeUp'
        folder.mkdir(parents=True)
        self.hit = png(fixture())
        fixture().save(folder/'StartToWakeUp.png')
        adapter = self.adapter = OfficialMaaAdapter(root, root, python_dir=None)
        adapter._asst = Mock()
        adapter._connected = True
        adapter.connection_target = ('adb', 'device', 'Official')
        batch = adapter._receipts = CallbackBarrier({9})
        for key in (10001,10000,3):
            batch.accept(key, dict(taskid=9, taskchain='Recruit', finished_tasks=[9]))
        adapter._asst.get_image.return_value = self.hit

    async def test_both_active_capture_ids_are_acknowledged_before_matching(self):
        loop = asyncio.get_running_loop()
        ids = []
        def fresh(_):
            ids.append(71 + len(ids))
            loop.call_soon_threadsafe(self.adapter._handle_callback, 4,
                                      {'what':'Screencap','async_call_id':ids[-1],'details':{'ret':True}})
            return ids[-1]
        self.adapter._request_capture = fresh
        self.assertTrue(await self.adapter.confirm_login_screen(9))
        self.assertEqual(ids, [71,72])
        self.assertEqual(self.adapter._asst.get_image.call_count, 2)
        self.assertEqual(self.adapter._capture_results, {})
        self.assertIsNone(self.adapter._thumbnail_epoch)
        self.assertNotIn('PNG', repr(self.adapter.callback_events))
        self.adapter._asst.stop.assert_not_called()

    async def test_rejected_capture_never_falls_back_to_a_stale_title(self):
        self.adapter._request_capture = Mock(return_value=0)
        self.assertFalse(await self.adapter.confirm_login_screen(9))
        self.adapter._asst.get_image.assert_not_called()

    async def test_transient_title_incomplete_capture_or_stale_handle_never_confirms(self):
        for second in (None, png(), RuntimeError('no image'), TimeoutError()):
            self.adapter.capture_image = AsyncMock(side_effect=[self.hit,second])
            self.assertFalse(await self.adapter.confirm_login_screen(9))
            self.assertEqual(self.adapter.capture_image.await_count, 2)
        async def change():
            self.adapter._generation = object()
            return self.hit
        self.adapter.capture_image = AsyncMock(side_effect=change)
        self.assertFalse(await self.adapter.confirm_login_screen(9))
        self.adapter.capture_image.assert_awaited_once()

    async def test_probe_never_reads_busy_other_queue_or_unbound_task(self):
        self.adapter.capture_image = AsyncMock(return_value=self.hit)
        self.assertFalse(await self.adapter.confirm_login_screen(8))
        self.adapter._has_started = True
        self.assertFalse(await self.adapter.confirm_login_screen(9))
        self.adapter._has_started = False
        self.adapter._queued_ids.add(10)
        self.assertFalse(await self.adapter.confirm_login_screen(9))
        self.adapter.capture_image.assert_not_awaited()

    async def test_delayed_error_thumbnail_never_publishes_title_frame(self):
        service = self.adapter._log_service = Mock()
        with patch('app.maa_adapter.LOG_THUMBNAIL_CAPTURE_DELAY', 0):
            await self.adapter._capture_and_attach_thumbnail('id')
            service.attach_real_thumbnail.assert_not_called()
            self.adapter._asst.get_image.return_value = png()
            await self.adapter._capture_and_attach_thumbnail('ok')
            service.attach_real_thumbnail.assert_called_once()
