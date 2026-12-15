# Kiểm tra bổ sung trên tài liệu công khai và cặp tổng hợp

Bộ này tách biệt với điểm independent review. Đã cố định dữ liệu bằng SHA-256 trước khi đo ứng viên. Hai lần sinh trên cùng máy cho 17 tệp trùng từng byte.

* Hai cặp không đổi lấy từ [52/VBHN-VPQH, trang PDF 6](https://datafiles.chinhphu.vn/cpp/files/vbpq/2025/7/52-vbhn-vpqh.pdf#page=6) và [Luật 19/2023/QH15, trang PDF 3](https://datafiles.chinhphu.vn/cpp/files/vbpq/2023/7/luat19_2023.pdf#page=3). Raster hóa nguyên trang, JPEG xám 250 và 170 dpi. Lớp chữ PDF gốc là tham chiếu CER, có thể có lỗi riêng. Chỉ đo báo thừa và CER ở hai cặp này.
* Bốn cặp quét một trang và một cặp lai 32 trang mỗi bên (quét đầu và cuối, 30 trang chữ số hóa ở giữa). Có sáu thay đổi mỗi cặp ở trang cuối, gồm số tiền, dấu âm, ký hiệu tiền, ngày, tỷ lệ và phủ định. Tổng cộng 30 thay đổi. Đây là các biến thể của một mẫu, chưa đủ để suy rộng cho hợp đồng thực tế. Phép thử 32 trang quét liên tiếp được báo riêng trong docs/OCR-VERIFICATION.md.
* Chấm TP/FP/FN bằng nguyên bản scorer v2 của bf5302e. Chế độ corrected dùng mô phỏng sửa dòng theo gợi ý UI và đáp án gần nhất của scorer, có thể sai ở dòng lặp. Điểm sau sửa không thể hiện tỷ lệ thành công của người dùng thật.
* CER tính trên 16 trang ảnh của cả hai phía bằng tổng khoảng cách Levenshtein chia tổng số ký tự tham chiếu, chuẩn hóa NFC và khoảng trắng. Trang OCR thiếu tính như chuỗi rỗng. Độ chính xác trường quan trọng đo 60 trường trên trang quét tổng hợp. Tìm nguyên token sau khi bỏ dấu chấm cuối câu, giữ dấu âm và ký hiệu. Riêng phủ định phải khớp cụm kèm từ trước và sau.
* Thời gian cộng các lượt gọi TestClient. Chạy tự động với thư mục cache mới, sau sửa dùng cache đã nóng, không tính thao tác con người. RAM là ru_maxrss lớn nhất của tiến trình con trên Linux, không cộng dồn cây tiến trình. Ghi nhận một lượt trên máy dùng chung.

## Tái hiện từ gốc kho trên Linux

Cần môi trường .venv của ứng dụng, Tesseract 5.5.0 có vie, fonts-liberation 2.1.5 và PyMuPDF 2.2 ở môi trường sinh dữ liệu riêng (xem experiments/ocr_bench/setup.sh). Chỉ bước sinh cần mạng nếu chưa có 19.pdf và 52.pdf. Không gửi tài liệu ra ngoài. Khi khác phiên bản font hay thư viện, kiểm tra lại checksum trước khi so sánh.

```bash
suite=experiments/independent
data=$(mktemp -d)
experiments/ocr_bench/.venvs/bench/bin/python "$suite/generate.py" "$data"
bash "$suite/run.sh" "$data" bf5302e > /tmp/base.json
bash "$suite/run.sh" "$data" HEAD > /tmp/candidate.json
```

Kết quả gốc bf5302e ở [base.json](base.json). Thời gian và RAM có thể dao động.

Kết quả ứng viên ở [candidate.json](candidate.json). Thư mục [review](review/) lưu kết quả scorer v2 cho từng tập. Để tính lại điểm 36 cặp và CER, dùng các đường dẫn tạo bởi `run_app_pairs` theo hướng dẫn [sinh bộ dữ liệu](../../docs/OCR-BANGOC.md). Mỗi bộ cần cả hai chế độ và `--bodies`.

```bash
.venv/bin/python -m experiments.independent.aggregate \
    dev.json dev-bodies experiments/ocr_bench/data/pairs/answer.json \
    hold.json hold-bodies /tmp/pairs-b/pairs/answer.json \
    rev.json rev-bodies experiments/ocr_bench/data/review/answer.json
```
