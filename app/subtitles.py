import html
import re
from dataclasses import dataclass
from functools import lru_cache

from youtube_transcript_api import YouTubeTranscriptApi

from app.asr import select_backend

from app.models import SubtitleCue, SubtitleResponse
from app.taiwanese_mandarin import (
    canonical_target_language,
    is_taiwanese_mandarin_target,
)
from app.translation import (
    TranslationError,
    get_translation_provider,
    iflytek_is_configured,
    lara_is_configured,
)
from app.transcription import TranscriptionError, WhisperYoutubeTranscriber
from app.utils import parse_video_source


class SubtitleServiceError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details


@dataclass(frozen=True)
class SourceTranscript:
    transcript: object
    language_code: str
    language_name: str
    is_generated: bool


class SubtitleService:
    preferred_auto_languages = ("en", "zh")

    def __init__(self) -> None:
        self.youtube = YouTubeTranscriptApi()
        self.transcriber = select_backend()

    @lru_cache(maxsize=16)
    def build_subtitles(
        self,
        video_url: str,
        source_language: str = "auto",
        translation_provider: str = "auto",
        auto_transcribe: bool = True,
        target_language: str = "vi",
    ) -> SubtitleResponse:
        try:
            source_reference = parse_video_source(video_url)
        except ValueError as exc:
            raise SubtitleServiceError("invalid_video_url", str(exc)) from exc

        if source_reference.platform != "youtube":
            if not auto_transcribe:
                raise SubtitleServiceError(
                    "audio_fallback_disabled",
                    "Nguồn video này cần nhận dạng từ audio nhưng tùy chọn nghe audio đang tắt.",
                )
            return self._build_from_audio(
                source_reference.url,
                source_language,
                translation_provider,
                SubtitleServiceError(
                    "source_has_no_caption_api",
                    f"Nguồn {source_reference.platform} được nhận dạng trực tiếp từ audio.",
                ),
                target_language,
            )

        video_id = source_reference.youtube_video_id
        assert video_id is not None

        try:
            source = self._find_source(video_id, source_language)
            original = list(source.transcript.fetch())
        except SubtitleServiceError as exc:
            if not auto_transcribe:
                raise
            return self._build_from_audio(
                video_id,
                source_language,
                translation_provider,
                exc,
                target_language,
            )
        except Exception as exc:
            transcript_error = SubtitleServiceError(
                "transcript_fetch_failed",
                "Không thể tải nội dung phụ đề từ YouTube.",
            )
            if not auto_transcribe:
                raise transcript_error from exc
            return self._build_from_audio(
                video_id,
                source_language,
                translation_provider,
                transcript_error,
                target_language,
            )

        original_texts = [self._clean_text(item.text) for item in original]
        translated_texts, provider = self._translate(
            source,
            original_texts,
            translation_provider,
            target_language,
        )
        cues = [
            SubtitleCue(
                start=max(0.0, float(item.start)),
                duration=max(0.2, float(item.duration)),
                original_text=original_texts[index],
                translated_text=translated_texts[index],
            )
            for index, item in enumerate(original)
        ]
        return SubtitleResponse(
            video_id=video_id,
            source_language=source.language_code,
            source_language_name=source.language_name,
            is_generated=source.is_generated,
            source_kind="youtube_captions",
            translation_provider=provider,
            cues=cues,
        )

    def _build_from_audio(
        self,
        media_source: str,
        requested_language: str,
        requested_provider: str,
        transcript_error: SubtitleServiceError,
        target_language: str = "vi",
    ) -> SubtitleResponse:
        try:
            result = self.transcriber.transcribe(media_source, requested_language)
        except TranscriptionError as exc:
            raise SubtitleServiceError(
                "audio_transcription_failed",
                "Video không có phụ đề và tool cũng không thể tạo phụ đề từ âm thanh.",
                {
                    "transcript_error": transcript_error.message,
                    "transcription_error": str(exc),
                },
            ) from exc

        source_code = self._base_language(result.language_code)
        original_texts = [self._clean_text(item.text) for item in result.segments]
        if source_code == target_language:
            translated_texts = original_texts
            provider_name = "original"
        else:
            provider_name = requested_provider
            if provider_name in {"auto", "youtube"}:
                provider_name = self._automatic_provider()
            try:
                provider = get_translation_provider(provider_name)
                translated_texts = provider.translate_many(
                    original_texts,
                    source_code,
                    target_language,
                )
                provider_name = provider.name
            except TranslationError as exc:
                raise SubtitleServiceError(
                    "translation_failed",
                    "Đã nhận dạng được lời nói nhưng không thể dịch sang tiếng Việt.",
                    {"provider": provider_name, "reason": str(exc)},
                ) from exc

        language_names = {"en": "English", "zh": "Chinese", "vi": "Vietnamese"}
        cues = [
            SubtitleCue(
                start=item.start,
                duration=item.duration,
                original_text=original_texts[index],
                translated_text=translated_texts[index],
            )
            for index, item in enumerate(result.segments)
        ]
        return SubtitleResponse(
            video_id=result.media_id or media_source,
            source_language=source_code,
            source_language_name=language_names.get(source_code, result.language_code),
            is_generated=True,
            source_kind="whisper",
            translation_provider=provider_name,
            cues=cues,
        )

    def _find_source(self, video_id: str, requested_language: str) -> SourceTranscript:
        try:
            available = list(self.youtube.list(video_id))
        except Exception as exc:
            raise SubtitleServiceError(
                "transcript_list_failed",
                "Không lấy được danh sách phụ đề. Video có thể tắt phụ đề, riêng tư hoặc YouTube đang chặn yêu cầu.",
            ) from exc

        if not available:
            raise SubtitleServiceError(
                "no_transcript",
                "Video không có phụ đề khả dụng.",
            )

        if requested_language == "auto":
            candidates = [
                transcript
                for transcript in available
                if self._base_language(transcript.language_code)
                in self.preferred_auto_languages
            ]
            if not candidates:
                candidates = available
        else:
            candidates = [
                transcript
                for transcript in available
                if (
                    transcript.language_code.lower().replace("_", "-") == requested_language.lower()
                    if requested_language in {"zh-CN", "zh-TW"}
                    else self._base_language(transcript.language_code) == requested_language
                )
            ]
            if not candidates:
                languages = [
                    {"code": item.language_code, "name": item.language}
                    for item in available
                ]
                raise SubtitleServiceError(
                    "source_language_unavailable",
                    "Video không có phụ đề ở ngôn ngữ đã chọn.",
                    {"available_languages": languages},
                )

        def priority(item):
            base = self._base_language(item.language_code)
            language_rank = (
                self.preferred_auto_languages.index(base)
                if base in self.preferred_auto_languages
                else len(self.preferred_auto_languages)
            )
            return (language_rank, bool(item.is_generated))

        chosen = sorted(candidates, key=priority)[0]
        return SourceTranscript(
            transcript=chosen,
            language_code=chosen.language_code,
            language_name=chosen.language,
            is_generated=bool(chosen.is_generated),
        )

    def _translate(
        self,
        source: SourceTranscript,
        original_texts: list[str],
        requested_provider: str,
        target_language: str = "vi",
    ) -> tuple[list[str], str]:
        if self._base_language(source.language_code) == target_language:
            return original_texts, "original"

        taiwan_target = is_taiwanese_mandarin_target(target_language)
        if requested_provider in {"auto", "youtube"} and not taiwan_target:
            try:
                if not self._youtube_supports_language(
                    source.transcript,
                    target_language,
                ):
                    raise TranslationError("YouTube không hỗ trợ dịch phụ đề này sang tiếng Việt.")
                translated = list(source.transcript.translate(target_language).fetch())
                translated_texts = [self._clean_text(item.text) for item in translated]
                if len(translated_texts) != len(original_texts):
                    raise TranslationError("Số đoạn phụ đề dịch từ YouTube không khớp.")
                return translated_texts, "youtube"
            except Exception as exc:
                if requested_provider == "youtube":
                    raise SubtitleServiceError(
                        "youtube_translation_failed",
                        "YouTube không thể tự dịch phụ đề này sang tiếng Việt.",
                        {"reason": str(exc)},
                    ) from exc

        provider_name = requested_provider
        if provider_name == "youtube" and taiwan_target:
            provider_name = "auto"
        if provider_name == "auto":
            provider_name = self._automatic_provider()
        try:
            provider = get_translation_provider(provider_name)
            return (
                provider.translate_many(
                    original_texts,
                    self._base_language(source.language_code),
                    target_language,
                ),
                provider.name,
            )
        except TranslationError as exc:
            raise SubtitleServiceError(
                "translation_failed",
                f"Không thể dịch phụ đề sang {canonical_target_language(target_language)}.",
                {"provider": provider_name, "reason": str(exc)},
            ) from exc

    @staticmethod
    def _youtube_supports_language(transcript, target_language: str = "vi") -> bool:
        if not transcript.is_translatable:
            return False
        target_language = canonical_target_language(target_language)
        for language in transcript.translation_languages:
            code = (
                language.get("language_code")
                if isinstance(language, dict)
                else getattr(language, "language_code", "")
            )
            if code == target_language:
                return True
        return False

    @staticmethod
    def _base_language(language_code: str) -> str:
        normalized = language_code.lower().replace("_", "-")
        if normalized.startswith(("zh", "yue")):
            return "zh"
        return normalized.split("-")[0]

    @staticmethod
    def _clean_text(value: str) -> str:
        without_tags = re.sub(r"<[^>]+>", "", value)
        return " ".join(html.unescape(without_tags).split())

    @staticmethod
    def _automatic_provider() -> str:
        return "auto"
