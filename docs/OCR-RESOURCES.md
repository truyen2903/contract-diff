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

## Thử nghiệm nhận dạng bảng

Bản thử tại `ba004f5` chạy RapidOCR bằng ONNX Runtime trên CPU với hai mô hình PP-OCRv5 lưu cục bộ. Script dựng dữ liệu và benchmark trong [experiments/generalization](../experiments/generalization/round2/README.md) cho phép tái lập kết quả theo SHA. Một số bảng giá dùng để phát triển giảm cảnh báo sai khi đọc theo hình học. Trên bộ đánh giá nguồn mới, chế độ thử báo thừa nhiều hơn, nhất là khi hai bản của một trang đi qua engine khác nhau. Bản ứng dụng dùng Tesseract vie và giữ giới hạn tài nguyên đã nêu ở trên.

OCR theo ô áp dụng ở 240–360 DPI. Nếu phép tìm lưới trên ảnh gốc không đủ đường kẻ, hệ thống thử chỉnh nghiêng rồi dò nét mảnh theo độ tương phản cục bộ. Đường phân cột trong một hàng cần được thấy ở các hàng gần đó. Các ô được đọc từ ảnh xám và ánh xạ về trang PDF. Hàng có ô chứa mực chưa đọc được hoặc có dòng chữ bắc qua ranh giới giữ kết quả OCR toàn trang. Khi phần lớn chữ nằm dọc do ảnh xoay trong PDF, Tesseract có thể thử hai chiều 90° trong ngân sách của trang. Việc cắt và đối chiếu ô vẫn thực hiện trên CPU với Tesseract vie cục bộ. Xem cách tái lập phép thử đường kẻ mờ ở [bộ benchmark theo ô](../experiments/cell_ocr/README.md).
