# Kiểm chứng sau review bf5302e

Đo backend 8f7de2c trên Linux, Tesseract 5.5.0 với vie, CPU. Scorer v2 và đáp án giữ nguyên. Không dùng văn bản của bên kia để chọn kết quả nhận dạng. Các tập đã được xem khi thử nghiệm, kể cả bộ bổ sung sau khi cố định dữ liệu. Cần tập mù mới để ước lượng khả năng áp dụng cho hợp đồng thực.

## 36 cặp của review

| Phiên bản | TP | FP | FN | Precision | Recall | F1 | CER | Giây/cặp | MiB |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| bf5302e tự động | 67 | 59 | 6 | 53,17% | 91,78% | 67,34% | 1,799% | 2,226 | 351,8 |
| Mới tự động | 69 | 10 | 4 | 87,34% | 94,52% | 90,79% | 1,570% | 3,540 | 302,0 |
| bf5302e sau sửa | 69 | 12 | 4 | 85,19% | 94,52% | 89,61% | 1,585% | 0,419 | 304,3 |
| Mới sau sửa | 69 | 3 | 4 | 95,83% | 94,52% | 95,17% | 1,540% | 0,363 | 301,8 |

[Tổng hợp trước](../experiments/independent/review/before.json) từ phản hồi API của review độc lập và [sau](../experiments/independent/review/after.json) từ lần chạy lại cache trống. CER tính khoảng cách Levenshtein sau NFC và gộp khoảng trắng trên 106 trang quét, 26.680 ký tự. Vẫn tính hai trang trắng hoàn toàn ở h-fail-old và h-fail-new. Bốn thay đổi không còn bằng chứng ảnh được tính FN dù đã báo UNCOMPARED. Muốn đạt recall 95% cần tìm đúng ít nhất 70/73, trong khi chỉ có 69 thay đổi đọc được.

| Tập | Tự động TP/FP/FN | Sau sửa TP/FP/FN |
|---|---:|---:|
| [Dev](../experiments/independent/review/dev.json) | 24/7/0 | 24/3/0 |
| [Holdout-b](../experiments/independent/review/hold.json) | 24/2/0 | 24/0/0 |
| [Review](../experiments/independent/review/rev.json) | 21/1/4 | 21/0/4 |

Không có TP bị gọi là ocr_variant. Holdout-b sau sửa giảm từ 8 FP xuống 0. Dev sau sửa tăng từ 2 lên 3 FP, gồm lỗi dấu như chuyển/chuyền. Số dòng cần kiểm tra tự động tăng từ 66 lên 117. Mô phỏng sửa theo đáp án gần nhất cho các dòng giao diện yêu cầu kiểm tra, chỉ sửa khi chữ khác. Không đo người dùng thật. Thời gian sau sửa dùng cache nóng. RSS là cực đại một tiến trình con, không phải tổng cây. Nhiều nhóm chạy song song trên máy dùng chung nên thời gian chỉ để tham khảo.

## Tập công khai và tổng hợp bổ sung

| Phiên bản | TP/FP/FN | Precision | Recall | F1 | CER | Trường đúng | Giây/7 cặp | MiB |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Gốc tự động | 25/42/5 | 37,31% | 83,33% | 51,55% | 0,457% | 54/60 | 15,64 | 125,8 |
| Mới tự động | 30/13/0 | 69,77% | 100% | 82,19% | 0,239% | 60/60 | 28,45 | 126,3 |
| Gốc sau sửa | 27/30/3 | 47,37% | 90% | 62,07% | 0,310% | 56/60 | 3,65 | 126,1 |
| Mới sau sửa | 30/7/0 | 81,08% | 100% | 89,55% | 0,091% | 60/60 | 6,04 | 138,2 |

[Xuất xứ và lệnh tái hiện](../experiments/independent/README.md) · [Gốc](../experiments/independent/base.json) · [Ứng viên](../experiments/independent/candidate.json). Hai trang văn bản công khai không thay đổi gây 9 FP tự động. Năm cặp tổng hợp cùng một mẫu gây 4 FP khác. Cả sáu nhóm số tiền, dấu âm, tiền tệ, ngày, tỷ lệ và phủ định đạt 10/10 trường mỗi nhóm. Cặp lai 32 trang đạt 6 TP, 1 FP, 0 FN trong 5,18 giây. Thử riêng 32 lần lặp trang scan-2-old trong một PDF, không dùng cache, gọi ocr_pdf với cấu hình mặc định. Xử lý 30 trang, báo vượt hạn mức 2 trang cuối, 44,66 giây và 99 MiB.

## Lựa chọn kỹ thuật và giới hạn

- Chạy OCR ngoại tuyến tự động khi so sánh PDF theo quyết định sản phẩm. Giữ lớp chữ của trang số, cho phép tắt bằng cấu hình. Đã bổ sung [giới hạn tài nguyên](OCR-RESOURCES.md), cả deadline cứng từng trang và tài liệu.
- Dev với tessdata_best có 19 FP và 1 FN, render 400 DPI có 25 FP. Thử hiệu chỉnh nền cục bộ làm hỏng phân đoạn trên nền nhiễu. Chọn chỉnh nghiêng, làm mượt, đọc thang xám 180–200 DPI từ ảnh render 300 DPI và đối chiếu đến hai lượt khác khi cần. Trang đọc yếu vẫn có Sauvola dự phòng.
- Khi chữ khác nhau, chỉ cân nhắc đổi dấu nếu hai lượt bổ sung đồng ý, vùng dòng khớp và không chạm nhóm được bảo vệ. Lưu chữ ban đầu và yêu cầu kiểm tra dòng. Các lượt dùng cùng họ engine nên có thể sai giống nhau. Luôn kiểm tra ảnh trước khi dựa vào số liệu.
- AGY thử 360 ảnh tổng hợp với 1.392 lượt. CER vie 4,19%, vie+eng 4,22%. Cả hai không nhận đúng ₫ trong 348 vị trí. Bổ sung kiểm tra nét ngang, thân chữ và gạch dưới của ký hiệu đứng riêng sau số tiền. Ký hiệu dính liền, dấu âm mờ hoặc đ gạch chân vẫn khó phân biệt. Không đổi hàng loạt đ hoặc 4 thành ₫.
- Tăng bảo vệ ngày, dấu, tỷ lệ, tiền tệ, miễn, not, without, void qua bộ phân tích chung. Lỗi đọc ký tự vẫn có thể tạo báo giả hoặc bỏ sót. Kết quả chưa xác minh trên Windows thật. CI đã có job nhận dạng và sửa chữ với Tesseract vie trên Windows và Ubuntu.
- Hồi quy 44 cặp số trùng bf5302e sau khi bỏ hai trường ocr_pages và ocr_review. Chromium kiểm tra 390/1024/1440 px, PDF lai, lỗi và timeout. Tiêu đề bị che 0 px trong 12 lần cuộn. Xem [Bản gốc](screenshots/review-1440-2-select-change.png), [Song song](screenshots/review-1440-9-side-by-side.png), [sửa trên điện thoại](screenshots/review-390-4-original-crop.png).

## Vòng phản biện tiếp theo

Sau lần đo trên, đã thêm thử nghiệm API cho dấu gạch tách rời, đứng trước ký hiệu tiền hoặc sau số, các ký hiệu tiền Unicode, tên tháng tiếng Anh và phủ định mở rộng. Đã chặn tự đổi từ cần bảo vệ khi nằm trong dấu nháy. Khi so sánh lại trả HTTP 200 nhưng chưa xác nhận đúng dòng và chữ đã sửa, giao diện giữ bản sửa chờ và cho thử lại, kể cả khi không có hàng kết quả. Lần đo lại trên 6e98771 cho điểm TP/FP/FN, CER và số trường đúng như bảng, có 118 dòng cần kiểm tra tự động. Các biến thể tiếng Anh được bổ sung sau lần đo này.

## Điều chỉnh lấy mẫu sau e836d75

Phiên bản cache ocr-lite-11 dùng histogram sau chỉnh nghiêng để chọn ảnh đầu vào khi render trên 200 DPI. Trên nền trắng, trang in dày được làm mượt và tăng độ đậm nét mảnh ở 180 DPI, đối chiếu với ảnh tuyến tính 200 DPI và khi cần thêm ảnh 225 DPI. Với trang thưa không nghiêng, giữ tới 270 DPI khi điểm ảnh xám trung gian nhiều hơn phần lõi nét đen. Hộp chữ ánh xạ theo kích thước thực sau làm tròn trên từng trục.

Các thử nghiệm trên tập bổ sung đã dùng để chọn giải pháp. Không dùng tên tài liệu, nội dung bên đối diện hay danh sách từ thay thế. Áp 270 DPI cho mọi trang thưa nền trắng làm FP trên bộ chính tăng từ 10 lên 15. Mẫu thử phân biệt dấu chấm và dấu hỏi ở cuối từ bằng hình dạng vẫn tạo cảnh báo sai mới và có nguy cơ đổi nghĩa từ được bảo vệ. Cả hai phương án đều đã loại. Các số đo ở đầu tài liệu thuộc phiên bản cũ.
