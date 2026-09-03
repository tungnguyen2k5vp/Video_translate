"""Realtime audio-to-Vietnamese subtitle service for the optional live mode.

The service intentionally sits beside the durable offline pipeline.  It accepts
short, self-contained WebM/Opus blobs over a WebSocket, applies a light VAD
gate, invokes Faster-Whisper on final speech chunks, keeps a bounded dialogue
context, then streams translated subtitle events back to the browser.
"""

from __future__ import annotations

import asyncio
import base64
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from app.dubbing import EdgeTTSProvider
from app.media import VideoExporter
from app.transcription import TranscriptionError, WhisperYoutubeTranscriber
from app.translation import (
    TranslationError,
    get_translation_provider,
    iflytek_is_configured,
    lara_is_configured,
)


REALTIME_OUTPUT_DIR = Path(__file__).resolve().parents[1] / "data" / "realtime"
_TRADITIONAL_MARKERS = frozenset("這裡個們說為與臺灣麼還讓會學後時")
_CHINESE_RE = re.compile(r"[\u3400-\u9fff]")
_LATIN_RE = re.compile(r"[A-Za-z]")
_VIETNAMESE_MARKER_RE = re.compile(r"[ăâđêôơưàáảãạằắẳẵặầấẩẫậèéẻẽẹềếểễệìíỉĩịòóỏõọồốổỗộờớởỡợùúủũụừứửữựỳýỷỹỵ]", re.I)


class StreamingASRProvider(Protocol):
    """Adapter boundary for a future cloud or dedicated streaming ASR."""

    def transcribe(self, path: Path, language: str) -> tuple[str, str, float]: ...


class LiveSourceError(TranscriptionError):
    """A recoverable error while sampling a remote live source."""


class LiveSourceEnded(LiveSourceError):
    """The link is a completed broadcast and belongs to the offline pipeline."""


class FasterWhisperChunkProvider:
    name = "faster-whisper-chunk"

    def __init__(self) -> None:
        self.transcriber = WhisperYoutubeTranscriber()

    def transcribe(self, path: Path, language: str) -> tuple[str, str, float]:
        model = self.transcriber._get_model()  # Reuse the project's lazy model cache.
        requested = language if language in {"en", "zh"} else None
        try:
            segments, info = model.transcribe(
                str(path), language=requested, beam_size=max(1, int(os.getenv("REALTIME_WHISPER_BEAM_SIZE", "1"))),
                vad_filter=True, vad_parameters={"min_silence_duration_ms": 250},
                condition_on_previous_text=False, without_timestamps=True,
            )
            text = " ".join(" ".join(segment.text.split()) for segment in segments).strip()
        except Exception as exc:
            raise TranscriptionError(f"Không thể nhận dạng đoạn âm thanh trực tiếp: {exc}") from exc
        return text, str(getattr(info, "language", None) or language or "unknown"), float(getattr(info, "language_probability", 0.0) or 0.0)


class ContextBuffer:
    """Bounded recent final utterances; never stores partial ASR text."""

    def __init__(self, limit: int | None = None) -> None:
        self.limit = max(1, int(limit or os.getenv("REALTIME_CONTEXT_SEGMENTS", "8")))
        self._items: deque[dict[str, str]] = deque(maxlen=self.limit)

    def append(self, source: str, translated: str) -> None:
        self._items.append({"source": source, "translated": translated})

    def snapshot(self) -> list[dict[str, str]]:
        return list(self._items)

    def clear(self) -> None:
        self._items.clear()


def detect_language(text: str, requested: str = "auto") -> tuple[str, float]:
    if requested in {"en", "zh", "zh-TW", "taiwanese_hokkien"}:
        return requested, 1.0
    if _CHINESE_RE.search(text):
        traditional = sum(char in _TRADITIONAL_MARKERS for char in text)
        return ("zh-TW" if traditional else "zh"), (0.82 if traditional else 0.78)
    if _VIETNAMESE_MARKER_RE.search(text):
        return "unknown", 0.4
    if _LATIN_RE.search(text):
        return "en", 0.72
    return "unknown", 0.15


def choose_translation_provider(requested: str) -> str:
    if requested != "auto":
        return requested
    if lara_is_configured():
        return "lara"
    return "iflytek" if iflytek_is_configured() else "google"


@dataclass
class RealtimeSession:
    session_id: str
    source_language: str = "auto"
    target_language: str = "vi"
    translation_provider: str = "auto"
    latency_mode: str = "balanced"
    enable_tts: bool = False
    context: ContextBuffer = field(default_factory=ContextBuffer)
    paused: bool = False
    sequence: int = 0
    silence_seconds: float = 0.0
    seen_chunk_ids: set[str] = field(default_factory=set)
    source_url: str | None = None
    capture_mode: str = "browser"
    timeline_position: float = 0.0
    audio_source: dict[str, Any] | None = None
    stop_event: threading.Event = field(default_factory=threading.Event, repr=False)

    @property
    def output_dir(self) -> Path:
        path = REALTIME_OUTPUT_DIR / self.session_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def reset(self, position: float | None = None) -> None:
        self.context.clear()
        self.silence_seconds = 0.0
        self.seen_chunk_ids.clear()
        if position is not None:
            self.timeline_position = max(0.0, position)


class RealtimeSessionManager:
    """Owns ephemeral sessions and keeps per-connection work bounded."""

    def __init__(self, asr_provider: StreamingASRProvider | None = None) -> None:
        self.asr_provider = asr_provider or FasterWhisperChunkProvider()
        self.max_chunk_bytes = max(32_768, int(os.getenv("REALTIME_MAX_CHUNK_BYTES", str(3 * 1024 * 1024))))
        self.vad_threshold = max(0.001, float(os.getenv("REALTIME_VAD_THRESHOLD", "0.015")))
        self.max_pending = max(1, int(os.getenv("REALTIME_MAX_PENDING_AUDIO", "2")))

    def create(self, payload: dict[str, Any]) -> RealtimeSession:
        return RealtimeSession(
            session_id=str(uuid.uuid4()),
            source_language=str(payload.get("source_language") or "auto"),
            target_language=str(payload.get("target_language") or "vi"),
            translation_provider=str(payload.get("translation_provider") or "auto"),
            latency_mode=str(payload.get("latency_mode") or "balanced"),
            enable_tts=bool(payload.get("enable_tts")),
            context=ContextBuffer(int(payload.get("context_segments") or os.getenv("REALTIME_CONTEXT_SEGMENTS", "8"))),
            source_url=str(payload.get("video_url") or "").strip() or None,
            capture_mode=str(payload.get("capture_mode") or "browser"),
        )

    async def process_audio(self, session: RealtimeSession, payload: dict[str, Any]) -> dict[str, Any] | None:
        if session.paused:
            return None
        chunk_id = str(payload.get("chunk_id") or "")
        if not chunk_id or chunk_id in session.seen_chunk_ids:
            return None
        session.seen_chunk_ids.add(chunk_id)
        # A small bounded dedupe window prevents reconnect retries from growing forever.
        if len(session.seen_chunk_ids) > 256:
            session.seen_chunk_ids = set(list(session.seen_chunk_ids)[-128:])
        duration = max(0.0, min(10.0, float(payload.get("duration") or 0)))
        rms = max(0.0, float(payload.get("rms") or 0.0))
        if rms < self.vad_threshold:
            session.silence_seconds += duration
            return {"type": "status", "state": "listening", "detail": "Đang nghe…"}
        session.silence_seconds = 0.0
        encoded = payload.get("audio")
        if not isinstance(encoded, str):
            raise ValueError("Thiếu dữ liệu audio cho phiên trực tiếp.")
        try:
            raw = base64.b64decode(encoded, validate=True)
        except ValueError as exc:
            raise ValueError("Dữ liệu audio trực tiếp không hợp lệ.") from exc
        if not raw or len(raw) > self.max_chunk_bytes:
            raise ValueError("Đoạn audio trực tiếp vượt giới hạn cho phép.")
        start = max(0.0, float(payload.get("start") or 0.0))
        end = max(start + 0.1, float(payload.get("end") or start + duration))
        return await asyncio.to_thread(self._transcribe_translate, session, raw, start, end)

    def _transcribe_translate(self, session: RealtimeSession, raw: bytes, start: float, end: float) -> dict[str, Any] | None:
        with tempfile.TemporaryDirectory(prefix="vietsub-live-") as temporary:
            source = Path(temporary) / "chunk.webm"
            wav = Path(temporary) / "chunk.wav"
            source.write_bytes(raw)
            ffmpeg = VideoExporter._find_ffmpeg()
            result = shutil.which(ffmpeg) or ffmpeg
            conversion = subprocess.run(
                [result, "-y", "-loglevel", "error", "-i", str(source), "-ac", "1", "-ar", "16000", str(wav)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=max(8, int(os.getenv("REALTIME_ASR_TIMEOUT_SECONDS", "25"))),
            )
            if conversion.returncode != 0 or not wav.exists():
                raise TranscriptionError("Không thể chuẩn hóa audio trực tiếp cho Whisper.")
            text, asr_language, asr_confidence = self.asr_provider.transcribe(wav, session.source_language)
        if not text:
            return {"type": "status", "state": "listening", "detail": "Chưa phát hiện câu nói hoàn chỉnh."}
        language, language_confidence = detect_language(text, session.source_language)
        if language == "unknown":
            language, language_confidence = asr_language, asr_confidence
        provider_name = choose_translation_provider(session.translation_provider)
        provider = get_translation_provider(provider_name)
        try:
            translated = provider.translate_many([text], "zh" if str(language).startswith("zh") else language, session.target_language)[0]
        except (TranslationError, IndexError) as exc:
            raise TranslationError(f"Không thể dịch đoạn trực tiếp: {exc}") from exc
        session.sequence += 1
        segment_id = f"{session.session_id[:8]}-{session.sequence}"
        session.context.append(text, translated)
        message: dict[str, Any] = {
            "type": "final",
            "segment_id": segment_id,
            "start": start,
            "end": end,
            "source_text": text,
            "translated_text": translated,
            "language": language,
            "language_confidence": round(language_confidence, 3),
            "context_size": len(session.context.snapshot()),
        }
        if session.enable_tts:
            output = session.output_dir / f"{segment_id}.mp3"
            try:
                EdgeTTSProvider().synthesize(translated, output, "vi-VN-HoaiMyNeural", 1.0)
                message["tts_url"] = f"/api/v1/realtime/{session.session_id}/audio/{segment_id}.mp3"
            except Exception as exc:  # TTS is optional: preserve live subtitles.
                message["tts_error"] = str(exc)
        return message

    def _source_chunk_seconds(self, latency_mode: str) -> float:
        defaults = {"fast": 2.5, "balanced": 3.5, "accurate": 5.0}
        try:
            configured = float(os.getenv("REALTIME_SOURCE_CHUNK_SECONDS", "0"))
        except ValueError:
            configured = 0.0
        return min(15.0, max(2.0, configured)) if configured else defaults.get(latency_mode, 6.0)

    def _resolve_source_audio(self, source_url: str) -> dict[str, Any]:
        """Resolve a playable audio URL without downloading the whole live video."""
        try:
            from yt_dlp import YoutubeDL
        except ImportError as exc:  # pragma: no cover - declared in requirements
            raise LiveSourceError("Thiếu yt-dlp để nhận audio trực tiếp.") from exc
        options: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "skip_download": True,
            "format": "bestaudio/best",
            "socket_timeout": max(5, int(os.getenv("REALTIME_SOURCE_TIMEOUT_SECONDS", "10"))),
        }
        ffmpeg = VideoExporter._find_ffmpeg()
        if ffmpeg:
            options["ffmpeg_location"] = ffmpeg
        try:
            with YoutubeDL(options) as downloader:
                info = downloader.extract_info(source_url, download=False)
        except Exception as exc:
            raise LiveSourceError(f"Không lấy được thông tin audio trực tiếp: {exc}") from exc
        if not isinstance(info, dict):
            raise LiveSourceError("Nguồn trực tiếp không trả về thông tin audio hợp lệ.")
        live_status = str(info.get("live_status") or "")
        if live_status in {"post_live", "was_live"} or info.get("was_live"):
            raise LiveSourceEnded("Buổi livestream này đã kết thúc. Hãy chuyển sang “Dịch video có sẵn” để xử lý đầy đủ và lưu phụ đề.")
        if live_status not in {"is_live", "is_upcoming"} and not info.get("is_live"):
            raise LiveSourceEnded("Đây không phải nguồn đang phát trực tiếp. Hãy dùng “Dịch video có sẵn” để dịch video này.")
        formats = [
            item for item in (info.get("formats") or [])
            if item.get("url") and item.get("acodec") not in {None, "none"}
        ]
        # YouTube live HLS usually multiplexes audio and video. Prefer the smallest
        # valid rendition so the live path never downloads an unnecessary 720p/1080p stream.
        formats.sort(key=lambda item: (
            item.get("protocol") not in {"m3u8", "m3u8_native"},
            item.get("height") or 9_999,
            item.get("tbr") or item.get("abr") or 9_999,
        ))
        audio_url = formats[0]["url"] if formats else info.get("url")
        if not audio_url:
            raise LiveSourceError("Không tìm thấy audio có thể phát từ nguồn trực tiếp này.")
        return {
            "url": str(audio_url),
            "headers": {str(key): str(value) for key, value in (info.get("http_headers") or {}).items()},
        }

    def _capture_source_chunk(self, session: RealtimeSession):
        if not session.source_url:
            raise LiveSourceError("Thiếu liên kết video cho phiên dịch trực tiếp.")
        source = session.audio_source or self._resolve_source_audio(session.source_url)
        session.audio_source = source
        ffmpeg = VideoExporter._find_ffmpeg()
        if not ffmpeg:
            raise LiveSourceError("Không tìm thấy FFmpeg để lấy audio trực tiếp.")
        temporary = tempfile.TemporaryDirectory(prefix="vietsub-live-source-")
        output = Path(temporary.name) / "source.wav"
        command = [
            str(shutil.which(str(ffmpeg)) or ffmpeg), "-y", "-nostdin", "-loglevel", "error",
            "-fflags", "nobuffer", "-flags", "low_delay", "-analyzeduration", "0", "-probesize", "32",
        ]
        headers = source.get("headers") or {}
        if headers:
            command.extend(["-headers", "".join(f"{key}: {value}\r\n" for key, value in headers.items())])
        audio_url = str(source["url"])
        if ".m3u8" in audio_url or "manifest" in audio_url:
            command.extend(["-live_start_index", "-1"])
        chunk_seconds = self._source_chunk_seconds(session.latency_mode)
        command.extend(["-i", audio_url, "-t", str(chunk_seconds), "-vn", "-ac", "1", "-ar", "16000", str(output)])
        timeout = max(chunk_seconds + 7, float(os.getenv("REALTIME_SOURCE_FFMPEG_TIMEOUT_SECONDS", "14")))
        try:
            result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            temporary.cleanup()
            raise LiveSourceError("Nguồn trực tiếp chưa trả audio kịp thời.") from exc
        if result.returncode != 0 or not output.exists() or output.stat().st_size < 1024:
            temporary.cleanup()
            detail = (result.stderr or "ffmpeg không lấy được audio").strip().splitlines()[-1]
            raise LiveSourceError(f"Không lấy được đoạn audio trực tiếp: {detail}")
        start = max(0.0, session.timeline_position)
        return output, temporary, start, start + chunk_seconds

    def _transcribe_source_chunk(self, session: RealtimeSession) -> dict[str, Any] | None:
        wav, temporary, start, end = self._capture_source_chunk(session)
        try:
            text, asr_language, asr_confidence = self.asr_provider.transcribe(wav, session.source_language)
        finally:
            temporary.cleanup()
        if not text:
            return {"type": "status", "state": "listening", "detail": "Đang nghe audio trực tiếp…"}
        language, language_confidence = detect_language(text, session.source_language)
        if language == "unknown":
            language, language_confidence = asr_language, asr_confidence
        provider = get_translation_provider(choose_translation_provider(session.translation_provider))
        try:
            translated = provider.translate_many([text], "zh" if str(language).startswith("zh") else language, session.target_language)[0]
        except (TranslationError, IndexError) as exc:
            raise TranslationError(f"Không thể dịch đoạn trực tiếp: {exc}") from exc
        session.sequence += 1
        segment_id = f"{session.session_id[:8]}-{session.sequence}"
        session.context.append(text, translated)
        message: dict[str, Any] = {
            "type": "final", "segment_id": segment_id, "start": start, "end": end,
            "source_text": text, "translated_text": translated, "language": language,
            "language_confidence": round(language_confidence, 3),
            "context_size": len(session.context.snapshot()),
        }
        if session.enable_tts:
            output = session.output_dir / f"{segment_id}.mp3"
            try:
                EdgeTTSProvider().synthesize(translated, output, "vi-VN-HoaiMyNeural", 1.0)
                message["tts_url"] = f"/api/v1/realtime/{session.session_id}/audio/{segment_id}.mp3"
            except Exception as exc:
                message["tts_error"] = str(exc)
        return message

    async def stream_source(self, session: RealtimeSession, emit) -> None:
        """Continuously sample a remote source in bounded audio chunks."""
        failures = 0
        max_failures = max(1, int(os.getenv("REALTIME_SOURCE_MAX_RETRIES", "3")))
        await emit({"type": "status", "state": "connecting", "detail": "Đang kết nối audio trực tiếp…"})
        while not session.stop_event.is_set():
            if session.paused:
                await asyncio.sleep(0.2)
                continue
            try:
                await emit({"type": "partial", "text": "Đang nhận audio trực tiếp…"})
                result = await asyncio.to_thread(self._transcribe_source_chunk, session)
                failures = 0
                if result:
                    await emit(result)
            except LiveSourceEnded as exc:
                await emit({"type": "error", "code": "live_source_ended", "message": str(exc)})
                return
            except (LiveSourceError, TranscriptionError, TranslationError) as exc:
                failures += 1
                session.audio_source = None
                if failures >= max_failures:
                    await emit({"type": "error", "code": "live_source_unavailable", "message": f"Không thể duy trì audio trực tiếp sau {failures} lần thử: {exc}"})
                    return
                await emit({"type": "status", "state": "reconnecting", "detail": f"Đang kết nối lại audio trực tiếp ({failures}/{max_failures})…"})
                await asyncio.sleep(min(5.0, 0.6 * (2 ** failures)))
            except Exception:
                await emit({"type": "error", "code": "live_source_failed", "message": "Không thể xử lý audio trực tiếp. Hãy kiểm tra nguồn đang phát rồi thử lại."})
                return

    def cleanup(self, session: RealtimeSession) -> None:
        session.stop_event.set()
        shutil.rmtree(REALTIME_OUTPUT_DIR / session.session_id, ignore_errors=True)
