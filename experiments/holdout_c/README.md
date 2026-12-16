# Tập kiểm tra độc lập niêm phong `holdout-c`

Tập kiểm tra độc lập mới dùng để chấm cuối hệ thống so sánh bản scan tiếng Việt (đặc biệt tài liệu có bảng), hoàn toàn tách nguồn với các tập trước đó (`experiments/cell_ocr/build_holdout.py`, `build_faint_holdout.py`, `experiments/independent/generate.py`, `experiments/generalization/`).

## Cấu trúc tập dữ liệu

- **Tổng cộng**: 20 cặp trang (40 tệp PDF bản quét + `answer.json` + `SHA256SUMS`), trong đó **17 cặp chứa bảng** (kẻ đậm, kẻ mờ, ô gộp, kẻ cột BCTC) và **3 cặp văn bản pháp luật**.
- **10 cặp giống hệt nội dung** (`category: "unchanged"`):
  - 8 cặp lấy từ trang PDF quét thật công khai trên các cổng `.gov.vn` / `chinhphu.vn` (BCTC Hải Phòng, BCTC kiểm toán Nghệ An, Luật 140/2025/QH15 bảng ô gộp, Thông tư 17/2024/TT-BTC, Nghị định 340/2025/NĐ-CP).
  - 2 cặp từ bảng PDF gốc chữ công khai (Tổng cục Thống kê, Đơn giá nhân công Hải Phòng) raster hoá khác nhau — vừa đo FP vừa có bản chép tham chiếu đo CER.
  - Biến thiên raster giữa bản `old` và `new`: DPI 155–280, chất lượng JPEG 62–90, độ nghiêng ±0,30°–0,55°, nhiễu Gaussian nhẹ, chỉnh đậm/nhạt (độ tương phản/độ sáng).
- **10 cặp có thay đổi đã biết** (`category: "changed"`, **35 thay đổi** có nhãn đáp án):
  - 8 cặp chỉnh trực tiếp lớp chữ trên các trang PDF công khai thật (dự toán Gia Lai, dự toán Hải Phòng, dự toán Tổng cục Thống kê, đơn giá nhân công Hà Tĩnh, 111/VBHN-VPQH) bằng xoá lớp chữ không đè đường kẻ (`fill=None`, `graphics=0`), vẽ lại bằng font Liberation Serif tương đương cỡ/kiểu chữ rồi raster hoá.
  - 2 cặp bảng kiểm soát tiếng Việt có ô gộp (1 kẻ mờ, 1 kẻ đậm) bao phủ đầy đủ ký hiệu tiền (`€`, `$`, `₫`) và các mẫu lỗi quan trọng (`12.500.000→125.000.000`, `42.135→42.185`, `-92,6→92,6`, `1,5%→15%`, `thuê→thuế`, `lãi→lại`, thêm `"không"`, `60→90 ngày`).
  - Phân bố 35 thay đổi theo nhãn: `amount` (11), `diacritic` (6), `sign` (5), `rate` (4), `date_term` (4), `negation` (3), `currency` (2).
  - Cả 10 cặp có thay đổi đều có bản chép tham chiếu để đo CER (tổng 24/40 mặt trang có tham chiếu CER).

## Tái sinh và kiểm tra niêm phong

```bash
experiments/ocr_bench/.venvs/bench/bin/python -m experiments.holdout_c.build \
    ~/cdv-shared/holdout-c --sources ~/cdv-shared/holdout-c-sources
cmp experiments/holdout_c/SHA256SUMS ~/cdv-shared/holdout-c/SHA256SUMS
```

Dữ liệu sinh ra để ngoài repo (`~/cdv-shared/holdout-c`). Bộ sinh xác định hoàn toàn theo seed cố định; sinh hai lần cho ra tập tệp trùng byte 100%.

## Chấm điểm bằng scorer v2 cố định (`bf5302e`)

Script `experiments/holdout_c/score.py` dùng `git archive` tách bản ứng viên và scorer v2 cố định tại `bf5302e`, kiểm tra dấu niêm phong `SHA256SUMS`, chạy OCR cục bộ với cache riêng và xuất `report.json` cùng `metrics.json` (Precision/Recall/F1, CER tổng và theo bảng/văn xuôi, TP/FP/FN, FP/trang, tỷ lệ cặp giống hệt sạch, độ chính xác từng nhóm trường quan trọng, độ chính xác ô lưới theo kiểu bảng, thời gian và RAM đỉnh tiến trình con):

```bash
.venv/bin/python -m experiments.holdout_c.score e79e982 ~/cdv-shared/holdout-c ~/cdv-shared/holdout-c-base
```

Định dạng `answer.json` + PDF `old`/`new` cũng tương thích trực tiếp với `experiments/cell_ocr/run.py --development`.

Các tệp nguồn đều là văn bản công khai trên cổng `.gov.vn` / `chinhphu.vn` (ghi rõ URL và SHA-256 trong `build.py`). Các bản chỉnh sửa chỉ phục vụ kiểm thử kỹ thuật và không phản ánh giá trị pháp lý hiện hành.
