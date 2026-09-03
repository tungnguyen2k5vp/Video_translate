"""Locale rules shared by the subtitle translation providers for Taiwan Mandarin."""

from __future__ import annotations

import re


TAIWAN_MANDARIN = "zh-TW"

_TAIWAN_ALIASES = frozenset(
    {
        "zhtw",
        "traditionalchinesetaiwan",
        "taiwanesemandarin",
        "taiwanchinese",
        "台灣華語",
        "台湾华语",
        "繁體中文台灣",
        "繁体中文台湾",
    }
)

# These are unambiguous Mainland-to-Taiwan product and everyday terms.  Broader
# Simplified-to-Traditional conversion remains the responsibility of a provider
# that supports the zh-TW locale; a short replacement list must not pretend to
# be a complete character conversion system.
_TAIWAN_TERM_REPLACEMENTS = (
    ("视频", "影片"),
    ("視頻", "影片"),
    ("软件", "軟體"),
    ("軟件", "軟體"),
    ("硬件", "硬體"),
    ("网络", "網路"),
    ("網絡", "網路"),
    ("服务器", "伺服器"),
    ("服務器", "伺服器"),
    ("鼠标", "滑鼠"),
    ("鼠標", "滑鼠"),
    ("U盘", "隨身碟"),
    ("U盤", "隨身碟"),
    ("地铁", "捷運"),
    ("地鐵", "捷運"),
    ("出租车", "計程車"),
    ("出租車", "計程車"),
)

TAIWAN_SUBTITLE_INSTRUCTIONS = (
    "Translate into Traditional Chinese used in Taiwan (zh-TW, 台灣華語). "
    "Translate meaning and tone, never word-for-word. Infer speaker/listener "
    "relationship, hierarchy, familiarity, emotion, and prior dialogue before "
    "choosing register. When relationship confidence is low, use neutral Taiwan "
    "Mandarin and omit pronouns when natural instead of inventing age, gender, "
    "or status. Preserve names, product names, URLs, code, numbers, cue order, "
    "and timestamps. Keep subtitles concise, natural to read, and consistent "
    "across cues. Prefer Taiwan terminology (影片、軟體、硬體、網路、伺服器、滑鼠、捷運、計程車) "
    "over Mainland wording."
)


def canonical_target_language(value: str) -> str:
    """Return the API's canonical locale code while accepting zh-TW aliases."""
    raw = str(value or "").strip()
    folded = re.sub(r"[\s_\-()]+", "", raw.casefold())
    if folded in _TAIWAN_ALIASES:
        return TAIWAN_MANDARIN
    return raw


def is_taiwanese_mandarin_target(value: str) -> bool:
    return canonical_target_language(value) == TAIWAN_MANDARIN


def google_language_code(value: str) -> str:
    """Map internal language values to the locale names accepted by Google."""
    canonical = canonical_target_language(value)
    if canonical == TAIWAN_MANDARIN:
        return TAIWAN_MANDARIN
    if canonical.lower().startswith("zh"):
        return "zh-CN"
    return canonical


def localize_taiwanese_mandarin(text: str, target_language: str) -> str:
    """Apply safe Taiwan wording after a provider has produced zh-TW text."""
    result = str(text or "")
    if not is_taiwanese_mandarin_target(target_language):
        return result
    for mainland, taiwan in _TAIWAN_TERM_REPLACEMENTS:
        result = result.replace(mainland, taiwan)
    return result
