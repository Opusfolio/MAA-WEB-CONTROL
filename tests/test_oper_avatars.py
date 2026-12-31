import base64
from io import BytesIO
from pathlib import Path
import tempfile
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from app.api import create_api_router
from app.events import EventBus
from app.oper_avatars import AvatarPage, avatar_page
from app.runner import DryRunMaaAdapter, MaaRunnerService
from app.storage import ProfileStore


def template(size=120, fmt="PNG"):
    output = BytesIO()
    Image.new("RGB", (size, size), "blue").save(output, format=fmt)
    return output.getvalue()


class OperAvatarTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.folder = self.root / "resource" / "template" / "avatar"
        self.folder.mkdir(parents=True)
        self.key = "char_001_sample"
        self.page = AvatarPage(ids=[self.key])

    def test_request_is_bounded_to_one_public_template_page(self):
        events, adapter = EventBus(), DryRunMaaAdapter()
        adapter._core_dir = self.root
        runner = MaaRunnerService(adapter, events)
        app = FastAPI()
        app.include_router(create_api_router(ProfileStore(self.root / "profiles"), runner, events, project_root=self.root))
        api = self.enterContext(TestClient(app))
        path = "/api/tools/oper-avatars"
        data = template()
        (self.folder / f"{self.key}.png").write_bytes(data)
        ids = [self.key] * 39 + ["char_002_missing"]
        response = api.post(path, json={"ids": ids})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.json(), {self.key: base64.b64encode(data).decode()})
        for payload in ({"ids": ids + [self.key]}, {"ids": []}, {"ids": [self.key], "directory": "other"},
                        {"ids": ["char_100_../other"]}, {"ids": ["char_123_" + "a"*80]}, {"ids": [1]}):
            self.assertEqual(api.post(path, json=payload).status_code, 422)
        self.assertFalse(runner.is_running())
        self.assertFalse(adapter.is_connected)

    def test_missing_broken_changed_or_unexpected_templates_fall_back_to_text(self):
        path = self.folder / f"{self.key}.png"
        self.assertEqual(avatar_page(self.root, self.page), {})
        for invalid in (b"", b"<svg/>", template()[:60], template(500), template(fmt="JPEG"),
                        template() + b"!" * 65536):
            path.write_bytes(invalid)
            self.assertEqual(avatar_page(self.root, self.page), {})
        path.write_bytes(template())
        self.assertIn(self.key, avatar_page(self.root, self.page))
        path.unlink()
        self.assertEqual(avatar_page(self.root, self.page), {})

    def test_links_outside_the_template_directory_are_not_served(self):
        other = self.root / "photo.png"
        other.write_bytes(template())
        link = self.folder / f"{self.key}.png"
        try:
            link.symlink_to(other)
        except OSError:
            # The Windows test account can lack permission to create links.
            from unittest.mock import patch
            link.write_bytes(template())
            resolve = Path.resolve
            with patch.object(Path, "resolve", lambda p, **kw: other if p == link else resolve(p, **kw)):
                self.assertEqual(avatar_page(self.root, self.page), {})
        else:
            self.assertEqual(avatar_page(self.root, self.page), {})
