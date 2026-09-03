import asyncio
import json
import os
import re
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app.dubbing import DubbingError, DubbingService, edge_tts_is_available
from app.jobs import JobManager
from app.media import VideoExporter, VideoPreviewer, cues_to_srt, cues_to_vtt
from app.realtime import REALTIME_OUTPUT_DIR, RealtimeSessionManager
from app.models import (
    ApiError,
    DubbingActionResponse,
    DubbingCreateRequest,
    JobActionResponse,
    JobCreateRequest,
    SubtitleRequest,
    SubtitleResponse,
)
from app.storage import JobStorage, PIPELINE_VERSION
from app.subtitles import SubtitleService, SubtitleServiceError
from app.translation import TranslationError, iflytek_is_configured, lara_is_configured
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
realtime_sessions = RealtimeSessionManager()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    storage.recover_interrupted_jobs()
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
            "provider_available": edge_tts_is_available(),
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
    }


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
async def export_video(job_id: str):
    try:
        job = video_exporter.start(job_id)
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
    try:
        while True:
            payload = await websocket.receive_json()
            event_type = payload.get("type")
            if event_type == "init":
                session = realtime_sessions.create(payload)
                await websocket.send_json({
                    "type": "ready", "session_id": session.session_id,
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
                await websocket.send_json({"type": "status", "state": "listening", "detail": "Đang nghe audio video…"})
            elif event_type == "seek":
                session.reset(max(0.0, float(payload.get("position") or 0.0)))
                await websocket.send_json({"type": "reset", "position": max(0.0, float(payload.get("position") or 0.0))})
            elif event_type == "position":
                session.timeline_position = max(0.0, float(payload.get("position") or 0.0))
            elif event_type == "audio":
                await websocket.send_json({"type": "partial", "segment_id": payload.get("chunk_id"), "text": "Đang nhận dạng…"})
                try:
                    result = await realtime_sessions.process_audio(session, payload)
                    if result:
                        await websocket.send_json(result)
                except (ValueError, TranscriptionError, TranslationError) as exc:
                    await websocket.send_json({"type": "error", "code": "realtime_processing_failed", "message": str(exc)})
                except Exception:
                    await websocket.send_json({"type": "error", "code": "realtime_processing_failed", "message": "Không thể xử lý đoạn audio trực tiếp; bạn có thể tiếp tục phát video hoặc thử lại."})
            elif event_type == "stop":
                await websocket.send_json({"type": "stopped"})
                return
    except WebSocketDisconnect:
        return
    finally:
        if session:
            realtime_sessions.cleanup(session)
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
