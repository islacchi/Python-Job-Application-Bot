"""Gmail SMTP mailer for job-apply-bot.

Sends an email with the resume PDF attached using Gmail SMTP. Port 465
(implicit SSL) is tried first and port 587 (STARTTLS) is used as a fallback
for networks that block 465.

Sender display name and attachment filename are derived dynamically from the
applicant name extracted from the resume (no hardcoded profile data).
"""

from __future__ import annotations

import mimetypes
import re
import smtplib
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 465  # implicit SSL
SMTP_STARTTLS_PORT = 587
SMTP_TIMEOUT = 30


from src.errors import AppError


class MailError(AppError):
    """Email delivery error with an actionable message."""

    category = "delivery"


def sanitize_filename(name: str, fallback: str = "Resume") -> str:
    """Sanitize a name for use in a filename (keeps letters/numbers/_/-)."""
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", (name or "").strip()).strip("_")
    return cleaned or fallback


def build_attachment_filename(applicant_name: str) -> str:
    return f"{sanitize_filename(applicant_name)}_Resume.pdf"


def build_message(
    *,
    sender_email: str,
    applicant_name: str,
    recipient_email: str,
    subject: str,
    body: str,
    resume_path: str,
) -> EmailMessage:
    """Build an EmailMessage with a PDF attachment."""
    resume = Path(resume_path)
    if not resume.exists():
        raise FileNotFoundError(f"Resume PDF not found for attachment: {resume}")

    msg = EmailMessage()
    display_name = (applicant_name or "").strip() or "Applicant"
    msg["From"] = f"{display_name} <{sender_email}>"
    msg["To"] = recipient_email
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Reply-To"] = sender_email
    domain = sender_email.rsplit("@", 1)[-1] if "@" in sender_email else None
    msg["Message-ID"] = make_msgid(domain=domain)
    msg.set_content(body)

    data = resume.read_bytes()
    ctype, _ = mimetypes.guess_type(resume.name)
    maintype, subtype = ("application", "pdf")
    if ctype:
        guessed_main, guessed_sub = ctype.split("/", 1)
        if guessed_main and guessed_sub:
            maintype, subtype = guessed_main, guessed_sub

    msg.add_attachment(
        data,
        maintype=maintype,
        subtype=subtype,
        filename=build_attachment_filename(applicant_name),
    )
    return msg


def _connect(host: str, port: int, use_ssl: bool, timeout: int) -> smtplib.SMTP:
    if use_ssl:
        return smtplib.SMTP_SSL(host, port, timeout=timeout)
    smtp = smtplib.SMTP(host, port, timeout=timeout)
    try:
        smtp.ehlo()
        smtp.starttls()
        smtp.ehlo()
    except Exception:
        try:
            smtp.close()
        except Exception:
            pass
        raise
    return smtp


def _close(smtp: smtplib.SMTP) -> None:
    try:
        smtp.quit()
    except Exception:
        try:
            smtp.close()
        except Exception:
            pass


def _normalize_app_password(value: str) -> str:
    """Gmail App Passwords are 16 characters, often displayed with spaces."""
    return re.sub(r"\s+", "", value or "")


def _credential_hint(login_failed: bool) -> str:
    if not login_failed:
        return ""
    return (
        " The server accepted the connection but closed it during login; this usually "
        "means GMAIL_APP_PASSWORD is not a valid Gmail App Password. Regenerate one at "
        "https://myaccount.google.com/apppasswords (2-Step Verification required) and "
        "make sure GMAIL_ADDRESS is the same account."
    )


def check_gmail_login(
    *,
    sender_email: str,
    app_password: str,
    smtp_host: str = SMTP_HOST,
    smtp_port: int = SMTP_PORT,
    timeout: int = SMTP_TIMEOUT,
) -> None:
    """Connect and log in to Gmail without sending anything."""
    if not sender_email:
        raise ValueError("Missing Gmail address (GMAIL_ADDRESS).")
    app_password = _normalize_app_password(app_password)
    if not app_password:
        raise ValueError("Missing Gmail App Password (GMAIL_APP_PASSWORD).")

    attempts = [(smtp_host, smtp_port, smtp_port != SMTP_STARTTLS_PORT)]
    if smtp_port == SMTP_PORT:
        attempts.append((smtp_host, SMTP_STARTTLS_PORT, False))

    errors: list[str] = []
    login_failed = False
    for host, port, use_ssl in attempts:
        label = f"{host}:{port} ({'SSL' if use_ssl else 'STARTTLS'})"
        try:
            smtp = _connect(host, port, use_ssl, timeout)
        except (smtplib.SMTPException, OSError) as exc:
            errors.append(f"{label}: {exc}")
            continue
        try:
            smtp.login(sender_email, app_password)
        except smtplib.SMTPAuthenticationError as exc:
            _close(smtp)
            raise MailError(
                "Gmail rejected the login. Use a Gmail App Password (not your normal "
                "password) with 2-Step Verification enabled, and check the Gmail address."
            ) from exc
        except (smtplib.SMTPException, OSError) as exc:
            _close(smtp)
            login_failed = True
            errors.append(f"{label} login: {exc}")
            continue
        _close(smtp)
        return

    raise MailError(
        "Could not connect or log in to Gmail SMTP. "
        + " | ".join(errors)
        + " Check your network/VPN/firewall (ports 465 and 587) and your credentials."
        + _credential_hint(login_failed)
    )


def send_email(
    *,
    sender_email: str,
    app_password: str,
    applicant_name: str,
    recipient_email: str,
    subject: str,
    body: str,
    resume_path: str,
    smtp_host: str = SMTP_HOST,
    smtp_port: int = SMTP_PORT,
    timeout: int = SMTP_TIMEOUT,
) -> None:
    """Send an email with the resume attached via Gmail SMTP.

    Tries the configured port first (SSL on 465, STARTTLS on 587) and falls back
    to the other transport when the connection or login fails. A message that
    was already handed to the server is never retried.
    """
    if not sender_email:
        raise ValueError("Missing sender email (GMAIL_ADDRESS).")
    app_password = _normalize_app_password(app_password)
    if not app_password:
        raise ValueError("Missing Gmail app password (GMAIL_APP_PASSWORD).")
    if not recipient_email:
        raise ValueError("Missing recipient email.")

    msg = build_message(
        sender_email=sender_email,
        applicant_name=applicant_name,
        recipient_email=recipient_email,
        subject=subject,
        body=body,
        resume_path=resume_path,
    )

    if smtp_port == SMTP_STARTTLS_PORT:
        attempts = [(smtp_host, smtp_port, False)]
    else:
        attempts = [(smtp_host, smtp_port, smtp_port != SMTP_STARTTLS_PORT)]
        if smtp_port == SMTP_PORT:
            attempts.append((smtp_host, SMTP_STARTTLS_PORT, False))

    errors: list[str] = []
    login_failed = False
    for host, port, use_ssl in attempts:
        label = f"{host}:{port} ({'SSL' if use_ssl else 'STARTTLS'})"
        try:
            smtp = _connect(host, port, use_ssl, timeout)
        except (smtplib.SMTPException, OSError) as exc:
            errors.append(f"{label}: {exc}")
            continue

        try:
            smtp.login(sender_email, app_password)
        except smtplib.SMTPAuthenticationError as exc:
            _close(smtp)
            raise MailError(
                "Gmail rejected the login. Use a Gmail App Password (not your normal "
                "password) with 2-Step Verification enabled, and check GMAIL_ADDRESS."
            ) from exc
        except (smtplib.SMTPException, OSError) as exc:
            _close(smtp)
            login_failed = True
            errors.append(f"{label} login: {exc}")
            continue

        try:
            smtp.send_message(msg)
        except (smtplib.SMTPException, OSError) as exc:
            raise MailError(
                f"Connected to {label} but sending failed: {exc}. "
                "The message may not have been delivered."
            ) from exc
        finally:
            _close(smtp)
        return

    raise MailError(
        "Could not connect or log in to Gmail SMTP. "
        + " | ".join(errors)
        + " Check your network/VPN/firewall (ports 465 and 587) and that "
        "GMAIL_ADDRESS / GMAIL_APP_PASSWORD are correct."
        + _credential_hint(login_failed)
    )
