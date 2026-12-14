import os
import tempfile
import unittest

from src.db import get_cached_resume, init_db, is_already_sent, log_application, upsert_resume_cache


class TestDB(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "applications.db")
        self.conn = init_db(self.db_path)

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_init_db_creates_tables(self):
        cur = self.conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
        names = {row[0] for row in cur.fetchall()}
        self.assertIn("applications", names)
        self.assertIn("resume_cache", names)

    def test_connection_tuning_and_indexes(self):
        mode = self.conn.execute("PRAGMA journal_mode").fetchone()[0]
        self.assertEqual(str(mode).lower(), "wal")
        from src.db import PIPELINE_SCHEMA_VERSION
        from src.migrations import schema_version

        self.assertEqual(schema_version(self.conn), PIPELINE_SCHEMA_VERSION)
        indexes = {
            row[0] for row in self.conn.execute("SELECT name FROM sqlite_master WHERE type='index'")
        }
        for expected in (
            "idx_applications_recipient",
            "idx_applications_status",
            "idx_applications_applied_at",
        ):
            self.assertIn(expected, indexes)

    def test_resume_cache_round_trip(self):
        self.assertIsNone(get_cached_resume(self.conn, "abc123"))
        upsert_resume_cache(self.conn, "abc123", "Resume text here", "pypdf")
        cached = get_cached_resume(self.conn, "abc123")
        self.assertIsNotNone(cached)
        self.assertEqual(cached["extracted_text"], "Resume text here")
        self.assertEqual(cached["extraction_method"], "pypdf")

        # update existing
        upsert_resume_cache(self.conn, "abc123", "Updated text", "tesseract_ocr")
        cached2 = get_cached_resume(self.conn, "abc123")
        self.assertEqual(cached2["extracted_text"], "Updated text")
        self.assertEqual(cached2["extraction_method"], "tesseract_ocr")

    def test_is_already_sent_and_log_application(self):
        email = "hr@example.com"
        self.assertFalse(is_already_sent(self.conn, email))

        log_application(
            self.conn,
            company="Acme",
            role="Backend Dev",
            recipient_email=email,
            fit_score=85,
            subject="Subject",
            body="Body",
            status="dry_run",
            applied_at="2026-01-01T00:00:00+00:00",
        )
        # dry_run should not count as sent
        self.assertFalse(is_already_sent(self.conn, email))

        # log sent for different email
        log_application(
            self.conn,
            company="Acme2",
            role="Backend Dev",
            recipient_email="sent@example.com",
            fit_score=90,
            subject="S",
            body="B",
            status="sent",
            applied_at="2026-01-01T00:00:00+00:00",
        )
        self.assertTrue(is_already_sent(self.conn, "sent@example.com"))

    def test_recipient_email_upserts_instead_of_duplicating(self):
        email = "dupe@example.com"
        log_application(
            self.conn,
            company="Acme",
            role="Dev",
            recipient_email=email,
            fit_score=70,
            subject="S",
            body="B",
            status="dry_run",
        )
        log_application(
            self.conn,
            company="Acme",
            role="Dev 2",
            recipient_email=email,
            fit_score=71,
            subject="S2",
            body="B2",
            status="sent",
        )
        rows = self.conn.execute(
            "SELECT * FROM applications WHERE recipient_email = ?", (email,)
        ).fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "sent")
        self.assertEqual(rows[0]["role"], "Dev 2")

        # A sent record is never downgraded by a later dry-run.
        log_application(
            self.conn,
            company="Acme",
            role="Dev 3",
            recipient_email=email,
            fit_score=60,
            subject="S3",
            body="B3",
            status="dry_run",
        )
        row = self.conn.execute(
            "SELECT * FROM applications WHERE recipient_email = ?", (email,)
        ).fetchone()
        self.assertEqual(row["status"], "sent")
        self.assertEqual(row["role"], "Dev 2")

    def test_update_application_status(self):
        from src.db import update_application_status

        app_id = log_application(
            self.conn,
            company="Acme",
            role="Dev",
            recipient_email="mark@example.com",
            fit_score=70,
            subject="S",
            body="B",
            status="dry_run",
        )
        update_application_status(self.conn, app_id, "sent")
        row = self.conn.execute(
            "SELECT status FROM applications WHERE id = ?", (app_id,)
        ).fetchone()
        self.assertEqual(row["status"], "sent")
        with self.assertRaises(ValueError):
            update_application_status(self.conn, app_id, "bogus")

    def test_delete_and_clear_applications(self):
        from src.db import clear_applications, delete_application

        first = log_application(
            self.conn,
            company="Acme",
            role="Dev",
            recipient_email="one@example.com",
            fit_score=70,
            subject="S",
            body="B",
            status="dry_run",
        )
        log_application(
            self.conn,
            company="Beta",
            role="QA",
            recipient_email="two@example.com",
            fit_score=60,
            subject="S2",
            body="B2",
            status="sent",
        )
        delete_application(self.conn, first)
        remaining = [
            row[0] for row in self.conn.execute("SELECT recipient_email FROM applications")
        ]
        self.assertEqual(remaining, ["two@example.com"])
        self.assertEqual(clear_applications(self.conn), 1)
        count = self.conn.execute("SELECT COUNT(*) FROM applications").fetchone()[0]
        self.assertEqual(count, 0)


if __name__ == "__main__":
    unittest.main()
