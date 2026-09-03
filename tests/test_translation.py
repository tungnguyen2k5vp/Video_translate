import sys
import types
import unittest
from unittest.mock import patch

from app.models import SubtitleRequest
from app.taiwanese_mandarin import (
    canonical_target_language,
    is_taiwanese_mandarin_target,
    localize_taiwanese_mandarin,
)
from app.translation import GoogleTranslatorProvider


class ContextTranslator:
    translate_calls = 0
    fallback_calls = 0

    def __init__(self, **_kwargs):
        pass

    def translate(self, text):
        self.__class__.translate_calls += 1
        return text.replace("Hello", "Xin chào").replace("world", "thế giới")

    def translate_batch(self, texts):
        self.__class__.fallback_calls += 1
        return [f"fallback:{text}" for text in texts]


class BrokenMarkerTranslator(ContextTranslator):
    def translate(self, text):
        self.__class__.translate_calls += 1
        return text.replace("VSB", "")


class UnchangedSentenceTranslator(ContextTranslator):
    def translate(self, text):
        self.__class__.translate_calls += 1
        if "VSB" in text:
            return text
        return "Tôi đang tìm kiếm ai đó."


class PreservedTermTranslator(ContextTranslator):
    def translate(self, text):
        self.__class__.translate_calls += 1
        return text

    def translate_batch(self, texts):
        self.__class__.fallback_calls += 1
        return list(texts)


class LocaleRecordingTranslator(ContextTranslator):
    init_options: list[dict] = []

    def __init__(self, **kwargs):
        self.__class__.init_options.append(kwargs)

    def translate(self, text):
        self.__class__.translate_calls += 1
        return text

    def translate_batch(self, texts):
        self.__class__.fallback_calls += 1
        return list(texts)


class GoogleTranslationTests(unittest.TestCase):
    def setUp(self):
        ContextTranslator.translate_calls = 0
        ContextTranslator.fallback_calls = 0
        BrokenMarkerTranslator.translate_calls = 0
        BrokenMarkerTranslator.fallback_calls = 0
        LocaleRecordingTranslator.init_options = []

    @staticmethod
    def module_with(translator_class):
        module = types.ModuleType("deep_translator")
        module.GoogleTranslator = translator_class
        return module

    def test_cues_are_translated_in_one_context_request(self):
        with patch.dict(
            sys.modules,
            {"deep_translator": self.module_with(ContextTranslator)},
        ):
            result = GoogleTranslatorProvider().translate_many(
                ["Hello", "world"], "en", "vi"
            )

        self.assertEqual(result, ["Xin chào", "thế giới"])
        self.assertEqual(ContextTranslator.translate_calls, 1)
        self.assertEqual(ContextTranslator.fallback_calls, 0)

    def test_marker_changes_fall_back_without_reordering_cues(self):
        with patch.dict(
            sys.modules,
            {"deep_translator": self.module_with(BrokenMarkerTranslator)},
        ):
            result = GoogleTranslatorProvider().translate_many(
                ["one", "two"], "en", "vi"
            )

        self.assertEqual(result, ["fallback:one", "fallback:two"])
        self.assertEqual(BrokenMarkerTranslator.fallback_calls, 1)

    def test_unchanged_sentence_is_retranslated_individually(self):
        with patch.dict(
            sys.modules,
            {"deep_translator": self.module_with(UnchangedSentenceTranslator)},
        ):
            result = GoogleTranslatorProvider().translate_many(
                ["I am searching for someone."], "en", "vi"
            )

        self.assertEqual(result, ["Tôi đang tìm kiếm ai đó."])
        self.assertEqual(UnchangedSentenceTranslator.translate_calls, 2)

    def test_preserved_specialist_phrase_does_not_fail_entire_batch(self):
        with patch.dict(
            sys.modules,
            {"deep_translator": self.module_with(PreservedTermTranslator)},
        ):
            result = GoogleTranslatorProvider().translate_many(
                ["Top lane exploded", "Murad one drop"], "en", "vi"
            )

        self.assertEqual(result, ["Top lane exploded", "Murad one drop"])

    def test_zh_tw_uses_google_taiwan_locale_and_localizes_terms(self):
        with patch.dict(
            sys.modules,
            {"deep_translator": self.module_with(LocaleRecordingTranslator)},
        ):
            result = GoogleTranslatorProvider().translate_many(
                ["視頻軟件、地鐵、出租車"], "zh", "Taiwanese Mandarin"
            )

        self.assertEqual(result, ["影片軟體、捷運、計程車"])
        self.assertEqual(LocaleRecordingTranslator.init_options[0]["target"], "zh-TW")


class TaiwaneseMandarinRoutingTests(unittest.TestCase):
    def test_aliases_normalize_to_zh_tw(self):
        for alias in ("zh-TW", "Traditional Chinese (Taiwan)", "Taiwan Chinese", "台灣華語"):
            self.assertEqual(canonical_target_language(alias), "zh-TW")
            self.assertTrue(is_taiwanese_mandarin_target(alias))

    def test_request_accepts_taiwan_alias_without_ui_changes(self):
        request = SubtitleRequest(
            video_url="https://youtu.be/dQw4w9WgXcQ",
            target_language="Taiwanese Mandarin",
        )
        self.assertEqual(request.target_language, "zh-TW")

    def test_localizer_leaves_other_targets_untouched(self):
        value = "視頻軟件、地鐵、出租車"
        self.assertEqual(localize_taiwanese_mandarin(value, "vi"), value)


if __name__ == "__main__":
    unittest.main()
