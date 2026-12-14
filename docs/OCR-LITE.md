# OCR First-Class Lite (EXPERIMENTAL)

Nhánh `aedd/ocr-lite` = P3a + P4 + P5a + P5b (backend đã review theo cụm) + P8d (frontend) + nhập ảnh trực tiếp.
**Không** gồm P3b/P3c (chưa nghiệm thu, giữ riêng ở nhánh `aedd/ocr-lite-p3`). Dự phòng: nhánh `aedd/ocr-demo-mvp`.

## Tính năng
- Ảnh JPG/PNG (nhiều ảnh) hoặc PDF scan → danh sách **Sắp xếp trang ảnh** (Lên/Xuống/Xóa, bàn phím) → "Tạo tài liệu từ ảnh" (PDF dựng ngay trong trình duyệt, 300 dpi) → luồng OCR có sẵn.
- Phiên OCR từng trang (chạy/thử lại/hủy), chọn phạm vi trang, ngôn ngữ vie / eng / vie+eng, xem ảnh gốc cạnh văn bản, hiệu đính, tọa độ và nguồn gốc (provenance) từng từ.
- Nhận diện cấu trúc Điều/Khoản; bảng cơ bản (TAB/PIPE) theo từng trang; bảng mơ hồ → giữ nguyên văn + cảnh báo `TABLE_REQUIRES_MANUAL_REVIEW`.
- So sánh Scan–Scan và Scan–Digital qua AEDD; xuất báo cáo / bằng chứng (ngoại tuyến).

## Chạy
```bash
export OCR_FIRST_CLASS_ENABLED=1 OCR_FIRST_CLASS_TMP_ROOT=/var/lib/contractdiff-ocr-scratch OCR_FIRST_CLASS_ORIGIN=http://127.0.0.1:15171
XDG_RUNTIME_DIR=/run/user/$UID PYTHONPATH=. /home/truien/venvs/contractdiff-ocr/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 18100
cd frontend && VITE_OCR_FIRST_CLASS_ENABLED=1 npm run build && CONTRACTDIFF_API_TARGET=http://127.0.0.1:18100 npx vite preview --host 127.0.0.1 --port 15171 --strictPort
```
(`/var/lib/contractdiff-ocr-scratch` phải là tmpfs riêng, chủ sở hữu là tài khoản chạy máy chủ — yêu cầu cô lập của OCR.)

## Rủi ro đã biết (residual, mức thấp)
- Tô sáng số/phủ định ở P4 có thể lệch với dấu câu lạ; nội dung vẫn được giữ và đối chiếu.
- Lưới TAB/PIPE bố cục lạ: dùng dự phòng an toàn (giữ văn bản + cảnh báo), không mở rộng heuristic.
- Ảnh chụp chất lượng thấp: trang ở trạng thái "Chưa hoàn tất" (PARTIAL) kèm văn bản; phải đối chiếu ảnh gốc.
- P3b/P3c (AUTO_MIXED, gói ngôn ngữ chính xác, gợi ý bảng) chưa được duyệt độc lập (review P3b trước đó bị bộ lọc nhà cung cấp chặn).
