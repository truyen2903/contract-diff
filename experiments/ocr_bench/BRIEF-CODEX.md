# Brief cho Codex: benchmark engine OCR tiếng Việt offline (ContractDiff)

Người điều phối: Claude. Bạn làm việc trong worktree `~/contract-diff-bangoc-bench`, nhánh `aedd/bangoc-ocr-bench`.
Chỉ commit cục bộ trên nhánh này. KHÔNG push, KHÔNG merge, KHÔNG đổi nhánh khác.

## Bối cảnh
ContractDiff so sánh hai phiên bản hợp đồng tiếng Việt (FastAPI + React). Chúng tôi đưa lại OCR offline,
chạy bằng CPU trên Windows và Linux, để PDF scan và PDF lai (một số trang có lớp chữ, một số trang là ảnh scan)
đi qua luồng so sánh hiện có. Mục tiêu khi chọn engine: phát hiện đúng các thay đổi quan trọng
(số tiền, ngày, tỷ lệ, phủ định) và ít báo thay đổi giả khi cùng một nội dung được scan ở chất lượng khác nhau.

Đã có sẵn bộ đánh giá cũ trong `experiments/ocr/`, lấy từ commit 287d038: generate.py, evaluate.py, metrics.py
và baseline.json (12 PDF, 13 trang tổng hợp, đáp án có hộp chữ và các cụm quan trọng). Đọc README.md ở đó.
Hãy TÁI SỬ DỤNG generator và metrics (import hoặc sao chép có ghi nguồn). Không sửa kết quả cũ trong baseline.json.

## Việc cần làm
1. Tạo `experiments/ocr_bench/` gồm:
   - `corpus.py`: sinh bộ trang có đáp án, xác định (deterministic) theo seed. Chỉ dùng văn bản hợp đồng
     TỔNG HỢP do bạn tự viết; không dùng file có sẵn trong repo làm nguồn chữ, trừ bộ sinh của experiments/ocr.
     Chia ít nhất hai nhóm:
     * `dev`: tối thiểu khoảng 24 trang, gồm DPI 150/200/300, JPEG chất lượng thấp, nghiêng ±1–3°,
       nhiễu, mờ, tương phản thấp, phông có dấu và một trang bảng.
     * `holdout`: tối thiểu khoảng 10 trang, dùng seed, mẫu câu và tổ hợp nhiễu khác. Chỉ chạy nhóm này
       khi chốt bảng kết quả cuối.
     Mỗi trang lưu PNG, PDF scan một trang (ảnh nhúng, không có lớp chữ) và `truth.json`
     (văn bản theo dòng, hộp dòng tính bằng điểm PDF với gốc trên-trái, cùng danh sách cụm quan trọng gắn nhãn
     money/date/percent/negation).
   - `pairs.py`: sinh CẶP tài liệu nhiều trang (PDF) để đo luồng so sánh, kèm `answer.json`:
     * `same-*`: cùng nội dung, bản cũ là scan sạch 300 DPI, bản mới là scan xấu hơn (150–200 DPI, JPEG,
       nghiêng, nhiễu). Kỳ vọng: 0 thay đổi.
     * `chg-*`: có thay đổi đã biết. Liệt kê từng thay đổi kèm trang, nhãn (money/date/percent/negation/text)
       và chuỗi cũ → mới, ví dụ "15.000.000 đồng" → "18.500.000 đồng", "30 ngày" → "45 ngày",
       "không được" → "được", thêm/xoá một câu.
     * `hyb-*`: PDF lai. Một số trang có lớp chữ (Cairo hoặc reportlab, nếu có), một số trang là ảnh scan;
       có thay đổi đã biết ở cả trang chữ và trang scan.
     * `dig-*`: 2 cặp PDF kỹ thuật số thuần để kiểm tra hồi quy (OCR không được chạy trên các cặp này).
     Tối thiểu 4 cặp same, 6 cặp chg, 3 cặp hyb và 2 cặp dig. Ghi rõ số tài liệu, số trang, nguồn và giới hạn.
   - `engines/`: mỗi engine là một adapter chạy trong subprocess, có thể nằm trong venv riêng.
     Giao diện thống nhất: `python -m <adapter> --image PAGE.png --dpi N --out OUT.json` ghi ra
     `{"engine":..., "lines":[{"text":..., "bbox":[x0,y0,x1,y1] (pixel), "conf":0..1}], "seconds":...}`.
   - `run_bench.py`: chạy tất cả engine trên cùng nhóm trang, đo CER (NFC, chuẩn hoá khoảng trắng),
     tỷ lệ cụm khớp nguyên vẹn theo từng nhãn (money/date/percent/negation), tỷ lệ ký tự hoặc dòng bị
     đọc thiếu hay bỏ sót (tính vào mẫu số), thời gian mỗi trang, RAM đỉnh (/usr/bin/time -v, lấy max RSS)
     và số trang lỗi hoặc timeout (timeout 120 giây/trang). Xuất `results/<group>/<engine>.json` và `RESULTS.md`.
2. Danh sách engine (ghi giấy phép, kích thước model, phiên bản; engine nào không cài được thì ghi lý do và bỏ qua):
   - Baseline: Tesseract 5 `vie` (có sẵn trên máy), PSM 3 và 6, 300 DPI. Thêm `vie+eng`.
   - Tesseract kèm tiền xử lý (deskew, binarize Otsu/Sauvola, upscale khi DPI < 300).
   - RapidOCR (ONNX, mô hình PP-OCR; thử model nhận dạng latin hoặc Vietnamese nếu có).
   - PaddleOCR (lang='vi' hoặc latin; PP-OCRv4/v5) nếu có wheel CPU cho Python 3.12/3.13.
   - VietOCR (vgg_transformer hoặc vgg_seq2seq) cộng một detector (DB từ RapidOCR/Paddle hoặc dòng từ Tesseract).
   - EasyOCR (vi).
   - docTR (nếu có vocab hoặc model tiếng Việt dùng được).
   Tạo venv riêng bằng `uv venv --python 3.12` (hoặc 3.13) trong `experiments/ocr_bench/.venvs/` (đưa vào gitignore).
   Model tải về để trong `experiments/ocr_bench/.models/` (gitignore). Chỉ dùng CPU.
3. Chạy toàn bộ trên `dev`. Viết `RESULTS.md` gồm bảng so sánh, nhận xét về lỗi dấu tiếng Việt
   và lỗi số, cùng đề xuất xếp hạng có lý do. Ưu tiên đọc đúng số tiền/ngày/tỷ lệ/phủ định và CER thấp;
   tốc độ CPU là tiêu chí thứ yếu, ngưỡng chấp nhận được là ≤ khoảng 6 giây/trang ở 300 DPI trên máy 16 luồng.
   Sau đó chạy 2–3 engine dẫn đầu trên `holdout` và ghi riêng.
4. `README.md` trong `experiments/ocr_bench/` liệt kê đúng các lệnh để chạy lại từ đầu.
5. Commit cục bộ (có thể commit nhiều lần), gồm script, đáp án (truth.json/answer.json), các PDF/PNG nhỏ
   của corpus nếu tổng dưới khoảng 40 MB (nếu lớn hơn thì chỉ commit script và hash SHA-256), và kết quả JSON/MD.

## Quy tắc
- Không gửi bất kỳ nội dung nào trong repo ra dịch vụ bên ngoài. Chỉ dùng mạng để cài package hoặc model công khai.
- Không sửa code trong `app/` hay `frontend/`. Không sửa `experiments/blitz`, holdout hay các spec đã khoá.
- Chỉ báo số đo do bạn thực sự chạy. Ghi rõ OS (Linux) và các số là đo kỹ thuật trên dữ liệu tổng hợp.
- Viết tài liệu bằng tiếng Việt.
- Khi xong, in ra tóm tắt ngắn gồm: engine đề xuất, lý do, bảng chính và những điểm cần kiểm chứng thêm.
