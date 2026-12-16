# Tập đánh giá bảng giá, vòng hai

Ba nguồn công khai được dành riêng trước khi chạy ứng viên. Bộ gồm sáu cặp, 10 trang tính theo cặp và 20 ảnh trang đầu vào. Ba cặp được đánh dấu giữ nguyên nội dung. Ba cặp còn lại chứa chín sửa đổi có kiểm soát về số tiền, tỷ lệ và dấu âm. Hai nguồn là bản scan giấy Kodak và nguồn còn lại là PDF có lớp chữ. Mọi trang giữ nguyên bảng và thứ tự tài liệu.

Nguồn và checksum tải xuống trong sources.json. Với các bản scan Kodak, phía cũ giữ file ảnh nhị phân nguyên thủy. Phía mới dùng JPEG xám 183 DPI. Tệp có lớp chữ được tạo JPEG xám 244 và 183 DPI. Kiểm tra thay đổi theo ảnh raster bằng mắt trước khi đóng băng. Đây là dữ liệu thử nghiệm với nội dung chỉnh sửa, không dùng làm bảng giá tham khảo.

Transcripts.json ghi tham chiếu chép từ ảnh trước khi chạy OCR. Tham chiếu bảng theo thứ tự hàng. Tham chiếu PDF sinh số lấy từ lớp chữ theo tọa độ. CER gồm cả lỗi thứ tự đọc và có thể chịu ảnh hưởng từ quy ước ngắt dòng hoặc ký tự thừa trong lớp chữ. Bảng lớn có nhiều cột, vì thế đánh giá đồng thời CER, phát hiện theo vùng và FP trên trang.

## Tái lập trên Linux

Giữ build.py, sources.json, transcript.json và run.py cùng thư mục. Chạy từ gốc kho ContractDiff trên phiên bản chứa experiments/generalization/holdout_generate.py, holdout_report.py và holdout_run.py. Môi trường sinh dùng PyMuPDF 2.2 với Liberation Serif 2.1.5 như vòng đầu. Runner dùng scorer v2 từ bf5302e, archive app ở SHA đang chấm và một cache OCR mới cho mỗi lần. Tesseract vie cần có trên PATH.

```bash
directory=/tmp/cd-holdout-next
PYTHONPATH=. experiments/ocr_bench/.venvs/bench/bin/python "$directory/build.py" "$directory/data" \
  --source-cache "$directory/source"
(cd "$directory/data" && sha256sum --check SHA256SUMS)
PYTHONPATH=. .venv/bin/python "$directory/run.py" 0699f02 "$directory/data" "$directory/baseline"
PYTHONPATH=. .venv/bin/python "$directory/run.py" "$CANDIDATE_SHA" "$directory/data" "$directory/candidate"
```

Danh mục SHA256SUMS có digest 46eb1bf9291f4c1b2e64bcb29882f2bc94bb818b0a7f0fc635f1fc0d254b1904. Hai lần sinh trên cùng cấu hình đã trùng danh mục từng byte. Tập chỉ có ba nguồn, độc lập theo PDF gốc, với hai nguồn cùng cơ quan phát hành.

Có thể chạy cấu hình CPU tùy chọn bằng hai đối số `--rapid-python /đường/dẫn/venv/bin/python --rapid-model-dir /đường/dẫn/mô/hình`. Dùng một thư mục đầu ra riêng. Runner chỉ truyền hai biến Rapid khi nhận đủ hai đối số và lưu cấu hình vào profile.json. Các biến cấu hình ContractDiff khác từ shell được xóa để so sánh nhất quán. Mô hình phải có sẵn trên máy.

## Ghi nguồn khi dùng lại

- [Cổng Thông tin điện tử Chính phủ](https://chinhphu.vn/gioi-thieu-69424) đăng hai thông tư Bộ Tài chính. Ghi nguồn www.chinhphu.vn và đường dẫn PDF trong sources.json.
- [Cổng thông tin điện tử thành phố Hà Nội](https://hanoi.gov.vn/) đăng Công báo Hà Nội chứa nghị quyết đã chọn. Ghi rõ tên cổng và đường dẫn PDF trong sources.json.
- [Điều 15 Luật Sở hữu trí tuệ, văn bản hợp nhất 155/VBHN-VPQH](https://datafiles.chinhphu.vn/cpp/files/vbpq/2025/9/155-vbhn-vpqh.pdf#page=11) quy định về văn bản quy phạm pháp luật và văn bản hành chính. Gói benchmark chỉ dùng trang công khai đã chọn, không kèm các tệp PDF nguồn đầy đủ. Các bản sửa là dữ liệu thử nghiệm cục bộ.

Bản RapidOCR tùy chọn chỉ tồn tại trong commit thử nghiệm `ba004f5bd3a95902f5cd7d9fa512904903602b6c`. Để tái lập, chỉ định SHA đó cho `run.py` cùng hai tùy chọn đường dẫn môi trường và mô hình. SHA bàn giao dùng Tesseract mặc định vì kết quả trên nguồn mới chưa ủng hộ triển khai RapidOCR. Các tệp PDF công khai tải theo nguồn và checksum, mô hình tải theo script `experiments/ocr_bench/setup.sh rapid` trước khi chạy offline.
