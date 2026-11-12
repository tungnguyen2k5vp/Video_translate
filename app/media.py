import os
import shutil
import subprocess
import tempfile
import textwrap
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from app.storage import DATA_DIR, JobStorage
from app.utils import parse_video_source, seconds_to_vtt_timestamp


def _readable_lines(text: str, width: int = 44) -> str:
    lines = textwrap.wrap(
        " ".join(str(text or "").split()),
        width=width,
        break_long_words=False,
        break_on_hyphens=False,
    )
    return "\n".join(lines) if lines else ""


def cues_to_vtt(cues: list[dict[str, Any]]) -> str:
    output = ["WEBVTT", ""]
    for position, cue in enumerate(cues, 1):
        output.extend(
            [
                str(position),
                f"{seconds_to_vtt_timestamp(cue['start'])} --> "
                f"{seconds_to_vtt_timestamp(cue['start'] + cue['duration'])}",
                _readable_lines(cue["translated_text"]),
                "",
            ]
        )
    return "\n".join(output)


def cues_to_srt(cues: list[dict[str, Any]]) -> str:
    output: list[str] = []
    for position, cue in enumerate(cues, 1):
        start = seconds_to_vtt_timestamp(cue["start"]).replace(".", ",")
        end = seconds_to_vtt_timestamp(cue["start"] + cue["duration"]).replace(".", ",")
        output.extend(
            [
                str(position),
                f"{start} --> {end}",
                _readable_lines(cue["translated_text"]),
                "",
            ]
        )
    return "\n".join(output)


class VideoExporter:
    def __init__(self, storage: JobStorage) -> None:
        self.storage = storage
        self.output_dir = DATA_DIR / "exports"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.executor = ThreadPoolExecutor(
            max_workers=max(1, int(os.getenv("EXPORT_CONCURRENCY", "1"))),
            thread_name_prefix="vietsub-export",
        )
        self._lock = threading.Lock()
        self._active: set[str] = set()
        self._styles: dict[str, dict[str, Any]] = {}

    def start(self, job_id: str, style: dict[str, Any] | None = None) -> dict[str, Any]:
        job = self.storage.get_job(job_id)
        if not job:
            raise KeyError(job_id)
        if job["status"] != "COMPLETED":
            raise ValueError("Chỉ có thể xuất video sau khi dịch hoàn tất.")
        if style:
            self._styles[job_id] = style
        existing = Path(job["export_path"]) if job.get("export_path") else None
        if not style and job["export_status"] == "COMPLETED" and existing and existing.exists():
            return job
        with self._lock:
            if job_id in self._active:
                return job
            self._active.add(job_id)
        self.storage.update_job(
            job_id,
            export_status="QUEUED",
            export_progress=0,
            export_error=None,
        )
        future = self.executor.submit(self._export, job_id)
        future.add_done_callback(lambda _future: self._forget(job_id))
        return self.storage.get_job(job_id)

    def _forget(self, job_id: str) -> None:
        with self._lock:
            self._active.discard(job_id)
            self._styles.pop(job_id, None)

    def _export(self, job_id: str) -> None:
        try:
            job = self.storage.get_job(job_id)
            cues = self.storage.get_cues(job_id)
            if not job or not cues:
                raise RuntimeError("Không có phụ đề để xuất video.")
            ffmpeg = self._find_ffmpeg()
            style = self._styles.get(job_id)
            self.storage.update_job(
                job_id,
                export_status="RUNNING",
                export_progress=2,
            )
            final_path = self.output_dir / f"{job_id}.mp4"
            with tempfile.TemporaryDirectory(prefix="vietsub-export-") as temp_name:
                temp_dir = Path(temp_name)
                subtitle_path = temp_dir / "subtitle.srt"
                subtitle_path.write_text(cues_to_srt(cues), encoding="utf-8-sig")
                source_path = self._download_video(
                    job["video_url"], temp_dir, ffmpeg, job_id
                )
                self._burn_subtitles(
                    ffmpeg,
                    source_path,
                    subtitle_path,
                    temp_dir / "subtitled.mp4",
                    cues,
                    job_id,
                    style=style,
                )
                self._publish_export(temp_dir / "subtitled.mp4", final_path)
            self.storage.update_job(
                job_id,
                export_status="COMPLETED",
                export_progress=100,
                export_path=str(final_path),
                export_error=None,
            )
        except Exception as exc:
            self.storage.update_job(
                job_id,
                export_status="FAILED",
                export_error=str(exc),
            )

    @staticmethod
    def _publish_export(source_path: Path, final_path: Path) -> None:
        """Publish an export safely even when temp and data use different drives."""
        # TemporaryDirectory may be on a different drive than DATA_DIR on
        # Windows. os.replace is atomic but cannot cross volumes, so stage the
        # completed file on the destination drive first.
        staged_path = final_path.with_suffix(".tmp")
        shutil.copy2(source_path, staged_path)
        os.replace(staged_path, final_path)

    def _download_video(
        self,
        video_url: str,
        temp_dir: Path,
        ffmpeg: str,
        job_id: str,
    ) -> Path:
        source = parse_video_source(video_url)
        if source.platform == "douyin" and source.source_id.isdigit():
            return self._download_douyin_video(source.source_id, temp_dir, ffmpeg, job_id)

        try:
            from yt_dlp import YoutubeDL
        except ImportError as exc:
            raise RuntimeError("Thiếu yt-dlp để tải video nguồn.") from exc

        def hook(event: dict) -> None:
            if event.get("status") != "downloading":
                return
            downloaded = float(event.get("downloaded_bytes") or 0)
            total = float(
                event.get("total_bytes") or event.get("total_bytes_estimate") or 0
            )
            if total > 0:
                self.storage.update_job(
                    job_id,
                    export_progress=2 + (downloaded / total) * 43,
                )

        options = {
            "format": "bv*[height<=720]+ba/b[height<=720]/best[height<=720]",
            "outtmpl": str(temp_dir / "source.%(ext)s"),
            "merge_output_format": "mp4",
            "ffmpeg_location": ffmpeg,
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "js_runtimes": {
                "node": ({"path": shutil.which("node")} if shutil.which("node") else {}),
            },
            "socket_timeout": int(os.getenv("SOURCE_TIMEOUT_SECONDS", "30")),
            "retries": int(os.getenv("PIPELINE_MAX_RETRIES", "3")),
            "fragment_retries": int(os.getenv("PIPELINE_MAX_RETRIES", "3")),
            "progress_hooks": [hook],
        }
        cookie_file = (
            os.getenv("VIDEO_COOKIES_FILE", "").strip()
            or os.getenv("YOUTUBE_COOKIES_FILE", "").strip()
        )
        if cookie_file:
            options["cookiefile"] = cookie_file
        with YoutubeDL(options) as downloader:
            downloader.extract_info(video_url, download=True)
        candidates = sorted(
            path
            for path in temp_dir.glob("source.*")
            if path.is_file() and path.suffix.lower() not in {".part", ".ytdl"}
        )
        if not candidates:
            raise RuntimeError("Không tải được video nguồn để gắn phụ đề.")
        self.storage.update_job(job_id, export_progress=46)
        return candidates[0]

    def _download_douyin_video(
        self,
        aweme_id: str,
        temp_dir: Path,
        ffmpeg: str,
        job_id: str,
    ) -> Path:
        from app.douyin import DouyinBrowserError, resolve_douyin_audio

        retries = max(1, int(os.getenv("DOUYIN_BROWSER_RETRIES", "2")))
        failures: list[str] = []
        for attempt in range(1, retries + 1):
            try:
                streams = resolve_douyin_audio(
                    aweme_id,
                    temp_dir,
                    download_video=True,
                    progress_callback=lambda value: self.storage.update_job(
                        job_id, export_progress=2 + value * 40
                    ),
                )
                if not streams.video_path or not streams.video_path.exists():
                    raise DouyinBrowserError("Không lấy được luồng hình Douyin.")
                merged_path = temp_dir / "source.mp4"
                command = [
                    ffmpeg,
                    "-y",
                    "-loglevel",
                    "error",
                    "-i",
                    streams.video_path.name,
                    "-i",
                    streams.path.name,
                    "-c",
                    "copy",
                    "-movflags",
                    "+faststart",
                    merged_path.name,
                ]
                result = subprocess.run(
                    command,
                    cwd=temp_dir,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                )
                if result.returncode != 0 or not merged_path.exists():
                    detail = "\n".join(result.stderr.splitlines()[-6:])
                    raise RuntimeError(
                        f"Không thể ghép luồng hình và tiếng Douyin. {detail}"
                    )
                self.storage.update_job(job_id, export_progress=46)
                return merged_path
            except (DouyinBrowserError, RuntimeError) as exc:
                failures.append(str(exc))

        raise RuntimeError(
            "Không tải được video Douyin để tạo bản xem. "
            + " | ".join(failures[-2:])
        )

    @staticmethod
    def _build_force_style(style: dict[str, Any] | None = None) -> str:
        if not style:
            return (
                "subtitles=subtitle.srt:force_style="
                "'FontName=Arial,FontSize=19,PrimaryColour=&H00FFFFFF,"
                "OutlineColour=&H00000000,BorderStyle=1,Outline=2,Shadow=1,MarginV=32,Alignment=2'"
            )
        raw_preset = str(style.get("preset", "classic-cinema")).lower().replace("-", "_")
        font_size = int(style.get("fontSize") or style.get("font_size") or 19)
        ass_font_size = max(14, min(36, int(font_size * 0.9) if font_size > 24 else font_size))
        font_name = str(style.get("fontFamily") or style.get("font_name") or "Arial")

        hex_color = str(style.get("primaryColor") or style.get("color") or "#FFFFFF").lstrip("#")
        if len(hex_color) == 6:
            r, g, b = hex_color[0:2], hex_color[2:4], hex_color[4:6]
            ass_color = f"&H00{b}{g}{r}".upper()
        else:
            ass_color = "&H00FFFFFF"

        margin_v = 32
        pos = str(style.get("position", "bottom")).lower()
        if pos == "top":
            alignment = 8
        elif pos in ("middle", "center"):
            alignment = 5
        elif pos in ("shorts", "vertical_shorts"):
            alignment = 2
            margin_v = 64
        else:
            alignment = 2

        if raw_preset in ("classic_cinema", "cinema"):
            return (
                f"subtitles=subtitle.srt:force_style="
                f"'FontName={font_name},FontSize={ass_font_size},PrimaryColour=&H0000FFFF,"
                f"OutlineColour=&H00000000,BorderStyle=1,Outline=2,Shadow=2,MarginV={margin_v},Alignment={alignment}'"
            )
        elif raw_preset in ("youtube", "youtube_style"):
            return (
                f"subtitles=subtitle.srt:force_style="
                f"'FontName=Roboto,FontSize={ass_font_size},PrimaryColour=&H00FFFFFF,"
                f"OutlineColour=&H00000000,BorderStyle=3,BackColour=&H80000000,MarginV={margin_v},Alignment={alignment}'"
            )
        elif raw_preset in ("creator_bold", "bold"):
            return (
                f"subtitles=subtitle.srt:force_style="
                f"'FontName={font_name},FontSize={ass_font_size + 2},Bold=1,PrimaryColour={ass_color},"
                f"OutlineColour=&H00000000,BorderStyle=1,Outline=3,Shadow=2,MarginV={margin_v},Alignment={alignment}'"
            )
        elif raw_preset in ("shorts", "vertical_shorts"):
            return (
                f"subtitles=subtitle.srt:force_style="
                f"'FontName={font_name},FontSize={ass_font_size + 4},Bold=1,PrimaryColour=&H00FFFFFF,"
                f"OutlineColour=&H00000000,BorderStyle=1,Outline=3,Shadow=2,MarginV={margin_v},Alignment={alignment}'"
            )
        elif raw_preset in ("clean_minimal", "minimal"):
            return (
                f"subtitles=subtitle.srt:force_style="
                f"'FontName={font_name},FontSize={ass_font_size},PrimaryColour=&H00FFFFFF,"
                f"OutlineColour=&H00000000,BorderStyle=1,Outline=1,Shadow=0,MarginV={margin_v},Alignment={alignment}'"
            )
        else:
            return (
                f"subtitles=subtitle.srt:force_style="
                f"'FontName={font_name},FontSize={ass_font_size},PrimaryColour={ass_color},"
                f"OutlineColour=&H00000000,BorderStyle=1,Outline=2,Shadow=1,MarginV={margin_v},Alignment={alignment}'"
            )

    def _burn_subtitles(
        self,
        ffmpeg: str,
        source_path: Path,
        subtitle_path: Path,
        output_path: Path,
        cues: list[dict[str, Any]],
        job_id: str,
        style: dict[str, Any] | None = None,
    ) -> None:
        duration = max(
            1.0,
            max(float(cue["start"]) + float(cue["duration"]) for cue in cues),
        )
        command = [
            ffmpeg,
            "-y",
            "-loglevel",
            "error",
            "-i",
            source_path.name,
            "-vf",
            self._build_force_style(style),
            "-c:v",
            "libx264",
            "-preset",
            os.getenv("FFMPEG_PRESET", "veryfast"),
            "-crf",
            os.getenv("FFMPEG_CRF", "21"),
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            "-progress",
            "pipe:1",
            "-nostats",
            output_path.name,
        ]
        process = subprocess.Popen(
            command,
            cwd=source_path.parent,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert process.stdout is not None
        for line in process.stdout:
            key, _, value = line.strip().partition("=")
            if key in {"out_time_ms", "out_time_us"}:
                try:
                    seconds = float(value) / 1_000_000
                except ValueError:
                    continue
                progress = 46 + min(1.0, seconds / duration) * 53
                self.storage.update_job(job_id, export_progress=progress)
        _, stderr = process.communicate()
        if process.returncode != 0 or not output_path.exists():
            tail = "\n".join(stderr.splitlines()[-8:])
            raise RuntimeError(f"FFmpeg không thể gắn phụ đề vào video. {tail}")

    @staticmethod
    def _find_ffmpeg() -> str:
        configured = os.getenv("FFMPEG_PATH")
        if configured and Path(configured).exists():
            return configured
        system = shutil.which("ffmpeg")
        if system:
            return system
        try:
            import imageio_ffmpeg

            return imageio_ffmpeg.get_ffmpeg_exe()
        except Exception as exc:
            raise RuntimeError(
                "Chưa có FFmpeg. Hãy cài requirements.txt hoặc đặt FFMPEG_PATH."
            ) from exc


class VideoPreviewer:
    """Creates a local, streamable source copy for the in-app HTML5 player.

    Unlike an export this never re-encodes or burns subtitles. The browser draws
    the translated cues as an overlay, so a completed translation becomes
    watchable as soon as the source streams have been downloaded and muxed.
    """

    def __init__(self, storage: JobStorage) -> None:
        self.storage = storage
        self.output_dir = DATA_DIR / "previews"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.executor = ThreadPoolExecutor(
            max_workers=max(1, int(os.getenv("PREVIEW_CONCURRENCY", "1"))),
            thread_name_prefix="vietsub-preview",
        )
        self._lock = threading.Lock()
        self._active: set[str] = set()

    def start(self, job_id: str) -> dict[str, Any]:
        job = self.storage.get_job(job_id)
        if not job:
            raise KeyError(job_id)
        if job["status"] not in {"RUNNING", "COMPLETED"}:
            raise ValueError("Bản xem nhanh sẽ sẵn sàng khi phiên bắt đầu dịch nội dung.")
        if job["source_platform"] != "douyin":
            raise ValueError("Bản xem nhanh cục bộ hiện được tối ưu cho Douyin.")
        existing = Path(job["preview_path"]) if job.get("preview_path") else None
        if job["preview_status"] == "COMPLETED" and existing and existing.exists():
            return job
        with self._lock:
            if job_id in self._active:
                return job
            self._active.add(job_id)
        self.storage.update_job(
            job_id,
            preview_status="QUEUED",
            preview_progress=0,
            preview_error=None,
        )
        future = self.executor.submit(self._build, job_id)
        future.add_done_callback(lambda _future: self._forget(job_id))
        return self.storage.get_job(job_id)

    def _forget(self, job_id: str) -> None:
        with self._lock:
            self._active.discard(job_id)

    def _build(self, job_id: str) -> None:
        try:
            job = self.storage.get_job(job_id)
            if not job:
                raise KeyError(job_id)
            source = parse_video_source(job["video_url"])
            if source.platform != "douyin" or not source.source_id.isdigit():
                raise RuntimeError("Không xác định được video Douyin cho bản xem nhanh.")
            self.storage.update_job(job_id, preview_status="RUNNING", preview_progress=2)
            final_path = self.output_dir / f"{job_id}.mp4"
            with tempfile.TemporaryDirectory(prefix="vietsub-preview-") as temp_name:
                temp_dir = Path(temp_name)
                preview_source = self._download_douyin_streams(source.source_id, temp_dir, job_id)
                VideoExporter._publish_export(preview_source, final_path)
            self.storage.update_job(
                job_id,
                preview_status="COMPLETED",
                preview_progress=100,
                preview_path=str(final_path),
                preview_error=None,
            )
        except Exception as exc:
            self.storage.update_job(
                job_id,
                preview_status="FAILED",
                preview_error=str(exc),
            )

    def _download_douyin_streams(self, aweme_id: str, temp_dir: Path, job_id: str) -> Path:
        from app.douyin import DouyinBrowserError, resolve_douyin_audio

        ffmpeg = VideoExporter._find_ffmpeg()
        retries = max(1, int(os.getenv("DOUYIN_BROWSER_RETRIES", "2")))
        failures: list[str] = []
        for _attempt in range(1, retries + 1):
            try:
                streams = resolve_douyin_audio(
                    aweme_id,
                    temp_dir,
                    download_video=True,
                    progress_callback=lambda value: self.storage.update_job(
                        job_id, preview_progress=2 + value * 92
                    ),
                )
                if not streams.video_path or not streams.video_path.exists():
                    raise DouyinBrowserError("Không lấy được luồng hình Douyin.")
                merged_path = temp_dir / "preview.mp4"
                result = subprocess.run(
                    [
                        ffmpeg, "-y", "-loglevel", "error",
                        "-i", streams.video_path.name,
                        "-i", streams.path.name,
                        "-c", "copy", "-movflags", "+faststart", merged_path.name,
                    ],
                    cwd=temp_dir,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                )
                if result.returncode != 0 or not merged_path.exists():
                    detail = "\n".join(result.stderr.splitlines()[-6:])
                    raise RuntimeError(f"Không thể ghép luồng hình và tiếng Douyin. {detail}")
                self.storage.update_job(job_id, preview_progress=98)
                return merged_path
            except (DouyinBrowserError, RuntimeError) as exc:
                failures.append(str(exc))
        raise RuntimeError(
            "Không thể tạo bản xem nhanh Douyin. " + " | ".join(failures[-2:])
        )


_build_force_style = VideoExporter._build_force_style

