# VietSub Flow

Ứng dụng web cục bộ để dịch video tiếng Anh hoặc tiếng Trung từ YouTube, TikTok, Douyin, Facebook và các nguồn được yt-dlp hỗ trợ; xem phụ đề đồng bộ và xuất MP4 có phụ đề.

## Tính năng

- Pipeline nền gồm `VALIDATING_SOURCE`, `FETCHING_TRANSCRIPT`, `TRANSCRIBING`, `TRANSLATING`, `POST_PROCESSING` và `COMPLETED`.
- YouTube ưu tiên caption có sẵn; TikTok, Facebook và nguồn khác tự tải audio bitrate thấp rồi dùng Faster-Whisper. Với Douyin, pipeline chuẩn hóa cả link `jingxuan?modal_id=...`/link chia sẻ và dùng Chrome hoặc Edge để lấy trực tiếp luồng DASH audio đã ký. Khi dịch xong, VietSub Flow tự tạo MP4 cục bộ để phát trong ứng dụng vì Douyin chặn nhúng player trực tiếp.
- Nhận diện nền tảng, tiêu đề và ID media; cache tách biệt theo URL và nền tảng.
- Tiến trình real-time bằng Server-Sent Events, có polling dự phòng và ETA.
- SQLite WAL lưu job, cue, cache transcript và cache bản dịch; reload hoặc khởi động lại server không làm mất dữ liệu.
- Job bị ngắt khi server restart được chuyển sang `PAUSED` và có thể tiếp tục.
- Dịch theo batch có concurrency giới hạn, exponential backoff, timeout và chỉ chạy lại đoạn còn thiếu.
- Bộ máy dịch: Lara, YouTube Auto-translate, Google Translate và iFlytek.
- Tải phụ đề SRT/VTT; chỉ tải và render video khi người dùng yêu cầu xuất MP4.
- Giao diện tối, xanh neon, responsive; tùy chỉnh font/nền không kích hoạt dịch hoặc render lại.
- Chế độ **Dịch trực tiếp** cho video HTML5 do tool phát: capture audio, VAD, Faster-Whisper, WebSocket, phụ đề Việt và TTS Việt tùy chọn. YouTube iframe không cho website đọc audio do chính sách cross-origin; với YouTube tool vẫn ưu tiên caption/luồng offline hiện có.

## Cài đặt

Yêu cầu Python 3.11+ và Node.js 22+.

```powershell
cd D:\ReactJS\tool-translation
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
.\start.ps1
```

Mở `http://127.0.0.1:8000`.

## Lara Translate

OAuth của Lara MCP dùng cho Codex không được sao chép sang website. Để website dùng Lara SDK, đặt access key ở biến môi trường trước khi chạy:

```powershell
$env:LARA_ACCESS_KEY_ID="your-access-key-id"
$env:LARA_ACCESS_KEY_SECRET="your-access-key-secret"
$env:LARA_NO_TRACE="true"
.\start.ps1
```

Khi đủ hai biến, chế độ `Tự động` ưu tiên Lara với batch có ngữ cảnh và style `fluid`. Nếu chưa cấu hình, pipeline giữ fallback YouTube, iFlytek hoặc Google.

## Cấu hình hiệu năng

```powershell
$env:JOB_CONCURRENCY="2"
$env:TRANSLATION_CONCURRENCY="3"
$env:TRANSLATION_BATCH_SIZE="24"
$env:TRANSLATION_TIMEOUT_SECONDS="60"
$env:PIPELINE_MAX_RETRIES="3"
$env:RETRY_BASE_SECONDS="0.8"
$env:WHISPER_MODEL="base"
$env:WHISPER_BATCH_SIZE="4"
$env:WHISPER_BEAM_SIZE="1"
$env:WHISPER_WORKERS="1"
$env:WHISPER_CPU_THREADS="0"
$env:MAX_VIDEO_MINUTES="180"
$env:SOURCE_DOWNLOAD_RETRIES="2"
$env:AUDIO_FRAGMENT_CONCURRENCY="4"
$env:GOOGLE_BATCH_CHAR_LIMIT="3500"
$env:EXPORT_CONCURRENCY="1"
$env:FFMPEG_PRESET="veryfast"
$env:FFMPEG_CRF="21"
$env:REALTIME_CONTEXT_SEGMENTS="8"
$env:REALTIME_VAD_THRESHOLD="0.015"
$env:REALTIME_ASR_TIMEOUT_SECONDS="25"
```

Giảm concurrency nếu nhà cung cấp trả rate limit. Tăng `WHISPER_WORKERS` thận trọng vì mỗi worker dùng thêm RAM/VRAM.

Với video riêng tư hoặc yêu cầu đăng nhập, có thể tự xuất cookies theo định dạng Netscape rồi đặt `VIDEO_COOKIES_FILE` tới tệp đó (`YOUTUBE_COOKIES_FILE` vẫn được giữ để tương thích). Tool không tự đọc cookies trình duyệt.

## Nguồn video

Đã nhận diện trực tiếp: YouTube, TikTok, Douyin, Facebook, Instagram, Vimeo, Bilibili, X/Twitter và Dailymotion. Các website khác sẽ được thử bằng extractor của yt-dlp. Fallback Douyin cần Chrome/Edge cài trên máy (hoặc đặt `DOUYIN_BROWSER_PATH`). Hỗ trợ thực tế có thể thay đổi khi website đổi cơ chế phát video; link riêng tư, giới hạn vùng hoặc yêu cầu đăng nhập có thể cần cookies hợp lệ.

## Dữ liệu và cache

- Database: `data/vietsub-flow.sqlite3`
- Video xuất: `data/exports/<job-id>.mp4`
- Model Whisper: `.models/`
- Audio và video trung gian nằm trong thư mục tạm và được xóa sau khi bước xử lý kết thúc.

Cache transcript dùng nền tảng, URL, ngôn ngữ nguồn và phiên bản pipeline. Cache bản dịch dùng hash nội dung, ngôn ngữ nguồn/đích, provider và model.

## API chính

- `POST /api/v1/jobs`: tạo hoặc tái sử dụng một job.
- `GET /api/v1/jobs`: lịch sử.
- `GET /api/v1/jobs/{id}`: trạng thái.
- `GET /api/v1/jobs/{id}/events`: SSE real-time.
- `POST /api/v1/jobs/{id}/resume`: tiếp tục/thử lại.
- `POST /api/v1/jobs/{id}/cancel`: hủy.
- `GET /api/v1/jobs/{id}/subtitles.srt|vtt`: tải phụ đề.
- `POST /api/v1/jobs/{id}/export`: bắt đầu xuất MP4.
- `GET /api/v1/jobs/{id}/video.mp4`: tải MP4 đã gắn phụ đề.
- `POST /api/v1/subtitles`: endpoint đồng bộ cũ, được giữ để tương thích.

Tài liệu tương tác: `http://127.0.0.1:8000/api/docs`.

## Kiểm thử

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node --check app\static\app.js
```
