"""Send OTP + password-reset email. Never fake-sends.

Provider order (HTTPS first — Render's free plan blocks outbound SMTP
ports 587/465, so plain SMTP fails there with a 502 on register):
  1. Resend  — RESEND_API_KEY set. POST https://api.resend.com/emails
               From: MAIL_FROM, default onboarding@resend.dev (that
               default sender only delivers to the Resend account
               owner's own email until a domain is verified).
  2. Brevo   — BREVO_API_KEY set (+ MAIL_FROM or SMTP_FROM sender).
               POST https://api.brevo.com/v3/smtp/email. After sender
               verification Brevo can send to anyone.
  3. SMTP    — SMTP_HOST/SMTP_USER/SMTP_PASS fallback (works on hosts
               that allow outbound SMTP; Gmail needs an App Password).
OTP_TEST_MODE=1 is ONLY for automated tests: no mail is sent and the
API response carries test_otp. Never set it in production.
Errors raised here never contain API keys or passwords.
"""
import json, os, re, smtplib, ssl
import urllib.error, urllib.request
from email.message import EmailMessage

TIMEOUT = 15
RESEND_URL = "https://api.resend.com/emails"
BREVO_URL = "https://api.brevo.com/v3/smtp/email"
RESEND_DEFAULT_FROM = "onboarding@resend.dev"


class MailError(RuntimeError):
    """Clear mail failure; message is safe to log (no secrets)."""


def otp_test_mode() -> bool:
    return os.environ.get("OTP_TEST_MODE", "").strip().lower() in ("1", "true", "yes", "on")


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def _sender() -> str:
    return _env("MAIL_FROM") or _env("SMTP_FROM")


def _bare_email(value: str) -> str:
    m = re.search(r"<([^<>]+)>", value)
    return (m.group(1) if m else value).strip()


def smtp_configured() -> bool:
    return bool(_env("SMTP_HOST") and _env("SMTP_USER") and _env("SMTP_PASS"))


def mail_provider() -> str:
    """Name of the provider that will be used: resend/brevo/smtp/none."""
    if _env("RESEND_API_KEY"):
        return "resend"
    if _env("BREVO_API_KEY") and _sender():
        return "brevo"
    if smtp_configured():
        return "smtp"
    return "none"


def mail_configured() -> bool:
    return mail_provider() != "none"


def _subject(otp: str) -> str:
    return f"CamLink Pro OTP: {otp}"


def _body(otp: str) -> str:
    return (f"আসসালামু আলাইকুম,\n\n"
            f"আপনার CamLink Pro verification code: {otp}\n"
            f"Code-টি ১০ মিনিটের মধ্যে ব্যবহার করুন।\n\n"
            f"আপনি register না করে থাকলে এই email উপেক্ষা করুন।\n\n"
            f"Your CamLink Pro verification code is {otp} (valid 10 minutes).\n")


def _post_json(provider: str, url: str, payload: dict, headers: dict, secret: str) -> None:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json",
                 "User-Agent": "CamLinkPro/2.0.0", **headers})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            status = getattr(resp, "status", 200) or 200
            if status >= 300:
                raise MailError(f"{provider} email failed (HTTP {status})")
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", "replace")[:300]
        except Exception:
            pass
        if secret:
            detail = detail.replace(secret, "[redacted]")
        raise MailError(f"{provider} email failed (HTTP {e.code})"
                        + (f": {detail}" if detail else "")) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise MailError(f"{provider} email failed ({type(e).__name__})") from None


def _send_resend(to_email: str, subject: str, body: str) -> None:
    key = _env("RESEND_API_KEY")
    _post_json("Resend", RESEND_URL,
               {"from": _env("MAIL_FROM") or RESEND_DEFAULT_FROM,
                "to": [to_email], "subject": subject, "text": body},
               {"Authorization": f"Bearer {key}"}, key)


def _send_brevo(to_email: str, subject: str, body: str) -> None:
    key = _env("BREVO_API_KEY")
    sender = _sender()
    if not sender:
        raise MailError("Brevo email failed: set MAIL_FROM to a verified sender email")
    _post_json("Brevo", BREVO_URL,
               {"sender": {"name": "CamLink Pro", "email": _bare_email(sender)},
                "to": [{"email": to_email}], "subject": subject,
                "textContent": body},
               {"api-key": key}, key)


def _send_smtp(to_email: str, subject: str, body: str) -> None:
    host = _env("SMTP_HOST")
    port = int(_env("SMTP_PORT") or "587")
    user = _env("SMTP_USER")
    # Gmail shows App Passwords with spaces ("abcd efgh ..."); pasting
    # them verbatim breaks login, so strip all whitespace.
    password = "".join(os.environ.get("SMTP_PASS", "").split())
    sender = _sender() or user
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to_email
    msg.set_content(body)
    if port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=TIMEOUT,
                              context=ssl.create_default_context()) as s:
            s.login(user, password)
            s.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=TIMEOUT) as s:
            s.ehlo()
            s.starttls(context=ssl.create_default_context())
            s.login(user, password)
            s.send_message(msg)


def send_email(to_email: str, subject: str, body: str) -> None:
    """Raise on any failure; caller turns it into a clear Bangla error."""
    provider = mail_provider()
    if provider == "resend":
        _send_resend(to_email, subject, body)
    elif provider == "brevo":
        _send_brevo(to_email, subject, body)
    elif provider == "smtp":
        _send_smtp(to_email, subject, body)
    elif _env("BREVO_API_KEY"):
        raise MailError("Brevo email failed: set MAIL_FROM to a verified sender email")
    else:
        raise MailError("OTP email is not configured "
                        "(set RESEND_API_KEY, BREVO_API_KEY+MAIL_FROM, or SMTP_*)")


def send_otp_email(to_email: str, otp: str) -> None:
    send_email(to_email, _subject(otp), _body(otp))


def send_password_reset_email(to_email: str, reset_url: str) -> None:
    """Reset link email (Brevo/Resend/SMTP, same provider order as OTP)."""
    subject = "CamLink Pro — Password reset / পাসওয়ার্ড বদলান"
    body = (f"আসসালামু আলাইকুম,\n\n"
            f"CamLink Pro-র password বদলাতে এই link-এ চাপ দিন (৩০ মিনিটের মধ্যে):\n"
            f"{reset_url}\n\n"
            f"আপনি password reset চাননি হইলে এই email উপেক্ষা করুন — "
            f"আপনার password আগেরটাই থাকবে।\n\n"
            f"Reset your CamLink Pro password within 30 minutes:\n{reset_url}\n"
            f"If you did not ask for this, ignore this email.\n")
    send_email(to_email, subject, body)
