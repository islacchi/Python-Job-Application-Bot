import hashlib
import os
import tempfile
import unittest
from unittest import mock

from src import resume_parser
from src.db import init_db


class TestResumeParser(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "app.db")
        self.conn = init_db(self.db_path)
        self.pdf_path = os.path.join(self.tmp.name, "resume.pdf")
        with open(self.pdf_path, "wb") as f:
            f.write(b"%PDF-1.4 fake pdf bytes for hashing")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_sha256_file_stable(self):
        h1 = resume_parser.sha256_file(self.pdf_path)
        h2 = resume_parser.sha256_file(self.pdf_path)
        expected = hashlib.sha256(b"%PDF-1.4 fake pdf bytes for hashing").hexdigest()
        self.assertEqual(h1, h2)
        self.assertEqual(h1, expected)

    def test_cache_hit_skips_extraction(self):
        file_hash = resume_parser.sha256_file(self.pdf_path)
        from src.db import upsert_resume_cache

        upsert_resume_cache(self.conn, file_hash, "CACHED TEXT", "pypdf")

        with mock.patch.object(resume_parser, "_extract_with_pypdf") as pypdf_mock:
            text, method = resume_parser.extract_text_from_pdf(
                self.pdf_path, conn=self.conn, force_ocr=False
            )
        self.assertEqual(text, "CACHED TEXT")
        self.assertEqual(method, "pypdf")
        pypdf_mock.assert_not_called()

    def test_fallback_to_pdfplumber_when_pypdf_insufficient(self):
        with mock.patch.object(resume_parser, "_extract_with_pypdf", return_value="short"):
            with mock.patch.object(
                resume_parser, "_extract_with_pdfplumber", return_value="X" * 150
            ) as plumber_mock:
                with mock.patch.object(resume_parser, "_extract_with_ocr") as ocr_mock:
                    text, method = resume_parser.extract_text_from_pdf(
                        self.pdf_path, conn=self.conn, force_ocr=False, min_chars=100
                    )
        self.assertEqual(method, "pdfplumber")
        self.assertEqual(len(text), 150)
        plumber_mock.assert_called_once()
        ocr_mock.assert_not_called()

    def test_fallback_to_ocr_when_others_insufficient(self):
        with mock.patch.object(resume_parser, "_extract_with_pypdf", return_value=""):
            with mock.patch.object(resume_parser, "_extract_with_pdfplumber", return_value="tiny"):
                with mock.patch.object(
                    resume_parser, "_extract_with_ocr", return_value="O" * 200
                ) as ocr_mock:
                    text, method = resume_parser.extract_text_from_pdf(
                        self.pdf_path, conn=self.conn, force_ocr=False, min_chars=100
                    )
        self.assertEqual(method, "tesseract_ocr")
        self.assertIn("O", text)
        ocr_mock.assert_called_once()

    def test_force_ocr_bypasses_cache(self):
        file_hash = resume_parser.sha256_file(self.pdf_path)
        from src.db import upsert_resume_cache

        upsert_resume_cache(self.conn, file_hash, "CACHED TEXT", "pypdf")
        with mock.patch.object(resume_parser, "_extract_with_pypdf") as pypdf_mock:
            with mock.patch.object(resume_parser, "_extract_with_pdfplumber") as plumber_mock:
                with mock.patch.object(
                    resume_parser, "_extract_with_ocr", return_value="OCR TEXT " * 20
                ) as ocr_mock:
                    text, method = resume_parser.extract_text_from_pdf(
                        self.pdf_path, conn=self.conn, force_ocr=True, min_chars=10
                    )
        self.assertEqual(method, "tesseract_ocr")
        self.assertIn("OCR TEXT", text)
        pypdf_mock.assert_not_called()
        plumber_mock.assert_not_called()
        ocr_mock.assert_called_once()

    def test_ocr_missing_dependency_raises_clear_error(self):
        with mock.patch.object(resume_parser, "_extract_with_pypdf", return_value=""):
            with mock.patch.object(resume_parser, "_extract_with_pdfplumber", return_value=""):
                with mock.patch.object(
                    resume_parser,
                    "_extract_with_ocr",
                    side_effect=resume_parser.OCRDependencyError(
                        "Tesseract OCR is not installed or not on PATH."
                    ),
                ):
                    with self.assertRaises(resume_parser.OCRDependencyError) as ctx:
                        resume_parser.extract_text_from_pdf(
                            self.pdf_path, conn=self.conn, force_ocr=False, min_chars=100
                        )
        self.assertIn("Tesseract", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
