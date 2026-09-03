import base64
import os
import re
import shutil
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Callable

from app.media import VideoExporter
from app.utils import parse_video_source


class TranscriptionError(RuntimeError):
    pass


class LiveStreamNotSupported(TranscriptionError):
    """Raised before yt-dlp hands an endless live HLS playlist to FFmpeg."""

    pass


@dataclass(frozen=True)
class TranscribedSegment:
    start: float
    duration: float
    text: str


@dataclass(frozen=True)
class TranscriptionResult:
    language_code: str
    language_probability: float
    segments: list[TranscribedSegment]
    media_id: str | None = None
    title: str | None = None
    platform: str | None = None


@dataclass(frozen=True)
class DownloadedAudio:
    path: Path
    media_id: str
    title: str | None
    platform: str


class WhisperYoutubeTranscriber:
    """Download speech-sized audio from a supported video page and transcribe it."""

    _models: dict[tuple[str, str, str], object] = {}
    _model_lock = threading.Lock()

    def __init__(self) -> None:
        self.model_name = os.getenv("WHISPER_MODEL", "base")
        self.device = os.getenv("WHISPER_DEVICE", "cpu")
        self.compute_type = os.getenv("WHISPER_COMPUTE_TYPE", "int8")
        self.max_duration_seconds = int(os.getenv("MAX_VIDEO_MINUTES", "180")) * 60
        self.batch_size = max(1, int(os.getenv("WHISPER_BATCH_SIZE", "4")))
        self.model_cache = Path(__file__).resolve().parents[1] / ".models"

    def transcribe(
        self,
        source_url: str,
        requested_language: str,
        *,
        progress_callback: Callable[[float], None] | None = None,
        segment_callback: Callable[[TranscribedSegment], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> TranscriptionResult:
        with TemporaryDirectory(prefix="vietsub-audio-") as temporary_dir:
            downloaded = self._download_audio(
                source_url,
                Path(temporary_dir),
                progress_callback=(
                    (lambda value: progress_callback(value * 0.2))
                    if progress_callback
                    else None
                ),
                cancel_event=cancel_event,
            )
            self._raise_if_cancelled(cancel_event)
            model = self._get_model()
            language = requested_language if requested_language in {"en", "zh"} else None
            try:
                transcribe_options = {
                    "language": language,
                    "beam_size": max(1, int(os.getenv("WHISPER_BEAM_SIZE", "1"))),
                    "vad_filter": True,
                    "vad_parameters": {"min_silence_duration_ms": 500},
                    "condition_on_previous_text": True,
                }
                if self.batch_size > 1:
                    from faster_whisper import BatchedInferencePipeline

                    engine = BatchedInferencePipeline(model=model)
                    raw_segments, info = engine.transcribe(
                        str(downloaded.path),
                        batch_size=self.batch_size,
                        without_timestamps=False,
                        **transcribe_options,
                    )
                else:
                    raw_segments, info = model.transcribe(
                        str(downloaded.path),
                        **transcribe_options,
                    )
                segments: list[TranscribedSegment] = []
                audio_duration = max(1.0, float(getattr(info, "duration", 0) or 0))
                for raw_segment in raw_segments:
                    self._raise_if_cancelled(cancel_event)
                    text = " ".join(raw_segment.text.strip().split())
                    if not text:
                        continue
                    segment = TranscribedSegment(
                        start=max(0.0, float(raw_segment.start)),
                        duration=max(
                            0.2,
                            float(raw_segment.end) - float(raw_segment.start),
                        ),
                        text=text,
                    )
                    segments.append(segment)
                    if segment_callback:
                        segment_callback(segment)
                    if progress_callback:
                        speech_progress = min(1.0, float(raw_segment.end) / audio_duration)
                        progress_callback(0.2 + speech_progress * 0.8)
                if (
                    not segments
                    and os.getenv("WHISPER_RETRY_WITHOUT_VAD", "true").lower()
                    not in {"0", "false", "no"}
                ):
                    retry_options = dict(transcribe_options)
                    retry_options["vad_filter"] = False
                    retry_options.pop("vad_parameters", None)
                    retry_segments, info = model.transcribe(
                        str(downloaded.path),
                        **retry_options,
                    )
                    audio_duration = max(
                        1.0, float(getattr(info, "duration", 0) or 0)
                    )
                    for raw_segment in retry_segments:
                        self._raise_if_cancelled(cancel_event)
                        text = " ".join(raw_segment.text.strip().split())
                        if not text:
                            continue
                        segment = TranscribedSegment(
                            start=max(0.0, float(raw_segment.start)),
                            duration=max(
                                0.2,
                                float(raw_segment.end) - float(raw_segment.start),
                            ),
                            text=text,
                        )
                        segments.append(segment)
                        if segment_callback:
                            segment_callback(segment)
                        if progress_callback:
                            speech_progress = min(
                                1.0, float(raw_segment.end) / audio_duration
                            )
                            progress_callback(0.2 + speech_progress * 0.8)
            except TranscriptionError:
                raise
            except Exception as exc:
                raise TranscriptionError(
                    f"Whisper không thể nhận dạng audio: {exc}"
                ) from exc

        if not segments:
            raise TranscriptionError("Không phát hiện được lời nói trong video.")
        return TranscriptionResult(
            language_code=str(info.language or requested_language or "unknown"),
            language_probability=float(info.language_probability or 0.0),
            segments=segments,
            media_id=downloaded.media_id,
            title=downloaded.title,
            platform=downloaded.platform,
        )

    def _download_audio(
        self,
        source_url: str,
        temporary_dir: Path,
        *,
        progress_callback: Callable[[float], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> DownloadedAudio:
        try:
            from yt_dlp import YoutubeDL
            from yt_dlp.utils import DownloadError
        except ImportError as exc:
            raise TranscriptionError(
                "Thiếu yt-dlp. Hãy cài lại requirements.txt."
            ) from exc

        try:
            source = parse_video_source(source_url)
        except ValueError as exc:
            raise TranscriptionError(str(exc)) from exc
        video_url = source.url
        node_path = shutil.which("node")
        common_options = {
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "js_runtimes": {
                "node": ({"path": node_path} if node_path else {}),
            },
            "socket_timeout": int(os.getenv("SOURCE_TIMEOUT_SECONDS", "30")),
            "retries": max(1, int(os.getenv("SOURCE_DOWNLOAD_RETRIES", "2"))),
            "fragment_retries": max(
                1, int(os.getenv("SOURCE_DOWNLOAD_RETRIES", "2"))
            ),
            "concurrent_fragment_downloads": max(
                1, int(os.getenv("AUDIO_FRAGMENT_CONCURRENCY", "4"))
            ),
        }
        # yt-dlp must have FFmpeg even when it only downloads audio: YouTube
        # frequently returns HLS/DASH manifests, and imageio-ffmpeg is already
        # the bundled FFmpeg runtime used by this project for exports.
        ffmpeg_path = VideoExporter._find_ffmpeg()
        if ffmpeg_path:
            common_options["ffmpeg_location"] = ffmpeg_path
        cookie_file = (
            os.getenv("VIDEO_COOKIES_FILE", "").strip()
            or os.getenv("YOUTUBE_COOKIES_FILE", "").strip()
        )
        if cookie_file:
            common_options["cookiefile"] = cookie_file

        failures: list[str] = []
        if source.platform == "douyin" and source.source_id.isdigit():
            from app.douyin import DouyinBrowserError, resolve_douyin_audio

            browser_retries = max(1, int(os.getenv("DOUYIN_BROWSER_RETRIES", "2")))
            for attempt in range(1, browser_retries + 1):
                try:
                    resolved = resolve_douyin_audio(
                        source.source_id,
                        temporary_dir,
                        progress_callback=progress_callback,
                        cancel_event=cancel_event,
                    )
                    return DownloadedAudio(
                        path=resolved.path,
                        media_id=source.source_id,
                        title=resolved.title,
                        platform=source.platform,
                    )
                except DouyinBrowserError as exc:
                    failures.append(f"chrome_audio_{attempt}: {exc}")
                except Exception as exc:
                    failures.append(f"chrome_audio_{attempt}: {exc}")

        def download_progress(event: dict) -> None:
            self._raise_if_cancelled(cancel_event)
            if not progress_callback or event.get("status") != "downloading":
                return
            downloaded = float(event.get("downloaded_bytes") or 0)
            total = float(
                event.get("total_bytes") or event.get("total_bytes_estimate") or 0
            )
            if total > 0:
                progress_callback(min(0.98, downloaded / total))

        output_template = str(temporary_dir / "audio.%(ext)s")
        # Android VR currently exposes small direct audio streams without needing
        # a logged-in account. The automatic profile remains as a compatibility
        # fallback for videos where YouTube changes the available clients.
        profiles = (
            (
                (
                    "android_vr",
                    {"extractor_args": {"youtube": {"player_client": ["android_vr"]}}},
                ),
                ("automatic", {}),
            )
            if source.platform == "youtube"
            else (("automatic", {}),)
        )
        for profile_name, profile_options in profiles:
            def reject_live_stream(info: dict, *, incomplete: bool) -> str | None:
                if not incomplete and (info.get("is_live") or info.get("live_status") == "is_live"):
                    return "VietSub Flow chưa thể tải toàn bộ audio của livestream đang phát."
                return None

            download_options = {
                **common_options,
                **profile_options,
                "format": (
                    "139/249/bestaudio[ext=m4a][abr<=64]/"
                    "bestaudio[abr<=64]/bestaudio[abr<=96]/bestaudio/best"
                    if source.platform == "youtube"
                    else "bestaudio[abr<=96]/bestaudio/best"
                ),
                "outtmpl": output_template,
                "max_filesize": 500 * 1024 * 1024,
                "progress_hooks": [download_progress],
                "match_filter": reject_live_stream,
            }
            try:
                # A single extract call both returns metadata and downloads audio.
                # The previous implementation extracted metadata first, doubling
                # YouTube requests and making the audio fallback prone to timeout.
                with YoutubeDL(download_options) as downloader:
                    info = downloader.extract_info(video_url, download=True)
                    if info.get("is_live") or info.get("live_status") == "is_live":
                        raise LiveStreamNotSupported(
                            "Video này đang livestream/DVR. Hãy dùng chế độ Dịch trực tiếp khi nguồn phát hỗ trợ audio HTML5, hoặc chờ livestream kết thúc rồi dịch toàn bộ."
                        )
                    duration = info.get("duration")
                    if duration and float(duration) > self.max_duration_seconds:
                        limit_minutes = self.max_duration_seconds // 60
                        raise TranscriptionError(
                            f"Video dài quá giới hạn {limit_minutes} phút của tool."
                        )
                    requested = info.get("requested_downloads") or []
                    candidate = requested[0].get("filepath") if requested else None
                    audio_path = (
                        Path(candidate)
                        if candidate
                        else Path(downloader.prepare_filename(info))
                    )
                if not audio_path.exists():
                    matches = [
                        path
                        for path in temporary_dir.glob("audio.*")
                        if path.is_file() and path.suffix not in {".part", ".ytdl"}
                    ]
                    if not matches:
                        raise DownloadError("yt-dlp không tạo được tệp audio tạm.")
                    audio_path = matches[0]
                raw_media_id = str(info.get("id") or source.source_id)
                media_id = re.sub(r"[^A-Za-z0-9_.-]+", "-", raw_media_id).strip("-.")
                return DownloadedAudio(
                    path=audio_path,
                    media_id=(media_id[:96] or source.source_id),
                    title=(str(info.get("title")).strip() if info.get("title") else None),
                    platform=source.platform,
                )
            except TranscriptionError:
                raise
            except DownloadError as exc:
                if "livestream đang phát" in str(exc):
                    raise LiveStreamNotSupported(
                        "Video này đang livestream/DVR. Hãy dùng chế độ Dịch trực tiếp khi nguồn phát hỗ trợ audio HTML5, hoặc chờ livestream kết thúc rồi dịch toàn bộ."
                    ) from exc
                failures.append(f"{profile_name}: {exc}")
                if source.platform == "youtube" and "403" in str(exc):
                    break
            except Exception as exc:
                failures.append(f"{profile_name}: {exc}")

        if source.platform == "youtube" and os.getenv("YOUTUBE_BROWSER_FALLBACK", "true").lower() not in {"0", "false", "no"}:
            try:
                return self._download_audio_via_browser(
                    video_url,
                    source,
                    temporary_dir,
                    progress_callback=progress_callback,
                    cancel_event=cancel_event,
                )
            except TranscriptionError as exc:
                failures.append(f"browser_capture: {exc}")
            except Exception as exc:
                # Playwright can raise its own Error subclass for navigation,
                # browser launch, or MediaRecorder failures. Keep those errors
                # inside the audio fallback so the job returns a friendly,
                # retryable transcription error instead of an unhandled 500.
                failures.append(f"browser_capture: {exc}")

        detail = " | ".join(failures[-2:])
        cookie_hint = (
            " Hãy cấu hình VIDEO_COOKIES_FILE nếu video yêu cầu đăng nhập."
            if not cookie_file
            else ""
        )
        raise TranscriptionError(
            f"Không tải được luồng âm thanh từ {source.platform} sau khi thử nguồn dự phòng."
            f"{cookie_hint} Chi tiết: {detail}"
        )

    def _download_audio_via_browser(
        self,
        source_url: str,
        source,
        temporary_dir: Path,
        *,
        progress_callback: Callable[[float], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> DownloadedAudio:
        """Capture public YouTube audio when direct media URLs return HTTP 403.

        This uses a clean Playwright browser page and the page's own media element;
        it never reads browser cookies or account credentials.
        """
        try:
            from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
            from playwright.sync_api import sync_playwright
            from app.douyin import _find_chromium
        except ImportError as exc:
            raise TranscriptionError("Thiáº¿u Playwright Ä‘á»ƒ dá»± phÃ²ng nháº­n audio YouTube.") from exc

        executable = _find_chromium()
        if not executable:
            raise TranscriptionError("KhÃ´ng tÃ¬m tháº¥y Chrome/Edge Ä‘á»ƒ nháº­n audio YouTube.")
        timeout_seconds = max(20, int(os.getenv("YOUTUBE_BROWSER_TIMEOUT_SECONDS", "45")))
        capture_path = temporary_dir / "browser-capture.webm"
        normalized_path = temporary_dir / "browser-audio.wav"
        try:
            capture_limit_seconds = max(0.0, float(os.getenv("YOUTUBE_BROWSER_CAPTURE_MAX_SECONDS", "0")))
        except ValueError:
            capture_limit_seconds = 0.0
        try:
            capture_rate = min(2.0, max(1.0, float(os.getenv("YOUTUBE_BROWSER_CAPTURE_RATE", "1.25"))))
        except ValueError:
            capture_rate = 1.25

        def raise_if_cancelled() -> None:
            if cancel_event and cancel_event.is_set():
                raise TranscriptionError("PhiÃªn dá»‹ch Ä‘Ã£ Ä‘Æ°á»£c há»§y.")

        def push_audio(_source, payload: dict) -> None:
            raise_if_cancelled()
            encoded = payload.get("data")
            if not isinstance(encoded, str) or not encoded:
                return
            with capture_path.open("ab") as target:
                target.write(base64.b64decode(encoded))
            if progress_callback:
                duration = float(payload.get("duration") or 0)
                position = float(payload.get("position") or 0)
                if duration > 0:
                    # ``transcribe`` maps the download phase to its first 20%.
                    # Report a normalized 0..1 value here so a long browser
                    # capture visibly advances instead of remaining at 20%.
                    progress_callback(min(1.0, max(0.01, position / duration)))

        capture_script = """
        async ({captureRate, captureLimit}) => {
          const video = document.querySelector('video');
          if (!video) return {error: 'no_video'};
          const stream = video.captureStream?.();
          const tracks = stream?.getAudioTracks?.() || [];
          if (!tracks.length) return {error: 'no_audio'};
          const audioStream = new MediaStream(tracks);
          const mimeType = ['audio/webm;codecs=opus', 'audio/webm'].find((x) => MediaRecorder.isTypeSupported(x));
          const recorder = new MediaRecorder(audioStream, mimeType ? {mimeType} : undefined);
          const pendingWrites = [];
          let stopped = false;
          recorder.ondataavailable = (event) => {
            if (!event.data.size) return;
            const write = (async () => {
              const bytes = new Uint8Array(await event.data.arrayBuffer());
              let binary = '';
              for (let index = 0; index < bytes.length; index += 0x8000) {
                binary += String.fromCharCode(...bytes.subarray(index, index + 0x8000));
              }
              await window.vietsubPushAudio({data: btoa(binary), position: video.currentTime, duration: video.duration});
            })();
            pendingWrites.push(write);
          };
          const waitForEnd = new Promise((resolve) => {
            const finish = () => {
              if (stopped) return;
              stopped = true;
              if (recorder.state === 'recording') recorder.stop();
              resolve();
            };
            video.addEventListener('ended', finish, {once: true});
            const timer = setInterval(() => {
              if (video.ended || (Number.isFinite(video.duration) && video.currentTime >= video.duration - 0.15) || (captureLimit > 0 && video.currentTime >= captureLimit)) {
                clearInterval(timer); finish();
              }
            }, 500);
          });
          video.playbackRate = captureRate;
          await video.play();
          recorder.start(1000);
          await waitForEnd;
          await new Promise((resolve) => {
            if (recorder.state === 'inactive') resolve();
            else recorder.addEventListener('stop', resolve, {once: true});
          });
          await Promise.all(pendingWrites);
          return {duration: video.duration, position: video.currentTime};
        }
        """

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=os.getenv("YOUTUBE_BROWSER_HEADLESS", "true").lower() not in {"0", "false", "no"},
                executable_path=str(executable),
                args=["--autoplay-policy=no-user-gesture-required"],
            )
            try:
                context = browser.new_context(locale="en-US")
                page = context.new_page()
                page.expose_binding("vietsubPushAudio", push_audio)
                try:
                    page.goto(source_url, wait_until="domcontentloaded", timeout=timeout_seconds * 1000)
                except PlaywrightTimeoutError:
                    pass
                page.wait_for_selector("video", timeout=timeout_seconds * 1000)
                raise_if_cancelled()
                result = page.evaluate(capture_script, {"captureRate": capture_rate, "captureLimit": capture_limit_seconds})
                if result.get("error") == "no_audio":
                    raise TranscriptionError("Trình duyệt không nhận được audio từ video YouTube.")
                if result.get("error") == "no_video":
                    raise TranscriptionError("Trình duyệt không mở được video YouTube.")
                title = " ".join(page.title().split()).strip() or None
            finally:
                browser.close()

        raise_if_cancelled()
        if not capture_path.exists() or capture_path.stat().st_size < 1024:
            raise TranscriptionError("Trình duyệt không ghi được dữ liệu audio YouTube.")
        ffmpeg = VideoExporter._find_ffmpeg()
        executable_ffmpeg = shutil.which(ffmpeg) or ffmpeg
        conversion_args = [executable_ffmpeg, "-y", "-loglevel", "error", "-i", str(capture_path)]
        if capture_rate > 1.001:
            conversion_args.extend(["-filter:a", f"atempo={1.0 / capture_rate:.6f}"])
        conversion_args.extend(["-ac", "1", "-ar", "16000", str(normalized_path)])
        conversion = subprocess.run(
            conversion_args,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=max(30, int(os.getenv("YOUTUBE_BROWSER_CONVERT_TIMEOUT_SECONDS", "180"))),
        )
        if conversion.returncode != 0 or not normalized_path.exists():
            raise TranscriptionError("Không thể chuẩn hóa audio thu từ trình duyệt YouTube.")
        return DownloadedAudio(path=normalized_path, media_id=source.source_id, title=title, platform=source.platform)

    def _get_model(self):
        cache_key = (self.model_name, self.device, self.compute_type)
        with self._model_lock:
            if cache_key in self._models:
                return self._models[cache_key]
            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:
                raise TranscriptionError(
                    "Thiếu faster-whisper. Hãy cài lại requirements.txt."
                ) from exc

            self.model_cache.mkdir(parents=True, exist_ok=True)
            try:
                model = WhisperModel(
                    self.model_name,
                    device=self.device,
                    compute_type=self.compute_type,
                    download_root=str(self.model_cache),
                    cpu_threads=max(0, int(os.getenv("WHISPER_CPU_THREADS", "0"))),
                    num_workers=max(1, int(os.getenv("WHISPER_WORKERS", "1"))),
                )
            except Exception as exc:
                raise TranscriptionError(
                    f"Không tải hoặc khởi tạo được model Whisper '{self.model_name}': {exc}"
                ) from exc
            self._models[cache_key] = model
            return model

    @staticmethod
    def _raise_if_cancelled(cancel_event: threading.Event | None) -> None:
        if cancel_event and cancel_event.is_set():
            raise TranscriptionError("Phiên dịch đã được hủy.")
