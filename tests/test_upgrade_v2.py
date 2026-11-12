import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.asr import FasterWhisperBackend, select_backend
from app.jobs import JobManager
from app.main import app
from app.migrations import SCHEMA_VERSION, migrate
from app.realtime import RealtimeSessionManager, trim_repeated_prefix
from app.storage import JobStorage
from app.subtitle_engine import SubtitleRules, reflow, validate_cues
from app.transcription import classify_extraction_error


class MigrationV2Tests(unittest.TestCase):
    def test_additive_migration_preserves_old_rows_and_creates_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "old.sqlite3"
            connection = sqlite3.connect(path)
            connection.execute("CREATE TABLE jobs(id TEXT PRIMARY KEY, video_url TEXT, updated_at TEXT)")
            connection.execute("CREATE TABLE cues(job_id TEXT, cue_index INTEGER, start REAL, duration REAL, original_text TEXT, translated_text TEXT, updated_at TEXT, PRIMARY KEY(job_id,cue_index))")
            connection.execute("CREATE TABLE dubbing_jobs(id TEXT PRIMARY KEY)")
            connection.execute("INSERT INTO jobs VALUES('legacy','https://example.com/video','2025-01-01')")
            connection.commit()
            try:
                migrate(connection, path)
                self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
                self.assertEqual(connection.execute("SELECT id FROM jobs").fetchone()[0], "legacy")
                self.assertIn("qa_status", {row[1] for row in connection.execute("PRAGMA table_info(cues)")})
                self.assertIsNotNone(connection.execute("SELECT name FROM sqlite_master WHERE name='translation_memory'").fetchone())
            finally:
                connection.close()
            self.assertTrue(list((path.parent / "backups").glob("*.sqlite3")))


class SubtitleEngineV2Tests(unittest.TestCase):
    def test_reflow_never_splits_latin_word_and_handles_cjk(self):
        self.assertNotIn("\n", reflow("supercalifragilisticexpialidocious", max_chars=10))
        self.assertIn("\n", reflow("這是一個需要換行的中文字幕測試", max_chars=8, max_lines=3))

    def test_qa_reports_overlap_speed_length_and_empty(self):
        rules = SubtitleRules(max_chars_per_line=5, max_lines=1, min_duration=.5, max_duration=5, min_gap=.04, max_cps=5)
        results = validate_cues([
            {"cue_index": 0, "start": 0, "duration": 1, "translated_text": "123456"},
            {"cue_index": 1, "start": .8, "duration": .2, "translated_text": ""},
        ], rules)
        self.assertIn("TOO_FAST", results[0]["qa_warnings"])
        self.assertIn("TOO_LONG", results[0]["qa_warnings"])
        self.assertIn("OVERLAP", results[1]["qa_warnings"])
        self.assertIn("EMPTY_TRANSLATION", results[1]["qa_warnings"])


class GlossaryMemoryTests(unittest.TestCase):
    def test_glossary_protection_restores_preferred_translation(self):
        protected, restore = JobManager._protect_terms("Use FastAPI with OpenAI", [
            {"source_term": "FastAPI", "preferred_translation": "FastAPI", "do_not_translate": True, "case_sensitive": False},
            {"source_term": "OpenAI", "preferred_translation": "OpenAI Việt Nam", "do_not_translate": False, "case_sensitive": True},
        ])
        self.assertNotIn("FastAPI", protected)
        self.assertEqual(restore(protected), "Use FastAPI with OpenAI Việt Nam")

    def test_glossary_version_changes_hash_and_memory_roundtrips(self):
        with tempfile.TemporaryDirectory() as directory:
            storage = JobStorage(Path(directory) / "database.sqlite3")
            storage.initialize()
            empty = storage.glossary_hash("en", "vi")
            storage.add_glossary_term("en", "vi", "API", "API", do_not_translate=True)
            current = storage.glossary_hash("en", "vi")
            self.assertNotEqual(empty, current)
            storage.put_translation_memory("key", "en", "vi", "google", "v1", current, "hello", "xin chào")
            self.assertEqual(storage.get_translation_memory("key"), "xin chào")


class SpeakerMetadataTests(unittest.TestCase):
    def test_speaker_label_voice_and_cue_assignment_survive_reopen(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "database.sqlite3"
            storage = JobStorage(path)
            storage.initialize()
            job = storage.create_job(
                signature="speaker-test", video_id="video", video_url="https://example.com/video",
                source_language="zh-TW", target_language="vi", provider="google", auto_transcribe=True,
            )
            storage.upsert_cue(job["id"], 0, 0, 2, "你好", "Xin chào")
            storage.upsert_speaker(job["id"], "SPEAKER_00", "Nữ", "vi-VN-HoaiMyNeural")
            storage.set_cue_speaker(job["id"], 0, "SPEAKER_00")
            reopened = JobStorage(path)
            reopened.initialize()
            self.assertEqual(reopened.get_cues(job["id"])[0]["speaker_id"], "SPEAKER_00")
            self.assertEqual(reopened.list_speakers(job["id"])[0]["label"], "Nữ")
            self.assertEqual(reopened.list_speakers(job["id"])[0]["voice"], "vi-VN-HoaiMyNeural")


class RealtimeV2Tests(unittest.TestCase):
    def test_repeated_prefix_is_removed_for_words_and_full_duplicates(self):
        self.assertEqual(trim_repeated_prefix("hello from the world", "the world today"), "today")
        self.assertEqual(trim_repeated_prefix("你好世界", "世界今天"), "今天")
        self.assertEqual(trim_repeated_prefix("same sentence", "same sentence"), "")

    def test_chunk_dedupe_window_is_ordered_and_bounded(self):
        manager = RealtimeSessionManager()
        session = manager.create({})
        for index in range(300):
            value = str(index)
            session.seen_chunk_ids.add(value)
            session.seen_chunk_order.append(value)
            if len(session.seen_chunk_order) > 256:
                session.seen_chunk_ids.discard(session.seen_chunk_order.popleft())
        self.assertEqual(len(session.seen_chunk_ids), 256)
        self.assertNotIn("0", session.seen_chunk_ids)
        self.assertIn("299", session.seen_chunk_ids)

    def test_stale_client_sequence_is_ignored(self):
        manager = RealtimeSessionManager()
        session = manager.create({})
        session.last_client_sequence = 8
        import asyncio
        result = asyncio.run(manager.process_audio(session, {
            "chunk_id": "late", "client_sequence": 7, "duration": 1, "rms": 0,
        }))
        self.assertIsNone(result)
        self.assertEqual(session.last_client_sequence, 8)
        manager.cleanup(session)

    def test_reconnect_resumes_same_session_until_explicit_cleanup(self):
        manager = RealtimeSessionManager()
        session = manager.create({"source_language": "zh-TW"})
        session.context.append("你好", "Xin chào")
        manager.detach(session)
        resumed = manager.create({"resume_session_id": session.session_id})
        self.assertIs(resumed, session)
        self.assertEqual(resumed.context.snapshot()[-1]["translated"], "Xin chào")
        manager.cleanup(session)
        replacement = manager.create({"resume_session_id": session.session_id})
        self.assertNotEqual(replacement.session_id, session.session_id)
        manager.cleanup(replacement)

    def test_server_source_advances_timeline_and_emits_v2_sequence(self):
        class StubASR:
            def transcribe(self, _path, _language):
                return "hello world.", "en", .98

        class StubProvider:
            def translate_many(self, texts, _source, _target):
                return [f"VI:{text}" for text in texts]

        class TempHandle:
            cleaned = False

            def cleanup(self):
                self.cleaned = True

        manager = RealtimeSessionManager(StubASR())
        session = manager.create({})
        temporary = TempHandle()
        session.pcm_parts = [b"\0\0" * 16000]
        session.last_hypothesis = "hello world."
        with patch.object(manager, "_capture_source_chunk", return_value=(Path("unused.wav"), temporary, 4.0, 6.5)), patch("app.realtime.wave.open") as recording, patch(
            "app.realtime.get_translation_provider", return_value=StubProvider()
        ):
            recording.return_value.__enter__.return_value.readframes.return_value = b"\0\0" * 40000
            message = manager._transcribe_source_chunk(session)
        self.assertEqual(session.timeline_position, 6.5)
        self.assertTrue(temporary.cleaned)
        self.assertEqual(message["protocol_version"], 2)
        self.assertEqual(message["sequence"], 1)
        self.assertEqual(message["start"], 4.0)
        self.assertEqual(message["end"], 6.5)
        manager.cleanup(session)


class MediaDiagnosticsTests(unittest.TestCase):
    def test_extractor_failures_have_actionable_codes(self):
        cases = {
            "This video is private": "PRIVATE_VIDEO",
            "Please sign in and provide cookies": "LOGIN_REQUIRED",
            "Video unavailable in your country": "REGION_BLOCKED",
            "HTTP Error 403 Forbidden": "HTTP_403",
            "Unsupported URL": "UNSUPPORTED_URL",
            "Extractor crashed": "EXTRACTOR_FAILED",
        }
        for detail, expected in cases.items():
            with self.subTest(detail=detail):
                self.assertEqual(classify_extraction_error(detail), expected)


class OptionalBackendAndApiTests(unittest.TestCase):
    def test_missing_whisperx_falls_back_without_crashing(self):
        with patch.dict(os.environ, {"ASR_BACKEND": "whisperx_precision"}), patch(
            "app.asr.importlib.util.find_spec", return_value=None
        ):
            self.assertIsInstance(select_backend(), FasterWhisperBackend)

    def test_capabilities_health_and_old_job_api_remain_available(self):
        with TestClient(app) as client:
            self.assertEqual(client.get("/api/v1/health").status_code, 200)
            capabilities = client.get("/api/v1/capabilities")
            self.assertEqual(capabilities.status_code, 200)
            self.assertIn("stem_separation", capabilities.json())
            response = client.get("/api/v1/jobs?limit=1")
            self.assertEqual(response.status_code, 200)
            self.assertIn("jobs", response.json())


if __name__ == "__main__":
    unittest.main()
