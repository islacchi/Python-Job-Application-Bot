import os
import tempfile
import unittest
from email import message_from_bytes
from unittest import mock

from src.mailer import build_message, sanitize_filename, send_email


class TestMailer(unittest.TestCase):
    def test_sanitize_filename(self):
        self.assertEqual(sanitize_filename("John Carlo B. Namor"), "John_Carlo_B_Namor")
        self.assertEqual(sanitize_filename("  ***  "), "Resume")
        self.assertTrue(sanitize_filename("A/B:C").isalnum() or "_" in sanitize_filename("A/B:C"))

    def test_build_message_has_sender_subject_and_attachment(self):
        with tempfile.TemporaryDirectory() as tmp:
            resume_path = os.path.join(tmp, "resume.pdf")
            with open(resume_path, "wb") as f:
                f.write(b"%PDF-1.4 test")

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
            # attachment filename
            self.assertIn("Jane_Doe_Resume.pdf", raw.decode("utf-8", errors="ignore"))

    def test_send_email_uses_smtp_ssl_and_sends(self):
        with tempfile.TemporaryDirectory() as tmp:
            resume_path = os.path.join(tmp, "resume.pdf")
            with open(resume_path, "wb") as f:
                f.write(b"%PDF-1.4 test")

            smtp_mock = mock.MagicMock()
            smtp_ctx = mock.MagicMock()
            smtp_ctx.__enter__.return_value = smtp_mock
            smtp_ctx.__exit__.return_value = False

            with mock.patch("src.mailer.smtplib.SMTP_SSL", return_value=smtp_ctx) as smtp_cls:
                send_email(
                    sender_email="me@example.com",
                    app_password="app-pass",
                    applicant_name="Jane Doe",
                    recipient_email="hr@example.com",
                    subject="Subj",
                    body="Body",
                    resume_path=resume_path,
                )

            smtp_cls.assert_called_once_with("smtp.gmail.com", 465)
            smtp_mock.login.assert_called_once_with("me@example.com", "app-pass")
            smtp_mock.send_message.assert_called_once()


if __name__ == "__main__":
    unittest.main()
