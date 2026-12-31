"""HTML alternative for the same filtered text sent to other notification channels."""
from datetime import datetime, timezone
from html import escape


_EVENTS = {
    "advance": ("定时任务即将开始", "info"),
    "start": ("任务即将开始", "info"),
    "complete": ("任务完成", "success"),
    "completed_with_errors": ("任务完成（含错误）", "warning"),
    "error": ("任务失败", "error"),
    "stopped": ("任务已停止", "warning"),
    "timeout": ("任务超时", "error"),
    "log": ("日志提醒", "info"),
    "daily": ("昨日游戏日报", "info"),
    "quiet": ("长时间未见新进展", "warning"),
    "anomaly": ("运行异常", "error"),
    "dispatch": ("定时派发异常", "error"),
    "test": ("通知测试", "info"),
}
_COLORS = {"info": "#2066ba", "success": "#137557", "warning": "#965206", "error": "#b5323c"}


def _text(value: str) -> str:
    return escape(value.replace("\r\n", "\n").replace("\r", "\n")).replace("\n", "<br>")


def _time(value: str) -> str:
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo:
            return stamp.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except (ValueError, OverflowError):
        pass
    return ""


def mail_html(title: str, content: str, *, event: str = "", timestamp: str = "", history: tuple[str, ...] = ()) -> str:
    heading, tone = _EVENTS.get(event, (title, "info"))
    color = _COLORS[tone]
    # Split only the already-approved suffix. Never add a log to the HTML
    # alternative if it wasn't also present in the text/plain part.
    suffix = "\n".join(history).strip()
    logs = ""
    if suffix and content.endswith(suffix):
        content = content[:-len(suffix)].rstrip()
        logs = f"""
        <h2 class="muted" style="font-size:13px;font-weight:600;color:#53647b;margin:24px 0 8px">
          附带日志 · {len(history)} 条</h2>
        <div class="logs" style="padding:14px 16px;border-radius:6px;background:#f1f5fa;color:#344761;
          font:13px/1.8 Consolas,monospace;white-space:pre-wrap;word-break:break-all">{_text(suffix)}</div>"""
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta name="supported-color-schemes" content="light dark">
<title>{escape(title)}</title>
<style>
  :root {{color-scheme:light dark}}
  @media (prefers-color-scheme:dark) {{
    html,body,.outer {{background:#101722!important}}
    .sheet {{background:#1c2736!important;color:#eff5ff!important}}
    .muted {{color:#b9c9dc!important}}
    .logs {{background:#101722!important;color:#d4e3f4!important}}
  }}
  @media (max-width:480px) {{.pad {{padding:20px 16px!important}} .frame {{padding:14px 8px!important}}}}
</style></head>
<body class="outer" style="margin:0;padding:0;background:#edf2f8;font-family:Arial,'Microsoft YaHei',sans-serif">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" class="outer"
  style="table-layout:fixed;background:#edf2f8"><tr><td align="center" class="frame" style="padding:32px 14px">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" class="sheet"
    style="max-width:600px;table-layout:fixed;background:#fff;color:#172b46;border-radius:10px;border-top:5px solid {color}">
    <tr><td class="pad" align="left" style="padding:28px 32px;overflow-wrap:anywhere;word-wrap:break-word">
      <div class="muted" style="font-size:13px;line-height:24px;color:#53647b">
        <strong style="color:white;background:{color};border-radius:4px;padding:4px 8px">MAA Web</strong>
        &nbsp; {_time(timestamp)}</div>
      <h1 style="font-size:22px;line-height:1.4;margin:22px 0 12px">{escape(heading)}</h1>
      <div style="font-size:15px;line-height:1.8;white-space:pre-wrap">{_text(content)}</div>{logs}
    </td></tr>
  </table>
  <div class="muted" style="font-size:12px;line-height:1.7;color:#53647b;margin:18px auto 0">
    可在 MAA Web 的「设置 → 外部通知」中调整提醒</div>
</td></tr></table></body></html>"""
