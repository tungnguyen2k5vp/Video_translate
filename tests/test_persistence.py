import tempfile
import unittest
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.media import VideoExporter, VideoPreviewer, cues_to_srt, cues_to_vtt
from app.storage import JobStorage, stable_hash


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temporary.name) / "jobs.sqlite3"
        self.storage = JobStorage(self.database_path)
        self.storage.initialize()

    def tearDown(self):
        self.temporary.cleanup()

    def test_job_and_cues_survive_new_storage_instance(self):
        job = self.storage.create_job(
            signature="signature",
            video_id="dQw4w9WgXcQ",
            video_url="https://youtu.be/dQw4w9WgXcQ",
            source_language="en",
            target_language="vi",
            provider="google",
            auto_transcribe=True,
        )
        self.storage.upsert_cue(job["id"], 0, 0, 2, "Hello", "Xin chào")

        reopened = JobStorage(self.database_path)
        reopened.initialize()

        self.assertEqual(reopened.get_job(job["id"])["video_id"], "dQw4w9WgXcQ")
        self.assertEqual(reopened.get_cues(job["id"])[0]["translated_text"], "Xin chào")

    def test_recover_marks_running_job_as_paused(self):
        job = self.storage.create_job(
            signature="signature",
            video_id="dQw4w9WgXcQ",
            video_url="https://youtu.be/dQw4w9WgXcQ",
            source_language="auto",
            target_language="vi",
            provider="auto",
            auto_transcribe=True,
        )
        self.storage.update_job(job["id"], status="RUNNING", step="TRANSLATING")
        self.storage.recover_interrupted_jobs()
        recovered = self.storage.get_job(job["id"])
        self.assertEqual(recovered["status"], "PAUSED")
        self.assertEqual(recovered["error_code"], "server_restarted")

    def test_translation_cache_uses_stable_key(self):
        key = stable_hash("Hello", "en", "vi", "google", "model")
        self.storage.put_translation_cache(
            key, stable_hash("Hello"), "en", "vi", "google", "model", "Xin chào"
        )
        self.assertEqual(self.storage.get_translation_cache(key), "Xin chào")

    def test_soft_deleted_job_moves_to_trash_and_can_be_restored(self):
        job = self.storage.create_job(
            signature="archive-me",
            video_id="dQw4w9WgXcQ",
            video_url="https://youtu.be/dQw4w9WgXcQ",
            source_language="en",
            target_language="vi",
            provider="google",
            auto_transcribe=True,
        )

        self.storage.soft_delete_job(job["id"])
        self.assertEqual(self.storage.list_jobs(), [])
        self.assertEqual(self.storage.list_jobs(deleted=True)[0]["id"], job["id"])
        self.assertIsNone(self.storage.find_reusable_job("archive-me"))

        self.storage.restore_job(job["id"])
        self.assertEqual(self.storage.list_jobs()[0]["id"], job["id"])
        self.assertIsNotNone(self.storage.find_reusable_job("archive-me"))


class SubtitleFormatTests(unittest.TestCase):
    def test_exports_srt_and_vtt_with_timestamps(self):
        cues = [
            {
                "cue_index": 0,
                "start": 1.25,
                "duration": 2.5,
                "original_text": "Hello",
                "translated_text": "Xin chào",
            }
        ]
        self.assertIn("00:00:01,250 --> 00:00:03,750", cues_to_srt(cues))
        self.assertIn("00:00:01.250 --> 00:00:03.750", cues_to_vtt(cues))

    def test_ffmpeg_runtime_can_burn_vietnamese_subtitles(self):
        with tempfile.TemporaryDirectory() as temporary_name:
            directory = Path(temporary_name)
            storage = JobStorage(directory / "export.sqlite3")
            storage.initialize()
            exporter = VideoExporter(storage)
            ffmpeg = exporter._find_ffmpeg()
            source = directory / "source.mp4"
            subtitle = directory / "subtitle.srt"
            output = directory / "subtitled.mp4"
            subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=black:s=320x180:d=1",
                    "-pix_fmt",
                    "yuv420p",
                    str(source),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            cues = [
                {
                    "cue_index": 0,
                    "start": 0,
                    "duration": 0.8,
                    "original_text": "Hello",
                    "translated_text": "Xin chào thế giới",
                }
            ]
            subtitle.write_text(cues_to_srt(cues), encoding="utf-8-sig")
            exporter._burn_subtitles(ffmpeg, source, subtitle, output, cues, "test")
            self.assertTrue(output.exists())
            self.assertGreater(output.stat().st_size, 0)

    def test_douyin_export_muxes_browser_video_and_audio(self):
        with tempfile.TemporaryDirectory() as temporary_name:
            directory = Path(temporary_name)
            storage = JobStorage(directory / "export.sqlite3")
            storage.initialize()
            exporter = VideoExporter(storage)
            ffmpeg = exporter._find_ffmpeg()
            video = directory / "video.mp4"
            audio = directory / "audio.mp4"
            subprocess.run(
                [
                    ffmpeg, "-y", "-f", "lavfi", "-i", "color=c=black:s=160x90:d=1",
                    "-an", "-c:v", "libx264", str(video),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            subprocess.run(
                [
                    ffmpeg, "-y", "-f", "lavfi", "-i", "sine=frequency=440:d=1",
                    "-vn", "-c:a", "aac", str(audio),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            job = storage.create_job(
                signature="douyin-preview",
                video_id="7635097254491251362",
                video_url="https://www.douyin.com/video/7635097254491251362",
                source_language="zh",
                target_language="vi",
                provider="google",
                auto_transcribe=True,
                source_platform="douyin",
            )
            with patch(
                "app.douyin.resolve_douyin_audio",
                return_value=SimpleNamespace(path=audio, video_path=video),
            ):
                merged = exporter._download_douyin_video(
                    "7635097254491251362", directory, ffmpeg, job["id"]
                )

            self.assertTrue(merged.exists())
            self.assertGreater(merged.stat().st_size, 0)

    def test_douyin_preview_muxes_without_burning_subtitles(self):
        with tempfile.TemporaryDirectory() as temporary_name:
            directory = Path(temporary_name)
            storage = JobStorage(directory / "preview.sqlite3")
            storage.initialize()
            previewer = VideoPreviewer(storage)
            ffmpeg = VideoExporter._find_ffmpeg()
            video = directory / "video.mp4"
            audio = directory / "audio.mp4"
            subprocess.run(
                [ffmpeg, "-y", "-f", "lavfi", "-i", "color=c=black:s=160x90:d=1", "-an", "-c:v", "libx264", str(video)],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            subprocess.run(
                [ffmpeg, "-y", "-f", "lavfi", "-i", "sine=frequency=440:d=1", "-vn", "-c:a", "aac", str(audio)],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            job = storage.create_job(
                signature="douyin-inline-preview",
                video_id="7635097254491251362",
                video_url="https://www.douyin.com/video/7635097254491251362",
                source_language="zh", target_language="vi", provider="google",
                auto_transcribe=True, source_platform="douyin",
            )
            with patch(
                "app.douyin.resolve_douyin_audio",
                return_value=SimpleNamespace(path=audio, video_path=video),
            ):
                merged = previewer._download_douyin_streams(
                    "7635097254491251362", directory, job["id"]
                )

            self.assertTrue(merged.exists())
            self.assertGreater(merged.stat().st_size, 0)

    def test_export_publish_stages_file_on_destination_drive(self):
        source = Path("C:/temp/subtitled.mp4")
        destination = Path("D:/exports/job.mp4")
        with (
            patch("app.media.shutil.copy2") as copy_file,
            patch("app.media.os.replace") as replace_file,
        ):
            VideoExporter._publish_export(source, destination)

        copy_file.assert_called_once_with(source, Path("D:/exports/job.tmp"))
        replace_file.assert_called_once_with(
            Path("D:/exports/job.tmp"), destination
        )


if __name__ == "__main__":
    unittest.main()
