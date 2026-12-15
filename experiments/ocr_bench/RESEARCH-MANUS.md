# Tóm tắt nghiên cứu Manus (12/2026)

Manus nhận một câu hỏi kỹ thuật tổng hợp: engine OCR offline cho tiếng Việt trên CPU (Windows và Linux), và mẫu giao diện so sánh tài liệu. Không gửi hợp đồng thật, dữ liệu nghiên cứu hay tài liệu luận văn. Bản gốc của câu trả lời không lưu trong repo. Dưới đây là tóm tắt.

## Engine OCR

- **Đề xuất của Manus:** PP-OCRv5 latin qua RapidOCR làm engine chính, Tesseract làm engine thứ hai, VietOCR/AsterNet để thử thêm. Manus khuyên tránh Surya vì nặng và cần GPU.
- **Benchmark của dự án không ủng hộ đề xuất này.** Codex đo trên 24 trang dev tổng hợp (Linux, CPU):

| Cấu hình | Điểm cụm quan trọng | CER |
|---|---|---|
| RapidOCR latin | 58,7% | 17,9% |
| PaddleOCR vi | 66,4% (phủ định 0/24) | 12,6% |
| Tesseract vie PSM3 + Otsu | 90,3% | 0,31% |

  Lỗi chính của Rapid và Paddle là mất dấu tiếng Việt và mất từ "không". Vì vậy dự án chọn Tesseract (xem `docs/OCR-BANGOC.md`).

## Mẫu giao diện

Manus gợi ý các mẫu sau:
- đánh dấu ở lề thay vì phủ màu lên chữ;
- ngăn chi tiết ở cạnh, không đẩy trang PDF xuống;
- nút chuyển Cũ / Mới / Cả hai, giữ đúng vị trí khi chuyển;
- ngăn kiểm tra OCR không chặn màn hình (non-modal), mở được vùng ảnh gốc ngay cạnh chữ nhận dạng.

Bản gốc mới dùng thanh lề, khung viền mảnh, ngăn chi tiết bên phải (thành ngăn trượt ở màn hẹp), nút "Xem vị trí ở bản cũ/mới" và hộp "Mở vùng ảnh gốc".
