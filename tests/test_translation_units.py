import tempfile
import unittest
from pathlib import Path

from app.storage import JobStorage
import tempfile
from pathlib import Path

from app.storage import JobStorage
from app.translation_units import TranslationUnitBuilder, split_translation_to_cues


class TranslationUnitTests(unittest.TestCase):
    def test_merges_fragmented_thought_without_crossing_sentence_boundary(self):
        cues = [
            {"cue_index": 0, "start": 0, "duration": 1, "original_text": "I don't think", "speaker_id": None},
            {"cue_index": 1, "start": 1.1, "duration": 1, "original_text": "that's what he meant.", "speaker_id": None},
            {"cue_index": 2, "start": 2.2, "duration": 1, "original_text": "Next sentence.", "speaker_id": None},
        ]
        units = TranslationUnitBuilder().build(cues)
        self.assertEqual([unit.cue_indexes for unit in units], [(0, 1), (2,)])
        self.assertEqual(units[0].source_text, "I don't think that's what he meant.")

    def test_preserves_timestamp_count_when_target_is_redistributed(self):
        cues = [
            {"cue_index": 0, "start": 0, "duration": 1, "original_text": "first fragment"},
            {"cue_index": 1, "start": 1, "duration": 2, "original_text": "second fragment"},
        ]
        unit = TranslationUnitBuilder().build(cues)[0]
        parts = split_translation_to_cues("Đây là một câu dịch tự nhiên cho cả hai đoạn", unit.cues)
        self.assertEqual(len(parts), 2)
        self.assertTrue(all(parts))

    def test_manual_translation_is_never_included_in_new_unit(self):
        cues = [
            {"cue_index": 0, "start": 0, "duration": 1, "original_text": "locked", "manual_translation": True},
            {"cue_index": 1, "start": 1, "duration": 1, "original_text": "translate me"},
        ]
        units = TranslationUnitBuilder().build(cues)
        self.assertEqual([unit.cue_indexes for unit in units], [(1,)])

    def test_manual_cue_lock_and_context_cache_survive_reopen(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "v3.sqlite3"
            storage = JobStorage(path)
            storage.initialize()
            job = storage.create_job(signature="v3", video_id="v", video_url="https://example.com/v", source_language="en", target_language="vi", provider="google", auto_transcribe=True, quality_profile="balanced")
            storage.upsert_cue(job["id"], 0, 0, 1, "hello")
            storage.update_cue_translation(job["id"], 0, "xin chào", locked=True)
            storage.put_translation_unit_cache("key", source_language="en", target_language="vi", provider="google", model="test", glossary_hash="", strategy_version="v1", context_hash="ctx", source_text="hello", translated_text="xin chào")
            reopened = JobStorage(path)
            reopened.initialize()
            self.assertTrue(reopened.get_cues(job["id"])[0]["manual_translation"])
            self.assertEqual(reopened.get_translation_unit_cache("key"), "xin chào")

    def test_manual_cue_lock_and_context_cache_survive_reopen(self):
        with tempfile.TemporaryDirectory() as directory:
            storage = JobStorage(Path(directory) / "v3.sqlite3")
            storage.initialize()
            job = storage.create_job(signature="v3", video_id="v", video_url="https://example.com/v", source_language="en", target_language="vi", provider="google", auto_transcribe=True, quality_profile="balanced")
            storage.upsert_cue(job["id"], 0, 0, 1, "hello")
            storage.update_cue_translation(job["id"], 0, "xin chào", locked=True)
            storage.put_translation_unit_cache("key", source_language="en", target_language="vi", provider="google", model="test", glossary_hash="", strategy_version="v1", context_hash="ctx", source_text="hello", translated_text="xin chào")
            reopened = JobStorage(Path(directory) / "v3.sqlite3")
            reopened.initialize()
            self.assertTrue(reopened.get_cues(job["id"])[0]["manual_translation"])
            self.assertEqual(reopened.get_translation_unit_cache("key"), "xin chào")
