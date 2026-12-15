# Ảnh hưởng khi merge nhánh Bản gốc/OCR vào `main`: mất OCR First-Class Lite

> Tài liệu lịch sử. Các nhận xét về thiếu giới hạn OCR bên dưới áp dụng đến bf5302e. Xem [chính sách hiện tại](OCR-RESOURCES.md).

Tài liệu này chỉ PHÂN TÍCH. Không khôi phục, không xoá gì. Quyết định thuộc về chủ dự án.

Phạm vi: nhánh `aedd/bangoc-ocr*` tại `242acd6` so với `main` = `6daf132`
("Merge OCR First-Class Lite (aedd/ocr-lite 8dd5096) into main").
`git merge-base main 242acd6` = `6daf132`, tức `main` là tổ tiên trực tiếp: merge sẽ là **fast-forward**,
không có xung đột nào để cảnh báo. Mọi thứ nhánh đã xoá sẽ biến mất khỏi `main` một cách im lặng.

## 1. Việc xoá đến từ đâu

Hai commit của chính chủ dự án (15/12/2026), nằm trên nhánh này trước phần Bản gốc:

| Commit | Nội dung |
|---|---|
| `08df362` Switch all OCR off in the product | "OCR is out of the product's scope": tắt OCR mặc định (`CONTRACTDIFF_OCR_ENABLED=1` mới bật), ẩn tab PDF Scan/OCR. Code và test vẫn giữ. |
| `a276c56` Remove OCR from the product | Xoá pipeline OCR, phiên OCR First-Class Lite, route API, schema, tab giao diện và test. PDF chỉ dùng lớp chữ; trang ảnh vẫn có cảnh báo `DIGITAL_IMAGE_PAGES` / `EMPTY_OR_SCANNED_PAGE`. Bỏ numpy, opencv. |

Sau đó nhánh này THÊM LẠI một OCR khác, nhỏ hơn: `app/extractors/ocr_lite` chạy bên trong
`/api/v1/comparisons/structured/pdf` (commit `8533870` trở đi), **bật mặc định** (`CONTRACTDIFF_OCR=1`).
Đây là điểm cần chủ dự án xác nhận (câu hỏi Q1).

## 2. Những gì mất khi merge

`git diff --stat 6daf132 242acd6 --diff-filter=D`: 87 tệp, 46.192 dòng.

| Nhóm | Tệp | Dòng | Nội dung chính |
|---|---|---|---|
| Backend `app/` | 28 | 18.768 | `app/api/routes/scan_ocr.py` (10 route phiên OCR), `app/core/scan_ocr_{config,handoff,jobs,worker}.py` (worker cô lập: giới hạn RSS, kích thước tệp ra, pdeathsig, tmpfs riêng, khoá), `app/extractors/ocr/*` (render, tiền xử lý, Tesseract, phát hiện bảng TAB/PIPE, cụm quan trọng, xác minh, hình học), `app/extractors/ocr_bridge.py`, `app/schemas/scan_ocr.py`, `app/services/scan_ocr_{service,compare,review,storage}.py` |
| Route | – | – | `POST /api/v1/comparisons/structured/ocr` (so sánh hai phiên OCR/số đã duyệt), `POST/GET/DELETE /ocr/sessions…`, `PUT …/selection`, `POST …/pages/{page}/preview`, `GET …/image`, `POST …/recognize`, `GET …/pages/{page}`, `PUT …/review`, `POST …/operations/{id}/cancel` |
| Frontend `src/` | 28 | 8.103 | Tab OCR, nhập ảnh JPG/PNG nhiều trang → PDF trong trình duyệt (`imagePdf.ts`, `ocrImageStaging.ts`, `OcrImageOrderList`), không gian duyệt OCR, sửa dòng, nguồn gốc (provenance) từng từ, xuất bằng chứng OCR (`ocrExport.ts`) |
| Frontend `scripts/` | 3 | 1.194 | `ocr-browser-check.cjs`, `ocr-browser-mock.cjs`, `generate-sample-image-pdf.mjs` |
| Test backend | 15 tệp `test_*.py` + 2 wrapper + fixtures | 18.103 | 364 hàm test: `test_scan_ocr_containment.py` (64, cô lập tiến trình), `test_scan_ocr_handoff.py` (54), `test_ocr_pipeline.py` (43), `test_scan_ocr_storage.py` (37), `test_scan_ocr_review_fixes.py` (34), `test_ocr_api.py` (30), `test_scan_ocr_lifecycle.py` (25), `test_scan_ocr_compare.py` (18), … |
| Test frontend | 8 tệp `*.test.*` | 3.895 | `ocrImageUpload` (1.445 dòng), `imagePdf`, `ocrWorkspace`, `ocrReview`, `ocrScope`, `ocrResults`, `ocrProvenance`, `ocrEvidenceDrawer` |
| Tài liệu | 1 | 24 | `docs/OCR-LITE.md` |

Ngoài các tệp bị xoá hẳn, test trong tệp còn giữ cũng bị cắt (`--diff-filter=M`):
- `tests/test_number_safety.py`: −128 dòng, 2 test (42 → 40 test), xem mục 3.
- `tests/test_text_mapping.py`: −68 dòng, 1 test (`test_non_bmp_and_nfc_reviewed_spans_align_with_page_locations`).
- `tests/test_pdf_streaming_limit.py`: bỏ phần "route OCR hàng xóm trả 404".
- `frontend/src/report.test.ts`: −8 test về báo cáo có phạm vi OCR, bằng chứng OCR quan trọng, giới hạn byte.
- `requirements.txt`: `opencv-python-headless` bị bỏ (numpy được thêm lại cho ocr_lite).

Chức năng người dùng mất hẳn, không có thay thế trong luồng hiện tại:
1. Nhập ảnh JPG/PNG (nhiều ảnh, sắp xếp trang) — luồng hiện tại chỉ nhận PDF.
2. Phiên OCR từng trang: chạy/thử lại/huỷ, chọn phạm vi trang, chọn ngôn ngữ vie/eng/vie+eng.
3. Bảng OCR cơ bản (TAB/PIPE) và cảnh báo `TABLE_REQUIRES_MANUAL_REVIEW`.
4. So sánh hai phiên đã duyệt qua `/structured/ocr`; xuất báo cáo kèm nguồn gốc OCR.
5. Cô lập tiến trình OCR mức cao (giới hạn RSS/kích thước tệp ra, tmpfs riêng, chống tiến trình mồ côi).

## 3. Test an toàn số liệu bị xoá có còn được phủ không

Hai test bị xoá khỏi `tests/test_number_safety.py` đều gọi `app.services.scan_ocr_review` (đã bị xoá),
nên KHÔNG thể giữ nguyên. 40 test còn lại của tệp (trích xuất tiền/ngày/%, rào ngữ cảnh, giá trị giống
nhau viết khác nhau, thay đổi số luôn hiện) vẫn chạy và áp dụng cho mọi văn bản, kể cả chữ OCR sau khi
đưa vào so sánh. Phần riêng cho OCR thì không còn test nào trước khi có tệp mới dưới đây.

Đã viết `tests/test_number_safety_current.py`. Trên mã `242acd6`: 40 pass, 7 xfail. Trên backend của agent A (`aedd/bangoc-ocr-fix-a` @ `50773da`): 40 pass, 4 xfail, 3 xpass.

| Thuộc tính của test cũ | Tương đương trong luồng hiện tại | Kết quả |
|---|---|---|
| Nhận ra số trần, tiền, %, ngày, phủ định trong chữ OCR | `service.CRITICAL` qua `review_flags`: một từ quan trọng đọc với độ tin cậy < 0,90 làm dòng bị đánh dấu; từ thường thì không | Phủ: số trần, `(500)`, `0`, `1.500.000`, `VNĐ`, `250.000đ`, `10%`, ngày, `không/chưa/chẳng/cấm/trừ` |
| | `miễn`, `not`, `without`, `void` | **Thiếu** (xfail strict): không nằm trong `CRITICAL`. Sau khi A sửa, `miễn` nằm trong danh sách cấm `ocr_variant` nhưng vẫn không làm dòng bị đánh dấu |
| Bảng (TAB/PIPE) và Unicode ngoài BMP | Dòng có tab và emoji không làm lệch từ với độ tin cậy | Phủ |
| Cảnh báo gốc còn sau khi người dùng xoá hết số | Dòng sửa giữ `ocr_text` gốc, `corrected: true`; kết quả vẫn `needs_review` và có `OCR_PAGES:*` sau khi sửa; số bị xoá vẫn hiện là thay đổi | Phủ (API với OCR giả lập) |
| Thay đổi số không bị coi là lỗi OCR | `looks_like_misreading` = False cho tiền, ngày, %, thời hạn, phủ định | Phủ |
| | `1,5%` → `15%`, `1.500` → `1500`, `10%` → `1,0%` | **Lỗi ở `242acd6`** (xfail không strict): chữ số giống nhau sau khi bỏ dấu phân cách nên bị xếp `ocr_variant`. Quy tắc chặt của A sửa lỗi này (XPASS) |
| Giới hạn 4.096 cụm quan trọng | `MAX_CORRECTION_CHARS` = 4.000, `MAX_CORRECTIONS` = 5.000: dòng 4.500 số bị từ chối (400 `INVALID_OCR_CORRECTIONS`, không crash); kiểm tra dòng 20.000 số chạy tuyến tính | Phủ |
| (test_text_mapping) offset code point với chữ ngoài BMP và NFD | Thay đổi số trên dòng OCR có emoji/𠀀 và chữ NFD cắt đúng `100→200`, `42→43`; chữ OCR được chuẩn hoá NFC | Phủ |

Sau khi merge A, nên bỏ marker xfail của `test_moved_decimal_separator_is_a_real_edit` để test này thành test thường. Marker của nhóm `miễn`/tiếng Anh là `strict=True`: nếu ai đó thêm các từ này vào `CRITICAL`, test sẽ báo để bỏ marker.

Ngoài phạm vi số liệu, phần lớn 364 test backend bị xoá kiểm tra hệ thống phiên/cô lập không còn tồn tại,
nên không có gì tương đương để viết. Khoảng trống đáng chú ý cho luồng hiện tại (chưa có test, chưa sửa):
- Runner `ocr_lite` render trang theo cropbox × DPI mà không giới hạn số điểm ảnh hay bộ nhớ
  (không `RLIMIT_AS`), chỉ có timeout trang/tổng và số trang tối đa. Worker so sánh thì có giới hạn
  768 MiB RSS; runner OCR chạy TRƯỚC worker nên không được giới hạn đó bảo vệ. Trang PDF rất lớn có thể
  làm tiến trình con dùng nhiều GB RAM.
- Khi OCR hỏng cho cả một bên, `run_ocr_stage` trả `[]` cho bên đó và kết quả có thể "sạch"
  (đang được sửa theo CONTRACT §1).

## 4. Câu hỏi cho chủ dự án

1. `08df362`/`a276c56` ghi "OCR is out of the product's scope". Nhánh này lại bật OCR mặc định
   (`CONTRACTDIFF_OCR=1`). Phạm vi sản phẩm hiện tại là gì: OCR bật mặc định, tắt mặc định (như `08df362`),
   hay chỉ trong chế độ thử nghiệm?
2. Có chấp nhận mất OCR First-Class Lite (nhập ảnh, phiên duyệt từng trang, `/structured/ocr`, bảng OCR,
   xuất bằng chứng OCR) khi merge không? Nếu cần giữ, nên giữ ở nhánh riêng (ví dụ tag `6daf132`) thay vì
   khôi phục vào nhánh này.
3. Nhập ảnh JPG/PNG có còn là yêu cầu không? Luồng hiện tại chỉ nhận PDF.
4. Có cần giới hạn bộ nhớ/số điểm ảnh cho runner `ocr_lite` trước khi merge (mục 3) không?
5. Có cần thêm `miễn` và phủ định tiếng Anh vào `CRITICAL` không (văn bản chủ yếu tiếng Việt)?
6. `CHANGELOG.md` ở `242acd6` (mục Unreleased, từ `a276c56`) ghi "Remove OCR, scan intake…" và
   `README.md` không nhắc OCR, trong khi nhánh đã thêm lại OCR trong `/structured/pdf`. Cần sửa CHANGELOG/README
   cho khớp trước khi merge (ai viết, và viết theo quyết định ở câu 1).

## 5. Lệnh kiểm tra lại

```bash
git merge-base main aedd/bangoc-ocr-fix          # 6daf132 -> fast-forward
git diff --stat 6daf132 242acd6 --diff-filter=D   # 87 tệp bị xoá
git diff 6daf132 242acd6 -- tests/test_number_safety.py tests/test_text_mapping.py
.venv/bin/python -m pytest -q tests/test_number_safety_current.py
```
