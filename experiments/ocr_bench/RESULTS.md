# Kết quả benchmark OCR hợp đồng tiếng Việt

Đo kỹ thuật trên dữ liệu tổng hợp bằng Ubuntu 26.04.1 LTS, kernel 7.0.0-48-generic, AMD Ryzen 7 H 260 w/ Radeon 780M Graphics với 16 CPU logic và Python 3.12.16. Mỗi lần chạy xử lý một trang trên CPU. Thời gian gồm mở process, nạp model và OCR. Giới hạn 120 giây/trang. RSS là giá trị lớn nhất trong các lần gọi, theo GNU Time.

## Dev · 24 trang

Xếp hạng bằng trung bình tỷ lệ khớp nguyên cụm của bốn nhãn, sau đó xét CER và thời gian 300 DPI. Trang hết thời gian hoặc lỗi vẫn đóng góp đầy đủ chữ và cụm tham chiếu vào mẫu số. Tiền, ngày, tỷ lệ và phủ định ghi số khớp trên số mục. Thiếu dòng ghi số bỏ sót trên số dòng.

| Cấu hình | Khớp macro | CER | Tiền | Ngày | Tỷ lệ | Phủ định | Thiếu dòng | s/trang TB | s/trang TB 300 DPI | RSS MiB | Trang rỗng | Lỗi/timeout |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| tess-vie-psm3-otsu | 90.30% | 0.31% | 17/26 | 26/26 | 26/26 | 23/24 | 0/208 | 0.52 | 0.53 | 79.8 | 0 | 0/0 |
| tess-vie-psm3-sauvola | 89.34% | 0.31% | 16/26 | 26/26 | 26/26 | 23/24 | 0/208 | 0.58 | 0.60 | 226.5 | 0 | 0/0 |
| viet-transformer | 88.38% | 1.00% | 16/26 | 25/26 | 26/26 | 23/24 | 0/208 | 9.58 | 9.99 | 872.7 | 0 | 0/0 |
| tess-vie-eng-psm3 | 87.42% | 0.67% | 15/26 | 26/26 | 25/26 | 23/24 | 0/208 | 0.35 | 0.42 | 68.2 | 0 | 0/0 |
| tess-vie-psm3 | 86.46% | 0.39% | 15/26 | 25/26 | 25/26 | 23/24 | 0/208 | 0.30 | 0.36 | 52.0 | 0 | 0/0 |
| easy-vi | 84.29% | 10.67% | 17/26 | 25/26 | 24/26 | 20/24 | 0/208 | 16.01 | 21.81 | 4454.6 | 0 | 0/0 |
| tess-vie-psm6 | 82.61% | 2.22% | 15/26 | 23/26 | 23/26 | 23/24 | 16/208 | 0.27 | 0.31 | 51.3 | 0 | 0/0 |
| paddle-vi | 66.35% | 12.61% | 17/26 | 26/26 | 26/26 | 0/24 | 0/208 | 9.26 | 12.23 | 2129.9 | 0 | 0/0 |
| rapid-latin | 58.65% | 17.86% | 9/26 | 26/26 | 26/26 | 0/24 | 0/208 | 1.57 | 1.82 | 634.5 | 0 | 0/0 |

## Lỗi quan sát trên dev

- Dấu tiếng Việt. `tess-vie-psm3-otsu` trên `dev-01` đọc `Đợt` thành `Đọt`. `tess-vie-psm3-sauvola` trên `dev-05` đọc `diện` thành `điện`. `viet-transformer` trên `dev-01` đọc `khấu` thành `khẩu`. `tess-vie-eng-psm3` trên `dev-01` đọc `Đơn` thành `Don`. `tess-vie-psm3` trên `dev-01` đọc `Mức` thành `Múc`. `easy-vi` trên `dev-01` đọc `PHỤ` thành `PHU`.
- Chữ số trong cụm. `tess-vie-psm3-sauvola` trên `dev-01` đọc `8.342.675 VND` thành `3.342.675 VND`. `tess-vie-eng-psm3` trên `dev-23` đọc `4,07%` thành `4,079,`. `tess-vie-psm3` trên `dev-01` đọc `8.342.675 VND` thành `6.342.675 VND`. `easy-vi` trên `dev-07` đọc `3,50%` thành `3,509.`. `tess-vie-psm6` trên `dev-05` đọc `16/10/2029` thành `16/10/2023.`.
- Sai ký hiệu tiền dù giữ nguyên chữ số. `tess-vie-psm3-otsu` trên `dev-03` đọc `43.547.759 ₫` thành `43.547.759 đ.`. `paddle-vi` trên `dev-03` đọc `43.547.759 ₫` thành `43.547.759 .`. `rapid-latin` trên `dev-03` đọc `43.547.759 ₫` thành `43.547.759 §.`.
- Xem `critical_errors` trong JSON để phân biệt cụm bị bỏ sót, cụm nhận sai và cụm phát sinh. CER gộp theo số ký tự nên một sai sót nhỏ ở ký hiệu tiền tệ hoặc phủ định có thể đổi điểm khớp cả cụm.

Tesseract PSM 6 bỏ sót 8 dòng trên `dev-01`, 8 dòng trên `dev-14`. Hai trang `dev-01` và `dev-14` có bảng kẻ khung.

Thời gian trung bình ở 300 DPI vượt mốc 6 giây/trang ở các cấu hình `viet-transformer` (9.99 s), `easy-vi` (21.81 s), `paddle-vi` (12.23 s).

## Holdout · 10 trang

Cấu hình đã chốt theo dev gồm `tess-vie-psm3-otsu`, `tess-vie-psm3-sauvola`, `viet-transformer`. Bộ này dùng mẫu câu, seed và tổ hợp nhiễu riêng.

| Cấu hình | Khớp macro | CER | Tiền | Ngày | Tỷ lệ | Phủ định | Thiếu dòng | s/trang TB | s/trang TB 300 DPI | RSS MiB | Trang rỗng | Lỗi/timeout |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| tess-vie-psm3-sauvola | 87.08% | 1.26% | 9/12 | 11/12 | 11/12 | 9/10 | 0/96 | 0.63 | 0.63 | 226.5 | 0 | 0/0 |
| tess-vie-psm3-otsu | 74.17% | 19.65% | 7/12 | 10/12 | 9/12 | 8/10 | 16/96 | 0.73 | 0.97 | 79.9 | 2 | 0/0 |
| viet-transformer | 74.17% | 19.87% | 7/12 | 10/12 | 9/12 | 8/10 | 16/96 | 9.50 | 9.16 | 872.9 | 2 | 0/0 |

`tess-vie-psm3-otsu` trả trang rỗng ở `holdout-05`, `holdout-10`. `viet-transformer` trả trang rỗng ở `holdout-05`, `holdout-10`. Các lượt này có mã thoát thành công và mất toàn bộ số dòng của trang. Hai trang `holdout-05` và `holdout-10` kết hợp tương phản thấp, nghiêng −2,7°, blur, nhiễu và JPEG ở 300 DPI.

## Luồng so sánh · 15 cặp, 30 tài liệu, 60 trang

Cột Same sạch đếm cặp có đủ trang OCR và 0 cụm diff. Cột báo giả cộng các cụm diff trên bốn cặp same. Các cột Chg, Hyb và Dig đo số thay đổi đáp án được tìm đúng.

| Cấu hình | Same sạch | Cụm báo giả | Chg đúng | Hyb đúng | Dig đúng | Dig trùng worker gốc | Lượt OCR dig |
| --- | --- | --- | --- | --- | --- | --- | --- |
| tess-vie-psm3-otsu | 2/4 | 3 | 14/14 | 6/6 | 4/4 | 2 | 0 |
| tess-vie-psm3-sauvola | 0/4 | 12 | 14/14 | 6/6 | 4/4 | 2 | 0 |
| viet-transformer | 0/4 | 29 | 12/14 | 6/6 | 4/4 | 2 | 0 |

| Cấu hình | Tiền | Ngày | Tỷ lệ | Phủ định | Chữ |
| --- | --- | --- | --- | --- | --- |
| tess-vie-psm3-otsu | 6/6 | 5/5 | 4/4 | 4/4 | 5/5 |
| tess-vie-psm3-sauvola | 6/6 | 5/5 | 4/4 | 4/4 | 5/5 |
| viet-transformer | 5/6 | 5/5 | 3/4 | 4/4 | 5/5 |

## Đề xuất và giới hạn

Ưu tiên `tess-vie-psm3-sauvola` cho tích hợp thử nghiệm. Trên holdout, cấu hình này đạt 87.08% khớp nguyên cụm, CER 1.26% và 0.63 giây/trang ở 300 DPI. `tess-vie-psm3-otsu` dẫn đầu dev. Thứ hạng holdout phản ánh khả năng đọc các tổ hợp suy giảm chưa gặp trên dev.

Dùng `tess-vie-psm3-otsu` làm đối chứng khi giảm báo giả. Cấu hình dẫn đầu holdout đọc sai dấu ở cặp `same-01`, ví dụ `ĐIỀU` thành `ĐIỂU`. Cần đo lại mức báo giả của lựa chọn này trên hai lần quét cùng hợp đồng.

Cần kiểm chứng thêm trên bản scan thực được phép sử dụng, tài liệu nhiều bố cục, bảng nhiều cột, lớp chữ ẩn lỗi, trang xoay và Windows CPU. Đo riêng render, OCR, parser, đối sánh cấu trúc và thời gian cho cả hợp đồng nhiều trang.

## Engine, giấy phép và dung lượng model

| Cấu hình | Phiên bản | Giấy phép | Trọng số trên đĩa | Trạng thái |
| --- | --- | --- | --- | --- |
| doctr-vi | python-doctr 1.2.0 | Apache-2.0 | — | Wheel có vocab tiếng Việt nhưng các checkpoint OCR tích hợp dùng vocab tiếng Pháp. Không có trọng số nhận dạng tiếng Việt tương thích trong wheel để chạy. |
| easy-vi | easyocr 1.7.2, torch 2.15.0+cpu | Apache-2.0 (mã nguồn EasyOCR) | `craft_mlt_25k.pth` (79.30 MiB), `latin_g2.pth` (14.69 MiB) | Đã đo |
| paddle-vi | paddleocr 3.8.0, paddlepaddle 3.3.1, paddlex 3.8.0 | Apache-2.0 | `PP-OCRv5_mobile_det/inference.pdiparams` (4.48 MiB), `latin_PP-OCRv5_mobile_rec/inference.pdiparams` (7.60 MiB) | Đã đo |
| rapid-latin | rapidocr 3.10.1, onnxruntime 1.32.0 | Apache-2.0 | `ch_PP-OCRv5_det_mobile.onnx` (4.60 MiB), `latin_PP-OCRv5_rec_mobile.onnx` (7.54 MiB) | Đã đo |
| tess-vie-eng-psm3 | tesseract 5.5.0 | Apache-2.0 | `vie.traineddata` (0.51 MiB), `eng.traineddata` (3.92 MiB) | Đã đo |
| tess-vie-psm3-otsu | tesseract 5.5.0 | Apache-2.0 | `vie.traineddata` (0.51 MiB) | Đã đo |
| tess-vie-psm3-sauvola | tesseract 5.5.0 | Apache-2.0 | `vie.traineddata` (0.51 MiB) | Đã đo |
| tess-vie-psm3 | tesseract 5.5.0 | Apache-2.0 | `vie.traineddata` (0.51 MiB) | Đã đo |
| tess-vie-psm6 | tesseract 5.5.0 | Apache-2.0 | `vie.traineddata` (0.51 MiB) | Đã đo |
| viet-transformer | tesseract 5.5.0, vietocr 0.3.13, torch 2.15.0+cpu | MIT (mã nguồn VietOCR) | `vgg_transformer.pth` (144.78 MiB), `vie.traineddata` (0.51 MiB) | Đã đo |

Giấy phép trong bảng dựa trên metadata gói. Model PP-OCRv5 ONNX của RapidOCR có thông báo Apache-2.0 trong wheel. Với trọng số VietOCR và EasyOCR, giấy phép phân phối riêng của từng tệp chưa được xác minh trong phép đo này. SHA-256 và byte chính xác nằm trong JSON.

Dữ liệu, phương pháp, điều kiện chạy lại và phạm vi đối sánh được ghi ở [README.md](README.md).
