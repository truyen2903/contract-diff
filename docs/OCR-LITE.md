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

## Chạy trên Windows qua WSL (Ubuntu 24.04)
Giao diện chạy trên Windows; backend chạy trong WSL để có đủ cơ chế cô lập của Linux.
1. Cài Python dựng trên glibc hệ thống (bản python-build-standalone của uv thiếu `os.POSIX_SPAWN_CLOSEFROM`). Mã nguồn cần Python 3.14:
   `sudo apt-get update && sudo apt-get install -y python3.14 python3.14-venv` (PPA deadsnakes), rồi
   `python3.14 -m venv <ENV>/venv314 && <ENV>/venv314/bin/pip install -r requirements.txt`.
2. Đặt Tesseract ≥ 5.5 tại `<ENV>/ocr/bin/tesseract` và gói `vie`, `eng` tại `<ENV>/tessdata`. Thư mục này không được để nhóm hoặc người khác ghi (`chmod -R go-w`).
3. Mỗi lần khởi động WSL, tạo tmpfs riêng (cần sudo):
   `sudo sh -c 'mkdir -p /var/lib/contractdiff-ocr-scratch && mount -t tmpfs -o size=120m,nr_inodes=4096,mode=0700,uid=$(id -u),gid=$(id -g) tmpfs /var/lib/contractdiff-ocr-scratch'`
4. Chạy `PYTHON=<ENV>/venv314/bin/python scripts/run-backend-wsl.sh <ENV> <thư mục mã nguồn> 18100` trong cùng phiên WSL. Phải giữ phiên này mở: khi không còn tiến trình nào, WSL tự tắt và tmpfs mất theo.
5. Trên Windows: `cd frontend && VITE_OCR_FIRST_CLASS_ENABLED=1 CONTRACTDIFF_API_TARGET=http://127.0.0.1:18100 npx vite --host 127.0.0.1 --port 5173`. OCR đã được tắt khỏi sản phẩm; tab PDF Scan / OCR chỉ hiện khi đặt biến này (dùng cho phát triển OCR). OCR trang quét trong luồng PDF kỹ thuật số cũng tắt, trừ khi backend chạy với `CONTRACTDIFF_OCR_ENABLED=1`.

Script đặt `OCR_FIRST_CLASS_SWAP_ATTESTED=1` và `OCR_FIRST_CLASS_COREDUMP_ATTESTED=1`, vì WSL có swap và chuyển core dump cho `/wsl-capture-crash`. Hai biến này chỉ phù hợp cho máy demo cá nhân dùng dữ liệu mẫu.
