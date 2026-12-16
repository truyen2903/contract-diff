# Kiểm thử OCR theo ô bảng

Cà Mau và Lai Châu trong tập vòng trước được dùng làm bộ phát triển. Lần chấm mới giữ riêng bốn tài liệu công khai đã đóng băng theo URL và checksum trong build_holdout.py. Chỉ tạo phiên bản raster khác nhau để đo FP trên các trang công khai giữ nguyên. Các cặp kiểm soát tổng hợp thêm thay đổi dấu âm, tiền tệ, số tiền và tỷ lệ ở vị trí ô đã biết. Chỉ chấm tập này sau khi chốt commit ứng viên. Phép thử trên tài liệu thật đo FP. Phép thử thay đổi có đáp án đo khả năng giữ thay đổi quan trọng.

## Chạy lại

```bash
experiments/ocr_bench/.venvs/bench/bin/python -m experiments.cell_ocr.build_holdout /tmp/cell-holdout --sources /tmp/cell-sources
cmp experiments/cell_ocr/holdout_SHA256SUMS /tmp/cell-holdout/SHA256SUMS
.venv/bin/python -m experiments.cell_ocr.run e1bb919 /tmp/cell-holdout /tmp/cells-base
.venv/bin/python -m experiments.cell_ocr.run SHA_UNG_VIEN /tmp/cell-holdout /tmp/cells-new
```

Sinh dữ liệu dùng mạng cho lần tải nguồn đầu tiên. Lượt chấm dùng git archive của ứng viên và scorer v2 ở bf5302e, cache riêng và Tesseract vie cục bộ trên CPU. Trên Linux có thể bọc lệnh chấm bằng `unshare --user --map-root-user --net`. Tệp report.json giữ các thay đổi cấp từ mà API hiển thị. metrics.json thêm FP trên trang, số trang thật sự qua đường OCR theo ô, TableDiff hoàn chỉnh và độ chính xác theo vị trí ô. Ô chính xác tính khi vùng OCR chứa tâm vị trí tham chiếu và chữ khớp toàn ô. Trang thiếu văn bản tham chiếu không tham gia mẫu số CER. Các trang nguồn có lớp chữ một phần có thể ảnh hưởng CER. Chưa có bản chép tay toàn bộ các trang scan công khai.

Các PDF nguồn được dẫn bằng URL. Dữ liệu chỉnh sửa dùng cho thử nghiệm và không đại diện giá trị đang có hiệu lực.
