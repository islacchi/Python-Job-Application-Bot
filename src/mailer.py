"""Gmail SMTP mailer for job-apply-bot.

Sends an email with the resume PDF attached using Gmail SMTP_SSL (port 465).
Sender display name and attachment filename are derived dynamically from the
applicant name extracted from the resume (no hardcoded profile data).
"""

from __future__ import annotations

import mimetypes
import re
import smtplib
from email.message import EmailMessage
from pathlib import Path


SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 465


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
) -> None:
    """Send an email with the resume attached via Gmail SMTP_SSL."""
    if not sender_email:
        raise ValueError("Missing sender email (GMAIL_ADDRESS).")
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

    with smtplib.SMTP_SSL(smtp_host, smtp_port) as smtp:
        smtp.login(sender_email, app_password)
        smtp.send_message(msg)
