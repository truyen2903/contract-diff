# Giới hạn tài nguyên khi nhận dạng PDF

Áp dụng cho luồng so sánh PDF có cấu trúc. Trình nhận dạng chạy trước worker so sánh và có giới hạn riêng.

| Thành phần | Chính sách |
| --- | --- |
| PDF | Kiểm tra tối đa 100 trang trước khi duyệt nội dung. `CONTRACTDIFF_OCR_MAX_PAGES` mặc định 30, nhận 0–100. Trang quét vượt hạn mức được đánh dấu chưa nhận dạng. |
| Kích thước ảnh | `CONTRACTDIFF_OCR_DPI` mặc định 300, nhận 72–600. Từ chối trước khi cấp phát nếu ảnh vượt 20 triệu điểm ảnh hoặc một chiều vượt 12.000 px. Tính cả trường hợp phóng lên 300 DPI để làm sạch. A3 ở 300 DPI nằm trong giới hạn. Trang quá khổ có trạng thái `failed`, các trang khác tiếp tục xử lý. |
| Thời gian | `CONTRACTDIFF_OCR_PAGE_TIMEOUT` mặc định 60 giây, áp dụng cho cả tiến trình trang, gồm mở lại PDF, render, xử lý ảnh và các lượt đọc. Sau khi lập danh sách trang cần OCR một lần, API bắt đầu tiến trình riêng cho từng trang trong danh sách. Khi hết thời gian trang, API dừng tiến trình và tiếp tục trang kế tiếp. Khi hết thời gian tổng, API giữ kết quả đã đọc và đánh dấu các trang chưa xử lý là timeout. `CONTRACTDIFF_OCR_TOTAL_TIMEOUT` mặc định 600 giây giới hạn thời gian chờ slot và chạy tiến trình của **mỗi tệp**. Hai biến nhận giá trị hữu hạn 0–3600. |
| Bộ nhớ | Mỗi tiến trình có trần 1.536 MiB. Linux áp dụng `RLIMIT_AS` kế thừa cho tiến trình con. Windows dùng Job Object giới hạn bộ nhớ commit mỗi tiến trình, huỷ các tiến trình con khi đóng job. Lỗi thiết lập khiến runner dừng trước khi mở PDF. |
| Song song | `CONTRACTDIFF_OCR_WORKERS` mặc định 2, nhận 1–4, tính riêng cho mỗi tiến trình API. Khi hết thời gian tổng, API dừng nhóm tiến trình POSIX hoặc dừng runner để đóng Windows Job. Ảnh trung gian đặt trong thư mục tạm do API quản lý. |
| Cache | Kết quả runner tối đa 32 MiB trước khi giải mã JSON. Chỉ ghi lượt thành công. Ghi nguyên tử vào tệp riêng cho từng lượt. Giữ tối đa 512 tệp mới nhất và 256 MiB sau khi dọn thành công. Lỗi ghi cache không làm mất kết quả. |

Giới hạn bộ nhớ tính riêng cho từng tiến trình. Tổng RAM có thể cao hơn khi chạy nhiều runner hoặc nhiều lượt kiểm tra dòng song song. Cần tính cả số tiến trình API khi chọn mức song song. Không có giới hạn RAM chung cho toàn cây tiến trình.

Cache có chứa văn bản hợp đồng. Thư mục mặc định là `~/.cache/contractdiff-ocr`. Có thể đặt `CONTRACTDIFF_OCR_CACHE` thành thư mục riêng của tài khoản chạy API, ứng dụng sẽ tạo thư mục con `contractdiff-ocr` bên trong. Cần giới hạn quyền truy cập và dọn theo chính sách lưu trữ của đơn vị. Cache tạm từ phiên bản trước không được đọc hoặc tự động xoá.

Chạy `python -m pytest -q tests/test_ocr_resources.py tests/test_ocr_failures.py` trên từng hệ điều hành. Bộ kiểm thử tài nguyên dùng ảnh tổng hợp và tiến trình con ghi nhịp để phát hiện tiến trình còn sống sau timeout. Bộ kiểm thử lỗi cần Tesseract và gói tiếng Việt để chạy đủ các ca OCR thật.

CI cài Tesseract và dữ liệu tiếng Việt trên Windows và Ubuntu rồi chạy `REQUIRE_VIE_OCR=1 python -m pytest -q tests/test_ocr_smoke.py tests/test_ocr_resources.py`. Nếu thiếu engine hoặc gói ngôn ngữ, bài kiểm thử bắt buộc này báo lỗi. Trên Windows, CI kiểm tra mã SHA-256 của gói tiếng Việt tải từ tessdata_fast trước khi dùng.

Worker so sánh lưu tệp đầu vào riêng. Khi khởi động, API bỏ qua thư mục có dấu thời gian tạo còn trong ngân sách xử lý cộng thời gian chờ dừng worker (mặc định 40 giây), kể cả khi không nhìn thấy PID chủ sở hữu. Điều này bảo vệ các phiên chạy đồng thời dùng chung thư mục tạm qua các không gian PID khác nhau. Dọn bình thường khi kết thúc job vẫn diễn ra ngay. Nếu tiến trình chết đột ngột, thư mục còn mới được để lại cho lần khởi động sau.

## Chế độ thử nghiệm cho bảng có đường kẻ

Tesseract vie là cấu hình mặc định. Trên Linux, có thể cài thêm mô hình RapidOCR bằng `bash experiments/ocr_bench/setup.sh rapid` trong bước chuẩn bị có mạng. Lệnh ghim phiên bản và kiểm tra checksum của hai mô hình PP-OCRv5. Đặt cả hai biến `CONTRACTDIFF_OCR_RAPID_PYTHON` và `CONTRACTDIFF_OCR_RAPID_MODEL_DIR` thành đường dẫn tuyệt đối tới Python của môi trường RapidOCR và thư mục chứa mô hình. Ví dụ từ gốc kho:

```bash
export CONTRACTDIFF_OCR_RAPID_PYTHON="$PWD/experiments/ocr_bench/.venvs/rapid/bin/python"
export CONTRACTDIFF_OCR_RAPID_MODEL_DIR="$PWD/experiments/ocr_bench/.models/rapid"
```

RapidOCR chạy CPU trong tiến trình con của runner đang chịu giới hạn tài nguyên. Nó chỉ đọc trang scan có nhiều đường ngang và dọc mảnh phủ phần đáng kể của trang. Lượt đọc này dùng tối đa một phần ba thời gian còn lại và không quá 10 giây. Nếu thiếu mô hình, hết thời gian hoặc kết quả quá yếu, runner dùng Tesseract. Tesseract xác minh cả các dòng RapidOCR đọc được mà không thấy giá trị quan trọng, để phát hiện số hoặc từ phủ định bị bỏ sót. Dòng chưa xác minh khi hết ngân sách bước này được đánh dấu rà soát và vẫn giữ chữ đã đọc. Lượt dùng RapidOCR báo tên engine trong kết quả. Mô hình và từ điển phải có sẵn cục bộ. Vòng chạy chặn đường tải tự động của thư viện.

Bảng không có đường kẻ rõ, trang nghiêng nhiều hoặc lưới chỉ chiếm một vùng nhỏ sẽ đi theo luồng mặc định. Chế độ tùy chọn cần thêm RAM và các gói ONNX trên hệ điều hành đích. Chưa xác minh môi trường Windows cho chế độ này.
