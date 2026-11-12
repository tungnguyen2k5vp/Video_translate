"""V7.1 uses real temporary SQLite/audio files and mocked external providers."""
import asyncio
import json
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest

from app.dubbing import DubbingError, EdgeTTSProvider
from app.jobs import JobManager
from app.provider_health import ProviderCircuit, retry_after_seconds
from app.realtime import RealtimeSession, RealtimeSessionManager
from app.storage import JobStorage
from app.transcription import TranscribedSegment, TranscriptionResult, WhisperYoutubeTranscriber
from app.translation import GoogleTranslatorProvider, TranslationCircuitOpen, TranslationError, TranslationPartialError, TranslationPermanentError, TranslationRateLimitError
from test_v7_pipeline import pipeline, new_job, translate, Provider


@pytest.fixture(autouse=True)
def provider_state(monkeypatch):
    monkeypatch.setattr(WhisperYoutubeTranscriber, "_last_inference", {"status": "not_checked"})
    monkeypatch.setattr(GoogleTranslatorProvider, "health", ProviderCircuit())
    monkeypatch.setattr(EdgeTTSProvider, "health", ProviderCircuit())
    monkeypatch.setattr(GoogleTranslatorProvider, "_next_request_at", 0)
    monkeypatch.setattr(GoogleTranslatorProvider, "_rate_limit_until", 0)


@pytest.mark.parametrize("value,expected", [("45",45), ("-3",0), ("invalid",0), ("nan",0), (None,0)])
def test_retry_after_seconds(value, expected):
    assert retry_after_seconds(value) == expected


def test_retry_after_http_date():
    with patch("app.provider_health.time.time", return_value=0):
        assert retry_after_seconds("Thu, 01 Jan 1970 00:01:00 GMT") == 60


def test_google_429_opens_circuit_and_honors_retry_after():
    from deep_translator import GoogleTranslator
    response = Mock(status_code=429, headers={"Retry-After": "120"})
    session = Mock()
    session.get.return_value.__enter__ = Mock(return_value=response)
    session.get.return_value.__exit__ = Mock(return_value=False)
    with patch.object(GoogleTranslatorProvider._http, "session", session, create=True):
        translator = GoogleTranslatorProvider._bound_transport(GoogleTranslator(source="en", target="vi"), 5)
        with pytest.raises(TranslationRateLimitError) as error:
            GoogleTranslatorProvider._limited_google_call(lambda: translator.translate("hello"))
        assert error.value.retry_after >= 120
        assert not GoogleTranslatorProvider().health_check()
        with pytest.raises(TranslationCircuitOpen):
            GoogleTranslatorProvider._limited_google_call(lambda: translator.translate("hello"))
        assert session.get.call_count == 1
        assert GoogleTranslatorProvider().capabilities()["status"] == "degraded"


def test_circuit_opens_after_three_transient_failures_and_recovers():
    circuit = ProviderCircuit()
    for _ in range(3):
        circuit.failure("timeout")
    assert circuit.snapshot()["circuit_open"]
    with patch("app.provider_health.time.monotonic", return_value=time.monotonic() + 61):
        assert not circuit.snapshot()["circuit_open"]
    circuit.success()
    assert circuit.snapshot()["status"] == "available"


def test_google_returns_partial_checkpoint_when_later_http_batch_fails(monkeypatch):
    monkeypatch.setenv("GOOGLE_BATCH_CHAR_LIMIT", "500")
    provider = GoogleTranslatorProvider()
    with patch.object(provider, "_translate_context_batch", side_effect=[["Bản đầu."], TranslationRateLimitError("429")]):
        with pytest.raises(TranslationPartialError) as error:
            provider.translate_many(["a" * 450, "b" * 450], "en", "vi")
    assert error.value.results == ["Bản đầu.", ""]


def test_retry_only_sends_missing_units_after_partial_success(pipeline, monkeypatch):
    storage, manager = pipeline
    monkeypatch.setenv("PIPELINE_MAX_RETRIES", "2")
    job_id = new_job(storage, ["First.", "Second."])
    provider = Provider()
    def again(texts, *_):
        assert len(texts) == 1
        assert storage.get_cues(job_id)[0]["translated_text"] == "Câu đầu."
        return ["Câu sau."]
    calls = []
    def operation(texts, *args):
        calls.append(texts)
        if len(calls) == 1:
            raise TranslationPartialError(["Câu đầu.", ""], TranslationError("temporary"))
        return again(texts)
    provider.translate_many = operation
    event = threading.Event()
    with patch.object(event, "wait", return_value=False), patch("app.jobs.get_translation_provider", return_value=provider):
        manager._translate(job_id, storage.get_job(job_id), storage.get_cues(job_id), None, event, time.monotonic())
    assert [r["translated_text"] for r in storage.get_cues(job_id)] == ["Câu đầu.", "Câu sau."]
    assert list(map(len, calls)) == [2,1]


def test_long_retry_after_does_not_block_job_for_minutes(pipeline):
    storage, manager = pipeline
    job_id = new_job(storage, ["First."])
    event = threading.Event()
    with patch.object(event, "wait") as wait:
        with pytest.raises(TranslationRateLimitError):
            manager._retry(Mock(side_effect=TranslationRateLimitError("429", 600)), job_id, event)
        wait.assert_not_called()


def test_unavailable_fallback_is_not_called(pipeline):
    storage, manager = pipeline
    job_id = new_job(storage, ["First."], provider="auto")
    primary = Provider()
    primary.translate_many = Mock(side_effect=TranslationPermanentError("401"))
    fallback = SimpleNamespace(name="google", model="fake", health_check=lambda: False, supports_language=lambda *_: True, translate_many=Mock())
    with patch("app.jobs.lara_is_configured", return_value=True), patch("app.jobs.get_translation_provider", side_effect=lambda name: fallback if name == "google" else primary):
        with pytest.raises(TranslationError):
            manager._translate(job_id, storage.get_job(job_id), storage.get_cues(job_id), None, threading.Event(), time.monotonic())
    fallback.translate_many.assert_not_called()


@pytest.mark.parametrize("failure,attempts", [("403",1), ("empty",2), ("timeout",2)])
def test_tts_failure_preserves_cached_audio_and_has_bounded_retries(failure, attempts, monkeypatch):
    class Rejected(RuntimeError):
        status = 403
    save = AsyncMock(side_effect=Rejected() if failure == "403" else asyncio.TimeoutError() if failure == "timeout" else None)
    communicator = SimpleNamespace(save=save)
    with TemporaryDirectory() as directory:
        audio = Path(directory) / "cached.mp3"
        audio.write_bytes(b"ID3-original-cache")
        with patch("edge_tts.Communicate", return_value=communicator), patch("app.dubbing.time.sleep"):
            with pytest.raises(DubbingError):
                EdgeTTSProvider().synthesize("Xin chào", audio, "vi-VN-HoaiMyNeural", 1)
        assert save.call_count == attempts
        assert audio.read_bytes() == b"ID3-original-cache"
        assert EdgeTTSProvider().capabilities()["status"] == "degraded"


def test_missing_tts_dependency_is_unavailable():
    with patch("app.dubbing.edge_tts_is_available", return_value=False):
        assert EdgeTTSProvider().capabilities()["status"] == "unavailable"
        assert not EdgeTTSProvider().health_check()


def test_inference_oom_falls_back_without_publishing_partial_segments():
    transcriber = WhisperYoutubeTranscriber()
    transcriber.device, transcriber.compute_type = "cuda", "float16"
    failing = SimpleNamespace(transcribe=Mock(side_effect=RuntimeError("CUDA out of memory")))
    cpu = SimpleNamespace(transcribe=Mock(return_value=([SimpleNamespace(text="done")], "info")))
    with patch.object(transcriber, "_get_model", return_value=cpu):
        rows, info = transcriber._infer(failing, "fixture.wav")
    assert rows[0].text == "done" and info == "info"
    assert transcriber.device == "cpu" and transcriber.batch_size == 1
    assert transcriber._last_inference["device"] == "cpu"
    assert transcriber._last_inference["status"] == "available"


def make_realtime(texts):
    asr = SimpleNamespace(transcribe=Mock(side_effect=[(text,"en",1) for text in texts]))
    manager = RealtimeSessionManager(asr)
    session = manager.create({"source_language":"en"})
    provider = SimpleNamespace(translate_many=Mock(return_value=["Bản dịch hoàn chỉnh."]))
    return manager, session, provider


def append_audio(session, seconds=1):
    session.pcm_parts.append(b"\0\0" * int(16000 * seconds))
    session.buffer_start = 0
    session.buffer_end += seconds


def test_incremental_hypotheses_share_id_and_only_final_is_translated():
    manager, session, provider = make_realtime(["I don't", "I don't think", "I don't think so.", "I don't think so."])
    events = []
    with patch("app.realtime.get_translation_provider", return_value=provider):
        for _ in range(4):
            append_audio(session)
            events.append(manager._flush_audio(session))
    assert [e["type"] for e in events] == ["partial"] * 3 + ["final"]
    assert events[1]["stable_text"] == "I don't"
    assert len({e["segment_id"] for e in events}) == 1
    assert provider.translate_many.call_count == 1
    assert len(session.context.snapshot()) == 1 and not session.pcm_parts


@pytest.mark.parametrize("mode,limit", [("fast",5), ("balanced",8), ("accurate",12)])
def test_realtime_commit_deadline_bounds_audio_and_wait(mode, limit):
    manager, session, provider = make_realtime(["unfinished thought"])
    session.latency_mode = mode
    append_audio(session, limit)
    with patch("app.realtime.get_translation_provider", return_value=provider):
        result = manager._flush_audio(session)
    assert result["type"] == "final" and result["commit_reason"] == "max_window"
    assert not session.pcm_parts


def test_realtime_seek_discards_inflight_hypothesis():
    manager, session, provider = make_realtime([])
    append_audio(session)
    def reset(*_):
        session.reset(10)
        return "stale.", "en", 1
    manager.asr_provider.transcribe.side_effect = reset
    with patch("app.realtime.get_translation_provider", return_value=provider):
        assert manager._flush_audio(session, True) is None
    provider.translate_many.assert_not_called()
    assert not session.context.snapshot()


def test_realtime_provider_failure_pauses_and_keeps_bounded_window():
    manager, session, provider = make_realtime(["Ready."])
    append_audio(session, 8)
    provider.translate_many.side_effect = TranslationRateLimitError("429")
    with patch("app.realtime.get_translation_provider", return_value=provider):
        with pytest.raises(TranslationError):
            manager._flush_audio(session)
    assert session.paused and sum(map(len,session.pcm_parts)) == 8 * 32000
    assert asyncio.run(manager.process_audio(session, {"chunk_id":"ignored"})) is None


def test_asr_translation_overlap_has_backpressure_and_keeps_context_and_manual_edits(pipeline, monkeypatch):
    storage, manager = pipeline
    monkeypatch.setenv("ENABLE_ASR_TRANSLATION_OVERLAP", "true")
    monkeypatch.setenv("ASR_TRANSLATION_QUEUE_SIZE", "1")
    job = storage.create_job(signature="overlap", video_id="fixture", video_url="https://example.com/fixture", source_platform="fixture", source_language="en", target_language="vi", provider="contextual", auto_transcribe=True)
    storage.upsert_cue(job["id"], 0, 0, 2, "Sentence zero.")
    storage.update_cue_translation(job["id"], 0, "Bản sửa của tôi.")
    translated = threading.Event()
    payloads = []
    provider = Provider()
    def translate_many(texts, *_):
        payloads.extend(json.loads(text[len("[VSB_CONTEXT]"):]) for text in texts)
        translated.set()
        time.sleep(.01)
        return ["Bản dịch đầy đủ cho câu nguồn." for _ in texts]
    provider.translate_many = translate_many
    segments = [TranscribedSegment(i * 2, 2, f"Sentence {i}.", language_code="en") for i in range(20)]
    def transcribe(*_, segment_callback, **__):
        for index, segment in enumerate(segments):
            segment_callback(segment)
            if index == 5:
                assert translated.wait(2), "Translation did not start before ASR completed"
        return TranscriptionResult("en", 1, segments)
    manager.subtitle_service.transcriber = SimpleNamespace(transcribe=transcribe)
    with patch("app.jobs.get_translation_provider", return_value=provider):
        manager._run(job["id"], threading.Event())
    assert storage.get_job(job["id"])["status"] == "COMPLETED"
    assert storage.get_cues(job["id"])[0]["translated_text"] == "Bản sửa của tôi."
    metrics = storage.get_job_metrics(job["id"])
    assert metrics["overlap_error"] == []
    assert metrics["overlap_units"] > 0 and metrics["overlap_queue_peak"] <= 1
    assert metrics["overlap_window_peak"] <= 8
    first = next(p for p in payloads if p["text"] == "Sentence 1.")
    assert first["before"] == "Sentence 0." and first["after"] == "Sentence 2."


@pytest.mark.parametrize("action,status", [("pause", "PAUSED"), ("cancel", "CANCELLED")])
def test_overlap_cancels_full_queue_and_resumes_checkpoint(pipeline, monkeypatch, action, status):
    storage, manager = pipeline
    monkeypatch.setenv("ENABLE_ASR_TRANSLATION_OVERLAP", "true")
    monkeypatch.setenv("ASR_TRANSLATION_QUEUE_SIZE", "1")
    job = storage.create_job(signature=action, video_id="fixture", video_url="https://example.com/fixture", source_platform="fixture", source_language="en", target_language="vi", provider="contextual", auto_transcribe=True)
    provider = Provider()
    entered, release = threading.Event(), threading.Event()
    original = provider.translate_many
    def blocked(*args):
        entered.set()
        assert release.wait(5)
        return original(*args)
    provider.translate_many = blocked
    segments = [TranscribedSegment(i * 2, 2, f"Sentence {i}.", language_code="en") for i in range(30)]
    def transcribe(*_, segment_callback, **__):
        for segment in segments:
            segment_callback(segment)
        return TranscriptionResult("en", 1, segments)
    manager.subtitle_service.transcriber = SimpleNamespace(transcribe=transcribe)
    with patch("app.jobs.get_translation_provider", return_value=provider):
        manager._submit(job["id"])
        assert entered.wait(3)
        storage.update_cue_translation(job["id"], 0, "Manual checkpoint.")
        getattr(manager, action)(job["id"])
        deadline = time.monotonic() + 3
        while storage.get_job(job["id"])["status"] != status and time.monotonic() < deadline:
            time.sleep(.02)
        assert storage.get_job(job["id"])["status"] == status
        release.set()
        deadline = time.monotonic() + 3
        while job["id"] in manager._futures and time.monotonic() < deadline:
            time.sleep(.02)
        provider.translate_many = original
        manager.resume(job["id"])
        future = manager._futures.get(job["id"])
        if future:
            future.result(timeout=15)
    assert storage.get_job(job["id"])["status"] == "COMPLETED"
    assert len(storage.get_cues(job["id"])) == 30
    assert storage.get_cues(job["id"])[0]["translated_text"] == "Manual checkpoint."


def test_google_unobserved_is_not_a_verified_fallback():
    assert GoogleTranslatorProvider().capabilities()["status"] == "not_checked"
    assert not GoogleTranslatorProvider().health_check()


def test_overlap_manual_only_history_does_not_grow_context(pipeline, monkeypatch):
    storage, manager = pipeline
    monkeypatch.setenv("ENABLE_ASR_TRANSLATION_OVERLAP", "true")
    job = storage.create_job(signature="manual-only", video_id="fixture", video_url="https://example.com/fixture", source_platform="fixture", source_language="en", target_language="vi", provider="contextual", auto_transcribe=True)
    segments = [TranscribedSegment(i * 2, 2, f"Sentence {i}.", language_code="en") for i in range(60)]
    for index, segment in enumerate(segments):
        storage.upsert_cue(job["id"], index, segment.start, segment.duration, segment.text)
        storage.update_cue_translation(job["id"], index, f"Manual {index}.")
    def transcribe(*_, segment_callback, **__):
        for segment in segments:
            segment_callback(segment)
        return TranscriptionResult("en", 1, segments)
    manager.subtitle_service.transcriber = SimpleNamespace(transcribe=transcribe)
    provider = Provider()
    with patch("app.jobs.get_translation_provider", return_value=provider):
        manager._run(job["id"], threading.Event())
    assert storage.get_job(job["id"])["status"] == "COMPLETED"
    assert storage.get_job_metrics(job["id"])["overlap_window_peak"] <= 8
    assert not provider.requests


def test_cuda_missing_libraries_selects_cpu(monkeypatch):
    from app.hardware import select_compute_plan
    monkeypatch.setenv("WHISPER_DEVICE", "auto")
    monkeypatch.setenv("WHISPER_COMPUTE_TYPE", "auto")
    with patch("app.hardware.probe_compute", return_value={"cuda_devices": 1, "vram_mib": 4096, "gpu_name": "fixture"}), patch("app.hardware.ctypes.WinDLL", side_effect=OSError("missing DLL")):
        plan = select_compute_plan()
    assert plan.device == "cpu" and plan.compute_type == "int8"
