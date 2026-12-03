# 02. Phân tích Hiện trạng Phiên bản Baseline (Trước AEDD — "Phiên bản Tuần Trước")

> **Mục đích tài liệu:** Ghi nhận đầy đủ lịch sử tiến hóa, số liệu thực nghiệm và các lỗ hổng kỹ thuật/thuật toán/bảo mật của phiên bản **Baseline trước AEDD** (`main` @ `6dd3d8c` và giai đoạn chuyển tiếp `phase-a-hardening` @ `07d9d2d`), làm chuẩn đối chiếu khách quan cho phần cải tiến AEDD M2–M9 trong Chương 2 và Chương 5 báo cáo đồ án.

---

## 1. Lịch sử Tiến hóa Trước giai đoạn AEDD M2–M9

| Giai đoạn | Mốc commit / Tài liệu nguồn | Đặc điểm chính & Kiểm chứng | Hạn chế còn tồn tại |
|---|---|---|---|
| **Giai đoạn 0: Nguyên mẫu đầu tiên** | `27a83e4` → `a5e9c60` (`docs/implementation/phase-a-report.md`) | ~185 LOC trên 10 tệp Python; trích PDF phẳng bằng `pdfplumber`, diff bằng `SequenceMatcher`. | 0 unit test thực tế; `is_identical` mâu thuẫn `changes == []`; không kiểm tra kích thước/số trang/loại tệp; dễ treo server. |
| **Giai đoạn 1: Phản biện & Kế hoạch v2** | `3304f00` (`docs/ke-hoach-trien-khai-do-an-v2.md`, `docs/phan-bien/codex-phuong-phap-ky-thuat.md`, `antigravity-argon-hoi-dong.md`) | Phản biện kỹ thuật (38 phát hiện `F01–F38` + `M01–M06`) và hội đồng (13 phát hiện + 8 câu hỏi) giúp cắt bỏ OCR/CUAD khỏi lõi bắt buộc và định hình thiết kế 2 tầng, `own_text` vs `subtree_text`, dummy nodes, Weighted LIS. | Mới dừng ở thiết kế kiến trúc, chưa triển khai đầy đủ cơ chế tối ưu và an toàn. |
| **Giai đoạn 2: Phase A Hardening & Cách ly tiến trình** | `e2df6c2` (`docs/implementation/phase-a-report.md`, `process-isolation-design.md`) | Đóng lỗi treo PDF lặp (`R-LOOP`) và diff nặng (`R-CPU`) bằng tiến trình worker `spawn` (`MAX_ACTIVE_WORKERS = 2`, timeout `30s`, hợp đồng lỗi `503/504/500`); đạt **126/126** pytest + kiểm tra Uvicorn thực (`H1`). | Ghi nhận rõ các rủi ro mở: `R-BOMB` (chưa có giới hạn RAM OS cho worker), `R-TEMP`, `R-ORPHAN`, `R-HANDLE`, `R-SLOT`. |
| **Giai đoạn 3: Mission #7 RC (B1–B3 & Frontend)** | `0f9ecba` → `ecb81e7` (`docs/implementation/mission7-report.md`) | Bổ sung parser B1, căn chỉnh B2, thực thể & ưu tiên rà soát B3, giao diện React/TS và xuất báo cáo HTML tĩnh; đạt **383 passed** pytest (60,38s), **9 passed** Vitest, `14/14` Phase A compat, kiểm chứng trình duyệt Chrome 5 viewport. | Chưa kiểm chứng Linux sạch, CI từ xa, `npm audit` ngoại tuyến; ngân sách căn chỉnh và ngữ nghĩa dễ bị vượt trên tài liệu lớn. |
| **Giai đoạn 4: Tối ưu Option 1 & Option 4** | `812369` → `604e818` (`docs/implementation/optimization-stage-status.md`) | Bổ sung bộ nhớ đệm thành phần lexical/title trong `MatchingLevel` + ngưỡng ngắn mạch `tau_lex_floor` (Option 1) và trạng thái `semantic_stage = INCOMPLETE_BUDGET` (Option 4) để giữ diff B2 khi B3 chạm trần ngân sách. | Chưa giải quyết căn nguyên độ phức tạp $O(N^2)$ khi sinh cặp ứng viên và double-counting vectorization. |
| **Giai đoạn 5: Chốt mốc Baseline Pilot v1 (Trước AEDD)** | **`6dd3d8c`** (`main`, tag `checkpoint-opt14-20261130`) | Đóng băng gói `output/contractdiff-pilot-v1/` (Git tree OID `8f7f122516be0328ca3d8b1e8e9e7e7804e572bb`, 372 tệp) và ghi nhận điểm chạy chuẩn `run-20261130-02` + bộ đo phát triển `before-6dd3d8c-v2.json`. | Chứa 23 nhóm lỗi được phát hiện trong kiểm toán độc lập P0.2 (`F-01`–`F-23`, `P1-NOSPACE`, `P2-LABEL`). |
| **Giai đoạn 6: Gia cố khẩn cấp AEDD sớm (Mốc Demo hiện tại)** | `f24137a` (`H1-H2`) → `4cb6259` (`P0.3`) → `2239b82` (`H3a8`) → **`07d9d2d`** (`SEC-F15.2-A`, nhánh `phase-a-hardening`) | Sửa lỗi phân tích số & ReDoS (`F-01`, `F-14`), đóng băng harness `aedd-dev-v2`, xây lưới an toàn `change_guard` (`DEC-SAFE-20261201`), và thêm giới hạn streaming `MAX_TEXT_CHARS` + `page.close()`; đạt **1.495/1.495** pytest, **31/31** Vitest, Gate 6 `APPROVED` (Codex). | Chưa có phòng thủ PDF DoS sâu (`SEC-F15.2-B`) và toàn bộ 8 mốc kiến trúc/thuật toán `M2`–`M9` (vẫn lỗi `dev_over_budget`, `LABEL 0/6`, `MOVE 1/5`, `struct 1/2`, không có table diff / stage 3 recovery / F-16 fix). |

---

## 2. Kết quả Baseline trên Tập Pilot v1 Đóng băng (`6dd3d8c`)

*(Nguồn: `output/contractdiff-pilot-v1/evaluation/run-20261130-02/report.md`, `VERIFIED` từ báo cáo đánh giá đóng băng. Tập Pilot v1 là `pilot_review` gồm 6 cặp văn bản — 3 cặp mẫu hợp đồng tự nhiên `N01–N03` thuộc 2 cụm bảo thủ `A-PPA` / `B-CONSTRUCTION` và 3 cặp bảng kiểm soát `T01–T03`, tổng 127 vùng rà soát gồm 126 vùng có thay đổi và 1 ca đối chứng không đổi `T03`. Đây là số liệu chẩn đoán trước AEDD, **KHÔNG** phải chỉ số Precision/Recall/F1 khoa học; tập Pilot v1 hiện vẫn được giữ đóng băng 100% và **chưa chạy lại** trên nhánh AEDD M2–M9 để tránh rò rỉ dữ liệu.)*

### 2.1 Khả năng hoàn tất xử lý trên văn bản chuẩn (`canonical text`)
- **So sánh có cấu trúc (`compare_structured_text`, cấu hình mặc định):**
  - Chỉ hoàn tất **4/6 cặp**: `N03` (`1,418s`), `T01` (`0,694s`), `T02` (`0,667s`), `T03` (`0,590s`).
  - **Bị từ chối HTTP 422 `ALIGNMENT_BUDGET_EXCEEDED` trên 2/6 cặp:**
    - `N01` (60 vùng thay đổi): dừng sau `2,308s` tại `STAGE2_ORPHAN_CLAUSE` do `score_work = 5.000.042 > 5.000.000`.
    - `N02` (18 vùng, trong đó phân rã `C014` = 28 sự kiện và `C018` = 143 sự kiện): dừng sau `2,345s` tại pha B3 tokenization do `b3_token_ops = 20.112 > 20.000`.
- **So sánh phẳng (`compare_text`):** Hoàn tất **6/6 cặp** (`N01` `2,259s`, `N02` `0,876s`, `N03` `0,691s`, `T01` `0,392s`, `T02` `0,333s`, `T03` `0,000s`).

### 2.2 Chẩn đoán phạm vi bao phủ (Span-touch Coverage — không phải F1)
- **So sánh có cấu trúc:** Chạm được **48/126** vùng thay đổi (100% `48/48` trên 4 cặp thành công; **78/126** vùng không có kết quả do `N01`/`N02` bị từ chối 422); ca đối chứng `T03` đạt **0/1** báo động giả; trên `N03`, **32/36** vùng thay đổi hai phía nằm cùng một bản ghi dự đoán.
- **So sánh phẳng:** Chạm được `126/126` vùng (`T03`: `0/1`), nhưng trên `N02` chỉ có **7/19** sự kiện (`C014`) và **13/136** sự kiện (`C018`) có đủ cả hai phía trong cùng một khối diff — phần lớn các di chuyển/thay đổi bị xé thành các đoạn xóa/thêm tách rời.
- **Điểm yếu rõ rệt trên bảng biểu (`T01`):** Cặp `T01` gồm 7 ô sửa đổi + 1 dòng thêm/xóa/di chuyển, nhưng hệ thống Baseline cấu trúc chỉ phát ra **duy nhất 1 nút `PARAGRAPH MODIFIED`** (không nhận diện nút `TABLE`, không có diff ô/dòng, chỉ 2/7 ô sửa nằm cùng khối diff và bỏ sót `MONEY_CHANGE`).

### 2.3 Khả năng xử lý trên PDF nguồn đầy đủ (`compare_structured_document`)
- **0/3 cặp PDF thành công** — cả 3 đều bị từ chối HTTP 422 `ALIGNMENT_BUDGET_EXCEEDED` vì vượt `score_work > 5.000.000`:
  - `N01` PDF (`17,583s`): `vectorization: score_work 5.064.921 > 5.000.000`
  - `N02` PDF (`20,235s`): `STAGE1_ARTICLE: score_work 5.001.919 > 5.000.000`
  - `N03` PDF (`13,086s`): `STAGE1_ARTICLE: score_work 5.002.397 > 5.000.000`

---

## 3. Kết quả Baseline trên Bộ đo Phát triển `aedd-dev-v2` (`6dd3d8c` và `07d9d2d`)

*(Nguồn: `before-6dd3d8c-v2.json` với `repeat=5` và `after-07d9d2d-combined-verify.json` với `repeat=1` — bộ 27 ca tổng hợp kỹ thuật, không phải tập holdout khoa học.)*

| Chỉ số kỹ thuật (`aedd-dev-v2`) | Baseline `6dd3d8c` | Giai đoạn `07d9d2d` (`H3a8 + SEC-A`) | Nguyên nhân lỗi ở Baseline |
|---|---:|---:|---|
| Số ca thành công (`OK`) | **26/27** | **26/27** | Ca `dev_over_budget` bị từ chối `ALIGNMENT_BUDGET_EXCEEDED` (`STAGE1_ARTICLE: pairs 52.900 > 50.000`). |
| Tính tất định (`Deterministic`) | 27/27 | 27/27 | Đạt yêu cầu tất định. |
| Kiểm tra cấu trúc (`Structure`) | **1/2** | **1/2** | Ca `dev_heading_no_space` (`2.Tên...` không có khoảng trắng) bị nuốt vào khoản trước (`P1-NOSPACE`). |
| `CONTENT` (typed) | **12/242** | **12/242** | 230/242 mục nằm trong `dev_over_budget` bị mất trắng do lỗi 422 (`12/12` nếu trừ `dev_over_budget`). |
| `LABEL` (row-level typed) | **0/6** | **0/6** | Chưa có trường chứng cứ `LabelChange` cho điều/khoản bị đánh số lại (`P2-LABEL`). |
| `MOVE` (row-level typed) | **1/5** | **1/5** | Chỉ bắt được `dev_moved_article`; bỏ sót `dev_moved_paragraph`, `dev_split`, `dev_merge`, `dev_table_reorder`. |
| `ADD` / `DELETE` (typed) | 3/3 & 2/2 | 3/3 & 2/2 | Hoạt động bình thường ở các ca nhỏ. |

---

## 4. Tổng hợp 23 Nhóm Lỗi Kiểm toán Độc lập P0.2 trên Baseline (`6dd3d8c`)

*(Nguồn: `.orchestration/reviews/P0.2-agy.md` và `.orchestration/known-issues.md`, được tái lập thực chứng qua `.orchestration/repro/audit_p02.py`.)*

### 4.1 Các lỗi Nghiêm trọng (Critical — 3 lỗi)
1. **`F-01` (Sai lệch phân tích số im lặng):** Hàm `_decimal()` xóa nhầm dấu thập phân khiến `1,000.50 USD` → `100050 USD` (chênh lệch 100×) và `0,025%` → `25%` (chênh lệch 1.000×) đều bị kết luận là `FORMATTING_ONLY`, mức `LOW`, `needs_review=False`.
2. **`F-02` (Tách sai điều khoản sửa nhiều thành Xóa + Thêm):** Trong `MatchingLevel.recover()`, các khoản cùng điều có độ tương đồng trung bình (`0.40 <= s_local < 0.65`) bị ghi đè bởi nhánh `ORPHAN` (`lex < 0.60`), khiến một khoản bị chỉnh sửa nội dung tách thành `DELETED` + `ADDED` thay vì `MODIFIED`.
3. **`F-14` (Lỗ hổng ReDoS $O(N^2)$ trên chuỗi chữ số):** Biểu thức chính quy tiền tệ/phần trăm/thời hạn quay lui bậc hai trên chuỗi số dài: **2.000 chữ số = `2,1s`, 4.000 = `8,1s`, 8.000 = `33,5s`** mà không bị ngân sách nào chặn lại, đủ sức đánh sập 2 worker slot (`503 SERVER_BUSY`).

### 4.2 Các lỗi Mức Cao (High — 12+ nhóm lỗi)
- **`F-03A / B / C` (Mâu thuẫn bảng ưu tiên & cờ rà soát):** `F-03A`: khoản `MOVED` nguyên văn xuyên điều bị hạ từ `HIGH` xuống `MEDIUM` kèm tín hiệu giả `TEXT_EDIT`; `F-03B`: thay đổi thời hạn (`30 → 90 ngày`) có `HIGH` nhưng `needs_review=False`; `F-03C`: delta tiền tệ dạng `FORMATTING_ONLY` (`đồng → VND`) che lấp hoàn toàn phần sửa lời văn quan trọng trong cùng khoản xuống `LOW`.
- **`F-04`, `F-05`, `F-06A/C` (Bỏ sót im lặng số bằng chữ, đảo cực phủ định, ngày tháng):** Số bằng chữ vượt cửa sổ 24 ký tự (`F-04`), đảo nghĩa `"cam kết"` → `"không cam kết"` bị rút gọn trùng `OBLIGATION` rồi triệt tiêu (`F-05`), và ngày ngăn cách bằng dấu chấm `15.03.2026` hoặc `tháng 12 năm 2026 → 2027` (`F-06`) đều trả về `0` delta, `needs_review=False`.
- **`F-15.2` (Lỗ hổng PDF DoS đa hướng):** Thiếu kiểm soát streaming `MAX_TEXT_CHARS` trên `/documents/extract`, `flush_cache()` vẫn giữ `get_textmap` `lru_cache` gây rò rỉ RAM tuyến tính theo số trang, và hoàn toàn không có lớp chặn bom `FlateDecode` (`299 KiB → 602 MiB`), `ToUnicode` (`8k → 1,6M` ký tự), bom toán tử đồ họa (`3 KiB / 100k` hình chữ nhật → `398 MiB / 51,7s`), hay giới hạn RAM cấp hệ điều hành cho worker.
- **`F-16` (Bùng nổ bậc ba khi diff token xen kẽ):** `difflib.SequenceMatcher` trên chuỗi token xen kẽ đạt `0,522s` ở 400 token và **`4,401s` ở 800 token** (tăng `8,43×` khi gấp đôi đầu vào), trong khi ngưỡng sản phẩm cũ `n * m > 2.000.000` lại từ chối oan điều khoản hợp lệ 3.000 token chỉ sửa 1 từ.
- **`F-19` (Ghép chéo trên các điều khoản trùng lặp có dịch chuyển):** Phá hòa theo chuẩn $L_1$ kết hợp sai số dấu phẩy động IEEE-754 tạo ghép chéo trên các khoản trùng lặp đã sửa, gây báo giả `MOVED_AND_MODIFIED`.
- **`F-21A/B` & `F-22` (Vượt ngân sách trên tài liệu hợp lệ):** Vector hóa đếm trùng cây con và ghép vét cạn $O(N^2)$ khiến hợp đồng hợp lệ 361 KB (`score_work = 6,35M > 5M`), bài 2,4 KB một dòng (`F-22`, `title_work = 5,66M > 5M`), và `dev_over_budget` (`52.900 > 50.000` cặp) bị lỗi HTTP 422.
- **`P1-NOSPACE` & `P2-LABEL`:** Thiếu hỗ trợ tiêu đề khoản không dấu cách (`2.Tên`) và thiếu cấu trúc bằng chứng đánh số lại (`LabelChange`).
- **`F-11` & `F-12` (Giao diện & xuất HTML bỏ sót cảnh báo):** Báo cáo HTML lược mất dòng `UNCHANGED` có `needs_review=True` và giao diện che khuất `page_warnings` của PDF scan/rỗng.

### 4.3 Các lỗi Mức Trung bình & Thấp (`F-07`–`F-10`, `F-13`, `F-17`, `F-18`, `F-20`, `F-23`, `A-N7`)
- **`F-07.1–7.5`:** Tham chiếu chéo bỏ sót ký tự `đ` (`điểm đ`), chuẩn hóa sai `"khoản nêu trên"` → `"điều này"`, nhầm chữ hoa/thường `Điều 2 → ĐIỀU 2` là đánh số lại, và lặp chuỗi `"KHOẢN KHOẢN 1"`.
- **`F-08`, `F-09`, `F-10`:** Cửa sổ `%` tràn qua dấu chấm sang câu kế tiếp (`F-08`); Phase A chưa chuẩn hóa NFC làm báo giả diff giữa tiếng Việt dựng sẵn (NFC) và tổ hợp (NFD) (`F-09`); tình thái kế thừa bỏ qua bộ lọc danh từ `"bên phải"` (`F-10`).
- **`F-13`, `F-17`, `F-18`, `F-20`, `F-23`, `A-N7`:** Lỗi gập cây theo thứ tự tuyến tính ở `StructuralTree` (`F-13`); rò rỉ thư mục tạm `contractdiff-*` khi worker sập (`F-17`); phản chiếu tên tệp chưa lọc đường dẫn `../../../etc/passwd` ở 2/3 route upload (`F-18`); ghép thực thể tham lam bất đối xứng khi đảo `(old, new)` (`F-20`); đọc PDF lặp nhiều lượt và xác thực trùng (`F-23`); lỗ hổng bậc hai trong Python `unicodedata.normalize("NFC")` khi chèn `40.000` dấu tổ hợp liên tiếp (`~13,9s`, `A-N7`).

---

## 5. Kết luận Phân tích Baseline

Phiên bản trước AEDD (`6dd3d8c` / `07d9d2d`) đã chứng minh tính khả thi của kiến trúc tách cấu trúc và cách ly tiến trình, nhưng còn **3 điểm nghẽn căn bản ngăn cản ứng dụng thực tế**:
1. **Độ tin cậy an toàn ngữ nghĩa chưa khép kín** (lỗi số học, phủ định, ranh giới câu, đánh số lại, mất rủi ro khi gộp/bảng).
2. **Khả năng mở rộng thuật toán còn bậc hai/bậc ba** (từ chối HTTP 422 trên `N01`/`N02`, 3/3 PDF Pilot v1, và `dev_over_budget`; treo CPU trên `F-16`, `F-M4-1/2`, `A-N7`).
3. **Phòng thủ PDF DoS và bảo mật hệ thống chưa toàn diện** (thiếu giới hạn RAM worker cấp OS và kiểm soát luồng/toán tử PDF ở tầng trích xuất).

Toàn bộ chu kỳ **AEDD (M2–M9 + SEC-F15.2-B + Linux Gate)** được thiết kế có hệ thống để giải quyết từng điểm nghẽn này mà **không nới lỏng các giới hạn an toàn hiện có** và **không phá vỡ tương thích ngược Phase A (`14/14`)**.
