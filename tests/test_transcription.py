import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from yt_dlp.utils import DownloadError

from app.transcription import DownloadedAudio, WhisperYoutubeTranscriber


class DownloadRecorder:
    options: list[dict] = []
    extract_calls = 0
    fail_first = False
    fail_message = "primary client failed"

    def __init__(self, options):
        self.options.append(options)
        self.current_options = options

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def extract_info(self, _url, download):
        self.__class__.extract_calls += 1
        if self.fail_first and self.__class__.extract_calls == 1:
            raise DownloadError(self.fail_message)
        self.assert_download(download)
        audio_path = Path(
            self.current_options["outtmpl"].replace("%(ext)s", "m4a")
        )
        audio_path.write_bytes(b"audio")
        return {
            "duration": 60,
            "is_live": False,
            "requested_downloads": [{"filepath": str(audio_path)}],
        }

    @staticmethod
    def assert_download(download):
        if download is not True:
            raise AssertionError("audio extraction must download in the same call")

    def prepare_filename(self, _info):
        return self.current_options["outtmpl"].replace("%(ext)s", "m4a")


class TranscriptionTests(unittest.TestCase):
    def setUp(self):
        DownloadRecorder.options = []
        DownloadRecorder.extract_calls = 0
        DownloadRecorder.fail_first = False
        DownloadRecorder.fail_message = "primary client failed"

    def test_audio_download_uses_one_youtube_extraction(self):
        transcriber = WhisperYoutubeTranscriber()
        with tempfile.TemporaryDirectory() as temporary_name:
            with patch("yt_dlp.YoutubeDL", DownloadRecorder):
                downloaded = transcriber._download_audio(
                    "zxm78rcf1EA", Path(temporary_name)
                )

        self.assertEqual(DownloadRecorder.extract_calls, 1)
        self.assertEqual(downloaded.path.name, "audio.m4a")
        self.assertEqual(downloaded.platform, "youtube")
        options = DownloadRecorder.options[0]
        self.assertIn("139/249", options["format"])
        self.assertEqual(
            options["extractor_args"]["youtube"]["player_client"],
            ["android_vr"],
        )
        self.assertTrue(Path(options["ffmpeg_location"]).exists())
        self.assertIn(
            "livestream đang phát",
            options["match_filter"]({"is_live": True}, incomplete=False),
        )

    def test_audio_download_falls_back_to_automatic_client(self):
        DownloadRecorder.fail_first = True
        transcriber = WhisperYoutubeTranscriber()
        with tempfile.TemporaryDirectory() as temporary_name:
            with patch("yt_dlp.YoutubeDL", DownloadRecorder):
                downloaded = transcriber._download_audio(
                    "zxm78rcf1EA", Path(temporary_name)
                )

        self.assertEqual(DownloadRecorder.extract_calls, 2)
        self.assertTrue(downloaded.path.exists() is False)
        self.assertNotIn("extractor_args", DownloadRecorder.options[1])

    def test_youtube_403_tries_next_direct_audio_profile_before_browser(self):
        DownloadRecorder.fail_first = True
        DownloadRecorder.fail_message = "HTTP Error 403: Forbidden"
        transcriber = WhisperYoutubeTranscriber()
        with tempfile.TemporaryDirectory() as temporary_name:
            with patch("yt_dlp.YoutubeDL", DownloadRecorder):
                downloaded = transcriber._download_audio("zxm78rcf1EA", Path(temporary_name))

        self.assertEqual(DownloadRecorder.extract_calls, 2)
        self.assertEqual(downloaded.path.name, "audio.m4a")

    def test_douyin_uses_browser_audio_before_ytdlp(self):
        transcriber = WhisperYoutubeTranscriber()
        with tempfile.TemporaryDirectory() as temporary_name:
            audio_path = Path(temporary_name) / "audio.mp4"
            audio_path.write_bytes(b"audio")
            resolved = SimpleNamespace(path=audio_path, title="Douyin video")
            with (
                patch("yt_dlp.YoutubeDL", DownloadRecorder),
                patch("app.douyin.resolve_douyin_audio", return_value=resolved),
            ):
                downloaded = transcriber._download_audio(
                    "https://www.douyin.com/jingxuan?modal_id=7635097254491251362",
                    Path(temporary_name),
                )

        self.assertEqual(DownloadRecorder.extract_calls, 0)
        self.assertEqual(downloaded.media_id, "7635097254491251362")
        self.assertEqual(downloaded.platform, "douyin")
        self.assertEqual(downloaded.title, "Douyin video")

    def test_transcription_uses_batched_pipeline_and_keeps_timestamps(self):
        captured = {}

        class FakePipeline:
            def __init__(self, model):
                captured["model"] = model

            def transcribe(self, _path, **options):
                captured["options"] = options
                return (
                    [SimpleNamespace(start=1.25, end=3.5, text=" hello ")],
                    SimpleNamespace(
                        duration=10,
                        language="en",
                        language_probability=0.98,
                    ),
                )

        transcriber = WhisperYoutubeTranscriber()
        fake_model = object()

        def fake_download(_video_id, temporary_dir, **_kwargs):
            path = temporary_dir / "audio.m4a"
            path.write_bytes(b"audio")
            return DownloadedAudio(path, "zxm78rcf1EA", "Test video", "youtube")

        with (
            patch.object(transcriber, "_download_audio", side_effect=fake_download),
            patch.object(transcriber, "_get_model", return_value=fake_model),
            patch("faster_whisper.BatchedInferencePipeline", FakePipeline),
        ):
            result = transcriber.transcribe("zxm78rcf1EA", "auto")

        self.assertEqual(captured["model"], fake_model)
        self.assertEqual(captured["options"]["batch_size"], 4)
        self.assertFalse(captured["options"]["without_timestamps"])
        self.assertEqual(result.segments[0].start, 1.25)
        self.assertEqual(result.segments[0].duration, 2.25)

    def test_transcription_retries_without_vad_when_speech_filter_is_empty(self):
        class FakeModel:
            def __init__(self):
                self.calls = []

            def transcribe(self, _path, **options):
                self.calls.append(options)
                info = SimpleNamespace(
                    duration=10,
                    language="zh",
                    language_probability=0.95,
                )
                if options["vad_filter"]:
                    return [], info
                return [SimpleNamespace(start=0.5, end=2.0, text=" 你好 ")], info

        transcriber = WhisperYoutubeTranscriber()
        transcriber.batch_size = 1
        fake_model = FakeModel()

        def fake_download(_video_id, temporary_dir, **_kwargs):
            path = temporary_dir / "audio.mp4"
            path.write_bytes(b"audio")
            return DownloadedAudio(path, "7635097254491251362", None, "douyin")

        with (
            patch.object(transcriber, "_download_audio", side_effect=fake_download),
            patch.object(transcriber, "_get_model", return_value=fake_model),
        ):
            result = transcriber.transcribe(
                "https://www.douyin.com/video/7635097254491251362", "auto"
            )

        self.assertEqual([call["vad_filter"] for call in fake_model.calls], [True, False])
        self.assertEqual(result.segments[0].text, "你好")


if __name__ == "__main__":
    unittest.main()
