import threading
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.jobs import JobManager
from app.storage import JobStorage
from app.subtitles import SubtitleServiceError
from app.transcription import LiveStreamNotSupported


class LiveStreamErrorTests(unittest.TestCase):
    def test_live_stream_error_is_not_reported_as_generic_audio_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            storage = JobStorage(Path(temporary) / "jobs.sqlite3")
            storage.initialize()
            manager = JobManager(storage)
            job = storage.create_job(
                signature="live-error-test", video_id="live-test", video_url="https://youtube.com/watch?v=live-test",
                source_language="auto", target_language="vi", provider="auto", auto_transcribe=True,
            )
            with patch.object(manager.subtitle_service.transcriber, "transcribe", side_effect=LiveStreamNotSupported("live")):
                with self.assertRaises(SubtitleServiceError) as raised:
                    manager._transcribe_audio(
                        job["id"], job, "cache", Exception("no captions"), threading.Event(),
                    )
            self.assertEqual(raised.exception.code, "live_stream_not_supported")
