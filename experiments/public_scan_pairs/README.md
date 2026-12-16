# Benchmark bổ sung từ bản quét công khai

Hai cặp dương lấy từ hai phiên bản chính thức của biểu phí thẩm định phòng cháy và chữa cháy. Mỗi cặp chứa hai dòng của bảng dự án, công trình. Tất cả **24 tỷ lệ thay đổi** được đọc trực tiếp từ hai bản quét và ghi theo nhóm công trình và ngưỡng tỷ đồng trong [manifest.json](manifest.json). Ví dụ, nhóm dân dụng và công nghiệp khác ở ngưỡng đến 15 tỷ đổi từ `0.00967` sang `0,00484`. Điều 7 của Thông tư 70/2025/TT-BTC nêu văn bản trước bị bãi bỏ. [Bản hợp nhất 52/VBHN-BTC, trang PDF 8](https://vbpq.mof.gov.vn/DKC.FileManagement/FileStorage/File/73261#page=8) · [Thông tư 70/2025/TT-BTC, trang PDF 7](https://datafiles.chinhphu.vn/cpp/files/vbpq/2025/7/70-btc.pdf#page=7)

Vị trí cắt là hộp `[trái, trên, phải, dưới]` theo pixel của bản dựng 90 dpi. Chỉ giữ bốn dòng số liệu trong mục 1, loại tiêu đề, ghi chú và các bảng ngoài phạm vi. Cắt theo hai dải giúp tránh một kết quả trùng cặp giá trị được tính cho hai trường có cùng giá trị cũ và mới. Cả hai nguồn có lớp ảnh. PDF đầu vào được dựng lại từ ảnh để loại lớp chữ OCR có sẵn. Nguồn công khai và hàm băm được cố định trong manifest. Số 52/VBHN-**BTC** ở đây là văn bản khác với 52/VBHN-**VPQH** trong bộ independent cũ. [Cổng Thông tin điện tử Chính phủ](https://vanban.chinhphu.vn/?classid=1&docid=214420&pageid=27160)

Hai đối chứng dùng cùng dải ảnh cũ. `identical` có hai tệp giống hệt từng byte. `derived` xoay 0,6° và nén JPEG chất lượng 50 ở một phía, với nội dung giống nhau. Hai đối chứng không phải hai lần quét độc lập. Không chèn thay đổi nội dung tổng hợp vào hai cặp dương. Đây là một bảng từ một dòng văn bản pháp quy, chưa đại diện cho các loại bảng hoặc hợp đồng khác.

## Tái hiện

Chạy từ gốc repo bằng môi trường ứng dụng có Pillow, pypdfium2 và Tesseract với gói ngôn ngữ `vie`. Khi sinh dữ liệu, script tải hai PDF chính thức và kiểm tra SHA-256. Để sinh ngoại tuyến, thêm `--sources DIR` với hai bản gốc `old.pdf` và `new.pdf` có hash đúng theo manifest.

```bash
run_dir=$(mktemp -d)
.venv/bin/python experiments/public_scan_pairs/generate.py "$run_dir/data"
(cd "$run_dir/data" && sha256sum -c SHA256SUMS)
CONTRACTDIFF_OCR_CACHE="$run_dir/cache" .venv/bin/python -m experiments.ocr_bench.run_app_pairs \
  --modes auto --data "$run_dir/data" --out "$run_dir/report.json" --bodies "$run_dir/bodies"
```

Dùng chế độ `auto`. Fixture cung cấp đáp án ở cấp ô, không có bản chép đầy đủ trang để dùng chế độ `corrected`. Runner hiện tại chấm theo chuỗi thay đổi và không dùng vị trí ô làm tiêu chí khớp. Khi phân tích lỗi, đối chiếu các ô không khớp với ảnh cắt và JSON API. Đọc điểm từng nhóm `published-change`, `identical`, `derived` thay vì dùng tổng số cho kết luận về độ chính xác trên tài liệu độc lập. Ghi lại commit, phiên bản OCR và điều kiện chạy khi đối chiếu hai ứng viên.
