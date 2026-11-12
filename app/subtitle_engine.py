"""Subtitle layout and non-destructive quality checks.

Validation never silently rewrites timestamps.  Editors can decide which
warnings should be repaired or sent to an optional alignment backend.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class SubtitleRules:
    max_chars_per_line: int = 42
    max_lines: int = 2
    min_duration: float = 0.7
    max_duration: float = 7.0
    min_gap: float = 0.04
    max_cps: float = 22.0

    @classmethod
    def from_environment(cls) -> "SubtitleRules":
        return cls(
            max_chars_per_line=max(12, int(os.getenv("SUBTITLE_MAX_CHARS_PER_LINE", "42"))),
            max_lines=max(1, int(os.getenv("SUBTITLE_MAX_LINES", "2"))),
            min_duration=max(0.1, float(os.getenv("SUBTITLE_MIN_DURATION", "0.7"))),
            max_duration=max(1.0, float(os.getenv("SUBTITLE_MAX_DURATION", "7"))),
            min_gap=max(0.0, float(os.getenv("SUBTITLE_MIN_GAP", "0.04"))),
            max_cps=max(5.0, float(os.getenv("SUBTITLE_MAX_CPS", "22"))),
        )


def normalize_text(text: str) -> str:
    text = re.sub(r"[ \t]+", " ", str(text or "")).strip()
    return re.sub(r"\s+([,.!?;:，。！？；：])", r"\1", text)


def reflow(text: str, *, max_chars: int = 42, max_lines: int = 2) -> str:
    """Wrap at words (or CJK characters), never split a Latin word."""
    text = normalize_text(text)
    if not text:
        return ""
    if len(text) <= max_chars:
        return text
    tokens = re.findall(r"[^\s\u3400-\u9fff]+|[\u3400-\u9fff]", text)
    lines: list[str] = []
    line = ""
    for token in tokens:
        cjk = bool(re.fullmatch(r"[\u3400-\u9fff]", token))
        separator = "" if cjk or (line and re.search(r"[\u3400-\u9fff]$", line)) else " "
        candidate = (line + separator + token).strip()
        if line and len(candidate) > max_chars:
            lines.append(line)
            line = token
        else:
            line = candidate
    if line:
        lines.append(line)
    # Long single words are flagged by QA rather than broken in half.
    if len(lines) > max_lines:
        return text
    return "\n".join(lines)


def validate_cues(cues: list[dict[str, Any]], rules: SubtitleRules | None = None) -> list[dict[str, Any]]:
    rules = rules or SubtitleRules.from_environment()
    results: list[dict[str, Any]] = []
    previous_end = -1.0
    for cue in cues:
        start = float(cue["start"])
        duration = float(cue["duration"])
        end = start + duration
        translated = str(cue.get("translated_text") or "")
        warnings: list[str] = []
        if not translated.strip():
            warnings.append("EMPTY_TRANSLATION")
        if duration < rules.min_duration or duration > rules.max_duration:
            warnings.append("TIMING_SUSPICIOUS")
        if previous_end > start + 0.001:
            warnings.append("OVERLAP")
        if translated and len(translated.replace("\n", "")) / max(duration, 0.01) > rules.max_cps:
            warnings.append("TOO_FAST")
        lines = translated.splitlines() or [translated]
        if len(lines) > rules.max_lines or any(len(line) > rules.max_chars_per_line for line in lines):
            warnings.append("TOO_LONG")
        results.append({"cue_index": cue["cue_index"], "qa_status": "WARNING" if warnings else "PASS", "qa_warnings": warnings})
        previous_end = max(previous_end, end)
    return results
