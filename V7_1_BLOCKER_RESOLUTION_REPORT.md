# V7.1 — Blocker resolution & reliability hardening

Ngày kiểm chứng: 23/10/2026. Project: `D:\ReactJS\tool-translation`.

Đã chạy được Edge TTS 7.3.1 và inference CUDA thật. Google công khai vẫn trả
429; phần xử lý lỗi, cooldown, checkpoint và giới hạn retry đã được kiểm chứng.
Overlap hoạt động thật nhưng để **opt-in**, vì workload ngắn chưa chứng minh
lợi ích tổng thời gian và làm tăng số request. Realtime phát partial từ ASR
thật, giữ rolling utterance và chỉ dịch khi commit.

## 1. Baseline và bảo vệ dữ liệu

- Baseline V7.1: **110 passed, 1 warning, 26,53 giây**. Venv mà `start.ps1`
  dùng là `.venv\Scripts\python.exe`, Python **3.14.0**.
- Workspace đã có nhiều thay đổi từ trước. Không reset Git, không ghi đè báo
  cáo V7. Mốc so sánh source là `benchmarks/v7_1/source-before.zip`, không phải
  Git HEAD. Các thay đổi V7.1 được liệt kê trong `source-change-summary.json`.
- Backup bằng SQLite Backup API: `data/backups/v7_1-before.sqlite3`.
- Không cần migration. Schema vẫn **4**, integrity **ok**; cả **17 bảng giống
  hoàn toàn backup**, gồm 41 jobs, 13.968 cues, 7 dubbing jobs, 1.854 dubbing
  segments, 6.869 translation cache, 63 unit cache và 263 TTS cache.
- Test/benchmark dùng DB và media tạm. Không thay driver, global Python,
  global PATH, tài khoản, billing hoặc cookie trình duyệt.

Bằng chứng: [data-preservation.json](benchmarks/v7_1/data-preservation.json).

## 2. Google Translate 429

Transport thực tế là `deep-translator 1.11.4`, public Google Translate HTML
endpoint, với `requests.Session` theo thread và timeout tại transport thật.
Không tự đổi sang Google Cloud.

Đã bổ sung/giữ các cơ chế sau:

- Batch các translation unit, pool kết nối và khóa process-wide giới hạn một
  HTTP call Google tại một thời điểm, có pacing.
- Đọc `Retry-After` dạng số hoặc HTTP-date; exponential backoff có jitter,
  ngân sách retry hữu hạn và ngưỡng chờ tối đa 60 giây.
- 429 mở cooldown ngay; ba lỗi transient liên tiếp mở circuit 60 giây.
  Authentication/permanent errors không được retry như lỗi tạm thời.
- Kết quả đã hoàn tất trong một phần batch được lưu ngay; lần retry chỉ gửi
  các unit còn thiếu. Manual edits và checkpoint được giữ khi thất bại.
- Auto fallback chỉ dùng Google khi đã có quan sát request thành công và
  cặp ngôn ngữ tương thích. `not_checked` không được coi là fallback đã xác minh.
- UI hiển thị provider fallback/lý do và trạng thái Google/cooldown; không
  xuất API key hoặc URL SDK có tham số nhạy cảm trong telemetry mới.

Smoke thật sau sửa: **một lần gọi**, 1,157 giây, vẫn **HTTP 429**. Health trả
`degraded`, `available=false`, circuit mở 30 giây. Không tiếp tục gọi dồn dập,
không dùng proxy/IP rotation. Không tuyên bố đã gỡ được hạn mức bên ngoài.

Bằng chứng: [google-after.json](benchmarks/v7_1/google-after.json).

## 3. Dependency đã thay đổi

Chỉ cài trong venv dự án, dùng binary wheel:

| Package | Trước | Sau |
|---|---:|---:|
| edge-tts | 7.2.8 | **7.3.1**, pin trong requirements.txt |
| nvidia-cublas-cu12 | Chưa cài | **12.4.5.8** |
| nvidia-cudnn-cu12 | Chưa cài | **9.5.1.17** |
| faster-whisper | 1.2.1 | 1.2.1 |
| ctranslate2 | 4.8.1 | 4.8.1 |
| deep-translator | 1.11.4 | 1.11.4 |
| aiohttp | 3.14.3 | 3.14.3 |

Hai wheel NVIDIA được tách vào `requirements-cuda.txt`, chỉ dành cho Windows.
`pip check`: **No broken requirements found**. Chi tiết wheel và phiên bản:
[pip-install.json](benchmarks/v7_1/pip-install.json),
[versions-after.json](benchmarks/v7_1/versions-after.json).

## 4. Edge TTS: smoke thật và lỗi tạm thời

Đã đọc release upstream: 7.3.0 sửa vấn đề 403 hiện hành; 7.3.1 bổ sung sửa
date parsing phụ thuộc locale. Nâng stable có kiểm chứng, không chỉ chạy pip.

| Kiểm tra | Kết quả |
|---|---|
| 7.2.8 trước sửa | Voice list có dữ liệu, synthesis **403** |
| 7.3.1 sau sửa | Có HoaiMy/NamMinh; HoaiMy tạo **20.448 byte MP3**, FFmpeg decode hợp lệ, 1,462 giây |
| Smoke lặp lại cuối | **20.448 byte**, decode hợp lệ, 1,449 giây |
| Qua `EdgeTTSProvider`, câu preview thật | **26.640 byte**, decode hợp lệ, health available |
| HTTP voice preview trên app | Đã xác nhận **200** và MP3 decode hợp lệ |

Có một lần preview trên app trả **502 / NoAudioReceived**, sau hai lần thử
giới hạn. Lần kiểm tra kế tiếp thành công và health phục hồi. Vì vậy 403 của
phiên bản cũ đã được xử lý, nhưng dịch vụ miễn phí vẫn có thể lỗi tạm thời.
Không cam kết luôn sẵn sàng.

Synthesis có timeout, số lần thử mặc định 2 (tối đa 3); 403 không retry dồn.
Ghi file tạm rồi thay thế atomically, nên lỗi/empty audio không phá cache cũ.
Thiếu dependency hoặc provider lỗi được phản ánh trong health. Không giả nhãn
giọng khác thành Hoài My/Nam Minh; không cấu hình fallback TTS chưa kiểm chứng.

Bằng chứng: [edge-before.json](benchmarks/v7_1/edge-before.json),
[edge-after.json](benchmarks/v7_1/edge-after.json),
[edge-final.json](benchmarks/v7_1/edge-final.json),
[edge-wrapper.json](benchmarks/v7_1/edge-wrapper.json),
[runtime-health.json](benchmarks/v7_1/runtime-health.json).

## 5. CUDA: diagnostics và inference thật

- NVIDIA GeForce **RTX 3050 Laptop, 4.096 MiB**, driver **566.07**.
- CTranslate2 tìm được một CUDA device; hỗ trợ float16, float32,
  int8_float16 và các compute type ghi trong JSON.
- Windows DLL search path được thêm từ `sys.prefix/Lib/site-packages/nvidia`
  bằng `os.add_dll_directory`; giữ handle và chỉ sửa PATH của process.
  Kiểm tra cả cuBLAS lẫn cuDNN. Khi ép CPU, không nạp runtime CUDA không cần thiết.
- Auto chọn `cuda / int8_float16`, batch 4 cho GPU 4 GiB. Smoke so sánh bên
  dưới cố định **batch 1** trên cả CPU/GPU; không đánh đồng hai cấu hình batch.
- Semaphore mặc định giới hạn một ASR inference window. GPU OOM giảm batch
  một lần, rồi fallback CPU int8; hoàn tất window trước khi phát cue để tránh
  cue trùng khi retry. Health tách compute plan khỏi inference quan sát thực tế.

Cùng base model đã có tại máy, audio tự tạo dài **7,8683125 giây**, beam 1,
VAD + word timestamps, 4 CPU threads, ba trial; không tải model mới:

| Chỉ số | CPU int8 | CUDA int8_float16 |
|---|---:|---:|
| Device thực tế | cpu | **cuda** |
| Median inference | 0,8576 s | **0,1954 s** |
| Model load | 0,3376 s | 0,3965 s |
| RSS sau trial | khoảng 240–243 MiB | khoảng 650–655 MiB |
| Device-wide VRAM trước load | 1.071 MiB | 1.060 MiB |
| Device-wide VRAM sau inference | 1.049–1.065 MiB | 1.273 MiB |

Transcript khớp, word ranges hợp lệ. GPU khoảng 4,39 lần tốc độ CPU trong
lần đo này; đây là **so sánh thiết bị/compute type**, không phải code speedup
trước/sau. RAM/VRAM ở bảng này là snapshot, không phải peak; VRAM gồm desktop
và process khác, không suy ra chính xác VRAM riêng của model.

Bằng chứng: [asr-cpu.json](benchmarks/v7_1/asr-cpu.json),
[asr-cuda.json](benchmarks/v7_1/asr-cuda.json).

## 6. Overlap ASR/translation

Producer lưu cue nguồn, dựng complete utterance và chỉ đưa unit đã có đủ
lookahead vào bounded queue. Một consumer dịch các unit sẵn có theo batch,
giữ nguyên thứ tự và before/after context; phần cuối đi qua translation stage
bình thường. Queue mặc định 3, giới hạn cấu hình 1–8; full queue tạo backpressure.

Đã kiểm chứng dịch bắt đầu **trước ASR hoàn tất**, median khoảng 1,2043 giây
trong workload đo. Các trial cuối không có overlap error. Queue peak 3 và
cửa sổ nguồn peak 6 cue trên fixture. Có test queue 1, cancellation khi HTTP
bị chặn, pause/resume, manual edits và chuỗi dài toàn cue khóa thủ công.

Pause dùng cooperative cancellation, chuyển PAUSED và giữ DB; resume dịch
phần còn thiếu. Không giữ SQLite transaction trong lúc gọi mạng. ASR bị pause
giữa chừng có thể phải đọc/nhận dạng lại audio; chưa có seek checkpoint cho
decoder ASR. Transcript hoàn chỉnh vẫn được materialize theo kiến trúc hiện
tại và giới hạn MAX_VIDEO_MINUTES=180; chỉ queue, rolling context và inference
window được giới hạn độc lập với tổng transcript. Không tuyên bố toàn pipeline
là out-of-core hoặc RAM hằng số cho mọi độ dài video.

Đã sửa lỗi consumer bị hủy sớm khi đang xử lý audio fallback bên trong một
exception handler của caption. Test và benchmark xác nhận drain bình thường.

**Mặc định tắt** (`ENABLE_ASR_TRANSLATION_OVERLAP=false`), vì số request tăng
trong mẫu ngắn và tổng thời gian chưa tốt hơn. Bật opt-in khi cần đo trên video
dài/provider cụ thể. Contextual translation, glossary, context-sensitive cache,
selective refinement và bảo vệ manual edit tiếp tục được giữ.

## 7. Incremental realtime ASR

Đã nghiên cứu local agreement trong source WhisperLiveKit lưu ở
`benchmarks/v7/research/repos/WhisperLiveKit/`. Không thay toàn bộ engine và
không thêm dependency/runtime source từ repository đó.

Implementation giữ PCM của utterance hiện tại qua các chunk và chạy ASR lại
trên cửa sổ giới hạn; không giải mã lại toàn bộ lịch sử. Partial chứa hypothesis
thật, stable prefix và unstable suffix. Hai hypothesis hoàn toàn đồng ý và có
dấu kết câu sẽ commit; silence/stop hoặc deadline cũng force commit.

| Profile | Ngưỡng decode đầu | Deadline commit |
|---|---:|---:|
| FAST | 1,0 s | 5 s |
| BALANCED | 1,5 s | 8 s |
| ACCURATE | 2,0 s | 12 s |

Một chunk vào tối đa 10 giây có thể vượt deadline; bound hiệu dụng tối đa
**22 giây PCM**, được công bố trong capabilities. Context tối đa 16 đoạn,
chunk-ID history tối đa 256, feed DOM tối đa 100 hàng.

Chỉ final mới tạo request dịch. Partial/final chia sẻ stable segment ID và
sequence theo protocol v2. Reset/seek loại kết quả generation cũ; processing
lock tránh commit đồng thời; reconnect giữ context ngắn hạn. Provider lỗi
pause và giữ bounded audio cho resume. Stop flush phần cuối; UI bỏ sự kiện
từ socket cũ để không đóng nhầm phiên mới. Transcript được escape trước khi
render, và final trùng sequence bị bỏ qua.

Giới hạn: agreement ở mức **toàn hypothesis utterance**, chưa phải commit và
trim từng stable word theo timestamp như triển khai đầy đủ của WhisperLiveKit.

## 8. Kiểm thử và runtime

- Cuối cùng: **139 tests passed trong 36,15 giây**, một Starlette/httpx deprecation warning
  sẵn có. Không yêu cầu Internet hoặc GPU cho pytest.
- Bao phủ 429/Retry-After/retry budget/circuit/fallback, partial checkpoint,
  TTS 403/empty/timeout/missing dependency/cache, CUDA missing DLL/OOM fallback,
  bounded queue/context, cancellation, pause/resume, partial/final/seek/dedup,
  context/glossary/cache và persistence.
- Edge browser: **9 nhóm pass**, không page error hoặc mobile overflow;
  có edit/save/undo, lỗi lưu, đổi job, timeline, subtitle export, WebSocket
  reconnect/stop và settings. `node --check app/static/app.js` pass.
- App được chạy lại bằng đúng `start.ps1`: health và `/api/docs` trả **200**;
  route pause có trong OpenAPI, voice preview trả 200 và decode được.
- Provider health là quan sát **process-local**: sau restart là `not_checked`
  cho đến khi có kết quả mới. Không gửi request mạng từ health endpoint,
  không coi cấu hình credentials là chứng minh request sẽ thành công.

Bằng chứng: [pytest-final.xml](benchmarks/v7_1/pytest-final.xml),
[browser/results.json](benchmarks/v7_1/browser/results.json),
[runtime-health.json](benchmarks/v7_1/runtime-health.json).

## 9. Benchmark trước/sau

Mốc trước là source snapshot V7.1. Cùng fixture English tự tạo lặp ba lần
(23,6049375 giây), cùng base model, CPU int8, 4 threads, batch 1, beam 1,
VAD, word timestamps và ASR window 15 giây. Model warm trước khi đo.
Translation là mock có latency **150 ms/batch**, concurrency 1; không gọi API
thật để benchmark. Bảng là median ba trial, không phải cam kết throughput.

| Chỉ số | Trước | Sau mặc định, overlap off | Sau opt-in, overlap on |
|---|---:|---:|---:|
| ASR pipeline wall* | 2,5961 s | 2,6603 s | 2,4845 s |
| Tổng thời gian các call dịch | 0,1504 s | 0,1505 s | 0,7549 s |
| Tổng offline wall | 3,2963 s | 3,3643 s | 3,3638 s |
| Audio giây / wall giây | 7,161 | 7,016 | 7,017 |
| Provider calls | 1 | 1 | 5 |
| Retry count | 0 | 0 | 0 |
| Cache hits / 9 unit, median | 0 | 0 | 2 (22,2%) |
| Peak process RSS, mẫu 10 ms | 353,30 MiB | 353,26 MiB | 353,20 MiB |
| Dịch bắt đầu trước ASR hoàn tất | Không | Không | Có |

\* ASR pipeline wall gồm extraction, callback DB và backpressure, không chỉ
model inference. Tổng call time có thể chồng lấp với ASR. CPU workload không
sử dụng VRAM cho inference; bảng GPU riêng ở mục 5.

Cả 9 output hash của ba cấu hình khớp nhau (`7b6cd3af…`), gồm source text,
timestamp và translation. Overlap chưa cải thiện tổng thời gian, tăng request
5 lần trên workload này; vì vậy opt-in. Chênh lệch khoảng 2% của mặc định so
baseline không được quảng bá là cải thiện. Máy có biến động thời gian giữa
các lượt, nên không suy rộng các số đo ngắn sang video dài.

Realtime đo thêm với **PCM được đưa vào đúng thời gian audio**, mỗi 2 giây,
một trial trước/sau, cùng CPU/model và mock translation 150 ms. Tính từ lúc
bắt đầu cấp audio, đã gồm xử lý ASR/dịch; chưa gồm browser capture, FFmpeg
WebM conversion và WebSocket transport:

| Chỉ số realtime | Trước | Sau |
|---|---:|---:|
| Partial thật đầu tiên | Không có | **2,9817 s**, sau khi nhận 2 s PCM |
| Final đầu tiên | 3,1494 s, fragment đầu | 9,9095 s, toàn utterance |
| Final cuối fixture | 8,8616 s | 9,9095 s |
| Provider calls | 4 | **1** |
| Audio retained lớn nhất | 2 s | 7,8683125 s |
| Tổng compute ASR/dịch | 4,1047 s | 4,8002 s |

Bản cũ cắt câu chứa giá thành hai final riêng (`The new model costs`, `$42`).
Bản mới giữ đủ câu có `$42`. Final đến muộn hơn và compute tăng do rolling
decode; không tuyên bố final latency được cải thiện. Ba trial virtual-arrival
bổ sung nằm trong JSON pipeline; không dùng chúng như latency end-to-end.

Bằng chứng: [benchmark-summary.json](benchmarks/v7_1/benchmark-summary.json),
[pipeline-before.json](benchmarks/v7_1/pipeline-before.json),
[pipeline-default.json](benchmarks/v7_1/pipeline-default.json),
[pipeline-after.json](benchmarks/v7_1/pipeline-after.json),
[realtime-before-paced.json](benchmarks/v7_1/realtime-before-paced.json),
[realtime-after-paced.json](benchmarks/v7_1/realtime-after-paced.json).

## 10. Thao tác người dùng còn lại và cách kiểm chứng lại

Không cần administrator, cài driver hoặc restart Windows trên máy đã đo.
Google 429 là blocker bên ngoài còn tồn tại. Nếu cần dịch ngay trong thời gian
Google bị giới hạn, bạn cần credentials thật của provider tương thích đã chọn,
hoặc chờ public endpoint phục hồi. App không tự tạo account/bật billing.

Adapter contextual OpenAI-compatible đã có. Cấu hình bằng environment của
PowerShell trước khi chạy `start.ps1` (file `.env.example` là mẫu tham khảo,
không được tự nạp): `CONTEXTUAL_LLM_BASE_URL`, `CONTEXTUAL_LLM_MODEL`, và
`CONTEXTUAL_LLM_API_KEY` nếu endpoint yêu cầu. BASE_URL nên kết thúc ở API base
như `/v1`, adapter nối `/chat/completions`. Chỉ dùng endpoint/tài khoản bạn đã
có quyền dùng; nhập key trong môi trường riêng, không đưa vào source/report.
Lara/iFlytek là các lựa chọn khác đã có hướng dẫn trong README.

Các lệnh kiểm chứng, chạy từ thư mục project:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
node --check app/static/app.js
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe scripts/check_v7_data.py --backup data/backups/v7_1-before.sqlite3 --output benchmarks/v7_1/data-preservation.json
.\.venv\Scripts\python.exe scripts/benchmark_v7_1_asr.py --device cuda --output benchmarks/v7_1/asr-cuda.json
.\.venv\Scripts\python.exe scripts/benchmark_v7_1_pipeline.py --baseline --output benchmarks/v7_1/pipeline-before.json
.\.venv\Scripts\python.exe scripts/benchmark_v7_1_pipeline.py --overlap off --output benchmarks/v7_1/pipeline-default.json
.\.venv\Scripts\python.exe scripts/benchmark_v7_1_pipeline.py --output benchmarks/v7_1/pipeline-after.json
.\.venv\Scripts\python.exe scripts/benchmark_v7_1_pipeline.py --paced-only --output benchmarks/v7_1/realtime-after-paced.json
```

Smoke có gọi dịch vụ thật, chạy riêng khi cần, không lặp dồn để benchmark:

```powershell
.\.venv\Scripts\python.exe scripts/smoke_v7_1.py --output benchmarks/v7_1/edge-final.json
.\.venv\Scripts\python.exe scripts/smoke_v7_1.py --provider google --output benchmarks/v7_1/google-after.json
```

Nguồn chính thức đã tham khảo:
[Faster-Whisper GPU/Windows](https://github.com/SYSTRAN/faster-whisper#gpu),
[NVIDIA cuDNN Windows pip installation](https://docs.nvidia.com/deeplearning/cudnn/backend/v9.5.1/installation/windows.html),
[Edge TTS releases](https://github.com/rany2/edge-tts/releases),
[Edge TTS 7.3.0](https://github.com/rany2/edge-tts/releases/tag/7.3.0),
[upstream issue 490](https://github.com/rany2/edge-tts/issues/490).
