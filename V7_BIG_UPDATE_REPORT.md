# VietSub Flow — V7 Big Update

Ngày: 23/10/2026. Workspace: `D:\ReactJS\tool-translation`.

Đã triển khai các sửa đổi về dịch theo utterance, cache/context, resume, giới hạn request, editor, realtime context, voice preview và export. **110 test pass**, browser check pass, ứng dụng đã chạy bằng `start.ps1` tại **http://127.0.0.1:8000**. SQLite sau khởi động vẫn giống backup ở mọi dòng của 17 bảng.

**Chưa đủ bằng chứng để tuyên bố đạt toàn bộ acceptance V7:** chưa chứng minh tiếng Việt tự nhiên hơn qua provider thực, chưa có overlap ASR/translation hay incremental partial ASR mới; GPU thiếu CUDA runtime, Google gặp 429 và Edge TTS gặp 403. Các phần này được ghi rõ ở cuối báo cáo.

## 1. Baseline và bảo toàn dữ liệu

Source thực tế đã có nhiều thay đổi V5/V6/V3 chưa commit trước nhiệm vụ này. Không reset/revert những thay đổi đó. Đối chiếu thay đổi V7 với snapshot [source-before.zip](benchmarks/v7/source-before.zip), không coi toàn bộ `git diff HEAD` là thay đổi của V7.

| Kiểm tra | Trước | Sau |
|---|---:|---:|
| Pytest | 82 pass, 1 warning, 27,05s | 110 pass, 1 warning, 25,42s |
| SQLite integrity | ok | ok |
| Schema / user_version | 4 | 4 |
| Jobs | 41 | 41 |
| Cues | 13.968 | 13.968 |
| Transcript cache | 23 | 23 |
| Translation cache | 6.869 | 6.869 |
| Translation unit cache | 63 | 63 |
| Dubbing jobs / segments | 7 / 1.854 | 7 / 1.854 |
| TTS cache | 263 | 263 |

Đã backup bằng SQLite online backup API tại `data/backups/v7-before-20261023-102551.sqlite3`. Không migration, reset DB, xóa cache, đổi ID hay xóa export artifact. [baseline.json](benchmarks/v7/baseline.json) ghi số liệu trước; [data-preservation.json](benchmarks/v7/data-preservation.json) đối chiếu nội dung từng dòng ở cả 17 bảng sau khởi động. Kiểm tra dùng read-only connection; tests/browser/benchmark ghi vào database tạm riêng.

Có thể chạy lại đối chiếu bằng `python scripts/check_v7_data.py`. Sau khi người dùng bắt đầu tạo/sửa job thật, dữ liệu khác backup là bình thường; script này kiểm tra sự giống nhau tại thời điểm bàn giao, không phải health check thường kỳ.

## 2. REA và nghiên cứu tham khảo

Dùng REA local **6.7.0**, Git `3ed9f4b7e4ccd5b009bfbe6cf80383165199530b`. Không có REA MCP kết nối trong phiên; CLI có sẵn cung cấp `list-browser-targets` và `inspect-web-page` đã được sử dụng với Edge CDP riêng. Không cài lại, không sửa cấu hình Codex/MCP, không thêm REA vào runtime.

Đã mở và lưu bằng chứng của cả năm URL: OpenSubs, Subtitle Editor, VEED, Descript, Rask. Chỉ quan sát first-use/empty/public marketing, chưa xác minh workflow có upload/login/processing/export. Đã đọc LICENSE và source có chọn lọc của VideoLingo, SmartSub, subtitle-editor, wavesurfer.js, Media Chrome, WhisperLiveKit, faster-whisper, yt-dlp và bản REA local.

[V7_REFERENCE_RESEARCH.md](docs/V7_REFERENCE_RESEARCH.md) chứa URL, evidence ID, screenshots, nguồn đã đọc, SHA của cây source, bài học, target implementation, ưu tiên và giới hạn. Các lesson áp dụng chính: context có giới hạn, repair có chọn lọc, scheduler có backpressure, lịch sử editor chỉ commit sau lưu thành công, phân biệt hypotheses với committed text, điều khiển media theo thời gian thật.

## 3. Kiến trúc dịch sau nâng cấp

Luồng hiện tại:

`caption hoặc ASR → utterance builder → cache theo context → batch giới hạn → provider → QA/repair chọn lọc → mapping về cue gốc → ghi atomic → subtitle QA → terminal status`.

- **Cả FAST/BALANCED/ACCURATE đều dùng utterance.** Ghép fragment theo dấu câu, pause, speaker và giới hạn cue/ký tự/thời gian. Mặc định tối đa 5 cue, 460 ký tự, 16 giây, gap 1,35 giây. Câu đơn vốn đã dài không bị bịa timestamp để chia nhỏ.
- **Context được tính theo vị trí utterance**, không dùng cue ID làm array index. Cues khóa thủ công vẫn được dùng làm context và tạo boundary, không dịch đè.
- Cửa sổ trước/sau lần lượt **1/0, 3/1, 4/2** utterance theo profile. `TRANSLATION_CONTEXT_MAX_CHARS=1200`, trần 2400 cho context lân cận; title tối đa 200 ký tự. Không tăng prompt theo toàn bộ video.
- Provider contextual nhận target riêng trong `[VSB_CONTEXT]`; before/after/title chỉ là context. Prompt yêu cầu giữ ý định, giọng điệu, số/tên/đơn vị/thuật ngữ và chỉ output target. Sửa lỗi marker context bị term protection phá hỏng bằng cách protect target trước khi đóng gói JSON.
- Google/iFlytek/Lara/YouTube vẫn còn. Không gửi custom LLM prompt cho Google. Google được lợi từ câu hoàn chỉnh và consistency hiện có; không tự nhận nó hiểu context lân cận như LLM.
- Adapter OpenAI-compatible optional đã có trước V7 được sửa prompt/structured validation/error classification. App không yêu cầu API key mới. `auto` với ACCURATE có thể chọn contextual khi được cấu hình; còn lại giữ ưu tiên provider có sẵn.
- BALANCED/ACCURATE chỉ repair thêm một lần với contextual provider khi phát hiện rủi ro số/protected token; FAST không repair. Repair lỗi giữ kết quả đầu dùng được, kèm warning. Đây là QA hẹp, chưa phải semantic reviewer hoàn chỉnh.
- Cache key bao gồm source, ngôn ngữ, provider/model, glossary hash, profile, strategy `translation-units-v2`, title và context hash thực. Strategy mới tách cache không tương thích, không xóa bản cache cũ. Giữ `PIPELINE_VERSION=vietsub-flow-v6` để không vô hiệu transcript cache cũ chỉ vì thay chiến lược dịch.
- Mapping dùng trọng số timing/source và ưu tiên punctuation/word boundary; giữ timestamp gốc, giữ khoảng trắng ở output trộn Việt/Trung, tránh cue một từ khi đủ token. Metadata lưu mapping cue IDs và warning. Đây vẫn là heuristic, chưa có target forced alignment.

## 4. Hiệu năng và độ tin cậy đã sửa

- Skip unit đã hoàn thành khi resume; phần unit đã dịch và manual edit trong lúc request đang chạy đều được giữ. Ghi một unit trong transaction ngắn, điều kiện SQL chỉ fill cue còn trống/chưa khóa; không giữ transaction khi gọi provider.
- Chỉ submit số futures bằng số worker thay vì queue mọi batch trong video. Worker trần 8, batch trần 64; Google serial theo budget endpoint công khai. Danh sách cue/unit vẫn được load vào RAM theo job; đây chưa phải streaming toàn bộ video.
- Giảm ghi progress từng cue, giữ checkpoint các batch hoàn thành. Deadline theo thời điểm submit mỗi batch; cancel future chưa chạy. HTTP request đang chạy không bị cưỡng bức dừng thread, cần timeout transport.
- deep-translator bản cài bỏ qua constructor timeout: đã gắn transport `requests.Session` dùng lại theo thread với timeout thật, giữ cấu hình ngôn ngữ và parse HTML. Không thêm dependency.
- Lỗi contextual 400/401/403/404/413/422 được coi permanent; 429 là rate limit. Retry lỗi tạm thời có giới hạn và cancel-aware. Phân loại permanent chưa đồng nhất tất cả SDK của mọi provider.
- `auto` có một fallback sang Google khi provider ưu tiên dịch lỗi, giữ các unit đã xong. Lựa chọn provider explicit không bị âm thầm chuyển. Google fallback vẫn có thể thất bại vì quota.
- Không công bố COMPLETED nếu còn cue bắt buộc thiếu bản dịch; ETA khi đang dịch không giả về 0. Interrupted ASR có partial cues nhưng chưa có source completion marker được chạy nhận dạng lại, giữ bản dịch khóa.
- Model Whisper reuse có lock; fallback load CUDA thất bại cập nhật thật `device`, `compute_type`, `batch_size`; instance lấy lại model cache cũng nhận đúng CPU runtime plan.
- Metrics lưu trước terminal status: transcript phase, translation, subtitle QA và tổng wall time; translation unit/cache/logical request/refinement counters. Telemetry lỗi không làm mất bản dịch đã lưu. Request counter này không phải số HTTP thực của Google khi batch bị tách/retry; chưa có đủ metrics mọi stage/retry/peak memory.

## 5. Realtime, editor, dubbing và export

**Realtime:** giới hạn committed context tối đa 16 entry, mỗi source/translation tối đa 500 ký tự; contextual provider chỉ nhận ba entry đã commit gần nhất. Kiểm tra kích thước base64 trước allocation. Giữ WebSocket protocol, sequence/session, reconnect, pause/stop và cleanup đang có. Không tạo partial ASR hay persistence mới; không thay server bằng WhisperLiveKit.

**Editor/player:** undo chỉ được thêm sau lưu thành công; undo/redo thất bại giữ stack; serialize replay; lịch sử tối đa 100 action và tách theo job. Đổi job khi đang lưu không đưa lịch sử/nội dung vào video mới. Comparison reset suggestion cũ và bỏ qua response không còn đúng cue/job. Textarea dùng `.value`, text bookmark/phrase được escape. Timeline/cue seek bằng Enter/Space; focus hiển thị action, mobile không tràn ngang. Xử lý rejection của HTML5 play khi thao tác pause/seek chồng nhau.

**Selected retranslate:** dịch lại utterance đầy đủ, giữ context/glossary rồi lấy phần thuộc cue đang chọn làm suggestion. HTTP work chạy ngoài event loop. Chỉ ghi khi người dùng chấp nhận; không tự ghi đè bản sửa.

**Timing/split/merge:** từ chối non-finite timing qua API; mỗi nửa split ít nhất 0,2 giây; xóa word alignment/unit metadata cũ sau split/merge. Manual edit/timing/split/merge đánh dấu export cần tạo lại trong cùng transaction, giữ đường dẫn và file cũ.

**Voice preview:** thay preview browser `speechSynthesis` từng bị gắn nhãn voice Edge bằng endpoint thật `GET /api/v1/voices/preview.mp3?voice=...`, validate whitelist, cache file atomic, lỗi trả 502 thông báo an toàn. Không thay TTS mặc định hay voice mapping/dubbing pipeline đã có. Chưa chứng minh chất lượng dubbing live vì Edge TTS bị 403.

**Export:** style explicit buộc rebuild thay vì trả MP4 cũ; sửa ASS top-center=8 và middle-center=5. Kiểm thử style string và SRT/VTT HTTP pass; chưa xác minh mọi preset/animation bằng pixel comparison video render. Không claim animation mới exportable.

## 6. Benchmark BEFORE/AFTER

### Workload dịch cục bộ

[translation-before.json](benchmarks/v7/translation-before.json) chạy source từ snapshot trước sửa; [translation-after.json](benchmarks/v7/translation-after.json) chạy source hiện tại. Cùng 120 cue, provider deterministic giả lập 3ms mỗi logical request, SQLite tạm. Hai lượt chạy tuần tự trên cùng máy, mỗi cấu hình một lượt cold và một lượt resume; số liệu gồm unit building, cache/SQLite/progress scheduling, không chỉ thời gian provider.

| Đo | Before | After |
|---|---:|---:|
| Cold, 120 cue | 2,05246s | 1,25036s |
| Resume, 120 cue đã dịch | 2,15868s | 0,02765s |
| Logical provider requests cold / resume | 8 / 0 | 8 / 0 |
| Peak provider concurrency được fixture quan sát | 2 | 2 |
| Cue hoàn thành mỗi lượt | 120 | 120 |

Resume nhanh hơn chủ yếu nhờ bỏ qua unit đã xong và giảm DB work. Đây **không phải** tốc độ Google/LLM production, benchmark end-to-end video hay chứng minh chất lượng dịch. Resume không gọi provider vì cue đã có bản dịch, không nên diễn giải là cache-hit ratio 100%.

Microbenchmark builder/mapping/QA 240 cue, 160 unit: **0,00269s → 0,00302s** ([before](benchmarks/v7/pipeline-before.json), [after](benchmarks/v7/pipeline-after.json)). Chênh 0,33ms ở một lần đo không đủ kết luận nhanh/chậm có ý nghĩa. RSS quan sát 59,11 → 59,02 MiB; trường `peak_rss_mib_estimate` của script chỉ là mẫu RSS đầu/cuối, **không phải peak RAM thực**.

### ASR trên hardware thật

Máy Windows 11, Python 3.14, RTX 3050 Laptop 4096 MiB. Driver/CTranslate2 thấy một CUDA device nhưng thiếu `cublas64_12.dll`; planner chọn CPU int8. Không cài CUDA hay force GPU.

[asr-real.json](benchmarks/v7/asr-real.json) đo model base đã có, audio English tự soạn bằng Windows SAPI Microsoft David, 7,8683 giây, 3 trial mỗi batch, CPU 4 thread. Đây là so sánh cấu hình batch trên V7, không phải cải thiện ASR trước/sau code.

| Cấu hình | Median ASR | Audio seconds / wall second | WER chuẩn hóa | Segments |
|---|---:|---:|---:|---:|
| Batch 1 | 1,0110s | 7,78 | 0,047619 | 3 |
| Batch 4 | 0,9451s | 8,33 | 0,047619 | 1 |

Timestamps words đều start ≤ end. Cùng nội dung nhận dạng, nhưng batch làm thay đổi segmentation. WER này còn tính khác biệt `$42` và `42 dollars`, không phải đánh giá con người. RSS lấy mẫu khoảng 263–266 MiB, không đo peak; không có utilization/VRAM benchmark. Sample quá nhỏ và sạch để tăng batch mặc định hay suy ra độ chính xác tiếng Trung/video thực.

### Những chỉ số chưa đo

Chưa có benchmark download/caption extraction/audio extraction riêng, real network translation throughput, end-to-end media dài, dubbing/render throughput, realtime first partial/final latency, search/render hàng chục nghìn cue, peak RAM/VRAM hay CPU/GPU utilization. Stage metrics runtime mới chỉ bao phủ một phần; không dùng số ước lượng thay kết quả đo.

## 7. Translation quality BEFORE/AFTER

Đã thử phạm vi nhỏ gồm năm câu English/Chinese tự soạn với public Google; cả lượt English và Chinese gặp HTTP 429 trước khi thu được cặp output dùng được. [translation-quality-live.json](benchmarks/v7/translation-quality-live.json) ghi nhận lỗi. Không có điểm naturalness/adequacy BEFORE/AFTER và không tuyên bố bản dịch tốt hơn đã được chứng minh.

[translation-quality-corpus.json](benchmarks/v7/translation-quality-corpus.json) cung cấp 10 sample tự soạn: hội thoại English, Simplified/Traditional Chinese, thành ngữ, pronoun, fragment, technical/glossary, tên riêng, số và đơn vị. Mỗi case có before/after context và bản dịch tham khảo tiếng Việt; đây là dữ liệu đánh giá, **không phải output provider**.

Quy trình đánh giá tiếp theo: giữ cùng provider/model/config cho hai chiến lược, lưu output/timing/request count, xáo thứ tự A/B và chấm 0–2 cho adequacy, facts, terminology, naturalness, context theo rubric trong corpus. Ghi reviewer và từng lỗi; kiểm tra riêng sự lặp context, số/tên/đơn vị. Không coi cách diễn đạt khác reference là lỗi tự động. Chưa chạy COMET/BLEU hay human review; không thêm metric model vào production.

## 8. Kiểm thử cuối

- `python -m pytest -q`: **110 passed, 0 failed, 0 skipped, 1 warning, 25,42s**; baseline 82 pass. Thêm 28 regression case V7.
- Warning giữ nguyên: Starlette TestClient báo dùng `httpx` đã deprecated. Không đổi dependency để che warning.
- `node --check app/static/app.js`: pass.
- `python scripts/check_v7_browser.py`: **pass**, 9 nhóm check, không page error, không mobile overflow. Edge thực, media tự tạo và database tạm; chặn network ngoài local server.
- `python scripts/check_v7_data.py`: pass sau startup, 17 bảng giống backup.
- `start.ps1`: khởi động thành công; health và `/api/docs` HTTP 200; [startup-check.json](benchmarks/v7/startup-check.json), log stdout/stderr trong cùng thư mục. Launcher PID lúc bàn giao 41464, Uvicorn PID 10968.

Regression mới kiểm tra sparse IDs/context, multilingual utterance, giới hạn, mixed-language mapping, cả ba profile/resume, context cache isolation, concurrent manual edit, selective repair lỗi, permanent/transient retry, bounded submission, realtime context, timeout HTTP Google thật qua mock transport, split metadata, SRT/VTT/alignment, CPU fallback/model reuse, failed-batch resume, interrupted ASR, stale export, auto failover và voice validation/error sanitization. Tests không cần Internet/provider key.

Browser chạy home/health/docs, theme persistence, workspace/search, edit/save/cancel/undo/redo và failed save, keyboard timeline seek/replay, SRT/VTT export, pending save khi đổi job, WebSocket init/detach/reconnect/stop, history/settings/mobile. [Kết quả](benchmarks/v7/browser/results.json), [studio](benchmarks/v7/browser/studio-light.png), [settings](benchmarks/v7/browser/settings.png), [mobile](benchmarks/v7/browser/mobile.png). Browser không chạy ASR/TTS/provider thật; không coi đó là E2E tạo video dịch từ nguồn online.

## 9. Files thay đổi và API/schema/dependencies

Thay đổi runtime so với snapshot trước nhiệm vụ:

- `app/jobs.py`, `translation_units.py`, `translation.py`: utterance/context/cache/resume/repair/scheduler/provider transport.
- `app/storage.py`, `models.py`: atomic manual protection, finite input, split metadata và invalidation export.
- `app/transcription.py`, `realtime.py`: actual CPU fallback/cache plan và bounded committed context.
- `app/main.py`, `media.py`: preview voice, contextual selected retranslation, style rebuild/alignment.
- `app/static/app.js`, `styles.css`: persistence/history/job isolation, safe text rendering, media promise, keyboard và mobile.

Validation/tài liệu: `tests/test_v7_pipeline.py` mới, expectation alignment trong `tests/test_v5_features.py` cập nhật; `scripts/benchmark_v7.py`, `check_v7_browser.py`, `check_v7_data.py`; artifacts dưới `benchmarks/v7/`; `.env.example`, `README.md`, nghiên cứu và báo cáo này. Các file V5/V6 vốn dirty khác, bao gồm `dubbing.py`, `index.html`, `start.ps1` và script pipeline benchmark có sẵn, không được quy thành rewrite V7.

API additive duy nhất: `GET /api/v1/voices/preview.mp3`. Giữ endpoint cũ và WS protocol version 2. Timing có thêm validation NaN/Infinity. Không thay schema/migration, không thêm package, không tải model mới. Cache strategy thay đổi nhưng transcript pipeline version giữ nguyên.

License đã đọc: REA/SmartSub/subtitle-editor/Media Chrome/faster-whisper MIT; VideoLingo/WhisperLiveKit Apache-2.0; wavesurfer.js BSD-3-Clause; yt-dlp Unlicense. Không sao chép code/asset vào runtime; các file reference và LICENSE là evidence nghiên cứu. Model/binary license cần được xét riêng khi thay hoặc phân phối; V7 không thay model/binary.

URL validation, SSRF/private-IP guard, cookie policy và API-key handling hiện có không bị bỏ. Preview whitelist ngăn path injection; lỗi preview không trả URL/token từ SDK; không dùng user media làm dữ liệu nghiên cứu.

## 10. Giới hạn và acceptance còn mở

| Phần | Trạng thái thực tế |
|---|---|
| Chất lượng tiếng Việt tự nhiên hơn | Chưa chứng minh qua provider/human benchmark; Google 429, contextual endpoint chưa cấu hình. |
| GPU hiệu quả hơn CPU | Chưa đo; thiếu CUDA DLL. CPU fallback/model reuse được test. Không sửa hệ thống CUDA. |
| Overlap ASR N với dịch N−1 | Chưa triển khai; pipeline vẫn hoàn tất transcript trước translation. Builder cần boundary/context sau và checkpoint hiện gắn với transcript hoàn chỉnh; chưa thêm producer/consumer vì chưa có kiểm chứng phục hồi an toàn cho partial unit. |
| Incremental realtime partial/final | Giữ chunk-based engine hiện có; chỉ cải thiện committed context và input bound. Chưa có local-agreement mới hay latency đo thực. |
| Target mapping đáng tin cậy mọi trường hợp | Heuristic; output ít token hơn số cue có thể để cue rỗng, lưu warning/cache và job fail an toàn. Chưa có output-unit riêng để thay các cue này. |
| Refinement và fact preservation | Phát hiện số/protected token ở mức hẹp; khác định dạng `2.5`/`2,5` có thể gây cảnh báo. Không bảo đảm đủ tên riêng/ý nghĩa. |
| Dubbing thực, voice preview thành công | Endpoint dùng đúng Edge TTS, error path test pass; dịch vụ thực gặp 403. Chưa đo clipping/speed fit/audio mix trên provider live. |
| Style preview/export parity | ASS alignment sửa và tests pass; chưa kiểm tra mọi preset/animation bằng video render thực. |
| Queue/RAM toàn video | Future queue bounded; cue/unit list vẫn theo job, chưa streaming DB/source. |
| OOM trong inference | Sửa fallback lúc load/reuse model; chưa thêm cơ chế giảm batch rồi retry tự động khi inference đang chạy gặp OOM. |
| Trường hợp async khác trong editor | Đã test save đổi job/undo lỗi; split/merge và toàn bộ modal concurrency chưa có exhaustive browser coverage. |

Các giới hạn trên có nghĩa chưa đóng toàn bộ tiêu chí 10, 15, 17, 21 và một phần 24/26 của yêu cầu. Không thay bằng UI mô phỏng, waveform giả hay số benchmark ước lượng. Bản triển khai hiện tại có regression checks và dữ liệu đối chiếu để tiếp tục cải tiến có kiểm soát.

## 11. Chạy và kiểm tra lại

```powershell
cd D:\ReactJS\tool-translation
.\start.ps1
# http://127.0.0.1:8000
# http://127.0.0.1:8000/api/docs

.\.venv\Scripts\python.exe -m pytest -q
node --check app/static/app.js
.\.venv\Scripts\python.exe scripts/check_v7_browser.py
.\.venv\Scripts\python.exe scripts/benchmark_v7.py --baseline --output benchmarks/v7/translation-before.json
.\.venv\Scripts\python.exe scripts/benchmark_v7.py --output benchmarks/v7/translation-after.json
```

Browser script cần Playwright và Edge đã có trong máy; không thêm vào dependency runtime. ASR benchmark có thể chạy lại bằng `python benchmarks/v7/asr_local.py` khi fixture WAV/model vẫn còn; chỉ script `asr_real.py` cũ thử Edge TTS mới cần mạng. Mặc định không cần cấu hình LLM. Nếu muốn dùng provider contextual, đặt `CONTEXTUAL_LLM_BASE_URL` bao gồm prefix tương thích như `/v1`, `CONTEXTUAL_LLM_MODEL` và API key nếu endpoint yêu cầu trước khi chạy; `.env.example` là mẫu biến môi trường, không phải cam kết tự load `.env`.

Server của lần bàn giao đang chạy; không chạy thêm instance cùng port nếu chưa dừng instance đó. Không tạo commit hay publish/deploy bên ngoài.
