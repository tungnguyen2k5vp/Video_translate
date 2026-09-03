import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from app.dubbing import DubbingService, TimelineAligner, TimelineSegment, normalize_speech_text
from app.media import VideoExporter, cues_to_srt
from app.models import DubbingCreateRequest
from app.storage import JobStorage


class DubbingUnitTests(unittest.TestCase):
    def test_speech_normalization_leaves_subtitle_source_untouched(self):
        source = "<b>Xem API tại https://example.com/docs</b> [nhạc]"
        self.assertEqual(normalize_speech_text(source), "Xem A P I tại")
        self.assertEqual(source, "<b>Xem API tại https://example.com/docs</b> [nhạc]")

    def test_timing_aligner_prevents_overlapping_voices_without_trimming(self):
        aligned = TimelineAligner(max_speed_up=1.25, gap_seconds=0.03).align([
            TimelineSegment(0, 0, 1, "Một", Path("one.mp3"), 3.0),
            TimelineSegment(1, 1.1, 1, "Hai", Path("two.mp3"), 1.0),
        ])
        self.assertEqual(aligned[0].tempo, 1.25)
        self.assertAlmostEqual(aligned[0].scheduled_duration, 2.4)
        self.assertGreaterEqual(aligned[1].scheduled_start, aligned[0].scheduled_start + aligned[0].scheduled_duration + 0.03)
        self.assertAlmostEqual(aligned[1].scheduled_duration, 1.0)

    def test_dubbing_reuses_same_subtitles_and_settings_without_retranslation(self):
        with tempfile.TemporaryDirectory() as temporary_name:
            storage = JobStorage(Path(temporary_name) / "dubbing.sqlite3")
            storage.initialize()
            source = storage.create_job(
                signature="source", video_id="abc123", video_url="https://youtube.com/watch?v=abc123",
                source_language="en", target_language="vi", provider="google", auto_transcribe=True,
            )
            storage.update_job(source["id"], status="COMPLETED", step="COMPLETED")
            storage.upsert_cue(source["id"], 0, 0, 1.5, "Hello", "Xin chào")
            service = DubbingService(storage)
            service._submit = lambda _id: None
            request = DubbingCreateRequest()
            first, reused = service.start(source["id"], request)
            second, reused_again = service.start(source["id"], request)
            self.assertFalse(reused)
            self.assertTrue(reused_again)
            self.assertEqual(first["id"], second["id"])

    def test_web_playback_is_ready_before_source_video_export(self):
        class ToneTTS:
            name = "test-tone"

            def synthesize(self, _text, output_path, _voice, _rate):
                ffmpeg = VideoExporter._find_ffmpeg()
                subprocess.run(
                    [ffmpeg, "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=0.35", "-c:a", "libmp3lame", str(output_path)],
                    check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )

        with tempfile.TemporaryDirectory() as temporary_name:
            directory = Path(temporary_name)
            storage = JobStorage(directory / "dubbing.sqlite3")
            storage.initialize()
            source = storage.create_job(
                signature="web-ready-source", video_id="abc123", video_url="https://youtube.com/watch?v=abc123",
                source_language="en", target_language="vi", provider="google", auto_transcribe=True,
            )
            storage.update_job(source["id"], status="COMPLETED", step="COMPLETED")
            storage.upsert_cue(source["id"], 0, 0, 1, "Hello", "Xin chào")
            service = DubbingService(storage)
            service.workspace_root = directory / "workspace"
            service.output_dir = directory / "outputs"
            service.cache_dir = directory / "cache"
            for path in (service.workspace_root, service.output_dir, service.cache_dir):
                path.mkdir(exist_ok=True)
            service.provider_factory = ToneTTS
            service._submit = lambda _id: None
            dubbing, _ = service.start(source["id"], DubbingCreateRequest())
            service._run(dubbing["id"], threading.Event())
            completed = storage.get_dubbing_job(dubbing["id"])
            self.assertEqual(completed["status"], "COMPLETED")
            self.assertEqual(completed["stage"], "WEB_READY")
            self.assertEqual(completed["render_status"], "NOT_STARTED")
            self.assertTrue(Path(completed["output_audio_path"]).exists())


class DubbingFfmpegTests(unittest.TestCase):
    def test_builds_voice_track_and_subtitled_dubbed_video(self):
        with tempfile.TemporaryDirectory() as temporary_name:
            directory = Path(temporary_name)
            storage = JobStorage(directory / "dubbing.sqlite3")
            storage.initialize()
            service = DubbingService(storage)
            ffmpeg = VideoExporter._find_ffmpeg()
            source = directory / "source.mp4"
            tone_one = directory / "one.m4a"
            tone_two = directory / "two.m4a"
            for command in (
                [ffmpeg, "-y", "-f", "lavfi", "-i", "color=c=black:s=320x180:d=3", "-f", "lavfi", "-i", "sine=frequency=180:d=3", "-shortest", "-c:v", "libx264", "-c:a", "aac", str(source)],
                [ffmpeg, "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=0.45", "-c:a", "aac", str(tone_one)],
                [ffmpeg, "-y", "-f", "lavfi", "-i", "sine=frequency=660:duration=0.45", "-c:a", "aac", str(tone_two)],
            ):
                subprocess.run(command, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            segments = [
                TimelineSegment(0, 0.1, 0.7, "Xin chào", tone_one, 0.45, scheduled_start=0.1, scheduled_duration=0.45),
                TimelineSegment(1, 1.0, 0.7, "Việt Nam", tone_two, 0.45, scheduled_start=1.0, scheduled_duration=0.45),
            ]
            voice = directory / "voice.m4a"
            service._build_voice_track(ffmpeg, segments, voice, 1.0, threading.Event())
            dubbed = directory / "dubbed.mp4"
            service._render_dubbed_video(
                ffmpeg, source, voice, dubbed,
                {"mode": "mix", "preserve_background": True, "original_voice_volume": 0.15},
                threading.Event(),
            )
            background_dubbed = directory / "background-dubbed.mp4"
            service._render_dubbed_video(
                ffmpeg, source, voice, background_dubbed,
                {"mode": "background_only", "preserve_background": True, "original_voice_volume": 0.15},
                threading.Event(),
            )
            subtitle = directory / "vi.srt"
            subtitle.write_text(cues_to_srt([
                {"cue_index": 0, "start": 0.1, "duration": 0.7, "original_text": "Hello", "translated_text": "Xin chào"}
            ]), encoding="utf-8-sig")
            subtitled = directory / "dubbed-subtitled.mp4"
            service._burn_subtitles(ffmpeg, dubbed, subtitle, subtitled, threading.Event())
            for artifact in (voice, dubbed, background_dubbed, subtitled):
                self.assertTrue(artifact.exists())
                self.assertGreater(artifact.stat().st_size, 0)
