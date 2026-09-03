import asyncio
import base64
import sys
import unittest
from unittest.mock import patch

from app.realtime import ContextBuffer, LiveSourceEnded, RealtimeSessionManager, detect_language


class StubRealtimeManager(RealtimeSessionManager):
    def __init__(self):
        super().__init__()
        self.calls = 0

    def _transcribe_translate(self, session, _raw, start, end):
        self.calls += 1
        return {"type": "final", "segment_id": f"stub-{self.calls}", "start": start, "end": end}


class StubLiveSourceManager(RealtimeSessionManager):
    def _transcribe_source_chunk(self, session):
        session.stop_event.set()
        return {"type": "final", "segment_id": "live-1", "source_text": "hello", "translated_text": "xin chào"}


class RealtimeUnitTests(unittest.TestCase):
    def test_context_buffer_keeps_only_final_bounded_history(self):
        context = ContextBuffer(limit=2)
        context.append("one", "một")
        context.append("two", "hai")
        context.append("three", "ba")
        self.assertEqual(context.snapshot(), [
            {"source": "two", "translated": "hai"},
            {"source": "three", "translated": "ba"},
        ])
        context.clear()
        self.assertEqual(context.snapshot(), [])

    def test_language_router_distinguishes_english_chinese_and_taiwan_markers(self):
        self.assertEqual(detect_language("Where are you going?")[0], "en")
        self.assertEqual(detect_language("你現在要去哪裡？")[0], "zh-TW")
        self.assertEqual(detect_language("你现在要去哪里？")[0], "zh")
        self.assertEqual(detect_language("xin chào")[0], "unknown")

    def test_vad_and_chunk_ids_prevent_silence_and_duplicate_processing(self):
        manager = StubRealtimeManager()
        session = manager.create({"source_language": "auto"})
        silence = asyncio.run(manager.process_audio(session, {
            "chunk_id": "silence-1", "duration": 1.2, "rms": 0.001,
        }))
        self.assertEqual(silence["state"], "listening")
        encoded = base64.b64encode(b"not-real-audio-but-valid-base64").decode()
        first = asyncio.run(manager.process_audio(session, {
            "chunk_id": "speech-1", "audio": encoded, "duration": 1.2, "rms": 0.2, "start": 4, "end": 5.2,
        }))
        duplicate = asyncio.run(manager.process_audio(session, {
            "chunk_id": "speech-1", "audio": encoded, "duration": 1.2, "rms": 0.2, "start": 4, "end": 5.2,
        }))
        self.assertEqual(first["segment_id"], "stub-1")
        self.assertIsNone(duplicate)
        self.assertEqual(manager.calls, 1)

    def test_seek_reset_clears_context_and_duplicate_window(self):
        manager = StubRealtimeManager()
        session = manager.create({})
        session.context.append("hello", "xin chào")
        session.seen_chunk_ids.add("old")
        session.reset()
        self.assertFalse(session.context.snapshot())
        self.assertFalse(session.seen_chunk_ids)

    def test_server_source_streams_short_chunks_without_offline_job_pipeline(self):
        manager = StubLiveSourceManager()
        session = manager.create({"capture_mode": "server-source", "video_url": "https://example.com/live"})
        events = []

        async def emit(event):
            events.append(event)

        asyncio.run(manager.stream_source(session, emit))
        self.assertEqual(session.capture_mode, "server-source")
        self.assertEqual(session.source_url, "https://example.com/live")
        self.assertEqual(events[0]["state"], "connecting")
        self.assertEqual(events[-1]["segment_id"], "live-1")

    def test_completed_broadcast_is_rejected_before_ffmpeg_waits(self):
        class FakeYoutubeDL:
            def __init__(self, _options): pass
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def extract_info(self, *_args, **_kwargs):
                return {"live_status": "post_live", "was_live": True, "formats": []}

        manager = RealtimeSessionManager()
        with patch.dict(sys.modules, {"yt_dlp": type("FakeModule", (), {"YoutubeDL": FakeYoutubeDL})}):
            with self.assertRaises(LiveSourceEnded):
                manager._resolve_source_audio("https://example.com/ended-live")
