# 12. Đề cương Chi tiết Báo cáo Đồ án Tốt nghiệp cho Microsoft Word (Report Outline)

> **Mục đích tài liệu:** Khung sườn hoàn chỉnh theo chuẩn báo cáo đồ án tốt nghiệp đại học tại Việt Nam, ánh xạ trực tiếp từng chương/mục với các tệp bằng chứng `01`–`11`, sơ đồ, công thức, bảng biểu cần vẽ/dán vào Word, kèm bộ 8 câu hỏi phản biện hội đồng dự kiến và hướng dẫn trả lời chuẩn xác.

---

## 1. Cấu trúc Báo cáo Chi tiết (Microsoft Word)

### Phần Mở đầu (Front Matter)
- Trang bìa chính & bìa phụ, Lời cảm ơn, **Lời cam đoan** *(khẳng định tính liêm chính thực nghiệm: không bịa đặt số liệu Precision/Recall/F1, phân biệt rõ số đo đã kiểm chứng độc lập vs tự chạy vs chưa kiểm chứng)*.
- Danh mục chữ viết tắt (`HFSM`, `LIS`, `BIT`, `SES`, `IDF`, `NFC`, `CSP`, `DoS`, `ReDoS`, `b3-v2`, `RLIMIT_DATA`, `VmHWM`).
- Danh mục hình vẽ, Danh mục bảng biểu, Tóm tắt đồ án (Tiếng Việt & Tiếng Anh).
- *Tài liệu trích nguồn:* `01-PROJECT-OVERVIEW.md`, `10-CURRENT-PROJECT-STATUS.md`.

---

### Chương 1: Tổng quan Đề tài và Phát biểu Bài toán
- **1.1** Bối cảnh thực tế rà soát hợp đồng tiếng Việt & 4 điểm nghẽn của so sánh văn bản phẳng.
- **1.2** Định vị hệ thống ContractDiff (Deterministic audit-ready local engine vs. LLM hộp đen; Phạm vi In-Scope vs. Out-of-Scope).
- **1.3** Phát biểu bài toán hình thức: phân tách `own_text` vs `subtree_text`, ghép phân cấp 2 tầng có nút giả, quy ước `MOVED` bằng Weighted LIS, trích xuất thực thể mức điều khoản & lưới an toàn bảo thủ.
- **1.4** Câu hỏi nghiên cứu (`RQ1`–`RQ4`), Giả thuyết mục tiêu (`H1`–`H3b`) và 3 đóng góp kỹ thuật chính.
- *Nguồn:* `01-PROJECT-OVERVIEW.md`, `docs/ke-hoach-trien-khai-do-an-v2.md` §1.
- *Bảng/Hình cần đưa vào Word:* Bảng "ContractDiff LÀ gì / KHÔNG LÀ gì"; Sơ đồ ngữ cảnh nghiệp vụ; Bảng `RQ1–RQ4`.

---

### Chương 2: Cơ sở Lý thuyết, Khảo sát Liên quan và Phân tích Hiện trạng Baseline
- **2.1** Cơ sở lý thuyết: `SequenceMatcher` (Ratcliff–Obershelp, phân biệt với Hunt–McIlroy LCS & Myers $O(ND)$ SES), Tree Diff (Zhang–Shasha, LaDiff), Linear Sum Assignment (Kuhn–Munkres / Jonker–Volgenant), Fenwick Tree Weighted LIS, Unicode NFC tiếng Việt và kiến trúc định dạng PDF (`pdfplumber`/`pdfminer.six`).
- **2.2** Ma trận khoảng trống nghiên cứu (phân biệt minh bạch "Đã kiểm chứng" vs "Mục tiêu thiết kế" vs "Giới hạn").
- **2.3** Lịch sử tiến hóa phiên bản Baseline trước AEDD ("phiên bản tuần trước"): từ nguyên mẫu `~185` LOC → Phase A Process Isolation (`e2df6c2`) → Mission #7 RC (`ecb81e7`) → Option 1 & 4 (`604e818`) → Pilot v1 (`6dd3d8c`) → Gia cố sớm `07d9d2d` (`H1-H2`, `H3a8`, `SEC-F15.2-A`).
- **2.4** Phân tích kết quả Baseline trên tập Pilot v1 (`run-20261130-02`) và 23 nhóm lỗi kiểm toán P0.2 (`F-01`–`F-23`, `P1-NOSPACE`, `P2-LABEL`): nguyên nhân `2/6` cặp text (`N01`/`N02`) và `3/3` PDF lỗi HTTP 422, bảng `T01` mất cấu trúc, lỗi số học/phủ định im lặng và lỗ hổng PDF DoS.
- *Nguồn:* `02-BASELINE-ANALYSIS.md`, `05-BEFORE-AFTER-COMPARISON.md`.
- *Bảng/Hình cần đưa vào Word:* Ma trận khoảng trống; Sơ đồ tiến hóa các mốc commit; Bảng kết quả Pilot v1 Baseline (text 4/6, PDF 0/3); Bảng tóm tắt các lỗi Critical & High từ kiểm toán P0.2.

---

### Chương 3: Phân tích Yêu cầu và Thiết kế Kiến trúc Hệ thống AEDD
- **3.1** Kiến trúc đường ống 10 bước AEDD (Từ trích xuất PDF an toàn → dọn bố cục → HFSM IR → Router 5 lớp → Aligner 2 tầng → Table Diff → Local Diff → Semantics & `change_guard` → Stage 3 Recovery → Wire-exact `b3-v2`).
- **3.2** Thiết kế mô hình dữ liệu `b3-v2` (`SHARED-DATA-MODEL`, `M2`): chứng cứ đa chiều `change_types`, `LabelChange` dựa trên khóa $\kappa(\ell)$, `NodeRelation` với 8 bất biến `SDM-1`, và tuần tự hóa chính xác mức byte (`SDM-2`).
- **3.3** Hệ thống 8 Bất biến An toàn Hình thức (`S1`–`S8`) và 6 Điều kiện Cài đặt Bắt buộc (`I-SB-1..4`, `I-M7-1`, `I-M8-1`).
- **3.4** Kiến trúc cách ly tiến trình và phòng thủ tài nguyên 3 tầng (`Layer A` OS memory cap Windows/Linux, `Layer B` streaming stream decode cap, `Layer C` exact lexer & interpreter op cap).
- **3.5** Bản đồ module phần mềm Backend (`36` tệp / `12.529` LOC) & Frontend (`2.136` LOC).
- *Nguồn:* `03-AEDD-ARCHITECTURE.md`, `08-SECURITY-IMPROVEMENTS.md`.
- *Bảng/Hình cần đưa vào Word:* Sơ đồ kiến trúc End-to-End (chuyển từ Mermaid trong `03-AEDD-ARCHITECTURE.md` sang Visio/draw.io); Sequence Diagram vòng đời Worker + OOM/Timeout; Bảng 8 bất biến `S1–S8`; Bảng kiểm kê module.

---

### Chương 4: Thiết kế Thuật toán Chi tiết và Cài đặt (`M2`–`M9`, `H1–H2`, `H3a8`, Bảo mật)
- **4.1** Trích xuất PDF hiệu năng cao & Biểu diễn Thống nhất (`SEC-F15.2-A/B`, `M4`): `page.close()`, pre-scan lexer `_FAST_OP_TOKEN_RE`, **Segment Tree $O((W+L)\log(W+L))$** cho `page_line_words`, HFSM `contract_parser` (`P1-NOSPACE`, 4 luật tiêu đề, `paragraph_boundaries`, `table_grids`), `sentence_splitter`.
- **4.2** Căn chỉnh điều khoản chính xác & Mở rộng quy mô (`M3`, `M5`, `M6`):
  - Phục hồi `F-02` một pha ($\alpha_{\text{rec}} = 0,25$) + **Phá hòa $L_2^2$ siêu mô-đun chống ghép chéo `F-19`** (kèm chứng minh bất đẳng thức siêu mô-đun và tính tối ưu từ điển);
  - Bộ định tuyến thích nghi 5 lớp (`M5`) & `PARAGRAPH_MOVE` bất biến ngắt dòng;
  - Vector hóa cây con 1 lượt, **Equal-Key Hash Join + Cắt tỉa chính xác `E1–E5`** (Cauchy–Schwarz / $U(t)$), và **Fenwick Tree Weighted LIS $O(K\log K)$** (`M6`).
- **4.3** Phục hồi quan hệ bậc cao & So sánh bảng biểu (`M7`, `M8`):
  - Stage 3 `SPLIT`/`MERGE`/`MANY_TO_MANY`/`CROSS_TYPE` ($k \le 4$), hàm điểm 6 thành phần, cổng phần dư (`M7-1`), **Luật 5 nguyên văn & `I-M7-1`**;
  - So sánh bảng `PIPE`/`TAB`/`PDF_GEOMETRY`, từ chối bảo thủ `REFUSED_IRREGULAR`, chọn khóa nghiệp vụ `M8-2`, sàn toàn dòng & cách ly ngân sách **`I-M8-1`**.
- **4.4** Diff cục bộ chịu lỗi, Trích xuất số & Lưới an toàn (`H1-H2`, `H3a8`, `M9`):
  - Quét số $O(N)$ (`F-14`/`F-01`); **Hungarian số nguyên đối xứng `F-20`**;
  - Lưới an toàn `change_guard` (`DEC-SAFE-20261201`), che phủ mảng cộng dồn & hợp đối xứng $W_{\text{fwd}} \cup W_{\text{rev}}$;
  - Diff neo **Patience + Myers chặn bước + dự phòng thô `S3`** (`F-16`), `F-09` NFC bảo toàn span, `A-N7`, `F-17`, `F-18`.
- **4.5** Giao diện rà soát React/TypeScript & Xuất báo cáo HTML ngoại tuyến có CSP (`<= 4 MiB`).
- *Nguồn:* `04-ALGORITHM-EXPLANATION.md`, `08-SECURITY-IMPROVEMENTS.md`.
- *Công thức/Pseudocode/Bảng:* Chứng minh $L_2^2$ siêu mô-đun; Công thức cắt tỉa `E1–E5`; Mã giả `page_line_words`, `weighted_lis`, `symmetric_unexplained_changes`; Bảng tổng hợp độ phức tạp Trước/Sau; Ảnh chụp màn hình giao diện React & HTML Report.

---

### Chương 5: Thực nghiệm, Kiểm thử và Đánh giá So sánh Trước / Sau
- **5.1** Môi trường thực nghiệm (Windows 11 Python `3.14.3` & Ubuntu Linux `7.0.0-44-generic` Python `3.14.4`), Quy trình kiểm soát chất lượng (`MODE_B`, Gate 6 độc lập) và kỷ luật tách biệt tập phát triển (`aedd-dev-v2`) vs tập holdout đóng băng (`Pilot v1`).
- **5.2** Kết quả kiểm thử tự động 10 hạng mục: tăng trưởng từ `126` → `383` → `1.495` → `1.609` (Win) / `1.658` (Linux) backend pytest; `42/42` Vitest; `14/14` Phase A compat; Chrome E2E 4 viewport (`0 px` tràn ngang); kiểm chứng differential/property/fuzz (`0/160.000` Segment Tree, `0/20.000` Fenwick LIS, `0/6.000` F-20, `0/5.000` H3a8 Mode B, `0/2.000` Codex lexer).
- **5.3** So sánh định lượng & Ví dụ thực chứng Trước vs Sau AEDD: tiến triển `aedd-dev-v2` (`26/27 → 27/27`, `CONTENT 12/242 → 242/242`, `LABEL 0/6 → 6/6`, `MOVE 1/5 → 5/5` khi tính đủ `b3-v2` relations) và 8 ví dụ cụ thể (`F-01A/B`, `F-05`, `F-07.4`, `P1-NOSPACE`, `dev_over_budget`, Case E xóa cột `Tiền tệ`, Linux `160 MiB / 128 MiB`).
- **5.4** Benchmark hiệu năng, độ chịu tải trường hợp xấu nhất & Kiểm định bảo mật: `F-14` (`33,5s → 0,01s`), `F-16` (`23,1×`), `M4` (`2×3.200L` `504 → 10,361s`), `M6` (`pairs` giảm `13,2×`), hiệu chuẩn PDF `2×94` trang (`21,425s` Win / `9,747s` Linux worker, `VmHWM 83,44 MiB`), bom V1–V4 `< 128 MiB`, và phân tích trung thực phát hiện khi chuyển sang Linux (`I-SB-4` + Blocker `R7-1`).
- *Nguồn:* `05-BEFORE-AFTER-COMPARISON.md`, `06-PERFORMANCE-BENCHMARKS.md`, `07-TESTING-RESULTS.md`, `08-SECURITY-IMPROVEMENTS.md`.
- *Biểu đồ/Bảng cần đưa vào Word:* Biểu đồ so sánh độ trễ Trước/Sau (trục log); Bảng tiến triển `aedd-dev-v2`; Bảng hiệu chuẩn PDF & bom DoS Windows vs Linux; Bảng tổng hợp differential oracles.

---

### Chương 6: Kết luận, Hạn chế và Hướng Phát triển
- **6.1** Tổng kết kết quả đạt được và trạng thái nghiệm thu trung thực (`10/10` mốc Windows Gate 6 `APPROVED`; `FINAL_ACCEPTANCE = HOLD` chờ đóng `R7-1` trên Linux Gate & chạy Phase E).
- **6.2** Hạn chế hiện tại & Ma trận hỗ trợ minh bạch (`A-N3`, `A-N5`, `H6-6`, `M8-3`, `I-SB-4` §5, `NOT_VERIFIED` đa nền tảng, offline CVE audit, Pilot v1 chưa chạy lại & bộ dữ liệu khoa học `8/7/15`).
- **6.3** Hướng phát triển: (1) Đóng `R7-1` & nghiệm thu Phase E; (2) Chạy đánh giá độc lập trên Pilot v1 & bộ dữ liệu khoa học `8/7/15` có nhiều người gán nhãn + Ablation Study; (3) Tích hợp OCR dự phòng (Tesseract `vie`) và thử nghiệm embedding tùy chọn; (4) Chạy `pip-audit`/`npm audit` trên CI trực tuyến và đánh giá container/seccomp sandbox cho triển khai thực tế.
- *Nguồn:* `09-LIMITATIONS.md`, `10-CURRENT-PROJECT-STATUS.md`.

---

### Tài liệu Tham khảo & Phụ lục
- **Tài liệu tham khảo (IEEE/APA):** Hunt & McIlroy (1976), Myers (1986), Ratcliff & Obershelp (1988), Zhang & Shasha (1989), Chawathe et al. (1996 — LaDiff), Kuhn (1955) / Munkres (1957) / Jonker–Volgenant (1987), Hendrycks et al. (2021 — CUAD), Koreeda & Manning (2021 — ContractNLI), Chalkidis et al. (2022 — LexGLUE), chuẩn Unicode NFC, tài liệu Python `difflib` & `pdfplumber`/`pdfminer.six`.
- **Phụ lục A:** Chỉ mục truy vết bằng chứng (`11-EVIDENCE-INDEX.md`).
- **Phụ lục B:** Bảng hằng số giới hạn tài nguyên (`app/core/config.py`) và danh mục mã cảnh báo `b3-v2`.
- **Phụ lục C:** Hướng dẫn cài đặt, chạy demo cục bộ và tái lập kiểm thử (Windows / Ubuntu Linux).

---

## 2. Bộ 8 Câu hỏi Phản biện Hội đồng Dự kiến & Hướng Trả lời Chuẩn

*(Tổng hợp từ `docs/phan-bien/antigravity-argon-hoi-dong.md` và `codex-phuong-phap-ky-thuat.md`)*

1. **Q1 (Đóng góp mới vs. Baseline phẳng):** *So sánh với `diff_words` phẳng là không cân sức; đóng góp thực sự nằm ở đâu?*
   - **Trả lời:** Định vị trung thực đóng góp ở tích hợp kiến trúc chuyên biệt cho hợp đồng tiếng Việt, 8 bất biến an toàn `S1–S8`, cắt tỉa chính xác không cần nới ngân sách và kiểm chứng tự động/độc lập — không nhận vơ thuật toán nền. Minh họa bằng sự khác biệt cấu trúc (`own_text` vs `subtree_text`, `RENUMBERED` vs `MOVED`, `SPLIT`/`MERGE`/`TABLE_ROW_MOVE`, và `N02-C018` nơi flat diff chỉ ghép cùng khối `13/136` sự kiện).
2. **Q2 (Nguy cơ tự sinh – tự chấm trên dữ liệu tổng hợp):** *Bộ `aedd-dev-v2` do chính tác giả tạo có khách quan không?*
   - **Trả lời:** Tách rạch ròi vai trò dữ liệu: `aedd-dev-v2` (27 ca) **chỉ dùng cho kiểm thử kỹ thuật, hồi quy, ngân sách và bất biến**, tuyệt đối không dùng làm Precision/Recall/F1 khoa học; tập Pilot v1 (`output/contractdiff-pilot-v1/`) được khóa nguyên `0` byte suốt quá trình AEDD để tránh rò rỉ dữ liệu, và tập khoa học `8/7/15` đa người gán nhãn được tách thành bước đánh giá độc lập.
3. **Q3 (Cấu trúc cây trong bài toán phân công):** *Nếu dùng Hungarian (bipartite matching) thì cấu trúc cây thể hiện ở đâu?*
   - **Trả lời:** Tách `own_text` (sở hữu đơn nhất chống đếm trùng) và `subtree_text` (chỉ dùng cho truy hồi cấp `ARTICLE`), ghép phân cấp 2 tầng (Điều toàn cục → Khoản cục bộ trong cha đã ghép → thu hồi khoản mồ côi xuyên điều cùng loại) tích hợp nút giả ngay trong ma trận chi phí, kèm Stage 3 recovery (`M7`) cho tách/gộp.
4. **Q4 (Đánh đổi độ trễ End-to-End):** *Chia nhỏ có làm hệ thống nhanh hơn flat diff không?*
   - **Trả lời:** Tách minh bạch độ trễ pha Local Diff (`F-16` tăng tốc `23,1×` và chặn treo bậc ba) với độ trễ tổng End-to-End (cao hơn flat diff do parser/alignment/worker spawn nhưng bị khống chế chặt dưới ngưỡng tương tác `30s`: `dev_over_budget` `0,536s`, `2×94p` PDF `21,4s` Win / `9,7s` Linux worker, không dùng GPU/DL).
5. **Q5 (Tính duy nhất của LIS & di chuyển khối ngắn):** *LIS không duy nhất có làm báo ngược `MOVED` không?*
   - **Trả lời:** Định nghĩa `MOVED` là quy ước biểu diễn tất định (không suy diễn lịch sử gõ phím), sử dụng **Weighted LIS** bằng Fenwick Tree $O(K\log K)$ (ưu tiên giữ khối nội dung dài làm khung cố định) với luật phá hòa theo chỉ số nhỏ nhất.
6. **Q6 (Cảnh báo bảo thủ trên cụm `"đường hàng không"`):** *Tại sao sửa `"đường hàng không"` lại bật `needs_review`?*
   - **Trả lời:** Tuân thủ quyết định `DEC-SAFE-20261201` (*"UNCERTAINTY MUST NOT SILENCE A SAFETY WARNING"*): ngoại lệ từ ghép tiếng Việt từng che lấp lỗi đảo nghĩa pháp lý thật; lưới an toàn chỉ kích hoạt khi chính từ `"không"` bị sửa (không sửa thì im lặng hoàn toàn) và **không bao giờ nâng `review_priority`** (`S4`).
7. **Q7 (Bất biến đối xứng & bảo toàn span dưới NFC):** *Tính đối xứng `(old, new) ↔ (new, old)` có thật sự đúng?*
   - **Trả lời:** Được kiểm chứng bằng fuzzing/oracle: `symmetric_unexplained_changes` đạt **`0/5.000`** bất đối xứng Mode B (sau khi ghi nhận thẳng `71/3.423` bất đối xứng ở hàm thô do `SequenceMatcher`), `F-20` exact integer Hungarian đạt **`0/6.000`** bất đối xứng, và `F-09` giữ nguyên `raw_span` dưới NFC.
8. **Q8 (Vì sao vẫn giữ `FINAL_ACCEPTANCE = HOLD` và `R7-1`):** *Nếu 10/10 mốc Windows đã đạt, tại sao chưa chốt `GOAL_ACHIEVED`?*
   - **Trả lời:** Khi chuyển kiểm thử sang hạt nhân Linux thật trên Ubuntu, hệ thống phát hiện lỗi containment Layer A thực tế (trước đó chưa kiểm chứng trên POSIX) và tiếp tục tuân thủ quy trình kiểm toán độc lập `MODE_B`. Việc không bỏ qua blocker `R7-1` và giữ trung thực trạng thái `HOLD` là minh chứng trực tiếp cho kỷ luật kỹ thuật phần mềm và đạo đức nghiên cứu của đề tài.
