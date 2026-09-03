import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.jobs import JobManager
from app.models import JobCreateRequest
from app.storage import JobStorage
from app.subtitles import SourceTranscript, SubtitleService, SubtitleServiceError
from app.transcription import TranscribedSegment, TranscriptionResult


class FakeTranslatedTranscript:
    def __init__(self, snippets):
        self._snippets = snippets

    def fetch(self):
        return self._snippets


class FakeTranscript(FakeTranslatedTranscript):
    is_translatable = True
    translation_languages = [{"language_code": "vi"}]

    def translate(self, language):
        self.translation_languages = [{"language_code": language}]
        translated = [
            SimpleNamespace(text="Xin chào", start=item.start, duration=item.duration)
            for item in self._snippets
        ]
        return FakeTranslatedTranscript(translated)


class FakeSubtitleService:
    _base_language = staticmethod(SubtitleService._base_language)
    _clean_text = staticmethod(SubtitleService._clean_text)
    _youtube_supports_language = staticmethod(SubtitleService._youtube_supports_language)

    def __init__(self):
        snippets = [SimpleNamespace(text="Hello", start=0.0, duration=1.5)]
        self.source = SourceTranscript(FakeTranscript(snippets), "en", "English", False)

    def _find_source(self, _video_id, _language):
        return self.source


class AudioOnlySubtitleService(FakeSubtitleService):
    def __init__(self):
        super().__init__()
        self.find_calls = 0
        self.transcriber = self

    def _find_source(self, _video_id, _language):
        self.find_calls += 1
        raise SubtitleServiceError("no_transcript", "No captions")

    def transcribe(self, *_args, **_kwargs):
        return TranscriptionResult(
            language_code="vi",
            language_probability=0.99,
            segments=[TranscribedSegment(0.0, 1.5, "Xin chào")],
        )


class TaiwanRoutingTranscript(FakeTranscript):
    def __init__(self, snippets):
        super().__init__(snippets)
        self.translate_calls = 0

    def translate(self, language):
        self.translate_calls += 1
        return super().translate(language)


class TaiwanRoutingProvider:
    name = "google"
    model = "test-zh-tw"

    def __init__(self):
        self.calls = 0

    def translate_many(self, texts, _source_language, _target_language):
        self.calls += 1
        return ["影片" for _ in texts]


class JobPipelineTests(unittest.TestCase):
    def test_different_douyin_video_ids_do_not_reuse_one_job(self):
        with tempfile.TemporaryDirectory() as temporary_name:
            storage = JobStorage(Path(temporary_name) / "pipeline.sqlite3")
            storage.initialize()
            manager = JobManager(storage)
            manager._submit = lambda _job_id: None

            base_request = {
                "source_language": "auto",
                "target_language": "vi",
                "translation_provider": "auto",
                "auto_transcribe": True,
            }
            first, first_reused = manager.create(JobCreateRequest(
                video_url="https://www.douyin.com/jingxuan/sports?modal_id=7652664561425812777",
                **base_request,
            ))
            second, second_reused = manager.create(JobCreateRequest(
                video_url="https://www.douyin.com/jingxuan?modal_id=7635097254491251362",
                **base_request,
            ))

            self.assertFalse(first_reused)
            self.assertFalse(second_reused)
            self.assertNotEqual(first["id"], second["id"])
            self.assertNotEqual(first["video_id"], second["video_id"])

    def test_job_completes_and_persists_incremental_cues(self):
        with tempfile.TemporaryDirectory() as temporary_name:
            storage = JobStorage(Path(temporary_name) / "pipeline.sqlite3")
            storage.initialize()
            manager = JobManager(storage)
            manager.subtitle_service = FakeSubtitleService()
            request = JobCreateRequest(
                video_url="https://youtu.be/dQw4w9WgXcQ",
                source_language="en",
                target_language="vi",
                translation_provider="youtube",
                auto_transcribe=True,
            )
            job, reused = manager.create(request)
            self.assertFalse(reused)
            deadline = time.monotonic() + 5
            while storage.get_job(job["id"])["status"] not in {
                "COMPLETED",
                "FAILED",
            }:
                if time.monotonic() >= deadline:
                    self.fail("Pipeline did not finish within five seconds")
                time.sleep(0.02)

            completed = storage.get_job(job["id"])
            cues = storage.get_cues(job["id"])
            self.assertEqual(completed["status"], "COMPLETED")
            self.assertEqual(completed["progress"], 100)
            self.assertEqual(cues[0]["original_text"], "Hello")
            self.assertEqual(cues[0]["translated_text"], "Xin chào")

            reused_job, reused = manager.create(request)
            self.assertTrue(reused)
            self.assertEqual(reused_job["id"], job["id"])

    def test_missing_captions_switches_to_audio_without_retries(self):
        with tempfile.TemporaryDirectory() as temporary_name:
            storage = JobStorage(Path(temporary_name) / "pipeline.sqlite3")
            storage.initialize()
            manager = JobManager(storage)
            service = AudioOnlySubtitleService()
            manager.subtitle_service = service
            request = JobCreateRequest(
                video_url="https://youtu.be/zxm78rcf1EA",
                source_language="auto",
                target_language="vi",
                translation_provider="auto",
                auto_transcribe=True,
            )
            job, _ = manager.create(request)
            deadline = time.monotonic() + 5
            while storage.get_job(job["id"])["status"] not in {
                "COMPLETED",
                "FAILED",
            }:
                if time.monotonic() >= deadline:
                    self.fail("Pipeline did not finish within five seconds")
                time.sleep(0.02)

            completed = storage.get_job(job["id"])
            self.assertEqual(completed["status"], "COMPLETED")
            self.assertEqual(completed["source_kind"], "whisper")
            self.assertEqual(service.find_calls, 1)

    def test_tiktok_source_skips_youtube_caption_api(self):
        with tempfile.TemporaryDirectory() as temporary_name:
            storage = JobStorage(Path(temporary_name) / "pipeline.sqlite3")
            storage.initialize()
            manager = JobManager(storage)
            service = AudioOnlySubtitleService()
            manager.subtitle_service = service
            request = JobCreateRequest(
                video_url="https://www.tiktok.com/@demo/video/123456789",
                source_language="auto",
                target_language="vi",
                translation_provider="auto",
                auto_transcribe=True,
            )
            job, _ = manager.create(request)
            deadline = time.monotonic() + 5
            while storage.get_job(job["id"])["status"] not in {"COMPLETED", "FAILED"}:
                if time.monotonic() >= deadline:
                    self.fail("Pipeline did not finish within five seconds")
                time.sleep(0.02)

            completed = storage.get_job(job["id"])
            self.assertEqual(completed["status"], "COMPLETED")
            self.assertEqual(completed["source_platform"], "tiktok")
            self.assertEqual(completed["source_kind"], "whisper")
            self.assertEqual(service.find_calls, 0)

    def test_zh_tw_bypasses_youtube_auto_translate_for_contextual_provider(self):
        with tempfile.TemporaryDirectory() as temporary_name:
            storage = JobStorage(Path(temporary_name) / "pipeline.sqlite3")
            storage.initialize()
            manager = JobManager(storage)
            manager._submit = lambda _job_id: None
            request = JobCreateRequest(
                video_url="https://youtu.be/dQw4w9WgXcQ",
                source_language="zh",
                target_language="zh-TW",
                translation_provider="auto",
                auto_transcribe=True,
            )
            job, _ = manager.create(request)
            storage.update_job(
                job["id"],
                source_language="zh",
                source_kind="youtube_captions",
                source_platform="youtube",
            )
            storage.upsert_cue(job["id"], 0, 0, 1, "視頻軟件", "")
            source = SourceTranscript(
                TaiwanRoutingTranscript([SimpleNamespace(text="視頻軟件", start=0, duration=1)]),
                "zh",
                "Chinese",
                False,
            )
            provider = TaiwanRoutingProvider()

            with patch("app.jobs.get_translation_provider", return_value=provider):
                manager._translate(
                    job["id"],
                    storage.get_job(job["id"]),
                    storage.get_cues(job["id"]),
                    source,
                    threading.Event(),
                    time.monotonic(),
                )

            self.assertEqual(source.transcript.translate_calls, 0)
            self.assertGreater(provider.calls, 0)
            self.assertEqual(storage.get_cues(job["id"])[0]["translated_text"], "影片")


if __name__ == "__main__":
    unittest.main()
