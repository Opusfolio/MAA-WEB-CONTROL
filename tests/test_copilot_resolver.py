import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.copilot_resolver import (
    CopilotResolveError,
    extract_copilot_id,
    resolve,
    resolve_set,
)


SAMPLE_COPILOT = {
    "stage_name": "1-7",
    "minimum_required": "v4.0.0",
    "doc": {"title": "1-7 三星速通", "details": "干员尽量练满。"},
    "opers": [
        {"name": "山", "skill": 2},
        {"name": "讯使", "skill": 1},
    ],
    "groups": [{"name": "近卫"}, {"name": "辅助"}],
    "actions": [
        {"type": "Deploy"},
        {"type": "Skill"},
        {"type": "Retreat"},
    ],
}


def _api_response_factory(payload: dict):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    class _FakeResponse:
        def read(self_inner, limit):
            return body[:limit]

        def __enter__(self_inner):
            return self_inner

        def __exit__(self_inner, exc_type, exc, tb):
            return False

    def _factory(*args, **kwargs):
        return _FakeResponse()

    return _factory


class ExtractIdTest(unittest.TestCase):
    def test_prts_scheme_does_not_mix_members_and_collections(self):
        self.assertEqual(extract_copilot_id(" PRTS://123 "), 123)
        for text in ("s12", "prts://s12", "prts://0", "prts://-1", "prts://12/foo", "prts://1234567890"):
            self.assertIsNone(extract_copilot_id(text))

    def test_pure_numeric_input(self):
        self.assertEqual(extract_copilot_id("12345"), 12345)

    def test_maa_scheme_input(self):
        self.assertEqual(extract_copilot_id("maa://98765"), 98765)
        self.assertEqual(extract_copilot_id(" MAA://4242 some note "), 4242)

    def test_prts_plus_url(self):
        self.assertEqual(extract_copilot_id("https://prts.plus/copilot/777"), 777)
        self.assertEqual(extract_copilot_id("https://prts.plus/copilots/555"), 555)
        self.assertEqual(extract_copilot_id("prts.plus/copilot/operation/333"), 333)

    def test_local_path_returns_none(self):
        self.assertIsNone(extract_copilot_id("D:/MAA/resource/copilot/x.json"))
        self.assertIsNone(extract_copilot_id(""))


class CollectionTest(unittest.TestCase):
    def test_set_preview_uses_fixed_index_only_preserves_order_and_strips_unrelated_fields(self):
        body = {'status_code': 200, 'data': {'id': 42, 'name': ' Demo ', 'creator': 'private',
                'description': 'private', 'copilot_ids': [22, 8, 22]}}
        for code in ('s42', ' PRTS://S42 '):
            with patch('app.copilot_resolver.urlrequest.build_opener') as opener:
                opener.return_value.open.side_effect = _api_response_factory(body)
                result = resolve_set(code)
                self.assertEqual(result, {'set_id': 42, 'name': 'Demo', 'copilot_ids': [22, 8, 22]})
                opener.return_value.open.assert_called_once()
                args, kwargs = opener.return_value.open.call_args
                self.assertEqual(args[0].full_url, 'https://prts.maa.plus/set/get?id=42')
                self.assertEqual(kwargs['timeout'], 15)
                self.assertIsNone(opener.call_args.args[0].redirect_request(None, None, 302, '', {}, 'https://other.invalid/'))

    def test_bad_set_codes_issue_no_requests_and_invalid_results_never_partially_import(self):
        with patch('app.copilot_resolver.urlrequest.build_opener') as opener:
            for code in ('', '123', 's-1', 'prts://1', 's0', 's1/path', 's1?x=2', 's1234567890', 's１２', 'https://invalid/'):
                with self.assertRaises(CopilotResolveError):
                    resolve_set(code)
            opener.assert_not_called()
            data = {'id': 1, 'copilot_ids': [1, 2]}
            for wrapper in [{'status_code': 400, 'data': data}, {'data': data},
                            {'status_code': 200, 'data': dict(data, id=2)},
                            {'status_code': 200, 'data': dict(data, name='x'*262144)},
                            *[{'status_code': 200, 'data': dict(data, copilot_ids=ids)}
                              for ids in ([], [1]*65, [1, True], [2, 0], ['1'], [1.5], [10**9], '12', None)]]:
                opener.return_value.open.side_effect = _api_response_factory(wrapper)
                with self.assertRaises(CopilotResolveError):
                    resolve_set('s1')
            opener.return_value.open.side_effect = OSError('private')
            with self.assertRaises(CopilotResolveError) as failure:
                resolve_set('s1')
            self.assertNotIn('private', str(failure.exception))


class ResolveTest(unittest.TestCase):
    def test_resolve_local_file_extracts_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory) / "cache"
            local = Path(directory) / "x.json"
            local.write_text(json.dumps(SAMPLE_COPILOT, ensure_ascii=False), encoding="utf-8")

            path, info = resolve(str(local), cache)

        self.assertEqual(path, local)
        self.assertEqual(info.source, "local")
        self.assertEqual(info.stage_name, "1-7")
        self.assertEqual(info.title, "1-7 三星速通")
        self.assertEqual(len(info.opers), 2)
        self.assertEqual(info.opers[0].name, "山")
        self.assertEqual(info.opers[0].skill, 2)
        self.assertEqual(info.group_count, 2)
        self.assertEqual(info.action_count, 3)

    def test_resolve_missing_local_file_raises(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory) / "cache"
            with self.assertRaises(CopilotResolveError):
                resolve("/no/such/file.json", cache)

    def test_resolve_mystery_code_downloads_and_caches(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory) / "cache"
            wrapper = {
                "data": {
                    "id": 12345,
                    "uploader": "boss",
                    "rating_level": 4,
                    "stage_name": "1-7",
                    "content": json.dumps(SAMPLE_COPILOT),
                }
            }
            with patch("app.copilot_resolver.urlrequest.urlopen", side_effect=_api_response_factory(wrapper)) as urlopen:
                path, info = resolve("maa://12345", cache)
                self.assertTrue(path.exists())
                self.assertEqual(path.name, "maa-prts-12345.json")
                self.assertEqual(info.source, "prts.plus")
                self.assertEqual(info.upstream_id, 12345)
                self.assertEqual(info.stage_name, "1-7")
                self.assertEqual(info.rating_level, 4)
                self.assertEqual(info.uploader, "boss")
                urlopen.assert_called_once()

    def test_resolve_uses_cache_on_second_request(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory) / "cache"
            wrapper = {
                "data": {
                    "id": 999,
                    "rating_level": 3,
                    "uploader": "tester",
                    "stage_name": "CV-1",
                    "content": json.dumps(SAMPLE_COPILOT),
                }
            }
            with patch("app.copilot_resolver.urlrequest.urlopen", side_effect=_api_response_factory(wrapper)):
                resolve("999", cache)
            with patch("app.copilot_resolver.urlrequest.urlopen") as urlopen2:
                path2, info2 = resolve("999", cache)
                self.assertTrue(path2.exists())
                self.assertEqual(info2.upstream_id, 999)
                urlopen2.assert_not_called()

    def test_resolve_uses_prts_maa_plus_endpoint(self):
        captured: dict = {}

        def _factory(req, *args, **kwargs):
            captured["url"] = getattr(req, "full_url", str(req))

            class _Response:
                def read(self_inner, limit):
                    return json.dumps({
                        "status_code": 200,
                        "data": {"id": 91671, "content": json.dumps(SAMPLE_COPILOT)},
                    }).encode("utf-8")[:limit]

                def __enter__(self_inner):
                    return self_inner

                def __exit__(self_inner, exc_type, exc, tb):
                    return False

            return _Response()

        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory) / "cache"
            with patch("app.copilot_resolver.urlrequest.urlopen", side_effect=_factory):
                resolve("maa://91671", cache)

        self.assertEqual(captured["url"], "https://prts.maa.plus/copilot/get/91671")

    def test_resolve_handles_inline_content_object(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory) / "cache"
            wrapper = {
                "status_code": 200,
                "data": {
                    "id": 1234,
                    "uploader": "neo",
                    "content": SAMPLE_COPILOT,
                },
            }
            with patch("app.copilot_resolver.urlrequest.urlopen", side_effect=_api_response_factory(wrapper)):
                path, info = resolve("maa://1234", cache)
                self.assertEqual(info.stage_name, "1-7")
                self.assertEqual(info.upstream_id, 1234)

    def test_resolve_handles_status_code_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory) / "cache"
            wrapper = {"status_code": 404, "message": "作业不存在"}
            with patch("app.copilot_resolver.urlrequest.urlopen", side_effect=_api_response_factory(wrapper)):
                with self.assertRaises(CopilotResolveError) as ctx:
                    resolve("maa://9999999", cache)
                self.assertIn("作业不存在", str(ctx.exception))

    def test_resolve_handles_empty_content(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory) / "cache"
            wrapper = {"data": {"id": 1, "content": ""}}
            with patch("app.copilot_resolver.urlrequest.urlopen", side_effect=_api_response_factory(wrapper)):
                with self.assertRaises(CopilotResolveError):
                    resolve("maa://1", cache)

    def test_local_name_containing_code_never_downloads_or_reveals_object_text(self):
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / 'copilot_id=92.json'
            file.write_text(json.dumps({'doc': {'title': {'private': 'hidden'}}, 'stage_name': 'A',
                                        'actions': [{}]}), encoding='utf-8-sig')
            with patch('app.copilot_resolver.urlrequest.urlopen') as remote:
                path, info = resolve(str(file), Path(directory) / 'cache')
                remote.assert_not_called()
            self.assertEqual(path, file)
            self.assertEqual(info.title, '')
            self.assertIn('动作', info.validation)

    def test_mismatched_id_invalid_status_duplicate_keys_and_oversize_are_not_cached(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory) / 'cache'
            for wrapper in ({'data': {'id': 2, 'content': SAMPLE_COPILOT}}, {'status_code': {}},
                            {'data': {'content': '{"actions":[], "actions":[]}' }}, {'data': {'content': 'x' * 4200000}}):
                with patch('app.copilot_resolver.urlrequest.urlopen', side_effect=_api_response_factory(wrapper)):
                    with self.assertRaises(CopilotResolveError):
                        resolve('maa://1', cache)
                self.assertFalse(cache.exists())


if __name__ == "__main__":
    unittest.main()
