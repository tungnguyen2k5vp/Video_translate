"""Context-safe subtitle translation units.

The provider receives complete conversational thoughts while the viewer keeps
the original cue timestamps.  This module deliberately has no network or DB
dependency, which makes the rules deterministic and easy to benchmark.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


STRATEGY_VERSION = "translation-units-v2"
_ENDING = re.compile(r"[.!?。！？…][\"'”’）)]*$")
_CJK = re.compile(r"[\u3400-\u9fff\u3040-\u30ff]")


@dataclass(frozen=True)
class TranslationUnit:
    unit_id: str
    cues: tuple[dict[str, Any], ...]
    source_text: str
    context_before: str
    context_after: str

    @property
    def cue_indexes(self) -> tuple[int, ...]:
        return tuple(int(cue["cue_index"]) for cue in self.cues)


def _join(parts: list[str]) -> str:
    result = ""
    for part in (" ".join(str(item or "").split()) for item in parts):
        if not part:
            continue
        if result and not (_CJK.search(result[-1:]) or _CJK.search(part[:1])):
            result += " "
        result += part
    return result


class TranslationUnitBuilder:
    def __init__(self, *, max_cues: int = 5, max_chars: int = 460, max_seconds: float = 16.0, max_gap_seconds: float = 1.35, context_before: int = 3, context_after: int = 1, context_chars: int = 1200) -> None:
        self.max_cues = max(1, max_cues)
        self.max_chars = max(40, max_chars)
        self.max_seconds = max(2.0, max_seconds)
        self.max_gap_seconds = max(0.0, max_gap_seconds)
        self.context_before = min(4, max(0, context_before))
        self.context_after = min(2, max(0, context_after))
        self.context_chars = min(2400, max(0, context_chars))

    @classmethod
    def from_environment(cls, profile: str = "balanced") -> "TranslationUnitBuilder":
        import os
        return cls(
            max_cues=int(os.getenv("TRANSLATION_UNIT_MAX_CUES", "5")),
            max_chars=int(os.getenv("TRANSLATION_UNIT_MAX_CHARS", "460")),
            max_seconds=float(os.getenv("TRANSLATION_UNIT_MAX_SECONDS", "16")),
            max_gap_seconds=float(os.getenv("TRANSLATION_UNIT_MAX_GAP_SECONDS", "1.35")),
            context_before={"fast": 1, "balanced": 3, "accurate": 4}.get(profile, 3),
            context_after={"fast": 0, "balanced": 1, "accurate": 2}.get(profile, 1),
            context_chars=int(os.getenv("TRANSLATION_CONTEXT_MAX_CHARS", "1200")),
        )

    def build(self, cues: list[dict[str, Any]], *, include_manual: bool = False) -> list[TranslationUnit]:
        units: list[list[dict[str, Any]]] = []
        current: list[dict[str, Any]] = []
        for cue in cues:
            if not current:
                current = [cue]
                continue
            previous = current[-1]
            gap = max(0.0, float(cue["start"]) - (float(previous["start"]) + float(previous["duration"])))
            next_text = _join([item["original_text"] for item in current] + [cue["original_text"]])
            elapsed = float(cue["start"]) + float(cue["duration"]) - float(current[0]["start"])
            speaker_changed = bool(cue.get("speaker_id") and previous.get("speaker_id") and cue["speaker_id"] != previous["speaker_id"])
            boundary = bool(_ENDING.search(str(previous.get("original_text") or "")))
            too_large = len(next_text) > self.max_chars or len(current) >= self.max_cues or elapsed > self.max_seconds
            lock_boundary = bool(cue.get("manual_translation") or previous.get("manual_translation"))
            if gap > self.max_gap_seconds or speaker_changed or boundary or too_large or lock_boundary:
                units.append(current)
                current = [cue]
            else:
                current.append(cue)
        if current:
            units.append(current)

        result: list[TranslationUnit] = []
        sources = [_join([cue.get("original_text", "") for cue in group]) for group in units]
        for index, group in enumerate(units):
            if not include_manual and all(cue.get("manual_translation") for cue in group):
                continue
            first = int(group[0]["cue_index"])
            last = int(group[-1]["cue_index"])
            budget = self.context_chars // 2
            before = _join(sources[max(0, index - self.context_before):index])[-budget:] if budget else ""
            after = _join(sources[index + 1:index + 1 + self.context_after])[:budget]
            result.append(TranslationUnit(f"u{first}-{last}", tuple(group), _join([cue["original_text"] for cue in group]), before, after))
        return result


def split_translation_to_cues(text: str, cues: tuple[dict[str, Any], ...]) -> list[str]:
    """Distribute a translated unit back into cues without changing timestamps.

    Allocation follows original cue duration/character weight and only splits at
    whitespace for Latin text.  CJK falls back to character boundaries.
    """
    if len(cues) <= 1:
        return [" ".join(str(text or "").split())]
    clean = " ".join(str(text or "").split())
    if not clean:
        return [""] * len(cues)
    tokens = list(clean) if _CJK.search(clean) and " " not in clean else clean.split()
    if len(tokens) < len(cues) and len({str(cue.get("original_text") or "").strip() for cue in cues}) == 1:
        return [clean] * len(cues)  # The same spoken word/phrase occurred at each timestamp.
    weights = [max(float(cue.get("duration") or 0.2), len(str(cue.get("original_text") or "")) / 16.0, 0.2) for cue in cues]
    total_weight = sum(weights)
    output: list[str] = []
    cursor = 0
    cumulative = 0.0
    cjk = bool(_CJK.search(clean) and " " not in clean)
    minimum = 2 if len(tokens) >= len(cues) * 2 else 1
    for position, weight in enumerate(weights[:-1]):
        cumulative += weight
        ideal = round(len(tokens) * cumulative / total_weight)
        slots = len(cues) - position - 1
        low = min(len(tokens), cursor + minimum)
        high = max(low, len(tokens) - slots * minimum)
        candidates = range(low, min(len(tokens), high) + 1)
        # ponytail: punctuation-aware timing allocation; forced alignment needs target audio.
        cut = min(candidates, key=lambda n: abs(n - ideal) - (1.5 if n and re.search(r"[,;:.!?，；：。！？]$", tokens[n - 1]) else 0))
        output.append(("" if cjk else " ").join(tokens[cursor:cut]))
        cursor = cut
    output.append(("" if cjk else " ").join(tokens[cursor:]))
    return output
