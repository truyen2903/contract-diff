# 04. Giải thích Thuật toán, Công thức Toán học, Pseudocode và Độ phức tạp (M2–M9, H1–H2, H3a8, SEC-F15.2)

> **Mục đích tài liệu:** Cung cấp đầy đủ nền tảng toán học, mã giả (pseudocode), hằng số đã xác minh từ mã nguồn (`app/core/config.py` và `app/engines/*`) và phân tích độ phức tạp Trước/Sau cho Chương 4 báo cáo đồ án.  
> **Nguồn xác minh:** Đối chiếu trực tiếp giữa 13 đặc tả khóa (`specs/snapshots/rev6/MANIFEST.json`) và mã nguồn thực tế trên `aedd/integration` (`cfee62a`) cùng `aedd/sec15b-linux-gate` (`3c9c10a`).

---

## 1. H1–H2: Quét số tuyến tính (`F-14`) & Phân tích số tiếng Việt an toàn (`F-01`)

- **Module:** `app/engines/entity_extractor.py` (`_number_parts`, `_grouped_integer`, `_decimal`), `app/extractors/layout_cleaner.py` (lượng từ sở hữu `*+`, `++`).
- **Bài toán giải quyết:** Loại bỏ quay lui mũ/bậc hai ReDoS (`8k` chữ số: `33,5s → 0,01s`) và ngăn hiểu nhầm dấu phân tách hàng nghìn vs thập phân (`1,000.50 USD` vs `100050 USD`; `0,025%` vs `25%`).
- **Quy tắc toán học `_grouped_integer(raw, sep)` và `_decimal(raw, decimal_comma)`:**
  - Tách chuỗi một lượt duyệt tuyến tính `_number_parts()`, gom nhóm 3 chữ số ngăn bằng khoảng trắng (`_GROUP_SPACES`).
  - Chuỗi `raw` tách bởi `sep` là số nguyên có nhóm hàng nghìn hợp lệ iff: `len(groups) > 1`, `1 <= len(groups[0]) <= 3`, `groups[0]` không bắt đầu bằng `'0'`, và mọi nhóm sau có `len(g) == 3`.
  - Khi xuất hiện cả `,` và `.`: dấu ở tận cùng bên phải là dấu thập phân, phần bên trái phải thỏa `_grouped_integer`. Khi chỉ có 1 dấu xuất hiện 1 lần: là dấu nhóm hàng nghìn iff thỏa `_grouped_integer` và không phải `(sep == "," and decimal_comma)`, ngược lại là dấu thập phân. Số có dấu âm/dương hoặc định dạng mơ hồ trả về `None` và bật `is_ambiguous = True` (`SIGNED_NUMBER` / `INVALID_NUMBER_FORMAT` / `SPACE_GROUPED_NUMBER`).
- **Độ phức tạp:** Trước: $O(N^2)$ / $O(2^N)$ (ReDoS). Sau: **$O(N)$ thời gian**, $O(1)$ bộ nhớ bộ quét (số thực thể giới hạn `MAX_B3_ENTITIES_PER_NODE = 64`).

---

## 2. H3a8: Lưới an toàn bảo thủ cục bộ & Xác minh đối xứng (`change_guard.py`)

- **Module:** `app/engines/change_guard.py` (`_tokens`, `_find_accounting_paren_close`, `_signatures`, `unexplained_changes`, `symmetric_unexplained_changes`).
- **Nguyên tắc thiết kế (`DEC-SAFE-20261201`):**
  - **Không miễn trừ từ `"không"`:** Mọi token chưa bị che (unmasked) thuộc `_NEGATIONS = {không, chưa, chẳng, chả, đừng, chớ, cấm, miễn}` đều phát tín hiệu `NEGATION`.
  - **Ngữ cảnh số đi trước (`H7-B1`):** 9 cụm từ ghép số học (`đầu tư`, `vật tư`, `tư vấn`, `tư bản`, `bán lẻ`, `chín chắn`, `thống nhất`, `tỷ lệ`, `triệu tập`) không được miễn trừ khi đứng sau ngữ cảnh số (`NUMBER`, `_NUMBER_WORDS`, `{thứ, quý, hàng}`).
  - **Ngoặc âm kế toán có giới hạn (`H7-B2`, `H7-N1`):** `_find_accounting_paren_close` quét tối đa `80` ký tự và `<= 6` token đuôi để phát sinh `ACCOUNTING_PAREN("(-)")` tại đúng hai dấu `(` và `)` nằm ngoài span thực thể bên trong — giữ im lặng cho `(7 triệu đồng) → (7 triệu VND)` nhưng bắt chính xác `(25 000) → 25 000`.
  - **Che phủ toàn token bằng mảng cộng dồn (Prefix-Sum Masking):** Xây mảng sai phân trên các span thực thể đã được giải thích; một token `[s, e)` chỉ bị che khi `masked[e] - masked[s] == e - s` (tránh lỗi che bán phần `B2`).
  - **Phó từ phạm vi (`H6-5`) & Ngắt ranh giới đoạn (`H6-7` / M4):** `_SCOPE_ADVERBS = {chỉ, nhất, bao, đơn, hoàn, tuyệt, duy}` liền kề trước/sau phủ định tạo chữ ký phạm vi; `_adjacent()` trả về `False` nếu tồn tại `b ∈ paragraph_boundaries` sao cho `left.end <= b <= right.start`.
  - **Hợp đối xứng bảo đảm Bất biến `S7`:** Khi `|W_fwd| < 2` và tích số từ `<= 200.000`:
    $$W_{\text{sym}}(\text{old}, \text{new}) = W_{\text{fwd}}(\text{old}, \text{new}) \cup W_{\text{rev}}(\text{new}, \text{old})$$

```text
function SYMMETRIC_UNEXPLAINED_CHANGES(old, off1, new, off2, changes, deltas, pb1, pb2):
    fwd <- UNEXPLAINED_CHANGES(old, off1, new, off2, changes, deltas, pb1, pb2)
    if |fwd| == 2: return fwd
    if |words(old[off1:])| * |words(new[off2:])| > 200_000: return fwd
    if not HAS_UNFLAGGED_CANDIDATES(old, new, fwd): return fwd
    rev_ops <- shift_offsets(diff_words(new[off2:], old[off1:]), off2, off1)
    rev <- UNEXPLAINED_CHANGES(new, off2, old, off1, rev_ops, swap_old_new(deltas), pb2, pb1)
    return canonical_order(fwd U rev)
```
- **Độ phức tạp:** `unexplained_changes` chạy $O(N + T + E + K)$ thời gian, $O(N)$ bộ nhớ; lớp bọc đối xứng chạy tối đa thêm 1 lượt diff có giới hạn tích $\le 200.000$.

---

## 3. M2: Khóa tương đương nhãn $\kappa(\ell)$ & `FORMAT_CHANGED` an toàn cực tính

- **Module:** `app/engines/similarity.py` (`canonical_label_key`, `is_polarity_safe_format_only`), `app/engines/compact_alignment.py`, `app/schemas/alignment.py`.
- **Công thức chuẩn hóa nhãn $\kappa(\ell)$:** Chuẩn hóa Unicode NFC → gộp khoảng trắng → cắt dấu kết câu cuối `[.):–—-]+` → bỏ tiền tố cấu trúc tiếng Việt `(?:điều|khoản|mục|phần|chương|phụ\s+lục)\s+` (không phân biệt hoa/thường) → cắt dấu cuối → `NFC(token).casefold()`.
  - `renumbered = (ko is not None and kn is not None and ko != kn)`
  - `label_format_only = (ko == kn and old_label != new_label)` (ngăn lỗi `F-07.4`: `Điều 2 → ĐIỀU 2` không bị đánh dấu giả `RENUMBERED` nhưng vẫn hiển thị đổi định dạng ở UI `M2-B2`).
- **Quy tắc `is_polarity_safe_format_only` (`M2-B1`, dùng chung nguyên văn giữa `similarity.py` và `alignment.py`):** Nhãn `FORMAT_CHANGED` chỉ được phát khi `semantic_stage == COMPLETE`, tập `deltas` khác rỗng và mọi delta đều có `is_value_changed == False`, không có cảnh báo `change_guard`, và 100% ký tự trong `word_changes` nằm gọn trong span thực thể không kế thừa, khoảng trắng hoặc dấu câu vô hại `BENIGN_FORMAT_PUNCT = ".,;:!?“”‘’\"'"` (tuyệt đối không gồm `()[]+-−–±`).
- **Độ phức tạp:** $O(N)$ theo độ dài văn bản; kiểm tra 8 bất biến `SDM-1` mất $O(|R| + |A|)$.

---

## 4. M3: Ghép không cắt chéo $L_2^2$ Siêu mô-đun (`F-19`) & Phục hồi 1 pha (`F-02` + `S8`)

- **Module:** `app/engines/assignment.py` (`solve_assignment`, `hungarian`, `uncross`), `app/engines/similarity.py`, `app/engines/clause_aligner.py` (`MatchingLevel.recover`, `_passes_recovery_gate`).
- **Độ tương đồng thành phần & Trọng số thích nghi:**
  - $\text{pos}(i, m, j, n) = 1.0 - \dfrac{|i \cdot b - j \cdot a|}{a \cdot b}$ với $a = \max(m-1, 1),\; b = \max(n-1, 1)$.
  - $\text{lex}(u, v) = 0.60 \cos(w_u, w_v) + 0.40 \cos(c_u, c_v)$ (bằng `1.0` nếu khóa chuẩn hóa trùng nhau).
  - `combine_scores`: tổng trọng số $(0.65\;\text{lex},\; 0.25\;\text{title},\; 0.10\;\text{pos})$ chuẩn hóa lại theo tổng các thành phần hiện diện.
  - `title_similarity` (`F-22`): dùng Levenshtein chính xác khi $|a|\cdot|b| \le 65.536$, ngược lại chuyển sang Word Jaccard $O(|a|+|b|)$.
- **Phá hòa lượng tử hóa nguyên kết hợp hình phạt $L_2^2$ Siêu mô-đun (`F-19`, `DEC-M3-F19-SUPERMODULAR-20261202`):**
  Đặt $Q = 10^9$, $q_\alpha = \text{round}(\alpha \cdot Q)$, $M = a \cdot b$, $x_i = p_i b$, $y_j = q_j a$, và $\text{base} = \text{size} \cdot M^2 + 1$:
  $$t_2(i, j) = M^2 - (x_i - y_j)^2 \in [0, M^2]$$
  $$w_{\text{total}}(i, j) = \max\big(1,\; \text{round}(s_{ij} \cdot Q) - q_\alpha\big) \cdot \text{base} + t_2(i, j)$$
  - **Chứng minh tính siêu mô-đun chặt (Strict Supermodularity):** Với mọi $x_1 < x_2$ và $y_1 < y_2$:
    $$\big(t_2(1,1) + t_2(2,2)\big) - \big(t_2(1,2) + t_2(2,1)\big) = 2(x_2 - x_1)(y_2 - y_1) > 0$$
    Do đó mọi cặp đồng điểm không bao giờ bị ghép chéo.
  - **Bảo toàn thứ tự từ điển (Lexicographic Optimality):** Vì $\sum_{k=1}^{\text{size}} t_2(i_k, j_k) \le \text{size} \cdot M^2 < \text{base}$, thành phần $t_2$ tuyệt đối không làm thay đổi tổng điểm chính đã lượng tử hóa. Kết hợp hàm hậu kiểm `uncross()` với $\varepsilon = 10^{-12}$.
- **Phục hồi `F-02` một pha & Bảo toàn rủi ro `S8`:**
  Giải phóng các cặp `LOCAL` có `score < 0.65` (`tau_high`) hoặc `score - runner_up < 0.08` (`delta_margin`), rồi giải **một ma trận thống nhất** với $\alpha_{\text{rec}} = 0.25$ và ngưỡng `0.40`. Cặp cùng cha có `lex < 0.60` chỉ được nhận qua cổng `_passes_recovery_gate` (điểm chặn trên `min(s_local, 0.60)`) khi: `s_local >= 0.40`, `lex >= 0.30`, $|D(u)\cap D(v)| \ge 2$, $\cos_w^{\text{dist}}(u, v) \ge 0.25$ (sau khi loại 22 cụm khuôn mẫu pháp lý và 47 stopword), và có ít nhất 1 từ chung có $\text{IDF} \ge \text{median\_idf}$ hoặc cùng loại thực thể `{MONEY, DURATION, DATE, PERCENTAGE}`. Mọi cặp qua cổng này bắt buộc áp sàn `S8` ($P_{\text{base}}$) và gắn `AMBIGUOUS_CLAUSE_ALIGNMENT` + `needs_review = True`.
- **Độ phức tạp:** Hungarian trên từng thành phần liên thông: $O(\sum_c n_c^3)$ thời gian, $O(\max_c n_c^2)$ bộ nhớ, chặn cứng `MAX_ASSIGNMENT_DIMENSION = 256` và `MAX_ASSIGNMENT_CUBIC = 256^3 = 16.777.216`.

---

## 5. M4: Biểu diễn Thống nhất & Segment Tree $O((W+L)\log(W+L))$ cho `page_line_words`

- **Module:** `app/parsers/contract_parser.py`, `app/parsers/sentence_splitter.py`, `app/extractors/pdf_extractor.py` (`page_line_words`).
- **Phân tích cấu trúc (`contract_parser.py`):**
  - `P1-NOSPACE`: nhận diện khoản thiếu khoảng trắng (`2.Tên...`) khi ký tự đầu viết hoa, không trùng tiền tệ (`USD/VND/VNĐ/VNÐ/EUR/JPY/Đồng/%`) hay phần mở rộng tệp (`PDF/DOCX/...`).
  - **4 luật ưu tiên tiêu đề điều nội dòng:** (1) đuôi rỗng → không tiêu đề; (2) dấu phân cách trái nhất `{": ", " — ", " – ", ". "}` với `1 <= |head| <= 80`, `|body| >= 10` (không cắt dấu chấm thập phân hay 16 từ viết tắt `TP.`, `Q.`, ...); (3) `|tail| <= 120` → tiêu đề thuần; (4) ngược lại → thân nội dòng (`has_inline_body = True`, tắt `expecting_title`).
  - `paragraph_boundaries`: đánh dấu ngắt đoạn khi `cur.line_index > prev.line_index + 1` hoặc khoảng cách dọc `> 1.5 * median_line_height` (tối đa `256`/nút).
  - `table_grids`: ưu tiên `PIPE` → `TAB` → `PDF_GEOMETRY`, tối đa `4.000` ô/tài liệu; từ chối khối chữ ký 2 cột và văn bản song ngữ song song.
- **Thuật toán Quét dòng + Cây Phân đoạn (`page_line_words`, đóng `F-M4-1/2/3`):**
  Để gán $W$ từ vào dòng gần nhất trong $L$ hộp dòng có khoảng phủ `[top - 2.0, bottom + 2.0]` và tâm $c = (\text{top}+\text{bottom})/2$, thuật toán nén tọa độ $C \le L$ tâm hữu hạn, quét các từ theo `mid_y` tăng dần:
  - Kích hoạt các hộp có `start_y <= mid_y` vào min-heap `active_by_end` (theo `end_y`) và min-heap chỉ số `center_heaps[rank]`, cập nhật cây phân đoạn hiện diện `seg_tree` (khi `center_counts[rank]` chuyển `0 → 1`).
  - Hết hạn các hộp có `end_y < mid_y` bằng xóa lười (`alive[idx] = False`), cập nhật `seg_tree` khi `1 → 0`.
  - Truy vấn tâm hoạt động gần nhất bên trái (`_seg_find_le(pos - 1)`) và bên phải (`_seg_find_ge(pos)`) trong $O(\log L)$, phá hòa bằng `line_idx` nhỏ nhất; sắp xếp từ trong dòng theo `(x0, orig_word_idx)` và chỉ giữ lại các dòng có khoảng trống cột `>= max(2.0 * Q1(gaps), 8.0)`.

```text
function PAGE_LINE_WORDS(line_boxes[0..L-1], words[0..W-1]):
    compress distinct finite centers -> rank in [0..C-1]; init iterative SegTree(C)
    sort boxes by (start_y, idx); sort words by mid_y = (w.top + w.bottom)/2
    for each word (mid_y, w_ord, text, x0, x1):
        activate boxes with start_y <= mid_y (if end_y >= mid_y): push heaps, SEG_ADD(rank, +1) on 0->1
        expire boxes with end_y < mid_y: alive[idx] <- False, SEG_ADD(rank, -1) on 1->0
        pos <- bisect_left(distinct_centers, mid_y)
        rL <- SEG_FIND_LE(pos - 1); rR <- SEG_FIND_GE(pos)
        best_idx <- argmin_{r in {rL, rR}} (|mid_y - center[r]|, MIN_ALIVE_IDX(r))
        per_line[best_idx].append((x0, w_ord, text, x1))
    sort each line by (x0, w_ord); retain ONLY lines with max_gap >= max(2.0 * Q1(gaps), 8.0)
```
- **Độ phức tạp:** Trước: $O(W \cdot L)$ (`8,69s` ở 2.500 dòng; `22,8s` trên PDF hộp cao 3.200 dòng). Sau: **trường hợp xấu nhất chặt $O((W+L)\log(W+L))$ thời gian**, $O(W+L)$ bộ nhớ (`0,069s` rời rạc / `0,175s` chồng lấn cao ở 2.500 dòng).

---

## 6. M5: Bộ định tuyến Thích nghi 5 lớp & `PARAGRAPH_MOVE` bất biến ngắt dòng

- **Module:** `app/engines/diff_router.py` (`route_stage1`, `detect_paragraph_moves`).
- **Phân loại 5 tuyến (`RouteClass`):**
  1. `EXACT_FAST_PATH`: dấu vân tay SHA-256 mọi nút trùng khớp và `|nodes| <= 1` (`score_work = 0`).
  2. `CERTIFIED_SHORTCUT`: dấu vân tay trùng khớp, `|nodes| >= 2` và mọi nút có `key_len >= 20` (phân tách chính xác nút duy nhất `EXACT_ANCHOR` và nhóm trùng lặp gắn `AMBIGUOUS_CLAUSE_ALIGNMENT` + `needs_review = True`; bất kỳ nút nào `< 20` ký tự sẽ đi xuống `FULL_STRUCTURED` để không sai khác với pipeline đầy đủ).
  3. `FULL_STRUCTURED`: `STRUCTURED_DIFF` (hai phía đều có `ARTICLE`/`CLAUSE`) hoặc `TEXT_DIFF`.
  4. `HEURISTIC_ROUTE`: `PARAGRAPH_MOVE_DETECTION` (M5) và `RECOVERY` (M7), chịu giám sát bởi `S8`.
  5. `BUDGET_LIMITED`: đặt `processing_status = "PARTIAL"` và ghi rõ `limitations[]` (`S3`).
- **`PARAGRAPH_MOVE` (`DEC-M5-SENTENCE-FALLBACK-20261202`):** Chia đơn vị logic bằng `paragraph_boundaries` (M4) hoặc dự phòng bằng bộ tách câu bất biến ngắt dòng `segment_sentences` (khi mỗi bên có $\ge 2$ câu và mọi câu $\ge 20$ ký tự; tích số đơn vị $\le 4.096$). Ghép đơn vị với `solve_assignment(threshold=0.80, alpha=0.0)` rồi chạy `weighted_lis`; các đơn vị ngoài chuỗi ổn định phát `NodeRelation(PARAGRAPH_MOVE)` và chạy B3 + H3a8 nếu có sửa nội dung.
- **Độ phức tạp:** `EXACT_FAST_PATH` / `CERTIFIED_SHORTCUT`: **$O(N)$ thời gian** (`score_work = 0`). `detect_paragraph_moves`: $O(P^3 + P\log P)$ với $P_1 P_2 \le 4.096$.

---

## 7. M6: Vector hóa cây con 1 lượt, Cắt tỉa chính xác (`E1–E5`) & Fenwick Tree Weighted LIS

- **Module:** `app/engines/similarity.py`, `app/engines/clause_aligner.py` (`prune_candidate_pairs`, `weighted_lis`).
- **1. Vector hóa cây con chính xác từng bit (`M6-1`, đóng `F-21A`):**
  Với một điều có chuỗi thành phần (thân + các khoản con) $p_0, \dots, p_k$ và dãy con có chứa từ $q_0, \dots, q_m$:
  $$\text{char\_features}(\text{joined}) \equiv \sum_{r=0}^{k} \text{char\_features}(p_r)$$
  $$\text{word\_features}(\text{joined}) \equiv \sum_{r=0}^{k} \text{word\_features}(p_r) + \sum_{j=0}^{m-1} \mathbf{1}_{\big(W(q_j)[-1],\; W(q_{j+1})[0]\big)}$$
  Mỗi lá chỉ vector hóa đúng 1 lần, loại bỏ hoàn toàn đếm lặp `score_work`.
- **2. Cắt tỉa ứng viên chính xác không mất nghiệm (`Equal-Key Hash Join` + `E1`–`E5`):**
  - *Equal-Key Hash Join:* Đưa thẳng mọi cặp `(u, v)` cùng `key` vào tập ứng viên (bảo đảm cả chuỗi rỗng/ngắn).
  - *E1–E2 Lọc tiền tố hai kênh (Cauchy–Schwarz + cận trên cột $U_w(t) = \max_v w_v[t]$, $U_c(g) = \max_v c_v[g]$):* Sắp xếp đặc trưng của truy vấn $u$ theo độ dài danh sách posting giảm dần và bỏ qua hậu tố dài nhất $(S_w, S_c)$ thỏa:
    $$0.60 \cdot \min\!\left(\sqrt{\sum_{t \in S_w} w_u[t]^2},\; \sum_{t \in S_w} w_u[t] U_w(t)\right) + 0.40 \cdot \min\!\left(\sqrt{\sum_{g \in S_c} c_u[g]^2},\; \sum_{g \in S_c} c_u[g] U_c(g)\right) < \tau_{\text{lex\_floor}} - 10^{-12}$$
    Chỉ duyệt các danh sách posting còn lại (tính phí vào `MAX_INDEX_POSTINGS = 2.000.000`).
  - *E3:* Bỏ qua đường chéo neo chính xác `EXACT_ANCHOR`. *E4:* Ghi nhớ theo cặp khóa duy nhất `(key_u, key_v)`. *E5:* Bỏ qua tính `title_similarity(u, v)` khi cận trên `ub = combine_scores(lex, 1.0, pos)` nhỏ hơn ngưỡng hoặc cả `u` và `v` đều đã có đủ điểm top-3 đã xác nhận lớn hơn hẳn `ub`.
- **3. Weighted LIS chính xác $O(K \log K)$ bằng Fenwick Tree (BIT):**
  Tối đa hóa bộ 3 cộng tính có thứ tự từ điển với phá hòa chỉ số nhỏ nhất:
  $$\text{opt}[r] = \big(w_r,\; 1,\; -|i_r n - j_r m|\big) + \max\!\Big(\{(0,0,0)\} \cup \{\text{opt}[s] : s > r,\; j_s > j_r\}\Big)$$
  Nén tọa độ $j \in [0..U-1]$ rồi đảo `rev_pos = U - rank(j)` để truy vấn hậu tố chặt $j' > j$ thành truy vấn tiền tố `[1 .. rev_pos - 1]` trên Max-BIT.

```text
function WEIGHTED_LIS(edges, m, n):
    sort edges by (i, j); compress unique j -> rank in [0..U-1]; BIT[1..U] <- None
    for r from K-1 down to 0:
        (i, j, w) <- edges[r]; rev_pos <- U - rank(j)
        tail <- BIT_PREFIX_MAX(rev_pos - 1)   // j' > j
        (tail_obj, next_ptr[r]) <- (tail.obj, -tail.neg_s) if tail else ((0,0,0), None)
        obj <- (w + tail_obj[0], 1 + tail_obj[1], tail_obj[2] - |i*n - j*m|)
        BIT_UPDATE_MAX(rev_pos, (obj, -r))
    return backtrack(best_r, next_ptr)
```
- **Độ phức tạp:** Sinh cặp ứng viên: Trước $O(N^2)$ (`dev_over_budget`: `52.900 > 50.000` → HTTP 422); Sau $O(\text{nnz} + \sum_{u, f \in P(u)} |\text{post}[f]| + |C|\bar{L})$ (`4.003` cặp, giảm `13,2×`, **0** cặp bị bỏ sót). Weighted LIS: Trước $O(K^2)$ → Sau **$O(K \log K)$ thời gian**, $O(K)$ bộ nhớ (`20.000` hoán vị khớp 100%).

---

## 8. M7: Phục hồi Quan hệ Stage 3, Luật 5 nguyên văn & `I-M7-1`

- **Module:** `app/engines/relationship_recovery.py` (`recover_relationships`).
- **Tín hiệu và Hàm điểm tổng hợp 6 thành phần (tổng trọng số = `1.00`):**
  - Khi không có tiêu đề (`s_head is None`):
    $$S(L, R) = 0.50\,s_{\text{body}} + 0.25\,s_{\text{sub}} + 0.10\,s_{\text{parent}} + 0.08\,s_{\text{nbr}} + 0.07\,s_{\text{ord}}$$
  - Khi có tiêu đề:
    $$S(L, R) = 0.45\,s_{\text{body}} + 0.20\,s_{\text{sub}} + 0.12\,s_{\text{head}} + 0.09\,s_{\text{parent}} + 0.07\,s_{\text{nbr}} + 0.07\,s_{\text{ord}}$$
  trong đó $c_m = |D(f_m) \cap D(C[a_m:b_m])| / \max(1, |D(f_m)|)$, tỷ lệ chồng lấn $\rho_{\text{ov}}$, và $s_{\text{sub}} = (|\bigcup_m \text{covered } D| / \max(1, |D(C)|))(1 - \rho_{\text{ov}})$.
- **Cổng kiểm soát chặt chống ghép giả:**
  - Cổng nội dung đặc trưng: $|D(L)\cap D(R)| \ge 3$ và $\ge 2$ từ chung có $\text{IDF} \ge \text{median\_idf}$.
  - Xung đột phần dư (`M7-1`): nếu đoạn khớp dài nhất chiếm $\ge 50\%$ độ dài ngắn hơn nhưng phần dư hai bên có $\cos_w^{\text{dist}} < 0.25$ → loại ngay.
  - Ngưỡng nhận: `SPLIT`/`MERGE` ($2 \le k \le 4$): $c_m \ge 0.70$, $\cos \ge 0.50$, $\rho_{\text{ov}} \le 0.10$, $S \ge 0.75$; `MANY_TO_MANY`: $S \ge 0.80$; `ONE_TO_ONE`/`CROSS_TYPE`: sinh ứng viên qua M6 `prune_candidate_pairs(tau=0.35)`, $S \ge 0.60$, biên độ thắng `>= 0.08` ở cả hai phía.
- **Luật 5 nguyên văn chặt chẽ & `I-M7-1`:** Một quan hệ `SPLIT`/`MERGE` chỉ được phân loại lại xuống `MEDIUM` (`VERBATIM_POSITIONAL_SPLIT_MATCH` + `SPLIT_RESTRUCTURE_REVIEW`, `needs_review=True`) **khi và chỉ khi** cả 3 điều kiện đúng đồng thời: (a) phần dư ngoài đoạn nguyên văn chỉ chứa nhãn cấu trúc, khoảng trắng và dấu câu đóng `{.,;:}` (không có từ ngữ, `%`, `-`, `+`, `()`); (b) mọi thực thể không kế thừa tạo song ánh 1-1 chính xác theo vị trí bên trong các đoạn nguyên văn; và (c) `symmetric_unexplained_changes` trả về rỗng. Nếu thiếu bất kỳ điều kiện nào (**`I-M7-1`**), tuyệt đối không hạ mức rủi ro trên bất kỳ dòng thành viên nào.
- **Độ phức tạp:** $O(U \cdot C_{\text{local}})$ trong cửa sổ neo $k \le 4$, chặn cứng bởi `MAX_RECOVERY_WORK = 500.000` (tràn ngân sách chuyển về `PARTIAL` + `RECOVERY_BUDGET_EXCEEDED`, không lỗi 422).

---

## 9. M8: So sánh Bảng biểu Có cấu trúc, Ngân sách Cách ly & `I-M8-1`

- **Module:** `app/engines/table_diff.py` (`_diff_single_grid`, `evaluate_table_diffs`, `build_table_aware_word_changes`).
- **Quy trình 6 bước chính:**
  1. **Từ chối bảo thủ (`REFUSED_IRREGULAR`):** Từ chối bảng có $R < 2$, $C < 2$, số cột không đều hoặc bất kỳ hàng nội bộ nào có `> 40%` ô rỗng (bỏ qua hàng tiêu đề và hàng `Tổng`/`Cộng`/`Total`); bảng bị từ chối không đưa vào `exclude_spans` và bật `TABLE_REQUIRES_MANUAL_REVIEW`.
  2. **Nhận diện tiêu đề (3 luật) & Khớp cột 3 lượt chống trùng tên:** Lượt 1 khớp `(norm_header, occurrence_index)`; Lượt 2 ghép cột còn lại bằng `solve_assignment` trên Jaccard dữ liệu $\ge 0.50$; Lượt 3 khớp theo vị trí chỉ khi không có cột bị hoán vị; dùng `weighted_lis` xác định cột `MOVED`.
  3. **Chọn khóa nghiệp vụ loại trừ cột số thứ tự và cột giá trị (`M8-2`):** Loại bỏ cột `STT` và cột giá trị ($\ge 50\%$ ô là số/tiền/%/ngày trừ tiêu đề mã định danh); chọn tập khóa đơn hoặc cặp tối đa 15 cặp tối ưu hóa độ đồng thuận trên các cột phi khóa:
     $$\text{agree}(K) = \sum_{(r_o, r_n) \in \text{join}(K)} \frac{1}{|C_{\text{non-key}}|} \sum_{k \in C_{\text{non-key}}} \mathbb{I}\!\big[\text{norm}(\text{cell}_{r_o, k}) = \text{norm}(\text{cell}_{r_n, k})\big]$$
     Từ chối khóa nếu $\text{agree}(K) \le 0$ (tránh ghép sai khi hoán đổi đơn giá).
  4. **Khớp hàng & Phát hiện `TABLE_ROW_MOVE`:** Hash join $O(R)$ theo $K^*$ → hash nguyên hàng không gồm `STT` → Hungarian trên Jaccard $\ge 0.50$ (`<= 256` hàng) → Fenwick `weighted_lis` $O(R\log R)$ phát sinh `TABLE_ROW_MOVE`.
  5. **Đánh giá ngữ nghĩa 6 bước + `I-M8-1` (Phần 1 & Phần 2):** Chạy B3 + H3a8 trên tiêu đề, cột thêm/xóa, ô sửa đổi, hàng thêm/xóa; **Phần 1:** luôn chạy sàn toàn dòng B3 + H3a8 trên MỌI cặp dòng bảng khớp có `old_line != new_line` (bắt chính xác Case E xóa cột `Tiền tệ` → `CRITICAL`); **Phần 2:** dùng ngân sách cách ly (`MAX_TABLE_CELLS_TOTAL = 4.000`, `MAX_TABLE_ENTITIES_TOTAL = 2.048`), mọi tràn giới hạn ô/dòng được bắt cục bộ thành `INCOMPLETE_BUDGET` + sàn `CRITICAL` mà không làm trống phân tích của các điều khoản văn xuôi khác.
  6. **Chiếu `word_changes` an toàn khoảng trắng (`R4-M8-3`):** Bỏ qua hàng LIS trùng khớp (`0` chi phí), chạy diff theo từng dòng sửa đổi đã dịch chuyển vị trí (vượt qua kiểm tra biên từ `validate_edits()` 100%).
- **Độ phức tạp:** $O(RC + R\log R)$ cho bảng khớp khóa (thay vì $O(R^2 C^2)$ diff phẳng toàn bảng).

---

## 10. M9: Diff Cục bộ Chịu lỗi (`F-16` / `F-09`) & Ghép Thực thể Đối xứng (`F-20`)

### 10.1 Diff cục bộ dẫn hướng neo (`app/engines/text_diff.py`)
- **Bảo toàn span gốc với NFC (`F-09`):** So sánh trên khóa `NFC(token)` nhưng giữ nguyên chỉ số ký tự gốc `(start, end)`.
- **Kiến trúc 4 bước có chặn bước cứng:**
  1. *Nhánh lành tính ở độ sâu 0:* Nếu `la * lb <= min(20.000, cap)`, tần suất mọi từ $\le 64$ và từ phi stopword $\le 32$ → chạy `SequenceMatcher(autojunk=False)` trực tiếp (giữ khớp byte-for-byte `14/14` Phase A).
  2. *Cắt tiền tố & hậu tố chung:* $O(\min(n, m))$.
  3. *Chia đệ quy bằng neo Patience (`depth < 4`):* Tìm LIS $O(A\log A)$ trên các token xuất hiện đúng 1 lần ở cả hai phía.
  4. *Myers SES có chặn bước & Dự phòng thô an toàn (`S3` / `S8`):* Chạy Myers SES giới hạn `max_gap_steps = 500.000` và `max_total_steps = 2.000.000`. *(Ghi chú trung thực mã nguồn vs đặc tả: cài đặt thực tế trong `text_diff.py:85-185` dùng forward-trace Myers có trần cứng `step_limit <= 500.000` thay vì Hirschberg tuyến tính không gian, nên bộ nhớ vết bị chặn chặt $O(\min(D^2, \text{cap}))$ nằm gọn trong RAM worker).* Khi chạm trần, phát một opcode thô `("replace", a0, a1, b0, b1)` với `approximated = True`, cưỡng chế `DIFF_SEGMENT_APPROXIMATED`, `review_priority >= HIGH`, `needs_review = True` và `processing_status = "PARTIAL"`.
- **Độ phức tạp:** Trước: $O(nm\min(n, m))$ (`4,401s` ở 800 token xen kẽ). Sau: **$O(n + m + A\log A + \text{steps\_used})$** với $\text{steps\_used} \le 2.000.000$ (`0,1907s` ở 800 token, `0,3091s` ở 1.400 token).

### 10.2 Ghép thực thể đối xứng chính xác bằng Hungarian số nguyên (`F-20`, `app/engines/entity_delta.py`)
- Ghép theo từng nhóm khóa chính xác (tối thiểu hóa tổng `|old.char_start - new.char_start|`) rồi ghép phần còn lại theo đúng `signal_type`.
- Với chi phí chính từ điển $c_{\text{prim}}(i, j) = \text{same\_pen}\cdot B_{\text{od}} + \text{op\_dist}\cdot B_{\text{cd}} + \text{ch\_dist}$, xếp hạng $u$ khóa cặp không thứ tự $\text{sk}(i, j) = (\min(p_i, q_j), \max(p_i, q_j), \min(\text{raw}_i, \text{raw}_j), \max(\text{raw}_i, \text{raw}_j))$ tăng dần $r \in \{0, \dots, u-1\}$, đặt $\text{tb}(r) = 2^u - 2^{u-1-r}$ và $\text{tb\_base} = (r_m + 1)\cdot 2^u + 1$:
  $$C(i, j) = c_{\text{prim}}(i, j) \cdot \text{tb\_base} + \text{tb}\big(\text{rank}(\text{sk}(i, j))\big)$$
  Giải bằng Hungarian số nguyên lớn `_hungarian_min_int` (chuyển vị khi $m > n$). Tối thiểu hóa $\sum \text{tb}(r)$ đẳng cấu với chọn danh sách có thứ tự từ điển nhỏ nhất các khóa cặp đối xứng — đảm bảo bất biến tuyệt đối dưới phép đảo chiều `(old, new) ↔ (new, old)` (`0/6.000` bất đối xứng).
- **Độ phức tạp:** $O(\max(p, q)^3)$ mỗi nhóm, chặn chặt bởi `MAX_B3_ENTITIES_PER_NODE = 64` và `MAX_B3_PAIR_CANDIDATES = 256` (nên $p \cdot q \le 256$ và $r_m \le 16$).

---

## 11. Bảng Tổng hợp So sánh Độ phức tạp Trước vs Sau AEDD

| Thành phần / Thuật toán | Trước AEDD (`6dd3d8c`) | Sau AEDD (`cfee62a` / `3c9c10a`) | Giới hạn cứng trong `config.py` / engine |
|---|---|---|---|
| Quét số (`H1-H2`, `F-14`) | $O(N^2)$ / $O(2^N)$ ReDoS (`33,5s` / 8k số) | **$O(N)$** (`0,01s` / 8k số) | `MAX_TEXT_CHARS = 500.000` |
| Lưới an toàn (`H3a8`, `S1–S7`) | Miễn trừ `"không"` + bất đối xứng (`71/3.423`) | **$O(N + T + E + K)$** + 1 lượt đảo (`0/5.000`) | `product <= 200.000`, ngoặc `80` ký tự |
| Trích PDF nhiều trang (`SEC-A/B`, Linux R7) | Rò rỉ RAM $O(N_{\text{pages}})$, không chặn bom | **$O(1)$ trang sống** (`page.close()`) + phòng thủ 3 tầng | `768 MiB` RAM/`VmData`, `1536 MiB` AS, `32/64 MiB` luồng, `100k/1,5M` ops |
| Hình học từ–dòng PDF (`M4`, `page_line_words`) | $O(W \cdot L)$ (`8,69s` / 2.500 dòng) | **$O((W+L)\log(W+L))$** (`0,069s` / 2.500 dòng) | Chỉ giữ dòng đa cột |
| Phá hòa ghép điều khoản (`M3`, `F-19`) | $O(\sum n_c^3)$ với $L_1$ gây ghép chéo | **$O(\sum n_c^3)$ nguyên $L_2^2$ siêu mô-đun** (`0` chéo) | `dim <= 256`, `cubic <= 256^3` |
| Định tuyến tài liệu trùng (`M5`) | Toàn bộ TF-IDF + $O(N^2)$ | **$O(N)$ SHA-256** (`score_work = 0`) | `key_len >= 20` |
| Sinh cặp ứng viên (`M6`, `E1–E5`) | Vét cạn $O(N^2)$ (`52.900` cặp → 422) | **$O(\text{nnz} + \sum |\text{post}| + |C|\bar{L})$** (`4.003` cặp) | `2M` postings, `50k` cặp, `5M` score work |
| Weighted LIS (`M6`) | $O(K^2)$ quy hoạch động | **$O(K \log K)$ Fenwick BIT**, $O(K)$ RAM | `MAX_LIS_WORK = 1.000.000` |
| Phục hồi Stage 3 (`M7`) | Không có (chỉ 1:1 cùng loại) | **$O(U \cdot C_{\text{local}})$** qua chỉ mục M6 + cửa sổ $k \le 4$ | `MAX_RECOVERY_WORK = 500.000` (`PARTIAL`) |
| So sánh bảng (`M8`) | Diff dòng phẳng $O(R^2 C^2)$ | **$O(RC + R\log R)$** cách ly ngân sách | `4.000` ô, `2.048` thực thể bảng |
| Diff cục bộ (`M9`, `F-16`) | `SequenceMatcher` $O(nm\min(n,m))$ | **$O(n + m + A\log A + \text{steps})$** + fallback `S3` | `500k` gap / `2M` total steps |
| Ghép thực thể (`M9`, `F-20`) | Tham lam bất đối xứng $O(pq)$ | **Hungarian nguyên đối xứng $O(\max(p,q)^3)$** | `64` thực thể/nút, `256` ứng viên |
