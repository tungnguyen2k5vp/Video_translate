import os
import shutil
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse


class DouyinBrowserError(RuntimeError):
    pass


@dataclass(frozen=True)
class DouyinAudio:
    path: Path
    title: str | None = None
    video_path: Path | None = None


_CHROMIUM_LOCATIONS = (
    Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
)


def resolve_douyin_audio(
    aweme_id: str,
    temporary_dir: Path,
    *,
    progress_callback: Callable[[float], None] | None = None,
    cancel_event: threading.Event | None = None,
    download_video: bool = False,
) -> DouyinAudio:
    """Resolve signed Douyin DASH streams with a real local browser."""
    if not aweme_id.isdigit():
        raise DouyinBrowserError("Không xác định được mã video Douyin.")

    try:
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise DouyinBrowserError(
            "Thiếu Playwright cho chế độ dự phòng Douyin. Hãy cài lại requirements.txt."
        ) from exc

    executable = _find_chromium()
    if not executable:
        raise DouyinBrowserError(
            "Không tìm thấy Chrome hoặc Edge để lấy luồng audio Douyin đã ký."
        )

    page_url = f"https://www.douyin.com/video/{aweme_id}"
    timeout_seconds = max(15, int(os.getenv("DOUYIN_BROWSER_TIMEOUT_SECONDS", "25")))
    max_bytes = max(1, int(os.getenv("DOUYIN_MAX_AUDIO_MB", "500"))) * 1024 * 1024
    max_video_bytes = (
        max(1, int(os.getenv("DOUYIN_MAX_VIDEO_MB", "1000"))) * 1024 * 1024
    )
    user_agent = os.getenv(
        "DOUYIN_USER_AGENT",
        (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/139.0.0.0 Safari/537.36"
        ),
    )
    candidates: list[tuple[int, str]] = []
    video_candidates: list[str] = []

    def raise_if_cancelled() -> None:
        if cancel_event and cancel_event.is_set():
            raise DouyinBrowserError("Phiên dịch đã được hủy.")

    def report(value: float) -> None:
        if progress_callback:
            progress_callback(max(0.0, min(1.0, value)))

    def remember_response(response) -> None:
        try:
            if response.status not in {200, 206}:
                return
            url = response.url
            lowered = url.lower()
            host = (urlparse(url).hostname or "").lower()
            content_type = response.headers.get("content-type", "").lower()
            if not host.endswith((".douyinvod.com", ".zjcdn.com")):
                return
            if "media-audio-" in lowered or content_type.startswith("audio/"):
                priority = 0
            elif "media-video-" in lowered:
                priority = 3
                if url not in video_candidates:
                    video_candidates.append(url)
            elif content_type.startswith("video/"):
                priority = 1
            else:
                return
            if all(existing_url != url for _, existing_url in candidates):
                candidates.append((priority, url))
        except Exception:
            return

    report(0.02)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=os.getenv("DOUYIN_BROWSER_HEADLESS", "true").lower()
            not in {"0", "false", "no"},
            executable_path=str(executable),
            args=[
                "--disable-blink-features=AutomationControlled",
                "--autoplay-policy=no-user-gesture-required",
            ],
        )
        try:
            context = browser.new_context(locale="zh-CN", user_agent=user_agent)
            page = context.new_page()
            page.on("response", remember_response)
            try:
                page.goto(
                    page_url,
                    wait_until="domcontentloaded",
                    timeout=timeout_seconds * 1000,
                )
            except PlaywrightTimeoutError:
                pass

            report(0.25)
            deadline_ms = timeout_seconds * 1000
            elapsed_ms = 0
            while elapsed_ms < deadline_ms:
                raise_if_cancelled()
                has_audio = any(priority == 0 for priority, _ in candidates)
                if has_audio and (not download_video or video_candidates):
                    break
                page.wait_for_timeout(250)
                elapsed_ms += 250
                report(0.25 + 0.35 * min(1.0, elapsed_ms / deadline_ms))

            audio_candidates = [
                url for priority, url in candidates if priority == 0
            ]
            if not audio_candidates:
                raise DouyinBrowserError(
                    "Douyin không phát ra luồng audio của video chính. Video có thể riêng tư, giới hạn vùng hoặc cần xác minh."
                )

            media_url = audio_candidates[0]
            raise_if_cancelled()
            report(0.65)
            response = context.request.get(
                media_url,
                headers={"Referer": page_url, "Origin": "https://www.douyin.com"},
                timeout=max(60, timeout_seconds) * 1000,
                fail_on_status_code=False,
            )
            if response.status not in {200, 206}:
                raise DouyinBrowserError(
                    f"CDN Douyin từ chối luồng audio (HTTP {response.status})."
                )
            content = response.body()
            if not content:
                raise DouyinBrowserError("Luồng audio Douyin trả về dữ liệu rỗng.")
            if len(content) > max_bytes:
                raise DouyinBrowserError(
                    f"Audio Douyin vượt giới hạn {max_bytes // (1024 * 1024)} MB."
                )
            raise_if_cancelled()
            audio_path = temporary_dir / "audio.mp4"
            audio_path.write_bytes(content)
            video_path = None
            if download_video:
                if not video_candidates:
                    raise DouyinBrowserError(
                        "Douyin không phát ra luồng hình của video chính."
                    )
                report(0.8)
                video_response = context.request.get(
                    video_candidates[0],
                    headers={"Referer": page_url, "Origin": "https://www.douyin.com"},
                    timeout=max(90, timeout_seconds) * 1000,
                    fail_on_status_code=False,
                )
                if video_response.status not in {200, 206}:
                    raise DouyinBrowserError(
                        f"CDN Douyin từ chối luồng hình (HTTP {video_response.status})."
                    )
                video_content = video_response.body()
                if not video_content:
                    raise DouyinBrowserError("Luồng hình Douyin trả về dữ liệu rỗng.")
                if len(video_content) > max_video_bytes:
                    raise DouyinBrowserError(
                        f"Video Douyin vượt giới hạn {max_video_bytes // (1024 * 1024)} MB."
                    )
                video_path = temporary_dir / "video.mp4"
                video_path.write_bytes(video_content)
            title = " ".join(page.title().split()).strip() or None
            report(1.0)
            return DouyinAudio(path=audio_path, title=title, video_path=video_path)
        finally:
            browser.close()


def _find_chromium() -> Path | None:
    configured = os.getenv("DOUYIN_BROWSER_PATH", "").strip()
    if configured:
        candidate = Path(configured).expanduser()
        if candidate.is_file():
            return candidate

    for command in ("chrome", "msedge", "chromium", "chromium-browser"):
        resolved = shutil.which(command)
        if resolved:
            return Path(resolved)
    return next((path for path in _CHROMIUM_LOCATIONS if path.is_file()), None)
