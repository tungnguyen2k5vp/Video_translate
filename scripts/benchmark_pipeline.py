"""Repeatable, local V3 baseline/after benchmark.

This intentionally avoids network calls.  It measures deterministic unit
building/redistribution and records the configured ASR execution plan.  An
optional local audio file enables a real Faster-Whisper throughput run.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import psutil

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.hardware import probe_compute, select_compute_plan
from app.subtitle_engine import SubtitleRules, reflow, validate_cues
from app.translation_units import TranslationUnitBuilder, split_translation_to_cues


SAMPLE_CUES = [
    {"cue_index": 0, "start": 0.0, "duration": 1.1, "original_text": "I don't think", "translated_text": ""},
    {"cue_index": 1, "start": 1.15, "duration": 1.3, "original_text": "that's what he meant.", "translated_text": ""},
    {"cue_index": 2, "start": 3.1, "duration": 1.2, "original_text": "Let's check the next example.", "translated_text": ""},
] * 80


def memory_mib() -> float:
    return round(psutil.Process().memory_info().rss / (1024 * 1024), 2)


def benchmark_units() -> dict[str, object]:
    # Copy/index sample so each cue is a valid unique subtitle row.
    cues = [{**cue, "cue_index": index, "start": index * 1.35} for index, cue in enumerate(SAMPLE_CUES)]
    before = memory_mib()
    started = time.perf_counter()
    units = TranslationUnitBuilder.from_environment().build(cues)
    redistributed = sum(len(split_translation_to_cues(unit.source_text, unit.cues)) for unit in units)
    rules = SubtitleRules.from_environment()
    processed = [{**cue, "translated_text": reflow(cue["original_text"], max_chars=rules.max_chars_per_line, max_lines=rules.max_lines)} for unit in units for cue in unit.cues]
    warnings = validate_cues(processed, rules)
    elapsed = time.perf_counter() - started
    return {"cue_count": len(cues), "unit_count": len(units), "redistributed_cues": redistributed, "qa_rows": len(warnings), "wall_seconds": round(elapsed, 5), "peak_rss_mib_estimate": max(before, memory_mib())}


def optional_asr(audio_path: Path | None, audio_seconds: float) -> dict[str, object]:
    if not audio_path:
        return {"status": "skipped", "reason": "No --audio local file supplied; no network/download benchmark was performed."}
    if not audio_path.is_file():
        return {"status": "skipped", "reason": f"Audio file not found: {audio_path}"}
    from app.transcription import WhisperYoutubeTranscriber
    transcriber = WhisperYoutubeTranscriber()
    # No source text/audio is printed or saved in benchmark output.
    started = time.perf_counter()
    model = transcriber._get_model()
    load_seconds = time.perf_counter() - started
    if audio_seconds <= 0:
        return {"status": "model_loaded", "model_load_seconds": round(load_seconds, 4), "runtime_plan": transcriber.runtime_plan.as_dict()}
    from app.media import VideoExporter
    with TemporaryDirectory(prefix="vietsub-benchmark-") as directory:
        clip = Path(directory) / "sample.wav"
        import subprocess
        command = [VideoExporter._find_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", "-t", str(audio_seconds), "-i", str(audio_path), "-ac", "1", "-ar", "16000", str(clip)]
        conversion = subprocess.run(command, capture_output=True, text=True, timeout=60)
        if conversion.returncode != 0 or not clip.exists():
            return {"status": "skipped", "reason": "Could not create short local benchmark clip.", "model_load_seconds": round(load_seconds, 4)}
        started = time.perf_counter()
        segments, _info = model.transcribe(str(clip), beam_size=1, vad_filter=True, condition_on_previous_text=True)
        count = sum(1 for _ in segments)
        elapsed = time.perf_counter() - started
    return {"status": "transcribed", "audio_seconds": audio_seconds, "model_load_seconds": round(load_seconds, 4), "transcribe_seconds": round(elapsed, 4), "audio_seconds_per_wall_second": round(audio_seconds / max(elapsed, 0.001), 3), "segment_count": count, "runtime_plan": transcriber.runtime_plan.as_dict()}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", default="after")
    parser.add_argument("--audio", type=Path)
    parser.add_argument("--audio-seconds", type=float, default=0, help="Bounded local ASR duration; 0 measures model load only.")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = {
        "label": args.label,
        "created_at_epoch": time.time(),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "environment": {key: os.getenv(key) for key in ("WHISPER_MODEL", "WHISPER_DEVICE", "WHISPER_COMPUTE_TYPE", "WHISPER_BATCH_SIZE", "TRANSLATION_CONCURRENCY")},
        "hardware": probe_compute(),
        "compute_plan": select_compute_plan().as_dict(),
        "unit_pipeline": benchmark_units(),
        "asr": optional_asr(args.audio, max(0, args.audio_seconds)),
    }
    output = args.output or Path("benchmarks") / f"v3-{args.label}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
