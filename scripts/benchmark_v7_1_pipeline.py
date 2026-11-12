"""Same real local ASR before/after; bounded deterministic translation latency."""
import argparse
import hashlib
import inspect
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import wave
import zipfile
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--root", type=Path, default=PROJECT)
parser.add_argument("--baseline", action="store_true")
parser.add_argument("--overlap", choices=["on", "off"], default="on")
parser.add_argument("--paced-only", action="store_true")
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
if args.baseline:
    with tempfile.TemporaryDirectory(prefix="v71-baseline-") as directory:
        with zipfile.ZipFile(PROJECT / "benchmarks/v7_1/source-before.zip") as archive:
            archive.extractall(directory)
        subprocess.run([sys.executable, __file__, "--root", directory, "--output", str(args.output.resolve()), *(["--paced-only"] if args.paced_only else [])], check=True)
    sys.exit()

sys.path.insert(0, str(args.root))
model = next((PROJECT / ".models/models--Systran--faster-whisper-base/snapshots").glob("*/model.bin")).parent
os.environ.update(WHISPER_MODEL=str(model), WHISPER_DEVICE="cpu", WHISPER_COMPUTE_TYPE="int8", WHISPER_CPU_THREADS="4", WHISPER_BATCH_SIZE="1", ASR_CHUNK_SECONDS="15", ASR_BEAM_SIZE="1", ENABLE_WORD_ALIGNMENT="true", ENABLE_ASR_TRANSLATION_OVERLAP="true" if args.overlap == "on" else "false", TRANSLATION_CONCURRENCY="1")
from app.jobs import JobManager
from app.storage import JobStorage
from app.transcription import DownloadedAudio
from app.realtime import FasterWhisperChunkProvider, RealtimeSessionManager
from app.media import VideoExporter
import psutil

class Provider:
    name, model = "contextual", "latency-fixture"
    def __init__(self):
        self.calls = 0
        self.first = None
        self.wall = 0
    def translate_many(self, texts, *_):
        started = time.perf_counter()
        self.first = self.first or started
        self.calls += 1
        time.sleep(.15)
        self.wall += time.perf_counter() - started
        return ["Translated " + (json.loads(text[13:])["text"] if text.startswith("[VSB_CONTEXT]") else text) for text in texts]

report = {"fixture": "en.wav repeated three times offline; single en.wav realtime", "model": "base", "device": "cpu", "compute_type": "int8", "threads": 4, "batch": 1, "beam": 1, "chunk_seconds": 15, "translation": "mock 150ms per batch, one worker; no network", "realtime_arrivals": "paced" if args.paced_only else "virtual", "offline": [], "realtime": []}
with tempfile.TemporaryDirectory(prefix="v71-bench-") as directory:
    directory = Path(directory)
    normalized = directory / "normalized.wav"
    subprocess.run([VideoExporter._find_ffmpeg(), "-y", "-loglevel", "error", "-i", str(PROJECT / "benchmarks/v7/audio/en.wav"), "-ac", "1", "-ar", "16000", str(normalized)], check=True, timeout=30)
    with wave.open(str(normalized), "rb") as recording:
        params, frames = recording.getparams(), recording.readframes(recording.getnframes())
    audio = directory / "repeated.wav"
    with wave.open(str(audio), "wb") as recording:
        recording.setparams(params)
        recording.writeframes(frames * 3)
    duration = len(frames) * 3 / (params.framerate * params.sampwidth * params.nchannels)
    # Warm model first, exclude cold load on both revisions.
    asr = FasterWhisperChunkProvider()
    asr.transcriber._get_model()
    for trial in range(0 if args.paced_only else 3):
        storage = JobStorage(directory / f"offline-{trial}.sqlite3")
        storage.initialize()
        manager = JobManager(storage)
        transcriber = manager.subtitle_service.transcriber
        transcriber._get_model()
        asr_wall = []
        transcribe = transcriber.transcribe
        def timed(*a, **kw):
            started = time.perf_counter()
            result = transcribe(*a, **kw)
            asr_wall.append((time.perf_counter() - started, time.perf_counter()))
            return result
        provider = Provider()
        job = storage.create_job(signature="benchmark", video_id="fixture", video_url="https://example.com/fixture", source_platform="fixture", source_language="en", target_language="vi", provider="contextual", auto_transcribe=True)
        peak = [0]
        finished = threading.Event()
        def sample():
            while not finished.wait(.01):
                peak[0] = max(peak[0], psutil.Process().memory_info().rss)
        sampler = threading.Thread(target=sample)
        sampler.start()
        started = time.perf_counter()
        with patch.object(transcriber, "_download_audio", return_value=DownloadedAudio(audio, "fixture", None, "fixture")), patch.object(transcriber, "transcribe", side_effect=timed), patch("app.jobs.get_translation_provider", return_value=provider):
            manager._run(job["id"], threading.Event())
        elapsed = time.perf_counter() - started
        finished.set()
        sampler.join()
        manager.executor.shutdown(wait=True)
        assert storage.get_job(job["id"])["status"] == "COMPLETED", storage.get_job(job["id"])
        rows = storage.get_cues(job["id"])
        report["last_output"] = [{key:row[key] for key in ("start", "duration", "original_text", "translated_text")} for row in rows]
        metrics = storage.get_job_metrics(job["id"])
        report["offline"].append({"seconds": round(elapsed,4), "audio_seconds": duration, "audio_per_wall_second": round(duration/elapsed,3), "asr_pipeline_seconds": round(asr_wall[0][0],4), "translation_call_seconds": round(provider.wall,4), "first_translation_before_asr_finish": provider.first < asr_wall[0][1], "overlap_seconds": round(max(0,asr_wall[0][1]-provider.first),4), "provider_calls": provider.calls, "retry_count": metrics.get("retry_count",0), "cache_hits": metrics.get("cache_hits",0), "cues": len(rows), "output_hash": hashlib.sha256(json.dumps([(r["start"],r["duration"],r["original_text"],r["translated_text"]) for r in rows],ensure_ascii=True).encode()).hexdigest(), "peak_rss_mib": round(peak[0]/1048576,2), "metrics": metrics})

    # Virtual arrival timing: two seconds of 16kHz PCM per decode, no wall-clock sleeps.
    assert params.framerate == 16000 and params.nchannels == 1 and params.sampwidth == 2
    for trial in range(1 if args.paced_only else 3):
        manager = RealtimeSessionManager(asr)
        session = manager.create({"source_language":"en", "translation_provider":"contextual", "latency_mode":"balanced"})
        provider = Provider()
        events, compute, retained = [], 0, 0
        pcm = frames
        realtime_started = time.perf_counter()
        with patch("app.realtime.get_translation_provider", return_value=provider):
            for offset in range(0,len(pcm),64000):
                part = pcm[offset:offset+64000]
                if args.paced_only:
                    time.sleep(max(0, realtime_started + (offset+len(part))/32000 - time.perf_counter()))
                if session.buffer_start is None:
                    session.buffer_start = offset / 32000
                session.buffer_end = (offset+len(part))/32000
                session.pcm_parts.append(part)
                retained = max(retained,sum(map(len,session.pcm_parts)))
                started = time.perf_counter()
                event = manager._flush_audio(session)
                compute += time.perf_counter()-started
                if event:
                    events.append({"type":event["type"], "audio_arrival_seconds":session.buffer_end, "compute_seconds":compute, "received_seconds":round(time.perf_counter()-realtime_started,4), "source_text":event.get("source_text",event.get("text"))})
            started = time.perf_counter()
            event = manager._flush_audio(session, force=True) if "force" in inspect.signature(manager._flush_audio).parameters else manager._flush_audio(session)
            compute += time.perf_counter()-started
            if event:
                events.append({"type":event["type"],"audio_arrival_seconds":session.buffer_end,"compute_seconds":compute,"received_seconds":round(time.perf_counter()-realtime_started,4),"source_text":event.get("source_text")})
        partials = [e for e in events if e["type"] == "partial" and e["source_text"]]
        finals = [e for e in events if e["type"] == "final"]
        report["realtime"].append({"first_partial": partials[0] if partials else None, "first_final":finals[0] if finals else None, "provider_calls":provider.calls,"max_retained_audio_seconds":retained/32000,"compute_seconds":round(compute,4),"events":events})
        manager.cleanup(session)
report["median_offline_seconds"] = statistics.median(row["seconds"] for row in report["offline"]) if report["offline"] else None
report["limitations"] = "Short self-authored English fixture. Realtime input is PCM at 2-second boundaries; --paced-only waits for audio time and reports actual received_seconds. Capture/WebSocket overhead excluded. Mock translation, not real provider throughput. CPU process RSS sampled at 10ms; GPU memory not used in this comparison. ASR pipeline time includes extraction, DB and backpressure."
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
print(json.dumps({"output":str(args.output),"median_offline_seconds":report["median_offline_seconds"]}))
