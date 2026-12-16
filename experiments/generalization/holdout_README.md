# Tập đánh giá OCR theo nguồn tài liệu

Tập này gồm mười cặp từ năm PDF công khai, mỗi nguồn có một cặp giữ nguyên và một cặp có sửa có kiểm soát. Hai tệp nguồn là bản scan giấy có ảnh nhị phân. Ba tệp có lớp chữ gồm mẫu hợp đồng và bảng đơn giá. Các trang so sánh giữ nguyên bố cục nguồn. Cặp giữ nguyên có 11 trang, cặp thay đổi có 8 trang. Cả hai phía đều được OCR trên 38 trang đầu vào. Mười một thay đổi có đối chứng gồm thời hạn, tỷ lệ, dấu âm, ký hiệu tiền, số tiền, ngày và phủ định.

- Các tệp nguồn đã kiểm tra SHA-256 theo [manifest](holdout_sources.json). Nhà phát hành, tệp tải xuống và trang PDF gốc đều có trong manifest hoặc answer.json.
- Với cặp giữ nguyên từ bản scan giấy, phía trái giữ nguyên ảnh gốc. Các bản khác được render sang ảnh xám JPEG với hai cấu hình. Mỗi cặp giữ nguyên có cùng nội dung nguồn. Chỉ các sửa được liệt kê mới xuất hiện ở cặp có thay đổi. Phần điền thêm trên mẫu bảo lãnh ghi rõ đó là giá trị mẫu.
- Nội dung tham chiếu của bản scan là bản chép tay từ ảnh trước khi bật OCR. Độ dài dấu chấm, gạch dưới và đánh dấu chú thích có thể chênh lệch. Các trang có lớp chữ dùng lớp chữ gốc sắp theo vị trí, nên CER của bảng bao gồm sai thứ tự đọc và có thể gồm lỗi lớp chữ nguồn.
- Năm nguồn được dành riêng trước khi chấm bản ứng viên. SHA-256 của danh mục 21 tệp đã chốt là `09508d198afeae6d50a46c8f48b0e51a0167c0b4c27c158228abc49a903c33e6`. Có thể tái tạo sau khi chốt SHA ứng viên, ghi lại thời điểm để bảo toàn quy trình đánh giá.

## Tái lập

Chạy ở gốc kho trên Linux. Môi trường sinh dữ liệu dùng PyMuPDF 2.2 và Liberation Serif 2.1.5 như bộ bổ sung trước. Bộ chấm chạy qua môi trường ứng dụng có Tesseract và dữ liệu ngôn ngữ vie. Tải các nguồn một lần vào cache, hoặc cung cấp các tệp theo tên khóa trong manifest với đuôi .pdf. Bước benchmark chạy offline.

```bash
bench=experiments/ocr_bench/.venvs/bench/bin/python
mkdir -p /tmp/contractdiff-final
"$bench" -m experiments.generalization.holdout_generate /tmp/contractdiff-final/data \
  --source-cache /tmp/contractdiff-final/sources
cmp experiments/generalization/holdout_SHA256SUMS /tmp/contractdiff-final/data/SHA256SUMS
.venv/bin/python -m experiments.generalization.holdout_run 0699f02 \
  /tmp/contractdiff-final/data /tmp/contractdiff-final/baseline
.venv/bin/python -m experiments.generalization.holdout_run <SHA-ứng-viên> \
  /tmp/contractdiff-final/data /tmp/contractdiff-final/candidate
```

Runner dùng API ứng viên từ Git archive và scorer v2 từ bf5302e. Các lần chạy dùng cache trống riêng. Chế độ corrected mô phỏng sửa dòng OCR bằng đáp án từ bộ chấm. Thời gian tự động gồm tải PDF lên TestClient và xử lý. Thời gian sau sửa gồm phản hồi đầu và gửi sửa khi có, dùng cache ấm. RSS là cực đại trên một tiến trình con, đơn vị MiB.

FP/trang dùng số trang theo cặp, ví dụ hai bản của một trang tính là một. Tỷ lệ nhận đúng tài liệu giống nhau đòi hỏi 0 FP, 0 mục UNCOMPARED và đủ trang OCR thành công. FP không có cảnh báo là FP không mang cảnh báo cấp thay đổi hoặc dòng theo v2. Tách riêng FP hoàn toàn im lặng và FP có nhãn nguồn OCR. CER chuẩn hóa NFC và khoảng trắng với trang thiếu được tính là văn bản rỗng. Tỷ lệ trường chính xác đòi hỏi chuỗi giá trị đầy đủ, giữ dấu âm và ký hiệu tiền. Dữ liệu thay đổi mô phỏng dùng để kiểm tra phát hiện, các cặp giữ nguyên từ tài liệu nguồn đo hành vi trên tài liệu thật.

Toàn bộ 5 nguồn đều là biểu mẫu hoặc văn bản công khai từ cơ quan nhà nước. Tập nhỏ và các trang cùng tác giả có bố cục tương quan. Ước lượng chưa đại diện cho hợp đồng của mọi ngành hoặc hợp đồng đã ký.
