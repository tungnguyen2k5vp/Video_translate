# VietSub Flow

## V7 notes

- Auto ASR selects CUDA only when the required runtime is available; otherwise it safely uses CPU int8.
- All translation profiles use utterances. Context is bounded by `TRANSLATION_CONTEXT_MAX_CHARS` (default 1200, ceiling 2400); only contextual providers receive the context prompt. Existing cue timestamps are preserved.
- Unit cache keys include languages, provider/model, glossary, profile, strategy version, and context hash. Manual subtitle edits are locked.
- Optional OpenAI-compatible contextual provider uses `CONTEXTUAL_LLM_BASE_URL`, `CONTEXTUAL_LLM_MODEL`, and optional `CONTEXTUAL_LLM_API_KEY`.
- Run `python -m pytest -q`, `node --check app/static/app.js` and `python scripts/check_v7_browser.py` for regression checks. Browser checks require Playwright and Edge, use temporary data and make no external provider calls.
- Run `python scripts/benchmark_v7.py --output benchmarks/v7/translation-after.json` for the deterministic mock workload, or `python scripts/benchmark_pipeline.py --label v7-after`; add `--audio <file> --audio-seconds 15` for a bounded local ASR measurement.
- See [V7 report](V7_BIG_UPDATE_REPORT.md) and [reference research](docs/V7_REFERENCE_RESEARCH.md) for measured results and remaining limitations.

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
- Giao diện Light-first và Dark theme, responsive; tùy chỉnh font/nền không kích hoạt dịch hoặc render lại.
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
- `POST /api/v1/jobs/{id}/pause`: tạm dừng và giữ checkpoint.
- `POST /api/v1/jobs/{id}/cancel`: hủy.
- `GET /api/v1/jobs/{id}/subtitles.srt|vtt`: tải phụ đề.
- `POST /api/v1/jobs/{id}/export`: bắt đầu xuất MP4.
- `GET /api/v1/jobs/{id}/video.mp4`: tải MP4 đã gắn phụ đề.
- `POST /api/v1/subtitles`: endpoint đồng bộ cũ, được giữ để tương thích.

Tài liệu tương tác: `http://127.0.0.1:8000/api/docs`.

## Kiểm thử

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node --check app\static\app.js
```

## Nâng cấp kiến trúc V2

- Migration SQLite tập trung tại `app/migrations.py`, dùng `PRAGMA user_version`; trước migration tạo bản sao bằng SQLite Backup API trong `data/backups/` và chạy integrity check. Migration chỉ thêm cột/bảng, không đổi ID hoặc xóa dữ liệu cũ.
- `app/asr.py` cung cấp backend mặc định Faster-Whisper và backend WhisperX chính xác cao (optional). Model được lazy-load; app vẫn khởi động nếu thiếu WhisperX, pyannote hoặc audio-separator.
- Subtitle Engine V2 chuẩn hóa xuống dòng CJK/Latin và lưu QA `TOO_FAST`, `TOO_LONG`, `OVERLAP`, `EMPTY_TRANSLATION`, `TIMING_SUSPICIOUS` theo từng cue mà không tự ý sửa timestamp.
- Translation Memory và Glossary dùng khóa gồm provider/model, cặp ngôn ngữ, nội dung chuẩn hóa và hash glossary. Thuật ngữ có thể được giữ nguyên hoặc ép bản dịch mong muốn.
- Realtime WebSocket protocol v2 dùng rolling audio buffer, VAD, sliding context, thứ tự sự kiện, chống chunk trùng/cũ, loại phần câu lặp và giữ phiên trong thời gian ngắn để tự reconnect.
- Speaker metadata, tên hiển thị và voice mapping được lưu trong SQLite. Diarization chỉ bật khi WhisperX, token Hugging Face và model agreement đã sẵn sàng.
- Dubbing có Edge TTS, cache theo giọng/text/tốc độ, time-fit, chống đè segment, limiter; chế độ AI tách nền dùng `audio-separator` là optional và cache theo hash audio/model.
- `/api/v1/capabilities` phản ánh tính năng thực sự dùng được mà không tải model lớn; UI tự khóa lựa chọn optional chưa cài.

Các API bổ sung:

- `GET /api/v1/capabilities`, `GET /api/v1/providers`, `GET /api/v1/voices`.
- `GET|PUT /api/v1/jobs/{job_id}/speakers...` và gán speaker cho cue.
- `GET /api/v1/jobs/{job_id}/qa`.
- `GET /api/v1/glossary`, `POST /api/v1/glossary/terms`, `DELETE /api/v1/glossary/terms/{term_id}`.

### Tính năng optional

WhisperX/diarization:

```powershell
python -m pip install whisperx
$env:ASR_BACKEND="whisperx_precision"
$env:ENABLE_DIARIZATION="true"
$env:HF_TOKEN="token-do-ban-cung-cap"
.\start.ps1
```

Bạn phải tự chấp nhận điều khoản model pyannote trên Hugging Face. Token không được ghi vào source hoặc log.

AI vocal/background separation:

```powershell
python -m pip install audio-separator
$env:ENABLE_AI_STEM_SEPARATION="true"
.\start.ps1
```

Model tách stem chỉ được tải khi người dùng chủ động chọn chế độ AI. Máy CPU yếu nên tiếp tục dùng `Lightweight vocal reduction`.

### Cấu hình V2

Xem toàn bộ giá trị an toàn trong `.env.example`. Các nhóm chính là `ASR_BACKEND`, `WHISPER_DEVICE`, `WHISPER_COMPUTE_TYPE`, `ENABLE_WORD_ALIGNMENT`, `ENABLE_DIARIZATION`, `REALTIME_*`, `SUBTITLE_*`, `ENABLE_AI_STEM_SEPARATION`, `STEM_MODEL` và `STEM_DEVICE`.

Chi tiết migration, kiểm thử, giới hạn và khả năng tương thích nằm trong `UPGRADE_REPORT.md`.

### V7.1

Edge TTS được pin ở 7.3.1. CUDA trên Windows có thể cài riêng bằng
`.\.venv\Scripts\python.exe -m pip install -r requirements-cuda.txt`;
app chỉ thêm thư viện trong venv vào DLL search path/PATH của process.
Không cần đổi driver hoặc CUDA toàn máy trên cấu hình đã kiểm chứng.

ASR/translation overlap đã triển khai nhưng mặc định tắt vì mẫu ngắn làm tăng
request và thời gian chạy. Bật bằng `$env:ENABLE_ASR_TRANSLATION_OVERLAP='true'`
trước `start.ps1`. Queue mặc định 3 unit, có backpressure và pause/resume.
Realtime giữ rolling utterance, phát partial thật và chỉ dịch final; giới hạn
commit FAST/BALANCED/ACCURATE là 5/8/12 giây, cộng tối đa một chunk 10 giây.

Health phân biệt `not_checked`, `not_configured`, `available`, `degraded`,
`unavailable`. Trạng thái provider là quan sát trong process hiện tại;
health endpoint không tự gọi mạng hoặc xác minh credentials có tính phí.
Google 429 giữ checkpoint và áp dụng cooldown, không đảm bảo endpoint công
khai sẽ hết giới hạn. Có thể cấu hình Lara/iFlytek hoặc adapter contextual
OpenAI-compatible trong `.env.example` bằng tài khoản của bạn; app không bật billing.

Kết quả đo và cách chạy lại nằm trong `V7_1_BLOCKER_RESOLUTION_REPORT.md`.
