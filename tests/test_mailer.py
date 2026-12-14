import os
import smtplib
import tempfile
import unittest
from email import message_from_bytes
from unittest import mock

from src.mailer import (
    MailError,
    build_message,
    check_gmail_login,
    sanitize_filename,
    send_email,
)


def make_resume(tmp: str) -> str:
    resume_path = os.path.join(tmp, "resume.pdf")
    with open(resume_path, "wb") as f:
        f.write(b"%PDF-1.4 test")
    return resume_path


class TestMailer(unittest.TestCase):
    def test_sanitize_filename(self):
        self.assertEqual(sanitize_filename("John Carlo B. Namor"), "John_Carlo_B_Namor")
        self.assertEqual(sanitize_filename("  ***  "), "Resume")
        self.assertTrue(sanitize_filename("A/B:C").isalnum() or "_" in sanitize_filename("A/B:C"))

    def test_build_message_has_sender_subject_and_attachment(self):
        with tempfile.TemporaryDirectory() as tmp:
            resume_path = make_resume(tmp)

            msg = build_message(
                sender_email="me@example.com",
                applicant_name="Jane Doe",
                recipient_email="hr@example.com",
                subject="Application for Role",
                body="Hello there",
                resume_path=resume_path,
            )

            raw = msg.as_bytes()
            parsed = message_from_bytes(raw)
            self.assertIn("Jane Doe <me@example.com>", parsed["From"])
            self.assertEqual(parsed["To"], "hr@example.com")
            self.assertEqual(parsed["Subject"], "Application for Role")
            self.assertEqual(parsed["Reply-To"], "me@example.com")
            self.assertTrue(parsed["Date"])
            self.assertTrue(parsed["Message-ID"])
            # attachment filename
            self.assertIn("Jane_Doe_Resume.pdf", raw.decode("utf-8", errors="ignore"))

    def test_send_email_uses_smtp_ssl_and_sends(self):
        with tempfile.TemporaryDirectory() as tmp:
            resume_path = make_resume(tmp)
            smtp_mock = mock.MagicMock()

            with mock.patch("src.mailer.smtplib.SMTP_SSL", return_value=smtp_mock) as smtp_cls:
                send_email(
                    sender_email="me@example.com",
                    app_password="app-pass",
                    applicant_name="Jane Doe",
                    recipient_email="hr@example.com",
                    subject="Subj",
                    body="Body",
                    resume_path=resume_path,
                )

            smtp_cls.assert_called_once_with("smtp.gmail.com", 465, timeout=30)
            smtp_mock.login.assert_called_once_with("me@example.com", "app-pass")
            smtp_mock.send_message.assert_called_once()
            smtp_mock.quit.assert_called_once()

    def test_send_email_falls_back_to_starttls(self):
        with tempfile.TemporaryDirectory() as tmp:
            resume_path = make_resume(tmp)
            ssl_side_effect = smtplib.SMTPServerDisconnected("Connection unexpectedly closed")
            starttls_mock = mock.MagicMock()

            with mock.patch(
                "src.mailer.smtplib.SMTP_SSL", side_effect=ssl_side_effect
            ), mock.patch("src.mailer.smtplib.SMTP", return_value=starttls_mock) as plain_cls:
                send_email(
                    sender_email="me@example.com",
                    app_password="app-pass",
                    applicant_name="Jane Doe",
                    recipient_email="hr@example.com",
                    subject="Subj",
                    body="Body",
                    resume_path=resume_path,
                )

            plain_cls.assert_called_once_with("smtp.gmail.com", 587, timeout=30)
            starttls_mock.starttls.assert_called_once()
            starttls_mock.login.assert_called_once_with("me@example.com", "app-pass")
            starttls_mock.send_message.assert_called_once()

    def test_send_email_normalizes_app_password_whitespace(self):
        with tempfile.TemporaryDirectory() as tmp:
            resume_path = make_resume(tmp)
            smtp_mock = mock.MagicMock()
            with mock.patch("src.mailer.smtplib.SMTP_SSL", return_value=smtp_mock):
                send_email(
                    sender_email="me@example.com",
                    app_password="abcd efgh ijkl mnop",
                    applicant_name="Jane Doe",
                    recipient_email="hr@example.com",
                    subject="Subj",
                    body="Body",
                    resume_path=resume_path,
                )
            smtp_mock.login.assert_called_once_with("me@example.com", "abcdefghijklmnop")

    def test_send_email_login_closed_hint(self):
        with tempfile.TemporaryDirectory() as tmp:
            resume_path = make_resume(tmp)
            smtp_mock = mock.MagicMock()
            smtp_mock.login.side_effect = smtplib.SMTPServerDisconnected(
                "Connection unexpectedly closed"
            )
            with mock.patch(
                "src.mailer.smtplib.SMTP_SSL", return_value=smtp_mock
            ), mock.patch("src.mailer.smtplib.SMTP", return_value=smtp_mock):
                with self.assertRaises(MailError) as ctx:
                    send_email(
                        sender_email="me@example.com",
                        app_password="short",
                        applicant_name="Jane Doe",
                        recipient_email="hr@example.com",
                        subject="Subj",
                        body="Body",
                        resume_path=resume_path,
                    )
            message = str(ctx.exception)
            self.assertIn("login", message)
            self.assertIn("Regenerate", message)

    def test_send_email_authentication_error_is_actionable(self):
        with tempfile.TemporaryDirectory() as tmp:
            resume_path = make_resume(tmp)
            smtp_mock = mock.MagicMock()
            smtp_mock.login.side_effect = smtplib.SMTPAuthenticationError(535, b"bad credentials")

            with mock.patch(
                "src.mailer.smtplib.SMTP_SSL", return_value=smtp_mock
            ), mock.patch("src.mailer.smtplib.SMTP") as plain_cls:
                with self.assertRaises(MailError) as ctx:
                    send_email(
                        sender_email="me@example.com",
                        app_password="wrong",
                        applicant_name="Jane Doe",
                        recipient_email="hr@example.com",
                        subject="Subj",
                        body="Body",
                        resume_path=resume_path,
                    )

            self.assertIn("App Password", str(ctx.exception))
            plain_cls.assert_not_called()

    def test_send_email_reports_connection_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            resume_path = make_resume(tmp)
            with mock.patch(
                "src.mailer.smtplib.SMTP_SSL", side_effect=OSError("blocked")
            ), mock.patch("src.mailer.smtplib.SMTP", side_effect=OSError("blocked")):
                with self.assertRaises(MailError) as ctx:
                    send_email(
                        sender_email="me@example.com",
                        app_password="app-pass",
                        applicant_name="Jane Doe",
                        recipient_email="hr@example.com",
                        subject="Subj",
                        body="Body",
                        resume_path=resume_path,
                    )

            message = str(ctx.exception)
            self.assertIn("465", message)
            self.assertIn("587", message)

    def test_check_gmail_login(self):
        smtp_mock = mock.MagicMock()
        with mock.patch("src.mailer.smtplib.SMTP_SSL", return_value=smtp_mock):
            check_gmail_login(sender_email="me@example.com", app_password="pw")
        smtp_mock.login.assert_called_once_with("me@example.com", "pw")
        smtp_mock.quit.assert_called_once()

    def test_check_gmail_login_requires_credentials(self):
        with self.assertRaises(ValueError):
            check_gmail_login(sender_email="", app_password="pw")
        with self.assertRaises(ValueError):
            check_gmail_login(sender_email="me@example.com", app_password="")


if __name__ == "__main__":
    unittest.main()
