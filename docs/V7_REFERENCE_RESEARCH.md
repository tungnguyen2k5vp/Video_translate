# V7 — Nghiên cứu sản phẩm và source tham khảo

Ngày thực hiện: 23/10/2026. Đối tượng áp dụng: VietSub Flow trong `D:\ReactJS\tool-translation`.

## Phương pháp và phạm vi bằng chứng

Dùng bản REA có sẵn tại `D:\ReactJS\Rea-HSK-Reference`, phiên bản **6.7.0**, Git `3ed9f4b7e4ccd5b009bfbe6cf80383165199530b`. Phiên này không có các MCP tool REA được kết nối; dùng CLI `scripts/rea.mjs` theo tài liệu/help của bản cài. Hai thao tác thực sự dùng là `list-browser-targets` và `inspect-web-page`, tương ứng operation trong evidence là `list_browser_targets` và `inspect_web_page`.

Playwright mở từng URL công khai bằng Edge headless; lưu rendered body, HTTP status và screenshot. REA quan sát thụ động qua CDP của browser nghiên cứu riêng tại port 9337, thu accessibility/DOM/metadata và evidence ID. Browser nghiên cứu đã đóng. Không thay cấu hình MCP, không cài lại/clone thêm REA, không đưa REA vào runtime VietSub Flow.

Mỗi trang đều có HTTP 200. Các thao tác đã thực hiện chỉ gồm điều hướng URL, đọc body, screenshot và passive inspection. **Không upload media, đăng nhập, chạy processing, thử drag/resize hay xuất video trên các dịch vụ tham khảo.** Thông tin quảng bá trên trang chỉ chứng minh trang có mô tả tính năng; không chứng minh chất lượng hay hành vi thực tế của tính năng đó. Không dùng `capture_browser_scenario`.

## Website đã mở

| Website | Quan sát trực tiếp / mô tả trên trang | Bài học và áp dụng | Target / ưu tiên | Giới hạn và rủi ro |
|---|---|---|---|---|
| [OpenSubs](https://opensubs.app/) | First-use có Choose a video, Try a sample, mở SRT/VTT; trang giải thích xử lý trong browser và phần dữ liệu có thể gửi đến cloud nếu chọn provider cloud. Có mô tả preview style và burn-in MP4. | Giải thích rõ local/cloud và khả năng provider; dùng lại onboarding/style hiện có, không thêm gallery trùng. | `app/capabilities.py`, `index.html`; P1 đề xuất bổ sung disclosure phù hợp, P2 gallery mới không triển khai. | Chưa xử lý file hay export; không suy ra hiệu năng/quyền riêng tư server từ lời quảng bá. Không sao chép asset/brand. |
| [Subtitle Editor](https://subtitle-editor.org/) | Empty workspace thực có mở subtitle/media, tạo từ đầu, lưu và hướng dẫn nhiều track; hiển thị Ctrl/Cmd+Z, redo và danh sách codec browser hỗ trợ. | Lịch sử có giới hạn; chỉ ghi undo sau lưu thành công; giữ lịch sử khi API lỗi; điều khiển tiếp cận bằng bàn phím. | `app/static/app.js`, `styles.css`, `storage.py`; P0/P1 đã sửa undo/save/timing và keyboard seek. | Chưa nhập file/drag/resize/multi-track; waveform và multi-track thực tế chưa xác minh. |
| [VEED](https://www.veed.io/tools/video-translator) | Trang marketing mô tả Upload → chọn ngôn ngữ/voice → Review and export, có CTA dịch video/AI dubbing. | Phân biệt giai đoạn, review và export; không báo completed khi còn cue thiếu. | `app/jobs.py`; P0 đã sửa terminal status, checkpoint và ETA. | Chưa vào editor hay kiểm thử progress. Không sử dụng các số accuracy marketing làm bằng chứng. |
| [Descript](https://www.descript.com/features) | Marketing mô tả sửa media qua transcript, timeline tùy chọn, review/undo thay đổi. | Ưu tiên thao tác trên transcript: sửa trực tiếp, seek/replay, lịch sử an toàn. | `app/static/app.js`; P1 đã sửa persistence và lỗi đổi job trong khi lưu. | Không xác minh text deletion làm thay đổi media hay undo trong workspace đăng nhập. Không triển khai video cutting theo text. |
| [Rask](https://www.rask.ai/tools/video-translator) | Trang công khai có upload/record và mô tả ngôn ngữ, voice presets, glossary, sửa từng segment rồi export. | Dịch lại một câu có ngữ cảnh; preview phải đúng backend/voice; lỗi provider hiển thị đúng. | `app/main.py`, `app/static/app.js`; P1 đã sửa retranslate theo utterance và preview Edge TTS thực. | Chưa chạy voice cloning, lip-sync, dubbing hay export; không đưa những khả năng đó vào claim của VietSub Flow. |

## Evidence có thể đối chiếu

Các file `web-N.json` chứa URL, action, HTTP status và body; `targets-N.json` chứa REA target discovery; `rea-N.json` chứa inspection; `web-N.png` là screenshot. Đường dẫn dưới đây tương đối từ tài liệu này.

| N | Trang | Evidence ID của REA inspection | Artifacts |
|---|---|---|---|
| 0 | OpenSubs | `ev_67fa3941349814168f7dd75e5c92d5349e19d3ee0c3752732fc0b3343e43792d` | [body](../benchmarks/v7/research/web-0.json), [REA](../benchmarks/v7/research/rea-0.json), [ảnh](../benchmarks/v7/research/web-0.png) |
| 1 | Subtitle Editor | `ev_2941ed995f3f2d4f81678ff9f93744ab744f85509eeea925e65c91a3aa80a1f0` | [body](../benchmarks/v7/research/web-1.json), [REA](../benchmarks/v7/research/rea-1.json), [ảnh](../benchmarks/v7/research/web-1.png) |
| 2 | VEED | `ev_d6dbee1fbe4450318053d07c0314b2cfa3a5f27c2365e85329de099e0d86f802` | [body](../benchmarks/v7/research/web-2.json), [REA](../benchmarks/v7/research/rea-2.json), [ảnh](../benchmarks/v7/research/web-2.png) |
| 3 | Descript | `ev_5773d34a123d567c1690224eda209fc3d007e92dc0aec27aaa25f701815b4b3f` | [body](../benchmarks/v7/research/web-3.json), [REA](../benchmarks/v7/research/rea-3.json), [ảnh](../benchmarks/v7/research/web-3.png) |
| 4 | Rask | `ev_682437741f1cc810eee86fa5ca2006369e1f843913fad960932f69037f1f458a` | [body](../benchmarks/v7/research/web-4.json), [REA](../benchmarks/v7/research/rea-4.json), [ảnh](../benchmarks/v7/research/web-4.png) |

Giới hạn REA ghi trong evidence: không có network/console history trước khi attach; cookies, storage values và raw payload không được lưu; source maps chỉ được báo URL, không tải; platform host chưa được quan sát. `confidence=observed` áp dụng cho dữ liệu inspection, không biến nội dung marketing thành kết quả đã kiểm thử.

## Source tham khảo đã đọc

Chỉ tải README, LICENSE và một số file liên quan trong phạm vi nhỏ. Bản lưu ở `benchmarks/v7/research/repos/<tên>/`; mỗi `inventory.json` có đường dẫn nguồn, URL và kích thước; `tree.json` lưu cây và SHA tại thời điểm nghiên cứu. SHA dưới đây là **root tree SHA**, không tự nhận là commit hash.

| Repo / license đã đọc | Source tập trung và nhận xét | Áp dụng / ưu tiên | Rủi ro và giới hạn |
|---|---|---|---|
| [VideoLingo](https://github.com/Huanshere/VideoLingo), Apache-2.0 | `core/_4_2_translate.py`, `translate_lines.py`, `prompts.py`: context có giới hạn, faithful translation và bước expressiveness với fallback giữ kết quả dùng được. | `jobs.py`, `translation.py`, `translation_units.py`; P1 context bounded, selective repair một lần cho cảnh báo số/protected token. | Không bê pipeline nhiều lượt cho mọi cue; chưa đánh giá toàn bộ alignment/dubbing repo. Không sao chép source runtime. |
| [SmartSub](https://github.com/buxuku/SmartSub), MIT | `batchConcurrency.ts`, `providerRequestScheduler.ts`, `providerFallback.ts`; đọc thêm adapter Whisper/model catalog. Có scheduling có giới hạn, hủy và fallback provider. | `jobs.py`, `translation.py`; P0/P1 bounded futures, timeout transport thực, retry lỗi tạm thời, auto failover. | Không chuyển sang Electron, không nhập dependency/model catalog. Không giả định mọi provider có cùng quota. |
| [subtitle-editor](https://github.com/laubonghaudoi/subtitle-editor), MIT | `hooks/use-undoable-state.ts`, `lib/subtitle-history.ts`, component edit/merge/delete: giới hạn lịch sử và tổ chức thao tác editor. | `app.js`, `storage.py`; P1 lịch sử chỉ commit sau persistence; invalidate alignment sau split/merge. | Không rewrite Next.js; chưa nghiên cứu toàn bộ parsing/multi-track. |
| [wavesurfer.js](https://github.com/katspaugh/wavesurfer.js), BSD-3-Clause | `src/plugins/regions.ts`: vùng theo thời gian thật, drag/update-end thay vì commit DB mỗi mousemove. | `app.js`; P1 giữ timeline theo cue, lưu timing ở mouseup. P2 waveform thật để sau. | Không thêm thư viện vì timeline timestamp hiện đủ; không tạo waveform giả. Nếu nhập source cần giữ notice BSD. |
| [Media Chrome](https://github.com/muxinc/media-chrome), MIT | `src/js/media-controller.ts`: điều khiển media và keyboard handling. | `app.js`, `styles.css`; P1 giữ native HTML5 player, thêm keyboard seek/focus, xử lý play promise bị hủy. | Không thay player hay nhập component library. Giữ hạn chế cross-origin của YouTube. |
| [WhisperLiveKit](https://github.com/QuentinFuxa/WhisperLiveKit), Apache-2.0 | `whisperlivekit/local_agreement/online_asr.py`: hypotheses và committed prefix là các trạng thái riêng. | `realtime.py`; P1 chỉ dùng context đã commit, giới hạn buffer; P2 incremental ASR thật còn mở. | Không sao chép realtime server. Chưa triển khai local-agreement algorithm hay diarization mới. |
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper), MIT | README, `faster_whisper/transcribe.py`: batch, compute type, VAD, model reuse. | `transcription.py`; P1 sửa actual CPU fallback và cached runtime plan; benchmark batch 1/4 trên fixture tự tạo. | Đã là dependency trước V7. Không tăng batch mặc định từ một sample; model license phải xét riêng nếu đổi model. |
| [yt-dlp](https://github.com/yt-dlp/yt-dlp), Unlicense | README, `yt_dlp/YoutubeDL.py`: extractor, network options và lỗi nguồn. | `subtitles.py`, `transcription.py`; P0 giữ extractor hiện có, không thêm scraping HTML riêng. | Không sửa extractor/cookie/security trong V7; binary phân phối có thể kèm thành phần với license riêng. |
| [REA](https://github.com/morluto/rea), MIT | Bản cài local, LICENSE, CLI/runtime/connection references và skill REA. | P0 dùng nghiên cứu thụ động, artifacts tách runtime. | Không clone/cài thêm và không điều chỉnh Codex config. |

### Danh tính cây source đã lưu

| Repo | Root tree SHA |
|---|---|
| VideoLingo | `01f843492759be9bbfd1a5cb697b799cc9de1609` |
| SmartSub | `7457bc4048ee6a03ac44938d84e3601e9de14af5` |
| subtitle-editor | `4f203484ddc9d6b16b4e84090234cf7ceb5ef24b` |
| wavesurfer.js | `5b854decd5e32f03fb21fddaa967057a4056d558` |
| media-chrome | `d8629324c3032363e23aef35235b1ec013fe1693` |
| WhisperLiveKit | `363e4f6d029694d9c81ae548beddd9d3c88a3637` |
| faster-whisper | `9e472ae9de8bb374552f531f752654554b76b2d6` |
| yt-dlp | `9b58cb33d0cd3e823c8d8732f6adce8faa1f37e3` |

## Quyết định triển khai và phần để sau

- **P0 đã làm:** backup/integrity, cache đúng context, manual edit atomic, bounded scheduling, Google timeout thực, checkpoint và terminal status, xuất lại sau sửa/style.
- **P1 đã làm:** utterance trong cả ba profile, context ngắn có trần, selective refinement giữ kết quả đầu khi repair lỗi, undo/redo an toàn, selected retranslation theo câu, preview voice thật, CPU fallback đúng, keyboard/responsive.
- **P1 chưa đo đủ:** chất lượng tiếng Việt qua provider thực, realtime speech latency, dubbing với Edge TTS thực và export MP4 đầy đủ trên media dài.
- **P2 để sau:** incremental partial ASR ổn định, overlap ASR/translation có backpressure, mapping target theo alignment đáng tin cậy, waveform thật khi có audio bytes và nhu cầu editor rõ. Không thêm dependency chỉ để mô phỏng các khả năng này.

Không nhập source/assets tham khảo vào code production; không thêm package hoặc model. Bản source tham khảo và LICENSE chỉ là evidence nghiên cứu ngoài runtime. Việc này không thay thế kiểm tra license nếu sau này phân phối lại code/model/binary của các repo đó.
