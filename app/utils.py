import hashlib
import ipaddress
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse


VIDEO_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{11}$")
YOUTUBE_HOSTS = {"youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}
DOUYIN_ID_PATTERN = re.compile(r"^\d{10,25}$")


@dataclass(frozen=True)
class VideoSource:
    url: str
    source_id: str
    platform: str
    youtube_video_id: str | None = None


def parse_video_source(value: str) -> VideoSource:
    """Validate and identify a public video page accepted by the media pipeline."""
    raw_value = str(value or "").strip()
    if VIDEO_ID_PATTERN.fullmatch(raw_value):
        return VideoSource(
            url=f"https://www.youtube.com/watch?v={raw_value}",
            source_id=raw_value,
            platform="youtube",
            youtube_video_id=raw_value,
        )

    parsed = urlparse(raw_value)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Liên kết video phải là URL HTTP hoặc HTTPS hợp lệ.")
    if parsed.username or parsed.password:
        raise ValueError("Liên kết video không được chứa thông tin đăng nhập trong URL.")

    host = parsed.hostname.lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    if host in {"localhost", "localhost.localdomain"} or host.endswith((".local", ".internal")):
        raise ValueError("Không cho phép liên kết tới máy cục bộ hoặc mạng nội bộ.")
    try:
        if ipaddress.ip_address(host).is_private or ipaddress.ip_address(host).is_loopback:
            raise ValueError("Không cho phép liên kết tới địa chỉ mạng nội bộ.")
    except ValueError as exc:
        if "Không cho phép" in str(exc):
            raise

    youtube_id = _youtube_id_from_url(raw_value)
    if youtube_id:
        return VideoSource(raw_value, youtube_id, "youtube", youtube_id)

    douyin_id = _douyin_id_from_url(raw_value)
    if douyin_id:
        return VideoSource(
            f"https://www.douyin.com/video/{douyin_id}",
            douyin_id,
            "douyin",
        )

    platform = _platform_from_host(host)
    digest = hashlib.sha256(raw_value.split("#", 1)[0].encode("utf-8")).hexdigest()[:18]
    return VideoSource(raw_value, f"{platform}-{digest}", platform)


def _platform_from_host(host: str) -> str:
    mappings = (
        (("tiktok.com",), "tiktok"),
        (("douyin.com", "iesdouyin.com"), "douyin"),
        (("facebook.com", "fb.watch"), "facebook"),
        (("instagram.com",), "instagram"),
        (("vimeo.com",), "vimeo"),
        (("bilibili.com", "b23.tv"), "bilibili"),
        (("x.com", "twitter.com"), "x"),
        (("dailymotion.com", "dai.ly"), "dailymotion"),
    )
    for domains, platform in mappings:
        if any(host == domain or host.endswith(f".{domain}") for domain in domains):
            return platform
    labels = [label for label in host.split(".") if label and label not in {"www", "com", "net", "org"}]
    return re.sub(r"[^a-z0-9]+", "-", labels[-1] if labels else "video")[:32] or "video"


def _youtube_id_from_url(value: str) -> str | None:
    parsed = urlparse(value)
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host not in YOUTUBE_HOSTS:
        return None

    candidate = ""
    if host == "youtu.be":
        candidate = parsed.path.strip("/").split("/")[0]
    elif parsed.path == "/watch":
        candidate = parse_qs(parsed.query).get("v", [""])[0]
    else:
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) >= 2 and parts[0] in {"embed", "shorts", "live"}:
            candidate = parts[1]
    candidate = candidate.split("?")[0].split("&")[0]
    return candidate if VIDEO_ID_PATTERN.fullmatch(candidate) else None


def _douyin_id_from_url(value: str) -> str | None:
    parsed = urlparse(value)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    is_douyin = any(
        host == domain or host.endswith(f".{domain}")
        for domain in ("douyin.com", "iesdouyin.com")
    )
    if not is_douyin:
        return None

    query = parse_qs(parsed.query)
    for key in ("modal_id", "aweme_id", "item_id", "item_ids"):
        candidate = query.get(key, [""])[0].strip()
        if DOUYIN_ID_PATTERN.fullmatch(candidate):
            return candidate

    parts = [part for part in parsed.path.split("/") if part]
    for index, part in enumerate(parts[:-1]):
        if part in {"video", "note"} and DOUYIN_ID_PATTERN.fullmatch(parts[index + 1]):
            return parts[index + 1]
    return None


def extract_youtube_video_id(value: str) -> str:
    """Return an 11-character YouTube video ID from common URL formats."""
    source = parse_video_source(value)
    if not source.youtube_video_id:
        raise ValueError("URL hoặc mã video YouTube không hợp lệ.")
    return source.youtube_video_id


def seconds_to_vtt_timestamp(seconds: float) -> str:
    total_milliseconds = max(0, round(seconds * 1000))
    hours, remainder = divmod(total_milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    secs, milliseconds = divmod(remainder, 1000)
    return f"{hours:02}:{minutes:02}:{secs:02}.{milliseconds:03}"
