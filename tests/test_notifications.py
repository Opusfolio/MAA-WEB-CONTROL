import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.events import EventBus
from app.models import NotificationChannel, NotificationConfig, WebhookNotificationConfig
from app.notifications import NotificationService


class NotificationServiceTest(unittest.TestCase):
    def test_default_config_persists_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "notifications.json"
            service = NotificationService(path, EventBus())

            config = NotificationConfig(
                enabled=True,
                send_on_complete=True,
                send_on_error=True,
                send_on_stopped=True,
                webhook=WebhookNotificationConfig(
                    enabled=True,
                    url="https://example.org/hook",
                    method="POST",
                    headers={"X-Token": "abc"},
                ),
            )
            service.update_config(config)

            reloaded = NotificationService(path, EventBus())
            self.assertTrue(reloaded.config.enabled)
            self.assertTrue(reloaded.config.webhook.enabled)
            self.assertEqual(reloaded.config.webhook.url, "https://example.org/hook")
            self.assertEqual(reloaded.config.webhook.headers, {"X-Token": "abc"})

    def test_dispatch_skips_when_disabled(self):
        async def run() -> bool:
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "n.json"
                service = NotificationService(path, EventBus())
                return await service.dispatch_run_event("complete", {"profile": "p"})

        self.assertFalse(asyncio.run(run()))

    def test_dispatch_skips_event_specific_flags(self):
        async def run() -> tuple[bool, bool, bool]:
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "n.json"
                service = NotificationService(path, EventBus())
                service.update_config(
                    NotificationConfig(
                        enabled=True,
                        send_on_complete=False,
                        send_on_error=True,
                        send_on_stopped=False,
                        webhook=WebhookNotificationConfig(enabled=True, url="https://example.org/hook"),
                    )
                )
                with patch.object(service, "_post_sync") as post:
                    completed = await service.dispatch_run_event("complete", {"profile": "p"})
                    error = await service.dispatch_run_event("error", {"profile": "p", "message": "boom"})
                    stopped = await service.dispatch_run_event("stopped", {"profile": "p"})
                return completed, error, stopped, post.call_count

        completed, error, stopped, calls = asyncio.run(run())
        self.assertFalse(completed)
        self.assertTrue(error)
        self.assertFalse(stopped)
        self.assertEqual(calls, 1)

    def test_dispatch_test_uses_override_config(self):
        async def run() -> dict:
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "n.json"
                service = NotificationService(path, EventBus())
                override = NotificationConfig(
                    enabled=True,
                    webhook=WebhookNotificationConfig(enabled=False, url="https://override.example.com/hook"),
                )
                with patch.object(service, "_post_sync") as post:
                    result = await service.dispatch_test(override)
                    self.assertNotIn("endpoint", result)
                    return {"ok": result["ok"], "calls": post.call_count, "url": post.call_args.args[0]}

        outcome = asyncio.run(run())
        self.assertTrue(outcome["ok"])
        self.assertEqual(outcome["calls"], 1)
        self.assertEqual(outcome["url"], "https://override.example.com/hook")

    def test_dispatch_records_post_payload_with_details(self):
        async def run() -> dict:
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "n.json"
                service = NotificationService(path, EventBus())
                service.update_config(
                    NotificationConfig(
                        enabled=True,
                        include_details=True,
                        webhook=WebhookNotificationConfig(enabled=True, url="https://hook.example.com/x"),
                    )
                )
                captured: dict = {}

                def fake_post(url, method, headers, body):
                    captured["url"] = url
                    captured["method"] = method
                    captured["headers"] = headers
                    captured["body"] = body

                with patch.object(service, "_post_sync", side_effect=fake_post):
                    await service.dispatch_run_event(
                        "error",
                        {"profile": "daily", "message": "fail", "appended_tasks": 2},
                    )
                return captured

        captured = asyncio.run(run())
        self.assertEqual(captured["url"], "https://hook.example.com/x")
        self.assertEqual(captured["method"], "POST")
        self.assertEqual(captured["body"]["event"], "error")
        self.assertEqual(captured["body"]["profile"], "daily")
        self.assertEqual(captured["body"]["message"], "fail")
        self.assertEqual(captured["body"]["details"]["appended_tasks"], 2)

    def test_dispatch_drops_details_when_include_disabled(self):
        async def run() -> dict:
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "n.json"
                service = NotificationService(path, EventBus())
                service.update_config(
                    NotificationConfig(
                        enabled=True,
                        include_details=False,
                        webhook=WebhookNotificationConfig(enabled=True, url="https://hook.example.com/x"),
                    )
                )
                captured: dict = {}

                def fake_post(url, method, headers, body):
                    captured["body"] = body

                with patch.object(service, "_post_sync", side_effect=fake_post):
                    await service.dispatch_run_event("complete", {"profile": "p", "message": "done", "extra": 42})
                return captured["body"]

        body = asyncio.run(run())
        self.assertNotIn("details", body)
        self.assertEqual(body["message"], "done")

    def test_corrupt_config_file_falls_back_to_default(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "n.json"
            path.write_text("not-json", encoding="utf-8")
            service = NotificationService(path, EventBus())
            self.assertFalse(service.config.enabled)


class CompletionWithErrorsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.config = NotificationConfig(
            enabled=True, send_on_complete=True, send_on_error=False,
            webhook=WebhookNotificationConfig(enabled=True, url="https://hook.test/notify"),
        )
        with patch.object(NotificationService, "_load_config", return_value=self.config):
            self.service = NotificationService(Path("unused.json"))
        self.post = self.enterContext(patch.object(self.service, "_post_sync"))

    async def test_queue_label_is_not_part_of_notification_log_text(self):
        from app.logs import MaaLogService
        from app.models import TaskDefinition
        bus = EventBus()
        bus.add_listener(self.service._on_event)
        logs = MaaLogService(bus)
        logs.set_queue([TaskDefinition(id="a", type="Fight", name="我的私人名称")])
        logs.bind_queue_step(27, "a", "Fight")
        with patch.object(self.service, "_consume_log") as consume:
            item = logs.append("任务出错: 理智作战", chain={"taskid":27, "taskchain":"Fight"})
        self.assertIn("我的私人名称", item.queue_label)
        consume.assert_called_once_with("任务出错: 理智作战")
        self.post.assert_not_called()

    async def test_disabled_complete_policy_is_not_overridden_by_error_policy(self):
        self.config.send_on_complete = False
        self.config.send_on_error = True
        self.assertFalse(await self.service.dispatch_run_event("completed_with_errors", {"profile": "daily"}))
        self.post.assert_not_called()

    async def test_default_webhook_keeps_event_and_details_even_when_error_notifications_are_off(self):
        payload = {"profile": "daily", "message": "Fight failed", "state": "Completed", "appended_tasks": 2}
        self.assertTrue(await self.service.dispatch_run_event("completed_with_errors", payload))
        self.post.assert_called_once()
        body = self.post.call_args.args[3]
        self.assertEqual(body["event"], "completed_with_errors")
        self.assertEqual(body["profile"], "daily")
        self.assertIn("含错", body["title"])
        self.assertIn("含错", body["message"])
        self.assertIn("Fight failed", body["message"])
        self.assertEqual(body["details"], {"state": "Completed", "appended_tasks": 2})
        self.assertEqual(payload["message"], "Fight failed")

    async def test_webhook_template_marks_title_and_body_once_and_escapes_the_summary(self):
        self.config.webhook.body_template = json.dumps({"subject": "{title}", "text": "{content}", "at": "{time}"})
        summary = '任务完成（含错误）："Fight"\n请查看日志'
        self.assertTrue(await self.service.dispatch_run_event("completed_with_errors", {"profile": "daily", "message": summary}))
        body = self.post.call_args.args[3]
        self.assertIn("含错", body["subject"])
        self.assertEqual(body["text"], f"daily\n{summary}")
        self.assertTrue(body["at"])

    async def test_all_eight_channels_mark_title_and_body_without_a_runner_message(self):
        self.config.include_details = False
        options = {
            "smtp": {"server": "mail.test", "from": "a@test", "to": "b@test", "use_ssl": False,
                     "starttls": False, "requires_authentication": False},
            "telegram": {"bot_token": "t", "chat_id": "c"},
            "bark": {"send_key": "k"},
            "gotify": {"server": "https://gotify.test", "token": "t"},
            "qmsg": {"key": "k", "user": "u", "bot": "b"},
            "serverchan": {"send_key": "k"},
            "discord": {"bot_token": "t", "user_id": "1"},
            "dingtalk": {"access_token": "t"},
        }
        self.config.channels = [NotificationChannel(type=kind, enabled=True, options=data) for kind, data in options.items()]
        responses = [{"ok": True}, {"code": 200}, {"id": 1}, {"success": True}, {"code": 0},
                     {"id": "123"}, {"id": "456"}, {"errcode": 0}]
        with (
            patch("app.notification_channels.smtplib.SMTP") as smtp,
            patch("app.notification_channels.post_json", side_effect=responses) as http,
        ):
            payload = {"profile": "daily", "last_error": "private"}
            self.assertTrue(await self.service.dispatch_run_event("completed_with_errors", payload))
        self.assertNotIn("details", self.post.call_args.args[3])
        email = smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
        telegram, bark, gotify, qmsg, serverchan, _, discord, dingtalk = [call.args[1] for call in http.call_args_list]
        for title, content in (
            (email["Subject"], email.get_body(("plain",)).get_content()),
            (email["Subject"], email.get_body(("html",)).get_content()), (bark["title"], bark["body"]),
            (gotify["title"], gotify["message"]), (serverchan["text"], serverchan["desp"]),
            telegram["text"].split("\n", 1), qmsg["msg"].split("\n", 1),
            discord["content"].split("\n", 1), dingtalk["text"]["content"].split("\n", 1),
        ):
            self.assertIn("含错", title)
            self.assertIn("含错", content)
            self.assertIn("daily", content)
            self.assertNotIn("private", content)


if __name__ == "__main__":
    unittest.main()
