import tempfile
import unittest
from email import policy
from email.parser import BytesParser
from pathlib import Path
from time import monotonic
from unittest.mock import AsyncMock, patch

from app.models import NotificationConfig
from app.notification_mail import mail_html
from app.notifications import NotificationService


class NotificationMailTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.mail = self.enterContext(patch("app.notification_channels.smtplib.SMTP_SSL"))
        self.out = self.mail.return_value.__enter__.return_value.send_message
        self.service = NotificationService(Path(temp) / "notification.json")
        smtp = dict(server="smtp.test", username="mail-test", password="private-password",
                    to="recipient@test", **{"from": "sender@test"})
        self.service.update_config(NotificationConfig(
            enabled=True, channels=[dict(type="smtp", enabled=True, options=smtp)],
            send_daily=True, report_profile="private-report", report_identity="a"*64,
            filter_history=True, history_lines=2, include_details=True, send_on_complete=True,
            blacklist=["blocked"],
        ))

    def bodies(self):
        self.out.assert_called_once()
        self.assertEqual(self.out.call_args.kwargs["to_addrs"], ["recipient@test"])
        data = self.out.call_args.args[0].as_bytes(policy=policy.SMTP)
        email = BytesParser(policy=policy.default).parsebytes(data)
        self.assertEqual(email.get_content_type(), "multipart/alternative")
        self.assertEqual([part.get_content_type() for part in email.iter_parts()], ["text/plain", "text/html"])
        plain, html = [part.get_content().replace("\r\n", "\n") for part in email.iter_parts()]
        for body in (plain, html):
            self.assertNotIn("private", body)
        self.assertNotRegex(html, r"<(?:script|img|iframe)|https?://")
        return plain, html

    async def test_one_message_preserves_plain_text_and_escapes_only_the_selected_entries(self):
        stamp = monotonic()
        self.service._history.extend([(stamp, "private-old", True), (stamp, "一 < 二", True),
                                      (stamp, "private-excluded", False), (stamp, "A&B\n第二行", True)])
        self.assertTrue(await self.service.dispatch_run_event("complete", {
            "profile":"<img src=x>", "message":"已完成\n<script>alert(1)</script>", "additional":"private-details",
        }))
        plain, html = self.bodies()
        self.assertEqual(plain, "<img src=x>\n已完成\n<script>alert(1)</script>\n一 < 二\nA&B\n第二行\n")
        self.assertIn("任务完成", html)
        self.assertIn("&lt;img src=x&gt;<br>已完成<br>&lt;script&gt;", html)
        self.assertIn("附带日志 · 2 条", html)
        self.assertIn("一 &lt; 二<br>A&amp;B<br>第二行", html)
        self.assertEqual(html.count("第二行"), 1)
        self.assertIn("prefers-color-scheme:dark", html)
        self.assertIn(" UTC", html)

    async def test_subscription_has_no_logs_or_profile_even_when_regular_mail_includes_them(self):
        self.service._history.append((monotonic(), "private-recent", True))
        check = AsyncMock(return_value=True)
        self.assertTrue(await self.service.dispatch_report(self.service.report_policy(), "daily", "作战 3 次", check=check))
        check.assert_awaited_once()
        plain, html = self.bodies()
        self.assertEqual(plain, "作战 3 次\n")
        self.assertIn("昨日游戏日报", html)
        self.assertIn("作战 3 次", html)
        self.assertNotIn("附带日志", html)

    async def test_disabled_or_blocked_mail_never_opens_a_connection(self):
        self.assertFalse(await self.service.dispatch_run_event("complete", {"message":"blocked"}))
        self.assertFalse(await self.service.dispatch_report(self.service.report_policy(), "daily", "内容",
                                                            check=AsyncMock(return_value=False)))
        self.mail.assert_not_called()

    def test_subject_and_metadata_cannot_introduce_markup_or_extra_logs(self):
        title = "注意</title><script>"
        result = mail_html(title, "换行\r\n下一行", timestamp="private-date", history=("private-data",))
        self.assertNotIn("private", result)
        self.assertNotIn("<script>", result)
        self.assertIn("注意&lt;/title&gt;&lt;script&gt;", result)
        self.assertIn("换行<br>下一行", result)
        self.assertIn("2026-12-31 16:15 UTC", mail_html("x", "y", timestamp="2027-01-01T00:15:00+08:00"))
