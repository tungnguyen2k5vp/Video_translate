import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.subtitles import SubtitleService, SubtitleServiceError
from app.transcription import TranscribedSegment, TranscriptionResult


class FakeTranscript:
    def __init__(
        self,
        language_code,
        language,
        snippets,
        *,
        generated=False,
        translated_snippets=None,
    ):
        self.language_code = language_code
        self.language = language
        self.is_generated = generated
        self.is_translatable = translated_snippets is not None
        self.translation_languages = (
            [{"language_code": "vi", "language": "Vietnamese"}]
            if self.is_translatable
            else []
        )
        self._snippets = snippets
        self._translated_snippets = translated_snippets

    def fetch(self):
        return self._snippets

    def translate(self, language_code):
        if language_code != "vi" or self._translated_snippets is None:
            raise RuntimeError("translation unavailable")
        return FakeTranscript(
            "vi",
            "Vietnamese",
            self._translated_snippets,
        )


class FakeYoutubeApi:
    def __init__(self, transcripts):
        self.transcripts = transcripts

    def list(self, _video_id):
        return self.transcripts


class BrokenYoutubeApi:
    def list(self, _video_id):
        raise RuntimeError("captions disabled")


class FakeTranscriber:
    def transcribe(self, _video_id, _requested_language):
        return TranscriptionResult(
            language_code="en",
            language_probability=0.99,
            segments=[TranscribedSegment(0.0, 2.5, "Hello from audio")],
        )


class FakeTranslationProvider:
    name = "google"

    def translate_many(self, texts, _source_language, _target_language="vi"):
        return ["Xin chào từ âm thanh" for _ in texts]


def snippet(text, start=0.0, duration=2.0):
    return SimpleNamespace(text=text, start=start, duration=duration)


class SubtitleServiceTests(unittest.TestCase):
    def test_prefers_manual_english_and_translates_to_vietnamese(self):
        generated_chinese = FakeTranscript(
            "zh-Hans",
            "Chinese",
            [snippet("你好")],
            generated=True,
            translated_snippets=[snippet("Xin chào")],
        )
        manual_english = FakeTranscript(
            "en",
            "English",
            [snippet("Hello &amp; welcome")],
            translated_snippets=[snippet("Xin chào và chào mừng")],
        )
        service = SubtitleService()
        service.youtube = FakeYoutubeApi([generated_chinese, manual_english])

        response = service.build_subtitles(
            "https://youtu.be/dQw4w9WgXcQ",
            "auto",
            "youtube",
        )

        self.assertEqual(response.source_language, "en")
        self.assertEqual(response.translation_provider, "youtube")
        self.assertEqual(response.cues[0].original_text, "Hello & welcome")
        self.assertEqual(response.cues[0].translated_text, "Xin chào và chào mừng")

    def test_reports_available_languages_when_requested_source_is_missing(self):
        service = SubtitleService()
        service.youtube = FakeYoutubeApi(
            [FakeTranscript("ja", "Japanese", [snippet("こんにちは")])]
        )

        with self.assertRaises(SubtitleServiceError) as context:
            service.build_subtitles(
                "https://youtu.be/dQw4w9WgXcQ",
                "zh",
                "youtube",
                False,
            )

        self.assertEqual(context.exception.code, "source_language_unavailable")
        self.assertEqual(
            context.exception.details["available_languages"][0]["code"],
            "ja",
        )

    @patch("app.subtitles.get_translation_provider", return_value=FakeTranslationProvider())
    def test_transcribes_audio_when_captions_are_unavailable(self, _provider):
        service = SubtitleService()
        service.youtube = BrokenYoutubeApi()
        service.transcriber = FakeTranscriber()

        response = service.build_subtitles(
            "https://youtu.be/dQw4w9WgXcQ",
            "auto",
            "auto",
            True,
        )

        self.assertEqual(response.source_kind, "whisper")
        self.assertEqual(response.source_language, "en")
        self.assertEqual(response.cues[0].translated_text, "Xin chào từ âm thanh")

    def test_can_disable_audio_fallback(self):
        service = SubtitleService()
        service.youtube = BrokenYoutubeApi()

        with self.assertRaises(SubtitleServiceError) as context:
            service.build_subtitles(
                "https://youtu.be/dQw4w9WgXcQ",
                "auto",
                "auto",
                False,
            )

        self.assertEqual(context.exception.code, "transcript_list_failed")


if __name__ == "__main__":
    unittest.main()
