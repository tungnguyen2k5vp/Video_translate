# Bộ dịch miễn phí và tự chuyển dự phòng

Kiểm tra ngày 08/11/2026. Dự án `D:\ReactJS\tool-translation`.

| Lựa chọn | Hạn mức/điều kiện | Vai trò trong web |
|---|---|---|
| [Gemini API](https://ai.google.dev/gemini-api/docs/pricing) | Flash-Lite có free tier; RPM/TPM/RPD theo tài khoản/model, không cam kết dung lượng cố định | Dịch có ngữ cảnh; cần `GEMINI_API_KEY`. Model mặc định đã đối chiếu tài liệu: `gemini-3.5-flash-lite` |
| [Groq](https://console.groq.com/docs/rate-limits) | Bảng free hiện liệt kê `qwen/qwen3.8-27b`: 30 RPM, 1.000 RPD, 8.000 TPM, 200.000 TPD. Hạn mức thực tế xem trong tài khoản | Dịch có ngữ cảnh, cần `GROQ_API_KEY`. Context cũng tiêu thụ token |
| [Azure Translator F0](https://www.microsoft.com/en-us/translator/business/faq/) | 2 triệu ký tự/tháng; F0 dừng khi hết hạn mức. Cần tạo resource F0 và key/region | Dự phòng API dịch tiêu chuẩn. Không nhận bộ nhớ hội thoại của LLM |
| [Lara](https://app.laratranslate.com/pricing) | Web Free 60.000 ký tự/tháng; API Free 10.000 ký tự/tháng, không phải cùng hạn mức | Giữ adapter đã có; cần access key ID/secret. Không lấy phiên đăng nhập web để gọi API |
| [NLLB-200](https://huggingface.co/facebook/nllb-200-distilled-600M) + [CTranslate2](https://github.com/OpenNMT/CTranslate2) | Chạy trên máy, không có hạn mức API. Model CC-BY-NC-4.0, thiên về câu đơn và nghiên cứu; không được quảng bá là model thương mại hoặc hiểu trọn hội thoại | Dự phòng cục bộ đã cài và chạy thật trên CUDA; chỉ dùng các thư viện đã có |
| [Argos Translate](https://github.com/argosopentech/argos-translate), [LibreTranslate](https://github.com/LibreTranslate/LibreTranslate) | Mã nguồn mở để tự host, vẫn cần máy và model; khả năng từng cặp ngôn ngữ phụ thuộc gói model | Đã khảo sát, chưa cài thêm vì trùng chức năng với engine cục bộ và phát sinh dependency/server |

Nguồn GitHub của NLLB: [fairseq/nllb](https://github.com/facebookresearch/fairseq/tree/nllb).
Model CT2 lấy từ [JustFrederik](https://huggingface.co/JustFrederik/nllb-200-distilled-600M-ct2-int8),
revision cố định `302d78f00e6fdb50a1064059df7c392b735e9d05`. Các file đã tải khoảng
642,5 MB; không cài PyTorch/Transformers hoặc một server LibreTranslate khác.

## Luồng thực tế

Chọn **Tự động · Có bộ dịch dự phòng** cho cả video và realtime. Mặc định:

`contextual → Gemini → Groq → Azure → Lara → iFlytek → local → Google đã xác minh`

Provider thiếu cấu hình, đang cooldown hoặc không hỗ trợ cặp ngôn ngữ được bỏ qua.
Không gọi thử mạng từ health. Google không được coi là dự phòng khỏe chỉ vì đã
cài thư viện; nếu có lựa chọn khác, Google phải có quan sát thành công trước đó.
Khi chỉ có Google, nó vẫn có thể thực hiện request đầu tiên.

- Lỗi 429 tôn trọng `Retry-After`, cách ly provider dùng chung giữa các job/session.
  Lỗi auth/config cách ly 300 giây; lỗi transient hoặc output sai cách ly 15 giây.
  Chuyển ngay phần còn thiếu sang provider tiếp theo, không ngủ chờ 30–60 giây trên câu đang dịch.
- Giữ thứ tự, timestamp, ID/sequence, ngữ cảnh gần nhất và thuật ngữ. LLM nhận
  cùng payload ngữ cảnh; local/Azure nhận câu nguồn và được ghi `context_used=false`.
- Giữ số lượng output, số và token thuật ngữ trước khi chấp nhận. Đây là kiểm tra
  cấu trúc, không phải chứng minh bản dịch đúng nghĩa. Lỗi ngữ nghĩa vẫn cần rà soát.
- Thành công một phần được giữ; không gửi lại unit đã hoàn tất khi đổi provider.
  Checkpoint và chỉnh sửa thủ công tiếp tục được bảo vệ. Cache ghi provider/model
  thực tế, tách theo cấu hình, ngữ cảnh và glossary. Cache của provider thấp hơn
  không thay thế provider ưu tiên đã hồi phục trong một công việc mới.
- Ngân sách gọi mạng mặc định 12 giây/batch video, 4 giây/câu realtime. LLM/Azure
  tự động có timeout mỗi call tối đa 6/2 giây; local vẫn được thử sau khi hết ngân sách mạng.
  Đây không phải bảo đảm deadline tổng: OS/DNS, SDK, xếp hàng local, load model,
  ASR và capture vẫn có thể tăng thời gian. GPU local lỗi sẽ thử CPU một lần.
- Khi tất cả lựa chọn lỗi hoặc output không đạt kiểm tra, giữ dữ liệu và báo lỗi;
  không giả lời gốc thành bản dịch, không cam kết không gián đoạn trong tình huống đó.
- Chọn riêng một provider sẽ giữ lựa chọn đó. Muốn tự chuyển phải chọn **Tự động**.

Model được warm khi chạy `start.ps1` để giảm lần chờ đầu tiên. Realtime còn giữ
ngữ cảnh 8 đoạn (LLM nhận 3 đoạn gần nhất); chưa có bộ nhớ dài suốt 2,5 giờ.
Nguyên tắc local là giữ đầy đủ các câu, không gửi cả đoạn dài vào model vốn học câu đơn.

## Dùng ngay và thêm API

Web hiện chạy local khi chưa có key. Điền khóa tại file `.env` ở thư mục gốc rồi
khởi động lại `start.ps1`; các khóa không đi xuống browser và `.env` đã nằm trong
`.gitignore`. Đăng ký đúng free tier ở phía nhà cung cấp; code không thể kiểm tra
gói tính phí của một API key và không tự đăng ký/nâng gói.

```dotenv
GEMINI_API_KEY=
GEMINI_MODEL=gemini-3.5-flash-lite
GROQ_API_KEY=
GROQ_MODEL=qwen/qwen3.8-27b
AZURE_TRANSLATOR_KEY=
AZURE_TRANSLATOR_REGION=
```

Model ID và hạn mức có thể đổi; chỉnh model trong `.env` theo console chính thức.
Với video tiếng Trung, chọn rõ ngôn ngữ nguồn **Tiếng Trung** nếu auto nhận sai;
đổi provider dịch không thể khôi phục lời đã bị ASR nghe sai.

## Kiểm chứng

- 149 pytest pass, một deprecation warning sẵn có; kiểm tra bổ sung sau chỉnh
  timeout/output: 46 pass. Có test 429/cooldown, output sai số/thuật ngữ,
  partial checkpoint, realtime giữ context/sequence/glossary và nâng chất lượng cache.
- Browser: 9 nhóm pass; không lỗi JavaScript hoặc tràn ngang trên mobile.
- Local chạy thật Trung/Anh → Việt; kiểm tra bằng
  `.venv\Scripts\python.exe scripts\check_translation_local.py`.
- Phiên đang lỗi `35404a93c3e54762a8f82adb5118b92d` đã tiếp tục từ transcript
  và hoàn tất **232/232 câu**, provider `local`. Dịch 13,471 giây; toàn lượt tiếp tục
  16,216 giây. Không bao gồm nhận dạng/tải video ban đầu; không suy rộng thành
  độ trễ realtime hay chất lượng của livestream tiếng Trung 2,5 giờ.
- Cloud adapters mới chưa có key để smoke dịch vụ thật. Failover cloud được test
  bằng phản hồi giả lập; local và hoàn tất job dùng inference thật.

Bằng chứng trong `benchmarks/provider-failover/`. Backup trước tiếp tục ở
`data/backups/provider-failover-before-20261108.sqlite3`. Không thay schema.
