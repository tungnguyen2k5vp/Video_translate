import asyncio
import json
import os
import re
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app.dubbing import DubbingError, DubbingService, EdgeTTSProvider, edge_tts_is_available
from app.capabilities import runtime_capabilities
from app.dubbing import VOICE_OPTIONS
from app.jobs import JobManager
from app.media import VideoExporter, VideoPreviewer, cues_to_srt, cues_to_vtt
from app.realtime import REALTIME_OUTPUT_DIR, RealtimeSessionManager
from app.models import (
    ApiError,
    BookmarkCreateRequest,
    CueRetranslateResponse,
    CueSplitRequest,
    CueTimingUpdateRequest,
    CueTranslationUpdateRequest,
    DubbingActionResponse,
    DubbingCreateRequest,
    JobActionResponse,
    JobCreateRequest,
    SavedPhraseCreateRequest,
    SubtitleRequest,
    SubtitleResponse,
)
from app.storage import JobStorage, PIPELINE_VERSION
from app.subtitles import SubtitleService, SubtitleServiceError
from app.translation import CONTEXT_PROVIDERS, TranslationError, get_translation_provider, iflytek_is_configured, lara_is_configured
from app.translation_units import TranslationUnitBuilder, split_translation_to_cues
from app.transcription import TranscriptionError, WhisperYoutubeTranscriber


APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"
storage = JobStorage()
storage.initialize()
job_manager = JobManager(storage)
video_exporter = VideoExporter(storage)
video_previewer = VideoPreviewer(storage)
dubbing_service = DubbingService(storage)
legacy_subtitle_service = SubtitleService()
realtime_sessions = RealtimeSessionManager(glossary_loader=storage.list_glossary_terms)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    storage.recover_interrupted_jobs()
    if os.getenv("LOCAL_TRANSLATION_WARMUP", "false").lower() in {"true", "1", "yes"}:
        from app.translation_auto import LocalTranslatorProvider, local_ready
        if local_ready():
            try:
                await asyncio.to_thread(LocalTranslatorProvider().translate_many, ["Hello."], "en", "vi")
            except TranslationError:
                import logging
                logging.getLogger(__name__).warning("Local translation warmup failed; configured cloud providers remain available.")
    yield


app = FastAPI(
    title="VietSub Flow",
    version="2.0.0",
    description="Pipeline phụ đề Việt bền vững cho nhiều nguồn video, có thể tiếp tục.",
    docs_url="/api/docs",
    redoc_url=None,
    lifespan=lifespan,
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.middleware("http")
async def disable_stale_local_ui_cache(request: Request, call_next):
    """A local tool should pick up UI fixes on a normal browser refresh."""
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store, max-age=0, must-revalidate"
        response.headers["Pragma"] = "no-cache"
    return response


@app.exception_handler(SubtitleServiceError)
async def subtitle_error_handler(_request: Request, exc: SubtitleServiceError):
    return JSONResponse(
        status_code=422,
        content=ApiError(
            code=exc.code,
            message=exc.message,
            details=exc.details,
        ).model_dump(),
    )


@app.get("/", include_in_schema=False)
async def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/v1/health")
async def health():
    transcriber = WhisperYoutubeTranscriber()
    return {
        "status": "ok",
        "pipeline_version": PIPELINE_VERSION,
        "persistent_jobs": True,
        "progress_transport": "sse",
        "iflytek_configured": iflytek_is_configured(),
        "lara_configured": lara_is_configured(),
        "audio_fallback": True,
        "dubbing": {
            "enabled": True,
            "provider": "edge-tts",
            "provider_available": EdgeTTSProvider().health_check(),
            "voices": ["vi-VN-HoaiMyNeural", "vi-VN-NamMinhNeural"],
        },
        "realtime": {
            "enabled": True,
            "transport": "websocket",
            "audio_capture": "html5-media-stream-or-server-source-chunks",
            "youtube_capture": "server-side short audio chunks for live sources",
        },
        "supported_sources": [
            "youtube", "tiktok", "douyin", "facebook", "instagram",
            "vimeo", "bilibili", "x", "dailymotion", "yt-dlp",
        ],
        "whisper_model": transcriber.model_name,
        "capabilities": runtime_capabilities(storage.database_path),
    }


@app.get("/api/v1/capabilities")
async def capabilities():
    return runtime_capabilities(storage.database_path)


@app.get("/api/v1/providers")
async def providers():
    return runtime_capabilities(storage.database_path)["translation"]


@app.get("/api/v1/voices")
async def voices():
    return {"provider": "edge-tts", "available": EdgeTTSProvider().health_check(), "voices": VOICE_OPTIONS, "health": EdgeTTSProvider().capabilities()}


@app.get("/api/v1/voices/preview.mp3")
async def preview_voice(voice: str = "vi-VN-HoaiMyNeural"):
    if voice not in VOICE_OPTIONS:
        raise HTTPException(status_code=422, detail="Giọng đọc không hợp lệ.")
    import tempfile
    from app.storage import DATA_DIR
    directory = DATA_DIR / "voice-previews"
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / f"{voice}.mp3"
    def generate():
        if destination.is_file() and destination.stat().st_size:
            return
        with tempfile.TemporaryDirectory(dir=directory) as temporary:
            audio = Path(temporary) / "preview.mp3"
            EdgeTTSProvider().synthesize("Trí tuệ nhân tạo giúp chúng ta thấu hiểu nội dung video thế giới.", audio, voice, 1.0)
            os.replace(audio, destination)
    try:
        await asyncio.to_thread(generate)
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Không thể tải giọng Edge TTS. Hãy thử lại.") from exc
    return FileResponse(destination, media_type="audio/mpeg")


@app.get("/api/v1/jobs/{job_id}/speakers")
async def job_speakers(job_id: str):
    require_job(job_id)
    return {"job_id": job_id, "speakers": storage.list_speakers(job_id)}


@app.put("/api/v1/jobs/{job_id}/speakers/{speaker_id}")
async def update_speaker(job_id: str, speaker_id: str, payload: dict):
    require_job(job_id)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", speaker_id):
        raise HTTPException(status_code=422, detail="Invalid speaker ID")
    label = str(payload.get("label") or speaker_id).strip()
    voice = payload.get("voice")
    if not label or len(label) > 80 or (voice is not None and voice not in VOICE_OPTIONS):
        raise HTTPException(status_code=422, detail="Invalid speaker label or voice")
    storage.upsert_speaker(job_id, speaker_id, label, voice)
    return {"speaker_id": speaker_id, "label": label, "voice": voice}


@app.put("/api/v1/jobs/{job_id}/cues/{cue_index}/speaker")
async def assign_cue_speaker(job_id: str, cue_index: int, payload: dict):
    require_job(job_id)
    if cue_index < 0 or not any(cue["cue_index"] == cue_index for cue in storage.get_cues(job_id)):
        raise HTTPException(status_code=404, detail="Cue not found")
    speaker_id = payload.get("speaker_id")
    if speaker_id is not None and not any(
        row["speaker_id"] == speaker_id for row in storage.list_speakers(job_id)
    ):
        raise HTTPException(status_code=422, detail="Speaker not found")
    storage.set_cue_speaker(job_id, cue_index, speaker_id)
    return {"cue_index": cue_index, "speaker_id": speaker_id}


@app.get("/api/v1/jobs/{job_id}/qa")
async def subtitle_qa(job_id: str):
    require_job(job_id)
    cues = storage.get_cues(job_id)
    return {"job_id": job_id, "total": len(cues),
            "warnings": [cue for cue in cues if cue["qa_warnings"]]}


@app.get("/api/v1/glossary")
async def glossary(source_language: str = "en", target_language: str = "vi"):
    return {"terms": storage.list_glossary_terms(source_language, target_language),
            "hash": storage.glossary_hash(source_language, target_language)}


@app.post("/api/v1/glossary/terms", status_code=201)
async def create_glossary_term(payload: dict):
    source_language = str(payload.get("source_language") or "").strip()
    target_language = str(payload.get("target_language") or "").strip()
    source_term = str(payload.get("source_term") or "").strip()
    preferred = str(payload.get("preferred_translation") or "").strip()
    if source_language not in {"en", "zh", "zh-CN", "zh-TW", "vi"} or target_language not in {"en", "zh", "zh-CN", "zh-TW", "vi"}:
        raise HTTPException(status_code=422, detail="Unsupported glossary language")
    if not source_term or len(source_term) > 120 or len(preferred) > 120:
        raise HTTPException(status_code=422, detail="Invalid glossary term")
    return storage.add_glossary_term(
        source_language, target_language, source_term, preferred,
        do_not_translate=bool(payload.get("do_not_translate")),
        case_sensitive=bool(payload.get("case_sensitive")),
    )


@app.delete("/api/v1/glossary/terms/{term_id}")
async def remove_glossary_term(term_id: str):
    if not re.fullmatch(r"[a-f0-9]{32}", term_id) or not storage.delete_glossary_term(term_id):
        raise HTTPException(status_code=404, detail="Glossary term not found")
    return {"deleted": True}


@app.post("/api/v1/jobs", response_model=JobActionResponse, status_code=202)
async def create_job(payload: JobCreateRequest):
    job, reused = job_manager.create(payload)
    return JobActionResponse(job_id=job["id"], status=job["status"], reused=reused)


@app.get("/api/v1/jobs")
async def list_jobs(
    limit: int = Query(50, ge=1, le=200),
    deleted: bool = Query(False),
):
    return {
        "jobs": [job_snapshot(job) for job in storage.list_jobs(limit, deleted=deleted)]
    }


@app.get("/api/v1/jobs/{job_id}")
async def get_job(job_id: str):
    job = require_job(job_id)
    return job_snapshot(job)


@app.get("/api/v1/jobs/{job_id}/cues")
async def get_job_cues(job_id: str, after: int = Query(-1, ge=-1)):
    require_job(job_id)
    return {"job_id": job_id, "cues": storage.get_cues(job_id, after)}


@app.put("/api/v1/jobs/{job_id}/cues/{cue_index}")
async def update_job_cue(job_id: str, cue_index: int, payload: CueTranslationUpdateRequest):
    require_job(job_id)
    cues = storage.get_cues(job_id)
    if not any(int(cue["cue_index"]) == cue_index for cue in cues):
        raise HTTPException(status_code=404, detail="Không tìm thấy dòng phụ đề.")
    storage.update_cue_translation(job_id, cue_index, payload.translated_text.strip(), locked=payload.locked)
    return {"job_id": job_id, "cue": next(cue for cue in storage.get_cues(job_id) if int(cue["cue_index"]) == cue_index)}


@app.post("/api/v1/jobs/{job_id}/cues/{cue_index}/unlock")
async def unlock_job_cue(job_id: str, cue_index: int):
    require_job(job_id)
    storage.clear_cue_translation_lock(job_id, cue_index)
    return {"job_id": job_id, "cue_index": cue_index, "locked": False}


@app.put("/api/v1/jobs/{job_id}/cues/{cue_index}/timing")
async def update_job_cue_timing(job_id: str, cue_index: int, payload: CueTimingUpdateRequest):
    require_job(job_id)
    try:
        storage.update_cue_timing(job_id, cue_index, payload.start, payload.duration)
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"job_id": job_id, "cue": next((cue for cue in storage.get_cues(job_id) if int(cue["cue_index"]) == cue_index), None)}


@app.post("/api/v1/jobs/{job_id}/cues/{cue_index}/split")
async def split_job_cue(job_id: str, cue_index: int, payload: CueSplitRequest):
    require_job(job_id)
    try:
        updated_cues = storage.split_cue(
            job_id,
            cue_index,
            payload.split_time,
            payload.first_original,
            payload.second_original,
            payload.first_translated,
            payload.second_translated,
        )
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"job_id": job_id, "cues": updated_cues}


@app.post("/api/v1/jobs/{job_id}/cues/{cue_index}/merge")
async def merge_job_cue(job_id: str, cue_index: int):
    require_job(job_id)
    try:
        updated_cues = storage.merge_cues(job_id, cue_index)
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"job_id": job_id, "cues": updated_cues}


@app.post("/api/v1/jobs/{job_id}/cues/{cue_index}/retranslate", response_model=CueRetranslateResponse)
async def retranslate_job_cue(job_id: str, cue_index: int):
    job = require_job(job_id)
    cues = storage.get_cues(job_id)
    target_cue = next((cue for cue in cues if int(cue["cue_index"]) == cue_index), None)
    if not target_cue:
        raise HTTPException(status_code=404, detail="Không tìm thấy dòng phụ đề.")
    provider_name = job.get("provider_requested") or "google"
    if provider_name in {"auto", "youtube"}:
        provider_name = "auto"
    try:
        provider = get_translation_provider(provider_name)
        # A selected cue may be only half a sentence. Suggest its part of the
        # complete utterance without modifying any persisted/manual text.
        eligible = [{**cue, "manual_translation": False} for cue in cues]
        if all("start" in cue and "duration" in cue for cue in eligible):
            unit = next(unit for unit in TranslationUnitBuilder.from_environment(job.get("quality_profile", "balanced")).build(eligible) if cue_index in unit.cue_indexes)
            source_text = unit.source_text
        else:
            unit = None
            source_text = target_cue["original_text"]
        terms = storage.list_glossary_terms(job.get("source_language") or "auto", job.get("target_language") or "vi")
        protected, restore = job_manager._protect_terms(source_text, terms if isinstance(terms, list) else [])
        if provider_name in CONTEXT_PROVIDERS and unit is not None:
            protected = "[VSB_CONTEXT]" + json.dumps({"text": protected, "before": unit.context_before, "after": unit.context_after}, ensure_ascii=False)
        res = await asyncio.to_thread(provider.translate_many, [protected], job.get("source_language") or "auto", job.get("target_language") or "vi")
        suggested = res[0] if res else target_cue["translated_text"]
        suggested = restore(suggested)
        if unit is not None:
            suggested = split_translation_to_cues(suggested, unit.cues)[unit.cue_indexes.index(cue_index)]
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Dịch lại thất bại: {exc}") from exc
    return CueRetranslateResponse(
        job_id=job_id,
        cue_index=cue_index,
        current_translated=target_cue["translated_text"],
        suggested_translated=suggested,
        provider=provider_name,
    )


@app.get("/api/v1/jobs/{job_id}/bookmarks")
async def get_job_bookmarks(job_id: str):
    require_job(job_id)
    return {"job_id": job_id, "bookmarks": storage.get_bookmarks(job_id)}


@app.post("/api/v1/jobs/{job_id}/bookmarks")
async def create_job_bookmark(job_id: str, payload: BookmarkCreateRequest):
    require_job(job_id)
    bm = storage.add_bookmark(job_id, payload.timestamp, payload.label, payload.note)
    return {"job_id": job_id, "bookmark": bm}


@app.delete("/api/v1/jobs/{job_id}/bookmarks/{bookmark_id}")
async def delete_job_bookmark(job_id: str, bookmark_id: str):
    require_job(job_id)
    deleted = storage.delete_bookmark(bookmark_id)
    return {"job_id": job_id, "bookmark_id": bookmark_id, "deleted": deleted}


@app.get("/api/v1/saved-phrases")
async def get_saved_phrases():
    return {"phrases": storage.get_saved_phrases()}


@app.post("/api/v1/saved-phrases")
async def create_saved_phrase(payload: SavedPhraseCreateRequest):
    phrase = storage.add_saved_phrase(
        source_text=payload.source_text,
        translated_text=payload.translated_text,
        job_id=payload.job_id,
        timestamp=payload.timestamp,
        note=payload.note,
    )
    return {"phrase": phrase}


@app.delete("/api/v1/saved-phrases/{phrase_id}")
async def delete_saved_phrase(phrase_id: str):
    deleted = storage.delete_saved_phrase(phrase_id)
    return {"phrase_id": phrase_id, "deleted": deleted}



@app.get("/api/v1/jobs/{job_id}/events")
async def job_events(job_id: str):
    require_job(job_id)

    async def stream():
        last_fingerprint = None
        idle_ticks = 0
        while True:
            job = storage.get_job(job_id)
            if not job:
                yield "event: error\ndata: {\"message\":\"Job không còn tồn tại.\"}\n\n"
                return
            fingerprint = (
                job["updated_at"],
                job["status"],
                round(float(job["progress"]), 2),
                job["completed_segments"],
                job["export_status"],
                round(float(job["export_progress"]), 2),
                job["preview_status"],
                round(float(job["preview_progress"]), 2),
                *( 
                    (
                        dubbing["updated_at"], dubbing["status"], dubbing["stage"], round(float(dubbing["progress"]), 2),
                        dubbing.get("render_status"), round(float(dubbing.get("render_progress") or 0), 2),
                    )
                    if (dubbing := storage.latest_dubbing_for_source(job_id))
                    else (None, None, None, None, None, None)
                ),
            )
            if fingerprint != last_fingerprint:
                payload = json.dumps(job_snapshot(job), ensure_ascii=False)
                yield f"event: job\ndata: {payload}\n\n"
                last_fingerprint = fingerprint
                idle_ticks = 0
            else:
                idle_ticks += 1
                if idle_ticks >= 20:
                    yield ": keep-alive\n\n"
                    idle_ticks = 0
            terminal_job = job["status"] in {"COMPLETED", "FAILED", "CANCELLED"}
            terminal_export = job["export_status"] in {"NOT_STARTED", "COMPLETED", "FAILED"}
            terminal_preview = job["preview_status"] in {"NOT_STARTED", "COMPLETED", "FAILED"}
            terminal_dubbing = not dubbing or (
                dubbing["status"] in {"COMPLETED", "FAILED", "CANCELLED"}
                and dubbing.get("render_status") not in {"QUEUED", "RUNNING"}
            )
            if terminal_job and terminal_export and terminal_preview and terminal_dubbing:
                return
            await asyncio.sleep(0.65)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@app.post("/api/v1/jobs/{job_id}/resume", response_model=JobActionResponse, status_code=202)
async def resume_job(job_id: str):
    try:
        job = job_manager.resume(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên dịch.") from exc
    return JobActionResponse(job_id=job_id, status=job["status"])


@app.post("/api/v1/jobs/{job_id}/pause", response_model=JobActionResponse, status_code=202)
async def pause_job(job_id: str):
    try:
        job = job_manager.pause(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên dịch.") from exc
    return JobActionResponse(job_id=job_id, status=job["status"])


@app.post("/api/v1/jobs/{job_id}/cancel", response_model=JobActionResponse, status_code=202)
async def cancel_job(job_id: str):
    try:
        job = job_manager.cancel(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên dịch.") from exc
    return JobActionResponse(job_id=job_id, status=job["status"])


@app.get("/api/v1/jobs/{job_id}/subtitles.{subtitle_format}")
async def download_subtitles(job_id: str, subtitle_format: str):
    job = require_job(job_id)
    if job["status"] != "COMPLETED":
        raise HTTPException(status_code=409, detail="Phiên dịch chưa hoàn tất.")
    cues = storage.get_cues(job_id)
    if subtitle_format == "vtt":
        content = cues_to_vtt(cues)
        media_type = "text/vtt; charset=utf-8"
    elif subtitle_format == "srt":
        content = cues_to_srt(cues)
        media_type = "application/x-subrip; charset=utf-8"
    else:
        raise HTTPException(status_code=404, detail="Định dạng phụ đề không được hỗ trợ.")
    filename = f"{job['video_id']}-vi.{subtitle_format}"
    return Response(
        content="\ufeff" + content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/v1/jobs/{job_id}/export", status_code=202)
async def export_video(job_id: str, payload: dict[str, Any] | None = None):
    try:
        job = video_exporter.start(job_id, style=payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên dịch.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return job_snapshot(job)


@app.post("/api/v1/jobs/{job_id}/preview", status_code=202)
async def create_preview(job_id: str):
    try:
        job = video_previewer.start(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên dịch.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return job_snapshot(job)


@app.post("/api/v1/jobs/{job_id}/dubbing", response_model=DubbingActionResponse, status_code=202)
async def create_dubbing(job_id: str, payload: DubbingCreateRequest):
    try:
        dubbing, reused = dubbing_service.start(job_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên dịch.") from exc
    except (ValueError, DubbingError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return DubbingActionResponse(dubbing_id=dubbing["id"], status=dubbing["status"], reused=reused)


@app.get("/api/v1/dubbing/{dubbing_id}")
async def get_dubbing(dubbing_id: str):
    dubbing = storage.get_dubbing_job(dubbing_id)
    if not dubbing:
        raise HTTPException(status_code=404, detail="Không tìm thấy tác vụ lồng tiếng.")
    return dubbing_service.snapshot(dubbing)


@app.post("/api/v1/dubbing/{dubbing_id}/cancel", response_model=DubbingActionResponse, status_code=202)
async def cancel_dubbing(dubbing_id: str):
    try:
        dubbing = dubbing_service.cancel(dubbing_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Không tìm thấy tác vụ lồng tiếng.") from exc
    return DubbingActionResponse(dubbing_id=dubbing["id"], status=dubbing["status"])


@app.post("/api/v1/dubbing/{dubbing_id}/export", response_model=DubbingActionResponse, status_code=202)
async def export_dubbed_video(dubbing_id: str):
    try:
        dubbing = dubbing_service.start_video_export(dubbing_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Không tìm thấy tác vụ lồng tiếng.") from exc
    except (ValueError, DubbingError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return DubbingActionResponse(dubbing_id=dubbing["id"], status=dubbing["render_status"])


@app.get("/api/v1/dubbing/{dubbing_id}/video.mp4")
async def download_dubbed_video(dubbing_id: str):
    return dubbing_file_response(dubbing_id, "output_video_path", "dubbed.mp4", "video/mp4")


@app.get("/api/v1/dubbing/{dubbing_id}/subtitled.mp4")
async def download_dubbed_subtitled_video(dubbing_id: str):
    return dubbing_file_response(dubbing_id, "output_subtitled_path", "dubbed-vietsub.mp4", "video/mp4")


@app.get("/api/v1/dubbing/{dubbing_id}/audio.m4a")
async def download_dubbed_audio(dubbing_id: str):
    return dubbing_file_response(dubbing_id, "output_audio_path", "dubbed-vi.m4a", "audio/mp4")


@app.get("/api/v1/realtime/{session_id}/audio/{segment_id}.mp3")
async def stream_realtime_tts(session_id: str, segment_id: str):
    if not re.fullmatch(r"[a-f0-9-]{36}", session_id) or not re.fullmatch(r"[A-Za-z0-9-]{3,96}", segment_id):
        raise HTTPException(status_code=404, detail="Không tìm thấy audio trực tiếp.")
    path = REALTIME_OUTPUT_DIR / session_id / f"{segment_id}.mp3"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Audio trực tiếp chưa sẵn sàng.")
    return FileResponse(path, media_type="audio/mpeg")


@app.websocket("/api/v1/realtime/ws")
async def realtime_websocket(websocket: WebSocket):
    """Realtime protocol: init, audio, pause, resume, seek, stop; server owns ordering."""
    await websocket.accept()
    session = None
    source_task = None
    explicit_stop = False
    try:
        while True:
            payload = await websocket.receive_json()
            event_type = payload.get("type")
            if event_type == "init":
                session = realtime_sessions.create(payload)
                await websocket.send_json({
                    "type": "ready", "session_id": session.session_id,
                    "protocol_version": 2,
                    "state": "listening", "detail": "Đang nghe audio video…",
                })
                if session.capture_mode == "server-source" and session.source_url:
                    source_task = asyncio.create_task(realtime_sessions.stream_source(session, websocket.send_json))
                elif session.capture_mode == "server-source":
                    await websocket.send_json({"type": "error", "code": "missing_live_source", "message": "Hãy dán liên kết video đang phát để dịch trực tiếp."})
            elif session is None:
                await websocket.send_json({"type": "error", "code": "session_not_initialized", "message": "Hãy khởi tạo phiên trực tiếp trước."})
            elif event_type == "pause":
                session.paused = True
                await websocket.send_json({"type": "status", "state": "paused", "detail": "Đã tạm dừng nghe audio."})
            elif event_type == "resume":
                session.paused = False
                if session.pcm_parts:
                    try:
                        result = await asyncio.to_thread(realtime_sessions._flush_audio, session, True)
                        if result:
                            await websocket.send_json(result)
                    except (TranscriptionError, TranslationError) as exc:
                        session.paused = True
                        await websocket.send_json({"type": "error", "code": "provider_paused", "message": str(exc)})
                        continue
                if session.capture_mode == "server-source" and (source_task is None or source_task.done()):
                    source_task = asyncio.create_task(realtime_sessions.stream_source(session, websocket.send_json))
                await websocket.send_json({"type": "status", "state": "listening", "detail": "Đang nghe audio video…"})
            elif event_type == "seek":
                session.reset(max(0.0, float(payload.get("position") or 0.0)))
                await websocket.send_json({"type": "reset", "position": max(0.0, float(payload.get("position") or 0.0))})
            elif event_type == "position":
                session.timeline_position = max(0.0, float(payload.get("position") or 0.0))
            elif event_type == "audio":
                await websocket.send_json({"type": "status", "state": "processing", "detail": "Đang nhận dạng…"})
                try:
                    result = await realtime_sessions.process_audio(session, payload)
                    if result:
                        await websocket.send_json(result)
                except (ValueError, TranscriptionError, TranslationError) as exc:
                    session.paused = True
                    await websocket.send_json({"type": "error", "code": "realtime_processing_failed", "message": str(exc)})
                except Exception:
                    await websocket.send_json({"type": "error", "code": "realtime_processing_failed", "message": "Không thể xử lý đoạn audio trực tiếp; bạn có thể tiếp tục phát video hoặc thử lại."})
            elif event_type == "stop":
                explicit_stop = True
                session.generation += 1
                if source_task:
                    source_task.cancel()
                    with suppress(asyncio.CancelledError):
                        await source_task
                    source_task = None
                try:
                    result = await asyncio.to_thread(realtime_sessions._flush_audio, session, True)
                    if result:
                        await websocket.send_json(result)
                except (TranscriptionError, TranslationError) as exc:
                    await websocket.send_json({"type": "error", "code": "final_flush_failed", "message": str(exc)})
                await websocket.send_json({"type": "stopped"})
                return
    except WebSocketDisconnect:
        return
    finally:
        if session:
            if explicit_stop:
                realtime_sessions.cleanup(session)
            else:
                realtime_sessions.detach(session)
        if source_task:
            source_task.cancel()
            with suppress(asyncio.CancelledError):
                await source_task


@app.get("/api/v1/jobs/{job_id}/preview.mp4")
async def stream_preview_video(job_id: str):
    job = require_job(job_id)
    path = Path(job["preview_path"]) if job.get("preview_path") else None
    if job["preview_status"] != "COMPLETED" or not path or not path.exists():
        raise HTTPException(status_code=404, detail="Bản xem nhanh chưa sẵn sàng.")
    return FileResponse(path, media_type="video/mp4")


@app.post("/api/v1/jobs/{job_id}/delete")
async def delete_job(job_id: str):
    existing = storage.get_job(job_id)
    if existing and existing["status"] in {"QUEUED", "RUNNING", "CANCELLING"}:
        job_manager.cancel(job_id)
    job = storage.soft_delete_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên dịch.")
    return job_snapshot(job)


@app.post("/api/v1/jobs/{job_id}/restore")
async def restore_job(job_id: str):
    job = storage.restore_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên dịch.")
    return job_snapshot(job)


@app.get("/api/v1/jobs/{job_id}/video.mp4")
async def download_exported_video(job_id: str):
    job = require_job(job_id)
    path = Path(job["export_path"]) if job.get("export_path") else None
    if job["export_status"] != "COMPLETED" or not path or not path.exists():
        raise HTTPException(status_code=404, detail="Video MP4 chưa sẵn sàng.")
    return FileResponse(
        path,
        media_type="video/mp4",
        filename=f"{job['video_id']}-vietsub.mp4",
    )


@app.post(
    "/api/v1/subtitles",
    response_model=SubtitleResponse,
    responses={422: {"model": ApiError}},
)
async def create_subtitles_legacy(payload: SubtitleRequest):
    """Compatibility endpoint retained for existing integrations."""
    return await asyncio.to_thread(
        legacy_subtitle_service.build_subtitles,
        str(payload.video_url),
        payload.source_language,
        payload.translation_provider,
        payload.auto_transcribe,
        payload.target_language,
    )


def require_job(job_id: str) -> dict:
    job = storage.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên dịch.")
    return job


def job_snapshot(job: dict) -> dict:
    snapshot = dict(job)
    snapshot["download_urls"] = {
        "srt": f"/api/v1/jobs/{job['id']}/subtitles.srt",
        "vtt": f"/api/v1/jobs/{job['id']}/subtitles.vtt",
        "mp4": f"/api/v1/jobs/{job['id']}/video.mp4",
        "preview": f"/api/v1/jobs/{job['id']}/preview.mp4",
    }
    snapshot["dubbing"] = dubbing_service.snapshot(storage.latest_dubbing_for_source(job["id"]))
    snapshot["metrics"] = storage.get_job_metrics(job["id"])
    return snapshot


def dubbing_file_response(dubbing_id: str, field: str, filename_suffix: str, media_type: str):
    dubbing = storage.get_dubbing_job(dubbing_id)
    if not dubbing:
        raise HTTPException(status_code=404, detail="Không tìm thấy tác vụ lồng tiếng.")
    path_value = dubbing.get(field)
    path = Path(path_value) if path_value else None
    if dubbing["status"] != "COMPLETED" or not path or not path.exists():
        raise HTTPException(status_code=404, detail="Tệp lồng tiếng chưa sẵn sàng.")
    return FileResponse(path, media_type=media_type, filename=f"{dubbing_id}-{filename_suffix}")


def run() -> None:
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=os.getenv("TOOL_TRANSLATION_HOST", "127.0.0.1"),
        port=int(os.getenv("TOOL_TRANSLATION_PORT", "8000")),
        reload=False,
    )


if __name__ == "__main__":
    run()
