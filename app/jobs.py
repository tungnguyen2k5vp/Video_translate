import html
import os
import re
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FuturesTimeoutError, as_completed
from typing import Any, Callable

from app.models import JobCreateRequest
from app.storage import JobStorage, PIPELINE_VERSION, stable_hash, utc_now
from app.subtitles import SourceTranscript, SubtitleService, SubtitleServiceError
from app.taiwanese_mandarin import is_taiwanese_mandarin_target
from app.translation import (
    TranslationError,
    get_translation_provider,
    iflytek_is_configured,
    lara_is_configured,
)
from app.transcription import LiveStreamNotSupported, TranscriptionError, TranscribedSegment
from app.utils import parse_video_source


TERMINAL_STATUSES = {"COMPLETED", "FAILED", "CANCELLED"}
ACTIVE_STATUSES = {"QUEUED", "RUNNING", "CANCELLING"}
LANGUAGE_NAMES = {
    "auto": "Tự động",
    "en": "English",
    "zh": "Chinese",
    "zh-TW": "Traditional Chinese (Taiwan)",
    "vi": "Vietnamese",
}


class PipelineCancelled(RuntimeError):
    pass


class JobManager:
    def __init__(self, storage: JobStorage) -> None:
        self.storage = storage
        self.subtitle_service = SubtitleService()
        self.executor = ThreadPoolExecutor(
            max_workers=max(1, int(os.getenv("JOB_CONCURRENCY", "2"))),
            thread_name_prefix="vietsub-job",
        )
        self._lock = threading.Lock()
        self._futures: dict[str, Future] = {}
        self._cancel_events: dict[str, threading.Event] = {}

    def create(self, request: JobCreateRequest) -> tuple[dict[str, Any], bool]:
        video_url = str(request.video_url)
        try:
            source = parse_video_source(video_url)
        except ValueError as exc:
            raise SubtitleServiceError("invalid_video_url", str(exc)) from exc
        signature = stable_hash(
            PIPELINE_VERSION,
            source.platform,
            source.source_id,
            request.source_language,
            request.target_language,
            request.translation_provider,
            request.auto_transcribe,
        )
        reusable = self.storage.find_reusable_job(signature)
        if reusable:
            if reusable["status"] == "PAUSED":
                self.resume(reusable["id"])
                reusable = self.storage.get_job(reusable["id"])
            return reusable, True

        job = self.storage.create_job(
            signature=signature,
            video_id=source.source_id,
            video_url=source.url,
            source_platform=source.platform,
            source_language=request.source_language,
            target_language=request.target_language,
            provider=request.translation_provider,
            auto_transcribe=request.auto_transcribe,
        )
        self._submit(job["id"])
        return job, False

    def resume(self, job_id: str) -> dict[str, Any]:
        job = self._require_job(job_id)
        if job["status"] == "COMPLETED":
            return job
        if job["status"] in ACTIVE_STATUSES:
            return job
        self.storage.reset_for_retry(job_id)
        self._submit(job_id)
        return self.storage.get_job(job_id)

    def cancel(self, job_id: str) -> dict[str, Any]:
        job = self._require_job(job_id)
        if job["status"] in TERMINAL_STATUSES:
            return job
        self.storage.request_cancel(job_id)
        with self._lock:
            event = self._cancel_events.get(job_id)
        if event:
            event.set()
        return self.storage.get_job(job_id)

    def _submit(self, job_id: str) -> None:
        with self._lock:
            current = self._futures.get(job_id)
            if current and not current.done():
                return
            cancel_event = threading.Event()
            self._cancel_events[job_id] = cancel_event
            future = self.executor.submit(self._run, job_id, cancel_event)
            self._futures[job_id] = future
            future.add_done_callback(lambda _future: self._forget(job_id))

    def _forget(self, job_id: str) -> None:
        with self._lock:
            self._futures.pop(job_id, None)
            self._cancel_events.pop(job_id, None)

    def _run(self, job_id: str, cancel_event: threading.Event) -> None:
        started = time.monotonic()
        try:
            job = self._require_job(job_id)
            self.storage.update_job(
                job_id,
                status="RUNNING",
                step="VALIDATING_SOURCE",
                progress=max(1, float(job["progress"] or 0)),
                started_at=job["started_at"] or utc_now(),
                error_code=None,
                error_message=None,
                error_details=None,
            )
            self._check_cancelled(job_id, cancel_event)

            cues = self.storage.get_cues(job_id)
            youtube_source: SourceTranscript | None = None
            if not cues:
                self._progress(job_id, "VALIDATING_SOURCE", 5)
                transcript_key = stable_hash(
                    "transcript",
                    PIPELINE_VERSION,
                    job["source_platform"],
                    job["video_url"],
                    job["source_language_requested"],
                )
                cached = self.storage.get_transcript_cache(transcript_key)
                if cached:
                    self._restore_cached_transcript(job_id, cached)
                else:
                    self._progress(job_id, "FETCHING_TRANSCRIPT", 12)
                    try:
                        if job["source_platform"] != "youtube":
                            raise SubtitleServiceError(
                                "source_has_no_caption_api",
                                f"Nguồn {job['source_platform']} sẽ được nhận dạng trực tiếp từ audio.",
                            )
                        # Missing/disabled captions are deterministic. Retrying the
                        # list request only delays the audio fallback by several
                        # seconds and does not make a transcript appear.
                        youtube_source = self.subtitle_service._find_source(
                            job["video_id"],
                            job["source_language_requested"],
                        )
                        original = list(youtube_source.transcript.fetch())
                        transcript_payload = {
                            "source_language": self.subtitle_service._base_language(
                                youtube_source.language_code
                            ),
                            "source_language_name": youtube_source.language_name,
                            "source_kind": "youtube_captions",
                            "is_generated": youtube_source.is_generated,
                            "cues": [
                                {
                                    "start": max(0.0, float(item.start)),
                                    "duration": max(0.2, float(item.duration)),
                                    "original_text": self.subtitle_service._clean_text(item.text),
                                }
                                for item in original
                            ],
                        }
                        self.storage.put_transcript_cache(
                            transcript_key,
                            job["video_id"],
                            job["source_language_requested"],
                            transcript_payload,
                        )
                        self._restore_cached_transcript(job_id, transcript_payload)
                    except Exception as transcript_error:
                        if not job["auto_transcribe"]:
                            raise transcript_error
                        self._transcribe_audio(
                            job_id,
                            job,
                            transcript_key,
                            transcript_error,
                            cancel_event,
                        )

            self._check_cancelled(job_id, cancel_event)
            job = self._require_job(job_id)
            cues = self.storage.get_cues(job_id)
            if not cues:
                raise SubtitleServiceError(
                    "empty_transcript",
                    "Không tìm thấy nội dung lời nói để dịch.",
                )

            self._translate(
                job_id,
                job,
                cues,
                youtube_source,
                cancel_event,
                started,
            )
            self._check_cancelled(job_id, cancel_event)
            self._progress(job_id, "POST_PROCESSING", 96)
            self._post_process(job_id)
            total = len(self.storage.get_cues(job_id))
            self.storage.update_job(
                job_id,
                status="COMPLETED",
                step="COMPLETED",
                progress=100,
                completed_segments=total,
                total_segments=total,
                eta_seconds=0,
                completed_at=utc_now(),
                error_code=None,
                error_message=None,
                error_details=None,
            )
        except PipelineCancelled:
            self.storage.update_job(
                job_id,
                status="CANCELLED",
                step="CANCELLED",
                eta_seconds=None,
                error_code="job_cancelled",
                error_message="Phiên dịch đã được hủy theo yêu cầu.",
            )
        except Exception as exc:
            code, message, details = self._friendly_error(exc)
            self.storage.update_job(
                job_id,
                status="FAILED",
                step="FAILED",
                eta_seconds=None,
                error_code=code,
                error_message=message,
                error_details=details,
            )

    def _transcribe_audio(
        self,
        job_id: str,
        job: dict[str, Any],
        transcript_key: str,
        transcript_error: Exception,
        cancel_event: threading.Event,
    ) -> None:
        self._progress(job_id, "TRANSCRIBING", 20)
        collected: list[TranscribedSegment] = []

        def on_segment(segment: TranscribedSegment) -> None:
            index = len(collected)
            collected.append(segment)
            self.storage.upsert_cue(
                job_id,
                index,
                segment.start,
                segment.duration,
                self.subtitle_service._clean_text(segment.text),
            )
            self.storage.update_job(
                job_id,
                completed_segments=index + 1,
                total_segments=max(index + 1, int(self._require_job(job_id)["total_segments"])),
            )

        def on_progress(value: float) -> None:
            self._progress(job_id, "TRANSCRIBING", 20 + min(1.0, value) * 34)

        try:
            result = self.subtitle_service.transcriber.transcribe(
                job["video_url"],
                job["source_language_requested"],
                progress_callback=on_progress,
                segment_callback=on_segment,
                cancel_event=cancel_event,
            )
        except LiveStreamNotSupported as exc:
            raise SubtitleServiceError(
                "live_stream_not_supported",
                "Video đang phát trực tiếp nên không thể tạo phụ đề offline đến điểm kết thúc.",
                {"transcript_error": str(transcript_error), "transcription_error": str(exc)},
            ) from exc
        except TranscriptionError as exc:
            if cancel_event.is_set():
                raise PipelineCancelled from exc
            raise SubtitleServiceError(
                "audio_transcription_failed",
                "Video không có phụ đề và tool không thể nhận dạng lời nói từ audio.",
                {
                    "transcript_error": str(transcript_error),
                    "transcription_error": str(exc),
                },
            ) from exc

        self.storage.update_job(
            job_id,
            video_id=result.media_id or job["video_id"],
            source_platform=result.platform or job["source_platform"],
            title=result.title or job.get("title"),
        )
        source_code = self.subtitle_service._base_language(result.language_code)
        payload = {
            "media_id": result.media_id or job["video_id"],
            "title": result.title,
            "platform": result.platform or job["source_platform"],
            "source_language": source_code,
            "source_language_name": LANGUAGE_NAMES.get(source_code, result.language_code),
            "source_kind": "whisper",
            "is_generated": True,
            "cues": [
                {
                    "start": item.start,
                    "duration": item.duration,
                    "original_text": self.subtitle_service._clean_text(item.text),
                }
                for item in result.segments
            ],
        }
        self.storage.put_transcript_cache(
            transcript_key,
            result.media_id or job["video_id"],
            job["source_language_requested"],
            payload,
        )
        self._restore_cached_transcript(job_id, payload)

    def _restore_cached_transcript(self, job_id: str, payload: dict[str, Any]) -> None:
        cues = payload.get("cues") or []
        for index, cue in enumerate(cues):
            self.storage.upsert_cue(
                job_id,
                index,
                cue["start"],
                cue["duration"],
                cue["original_text"],
            )
        self.storage.update_job(
            job_id,
            video_id=payload.get("media_id") or self._require_job(job_id)["video_id"],
            title=payload.get("title") or self._require_job(job_id).get("title"),
            source_platform=payload.get("platform") or self._require_job(job_id)["source_platform"],
            source_language=payload.get("source_language") or "unknown",
            source_language_name=payload.get("source_language_name") or "Unknown",
            source_kind=payload.get("source_kind") or "youtube_captions",
            is_generated=bool(payload.get("is_generated")),
            completed_segments=0,
            total_segments=len(cues),
        )

    def _translate(
        self,
        job_id: str,
        job: dict[str, Any],
        cues: list[dict[str, Any]],
        youtube_source: SourceTranscript | None,
        cancel_event: threading.Event,
        started: float,
    ) -> None:
        source_language = job["source_language"] or job["source_language_requested"]
        target_language = job["target_language"]
        total = len(cues)
        translated_count = self.storage.count_translated_cues(job_id)
        self.storage.update_job(
            job_id,
            step="TRANSLATING",
            progress=55 + (translated_count / max(1, total)) * 36,
            completed_segments=translated_count,
            total_segments=total,
        )

        if source_language == target_language:
            for cue in cues:
                if not cue["translated_text"]:
                    self.storage.set_cue_translation(
                        job_id, cue["cue_index"], cue["original_text"]
                    )
            self.storage.update_job(job_id, provider_used="original")
            return

        requested_provider = job["provider_requested"]
        can_try_youtube = (
            job.get("source_platform") == "youtube"
            and job.get("source_kind") == "youtube_captions"
        )
        should_try_youtube = can_try_youtube and (
            requested_provider == "youtube"
            or (requested_provider == "auto" and not lara_is_configured())
        ) and not is_taiwanese_mandarin_target(target_language)
        if should_try_youtube:
            try:
                source = youtube_source or self.subtitle_service._find_source(
                    job["video_id"], job["source_language_requested"]
                )
                if not self.subtitle_service._youtube_supports_language(
                    source.transcript, target_language
                ):
                    raise TranslationError(
                        f"YouTube không hỗ trợ dịch sang {target_language}."
                    )
                translated = list(source.transcript.translate(target_language).fetch())
                if len(translated) != total:
                    raise TranslationError("Số đoạn YouTube trả về không khớp.")
                for index, item in enumerate(translated):
                    self._check_cancelled(job_id, cancel_event)
                    text = self._normalize_translation(item.text)
                    self.storage.set_cue_translation(job_id, index, text)
                    self._translation_progress(job_id, index + 1, total, started)
                self.storage.update_job(job_id, provider_used="youtube")
                return
            except Exception:
                if requested_provider == "youtube":
                    raise

        provider_name = requested_provider
        if provider_name == "youtube" and (
            not can_try_youtube or is_taiwanese_mandarin_target(target_language)
        ):
            provider_name = "auto"
        if provider_name == "auto":
            if lara_is_configured():
                provider_name = "lara"
            else:
                provider_name = "iflytek" if iflytek_is_configured() else "google"
        provider = get_translation_provider(provider_name)
        model = getattr(provider, "model", provider.name)
        pending: list[dict[str, Any]] = []
        for cue in cues:
            if cue["translated_text"]:
                continue
            source_hash = stable_hash(cue["original_text"])
            cache_key = stable_hash(
                "translation",
                source_hash,
                source_language,
                target_language,
                provider.name,
                model,
            )
            cached = self.storage.get_translation_cache(cache_key)
            if cached is not None:
                self.storage.set_cue_translation(job_id, cue["cue_index"], cached)
                translated_count += 1
                self._translation_progress(job_id, translated_count, total, started)
            else:
                pending.append(
                    {
                        **cue,
                        "source_hash": source_hash,
                        "cache_key": cache_key,
                    }
                )

        batch_size = max(1, int(os.getenv("TRANSLATION_BATCH_SIZE", "24")))
        batches = [pending[index : index + batch_size] for index in range(0, len(pending), batch_size)]
        workers = max(1, int(os.getenv("TRANSLATION_CONCURRENCY", "3")))
        timeout = max(10, int(os.getenv("TRANSLATION_TIMEOUT_SECONDS", "60")))
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="translate") as pool:
            future_map = {
                pool.submit(
                    self._translate_batch,
                    provider_name,
                    batch,
                    source_language,
                    target_language,
                    job_id,
                    cancel_event,
                ): batch
                for batch in batches
            }
            try:
                completed_futures = as_completed(
                    future_map,
                    timeout=timeout * max(1, len(future_map)),
                )
                for future in completed_futures:
                    self._check_cancelled(job_id, cancel_event)
                    batch = future_map[future]
                    results = future.result()
                    for cue, translated_text in zip(batch, results, strict=True):
                        translated_text = self._normalize_translation(translated_text)
                        self.storage.set_cue_translation(
                            job_id, cue["cue_index"], translated_text
                        )
                        self.storage.put_translation_cache(
                            cue["cache_key"],
                            cue["source_hash"],
                            source_language,
                            target_language,
                            provider.name,
                            model,
                            translated_text,
                        )
                        translated_count += 1
                        self._translation_progress(job_id, translated_count, total, started)
            except FuturesTimeoutError as exc:
                for future in future_map:
                    future.cancel()
                raise TranslationError(
                    f"Dịch phụ đề vượt quá timeout {timeout} giây cho mỗi batch."
                ) from exc
        self.storage.update_job(job_id, provider_used=provider.name)

    def _translate_batch(
        self,
        provider_name: str,
        batch: list[dict[str, Any]],
        source_language: str,
        target_language: str,
        job_id: str,
        cancel_event: threading.Event,
    ) -> list[str]:
        self._check_cancelled(job_id, cancel_event)
        provider = get_translation_provider(provider_name)
        protected: list[str] = []
        restorers: list[Callable[[str], str]] = []
        for cue in batch:
            text, restore = self._protect_terms(cue["original_text"])
            protected.append(text)
            restorers.append(restore)

        def operation() -> list[str]:
            return provider.translate_many(protected, source_language, target_language)

        translated = self._retry(operation, job_id, cancel_event)
        if len(translated) != len(batch):
            raise TranslationError("Dịch vụ trả về số lượng đoạn không khớp.")
        return [restore(text) for restore, text in zip(restorers, translated, strict=True)]

    def _post_process(self, job_id: str) -> None:
        for cue in self.storage.get_cues(job_id):
            normalized = self._normalize_translation(cue["translated_text"])
            if normalized != cue["translated_text"]:
                self.storage.set_cue_translation(job_id, cue["cue_index"], normalized)

    def _translation_progress(
        self,
        job_id: str,
        completed: int,
        total: int,
        started: float,
    ) -> None:
        ratio = completed / max(1, total)
        elapsed = max(0.01, time.monotonic() - started)
        eta = int((elapsed / max(ratio, 0.01)) * (1 - ratio)) if completed else None
        self.storage.update_job(
            job_id,
            step="TRANSLATING",
            progress=55 + ratio * 36,
            completed_segments=completed,
            total_segments=total,
            eta_seconds=eta,
        )

    def _progress(self, job_id: str, step: str, progress: float) -> None:
        self.storage.update_job(
            job_id,
            status="RUNNING",
            step=step,
            progress=max(0, min(100, float(progress))),
        )

    def _retry(
        self,
        operation: Callable[[], Any],
        job_id: str,
        cancel_event: threading.Event,
    ) -> Any:
        attempts = max(1, int(os.getenv("PIPELINE_MAX_RETRIES", "3")))
        base_delay = max(0.1, float(os.getenv("RETRY_BASE_SECONDS", "0.8")))
        last_error: Exception | None = None
        for attempt in range(attempts):
            self._check_cancelled(job_id, cancel_event)
            try:
                return operation()
            except PipelineCancelled:
                raise
            except Exception as exc:
                last_error = exc
                if attempt + 1 >= attempts:
                    break
                cancel_event.wait(base_delay * (2**attempt))
        assert last_error is not None
        raise last_error

    def _check_cancelled(self, job_id: str, cancel_event: threading.Event) -> None:
        if cancel_event.is_set():
            raise PipelineCancelled
        job = self.storage.get_job(job_id)
        if not job or job["cancel_requested"]:
            cancel_event.set()
            raise PipelineCancelled

    def _require_job(self, job_id: str) -> dict[str, Any]:
        job = self.storage.get_job(job_id)
        if not job:
            raise KeyError(job_id)
        return job

    @staticmethod
    def _normalize_translation(value: str) -> str:
        without_tags = re.sub(r"<[^>]+>", "", str(value or ""))
        return " ".join(html.unescape(without_tags).split())

    @staticmethod
    def _protect_terms(value: str) -> tuple[str, Callable[[str], str]]:
        pattern = re.compile(
            r"https?://\S+|www\.\S+|@[A-Za-z0-9_]+|#[A-Za-z0-9_]+|"
            r"\b[A-Z][A-Z0-9_-]{2,}\b|\b[A-Za-z]+\d+[A-Za-z0-9_-]*\b"
        )
        values: list[str] = []

        def replace(match: re.Match) -> str:
            values.append(match.group(0))
            return f"ZXQ{len(values) - 1:03d}QXZ"

        protected = pattern.sub(replace, value)

        def restore(translated: str) -> str:
            result = str(translated or "")
            for index, original in enumerate(values):
                token = f"ZXQ{index:03d}QXZ"
                result = re.sub(re.escape(token), lambda _match: original, result, flags=re.I)
            return result

        return protected, restore

    @staticmethod
    def _friendly_error(exc: Exception) -> tuple[str, str, dict[str, Any] | None]:
        if isinstance(exc, SubtitleServiceError):
            return exc.code, exc.message, exc.details
        if isinstance(exc, TranslationError):
            return "translation_failed", "Không thể dịch phụ đề.", {"reason": str(exc)}
        if isinstance(exc, TranscriptionError):
            return "audio_transcription_failed", "Không thể nhận dạng audio.", {"reason": str(exc)}
        return "pipeline_failed", "Không thể hoàn tất phiên dịch video.", {"reason": str(exc)}
