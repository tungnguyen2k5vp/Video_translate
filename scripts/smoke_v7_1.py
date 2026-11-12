"""Explicit, bounded live Edge TTS smoke check; never used by pytest."""
import argparse
import asyncio
import importlib.metadata
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


async def main(output):
    import edge_tts
    from app.media import VideoExporter
    report = {"version": importlib.metadata.version("edge-tts")}
    started = time.perf_counter()
    try:
        voices = await asyncio.wait_for(edge_tts.list_voices(), 20)
        report["voices"] = [v["ShortName"] for v in voices if v["Locale"] == "vi-VN"]
    except Exception as exc:
        report["voice_list_error"] = {"type": type(exc).__name__, "status": getattr(exc, "status", None)}
    audio = output.with_suffix(".mp3")
    try:
        await asyncio.wait_for(edge_tts.Communicate("Xin chào, đây là kiểm tra giọng tiếng Việt.", voice="vi-VN-HoaiMyNeural").save(str(audio)), 30)
        check = subprocess.run([VideoExporter._find_ffmpeg(), "-v", "error", "-i", str(audio), "-f", "null", "-"], capture_output=True, timeout=15)
        report.update(bytes=audio.stat().st_size, audio_valid=check.returncode == 0 and audio.stat().st_size > 0)
    except Exception as exc:
        report["synthesis_error"] = {"type": type(exc).__name__, "status": getattr(exc, "status", None)}
    report["seconds"] = round(time.perf_counter() - started, 3)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report))


def google_smoke(output):
    from app.translation import GoogleTranslatorProvider
    provider = GoogleTranslatorProvider()
    report = {"max_live_attempts": 1}
    started = time.perf_counter()
    try:
        report["translation"] = provider.translate_many(["Hello, this is a short translation check."], "en", "vi")
    except Exception as exc:
        report["error"] = {"type": type(exc).__name__, "retry_after": getattr(exc, "retry_after", None)}
    report.update(seconds=round(time.perf_counter() - started, 3), health=provider.capabilities())
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--provider", choices=["edge", "google"], default="edge")
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    google_smoke(args.output) if args.provider == "google" else asyncio.run(main(args.output))
