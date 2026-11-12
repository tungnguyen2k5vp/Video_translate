"""Lightweight runtime checks; never load an ML model in health endpoints."""

from __future__ import annotations

import importlib.metadata
import importlib.util
import os
import shutil
import sqlite3
from pathlib import Path

from app.asr import FasterWhisperBackend, WhisperXPrecisionBackend
from app.dubbing import VOICE_OPTIONS, edge_tts_is_available, EdgeTTSProvider
from app.media import VideoExporter
from app.hardware import select_compute_plan
from app.translation import provider_capabilities


def _package_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def _browser_path() -> str | None:
    """Detect common Windows installs without launching or reading browser data."""
    for executable in ("chrome", "msedge", "firefox"):
        located = shutil.which(executable)
        if located:
            return located
    roots = [
        os.getenv("PROGRAMFILES"), os.getenv("PROGRAMFILES(X86)"),
        os.getenv("LOCALAPPDATA"),
    ]
    relatives = [
        Path("Google/Chrome/Application/chrome.exe"),
        Path("Microsoft/Edge/Application/msedge.exe"),
        Path("Mozilla Firefox/firefox.exe"),
    ]
    for root in filter(None, roots):
        for relative in relatives:
            candidate = Path(root) / relative
            if candidate.is_file():
                return str(candidate)
    return None


def runtime_capabilities(database_path: Path) -> dict[str, object]:
    try:
        ffmpeg = VideoExporter._find_ffmpeg()
    except RuntimeError:
        ffmpeg = None
    try:
        with sqlite3.connect(database_path) as connection:
            database_ok = connection.execute("PRAGMA quick_check").fetchone()[0] == "ok"
            schema_version = int(connection.execute("PRAGMA user_version").fetchone()[0])
    except sqlite3.Error:
        database_ok, schema_version = False, None
    whisperx = WhisperXPrecisionBackend().capabilities()
    separator_installed = importlib.util.find_spec("audio_separator") is not None
    ai_stem_enabled = os.getenv("ENABLE_AI_STEM_SEPARATION", "false").lower() in {"1", "true", "yes"}
    return {
        "database": {"available": database_ok, "schema_version": schema_version},
        "ffmpeg": {"available": bool(ffmpeg and (Path(ffmpeg).exists() or shutil.which(ffmpeg))), "path": ffmpeg},
        "yt_dlp": {"available": importlib.util.find_spec("yt_dlp") is not None,
                   "version": _package_version("yt-dlp")},
        "browser": {"available": bool(browser := _browser_path()), "path": browser},
        "asr": {
            "selected": os.getenv("ASR_BACKEND", "auto"),
            "default": FasterWhisperBackend().capabilities(),
            "runtime": dict(FasterWhisperBackend._last_inference),
            "precision": whisperx,
            "word_alignment_enabled": os.getenv("ENABLE_WORD_ALIGNMENT", "true").lower() not in {"0", "false", "no"},
        },
        "translation": provider_capabilities(),
        "tts": {"edge": EdgeTTSProvider().health_check(), "voices": list(VOICE_OPTIONS), "edge_health": EdgeTTSProvider().capabilities()},
        "realtime": {"status": "available", "asr_mode": "rolling-local-agreement", "partial_translations": False, "commit_window_seconds": 12, "max_window_seconds": 22, "max_incoming_chunk_seconds": 10},
        "diarization": {
            "enabled": os.getenv("ENABLE_DIARIZATION", "false").lower() in {"1", "true", "yes"},
            "available": bool(whisperx["diarization"]),
            "requires": whisperx["diarization_requires"],
        },
        "stem_separation": {
            "enabled": ai_stem_enabled, "available": ai_stem_enabled and separator_installed,
            "installed": separator_installed,
            "requires": [] if separator_installed else ["pip install audio-separator"],
        },
        "compute": select_compute_plan().as_dict(),
    }
