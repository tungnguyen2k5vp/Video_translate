import base64
import datetime as dt
import hashlib
import hmac
import json
import os
import re
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from app.taiwanese_mandarin import (
    TAIWAN_SUBTITLE_INSTRUCTIONS,
    canonical_target_language,
    google_language_code,
    is_taiwanese_mandarin_target,
    localize_taiwanese_mandarin,
)


class TranslationError(RuntimeError):
    pass


def iflytek_is_configured() -> bool:
    return all(
        os.getenv(name)
        for name in ("XFYUN_APP_ID", "XFYUN_API_KEY", "XFYUN_API_SECRET")
    )


def lara_is_configured() -> bool:
    return all(
        os.getenv(name)
        for name in ("LARA_ACCESS_KEY_ID", "LARA_ACCESS_KEY_SECRET")
    )


class GoogleTranslatorProvider:
    name = "google"
    model = "deep-translator-google-context-v2"

    def translate_many(
        self,
        texts: list[str],
        source_language: str,
        target_language: str = "vi",
    ) -> list[str]:
        try:
            from deep_translator import GoogleTranslator
        except ImportError as exc:
            raise TranslationError(
                "Thiếu deep-translator. Hãy cài lại requirements.txt."
            ) from exc

        source = google_language_code(source_language)
        target = google_language_code(target_language)
        translator = GoogleTranslator(source=source, target=target)
        auto_translator = None
        translated = [""] * len(texts)
        nonempty = [(index, text) for index, text in enumerate(texts) if text.strip()]
        try:
            char_limit = max(500, int(os.getenv("GOOGLE_BATCH_CHAR_LIMIT", "3500")))
            chunks: list[list[tuple[int, str]]] = []
            current: list[tuple[int, str]] = []
            current_size = 0
            for item in nonempty:
                item_size = len(item[1]) + 20
                if current and current_size + item_size > char_limit:
                    chunks.append(current)
                    current = []
                    current_size = 0
                current.append(item)
                current_size += item_size
            if current:
                chunks.append(current)

            for chunk in chunks:
                results = self._translate_context_batch(translator, chunk)
                for (index, source_text), result in zip(chunk, results, strict=True):
                    if self._looks_untranslated(
                        source_text, result, source_language, target_language
                    ):
                        result = str(translator.translate(source_text) or "")
                    if self._looks_untranslated(
                        source_text, result, source_language, target_language
                    ):
                        # Captions often mix languages, names, abbreviations and
                        # game terminology. Retry the individual cue with source
                        # auto-detection before deciding that Google intentionally
                        # preserved the wording. One such cue must never fail an
                        # otherwise resumable video translation job.
                        if source != "auto":
                            try:
                                if auto_translator is None:
                                    auto_translator = GoogleTranslator(
                                        source="auto", target=target
                                    )
                                result = str(auto_translator.translate(source_text) or "")
                            except Exception:
                                # The requested-language attempt already ran;
                                # retain its non-empty output if auto detection
                                # is temporarily unavailable.
                                pass
                    # Google sometimes correctly retains a name, acronym or
                    # specialist phrase. Preserve that cue rather than aborting
                    # every remaining subtitle; the persisted job can continue.
                    translated[index] = localize_taiwanese_mandarin(
                        str(result or source_text), target_language
                    )
        except TranslationError:
            raise
        except Exception as exc:
            raise TranslationError(f"Google Translate thất bại: {exc}") from exc
        return translated

    @staticmethod
    def _translate_context_batch(translator, chunk: list[tuple[int, str]]) -> list[str]:
        """Translate many subtitle cues in one request while retaining boundaries."""
        marked = "\n".join(
            f"VSB{position:04d}VSB {text}"
            for position, (_index, text) in enumerate(chunk)
        )
        translated = str(translator.translate(marked) or "")
        markers = list(re.finditer(r"VSB\s*(\d{4})\s*VSB", translated, re.I))
        if len(markers) == len(chunk):
            results = [""] * len(chunk)
            for position, marker in enumerate(markers):
                cue_index = int(marker.group(1))
                if cue_index >= len(chunk):
                    break
                end = markers[position + 1].start() if position + 1 < len(markers) else None
                results[cue_index] = translated[marker.end() : end].strip(" \t\r\n:-")
            if all(results):
                return results

        # Some Google variants rewrite marker tokens. Fall back to the slower
        # per-cue API so a provider formatting change can never corrupt cue order.
        batch = [text for _, text in chunk]
        fallback = translator.translate_batch(batch)
        if not isinstance(fallback, list) or len(fallback) != len(batch):
            raise TranslationError("Dịch vụ Google trả về số lượng câu không khớp.")
        return [str(item or "") for item in fallback]

    @staticmethod
    def _looks_untranslated(
        source: str,
        translated: str,
        source_language: str,
        target_language: str,
    ) -> bool:
        if (
            source_language.split("-", 1)[0] == target_language.split("-", 1)[0]
            and not is_taiwanese_mandarin_target(target_language)
        ):
            return False
        normalize = lambda value: re.sub(r"\W+", "", str(value or "").casefold())
        if not normalize(source) or normalize(source) != normalize(translated):
            return False
        meaningful = re.findall(r"[A-Za-z]+|[\u3400-\u9fff]", source)
        return len(meaningful) >= 3


@dataclass(frozen=True)
class IflytekCredentials:
    app_id: str
    api_key: str
    api_secret: str


class IflytekTranslatorProvider:
    name = "iflytek"
    model = "iflytek-its-v2"
    host = "itrans.xfyun.cn"
    request_uri = "/v2/its"
    url = f"https://{host}{request_uri}"

    def __init__(self) -> None:
        if not iflytek_is_configured():
            raise TranslationError(
                "Chưa cấu hình XFYUN_APP_ID, XFYUN_API_KEY và XFYUN_API_SECRET."
            )
        self.credentials = IflytekCredentials(
            app_id=os.environ["XFYUN_APP_ID"],
            api_key=os.environ["XFYUN_API_KEY"],
            api_secret=os.environ["XFYUN_API_SECRET"],
        )

    def translate_many(
        self,
        texts: list[str],
        source_language: str,
        target_language: str = "vi",
    ) -> list[str]:
        if is_taiwanese_mandarin_target(target_language):
            raise TranslationError(
                "iFlytek không có locale zh-TW bảo đảm cho bản địa hoá Đài Loan; "
                "hãy dùng Google hoặc Lara."
            )
        source = "cn" if source_language.startswith("zh") else source_language
        target = "cn" if target_language.startswith("zh") else target_language
        translated = [""] * len(texts)
        nonempty = [(index, text) for index, text in enumerate(texts) if text.strip()]
        workers = max(1, int(os.getenv("TRANSLATION_CONCURRENCY", "3")))
        with ThreadPoolExecutor(max_workers=workers) as executor:
            results = executor.map(
                lambda item: self._translate(item[1], source, target),
                nonempty,
            )
            for (index, _), result in zip(nonempty, results, strict=True):
                translated[index] = result
        return translated

    def _translate(
        self,
        text: str,
        source_language: str,
        target_language: str,
    ) -> str:
        if len(text.encode("utf-8")) > 3900:
            raise TranslationError("Một đoạn phụ đề vượt giới hạn 4096 byte của iFlytek.")

        body = json.dumps(
            {
                "common": {"app_id": self.credentials.app_id},
                "business": {"from": source_language, "to": target_language},
                "data": {
                    "text": base64.b64encode(text.encode("utf-8")).decode("ascii")
                },
            },
            ensure_ascii=False,
        )
        request_date = self._rfc1123_date()
        digest = "SHA-256=" + base64.b64encode(
            hashlib.sha256(body.encode("utf-8")).digest()
        ).decode("ascii")
        signature_origin = (
            f"host: {self.host}\n"
            f"date: {request_date}\n"
            f"POST {self.request_uri} HTTP/1.1\n"
            f"digest: {digest}"
        )
        signature = base64.b64encode(
            hmac.new(
                self.credentials.api_secret.encode("utf-8"),
                signature_origin.encode("utf-8"),
                hashlib.sha256,
            ).digest()
        ).decode("ascii")
        authorization = (
            f'api_key="{self.credentials.api_key}", algorithm="hmac-sha256", '
            f'headers="host date request-line digest", signature="{signature}"'
        )
        request = urllib.request.Request(
            self.url,
            data=body.encode("utf-8"),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Host": self.host,
                "Date": request_date,
                "Digest": digest,
                "Authorization": authorization,
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError) as exc:
            raise TranslationError(f"Không kết nối được iFlytek: {exc}") from exc

        if payload.get("code") != 0:
            raise TranslationError(
                f"iFlytek lỗi {payload.get('code')}: "
                f"{payload.get('message', payload.get('desc', 'không rõ'))}"
            )
        translated = (
            payload.get("data", {})
            .get("result", {})
            .get("trans_result", {})
            .get("dst", "")
        )
        if not translated:
            raise TranslationError("iFlytek không trả về nội dung dịch.")
        return translated

    @staticmethod
    def _rfc1123_date() -> str:
        now = dt.datetime.now(dt.timezone.utc)
        return now.strftime("%a, %d %b %Y %H:%M:%S GMT")


class LaraTranslatorProvider:
    """Context-aware subtitle translation through Lara's official Python SDK."""

    name = "lara"
    model = "lara-standard-fluid"

    def __init__(self) -> None:
        if not lara_is_configured():
            raise TranslationError(
                "Chưa cấu hình LARA_ACCESS_KEY_ID và LARA_ACCESS_KEY_SECRET."
            )
        try:
            from lara_sdk import Credentials, Translator
        except ImportError as exc:
            raise TranslationError(
                "Thiếu lara-sdk. Hãy cài lại requirements.txt."
            ) from exc
        credentials = Credentials(
            access_key_id=os.environ["LARA_ACCESS_KEY_ID"],
            access_key_secret=os.environ["LARA_ACCESS_KEY_SECRET"],
        )
        self.translator = Translator(credentials)

    def translate_many(
        self,
        texts: list[str],
        source_language: str,
        target_language: str = "vi",
    ) -> list[str]:
        try:
            from lara_sdk import TextBlock

            target = canonical_target_language(target_language)
            instructions = ["Use natural, concise subtitle language"]
            if is_taiwanese_mandarin_target(target):
                instructions.append(TAIWAN_SUBTITLE_INSTRUCTIONS)
            blocks = [TextBlock(text=text, translatable=True) for text in texts]
            result = self.translator.translate(
                blocks,
                source=source_language,
                target=target,
                instructions=instructions,
                style="fluid",
                timeout_ms=max(
                    2_000,
                    int(os.getenv("TRANSLATION_TIMEOUT_SECONDS", "60")) * 1_000,
                ),
                no_trace=os.getenv("LARA_NO_TRACE", "true").lower()
                not in {"0", "false", "no"},
            )
            translation = result.translation
            if isinstance(translation, str):
                return [localize_taiwanese_mandarin(translation, target)]
            translated: list[str] = []
            for item in translation:
                text = item if isinstance(item, str) else str(item.text or "")
                translated.append(localize_taiwanese_mandarin(text, target))
            return translated
        except TranslationError:
            raise
        except Exception as exc:
            raise TranslationError(f"Lara Translate thất bại: {exc}") from exc


def get_translation_provider(name: str):
    if name == "lara":
        return LaraTranslatorProvider()
    if name == "iflytek":
        return IflytekTranslatorProvider()
    if name == "google":
        return GoogleTranslatorProvider()
    raise TranslationError(f"Nhà cung cấp dịch không hợp lệ: {name}")
