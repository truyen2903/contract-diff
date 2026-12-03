# 09. Ma trận Hỗ trợ và Các Hạn chế Hiện tại (Limitations & Operational Boundaries)

> **Mục đích tài liệu:** Công bố minh bạch, trung thực toàn bộ phạm vi hỗ trợ, giới hạn thiết kế, tồn dư kỹ thuật đã biết và các nội dung chưa kiểm chứng (`NOT_VERIFIED`) để đưa vào Chương 6 (Hạn chế & Hướng phát triển) và trả lời phản biện hội đồng đồ án.  
> **Nguồn đối chiếu:** `README.md` (*Phases 1–7 Support Matrix & Operational Boundaries*), `.orchestration/known-issues.md`, `reviews/SEC15B-LINUX-NB1-claude.md` §5, `reviews/SEC15B-LINUX-R7-codex.md`, và `data/mission7-research-workflow.md`.

---

## 1. Ma trận Hỗ trợ (Support Matrix — Phases 1–7)

| Nhóm tính năng / Đầu vào | Mức hỗ trợ | Ranh giới vận hành & Hành vi thất bại an toàn |
|---|---|---|
| So sánh văn bản UTF-8 & PDF số một cột (`/api/v1/comparisons/*`) | **Hỗ trợ đầy đủ** | `<= 15 MiB`/tệp, `<= 100` trang, `<= 500.000` ký tự, `<= 200.000` ký tự giải mã/trang (`N-B2`), `<= 16` dấu tổ hợp/ký tự (`A-N7`). |
| Căn chỉnh có cấu trúc & `b3-v2` (`/structured/*`) | **Hỗ trợ đầy đủ** | `<= 3.000` nút, `<= 50.000` cặp (sau cắt tỉa `E1–E5`), `<= 2.000.000` index postings, `<= 5.000.000` score work, `<= 8 MiB` phản hồi nén. |
| Phục hồi quan hệ Stage 3 (`SPLIT`/`MERGE`/`M:N`/`CROSS_TYPE`) | **Hỗ trợ đầy đủ** | Nhóm `k <= 4`, ngân sách `500.000` (`RECOVERY_BUDGET_EXCEEDED` → `PARTIAL`); Luật 5 nguyên văn chặt chẽ (`I-M7-1`) bảo vệ dòng thành viên. |
| So sánh bảng biểu (`PIPE`, `TAB`, `PDF_GEOMETRY`) | **Hỗ trợ đầy đủ** | Ngân sách cách ly `<= 4.000` ô và `<= 2.048` thực thể bảng; sàn toàn dòng `I-M8-1` Phần 1; tràn ngân sách chỉ khoanh vùng bảng (`INCOMPLETE_BUDGET` + `CRITICAL`). |
| PDF scan / chỉ chứa ảnh / lỗi bảng mã font | **Hỗ trợ có điều kiện (Phát hiện an toàn)** | Phát `EMPTY_OR_SCANNED_PAGE` / `GARBLED_TEXT_ENCODING` + `needs_review=True`; **KHÔNG** thực hiện OCR. |
| Bảng bất quy tắc / ô gộp trực quan | **Hỗ trợ có điều kiện (Từ chối bảo thủ)** | Phát `REFUSED_IRREGULAR` + `TABLE_REQUIRES_MANUAL_REVIEW` và giữ nguyên sàn an toàn toàn dòng (`M8-3`). |
| Đầu vào diff đối kháng vượt trần bước (`F-16`) | **Hỗ trợ có điều kiện (Dự phòng thô an toàn)** | Kích hoạt `DIFF_SEGMENT_APPROXIMATED` + `needs_review=True` + sàn `HIGH` (`N4-1`) + `PARTIAL`; không bao giờ treo hay hạ rủi ro im lặng. |
| Hệ số ghép (`1 tỷ 500 triệu`), tiền tệ đứng trước (`$100`, `USD 100`), đơn vị trần, tiền/chu kỳ (`USD/tháng`), chữ số full-width | **Hỗ trợ có điều kiện (Qua lưới an toàn)** | Chưa chuẩn hóa thành thực thể `MONEY` đầy đủ (`KI-SCALE`, `KI-PREFIX-CUR`, `KI-FULLWIDTH`, `KI-MONEY-PERIOD`), nhưng được `change_guard` gắn `UNEXPLAINED_NUMBER_CHANGE` khi bị chỉnh sửa. |
| Tư vấn pháp lý, kết luận hiệu lực, hợp đồng Common Law (`CUAD`), PDF nhiều cột báo chí, chữ viết tay | **Ngoài phạm vi** | Không thuộc mục tiêu đồ án và không tuyên bố hỗ trợ. |

---

## 2. Các Hạn chế Ngữ nghĩa và Lưới an toàn (`change_guard` & B3)

1. **`A-N3` (Ngoài phạm vi `change_guard`):** Thay đổi đơn vị đo độc lập (`"ba ngày"` → `"ba tuần"`, `"5 mm"` → `"5 cm"`), đảo toán tử so sánh (`">5 tấn"` → `"<5 tấn"`), hoặc đảo từ ngoại lệ (`"bao gồm thuế"` → `"trừ thuế"`) mà **không kèm thay đổi số hay từ phủ định** không được `change_guard` phát hiện.
2. **`A-N5` (Chính sách `b3-v1` giữ nguyên):** Dòng `ADDED`/`DELETED` đơn lẻ cấp `CLAUSE`/`TABLE` nhận `review_priority = HIGH` (`CLAUSE_OR_TABLE_ADD_DELETE`) với `needs_review = False` ở dòng con, trong khi nút cha `ARTICLE` mang cảnh báo cấu trúc (`change_guard` chỉ chạy trên cặp dòng đã ghép có sửa đổi).
3. **`H6-6` (Đánh đổi báo động giả cho từ `"một"`/`"năm"`):** Xóa đơn lẻ một từ số mơ hồ không có ngữ cảnh đơn vị/chữ số đi kèm (`"giao năm hồ sơ gốc"` → `"giao hồ sơ gốc"`) được giữ im lặng để tránh bão báo động giả trên mạo từ tiếng Việt `"một"` (`"gửi một thông báo"` → `"gửi thông báo"`).
4. **`H6-4` & Ký tự zero-width trong dấu:** Dấu gạch ngang ASCII có khoảng trắng (`- 5 → 5`, không có `+`) được xử lý đối xứng với dấu liệt kê/khoảng `–` để tránh báo giả trong danh sách (dấu dính `-5` và `− 5`/`+ 5`/`± 5` luôn bật cảnh báo). Dạng chèn ký tự độ rộng 0 giữa dấu và chữ số (`-\u200b73`, `-\ufeff73`) chưa được hỗ trợ tách dấu.
5. **Đánh đổi có chủ đích của `DEC-SAFE-20261201`:** Việc sửa trực tiếp từ `"không"` bên trong danh từ ghép (`"đường hàng không"` → `"đường biển"`) sẽ bật bảo thủ `UNEXPLAINED_NEGATION_CHANGE` (`needs_review = True`, không nâng `review_priority`); ngược lại các cụm không bị sửa vẫn hoàn toàn im lặng.
6. **Ghi chú API & Bảng biểu:**
   - **`F-12` (`T-7`):** Cảnh báo trang PDF hiển thị đầy đủ trên giao diện React và báo cáo HTML, nhưng trường `result.warnings` cấp cao nhất của API giữ tương thích Phase B1/B2 bằng cách để cảnh báo trang trong `old_document.page_warnings` và `new_document.page_warnings`.
   - **`M8-3` & `N5-4`:** Đổi đơn vị tiền tệ chỉ ở ô tiêu đề (`(VND) → (USD)`) không kèm chữ số không tạo thực thể `MONEY`; trích xuất văn bản phẳng/pipe không thể nhìn thấy ô gộp trực quan nếu ô đó lấp đủ các cột (`<= 40%` ô rỗng), do đó bảng luôn giữ cảnh báo bảo thủ `TABLE_REQUIRES_MANUAL_REVIEW`.
   - **`INCOMPLETE_BUDGET` trên hợp đồng rất lớn (`2×94` trang):** Chạm trần `MAX_B3_TOKEN_OPERATIONS = 20.000` (không nới lỏng ngân sách) — hệ thống vẫn trả HTTP 200 kèm đủ diff B2 và gắn `UNASSESSED` minh bạch.

---

## 3. Các Hạn chế Bảo mật PDF, Hệ điều hành và Đa nền tảng

1. **Blocker đang mở `R7-1` trên nhánh Linux Gate (`aedd/sec15b-linux-gate` @ `3c9c10a`):**
   - Kiểm chứng độc lập của Codex R7 (`reviews/SEC15B-LINUX-R7-codex.md`) xác nhận qua tiêm lỗi bộ nhớ rằng nếu cả hai nhánh ghi failed-registry đều gặp `MemoryError` (hoặc `KeyboardInterrupt` xảy ra ở bước tạo weakref), lần gọi `release_worker()` thứ hai mất trạng thái failed và gọi lại `process.close()` rồi trả thành công giả. Tần suất thực tế là `NOT_VERIFIED`, nhưng nhánh này vẫn đang ở trạng thái `CHANGES_REQUIRED` và **chưa được hợp nhất**.
2. **Ranh giới containment trên Linux (`I-SB-4` §5 mục 4–6):**
   - `RLIMIT_DATA` (`768 MiB`) chỉ chặn đồng bộ bộ nhớ ảo ghi riêng (`VmData`); các vùng `MAP_SHARED`, `shmem` và trang ánh xạ tệp phụ thuộc `RLIMIT_AS` (`1.536 MiB`), watchdog `25 ms` `VmHWM` và kiểm tra trước khi gửi (có thể vọt nhẹ trong 1 chu kỳ `25 ms`).
   - Tham số hạt nhân `ignore_rlimit_data` nếu bật trên máy chủ triển khai sẽ hạ `RLIMIT_DATA` xuống mức khuyến nghị (đã kiểm tra máy Ubuntu thử nghiệm có `kernel_ignore_rlimit_data_set = false`).
   - Dư lượng cấu trúc `/XRef`, `/ObjStm` và `/ToUnicode` `bfrange` CMap được chặn bởi Layer A (trần RAM OS + timeout `30s`) thay vì Layer B/C.
3. **Khoảng trống kiểm chứng đa nền tảng (`NOT_VERIFIED`):**
   - Trên máy Ubuntu Linux, `5` ca kiểm thử riêng cho Windows bị bỏ qua (`skipped`); chạy thực thi nhánh `3c9c10a` trên Windows thật và trên các hệ POSIX khác Linux (FreeBSD/macOS) hiện ở trạng thái **`NOT_VERIFIED`** (nhánh non-Linux POSIX mới chỉ kiểm thử qua mô phỏng `freebsd14`).
4. **Kiểm toán CVE phụ thuộc ngoại tuyến & Cảnh báo thư viện:**
   - Chưa chạy được `pip-audit` (chưa cài trong `.venv` 74 gói) và `npm audit` (lỗi ngoại tuyến từ Mission #7) — cần thực hiện trên CI có mạng.
   - Ghi nhận nguyên văn cảnh báo `StarletteDeprecationWarning` (`Using httpx with starlette.testclient is deprecated; install httpx2 instead.`) khi chạy `pytest` trên Python `3.14.4` mà không tự ý nâng cấp phiên bản phụ thuộc đã chốt.

---

## 4. Hạn chế về Đánh giá Khoa học (Chưa thực hiện ở giai đoạn này)

1. **Chưa chạy lại tập Holdout Pilot v1 (`output/contractdiff-pilot-v1/`) trên AEDD M2–M9:** Tập Pilot v1 được giữ đóng băng 100% (`git diff 6dd3d8c -- output` = `0` byte) để tránh rò rỉ dữ liệu và đảm bảo tính khách quan cho bước đánh giá độc lập sau khi đóng Gate 6.
2. **Chưa hoàn tất bộ dữ liệu đánh giá khoa học độc lập (`8/7/15` họ hợp đồng, `data/mission7-research-workflow.md`):** Hiện tại các con số `aedd-dev-v2` (27 ca) và corpus `H3a8` (68 ca) là **tập phát triển kỹ thuật tổng hợp**, không dùng để tuyên bố Precision, Recall hay F1-score trên hợp đồng thực tế. Một đánh giá khoa học chính thức cùng nghiên cứu cắt bỏ (*Ablation Study*) sẽ được tiến hành ở giai đoạn tiếp theo sau khi đóng băng hoàn toàn hệ thống và hoàn tất gán nhãn độc lập nhiều người.
