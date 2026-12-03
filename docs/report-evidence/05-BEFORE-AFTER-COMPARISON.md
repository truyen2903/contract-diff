# 05. So sánh Cải tiến Trước và Sau AEDD (Before vs. After Comparison)

> **Mục đích tài liệu:** Trình bày bằng chứng đối chiếu định lượng và định tính giữa **Phiên bản Trước AEDD** (`6dd3d8c` / `07d9d2d` — "phiên bản tuần trước") và **Phiên bản Sau AEDD** (`aedd/integration` @ `cfee62a` và nhánh ứng viên `aedd/sec15b-linux-gate` @ `3c9c10a`), kèm các ví dụ thực tế đã được kiểm chứng để viết Chương 5 báo cáo đồ án.  
> **Lưu ý phương pháp luận:** Bộ đo `aedd-dev-v2` là **tập phát triển tổng hợp gồm 27 ca kiểm thử kỹ thuật** (`experiments/aedd/harness.py`), **KHÔNG** phải tập đánh giá khoa học độc lập (holdout) và **KHÔNG** được quy đổi thành Precision, Recall, F1-score hay tỷ lệ chính xác trên hợp đồng thực tế. Tập Pilot v1 (`output/contractdiff-pilot-v1/`) vẫn được giữ đóng băng nguyên vẹn (`0` byte thay đổi so với `6dd3d8c`) và **chưa chạy lại** trên AEDD (`NOT_VERIFIED`).

---

## 1. Bảng So sánh Tiến triển Tổng thể trên Bộ đo `aedd-dev-v2`

*(Nguồn: các tệp JSON kết quả chạy đóng băng `before-6dd3d8c-v2.json` → `after-sec15b-linux-r7-verify.json` trong gói bằng chứng nội bộ và `runs/b3v2-extended-dev-scoring-m9.json`.)*

| Mốc hệ thống | Tệp bằng chứng (`runs/`) | OK | Tất định | Cấu trúc (`struct`) | `dev_over_budget` | `CONTENT` (typed) | `LABEL` (row-level) | `MOVE` (row-level) | `ADD` | `DELETE` | Trạng thái kiểm chứng |
|---|---|---:|---:|---:|---|---:|---:|---:|---:|---:|---|
| **Baseline** (`6dd3d8c`) | `before-6dd3d8c-v2.json` | 26/27 | 27/27 | 1/2 | `422` (`52.900 > 50k`) | 12/242 *(12/12 trừ OB)* | 0/6 | 1/5 | 3/3 | 2/2 | **VERIFIED** (`P0.5-V4-agy.md`) |
| **Demo `07d9d2d`** (`H3a8+SEC-A`) | `after-07d9d2d-combined-verify.json` | 26/27 | 27/27 | 1/2 | `422` (`52.900 > 50k`) | 12/242 | 0/6 | 1/5 | 3/3 | 2/2 | **REPORTED** (H3a8/SEC-A **VERIFIED**) |
| **M2 R2** (`5c4f88b`) | `after-m2-r2-verify.json` | 26/27 | 27/27 | 1/2 | `422` (`52.900 > 50k`) | 12/242 | **4/6** | 1/5 | 3/3 | 2/2 | **VERIFIED** (`SEC15B-M2-R2-codex.md`) |
| **M4** (staging) | `after-m4-staging-verify.json` | 26/27 | 27/27 | **2/2** | `422` (`52.900 > 50k`) | 12/242 | 4/6 | 1/5 | 3/3 | 2/2 | **REPORTED** |
| **M6** (staging) | `after-m6-staging-verify.json` | **27/27** | 27/27 | 2/2 | **`ok` (`0,536s`, `4.003` cặp)** | **242/242** | 4/6 | 1/5 | 3/3 | 2/2 | **REPORTED** (M6 **VERIFIED** bởi Claude) |
| **M9 R2** (`f85334b`, Win) | `after-m9-r2-staging-verify.json` | **27/27** | 27/27 | 2/2 | `ok` (`0,646s`, `4.003` cặp) | **242/242** | 4/6 | 1/5 | 3/3 | 2/2 | **VERIFIED** (`M4-M9-R2-claude.md` §6) |
| **M4 R3** (`fb440b7`, Win) | `after-m4-r3-staging-verify.json` | **27/27** | 27/27 | 2/2 | `ok` (`0,615s`, `4.003` cặp) | **242/242** | 4/6 | 1/5 | 3/3 | 2/2 | Hash **VERIFIED** (`M4-R3-claude.md`); runtime **REPORTED** |
| **Linux R7** (`3c9c10a`, Ubuntu) | `after-sec15b-linux-r7-verify.json` | **27/27** | 27/27 | 2/2 | `ok` (`0,278s`, `4.003` cặp) | **242/242** | 4/6 | 1/5 | 3/3 | 2/2 | Hash **VERIFIED** (`SEC15B-LINUX-R7-codex.md`); runtime **REPORTED** |

### Chứng cứ mở rộng cho 4 ca quan hệ `b3-v2` (`runs/b3v2-extended-dev-scoring-m9.json`, **VERIFIED** bởi Claude)
Vì bộ chấm đóng băng `experiments/aedd/harness.py` (`4cb6259`, cố tình giữ nguyên không sửa) chỉ chấm trên mảng `alignments` cấp dòng, 4 ca quan hệ bậc cao còn lại được xác minh trực tiếp trên `result["relations"]`:
- `dev_moved_paragraph` (`M5`): `PARAGRAPH_MOVE` (`confidence=1.0`), khớp chính xác ký tự `(25, 56) → (118, 149)` (**1/1 MOVE**).
- `dev_split` (`M7`): `ONE_TO_MANY_SPLIT` (`confidence=0.885`, `VERBATIM_POSITIONAL_SPLIT_MATCH`), liên kết `old n0002 → new n0002 + n0003` kèm `label_change={new_label: "2", kind: "ADDED", new_span: (0, 1)}` (**1/1 MOVE + 1/1 LABEL**).
- `dev_merge` (`M7`): `MANY_TO_ONE_MERGE` (`confidence=0.885`, `VERBATIM_POSITIONAL_SPLIT_MATCH`), liên kết `old n0002 + n0003 (DELETED "2") → new n0002` (**1/1 MOVE + 1/1 LABEL**).
- `dev_table_reorder` (`M8`): `TABLE_ROW_MOVE` (`confidence=0.95`), khớp chính xác `(48, 66) → (87, 105)` kèm `TABLE_REQUIRES_MANUAL_REVIEW` (**1/1 MOVE**).
- **Tổng hợp độ phủ phát triển (dòng + quan hệ `b3-v2`):** `27/27 ok`, `27/27 tất định`, `2/2 cấu trúc`, `CONTENT 242/242`, `LABEL 6/6` (`4` dòng + `2` quan hệ), `MOVE 5/5` (`1` dòng + `4` quan hệ), `ADD 3/3`, `DELETE 2/2`.

---

## 2. Bảng Đối chiếu Đóng Toàn bộ 23 Nhóm Lỗi Kiểm toán P0.2 (`6dd3d8c` → `cfee62a` / `3c9c10a`)

| Mã lỗi | Mức độ | Hành vi Trước AEDD (`6dd3d8c`) | Mốc xử lý | Hành vi & Kết quả Sau AEDD | Nguồn & Trạng thái |
|---|---|---|---|---|---|
| **F-01A/B** | Critical | `1,000.50 USD → 100050 USD` và `0,025% → 25%` báo `FORMATTING_ONLY`, `LOW`, `needs_review=False`. | H1-H2 (`f24137a`) | `MODIFIED CRITICAL review=True`, `MONEY_CHANGE (1000.5→100050 USD)` & `PERCENTAGE_CHANGE (0.025→25%)`. | **VERIFIED** (`H-R4-agy.md`), **REPORTED** (`audit-p02-after-m9-staging.txt`) |
| **F-02** | Critical | Khoản sửa nhiều trong cùng điều bị tách thành `DELETED + ADDED`. | M3 (`8ca82b6`) | Ghép thành `MODIFIED CRITICAL review=True STAGE1_INTRA s=0.424`, bắt `MONEY_CHANGE (100M→150M VND)`. | **VERIFIED** (`M3-M9-STAGING-R-independent.md` §5 M3) |
| **F-14** | Critical | ReDoS chuỗi chữ số: `2k=2,1s`, `4k=8,1s`, `8k=33,5s`. | H1-H2 (`f24137a`) | Quét tuyến tính $O(N)$: `2k=0,00s`, `4k=0,01s`, `8k=0,01s` (`>3.000×` nhanh hơn ở 8k). | **VERIFIED** (`quality-gates.json#H1-H2`) |
| **F-03A/B/C** | High | `MOVED` bị hạ `HIGH→MEDIUM`; `30→90 ngày` có `needs_review=False`; `đồng→VND` che lời văn xuống `LOW`. | H3a8 + M2 + M3 | Giữ `HIGH` cho `MOVED`; `30→90 ngày` bật `HIGH review=True`; `is_polarity_safe_format_only` ngăn che sửa lời văn (`121` cặp Codex + `11` ca Claude). | **VERIFIED** (`H3a8-SEC15A-R-codex.md`, `SEC15B-M2-R2-codex.md`, `M4-M9-R2-claude.md`) |
| **F-04, F-05, F-06A/C** | High | Số bằng chữ dài, đảo cực `"cam kết → không cam kết"`, ngày chấm `15.03.2026` / `tháng 12 năm 2026→2027` im lặng `0` delta. | H3a8 (`2239b82`) | Lưới an toàn `change_guard` gắn `UNEXPLAINED_NUMBER_CHANGE` / `UNEXPLAINED_NEGATION_CHANGE` với `review=True` mà không méo `review_priority`. | **VERIFIED** (`H3a8-SEC15A-R-codex.md`) |
| **F-07.1–7.5** | Medium | Rớt `điểm đ`; `"khoản nêu trên→điều này"` báo format-only; `Điều 2→ĐIỀU 2` báo giả `RENUMBERED`; lặp `"KHOẢN KHOẢN 1"`. | M2 R2 (`5c4f88b`) | Đủ `ĐIỂM Đ`; bắt `UNRESOLVED_CROSS_REFERENCE CRITICAL`; khóa $\kappa$ loại trừ `RENUMBERED` giả và hiển thị đổi định dạng ở UI (`M2-B2`). | **VERIFIED** (`SEC15B-M2-R2-codex.md`) |
| **F-08, F-10** | Med/Low | Cửa sổ `%` tràn câu sau; tình thái kế thừa bỏ qua `"bên phải"`. | M3 (`8ca82b6`) | `_is_sentence_period` (`TP.`, `Q.`) chặn tràn câu; áp lọc `"bên phải"` và trần thực thể cho tình thái kế thừa. | **VERIFIED** (`M3-M9-STAGING-R-independent.md` §5 M3) |
| **F-09** | Medium | Phase A báo giả diff giữa NFC và NFD tiếng Việt. | M9 (`cfee62a`) | So sánh trên khóa NFC nhưng giữ nguyên span thô (`NFC vs NFD` trả `[]`), giữ nguyên `14/14` compat. | **VERIFIED** (`M3-M9-STAGING-R-independent.md` §5 M9) |
| **F-11, F-12** | High | HTML export lược mất dòng `UNCHANGED` cần review và bỏ sót `page_warnings`. | H3a8 + M2 | `report.ts` & `App.tsx` hiển thị đầy đủ cảnh báo trang, cảnh báo tài liệu và nút xuất ngay cả khi `alignments=[]`. *(Lưu ý `T-7`: API `result.warnings` giữ nguyên lược đồ cũ.)* | **VERIFIED** (`H3a8-SEC15A-R-codex.md`, `m9-responsive-e2e-chrome.json`) |
| **F-13** | Medium | `StructuralTree` gập nhánh tuyến tính làm ẩn `SIGNATURE` và khoản thêm từ điều khác. | M9 (`cfee62a`) | Xây bản đồ cha `parent_id` chính xác trong `StructuralTree.tsx`. | **VERIFIED** (`M3-M9-STAGING-R-independent.md` §5 M9) |
| **F-15.2** | High | Thiếu streaming `MAX_TEXT_CHARS`, rò rỉ cache `get_textmap`, không chặn bom PDF & thiếu trần RAM OS. | SEC-A + SEC-B Win + Linux R1–R7 | SEC-A (`page.close()`, streaming) & SEC-B Win (`768 MiB` Job Object, Layer B/C, `2×94p` HTTP 200 `21,425s`) **APPROVED**. Linux R7 (`3c9c10a`): `RLIMIT_DATA=768 MiB`, `25 ms` `VmHWM` (`I-SB-4` **APPROVED**), còn **Blocker `R7-1` OPEN**. | **VERIFIED** (`H3a8-SEC15A-R-codex.md`, `SEC15B-R3-codex.md`, `SEC15B-LINUX-R7-codex.md`) |
| **F-16** | High | Bùng nổ bậc ba `800` token = `4,401s`; từ chối oan 422 trên điều khoản 3.000 token sửa 1 từ. | M9 R1–R2 (`cfee62a`) | `800` token = **`0,1907s` (`23,1×`)**; `1.400` token = `0,3091s` (`PARTIAL` + `HIGH`); 3.000 token = `0,2544s` `COMPLETE`; 3.000 token + bảng = `1,897s` HTTP 200. | **VERIFIED** (`M3-M9-STAGING-R`, `M4-M9-R2-claude.md`); **REPORTED** (`m9-hardening-benchmarks.json`) |
| **F-17, F-18** | Med/Low | Rò rỉ thư mục tạm `contractdiff-*`; 2/3 route upload phản chiếu tên tệp path traversal. | M9 (`cfee62a`) | Quét thư mục tạm có dấu chủ sở hữu & từ chối symlink/junction; `safe_filename()` áp dụng `3/3` route. | **VERIFIED** (`M3-M9-STAGING-R`, `security-audit-aedd-integration-cfee62a.json`) |
| **F-19** | High | Ghép chéo trên các điều khoản trùng lặp có dịch chuyển (báo giả `MOVED_AND_MODIFIED`). | M3 (`8ca82b6`) | Phá hòa nguyên $L_2^2$ siêu mô-đun: **`0/1.500`** lệch ma trận vét cạn, **`0/800`** cắt chéo trên bố cục trùng lặp (Claude). | **VERIFIED** (`M3-M9-STAGING-R-independent.md` §5 M3) |
| **F-20** | Low | Ghép thực thể tham lam bất đối xứng khi đảo `(old, new)`. | M9 (`cfee62a`) | Hungarian số nguyên đối xứng: **`0/6.000`** bất đối xứng trên opcode đối chiếu (Claude). | **VERIFIED** (`M3-M9-STAGING-R-independent.md` §5 M9) |
| **F-21, F-22** | High | Hợp đồng 361 KB (`6,35M > 5M`), bài 2,4 KB một dòng (`5,66M > 5M`), `dev_over_budget` (`52.900 > 50k`) lỗi 422. | M3 + M4 + M6 | Vector hóa 1 lượt + cắt tỉa `E1–E5` + giới hạn tiêu đề: `dev_over_budget` `52.900→4.003` cặp (`13,2×`), `ok` (`0,536s` Win / `0,278s` Linux), giữ nguyên 100% giới hạn; `dev_long_inline` `score_work` giảm `25,3×`. | **VERIFIED** (`M3-M9-STAGING-R-independent.md` §5 M6) |
| **F-23** | Medium | Đọc PDF lặp, `page_line_words` $O(WL)$, xác thực trùng, xuất HTML $O(N^2)$. | SEC-B + M4 R3 + M9 | `_extract_page_fast` (`0/25p` sai khác), Segment Tree `page_line_words` (`0/160.000` sai khác), `indexNodes()` `Map` + `4 MiB` cap. | **VERIFIED** (`SEC15B-M2-R2-codex.md`, `M4-R3-claude.md`) |
| **P1-NOSPACE, P2-LABEL** | High | `2.Tên` bị nuốt (`struct 1/2`); đánh số lại không phát chứng cứ (`LABEL 0/6`). | M4 + M2 + M7 | `struct 2/2`; `LABEL 4/6` (cấp dòng) + `2/2` (`dev_split`/`dev_merge` trong `relations`) = `6/6`. | **VERIFIED** (`SEC15B-M2-R2-codex.md`, `M3-M9-STAGING-R`) |
| **A-N7** | Low | `40.000` dấu tổ hợp gây `~13,9s` bậc hai trong `NFC`. | M9 (`cfee62a`) | Trần `MAX_COMBINING_MARKS_PER_CHAR = 16` từ chối `40.000` dấu HTTP 422 trong **`0,20s`** (`~70×`). | **VERIFIED** (`M3-M9-STAGING-R-independent.md` §5 M9) |

---

## 3. Các Ví dụ Thực tế Đã được Kiểm chứng (Trước vs. Sau)

1. **Lỗi nhảy 100× tiền tệ (`F-01A` — `"1,000.50 USD"` → `"100050 USD"`):**
   - *Trước (`P0.2-agy.md`):* Cả hai bị đọc thành `100050` → `FORMATTING_ONLY`, `LOW`, `needs_review=False`.
   - *Sau (`audit-p02-after-m9-staging.txt` L2–3):* `MODIFIED`, `CRITICAL`, `needs_review=True`, `MONEY_CHANGE (is_value_changed=True, '1000.5 USD' → '100050 USD')`.
2. **Lỗi nhảy 1.000× lãi suất (`F-01B` — `"0,025%/ngày"` → `"25%/ngày"`):**
   - *Trước (`P0.2-agy.md`):* Cả hai bị đọc thành `25` → `FORMATTING_ONLY`, `LOW`, `needs_review=False`.
   - *Sau (`audit-p02-after-m9-staging.txt` L4–5):* `MODIFIED`, `CRITICAL`, `needs_review=True`, `PERCENTAGE_CHANGE (is_value_changed=True, '0.025 DAY' → '25 DAY')`.
3. **Đảo cực phủ định nghĩa vụ (`F-05` — `"Bên A cam kết bảo hành..."` → `"Bên A không cam kết bảo hành..."`):**
   - *Trước (`P0.2-agy.md`):* Cả hai trích ra `OBLIGATION("cam kết")` rồi triệt tiêu → `0` delta, `MEDIUM`, `needs_review=False`.
   - *Sau (`audit-p02-after-m9-staging.txt` L17–18, `H3a8-SEC15A-R-codex.md`):* `MODIFIED`, `MEDIUM`, `needs_review=True`, `warnings=['UNEXPLAINED_NEGATION_CHANGE']`.
4. **Đổi chữ hoa/thường tiêu đề điều (`F-07.4` / `M2-B2` — `"Điều 2. Bảo mật."` → `"ĐIỀU 2. Bảo mật."`):**
   - *Trước (`6dd3d8c`):* Gán nhầm `RENUMBERED`, chèn `"ĐIỀU 2": "ĐIỀU 2"` vào `renumbered_targets` và bật cảnh báo giả `HIGH INTERNAL_CROSS_REFERENCE_RISK` lên mọi điều có trích dẫn.
   - *Sau (`SEC15B-M2-R2-codex.md` §M2-B2):* `label_change == null` (không báo giả đánh số lại/rủi ro tham chiếu), nhưng `rowHasVisibleChange` cùng vùng nổi trên `node.number_span` vẫn hiển thị rõ `1` thay đổi định dạng ở UI và báo cáo HTML.
5. **Tiêu đề khoản thiếu khoảng trắng (`P1-NOSPACE` — `2.Tên người nhận` trong `dev_heading_no_space`):**
   - *Trước (`before-6dd3d8c-v2.json`):* Phân tích thành `[['ARTICLE', 'Điều 1'], ['CLAUSE', '1']]` (Khoản `2` bị nuốt).
   - *Sau (`after-m4-r3-staging-verify.json`, `M3-M9-STAGING-R` §5 M4):* Tách đúng `[['ARTICLE', 'Điều 1'], ['CLAUSE', '1'], ['CLAUSE', '2']]` trong khi vẫn loại trừ đúng số thập phân/ngày/tiền tệ (`2.75 triệu`, `07.11.2034`, `1.JPY`, `1.PDF`).
6. **Khả năng mở rộng không tăng trần ngân sách (`M6` — `dev_over_budget`):**
   - *Trước (`before-6dd3d8c-v2.json`):* HTTP 422 `ALIGNMENT_BUDGET_EXCEEDED` (`pairs 52.900 > 50.000`), `CONTENT 0/230`.
   - *Sau (`after-m6-staging-verify.json`, `after-sec15b-linux-r7-verify.json`):* `ok` với `pairs = 4.003` (giảm `13,2×`), `score_work = 510.421`, `index_postings = 5.631`, `lis = 2.070`, `CONTENT 230/230`, thời gian `0,536s` (Windows) / `0,278s` (Ubuntu Linux).
7. **Xóa cột `Tiền tệ` trong bảng biểu (`M8` Case E — `I-M8-1` Phần 1, Claude `VERIFIED`):**
   - *Trước (tiền M8):* Không có diff bảng theo cột/ô; xóa cột tiền tệ dễ mất ngữ cảnh rủi ro tiền tệ của cả dòng.
   - *Sau (`M8`):* Sàn an toàn toàn dòng chạy trên mọi cặp dòng bảng khớp có `old_line != new_line` bất kể trạng thái dòng, lập tức đánh dấu **`CRITICAL`**.
8. **Chặn cấp phát bộ nhớ `160 MiB` dưới trần `128 MiB` trên Linux (`SEC15B` Linux R7):**
   - *Trước (`cfee62a` trên Ubuntu, `known-issues.md` L197–198):* `RLIMIT_DATA = unlimited` và watchdog `100 ms` `VmRSS` chạy sau `READY` khiến cấp phát `160 MiB` (~`72,1 ms`) lọt lưới (`3/10`–`5/10` lần fail) hoặc vọt lên `243,9 MiB` trước khi bị `SIGKILL`.
   - *Sau (`3c9c10a`, `sec15b-linux-r7-verification.json`, `REPORTED`):* Kernel `RLIMIT_DATA = 128 MiB` chặn đồng bộ bằng `MemoryError` trong **`0,03 ms`**, `VmHWM` giữ nguyên `25,79 → 25,80 MiB` (`+0,01 MiB`, không vọt trần vật lý). *(Ghi chú trung thực: nhánh Linux R7 hiện ở trạng thái `CHANGES_REQUIRED` do Blocker `R7-1` ở đường ghi failed-registry khi fault-injection `MemoryError`.)*
