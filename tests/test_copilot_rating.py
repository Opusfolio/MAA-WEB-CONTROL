import json
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from app.copilot_rating import CopilotRatings
from app.copilot_resolver import _NoRedirect
from app.models import CopilotInfo, CopilotRatingRequest


class CopilotRatingTest(unittest.TestCase):
    def setUp(self):
        self.ratings = CopilotRatings()
        self.info = CopilotInfo(source='prts.plus', upstream_id=421)

    def request(self):
        action = self.ratings.offer(self.info)
        return CopilotRatingRequest(id=421, token=action['token'], rating='Dislike', confirmed=True)

    def test_local_invalid_expired_and_evicted_operations(self):
        for edit in ({'source': 'local'}, {'validation': 'invalid'}, {'upstream_id': 0}):
            self.assertIsNone(self.ratings.offer(self.info.model_copy(update=edit)))
        with patch('app.copilot_rating._send') as send:
            with patch('app.copilot_rating.time.monotonic', side_effect=[1, 901]):
                self.assertEqual(self.ratings.submit(self.request()), 'unavailable')
            job = self.request()
            for key in range(1, 257):
                self.ratings.offer(self.info.model_copy(update={'upstream_id': key}))
            self.assertEqual(self.ratings.submit(job), 'unavailable')
            send.assert_not_called()

    def test_parallel_tabs_and_lost_response_consume_once(self):
        ready, done = threading.Event(), threading.Event()
        def timeout(*args):
            ready.set()
            done.wait(3)
            raise TimeoutError('private upstream detail')
        first, second = self.request(), self.request()
        with patch('app.copilot_rating._send', side_effect=timeout) as send, ThreadPoolExecutor(1) as pool:
            result = pool.submit(self.ratings.submit, first)
            self.assertTrue(ready.wait(2))
            try:
                self.assertEqual(self.ratings.offer(self.info), {'status': 'pending'})
                self.assertEqual(self.ratings.submit(second), 'unavailable')
            finally:
                done.set()
            self.assertEqual(result.result(), 'unknown')
            self.assertEqual(self.ratings.offer(self.info), {'status': 'unknown'})
            send.assert_called_once_with(421, 'Dislike')

    def test_fixed_destination_minimal_payload_and_conservative_reply(self):
        for status, raw, expected in [
            (200, b'{"status_code":200,"data":{"rating_type":"Dislike"}}', 'sent'),
            (200, b'{"status_code":200,"data":{"rating_type":"None"}}', 'unknown'),
            (200, b'{"status_code":200,"data":{"id":22}}', 'unknown'),
            (200, b'{"status_code":200,"success":false}', 'unknown'),
            (200, b'{"status_code":401}', 'unknown'),
            (200, b'<html>login</html>', 'unknown'),
            (200, b'{"status_code":200,"status_code":404}', 'unknown'),
            (200, b'{"status_code":200}' + b' '*16384, 'unknown'),
            (302, b'{"status_code":200}', 'unknown'),
        ]:
            self.ratings = CopilotRatings()
            with self.subTest(status=status, expected=expected), patch('app.copilot_rating.request.build_opener') as build:
                opener = build.return_value
                response = opener.open.return_value.__enter__.return_value
                response.status = status
                response.read.return_value = raw
                self.assertEqual(self.ratings.submit(self.request()), expected)
                self.assertTrue(any(isinstance(x, _NoRedirect) for x in build.call_args.args))
                opener.open.assert_called_once()
                req = opener.open.call_args.args[0]
                self.assertEqual(req.full_url, 'https://prts.maa.plus/copilot/rating')
                self.assertEqual(req.get_method(), 'POST')
                self.assertEqual(json.loads(req.data), {'id': 421, 'rating': 'Dislike'})
                if status == 200:
                    response.read.assert_called_once_with(16385)
