from typing import Literal

from pydantic import BaseModel, Field, HttpUrl, field_validator

from app.taiwanese_mandarin import canonical_target_language


class SubtitleRequest(BaseModel):
    video_url: HttpUrl
    source_language: Literal["auto", "en", "zh", "zh-CN", "zh-TW"] = "auto"
    target_language: Literal["vi", "en", "zh", "zh-CN", "zh-TW"] = "vi"
    translation_provider: Literal["auto", "youtube", "google", "iflytek", "lara", "contextual", "gemini", "groq", "azure", "local"] = "auto"
    auto_transcribe: bool = True

    @field_validator("target_language", mode="before")
    @classmethod
    def normalize_taiwanese_mandarin_alias(cls, value: str) -> str:
        return canonical_target_language(value)


class SubtitleCue(BaseModel):
    start: float = Field(ge=0)
    duration: float = Field(gt=0)
    original_text: str
    translated_text: str


class SubtitleResponse(BaseModel):
    video_id: str
    source_language: str
    source_language_name: str
    is_generated: bool
    source_kind: Literal["youtube_captions", "whisper"] = "youtube_captions"
    translation_provider: str
    cues: list[SubtitleCue]


class JobCreateRequest(SubtitleRequest):
    quality_profile: Literal["fast", "balanced", "accurate"] = "balanced"


class CueTranslationUpdateRequest(BaseModel):
    translated_text: str = Field(min_length=1, max_length=4000)
    locked: bool = True


class JobActionResponse(BaseModel):
    job_id: str
    status: str
    reused: bool = False


class DubbingCreateRequest(BaseModel):
    voice: Literal["vi-VN-HoaiMyNeural", "vi-VN-NamMinhNeural"] = "vi-VN-HoaiMyNeural"
    rate: float = Field(default=1.0, ge=0.75, le=1.30)
    voice_volume: float = Field(default=1.0, ge=0.0, le=1.5)
    preserve_background: bool = True
    original_voice_volume: float = Field(default=0.60, ge=0.0, le=1.0)
    include_subtitles: bool = True
    mode: Literal["mix", "background_only", "ai_background", "replace", "voice_only"] = "mix"


class DubbingActionResponse(BaseModel):
    dubbing_id: str
    status: str
    reused: bool = False


class ApiError(BaseModel):
    code: str
    message: str
    details: dict | None = None


class CueTimingUpdateRequest(BaseModel):
    start: float = Field(ge=0, allow_inf_nan=False)
    duration: float = Field(gt=0, allow_inf_nan=False)


class CueSplitRequest(BaseModel):
    split_time: float = Field(ge=0, allow_inf_nan=False)
    first_original: str = ""
    second_original: str = ""
    first_translated: str = ""
    second_translated: str = ""


class CueRetranslateResponse(BaseModel):
    job_id: str
    cue_index: int
    current_translated: str
    suggested_translated: str
    provider: str


class BookmarkCreateRequest(BaseModel):
    timestamp: float = Field(ge=0)
    label: str = Field(min_length=1, max_length=120)
    note: str = Field(default="", max_length=500)


class SavedPhraseCreateRequest(BaseModel):
    source_text: str = Field(min_length=1, max_length=1000)
    translated_text: str = Field(min_length=1, max_length=1000)
    job_id: str | None = None
    timestamp: float | None = None
    note: str = Field(default="", max_length=500)

