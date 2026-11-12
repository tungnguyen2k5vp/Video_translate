"""Optional AI vocal/background separation with content-addressed cache."""

from __future__ import annotations

import hashlib
import importlib.util
import os
import threading
from pathlib import Path
from typing import Protocol

from app.storage import DATA_DIR


class StemSeparator(Protocol):
    model_name: str
    device: str

    def available(self) -> bool: ...
    def cache_key(self, audio_path: Path) -> str: ...
    def separate(self, audio_path: Path) -> Path: ...


class AudioSeparatorBackend:
    """Loads python-audio-separator only for an explicitly selected AI mode."""

    _lock = threading.Lock()

    def __init__(self) -> None:
        self.model_name = os.getenv("STEM_MODEL", "UVR-MDX-NET-Inst_HQ_3.onnx")
        self.device = os.getenv("STEM_DEVICE", "auto")
        self.cache_root = DATA_DIR / "stem_cache"

    def available(self) -> bool:
        return (
            os.getenv("ENABLE_AI_STEM_SEPARATION", "false").lower() in {"1", "true", "yes"}
            and importlib.util.find_spec("audio_separator") is not None
        )

    def cache_key(self, audio_path: Path) -> str:
        digest = hashlib.sha256()
        digest.update(self.model_name.encode())
        with audio_path.open("rb") as source:
            while block := source.read(1024 * 1024):
                digest.update(block)
        return digest.hexdigest()

    def separate(self, audio_path: Path) -> Path:
        if not self.available():
            raise RuntimeError("AI separation requires ENABLE_AI_STEM_SEPARATION=true and audio-separator.")
        key = self.cache_key(audio_path)
        output_dir = self.cache_root / key
        background = output_dir / "instrumental.wav"
        if background.exists() and background.stat().st_size > 0:
            return background
        with self._lock:
            if background.exists() and background.stat().st_size > 0:
                return background
            from audio_separator.separator import Separator

            output_dir.mkdir(parents=True, exist_ok=True)
            separator = Separator(output_dir=str(output_dir), output_format="WAV")
            separator.load_model(model_filename=self.model_name)
            generated = separator.separate(
                str(audio_path),
                {"Instrumental": "instrumental", "Vocals": "vocals"},
            )
            if not background.exists() or background.stat().st_size == 0:
                matches = [Path(path) for path in generated if "instrumental" in str(path).lower()]
                if not matches:
                    raise RuntimeError("AI separator did not produce an instrumental stem.")
                background = matches[0]
            return background
