# 01. Tổng quan Dự án ContractDiff (Project Overview)

> **Mục đích tài liệu:** Cung cấp nền tảng tổng quan về bài toán, mục tiêu học thuật, định vị phạm vi, kiến trúc công nghệ và khung đánh giá của hệ thống **ContractDiff** để đưa trực tiếp vào Phần Mở đầu và Chương 1 báo cáo đồ án tốt nghiệp (Microsoft Word).  
> **Quy ước trung thực bằng chứng:** Mọi số liệu, cấu hình và trạng thái trong tài liệu đều gắn nguồn xác minh cụ thể (`VERIFIED` = kiểm chứng độc lập / kiểm tra mã nguồn trực tiếp; `REPORTED` = số đo từ tập lệnh chạy của tác giả; `NOT_VERIFIED` = chưa kiểm chứng trên phạm vi/nền tảng đó). Không tự tạo Precision, Recall, F1-score hay tỷ lệ độ chính xác chưa được đo.

---

## 1. Giới thiệu chung và Bối cảnh Bài toán

### 1.1 Tên đề tài và miền ứng dụng
- **Tên tiếng Việt:** *Hệ thống so sánh phiên bản hợp đồng tiếng Việt theo cấu trúc điều khoản* (*ContractDiff*).
- **Tên tiếng Anh:** *Structure-Aware Vietnamese Contract Version Comparison System*.
- **Miền ứng dụng:** Rà soát sự thay đổi giữa hai phiên bản (cũ — mới) của hợp đồng pháp lý tiếng Việt (mua bán, dịch vụ, xây dựng, tư vấn, lao động, thuê tài sản) ở định dạng văn bản thuần UTF-8 và PDF số gốc (*digital-born single-column PDF*) tuân theo phân cấp văn bản pháp quy/hợp đồng Việt Nam (*Phần – Chương – Điều – Khoản – Điểm*, phần mở đầu, bảng biểu, khối chữ ký).

### 1.2 Những điểm nghẽn thực tế của so sánh văn bản phẳng (Flat Diff)
Trong thực tế rà soát hợp đồng, việc dùng công cụ so sánh văn bản phẳng (như `difflib.SequenceMatcher` trên chuỗi token `r"\S+"`) gặp 4 nhóm hạn chế nghiêm trọng *(nguồn: `docs/ke-hoach-trien-khai-do-an-v2.md`, `docs/implementation/phase-a-report.md`, `output/contractdiff-pilot-v1/evaluation/run-20261130-02/report.md`)*:

1. **Mù cấu trúc điều khoản (Structure-blindness):** Không định vị được thay đổi nằm ở *Điều*, *Khoản*, *Điểm* hay *Bảng* nào, không biết phạm vi sở hữu văn bản của từng nút (`own_text` vs `subtree_text`).
2. **Mù di chuyển, đánh số lại và tách/gộp (Move / Renumber / Split / Merge blindness):** Khi hợp đồng chèn thêm một điều mới làm đánh số lại toàn bộ các điều sau, hoặc khi một đoạn/điều được di chuyển, tách thành nhiều khoản hay gộp lại, flat diff biến đổi chúng thành hàng loạt mảnh `DELETE` và `INSERT` rời rạc, làm che khuất các sửa đổi nội dung thực sự nguy hiểm.
3. **Nhiễu bố cục PDF và rủi ro tài nguyên (PDF Layout Noise & DoS Hazards):** Header, footer, số trang lặp lại xuyên suốt trang PDF chèn token giả vào kết quả diff. Đồng thời, trích xuất PDF không giới hạn bằng `pdfplumber`/`pdfminer.six` dễ bị treo vô hạn (vòng lặp đối tượng PDF `R-LOOP`) hoặc cạn kiệt RAM/CPU trước các file PDF độc hại (bom giải nén `FlateDecode`, phình ký tự `ToUnicode` CMap, bom toán tử đồ họa vector).
4. **Thiếu định lượng và phân loại rủi ro ưu tiên rà soát:** Tách từ thô thường dính dấu câu vào con số (ví dụ `"100.000.000đ."`), dễ hiểu sai dấu phân tách hàng nghìn và thập phân của tiếng Việt (`1,000.50 USD` vs `100050 USD`), không phân biệt được thay đổi định dạng vô hại (`100.000.000 VNĐ` → `100.000.000 đồng`) với thay đổi bản chất nguy hiểm (`100 USD` → `100 VND`, `30 ngày` → `30 ngày làm việc`, đảo cực phủ định `cam kết` → `không cam kết`).

---

## 2. Định vị Hệ thống: ContractDiff LÀ gì và KHÔNG LÀ gì

| Khía cạnh | ContractDiff **LÀ** | ContractDiff **KHÔNG LÀ** |
|---|---|---|
| **Bản chất kỹ thuật** | Động cơ so sánh tài liệu pháp lý **tất định (deterministic)**, tái lập 100%, chạy cục bộ trên CPU, cung cấp tọa độ ký tự (`char_start..char_end`), trang nguồn PDF, 8 bất biến an toàn hình thức (`S1`–`S8`) và ngân sách tài nguyên giới hạn chặt (`app/core/config.py`). | **KHÔNG** phải công cụ dùng LLM hộp đen (không ảo giác ngẫu nhiên, không gửi dữ liệu hợp đồng nhạy cảm ra API đám mây bên ngoài, không phụ thuộc GPU). |
| **Vai trò pháp lý** | Hệ thống **hỗ trợ ra quyết định và phân luồng ưu tiên rà soát (review triage)** với 5 mức `ReviewPriority` (`LOW`, `MEDIUM`, `HIGH`, `CRITICAL`, `UNASSESSED`) và cờ cảnh báo `needs_review` theo nguyên tắc an toàn: *"UNCERTAINTY MUST NOT SILENCE A SAFETY WARNING"* (`DEC-SAFE-20261201`). | **KHÔNG** phải công cụ tư vấn pháp lý tự động; không kết luận tính hợp pháp, hiệu lực hay trách nhiệm pháp lý của hợp đồng. Trạng thái `COMPLETE` có nghĩa là hoàn tất bộ quy tắc tất định, không có nghĩa là hiểu hoàn toàn ngữ nghĩa pháp lý. |
| **Phạm vi đầu vào** | Văn bản thuần UTF-8 và PDF số một cột (`<= 15 MiB`/tệp, `<= 100` trang, `<= 500.000` ký tự, `<= 200.000` ký tự giải mã/trang — `README.md`, `app/core/config.py`). | **KHÔNG** tích hợp OCR (PDF scan/ảnh được phát hiện an toàn bằng cảnh báo `EMPTY_OR_SCANNED_PAGE`), không xử lý PDF nhiều cột báo chí, chữ viết tay, dấu mộc che chữ, hay hợp đồng Common Law tiếng Anh (`CUAD`). |
| **Đầu ra & Triển khai** | REST API JSON chuẩn (`Phase A` tương thích ngược + lược đồ cấu trúc `b3-v2`), giao diện web cục bộ (React/TypeScript) và báo cáo HTML redline ngoại tuyến có chính sách bảo mật CSP (`<= 4 MiB`). | **KHÔNG** phải nền tảng SaaS đa khách thuê (multi-tenant cloud) hay hộp cát OS cấp container/seccomp (cách ly tiến trình bảo vệ tính sẵn sàng và giới hạn RAM của worker, nhưng tiến trình con vẫn chạy dưới cùng tài khoản người dùng OS). |

---

## 3. Câu hỏi Nghiên cứu, Giả thuyết Mục tiêu và Đóng góp Chính

*(Nguồn: `docs/ke-hoach-trien-khai-do-an-v2.md` §1 và các báo cáo phản biện `docs/phan-bien/`)*

### 3.1 Câu hỏi nghiên cứu (Research Questions)
- **RQ1 (Phân tích cấu trúc):** Bộ phân tích cú pháp máy trạng thái hữu hạn phân cấp (HFSM) kết hợp dọn bố cục PDF có nhận diện chính xác cấu trúc điều khoản tiếng Việt và giữ được tính ổn định trên biên dạng lỗi thực tế (ví dụ thiếu khoảng trắng `2.Tên`, tiêu đề nội dòng, bảng biểu) hay không?
- **RQ2 (Căn chỉnh điều khoản & Phục hồi quan hệ):** Kiến trúc ghép 2 tầng có nút giả (*dummy nodes*), kết hợp cắt tỉa chính xác (`E1`–`E5`), tối ưu ghép không cắt chéo (`L2^2` supermodular), Weighted LIS bằng Fenwick Tree và phục hồi Stage 3 (`SPLIT`/`MERGE`/`MANY_TO_MANY`/`CROSS_TYPE`) cải thiện khả năng liên kết điều khoản và khả năng mở rộng trên ngân sách cố định như thế nào so với baseline phẳng và baseline trước AEDD?
- **RQ3 (Ngữ nghĩa pháp lý & Lưới an toàn bảo thủ):** Việc kết hợp trích xuất thực thể ở mức điều khoản (`Decimal` + tiền tệ, ngày/thời hạn, phần trăm, tình thái, tham chiếu chéo) với lưới an toàn bảo thủ (`change_guard`, bất biến `S1`–`S8`) có loại bỏ được các lỗi bỏ sót im lặng (đảo phủ định, định dạng số lạ, xóa cột tiền tệ trong bảng) mà không làm méo bảng phân loại ưu tiên hay không?
- **RQ4 (An toàn vận hành & Cách ly tài nguyên):** Kiến trúc cách ly tiến trình worker kết hợp phòng thủ PDF 3 tầng (`SEC-F15.2-A/B` và mở rộng Linux `I-SB-4`) có bảo vệ dịch vụ trước các mẫu tấn công tài nguyên (ReDoS, cubic diff, combining-mark DoS, PDF stream/ToUnicode/operator/XObject bombs) trong ngưỡng thời gian thực tế (`<= 30s`) hay không?

### 3.2 Định vị đóng góp trung thực
Đồ án không tuyên bố phát minh thuật toán nền tảng mới (như Hungarian, Myers SES hay Fenwick Tree), mà tập trung vào **3 đóng góp kỹ thuật chuyên biệt có kiểm chứng**:
1. **Kiến trúc đường ống so sánh hợp đồng tiếng Việt nhiều tầng (`AEDD Phases 1–7`, `b3-v2`)** giải quyết đồng bộ từ trích xuất PDF an toàn, phân tích cấu trúc, căn chỉnh không cắt chéo, mở rộng quy mô bằng cắt tỉa chính xác không cần nới giới hạn ngân sách, phục hồi tách/gộp, đến so sánh bảng biểu có cấu trúc.
2. **Hệ thống 8 bất biến an toàn hình thức (`S1`–`S8`) và 6 điều kiện cài đặt bắt buộc (`I-SB-1..4`, `I-M7-1`, `I-M8-1`)**, bảo đảm mọi suy thoái ngân sách, xấp xỉ diff hay bước phục hồi heuristic không bao giờ im lặng hạ thấp mức rủi ro của hợp đồng.
3. **Quy trình kỹ thuật và hạ tầng kiểm chứng tái lập** gồm bộ công cụ đo lường phát triển đóng băng (`aedd-dev-v2`, 27 ca tổng hợp), tập Pilot v1 đóng băng chống rò rỉ dữ liệu (`output/contractdiff-pilot-v1`), bộ kiểm thử 10 hạng mục (`1.609` ca backend Windows / `1.658` ca backend Ubuntu Linux, `42` ca frontend Vitest, kiểm chứng differential/property/fuzz) và kiểm toán độc lập theo quy trình `MODE_B`.

---

## 4. Ngăn xếp Công nghệ và Giao diện API

### 4.1 Ngăn xếp công nghệ đã xác minh (`requirements.txt`, `frontend/package.json`)
- **Backend (Python `3.14.3` Windows / `3.14.4` Ubuntu Linux):**
  - Web & Validation: `fastapi==0.143.3`, `uvicorn==0.54.0`, `pydantic==2.14.1`, `starlette==1.8.0`, `python-multipart==0.0.32`.
  - PDF Extraction: `pdfplumber==0.11.10` (dựa trên `pdfminer.six`).
  - Testing: `pytest==9.1.1`, `httpx==0.28.1`.
  - **Điểm nổi bật:** Không phụ thuộc thư viện ML/DL hay SciPy nặng khi chạy production — toàn bộ thuật toán Hungarian/Jonker–Volgenant, TF-IDF + char n-gram, Fenwick Tree Weighted LIS, Patience + Myers SES, và Table Diff đều được cài đặt bằng Python chuẩn tất định (`stdlib`).
- **Frontend (`Node.js 24.x`):**
  - `react@^19.3.1`, `typescript@~7.0.2`, `vite@^8.3.6`, `tailwindcss@^3.4.17`, `lucide-react@^1.77.0`.
  - Kiểm tra chất lượng tĩnh & unit test: `oxlint@^1.90.0`, `vitest@^5.1.1`, `@testing-library/react@^16.3.3`, `jsdom@^31.0.1`.

### 4.2 Bề mặt API công khai (`app/api/router.py`)
| Endpoint | Phương thức | Nhóm | Chức năng chính |
|---|---|---|---|
| `/api/v1/health` | `GET` | Hệ thống | Kiểm tra sức khỏe bất đồng bộ (`async def`), luôn phản hồi ngay cả khi toàn bộ worker đang bận/treo. |
| `/api/v1/documents/extract` | `POST` | Phase A | Trích xuất văn bản PDF an toàn (áp dụng `MAX_TEXT_CHARS`, `safe_filename`, trả về `page_warnings`). |
| `/api/v1/comparisons/text` | `POST` | Phase A | So sánh văn bản phẳng (giữ tương thích ngược `14/14` SHA-256). |
| `/api/v1/comparisons/pdf` | `POST` | Phase A | So sánh PDF phẳng (áp dụng chuẩn hóa NFC bảo toàn span `F-09`, `safe_filename`). |
| `/api/v1/comparisons/structured/text` | `POST` | `b3-v2` | So sánh văn bản có cấu trúc đầy đủ (cây điều khoản, căn chỉnh, quan hệ, bảng biểu, thực thể, cảnh báo). |
| `/api/v1/comparisons/structured/pdf` | `POST` | `b3-v2` | So sánh PDF có cấu trúc đầy đủ trong tiến trình worker cách ly. |

### 4.3 Tóm tắt quy mô mã nguồn *(xác minh từ `git`)*
- **Nguyên mẫu ban đầu (`27a83e4` / `a5e9c60`):** ~185 dòng Python trên 10 tệp, 0 bài test thực tế.
- **Phiên bản Baseline trước AEDD (`6dd3d8c` trên `main`):** `app/` gồm **3.417 LOC** trên 31 tệp Python.
- **Phiên bản tích hợp AEDD (`cfee62a` trên `aedd/integration`):** `app/` gồm **12.529 LOC** trên 36 tệp Python (`+9.607 / -496` dòng); `frontend/src/` gồm **2.136 LOC**; `tests/` bổ sung `+7.262 / -10` dòng trên 21 tệp.
- **Nhánh ứng viên Linux Gate (`3c9c10a` trên `aedd/sec15b-linux-gate`):** mở rộng thêm `app/core/worker.py` (`+891 / -74` dòng lên `1.445` LOC) và `tests/test_pdf_dos_hardening.py` (`+2.786 / -0` dòng).
