"""Sends verification emails through the Brevo HTTP API (standard library only).

Render's free tier blocks normal SMTP ports, so an HTTP email API is used.

Environment variables:
  BREVO_API_KEY    API key from Brevo (SMTP & API -> API Keys)
  MAIL_FROM        a sender address verified in Brevo
  MAIL_FROM_NAME   display name, default "StudyBuddy"
  BREVO_API_URL    override for tests only
"""
import html
import json
import os
import urllib.error
import urllib.request


class EmailError(Exception):
    pass


def configured() -> bool:
    return bool(os.getenv("BREVO_API_KEY")) and bool(os.getenv("MAIL_FROM"))


def fallback_allowed() -> bool:
    """The fixed demo code is only allowed with a local SQLite database, so a
    misconfigured production server can never accept it."""
    from .database import DATABASE_URL
    return (not configured()) and DATABASE_URL.startswith("sqlite")


def _page(name: str, code: str, reason: str, minutes: int) -> str:
    return f"""<!doctype html><html><body style="margin:0;background:#F6F7FB;font-family:Arial,Helvetica,sans-serif;color:#14142B">
<table width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="padding:32px 16px">
<table width="480" cellpadding="0" cellspacing="0" style="max-width:480px;background:#fff;border-radius:20px;padding:32px;border:1px solid #E8E8F2">
<tr><td style="font-size:20px;font-weight:700;color:#5B4BFF">StudyBuddy</td></tr>
<tr><td style="padding-top:18px;font-size:16px">Hi {html.escape(name)},</td></tr>
<tr><td style="padding-top:8px;font-size:15px;line-height:1.5;color:#6B6B85">Use this code for {html.escape(reason)}:</td></tr>
<tr><td align="center" style="padding:24px 0"><span style="display:inline-block;font-size:34px;letter-spacing:10px;font-weight:700;background:#F4F3FF;color:#5B4BFF;padding:14px 22px;border-radius:14px">{code}</span></td></tr>
<tr><td style="font-size:13px;line-height:1.5;color:#6B6B85">This code expires in {minutes} minutes. If you didn't request it, you can safely ignore this email.</td></tr>
</table></td></tr></table></body></html>"""


def send_code_email(to: str, name: str, code: str, reason: str, minutes: int) -> None:
    api_key = os.getenv("BREVO_API_KEY", "")
    sender = os.getenv("MAIL_FROM", "")
    payload = {
        "sender": {"name": os.getenv("MAIL_FROM_NAME", "StudyBuddy"), "email": sender},
        "to": [{"email": to, "name": name}],
        "subject": f"Your StudyBuddy verification code: {code}",
        "htmlContent": _page(name, code, reason, minutes),
        "textContent": f"Hi {name},\n\nYour StudyBuddy code for {reason} is {code}.\n"
                       f"It expires in {minutes} minutes. If you didn't request it, ignore this email.",
    }
    req = urllib.request.Request(
        os.getenv("BREVO_API_URL", "https://api.brevo.com/v3/smtp/email"),
        data=json.dumps(payload).encode(),
        method="POST",
        headers={"api-key": api_key, "Content-Type": "application/json", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            if resp.status >= 300:
                raise EmailError(f"Email service returned {resp.status}")
    except urllib.error.HTTPError as e:
        raise EmailError(f"Email service rejected the request ({e.code})") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise EmailError("Could not reach the email service") from e
