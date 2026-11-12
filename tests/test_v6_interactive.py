import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.main import app
from app.storage import JobStorage


class V6InteractiveBackendTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test.sqlite3"
        self.storage = JobStorage(self.db_path)
        self.storage.initialize()
        self.client = TestClient(app)

        # Create a mock job and cues for testing
        with self.storage._connect() as conn:
            conn.execute(
                """INSERT INTO jobs(id, signature, pipeline_version, video_id, video_url, source_language_requested, target_language, provider_requested, auto_transcribe, status, step, created_at, updated_at)
                   VALUES('job-v6', 'sig1', 'v6', 'v123', 'https://youtube.com/watch?v=123', 'en', 'vi', 'google', 1, 'COMPLETED', 'completed', '2026-10-14T00:00:00', '2026-10-14T00:00:00')"""
            )
            conn.execute(
                """INSERT INTO cues(job_id, cue_index, start, duration, original_text, translated_text, updated_at)
                   VALUES('job-v6', 0, 0.0, 4.0, 'Hello world', 'Xin chào thế giới', '2026-10-14T00:00:00')"""
            )
            conn.execute(
                """INSERT INTO cues(job_id, cue_index, start, duration, original_text, translated_text, updated_at)
                   VALUES('job-v6', 1, 4.5, 3.5, 'We are learning Python', 'Chúng ta đang học Python', '2026-10-14T00:00:00')"""
            )
            conn.execute(
                """INSERT INTO cues(job_id, cue_index, start, duration, original_text, translated_text, updated_at)
                   VALUES('job-v6', 2, 8.5, 2.0, 'Goodbye', 'Tạm biệt', '2026-10-14T00:00:00')"""
            )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_update_cue_timing(self):
        self.storage.update_cue_timing("job-v6", 0, 0.5, 3.8)
        cues = self.storage.get_cues("job-v6")
        self.assertEqual(cues[0]["start"], 0.5)
        self.assertEqual(cues[0]["duration"], 3.8)

    def test_split_and_merge_cues(self):
        # Split cue 0 at time 2.0
        updated = self.storage.split_cue(
            "job-v6",
            cue_index=0,
            split_time=2.0,
            first_original="Hello",
            second_original="world",
            first_translated="Xin chào",
            second_translated="thế giới",
        )
        self.assertEqual(len(updated), 4)
        self.assertEqual(updated[0]["original_text"], "Hello")
        self.assertEqual(updated[0]["duration"], 2.0)
        self.assertEqual(updated[1]["original_text"], "world")
        self.assertEqual(updated[1]["start"], 2.0)
        self.assertEqual(updated[1]["duration"], 2.0)
        # Cue 1 should have been shifted to cue 2
        self.assertEqual(updated[2]["original_text"], "We are learning Python")

        # Now merge cue 0 and cue 1 back
        merged = self.storage.merge_cues("job-v6", cue_index=0)
        self.assertEqual(len(merged), 3)
        self.assertIn("Hello world", merged[0]["original_text"])
        self.assertEqual(merged[1]["original_text"], "We are learning Python")

    def test_bookmarks_crud(self):
        bm = self.storage.add_bookmark("job-v6", 4.5, "Important segment", "Review translation")
        self.assertEqual(bm["label"], "Important segment")
        self.assertEqual(bm["timestamp"], 4.5)

        bms = self.storage.get_bookmarks("job-v6")
        self.assertEqual(len(bms), 1)
        self.assertEqual(bms[0]["label"], "Important segment")

        deleted = self.storage.delete_bookmark(bm["id"])
        self.assertTrue(deleted)
        self.assertEqual(len(self.storage.get_bookmarks("job-v6")), 0)

    def test_saved_phrases_crud(self):
        phrase = self.storage.add_saved_phrase(
            source_text="learning Python",
            translated_text="học Python",
            job_id="job-v6",
            timestamp=5.0,
            note="Useful phrase",
        )
        self.assertEqual(phrase["source_text"], "learning Python")

        phrases = self.storage.get_saved_phrases()
        self.assertTrue(any(p["id"] == phrase["id"] for p in phrases))

        deleted = self.storage.delete_saved_phrase(phrase["id"])
        self.assertTrue(deleted)

    @patch("app.main.storage")
    def test_retranslate_api_endpoint(self, mock_storage):
        mock_storage.get_job.return_value = {
            "id": "job-mock",
            "provider_requested": "google",
            "source_language": "en",
            "target_language": "vi",
        }
        mock_storage.get_cues.return_value = [
            {"cue_index": 0, "original_text": "Hello world", "translated_text": "Xin chào thế giới"}
        ]
        mock_provider = MagicMock()
        mock_provider.translate_many.return_value = ["Chào thế giới mới"]

        with patch("app.main.get_translation_provider", return_value=mock_provider):
            res = self.client.post("/api/v1/jobs/job-mock/cues/0/retranslate")
            self.assertEqual(res.status_code, 200)
            data = res.json()
            self.assertEqual(data["current_translated"], "Xin chào thế giới")
            self.assertEqual(data["suggested_translated"], "Chào thế giới mới")

    @patch("app.main.storage")
    def test_cue_timing_api_validation(self, mock_storage):
        # Negative duration should return 422
        res = self.client.put(
            "/api/v1/jobs/job-mock/cues/0/timing",
            json={"start": 1.0, "duration": -2.0},
        )
        self.assertEqual(res.status_code, 422)

        # Valid timing should succeed
        mock_storage.update_cue_timing.return_value = {"cue_index": 0, "start": 1.0, "duration": 3.0}
        res2 = self.client.put(
            "/api/v1/jobs/job-mock/cues/0/timing",
            json={"start": 1.0, "duration": 3.0},
        )
        self.assertEqual(res2.status_code, 200)

    @patch("app.main.storage")
    def test_split_and_merge_api_endpoints(self, mock_storage):
        # When storage raises ValueError (e.g. split_time outside range), API returns 400
        mock_storage.split_cue.side_effect = ValueError("Out of range")
        res = self.client.post(
            "/api/v1/jobs/job-mock/cues/0/split",
            json={"split_time": 5.0},
        )
        self.assertEqual(res.status_code, 400)

        # Valid split
        mock_storage.split_cue.side_effect = None
        mock_storage.split_cue.return_value = [
            {"cue_index": 0, "start": 0.0, "duration": 2.0},
            {"cue_index": 1, "start": 2.0, "duration": 2.0},
        ]
        res_valid = self.client.post(
            "/api/v1/jobs/job-mock/cues/0/split",
            json={"split_time": 2.0},
        )
        self.assertEqual(res_valid.status_code, 200)

        # Merge
        mock_storage.merge_cues.return_value = [
            {"cue_index": 0, "start": 0.0, "duration": 4.0}
        ]
        res_merge = self.client.post("/api/v1/jobs/job-mock/cues/0/merge")
        self.assertEqual(res_merge.status_code, 200)

    @patch("app.main.storage")
    def test_bookmarks_and_saved_phrases_api(self, mock_storage):
        mock_storage.get_bookmarks.return_value = [{"id": "b1", "timestamp": 3.2, "label": "Tag"}]
        mock_storage.add_bookmark.return_value = {"id": "b1", "timestamp": 3.2, "label": "Tag"}
        mock_storage.delete_bookmark.return_value = True

        res = self.client.get("/api/v1/jobs/job-mock/bookmarks")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json()["bookmarks"]), 1)

        res_del = self.client.delete("/api/v1/jobs/job-mock/bookmarks/b1")
        self.assertEqual(res_del.status_code, 200)

        mock_storage.get_saved_phrases.return_value = [{"id": "p1", "source_text": "Hi"}]
        mock_storage.add_saved_phrase.return_value = {"id": "p1", "source_text": "Hi"}
        mock_storage.delete_saved_phrase.return_value = True

        res_p = self.client.get("/api/v1/saved-phrases")
        self.assertEqual(res_p.status_code, 200)
        self.assertEqual(len(res_p.json()["phrases"]), 1)

        res_del_p = self.client.delete("/api/v1/saved-phrases/p1")
        self.assertEqual(res_del_p.status_code, 200)

    def test_words_json_deserialization(self):
        words_data = [
            {"word": "Hello", "start": 0.0, "end": 1.2},
            {"word": "world", "start": 1.3, "end": 2.0},
        ]
        with self.storage._connect() as conn:
            conn.execute(
                """INSERT INTO cues(job_id, cue_index, start, duration, original_text, translated_text, words_json, updated_at)
                   VALUES('job-v6', 99, 20.0, 2.0, 'Hello world', 'Xin chào thế giới', ?, '2026-10-14T00:00:00')""",
                (json.dumps(words_data),),
            )
        cues = self.storage.get_cues("job-v6")
        cue_99 = next(c for c in cues if c["cue_index"] == 99)
        self.assertIn("words", cue_99)
        self.assertEqual(len(cue_99["words"]), 2)
        self.assertEqual(cue_99["words"][0]["word"], "Hello")


if __name__ == "__main__":
    unittest.main()

