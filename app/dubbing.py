"""Vietnamese subtitle-to-speech dubbing extension for VietSub Flow."""

from __future__ import annotations

import asyncio
import html
import os
import re
import shutil
import subprocess
import threading
import time
import random
from app.provider_health import ProviderCircuit
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from app.media import VideoExporter, cues_to_srt
from app.models import DubbingCreateRequest
from app.stem_separation import AudioSeparatorBackend
from app.storage import DATA_DIR, JobStorage, stable_hash, utc_now
from app.utils import parse_video_source


class DubbingError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class DubbingCancelled(RuntimeError):
    pass


class TTSProvider(Protocol):
    name: str

    def synthesize(self, text: str, output_path: Path, voice: str, rate: float) -> None: ...
    def list_voices(self) -> dict[str, str]: ...
    def capabilities(self) -> dict[str, object]: ...
    def health_check(self) -> bool: ...


@dataclass(frozen=True)
class TimelineSegment:
    cue_index: int
    start: float
    duration: float
    speech_text: str
    audio_path: Path
    audio_duration: float
    tempo: float = 1.0
    scheduled_start: float = 0.0
    scheduled_duration: float = 0.0


VOICE_OPTIONS = {
    "vi-VN-HoaiMyNeural": "Hoài My · Nữ",
    "vi-VN-NamMinhNeural": "Nam Minh · Nam",
}


def edge_tts_is_available() -> bool:
    try:
        import edge_tts  # noqa: F401
    except ImportError:
        return False
    return True


def normalize_speech_text(value: str) -> str:
    """Create speech-only text without changing the displayed subtitle cue."""
    text = html.unescape(re.sub(r"<[^>]+>", "", str(value or "")))
    text = re.sub(r"https?://\S+|www\.\S+", "", text, flags=re.I)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"\[(?:[^\]\n]{1,80})\]", "", text)
    text = re.sub(r"\*{1,3}|_{1,3}|~{2}", "", text)
    replacements = {
        "ChatGPT": "Chat G P T",
        "YouTube": "YouTube",
        "TikTok": "TikTok",
        "API": "A P I",
        "HTML": "H T M L",
        "CSS": "C S S",
        "GPU": "G P U",
        "CPU": "C P U",
        "USB": "U S B",
        "AI": "A I",
    }
    for source, spoken in replacements.items():
        text = re.sub(rf"(?<![\w-]){re.escape(source)}(?![\w-])", spoken, text)
    return " ".join(text.split())


class EdgeTTSProvider:
    name = "edge-tts"
    health = ProviderCircuit()

    def list_voices(self) -> dict[str, str]:
        return dict(VOICE_OPTIONS)

    def capabilities(self) -> dict[str, object]:
        return {"name": self.name, **self.health.snapshot(), **({"status": "unavailable"} if not edge_tts_is_available() else {}), "available": self.health_check(), "installed": edge_tts_is_available(),
                "voices": self.list_voices(), "rate_range": [0.75, 1.30]}

    def health_check(self) -> bool:
        return edge_tts_is_available() and self.health.snapshot()["available"]

    def synthesize(self, text: str, output_path: Path, voice: str, rate: float) -> None:
        if not edge_tts_is_available():
            raise DubbingError(
                "tts_provider_unavailable",
                "Chưa cài Edge TTS. Hãy cài lại requirements.txt để tạo giọng Việt.",
            )
        if voice not in VOICE_OPTIONS:
            raise DubbingError("invalid_voice", "Giọng đọc tiếng Việt đã chọn không hợp lệ.")
        if self.health.snapshot()["circuit_open"]:
            raise DubbingError("tts_cooldown", "Edge TTS đang tạm ngưng sau lỗi provider; thử lại sau thời gian cooldown.")
        safe_rate = max(0.75, min(1.30, float(rate)))
        percentage = int(round((safe_rate - 1.0) * 100))
        rate_value = f"{percentage:+d}%"

        async def save() -> None:
            import edge_tts

            communicator = edge_tts.Communicate(text, voice=voice, rate=rate_value)
            await asyncio.wait_for(communicator.save(str(temporary)), max(5, float(os.getenv("EDGE_TTS_TIMEOUT_SECONDS", "30"))))

        output_path.parent.mkdir(parents=True, exist_ok=True)
        # Preserve an existing cache file on timeout, rejection or empty output.
        from tempfile import TemporaryDirectory
        with TemporaryDirectory(dir=output_path.parent) as directory:
            temporary = Path(directory) / "speech.mp3"
            attempts = min(3, max(1, int(os.getenv("EDGE_TTS_MAX_ATTEMPTS", "2"))))
            for attempt in range(attempts):
                try:
                    asyncio.run(save())
                    if not temporary.is_file() or not temporary.stat().st_size:
                        raise DubbingError("tts_empty_audio", "TTS không trả về dữ liệu audio.")
                    os.replace(temporary, output_path)
                    self.health.success()
                    return
                except Exception as exc:
                    status = getattr(exc, "status", None)
                    permanent = status in {400, 401, 403, 404}
                    code = f"HTTP_{status}" if status else "tts_empty_audio" if isinstance(exc, DubbingError) else type(exc).__name__
                    self.health.failure(code, 300 if permanent else 60 if status == 429 else 0)
                    if permanent or status == 429 or attempt + 1 == attempts:
                        raise DubbingError("tts_provider_rejected" if permanent else "tts_failed", f"Edge TTS không tạo được audio ({code}). Cache trước đó được giữ.") from exc
                    time.sleep(0.5 * (2 ** attempt) + random.uniform(0, 0.2))


class TimelineAligner:
    """Keeps synthesized segments ordered and avoids simultaneous voices."""

    def __init__(self, max_speed_up: float = 1.25, gap_seconds: float = 0.03) -> None:
        self.max_speed_up = max(1.0, float(max_speed_up))
        self.gap_seconds = max(0.0, float(gap_seconds))

    def align(self, segments: list[TimelineSegment]) -> list[TimelineSegment]:
        aligned: list[TimelineSegment] = []
        previous_end = 0.0
        for position, segment in enumerate(segments):
            next_start = (
                segments[position + 1].start if position + 1 < len(segments) else None
            )
            target_window = max(0.25, segment.duration)
            if next_start is not None and next_start > segment.start:
                target_window = max(0.25, min(target_window, next_start - segment.start))
            needed_tempo = max(1.0, segment.audio_duration / target_window)
            tempo = min(self.max_speed_up, needed_tempo)
            scheduled_duration = segment.audio_duration / tempo
            scheduled_start = max(segment.start, previous_end + self.gap_seconds)
            previous_end = scheduled_start + scheduled_duration
            aligned.append(
                TimelineSegment(
                    **{
                        **segment.__dict__,
                        "tempo": tempo,
                        "scheduled_start": scheduled_start,
                        "scheduled_duration": scheduled_duration,
                    }
                )
            )
        return aligned


class DubbingService:
    def __init__(self, storage: JobStorage) -> None:
        self.storage = storage
        self.workspace_root = DATA_DIR / "dubbing" / "workspaces"
        self.output_dir = DATA_DIR / "dubbing" / "outputs"
        self.cache_dir = DATA_DIR / "dubbing" / "tts-cache"
        for directory in (self.workspace_root, self.output_dir, self.cache_dir):
            directory.mkdir(parents=True, exist_ok=True)
        self.executor = ThreadPoolExecutor(
            max_workers=max(1, int(os.getenv("DUBBING_JOB_CONCURRENCY", "1"))),
            thread_name_prefix="vietsub-dub",
        )
        self._lock = threading.Lock()
        self._futures: dict[str, Future] = {}
        self._export_futures: dict[str, Future] = {}
        self._cancel_events: dict[str, threading.Event] = {}
        self.provider_factory = EdgeTTSProvider

    def start(self, source_job_id: str, request: DubbingCreateRequest) -> tuple[dict[str, Any], bool]:
        source_job = self.storage.get_job(source_job_id)
        if not source_job:
            raise KeyError(source_job_id)
        if source_job["status"] != "COMPLETED":
            raise ValueError("Chỉ có thể lồng tiếng sau khi phụ đề đã dịch hoàn tất.")
        cues = self.storage.get_cues(source_job_id)
        vietnamese_cues = [cue for cue in cues if normalize_speech_text(cue["translated_text"])]
        if not vietnamese_cues:
            raise ValueError("Không tìm thấy nội dung phụ đề tiếng Việt để tạo lồng tiếng.")
        provider = self.provider_factory()
        if request.mode == "ai_background" and not AudioSeparatorBackend().available():
            raise ValueError("AI separation requires ENABLE_AI_STEM_SEPARATION=true and optional audio-separator.")
        speakers = self.storage.list_speakers(source_job_id)
        has_speakers = bool(speakers or any(cue.get("speaker_id") for cue in cues))
        signature = stable_hash(
            # Bump this whenever the resulting speech timing or audio bed
            # changes. TTS fragments are still reused from their own cache.
            "vietsub-dubbing-v2",
            source_job_id,
            [(cue["cue_index"], cue["start"], cue["duration"], cue["translated_text"],
              *([cue.get("speaker_id")] if has_speakers else [])) for cue in cues],
            request.voice, request.rate, request.voice_volume,
            request.preserve_background, request.original_voice_volume,
            request.include_subtitles, request.mode, provider.name,
            *([[(speaker["speaker_id"], speaker["voice"]) for speaker in speakers]] if has_speakers else []),
        )
        reusable = self.storage.find_reusable_dubbing(signature)
        if reusable:
            return reusable, True
        job = self.storage.create_dubbing_job(
            signature=signature,
            source_job_id=source_job_id,
            voice=request.voice,
            rate=request.rate,
            voice_volume=request.voice_volume,
            preserve_background=request.preserve_background,
            original_voice_volume=request.original_voice_volume,
            include_subtitles=request.include_subtitles,
            mode=request.mode,
            provider=provider.name,
        )
        self._submit(job["id"])
        return job, False

    def cancel(self, dubbing_id: str) -> dict[str, Any]:
        job = self._require_dubbing(dubbing_id)
        if job["status"] in {"COMPLETED", "FAILED", "CANCELLED"}:
            return job
        self.storage.request_dubbing_cancel(dubbing_id)
        with self._lock:
            event = self._cancel_events.get(dubbing_id)
        if event:
            event.set()
        return self._require_dubbing(dubbing_id)

    def start_video_export(self, dubbing_id: str) -> dict[str, Any]:
        """Render downloadable MP4s only after the user explicitly requests them."""
        job = self._require_dubbing(dubbing_id)
        audio_path = Path(job["output_audio_path"]) if job.get("output_audio_path") else None
        if job["status"] != "COMPLETED" or not audio_path or not audio_path.exists():
            raise ValueError("Bản lồng tiếng chưa sẵn sàng để xuất video.")
        if job.get("render_status") == "COMPLETED":
            return job
        with self._lock:
            running = self._export_futures.get(dubbing_id)
            if running and not running.done():
                return self._require_dubbing(dubbing_id)
            self.storage.update_dubbing_job(
                dubbing_id, render_status="QUEUED", render_progress=0, render_error=None
            )
            future = self.executor.submit(self._run_video_export, dubbing_id)
            self._export_futures[dubbing_id] = future
            future.add_done_callback(lambda _future: self._forget_export(dubbing_id))
        return self._require_dubbing(dubbing_id)

    def snapshot(self, dubbing: dict[str, Any] | None) -> dict[str, Any] | None:
        if not dubbing:
            return None
        result = dict(dubbing)
        dubbing_id = dubbing["id"]
        result["download_urls"] = {
            "video": f"/api/v1/dubbing/{dubbing_id}/video.mp4",
            "subtitled": f"/api/v1/dubbing/{dubbing_id}/subtitled.mp4",
            "audio": f"/api/v1/dubbing/{dubbing_id}/audio.m4a",
        }
        result["voice_label"] = VOICE_OPTIONS.get(dubbing["voice"], dubbing["voice"])
        return result

    def _submit(self, dubbing_id: str) -> None:
        with self._lock:
            current = self._futures.get(dubbing_id)
            if current and not current.done():
                return
            event = threading.Event()
            self._cancel_events[dubbing_id] = event
            future = self.executor.submit(self._run, dubbing_id, event)
            self._futures[dubbing_id] = future
            future.add_done_callback(lambda _future: self._forget(dubbing_id))

    def _forget(self, dubbing_id: str) -> None:
        with self._lock:
            self._futures.pop(dubbing_id, None)
            self._cancel_events.pop(dubbing_id, None)

    def _forget_export(self, dubbing_id: str) -> None:
        with self._lock:
            self._export_futures.pop(dubbing_id, None)

    def _run(self, dubbing_id: str, cancel_event: threading.Event) -> None:
        workspace = self.workspace_root / dubbing_id
        try:
            job = self._require_dubbing(dubbing_id)
            source_job = self.storage.get_job(job["source_job_id"])
            if not source_job:
                raise DubbingError("source_job_missing", "Không tìm thấy phiên dịch gốc.")
            cues = self.storage.get_cues(source_job["id"])
            if source_job["status"] != "COMPLETED":
                raise DubbingError("subtitle_not_ready", "Phụ đề tiếng Việt chưa hoàn tất.")
            workspace.mkdir(parents=True, exist_ok=True)
            self._update(dubbing_id, "PREPARING", 2, status="RUNNING", started_at=utc_now(), error_code=None, error_message=None)
            self._check_cancelled(dubbing_id, cancel_event)
            speech_cues = [cue for cue in cues if normalize_speech_text(cue["translated_text"])]
            if not speech_cues:
                raise DubbingError("empty_subtitle", "Không tìm thấy nội dung để tạo lồng tiếng.")
            self._update(dubbing_id, "SUBTITLE_READY", 10, total_segments=len(speech_cues))
            ffmpeg = VideoExporter._find_ffmpeg()
            provider = self.provider_factory()
            segments = self._generate_tts_segments(
                dubbing_id, speech_cues, job, provider, ffmpeg, cancel_event
            )
            self._check_cancelled(dubbing_id, cancel_event)
            self._update(dubbing_id, "TTS_ALIGNING", 62)
            aligned = TimelineAligner(
                max_speed_up=float(os.getenv("DUBBING_MAX_SPEED_UP", "1.25"))
            ).align(segments)
            for item in aligned:
                self.storage.upsert_dubbing_segment(
                    dubbing_id, item.cue_index, item.start, item.duration, item.speech_text,
                    job["voice"], job["rate"], audio_path=str(item.audio_path),
                    audio_duration=item.audio_duration, tempo=item.tempo,
                    scheduled_start=item.scheduled_start,
                    scheduled_duration=item.scheduled_duration, status="ALIGNED",
                )
            self._update(dubbing_id, "TTS_ALIGNING", 75, completed_segments=len(aligned))
            voice_track = workspace / "vietnamese-voice.m4a"
            self._update(dubbing_id, "AUDIO_MIXING", 77)
            self._build_voice_track(ffmpeg, aligned, voice_track, float(job["voice_volume"]), cancel_event)
            final_audio = self.output_dir / f"{dubbing_id}-vi.m4a"
            VideoExporter._publish_export(voice_track, final_audio)
            self._update(
                dubbing_id, "WEB_READY", 100, status="COMPLETED",
                output_audio_path=str(final_audio), completed_at=utc_now(), error_code=None,
                error_message=None,
            )
            # This mode needs the source audio to create a local background bed.
            # Keep the fast web path for the normal mix mode, and only download /
            # render media automatically when the user explicitly selected voice
            # reduction.
            if job["mode"] in {"background_only", "ai_background"}:
                self.start_video_export(dubbing_id)
            if os.getenv("DUBBING_KEEP_WORKSPACE", "false").lower() not in {"1", "true", "yes"}:
                shutil.rmtree(workspace, ignore_errors=True)
        except DubbingCancelled:
            current = self.storage.get_dubbing_job(dubbing_id) or {}
            self._update(
                dubbing_id, "CANCELLED", current.get("progress", 0), status="CANCELLED", error_code="dubbing_cancelled",
                error_message="Tác vụ lồng tiếng đã được hủy theo yêu cầu.",
            )
        except DubbingError as exc:
            current = self.storage.get_dubbing_job(dubbing_id) or {}
            self._update(dubbing_id, "FAILED", current.get("progress", 0), status="FAILED", error_code=exc.code, error_message=exc.message)
        except Exception as exc:
            current = self.storage.get_dubbing_job(dubbing_id) or {}
            self._update(
                dubbing_id, "FAILED", current.get("progress", 0), status="FAILED", error_code="dubbing_failed",
                error_message=f"Không thể hoàn tất lồng tiếng: {exc}",
            )

    def _run_video_export(self, dubbing_id: str) -> None:
        """Slow source download/transcoding path, intentionally off the web-play path."""
        workspace = self.workspace_root / f"{dubbing_id}-render"
        cancel_event = threading.Event()
        try:
            job = self._require_dubbing(dubbing_id)
            source_job = self.storage.get_job(job["source_job_id"])
            audio_path = Path(job["output_audio_path"])
            if not source_job or not audio_path.exists():
                raise DubbingError("dubbed_media_missing", "Không tìm thấy audio lồng tiếng để xuất video.")
            workspace.mkdir(parents=True, exist_ok=True)
            self.storage.update_dubbing_job(dubbing_id, render_status="RUNNING", render_progress=8, render_error=None)
            ffmpeg = VideoExporter._find_ffmpeg()
            source_path = self._download_source(source_job, workspace, ffmpeg, dubbing_id, cancel_event)
            self.storage.update_dubbing_job(dubbing_id, render_progress=45)
            dubbed_path = workspace / "dubbed.mp4"
            self._render_dubbed_video(ffmpeg, source_path, audio_path, dubbed_path, job, cancel_event)
            self.storage.update_dubbing_job(dubbing_id, render_progress=72)
            subtitle_path = workspace / "subtitle.srt"
            cues = self.storage.get_cues(source_job["id"])
            subtitle_path.write_text(cues_to_srt(cues), encoding="utf-8-sig")
            subtitled_path = workspace / "dubbed-subtitled.mp4"
            self._burn_subtitles(ffmpeg, dubbed_path, subtitle_path, subtitled_path, cancel_event)
            final_video = self.output_dir / f"{dubbing_id}-dubbed.mp4"
            final_subtitled = self.output_dir / f"{dubbing_id}-dubbed-subtitled.mp4"
            VideoExporter._publish_export(dubbed_path, final_video)
            VideoExporter._publish_export(subtitled_path, final_subtitled)
            self.storage.update_dubbing_job(
                dubbing_id, render_status="COMPLETED", render_progress=100, render_error=None,
                output_video_path=str(final_video), output_subtitled_path=str(final_subtitled),
            )
            # The dubbing itself stayed complete throughout the optional render.
            self._update(dubbing_id, "WEB_READY", 100, status="COMPLETED")
        except Exception as exc:
            self.storage.update_dubbing_job(
                dubbing_id, render_status="FAILED", render_error=str(exc),
            )
            self._update(dubbing_id, "WEB_READY", 100, status="COMPLETED")
        finally:
            if os.getenv("DUBBING_KEEP_WORKSPACE", "false").lower() not in {"1", "true", "yes"}:
                shutil.rmtree(workspace, ignore_errors=True)

    def _generate_tts_segments(
        self, dubbing_id: str, cues: list[dict[str, Any]], job: dict[str, Any],
        provider: TTSProvider, ffmpeg: str, cancel_event: threading.Event,
    ) -> list[TimelineSegment]:
        total = len(cues)
        speaker_voices = {
            speaker["speaker_id"]: speaker["voice"]
            for speaker in self.storage.list_speakers(job["source_job_id"])
            if speaker["voice"] in VOICE_OPTIONS
        }
        workers = max(1, int(os.getenv("DUBBING_TTS_CONCURRENCY", "6")))
        results: dict[int, TimelineSegment] = {}
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="vietsub-tts") as pool:
            futures = {
                pool.submit(self._tts_segment, dubbing_id, cue, job, provider, ffmpeg, cancel_event, speaker_voices): cue
                for cue in cues
            }
            completed = 0
            for future in as_completed(futures):
                self._check_cancelled(dubbing_id, cancel_event)
                item = future.result()
                results[item.cue_index] = item
                completed += 1
                self._update(
                    dubbing_id, "TTS_GENERATING", 10 + completed / max(1, total) * 50,
                    completed_segments=completed, total_segments=total,
                )
        return [results[cue["cue_index"]] for cue in cues]

    def _tts_segment(
        self, dubbing_id: str, cue: dict[str, Any], job: dict[str, Any],
        provider: TTSProvider, ffmpeg: str, cancel_event: threading.Event,
        speaker_voices: dict[str, str] | None = None,
    ) -> TimelineSegment:
        self._check_cancelled(dubbing_id, cancel_event)
        speech_text = normalize_speech_text(cue["translated_text"])
        if not speech_text:
            raise DubbingError("empty_subtitle", "Có đoạn phụ đề rỗng không thể tạo giọng đọc.")
        voice = (speaker_voices or {}).get(cue.get("speaker_id")) or job["voice"]
        cache_key = stable_hash("tts-v1", provider.name, voice, job["rate"], speech_text)
        cached = self.storage.get_tts_cache(cache_key)
        path = Path(cached["audio_path"]) if cached else None
        if not cached or not path or not path.exists() or path.stat().st_size == 0:
            path = self.cache_dir / f"{cache_key}.mp3"
            temporary = path.with_suffix(".part.mp3")
            self._retry(
                lambda: provider.synthesize(speech_text, temporary, voice, float(job["rate"])),
                dubbing_id, cancel_event,
            )
            os.replace(temporary, path)
            duration = self._probe_duration(ffmpeg, path)
            self.storage.put_tts_cache(
                cache_key, provider.name, voice, float(job["rate"]),
                speech_text, str(path), duration,
            )
        else:
            duration = float(cached["duration"])
        if duration <= 0:
            raise DubbingError("invalid_tts_duration", "Không đo được thời lượng một đoạn giọng đọc.")
        self.storage.upsert_dubbing_segment(
            dubbing_id, cue["cue_index"], cue["start"], cue["duration"], speech_text,
            voice, job["rate"], audio_path=str(path), audio_duration=duration,
            status="TTS_READY",
        )
        return TimelineSegment(
            cue_index=int(cue["cue_index"]), start=float(cue["start"]),
            duration=float(cue["duration"]), speech_text=speech_text,
            audio_path=path, audio_duration=duration,
        )

    def _build_voice_track(
        self, ffmpeg: str, segments: list[TimelineSegment], output_path: Path,
        volume: float, cancel_event: threading.Event,
    ) -> None:
        if not segments:
            raise DubbingError("empty_subtitle", "Không có đoạn giọng đọc để ghép audio.")
        batch_size = max(1, int(os.getenv("DUBBING_MIX_BATCH_SIZE", "12")))
        buses: list[Path] = []
        for batch_index in range(0, len(segments), batch_size):
            self._check_cancelled("", cancel_event, check_storage=False)
            batch = segments[batch_index : batch_index + batch_size]
            bus = output_path.parent / f"voice-bus-{batch_index // batch_size:03d}.m4a"
            command = [ffmpeg, "-y", "-loglevel", "error"]
            for item in batch:
                command.extend(["-i", str(item.audio_path)])
            filters = []
            labels = []
            for index, item in enumerate(batch):
                delay_ms = max(0, round(item.scheduled_start * 1000))
                label = f"a{index}"
                filters.append(
                    # Edge TTS MP3 fragments can carry encoder-delay timestamps.
                    # Rebuild timestamps from audio samples before delaying/mixing so
                    # the M4A muxer always receives a monotonic stream.
                    f"[{index}:a]aresample=async=1:first_pts=0,asetpts=N/SR/TB,"
                    f"atempo={item.tempo:.4f},adelay={delay_ms}:all=1,volume={volume:.4f}[{label}]"
                )
                labels.append(f"[{label}]")
            filters.append(
                f"{''.join(labels)}amix=inputs={len(batch)}:duration=longest:normalize=0,"
                "aresample=async=1:first_pts=0[mix]"
            )
            command.extend([
                "-filter_complex", ";".join(filters), "-map", "[mix]", "-fflags", "+genpts",
                "-avoid_negative_ts", "make_zero", "-c:a", "aac", "-b:a", "160k", str(bus),
            ])
            self._run_ffmpeg(command, output_path.parent, cancel_event, "Không thể ghép các đoạn giọng đọc.")
            buses.append(bus)
        merge_round = 0
        while len(buses) > 1:
            next_buses: list[Path] = []
            for offset in range(0, len(buses), batch_size):
                group = buses[offset : offset + batch_size]
                merged = output_path.parent / f"voice-merge-{merge_round:02d}-{len(next_buses):03d}.m4a"
                command = [ffmpeg, "-y", "-loglevel", "error"]
                for bus in group:
                    command.extend(["-i", str(bus)])
                labels = "".join(f"[{index}:a]" for index in range(len(group)))
                command.extend([
                    "-filter_complex", f"{labels}amix=inputs={len(group)}:duration=longest:normalize=0,aresample=async=1:first_pts=0[mix]",
                    "-map", "[mix]", "-fflags", "+genpts", "-avoid_negative_ts", "make_zero",
                    "-c:a", "aac", "-b:a", "160k", str(merged),
                ])
                self._run_ffmpeg(command, output_path.parent, cancel_event, "Không thể trộn voice track.")
                next_buses.append(merged)
            buses = next_buses
            merge_round += 1
        shutil.copy2(buses[0], output_path)

    def _download_source(
        self, source_job: dict[str, Any], workspace: Path, ffmpeg: str,
        dubbing_id: str, cancel_event: threading.Event,
    ) -> Path:
        preview = Path(source_job["preview_path"]) if source_job.get("preview_path") else None
        if preview and preview.exists():
            target = workspace / "source.mp4"
            shutil.copy2(preview, target)
            return target
        try:
            from yt_dlp import YoutubeDL
        except ImportError as exc:
            raise DubbingError("source_download_unavailable", "Thiếu yt-dlp để tải video cho lồng tiếng.") from exc
        source = parse_video_source(source_job["video_url"])
        target_template = workspace / "source.%(ext)s"

        def progress(event: dict[str, Any]) -> None:
            if event.get("status") == "downloading":
                downloaded = float(event.get("downloaded_bytes") or 0)
                total = float(event.get("total_bytes") or event.get("total_bytes_estimate") or 0)
                if total:
                    self._update(dubbing_id, "AUDIO_MIXING", 77 + min(1.0, downloaded / total) * 7)

        options: dict[str, Any] = {
            "format": "bv*[height<=720]+ba/b[height<=720]/best[height<=720]",
            "outtmpl": str(target_template), "merge_output_format": "mp4",
            "ffmpeg_location": ffmpeg, "noplaylist": True, "quiet": True,
            "no_warnings": True, "socket_timeout": int(os.getenv("SOURCE_TIMEOUT_SECONDS", "30")),
            "retries": int(os.getenv("PIPELINE_MAX_RETRIES", "3")),
            "fragment_retries": int(os.getenv("PIPELINE_MAX_RETRIES", "3")),
            "progress_hooks": [progress],
        }
        cookies = os.getenv("VIDEO_COOKIES_FILE", "").strip() or os.getenv("YOUTUBE_COOKIES_FILE", "").strip()
        if cookies:
            options["cookiefile"] = cookies
        self._check_cancelled(dubbing_id, cancel_event)
        with YoutubeDL(options) as downloader:
            downloader.extract_info(source.url, download=True)
        candidates = sorted(
            path for path in workspace.glob("source.*")
            if path.is_file() and path.suffix.lower() not in {".part", ".ytdl"}
        )
        if not candidates:
            raise DubbingError("source_download_failed", "Không tải được video nguồn để lồng tiếng.")
        return candidates[0]

    def _render_dubbed_video(
        self, ffmpeg: str, source_path: Path, voice_track: Path, output_path: Path,
        job: dict[str, Any], cancel_event: threading.Event,
    ) -> None:
        mode = job["mode"]
        if mode == "ai_background":
            extracted = output_path.parent / "source-audio.wav"
            self._run_ffmpeg(
                [ffmpeg, "-y", "-loglevel", "error", "-i", str(source_path),
                 "-vn", "-ac", "2", "-ar", "44100", str(extracted)],
                output_path.parent, cancel_event, "Cannot extract source audio for AI separation.",
            )
            self._check_cancelled(job["id"], cancel_event)
            background = AudioSeparatorBackend().separate(extracted)
            filter_graph = (
                f"[1:a]volume={float(job['original_voice_volume']):.4f}[bed];"
                "[bed][2:a]amix=inputs=2:duration=first:normalize=0,"
                "alimiter=limit=0.95[mixed]"
            )
            command = [
                ffmpeg, "-y", "-loglevel", "error", "-i", str(source_path),
                "-i", str(background), "-i", str(voice_track),
                "-filter_complex", filter_graph, "-map", "0:v:0", "-map", "[mixed]",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
                "-movflags", "+faststart", str(output_path),
            ]
        elif mode == "background_only":
            # Practical centre-channel vocal reduction for typical stereo online
            # video: strongly attenuate the mid (where narration usually sits)
            # while retaining the side channel containing much of the ambience
            # and music. This is materially more stable than subtracting L/R.
            # It is still not ML source separation, so non-centre narration can
            # only be reduced rather than guaranteed removed.
            filter_graph = (
                "[0:a]aformat=channel_layouts=stereo,"
                "stereotools=mode=lr>ms:mlev=0.080:slev=1.000,"
                "stereotools=mode=ms>lr,aresample=async=1:first_pts=0,"
                f"volume={float(job['original_voice_volume']):.4f}[bed];"
                "[1:a]aresample=async=1:first_pts=0[vi];"
                "[bed][vi]amix=inputs=2:duration=first:normalize=0,"
                "aresample=async=1:first_pts=0,alimiter=limit=0.95[mixed]"
            )
            command = [
                ffmpeg, "-y", "-loglevel", "error", "-i", str(source_path), "-i", str(voice_track),
                "-filter_complex", filter_graph, "-map", "0:v:0", "-map", "[mixed]",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(output_path),
            ]
        elif mode == "mix" and job["preserve_background"]:
            filter_graph = (
                f"[0:a]volume={float(job['original_voice_volume']):.4f}[original];"
                "[original][1:a]amix=inputs=2:duration=first:normalize=0,"
                "alimiter=limit=0.95[mixed]"
            )
            command = [
                ffmpeg, "-y", "-loglevel", "error", "-i", str(source_path), "-i", str(voice_track),
                "-filter_complex", filter_graph, "-map", "0:v:0", "-map", "[mixed]",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(output_path),
            ]
        else:
            command = [
                ffmpeg, "-y", "-loglevel", "error", "-i", str(source_path), "-i", str(voice_track),
                "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
                "-b:a", "160k", "-movflags", "+faststart", str(output_path),
            ]
        self._run_ffmpeg(command, output_path.parent, cancel_event, "FFmpeg không thể ghép giọng Việt vào video.")

    def _burn_subtitles(
        self, ffmpeg: str, source_path: Path, subtitle_path: Path, output_path: Path,
        cancel_event: threading.Event,
    ) -> None:
        style = "FontName=Arial,FontSize=19,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=2,Shadow=1,MarginV=32"
        command = [
            ffmpeg, "-y", "-loglevel", "error", "-i", str(source_path), "-vf",
            f"subtitles={subtitle_path.name}:force_style='{style}'", "-c:v", "libx264",
            "-preset", os.getenv("FFMPEG_PRESET", "veryfast"), "-crf", os.getenv("FFMPEG_CRF", "21"),
            "-c:a", "copy", "-movflags", "+faststart", str(output_path),
        ]
        self._run_ffmpeg(command, subtitle_path.parent, cancel_event, "FFmpeg không thể gắn phụ đề vào video lồng tiếng.")

    @staticmethod
    def _probe_duration(ffmpeg: str, path: Path) -> float:
        result = subprocess.run(
            [ffmpeg, "-hide_banner", "-i", str(path)], capture_output=True, text=True,
            encoding="utf-8", errors="replace",
        )
        match = re.search(r"Duration:\s*(\d{2}):(\d{2}):(\d{2}(?:\.\d+)?)", result.stderr)
        if not match:
            return 0.0
        hours, minutes, seconds = match.groups()
        return int(hours) * 3600 + int(minutes) * 60 + float(seconds)

    def _run_ffmpeg(self, command: list[str], cwd: Path, cancel_event: threading.Event, message: str) -> None:
        process = subprocess.Popen(
            command, cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace",
        )
        while process.poll() is None:
            if cancel_event.wait(0.15):
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                raise DubbingCancelled
        stderr = process.stderr.read() if process.stderr else ""
        if process.stderr:
            process.stderr.close()
        if process.returncode != 0:
            detail = " ".join(stderr.splitlines()[-6:])
            raise DubbingError("ffmpeg_failed", f"{message} {detail}".strip())

    def _retry(self, operation, dubbing_id: str, cancel_event: threading.Event) -> None:
        attempts = max(1, int(os.getenv("DUBBING_TTS_MAX_RETRIES", "3")))
        base_delay = max(0.1, float(os.getenv("RETRY_BASE_SECONDS", "0.8")))
        last_error: Exception | None = None
        for attempt in range(attempts):
            self._check_cancelled(dubbing_id, cancel_event)
            try:
                operation()
                return
            except DubbingCancelled:
                raise
            except Exception as exc:
                last_error = exc
                if attempt + 1 < attempts:
                    cancel_event.wait(base_delay * (2 ** attempt))
        if isinstance(last_error, DubbingError):
            raise last_error
        raise DubbingError("tts_segment_failed", f"Không thể tạo một đoạn giọng đọc: {last_error}")

    def _check_cancelled(self, dubbing_id: str, cancel_event: threading.Event, *, check_storage: bool = True) -> None:
        if cancel_event.is_set():
            raise DubbingCancelled
        if check_storage and dubbing_id:
            job = self.storage.get_dubbing_job(dubbing_id)
            if not job or job["cancel_requested"]:
                cancel_event.set()
                raise DubbingCancelled

    def _update(self, dubbing_id: str, stage: str, progress: float, **fields: Any) -> None:
        self.storage.update_dubbing_job(
            dubbing_id, stage=stage, progress=max(0.0, min(100.0, float(progress))), **fields
        )

    def _require_dubbing(self, dubbing_id: str) -> dict[str, Any]:
        job = self.storage.get_dubbing_job(dubbing_id)
        if not job:
            raise KeyError(dubbing_id)
        return job
