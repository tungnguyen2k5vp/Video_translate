"""Same local base model/audio/options on CPU or CUDA; no model download."""
import argparse
import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
parser = argparse.ArgumentParser()
parser.add_argument("--device", choices=["cpu", "cuda"], required=True)
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
os.environ.update(WHISPER_DEVICE=args.device, WHISPER_COMPUTE_TYPE="int8" if args.device == "cpu" else "int8_float16", WHISPER_CPU_FALLBACK="false", WHISPER_CPU_THREADS="4", WHISPER_BATCH_SIZE="1")
from app.hardware import configure_cuda_runtime, probe_compute
if args.device == "cuda":
    configure_cuda_runtime()
import ctranslate2
import psutil
from faster_whisper import WhisperModel
cache = ROOT / ".models/models--Systran--faster-whisper-base/snapshots"
model_path = next((p for p in cache.glob("*") if (p / "model.bin").is_file()), None)
assert model_path, "Existing base model not found; no model downloaded"
report = {"device": args.device, "hardware": probe_compute(), "compute_types": sorted(ctranslate2.get_supported_compute_types(args.device)), "model": "base", "batch": 1, "fixture": "benchmarks/v7/audio/en.wav", "trials": []}
def gpu_memory():
    result = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5, check=True)
    return int(result.stdout.splitlines()[0])
report["gpu_memory_before_load_mib"] = gpu_memory()
started = time.perf_counter()
model = WhisperModel(str(model_path), device=args.device, compute_type=os.environ["WHISPER_COMPUTE_TYPE"], cpu_threads=4)
report.update(model_load_seconds=round(time.perf_counter() - started, 4), actual_device=model.model.device)
report["gpu_memory_after_load_mib"] = gpu_memory()
for _ in range(3):
    started = time.perf_counter()
    segments, info = model.transcribe(str(ROOT / report["fixture"]), language="en", beam_size=1, vad_filter=True, word_timestamps=True)
    rows = list(segments)
    elapsed = time.perf_counter() - started
    report["trials"].append({"seconds": round(elapsed, 4), "audio_seconds": info.duration, "text": " ".join(s.text for s in rows), "timestamps_valid": all(w.start <= w.end for s in rows for w in (s.words or [])), "rss_mib": round(psutil.Process().memory_info().rss / 1048576, 2)})
    report["trials"][-1]["gpu_memory_used_mib"] = gpu_memory()
report["median_seconds"] = statistics.median(r["seconds"] for r in report["trials"])
report["memory_note"] = "RSS and device-wide GPU memory snapshots after trials, not peaks; GPU values include desktop/other processes."
args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
print(json.dumps(report))
