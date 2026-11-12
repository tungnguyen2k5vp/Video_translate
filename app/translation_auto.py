"""Bounded provider failover and an offline CTranslate2 reserve. No network probes."""
import hashlib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from app.provider_health import ProviderCircuit, retry_after_seconds
from app.translation import (
    CONTEXT_PROVIDERS, SUPPORTED_LANGUAGES, GoogleTranslatorProvider,
    OpenAICompatibleContextProvider, TranslationError, TranslationPartialError,
    TranslationPermanentError, TranslationRateLimitError, get_translation_provider,
    contextual_llm_is_configured, iflytek_is_configured, lara_is_configured, llm_settings,
)


class RoutedTranslations(list):
    def __init__(self, values, provenance=None, events=None):
        super().__init__(values)
        self.provenance = provenance or [{} for _ in values]
        self.events = events or []


def local_model_path():
    return Path(os.getenv("LOCAL_TRANSLATION_MODEL_DIR", str(Path(__file__).resolve().parents[1] / ".models/nllb-600m-int8")))


def local_ready():
    return all((local_model_path() / name).is_file() for name in ("model.bin", "config.json", "shared_vocabulary.txt", "tokenizer.json"))


class LocalTranslatorProvider:
    name, model = "local", "nllb-200-distilled-600M-int8"
    _lock = threading.RLock()
    _loaded = None
    _loaded_path = None
    _device = None
    languages = {"en": "eng_Latn", "vi": "vie_Latn", "zh": "zho_Hans", "zh-CN": "zho_Hans", "zh-TW": "zho_Hant"}

    def supports_language(self, source, target):
        return source in {*self.languages, "auto"} and target in self.languages

    def health_check(self):
        return local_ready()

    def _load(self, cpu=False):
        cls = type(self)
        path = str(local_model_path().resolve())
        if cls._loaded is not None and cls._loaded_path == path and (not cpu or cls._device == "cpu"):
            return cls._loaded
        if not local_ready():
            raise TranslationPermanentError("Chưa cài model dịch local. Chạy scripts/setup_local_translation.py.")
        import ctranslate2
        from tokenizers import Tokenizer
        from app.hardware import select_compute_plan
        device = "cpu" if cpu else os.getenv("LOCAL_TRANSLATION_DEVICE", "auto")
        if device == "auto":
            device = select_compute_plan().device
        tokenizer = Tokenizer.from_file(str(local_model_path() / "tokenizer.json"))
        tokenizer.no_truncation()
        translator = ctranslate2.Translator(path, device=device, compute_type="int8_float16" if device == "cuda" else "int8", inter_threads=1, intra_threads=4)
        cls._loaded, cls._loaded_path, cls._device = (translator, tokenizer), path, device
        return cls._loaded

    def translate_many(self, texts, source_language, target_language="vi"):
        if not texts:
            return []
        if source_language == "auto":
            source_language = "zh" if re.search(r"[\u3400-\u9fff]", " ".join(texts)) else "en"
        if not self.supports_language(source_language, target_language):
            raise TranslationPermanentError("Local không hỗ trợ cặp ngôn ngữ này.")
        # NLLB is trained for sentences; never feed a whole rolling conversation as one sentence.
        groups = [[part for part in re.split(r"(?<=[.!?。！？])\s+|(?<=[。！？])", text) if part.strip()] for text in texts]
        sentences = [part for group in groups for part in group]
        with self._lock:
            for cpu in (False, True):
                try:
                    translator, tokenizer = self._load(cpu)
                    source = []
                    for text in sentences:
                        tokens = tokenizer.encode(text, add_special_tokens=False).tokens
                        if len(tokens) > 480:
                            raise TranslationPermanentError("Đơn vị dịch local vượt 480 token; hãy chia câu ngắn hơn.")
                        source.append([self.languages[source_language], *tokens, "</s>"])
                    outputs = translator.translate_batch(source, target_prefix=[[self.languages[target_language]] for _ in sentences], beam_size=2, max_batch_size=4, max_decoding_length=512)
                    decoded = iter(tokenizer.decode([tokenizer.token_to_id(token) for token in result.hypotheses[0][1:]], skip_special_tokens=True).strip() for result in outputs)
                    return [" ".join(next(decoded) for _ in group) for group in groups]
                except RuntimeError as exc:
                    if cpu or self._device != "cuda":
                        raise TranslationError("Local inference thất bại.") from exc
                    # ponytail: one GPU model and CPU fallback; add a worker process if hard inference deadlines become necessary.
                    type(self)._loaded = None
                except (OSError, ValueError, TypeError) as exc:
                    raise TranslationPermanentError("Model/tokenizer local không hợp lệ.") from exc


class AzureTranslatorProvider:
    name, model = "azure", "azure-translator-v3"

    def __init__(self, *, timeout=8):
        self.timeout = timeout

    def supports_language(self, source, target):
        return source in SUPPORTED_LANGUAGES and target in SUPPORTED_LANGUAGES - {"auto"}

    def translate_many(self, texts, source_language, target_language="vi"):
        key = os.getenv("AZURE_TRANSLATOR_KEY")
        if not key:
            raise TranslationPermanentError("Chưa cấu hình AZURE_TRANSLATOR_KEY.")
        codes = {"zh": "zh-Hans", "zh-CN": "zh-Hans", "zh-TW": "zh-Hant"}
        query = {"api-version": "3.0", "to": codes.get(target_language, target_language), "textType": "plain"}
        if source_language != "auto":
            query["from"] = codes.get(source_language, source_language)
        headers = {"Content-Type": "application/json", "Ocp-Apim-Subscription-Key": key}
        if region := os.getenv("AZURE_TRANSLATOR_REGION"):
            headers["Ocp-Apim-Subscription-Region"] = region
        req = urllib.request.Request("https://api.cognitive.microsofttranslator.com/translate?" + urllib.parse.urlencode(query), data=json.dumps([{"Text": text} for text in texts], ensure_ascii=False).encode(), headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                return [item["translations"][0]["text"] for item in json.load(response)]
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                raise TranslationRateLimitError("Azure HTTP 429", retry_after_seconds(exc.headers.get("Retry-After"))) from exc
            if exc.code in {400, 401, 403, 404, 413, 422}:
                raise TranslationPermanentError(f"Azure HTTP {exc.code}") from exc
            raise TranslationError(f"Azure HTTP {exc.code}") from exc
        except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
            raise TranslationError("Azure không trả về bản dịch hợp lệ.") from exc


DEFAULT_ORDER = "contextual,gemini,groq,azure,lara,iflytek,local,google"
_circuits = {name: ProviderCircuit() for name in DEFAULT_ORDER.split(",")}
_gates = {name: threading.Lock() for name in _circuits}


def configured(name):
    return {
        "contextual": contextual_llm_is_configured,
        "gemini": lambda: bool(os.getenv("GEMINI_API_KEY")),
        "groq": lambda: bool(os.getenv("GROQ_API_KEY")),
        "azure": lambda: bool(os.getenv("AZURE_TRANSLATOR_KEY")),
        "lara": lara_is_configured, "iflytek": iflytek_is_configured,
        "local": local_ready, "google": lambda: True,
    }[name]()


def auto_order():
    names = os.getenv("TRANSLATION_AUTO_ORDER", DEFAULT_ORDER).split(",")
    return list(dict.fromkeys(name.strip() for name in names if name.strip() in _circuits))


def unpack_text(value):
    if not value.startswith("[VSB_CONTEXT]"):
        return value
    try:
        data = json.loads(value[len("[VSB_CONTEXT]"):])
        if not isinstance(data.get("text"), str):
            raise ValueError()
        return data["text"]
    except (ValueError, AttributeError) as exc:
        raise TranslationPermanentError("Đơn vị ngữ cảnh không hợp lệ.") from exc


def valid_translation(source, translated):
    if not isinstance(translated, str) or not translated.strip():
        return False
    if len(source) > 24 and source.casefold().strip() == translated.casefold().strip():
        return False
    protected = r"ZXQ\d+QXZ"
    if sorted(re.findall(protected, source.upper())) != sorted(re.findall(protected, translated.upper())):
        return False
    numbers = lambda text: sorted(re.sub(r"[,\.\s]", "", n) for n in re.findall(r"\d+(?:[.,]\d+)*", re.sub(protected, "", text, flags=re.I)))
    return numbers(source) == numbers(translated)


class AutoTranslatorProvider:
    name = "auto"

    def __init__(self, *, realtime=False):
        self.realtime = realtime
        configuration = [(name, llm_settings(name)[:2] if name in CONTEXT_PROVIDERS else str(local_model_path()) if name == "local" else name) for name in auto_order() if configured(name)]
        self.model = "failover-v1-" + hashlib.sha256(json.dumps(configuration).encode()).hexdigest()[:16]

    def supports_language(self, source, target):
        return source in SUPPORTED_LANGUAGES and target in SUPPORTED_LANGUAGES - {"auto"}

    def cache_compatible(self, provider):
        primary = next((name for name in auto_order() if configured(name) and not _circuits[name].snapshot()["circuit_open"]), None)
        return provider == primary

    def translate_many(self, texts, source_language, target_language="vi"):
        if not self.supports_language(source_language, target_language):
            raise TranslationPermanentError("Cặp ngôn ngữ không được hỗ trợ.")
        plain = [unpack_text(text) for text in texts]
        values, provenance, events = [""] * len(texts), [{} for _ in texts], []
        budget = max(1, float(os.getenv("AUTO_REALTIME_NETWORK_BUDGET_SECONDS" if self.realtime else "AUTO_NETWORK_BUDGET_SECONDS", "4" if self.realtime else "12")))
        deadline = time.monotonic() + budget
        candidates = [name for name in auto_order() if configured(name)]
        for name in candidates:
            if check := getattr(self, "cancel_check", None):
                check()
            if all(values):
                break
            if _circuits[name].snapshot()["circuit_open"]:
                continue
            # Google is only a verified fallback; a sole Google installation can make its first request.
            if name == "google" and len(candidates) > 1 and not GoogleTranslatorProvider().health_check():
                continue
            remaining = deadline - time.monotonic()
            if name != "local" and remaining < 0.25:
                continue
            gate = _gates[name]
            if not gate.acquire(blocking=name == "local"):
                continue
            ids = [i for i, value in enumerate(values) if not value]
            try:
                if name in CONTEXT_PROVIDERS:
                    provider = OpenAICompatibleContextProvider(name, timeout=min(remaining, 2 if self.realtime else 6))
                elif name == "azure":
                    provider = AzureTranslatorProvider(timeout=min(remaining, 2 if self.realtime else 6))
                else:
                    provider = get_translation_provider(name)
                    if name != "local":
                        provider.timeout = min(remaining, 2 if self.realtime else 6)
                        provider.deadline = deadline
                        provider.fail_fast = True
                if hasattr(provider, "supports_language") and not provider.supports_language(source_language, target_language):
                    continue
                inputs = texts if name in CONTEXT_PROVIDERS else plain
                error = None
                try:
                    result = provider.translate_many([inputs[i] for i in ids], source_language, target_language)
                except TranslationPartialError as exc:
                    result, error = exc.results, exc.cause
                if not isinstance(result, list) or len(result) != len(ids):
                    raise TranslationError("Provider trả sai số đơn vị dịch.")
                rejected = False
                for i, value in zip(ids, result, strict=True):
                    if valid_translation(plain[i], value):
                        values[i] = value.strip()
                        provenance[i] = {"provider": name, "model": provider.model, "context_used": name in CONTEXT_PROVIDERS and texts[i].startswith("[VSB_CONTEXT]")}
                    else:
                        rejected = True
                if error:
                    raise error
                if rejected:
                    raise TranslationError("Provider trả bản dịch rỗng hoặc không giữ số/thuật ngữ.")
                _circuits[name].success()
            except TranslationError as exc:
                code = "HTTP_429" if isinstance(exc, TranslationRateLimitError) else "AUTH_OR_CONFIG" if isinstance(exc, TranslationPermanentError) else "INVALID_OR_UNAVAILABLE"
                cooldown = max(30, getattr(exc, "retry_after", 0)) if isinstance(exc, TranslationRateLimitError) else 300 if isinstance(exc, TranslationPermanentError) else 15
                _circuits[name].failure(code, cooldown)
                events.append({"provider": name, "reason": code})
            finally:
                gate.release()
        output = RoutedTranslations(values, provenance, events)
        if not all(values):
            raise TranslationPartialError(output, TranslationPermanentError("Các bộ dịch hiện chưa sẵn sàng hoặc bản dịch không qua kiểm tra. Transcript/checkpoint vẫn được giữ; cấu hình API dự phòng trong .env hoặc thử lại sau cooldown."))
        return output


def auto_capabilities():
    result = {}
    for name in ("gemini", "groq", "azure", "local"):
        available = configured(name)
        state = _circuits[name].snapshot()
        result[name] = {**state, "name": name, "configured": available, "available": available and not state["circuit_open"], "status": state["status"] if available else "not_configured", "context": name in CONTEXT_PROVIDERS}
    result["local"].update(model=LocalTranslatorProvider.model, device=LocalTranslatorProvider._device, license="CC-BY-NC-4.0", context=False)
    result["auto"] = {"name": "auto", "order": auto_order(), "available": any(configured(name) for name in auto_order()), "circuits": {name: circuit.snapshot() for name, circuit in _circuits.items()}, "realtime_network_budget_seconds": float(os.getenv("AUTO_REALTIME_NETWORK_BUDGET_SECONDS", "4"))}
    return result
