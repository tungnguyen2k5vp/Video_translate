"""ASR backend selection. Optional precision models load only when selected."""

from __future__ import annotations

import importlib.util
import os
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Callable, Protocol

from app.transcription import (
    TranscribedSegment,
    TranscriptionError,
    TranscriptionResult,
    WhisperYoutubeTranscriber,
)


class TranscriptionBackend(Protocol):
    name: str
    supports_word_timestamps: bool
    supports_diarization: bool
    supports_gpu: bool

    def transcribe(
        self, source_url: str, requested_language: str, *,
        progress_callback: Callable[[float], None] | None = None,
        segment_callback: Callable[[TranscribedSegment], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> TranscriptionResult: ...

    def capabilities(self) -> dict[str, object]: ...


class FasterWhisperBackend(WhisperYoutubeTranscriber):
    name = "faster_whisper"
    supports_word_timestamps = True
    supports_diarization = False
    supports_gpu = True

    def capabilities(self) -> dict[str, object]:
        return {
            "name": self.name,
            "available": importlib.util.find_spec("faster_whisper") is not None,
            "model": self.model_name,
            "device": self.device,
            "word_timestamps": self.supports_word_timestamps,
            "diarization": self.supports_diarization,
        }


class WhisperXPrecisionBackend:
    name = "whisperx_precision"
    supports_word_timestamps = True
    supports_diarization = True
    supports_gpu = True

    def __init__(self) -> None:
        self.downloader = WhisperYoutubeTranscriber()
        self.model_name = os.getenv("WHISPERX_MODEL", self.downloader.model_name)
        self.device = os.getenv("WHISPER_DEVICE", "cpu")
        self.compute_type = os.getenv("WHISPER_COMPUTE_TYPE", "int8")

    def capabilities(self) -> dict[str, object]:
        installed = importlib.util.find_spec("whisperx") is not None
        token = bool(os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACE_TOKEN"))
        return {
            "name": self.name,
            "available": installed,
            "model": self.model_name,
            "device": self.device,
            "word_timestamps": installed,
            "diarization": installed and token,
            "requires": [] if installed else ["pip install whisperx"],
            "diarization_requires": [] if token else ["HF_TOKEN and model agreement"],
        }

    def transcribe(
        self, source_url: str, requested_language: str, *,
        progress_callback: Callable[[float], None] | None = None,
        segment_callback: Callable[[TranscribedSegment], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> TranscriptionResult:
        if importlib.util.find_spec("whisperx") is None:
            raise TranscriptionError("WhisperX is optional. Install whisperx to use precision ASR.")
        import whisperx

        with TemporaryDirectory(prefix="vietsub-precision-") as directory:
            downloaded = self.downloader._download_audio(
                source_url, Path(directory), progress_callback=progress_callback,
                cancel_event=cancel_event,
            )
            if cancel_event and cancel_event.is_set():
                raise TranscriptionError("ASR cancelled")
            audio = whisperx.load_audio(str(downloaded.path))
            model = whisperx.load_model(self.model_name, self.device, compute_type=self.compute_type)
            result = model.transcribe(
                audio,
                batch_size=max(1, int(os.getenv("ASR_BATCH_SIZE", "4"))),
                language=requested_language if requested_language in {"en", "zh"} else None,
            )
            language = str(result.get("language") or requested_language or "unknown")
            try:
                aligner, metadata = whisperx.load_align_model(language_code=language, device=self.device)
                result = whisperx.align(result["segments"], aligner, metadata, audio, self.device)
            except Exception:
                # Some language-specific alignment models are unavailable. Keep
                # the unaligned transcript rather than failing the entire job.
                pass
            if os.getenv("ENABLE_DIARIZATION", "false").lower() in {"1", "true", "yes"}:
                token = os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACE_TOKEN")
                if token:
                    from whisperx.diarize import DiarizationPipeline
                    diarization = DiarizationPipeline(token=token, device=self.device)
                    result = whisperx.assign_word_speakers(diarization(audio), result)
            segments: list[TranscribedSegment] = []
            for item in result.get("segments", []):
                if cancel_event and cancel_event.is_set():
                    raise TranscriptionError("ASR cancelled")
                words = tuple(
                    {"start": float(word.get("start", item["start"])),
                     "end": float(word.get("end", item["end"])),
                     "word": str(word.get("word") or "").strip()}
                    for word in item.get("words", [])
                )
                segment = TranscribedSegment(
                    start=float(item["start"]),
                    duration=max(0.2, float(item["end"]) - float(item["start"])),
                    text=str(item.get("text") or "").strip(),
                    words=words,
                    speaker_id=item.get("speaker"),
                )
                if segment.text:
                    segments.append(segment)
                    if segment_callback:
                        segment_callback(segment)
            if not segments:
                raise TranscriptionError("No speech detected in media.")
            if progress_callback:
                progress_callback(1.0)
            return TranscriptionResult(
                language_code=language, language_probability=0.0,
                segments=segments, media_id=downloaded.media_id,
                title=downloaded.title, platform=downloaded.platform,
            )


def select_backend() -> TranscriptionBackend:
    requested = os.getenv("ASR_BACKEND", "auto").strip().lower()
    if requested == "whisperx_precision":
        backend = WhisperXPrecisionBackend()
        if not backend.capabilities()["available"]:
            return FasterWhisperBackend()
        return backend
    if requested not in {"auto", "faster_whisper"}:
        raise TranscriptionError(f"Unsupported ASR backend: {requested}")
    return FasterWhisperBackend()
