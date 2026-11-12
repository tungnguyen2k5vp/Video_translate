# VietSub Flow — báo cáo Big Update V2

## Kết quả

Bản nâng cấp giữ nguyên hai luồng **Video đã có** và **Dịch trực tiếp**, giữ FastAPI/SQLite/giao diện dark-neon hiện tại, đồng thời thêm các lớp service V2 theo hướng additive. Không xóa database, lịch sử, thùng rác, cache, ID phiên hoặc artifact cũ.

Baseline trước thay đổi: **52 unittest pass**. Database thật đã được backup bằng SQLite Backup API trước migration; `PRAGMA integrity_check` của backup và database sau migration đều đạt `ok`. Schema hiện tại là version 2.

## File chính đã tạo

- `app/migrations.py`: migration versioned, transaction và backup.
- `app/asr.py`: abstraction Faster-Whisper/WhisperX.
- `app/subtitle_engine.py`: reflow và Subtitle QA.
- `app/stem_separation.py`: adapter AI stem separation optional + cache.
- `app/capabilities.py`: capability/health probe không load model.
- `tests/test_upgrade_v2.py`: regression cho migration, glossary, QA, realtime và optional dependency.
- `requirements-dev.txt`: pytest chỉ dành cho phát triển/CI.

Các file tích hợp đã cập nhật: `.env.example`, `start.ps1`, `app/storage.py`, `app/jobs.py`, `app/main.py`, `app/models.py`, `app/realtime.py`, `app/transcription.py`, `app/subtitles.py`, `app/translation.py`, `app/dubbing.py`, `app/static/index.html`, `app/static/app.js`, `app/static/styles.css`, `README.md`.

## Kiến trúc sau nâng cấp

```text
Offline: URL -> caption/audio extractor -> ASR backend -> Subtitle Engine
        -> glossary + translation memory -> QA -> SQLite -> preview/export/dubbing

Live:   audio chunks/server source -> VAD + rolling buffer -> streaming ASR adapter
        -> duplicate/stale guard -> incremental translation -> WebSocket v2 -> optional TTS

Shared: capabilities, language routing, provider adapters, speaker metadata,
        content-addressed caches, cancellation/retry and additive SQLite storage
```

## Migration và bảo toàn dữ liệu

- `PRAGMA user_version=2`; mọi thay đổi là `ADD COLUMN`/`CREATE TABLE IF NOT EXISTS` trong một transaction.
- Thêm metadata cue: `speaker_id`, `qa_status`, `qa_warnings`, `words_json`.
- Thêm `speakers`, `glossary`, `glossary_terms`, `translation_memory`, `job_events`.
- Cột preview/render cũ trước đây được thêm rải rác nay do migration quản lý.
- Backup thật được tạo tại `data/backups/vietsub-flow-pre-upgrade-20260928-105813.sqlite3`; SHA-256 `103a7026ef68655868fd3ece979dd4aae3e2d9667f0189ef9302b3b3e478ec9d`.
- Số bản ghi trước/sau được giữ nguyên: jobs 29, cues 9358, transcript_cache 18, translation_cache 6869, dubbing_jobs 7, dubbing_segments 1854, tts_cache 263.

## Tính năng mới

- Backend ASR có capability; Faster-Whisper vẫn mặc định CPU int8/base, WhisperX precision là optional.
- Word timestamp được lưu khi backend trả về; diarization tạo speaker và cho phép đổi nhãn/voice/gán lại cue.
- Realtime rolling buffer, bounded context, VAD cấu hình được, dedupe câu/chunk, client sequence, protocol v2, retry có giới hạn và reconnect cùng session trong TTL.
- Subtitle reflow CJK/Latin và QA không phá timestamp.
- Translation Memory, glossary/protected terms và cache key có glossary hash.
- Phân loại lỗi extractor thành mã hành động được như `PRIVATE_VIDEO`, `LOGIN_REQUIRED`, `REGION_BLOCKED`, `HTTP_403`, `UNSUPPORTED_URL`.
- AI stem separation optional; cache theo hash, trộn background + TTS qua FFmpeg và limiter.
- Multi-speaker voice mapping với hai giọng Việt hiện có.
- API capabilities/providers/voices/speakers/glossary/QA và UI Advanced Settings responsive.

## Optional dependency và feature flag

- `whisperx`: alignment chính xác và diarization adapter; bật `ASR_BACKEND=whisperx_precision`.
- pyannote được WhisperX dùng khi `ENABLE_DIARIZATION=true` và có `HF_TOKEN`; cần tự chấp nhận model agreement.
- `audio-separator`: AI background separation; bật `ENABLE_AI_STEM_SEPARATION=true`.
- `ENABLE_SUBTITLE_AUTO_SYNC` được giữ mặc định `false`; hiện tại QA là validate-only, chưa tự dịch chuyển timestamp khi alignment confidence thấp/không có backend.

Không dependency ML nặng nào trở thành bắt buộc và không model nào được commit. Các dependency runtime cũ vẫn ở `requirements.txt`; pytest nằm riêng trong `requirements-dev.txt`.

## License/reference audit

Thiết kế chỉ tham khảo ý tưởng, không sao chép mã nguồn. WhisperLiveKit và VideoLingo dùng Apache-2.0; WhisperX, pyannote-audio, python-audio-separator và ffsubsync có giấy phép permissive theo repository tương ứng; yt-dlp dùng Unlicense; edge-tts chủ yếu LGPLv3; pyvideotrans là GPLv3 nên chỉ tham khảo kiến trúc, không lấy mã vào project.

## Tương thích ngược

- Endpoint cũ, payload tạo job, SSE, polling fallback, SRT/VTT, preview/export, trash/restore và lịch sử được giữ.
- Signature/cache cũ tiếp tục trùng như trước khi không có glossary/speaker; metadata mới chỉ tham gia signature khi thực sự được dùng.
- Thiếu WhisperX/pyannote/audio-separator không làm startup thất bại; capability trả `available=false` và UI khóa lựa chọn.
- `zh`, `zh-CN`, `zh-TW`, `en`, `vi` tiếp tục được định tuyến tách biệt; test Taiwanese Mandarin cũ vẫn chạy.

## Giới hạn còn lại

- Browser không cho web page đọc audio của YouTube iframe cross-origin. Live dùng server-source ngắn khi nguồn công khai cho phép; video đã kết thúc được chuyển về pipeline offline.
- Link private/age/region/login cần cookie Netscape do người dùng chủ động cung cấp; ứng dụng không đọc cookie trình duyệt và không bypass xác thực.
- WhisperX, diarization và AI separation phụ thuộc cấu hình phần cứng/model/token bên ngoài; health chỉ kiểm tra khả dụng, không tải model.
- Subtitle auto-sync toàn phần chưa tự chạy mặc định; timestamp chỉ được sửa khi có backend alignment đủ tin cậy. Validate QA luôn hoạt động.
- Khả năng tải từ từng nền tảng có thể thay đổi khi website đổi extractor/chữ ký; health hiển thị phiên bản yt-dlp nhưng không tự cập nhật.

## Chạy và xác minh

```powershell
cd D:\ReactJS\tool-translation
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
node --check app\static\app.js
.\start.ps1
```

Mở `http://127.0.0.1:8000`, `http://127.0.0.1:8000/api/docs`, và `http://127.0.0.1:8000/api/v1/health`.

## Kết quả nghiệm thu tại máy hiện tại

- `pytest`: **66 passed**, không có test fail (1 cảnh báo deprecation từ dependency TestClient).
- `node --check app/static/app.js`: pass.
- `git diff --check`: pass; chỉ có cảnh báo quy ước LF/CRLF của Git trên Windows.
- `start.ps1`: PowerShell parser pass; preflight nhận Chrome tại `C:\Program Files\Google\Chrome\Application\chrome.exe`.
- HTTP thật: `/`, `/api/docs`, `/api/v1/health`, `/api/v1/capabilities`, `/api/v1/jobs?limit=1` đều trả **200**.
- WebSocket thật: protocol v2 `init -> ready -> pause -> resume -> stop` pass.
- Session lịch sử thật `a9bff9338f21495a9c88b1ecb716840b` mở được với 265 cue; tải SRT và VTT đều trả **200**.
- SQLite thật sau khi server start: integrity `ok`, schema version 2 và toàn bộ row count cũ không đổi.
