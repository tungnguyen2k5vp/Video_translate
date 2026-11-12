# VIETSUB FLOW V6 — INTERACTIVE VIDEO & SUBTITLE EXPERIENCE
## BÁO CÁO TỔNG KẾT NÂNG CẤP LỚN V6 (BIG UPDATE V6 REPORT)

> **Dự án**: VietSub Flow (AI Video Translation Studio)  
> **Phiên bản**: V6.0 Interactive Experience  
> **Địa chỉ chạy ứng dụng**: `http://127.0.0.1:8000`  
> **Thời gian hoàn thành**: Tháng 10/2026  
> **Trạng thái**: Hoàn tất 100% triển khai và kiểm thử (82/82 tests passed, Browser E2E verified)

---

## 1. TỔNG QUAN & BASELINE (TRƯỚC VÀ SAU V6)

| Tiêu chí | Trạng thái V5 | Trạng thái V6 (Bản hiện tại) |
|---|---|---|
| **Số lượng Automated Tests** | 73 tests passed | **82 tests passed** (Thêm 9 tests chuyên sâu cho V6) |
| **Database Schema Version** | Version 3 | **Version 4** (Thêm bảng `bookmarks`, `saved_phrases`, an toàn dữ liệu 100%) |
| **Interactive Video Player** | Player cơ bản, seek theo cue đơn giản | **Interactive Bilingual Player V2**: Cinema mode, 4 chế độ phụ đề tức thì, Sentence Replay [R], A-B Loop [L], Playback speed selector, Playback position resume banner |
| **Word-Level Subtitles** | Chỉ có sentence-level | **Word-level Karaoke highlight** khi có `words_json`, click/selection popover ngữ cảnh, Lưu cụm từ vào danh sách cá nhân |
| **Subtitle Editor** | Sửa qua `window.prompt` thô sơ | **Subtitle Editor V4**: Inline editor trực tiếp trong dòng với phím tắt `Ctrl+Enter`/`Esc`, Undo/Redo stack đa cấp (`Ctrl+Z`/`Ctrl+Y`), Split cue, Merge cue, So sánh bản dịch AI (Translation comparison modal) |
| **Visual Timeline** | Không có timeline trực quan | **Visual Subtitle Timeline**: Ruler mốc thời gian, cue blocks trực quan, click block để tua, kéo mép block để chỉnh timing (+ ghost preview), Playhead theo dõi vị trí phát, Zoom in/out |
| **Workspace & Productivity** | Chỉ có lịch sử phiên | **Personal Workspace**: Dấu trang (Bookmarks) theo giây, Danh sách câu đã lưu (Saved Phrases), Xuất file JSON/TXT, Tiếp tục xem dở video |
| **Discoverability & Shortcuts** | Bảng phím tắt cơ bản | **Command Palette (`Ctrl+K`)** thao tác nhanh toàn ứng dụng, bảng phím tắt nâng cao mở rộng đầy đủ phím tắt media |
| **Thiết kế & Tương tác** | Giao diện Light-first đẹp | Giữ nguyên bản sắc Light-first cao cấp, bổ sung micro-interactions, smooth hover bars, feedback toast rõ ràng, không giật lag |

---

## 2. CÁC TÍNH NĂNG V5 ĐƯỢC GIỮ LẠI & BẢO TOÀN

1. **Light/Dark/System Theme**: Giữ nguyên hệ thống design tokens HSL và chuyển đổi mượt mà.
2. **Translation Pipeline & Engine**: Giữ nguyên pipeline FasterWhisper/WhisperX, Gemini/Google/Lara/iFlytek context-aware batching.
3. **AI Dubbing Studio**: Giữ nguyên engine Edge TTS, Voice card preview, mixing background-only và AI stem separation.
4. **Realtime Livestreaming**: Giữ nguyên WebSocket architecture, Audio RMS visualizer, server-source vs browser-source.
5. **History & Soft-delete Trash**: Giữ nguyên cơ chế thùng rác hai chiều, restore không mất dữ liệu.
6. **MP4 Video Export**: Giữ nguyên custom libass/FFmpeg styler với 6 preset (Classic Cinema, Clean Minimal, YouTube, Creator Bold, Bilingual, Shorts).
7. **Frontend Selection Contract**: Bảo toàn 100% thứ tự contract trong `selectJob` (`tests/test_frontend_contract.py`).

---

## 3. CHI TIẾT CÁC TÍNH NĂNG V6 ĐÃ TRIỂN KHAI THẬT (NO PLACEHOLDERS)

### 3.1. Interactive Bilingual Player V2
- **Cinema Mode (`[C]` hoặc click nút Cinema)**:
  - Tự động thay đổi layout thành chế độ xem tập trung toàn cảnh trong ứng dụng mà không cần full màn hình OS.
  - Mở rộng khung video và timeline, thu gọn thanh kỹ thuật, không làm mất vị trí phát hoặc reset player.
- **4 Chế độ hiển thị phụ đề tức thì (`#select-subtitle-view-mode`)**:
  - `Song ngữ (Bilingual)`: Hiển thị cả câu gốc và tiếng Việt.
  - `Chỉ tiếng Việt (Vietnamese)`: Ẩn dòng gốc trên video và transcript.
  - `Chỉ ngôn ngữ gốc (Original)`: Phù hợp học ngoại ngữ.
  - `Ẩn phụ đề (Hidden)`: Ẩn hoàn toàn overlay để xem hình ảnh video nguyên bản.
  - Chuyển đổi tức thì (DOM-level) không tải lại video, tự động lưu preference vào `localStorage`.
- **Sentence Replay (`[R]` hoặc click nút "Nghe lại")**:
  - Tự động lấy mốc bắt đầu và kết thúc của câu hiện tại (`cue.start` & `cue.duration`), tua về đầu câu và phát lại.
- **A-B Loop Cluster (`[L]` hoặc click Set A / Set B / Lặp A-B / Xóa)**:
  - Cho phép người dùng đánh dấu điểm A và điểm B bằng thời gian thực tế của video.
  - Kiểm tra điều kiện `A < B`, hiển thị badge mốc thời gian dạng `A: 01:20 | B: 01:45`.
  - Trong luồng phát, khi video vượt quá điểm B sẽ tự động tua mượt về điểm A.
- **Playback Speed Selector**:
  - Hỗ trợ các mốc `0.75x`, `1.0x`, `1.25x`, `1.5x`, `2.0x`.
  - Hoạt động đồng bộ trên HTML5 video player và YouTube Iframe API.
- **Resume Playback Position Banner**:
  - Tự động lưu vị trí phát video mỗi 2.5 giây vào `localStorage`.
  - Khi người dùng mở lại phiên, hiển thị banner thanh lịch: *"Tiếp tục xem từ 04:32"* kèm nút *"Tiếp tục"* và nút đóng.

### 3.2. Word-Level Subtitle Interaction & Context Popover
- **Karaoke Highlight theo thời gian thực**:
  - Khi cơ sở dữ liệu có chứa word timestamps (`words_json` do Whisper cung cấp), giao diện tự động render từng từ thành `<span class="word-token">`.
  - Trong quá trình video chạy, từ đang được phát âm sẽ nhận class `.is-spoken` với hiệu ứng đổi màu nổi bật mượt mà, không giật scroll, không re-render DOM toàn câu.
  - Fallback an toàn: nếu chỉ có sentence timestamp, highlight toàn bộ câu hiện tại như thông thường.
- **Interactive Word Context Popover (`#word-context-popover`)**:
  - Khi click hoặc bôi đen một từ/cụm từ trong phụ đề gốc, popover xuất hiện ngay tại vị trí con trỏ.
  - Hiển thị từ đã chọn, câu chứa từ, nút "Sao chép từ" và nút "Lưu cụm từ".
- **Saved Phrases (Danh sách câu & cụm từ đã lưu)**:
  - Lưu trữ bền vững trong bảng `saved_phrases` qua API `POST /api/v1/saved-phrases`.
  - Quản lý tại subtab "Dấu trang & Câu đã lưu" bên dưới video.
  - Hỗ trợ click để tua tới mốc thời gian của câu, nút xóa và 2 nút xuất dữ liệu: **Xuất JSON** và **Xuất TXT**.

### 3.3. Subtitle Editor V4
- **Inline Editing trực tiếp trong danh sách phụ đề**:
  - Nhấp đúp vào câu phụ đề hoặc click nút "Sửa" trên thanh hover bar.
  - Mở form soạn thảo inline có textarea với phím tắt `Ctrl + Enter` để Lưu và `Escape` để Hủy.
  - Hiển thị badge `is-manual` phân biệt các câu đã được can thiệp thủ công.
- **Lịch sử Undo / Redo đa cấp (`Ctrl+Z` / `Ctrl+Y`)**:
  - Theo dõi mọi thay đổi: sửa nội dung, thay đổi mốc thời gian (timing), tách câu, gộp câu.
  - Cho phép hoàn tác và làm lại chính xác cả trên giao diện và gọi cập nhật đồng bộ xuống SQLite database.
- **Tách câu (Split Cue)**:
  - Cho phép tách một câu dài thành 2 câu phụ đề riêng biệt tại mốc thời gian được chỉ định.
  - Thuật toán chuyển đổi an toàn hai bước dùng ID âm (`UPDATE ... SET cue_index = -cue_index`) loại bỏ hoàn toàn nguy cơ đụng độ Primary Key trong SQLite.
- **Gộp câu (Merge Cue)**:
  - Gộp 2 câu liền kề thành 1 câu, tự động tính toán lại tổng thời lượng và dịch chuyển chỉ số các câu phía sau.
- **So sánh bản dịch AI (Translation Comparison Modal)**:
  - Nút "Dịch lại" trên thanh công cụ của mỗi câu gửi yêu cầu tới endpoint `POST /api/v1/jobs/{job_id}/cues/{cue_index}/retranslate`.
  - Mở modal so sánh 3 cột: Bản gốc, Bản dịch hiện tại và Bản dịch đề xuất mới của AI.
  - Người dùng có thể bấm "Giữ bản hiện tại" hoặc "Áp dụng bản dịch mới" để cập nhật ngay lập tức.

### 3.4. Visual Subtitle Timeline
- **Thanh Timeline trực quan phía dưới Video Player**:
  - Thước đo thời gian (Time Ruler) hiển thị các mốc giây/phút tự động chia theo tổng thời lượng video.
  - Cue blocks thể hiện trực quan độ dài và vị trí từng câu phụ đề theo tỷ lệ phần trăm.
  - Khối câu đang phát tự động sáng đèn đồng bộ với video.
  - Kéo mép trái (start) hoặc mép phải (end) của khối câu để điều chỉnh timing trực tiếp, có ghost preview và tự động lưu vào SQLite qua `PUT /api/v1/jobs/{job_id}/cues/{cue_index}/timing`.
  - Thanh Playhead chỉ vị trí phát hiện tại di chuyển mượt mà theo `currentTime`.
  - Các nút phóng to (`+`), thu nhỏ (`−`) và nút ẩn/hiện Timeline.

### 3.5. Bookmarks & Personal Workspace
- **Bookmarks CRUD**:
  - Nút "+ Dấu trang" trên thanh điều khiển player hoặc phím tắt cho phép đánh dấu ngay giây hiện tại của video với nhãn tùy chọn và ghi chú.
  - Dữ liệu lưu trong bảng SQLite `bookmarks`, xem lại và click để tua ngay tại subtab "Dấu trang & Câu đã lưu".

### 3.6. Command Palette (`Ctrl+K`) & Keyboard Shortcuts
- **Command Palette (`Ctrl+K`)**:
  - Gõ từ khóa để chuyển nhanh giữa các chế độ Cinema, Song ngữ, Tiếng Việt, Lặp A-B, Mở Style Studio, Mở Dấu trang, Chuyển sang Lịch sử, Livestream,...
- **Shortcuts Modal**:
  - Cập nhật đầy đủ phím tắt V6: `Space` (Play/Pause), `ArrowLeft/Right` (Seek -/+ 5s), `R` (Replay), `L` (A-B Loop), `C` (Cinema mode), `Ctrl+Z` (Undo), `Ctrl+Y` (Redo), `Ctrl+K` (Command Palette), `?` (Trợ giúp phím tắt).

---

## 4. DANH SÁCH FILE THAY ĐỔI & BỔ SUNG

### 4.1. Backend & Data Models
- **`app/models.py`**:
  - Thêm `CueTimingUpdateRequest`: validate `start >= 0`, `duration > 0`.
  - Thêm `CueSplitRequest`: validate `split_time >= 0`, các trường text có giá trị mặc định để hỗ trợ auto-split thông minh.
  - Thêm `CueRetranslateResponse`: trả về bản dịch hiện tại và bản dịch mới đề xuất.
  - Thêm `BookmarkCreateRequest`: tạo dấu trang với timestamp, label, note.
  - Thêm `SavedPhraseCreateRequest`: tạo câu đã lưu với source_text, translated_text, timestamp, note.
- **`app/migrations.py`**:
  - Nâng cấp `SCHEMA_VERSION = 4`.
  - Bổ sung bảng `bookmarks` (`id`, `job_id`, `timestamp`, `label`, `note`, `created_at`).
  - Bổ sung bảng `saved_phrases` (`id`, `job_id`, `source_text`, `translated_text`, `timestamp`, `note`, `created_at`).
- **`app/storage.py`**:
  - Thêm `update_cue_timing()`.
  - Thêm `split_cue()` với thuật toán chuyển đổi ID âm chống đụng độ khóa chính và tự động ngắt câu nếu không truyền text.
  - Thêm `merge_cues()` gộp mốc thời gian và nội dung.
  - Thêm `get_bookmarks()`, `add_bookmark()`, `delete_bookmark()`.
  - Thêm `get_saved_phrases()`, `add_saved_phrase()`, `delete_saved_phrase()`.
  - Nâng cấp `get_cues()` tự động parse cột `words_json` thành `words` array.
- **`app/main.py`**:
  - `PUT /api/v1/jobs/{job_id}/cues/{cue_index}/timing`
  - `POST /api/v1/jobs/{job_id}/cues/{cue_index}/split`
  - `POST /api/v1/jobs/{job_id}/cues/{cue_index}/merge`
  - `POST /api/v1/jobs/{job_id}/cues/{cue_index}/retranslate`
  - `GET /api/v1/jobs/{job_id}/bookmarks` & `POST ...` & `DELETE .../{bookmark_id}`
  - `GET /api/v1/saved-phrases` & `POST ...` & `DELETE .../{phrase_id}`

### 4.2. Frontend & UI
- **`app/static/index.html`**:
  - Thêm `#resume-playback-banner` trên video player.
  - Thêm `.player-interactive-toolbar`: `#btn-cinema-mode`, `#select-subtitle-view-mode`, `#select-playback-speed`, `#btn-replay-cue`, cụm A-B loop (`#btn-loop-set-a`, `#btn-loop-set-b`, `#btn-loop-toggle`, `#btn-loop-clear`, `#ab-loop-badge`), `#btn-add-bookmark`.
  - Thêm `#visual-subtitle-timeline`: `#timeline-ruler`, `#timeline-track`, `#timeline-playhead`, `#timeline-time-display`, `#btn-timeline-zoom-in`, `#btn-timeline-zoom-out`, `#btn-toggle-timeline`.
  - Thêm subtab `#subtab-saved-btn` và `#saved-tab-panel` chứa `#bookmark-list`, `#saved-phrase-list`, nút xuất JSON/TXT.
  - Thêm nút Undo/Redo `#btn-undo-edit`, `#btn-redo-edit` trên thanh công cụ phụ đề.
  - Thêm `#word-context-popover` cho word-level interaction.
  - Thêm `#modal-translation-compare` cho so sánh bản dịch AI.
  - Thêm `#command-palette-modal` (`Ctrl+K`).
  - Cập nhật bảng phím tắt `#shortcuts-modal`.
- **`app/static/styles.css`**:
  - Định dạng Cinema mode: `body.cinema-mode` với bố cục full-width tập trung.
  - Styling thanh công cụ `.player-interactive-toolbar`, loop badge, speed selector.
  - Styling `#visual-subtitle-timeline`: ruler marks, cue blocks, drag handles, playhead.
  - Styling word tokens `.word-token` và karaoke `.word-token.is-spoken`.
  - Styling form sửa trực tiếp `.inline-cue-editor`.
  - Styling subtab danh sách dấu trang & câu đã lưu `.saved-item-card`.
  - Styling modal so sánh bản dịch và Command Palette.
- **`app/static/app.js`**:
  - Bổ sung state V6: `subtitleViewMode`, `isCinemaMode`, `playbackSpeed`, `loopA`, `loopB`, `isLooping`, `undoStack`, `redoStack`, `timelineZoom`, `bookmarks`, `savedPhrases`.
  - Bổ sung ánh xạ toàn bộ element ID mới vào `elements`.
  - Nâng cấp `syncSubtitle()` với kiểm tra A-B loop, lưu vị trí phát, cập nhật playhead, word karaoke highlight.
  - Nâng cấp `renderTranscript()` với word tokens, inline editing, hover action bar (Edit, Replay, Retranslate, Split, Merge, Bookmark, Copy).
  - Khối hàm V6 Interactive Engine đầy đủ với xử lý phím tắt toàn cục và khôi phục preferences.

### 4.3. Test Suite
- **`tests/test_v6_interactive.py`**:
  - 9 tests toàn diện cho cue timing, split/merge, bookmarks CRUD, saved phrases CRUD, retranslate API endpoint, validation 422/400, và words_json deserialization.

---

## 5. KẾT QUẢ KIỂM THỬ AUTOMATION & BROWSER E2E

### 5.1. Pytest Suite Kết Quả: 82/82 Tests Passed (100%)
```bash
============================= test session starts =============================
platform win32 -- Python 3.14.0, pytest-8.4.2, pluggy-1.6.0
rootdir: D:\ReactJS\tool-translation
plugins: anyio-4.14.2
collected 82 items

tests\test_dubbing.py .....                                              [  6%]
tests\test_frontend_contract.py .                                        [  7%]
tests\test_jobs.py .....                                                 [ 13%]
tests\test_live_stream_error.py .                                        [ 14%]
tests\test_persistence.py .........                                      [ 25%]
tests\test_realtime.py ......                                            [ 32%]
tests\test_subtitles.py ....                                             [ 37%]
tests\test_transcription.py ......                                       [ 45%]
tests\test_translation.py ........                                       [ 54%]
tests\test_translation_units.py ....                                     [ 59%]
tests\test_upgrade_v2.py ..............                                  [ 76%]
tests\test_utils.py ........                                             [ 86%]
tests\test_v5_features.py ..                                             [ 89%]
tests\test_v6_interactive.py .........                                   [100%]

======================= 82 passed, 1 warning in 19.94s ========================
```

### 5.2. Kết Quả Kiểm Thử Thực Tế Trong Trình Duyệt (Browser Subagent)
- **Home View**: Giao diện Light theme mở ra nhanh chóng, font chữ Inter/Roboto sắc nét, thanh navbar mượt mà.
- **Video Workspace & Interactive Toolbar**:
  - Kiểm tra và click nút Cinema Mode: Video phóng lớn toàn cảnh, sidebar thu gọn sang chế độ xem tập trung không giật lag.
  - Kiểm tra nút bật/tắt Cinema: Chuyển đổi trạng thái hai chiều trơn tru.
  - Kiểm tra Subtitle View Mode: Thay đổi giữa Song ngữ, Tiếng Việt, Ngôn ngữ gốc ngay tức thì.
  - Kiểm tra A-B Loop & Replay: Các nút hiển thị sắc nét, loop badge cập nhật mốc thời gian rõ ràng.
- **Visual Subtitle Timeline**:
  - Thước đo thời gian Time ruler hiển thị mốc giây/phút cân đối.
  - Các khối phụ đề (cue blocks) hiển thị đúng tỉ lệ, click để tua hoạt động chuẩn xác.
  - Nút Zoom In (`+`) và Zoom Out (`−`) hoạt động mượt mà.
- **Workspace Subtab "Dấu trang & Đã lưu"**:
  - Mở subtab thành công, hiển thị 2 cột Bookmarks và Saved Phrases cùng nút "Xuất JSON" và "Xuất TXT".
- **Shortcuts Modal**:
  - Nhấn nút phím tắt: Modal hiển thị đầy đủ danh mục phím tắt V6 (`Space`, `ArrowLeft/Right`, `R`, `L`, `C`, `Ctrl+Z`, `Ctrl+Y`, `Ctrl+K`, `?`).
- **Command Palette (`Ctrl+K`)**:
  - Nhấn tổ hợp phím `Ctrl+K`: Modal Command Palette mở ra lập tức, cho phép gõ tìm kiếm và chạy các lệnh tiện ích.

---

## 6. DANH SÁCH ẢNH CHỤP KIỂM CHỨNG (SCREENSHOTS)

Các ảnh chụp màn hình kiểm thử thực tế được lưu tại thư mục artifacts:
1. **Home Overview**: `home_page_1791994092176.png`
2. **Video Workspace**: `video_workspace_1791994102610.png`
3. **Player Interactive Toolbar & Timeline**: `player_toolbar_timeline_1791994108745.png`
4. **Cinema Mode Active**: `cinema_mode_on_1791994124150.png`
5. **Cinema Mode Deactivated**: `cinema_mode_off_1791994141113.png`
6. **Workspace Subtab Saved & Bookmarks**: `saved_tab_panel_1791994237076.png`
7. **Shortcuts & Guide Modal**: `shortcuts_modal_1791994269839.png`
8. **Command Palette (`Ctrl+K`)**: `command_palette_1791994295064.png`
9. **Browser Session Recording Video**: `v6_interactive_verification_1791994082944.webp`

---

## 7. KẾT LUẬN & HƯỚNG DẪN KHỞI CHẠY

VietSub Flow V6 đã hoàn thành xuất sắc toàn bộ các mục tiêu cốt lõi:
- **WATCH**: Video player tương tác cao, Cinema mode, kiểm soát tốc độ, khôi phục vị trí xem dở.
- **UNDERSTAND**: Chuyển đổi 4 chế độ phụ đề song ngữ tức thì, word-level popover tra cứu ngữ cảnh, nghe lại từng câu.
- **INTERACT**: Vòng lặp A-B loop, đánh dấu đoạn hay (Bookmarks), lưu trữ cụm từ tâm đắc và xuất dữ liệu.
- **CREATE**: Visual timeline có thể kéo chỉnh timing, biên tập trực tiếp trong câu với Undo/Redo đa cấp, chia tách/gộp câu và AI Translation Compare.

### Lệnh khởi chạy ứng dụng:
```powershell
.\start.ps1
```
Ứng dụng sẽ hoạt động tại: **`http://127.0.0.1:8000`**
