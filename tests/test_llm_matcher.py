import json
import unittest
from unittest import mock

from src.llm_matcher import evaluate_job, validate_match_result


class TestLLMMatcher(unittest.TestCase):
    def test_validate_match_result_normalizes_fields(self):
        raw = {
            "applicant_name": " Jane Doe ",
            "fit_score": 92.7,
            "matched_skills": ["Python", "SQL", "Python"],
            "subject": " Application for Backend Role ",
            "body": "Hello team,\nI am interested.",
        }
        result = validate_match_result(raw)
        self.assertEqual(result["applicant_name"], "Jane Doe")
        self.assertEqual(result["fit_score"], 92)
        self.assertEqual(result["matched_skills"], ["Python", "SQL"])
        self.assertTrue(result["subject"])
        self.assertIn("Hello team", result["body"])

    def test_validate_match_result_clamps_score_and_requires_keys(self):
        with self.assertRaises(ValueError):
            validate_match_result({"applicant_name": "A"})  # missing keys

        bad_score = {
            "applicant_name": "Jane Doe",
            "fit_score": 150,
            "matched_skills": [],
            "subject": "s",
            "body": "b",
        }
        result = validate_match_result(bad_score)
        self.assertEqual(result["fit_score"], 100)

        bad_score2 = dict(bad_score, fit_score=0)
        result2 = validate_match_result(bad_score2)
        self.assertEqual(result2["fit_score"], 1)

    def test_evaluate_job_uses_gemini_and_parses_json(self):
        fake_response = mock.Mock()
        fake_response.text = json.dumps(
            {
                "applicant_name": "Jane Doe",
                "fit_score": 88,
                "matched_skills": ["Python", "Automation"],
                "subject": "Backend Automation Developer Application",
                "body": "Dear Hiring Team,\n\nI am applying...",
            }
        )

        fake_client = mock.Mock()
        fake_client.models.generate_content.return_value = fake_response

        job = {
            "company": "Acme",
            "role": "Backend Automation Developer",
            "job_description": "Build Python automation.",
        }
        with mock.patch("src.llm_matcher._get_client", return_value=fake_client):
            result = evaluate_job("Resume text with Python and automation", job, api_key="test-key")

        self.assertEqual(result["applicant_name"], "Jane Doe")
        self.assertEqual(result["fit_score"], 88)
        self.assertEqual(result["matched_skills"], ["Python", "Automation"])
        fake_client.models.generate_content.assert_called_once()
        _, kwargs = fake_client.models.generate_content.call_args
        self.assertEqual(kwargs["model"], "gemini-2.5-flash")
        # ensure resume text and job details were passed
        contents = kwargs["contents"]
        self.assertIn("Resume text with Python and automation", contents)
        self.assertIn("Acme", contents)
        # ensure JSON mime type configured
        config = kwargs["config"]
        mime = getattr(config, "response_mime_type", None)
        if mime is None and isinstance(config, dict):
            mime = config.get("response_mime_type")
        self.assertEqual(mime, "application/json")


if __name__ == "__main__":
    unittest.main()
