"""V7 regressions use temporary SQLite files and deterministic provider doubles."""
import json
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

import pytest

from app.jobs import JobManager
from app.media import VideoExporter, cues_to_srt, cues_to_vtt
from app.realtime import ContextBuffer, RealtimeSession, RealtimeSessionManager
from app.storage import JobStorage
from app.translation import GoogleTranslatorProvider, TranslationError, TranslationPermanentError
from app.translation_units import TranslationUnitBuilder, split_translation_to_cues


def cue(index, text, **extra):
    return dict(cue_index=index, original_text=text, start=index * 2, duration=2, **extra)


@pytest.fixture
def pipeline():
    with TemporaryDirectory(prefix="vietsub-v7-test-") as directory:
        storage = JobStorage(Path(directory) / "fixture.sqlite3")
        storage.initialize()
        manager = JobManager(storage)
        yield storage, manager
        manager.executor.shutdown(wait=True)


def new_job(storage, texts, profile="balanced", provider="contextual"):
    job = storage.create_job(signature=str(time.monotonic_ns()), video_id="fixture", video_url="https://example.com/fixture", source_language="en", target_language="vi", provider=provider, auto_transcribe=False, quality_profile=profile)
    storage.update_job(job["id"], source_language="en", source_kind="youtube_captions")
    for index, text in enumerate(texts):
        storage.upsert_cue(job["id"], index, index * 2, 2, text)
    return job["id"]


class Provider:
    name = "contextual"
    model = "fixture"

    def __init__(self):
        self.requests = []

    def translate_many(self, texts, *_):
        self.requests.append(texts)
        return ["Bản dịch " + json.loads(text[len("[VSB_CONTEXT]"):])["text"] for text in texts]


def translate(storage, manager, job_id, provider):
    with patch("app.jobs.get_translation_provider", return_value=provider):
        manager._translate(job_id, storage.get_job(job_id), storage.get_cues(job_id), None, threading.Event(), time.monotonic())


def test_context_uses_positions_not_sparse_ids_and_includes_locked_neighbors():
    units = TranslationUnitBuilder().build([
        cue(10, "Before.", manual_translation=True), cue(30, "Current."), cue(50, "After."),
    ])
    assert units[0].context_before == "Before."
    assert units[0].context_after == "After."
    assert units[0].cue_indexes == (30,)


@pytest.mark.parametrize("texts,expected", [
    (["I don't think", "that's what he meant."], "I don't think that's what he meant."),
    (["我覺得", "這不太對。"], "我覺得這不太對。"),
    (["我觉得", "这不太对。"], "我觉得这不太对。"),
])
def test_multilingual_utterances(texts, expected):
    rows = [cue(index, text) for index, text in enumerate(texts)]
    units = TranslationUnitBuilder().build(rows)
    assert len(units) == 1
    assert units[0].source_text == expected


def test_context_budget_counts_utterances_and_is_bounded():
    units = TranslationUnitBuilder(context_chars=100).build([cue(n, "x" * 200 + ".") for n in range(12)])
    assert all(len(unit.context_before) + len(unit.context_after) <= 100 for unit in units)


@pytest.mark.parametrize("extra", [{"speaker_id": "b"}, {"start": 20}])
def test_units_respect_speaker_and_pause(extra):
    second = cue(1, "next", speaker_id="a")
    second.update(extra)
    assert len(TranslationUnitBuilder().build([cue(0, "first", speaker_id="a"), second])) == 2


def test_mixed_language_mapping_preserves_spaces_and_every_token():
    rows = (cue(0, "first"), cue(1, "second"))
    text = "Tôi dùng 中文 và tiếng Việt mỗi ngày."
    parts = split_translation_to_cues(text, rows)
    assert " ".join(parts) == text
    assert all(len(part.split()) >= 2 for part in parts)
    assert len(split_translation_to_cues("Hi", rows)) == 2


@pytest.mark.parametrize("profile", ["fast", "balanced", "accurate"])
def test_profiles_keep_complete_utterances_and_resume_without_provider(pipeline, profile):
    storage, manager = pipeline
    job_id = new_job(storage, ["I don't think", "that's what he meant."], profile)
    provider = Provider()
    translate(storage, manager, job_id, provider)
    assert len(provider.requests) == 1
    assert len(provider.requests[0]) == 1
    payload = json.loads(provider.requests[0][0][len("[VSB_CONTEXT]"):])
    assert payload["text"] == "I don't think that's what he meant."
    before = storage.get_cues(job_id)
    translate(storage, manager, job_id, provider)
    assert len(provider.requests) == 1
    assert storage.get_cues(job_id) == before
    assert storage.get_job(job_id)["completed_segments"] == 2


def test_balanced_cache_separates_context_but_reuses_identical_context(pipeline):
    storage, manager = pipeline
    provider = Provider()
    for before in ["A bank loan.", "A river bank.", "A river bank."]:
        translate(storage, manager, new_job(storage, [before, "It is steep."]), provider)
    assert len(provider.requests) == 2
    with storage._connect() as connection:
        assert connection.execute("SELECT count(distinct context_hash) FROM translation_unit_cache WHERE source_text='It is steep.'").fetchone()[0] == 2


def test_completed_and_manual_cues_win_even_if_edited_during_request(pipeline):
    storage, manager = pipeline
    job_id = new_job(storage, ["first fragment", "second fragment"])
    rows = storage.get_cues(job_id)
    unit = TranslationUnitBuilder().build(rows)[0]
    storage.update_cue_translation(job_id, 0, "Nội dung của tôi")
    manager._apply_unit_translation(job_id, unit, "Đây là bản dịch cho cả câu.", "balanced", "key")
    storage.upsert_cue(job_id, 0, 0, 2, "first fragment", "Overwritten?")
    assert storage.get_cues(job_id)[0]["translated_text"] == "Nội dung của tôi"
    assert storage.get_cues(job_id)[1]["translated_text"]


def test_refinement_only_repairs_risky_units_and_keeps_best_on_error(pipeline):
    storage, manager = pipeline
    job_id = new_job(storage, ["There are 42 items.", "Fine."])
    provider = Provider()
    provider.translate_many = Mock(side_effect=[["Có nhiều món.", "Ổn."], TranslationError("temporary")])
    translate(storage, manager, job_id, provider)
    assert provider.translate_many.call_count == 2
    assert storage.get_cues(job_id)[0]["translated_text"] == "Có nhiều món."
    assert "number_mismatch" in storage.get_cues(job_id)[0]["translation_metadata"]["warnings"]


def test_permanent_provider_errors_are_not_retried(pipeline):
    storage, manager = pipeline
    job_id = new_job(storage, ["Hello."])
    operation = Mock(side_effect=TranslationPermanentError("HTTP 401"))
    with pytest.raises(TranslationPermanentError):
        manager._retry(operation, job_id, threading.Event())
    assert operation.call_count == 1


def test_transient_provider_retry_is_bounded_and_cancel_aware(pipeline, monkeypatch):
    storage, manager = pipeline
    job_id = new_job(storage, ["Hello."])
    monkeypatch.setenv("PIPELINE_MAX_RETRIES", "2")
    operation = Mock(side_effect=TranslationError("temporary"))
    event = threading.Event()
    with patch.object(event, "wait") as wait:
        with pytest.raises(TranslationError):
            manager._retry(operation, job_id, event)
    assert operation.call_count == 2
    assert wait.call_count == 1


def test_bounded_submission_does_not_queue_entire_video(pipeline, monkeypatch):
    storage, manager = pipeline
    monkeypatch.setenv("TRANSLATION_UNIT_BATCH_SIZE", "1")
    monkeypatch.setenv("TRANSLATION_CONCURRENCY", "2")
    job_id = new_job(storage, [f"Sentence {n}." for n in range(10)])
    from app.jobs import NonBlockingThreadPoolExecutor
    release = threading.Event()
    submitted = []
    original = NonBlockingThreadPoolExecutor.submit
    def submit(self, fn, *args, **kwargs):
        submitted.append(1)
        def blocked():
            assert release.wait(3)
            return fn(*args, **kwargs)
        return original(self, blocked)
    provider = Provider()
    errors = []
    def run():
        try:
            translate(storage, manager, job_id, provider)
        except Exception as exc:
            errors.append(exc)
    with patch.object(NonBlockingThreadPoolExecutor, "submit", submit):
        thread = threading.Thread(target=run)
        thread.start()
        deadline = time.monotonic() + 2
        while len(submitted) < 2 and time.monotonic() < deadline:
            time.sleep(.01)
        try:
            assert len(submitted) == 2
        finally:
            release.set()
            thread.join(5)
    assert not thread.is_alive()
    assert not errors
    assert len(submitted) == 10


def test_contextual_realtime_uses_only_bounded_committed_history():
    session = RealtimeSession("fixture", context=ContextBuffer(99999))
    for _ in range(30):
        session.context.append("a" * 2000, "b" * 2000)
    assert len(session.context.snapshot()) == 16
    data = RealtimeSessionManager._translation_input(session, "current", "contextual")
    payload = json.loads(data[len("[VSB_CONTEXT]"):])
    assert payload["text"] == "current"
    assert len(payload["before"]) == 3
    assert len(data) < 3300
    assert RealtimeSessionManager._translation_input(session, "current", "google") == "current"


def test_google_transport_sets_real_timeout_and_reuses_session():
    from deep_translator import GoogleTranslator
    session = MagicMock()
    response = session.get.return_value.__enter__.return_value
    response.status_code = 200
    response.text = '<div class="t0">Xin chào</div>'
    with patch.object(GoogleTranslatorProvider._http, "session", session, create=True):
        for _ in range(2):
            client = GoogleTranslatorProvider._bound_transport(GoogleTranslator(source="en", target="vi"), 7)
            assert client.translate("Hello") == "Xin chào"
    assert session.get.call_count == 2
    assert session.get.call_args.kwargs["timeout"] == 7


def test_split_clears_stale_word_alignment_and_rejects_tiny_durations(pipeline):
    storage, _ = pipeline
    job_id = new_job(storage, ["Hello world"])
    storage.set_cue_words(job_id, 0, [{"word": "Hello", "start": 0, "end": 1}])
    with pytest.raises(ValueError):
        storage.split_cue(job_id, 0, .01, "Hello", "world")
    rows = storage.split_cue(job_id, 0, 1, "Hello", "world", "Xin", "chào")
    assert all(row["words"] is None for row in rows)
    assert all(row["manual_translation"] for row in rows)
    assert "00:00:01,000 --> 00:00:02,000" in cues_to_srt(rows)
    assert "00:00:01.000 --> 00:00:02.000" in cues_to_vtt(rows)


def test_export_positions_match_ass_alignment():
    assert "Alignment=8" in VideoExporter._build_force_style({"position": "top"})
    assert "Alignment=5" in VideoExporter._build_force_style({"position": "middle"})


def test_gpu_load_failure_updates_cpu_batch_runtime():
    from app.transcription import WhisperYoutubeTranscriber
    transcriber = WhisperYoutubeTranscriber()
    transcriber.device = "cuda"
    transcriber.compute_type = "float16"
    transcriber.batch_size = 8
    constructor = Mock(side_effect=[RuntimeError("CUDA unavailable"), object()])
    transcriber._load_model(constructor)
    assert transcriber.device == "cpu"
    assert transcriber.compute_type == "int8"
    assert transcriber.batch_size == 2
    assert constructor.call_args.kwargs["device"] == "cpu"


def test_failed_batch_preserves_checkpoint_and_resume_only_fills_missing(pipeline, monkeypatch):
    storage, manager = pipeline
    monkeypatch.setenv("TRANSLATION_UNIT_BATCH_SIZE", "1")
    monkeypatch.setenv("TRANSLATION_CONCURRENCY", "1")
    monkeypatch.setenv("PIPELINE_MAX_RETRIES", "1")
    job_id = new_job(storage, ["First.", "Second."])
    provider = Provider()
    provider.translate_many = Mock(side_effect=[["Câu đầu."], TranslationError("offline")])
    with pytest.raises(TranslationError):
        translate(storage, manager, job_id, provider)
    assert storage.count_translated_cues(job_id) == 1
    provider = Provider()
    translate(storage, manager, job_id, provider)
    assert storage.count_translated_cues(job_id) == 2
    assert len(provider.requests[0]) == 1
    assert storage.get_cues(job_id)[0]["translated_text"] == "Câu đầu."


def test_interrupted_asr_is_not_mistaken_for_complete_transcript(pipeline):
    from app.transcription import TranscribedSegment, TranscriptionResult
    storage, manager = pipeline
    job = storage.create_job(signature="interrupted", video_id="fixture", video_url="https://example.com/fixture", source_platform="fixture", source_language="en", target_language="vi", provider="contextual", auto_transcribe=True)
    storage.upsert_cue(job["id"], 0, 0, 2, "First.")
    storage.update_cue_translation(job["id"], 0, "Câu của tôi.")
    transcribe = Mock(return_value=TranscriptionResult(language_code="en", language_probability=1, segments=[TranscribedSegment(0, 2, "First."), TranscribedSegment(2, 2, "Second.")]))
    manager.subtitle_service.transcriber = SimpleNamespace(transcribe=transcribe)
    with patch("app.jobs.get_translation_provider", return_value=Provider()):
        manager._run(job["id"], threading.Event())
    assert transcribe.call_count == 1
    assert storage.get_job(job["id"])["status"] == "COMPLETED"
    rows = storage.get_cues(job["id"])
    assert len(rows) == 2
    assert rows[0]["translated_text"] == "Câu của tôi."
    assert rows[1]["translated_text"]


def test_manual_edits_invalidate_stale_export_without_deleting_artifact(pipeline):
    storage, _ = pipeline
    job_id = new_job(storage, ["First."])
    storage.update_job(job_id, export_status="COMPLETED", export_path="preserved.mp4")
    storage.update_cue_translation(job_id, 0, "Đã sửa.")
    job = storage.get_job(job_id)
    assert job["export_status"] == "NOT_STARTED"
    assert job["export_path"] == "preserved.mp4"


def test_auto_provider_fallback_preserves_completed_units(pipeline, monkeypatch):
    from app import translation_auto as routing
    from app.provider_health import ProviderCircuit
    storage, manager = pipeline
    monkeypatch.setenv("TRANSLATION_UNIT_BATCH_SIZE", "1")
    monkeypatch.setenv("TRANSLATION_CONCURRENCY", "1")
    monkeypatch.setenv("PIPELINE_MAX_RETRIES", "1")
    job_id = new_job(storage, ["First.", "Second."], provider="auto")
    primary = Provider()
    primary.translate_many = Mock(side_effect=[["Câu đầu."], TranslationPermanentError("unavailable")])
    fallback = SimpleNamespace(name="google", model="fixture", translate_many=Mock(return_value=["Câu sau."]), health_check=lambda: True, supports_language=lambda *_: True)
    monkeypatch.setattr(routing, "_circuits", {name: ProviderCircuit() for name in routing._circuits})
    monkeypatch.setattr(routing, "configured", lambda name: name in {"lara", "google"})
    with patch.object(GoogleTranslatorProvider, "health_check", return_value=True), patch("app.translation_auto.get_translation_provider", side_effect=lambda name: fallback if name == "google" else primary):
        manager._translate(job_id, storage.get_job(job_id), storage.get_cues(job_id), None, threading.Event(), time.monotonic())
    assert [row["translated_text"] for row in storage.get_cues(job_id)] == ["Câu đầu.", "Câu sau."]
    assert fallback.translate_many.call_count == 1
    assert storage.get_job(job_id)["provider_used"] == "google"


@pytest.mark.parametrize("cached", [False, True])
def test_short_unit_automatically_repairs_missing_cue_and_completes(pipeline, cached):
    storage, manager = pipeline
    job_id = new_job(storage, ["Are", "you okay?"])
    provider = Provider()
    provider.translate_many = Mock(return_value=["Aitor"])
    with patch("app.jobs.get_translation_provider", return_value=provider):
        if cached:
            manager._translate(job_id, storage.get_job(job_id), storage.get_cues(job_id), None, threading.Event(), time.monotonic())
            assert storage.count_translated_cues(job_id) == 1
        manager._run(job_id, threading.Event())
    rows = storage.get_cues(job_id)
    job = storage.get_job(job_id)
    assert job["status"] == "COMPLETED" and job["completed_segments"] == job["total_segments"] == 2
    assert [row["translated_text"] for row in rows] == ["Aitor", "Aitor"]
    assert [(row["start"], row["duration"]) for row in rows] == [(0, 2), (2, 2)]
    assert rows[1]["translation_metadata"]["source_cue_ids"] == [1]
    assert provider.translate_many.call_count == 2
    assert [json.loads(call.args[0][0][len("[VSB_CONTEXT]"):])["text"] for call in provider.translate_many.call_args_list] == ["Are you okay?", "you okay?"]


def test_failed_short_unit_repair_reports_actual_count_and_can_resume(pipeline):
    storage, manager = pipeline
    job_id = new_job(storage, ["Are", "you okay?"])
    provider = Provider()
    provider.translate_many = Mock(side_effect=[["Aitor"], TranslationPermanentError("401"), ["Aitor"]])
    with patch("app.jobs.get_translation_provider", return_value=provider):
        manager._run(job_id, threading.Event())
        failed = storage.get_job(job_id)
        assert failed["status"] == "FAILED" and failed["completed_segments"] == 1
        assert [row["translated_text"] for row in storage.get_cues(job_id)] == ["Aitor", ""]
        manager._run(job_id, threading.Event())
    assert storage.get_job(job_id)["status"] == "COMPLETED"
    assert storage.count_translated_cues(job_id) == 2
    assert provider.translate_many.call_count == 3


def test_repeated_name_fills_each_timestamp_without_retranslating_name(pipeline):
    storage, manager = pipeline
    job_id = new_job(storage, ["Aitor", "Aitor"])
    provider = Provider()
    provider.translate_many = Mock(side_effect=[["Aitor"], AssertionError("Name must not be translated again")])
    with patch("app.jobs.get_translation_provider", return_value=provider):
        manager._run(job_id, threading.Event())
    assert storage.get_job(job_id)["status"] == "COMPLETED"
    assert [row["translated_text"] for row in storage.get_cues(job_id)] == ["Aitor", "Aitor"]
    assert provider.translate_many.call_count == 1


def test_empty_mapping_is_not_counted_or_written_as_success(pipeline):
    storage, _ = pipeline
    job_id = new_job(storage, ["first", "second", "third"])
    assert storage.fill_unit_translations(job_id, "u0-2", [(0, "Aitor"), (1, ""), (2, " \t\u00a0")], {}) == 1
    assert storage.count_translated_cues(job_id) == 1
    storage.set_cue_translation(job_id, 1, " \t\u00a0")
    assert storage.count_translated_cues(job_id) == 1


def test_reused_model_restores_actual_cpu_fallback_plan():
    from app.hardware import ComputePlan
    from app.transcription import WhisperYoutubeTranscriber
    plan = ComputePlan("cuda", "float16", 8, "fixture")
    actual = ComputePlan("cpu", "int8", 2, "fixture fallback")
    key = ("base", "cuda", "float16")
    model = object()
    with patch("app.transcription.select_compute_plan", return_value=plan), patch.object(WhisperYoutubeTranscriber, "_models", {key: model}), patch.object(WhisperYoutubeTranscriber, "_model_plans", {key: actual}):
        transcriber = WhisperYoutubeTranscriber()
        transcriber.model_name = "base"
        assert transcriber._get_model() is model
        assert (transcriber.device, transcriber.compute_type, transcriber.batch_size) == ("cpu", "int8", 2)


def test_voice_preview_validates_voice_and_returns_safe_provider_error(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    from app import storage as storage_module
    with TemporaryDirectory(prefix="vietsub-v7-voice-") as directory:
        monkeypatch.setattr(storage_module, "DATA_DIR", Path(directory))
        client = TestClient(app)
        assert client.get("/api/v1/voices/preview.mp3", params={"voice": "../invalid"}).status_code == 422
        with patch("app.main.EdgeTTSProvider.synthesize", side_effect=RuntimeError("private provider URL")):
            response = client.get("/api/v1/voices/preview.mp3")
        assert response.status_code == 502
        assert "private provider URL" not in response.text
