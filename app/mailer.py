"""Send OTP email via SMTP env vars. Never fake-sends.

Configure in Render Environment:
  SMTP_HOST (e.g. smtp.gmail.com), SMTP_PORT (587 STARTTLS / 465 SSL),
  SMTP_USER, SMTP_PASS (Gmail: use an App Password, not the account
  password), SMTP_FROM (optional, defaults to SMTP_USER).
OTP_TEST_MODE=1 is ONLY for automated tests: no mail is sent and the
API response carries test_otp. Never set it in production.
"""
import os, smtplib, ssl
from email.message import EmailMessage


def otp_test_mode() -> bool:
    return os.environ.get("OTP_TEST_MODE", "").strip().lower() in ("1", "true", "yes", "on")


def smtp_configured() -> bool:
    return bool(os.environ.get("SMTP_HOST") and os.environ.get("SMTP_USER")
                and os.environ.get("SMTP_PASS"))


def send_otp_email(to_email: str, otp: str) -> None:
    """Raise on any failure; caller turns it into a clear Bangla error."""
    host = os.environ["SMTP_HOST"].strip()
    port = int(os.environ.get("SMTP_PORT", "587"))
    user = os.environ["SMTP_USER"].strip()
    password = os.environ["SMTP_PASS"]
    sender = os.environ.get("SMTP_FROM", "").strip() or user
    msg = EmailMessage()
    msg["Subject"] = f"CamLink Pro OTP: {otp}"
    msg["From"] = sender
    msg["To"] = to_email
    msg.set_content(
        f"আসসালামু আলাইকুম,\n\n"
        f"আপনার CamLink Pro verification code: {otp}\n"
        f"Code-টি ১০ মিনিটের মধ্যে ব্যবহার করুন।\n\n"
        f"আপনি register না করে থাকলে এই email উপেক্ষা করুন।\n\n"
        f"Your CamLink Pro verification code is {otp} (valid 10 minutes).\n")
    if port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=15,
                              context=ssl.create_default_context()) as s:
            s.login(user, password)
            s.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=15) as s:
            s.ehlo()
            s.starttls(context=ssl.create_default_context())
            s.login(user, password)
            s.send_message(msg)
