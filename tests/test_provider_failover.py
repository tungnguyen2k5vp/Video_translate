"""Provider failures use real routing/checkpoints and fake network responses."""
import json
import threading
import time
import urllib.error
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from app import translation_auto as routing
from app.jobs import JobManager
from app.provider_health import ProviderCircuit
from app.realtime import RealtimeSessionManager
from app.storage import JobStorage
from app.translation import OpenAICompatibleContextProvider, TranslationError, TranslationPartialError, TranslationPermanentError, TranslationRateLimitError


@pytest.fixture
def route(monkeypatch):
    monkeypatch.setattr(routing, "_circuits", {name: ProviderCircuit() for name in routing._circuits})
    providers = {}
    monkeypatch.setattr(routing, "configured", lambda name: name in providers)
    monkeypatch.setattr(routing, "OpenAICompatibleContextProvider", lambda name, **_: providers[name])
    monkeypatch.setattr(routing, "get_translation_provider", lambda name: providers[name])
    return providers


def provider(name, operation):
    return SimpleNamespace(name=name, model="fixture-" + name, supports_language=lambda *_: True, translate_many=Mock(side_effect=operation))


def contextual(text, before="Previous dialogue."):
    return "[VSB_CONTEXT]" + json.dumps({"text": text, "before": before, "after": ""})


@pytest.fixture
def checkpoint():
    with TemporaryDirectory(prefix="vietsub-failover-") as directory:
        storage = JobStorage(Path(directory) / "jobs.sqlite3")
        storage.initialize()
        yield storage


def test_429_switches_with_same_context_and_shared_retry_after(route):
    route["gemini"] = provider("gemini", TranslationRateLimitError("429", 120))
    route["groq"] = provider("groq", lambda *_: ["Có 42 món."])
    text = contextual("There are 42 items.")
    first = routing.AutoTranslatorProvider(realtime=True).translate_many([text], "en")
    second = routing.AutoTranslatorProvider().translate_many([text], "en")
    assert first == second == ["Có 42 món."]
    assert route["gemini"].translate_many.call_count == 1
    assert route["groq"].translate_many.call_args.args[0] == [text]
    assert first.provenance[0]["provider"] == "groq"
    assert first.provenance[0]["context_used"]
    assert routing._circuits["gemini"].snapshot()["retry_after_seconds"] >= 119
    assert first.events == [{"provider": "gemini", "reason": "HTTP_429"}]


def test_partial_batch_keeps_good_unit_and_only_sends_missing_to_local(route):
    route["gemini"] = provider("gemini", TranslationPartialError(["Câu đầu.", ""], TranslationRateLimitError("429")))
    route["local"] = provider("local", lambda *_: ["Câu sau."])
    result = routing.AutoTranslatorProvider().translate_many([contextual("First."), contextual("Second.")], "en")
    assert result == ["Câu đầu.", "Câu sau."]
    assert route["local"].translate_many.call_args.args[0] == ["Second."]
    assert [item["provider"] for item in result.provenance] == ["gemini", "local"]
    assert not result.provenance[1]["context_used"]


def test_wrong_numbers_and_glossary_tokens_are_rejected_before_commit(route):
    route["gemini"] = provider("gemini", lambda *_: ["Có 7 món."])
    route["groq"] = provider("groq", lambda *_: ["Có 42 món ZXQ000QXZ."])
    result = routing.AutoTranslatorProvider().translate_many([contextual("There are 42 ZXQ000QXZ items.")], "en")
    assert result == ["Có 42 món ZXQ000QXZ."]
    assert result.provenance[0]["provider"] == "groq"
    assert routing._circuits["gemini"].snapshot()["circuit_open"]


def test_exhausted_chain_keeps_partial_checkpoint_without_repeating_requests(route, checkpoint):
    route["gemini"] = provider("gemini", TranslationPartialError(["Câu đầu.", ""], TranslationPermanentError("401")))
    storage = checkpoint
    manager = JobManager(storage)
    job = storage.create_job(signature="partial", video_id="fixture", video_url="https://example.com/fixture", source_language="en", target_language="vi", provider="auto", auto_transcribe=False)
    for index, text in enumerate(["First.", "Second."]):
        storage.upsert_cue(job["id"], index, index * 2, 2, text)
    try:
        with pytest.raises(TranslationError):
            manager._translate(job["id"], storage.get_job(job["id"]), storage.get_cues(job["id"]), None, threading.Event(), time.monotonic())
        assert [row["translated_text"] for row in storage.get_cues(job["id"])] == ["Câu đầu.", ""]
        route["local"] = provider("local", lambda *_: ["Câu sau."])
        manager._translate(job["id"], storage.get_job(job["id"]), storage.get_cues(job["id"]), None, threading.Event(), time.monotonic())
        rows = storage.get_cues(job["id"])
        assert [row["translated_text"] for row in rows] == ["Câu đầu.", "Câu sau."]
        assert route["gemini"].translate_many.call_count == 1
        assert route["local"].translate_many.call_args.args[0] == ["Second."]
        assert rows[0]["translation_metadata"]["provider"] == "gemini"
        assert rows[1]["translation_metadata"]["provider"] == "local"
        assert "sentence_translation_only" in rows[1]["translation_metadata"]["warnings"]
    finally:
        manager.executor.shutdown(wait=True)


def test_realtime_switch_keeps_sequence_glossary_and_context_without_pausing(route):
    route["gemini"] = provider("gemini", TranslationError("timeout"))
    route["groq"] = provider("groq", lambda *_: ["ZXQ000QXZ có giá 42 vàng."])
    manager = RealtimeSessionManager(asr_provider=SimpleNamespace(transcribe=lambda *_: ("Ahri costs 42 gold.", "en", 1.0)), glossary_loader=lambda *_: [{"source_term": "Ahri", "preferred_translation": "Ahri", "do_not_translate": True}])
    session = manager.create({"translation_provider": "auto", "source_language": "en"})
    session.context.append("We are discussing Ahri.", "Chúng ta đang nói về Ahri.")
    session.pcm_parts = [b"\0" * 64000]
    session.buffer_start, session.buffer_end = 0, 2
    result = manager._flush_audio(session, True)
    assert result["translated_text"] == "Ahri có giá 42 vàng."
    assert result["provider_used"] == "groq" and result["context_used"]
    assert result["sequence"] == 1 and not session.paused
    assert not session.pcm_parts and len(session.context.snapshot()) == 2
    sent = route["groq"].translate_many.call_args.args[0][0]
    assert "We are discussing Ahri." in sent and "ZXQ000QXZ" in sent


def test_health_never_makes_provider_requests_and_cache_can_upgrade(route):
    route["gemini"] = provider("gemini", lambda *_: ["Chào."])
    route["local"] = provider("local", lambda *_: ["Chào."])
    auto = routing.AutoTranslatorProvider()
    assert not auto.cache_compatible("local")
    routing._circuits["gemini"].failure("HTTP_429", 30)
    assert auto.cache_compatible("local")
    state = routing.auto_capabilities()
    assert state["gemini"]["circuit_open"] and not state["gemini"]["available"]
    for item in route.values():
        item.translate_many.assert_not_called()


def test_network_budget_skips_slow_provider_and_uses_local(route, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(routing.time, "monotonic", lambda: clock[0])
    def slow(*_):
        clock[0] += 5
        raise TranslationError("timeout")
    route["gemini"] = provider("gemini", slow)
    route["groq"] = provider("groq", lambda *_: ["Chào."])
    route["local"] = provider("local", lambda *_: ["Chào."])
    result = routing.AutoTranslatorProvider(realtime=True).translate_many([contextual("Hello.")], "en")
    assert result.provenance[0]["provider"] == "local"
    route["groq"].translate_many.assert_not_called()


@pytest.mark.parametrize("http_code,kind", [(401, TranslationPermanentError), (429, TranslationRateLimitError), (503, TranslationError)])
def test_llm_adapter_classifies_http_errors_without_exposing_keys(monkeypatch, http_code, kind):
    monkeypatch.setenv("GROQ_API_KEY", "secret-value")
    exc = urllib.error.HTTPError("https://api.groq.com/openai/v1/chat/completions", http_code, "error", {"Retry-After": "120"}, BytesIO(b""))
    with patch("app.translation.urllib.request.urlopen", side_effect=exc):
        with pytest.raises(kind) as error:
            OpenAICompatibleContextProvider("groq", timeout=1).translate_many(["Hello."], "en")
    assert "secret-value" not in str(error.value)
    if http_code == 429:
        assert error.value.retry_after == 120
