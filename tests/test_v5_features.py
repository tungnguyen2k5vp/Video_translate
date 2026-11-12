import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.main import app
from app.media import VideoExporter, _build_force_style


class SubtitleStyleStudioV5Tests(unittest.TestCase):
    def test_build_force_style_presets(self):
        # Default / classic-cinema
        style_cc = _build_force_style({"preset": "classic-cinema", "fontSize": 20, "fontFamily": "Inter"})
        self.assertIn("FontName=Inter", style_cc)
        self.assertIn("FontSize=20", style_cc)
        self.assertIn("Alignment=2", style_cc)

        # Creator bold with top position
        style_cb = _build_force_style({"preset": "creator-bold", "fontSize": 24, "position": "top", "primaryColor": "#ffff00"})
        self.assertIn("Bold=1", style_cb)
        self.assertIn("Alignment=8", style_cb)  # ASS top-center, matching preview.
        # Yellow #ffff00 in ASS format &H00BBGGRR -> &H0000FFFF
        self.assertIn("&H0000FFFF", style_cb)

        # Vertical shorts
        style_vs = _build_force_style({"preset": "vertical-shorts", "fontSize": 26, "position": "center"})
        self.assertIn("Alignment=5", style_vs)  # ASS center.
        self.assertIn("MarginV=32", style_vs)

    def test_export_video_endpoint_accepts_style_payload(self):
        client = TestClient(app)
        mock_job = {
            "id": "job-test-v5",
            "status": "COMPLETED",
            "export_status": "QUEUED",
            "video_url": "https://example.com/test",
            "video_title": "Test Video",
            "video_author": "Tester",
            "original_language": "en",
            "target_language": "vi",
            "provider": "google",
            "current_step": "export",
            "total_steps": 4,
            "progress_percent": 100,
            "error": None,
            "eta_seconds": 0,
            "created_at": "2026-10-14T00:00:00",
            "updated_at": "2026-10-14T00:00:00",
            "deleted_at": None,
            "video_path": None,
            "audio_path": None,
            "srt_path": None,
            "vtt_path": None,
            "burned_video_path": None,
            "preview_video_path": None,
            "stream_manifest_path": None,
            "dubbing": None,
            "completed_cues": 10,
            "total_cues": 10,
            "download_urls": {"mp4": "/api/v1/jobs/job-test-v5/download/mp4"},
        }
        with patch("app.main.video_exporter.start", return_value=mock_job) as mock_start:
            style_payload = {
                "preset": "youtube-style",
                "fontSize": 22,
                "fontFamily": "Roboto",
                "position": "bottom",
                "primaryColor": "#ffffff",
                "bgOpacity": 75,
            }
            response = client.post("/api/v1/jobs/job-test-v5/export", json=style_payload)
            self.assertEqual(response.status_code, 202)
            mock_start.assert_called_once_with("job-test-v5", style=style_payload)


if __name__ == "__main__":
    unittest.main()
