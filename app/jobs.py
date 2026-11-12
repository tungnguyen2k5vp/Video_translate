import html
import json
import os
import re
import random
import queue
from dataclasses import replace
import threading
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, TimeoutError as FuturesTimeoutError, wait
from typing import Any, Callable

from app.models import JobCreateRequest
from app.storage import JobStorage, PIPELINE_VERSION, stable_hash, utc_now
from app.subtitle_engine import SubtitleRules, reflow, validate_cues
from app.subtitles import SourceTranscript, SubtitleService, SubtitleServiceError
from app.taiwanese_mandarin import is_taiwanese_mandarin_target
from app.translation import (
    TranslationError,
    TranslationRateLimitError,
    TranslationPermanentError,
    TranslationPartialError,
    CONTEXT_PROVIDERS,
    contextual_llm_is_configured,
    get_translation_provider,
    iflytek_is_configured,
    lara_is_configured,
)
from app.transcription import LiveStreamNotSupported, MediaExtractionError, TranscriptionError, TranscribedSegment
from app.translation_units import STRATEGY_VERSION, TranslationUnitBuilder, split_translation_to_cues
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


class NonBlockingThreadPoolExecutor(ThreadPoolExecutor):
    """Do not let an unresponsive third-party HTTP call block job finalization."""

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.shutdown(wait=False, cancel_futures=True)
        return False


class JobManager:
    def __init__(self, storage: JobStorage) -> None:
        self.storage = storage
        self.subtitle_service = SubtitleService()
        self.executor = ThreadPoolExecutor(
            max_workers=max(1, int(os.getenv("JOB_CONCURRENCY", "2"))),
            thread_name_prefix="vietsub-job",
        )
        self._lock = threading.RLock()
        self._futures: dict[str, Future] = {}
        self._cancel_events: dict[str, threading.Event] = {}
        self._pause_requests: set[str] = set()

    def create(self, request: JobCreateRequest) -> tuple[dict[str, Any], bool]:
        video_url = str(request.video_url)
        try:
            source = parse_video_source(video_url)
        except ValueError as exc:
            raise SubtitleServiceError("invalid_video_url", str(exc)) from exc
        signature = stable_hash(
            PIPELINE_VERSION,
            STRATEGY_VERSION,
            os.getenv("CONTEXTUAL_LLM_MODEL", "") if request.translation_provider in {"auto", "contextual"} else "",
            source.platform,
            source.source_id,
            request.source_language,
            request.target_language,
            request.translation_provider,
            request.quality_profile,
            request.auto_transcribe,
            *([self.storage.glossary_hash(request.source_language, request.target_language)]
              if self.storage.glossary_hash(request.source_language, request.target_language) else []),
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
            quality_profile=request.quality_profile,
        )
        self._submit(job["id"])
        return job, False

    def resume(self, job_id: str) -> dict[str, Any]:
        job = self._require_job(job_id)
        if job["status"] == "COMPLETED":
            return job
        if job["status"] in ACTIVE_STATUSES:
            return job
        with self._lock:
            current = self._futures.get(job_id)
            if current and not current.done():
                current.add_done_callback(lambda _: self.resume(job_id))
                return job
            self.storage.reset_for_retry(job_id)
            self._submit(job_id)
        return self.storage.get_job(job_id)

    def pause(self, job_id: str) -> dict[str, Any]:
        job = self._require_job(job_id)
        if job["status"] not in ACTIVE_STATUSES:
            return job
        with self._lock:
            self._pause_requests.add(job_id)
        return self.cancel(job_id)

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
            future.add_done_callback(lambda finished: self._forget(job_id, finished))

    def _forget(self, job_id: str, future: Future) -> None:
        with self._lock:
            if self._futures.get(job_id) is not future:
                return
            self._futures.pop(job_id, None)
            self._cancel_events.pop(job_id, None)
            self._pause_requests.discard(job_id)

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
            if not cues or not job.get("source_kind"):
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
            transcript_finished = time.monotonic()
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
            translation_finished = time.monotonic()
            self._progress(job_id, "POST_PROCESSING", 96)
            self._post_process(job_id)
            final_cues = self.storage.get_cues(job_id)
            if any(not cue["translated_text"].strip() for cue in final_cues):
                # A short unit can have fewer words than cue slots. Repair only
                # missing cues independently, with the original context/timing.
                self._check_cancelled(job_id, cancel_event)
                self._translate(job_id, self._require_job(job_id), final_cues, None,
                                cancel_event, started, individual=True)
                self._post_process(job_id)
                final_cues = self.storage.get_cues(job_id)
            if any(not cue["translated_text"].strip() for cue in final_cues):
                raise SubtitleServiceError("subtitle_mapping_incomplete", "Còn mốc phụ đề chưa được điền sau khi tự khôi phục; phần đã dịch vẫn được giữ.",
                                           {"missing_cue_indexes": [cue["cue_index"] for cue in final_cues if not cue["translated_text"].strip()]})
            total = len(final_cues)
            # Persist the optional metrics before publishing the terminal state.
            # Consumers may dispose of a temporary database as soon as they see
            # COMPLETED, so no database work may follow that state transition.
            try:
                self.storage.put_job_metrics(job_id, {
                    **self.storage.get_job_metrics(job_id),
                    "transcript_seconds": round(transcript_finished - started, 3),
                    "translation_seconds": round(translation_finished - transcript_finished, 3),
                    "subtitle_qa_seconds": round(time.monotonic() - translation_finished, 3),
                    "pipeline_wall_seconds": round(max(0.0, time.monotonic() - started), 3),
                    "translated_cues": self.storage.count_translated_cues(job_id),
                    "pipeline_version": PIPELINE_VERSION,
                })
            except Exception:
                # Metrics are informational and must never hide a completed job.
                pass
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
            with self._lock:
                paused = job_id in self._pause_requests
            self.storage.update_job(
                job_id,
                status="PAUSED" if paused else "CANCELLED",
                step="PAUSED" if paused else "CANCELLED",
                eta_seconds=None,
                error_code=None if paused else "job_cancelled",
                error_message=None if paused else "Phiên dịch đã được hủy theo yêu cầu.",
            )
        except Exception as exc:
            code, message, details = self._friendly_error(exc)
            self.storage.update_job(
                job_id,
                status="FAILED",
                step="FAILED",
                completed_segments=self.storage.count_translated_cues(job_id),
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
        self.storage.update_job(job_id, completed_segments=0, total_segments=1, eta_seconds=None)
        segment_count = 0
        builder = TranslationUnitBuilder.from_environment(job.get("quality_profile", "balanced"))
        window = []
        next_cue = 0
        translation_queue = queue.Queue(maxsize=min(8, max(1, int(os.getenv("ASR_TRANSLATION_QUEUE_SIZE", "3")))))
        producer_done, overlap_cancel = threading.Event(), threading.Event()
        overlap_error = []
        overlap_metrics = {"overlap_units": 0, "overlap_queue_peak": 0, "overlap_window_peak": 0, "overlap_translation_seconds": 0.0}
        # ponytail: opt in until representative workloads beat whole-job batching.
        overlap_enabled = os.getenv("ENABLE_ASR_TRANSLATION_OVERLAP", "false").lower() not in {"0", "false", "no"}

        def consume():
            while not producer_done.is_set() or not translation_queue.empty():
                if overlap_cancel.is_set() or cancel_event.is_set():
                    return
                try:
                    unit, language = translation_queue.get(timeout=0.1)
                except queue.Empty:
                    continue
                if overlap_error:
                    continue  # Drain; the normal final stage retries only missing units.
                try:
                    ready = [unit]
                    while len(ready) < 16:
                        try:
                            following, _ = translation_queue.get_nowait()
                            ready.append(following)
                        except queue.Empty:
                            break
                    current = self._require_job(job_id)
                    rows = self.storage.get_cues(job_id, ready[0].cue_indexes[0] - 1, ready[-1].cue_indexes[-1])
                    ready = [replace(item, cues=tuple(row for row in rows if row["cue_index"] in item.cue_indexes)) for item in ready]
                    current["source_language"] = language
                    name = current["provider_requested"]
                    if name in {"auto", "youtube"}:
                        name = "auto"
                    provider = get_translation_provider(name)
                    terms = self.storage.list_glossary_terms(language, current["target_language"])
                    begin = time.monotonic()
                    self._translate_context_units(job_id, current, rows, name, provider, getattr(provider, "model", name), language, current["target_language"], terms, self.storage.glossary_hash(language, current["target_language"]), overlap_cancel, begin, units=ready, publish_progress=False)
                    overlap_metrics["overlap_translation_seconds"] += time.monotonic() - begin
                    overlap_metrics["overlap_units"] += len(ready)
                except Exception as exc:
                    overlap_error.append(type(exc).__name__)

        consumer = threading.Thread(target=consume, name="asr-translation", daemon=True)
        if overlap_enabled:
            consumer.start()

        def on_segment(segment: TranscribedSegment) -> None:
            nonlocal next_cue, segment_count
            self._check_cancelled(job_id, cancel_event)
            index = segment_count
            segment_count += 1
            self.storage.upsert_cue(
                job_id,
                index,
                segment.start,
                segment.duration,
                self.subtitle_service._clean_text(segment.text),
            )
            if segment.words:
                self.storage.set_cue_words(job_id, index, list(segment.words))
            if segment.speaker_id:
                self.storage.upsert_speaker(job_id, segment.speaker_id, segment.speaker_id)
                self.storage.set_cue_speaker(job_id, index, segment.speaker_id)
            self.storage.update_job(
                job_id,
                completed_segments=index + 1,
                total_segments=max(index + 1, int(self._require_job(job_id)["total_segments"])),
            )
            language = segment.language_code or job["source_language_requested"]
            language = "zh" if language.startswith("zh") else language
            if not overlap_enabled or language not in {"en", "zh", "vi"} or language == job["target_language"] or overlap_error:
                return
            window.extend(self.storage.get_cues(job_id, index - 1, index))
            overlap_metrics["overlap_window_peak"] = max(overlap_metrics["overlap_window_peak"], len(window))
            units = builder.build(window, include_manual=True)
            # Keep the open utterance AND profile lookahead out of the queue.
            ready = units[:max(0, len(units) - 1 - builder.context_after)]
            for unit in ready:
                if unit.cue_indexes[-1] < next_cue:
                    continue
                if all(row.get("manual_translation") for row in unit.cues):
                    next_cue = unit.cue_indexes[-1] + 1
                    continue
                while True:
                    self._check_cancelled(job_id, cancel_event)
                    if overlap_error:
                        break
                    try:
                        translation_queue.put((unit, language), timeout=0.1)
                        overlap_metrics["overlap_queue_peak"] = max(overlap_metrics["overlap_queue_peak"], translation_queue.qsize())
                        break
                    except queue.Full:
                        continue
                next_cue = unit.cue_indexes[-1] + 1
            consumed = [i for i, unit in enumerate(units) if unit.cue_indexes[-1] < next_cue]
            if consumed:
                keep_from = units[max(0, consumed[-1] - builder.context_before + 1)].cue_indexes[0]
                window[:] = [row for row in window if row["cue_index"] >= keep_from]

        def on_progress(value: float) -> None:
            self._progress(job_id, "TRANSCRIBING", 20 + min(1.0, value) * 34)

        transcription_complete = False
        try:
            result = self.subtitle_service.transcriber.transcribe(
                job["video_url"],
                job["source_language_requested"],
                progress_callback=on_progress,
                segment_callback=on_segment,
                cancel_event=cancel_event,
            )
            transcription_complete = True
        except LiveStreamNotSupported as exc:
            raise SubtitleServiceError(
                "live_stream_not_supported",
                "Video đang phát trực tiếp nên không thể tạo phụ đề offline đến điểm kết thúc.",
                {"transcript_error": str(transcript_error), "transcription_error": str(exc)},
            ) from exc
        except TranscriptionError as exc:
            if cancel_event.is_set():
                raise PipelineCancelled from exc
            if isinstance(exc, MediaExtractionError):
                raise SubtitleServiceError(
                    exc.code,
                    "Không thể lấy audio công khai từ nguồn video này.",
                    {"diagnostics": exc.diagnostics[-3:], "retryable": exc.code in {"HTTP_403", "EXTRACTOR_FAILED"}},
                ) from exc
            raise SubtitleServiceError(
                "audio_transcription_failed",
                "Video không có phụ đề và tool không thể nhận dạng lời nói từ audio.",
                {
                    "transcript_error": str(transcript_error),
                    "transcription_error": str(exc),
                },
            ) from exc
        finally:
            producer_done.set()
            if cancel_event.is_set() or not transcription_complete:
                overlap_cancel.set()
            while consumer.is_alive():
                consumer.join(0.1)
                if cancel_event.is_set() or overlap_cancel.is_set():
                    overlap_cancel.set()
                    break
            self.storage.put_job_metrics(job_id, {**self.storage.get_job_metrics(job_id), **overlap_metrics, "overlap_error": overlap_error[:1]})

        self.storage.update_job(
            job_id,
            video_id=result.media_id or job["video_id"],
            source_platform=result.platform or job["source_platform"],
            title=result.title or job.get("title"),
        )
        source_code = self.subtitle_service._base_language(result.language_code)
        if job["source_language_requested"] in {"zh-CN", "zh-TW"} and source_code == "zh":
            source_code = job["source_language_requested"]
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
                    "words": list(item.words),
                    "speaker_id": item.speaker_id,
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
            if cue.get("words"):
                self.storage.set_cue_words(job_id, index, cue["words"])
            if cue.get("speaker_id"):
                self.storage.upsert_speaker(job_id, cue["speaker_id"], cue["speaker_id"])
                self.storage.set_cue_speaker(job_id, index, cue["speaker_id"])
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

    @staticmethod
    def _translation_batch_timeout(provider: Any) -> int:
        timeout = max(10, int(os.getenv("TRANSLATION_TIMEOUT_SECONDS", "60")))
        if provider.name != "google":
            return timeout
        configured = max(10, int(os.getenv("GOOGLE_BATCH_TIMEOUT_SECONDS", "30")))
        attempts = max(1, int(os.getenv("GOOGLE_RATE_LIMIT_MAX_RETRIES", "2")))
        request_timeout = max(5, int(os.getenv("GOOGLE_TIMEOUT_SECONDS", "20")))
        request_interval = max(0.25, float(os.getenv("GOOGLE_REQUEST_INTERVAL_SECONDS", "1.25")))
        backoff = max(1.0, float(os.getenv("GOOGLE_RATE_LIMIT_BACKOFF_SECONDS", "30")))
        retry_wait = backoff * (2 ** (attempts - 1) - 1)
        worst_case = (attempts * (request_timeout + request_interval)) + retry_wait + 10
        return max(timeout, configured, int(worst_case))

    def _translate(
        self,
        job_id: str,
        job: dict[str, Any],
        cues: list[dict[str, Any]],
        youtube_source: SourceTranscript | None,
        cancel_event: threading.Event,
        started: float,
        *, individual: bool = False,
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
        should_try_youtube = not individual and can_try_youtube and (
            requested_provider == "youtube"
            or (requested_provider == "auto" and not lara_is_configured())
        ) and not is_taiwanese_mandarin_target(target_language)
        if should_try_youtube:
            try:
                if all(cue.get("translated_text") for cue in cues):
                    return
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
                    if cues[index].get("translated_text"):
                        continue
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
            individual or not can_try_youtube or is_taiwanese_mandarin_target(target_language)
        ):
            provider_name = "auto"
        provider = get_translation_provider(provider_name)
        model = getattr(provider, "model", provider.name)
        glossary_terms = self.storage.list_glossary_terms(source_language, target_language)
        glossary_hash = self.storage.glossary_hash(source_language, target_language)
        units = None
        if individual:
            builder = TranslationUnitBuilder.from_environment(job.get("quality_profile", "balanced"))
            builder.max_cues = 1
            units = builder.build(cues)
        self._translate_context_units(
            job_id, job, cues, provider_name, provider, model,
            source_language, target_language, glossary_terms, glossary_hash,
            cancel_event, started, units=units,
        )

    def _translate_context_units(
        self,
        job_id: str,
        job: dict[str, Any],
        cues: list[dict[str, Any]],
        provider_name: str,
        provider: Any,
        model: str,
        source_language: str,
        target_language: str,
        glossary_terms: list[dict[str, Any]],
        glossary_hash: str,
        cancel_event: threading.Event,
        started: float,
        *, units: list | None = None, publish_progress: bool = True,
    ) -> None:
        """Translate conversational units, then map output to immutable cue timecodes."""
        profile = str(job.get("quality_profile") or "balanced")
        units = units if units is not None else TranslationUnitBuilder.from_environment(profile).build(cues)
        total = len(cues)
        completed = sum(1 for cue in cues if cue.get("translated_text"))
        pending: list[tuple[Any, str, str]] = []
        metrics = {"translation_units": len(units), "cache_hits": 0, "provider_requests": 0, "refinement_requests": 0}
        self._check_cancelled(job_id, cancel_event)
        for unit in units:
            if cancel_event.is_set():
                raise PipelineCancelled
            if all(cue.get("translated_text") for cue in unit.cues):
                continue
            context = "\n".join((str(job.get("title") or "")[:200], unit.context_before, unit.source_text, unit.context_after))
            context_hash = stable_hash(context)
            cache_key = stable_hash(
                "translation-unit", STRATEGY_VERSION, unit.source_text,
                source_language, target_language, provider.name, model,
                glossary_hash, profile, context_hash,
            )
            cached = self.storage.get_translation_unit_cache(cache_key)
            actual = {}
            if cached is not None and provider_name == "auto":
                entry = self.storage.get_translation_unit_cache_entry(cache_key)
                if entry:
                    actual = {"provider": entry["provider"], "model": entry["model"], "context_used": entry["provider"] in CONTEXT_PROVIDERS}
                    if hasattr(provider, "cache_compatible") and not provider.cache_compatible(entry["provider"]):
                        cached = None
            if cached is None:
                pending.append((unit, cache_key, context_hash))
                continue
            completed += self._apply_unit_translation(job_id, unit, cached, profile, cache_key, actual)
            metrics["cache_hits"] += 1
            if actual:
                metrics["providers_used"] = list(dict.fromkeys([*metrics.get("providers_used", []), actual["provider"]]))
                self.storage.update_job(job_id, provider_used=" + ".join(metrics["providers_used"]))

        if publish_progress:
            self._translation_progress(job_id, min(completed, total), total, started)

        batch_size = min(64, max(1, int(os.getenv("TRANSLATION_UNIT_BATCH_SIZE", os.getenv("TRANSLATION_BATCH_SIZE", "16")))))
        workers = min(8, max(1, int(os.getenv("TRANSLATION_CONCURRENCY", "3"))))
        if provider.name in {"google", "auto", "local"}:
            # Each unit already groups adjacent captions for context. Serialise
            # Google units to stay below its public endpoint request budget.
            batch_size = min(batch_size, max(1, int(os.getenv("GOOGLE_SAFE_BATCH_SIZE", "16"))))
            workers = 1
            if provider.name in {"auto", "local"}:
                batch_size = min(batch_size, 4)
        timeout = self._translation_batch_timeout(provider)
        batches = (pending[index:index + batch_size] for index in range(0, len(pending), batch_size))
        with NonBlockingThreadPoolExecutor(max_workers=workers, thread_name_prefix="translate-unit") as pool:
            batches = iter(batches)
            futures = {}
            def submit_next():
                batch = next(batches, None)
                if batch is not None:
                    future = pool.submit(self._translate_unit_batch, provider_name, batch, source_language, target_language, job_id, cancel_event, glossary_terms, metrics)
                    futures[future] = (batch, time.monotonic())
            for _ in range(workers):
                submit_next()
            try:
                while futures:
                    ready, _ = wait(futures, timeout=min(0.2, timeout), return_when=FIRST_COMPLETED)
                    self._check_cancelled(job_id, cancel_event)
                    if any(not future.done() and time.monotonic() - submitted > timeout for future, (_, submitted) in futures.items()):
                        raise FuturesTimeoutError()
                    if not ready:
                        continue
                    future = next(iter(ready))
                    batch, _submitted = futures.pop(future)
                    result = future.result()
                    provenance = getattr(result, "provenance", [{} for _ in result])
                    for (unit, cache_key, context_hash), translated, actual in zip(batch, result, provenance, strict=True):
                        translated = self._normalize_translation(translated)
                        self.storage.put_translation_unit_cache(
                            cache_key, source_language=source_language, target_language=target_language,
                            provider=actual.get("provider", provider.name), model=actual.get("model", model), glossary_hash=glossary_hash,
                            strategy_version=STRATEGY_VERSION, context_hash=context_hash,
                            source_text=unit.source_text, translated_text=translated,
                        )
                        completed += self._apply_unit_translation(job_id, unit, translated, profile, cache_key, actual)
                    if any(provenance):
                        used = list(dict.fromkeys(item["provider"] for item in provenance if item))
                        self.storage.update_job(job_id, provider_used=" + ".join(used))
                        metrics["providers_used"] = list(dict.fromkeys([*metrics.get("providers_used", []), *used]))
                        if events := getattr(result, "events", []):
                            metrics["fallback_reason"] = ", ".join(f"{item['provider']}: {item['reason']}" for item in events)
                            metrics["fallback_provider"] = used[-1]
                        self.storage.put_job_metrics(job_id, {**self.storage.get_job_metrics(job_id), **metrics})
                    if publish_progress:
                        self._translation_progress(job_id, min(completed, total), total, started)
                    submit_next()
            except FuturesTimeoutError as exc:
                for future in futures:
                    future.cancel()
                raise TranslationError(f"Dịch theo ngữ cảnh vượt quá timeout {timeout} giây.") from exc
        if not metrics.get("providers_used"):
            self.storage.update_job(job_id, provider_used=provider.name)
        try:
            previous_metrics = self.storage.get_job_metrics(job_id)
            for name in ("cache_hits", "provider_requests", "refinement_requests"):
                metrics[name] += previous_metrics.get(name, 0)
            self.storage.put_job_metrics(job_id, {**previous_metrics, **metrics})
        except Exception:
            # Optional telemetry must not turn persisted translations into a failure.
            pass

    def _translate_unit_batch(self, provider_name: str, batch: list[tuple[Any, str, str]], source_language: str, target_language: str, job_id: str, cancel_event: threading.Event, glossary_terms: list[dict[str, Any]], metrics: dict[str, int] | None = None) -> list[str]:
        protected: list[str] = []
        restorers: list[Callable[[str], str]] = []
        job = self._require_job(job_id)
        for unit, _cache_key, _context_hash in batch:
            text, restore = self._protect_terms(unit.source_text, glossary_terms)
            if provider_name in CONTEXT_PROVIDERS:
                text = "[VSB_CONTEXT]" + json.dumps({"title": str(job.get("title") or "")[:200], "before": unit.context_before, "text": text, "after": unit.context_after}, ensure_ascii=False)
            protected.append(text)
            restorers.append(restore)
        provider = get_translation_provider(provider_name)
        if provider_name == "auto":
            provider.cancel_check = lambda: self._check_cancelled(job_id, cancel_event)
        def request(texts, *, refinement=False):
            if metrics is not None:
                with self._lock:
                    metrics["provider_requests"] += 1
                    metrics["refinement_requests"] += int(refinement)
            return provider.translate_many(texts, source_language, target_language)
        completed_results = [""] * len(batch)
        provenance = [{} for _ in batch]
        route_events = []
        def remember(values, pending_ids):
            details = getattr(values, "provenance", [{} for _ in values])
            route_events.extend(getattr(values, "events", []))
            for index, value, actual in zip(pending_ids, values, details, strict=True):
                if value:
                    completed_results[index] = value
                    provenance[index] = actual
        def pending_request():
            pending_ids = [i for i, value in enumerate(completed_results) if not value]
            try:
                values = request([protected[i] for i in pending_ids])
            except TranslationPartialError as exc:
                remember(exc.results, pending_ids)
                for index, value in zip(pending_ids, exc.results, strict=True):
                    if value:
                        completed_results[index] = value
                        unit, key, _ = batch[index]
                        self._check_cancelled(job_id, cancel_event)
                        self._apply_unit_translation(job_id, unit, restorers[index](value), job.get("quality_profile", "balanced"), key, provenance[index])
                raise exc.cause
            if len(values) != len(pending_ids):
                raise TranslationError("Dịch vụ trả về số đơn vị ngữ cảnh không khớp.")
            remember(values, pending_ids)
            for index, value in zip(pending_ids, values, strict=True):
                completed_results[index] = value
            return completed_results
        translated = self._retry(pending_request, job_id, cancel_event)
        if len(translated) != len(batch):
            raise TranslationError("Dịch vụ trả về số đơn vị ngữ cảnh không khớp.")
        results = [restore(value) for restore, value in zip(restorers, translated, strict=True)]
        for index, ((unit, _, _), value) in enumerate(zip(batch, results, strict=True)):
            if not value.strip():
                raise TranslationError("Dịch vụ trả về bản dịch rỗng; kết quả trước đó vẫn được giữ.")
            warnings = self._unit_warnings(unit.source_text, value)
            if warnings and provider_name == "contextual" and job.get("quality_profile") != "fast":
                # One repair for risky units, never three passes over every cue.
                try:
                    self._check_cancelled(job_id, cancel_event)
                    refined = request([protected[index]], refinement=True)
                    candidate = restorers[index](refined[0])
                    if candidate.strip() and len(self._unit_warnings(unit.source_text, candidate)) < len(warnings):
                        results[index] = candidate
                except (TranslationError, IndexError, TypeError):
                    pass  # Keep the first usable translation.
        if provider_name == "auto":
            from app.translation_auto import RoutedTranslations
            return RoutedTranslations(results, provenance, route_events)
        return results

    @staticmethod
    def _unit_warnings(source: str, translated: str) -> list[str]:
        warnings = []
        if sorted(re.findall(r"\d+(?:[.,]\d+)*", source)) != sorted(re.findall(r"\d+(?:[.,]\d+)*", translated)):
            warnings.append("number_mismatch")
        if re.search(r"ZXQ\d+QXZ", translated, re.I):
            warnings.append("unrestored_term")
        return warnings

    def _apply_unit_translation(self, job_id: str, unit: Any, translated: str, profile: str, cache_key: str, provenance: dict | None = None) -> int:
        parts = split_translation_to_cues(translated, unit.cues)
        metadata = {"strategy": STRATEGY_VERSION, "profile": profile, "cache_key": cache_key,
                    "source_cue_ids": list(unit.cue_indexes),
                    "warnings": self._unit_warnings(unit.source_text, translated) + (["mapping_too_short"] if any(not value for value in parts) else [])}
        if provenance:
            metadata.update(provenance)
            if not provenance.get("context_used"):
                metadata["warnings"].append("sentence_translation_only")
        return self.storage.fill_unit_translations(job_id, unit.unit_id,
            [(int(cue["cue_index"]), part) for cue, part in zip(unit.cues, parts, strict=True)], metadata)

    def _post_process(self, job_id: str) -> None:
        rules = SubtitleRules.from_environment()
        for cue in self.storage.get_cues(job_id):
            normalized = self._normalize_translation(cue["translated_text"])
            normalized = reflow(
                normalized,
                max_chars=rules.max_chars_per_line,
                max_lines=rules.max_lines,
            )
            if normalized != cue["translated_text"]:
                self.storage.set_cue_translation(job_id, cue["cue_index"], normalized)
        cues = self.storage.get_cues(job_id)
        by_id = {cue["cue_index"]: cue for cue in cues}
        for result in validate_cues(cues, rules):
            cue = by_id[result["cue_index"]]
            warnings = result["qa_warnings"] + cue.get("translation_metadata", {}).get("warnings", [])
            self.storage.set_cue_qa(
                job_id, result["cue_index"], "WARNING" if warnings else result["qa_status"], warnings
            )

    def _translation_progress(
        self,
        job_id: str,
        completed: int,
        total: int,
        started: float,
    ) -> None:
        ratio = completed / max(1, total)
        elapsed = max(0.01, time.monotonic() - started)
        eta = max(1, int((elapsed / max(ratio, 0.01)) * (1 - ratio))) if completed else None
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
        base_attempts = max(1, int(os.getenv("PIPELINE_MAX_RETRIES", "3")))
        base_delay = max(0.1, float(os.getenv("RETRY_BASE_SECONDS", "0.8")))
        last_error: Exception | None = None
        attempt = 0
        while True:
            self._check_cancelled(job_id, cancel_event)
            try:
                return operation()
            except PipelineCancelled:
                raise
            except Exception as exc:
                last_error = exc
                if isinstance(exc, TranslationPermanentError):
                    raise
                is_rate_limited = isinstance(exc, TranslationRateLimitError)
                max_attempts = base_attempts
                if is_rate_limited:
                    # Honor the provider-specific budget independently from
                    # general pipeline retries; otherwise a Google 429 silently
                    # inherits the larger retry count and leaves the UI waiting.
                    max_attempts = max(
                        1, int(os.getenv("GOOGLE_RATE_LIMIT_MAX_RETRIES", "2"))
                    )
                if attempt + 1 >= max_attempts:
                    break
                delay = base_delay * (2**attempt)
                delay += random.uniform(0, min(1.0, delay * 0.25))
                error_text = str(exc).casefold()
                if is_rate_limited or any(token in error_text for token in ("too many requests", "rate limit", "429")):
                    rate_limit_delay = max(
                        1.0,
                        float(os.getenv("GOOGLE_RATE_LIMIT_BACKOFF_SECONDS", os.getenv("TRANSLATION_RATE_LIMIT_BACKOFF_SECONDS", "30"))),
                    )
                    delay = max(delay, rate_limit_delay * (2**attempt))
                    delay = max(delay, getattr(exc, "retry_after", 0))
                    delay += random.uniform(0, 1.0)
                    if delay > max(1, float(os.getenv("TRANSLATION_MAX_RETRY_WAIT_SECONDS", "60"))):
                        raise
                    self.storage.update_job(
                        job_id,
                        step="TRANSLATING",
                        eta_seconds=int(delay),
                    )
                metrics = self.storage.get_job_metrics(job_id)
                self.storage.put_job_metrics(job_id, {**metrics, "retry_count": metrics.get("retry_count", 0) + 1})
                cancel_event.wait(delay)
                attempt += 1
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
    def _protect_terms(
        value: str, glossary_terms: list[dict[str, Any]] | None = None
    ) -> tuple[str, Callable[[str], str]]:
        pattern = re.compile(
            r"https?://\S+|www\.\S+|@[A-Za-z0-9_]+|#[A-Za-z0-9_]+|"
            r"\b[A-Z][A-Z0-9_-]{2,}\b|\b[A-Za-z]+\d+[A-Za-z0-9_-]*\b"
        )
        values: list[str] = []

        def replace(match: re.Match) -> str:
            values.append(match.group(0))
            return f"ZXQ{len(values) - 1:03d}QXZ"

        protected = pattern.sub(replace, value)
        for term in sorted(glossary_terms or [], key=lambda item: len(item["source_term"]), reverse=True):
            source = str(term["source_term"])
            if not source:
                continue
            target = source if term.get("do_not_translate") else str(term.get("preferred_translation") or source)
            expression = re.escape(source)
            if re.search(r"[A-Za-z0-9]$", source):
                expression = rf"(?<!\w){expression}(?!\w)"
            flags = 0 if term.get("case_sensitive") else re.I
            def replace_term(match: re.Match, replacement: str = target) -> str:
                values.append(replacement)
                return f"ZXQ{len(values) - 1:03d}QXZ"
            protected = re.sub(expression, replace_term, protected, flags=flags)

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
        if isinstance(exc, TranslationRateLimitError):
            return (
                "translation_rate_limited",
                "Google Translate đang tạm giới hạn số lượt dịch.",
                {"reason": str(exc), "retryable": True},
            )
        if isinstance(exc, TranslationError):
            return "translation_failed", "Không thể dịch phụ đề.", {"reason": str(exc)}
        if isinstance(exc, TranscriptionError):
            return "audio_transcription_failed", "Không thể nhận dạng audio.", {"reason": str(exc)}
        return "pipeline_failed", "Không thể hoàn tất phiên dịch video.", {"reason": str(exc)}
